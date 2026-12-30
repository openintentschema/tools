"""ois junit --intent. tests/junit/: real reports of pytest 9.2.0, Vitest 5.0.5, Jest 30.5.2 with
jest-junit 17.0.0, Playwright 1.64.1, Node.js 26.15.1, JUnit 6.1.3 with Surefire 3.6.1 and Gradle
9.8.2, Go 1.27.3 and .NET SDK 10.0.403 with xUnit and MSTest (failure texts shortened, paths those
of a CI checkout).
Each run has AC-1 passing, AC-2 failing and a test without a key; Playwright names AC-1 by its tag
option and JUnit AC-2 by @Tag, neither of which reaches the report. pytest-two-intents.xml: tests
that name INT-7, INT-8 or INT-9 with the key, or no intent, in two files."""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ois_tools import validate
from ois_tools.cli import main as ois
from ois_tools.formats import JUnitReport
from ois_tools.formats import TestCase as Case
from ois_tools.intents import approve, seal
from ois_tools.junit import Options, intents_of, keys_of, record_run, to_bundle

HERE = Path(__file__).parent / "junit"
NS = "https://ois.acme.example"
INTENT = f"{NS}/intents/INT-7"
REMINDERS = f"{NS}/intents/INT-8"
PO = f"{NS}/actors/po-7f3a"
QE = f"{NS}/actors/qe-2c9d"
DEV = f"{NS}/actors/dev-agent@2.1"
MODEL = f"{NS}/actors/coder@2"
RUNTIME = f"{NS}/actors/agent-runtime@4.3"
AT = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
FILES = [
    "tests/test_rounding.py",
    "tests/test_reminders.py",
    "tests/rounding.test.js",
    "jest/rounding.test.cjs",
    "tests/rounding.spec.ts",
    "src/test/java/com/acme/billing/RoundingTest.java",
    "src/main/java/com/acme/billing/Rounding.java",
    "Billing.Tests/RoundingTests.cs",
]
GO = {
    "go.mod": "module git.acme.example/billing\n\ngo 1.27\n",
    "rounding/rounding.go": "package rounding\n",
    "rounding/rounding_test.go": "package rounding\n\nfunc TestRounding(t *testing.T) {}\n"
    "func TestWithoutKey(t *testing.T) {}\nfunc TestSkipped(t *testing.T) {}\n",
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "billing"
    for name in FILES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"// {name}\n")
    for name, text in GO.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", "https://git.acme.example/billing.git")
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init")
    return root


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


ROUNDING = {"AC-1": "Totals round down", "AC-2": "Negatives are rejected"}


def approved(
    with_decision: bool = False,
    id: str = INTENT,
    criteria: dict[str, str] = ROUNDING,
    version: int = 1,
) -> Any:
    draft = {
        "ois": "0.3",
        "type": "intent",
        "id": id,
        "createdAt": "2026-10-29T08:00:00Z",
        "version": version,
        "title": "Invoices round to five Rappen",
        "status": "draft",
        "criteria": [
            {"key": key, "statement": text, "notation": "text", "kind": "functional"}
            for key, text in criteria.items()
        ],
    }
    intent, decision = approve(seal(draft), decided_by=PO, decided_at=AT)
    return (intent, decision) if with_decision else intent


def reminders(with_decision: bool = False) -> Any:
    criteria = {"AC-1": "A reminder names the rounded total", "AC-3": "It follows after 30 days"}
    return approved(with_decision, REMINDERS, criteria)


def report(name: str) -> JUnitReport:
    return JUnitReport((HERE / name).read_bytes(), written_at=AT)


def run(repo: Path, *names: str, **options: Any) -> Any:
    options.setdefault("intents", [options.pop("intent", None) or approved()])
    options.setdefault("test_producer", QE)
    return record_run(
        [report(name) for name in names],
        namespace=NS,
        repo=repo,
        created_at=AT,
        **options,
    )


