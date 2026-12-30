"""Assemble a Quality Passport (section 8): an in-toto Statement for the released build with its
records and intent coverage, validated before it is returned."""

import copy
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ois_tools.coverage import coverage
from ois_tools.document import NOBODY, Document, Signers
from ois_tools.keyless import is_sigstore_bundle, open_sigstore_bundle
from ois_tools.profiles import BEFORE_SIGNING
from ois_tools.rules import content, released_build
from ois_tools.schema import OIS_VERSION, PASSPORT_PREDICATE_TYPE, STATEMENT_TYPE
from ois_tools.signing import is_envelope, open_envelope
from ois_tools.validator import validate

Record = dict[str, Any]


class PassportError(ValueError):
    """The records cannot make a conforming passport."""


@dataclass(frozen=True)
class Release:
    name: str
    version: str
    location: str | None = None


def collect(documents: Iterable[object]) -> list[Record]:
    """The records of single records, bundles and passports, each once.

    Copies are merged; of a draft and its approved record, the approved one stays, and of a record
    written twice, the earlier one. Two records with the same id (and version) but different
    content break R10.
    """
    result: list[Record] = []
    position: dict[tuple[str, str], int] = {}
    for document in documents:
        for record in _records(document):
            key = (record["id"], str(record.get("version", "")))
            if key not in position:
                position[key] = len(result)
                result.append(record)
                continue
            kept = result[position[key]]
            if content(kept) != content(record) and not _written_twice(kept, record):
                raise PassportError(f"R10: two records {key[0]} differ in content")
            if record["type"] == "intent":
                if record.get("status") == "approved" and kept.get("status") != "approved":
                    result[position[key]] = record
            elif _created(record) < _created(kept):
                result[position[key]] = record
    return result


def _written_twice(a: Record, b: Record) -> bool:
    """The same record, written by two runs. Not for an intent: its digest covers createdAt."""
    return a["type"] != "intent" and {**a, "createdAt": None} == {**b, "createdAt": None}


def _created(record: Record) -> float:
    try:
        return datetime.fromisoformat(str(record.get("createdAt"))).timestamp()
    except ValueError:  # reported when the records are validated
        return math.inf


def build(
    records: list[Record],
    *,
    release: Release,
    build: str,
    issued_by: str,
    issued_at: datetime,
    intents: list[str] | None = None,
    scope: list[str] | None = None,
    subject_name: str | None = None,
    subjects: list[str] | None = None,
    approve_release_by: str | None = None,
    release_outcome: str = "approved",
    release_decision_id: str | None = None,
    assess_coverage: bool = True,
    per_intent: bool = False,
    signers: Signers = NOBODY,
) -> Record:
    """A conforming passport, not yet signed, for the release of `build`, with its intent
    coverage by the reference method of Appendix D unless `assess_coverage` is false, and that of
    each listed intent on its own if `per_intent` is true. `signers`
    are who will sign it, which the attested coverage counts (R12). The statement's subject is
    the build, or the artifacts `subjects` name (`REF` or `NAME=REF`): the build or its inputs."""
    records = copy.deepcopy(records)
    artifact = next((r for r in records if r["id"] == build and r["type"] == "artifact"), None)
    if artifact is None:
        raise PassportError(f"the build artifact {build} is not among the records")
    if artifact["kind"] != "build":
        raise PassportError(f"{build} is an artifact of kind {artifact['kind']}, not build")

    if approve_release_by:
        decided = next(
            (
                r["id"]
                for r in records
                if r["type"] == "decision"
                and r["gate"] == "release"
                and r["subject"] == build
                and r["outcome"] in ("approved", "passed")
            ),
            None,
        )
        if decided is not None:
            raise PassportError(
                f"the records already carry the release decision {decided} for this build; "
                "do not add another"
            )
        at = _timestamp(issued_at)  # the release is approved when the passport is issued
        records.append(
            {
                "ois": OIS_VERSION,
                "type": "decision",
                "id": release_decision_id or _release_decision_id(build),
                "createdAt": at,
                "gate": "release",
                "subject": build,
                "subjectDigest": copy.deepcopy(artifact["digest"]),
                "outcome": release_outcome,
                "decidedBy": approve_release_by,
                "decidedAt": at,
            }
        )

    if subjects and subject_name:
        raise PassportError("name several subjects with --subject NAME=REF, not --subject-name")
    subject = _subjects(records, artifact, subjects) or [
        {"name": subject_name or release.name, "digest": copy.deepcopy(artifact["digest"])}
    ]
    listed = intents or latest_approved(records)
    if not listed:
        raise PassportError("no approved intent among the records; name the intents to list")
    predicate: Record = {
        "ois": OIS_VERSION,
        "release": {"name": release.name, "version": release.version}
        | ({"location": release.location} if release.location else {}),
        "intents": listed,
    }
    if scope:
        predicate["scope"] = scope
    predicate["records"] = records
    if assess_coverage:
        released = released_build(Document.of_records(records), [s["digest"] for s in subject])
        if released is not None and released["id"] != build:
            raise PassportError(
                f"the latest release decision that covers the subject is for {released['id']}, "
                f"not for {build}, and coverage counts for that build (Appendix D): build the "
                "passport for it, or leave the coverage out with --no-coverage"
            )
        result = coverage(records, subject=build, intents=listed, scope=scope, signers=signers)
        measured = result.measurements()
        if per_intent:
            for intent, part in result.per_intent().items():
                measured += part.measurements(intent)
        if measured:
            predicate["assessments"] = measured
    predicate |= {"issuedBy": issued_by, "issuedAt": _timestamp(issued_at)}
    statement: Record = {
        "_type": STATEMENT_TYPE,
        "subject": subject,
        "predicateType": PASSPORT_PREDICATE_TYPE,
        "predicate": predicate,
    }
    violations = [
        r
        for r in validate(statement).reports
        if r.level == "violation" and r.rule not in BEFORE_SIGNING
    ]
    if violations:
        details = "; ".join(f"[{r.rule}] {r.path}: {r.message}" for r in violations)
        raise PassportError(f"the passport would not conform: {details}")
    return statement


