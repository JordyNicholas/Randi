# Performance: methodology, baseline, and measured optimizations

Randi remains **stdlib + `pydantic>=2.0`** at runtime. The harness in
`scripts/benchmark_randi.py` uses only `time.perf_counter`, `cProfile` /
`pstats`, and `tracemalloc`. It never prints holdout plaintext, HMAC keys,
or HMAC digests.

## `tracemalloc` caveat

`tracemalloc` measures **Python heap allocations only**. It does **not**
report total native/C RAM. Notably missing:

- `pydantic_core` (Rust) allocations
- SQLite C heap (WAL, page cache, `sqlite3` module internals)
- OpenSSL / hashlib native buffers
- OS file cache and subprocess RSS

Do not treat peak Python allocations as process RSS or a container memory
limit.

## Reproduction

Baseline was captured on unmodified `main` at
`6a7f407425521198cce3c92563eb86dbc78e5f52245274933d5f53ba1dfbe354`
(CPython 3.13.18) **before** any production edits. After timings use the
same machine, interpreter, and harness.

```bash
uv run python scripts/benchmark_randi.py
uv run python scripts/benchmark_randi.py --quick
uv run python scripts/benchmark_randi.py --json
uv run python scripts/calibrate_shingles.py
```

Each suite does **one untimed warmup call**, then `repeats` timed
`perf_counter` samples. The table reports **median / min / max** of those
timed samples (warmup is excluded). Fast and medium suites default to
`repeats >= 5`. Slow suites (bootstrap `n=3000`, SQLite 4/8 processes, MCP
subprocess, 20k×5 repeated lookups) stay at one timed repeat. `--quick`
sets every suite to one timed repeat for rapid local runs; do not publish
`--quick` numbers.

`cProfile` and `tracemalloc` run on **separate** passes so profiling
overhead is not mixed into the wall-time column. Absolute seconds are noisy
across hosts; use the before/after table on one machine.

`tracemalloc` remains **Python-heap only**. It does not report
`pydantic_core`, SQLite C, hashlib native RAM, or process RSS.

## Big O (data-justified)

| Change | Why | Complexity |
|---|---|---|
| MCP `_read_line` `search_from` (P7) | Baseline large-frame scan restarted `find` at 0 after every chunk | $O(N)$ vs $O(N^2 / C)$ |
| `VaultFingerprints.digest_set` cache (P8) | Repeated `matched_splits` rebuilt `frozenset` per call | $O(1)$ amortized vs $O(\|D\|)$ |
| `hmac.HMAC.copy()` in `unique_shingle_digests` (P8) | HMAC-SHA256 dominated fingerprint CPU | Same $O(S)$ hashes; cheaper key setup |
| ASCII fast path in `normalize_text` (P8) | Synthetic ASCII tokens skipped NFKC + invisible scan | Same $O(N)$; fewer Unicode passes |
| WAL pragma once (P9) | `PRAGMA journal_mode=WAL` on every open contended under load | Configure WAL iff not already WAL |
| Bootstrap inner loop | `cProfile` hotspot was `Random.randrange` | Precomputed per-case deltas; local `randrange`; **bit-identical** for fixed seeds |
| Calibration digest cache per `k` | HMAC work was repeated across the `min_hits` grid | Unique digests computed once per $k$ |

The `unique_shingle_digests` rows time `unique_shingle_digests(...)` (the
`hmac.HMAC.copy()` path), not a loop over `hmac_shingle_digest`. `--quick`
runs use one timed repeat and are not published.

Optimizations that did **not** preserve bit-identical bootstrap output were
rejected. Pinned references from unmodified `main`:

- `n=30`, `B=9999`, `seed=42`: delta `0.003333333333333332`, CI
  `[-0.008333333333333338, 0.015000000000000003]`
- `n=20`, `B=400`, `seed=42`: delta `0.004499999999999999`, CI
  `[-0.0060000000000000105, 0.018500000000000003]`

Shingle calibration defaults are unchanged: **`k=5`, `min_hits=1`**, FPR
**`0/64`**, TPR **`96/96`**.

## Before / after (historical `6a7f407`, CPython 3.13.18)

