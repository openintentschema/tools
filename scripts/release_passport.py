"""Records a release of a package of the project for its Quality Passport; run by release.yml,
one command per job, in the root of the repository that is released. What differs per package is in
its release-passport.toml. Signing stays in the workflow, and only `requirements` asks GitHub. The
reasons are in docs/architecture.md."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError

from intent_approval import FOLDER, REPOSITORY, Merge, NotApproved, blob, merge_of, objection

from ois_tools import intents, passports, records
from ois_tools.authoring import files, load
from ois_tools.document import Signers
from ois_tools.formats import JUnitReport
from ois_tools.junit import record_run
from ois_tools.passports import Release, collect
from ois_tools.schema import OIS_VERSION
from ois_tools.signing import load_private_key, sign

Record = dict[str, Any]

COMMITTED = Path(__file__).parent.parent / ".ois"  # the intent is that of every package
ACTORS = "https://openintentschema.io/records/tools"  # the namespace of people, agents and models
MAINTAINER = "maintainer-7d31"  # whom a login alone in RELEASE_APPROVER stands for
APPROVED_IN_TERMINAL = {  # before a merge was an approval: two files, by their blob in Git
    "intents/validator-v1.ois.json": "e33692f121b9ef5fec6891ab1e3a330a8637450d",
    "decisions/validator-v1-approval.ois.json": "a81a6b51f6c5512d1c7fbbc939d2fee585b342ed",
}
TRIAL = "Trial: nobody approved this."
ISSUER = "https://token.actions.githubusercontent.com"
EXTENSION = "io.openintentschema.tools"
PSEUDONYM = re.compile("maintainer-[0-9a-f]{4}")
CONTRIBUTOR = re.compile("[a-z]+-[0-9a-f]{4}")
TIME = re.compile("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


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
    files: Mapping[str, str]  # the names and where each is published; the first one is tested
    settings: Mapping[str, Any]  # release-passport.toml


def target(settings: Mapping[str, Any], version: str, workflow_ref: str, run: str) -> Target:
    """A release at the tag of this version, otherwise a rehearsal that says so."""
    identity = f"https://github.com/{workflow_ref}"
    published = {
        name.format(version=version): location.format(version=version)
        for name, location in settings["files"].items()
    }
    if not workflow_ref.endswith(f"@refs/tags/v{version}"):
        files = dict.fromkeys(published, run)
        return Target(f"{version}+rehearsal", identity, run, "rehearsal", run, files, settings)
    repository = "/".join(workflow_ref.split("/")[:2])
    location = f"https://github.com/{repository}/releases/download/v{version}/SHA256SUMS"
    environment = settings["environment"]
    return Target(version, identity, location, environment, run, published, settings)


def checksums(dist: Path) -> str:
    """The files as `LC_ALL=C sha256sum *` lists them."""
    return "".join(
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in _files(dist)
    )


def stored(folder: Path) -> dict[Path, Record]:
    """The records in `folder`, one per file and each once. A file that claims an approval is
    refused: whoever can write to the repository could claim it."""
    found: dict[Path, Record] = {}
    names: dict[str, str] = {}
    for path in files([folder]):
        record, name = load(path), path.relative_to(folder).as_posix()
        known = APPROVED_IN_TERMINAL.get(name) == blob(path.read_bytes())
        if not known and (why := objection(f"{FOLDER}{name}", record)):
            raise ReleaseError(f"{name}: {why}")
        try:
            reference = records.reference(record)
        except KeyError as missing:
            raise ReleaseError(f"{name}: {missing} is missing") from missing
        if reference in names:
            raise ReleaseError(f"{names[reference]} and {name} both hold {reference}")
        names[reference] = name
        found[path] = record
    return found


def requirements(folder: Path, merge: Callable[[Path], Merge] | None) -> list[Record]:
    """The drafted intents in `folder` as approved, each with the decision that follows from the
    merge of its file. The newest version of an intent has to be approved, an older one may stay a
    draft. Without `merge` it is a trial, and the decisions say so."""
    found = stored(folder)
    known = collect(found.values())
    made: list[Record] = []
    drafts = [(path, r) for path, r in found.items() if r.get("status") == "draft"]
    newest = _newest(known)
    for path, intent in sorted(drafts, key=lambda draft: (draft[1]["id"], draft[1]["version"])):
        try:
            if intent["ois"] != OIS_VERSION:  # approving would change it
                raise NotApproved(f"{path.name} is a draft of OIS {intent['ois']}")
            merged = merge(path) if merge else Merge(0, datetime.now(UTC), {"name": MAINTAINER})
        except NotApproved:
            if intent["version"] == newest[intent["id"]]["version"]:
                raise
            continue
        decided_by = f"{ACTORS}/actors/{merged.person['name']}"
        approved, decision = intents.approve(
            intent, decided_by=decided_by, decided_at=merged.at, known=[*known, *made]
        )
        why = f"Approved by merging pull request #{merged.number} of {REPOSITORY}."
        if decided_by not in [record["id"] for record in [*known, *made]]:
            made.append(_actor({"kind": "human", **merged.person}))
        made += [approved, decision | {"rationale": why if merge else TRIAL}]
    return made


def _newest(found: Iterable[Record]) -> dict[str, Record]:
    """The newest version of each intent, approved or not."""
    versions = sorted((r for r in found if r["type"] == "intent"), key=lambda r: int(r["version"]))
    return {intent["id"]: intent for intent in versions}


def evidence(
    repo: Path,
    dist: Path,
    goal: Target,
    run_suite: Callable[[Path], bool],
    *,
    approved: Iterable[Record] = (),
    trial: bool = False,
) -> tuple[Record, bool]:
    """The committed records with what `requirements` `approved`, the build and the results of
    `run_suite` as one bundle, and whether the suite passed. `run_suite` writes a JUnit report to
    the path it gets. A trial accepts criteria that no test is about yet."""
    settings, namespace = goal.settings, goal.settings["namespace"]
    producer = _actor(settings["producer"])
    models = [_actor({"kind": "model", **model}) for model in settings["models"]]
    committed = collect([*stored(COMMITTED).values(), *approved, producer, *models])
    for intent in _newest(committed).values():
        if intent["status"] == "draft":
            raise ReleaseError(f"{records.reference(intent)} is a draft nobody approved")
    contributors = _contributors(settings.get("contributors", []), committed)
    committed = collect([*committed, *contributors])
    built = datetime.now(UTC)
    workflow = records.actor(
        kind="tool",
        name="Release workflow",
        version=goal.version,
        identity={"issuer": ISSUER, "subject": goal.identity},
        created_at=built,
        namespace=namespace,
    )

    def written(source: records.Source, kind: str, at: datetime) -> Record:
        made = records.artifact(
            source,
            kind=kind,
            produced_by=records.reference(producer),
            models=[records.reference(model) for model in models],
            created_at=at,
            namespace=namespace,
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
            namespace=namespace,
        )

    code = written(records.commit_source(repo), "code", built)
    if contributors:  # producedBy has room for one actor
        named = [records.reference(person) for person in contributors]
        code["extensions"][EXTENSION]["contributors"] = named
    if {path.name for path in _files(dist)} != goal.files.keys():
        raise ReleaseError(f"expected {' and '.join(goal.files)} in {dist}")
    parts = [
        build(records.file_source(dist / name, location), [code])
        for name, location in goal.files.items()
    ]
    digest = {"sha256": hashlib.sha256(checksums(dist).encode()).hexdigest()}
    released = build(records.Source(goal.location, digest, "SHA256SUMS"), parts)
    found = [*committed, workflow, code, *parts, released]

    # a result is later than its build, and timestamps have whole seconds
    time.sleep(1 - built.microsecond / 1_000_000)
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "report.xml"
        passed = run_suite(report)
        content = report.read_bytes() if report.exists() else None
    now = datetime.now(UTC)
    if content is None:
        return records.bundle(found, created_at=now, namespace=namespace), False
    test = written(records.file_source(repo / settings["conformance"]), "test", now)
    tested = records.intents_among(found)
    recorded = record_run(
        [JUnitReport(content, now)],
        intents=tested,
        test_producer=records.reference(producer),
        test_models=[records.reference(model) for model in models],
        namespace=namespace,
        repo=repo,
        created_at=now,
        known=[*found, test],
        subject=parts[0]["id"],
        run=goal.run,
        key_pattern=settings["keys"],
    )
    if recorded.unmatched:
        raise ReleaseError(f"results without evidence: {'; '.join(recorded.unmatched)}")
    results = {r["criterion"] for r in recorded.records if r["type"] == "evidence"}
    if missing := [criterion for criterion, _ in _criteria(tested) if criterion not in results]:
        message = f"no result for {', '.join(missing)}"
        if not trial:
            raise ReleaseError(message)
        print(message, file=sys.stderr)
    found += [test, *recorded.records]
    return records.bundle(found, created_at=now, namespace=namespace), passed


def _actor(fields: Mapping[str, Any]) -> Record:
    """A person, an agent or a model. `since` is its createdAt, so that every passport has the
    same record of it."""
    since = fields["since"]
    created_at = datetime.fromisoformat(since) if isinstance(since, str) else since
    named = {key: value for key, value in fields.items() if key != "since"}
    return records.actor(**named, created_at=created_at, namespace=ACTORS)


def _contributors(people: Iterable[Mapping[str, Any]], committed: list[Record]) -> list[Record]:
    """The records of the people who want to be named; one recorded already needs no `since`."""
    known = {record["id"]: record for record in committed}
    found = []
    for number, person in enumerate(people, start=1):
        record = known.get(f"{ACTORS}/actors/{person['name']}")
        if not CONTRIBUTOR.fullmatch(person["name"]) or not (record or "since" in person):
            raise ReleaseError(
                f"contributors, entry {number}: expected a pseudonym such as dev-4b1e as `name` "
                "and the time it was first named as `since`"
            )
        found.append(record or _actor({"kind": "human", **person}))
    return found


def release_build(found: Iterable[Record]) -> Record:
    """The build that stands for the release: the one whose inputs are builds."""
    builds = {r["id"]: r for r in found if r["type"] == "artifact" and r["kind"] == "build"}
    released = [r for r in builds.values() if builds.keys() & set(r.get("inputs", []))]
    if len(released) != 1:
        raise ReleaseError("expected one build that lists the released files as inputs")
    return released[0]


def maintainers(secret: str) -> dict[str, dict[str, str]]:
    """Who may approve a release, by login: a line with the login of the first maintainer, or with
    a login, a pseudonym and the time from which it is used. No message repeats a line."""
    found: dict[str, dict[str, str]] = {}
    for number, line in enumerate(secret.splitlines(), start=1):
        if not line.strip():
            continue
        login, *rest = line.lower().split()
        person = {"name": MAINTAINER} if not rest else _pseudonym(rest)
        taken = [known["name"] for known in found.values()]
        if person is None or login in found or person["name"] in taken:
            raise ReleaseError(
                f"RELEASE_APPROVER, line {number}: expected a login, `maintainer-` with four "
                "hexadecimal digits and a past time such as 2026-12-31T00:00:00Z, each login and "
                f"pseudonym once; a login alone stands for {MAINTAINER}"
            )
        found[login] = person
    if not found:
        raise ReleaseError("RELEASE_APPROVER is not set, so no approval can be recognised")
    return found


def _pseudonym(fields: list[str]) -> dict[str, str] | None:
    match fields:
        case [name, since] if PSEUDONYM.fullmatch(name) and TIME.fullmatch(since.upper()):
            try:
                past = datetime.fromisoformat(since.upper()) <= datetime.now(UTC)
            except ValueError:  # no such day
                return None
            return {"name": name, "since": since.upper()} if past else None
    return None


def approval(
    approvals: list[Any], jobs: Mapping[str, Any], *, job: str, environment: str, approver: str
) -> dict[str, Any]:
    """What GitHub says about the review of `environment` by one of the maintainers in `approver`,
    with the pseudonym and without any login. GitHub reports no time, so the start of the approved
    job stands for it."""
    known = maintainers(approver)
    for entry in approvals:
        person = known.get(entry["user"]["login"].lower())
        if (
            entry["state"] == "approved"
            and person
            and environment in [reviewed["name"] for reviewed in entry["environments"]]
        ):
            break
    else:
        raise ReleaseError(f"no approval of the environment {environment} by the expected person")
    started = [entry["started_at"] for entry in jobs["jobs"] if entry["name"] == job]
    if len(started) != 1 or not started[0]:
        raise ReleaseError(f"the run has no started job {job!r}")
    return {
        "environment": environment,
        "state": "approved",
        "decidedAt": started[0],
        "decidedBy": person,
    }


def passport(bundle: Record, sums: str, approved: Mapping[str, Any], goal: Target) -> Record:
    """The passport for the files `sums` lists, not yet signed, with the approval as the release
    decision."""
    if (approved["environment"], approved["state"]) != (goal.environment, "approved"):
        raise ReleaseError(
            f"{approved['environment']} was {approved['state']}, but this run needs the approval "
            f"of {goal.environment}"
        )
    found = bundle["records"]
    person = approved["decidedBy"]
    decided_by = f"{ACTORS}/actors/{person['name']}"
    if decided_by not in [record["id"] for record in found]:
        found = [*found, _actor({"kind": "human", **person})]
    released = release_build(found)
    if hashlib.sha256(sums.encode()).hexdigest() != released["digest"]["sha256"]:
        raise ReleaseError("SHA256SUMS is not the file the evidence was recorded for")
    parts = {r["digest"]["sha256"]: r["id"] for r in found if r["id"] in released["inputs"]}
    subjects = [
        f"{name}={parts[digest]}" for digest, name in (line.split() for line in sums.splitlines())
    ]
    decision = records.decision(
        gate="release",
        subject=released["id"],
        outcome="approved",
        decided_by=decided_by,
        decided_at=datetime.fromisoformat(approved["decidedAt"]),
        rationale=f"Approved as required reviewer of the environment {goal.environment}; "
        "decidedAt is the start of the approved job.",
        records=found,
        namespace=goal.settings["namespace"],
    )
    return passports.build(
        [*found, decision],
        release=Release(goal.settings["name"], goal.version, goal.location),
        build=released["id"],
        subjects=subjects,
        issued_by=released["producedBy"],
        issued_at=datetime.now(UTC),
        signers=Signers(identities=frozenset({(ISSUER, goal.identity)})),
    )


def summary(statement: Record) -> str:
    """Who did what, and each requirement with its result, as the passport states it: Markdown for
    the release text."""
    predicate = statement["predicate"]
    found = predicate["records"]
    actors = {records.reference(r): r for r in found if r["type"] == "actor"}
    listed = [r for r in found if records.reference(r) in predicate["intents"]]
    approved = {
        (r["gate"], r["subject"]): r
        for r in found
        if r["type"] == "decision" and r["outcome"] == "approved"
    }
    rows: list[tuple[str, str, str]] = []

    def name(reference: str) -> str:
        return " ".join(filter(None, (actors[reference].get(k) for k in ("name", "version"))))

    def add(what: str, record: Record, who: str, when: str | None) -> None:
        models = ", ".join(name(model) for model in record.get("models", []))
        extension = record.get("extensions", {}).get(EXTENSION, {})
        others = ", ".join(name(person) for person in extension.get("contributors", []))
        at = record[when][:16].replace("T", " ") if when else ""
        actor = name(record[who]) + (f" ({models})" if models else "")
        if record.get("rationale") == TRIAL:
            actor = "nobody, this is a trial"
        rows.append((what, actor + (f", with {others}" if others else ""), at))

    for intent in listed:
        what = f"{intent['title']}, version {intent['version']}, {len(intent['criteria'])} criteria"
        add(f"Requirements written: {what}", intent, "producedBy", "createdAt")
        approval = approved["intent-approval", records.reference(intent)]
        add("Requirements approved", approval, "decidedBy", "decidedAt")
    [code], [test] = (
        [r for r in found if r["type"] == "artifact" and r["kind"] == kind]
        for kind in ("code", "test")
    )
    # both were recorded in this run; when they were written is not known
    add(f"Code written, commit `{code['digest']['gitCommit'][:7]}`", code, "producedBy", None)
    add("Conformance tests written", test, "producedBy", None)
    released = release_build(found)
    add("Package built", released, "producedBy", "createdAt")
    results: dict[str, set[str]] = {criterion: set() for criterion, _ in _criteria(listed)}
    tested = [r for r in found if r["type"] == "evidence" and r["criterion"] in results]
    for record in tested:
        results[record["criterion"]].add(record["result"])
    passed = sum(result == {"pass"} for result in results.values())
    what = f"Package tested: {passed} of {len(results)} criteria passed ([run]({tested[0]['run']}))"
    add(what, max(tested, key=lambda r: str(r["observedAt"])), "recordedBy", "observedAt")
    add("Release approved", approved["release", released["id"]], "decidedBy", "decidedAt")

    release = predicate["release"]
    coverage = next(m["value"] for m in predicate["assessments"] if m["name"] == "intentCoverage")
    commit, path = code["digest"]["gitCommit"], test["path"]
    page = code["location"].removeprefix("git+").rpartition("@")[0].removesuffix(".git")
    [package] = [
        subject["name"]
        for subject in statement["subject"]
        for build in found
        if build["id"] == tested[0]["subject"] and build["digest"] == subject["digest"]
    ]
    lines = [
        f"## Who did what in {release['name']} {release['version']}",
        "",
        "| What | Who | When (UTC) |",
        "| --- | --- | --- |",
        *(row(cells) for cells in rows),
        "",
        f"{code['extensions'][EXTENSION]['authorship']} The [history]({page}/commits/{commit}) "
        "names who committed each change.",
        "",
        f"Intent coverage: {round(coverage * 100, 1):g} %. It counts tests that someone other than "
        "the author of the code wrote from the requirements alone.",
        "",
        "<details><summary>Each requirement and its result</summary>",
        "",
        f"Tested: `{package}`, built from commit [`{commit[:7]}`]({page}/tree/{commit}), "
        f"with [{path}]({page}/blob/{commit}/{path}).",
        "",
        "| Requirement | What it says | Result |",
        "| --- | --- | --- |",
        *(
            row(
                (
                    stated["key"],
                    stated["statement"],
                    ", ".join(sorted(results[criterion])) or "no result",
                )
            )
            for criterion, stated in _criteria(listed)
        ),
        "",
        "</details>",
    ]
    return "\n".join(lines) + "\n"


def _criteria(listed: Iterable[Record]) -> list[tuple[str, Record]]:
    return [(f"{records.reference(i)}#{c['key']}", c) for i in listed for c in i["criteria"]]


def row(cells: Iterable[str]) -> str:
    """A row of a Markdown table: one line, without columns or HTML of its own."""
    safe = (" ".join(cell.split()).replace("|", "\\|").replace("<", "&lt;") for cell in cells)
    return f"| {' | '.join(safe)} |"


def conformance_tests(command: Sequence[str], dist: Path, report: Path) -> bool:
    values = {"python": sys.executable, "dist": dist, "report": report}
    return subprocess.run([part.format(**values) for part in command]).returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = argparse.ArgumentParser(add_help=False)
    run.add_argument("--workflow-ref", required=True, help="GITHUB_WORKFLOW_REF")
    run.add_argument("--run", required=True, help="URL of the workflow run")
    run.add_argument("--sums", type=Path, required=True, help="SHA256SUMS of the files in dist")

    asked = commands.add_parser("requirements", help="approve the drafted intents by their merge")
    asked.add_argument("--output", type=Path, required=True, help="the records it adds")
    asked.add_argument("--trial", action="store_true", help="ask nobody, for a passport to try out")
    asked.set_defaults(handle=_requirements)

    tested = commands.add_parser("evidence", parents=[run], help="run the conformance tests")
    tested.add_argument("--dist", type=Path, required=True)
    tested.add_argument("--requirements", type=Path, help="the output of `requirements`")
    tested.add_argument("--trial", action="store_true", help="accept criteria without a result")
    tested.add_argument("--output", type=Path, required=True, help="the bundle")
    tested.set_defaults(handle=_evidence)

    reviewed = commands.add_parser("approval", help="read the approval of this run")
    reviewed.add_argument("--approvals", type=Path, required=True, help="GitHub's answer")
    reviewed.add_argument("--jobs", type=Path, required=True, help="GitHub's answer")
    reviewed.add_argument("--job", required=True, help="name of the approved job")
    reviewed.add_argument("--environment", required=True)
    reviewed.add_argument("--output", type=Path, required=True)
    reviewed.set_defaults(handle=_approval)

    built = commands.add_parser("passport", parents=[run], help="build the passport")
    built.add_argument("--records", type=Path, required=True, help="the bundle of `evidence`")
    built.add_argument("--approval", type=Path, required=True, help="the output of `approval`")
    built.add_argument("--output", type=Path, required=True, help="the in-toto statement")
    built.add_argument("--predicate", type=Path, required=True, help="its predicate, to attest")
    built.add_argument("--sign", type=Path, metavar="KEY", help="sign with a key, to try it out")
    built.set_defaults(handle=_passport)

    told = commands.add_parser("summary", help="who did what, for the release text")
    told.add_argument("--passport", type=Path, required=True, help="the output of `passport`")
    told.add_argument("--output", type=Path, required=True, help="Markdown")
    told.set_defaults(handle=_summary)

    args = parser.parse_args(argv)
    try:
        args.handle(args)
    except (ValueError, OSError, ParseError) as error:
        print(f"{Path(__file__).name} {args.command}: {error}", file=sys.stderr)
        return 1
    return 0


def _requirements(args: argparse.Namespace) -> None:
    _write(args.output, requirements(COMMITTED, None if args.trial else _merge()))


def _merge() -> Callable[[Path], Merge]:
    """Asks GitHub about the checkout this script belongs to."""
    root = COMMITTED.parent
    people = maintainers(os.environ.get("RELEASE_APPROVER", ""))
    head = ["git", "-C", str(root), "rev-parse", "HEAD"]
    commit = subprocess.run(head, check=True, capture_output=True, text=True).stdout.strip()

    def merge(path: Path) -> Merge:
        name = path.relative_to(root).as_posix()
        return merge_of(name, path.read_bytes(), commit=commit, people=people, ask=_github)

    return merge


def _github(path: str) -> Any:
    """GitHub's answer. What `gh` prints is kept back, because it may contain a login."""
    for attempt in range(5):
        if attempt:
            time.sleep(10)
        answer = subprocess.run(["gh", "api", path], capture_output=True)
        if answer.returncode == 0:
            return json.loads(answer.stdout)
    raise ReleaseError(f"GitHub does not answer {path}")


