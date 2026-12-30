"""Records a release of this project for its Quality Passport; run by release.yml, one command
per job. Signing and GitHub calls stay in the workflow. The reasons are in docs/architecture.md."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError

from ois_tools import records
from ois_tools.authoring import files, load
from ois_tools.formats import JUnitReport
from ois_tools.junit import record_run
from ois_tools.passports import collect

Record = dict[str, Any]

NAMESPACE = "https://openintentschema.io/records/tools"
ISSUER = "https://token.actions.githubusercontent.com"
EXTENSION = "io.openintentschema.tools"
CONFORMANCE = "tests/test_fixtures.py"
# the rule a conformance fixture is about, or `valid`, from the name of its test
KEY_PATTERN = (
    r"(?:(?<=test_fixture\[invalid/)|(?<=test_fixture\[))(R[0-9]+|schema|signature|valid)(?=/)"
)


class ReleaseError(ValueError):
    """The release cannot be recorded as it is."""


@dataclass(frozen=True)
class Target:
    """What a run of the workflow releases, or only rehearses."""

    version: str
    identity: str  # the certificate identity of the workflow
    location: str  # of SHA256SUMS
    environment: str  # whose approval counts
    run: str

    @property
    def rehearsal(self) -> bool:
        return self.environment != "pypi"


def target(version: str, workflow_ref: str, run: str) -> Target:
    """A release at the tag of this version, otherwise a rehearsal that says so."""
    identity = f"https://github.com/{workflow_ref}"
    if not workflow_ref.endswith(f"@refs/tags/v{version}"):
        return Target(f"{version}+rehearsal", identity, run, "rehearsal", run)
    repository = "/".join(workflow_ref.split("/")[:2])
    location = f"https://github.com/{repository}/releases/download/v{version}/SHA256SUMS"
    return Target(version, identity, location, "pypi", run)


def checksums(dist: Path) -> str:
    """The files as `LC_ALL=C sha256sum *` lists them."""
    return "".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in _files(dist)
    )


def evidence(
    repo: Path, dist: Path, goal: Target, run_suite: Callable[[Path], bool]
) -> tuple[Record, bool]:
    """The committed records, the build and the results of `run_suite` as one bundle, and whether
    the suite passed. `run_suite` writes a JUnit report to the path it gets."""
    settings = _pyproject(repo)["tool"]["release-passport"]
    committed = collect(load(path) for path in files([repo / ".ois"]))
    built = datetime.now(UTC)
    workflow = records.actor(
        kind="tool",
        name="Release workflow",
        version=goal.version,
        identity={"issuer": ISSUER, "subject": goal.identity},
        created_at=built,
        namespace=NAMESPACE,
    )

    def written(source: records.Source, kind: str, at: datetime) -> Record:
        made = records.artifact(
            source,
            kind=kind,
            produced_by=settings["producer"],
            models=settings["models"],
            created_at=at,
            namespace=NAMESPACE,
            known=committed,
        )
        return made | {"extensions": {EXTENSION: {"authorship": settings["authorship"]}}}

    def build(source: records.Source, inputs: Iterable[Record]) -> Record:
        return records.artifact(
            source,
            kind="build",
            produced_by=records.reference(workflow),
            inputs=[record["id"] for record in inputs],
            created_at=built,
            namespace=NAMESPACE,
        )

    code = written(records.commit_source(repo), "code", built)
    paths = _files(dist)
    if [path.name.endswith(".whl") for path in paths] != [True, False]:
        raise ReleaseError(f"expected one wheel and one sdist in {dist}")
    wheel, sdist = (build(records.file_source(p, _location(goal, p)), [code]) for p in paths)
    digest = {"sha256": hashlib.sha256(checksums(dist).encode()).hexdigest()}
    released = build(records.Source(goal.location, digest, "SHA256SUMS"), [wheel, sdist])
    found = [*committed, workflow, code, wheel, sdist, released]

    # a result is later than its build, and timestamps have whole seconds
    time.sleep(1 - built.microsecond / 1_000_000)
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        passed = run_suite(report)
        content = report.read_bytes() if report.exists() else None
    now = datetime.now(UTC)
    if content is None:
        return records.bundle(found, created_at=now, namespace=NAMESPACE), False
    test = written(records.file_source(repo / CONFORMANCE), "test", now)
    recorded = record_run(
        [JUnitReport(content, now)],
        intents=records.intents_among(found),
        test_producer=settings["producer"],
        test_models=settings["models"],
        namespace=NAMESPACE,
        repo=repo,
        created_at=now,
        known=[*found, test],
        subject=wheel["id"],
        run=goal.run,
        key_pattern=KEY_PATTERN,
    )
    if recorded.unmatched:
        raise ReleaseError(f"results without evidence: {'; '.join(recorded.unmatched)}")
    found += [test, *recorded.records]
    return records.bundle(found, created_at=now, namespace=NAMESPACE), passed


def release_build(found: Iterable[Record]) -> Record:
    """The build that stands for the release: the one whose inputs are builds."""
    builds = {r["id"]: r for r in found if r["type"] == "artifact" and r["kind"] == "build"}
    released = [r for r in builds.values() if builds.keys() & set(r.get("inputs", []))]
    if len(released) != 1:
        raise ReleaseError("expected one build that lists the released files as inputs")
    return released[0]


def conformance_tests(report: Path) -> bool:
    command = [sys.executable, "-m", "pytest", "-q", CONFORMANCE, "--junitxml", str(report)]
    return subprocess.run(command).returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = argparse.ArgumentParser(add_help=False)
    run.add_argument("--workflow-ref", required=True, help="GITHUB_WORKFLOW_REF")
    run.add_argument("--run", required=True, help="URL of the workflow run")
    run.add_argument("--sums", type=Path, required=True, help="SHA256SUMS of the files in dist")

    tested = commands.add_parser("evidence", parents=[run], help="run the conformance tests")
    tested.add_argument("--dist", type=Path, required=True)
    tested.add_argument("--output", type=Path, required=True, help="the bundle")
    tested.set_defaults(handle=_evidence)

    args = parser.parse_args(argv)
    try:
        args.handle(args)
    except (ValueError, OSError, ParseError) as error:
        print(f"{Path(__file__).name} {args.command}: {error}", file=sys.stderr)
        return 1
    return 0


def _evidence(args: argparse.Namespace) -> None:
    def run_suite(report: Path) -> bool:
        passed = conformance_tests(report)
        _output("conformance", "passed" if passed else "failed")  # known even if recording fails
        return passed

    if args.sums.read_text(encoding="utf-8") != checksums(args.dist):
        raise ReleaseError(f"the files in {args.dist} differ from {args.sums}")
    bundle, _ = evidence(Path(), args.dist, _target(args), run_suite)
    _write(args.output, bundle)
    _output("build", release_build(bundle["records"])["id"])


def _target(args: argparse.Namespace) -> Target:
    return target(_pyproject(Path())["project"]["version"], args.workflow_ref, args.run)


def _pyproject(repo: Path) -> dict[str, Any]:
    return tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))


def _files(dist: Path) -> list[Path]:
    return sorted(path for path in dist.iterdir() if not path.name.startswith("."))


def _location(goal: Target, path: Path) -> str:
    if goal.rehearsal:
        return goal.run
    return f"pkg:pypi/ois-tools@{goal.version}?file_name={path.name}"


def _output(name: str, value: str) -> None:
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write(f"{name}={value}\n")


def _write(path: Path, document: Record) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