This table is the **PR #11 same-host comparison** captured on unmodified
`main` at
`6a7f407425521198cce3c92563eb86dbc78e5f52245274933d5f53ba1dfbe354`
**before** the warmup + `repeats >= 5` harness (PR #12). Each cell is a
**single-sample / median-of-few-repeats** wall time from that older
harness — not a min/median/max spread from the current protocol. It is a
historical snapshot; the numbers were **not** re-measured under the
current method and must not be mixed with `--quick` or warmup/spread
runs.

Current published methodology (see Reproduction): one untimed warmup per
suite, then `repeats >= 5` timed `perf_counter` samples for fast/medium
suites (slow suites stay at one timed repeat). The harness reports
median, min, and max of the timed samples. `--quick` is one timed repeat
and is not published.

Wall seconds below are that historical median/`perf_counter` value. Delta
is after − before (negative is faster).

| Suite | Scale | Before (s) | After (s) | Δ (s) |
|---|---|---:|---:|---:|
| `paired_percentile_bootstrap` | n=30, B=9999 | 0.068266 | 0.061804 | −0.0065 |
| `paired_percentile_bootstrap` | n=300, B=9999 | 0.782576 | 0.749721 | −0.033 |
| `paired_percentile_bootstrap` | n=3000, B=9999 | 7.529616 | 7.001746 | −0.528 |
| `normalize_text` | 1k tokens | 0.001245 | 0.000556 | −0.0007 |
| `normalize_text` | 5k tokens | 0.006850 | 0.002936 | −0.0039 |
| `normalize_text` | 20k tokens | 0.027151 | 0.013547 | −0.0136 |
| `unique_shingle_digests` | 1k tokens | 0.002252 | 0.001932 | −0.0003 |
| `unique_shingle_digests` | 5k tokens | 0.007892 | 0.007713 | −0.0002 |
| `unique_shingle_digests` | 20k tokens | 0.037090 | 0.036507 | −0.0006 |
| `matched_splits` | 1k tokens | 0.003024 | 0.002054 | −0.0010 |
| `matched_splits` | 5k tokens | 0.015282 | 0.009728 | −0.0056 |
| `matched_splits` | 20k tokens | 0.062491 | 0.038872 | −0.0236 |
| `matched_splits_repeated` | 1k × 50 lookups | 0.149630 | 0.094550 | −0.055 |
| `matched_splits_repeated` | 5k × 20 lookups | 0.303195 | 0.193117 | −0.110 |
| `matched_splits_repeated` | 20k × 5 lookups | 0.323066 | 0.201871 | −0.121 |
| workspace inspector | 10 files | 0.003132 | 0.001672 | −0.0015 |
| workspace inspector | 100 files | 0.003413 | 0.003103 | −0.0003 |
| workspace inspector | 1000 files | 0.027556 | 0.027767 | +0.0002 |
| SQLite budget contention | 1 process | 0.061328 | 0.029314 | −0.032 |
| SQLite budget contention | 4 processes | 0.025526 | 0.022334 | −0.003 |
| SQLite budget contention | 8 processes | 0.038623 | 0.034160 | −0.004 |
| MCP round-trip | small | 0.208178 | 0.216528 | +0.008 |
| MCP round-trip | ~60 KiB request | 0.200488 | 0.187207 | −0.013 |
| MCP `_read_line` | 1 MiB frame | 0.031149 | 0.026332 | −0.005 |
| CLI `--help` | cold subprocess | 0.188796 | 0.182060 | −0.007 |
| CLI `--help` | in-process | 0.004209 | 0.003366 | −0.0008 |
| shingle calibration sweep | k=3..8, min_hits=1..3 | 0.392037 | 0.101504 | −0.291 |

MCP small-frame round-trip and the 1000-file inspector sit inside run-to-run
noise (subprocess spawn / filesystem). They were **not** used to justify
further micro-optimizations.

Peak Python allocations did not regress in a way that suggests a leak.
Bootstrap `n=3000` peak rose slightly (494008 → 592100 bytes) because the
inner loop now materializes a per-case delta list of length `n`; that is
$O(n)$ Python heap, not $O(nB)$.

## `cProfile` hotspots (after)

Harness wrappers are omitted. Ranked by cumulative time on the after pass:

| Suite | Top production hotspot |
|---|---|
| bootstrap n=3000 | `randi.domain.stats.paired_percentile_bootstrap` (RNG still dominates) |
| `unique_shingle_digests` 20k | `hmac_shingle_digest` / HMAC-SHA256 |
| `matched_splits` / repeated | `matched_splits` (digest set lookup) |
| MCP 1 MiB frame | `StdioMcpClient._read_line` |
| calibration sweep | `run_calibration` |

On unmodified `main`, bootstrap n=3000 spent most of its time in
`random.Random.randrange` (~300k calls for n=30, ~30M for n=3000). That
justified keeping the RNG sequence identical while shrinking per-sample
Python work (precomputed deltas, local `randrange` / `list.append`).

## What we did not optimize

- Replacing `random.Random` with a faster generator (would break seeded
  determinism).
- Native/C extensions or new runtime dependencies.
- Claiming `tracemalloc` peaks as RSS.

## Security and QA follow-ups in the same change

Profiling does not replace fail-closed behavior. The same PR hardens:

- `read_text_limited`: `O_NONBLOCK` + `S_ISREG` + looped bounded read (TOCTOU / FIFO / short reads); symlinks are followed on purpose
- Invisible token splitters: `Cf` plus `U+034F`, `U+FE00`–`U+FE0F`, and `U+E0100`–`U+E01EF`
- `RecursionError` on `json.loads` mapped to content-free contract errors
- Strict `int` for `min_hits` / `shingle_size` (reject `bool`, `"5"`, `5.0`)
- MCP client pipe close; WAL held open in crash tests; SIGKILL barrier file
- `HYPOTHESIS_PROFILE` env override as documented in [qa.md](qa.md)
