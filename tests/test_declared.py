"""R21: declared coverage. The fixtures cover the rule; here what they leave open."""

import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from ois_tools import validate
from ois_tools.declared import agrees

FIXTURES = Path(__file__).parent / "fixtures" / "valid"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def r21(document: object) -> list[tuple[str, str, str]]:
    return [
        (str(r.level), r.path, r.message) for r in validate(document).reports if r.rule == "R21"
    ]


@pytest.mark.parametrize(
    ("declared", "computed", "expected"),
    [
        (0.33, Fraction(1, 3), True),
        (0.3333, Fraction(1, 3), True),
        (0.3, Fraction(1, 3), False),  # counts as 0.30
        (0.34, Fraction(1, 3), False),
        (0.37, Fraction(3, 8), True),  # a tie agrees both ways
        (0.38, Fraction(3, 8), True),
        (0.36, Fraction(3, 8), False),
        (0.66667, Fraction(2, 3), True),  # more than four places count as four
        (0.6666, Fraction(2, 3), False),
        (1, Fraction(1), True),
        (1.0, Fraction(3, 5), False),
        (1e-05, Fraction(0), True),
        (0.0001, Fraction(0), False),
        (True, Fraction(1), False),
        ("0.5", Fraction(1, 2), False),
        (float("nan"), Fraction(1, 2), False),
        (float("inf"), Fraction(1, 2), False),
        (0.0, None, False),  # no criterion in scope
    ],
)
def test_agreement(declared: object, computed: Fraction | None, expected: bool) -> None:
    assert agrees(declared, computed) is expected


def test_a_value_that_differs_is_reported_with_the_computed_one() -> None:
    passport = load("passport-coverage-per-intent.json")
    passport["predicate"]["assessments"][1]["value"] = 0.9
    subject = passport["predicate"]["assessments"][1]["subject"]
    assert r21(passport) == [
        (
            "violation",
            "$.predicate.assessments[1].value",
            f"declared intentCoverage 0.9 of {subject}, computed 0.5",
        )
    ]


def test_nothing_is_compared_while_a_listed_bundle_is_not_at_hand() -> None:
    passport = load("passport.json")
    passport["predicate"]["bundles"] = [
        {"location": "https://ois.acme.example/bundles/B-1", "digest": {"sha256": "ab" * 32}}
    ]
    entry = passport["predicate"]["assessments"][0]
    entry["value"] = 0.9
    [(level, path, message)] = r21(passport)
    assert (level, path) == ("info", "$.predicate.assessments[0]")
    assert "https://ois.acme.example/bundles/B-1" in message
    entry["name"] = "coverage"  # a fault of the entry itself is a violation all the same
    assert [level for level, _, _ in r21(passport)] == ["violation"]


def test_evidence_for_a_version_beyond_any_number_does_not_stop_the_validator() -> None:
    passport = load("passport.json")
    evidence = next(r for r in passport["predicate"]["records"] if r["type"] == "evidence")
    evidence["criterion"] = f"https://ois.acme.example/intents/INT-142@{'9' * 5000}#AC-2"
    assert [level for level, _, _ in r21(passport)] == ["violation"]  # nothing is covered
