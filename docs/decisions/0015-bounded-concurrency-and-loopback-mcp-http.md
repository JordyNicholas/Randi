---
status: accepted
date: 2026-12-21
deciders: Jordy Nicholas
---

# Bounded worker-pool concurrency and loopback MCP Streamable HTTP

## Context and Problem Statement

Trusted `randi run` executes baseline and candidate subprocesses sequentially
(`k` trials per sealed case). That is correct and deterministic, but slow on
larger vaults. Operators also want to attach MCP clients that speak Streamable
HTTP rather than stdio, without opening the holdout oracle on a LAN interface.

How do we add bounded concurrency and an HTTP MCP transport without new runtime
dependencies, without changing `schema_version=1`, without leaking holdout
content, and without letting concurrent workers or HTTP requests corrupt SQLite
state or overspend the Thresholdout / Ladder budget?

## Decision Drivers

* NFR-02: runtime stays Python `>=3.13` stdlib + `pydantic>=2.0`. No FastAPI,
  uvicorn, Starlette, aiohttp, httpx, or MCP SDK.
* Backward compatibility: `schema_version=1` (`frozen=True`, `extra="forbid"`);
  `randi run --max-workers` defaults to `1`; `randi mcp` defaults to
  `--transport stdio`.
* Zero-leak (ADR 0003, ADR 0009): HTTP and stderr never carry per-case holdout
  text, raw prompts, stack traces, or vault paths. The HTTP oracle is the same
  aggregate-only Thresholdout / Ladder ledger as stdio.
* Fail-closed bind: `randi mcp --transport http` accepts only literal loopback
  hosts `127.0.0.1` and `::1`. `0.0.0.0`, `::`, `localhost`, LAN IPs, and
  hostnames are rejected before any socket is bound.
* Determinism: JSONL / `PairedDataset` order and the gate verdict must match
  between `--max-workers 1` and `--max-workers 4`.
* `env_scrub.py` isolation is preserved for every worker subprocess.
* SQLite must not report spurious `database is locked` under concurrent run
  workers or concurrent HTTP MCP requests.

## Considered Options

* Stdlib `ThreadPoolExecutor` plus stdlib `ThreadingHTTPServer` Streamable HTTP
  on loopback, with WAL + `busy_timeout` and a process-local RPC lock
* `asyncio` + `ProcessPoolExecutor` for runs, and an ASGI framework for HTTP
* Unbounded `ThreadPoolExecutor` and HTTP bound to `0.0.0.0` behind “localhost
  in the docs”

## Decision Outcome

Chosen option: **"Bounded `ThreadPoolExecutor` (1..32) + loopback-only stdlib
Streamable HTTP, same MCP core as stdio"**.

### Bounded concurrency (`randi run --max-workers`)

```text
randi run --max-workers <int>
```

* Default `1` (sequential path; existing scripts unchanged).
* Validated `1..32`. Values `< 1` or `> 32` fail closed with exit code `2`.
* `max_workers > 1` runs `(case, variant, trial)` jobs through
  `concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)`.
* Results are collected and sorted by `(case_id, variant, trial)` before
  `PairedDataset` / `evaluate`, so completion order cannot change the verdict.
* Each `AppRunner.invoke` still uses `env_scrub.build_scrubbed_env` (constructed
  once on `SubprocessAppRunner`, shared read-only across workers).
* `latency_ms` is recorded from the runner’s monotonic wall time when finite and
  `>= 0`; otherwise the orchestrator measures `time.perf_counter()`. `cost_usd`
  is copied when the runner reports a finite non-negative value. NaN / Inf /
  negatives are dropped (`None`), never persisted.
* A worker `ContractError` cancels remaining futures (`cancel_futures=True`)
  and is re-raised content-free. Unexpected exceptions become
  `ContractError("internal error")`.

### SQLite under concurrency

Every `open_sqlite` connection:

* `PRAGMA journal_mode=WAL;` (set once if not already WAL)
* `PRAGMA busy_timeout=5000;` (5 seconds; `sqlite3.connect(..., timeout=5)`)
* `isolation_level=None` with short, explicit transactions
  (`BEGIN IMMEDIATE` on budget `transact` and cache `put`)

Adapters may also take a process-local `threading.Lock` around ledger and cache
operations. Combined with WAL, concurrent run workers and concurrent HTTP
requests must not corrupt state or fail spuriously with `database is locked`.

### Loopback MCP Streamable HTTP (`randi mcp --transport http`)

```text
randi mcp [--transport stdio|http] [--host 127.0.0.1] [--port 8765]
          [--allowed-origin <origin>] ...
```

* `--transport stdio` remains the default.
* HTTP uses stdlib `http.server.ThreadingHTTPServer` (`daemon_threads = True`,
  `allow_reuse_address = True`), socket read timeout 10s, body cap
  `MAX_MCP_HTTP_BODY_BYTES = 1 MiB`, and a process-local
  `BoundedSemaphore(MAX_MCP_HTTP_CONNECTIONS = 64)` so loopback cannot
  spawn unbounded handler threads (`503` + `Connection: close` when
  saturated). `McpHttpService` guards `serve_forever()` / `shutdown()`
  with a lock plus `_shutdown_requested` / `_serving` so a shutdown
  before or during `serve_forever()` neither deadlocks nor is lost.
* Protocol: MCP Streamable HTTP (`2026-07-28`) in SEP-3609 **stateless
  synchronous JSON** mode: `POST /mcp` returns JSON; `GET` / `DELETE` return
  `405 Method Not Allowed` with `Allow: POST`; no `Mcp-Session-Id` header and
  no session store.
