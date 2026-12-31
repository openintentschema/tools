import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ois_tools import digests
from ois_tools.coverage import (
    METHOD,
    Coverage,
    CoverageError,
    coverage,
    passport_coverage,
    window_seconds,
)
from ois_tools.coverage_cli import main
from ois_tools.intents import approve, next_version
from ois_tools.passport_cli import main as passport_main
from ois_tools.passports import Release, build, collect

FIXTURES = Path(__file__).parent / "fixtures" / "valid"
NS = "https://ois.acme.example"
INTENT = f"{NS}/intents/INT-142@1"
BUILD = f"{NS}/artifacts/ART-305"
CODE = f"{NS}/artifacts/ART-302"
EVIDENCE = f"{NS}/evidence/EV-9021"

Record = dict[str, Any]


def passport() -> Record:
    loaded: Record = json.loads((FIXTURES / "passport.json").read_text(encoding="utf-8"))
    return loaded


def records() -> list[Record]:
    found: list[Record] = passport()["predicate"]["records"]
    return found


def by_id(items: list[Record], record_id: str) -> Record:
    return next(r for r in items if r["id"] == record_id)


def values(items: list[Record], **options: Any) -> dict[str, float]:
    fields: dict[str, Any] = {"subject": BUILD, "intents": [INTENT]} | options
    result = coverage(items, **fields)
    return {m["name"]: m["value"] for m in result.measurements()}


def reasons(items: list[Record], key: str, **options: Any) -> list[str]:
    fields: dict[str, Any] = {"subject": BUILD, "intents": [INTENT]} | options
    result = coverage(items, **fields)
    criterion = next(c for c in result.criteria if c.reference.endswith(f"#{key}"))
    return [why for _, why in criterion.reasons]


SCOPE = [f"{INTENT}#AC-1", f"{INTENT}#AC-2"]


# --- the worked example of the specification (Appendix A.2) ------------------------------------


def test_the_worked_example_has_coverage_one_half() -> None:
    result = passport_coverage(passport())
    assert [c.reference for c in result.criteria] == SCOPE
    assert [c.counted for c in result.criteria] == [(), (EVIDENCE,)]
    assert result.measurements()[0] == {"name": "intentCoverage", "value": 0.5, "method": METHOD}


def test_the_variants_of_the_worked_example() -> None:
    assert values(records(), scope=SCOPE) == {
        "intentCoverage": 0.5,
        # the passport is unsigned, so every context is self-declared (R12)
        "intentCoverageAttested": 0.0,
        "intentCoverageWeighted": 0.5,  # AC-1 and AC-2 are both high
        # the QE agent runs on another provider's model than the developer agent
        "intentCoverageDiverse": 0.5,
    }


def test_without_scope_every_criterion_of_the_intent_counts() -> None:
    measured = values(records())
    assert measured["intentCoverage"] == pytest.approx(1 / 3, abs=1e-4)
    assert measured["intentCoverage"] == 0.3333
    # AC-1 high 3, AC-2 high 3, NFR-1 medium 2: 3 of 8
    assert measured["intentCoverageWeighted"] == 0.375


def test_a_narrower_scope() -> None:
    assert values(records(), scope=[f"{INTENT}#AC-2"])["intentCoverage"] == 1.0


def test_no_criteria_in_scope_gives_no_measurement() -> None:
    other = f"{NS}/intents/INT-999@1#AC-1"
    assert coverage(records(), subject=BUILD, intents=[INTENT], scope=[other]).measurements() == []


# --- counted evidence ---------------------------------------------------------------------------