def by_type(records: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [r for r in records if r["type"] == kind]


def results(records: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    return {
        e["criterion"].rpartition("#")[2]: (e["result"], e["derivedFrom"])
        for e in by_type(records, "evidence")
    }


def bundle(*recorded: dict[str, Any]) -> dict[str, Any]:
    """The records with the intent, its approval and the actors they name."""
    from ois_tools import records

    people = [records.actor(kind="human", name=n, created_at=AT, id=i) for n, i in
              [("PO", PO), ("QE", QE)]]  # fmt: skip
    return {
        "ois": "0.3",
        "type": "bundle",
        "id": f"{NS}/bundles/b",
        "createdAt": "2026-10-29T12:00:00Z",
        "records": [*approved(with_decision=True), *people, *agent_and_model(), *recorded],
    }


def agent_and_model() -> list[dict[str, Any]]:
    from ois_tools import records

    dev = records.actor(
        kind="agent", name="Dev agent", version="2.1", created_at=AT, id=DEV.partition("@")[0]
    )
    model = records.actor(
        kind="model", name="coder", version="2", operator="acme-ai", created_at=AT,
        id=MODEL.partition("@")[0],
    )  # fmt: skip
    return [dev, model]


def violations(document: dict[str, Any]) -> list[str]:
    return [f"{r.rule}: {r.message}" for r in validate(document).reports if r.level == "violation"]


# --- Criterion keys -----------------------------------------------------------------------------


def case(
    name: str, properties: tuple[tuple[str, str], ...] = (), tags: tuple[str, ...] = ()
) -> Case:
    return Case("c", name, None, "pass", AT, "r", properties, tags)


def test_keys_from_the_name_and_from_properties() -> None:
    assert keys_of(case("AC-1 rounds down")) == ["AC-1"]
    assert keys_of(case("Invoices > rejects negative amounts @AC-2")) == ["AC-2"]
    assert keys_of(case("rounds", (("criterion", "AC-1"), ("criterion", "AC-3")))) == [
        "AC-1",
        "AC-3",
    ]
    assert keys_of(case("AC-1 and AC-1 again", (("criterion", "AC-1"),))) == ["AC-1"]
    assert keys_of(case("without a key", (("owner", "AC-9"),))) == []


def test_a_key_is_a_whole_word() -> None:
    assert keys_of(case("xAC-1 or AC-12 or AC-1x")) == ["AC-12"]
    assert keys_of(case("REQ-12 only"), r"REQ-[0-9]+") == ["REQ-12"]


# --- Every runner -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("pytest.xml", "tests/test_rounding.py"),
        ("vitest.xml", "tests/rounding.test.js"),
        ("jest.xml", "jest/rounding.test.cjs"),
        ("playwright.xml", "tests/rounding.spec.ts"),
        ("surefire.xml", "src/test/java/com/acme/billing/RoundingTest.java"),
        ("gradle.xml", "src/test/java/com/acme/billing/RoundingTest.java"),
        ("playwright.json", "tests/rounding.spec.ts"),
        ("jest.json", "jest/rounding.test.cjs"),
        ("vitest.json", "tests/rounding.test.js"),
        ("node.xml", "tests/rounding.test.js"),
        ("go.json", "rounding/rounding_test.go"),
        ("xunit.trx", "Billing.Tests/RoundingTests.cs"),
        ("mstest.trx", "Billing.Tests/RoundingTests.cs"),
    ],
)
def test_each_runner_gives_evidence_for_its_keys(repo: Path, name: str, path: str) -> None:
    recorded = run(repo, name)
    [test] = by_type(recorded.records, "artifact")
    assert test["path"] == path
    assert test["producedBy"] == QE
    expected = {"AC-1": ("pass", "unknown"), "AC-2": ("fail", "unknown")}
    if name == "playwright.xml":  # the tag option does not reach JUnit XML, the annotation does
        expected = {"AC-2": ("fail", "unknown")}
    if name in ("surefire.xml", "gradle.xml", "xunit.trx"):  # display names, not tags or traits
        expected = {"AC-1": ("pass", "unknown")}
    if name == "mstest.trx":  # [TestCategory] reaches TRX, the display name does not
        expected = {"AC-2": ("fail", "unknown")}
    assert results(recorded.records) == expected
    assert recorded.without_key >= 1
    assert validate(bundle(*recorded.records)).conforms


