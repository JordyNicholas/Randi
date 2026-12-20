"""GitHub aggregates-only reporter (stdlib HTTP). Never logs tokens or bodies."""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.client import HTTPMessage
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import urlparse

from randi.adapters.markdown import MarkdownReporter, sanitize_external
from randi.domain.errors import ContractError
from randi.domain.models import Decision, GateReport

STICKY_MARKER = "<!-- randi-gate-report -->"
DEFAULT_API_BASE = "https://api.github.com"
DEFAULT_TIMEOUT_S = 30.0
CHECK_RUN_NAME = "randi-gate"
_REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# Git SHA-1 (40 hex) or SHA-256 (64 hex) commit IDs. GITHUB_SHA follows the
# repository object format; this repo uses SHA-256 (64 hex).
_IMMUTABLE_SHA = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_GITHUB_NOTICE = (
    "Aggregates only. Holdout text and candidate output are omitted (SEC-06)."
)
_TRUSTED_BOT_LOGINS = frozenset({"github-actions[bot]"})


def _empty_headers() -> dict[str, str]:
    return {}


@dataclass(frozen=True, slots=True)
class GitHubHttpResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=_empty_headers)


class GitHubHttpTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> GitHubHttpResponse: ...


class GitHubReporter:
    """Render and optionally publish a GateReport to GitHub surfaces."""

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base: str = DEFAULT_API_BASE,
        repository: str | None = None,
        pr_number: int | None = None,
        head_sha: str | None = None,
        summary_path: Path | None = None,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        http: GitHubHttpTransport | None = None,
        sticky_comment: bool = False,
        check_run: bool = False,
        check_run_required: bool = False,
        strict: bool = False,
        check_run_name: str = CHECK_RUN_NAME,
    ) -> None:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ContractError("GitHub API timeout must be a finite positive number")
        self._token = token
        self._api_base = validate_api_base(api_base)
        self._repository = _validate_repository(repository) if repository else None
        self._pr_number = _validate_pr_number(pr_number)
        self._summary_path = summary_path
        self._timeout_s = timeout_s
        self._http: GitHubHttpTransport = (
            http if http is not None else UrllibGitHubTransport()
        )
        self._sticky_comment = sticky_comment
        self._check_run = check_run
        self._check_run_required = check_run_required
        self._strict = strict
        self._check_run_name = check_run_name.strip() or CHECK_RUN_NAME
        # Check Runs need an immutable head SHA; summary/comment must not.
        self._head_sha = _validate_head_sha(head_sha) if check_run else None

    def render(self, report: GateReport) -> str:
        body = MarkdownReporter().render(report)
        # Keep the original trusted/local notice; add a GitHub-specific line.
        rendered = f"{STICKY_MARKER}\n{_GITHUB_NOTICE}\n\n{body}"
        if not rendered.endswith("\n"):
            rendered += "\n"
        return rendered

    def publish(self, report: GateReport) -> None:
        if self._summary_path is not None:
            self.write_summary(report)
        if self._sticky_comment and self._pr_number is not None:
            self.upsert_sticky_comment(report)
        if self._check_run:
            self.create_check_run(report)

    def write_summary(self, report: GateReport) -> None:
        if self._summary_path is None:
            raise ContractError("GITHUB_STEP_SUMMARY path is not configured")
        text = self.render(report)
        try:
            with self._summary_path.open("a", encoding="utf-8") as handle:
                handle.write(text)
                if not text.endswith("\n"):
                    handle.write("\n")
        except OSError as exc:
            raise ContractError("cannot write GitHub step summary") from exc

    def upsert_sticky_comment(self, report: GateReport) -> None:
        owner, repo = self._require_repo()
        if self._pr_number is None:
            raise ContractError("pull request number is required for a sticky comment")
        body = self.render(report)
        comments = self._list_issue_comments(owner, repo, self._pr_number)
        existing_id = _find_sticky_comment_id(comments)
        if existing_id is None:
            self._request(
                "POST",
                f"{self._api_base}/repos/{owner}/{repo}/issues/{self._pr_number}/comments",
                payload={"body": body},
            )
            return
        self._request(
            "PATCH",
            f"{self._api_base}/repos/{owner}/{repo}/issues/comments/{existing_id}",
            payload={"body": body},
        )

    def create_check_run(self, report: GateReport) -> None:
        owner, repo = self._require_repo()
        if self._head_sha is None:
            raise ContractError("head SHA is required for a Check Run")
        conclusion = check_run_conclusion(report.decision, strict=self._strict)
        summary = sanitize_external(self.render(report))
        try:
            self._request(
                "POST",
                f"{self._api_base}/repos/{owner}/{repo}/check-runs",
                payload={
                    "name": self._check_run_name,
                    "head_sha": self._head_sha,
                    "status": "completed",
                    "conclusion": conclusion,
                    "output": {
                        "title": f"Randi {report.decision}",
                        "summary": summary,
                    },
                },
            )
        except ContractError as exc:
            if "HTTP 403" in str(exc) and not self._check_run_required:
                return
            raise

    def _list_issue_comments(
        self, owner: str, repo: str, pr_number: int
    ) -> list[dict[str, object]]:
        url: str | None = (
            f"{self._api_base}/repos/{owner}/{repo}/issues/{pr_number}/comments"
            "?per_page=100"
        )
        rows: list[dict[str, object]] = []
        pages = 0
        while url is not None:
            pages += 1
            if pages > 10:
                raise ContractError("GitHub API comment listing exceeded page limit")
            response = self._request("GET", url)
            payload = _decode_json(response.body)
            if not isinstance(payload, list):
                raise ContractError("GitHub API response is invalid")
            for item in cast(list[object], payload):
                if isinstance(item, dict):
                    rows.append(cast(dict[str, object], item))
            url = next_https_link(
                _header(response.headers, "Link"),
                origin=url_origin(self._api_base),
            )
        return rows

    def _request(
        self,
        method: str,
        url: str,
        payload: Mapping[str, object] | None = None,
    ) -> GitHubHttpResponse:
        validate_request_url(url)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "randi-gate",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        body: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode(
                "utf-8"
            )
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = self._http.request(
                method,
                url,
                headers,
                body,
                self._timeout_s,
            )
        except ContractError:
            raise
        except TimeoutError as exc:
            raise ContractError("GitHub API request timed out") from exc
        except OSError as exc:
            raise ContractError("GitHub API request failed") from exc
        if response.status >= 400:
            raise ContractError(f"GitHub API request failed (HTTP {response.status})")
        return response

    def _require_repo(self) -> tuple[str, str]:
        if self._repository is None:
            raise ContractError("GitHub repository is required")
        owner, repo = self._repository.split("/", 1)
        return owner, repo