def changed_evidence(**fields: Any) -> list[Record]:
    items = copy.deepcopy(records())
    by_id(items, EVIDENCE).update(fields)
    return items


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"result": "fail"}, "result is fail"),
        ({"derivedFrom": "implementation"}, "derivedFrom is implementation"),
        ({"subject": f"{NS}/artifacts/ART-301"}, "neither the release subject nor"),
        ({"observedAt": "2026-10-18T16:40:00Z"}, "not after its subject was created"),
    ],
)
def test_evidence_that_does_not_count(fields: Record, reason: str) -> None:
    items = changed_evidence(**fields)
    assert values(items, scope=SCOPE)["intentCoverage"] == 0.0
    assert any(reason in why for why in reasons(items, "AC-2", scope=SCOPE))


def test_evidence_without_subject_does_not_count() -> None:
    items = copy.deepcopy(records())
    del by_id(items, EVIDENCE)["subject"]
    assert reasons(items, "AC-2") == ["no subject"]


def test_evidence_for_the_build_itself_counts_once_the_build_exists() -> None:
    before = changed_evidence(subject=BUILD)  # observed 14:31, the build was created at 16:10
    assert values(before, scope=SCOPE)["intentCoverage"] == 0.0
    after = changed_evidence(subject=BUILD, observedAt="2026-10-20T16:30:00Z")
    assert values(after, scope=SCOPE)["intentCoverage"] == 0.5


def test_revoked_evidence_does_not_count() -> None:
    items = copy.deepcopy(records())
    items.append(
        {
            "ois": "0.3",
            "type": "decision",
            "id": f"{NS}/decisions/DEC-90",
            "createdAt": "2026-10-21T08:00:00Z",
            "gate": "evidence-revocation",
            "subject": EVIDENCE,
            "outcome": "rejected",
            "decidedBy": f"{NS}/actors/qe-2c9d",
            "decidedAt": "2026-10-21T08:00:00Z",
            "rationale": "flaky",
        }
    )
    assert values(items, scope=SCOPE)["intentCoverage"] == 0.0
    assert reasons(items, "AC-2") == [f"revoked by {NS}/decisions/DEC-90"]


def test_a_criterion_without_evidence_has_no_reasons() -> None:
    assert reasons(records(), "AC-1") == []


# --- targets -------------------------------------------------------------------------------------


def nfr_evidence(measures: list[Record]) -> list[Record]:
    items = copy.deepcopy(records())
    nfr = copy.deepcopy(by_id(items, EVIDENCE))
    nfr |= {"id": f"{NS}/evidence/EV-9030", "criterion": f"{INTENT}#NFR-1", "measures": measures}
    items.append(nfr)
    return items


@pytest.mark.parametrize(
    ("measures", "covered"),
    [
        ([{"name": "responseTimeP95", "value": 420, "unit": "ms"}], True),
        ([{"name": "responseTimeP95", "value": 500, "unit": "ms"}], True),  # lte
        ([{"name": "responseTimeP95", "value": 501, "unit": "ms"}], False),
        ([{"name": "responseTimeP50", "value": 100, "unit": "ms"}], False),
        ([{"name": "responseTimeP95", "value": "fast"}], False),
        ([], False),
    ],
)
def test_a_target_must_be_met(measures: list[Record], covered: bool) -> None:
    result = coverage(nfr_evidence(measures), subject=BUILD, intents=[INTENT])
    nfr = next(c for c in result.criteria if c.reference.endswith("#NFR-1"))
    assert nfr.covered is covered
    if not covered:
        assert "responseTimeP95 lte 500" in nfr.reasons[0][1]


CONDITIONS = {"statistic": "p95", "window": "PT10M", "environment": "production"}
MEASURE = {"name": "responseTimeP95", "value": 420, "unit": "ms"}


def conditional(target: Record, measure: Record, environment: str | None) -> Coverage:
    """Evidence for NFR-1 whose target states the given conditions."""
    items = nfr_evidence([MEASURE | measure])
    intent = next(r for r in items if r["type"] == "intent")
    nfr = next(c for c in intent["criteria"] if c["key"] == "NFR-1")
    nfr["target"] |= target
    if environment is not None:
        by_id(items, f"{NS}/evidence/EV-9030")["environment"] = environment
    return coverage(items, subject=BUILD, intents=[INTENT])


