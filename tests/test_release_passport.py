"""The script that records a release: conformance results as evidence for the approved intent, the
approval of the maintainer as release decision, and the passport."""

import json
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import release_passport
from release_passport import (
    ReleaseError,
    approval,
    checksums,
    evidence,
    main,
    passport,
    release_build,
    requirements,
    summary,
    target,
)

from ois_tools import intents, records, validate
from ois_tools.passports import collect
from ois_tools.signing import generate_key, load_public_key, open_envelope

ROOT = Path(__file__).parent.parent
TAG = "openintentschema/tools/.github/workflows/release.yml@refs/tags/v0.19.1"
RUN = "https://github.com/openintentschema/tools/actions/runs/1"
WHEEL, SDIST = "ois_tools-0.19.1-py3-none-any.whl", "ois_tools-0.19.1.tar.gz"
TOOLS = "https://openintentschema.io/records/tools"
SETTINGS = tomllib.loads((ROOT / "release-passport.toml").read_text(encoding="utf-8"))
RELEASE = target(SETTINGS, "0.19.1", TAG, RUN)
REHEARSAL = target(SETTINGS, "0.19.1", TAG.replace("tags/v0.19.1", "heads/main"), RUN)
FIRST = json.loads((ROOT / ".ois/intents/validator-v1.ois.json").read_text(encoding="utf-8"))
RULES = [c["key"] for c in FIRST["criteria"] if c["key"] != "valid"]

Suite = Callable[..., bool]