class UrllibGitHubTransport:
    """HTTPS-only urllib client. Timeouts are mandatory."""

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> GitHubHttpResponse:
        validate_request_url(url)
        request = urllib.request.Request(
            url,
            data=body,
            method=method,
            headers=dict(headers),
        )
        opener = urllib.request.build_opener(HttpsOnlyRedirect())
        try:
            with opener.open(request, timeout=timeout) as raw:
                status = int(getattr(raw, "status", 200))
                payload = raw.read()
                header_map = {str(k): str(v) for k, v in raw.headers.items()}
                return GitHubHttpResponse(
                    status=status, body=payload, headers=header_map
                )
        except urllib.error.HTTPError as exc:
            payload = b""
            try:
                payload = exc.read()
            except OSError:
                payload = b""
            header_map = {str(k): str(v) for k, v in exc.headers.items()}
            return GitHubHttpResponse(
                status=int(exc.code), body=payload, headers=header_map
            )
        except TimeoutError as exc:
            raise ContractError("GitHub API request timed out") from exc
        except urllib.error.URLError as exc:
            raise ContractError("GitHub API request failed") from exc


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        del fp, code, msg, headers
        require_same_origin(newurl, url_origin(req.full_url))
        return urllib.request.Request(
            newurl,
            data=req.data,
            method=req.get_method(),
            headers=dict(req.header_items()),
        )