@pytest.mark.parametrize(
    ("measure", "environment", "covered"),
    [
        ({"statistic": "p95", "window": "PT10M"}, "production", True),
        ({"statistic": "p95", "window": "PT15M"}, "production", True),  # a longer window
        ({"statistic": "p95", "window": "PT600S"}, "production", True),  # the same length
        ({"statistic": "p95", "window": "P1D"}, "production", True),
        ({"statistic": "p95", "window": "P1W"}, "production", True),
        ({"statistic": "p95", "window": "PT9M59S"}, "production", False),
        ({"statistic": "p99", "window": "PT10M"}, "production", False),
        ({"window": "PT10M"}, "production", False),  # no statistic stated
        ({"statistic": "p95"}, "production", False),  # no window stated
        ({"statistic": "p95", "window": "PT10M"}, "staging", False),
        ({"statistic": "p95", "window": "PT10M"}, None, False),  # no environment stated
    ],
)
def test_the_conditions_of_a_target_must_hold(
    measure: Record, environment: str | None, covered: bool
) -> None:
    result = conditional(CONDITIONS, measure, environment)
    nfr = next(c for c in result.criteria if c.reference.endswith("#NFR-1"))
    assert nfr.covered is covered
    if not covered:
        expected = "no measure responseTimeP95 p95 lte 500 over PT10M or longer in production"
        assert nfr.reasons[0][1] == expected


def test_a_target_without_conditions_accepts_any_measure_of_its_name() -> None:
    result = conditional({}, {"statistic": "p50", "window": "PT1S"}, "staging")
    assert next(c for c in result.criteria if c.reference.endswith("#NFR-1")).covered


@pytest.mark.parametrize(
    ("window", "seconds"),
    [("PT30S", 30), ("PT10M", 600), ("PT1H30M", 5400), ("P1D", 86400), ("P1DT12H", 129600),
     ("P2W", 1209600), ("P0D", 0)],
)  # fmt: skip
def test_the_length_of_a_window(window: str, seconds: int) -> None:
    assert window_seconds(window) == seconds


# --- stale evidence (section 6.3) ---------------------------------------------------------------


def second_version(change_ac2: bool) -> list[Record]:
    items = copy.deepcopy(records())
    first = next(r for r in items if r["type"] == "intent")
    draft = next_version(first, created_at=datetime(2026, 10, 19, tzinfo=UTC))
    if change_ac2:
        criterion = next(c for c in draft["criteria"] if c["key"] == "AC-2")
        criterion["statement"] += " immediately"
    approved, approval = approve(
        draft, decided_by=f"{NS}/actors/po-7f3a", decided_at=datetime(2026, 10, 19, 1, tzinfo=UTC)
    )
    return [*items, approved, approval]


def test_evidence_carries_over_to_an_unchanged_criterion() -> None:
    items = second_version(change_ac2=False)
    v2 = f"{NS}/intents/INT-142@2"
    measured = values(items, intents=[v2], scope=[f"{v2}#AC-1", f"{v2}#AC-2"])
    assert measured["intentCoverage"] == 0.5


def test_evidence_for_a_changed_criterion_is_stale() -> None:
    items = second_version(change_ac2=True)
    v2 = f"{NS}/intents/INT-142@2"
    assert values(items, intents=[v2])["intentCoverage"] == 0.0
    assert reasons(items, "AC-2", intents=[v2]) == ["stale: the criterion changed since version 1"]


# --- diverse producers ----------------------------------------------------------------------------


TEST = f"{NS}/artifacts/ART-304"
MODEL_A = f"{NS}/actors/model-a@2026-09"
HUMAN = f"{NS}/actors/qe-2c9d"


def test_artifacts_made_with_different_models_are_diverse() -> None:
    assert values(records(), scope=SCOPE)["intentCoverageDiverse"] == 0.5