@pytest.mark.parametrize("name", sorted(p.name for p in HERE.iterdir()))
def test_each_format_gives_a_level_1_bundle(repo: Path, name: str) -> None:
    options = Options(namespace=NS, suite="Team Billing", repo=repo, now=AT)
    made = to_bundle([report(name)], options)
    assert validate(made).conforms
    tests = [r for r in made["records"] if r["type"] == "artifact"]
    assert all("path" in t for t in tests)  # every test file found
    assert not any("/home/runner" in json.dumps(r) for r in made["records"])


def test_evidence_names_criterion_test_subject_and_run(repo: Path) -> None:
    recorded = run(repo, "pytest.xml", subject=f"{NS}/artifacts/build-1", run="https://ci/1")
    evidence = by_type(recorded.records, "evidence")[0]
    assert evidence["criterion"] == f"{INTENT}@1#AC-1"
    assert evidence["test"] == by_type(recorded.records, "artifact")[0]["id"]
    assert evidence["subject"] == f"{NS}/artifacts/build-1"
    assert evidence["run"] == "https://ci/1"
    assert evidence["recordedBy"] == recorded.adapter
    assert evidence["observedAt"] == "2026-10-29T09:25:59Z"


def test_a_key_that_is_not_a_criterion_gives_no_evidence(repo: Path) -> None:
    intent = approved()
    intent["criteria"] = intent["criteria"][1:]  # AC-2 only
    recorded = run(repo, "pytest.xml", intent=intent)
    assert set(results(recorded.records)) == {"AC-2"}
    assert any("AC-1 is not a criterion" in u for u in recorded.unmatched)


def test_a_test_without_a_file_gives_no_evidence(repo: Path) -> None:
    git(repo, "rm", "-q", "tests/test_rounding.py")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "rm")
    recorded = run(repo, "pytest.xml")
    assert by_type(recorded.records, "evidence") == []
    assert any("no test file" in u for u in recorded.unmatched)


def test_a_draft_intent_is_refused(repo: Path) -> None:
    draft = approved() | {"status": "draft"}
    with pytest.raises(ValueError, match="approve the intent first"):
        run(repo, "pytest.xml", intent=draft)


# --- Several intents ----------------------------------------------------------------------------

TWO = "pytest-two-intents.xml"


def criteria(records: list[dict[str, Any]]) -> dict[str, str]:
    """Result by criterion, without the namespace."""
    return {
        e["criterion"].removeprefix(f"{NS}/intents/"): e["result"]
        for e in by_type(records, "evidence")
    }


def test_a_test_names_an_intent_by_the_last_part_of_its_id() -> None:
    names = ["INT-7", "INT-8", "checkout"]
    assert intents_of(case("INT-7 AC-1 rounds down"), names) == ["INT-7"]
    assert intents_of(case("rounds", (("criterion", "INT-8 AC-1"),)), names) == ["INT-8"]
    assert intents_of(case("rounds", tags=("checkout", "AC-1")), names) == ["checkout"]
    assert intents_of(case("INT-70 AC-1, xINT-7 and PRE-INT-8"), names) == []
    assert intents_of(case("AC-1 rounds down", (("owner", "INT-7"),)), names) == []


def test_a_test_gives_evidence_for_the_intent_it_names(repo: Path) -> None:
    recorded = run(repo, TWO, intents=[approved(), reminders()])
    assert criteria(recorded.records) == {
        "INT-7@1#AC-1": "pass",
        "INT-7@1#AC-2": "fail",
        "INT-8@1#AC-1": "pass",
        "INT-8@1#AC-3": "pass",  # names no intent: only INT-8 has AC-3
    }
    assert validate(bundle(*reminders(with_decision=True), *recorded.records)).conforms


def test_a_key_of_several_intents_without_an_intent_gives_no_evidence(repo: Path) -> None:
    recorded = run(repo, TWO, intents=[approved(), reminders()])
    assert (
        "tests.test_reminders.test_names_no_intent: AC-1 is a criterion of INT-7 and INT-8; "
        "name one of them with the key" in recorded.unmatched
    )


def test_a_test_for_an_intent_of_another_run_gives_no_evidence(repo: Path) -> None:
    archive = approved(id=f"{NS}/intents/INT-9")
    recorded = run(repo, TWO, known=[reminders(), archive])
    assert len(by_type(recorded.records, "evidence")) == 3  # INT-7 AC-1, AC-2; AC-1 without intent
    assert set(criteria(recorded.records)) == {"INT-7@1#AC-1", "INT-7@1#AC-2"}
    assert recorded.other_intents == 2  # the tests for INT-8 and INT-9
    assert not any("INT-8" in u or "INT-9" in u for u in recorded.unmatched)


