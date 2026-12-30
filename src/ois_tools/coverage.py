"""Intent coverage by the reference method of Appendix D and its variants. Several listed intents
are counted together (section 8.2)."""

import operator
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from typing import Any

from ois_tools.document import NOBODY, Document, Signers
from ois_tools.keyless import is_sigstore_bundle, open_sigstore_bundle
from ois_tools.rules import carries_over, released_build, self_declared, version_number
from ois_tools.schema import STATEMENT_TYPE
from ois_tools.signing import Opened, TrustedKey, is_envelope, open_envelope

Record = dict[str, Any]

METHOD = "https://openintentschema.io/methods/basic-intent-coverage/v0.3"
NAMES = (
    "intentCoverage",
    "intentCoverageAttested",
    "intentCoverageWeighted",
    "intentCoverageDiverse",
)
WEIGHTS = {"high": 3, "medium": 2, "low": 1}
OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "lt": operator.lt,
    "lte": operator.le,
    "gt": operator.gt,
    "gte": operator.ge,
    "eq": operator.eq,
}


class CoverageError(ValueError):
    """Coverage cannot be computed from these records."""


@dataclass(frozen=True)
class Criterion:
    intent: str  # <intent>@<version>
    reference: str  # <intent>@<version>#<key>
    statement: str
    weight: int
    counted: tuple[str, ...]  # evidence ids that count
    attested: tuple[str, ...]  # of those, the ones whose test context is not self-declared
    diverse: tuple[str, ...]  # of those, the ones with diverse producers
    reasons: tuple[tuple[str, str], ...]  # (evidence id, why it does not count)

    @property
    def covered(self) -> bool:
        return bool(self.counted)


@dataclass(frozen=True)
class Coverage:
    criteria: tuple[Criterion, ...]

    def shares(self) -> dict[str, Fraction]:
        """intentCoverage and its variants; none without criteria."""
        if not self.criteria:
            return {}
        total = sum(c.weight for c in self.criteria)
        fractions = (
            _share(self.criteria, lambda c: bool(c.counted)),
            _share(self.criteria, lambda c: bool(c.attested)),
            Fraction(sum(c.weight for c in self.criteria if c.counted), total),
            _share(self.criteria, lambda c: bool(c.diverse)),
        )
        return dict(zip(NAMES, fractions, strict=True))

    def measurements(self, subject: str | None = None) -> list[Record]:
        """The shares as Measurements, rounded to four decimals; `subject` names the one intent
        version they are for."""
        return [
            {"name": name, "value": float(round(value, 4)), "method": METHOD}
            | ({"subject": subject} if subject else {})
            for name, value in self.shares().items()
        ]

    def per_intent(self) -> dict[str, "Coverage"]:
        """The criteria of each intent version on their own, in the order listed."""
        grouped: dict[str, list[Criterion]] = {}
        for criterion in self.criteria:
            grouped.setdefault(criterion.intent, []).append(criterion)
        return {intent: Coverage(tuple(criteria)) for intent, criteria in grouped.items()}


def passport_coverage(
    statement: Record,
    trusted_keys: Iterable[TrustedKey] = (),
    trusted_roots: Iterable[Any] = (),
) -> Coverage:
    """Coverage of a passport: its intents and scope, for the build its release decision names."""
    return document_coverage(open_passport(statement, trusted_keys, trusted_roots))


def open_passport(
    statement: Record,
    trusted_keys: Iterable[TrustedKey] = (),
    trusted_roots: Iterable[Any] = (),
) -> Document:
    """A passport, taken out of its DSSE envelope or Sigstore bundle, with its verified signers:
    the attested variant counts them (R12)."""
    opened = Opened(statement)
    if is_envelope(statement):
        opened = open_envelope(statement, trusted_keys)
    elif is_sigstore_bundle(statement):
        opened = open_sigstore_bundle(statement, trusted_roots)
    if not isinstance(opened.payload, dict) or opened.payload.get("_type") != STATEMENT_TYPE:
        raise CoverageError("not a passport: expected an in-toto Statement")
    return Document.of(
        opened.payload, signers=opened.signers, enveloped=opened.signed, verified=opened.verified
    )


def document_coverage(document: Document) -> Coverage:
    """Coverage of an opened passport."""
    release = released_build(document, document.subjects)
    if document.passport is None or release is None:
        raise CoverageError(
            "no release decision approves a build that covers every subject of the statement (R16)"
        )
    return _coverage(
        document, release, document.passport["intents"], document.passport.get("scope")
    )


def coverage(
    records: Iterable[Record],
    *,
    subject: str,
    intents: list[str],
    scope: list[str] | None = None,
    signers: Signers = NOBODY,
) -> Coverage:
    """Coverage of the listed intent versions for the release subject `subject` (an artifact id).
    `signers` signed the document carrying the records (R12)."""
    document = Document.of_records(list(records), signers=signers)
    release = document.record(subject)
    if release is None or release["type"] != "artifact":
        raise CoverageError(f"the release subject {subject} is not an artifact among the records")
    return _coverage(document, release, intents, scope)


def _coverage(
    document: Document, release: Record, intents: list[str], scope: list[str] | None
) -> Coverage:
    criteria = []
    for listed in intents:
        intent = document.record(listed)
        if intent is None or intent["type"] != "intent":
            continue
        reference = f"{intent['id']}@{intent['version']}"
        for required in intent["criteria"]:
            if scope is not None and f"{reference}#{required['key']}" not in scope:
                continue
            criteria.append(_criterion(document, intent, required, release))
    return Coverage(tuple(criteria))


