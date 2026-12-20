"""pytest-bdd steps for invalid VaultFingerprints min_hits (PR #8 P5)."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when

from randi.domain.errors import ContractError
from randi.domain.fingerprints import VaultFingerprints

scenarios("fingerprint_min_hits.feature")

KEY = "demo-randi-hmac-key-not-for-production"
HOLDOUT_TEXT = "zxqv holdout ledger nonce w7k2m9 pylor token"
VISIBLE_TEXT = "zxqv visible sample nonce a1b2c3 meadow token"


@dataclass
class World:
    tmp: Path
    source: Path | None = None
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    json_validate_error: str | None = None
    json_load_error: str | None = None
    leaky_load_error: str | None = None


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp=tmp_path)


@given("a synthetic fingerprint source JSONL")
def fingerprint_source(world: World) -> None:
    source = world.tmp / "phrases.jsonl"
    source.write_text(
        json.dumps({"split": "holdout", "text": HOLDOUT_TEXT})
        + "\n"
        + json.dumps({"split": "visible", "text": VISIBLE_TEXT})
        + "\n",
        encoding="utf-8",
    )
    world.source = source


@when(parsers.parse('the operator runs randi fingerprint with min-hits "{value}"'))
def run_fingerprint_cli(world: World, value: str) -> None:
    assert world.source is not None
    dest = world.tmp / "out.json"
    env = os.environ.copy()
    env["RANDI_HMAC_KEY"] = KEY
    completed = subprocess.run(
        [
            "randi",
            "fingerprint",
            "--input",
            str(world.source),
            "--output",
            str(dest),
            "--hmac-key-env",
            "RANDI_HMAC_KEY",
            "--min-hits",
            value,
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    world.returncode = completed.returncode
    world.stdout = completed.stdout
    world.stderr = completed.stderr


@when(parsers.parse("vault fingerprints JSON is loaded with min_hits {raw}"))
def load_min_hits_json(world: World, raw: str) -> None:
    schema_only = (
        '{"schema_version":1,"shingle_size":5,"min_hits":'
        + raw
        + ',"split_digests":{"holdout":[],"canary":[],"visible":[]}}'
    )
    leaky = schema_only[:-1] + ',"text":' + json.dumps(HOLDOUT_TEXT) + "}"
    dest = world.tmp / "fps.json"
    dest.write_text(schema_only, encoding="utf-8")
    leaky_path = world.tmp / "fps-leaky.json"
    leaky_path.write_text(leaky, encoding="utf-8")
    try:
        VaultFingerprints.model_validate_json(schema_only)
        world.json_validate_error = ""
    except (ValidationError, ContractError, ValueError) as exc:
        world.json_validate_error = str(exc)
    try:
        VaultFingerprints.load(dest)
        world.json_load_error = ""
    except (ValidationError, ContractError, ValueError) as exc:
        world.json_load_error = str(exc)
    try:
        VaultFingerprints.load(leaky_path)
        world.leaky_load_error = ""
    except (ValidationError, ContractError, ValueError) as exc:
        world.leaky_load_error = str(exc)


@then("the fingerprint command exits 2")
def cli_exit_two(world: World) -> None:
    assert world.returncode == 2


@then("fingerprint CLI output contains no traceback")
def cli_no_traceback(world: World) -> None:
    combined = world.stdout + world.stderr
    assert "Traceback" not in combined


@then("fingerprint CLI output contains no holdout plaintext")
def cli_no_holdout(world: World) -> None:
    combined = world.stdout + world.stderr
    assert HOLDOUT_TEXT not in combined
    assert KEY not in combined


@then("fingerprints JSON load fails closed")
def json_fail_closed(world: World) -> None:
    assert world.json_validate_error, "model_validate_json must fail independently"
    assert world.json_load_error, "VaultFingerprints.load must fail independently"
    assert "Traceback" not in world.json_validate_error
    assert "Traceback" not in world.json_load_error


@then("the JSON load error contains no holdout plaintext")
def json_no_holdout(world: World) -> None:
    assert world.json_validate_error is not None
    assert world.json_load_error is not None
    assert world.leaky_load_error, "leaky document must fail closed"
    combined = (
        world.json_validate_error + world.json_load_error + world.leaky_load_error
    )
    assert HOLDOUT_TEXT not in combined
    assert KEY not in combined
