"""Deterministic JSON serialization of GateReport."""

from __future__ import annotations

import json

from randi.domain.models import GateReport


class JsonReporter:
    def render(self, report: GateReport) -> str:
        payload = report.model_dump(mode="json")
        return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