def _evidence(args: argparse.Namespace) -> None:
    goal, tested = _target(args), False

    def run_suite(report: Path) -> bool:
        nonlocal tested
        passed = conformance_tests(goal.settings["command"], args.dist, report)
        tested = True
        _output("conformance", "passed" if passed else "failed")
        return passed

    try:
        if args.sums.read_text(encoding="utf-8") != checksums(args.dist):
            raise ReleaseError(f"the files in {args.dist} differ from {args.sums}")
        approved = _read(args.requirements) if args.requirements else []
        bundle, _ = evidence(
            Path(), args.dist, goal, run_suite, approved=approved, trial=args.trial
        )
        _write(args.output, bundle)
        _output("build", release_build(bundle["records"])["id"])
    except Exception:
        if not tested:  # PyPI waits for the tests, not for the records
            with tempfile.TemporaryDirectory() as folder:
                run_suite(Path(folder) / "report.xml")
        raise


def _approval(args: argparse.Namespace) -> None:
    approver = os.environ.get("RELEASE_APPROVER", "")
    approvals, jobs = _read(args.approvals), _read(args.jobs)
    found = approval(approvals, jobs, job=args.job, environment=args.environment, approver=approver)
    _write(args.output, found)


def _passport(args: argparse.Namespace) -> None:
    sums = args.sums.read_text(encoding="utf-8")
    bundle = _read(args.records)
    if not args.sign and TRIAL in [record.get("rationale") for record in bundle["records"]]:
        raise ReleaseError("nobody approved the requirements of this trial")
    statement = passport(bundle, sums, _read(args.approval), _target(args))
    _write(args.predicate, statement["predicate"])
    if args.sign:
        statement = sign(statement, load_private_key(args.sign.read_bytes()))
    _write(args.output, statement)


def _summary(args: argparse.Namespace) -> None:
    args.output.write_text(summary(_read(args.passport)), encoding="utf-8")


def _target(args: argparse.Namespace) -> Target:
    settings = tomllib.loads(Path("release-passport.toml").read_text(encoding="utf-8"))
    return target(settings, version_of(Path()), args.workflow_ref, args.run)


def version_of(repo: Path) -> str:
    if (package := repo / "package.json").exists():
        return str(_read(package)["version"])
    project = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    return str(project["project"]["version"])


def _files(dist: Path) -> list[Path]:
    return sorted(path for path in dist.iterdir() if not path.name.startswith("."))


def _output(name: str, value: str) -> None:
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write(f"{name}={value}\n")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, document: Record | list[Record]) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
