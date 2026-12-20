"""GitHubReporter: summary, sticky comments, check runs, escaping, zero leak."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from http.client import HTTPMessage
from pathlib import Path
from urllib.request import Request

import pytest
from tests.helpers import paired_cases

from randi.adapters.github_reporter import (
    STICKY_MARKER,
    GitHubHttpResponse,
    GitHubReporter,
    HttpsOnlyRedirect,
    UrllibGitHubTransport,
    check_run_conclusion,
    next_https_link,
    require_same_origin,
    url_origin,
    validate_api_base,
    validate_request_url,
)
from randi.domain.errors import ContractError
from randi.domain.evaluator import evaluate
from randi.domain.models import (
    GateReport,
    PairedDataset,
    Policy,
    TamperCode,
    TamperFinding,
)

HOLDOUT_SECRET_ID = "SEALED_HOLDOUT_SECRET_CASE"
HOLDOUT_ERROR = "raw-holdout-error-SHOULD-NOT-LEAK"
TOKEN = "ghs_test-token-must-never-leak"
_LINK = "[click](https://evil.example)"
SHA1 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SHA256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
BOT_USER = {"type": "Bot", "login": "github-actions[bot]"}


class FakeHttp:
    def __init__(self, responses: list[GitHubHttpResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str, bytes | None, Mapping[str, str]]] = []

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
    ) -> GitHubHttpResponse:
        del timeout
        self.calls.append((method, url, body, headers))
        assert TOKEN not in url
        if not self._responses:
            raise AssertionError(f"unexpected GitHub HTTP call {method} {url}")
        return self._responses.pop(0)


def sample_gate_report() -> GateReport:
    rows = paired_cases(8, baseline_passed=False, candidate_passed=True)
    secret = paired_cases(
        1,
        prefix=HOLDOUT_SECRET_ID,
        baseline_passed=True,
        candidate_passed=True,
        candidate_error=HOLDOUT_ERROR,
    )
    findings = (
        TamperFinding(
            code=TamperCode.PROTECTED_PATH,
            severity="warn",
            origin="unknown",
            location="prompts/system.txt",
            message=f"<script>alert(1)</script> {_LINK}",
        ),
    )
    return evaluate(
        PairedDataset(results=tuple(rows + secret)),
        policy=Policy(n_resamples=21, min_cases=30, seed=42),
        tamper_findings=findings,
        run_id=_LINK,
        model="evil-model</details>",
        source="github-test",
    )


def test_render_is_aggregates_only_and_escapes() -> None:
    report = sample_gate_report()
    md = GitHubReporter().render(report)
    assert STICKY_MARKER in md
    assert HOLDOUT_SECRET_ID not in md
    assert HOLDOUT_ERROR not in md
    assert "<script>" not in md
    assert _LINK not in md
    assert "Aggregates only" in md


def test_writes_github_step_summary(tmp_path: Path) -> None:
    path = tmp_path / "summary.md"
    reporter = GitHubReporter(summary_path=path)
    reporter.write_summary(sample_gate_report())
    text = path.read_text(encoding="utf-8")
    assert STICKY_MARKER in text
    assert "Decision" in text
    assert HOLDOUT_SECRET_ID not in text


def test_creates_sticky_pr_comment() -> None:
    http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=b"[]"),
            GitHubHttpResponse(status=201, body=b'{"id": 1}'),
        ]
    )
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=7,
        http=http,
        sticky_comment=True,
    )
    reporter.publish(sample_gate_report())
    methods = [call[0] for call in http.calls]
    assert methods == ["GET", "POST"]
    post_body = http.calls[1][2]
    assert post_body is not None
    payload = json.loads(post_body.decode("utf-8"))
    assert STICKY_MARKER in payload["body"]
    assert TOKEN not in payload["body"]
    auth = http.calls[0][3]["Authorization"]
    assert auth == f"Bearer {TOKEN}"
    assert TOKEN not in http.calls[1][1]


def test_updates_existing_sticky_comment() -> None:
    existing = json.dumps(
        [
            {"id": 99, "body": f"{STICKY_MARKER}\nold", "user": BOT_USER},
            {"id": 3, "body": "other", "user": {"type": "User", "login": "alice"}},
        ]
    ).encode("utf-8")
    http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=existing),
            GitHubHttpResponse(status=200, body=b'{"id": 99}'),
        ]
    )
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=7,
        http=http,
        sticky_comment=True,
    )
    reporter.upsert_sticky_comment(sample_gate_report())
    assert http.calls[1][0] == "PATCH"
    assert http.calls[1][1].endswith("/issues/comments/99")


def test_check_run_conclusions() -> None:
    assert check_run_conclusion("APPROVE", strict=False) == "success"
    assert check_run_conclusion("INCONCLUSIVE", strict=False) == "neutral"
    assert check_run_conclusion("INCONCLUSIVE", strict=True) == "failure"
    assert check_run_conclusion("BLOCK", strict=False) == "failure"


def test_check_run_posts_neutral_for_inconclusive() -> None:
    http = FakeHttp([GitHubHttpResponse(status=201, body=b'{"id": 1}')])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        head_sha=SHA1,
        http=http,
        check_run=True,
    )
    report = evaluate(
        PairedDataset(results=tuple(paired_cases(5))),
        policy=Policy(n_resamples=21, min_cases=30),
    )
    assert report.decision == "INCONCLUSIVE"
    reporter.create_check_run(report)
    body = json.loads(http.calls[0][2] or b"{}")
    assert body["conclusion"] == "neutral"
    assert HOLDOUT_SECRET_ID not in json.dumps(body)


def test_check_run_403_best_effort_is_swallowed() -> None:
    http = FakeHttp([GitHubHttpResponse(status=403, body=b'{"message":"no checks"}')])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        head_sha=SHA1,
        http=http,
        check_run=True,
        check_run_required=False,
    )
    reporter.create_check_run(sample_gate_report())
    assert http.calls[0][0] == "POST"


def test_check_run_403_required_is_contract_error() -> None:
    secret_body = b'{"message":"token ghs_leaked-in-body"}'
    http = FakeHttp([GitHubHttpResponse(status=403, body=secret_body)])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        head_sha=SHA1,
        http=http,
        check_run=True,
        check_run_required=True,
    )
    with pytest.raises(ContractError, match="HTTP 403") as exc_info:
        reporter.create_check_run(sample_gate_report())
    assert TOKEN not in str(exc_info.value)
    assert "ghs_leaked-in-body" not in str(exc_info.value)
    assert "no checks" not in str(exc_info.value)


@pytest.mark.parametrize("head_sha", [SHA1, SHA256])
def test_check_run_accepts_sha1_and_sha256_head_sha(head_sha: str) -> None:
    http = FakeHttp([GitHubHttpResponse(status=201, body=b'{"id": 1}')])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        head_sha=head_sha,
        http=http,
        check_run=True,
    )
    reporter.create_check_run(sample_gate_report())
    body = json.loads(http.calls[0][2] or b"{}")
    assert body["head_sha"] == head_sha


def test_head_sha_is_ignored_unless_check_run_requested(tmp_path: Path) -> None:
    path = tmp_path / "summary.md"
    GitHubReporter(head_sha="main", summary_path=path).write_summary(
        sample_gate_report()
    )
    GitHubReporter(head_sha=SHA256, summary_path=path).write_summary(
        sample_gate_report()
    )
    text = path.read_text(encoding="utf-8")
    assert STICKY_MARKER in text


def test_check_run_rejects_mutable_or_wrong_length_head_sha() -> None:
    for value in ("main", "HEAD", "abc1234", "a" * 39, "a" * 41, "a" * 63, "a" * 65):
        with pytest.raises(ContractError, match="40- or 64-character"):
            GitHubReporter(
                token=TOKEN,
                repository="JordyNicholas/Randi",
                head_sha=value,
                check_run=True,
            )


def test_rejects_non_https_api_base() -> None:
    with pytest.raises(ContractError, match="HTTPS"):
        validate_api_base("http://api.github.com")
    with pytest.raises(ContractError, match="credentials"):
        validate_api_base("https://user:pass@api.github.com")


def test_invalid_utf8_api_body_is_content_free() -> None:
    http = FakeHttp([GitHubHttpResponse(status=200, body=b"\xff\xfe")])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=http,
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="invalid") as exc_info:
        reporter.upsert_sticky_comment(sample_gate_report())
    assert TOKEN not in str(exc_info.value)


def test_json_loads_recursion_error_is_content_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(_text: object) -> object:
        raise RecursionError("too deep")

    monkeypatch.setattr("randi.adapters.github_reporter.json.loads", boom)
    http = FakeHttp([GitHubHttpResponse(status=200, body=b"[]")])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=http,
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="invalid") as exc_info:
        reporter.upsert_sticky_comment(sample_gate_report())
    assert "RecursionError" not in str(exc_info.value)
    assert "too deep" not in str(exc_info.value)
    assert TOKEN not in str(exc_info.value)


def test_errors_do_not_include_response_bodies() -> None:
    http = FakeHttp(
        [GitHubHttpResponse(status=500, body=b'{"message":"internal-holdout"}')]
    )
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=http,
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="HTTP 500") as exc_info:
        reporter.upsert_sticky_comment(sample_gate_report())
    assert "internal-holdout" not in str(exc_info.value)
    assert TOKEN not in str(exc_info.value)


def test_publish_skips_sticky_comment_without_pr_number() -> None:
    http = FakeHttp([])
    GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        http=http,
        sticky_comment=True,
    ).publish(sample_gate_report())
    assert http.calls == []


def test_sticky_comment_ignores_human_hijack_marker() -> None:
    existing = json.dumps(
        [
            {
                "id": 1,
                "body": f"{STICKY_MARKER}\nhijack",
                "user": {"type": "User", "login": "alice"},
            }
        ]
    ).encode("utf-8")
    http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=existing),
            GitHubHttpResponse(status=201, body=b'{"id": 2}'),
        ]
    )
    GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=7,
        http=http,
        sticky_comment=True,
    ).upsert_sticky_comment(sample_gate_report())
    assert http.calls[1][0] == "POST"


def test_rejects_dot_and_dotdot_repository_names() -> None:
    for name in ("./repo", "../repo", "owner/.", "owner/.."):
        with pytest.raises(ContractError, match="owner/repo"):
            GitHubReporter(repository=name)


def test_rejects_non_finite_or_non_positive_timeout() -> None:
    for value in (0.0, -1.0, math.nan, math.inf, -math.inf):
        with pytest.raises(ContractError, match="timeout"):
            GitHubReporter(timeout_s=value)


def test_rejects_cross_origin_redirect() -> None:
    handler = HttpsOnlyRedirect()
    req = Request(
        "https://api.github.com/repos/o/r",
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    with pytest.raises(ContractError, match="same HTTPS origin"):
        handler.redirect_request(
            req, None, 302, "Found", HTTPMessage(), "https://evil.example/steal"
        )


def test_rejects_cross_origin_pagination_link() -> None:
    origin = url_origin("https://api.github.com")
    with pytest.raises(ContractError, match="same HTTPS origin"):
        next_https_link(
            '<https://evil.example/next>; rel="next"',
            origin=origin,
        )
    next_url = next_https_link(
        '<https://api.github.com/repos/o/r/issues/1/comments?page=2>; rel="next"',
        origin=origin,
    )
    assert next_url is not None
    require_same_origin(next_url, origin)


def test_next_https_link_handles_empty_malformed_and_unquoted_rel() -> None:
    origin = url_origin("https://api.github.com")
    assert next_https_link(None, origin=origin) is None
    assert next_https_link("", origin=origin) is None
    assert next_https_link("rel=next without-brackets", origin=origin) is None
    unquoted = "<https://api.github.com/page/2>; rel=next"
    assert next_https_link(unquoted, origin=origin) == "https://api.github.com/page/2"


def test_validate_api_base_and_request_url_reject_query_and_http() -> None:
    with pytest.raises(ContractError, match="query or fragment"):
        validate_api_base("https://api.github.com/v3?token=1")
    with pytest.raises(ContractError, match="query or fragment"):
        validate_api_base("https://api.github.com/v3#frag")
    with pytest.raises(ContractError, match="invalid"):
        validate_api_base("https://")
    with pytest.raises(ContractError, match="HTTPS"):
        validate_request_url("http://api.github.com/repos/o/r")
    with pytest.raises(ContractError, match="credentials"):
        validate_request_url("https://user:pass@api.github.com/repos/o/r")
    with pytest.raises(ContractError, match="invalid"):
        validate_request_url("https://")


def test_url_origin_defaults_https_and_http_ports() -> None:
    assert url_origin("https://api.github.com/path") == ("https", "api.github.com", 443)
    assert url_origin("http://example.test/path") == ("http", "example.test", 80)
    assert url_origin("ftp://files.test/a")[2] == -1


def test_sticky_comment_requires_pr_number_and_repo() -> None:
    reporter = GitHubReporter(token=TOKEN, repository="JordyNicholas/Randi")
    with pytest.raises(ContractError, match="pull request number"):
        reporter.upsert_sticky_comment(sample_gate_report())
    missing_repo = GitHubReporter(token=TOKEN, pr_number=1, sticky_comment=True)
    with pytest.raises(ContractError, match="repository"):
        missing_repo.upsert_sticky_comment(sample_gate_report())


def test_write_summary_requires_path_and_maps_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ContractError, match="not configured"):
        GitHubReporter().write_summary(sample_gate_report())
    path = tmp_path / "missing-dir" / "summary.md"
    reporter = GitHubReporter(summary_path=path)
    with pytest.raises(ContractError, match="cannot write"):
        reporter.write_summary(sample_gate_report())


def test_check_run_requires_head_sha() -> None:
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        check_run=False,
    )
    with pytest.raises(ContractError, match="head SHA"):
        reporter.create_check_run(sample_gate_report())


def test_comment_listing_exceeds_page_limit() -> None:
    pages = [
        GitHubHttpResponse(
            status=200,
            body=b"[]",
            headers={
                "Link": (
                    "<https://api.github.com/repos/o/r/issues/1/comments"
                    '?page=2>; rel="next"'
                )
            },
        )
        for _ in range(11)
    ]
    http = FakeHttp(pages)
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=http,
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="page limit"):
        reporter.upsert_sticky_comment(sample_gate_report())


def test_list_comments_rejects_non_list_payload() -> None:
    http = FakeHttp([GitHubHttpResponse(status=200, body=b'{"not":"a-list"}')])
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=http,
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="invalid"):
        reporter.upsert_sticky_comment(sample_gate_report())


def test_request_timeout_and_oserror_are_content_free() -> None:
    class BoomHttp:
        def __init__(self, exc: Exception) -> None:
            self._exc = exc

        def request(
            self,
            method: str,
            url: str,
            headers: Mapping[str, str],
            body: bytes | None,
            timeout: float,
        ) -> GitHubHttpResponse:
            del method, url, headers, body, timeout
            raise self._exc

    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=BoomHttp(TimeoutError("slow")),
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="timed out") as timed:
        reporter.upsert_sticky_comment(sample_gate_report())
    assert TOKEN not in str(timed.value)
    reporter = GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=1,
        http=BoomHttp(OSError("network")),
        sticky_comment=True,
    )
    with pytest.raises(ContractError, match="failed") as failed:
        reporter.upsert_sticky_comment(sample_gate_report())
    assert TOKEN not in str(failed.value)
    assert "network" not in str(failed.value)


def test_rejects_non_positive_pr_number() -> None:
    with pytest.raises(ContractError, match="positive integer"):
        GitHubReporter(pr_number=0)


def test_sticky_author_accepts_bot_login_suffix() -> None:
    existing = json.dumps(
        [
            {
                "id": 44,
                "body": f"{STICKY_MARKER}\nold",
                "user": {"type": "User", "login": "randi-gate[bot]"},
            }
        ]
    ).encode("utf-8")
    http = FakeHttp(
        [
            GitHubHttpResponse(status=200, body=existing),
            GitHubHttpResponse(status=200, body=b'{"id": 44}'),
        ]
    )
    GitHubReporter(
        token=TOKEN,
        repository="JordyNicholas/Randi",
        pr_number=7,
        http=http,
        sticky_comment=True,
    ).upsert_sticky_comment(sample_gate_report())
    assert http.calls[1][0] == "PATCH"
    assert http.calls[1][1].endswith("/issues/comments/44")


def test_urllib_transport_success_http_error_and_urlerror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import urllib.error
    import urllib.request
    from email.message import EmailMessage

    class FakeRaw:
        status = 201
        headers: Mapping[str, str] = {"Content-Type": "application/json"}

        def read(self) -> bytes:
            return b'{"ok":true}'

        def __enter__(self) -> FakeRaw:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    class OkOpener:
        def open(self, request: object, timeout: float) -> FakeRaw:
            del request, timeout
            return FakeRaw()

    def ok_opener(*_args: object) -> OkOpener:
        return OkOpener()

    monkeypatch.setattr(urllib.request, "build_opener", ok_opener)
    transport = UrllibGitHubTransport()
    ok = transport.request("GET", "https://api.github.com/repos/o/r", {}, None, 1.0)
    assert ok.status == 201
    assert ok.body == b'{"ok":true}'

    class HttpErrOpener:
        def open(self, request: object, timeout: float) -> FakeRaw:
            del request, timeout
            headers = EmailMessage()
            headers["X-GitHub"] = "error"
            raise urllib.error.HTTPError(
                "https://api.github.com/repos/o/r",
                502,
                "Bad Gateway",
                headers,
                io.BytesIO(b"bad-gateway"),
            )

    def http_err_opener(*_args: object) -> HttpErrOpener:
        return HttpErrOpener()

    monkeypatch.setattr(urllib.request, "build_opener", http_err_opener)
    failed = transport.request("GET", "https://api.github.com/repos/o/r", {}, None, 1.0)
    assert failed.status == 502

    class UrlErrOpener:
        def open(self, request: object, timeout: float) -> FakeRaw:
            del request, timeout
            raise urllib.error.URLError("dns")

    def url_err_opener(*_args: object) -> UrlErrOpener:
        return UrlErrOpener()

    monkeypatch.setattr(urllib.request, "build_opener", url_err_opener)
    with pytest.raises(ContractError, match="failed") as exc_info:
        transport.request("GET", "https://api.github.com/repos/o/r", {}, None, 1.0)
    assert "dns" not in str(exc_info.value)

    class TimeoutOpener:
        def open(self, request: object, timeout: float) -> FakeRaw:
            del request, timeout
            raise TimeoutError("slow")

    def timeout_opener(*_args: object) -> TimeoutOpener:
        return TimeoutOpener()

    monkeypatch.setattr(urllib.request, "build_opener", timeout_opener)
    with pytest.raises(ContractError, match="timed out"):
        transport.request("GET", "https://api.github.com/repos/o/r", {}, None, 1.0)


def test_https_redirect_stays_on_origin() -> None:
    handler = HttpsOnlyRedirect()
    req = Request("https://api.github.com/repos/o/r")
    redirected = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        HTTPMessage(),
        "https://api.github.com/repos/o/r/comments",
    )
    assert redirected is not None
    assert redirected.full_url == "https://api.github.com/repos/o/r/comments"


def test_render_appends_trailing_newline() -> None:
    md = GitHubReporter().render(sample_gate_report())
    assert md.endswith("\n")


def test_publish_writes_summary_when_configured(tmp_path: Path) -> None:
    path = tmp_path / "summary.md"
    GitHubReporter(summary_path=path).publish(sample_gate_report())
    assert STICKY_MARKER in path.read_text(encoding="utf-8")
