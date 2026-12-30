import copy
import json
from pathlib import Path
from typing import Any

from ois_tools import validate

FIXTURES = Path(__file__).parent / "fixtures"
NS = "https://ois.acme.example"


def load(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


def test_criterion_reference_to_an_actor_is_an_unknown_criterion() -> None:
    bundle = load("valid/bundle.json")
    tool = copy.deepcopy(next(r for r in bundle["records"] if r["type"] == "actor"))
    tool.update(id=f"{NS}/actors/linter", kind="tool", name="Linter", version="1")
    bundle["records"].append(tool)
    index = next(i for i, r in enumerate(bundle["records"]) if r["type"] == "evidence")
    bundle["records"][index]["criterion"] = f"{NS}/actors/linter@1#AC-1"
    reports = [(r.rule, r.path) for r in validate(bundle).reports if r.level == "violation"]
    assert reports == [("R2", f"$.records[{index}].criterion")]


def records(document: Any) -> list[Any]:
    found: list[Any] = (
        document["predicate"]["records"] if "predicate" in document else document["records"]
    )
    return found


def get(document: Any, id_: str) -> Any:
    return next(r for r in records(document) if r["id"] == id_)


def violations(document: Any) -> list[tuple[str, str]]:
    return [(r.rule, r.path) for r in validate(document).reports if r.level == "violation"]


def test_r16_inputs_of_inputs_do_not_cover_a_subject() -> None:
    passport = load("valid/passport-several-builds.json")
    release = get(passport, f"{NS}/artifacts/ART-305")
    api, web = release["inputs"]
    release["inputs"] = [api]
    get(passport, api)["inputs"].append(web)
    assert violations(passport) == [("R16", "$.predicate.records")]


def test_r16_a_subject_without_digest_is_not_covered() -> None:
    passport = load("valid/passport.json")
    passport["subject"].append({"name": "portal-docs"})
    assert violations(passport) == [("R16", "$.predicate.records")]


def test_r16_two_release_decisions_do_not_add_up() -> None:
    passport = load("invalid/R16/subject-not-covered.json")
    decision = copy.deepcopy(
        next(r for r in records(passport) if r["type"] == "decision" and r["gate"] == "release")
    )
    web = get(passport, f"{NS}/artifacts/ART-307")
    decision.update(id=f"{NS}/decisions/DEC-91", subject=web["id"], subjectDigest=web["digest"])
    records(passport).append(decision)
    assert violations(passport) == [("R16", "$.predicate.records")]


def test_r18_a_delegation_names_an_actor() -> None:
    bundle = load("valid/delegated-merge.json")
    delegation = get(bundle, f"{NS}/decisions/DEC-880")
    merge = get(bundle, f"{NS}/decisions/DEC-881")
    delegation["subject"] = f"{NS}/artifacts/ART-302"
    index = records(bundle).index(delegation)
    assert (("R18", f"$.records[{index}].subject")) in violations(bundle)
    assert ("R18", f"$.records[{records(bundle).index(merge)}].authority") in violations(bundle)


def test_r18_reports_each_condition_a_delegation_does_not_meet() -> None:
    bundle = load("valid/delegated-merge.json")
    delegation = get(bundle, f"{NS}/decisions/DEC-880")
    delegation["grants"].update(gates=["release"], validUntil="2026-10-19T09:30:00Z")
    messages = [r.message for r in validate(bundle).reports if r.rule == "R18"]
    assert len(messages) == 2
    assert "gate merge" in messages[0]
    assert "2026-10-19T09:30:00Z" in messages[1]


def test_r18_an_unresolved_authority_is_left_to_r10() -> None:
    bundle = load("valid/delegated-merge.json")
    merge = get(bundle, f"{NS}/decisions/DEC-881")
    merge["authority"] = f"{NS}/decisions/DEC-000"
    assert violations(bundle) == [("R10", f"$.records[{records(bundle).index(merge)}].authority")]


def test_r19_a_human_may_list_models_but_only_models() -> None:
    bundle = load("valid/human-with-model.json")
    test = get(bundle, f"{NS}/artifacts/ART-304")
    test["models"] = [f"{NS}/actors/ci-recorder@1.2"]
    assert violations(bundle) == [("R19", f"$.records[{records(bundle).index(test)}].models[0]")]


def test_r19_an_intent_drafted_by_an_agent_may_omit_models() -> None:
    bundle = load("valid/level-1-bundle.json")
    assert all("models" not in r for r in records(bundle) if r["type"] == "intent")
    assert violations(bundle) == []


def test_r10_models_and_authority_are_references() -> None:
    bundle = load("valid/delegated-merge.json")
    code = get(bundle, f"{NS}/artifacts/ART-302")
    code["models"] = [f"{NS}/actors/model-z@1"]
    assert violations(bundle) == [("R10", f"$.records[{records(bundle).index(code)}].models[0]")]


def reports(document: Any, rule: str) -> list[tuple[str, str]]:
    return [(str(r.level), r.path) for r in validate(document).reports if r.rule == rule]


def version(document: Any, number: int) -> Any:
    return next(r for r in records(document) if r["type"] == "intent" and r["version"] == number)


def test_r18_compares_the_moments_of_a_withdrawal_and_a_decision() -> None:
    bundle = load("valid/delegation-revoked-later.json")
    withdrawal = get(bundle, f"{NS}/decisions/DEC-882")
    withdrawal["decidedAt"] = "2026-10-19T11:30:00+02:00"  # the merge was decided at 09:42 UTC
    [report] = [r for r in validate(bundle).reports if r.rule == "R18"]
    merge = records(bundle).index(get(bundle, f"{NS}/decisions/DEC-881"))
    assert (report.level, report.path) == ("violation", f"$.records[{merge}].authority")
    assert "DEC-882" in report.message and "2026-10-19T11:30:00+02:00" in report.message


def test_r18_an_unresolved_withdrawn_delegation_is_left_to_r10() -> None:
    bundle = load("valid/delegation-revoked-later.json")
    withdrawal = get(bundle, f"{NS}/decisions/DEC-882")
    withdrawal["subject"] = f"{NS}/decisions/DEC-000"
    assert violations(bundle) == [
        ("R10", f"$.records[{records(bundle).index(withdrawal)}].subject")
    ]


def test_r4_a_context_carries_over_in_several_steps() -> None:
    passport = load("valid/restated-criterion-kept-later.json")
    get(passport, f"{NS}/evidence/EV-9021")["criterion"] = f"{NS}/intents/INT-142@3#AC-2"
    assert reports(passport, "R4") == []
    del version(passport, 2)["criteria"][1]["restates"]
    assert [level for level, _ in reports(passport, "R4")] == ["violation"]


def test_r4_a_context_carries_over_through_a_draft_without_digests() -> None:
    passport = load("valid/restated-criterion-kept-later.json")
    get(passport, f"{NS}/evidence/EV-9021")["criterion"] = f"{NS}/intents/INT-142@3#AC-2"
    draft = version(passport, 2)
    draft["status"] = "draft"
    del draft["digest"]
    for criterion in draft["criteria"]:
        del criterion["digest"]
    assert reports(passport, "R4") == []


def test_r20_an_unresolved_restatement_is_left_to_r10() -> None:
    bundle = load("valid/restated-context.json")
    records(bundle).remove(version(bundle, 1))
    path = f"$.records[{records(bundle).index(version(bundle, 2))}].criteria[1].restates"
    assert reports(bundle, "R20") == []
    assert ("violation", path) in reports(bundle, "R10")


def test_r20_compares_targets_as_json_values() -> None:
    bundle = load("valid/restated-context.json")
    restated = version(bundle, 2)["criteria"][2]
    restated["restates"] = f"{NS}/intents/INT-142@1#NFR-1"
    restated["target"]["value"] = float(restated["target"]["value"])
    assert [level for level, _ in reports(bundle, "R20")] == ["info"]  # the digests are equal
    del restated["target"]
    assert [level for level, _ in reports(bundle, "R20")] == ["violation"]


def test_r20_a_version_beyond_any_number_is_no_earlier_one() -> None:
    bundle = load("valid/restated-context.json")
    version(bundle, 2)["criteria"][1]["restates"] = f"{NS}/intents/INT-142@{'9' * 5000}#AC-2"
    assert [level for level, _ in reports(bundle, "R20")] == ["violation"]


def test_r4_a_restatement_of_an_older_version_does_not_vouch_for_the_one_in_between() -> None:
    passport = load("valid/restated-criterion-kept-later.json")
    get(passport, f"{NS}/evidence/EV-9021")["criterion"] = f"{NS}/intents/INT-142@3#AC-2"
    first, second, third = (version(passport, n)["criteria"] for n in (1, 2, 3))
    third[1]["restates"] = f"{NS}/intents/INT-142@1#AC-2"
    second[1] = copy.deepcopy(first[1])  # version 2 has the criterion of version 1 unchanged
    test = get(passport, f"{NS}/artifacts/ART-304")
    test["context"] = [f"{NS}/intents/INT-142@1"]
    assert reports(passport, "R4") == []
    test["context"] = [f"{NS}/intents/INT-142@2"]
    assert [level for level, _ in reports(passport, "R4")] == ["violation"]