def test_a_key_that_the_named_intent_lacks_gives_no_evidence(repo: Path) -> None:
    only_first = approved(criteria={"AC-1": "Totals round down"})
    recorded = run(repo, TWO, intents=[only_first, reminders()])
    assert "INT-7@1#AC-2" not in criteria(recorded.records)
    assert any(u.endswith(f"AC-2 is not a criterion of {INTENT}@1") for u in recorded.unmatched)


def test_a_file_with_tests_for_two_intents_declares_the_criteria_of_both(repo: Path) -> None:
    recorded = run(repo, TWO, intents=[approved(), reminders()], written_from_intent=True)
    rounding = next(t for t in by_type(recorded.records, "artifact") if "rounding" in t["path"])
    assert rounding["context"] == [f"{INTENT}@1#AC-1", f"{INTENT}@1#AC-2", f"{REMINDERS}@1#AC-1"]
    assert {e["derivedFrom"] for e in by_type(recorded.records, "evidence")} == {"intent"}
    result = validate(bundle(*reminders(with_decision=True), *recorded.records))
    assert result.conforms
    assert {r.rule for r in result.reports} == {"R12"}


def test_a_test_that_names_two_intents_with_the_key_gives_no_evidence(repo: Path) -> None:
    text = (HERE / TWO).read_text(encoding="utf-8")
    both = JUnitReport(text.replace('"INT-7 AC-1"', '"INT-7 INT-8 AC-1"').encode(), AT)
    recorded = record_run(
        [both], intents=[approved(), reminders()], test_producer=QE, namespace=NS, repo=repo,
        created_at=AT,
    )  # fmt: skip
    assert "INT-7@1#AC-1" not in criteria(recorded.records)
    assert any("test_rounds_down: AC-1 is a criterion of INT-7 and INT-8" in u
               for u in recorded.unmatched)  # fmt: skip


def test_two_intents_that_tests_name_alike_are_refused(repo: Path) -> None:
    with pytest.raises(ValueError, match=r"INT-7@1 and .*INT-7@2 are both named INT-7"):
        run(repo, TWO, intents=[approved(), approved(version=2)])


# --- Derivation ---------------------------------------------------------------------------------


def test_tests_written_from_the_intent_declare_it(repo: Path) -> None:
    recorded = run(repo, "pytest.xml", written_from_intent=True)
    [test] = by_type(recorded.records, "artifact")
    assert test["context"] == [f"{INTENT}@1#AC-1", f"{INTENT}@1#AC-2"]
    assert "contextRecordedBy" not in test  # self-declared (R12)
    assert results(recorded.records) == {"AC-1": ("pass", "intent"), "AC-2": ("fail", "intent")}
    result = validate(bundle(*recorded.records))
    assert result.conforms
    assert {r.rule for r in result.reports} == {"R12"}


def test_a_recorded_test_artifact_is_reused(repo: Path) -> None:
    from ois_tools import records

    path = repo / "tests" / "test_rounding.py"
    known = records.artifact(
        records.file_source(path),
        kind="test",
        produced_by=QE,
        created_at=AT,
        namespace=NS,
        context=[f"{INTENT}@1"],
        context_recorded_by=RUNTIME,
    )
    recorded = run(repo, "pytest.xml", known=[known])
    assert by_type(recorded.records, "artifact") == [known]
    assert results(recorded.records) == {"AC-1": ("pass", "intent"), "AC-2": ("fail", "intent")}


def test_a_test_that_saw_the_code_is_not_derived_from_the_intent(repo: Path) -> None:
    from ois_tools import records

    code = records.artifact(
        records.file_source(repo / "src/main/java/com/acme/billing/Rounding.java"),
        kind="code",
        produced_by=DEV,
        created_at=AT,
        namespace=NS,
    )
    known = records.artifact(
        records.file_source(repo / "tests" / "test_rounding.py"),
        kind="test",
        produced_by=QE,
        created_at=AT,
        namespace=NS,
        context=[f"{INTENT}@1", code["id"]],
        context_recorded_by=RUNTIME,
    )
    recorded = run(repo, "pytest.xml", known=[known, code], written_from_intent=True)
    assert results(recorded.records) == {"AC-1": ("pass", "unknown"), "AC-2": ("fail", "unknown")}
    assert any("includes code" in note for note in recorded.notes)


