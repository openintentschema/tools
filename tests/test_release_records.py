"""The records of the project itself: `.ois/` conforms, and its intent covers what the validator
implements."""

import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from test_fixtures import IMPLEMENTED

from ois_tools import records, validate
from ois_tools.authoring import files, load
from ois_tools.passports import collect, latest_approved

ROOT = Path(__file__).parent.parent
SETTINGS: dict[str, Any] = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "tool"
].get("release-passport", {})


def committed() -> list[dict[str, Any]]:
    return collect(load(path) for path in files([ROOT / ".ois"]))


def test_the_committed_records_conform() -> None:
    bundle = records.bundle(
        committed(), created_at=datetime.now(UTC), id="https://ois.acme.example/bundles/committed"
    )
    assert validate(bundle).reports == []


def test_the_intent_has_a_criterion_for_each_rule_the_validator_implements() -> None:
    [intent] = [r for r in committed() if r["type"] == "intent"]
    core = {rule for rule in IMPLEMENTED if "/" not in rule}  # without the profiles
    assert {c["key"] for c in intent["criteria"]} == core | {"valid"}
    assert latest_approved(committed()) == [f"{intent['id']}@{intent['version']}"]


def test_producer_and_models_are_committed_actors() -> None:
    kinds = {records.reference(r): r["kind"] for r in committed() if r["type"] == "actor"}
    assert kinds[SETTINGS["producer"]] == "agent"
    assert [kinds[model] for model in SETTINGS["models"]] == ["model", "model"]
    assert SETTINGS["authorship"]


def test_the_approver_is_a_pseudonym_without_identity() -> None:
    [human] = [r for r in committed() if r.get("kind") == "human"]
    assert human["name"] == "maintainer-7d31"
    assert "identity" not in human