def test_artifacts_made_with_the_same_model_are_not_diverse() -> None:
    items = copy.deepcopy(records())
    by_id(items, TEST)["models"] = [MODEL_A]
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.0


def test_another_version_of_the_same_model_is_not_diverse() -> None:
    items = copy.deepcopy(records())
    newer = copy.deepcopy(by_id(items, f"{NS}/actors/model-a")) | {"version": "2026-10"}
    items.append(newer)
    by_id(items, TEST)["models"] = [f"{NS}/actors/model-a@2026-10"]
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.0


def test_one_shared_model_among_several_is_not_diverse() -> None:
    items = copy.deepcopy(records())
    by_id(items, TEST)["models"].append(MODEL_A)
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.0


def test_a_human_who_lists_no_model_is_diverse() -> None:
    items = copy.deepcopy(records())
    test = by_id(items, TEST)
    test["producedBy"] = HUMAN
    del test["models"]
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.5


def test_a_human_who_used_the_same_model_is_not_diverse() -> None:
    items = copy.deepcopy(records())
    by_id(items, TEST).update(producedBy=HUMAN, models=[MODEL_A])
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.0


def test_a_tool_that_lists_no_model_is_not_diverse() -> None:
    items = copy.deepcopy(records())
    test = by_id(items, TEST)
    test["producedBy"] = f"{NS}/actors/ci-recorder@1.2"
    del test["models"]
    assert values(items, scope=SCOPE)["intentCoverageDiverse"] == 0.0


OTHER = f"{NS}/intents/INT-143@1"


def two_intents() -> list[Record]:
    """The worked example and a second intent, INT-143, with one criterion and no evidence."""
    items = copy.deepcopy(records())
    other = copy.deepcopy(next(r for r in items if r["type"] == "intent"))
    other["id"] = f"{NS}/intents/INT-143"
    other["criteria"] = other["criteria"][:1]
    for criterion in other["criteria"]:
        criterion["digest"] = {"sha256": digests.criterion_sha256(criterion)}
    other["digest"] = {"sha256": digests.intent_sha256(other)}
    items.append(other)
    return items


def test_several_intents_are_counted_together() -> None:
    result = coverage(two_intents(), subject=BUILD, intents=[INTENT, OTHER])
    assert len(result.criteria) == 4
    assert result.measurements()[0]["value"] == 0.25


def test_coverage_per_intent() -> None:
    result = coverage(two_intents(), subject=BUILD, intents=[INTENT, OTHER])
    each = {intent: part.measurements()[0]["value"] for intent, part in result.per_intent().items()}
    assert each == {INTENT: 0.3333, OTHER: 0.0}


def test_the_release_subject_is_needed() -> None:
    statement = passport()
    statement["predicate"]["records"] = [
        r for r in statement["predicate"]["records"] if r["id"] != f"{NS}/decisions/DEC-81"
    ]
    with pytest.raises(CoverageError, match="release"):
        passport_coverage(statement)


def test_a_release_of_several_builds_counts_evidence_for_what_the_decided_build_lists() -> None:
    statement = json.loads((FIXTURES / "passport-several-builds.json").read_text(encoding="utf-8"))
    ac2 = next(c for c in passport_coverage(statement).criteria if c.reference.endswith("#AC-2"))
    assert ac2.reasons == (
        (EVIDENCE, f"subject {CODE} is neither the release subject nor one of its inputs"),
    )
    by_id(statement["predicate"]["records"], BUILD)["inputs"].append(CODE)
    ac2 = next(c for c in passport_coverage(statement).criteria if c.reference.endswith("#AC-2"))
    assert ac2.counted == (EVIDENCE,)


# --- in a passport and on the command line -------------------------------------------------------


