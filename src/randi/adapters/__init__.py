"""Adapters that implement ports.

I/O stays here. DeepEval is imported as serialized JSON only — the `deepeval`
package is not a runtime dependency. SQLite and subprocess stay in this package.
"""

from randi.adapters.deepeval_import import DeepEvalImportAdapter
from randi.adapters.deepeval_run import DeepEvalRunAdapter
from randi.adapters.github_reporter import GitHubReporter
from randi.adapters.holdout_vault import JsonlHoldoutVault
from randi.adapters.inspector import DiffInspector
from randi.adapters.json_reporter import JsonReporter
from randi.adapters.json_scorer import CallableScorer, JsonExactScorer
from randi.adapters.jsonl import JsonlSource
from randi.adapters.markdown import MarkdownReporter
from randi.adapters.mcp_stdio import McpStdioServer
from randi.adapters.sqlite_budget import SqliteBudgetLedger
from randi.adapters.sqlite_cache import NullCache, SqliteCache
from randi.adapters.subprocess_runner import SubprocessAppRunner

__all__ = [
    "CallableScorer",
    "DeepEvalImportAdapter",
    "DeepEvalRunAdapter",
    "DiffInspector",
    "GitHubReporter",
    "JsonExactScorer",
    "JsonReporter",
    "JsonlHoldoutVault",
    "JsonlSource",
    "MarkdownReporter",
    "McpStdioServer",
    "NullCache",
    "SqliteBudgetLedger",
    "SqliteCache",
    "SubprocessAppRunner",
]
