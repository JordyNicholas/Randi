"""Hypothesis RuleBasedStateMachine tests for budget, vault, ladder, MCP."""

from __future__ import annotations

import json
import shutil
import tempfile
from io import BytesIO
from pathlib import Path

from hypothesis import assume, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from tests.mcp_support import initialize_request, object_dict, tool_call
from tests.qa.support import mapping_has_forbidden_key, mcp_server
from tests.run_support import write_vault

from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.application.adaptive_query import submit_adaptive_query
from randi.domain.adaptive import LadderParams, MechanismKind, ThresholdoutParams
from randi.domain.errors import QueryBudgetExceeded
from randi.domain.noise import SeededNoise
from randi.domain.sanitize import FORBIDDEN_RESPONSE_KEYS


class BudgetLedgerMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._dir = Path(tempfile.mkdtemp(prefix="randi-budget-"))
        self.max_budget = 6
        self.ledger = SqliteBudgetLedger(
            self._dir / "budget.sqlite",
            max_budget=self.max_budget,
            mechanism=MechanismKind.THRESHOLDOUT,
        )
        self.params = ThresholdoutParams(threshold=0.0, sigma=0.0)
        self.noise = SeededNoise(seed=1)
        self.gamma: float | None = None

    def teardown(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    @rule()
    def consume(self) -> None:
        snap = self.ledger.snapshot()
        try:
            submit_adaptive_query(
                ledger=self.ledger,
                visible_score=0.99,
                holdout_score=0.01,
                thresholdout=self.params,
                ladder=None,
                noise=self.noise,
            )
        except QueryBudgetExceeded:
            assert snap.remaining == 0
            return
        after = self.ledger.snapshot()
        assert after.remaining == snap.remaining - 1
        assert after.consumed == snap.consumed + 1
        if self.gamma is None:
            self.gamma = after.threshold_gamma
        else:
            # Consuming a holdout query resamples gamma; it remains finite.
            assert after.threshold_gamma is not None

    @invariant()
    def conservation(self) -> None:
        snap = self.ledger.snapshot()
        assert snap.remaining + snap.consumed == snap.max_budget
        assert snap.remaining >= 0
        assert snap.consumed >= 0
        assert snap.remaining <= self.max_budget

    @invariant()
    def fail_closed_when_empty(self) -> None:
        snap = self.ledger.snapshot()
        if snap.remaining > 0:
            return
        try:
            submit_adaptive_query(
                ledger=self.ledger,
                visible_score=0.5,
                holdout_score=0.5,
                thresholdout=self.params,
                ladder=None,
                noise=self.noise,
            )
        except QueryBudgetExceeded:
            return
        raise AssertionError("expected QueryBudgetExceeded")


class HoldoutVaultMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._dir = Path(tempfile.mkdtemp(prefix="randi-vault-"))
        self.max_queries = 5
        write_vault(self._dir / "vault.jsonl", 2)
        self.vault = JsonlHoldoutVault(
            self._dir / "vault.jsonl",
            self._dir / "state.sqlite",
            max_queries=self.max_queries,
        )
        self.count = 0

    def teardown(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    @rule()
    def consume(self) -> None:
        try:
            value = self.vault.consume_query()
        except QueryBudgetExceeded:
            assert self.count >= self.max_queries
            assert self.vault.query_count() == self.max_queries
            return
        self.count += 1
        assert value == self.count
        assert self.vault.query_count() == self.count
        assert self.count <= self.max_queries

    @invariant()
    def never_exceeds_cap(self) -> None:
        assert self.vault.query_count() <= self.max_queries
        assert self.vault.query_count() == self.count


class LadderRBestMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._dir = Path(tempfile.mkdtemp(prefix="randi-ladder-"))
        self.ledger = SqliteBudgetLedger(
            self._dir / "budget.sqlite",
            max_budget=8,
            mechanism=MechanismKind.LADDER,
        )
        self.params = LadderParams(eta=0.05)
        self.prev_r_best: float | None = None

    def teardown(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    @rule(score=st.floats(0.0, 1.0, allow_nan=False, allow_infinity=False))
    def query(self, score: float) -> None:
        try:
            submit_adaptive_query(
                ledger=self.ledger,
                visible_score=score,
                holdout_score=score,
                thresholdout=None,
                ladder=self.params,
                noise=SeededNoise(seed=3),
            )
        except QueryBudgetExceeded:
            snap = self.ledger.snapshot()
            assert snap.remaining == 0 or snap.r_best is not None
            return
        snap = self.ledger.snapshot()
        if self.prev_r_best is not None and snap.r_best is not None:
            assert snap.r_best + 1e-12 >= self.prev_r_best
        if snap.r_best is not None:
            self.prev_r_best = snap.r_best

    @invariant()
    def r_best_never_decreases(self) -> None:
        snap = self.ledger.snapshot()
        if self.prev_r_best is not None and snap.r_best is not None:
            assert snap.r_best + 1e-12 >= self.prev_r_best


class McpSessionMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self._dir = Path(tempfile.mkdtemp(prefix="randi-mcp-"))
        self.server = mcp_server(self._dir, max_budget=4)
        self.raw_out = bytearray()
        self.next_id = 1

    def teardown(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    def _send(self, payload: dict[str, object] | bytes) -> None:
        stdin = BytesIO()
        if isinstance(payload, bytes):
            stdin.write(payload if payload.endswith(b"\n") else payload + b"\n")
        else:
            stdin.write((json.dumps(payload, ensure_ascii=True) + "\n").encode("utf-8"))
        stdin.seek(0)
        stdout = BytesIO()
        self.server.serve(stdin, stdout)
        self.raw_out.extend(stdout.getvalue())

    @rule()
    def initialize(self) -> None:
        req = initialize_request()
        req["id"] = self.next_id
        self.next_id += 1
        self._send(req)

    @rule()
    def ping(self) -> None:
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": "ping"})
        self.next_id += 1

    @rule()
    def tools_list(self) -> None:
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": "tools/list"})
        self.next_id += 1

    @rule(score=st.floats(-2.0, 2.0, allow_nan=False, allow_infinity=False))
    def adaptive(self, score: float) -> None:
        self._send(tool_call(self.next_id, "adaptive_query", {"visible_score": score}))
        self.next_id += 1

    @rule()
    def budget_status(self) -> None:
        self._send(tool_call(self.next_id, "budget_status"))
        self.next_id += 1

    @rule()
    def gate_summary(self) -> None:
        self._send(tool_call(self.next_id, "gate_summary"))
        self.next_id += 1

    @rule()
    def unknown_method(self) -> None:
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": "no/such"})
        self.next_id += 1

    @rule()
    def notification(self) -> None:
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    @rule(raw=st.binary(max_size=64))
    def garbage(self, raw: bytes) -> None:
        assume(b"\n" not in raw)
        self._send(raw if raw else b"{")

    @invariant()
    def stdout_is_json_without_forbidden_keys(self) -> None:
        text = self.raw_out.decode("utf-8", errors="replace")
        assert "Traceback" not in text
        for line in text.splitlines():
            parsed: object = json.loads(line)
            body = object_dict(parsed)
            assert "jsonrpc" in body
            assert not mapping_has_forbidden_key(body)
            blob = json.dumps(body)
            for key in FORBIDDEN_RESPONSE_KEYS:
                assert f'"{key}"' not in blob.lower() or key in {
                    "stdout",
                    "stderr",
                }


TestBudgetLedger = BudgetLedgerMachine.TestCase
TestHoldoutVault = HoldoutVaultMachine.TestCase
TestLadderRBest = LadderRBestMachine.TestCase
TestMcpSession = McpSessionMachine.TestCase

TestBudgetLedger.settings = settings(max_examples=30, stateful_step_count=20)
TestHoldoutVault.settings = settings(max_examples=30, stateful_step_count=20)
TestLadderRBest.settings = settings(max_examples=25, stateful_step_count=15)
TestMcpSession.settings = settings(max_examples=20, stateful_step_count=12)