def test_ois_passport_records_the_coverage() -> None:
    made = build(
        collect(records()),
        release=Release("customer-portal", "2026.10.3"),
        build=BUILD,
        issued_by=f"{NS}/actors/passport-issuer@1.0",
        issued_at=datetime(2026, 10, 21, 9, tzinfo=UTC),
        scope=SCOPE,
    )
    assessments = made["predicate"]["assessments"]
    assert [a["name"] for a in assessments] == [
        "intentCoverage",
        "intentCoverageAttested",
        "intentCoverageWeighted",
        "intentCoverageDiverse",
    ]
    assert all(a["method"] == METHOD for a in assessments)
    assert (
        list(made["predicate"]).index("assessments")
        == list(made["predicate"]).index("issuedBy") - 1
    )


def test_ois_passport_without_coverage(tmp_path: Path) -> None:
    source = tmp_path / "passport-in.json"
    source.write_text(json.dumps(passport()), encoding="utf-8")
    out = tmp_path / "passport.json"
    args = ["build", str(source), "--release-name", "p", "--release-version", "1", "--build", BUILD]
    args += ["--issuer", f"{NS}/actors/passport-issuer@1.0", "--no-coverage", "--output", str(out)]
    assert passport_main(args) == 0
    assert "assessments" not in json.loads(out.read_text())["predicate"]


def test_cli_checks_the_declared_coverage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = tmp_path / "passport.json"
    good.write_text(json.dumps(passport()), encoding="utf-8")
    assert main([str(good)]) == 0
    out = capsys.readouterr().out
    assert f"{INTENT}#AC-1  not covered" in out
    assert f"{INTENT}#AC-2  covered  {EVIDENCE}" in out
    assert "intentCoverage 0.5 (declared 0.5)" in out

    claimed = passport()
    claimed["predicate"]["assessments"][0]["value"] = 0.9
    bad = tmp_path / "claimed.json"
    bad.write_text(json.dumps(claimed), encoding="utf-8")
    assert main([str(bad)]) == 1
    assert "declared intentCoverage 0.9, computed 0.5" in capsys.readouterr().err


def test_cli_rounds_to_the_declared_precision(tmp_path: Path) -> None:
    statement = passport()
    statement["predicate"]["scope"] = None
    del statement["predicate"]["scope"]
    statement["predicate"]["assessments"][0]["value"] = 0.33
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(statement), encoding="utf-8")
    assert main([str(path)]) == 0


@pytest.mark.parametrize("declared", [0.0, 0.3, 1, 0.34])
def test_cli_does_not_round_a_declared_value_to_fewer_than_two_decimals(
    tmp_path: Path, declared: float
) -> None:
    statement = passport()
    del statement["predicate"]["scope"]  # computed: 0.3333
    statement["predicate"]["assessments"][0]["value"] = declared
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(statement), encoding="utf-8")
    assert main([str(path)]) == 1