def check_run_conclusion(decision: Decision, *, strict: bool) -> str:
    if decision == "APPROVE":
        return "success"
    if decision == "BLOCK":
        return "failure"
    return "failure" if strict else "neutral"


def validate_api_base(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme != "https":
        raise ContractError("GitHub API base must use HTTPS")
    if parsed.username or parsed.password:
        raise ContractError("GitHub API URL must not contain credentials")
    if not parsed.netloc:
        raise ContractError("GitHub API base is invalid")
    if parsed.query or parsed.fragment:
        raise ContractError("GitHub API base must not include query or fragment")
    path = parsed.path.rstrip("/")
    return f"https://{parsed.netloc}{path}"


def validate_request_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ContractError("GitHub API URL must use HTTPS")
    if parsed.username or parsed.password:
        raise ContractError("GitHub API URL must not contain credentials")
    if not parsed.netloc:
        raise ContractError("GitHub API URL is invalid")


def url_origin(url: str) -> tuple[str, str, int]:
    """Return (scheme, hostname, port) with HTTPS defaulting to 443."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if parsed.port is not None:
        port = parsed.port
    elif scheme == "https":
        port = 443
    elif scheme == "http":
        port = 80
    else:
        port = -1
    return (scheme, host, port)


def require_same_origin(url: str, origin: tuple[str, str, int]) -> None:
    validate_request_url(url)
    if url_origin(url) != origin:
        raise ContractError("GitHub API URL must stay on the same HTTPS origin")


def _validate_repository(value: str) -> str:
    stripped = value.strip()
    if not _REPO_NAME.fullmatch(stripped):
        raise ContractError("GitHub repository must be owner/repo")
    owner, repo = stripped.split("/", 1)
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ContractError("GitHub repository must be owner/repo")
    return stripped


def _validate_pr_number(value: int | None) -> int | None:
    if value is None:
        return None
    if value < 1:
        raise ContractError("pull request number must be a positive integer")
    return value


def _validate_head_sha(value: str | None) -> str | None:
    if value is None:
        return None
    if not _IMMUTABLE_SHA.fullmatch(value):
        raise ContractError(
            "Check Run head SHA must be an immutable 40- or 64-character hex"
        )
    return value


def _header(headers: Mapping[str, str], name: str) -> str | None:
    needle = name.lower()
    for key, value in headers.items():
        if key.lower() == needle:
            return value
    return None


def _decode_json(body: bytes) -> object:
    try:
        return json.loads(body.decode("utf-8"))
    except RecursionError as exc:
        raise ContractError("GitHub API response is invalid") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError("GitHub API response is invalid") from exc


def _trusted_sticky_author(item: Mapping[str, object]) -> bool:
    user = item.get("user")
    if not isinstance(user, dict):
        return False
    user_map = cast(dict[str, object], user)
    if user_map.get("type") == "Bot":
        return True
    login = user_map.get("login")
    return isinstance(login, str) and (
        login in _TRUSTED_BOT_LOGINS or login.endswith("[bot]")
    )


def _find_sticky_comment_id(comments: list[dict[str, object]]) -> int | None:
    for item in comments:
        body = item.get("body")
        ident = item.get("id")
        if not (
            isinstance(body, str) and STICKY_MARKER in body and isinstance(ident, int)
        ):
            continue
        if _trusted_sticky_author(item):
            return ident
    return None


def next_https_link(header: str | None, *, origin: tuple[str, str, int]) -> str | None:
    if not header:
        return None
    for part in header.split(","):
        piece = part.strip()
        if 'rel="next"' not in piece and "rel=next" not in piece:
            continue
        start = piece.find("<")
        end = piece.find(">")
        if start == -1 or end == -1 or end <= start:
            continue
        candidate = piece[start + 1 : end]
        require_same_origin(candidate, origin)
        return candidate
    return None
