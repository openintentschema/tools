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