def _subjects(records: list[Record], build: Record, listed: list[str] | None) -> list[Record]:
    """Statement subjects for the artifacts listed, each the build or one of its inputs (R16)."""
    artifacts = {r["id"]: r for r in records if r["type"] == "artifact"}
    released = {build["id"], *build.get("inputs", [])}
    result = []
    for text in listed or []:
        name, reference = None, text
        if text not in artifacts and "=" in text:
            name, _, reference = text.partition("=")
        if reference not in artifacts:
            raise PassportError(f"the subject {reference} is not an artifact among the records")
        if reference not in released:
            raise PassportError(
                f"the subject {reference} is neither the build {build['id']} nor one of its "
                "inputs, so the release decision does not cover it (R16)"
            )
        part = artifacts[reference]
        result.append({"name": name or part["location"], "digest": copy.deepcopy(part["digest"])})
    return result


def _records(document: object) -> list[Record]:
    if is_envelope(document):  # a signed bundle or passport: its records, not its signatures
        assert isinstance(document, dict)
        document = open_envelope(document, []).payload
    elif is_sigstore_bundle(document):
        assert isinstance(document, dict)
        document = open_sigstore_bundle(document, []).payload
    if not isinstance(document, dict):
        raise PassportError("expected a JSON object: a record, a bundle or a passport")
    if document.get("_type") == STATEMENT_TYPE:
        found: list[Record] = document["predicate"]["records"]
        return found
    if document.get("type") == "bundle":
        records: list[Record] = document["records"]
        return records
    if "type" not in document:
        if "criteria" not in document:
            raise PassportError(f"not an OIS record: {document.get('id', 'no id')} has no type")
        return [
            {"ois": OIS_VERSION, "type": "intent", **document}
        ]  # an authored intent (section 7)
    return [document]


def latest_approved(records: list[Record]) -> list[str]:
    """Per intent id, in order of appearance, its latest approved version (R15)."""
    latest: dict[str, int] = {}
    for record in records:
        if record["type"] == "intent" and record.get("status") == "approved":
            latest[record["id"]] = max(latest.get(record["id"], 0), record["version"])
    return [f"{intent_id}@{version}" for intent_id, version in latest.items()]


def _release_decision_id(build: str) -> str:
    if "/artifacts/" not in build:
        raise PassportError("cannot derive a decision id from the build id; pass one explicitly")
    return f"{build.replace('/artifacts/', '/decisions/', 1)}-release"


def _timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