def test_cli_on_records_before_the_passport(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / ".ois"
    directory.mkdir()
    for index, record in enumerate(records()):
        (directory / f"{index}.ois.json").write_text(json.dumps(record), encoding="utf-8")
    assert main([str(directory), "--build", BUILD, "--scope", f"{INTENT}#AC-2"]) == 0
    assert "intentCoverage 1.0" in capsys.readouterr().out
    assert main([str(directory)]) == 2  # records need --build


def test_cli_writes_markdown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    claimed = passport()
    claimed["predicate"]["assessments"][0]["value"] = 0.9
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(claimed), encoding="utf-8")
    assert main([str(path), "--format", "markdown"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("### Intent coverage\n")
    assert "| intentCoverage | 50 % | 90 %, differs |" in out
    assert "| `INT-142@1#AC-2` | WHEN an address cannot be assigned to a canton, THE portal" in out
    assert "… | covered | `EV-9021` |" in out
    assert "| `INT-142@1#AC-1` | Given a logged-in customer" in out
    assert "| not covered | `EV-" in out or "| not covered | no evidence |" in out


def test_markdown_escapes_table_cells() -> None:
    from ois_tools.coverage_cli import cell

    assert cell("a | b\nc") == "a \\| b c"


# --- a minimum, and coverage per intent ----------------------------------------------------------


def written(tmp_path: Path, items: list[Record]) -> str:
    directory = tmp_path / ".ois"
    directory.mkdir()
    for index, record in enumerate(items):
        (directory / f"{index}.ois.json").write_text(json.dumps(record), encoding="utf-8")
    return str(directory)


def test_cli_passes_at_the_minimum(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(passport()), encoding="utf-8")
    assert main([str(path), "--min", "intentCoverage=0.5"]) == 0
    assert capsys.readouterr().err == ""


def test_cli_fails_below_a_minimum(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(passport()), encoding="utf-8")
    args = [str(path), "--min", "intentCoverage=0.8", "--min", "intentCoverageAttested=0.5"]
    assert main(args) == 1
    assert capsys.readouterr().err.splitlines() == [
        "ois coverage: intentCoverage 0.5 is below the minimum 0.8",
        "ois coverage: intentCoverageAttested 0.0 is below the minimum 0.5",
    ]


@pytest.mark.parametrize(
    ("minimum", "message"),
    [
        ("0.8", "write a minimum as NAME=VALUE"),
        ("coverage=0.8", "no measurement coverage: one of intentCoverage, "),
        ("intentCoverage=80", "a minimum is a share from 0 to 1, such as 0.8, not 80"),
        ("intentCoverage=high", "a minimum is a share from 0 to 1, such as 0.8, not high"),
        ("intentCoverage=nan", "a minimum is a share from 0 to 1, such as 0.8, not nan"),
    ],
)
def test_cli_refuses_a_malformed_minimum(
    minimum: str, message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(passport()), encoding="utf-8")
    assert main([str(path), "--min", minimum]) == 2
    assert message in capsys.readouterr().err


def test_cli_fails_a_minimum_without_criteria_in_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = written(tmp_path, records())
    scope = f"{NS}/intents/INT-999@1#AC-1"
    assert main([directory, "--build", BUILD, "--scope", scope]) == 0
    capsys.readouterr()
    args = [directory, "--build", BUILD, "--scope", scope, "--min", "intentCoverage=0.1"]
    assert main(args) == 1
    assert capsys.readouterr().err == (
        "ois coverage: no criteria in scope, so intentCoverage is below the minimum 0.1\n"
    )


def test_cli_shows_coverage_per_intent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    directory = written(tmp_path, two_intents())
    args = [directory, "--build", BUILD, "--intent", INTENT, "--intent", OTHER, "--per-intent"]
    assert main(args) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-6:] == [
        f"{INTENT}  intentCoverage 0.3333  intentCoverageAttested 0.0  "
        "intentCoverageWeighted 0.375  intentCoverageDiverse 0.3333",
        f"{OTHER}  intentCoverage 0.0  intentCoverageAttested 0.0  "
        "intentCoverageWeighted 0.0  intentCoverageDiverse 0.0",
        "intentCoverage 0.25",
        "intentCoverageAttested 0.0",
        "intentCoverageWeighted 0.2727",
        "intentCoverageDiverse 0.25",
    ]


def test_cli_applies_a_minimum_to_each_intent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = written(tmp_path, two_intents())
    args = [directory, "--build", BUILD, "--intent", INTENT, "--intent", OTHER]
    args += ["--min", "intentCoverage=0.2"]
    assert main(args) == 0  # 0.25 for both together
    capsys.readouterr()
    assert main([*args, "--per-intent"]) == 1
    assert capsys.readouterr().err == (
        f"ois coverage: intentCoverage 0.0 of {OTHER} is below the minimum 0.2\n"
    )


def test_markdown_shows_each_intent_and_what_is_below_the_minimum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = written(tmp_path, two_intents())
    args = [directory, "--build", BUILD, "--intent", INTENT, "--intent", OTHER]
    args += ["--per-intent", "--min", "intentCoverage=0.2", "--format", "markdown"]
    assert main(args) == 1
    out = capsys.readouterr().out
    assert (
        "| Intent | intentCoverage | intentCoverageAttested | intentCoverageWeighted | "
        "intentCoverageDiverse |\n| --- | --- | --- | --- | --- |\n"
        "| `INT-142@1` | 33.33 % | 0 % | 37.5 % | 33.33 % |\n"
        "| `INT-143@1` | 0 % | 0 % | 0 % | 0 % |\n"
    ) in out
    assert out.endswith(
        " |\n\nBelow the minimum:\n\n- intentCoverage of `INT-143@1` is 0 %, the minimum is 20 %\n"
    )


# --- declared coverage (R21) ---------------------------------------------------------------------


def declared(tmp_path: Path, fixture: str, /, **changes: Any) -> str:
    """A passport fixture whose first per-intent or only entry carries the changes."""
    statement = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    entries = statement["predicate"]["assessments"]
    next((e for e in entries if "subject" in e), entries[0]).update(changes)
    path = tmp_path / fixture
    path.write_text(json.dumps(statement), encoding="utf-8")
    return str(path)


def test_cli_checks_the_coverage_declared_for_one_intent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = declared(tmp_path, "passport-coverage-per-intent.json")
    assert main([good, "--per-intent"]) == 0
    out = capsys.readouterr().out
    assert f"{INTENT}  intentCoverage 0.5 (declared 0.5)  intentCoverageAttested 0.0  " in out
    assert "\nintentCoverage 0.6667 (declared 0.6667)\n" in out

    bad = declared(tmp_path, "passport-coverage-per-intent.json", value=0.9)
    assert main([bad]) == 1
    err = capsys.readouterr().err
    assert err == f"ois coverage: declared intentCoverage 0.9 of {INTENT}, computed 0.5\n"


def test_cli_does_not_check_an_attested_value_without_verified_signatures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claimed = declared(tmp_path, "unsigned-passport-attested.json", name="intentCoverageAttested",
                       value=0.9)  # fmt: skip
    assert main([claimed]) == 0
    assert (
        "intentCoverageAttested 0.0 (declared 0.9, not checked: the passport is not signed)"
        in capsys.readouterr().out
    )
    assert main([claimed, "--format", "markdown"]) == 0
    assert "| intentCoverageAttested | 0 % | 90 %, not checked |" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "coverage"}, "the method defines no measurement coverage"),
        ({"subject": f"{NS}/intents/INT-142@7"}, "INT-142@7 is not one of the passport's intents"),
    ],
)
def test_cli_fails_on_an_entry_the_method_does_not_define(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], changes: Record, message: str
) -> None:
    assert main([declared(tmp_path, "passport-coverage-per-intent.json", **changes)]) == 1
    assert message in capsys.readouterr().err


def test_cli_fails_on_coverage_declared_without_a_criterion_in_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    statement = passport()
    statement["predicate"]["scope"] = []
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(statement), encoding="utf-8")
    assert main([str(path)]) == 1
    assert "no criterion is in scope" in capsys.readouterr().err


def test_a_document_cannot_write_a_line_of_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixture = Path(__file__).parent / "fixtures" / "valid" / "passport.json"
    statement = json.loads(fixture.read_text(encoding="utf-8"))
    evidence = next(r for r in statement["predicate"]["records"] if r["type"] == "evidence")
    evidence["id"] = "https://x.example/e\n| forged\nintentCoverage 1.0"
    path = tmp_path / "forged.json"
    path.write_text(json.dumps(statement), encoding="utf-8")
    main([str(path)])
    plain = capsys.readouterr().out
    assert "e\\u000a| forged\\u000aintentCoverage 1.0" in plain
    main([str(path), "--format", "markdown"])
    for out in (plain, capsys.readouterr().out):
        assert not [x for x in out.splitlines() if x.startswith(("| forged", "intentCoverage 1.0"))]
