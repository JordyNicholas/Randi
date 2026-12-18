"""Adapters that implement v0.1 ports.

I/O stays here. DeepEval is imported as serialized JSON only — the `deepeval`
package is not a runtime dependency.
"""

from randi.adapters.deepeval_import import DeepEvalImportAdapter
from randi.adapters.inspector import DiffInspector
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.jsonl import JsonlSource
from randi.adapters.markdown import MarkdownReporter

__all__ = [
    "DeepEvalImportAdapter",
    "DiffInspector",
    "JsonReporter",
    "JsonlSource",
    "MarkdownReporter",
]
