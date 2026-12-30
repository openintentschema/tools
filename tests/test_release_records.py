"""The records of the project itself: `.ois/` conforms, and its intent covers what the validator
implements."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from test_fixtures import IMPLEMENTED

from ois_tools import records, validate
from ois_tools.authoring import files, load
from ois_tools.passports import collect, latest_approved

ROOT = Path(__file__).parent.parent


def committed() -> list[dict[str, Any]]:
    return collect(load(path) for path in files([ROOT / ".ois"]))


def test_the_committed_records_conform() -> None:
    bundle = records.bundle(
        committed(), created_at=datetime.now(UTC), id="https://ois.acme.example/bundles/committed"
    )
    assert validate(bundle).reports == []


def test_the_intent_has_a_criterion_for_each_rule_the_validator_implements() -> None:
    [latest] = latest_approved(committed())
    [intent] = [r for r in committed() if records.reference(r) == latest]
    core = {rule for rule in IMPLEMENTED if "/" not in rule}  # without the profiles
    assert {c["key"] for c in intent["criteria"]} == core | {"valid"}


def test_the_approver_is_a_pseudonym_without_identity() -> None:
    [human] = [r for r in committed() if r.get("kind") == "human"]
    assert human["name"] == "maintainer-7d31"
    assert "identity" not in human