def test_a_test_by_the_producer_of_its_subject_is_not_derived_from_the_intent(repo: Path) -> None:
    from ois_tools import records

    build = records.artifact(
        records.commit_source(repo), kind="build", produced_by=DEV, models=[MODEL],
        created_at=AT, namespace=NS,
    )  # fmt: skip
    recorded = run(
        repo,
        "pytest.xml",
        test_producer=DEV,
        test_models=[MODEL],
        subject=build["id"],
        known=[build],
        written_from_intent=True,
    )
    assert results(recorded.records) == {"AC-1": ("pass", "unknown"), "AC-2": ("fail", "unknown")}
    assert any("both produced by" in note for note in recorded.notes)
    assert violations(bundle(build, *recorded.records)) == []


def test_tests_written_by_an_agent_name_its_models(repo: Path) -> None:
    recorded = run(
        repo, "pytest.xml", test_producer=DEV, test_models=[MODEL], known=agent_and_model()
    )
    [test] = by_type(recorded.records, "artifact")
    assert test["models"] == [MODEL]
    assert violations(bundle(*recorded.records)) == []


def test_tests_by_a_known_agent_without_its_models_are_refused(repo: Path) -> None:
    with pytest.raises(ValueError, match=r"R19.*--test-model"):
        run(repo, "pytest.xml", test_producer=DEV, known=agent_and_model())


def test_a_retried_test_keeps_its_worst_result(repo: Path) -> None:
    text = (HERE / "pytest.xml").read_text(encoding="utf-8")
    passing = text.replace('<failure message="assert 1 == 2">shortened</failure>', "")
    reports = [JUnitReport(passing.encode(), AT), report("pytest.xml")]
    recorded = record_run(
        reports, intents=[approved()], test_producer=QE, namespace=NS, repo=repo, created_at=AT
    )
    assert results(recorded.records)["AC-2"] == ("fail", "unknown")
    assert len(by_type(recorded.records, "evidence")) == 2


# --- Command line -------------------------------------------------------------------------------


def write_intent(directory: Path) -> None:
    (directory / "intents").mkdir(parents=True)
    path = directory / "intents" / "INT-7-v1.ois.json"
    path.write_text(json.dumps(approved()), encoding="utf-8")


