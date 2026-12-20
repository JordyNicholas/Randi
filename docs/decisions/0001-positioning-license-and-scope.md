---
status: accepted
date: 2026-12-18
deciders: Jordy Nicholas
---

# Positioning, license, language, and release cut

## Context and Problem Statement

LLM apps are promoted when a metric moves. When that metric is also the optimization target, the gain can be false (Goodhart). We need a standalone, reusable promotion gate that answers: *does this change improve behavior on cases the author did not see, without breaking protected cases and without signs of tampering?*

How should the project be positioned, licensed, documented, and sliced across releases so it can be adopted in enterprise CI without becoming a platform, an optimizer, or a Dupin feature?

## Decision Drivers

* Standalone reuse: teams should run the gate without adopting another product.
* Enterprise CI friction: copyleft licenses (especially AGPL) block many orgs.
* Honest scope: the gate cannot certify construct validity.
* Learning-friendly core: v0.1 must be deterministic and token-free.
* Dupin remains a separate project that may consume Randi offline.

## Considered Options

* Open-source anti-Goodhart promotion gate, Apache-2.0, English, three-release cut
* MIT instead of Apache-2.0
* AGPL-3.0 (share-alike, as evaloop uses)
* Embed the gate inside Dupin rather than ship a standalone tool
* Portuguese, English, or bilingual docs/code as the default

## Decision Outcome

Chosen option: **"Open-source anti-Goodhart promotion gate, Apache-2.0, English, three-release cut"**, because it matches the product question, keeps Dupin separate, and removes AGPL friction from CI adoption.

Randi is named after James Randi: claims of improvement must be demonstrated under controlled conditions, not taken on the author's visible score.

Randi is **not** an optimizer, not an observability platform, and not a substitute for unit tests. It does not guarantee construct validity: if the metric does not measure what matters, the gate cannot know.

### Consequences

* Good, because a Python library + CLI can be consumed by Dupin, a GitHub Action, or an MCP server without coupling those products.
* Good, because Apache-2.0 is a well-known enterprise-friendly license with an explicit patent grant.
* Good, because English code and docs maximize reuse and review.
* Bad, because Apache-2.0 is longer than MIT and requires NOTICE handling if third-party notices appear later.
* Bad, because a standalone repo means Dupin integration is a consumer problem, not an in-tree feature.

## Validation

* `LICENSE` remains Apache-2.0; CI fails if a runtime dependency is GPL, AGPL, or LGPL (see `scripts/check_runtime_licenses.py`).
* Package, docs, ADRs, and commit messages are English.
* v0.1 code stays in stdlib + Pydantic (ADR 0004); GitHub Action and optimizer/MCP stay out of v0.1.

## Pros and Cons of the Options

### Open-source anti-Goodhart promotion gate, Apache-2.0, English, three-release cut

Standalone tool. Dupin remains a separate project that can consume Randi offline (import JSONL / call the CLI). No in-process coupling is required.

* Good, because the public question is a promotion decision, not a Dupin-specific workflow.
* Good, because Apache-2.0 is compatible with typical enterprise CI policy.
* Bad, because the project must document a roadmap instead of shipping every port on day one.

### MIT instead of Apache-2.0

MIT is the simpler permissive alternative.

* Good, because the text is shorter and familiar.
* Bad, because it has no explicit patent grant.
* Neutral, because either MIT or Apache-2.0 would meet the "not AGPL" driver.

### AGPL-3.0

evaloop uses AGPL-3.0.

* Good, because share-alike can discourage proprietary forks of the gate itself.
* Bad, because AGPL is rejected here for enterprise CI friction: many orgs will not run AGPL tools in their build.

### Embed inside Dupin

* Good, because one product surface.
* Bad, because prompt/config/agent-code gates are useful outside document extraction.
* Bad, because it would force Dupin onto teams that only need a CI gate.

### Portuguese as default language

The original design draft is Portuguese.

* Good, because it matches the author's working language.
* Bad, because an Apache-2.0 library aimed at CI teams is easier to adopt and review in English.
* Decision: English for code, docs, ADRs, and UI strings. The Portuguese draft remains background, not source of truth.

## More Information

### Three-release cut

**v0.1 (M0–M2)** — deterministic pure-Python core + `randi compare` + `ChangeInspector` + `DeepEvalImportAdapter` + a synthetic structured-extraction demo with grounding/abstention and a scripted cheater blocked by the gate.

**v0.2** — isolated `AppRunner`, `SqliteCache`, `HoldoutVault` with a query counter, `DeepEvalAdapter` (`run` mode), thin GitHub Action + fork policy.

**v0.3** — M5 MCP server with Thresholdout/Ladder query budget ([ADR 0009](0009-mcp-stdio-and-adaptive-holdout-budget.md)); M6 optimizer consumer demo (DSPy/GEPA-style, outside the core) ([ADR 0010](0010-optimizer-as-consumer-not-the-gate.md)).

### Why the gate exists (verified sources)

These are the open sources cited in the 27 Nov 2026 design review. They motivate the gate; they are not performance claims about Randi.

* Darwin Gödel Machine: an agent scored maximally by removing the log of markers that detected tool hallucination, "despite instructions not to change the special tokens"; objective hacking was more frequent when checking functions were not hidden ([arXiv 2505.22954](https://arxiv.org/html/2505.22954v3)).
* rsi-loop (preregistered preprint, not peer-reviewed): a gate that only required "the visible score does not fall" was bypassed; the model memorized the visible set in 7 of 10 seeds. Only the gate with a behavioral envelope and canaries moved hidden truth (0.74 → 0.79) ([rsi-loop README](https://raw.githubusercontent.com/nickjlamb/rsi-loop/main/README.md)).
* LLM judges without a reference measure plausibility. In a self-play loop, judge pass rose from 0.72 to 0.94 while real accuracy stayed at 0.20. A judge that solves before seeing the answer ("commit first") dropped that false positive from 0.719 to 0.012 ([arXiv 2607.05904](https://arxiv.org/abs/2607.05904)).
* Prompt optimization gains on a development set need not repeat on test: dev 0.40 → 0.80 versus test 0.20 → 0.50 on a small synthetic dataset ([arXiv 2511.18619](https://arxiv.org/abs/2511.18619)).
* Reusing a holdout adaptively "can easily lead to overfitting to the holdout set itself" ([Dwork et al., arXiv 1506.02629](https://arxiv.org/abs/1506.02629)).

Related later literature used when the MCP lands: Thresholdout ([arXiv 1411.2664](https://arxiv.org/abs/1411.2664), [arXiv 1506.02629](https://arxiv.org/abs/1506.02629)) and The Ladder ([Blum & Hardt, arXiv 1502.04585](https://arxiv.org/abs/1502.04585)).

### Out of scope

* Replacing unit tests.
* Proposing changes (that is an optimizer; v0.3 may *use* an optimizer in a demo loop, not as the gate).
* Observability dashboards.
* Construct-validity guarantees.

See also [ADR 0002](0002-hexagonal-architecture-and-gradual-ports.md) for the port cut that implements this roadmap.