* JSON-RPC handling delegates to the same `McpStdioServer` core (same tools,
  same `submit_adaptive_query`, same SQLite budget ledger). A `threading.Lock`
  around dispatch prevents concurrent HTTP requests from double-spending the
  adaptive holdout query budget.
* Requests with a JSON-RPC `id` return `200 OK` + `Content-Type:
  application/json`. Notifications (no `id`) return `202 Accepted` and no body.

#### Startup bind (fail closed)

* `--host` must be the literal string `127.0.0.1` or `::1` (`ipaddress` is used
  to classify and reject unspecified / non-loopback addresses; hostnames such
  as `localhost` are rejected as unparseable). Exit `2` before `bind()`.
* `--port` in `0..65535` (`0` = OS-assigned ephemeral port for tests).
* `--allowed-origin` is repeatable. Each value must be an `http://` or
  `https://` origin with no path, query, fragment, userinfo, or whitespace.

#### Request gates (before body parse)

| Check | Failure |
|---|---|
| `Host` must be `127.0.0.1[:port]` or `[::1][:port]` matching the **bound** address and port (DNS-rebinding defense). Missing / other hosts (e.g. `evil.com`) | `403 Forbidden` |
| `Origin` absent: allowed (local non-browser MCP clients). `Origin` present: exact match in `--allowed-origin` | `403 Forbidden` |
| Path other than `/mcp` | `404 Not Found` |
| Method other than `POST` (`GET` / `DELETE` / others) | `405 Method Not Allowed` (`Allow: POST`) |
| `Content-Type` missing or not `application/json` (optional `; charset=utf-8` ignored) | `415 Unsupported Media Type` |
| Duplicate `Content-Type` (`get_all`) | `400 Bad Request` |
| Missing `Content-Length`; `Transfer-Encoding: chunked` / unsupported framing | `411 Length Required` |
| Non-integer / negative / non-ASCII `Content-Length` | `400 Bad Request` |
| Duplicate `Host` or `Origin` (`get_all`) | `403 Forbidden` |
| Duplicate `Content-Length` or `Transfer-Encoding` | `400 Bad Request` |
| `Content-Length > MAX_MCP_HTTP_BODY_BYTES` | `413 Payload Too Large` (before reading the body) |

Every status `>= 400` sets `self.close_connection = True` and sends
`Connection: close` so an unread POST body cannot be parsed as the next
HTTP/1.1 request on a keep-alive socket (request desynchronization /
CSRF `Origin` bypass). If `parse_request()` leaves
`request_version == "HTTP/0.9"`, `_send_empty()` upgrades it to
`HTTP/1.1` before the status line so malformed request lines and
unsupported versions still get a content-free `400` / `505`.
`LoopbackMcpHttpServer.handle_error` swallows exceptions instead of
printing Python tracebacks to stderr.

Bodies are parsed with `parse_json_value` (depth cap, reject `NaN` /
`Infinity`). HTTP error bodies are empty. All responses set
`X-Content-Type-Options: nosniff` and `Cache-Control: no-store`. Default
`BaseHTTPRequestHandler` HTML errors and `log_message` body/header logging are
suppressed.

## Honesty caveats (do not overclaim)

This is not a general-purpose internet HTTP server. Loopback bind, Host, and
Origin checks are engineering controls against DNS rebinding and browser CSRF
on a local socket. They are not a WAF, TLS terminator, or multi-tenant MCP
gateway. Budget accounting remains classic 1-unit-per-holdout-release
([ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md)), not a privacy
accountant. `--max-workers` is a throughput control, not a correctness proof
that every `Scorer` implementation is internally thread-safe; the built-in
`json-exact` scorer is stateless.

## Validation

* `--max-workers 4` vs `1`: identical decision and per-case
  `(case_id, variant, trial, passed)` after deterministic sort; `latency_ms`
  recorded and finite; `0` and `33` exit `2`.
* SQLite: WAL + `busy_timeout=5000`; concurrent cache puts and budget
  `transact` do not overspend or raise `database is locked`.
* HTTP: `initialize` / `tools/list` / aggregate `tools/call` on
  `127.0.0.1:0`; `405` on `GET`/`DELETE`; `403` on bad `Host` and disallowed
  `Origin`; `200` on allowed `Origin`; `415` / `413`; startup reject of
  `--host 0.0.0.0`; concurrent HTTP `adaptive_query` cannot overspend.
* Zero-leak: no holdout phrase, `case_id`, traceback, or `Mcp-Session-Id` on
  the HTTP socket or stderr.
* `pyright` strict; `ruff`; `pyproject.toml` / `uv.lock` untouched.

## Pros and Cons of the Options

### Stdlib ThreadPoolExecutor + ThreadingHTTPServer on loopback

* Good, because it matches NFR-02 and keeps one MCP core for stdio and HTTP.
* Good, because fail-closed bind plus Host/Origin gates close the obvious
  LAN / DNS-rebinding / CSRF paths without a framework.
* Bad, because Streamable HTTP coverage is the stateless JSON subset
  (no SSE GET stream, no sessions). That is intentional (SEP-3609).

### asyncio + ASGI framework

* Good, because protocol coverage and HTTP middleware would be richer.
* Bad, because it adds runtime dependencies and exception formatters that
  leak. Rejected by NFR-02 and the zero-leak rule.

### Unbounded workers + bind `0.0.0.0`

* Bad, because unbounded threads amplify subprocess fan-out, and a non-loopback
  bind would expose the holdout oracle to the network.

## More Information

Related: [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md),
[ADR 0003](0003-pydantic-domain-contracts-and-zero-leak.md),
[ADR 0007](0007-trusted-execution-boundary.md),
[ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md),
[ADR 0014](0014-zero-dep-artifact-importers-promptfoo-openai-ragas.md).