def _criterion(document: Document, intent: Record, required: Record, release: Record) -> Criterion:
    counted, attested, diverse, reasons = [], [], [], []
    for entry in document.of_type("evidence"):
        evidence = entry.record
        why = _relevance(document, evidence, intent, required)
        if why == "":
            continue  # evidence for another criterion
        why = why or _reason(document, evidence, required, release)
        if why is not None:
            reasons.append((evidence["id"], why))
            continue
        counted.append(evidence["id"])
        test = document.record(evidence["test"]) or {}
        if self_declared(test, document) is None:
            attested.append(evidence["id"])
        if _diverse(document, test, document.record(evidence["subject"]) or {}):
            diverse.append(evidence["id"])
    return Criterion(
        intent=f"{intent['id']}@{intent['version']}",
        reference=f"{intent['id']}@{intent['version']}#{required['key']}",
        statement=required["statement"],
        weight=WEIGHTS.get(required.get("criticality", ""), 1),
        counted=tuple(counted),
        attested=tuple(attested),
        diverse=tuple(diverse),
        reasons=tuple(reasons),
    )


def _relevance(
    document: Document, evidence: Record, intent: Record, required: Record
) -> str | None:
    """None if the evidence is for this criterion now; why not if it is for the same criterion in
    another version; "" if it concerns another criterion."""
    base, _, rest = evidence["criterion"].partition("@")
    version, _, key = rest.partition("#")
    if base != intent["id"] or key != required["key"]:
        return ""
    if version == str(intent["version"]):
        return None
    number = version_number(version)
    if number is None or number > intent["version"]:
        return f"for the later version {version}"
    if not carries_over(document, base, key, number, intent["version"]):
        return f"stale: the criterion changed since version {version}"
    return None


def _reason(document: Document, evidence: Record, required: Record, release: Record) -> str | None:
    """Why counted-evidence condition of Appendix D fails, or None if all hold."""
    if evidence["result"] != "pass":
        return f"result is {evidence['result']}"
    if evidence["derivedFrom"] != "intent":
        return f"derivedFrom is {evidence['derivedFrom']}"
    subject = evidence.get("subject")
    if subject is None:
        return "no subject"
    if subject != release["id"] and subject not in release.get("inputs", []):
        return f"subject {subject} is neither the release subject nor one of its inputs"
    for entry in document.of_type("decision"):
        if (
            entry.record["gate"] == "evidence-revocation"
            and entry.record["subject"] == evidence["id"]
        ):
            return f"revoked by {entry.record['id']}"
    produced = document.record(subject)
    if produced is None:
        return f"subject {subject} is not among the records"
    if _time(evidence["observedAt"]) <= _time(produced["createdAt"]):
        return (
            f"observed at {evidence['observedAt']}, not after its subject was created at "
            f"{produced['createdAt']}"
        )
    target = required.get("target")
    if target is not None and not _meets(evidence, target):
        return f"no measure {_wanted(target)}"
    return None


def _wanted(target: Record) -> str:
    """A target with its conditions, as a reason names it."""
    parts = [target["metric"], target.get("statistic"), target["operator"], str(target["value"])]
    if "window" in target:
        parts.append(f"over {target['window']} or longer")
    if "environment" in target:
        parts.append(f"in {target['environment']}")
    return " ".join(part for part in parts if part)


def _meets(evidence: Record, target: Record) -> bool:
    """A measure of the target's metric satisfies its value and states the statistic, a window at
    least as long and, on the evidence, the environment the target states."""
    if "environment" in target and evidence.get("environment") != target["environment"]:
        return False
    compare = OPERATORS[target["operator"]]
    return any(
        m["name"] == target["metric"]
        and isinstance(m["value"], int | float)
        and not isinstance(m["value"], bool)
        and compare(m["value"], target["value"])
        and ("statistic" not in target or m.get("statistic") == target["statistic"])
        and (
            "window" not in target
            or ("window" in m and window_seconds(m["window"]) >= window_seconds(target["window"]))
        )
        for m in evidence.get("measures", [])
    )


_WINDOW = re.compile(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def window_seconds(window: str) -> int:
    """The length of a window (section 4.2): a week is 7 days, a day 24 hours."""
    match = _WINDOW.fullmatch(window)
    if match is None:
        raise CoverageError(
            f"not a window: {window}; expected weeks, or days and time, such as P2W or PT10M"
        )
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds


def _diverse(document: Document, test: Record, subject: Record) -> bool:
    """Both artifacts list models and share none by operator and name, or one lists none and was
    produced by a human."""
    first, second = (_models(document, artifact) for artifact in (test, subject))
    if first and second:
        return not any(
            (a.get("operator"), a.get("name")) == (b.get("operator"), b.get("name"))
            for a in first
            for b in second
        )
    return any(
        not models and _by_human(document, artifact)
        for artifact, models in ((test, first), (subject, second))
    )


def _models(document: Document, artifact: Record) -> list[Record]:
    """The model actors an artifact lists; an entry that does not resolve stands for itself."""
    return [document.record(r) or {"name": r} for r in artifact.get("models", [])]


def _by_human(document: Document, artifact: Record) -> bool:
    producer = document.record(artifact.get("producedBy", ""))
    return producer is not None and producer["type"] == "actor" and producer["kind"] == "human"


def _share(criteria: tuple[Criterion, ...], covered: Callable[[Criterion], bool]) -> Fraction:
    return Fraction(sum(1 for c in criteria if covered(c)), len(criteria))


def _time(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp)