@pytest.fixture(autouse=True, scope="module")
def first_intent(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Only the first intent, which never changes, whatever `.ois/` drafts by now."""
    folder = tmp_path_factory.mktemp("records") / ".ois"
    shutil.copytree(ROOT / ".ois" / "actors", folder / "actors")
    for name in ("intents/validator-v1.ois.json", "decisions/validator-v1-approval.ois.json"):
        (folder / name).parent.mkdir()
        shutil.copy(ROOT / ".ois" / name, folder / name)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(release_passport, "COMMITTED", folder)
        yield


def suite(*failing: str) -> Suite:
    """A run of the conformance tests, with one invalid fixture per rule and a valid one. The
    report is its last argument, as for `conformance_tests`."""

    def run(*arguments: Path) -> bool:
        report = arguments[-1]
        names = {rule: f"test_fixture[invalid/{rule}/a.json]" for rule in RULES}
        names["valid"] = "test_fixture[valid/a.json]"
        cases = "".join(
            f'<testcase classname="tests.test_fixtures" name="{name}">'
            + ("<failure/>" if key in failing else "")
            + "</testcase>"
            for key, name in names.items()
        )
        now = datetime.now(UTC).isoformat()
        report.write_text(f'<testsuite name="pytest" timestamp="{now}">{cases}</testsuite>')
        return not failing

    return run


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A checkout of this project without its records, which stand next to the script."""
    root = tmp_path_factory.mktemp("tools")
    shutil.copy(ROOT / "release-passport.toml", root)
    settings = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    settings = re.sub(r'^version = ".*"$', 'version = "0.19.1"', settings, count=1, flags=re.M)
    (root / "pyproject.toml").write_text(settings, encoding="utf-8")
    (root / "tests").mkdir()
    shutil.copy(ROOT / "tests" / "test_fixtures.py", root / "tests")
    for command in (
        ["init", "-q"],
        ["remote", "add", "origin", "https://github.com/openintentschema/tools.git"],
        ["add", "."],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.com"],
        ["commit", "-q", "--no-gpg-sign", "-m", "t"],
    ):
        subprocess.run(["git", "-C", str(root), *command], check=True)
    return root


@pytest.fixture(scope="module")
def dist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("dist")
    (folder / WHEEL).write_bytes(b"wheel")
    (folder / SDIST).write_bytes(b"sdist")
    return folder


@pytest.fixture(scope="module")
def recorded(repo: Path, dist: Path) -> dict[str, Any]:
    bundle, passed = evidence(repo, dist, RELEASE, suite())
    assert passed
    return bundle


def of(bundle: dict[str, Any], type_: str, kind: str | None = None) -> list[dict[str, Any]]:
    found = [r for r in bundle["records"] if r["type"] == type_]
    return [r for r in found if kind is None or r["kind"] == kind]


# --- target ---------------------------------------------------------------------------------


def test_a_run_at_the_tag_is_a_release() -> None:
    assert (RELEASE.version, RELEASE.environment) == ("0.19.1", "pypi")
    assert RELEASE.identity == f"https://github.com/{TAG}"
    assert RELEASE.location == (
        "https://github.com/openintentschema/tools/releases/download/v0.19.1/SHA256SUMS"
    )


def test_any_other_run_is_a_rehearsal() -> None:
    assert (REHEARSAL.version, REHEARSAL.environment) == ("0.19.1+rehearsal", "rehearsal")
    assert REHEARSAL.location == RUN
    other_tag = target(SETTINGS, "0.19.1", TAG.replace("0.19.1", "0.19.2"), RUN)
    branch = target(SETTINGS, "0.19.1", TAG.replace("tags/", "heads/"), RUN)
    assert other_tag.environment == branch.environment == "rehearsal"


# --- evidence -------------------------------------------------------------------------------


def test_the_checksums_are_those_of_sha256sum(dist: Path, tmp_path: Path) -> None:
    folder = tmp_path / "dist"
    shutil.copytree(dist, folder)
    (folder / ".gitignore").write_text("*")  # `uv build` writes one
    assert checksums(folder) == (
        f"ba59926159d2aa256eb8739b8da7e2b574b960e1202c6d624cbe981cef996c91  {WHEEL}\n"
        f"714772a9f82b2aeb4fa5f7092d00fe4ac4c9cdeb6800840b6ed39ea64c4d785a  {SDIST}\n"
    )


def test_other_files_than_the_settings_name_are_refused(repo: Path, tmp_path: Path) -> None:
    (tmp_path / WHEEL).write_bytes(b"wheel")
    with pytest.raises(ReleaseError, match=re.escape(SDIST)):
        evidence(repo, tmp_path, RELEASE, suite())


def test_the_bundle_conforms_and_has_one_result_per_criterion(recorded: dict[str, Any]) -> None:
    assert validate(recorded).reports == []
    found = of(recorded, "evidence")
    assert len(found) == 22 == len({r["criterion"] for r in found})
    assert {r["derivedFrom"] for r in found} == {"unknown"}
    assert {r["run"] for r in found} == {RUN}


def test_the_released_build_lists_the_files_and_the_evidence_is_about_the_wheel(
    recorded: dict[str, Any],
) -> None:
    released = release_build(recorded["records"])
    parts = {r["id"]: r for r in of(recorded, "artifact", "build")}
    assert released["location"] == RELEASE.location
    names = [parts[i]["location"] for i in released["inputs"]]
    assert names == [f"pkg:pypi/ois-tools@0.19.1?file_name={name}" for name in (WHEEL, SDIST)]
    assert {r["subject"] for r in of(recorded, "evidence")} == {released["inputs"][0]}
    [workflow] = [r for r in of(recorded, "actor", "tool") if "identity" in r]
    assert workflow["identity"] == {
        "issuer": "https://token.actions.githubusercontent.com",
        "subject": RELEASE.identity,
    }
    assert {r["producedBy"] for r in parts.values()} == {f"{workflow['id']}@0.19.1"}


def test_the_results_are_later_than_the_build(recorded: dict[str, Any]) -> None:
    built = max(r["createdAt"] for r in of(recorded, "artifact", "build"))
    assert min(r["observedAt"] for r in of(recorded, "evidence")) > built


def test_code_and_test_name_their_producer_models_and_authorship(recorded: dict[str, Any]) -> None:
    [code], [test] = of(recorded, "artifact", "code"), of(recorded, "artifact", "test")
    for artifact in (code, test):
        assert artifact["producedBy"] == f"{TOOLS}/actors/claude-code@2.1.358"
        assert artifact["models"] == [
            f"{TOOLS}/actors/claude-fable@5.2",
            f"{TOOLS}/actors/claude-opus@5.6",
        ]
        assert artifact["extensions"] == {
            "io.openintentschema.tools": {"authorship": SETTINGS["authorship"]}
        }


def test_the_settings_give_the_records_of_agent_and_models(recorded: dict[str, Any]) -> None:
    committed = [json.loads(path.read_text()) for path in (ROOT / ".ois/actors").iterdir()]
    named = [SETTINGS["producer"], *SETTINGS["models"]]
    for actor in named:
        [record] = [r for r in of(recorded, "actor") if r["name"] == actor["name"]]
        same = [r for r in committed if records.reference(r) == records.reference(record)]
        assert same in ([], [record])  # equal in every passport, or a merged bundle breaks R10


def test_a_new_agent_version_needs_no_file(repo: Path, dist: Path) -> None:
    newer = SETTINGS["producer"] | {"version": "9.9.9", "since": datetime(2027, 1, 15, tzinfo=UTC)}
    goal = target({**SETTINGS, "producer": newer}, "0.19.1", TAG, RUN)
    first, second = (evidence(repo, dist, goal, suite())[0] for _ in range(2))
    assert validate(first).reports == []
    [code] = of(first, "artifact", "code")
    assert code["producedBy"] == f"{TOOLS}/actors/claude-code@9.9.9"
    made = [[r for r in of(b, "actor") if r.get("version") == "9.9.9"] for b in (first, second)]
    assert made[0] == made[1] and made[0][0]["createdAt"] == "2027-01-15T00:00:00Z"


DEV = {"name": "dev-4b1e", "since": datetime(2026, 12, 30, 22, tzinfo=UTC)}


def test_people_who_want_to_be_named_are_contributors_of_the_code(repo: Path, dist: Path) -> None:
    people = [DEV, {"name": "maintainer-7d31"}]  # the second one is recorded in .ois/
    goal = target({**SETTINGS, "contributors": people}, "0.19.1", TAG, RUN)
    bundle, _ = evidence(repo, dist, goal, suite())
    assert validate(bundle).reports == []
    named = [f"{TOOLS}/actors/dev-4b1e", f"{TOOLS}/actors/maintainer-7d31"]
    [code], [test] = of(bundle, "artifact", "code"), of(bundle, "artifact", "test")
    assert code["extensions"]["io.openintentschema.tools"]["contributors"] == named
    assert "contributors" not in test["extensions"]["io.openintentschema.tools"]
    [dev] = [r for r in of(bundle, "actor", "human") if r["name"] == "dev-4b1e"]
    assert dev["createdAt"] == "2026-12-30T22:00:00Z"
    text = summary(passport(bundle, checksums(dist), GRANTED, goal))
    [who] = [who for what, who, _ in rows(text) if what.startswith("Code written")]
    assert who.startswith("Claude Code ") and who.endswith(", with dev-4b1e, maintainer-7d31")


@pytest.mark.parametrize(
    "person",
    [{"name": "Some One"}, {"name": "someone@example.com"}, {"name": "dev-4b1e"}],
    ids=["a name", "an address", "no time"],
)
def test_a_contributor_is_a_pseudonym_with_a_time(
    repo: Path, dist: Path, person: dict[str, str]
) -> None:
    goal = target({**SETTINGS, "contributors": [person]}, "0.19.1", TAG, RUN)
    with pytest.raises(ReleaseError, match="contributors") as error:
        evidence(repo, dist, goal, suite())
    assert "some" not in str(error.value).lower()


def test_a_rehearsal_cannot_pass_for_a_release(repo: Path, dist: Path) -> None:
    bundle, _ = evidence(repo, dist, REHEARSAL, suite())
    locations = {r["location"] for r in of(bundle, "artifact", "build")}
    assert locations == {RUN}


def test_the_records_of_several_releases_can_be_read_together(repo: Path, tmp_path: Path) -> None:
    checkout = shutil.copytree(repo, tmp_path / "tools")
    found = []
    for version in ("0.19.1", "0.19.2"):  # the tests stay as they are
        goal = target(SETTINGS, version, TAG.replace("0.19.1", version), RUN)
        dist = tmp_path / version
        dist.mkdir()
        for name in goal.files:
            (dist / name).write_text(name)
        found.append(evidence(checkout, dist, goal, suite())[0])
        commit = ["commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "next"]
        subprocess.run(["git", "-C", str(checkout), *commit], check=True)
    together = records.bundle(
        collect(found), created_at=datetime.now(UTC), namespace=SETTINGS["namespace"]
    )
    assert validate(together).conforms
    assert len(of(together, "artifact", "test")) == 2
    [adapter] = [r for r in of(together, "actor") if r["id"].endswith("/ois-junit")]
    assert adapter["createdAt"] <= min(r["createdAt"] for r in of(together, "evidence"))


def test_a_failing_test_is_recorded_and_reported(repo: Path, dist: Path) -> None:
    bundle, passed = evidence(repo, dist, RELEASE, suite("R5"))
    assert not passed
    failed = [r["criterion"] for r in of(bundle, "evidence") if r["result"] == "fail"]
    assert [c.rpartition("#")[2] for c in failed] == ["R5"]


def test_a_rule_without_a_criterion_is_refused(repo: Path, dist: Path) -> None:
    def newer(report: Path) -> bool:
        suite()(report)
        report.write_text(report.read_text().replace("invalid/R5/", "invalid/R99/"))
        return True

    with pytest.raises(ReleaseError, match="R99 is not a criterion"):
        evidence(repo, dist, RELEASE, newer)


def test_a_criterion_without_a_result_is_refused(repo: Path, dist: Path) -> None:
    def shorter(report: Path) -> bool:
        suite()(report)
        report.write_text(report.read_text().replace("invalid/R5/", "invalid/"))
        return True

    with pytest.raises(ReleaseError, match=r"no result for \S+/validator@1#R5$"):
        evidence(repo, dist, RELEASE, shorter)


def test_a_suite_that_wrote_no_report_counts_as_failed(repo: Path, dist: Path) -> None:
    bundle, passed = evidence(repo, dist, RELEASE, lambda report: False)
    assert not passed
    assert of(bundle, "evidence") == []


@pytest.fixture
def drafted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The records with a second version of the intent, which asks for one more rule."""
    folder = tmp_path / ".ois"
    shutil.copytree(release_passport.COMMITTED, folder)
    second = intents.next_version(FIRST, created_at=datetime(2026, 12, 30, 20, tzinfo=UTC))
    second["criteria"].append({**second["criteria"][0], "key": "R99", "statement": "R99 holds."})
    (folder / "intents" / "validator-v2.ois.json").write_text(json.dumps(second))
    monkeypatch.setattr(release_passport, "COMMITTED", folder)
    return folder


def with_r99(report: Path) -> bool:
    suite()(report)
    more = '<testcase classname="tests.test_fixtures" name="test_fixture[invalid/R99/a.json]"/>'
    report.write_text(report.read_text().replace("</testsuite>", f"{more}</testsuite>"))
    return True


def test_a_draft_nobody_approved_is_refused(repo: Path, dist: Path, drafted: Path) -> None:
    with pytest.raises(ReleaseError, match="validator@2"):
        evidence(repo, dist, RELEASE, with_r99)


def test_the_approved_draft_is_what_was_tested(repo: Path, dist: Path, drafted: Path) -> None:
    approved = requirements(drafted, None)
    bundle, _ = evidence(repo, dist, RELEASE, with_r99, approved=approved)
    assert validate(bundle).reports == []
    found = of(bundle, "evidence")
    assert len(found) == 23
    assert {r["criterion"].partition("#")[0] for r in found} == {f"{TOOLS}/intents/validator@2"}


def test_only_a_trial_accepts_a_criterion_without_a_result(
    repo: Path, dist: Path, drafted: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    approved = requirements(drafted, None)
    with pytest.raises(ReleaseError, match=r"no result for \S+/validator@2#R99$"):
        evidence(repo, dist, RELEASE, suite(), approved=approved)
    bundle, _ = evidence(repo, dist, RELEASE, suite(), approved=approved, trial=True)
    assert len(of(bundle, "evidence")) == 22
    assert "validator@2#R99" in capsys.readouterr().err


NPM = {
    **SETTINGS,
    "name": "ois-tools (npm)",
    "namespace": "https://openintentschema.io/records/tools-js",
    "environment": "npm",
    "files": {"ois-tools-{version}.tgz": "pkg:npm/ois-tools@{version}"},
}
NPM_TAG = "openintentschema/tools-js/.github/workflows/release.yml@refs/tags/v0.6.1"


def test_the_npm_package_is_recorded_with_the_same_intent(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "ois-tools-0.6.1.tgz").write_bytes(b"package")
    goal = target(NPM, "0.6.1", NPM_TAG, RUN)
    bundle, passed = evidence(repo, tmp_path, goal, suite())
    assert passed
    statement = passport(bundle, checksums(tmp_path), GRANTED | {"environment": "npm"}, goal)
    assert reported(statement) == {("R21", "info")}  # not signed yet
    assert [s["name"] for s in statement["subject"]] == ["ois-tools-0.6.1.tgz"]
    assert statement["predicate"]["release"]["name"] == "ois-tools (npm)"
    assert statement["predicate"]["intents"] == [f"{TOOLS}/intents/validator@1"]
    released = release_build(bundle["records"])
    [package] = [r for r in of(bundle, "artifact", "build") if r["id"] in released["inputs"]]
    assert package["location"] == "pkg:npm/ois-tools@0.6.1"
    assert {r["subject"] for r in of(bundle, "evidence")} == {package["id"]}
    made = [
        r["id"] for r in statement["predicate"]["records"] if r.get("kind") in ("build", "tool")
    ]
    assert made and all(i.startswith("https://openintentschema.io/records/tools-js/") for i in made)


def test_a_rehearsal_expects_the_files_of_the_plain_version(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "ois-tools-0.6.1.tgz").write_bytes(b"package")
    goal = target(NPM, "0.6.1", NPM_TAG.replace("tags/v0.6.1", "heads/main"), RUN)
    assert goal.environment == "rehearsal"
    assert evidence(repo, tmp_path, goal, suite())[1]


# --- the command `evidence` -------------------------------------------------------------------


@pytest.fixture
def job(repo: Path, dist: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder of a workflow job that has checked out the repository."""
    monkeypatch.chdir(repo)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    (tmp_path / "SHA256SUMS").write_text(checksums(dist))
    return tmp_path


def run_evidence(job: Path, dist: Path) -> int:
    files = ["--dist", str(dist), "--sums", str(job / "SHA256SUMS")]
    files += ["--output", str(job / "bundle.json")]
    return main(["evidence", *files, "--workflow-ref", TAG, "--run", RUN])


@pytest.mark.parametrize(("failing", "word"), [((), "passed"), (("R5",), "failed")])
def test_the_command_passes_on_the_outcome_and_the_build(
    job: Path, dist: Path, monkeypatch: pytest.MonkeyPatch, failing: tuple[str, ...], word: str
) -> None:
    monkeypatch.setattr(release_passport, "conformance_tests", suite(*failing))
    assert run_evidence(job, dist) == 0  # the workflow decides what a failure means
    bundle = json.loads((job / "bundle.json").read_text())
    build = release_build(bundle["records"])["id"]
    assert (job / "output").read_text() == f"conformance={word}\nbuild={build}\n"


def test_the_outcome_is_known_even_if_recording_fails(
    job: Path, dist: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(command: list[str], dist: Path, report: Path) -> bool:
        report.write_text("no XML")
        return True

    monkeypatch.setattr(release_passport, "conformance_tests", broken)
    assert run_evidence(job, dist) == 1
    assert (job / "output").read_text() == "conformance=passed\n"
    assert not (job / "bundle.json").exists()


def test_files_that_differ_from_the_checksums_are_refused(
    job: Path, dist: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(release_passport, "conformance_tests", suite())
    (job / "SHA256SUMS").write_text(checksums(dist).replace("ba59", "0000"))
    assert run_evidence(job, dist) == 1
    assert "differ" in capsys.readouterr().err
    assert not (job / "bundle.json").exists()
    assert (job / "output").read_text() == "conformance=passed\n"  # the tests ran all the same


def test_the_version_comes_from_package_json_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    assert release_passport.version_of(tmp_path) == "1.0.0"
    (tmp_path / "package.json").write_text('{"version": "2.0.0"}')
    assert release_passport.version_of(tmp_path) == "2.0.0"


def test_the_conformance_tests_are_run_as_the_settings_say(tmp_path: Path) -> None:
    write = "import sys; open(sys.argv[2], 'w').write(sys.argv[1])"
    command = ["{python}", "-c", write, "{dist}", "{report}"]
    report = tmp_path / "report.xml"
    assert release_passport.conformance_tests(command, tmp_path, report)
    assert report.read_text() == str(tmp_path)
    assert not release_passport.conformance_tests(["{python}", "-c", "exit(1)"], tmp_path, report)


# --- approval ---------------------------------------------------------------------------------


def reviewed(login: str = "someone", state: str = "approved", environment: str = "pypi") -> Any:
    """An entry of GitHub's list of the approvals of a run."""
    return {
        "state": state,
        "comment": "",
        "environments": [{"id": 1, "name": environment}],
        "user": {"login": login, "id": 1},
    }


JOBS = {
    "total_count": 2,
    "jobs": [
        {"name": "Build", "started_at": "2026-12-30T16:01:02Z"},
        {"name": "Publish", "started_at": "2026-12-30T16:06:55Z"},
    ],
}
GRANTED: dict[str, Any] = {
    "environment": "pypi",
    "state": "approved",
    "decidedAt": "2026-12-30T16:06:55Z",
    "decidedBy": {"name": "maintainer-7d31"},
}
SECOND = {"name": "maintainer-2c9a", "since": "2026-12-30T12:00:00Z"}


def test_the_approval_of_the_expected_person_counts_with_the_start_of_the_job() -> None:
    approvals = [reviewed(environment="other"), reviewed()]
    found = approval(approvals, JOBS, job="Publish", environment="pypi", approver="Someone")
    assert found == GRANTED  # a login is compared without case and not passed on


@pytest.mark.parametrize(
    "approvals",
    [
        [],
        [reviewed(state="rejected")],
        [reviewed(login="somebody-else")],
        [reviewed(environment="rehearsal")],
    ],
    ids=["none", "rejected", "by another", "for another environment"],
)
def test_without_that_approval_there_is_none(approvals: list[Any]) -> None:
    with pytest.raises(ReleaseError, match="no approval") as error:
        approval(approvals, JOBS, job="Publish", environment="pypi", approver="someone")
    assert "some" not in str(error.value).lower()


@pytest.mark.parametrize("login", ["someone", "Second"])
def test_each_line_of_the_secret_is_a_maintainer(login: str) -> None:
    secret = "someone\nsecond maintainer-2c9a 2026-12-30T12:00:00Z\n"
    found = approval([reviewed(login)], JOBS, job="Publish", environment="pypi", approver=secret)
    assert found["decidedBy"] == (SECOND if login == "Second" else GRANTED["decidedBy"])


@pytest.mark.parametrize(
    "secret",
    [
        "someone maintainer-2c9a",
        "someone Some.One 2026-12-30T12:00:00Z",
        "someone maintainer-2c9a soon",
        "someone maintainer-2c9a 2026-02-30T25:61:00Z",
        "someone maintainer-2c9a 2072-01-01T00:00:00Z",
        "someone\nsomebody-else",
        "someone\nsomebody-else maintainer-7d31 2026-12-30T12:00:00Z",
        "someone maintainer-2c9a 2026-12-30T12:00:00Z\nother maintainer-2c9a 2026-12-30T12:00:00Z",
        "someone\nSomeone maintainer-2c9a 2026-12-30T12:00:00Z",
    ],
    ids=[
        "no time",
        "a name",
        "no date",
        "no such day",
        "future",
        "two logins alone",
        "the first pseudonym again",
        "one pseudonym twice",
        "one login twice",
    ],
)
def test_a_wrong_line_is_refused_without_repeating_it(secret: str) -> None:
    last = len(secret.splitlines())
    with pytest.raises(ReleaseError, match=f"RELEASE_APPROVER, line {last}:") as error:
        approval([reviewed()], JOBS, job="Publish", environment="pypi", approver=secret)
    message = str(error.value).lower()
    assert "some" not in message and "2c9a" not in message and "2072" not in message


def test_an_unknown_approver_is_refused() -> None:
    with pytest.raises(ReleaseError, match="RELEASE_APPROVER"):
        approval([reviewed(login="")], JOBS, job="Publish", environment="pypi", approver="")


def test_a_job_that_did_not_start_gives_no_time() -> None:
    with pytest.raises(ReleaseError, match="Release"):
        approval([reviewed()], JOBS, job="Release", environment="pypi", approver="someone")


@pytest.mark.parametrize(("login", "status"), [("someone", 0), ("somebody-else", 1)])
def test_the_command_never_prints_a_login(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    login: str,
    status: int,
) -> None:
    monkeypatch.setenv("RELEASE_APPROVER", "someone")
    (tmp_path / "approvals").write_text(json.dumps([reviewed(login=login)]))
    (tmp_path / "jobs").write_text(json.dumps(JOBS))
    files = ["--approvals", str(tmp_path / "approvals"), "--jobs", str(tmp_path / "jobs")]
    files += ["--output", str(tmp_path / "approval.json")]
    assert main(["approval", *files, "--job", "Publish", "--environment", "pypi"]) == status
    written = (tmp_path / "approval.json").read_text() if status == 0 else ""
    assert (tmp_path / "approval.json").exists() == (status == 0)
    printed = capsys.readouterr()
    assert "some" not in (printed.out + printed.err + written).lower()


# --- passport ---------------------------------------------------------------------------------


def reported(document: dict[str, Any], **trusted: Any) -> set[tuple[str, str]]:
    """The reports without R13: an open finding in `.ois/` is stated, not an error."""
    found = {(r.rule, str(r.level)) for r in validate(document, **trusted).reports}
    return found - {("R13", "warning")}


def test_the_passport_conforms_and_declares_a_coverage_of_zero(
    recorded: dict[str, Any], dist: Path
) -> None:
    result = passport(recorded, checksums(dist), GRANTED, RELEASE)
    assert reported(result) == {("R21", "info")}  # not signed yet
    declared = {m["name"]: m["value"] for m in result["predicate"]["assessments"]}
    assert declared["intentCoverage"] == 0
    assert result["subject"] == [
        {"name": name, "digest": {"sha256": digest}}
        for digest, name in (line.split() for line in checksums(dist).splitlines())
    ]
    assert result["predicate"]["release"] == {
        "name": "ois-tools",
        "version": "0.19.1",
        "location": RELEASE.location,
    }


def test_the_decision_is_the_maintainers_and_says_how_it_was_dated(
    recorded: dict[str, Any], dist: Path
) -> None:
    result = passport(recorded, checksums(dist), GRANTED, RELEASE)["predicate"]
    [decision] = [r for r in result["records"] if r.get("gate") == "release"]
    assert decision["subject"] == release_build(recorded["records"])["id"]
    assert decision["decidedBy"].endswith("/actors/maintainer-7d31")
    assert decision["decidedAt"] == "2026-12-30T16:06:55Z"
    assert "environment pypi" in decision["rationale"]
    assert "decidedAt is the start of the approved job" in decision["rationale"]


def test_a_new_maintainer_needs_no_file(recorded: dict[str, Any], dist: Path) -> None:
    result = passport(recorded, checksums(dist), GRANTED | {"decidedBy": SECOND}, RELEASE)
    assert reported(result) == {("R21", "info")}  # not signed yet
    found = result["predicate"]["records"]
    [decision] = [r for r in found if r.get("gate") == "release"]
    assert decision["decidedBy"] == f"{TOOLS}/actors/maintainer-2c9a"
    [person] = [r for r in found if r["id"] == decision["decidedBy"]]
    assert (person["kind"], person["name"]) == ("human", "maintainer-2c9a")
    assert person["createdAt"] == SECOND["since"]
    assert "Release approved | maintainer-2c9a" in summary(result)


def test_files_other_than_the_recorded_ones_are_refused(
    recorded: dict[str, Any], dist: Path
) -> None:
    with pytest.raises(ReleaseError, match="SHA256SUMS"):
        passport(recorded, checksums(dist).replace("ba59", "0000"), GRANTED, RELEASE)


def test_an_approval_of_the_rehearsal_does_not_release(
    recorded: dict[str, Any], dist: Path
) -> None:
    rehearsed = GRANTED | {"environment": "rehearsal"}
    with pytest.raises(ReleaseError, match="rehearsal"):
        passport(recorded, checksums(dist), rehearsed, RELEASE)


def test_the_command_writes_the_passport_its_predicate_and_a_trial_signature(
    job: Path, dist: Path, recorded: dict[str, Any]
) -> None:
    (job / "bundle.json").write_text(json.dumps(recorded))
    (job / "approval.json").write_text(json.dumps(GRANTED))
    private, public, _ = generate_key()
    (job / "key.pem").write_bytes(private)
    files = ["--records", "bundle.json", "--sums", "SHA256SUMS", "--approval", "approval.json"]
    files += ["--output", "passport.json", "--predicate", "predicate.json", "--sign", "key.pem"]
    files = [name if name.startswith("--") else str(job / name) for name in files]
    assert main(["passport", *files, "--workflow-ref", TAG, "--run", RUN]) == 0
    signed = json.loads((job / "passport.json").read_text())
    opened = open_envelope(signed, [load_public_key(public)])
    assert opened.payload["predicate"] == json.loads((job / "predicate.json").read_text())
    assert reported(signed, trusted_keys=[load_public_key(public)]) == set()


def test_a_trial_never_becomes_a_passport(
    job: Path, dist: Path, drafted: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    def run(*arguments: str) -> int:
        given = [str(job / a) if a.endswith((".json", ".pem", "SUMS")) else a for a in arguments]
        return main([*given, "--workflow-ref", TAG, "--run", RUN])

    monkeypatch.setattr(release_passport, "conformance_tests", suite())
    assert main(["requirements", "--trial", "--output", str(job / "approved.json")]) == 0
    tested = ["--dist", str(dist), "--sums", "SHA256SUMS", "--output", "bundle.json"]
    assert run("evidence", *tested, "--requirements", "approved.json", "--trial") == 0
    (job / "approval.json").write_text(json.dumps(GRANTED))
    (job / "key.pem").write_bytes(generate_key()[0])
    files = ["--records", "bundle.json", "--sums", "SHA256SUMS", "--approval", "approval.json"]
    files += ["--output", "passport.json", "--predicate", "predicate.json"]
    capsys.readouterr()
    assert run("passport", *files) == 1
    assert "nobody approved" in capsys.readouterr().err
    assert not (job / "passport.json").exists() and not (job / "predicate.json").exists()
    assert run("passport", *files, "--sign", "key.pem") == 0


# --- who did what -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def statement(recorded: dict[str, Any], dist: Path) -> dict[str, Any]:
    return passport(recorded, checksums(dist), GRANTED, RELEASE)


def rows(text: str) -> list[list[str]]:
    """The rows of the first table."""
    lines = [line for line in text.partition("<details>")[0].splitlines() if line.startswith("| ")]
    return [[cell.strip() for cell in line.strip("|").split(" | ")] for line in lines[2:]]


def test_the_summary_says_who_did_what_and_when(statement: dict[str, Any]) -> None:
    found = {
        what.split(":")[0].split(" ([")[0]: (who, when)
        for what, who, when in rows(summary(statement))
    }
    agent, _ = found["Conformance tests written"]
    assert agent.startswith("Claude Code ") and "Claude Fable 5.2, Claude Opus 5.6" in agent
    [code] = [who for what, (who, _) in found.items() if what.startswith("Code written")]
    assert code == agent
    [approval] = [
        r for r in statement["predicate"]["records"] if r.get("gate") == "intent-approval"
    ]
    at = approval["decidedAt"][:16].replace("T", " ")
    assert found["Requirements approved"] == ("maintainer-7d31", at)
    assert found["Release approved"] == ("maintainer-7d31", "2026-12-30 16:06")
    assert found["Package built"][0] == "Release workflow 0.19.1"


def test_the_summary_gives_no_time_for_code_and_tests(statement: dict[str, Any]) -> None:
    written = [
        row for row in rows(summary(statement)) if "written" in row[0] and "Req" not in row[0]
    ]
    assert [when for _, _, when in written] == ["", ""]  # recorded is not written
    assert "several versions of this agent" in summary(statement)


def test_the_summary_counts_the_criteria_that_passed(
    repo: Path, dist: Path, statement: dict[str, Any]
) -> None:
    assert f"22 of 22 criteria passed ([run]({RUN}))" in summary(statement)
    assert "Intent coverage: 0 %" in summary(statement)
    broken = json.loads(json.dumps(statement))
    [one] = [r for r in broken["predicate"]["records"] if r.get("criterion", "").endswith("#R5")]
    one["result"] = "fail"
    assert "21 of 22 criteria passed" in summary(broken)


def test_the_summary_lists_each_requirement_with_its_result(statement: dict[str, Any]) -> None:
    broken = json.loads(json.dumps(statement))
    found = broken["predicate"]["records"]
    [one] = [r for r in found if r.get("criterion", "").endswith("#R5")]
    one["result"] = "fail"
    text = summary(broken)
    _, _, details = text.partition("<details>")
    listed = [
        [cell.strip() for cell in line.strip("|").split(" | ")]
        for line in details.splitlines()
        if line.startswith("| ")
    ][2:]
    [intent] = [r for r in found if r["type"] == "intent"]
    assert [(key, says) for key, says, _ in listed] == [
        (c["key"], c["statement"]) for c in intent["criteria"]
    ]
    assert {key: result for key, _, result in listed if result != "pass"} == {"R5": "fail"}
    assert text.count("<details>") == text.count("</details>") == 1


def test_the_summary_links_the_code_and_the_test(statement: dict[str, Any]) -> None:
    [test] = [r for r in statement["predicate"]["records"] if r.get("kind") == "test"]
    assert test["path"] == "tests/test_fixtures.py"
    commit = test["digest"]["gitCommit"]
    page = "https://github.com/openintentschema/tools"
    text = summary(statement)
    assert f"[{test['path']}]({page}/blob/{commit}/{test['path']})" in text
    assert f"[`{commit[:7]}`]({page}/tree/{commit})" in text
    assert f"`{WHEEL}`" in text
    assert f"[history]({page}/commits/{commit})" in text  # names everyone who committed


def test_a_title_cannot_break_the_table(statement: dict[str, Any]) -> None:
    odd = json.loads(json.dumps(statement))
    [intent] = [r for r in odd["predicate"]["records"] if r["type"] == "intent"]
    intent["title"] = "a | b\nc"
    intent["criteria"][0]["statement"] = "no </details> here"
    text = summary(odd)
    assert "a \\| b c" in text
    assert "no &lt;/details> here" in text and text.count("</details>") == 1


def test_the_summary_of_a_trial_names_nobody_as_approver(
    repo: Path, dist: Path, drafted: Path
) -> None:
    approved = requirements(drafted, None)
    bundle, _ = evidence(repo, dist, RELEASE, suite(), approved=approved, trial=True)
    text = summary(passport(bundle, checksums(dist), GRANTED, RELEASE))
    assert ["Requirements approved", "nobody, this is a trial"] in [row[:2] for row in rows(text)]
    assert "| R99 | R99 holds. | no result |" in text


def test_the_command_writes_the_summary(job: Path, statement: dict[str, Any]) -> None:
    (job / "passport.json").write_text(json.dumps(statement))
    files = ["--passport", str(job / "passport.json"), "--output", str(job / "summary.md")]
    assert main(["summary", *files]) == 0
    assert (job / "summary.md").read_text() == summary(statement)