def test_cli_records_evidence_for_several_intents(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    write_intent(out)
    (out / "intents" / "INT-8-v1.ois.json").write_text(json.dumps(reminders()), encoding="utf-8")
    args = ["junit", str(HERE / TWO), "--intent", f"{INTENT}@1", "--intent", f"{REMINDERS}@1"]
    args += ["--test-producer", QE, "--namespace", NS, "--repo", str(repo)]
    assert ois([*args, "--output-dir", str(out), "--written-from-intent"]) == 0
    err = capsys.readouterr().err
    assert "ois junit: 4 results: 4 derived from the intent, 0 not\n" in err
    assert "ois junit: 1 test without a criterion key\n" in err
    assert "AC-1 is a criterion of INT-7 and INT-8; name one of them with the key\n" in err
    assert len(list((out / "artifacts").iterdir())) == 2


def test_cli_records_every_approved_intent_without_naming_one(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    write_intent(out)
    (out / "intents" / "INT-8-v1.ois.json").write_text(json.dumps(reminders()), encoding="utf-8")
    args = ["junit", str(HERE / TWO), "--test-producer", QE, "--namespace", NS]
    assert ois([*args, "--repo", str(repo), "--output-dir", str(out)]) == 0
    assert "ois junit: 4 results: 0 derived from the intent, 4 not\n" in capsys.readouterr().err
    criteria = {
        json.loads(path.read_text("utf-8"))["criterion"] for path in (out / "evidence").iterdir()
    }
    assert f"{REMINDERS}@1#AC-3" in criteria


def test_cli_without_an_approved_intent_is_refused(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    (out / "intents").mkdir(parents=True)
    draft = approved() | {"status": "draft"}
    (out / "intents" / "INT-7-v1.ois.yaml").write_text(json.dumps(draft), encoding="utf-8")
    args = ["junit", str(HERE / TWO), "--test-producer", QE, "--namespace", NS]
    assert ois([*args, "--repo", str(repo), "--output-dir", str(out)]) == 1
    assert "no approved intent among the records" in capsys.readouterr().err


def test_without_a_name_each_intent_is_taken_in_its_latest_approved_version() -> None:
    from ois_tools import records

    second = approved(version=2)
    draft = approved(version=3) | {"status": "draft"}
    found = [approved(), second, draft, reminders()]
    assert records.intents_among(found, []) == [second, reminders()]
    assert records.intents_among(found, [f"{INTENT}@1", f"{INTENT}@1"]) == [approved()]
    with pytest.raises(ValueError, match="INT-9@1 is not among the records"):
        records.intents_among(found, [f"{NS}/intents/INT-9@1"])


def test_cli_counts_the_tests_for_other_intents(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    write_intent(out)
    (out / "intents" / "INT-8-v1.ois.json").write_text(json.dumps(reminders()), encoding="utf-8")
    args = ["junit", str(HERE / TWO), "--intent", f"{INTENT}@1", "--test-producer", QE]
    assert ois([*args, "--namespace", NS, "--repo", str(repo), "--output-dir", str(out)]) == 0
    assert "ois junit: 1 test for another intent among the records\n" in capsys.readouterr().err


def test_cli_records_evidence_for_an_intent(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    write_intent(out)
    args = ["junit", str(HERE / "pytest.xml"), "--intent", f"{INTENT}@1", "--test-producer", QE]
    args += ["--namespace", NS, "--repo", str(repo), "--output-dir", str(out)]
    assert ois([*args, "--written-from-intent"]) == 0
    err = capsys.readouterr().err
    assert "2 results: 2 derived from the intent, 0 not" in err
    assert "2 tests without a criterion key" in err
    assert len(list((out / "evidence").iterdir())) == 2
    assert ois([*args, "--written-from-intent"]) == 0  # unchanged on a second run
    assert "unchanged" in capsys.readouterr().err


def test_cli_intent_mode_needs_a_test_producer_and_no_output(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["junit", str(HERE / "pytest.xml"), "--namespace", NS, "--repo", str(repo)]
    intent = ["--intent", f"{INTENT}@1"]
    for args, message in [
        (intent, "--intent needs --test-producer"),
        ([*intent, "--test-producer", QE, "--output", "b.json"], "--output writes a bundle"),
        ([], "pass --suite for a Level 1 bundle, or --test-producer"),
    ]:
        with pytest.raises(SystemExit) as exit_info:
            ois([*base, *args])
        assert exit_info.value.code == 2
        assert message in capsys.readouterr().err


def test_cli_takes_the_namespace_from_the_environment(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OIS_NAMESPACE", NS)
    out = tmp_path / "ois"
    write_intent(out)
    args = ["junit", str(HERE / "pytest.xml"), "--intent", f"{INTENT}@1", "--test-producer", QE]
    assert ois([*args, "--repo", str(repo), "--output-dir", str(out)]) == 0
    level1 = ["junit", str(HERE / "surefire.xml"), "--suite", "Team Billing", "--repo", str(repo)]
    assert ois(level1) == 0
    assert json.loads(capsys.readouterr().out)["id"].startswith(f"{NS}/bundles/")
    monkeypatch.delenv("OIS_NAMESPACE")
    with pytest.raises(SystemExit) as exit_info:
        ois(level1)
    assert exit_info.value.code == 2
    assert "pass --namespace or set OIS_NAMESPACE" in capsys.readouterr().err


def test_one_test_without_a_key_is_singular(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "ois"
    write_intent(out)
    args = ["junit", str(HERE / "vitest.xml"), "--intent", f"{INTENT}@1", "--test-producer", QE]
    assert ois([*args, "--namespace", NS, "--repo", str(repo), "--output-dir", str(out)]) == 0
    assert "ois junit: 1 test without a criterion key\n" in capsys.readouterr().err
