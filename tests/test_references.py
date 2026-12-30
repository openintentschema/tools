import json
from pathlib import Path
from typing import Any

from ois_tools import Level, validate

FIXTURES = Path(__file__).parent / "fixtures"


def load(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


def r10(document: object) -> list[tuple[str, str]]:
    return [(r.path, r.message) for r in validate(document).reports if r.rule == "R10"]


def test_unresolved_reference_points_at_the_field() -> None:
    bundle = load("valid/bundle.json")
    index = next(i for i, r in enumerate(bundle["records"]) if r["type"] == "evidence")
    bundle["records"][index]["inputs"].append("https://ois.acme.example/artifacts/ART-999")
    [(path, message)] = r10(bundle)
    assert path == f"$.records[{index}].inputs[1]"
    assert "ART-999" in message


def test_conflict_names_both_records() -> None:
    [(path, message)] = r10(load("invalid/R10/conflicting-records.json"))
    assert path == "$.records[13]"
    assert "$.records[12]" in message


def test_passport_level_references_are_resolved() -> None:
    passport = load("valid/passport.json")
    passport["predicate"]["issuedBy"] = "https://ois.acme.example/actors/passport-issuer@2.0"
    assert [path for path, _ in r10(passport)] == ["$.predicate.issuedBy"]


def test_single_record_is_not_checked_for_resolution() -> None:
    assert r10(load("valid/finding.json")) == []


def test_r10_is_a_violation() -> None:
    [report] = [
        r
        for r in validate(load("invalid/R10/unresolved-reference.json")).reports
        if r.rule == "R10"
    ]
    assert report.level is Level.VIOLATION


def test_a_restated_criterion_is_a_reference() -> None:
    bundle = load("valid/restated-context.json")
    index, intent = next(
        (i, r)
        for i, r in enumerate(bundle["records"])
        if r["type"] == "intent" and r["version"] == 2
    )
    intent["criteria"][1]["restates"] = "https://ois.acme.example/intents/INT-999@1#AC-2"
    assert [path for path, _ in r10(bundle)] == [f"$.records[{index}].criteria[1].restates"]


def test_the_subject_of_a_measurement_is_a_reference() -> None:
    bundle = load("valid/bundle.json")
    missing = {"name": "x", "value": 1, "subject": "https://ois.acme.example/artifacts/ART-999"}
    expected = []
    for index, record in enumerate(bundle["records"]):
        name = {"evidence": "measures", "decision": "assessments"}.get(record["type"])
        if name is not None:
            record[name] = [{"name": "y", "value": 1}, missing]
            expected.append(f"$.records[{index}].{name}[1].subject")
    assert len(expected) >= 2
    assert [path for path, _ in r10(bundle)] == expected
