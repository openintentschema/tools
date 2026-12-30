"""The script that records a release: conformance results as evidence for the approved intent."""

import json
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import release_passport
from release_passport import ReleaseError, checksums, evidence, main, release_build, target
from test_fixtures import IMPLEMENTED

from ois_tools import validate

ROOT = Path(__file__).parent.parent
TAG = "openintentschema/tools/.github/workflows/release.yml@refs/tags/v0.19.1"
RUN = "https://github.com/openintentschema/tools/actions/runs/1"
WHEEL, SDIST = "ois_tools-0.19.1-py3-none-any.whl", "ois_tools-0.19.1.tar.gz"
RELEASE = target("0.19.1", TAG, RUN)
REHEARSAL = target("0.19.1", TAG.replace("tags/v0.19.1", "heads/main"), RUN)
CORE = sorted(rule for rule in IMPLEMENTED if "/" not in rule)

Suite = Callable[[Path], bool]


def suite(*failing: str) -> Suite:
    """A run of the conformance tests, with one invalid fixture per rule and a valid one."""

    def run(report: Path) -> bool:
        names = {rule: f"test_fixture[invalid/{rule}/a.json]" for rule in CORE}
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
    """A checkout of this project: its records, its settings and the conformance tests."""
    root = tmp_path_factory.mktemp("tools")
    shutil.copytree(ROOT / ".ois", root / ".ois")
    shutil.copy(ROOT / "pyproject.toml", root)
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
    other_tag = target("0.19.1", TAG.replace("0.19.1", "0.19.2"), RUN)
    branch = target("0.19.1", TAG.replace("tags/", "heads/"), RUN)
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


def test_a_dist_without_one_wheel_and_one_sdist_is_refused(repo: Path, tmp_path: Path) -> None:
    (tmp_path / WHEEL).write_bytes(b"wheel")
    with pytest.raises(ReleaseError, match="one wheel and one sdist"):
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
    actors = "https://openintentschema.io/records/tools/actors"
    [code], [test] = of(recorded, "artifact", "code"), of(recorded, "artifact", "test")
    for artifact in (code, test):
        assert artifact["producedBy"].startswith(f"{actors}/claude-code@")
        assert artifact["models"] == [f"{actors}/claude-fable@5.2", f"{actors}/claude-opus@5.6"]
        assert (
            "several versions" in artifact["extensions"]["io.openintentschema.tools"]["authorship"]
        )


def test_a_rehearsal_cannot_pass_for_a_release(repo: Path, dist: Path) -> None:
    bundle, _ = evidence(repo, dist, REHEARSAL, suite())
    locations = {r["location"] for r in of(bundle, "artifact", "build")}
    assert locations == {RUN}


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


def test_a_suite_that_wrote_no_report_counts_as_failed(repo: Path, dist: Path) -> None:
    bundle, passed = evidence(repo, dist, RELEASE, lambda report: False)
    assert not passed
    assert of(bundle, "evidence") == []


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
    def broken(report: Path) -> bool:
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
