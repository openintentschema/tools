import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ois_tools import validate
from ois_tools.intents import approve, next_version
from ois_tools.passport_cli import main
from ois_tools.passports import PassportError, Release, build, collect

FIXTURES = Path(__file__).parent / "fixtures" / "valid"
NS = "https://ois.acme.example"
BUILD = f"{NS}/artifacts/ART-305"
ISSUER = f"{NS}/actors/passport-issuer@1.0"
QE_LEAD = f"{NS}/actors/qe-2c9d"
RELEASE_DECISION = f"{NS}/decisions/DEC-81"
# before the passport is signed, contexts are self-declared and attested coverage is unchecked
UNSIGNED = {("R12", "warning"), ("R21", "info")}
AT = datetime(2026, 10, 21, 9, 0, tzinfo=UTC)
RELEASE = Release(name="customer-portal", version="2026.10.3")


def fixture_records() -> list[dict[str, Any]]:
    passport = json.loads((FIXTURES / "passport.json").read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = passport["predicate"]["records"]
    return records


def without(records: list[dict[str, Any]], record_id: str) -> list[dict[str, Any]]:
    return [r for r in records if r["id"] != record_id]


def rules(document: object) -> set[tuple[str, str]]:
    return {(r.rule, str(r.level)) for r in validate(document).reports}


# --- collect ------------------------------------------------------------------------------


def test_collect_flattens_bundles_and_merges_identical_records() -> None:
    records = fixture_records()
    bundle = {
        "ois": "0.3",
        "type": "bundle",
        "id": f"{NS}/bundles/B-1",
        "createdAt": "2026-10-20T15:00:00Z",
        "records": records[:5],
    }
    collected = collect([bundle, *records])
    assert [r["id"] for r in collected] == [r["id"] for r in records]


def test_collect_keeps_the_approved_state_of_an_intent() -> None:
    records = fixture_records()
    intent = next(r for r in records if r["type"] == "intent")
    draft = {**copy.deepcopy(intent), "status": "draft"}
    collected = collect([draft, *records])
    [kept] = [r for r in collected if r["type"] == "intent"]
    assert kept["status"] == "approved"


def test_collect_refuses_conflicting_records() -> None:
    records = fixture_records()
    changed = {**copy.deepcopy(records[8]), "path": "somewhere/else.yaml"}
    with pytest.raises(PassportError, match="R10"):
        collect([*records, changed])


def test_collect_takes_a_record_written_twice_once_with_the_earlier_time() -> None:
    records = fixture_records()
    [first] = [r for r in records if r["id"] == f"{NS}/artifacts/ART-305"]
    again = {**first, "createdAt": "2027-01-01T01:00:00+02:00"}
    for order in ([*records, again], [again, *records]):
        [kept] = [r for r in collect(order) if r["id"] == first["id"]]
        assert kept == first


def test_collect_leaves_a_malformed_time_to_the_validation() -> None:
    record = {"ois": "0.3", "type": "actor", "id": f"{NS}/actors/a", "name": "a"}
    for time in ({}, {"createdAt": "soon"}):
        dated = {**record, "createdAt": "2026-10-20T15:00:00Z"}
        assert collect([{**record, **time}, dated]) == [dated]


def test_collect_refuses_an_intent_written_at_another_time() -> None:
    records = fixture_records()
    [intent] = [r for r in records if r["type"] == "intent"]
    with pytest.raises(PassportError, match="R10"):  # its digest covers createdAt
        collect([*records, {**intent, "createdAt": "2027-01-01T00:00:00Z"}])


# --- build --------------------------------------------------------------------------------


API = f"{NS}/artifacts/ART-306"
WEB = f"{NS}/artifacts/ART-307"
CODE = f"{NS}/artifacts/ART-302"


def several_builds() -> Any:
    return json.loads((FIXTURES / "passport-several-builds.json").read_text(encoding="utf-8"))


def of_several(subjects: list[str], **options: Any) -> dict[str, Any]:
    return build(
        collect(several_builds()["predicate"]["records"]), release=RELEASE, build=BUILD,
        issued_by=ISSUER, issued_at=AT, subjects=subjects, assess_coverage=False,
        scope=several_builds()["predicate"]["scope"], **options,
    )  # fmt: skip


def test_build_lists_the_parts_of_a_release_as_subjects() -> None:
    passport = of_several([f"portal-api={API}", f"portal-web={WEB}"])
    assert passport == several_builds()


def test_a_subject_without_a_name_is_named_by_its_location() -> None:
    [api, release] = of_several([API, f"all={BUILD}"])["subject"]
    assert api["name"] == "pkg:oci/portal-api?repository_url=registry.acme.example"
    assert release["name"] == "all"


def test_build_refuses_a_subject_its_release_decision_does_not_cover() -> None:
    with pytest.raises(PassportError, match=r"neither the build .* nor one of its inputs"):
        of_several([API, CODE])
    with pytest.raises(PassportError, match="ART-999 is not an artifact among the records"):
        of_several([f"{NS}/artifacts/ART-999"])
    with pytest.raises(PassportError, match="--subject NAME=REF"):
        of_several([API], subject_name="portal")


def test_build_reproduces_the_conformance_fixture() -> None:
    passport = build(
        collect(fixture_records()), release=RELEASE, build=BUILD, issued_by=ISSUER, issued_at=AT
    )
    assert passport["_type"] == "https://in-toto.io/Statement/v1"
    assert passport["subject"] == [
        {
            "name": "customer-portal",
            "digest": next(r for r in fixture_records() if r["id"] == BUILD)["digest"],
        }
    ]
    assert passport["predicate"]["intents"] == [f"{NS}/intents/INT-142@1"]
    assert passport["predicate"]["issuedAt"] == "2026-10-21T09:00:00Z"
    assert rules(passport) == UNSIGNED


def test_build_creates_the_release_decision_when_asked() -> None:
    records = without(fixture_records(), RELEASE_DECISION)
    passport = build(
        collect(records),
        release=RELEASE,
        build=BUILD,
        issued_by=ISSUER,
        issued_at=AT,
        approve_release_by=QE_LEAD,
    )
    [decision] = [r for r in passport["predicate"]["records"] if r.get("gate") == "release"]
    assert decision["subject"] == BUILD
    assert decision["outcome"] == "approved"
    assert decision["decidedBy"] == QE_LEAD
    assert decision["id"] == f"{NS}/decisions/ART-305-release"
    assert rules(passport) == UNSIGNED


def test_build_adds_no_second_release_decision() -> None:
    with pytest.raises(
        PassportError, match=f"already carry the release decision {RELEASE_DECISION}"
    ):
        build(
            collect(fixture_records()),
            release=RELEASE,
            build=BUILD,
            issued_by=ISSUER,
            issued_at=AT,
            approve_release_by=QE_LEAD,
        )


def test_build_approves_a_release_that_was_rejected_before() -> None:
    records = copy.deepcopy(fixture_records())
    next(r for r in records if r["id"] == RELEASE_DECISION)["outcome"] = "rejected"
    passport = build(
        collect(records),
        release=RELEASE,
        build=BUILD,
        issued_by=ISSUER,
        issued_at=AT,
        approve_release_by=QE_LEAD,
    )
    decisions = [r for r in passport["predicate"]["records"] if r.get("gate") == "release"]
    assert [d["outcome"] for d in decisions] == ["rejected", "approved"]


def test_build_without_a_release_decision_breaks_r16() -> None:
    records = without(fixture_records(), RELEASE_DECISION)
    with pytest.raises(PassportError, match="R16"):
        build(collect(records), release=RELEASE, build=BUILD, issued_by=ISSUER, issued_at=AT)


def test_build_needs_the_build_artifact() -> None:
    with pytest.raises(PassportError, match="build"):
        build(
            collect(without(fixture_records(), BUILD)),
            release=RELEASE,
            build=BUILD,
            issued_by=ISSUER,
            issued_at=AT,
        )


def test_build_lists_the_latest_approved_version_of_each_intent() -> None:
    records = collect(fixture_records())
    v1 = next(r for r in records if r["type"] == "intent")
    v2 = next_version(v1, created_at=datetime(2026, 10, 19, tzinfo=UTC))
    approved_v2, approval = approve(
        v2, decided_by=f"{NS}/actors/po-7f3a", decided_at=datetime(2026, 10, 19, 1, tzinfo=UTC)
    )
    passport = build(
        collect([*records, approved_v2, approval]),
        release=RELEASE,
        build=BUILD,
        issued_by=ISSUER,
        issued_at=AT,
    )
    assert passport["predicate"]["intents"] == [f"{NS}/intents/INT-142@2"]


def test_build_with_explicit_intents_and_scope() -> None:
    passport = build(
        collect(fixture_records()),
        release=RELEASE,
        build=BUILD,
        issued_by=ISSUER,
        issued_at=AT,
        intents=[f"{NS}/intents/INT-142@1"],
        scope=[f"{NS}/intents/INT-142@1#AC-2"],
    )
    assert passport["predicate"]["scope"] == [f"{NS}/intents/INT-142@1#AC-2"]


def test_build_refuses_a_passport_that_would_not_conform() -> None:
    with pytest.raises(PassportError, match="R10"):
        build(
            collect(fixture_records()),
            release=RELEASE,
            build=BUILD,
            issued_by=ISSUER,
            issued_at=AT,
            intents=[f"{NS}/intents/INT-142@9"],
        )


# --- command line ---------------------------------------------------------------------------


def test_cli_builds_from_a_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    records = tmp_path / ".ois"
    for index, record in enumerate(fixture_records()):
        target = records / record["type"] / f"{index}.ois.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record), encoding="utf-8")
    out = tmp_path / "passport.json"
    args = [
        "build",
        str(records),
        "--release-name",
        "customer-portal",
        "--release-version",
        "2026.10.3",
        "--build",
        BUILD,
        "--issuer",
        ISSUER,
        "--at",
        "2026-10-21T09:00:00Z",
        "--output",
        str(out),
    ]
    assert main(args) == 0
    assert validate(json.loads(out.read_text())).conforms
    assert "R12" in capsys.readouterr().err


def test_cli_lists_several_subjects(tmp_path: Path) -> None:
    source = tmp_path / "records.json"
    source.write_text(json.dumps(several_builds()), encoding="utf-8")
    out = tmp_path / "passport.json"
    args = ["build", str(source), "--release-name", "customer-portal"]
    args += ["--release-version", "2026.10.3", "--build", BUILD, "--issuer", ISSUER]
    args += ["--subject", f"portal-api={API}", "--subject", f"portal-web={WEB}", "--no-coverage"]
    for reference in several_builds()["predicate"]["scope"]:
        args += ["--scope", reference]
    assert main([*args, "--at", "2026-10-21T09:00:00Z", "--output", str(out)]) == 0
    assert json.loads(out.read_text()) == several_builds()


def test_cli_writes_nothing_when_the_passport_breaks_a_rule(tmp_path: Path) -> None:
    source = tmp_path / "records.json"
    bundle = {
        "ois": "0.3",
        "type": "bundle",
        "id": f"{NS}/bundles/B-1",
        "createdAt": "2026-10-20T15:00:00Z",
        "records": without(fixture_records(), RELEASE_DECISION),
    }
    source.write_text(json.dumps(bundle), encoding="utf-8")
    out = tmp_path / "passport.json"
    args = [
        "build",
        str(source),
        "--release-name",
        "customer-portal",
        "--release-version",
        "1",
        "--build",
        BUILD,
        "--issuer",
        ISSUER,
        "--output",
        str(out),
    ]
    assert main(args) == 1
    assert not out.exists()


def test_collect_reads_an_authored_draft_intent_without_type() -> None:
    """Drafts are written as in section 7, often without ois and type; they are intents."""
    records = fixture_records()
    intent = next(r for r in records if r["type"] == "intent")
    draft = {k: v for k, v in intent.items() if k not in ("ois", "type", "digest")}
    draft["status"] = "draft"
    collected = collect([draft, *records])
    assert next(r for r in collected if r["id"] == intent["id"])["status"] == "approved"
    with pytest.raises(PassportError, match="not an OIS record"):
        collect([{"id": "x"}])


# --- coverage in the passport ----------------------------------------------------------------


def records_of(name: str) -> list[dict[str, Any]]:
    statement = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    found: list[dict[str, Any]] = statement["predicate"]["records"]
    return found


def test_build_declares_the_coverage_of_each_intent_when_asked() -> None:
    passport = build(
        collect(records_of("passport-coverage-per-intent.json")), release=RELEASE, build=BUILD,
        issued_by=ISSUER, issued_at=AT, per_intent=True,
    )  # fmt: skip
    first, second = passport["predicate"]["intents"]
    declared = [
        (a.get("subject"), a["value"])
        for a in passport["predicate"]["assessments"]
        if a["name"] == "intentCoverage"
    ]
    assert declared == [(None, 0.5), (first, 0.3333), (second, 1.0)]
    assert {rule for rule, level in rules(passport) if level == "violation"} == set()


def test_build_refuses_coverage_for_a_build_that_was_not_released_last() -> None:
    found = collect(records_of("passport-two-release-decisions.json"))
    earlier = f"{NS}/artifacts/ART-307"
    subject = next(r for r in found if r["id"] == earlier)["inputs"][0]
    options: dict[str, Any] = {
        "release": RELEASE, "build": earlier, "issued_by": ISSUER, "issued_at": AT,
        "subjects": [subject],
    }  # fmt: skip
    with pytest.raises(PassportError, match=r"latest release decision.*ART-305"):
        build(found, **options)
    assert "assessments" not in build(found, **options, assess_coverage=False)["predicate"]
