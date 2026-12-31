"""The records of an input document and reference resolution as fixtures/README.md fixes it:
`<id>@<version>` to that intent or actor version, `<id>` to the record without version,
`<id>@<version>#<key>` to the intent version."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from ois_tools.schema import STATEMENT_TYPE

Record = dict[str, Any]

REFERENCE_FIELDS = {
    "intent": ("producedBy", "models", "supersedes"),
    "artifact": ("producedBy", "models", "inputs", "context", "contextRecordedBy"),
    "actor": (),
    "evidence": ("criterion", "test", "subject", "inputs", "recordedBy"),
    "decision": ("subject", "decidedBy", "models", "authority", "evidence"),
    "finding": ("criterion", "intent", "subject", "reportedBy", "resolvedBy", "supersedes"),
}
PASSPORT_REFERENCE_FIELDS = ("intents", "scope", "issuedBy")
# a reference in each item of a list: the list and the field
NESTED_REFERENCES = {
    "intent": ("criteria", "restates"),
    "evidence": ("measures", "subject"),
    "decision": ("assessments", "subject"),
}
PASSPORT_NESTED_REFERENCE = ("assessments", "subject")


@dataclass(frozen=True)
class Entry:
    record: Record
    path: str  # JSONPath of the record in the input document


@dataclass(frozen=True)
class Reference:
    value: str
    path: str  # JSONPath of the reference in the input document


@dataclass(frozen=True)
class Signers:
    """Who signed a document, as verified: key ids whose signatures verified under trusted keys,
    and the (issuer, subject) identities of certificates verified under trusted roots."""

    keyids: frozenset[str] = frozenset()
    identities: frozenset[tuple[str, str]] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.keyids or self.identities)

    def include(self, identity: object) -> bool:
        """Whether an actor `identity` (section 4.4) is among the signers (section 8.3)."""
        if not isinstance(identity, dict):
            return False
        return (
            identity.get("keyId") in self.keyids
            or (
                identity.get("issuer"),
                identity.get("subject"),
            )
            in self.identities
        )

    def as_identities(self) -> list[dict[str, str]]:
        """Each signer as the `identity` of an actor states it (section 4.4), in a fixed order."""
        found = [{"keyId": keyid} for keyid in self.keyids]
        found += [{"issuer": issuer, "subject": subject} for issuer, subject in self.identities]
        return sorted(found, key=lambda identity: json.dumps(identity, sort_keys=True))


NOBODY = Signers()  # an unsigned document


@dataclass
class Document:
    """The records of a single record, a bundle or a passport, after the schema check passed."""

    entries: list[Entry]
    container: bool = True  # False for a single record: no rules across records apply
    passport: Record | None = None  # the predicate, for passports
    # the digests of the statement's subjects, empty for a subject without one
    subjects: list[dict[str, str]] = field(default_factory=list)
    signers: Signers = NOBODY  # who signed the envelope around it, as verified
    enveloped: bool = False  # in a DSSE envelope or Sigstore bundle with a signature
    verified: bool = False  # and every signature of it is verified
    _by_id: dict[str, list[Entry]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        for entry in self.entries:
            self._by_id.setdefault(entry.record["id"], []).append(entry)

    @classmethod
    def of(
        cls,
        document: Record,
        *,
        signers: Signers = NOBODY,
        enveloped: bool = False,
        verified: bool = False,
    ) -> "Document":
        """The records of a single record, bundle or passport; `signers` signed its envelope."""
        if document.get("_type") == STATEMENT_TYPE:
            predicate: Record = document["predicate"]
            # Appendix B covers only the predicate, so the statement's subject is read defensively.
            subject = document.get("subject")
            subjects: list[dict[str, str]] = [
                s["digest"] if isinstance(s, dict) and isinstance(s.get("digest"), dict) else {}
                for s in (subject if isinstance(subject, list) else [])
            ]
            entries = _entries(predicate["records"], "$.predicate.records")
            return cls(entries, passport=predicate, subjects=subjects, signers=signers,
                       enveloped=enveloped, verified=verified)  # fmt: skip
        if document["type"] == "bundle":
            return cls(_entries(document["records"], "$.records"), signers=signers)
        return cls([Entry(document, "$")], container=False, signers=signers)

    @classmethod
    def of_records(cls, records: list[Record], *, signers: Signers = NOBODY) -> "Document":
        """Records at hand that no bundle or passport holds yet."""
        return cls(_entries(records, "$.records"), signers=signers)

    def resolve(self, reference: str) -> list[Entry]:
        """Every record a reference names; more than one only for records in several states."""
        base, _, rest = reference.partition("@")
        version = rest.partition("#")[0]
        candidates = self._by_id.get(base, [])
        if version:
            return [e for e in candidates if str(e.record.get("version")) == version]
        return [e for e in candidates if "version" not in e.record]

    def record(self, reference: str) -> Record | None:
        """The record a reference names, or None if it does not resolve."""
        found = self.resolve(reference)
        return found[0].record if found else None

    def of_type(self, kind: str) -> Iterator[Entry]:
        return (entry for entry in self.entries if entry.record["type"] == kind)

    def references(self) -> Iterator[Reference]:
        """Every reference in the document, in document order."""
        for entry in self.entries:
            kind = entry.record["type"]
            yield from _references(entry.record, REFERENCE_FIELDS[kind], entry.path)
            if kind in NESTED_REFERENCES:
                yield from _nested(entry.record, *NESTED_REFERENCES[kind], entry.path)
        if self.passport is not None:
            yield from _references(self.passport, PASSPORT_REFERENCE_FIELDS, "$.predicate")
            yield from _nested(self.passport, *PASSPORT_NESTED_REFERENCE, "$.predicate")


def _entries(records: list[Record], path: str) -> list[Entry]:
    return [Entry(record, f"{path}[{index}]") for index, record in enumerate(records)]


def _references(record: Record, fields: tuple[str, ...], path: str) -> Iterator[Reference]:
    for name in fields:
        value = record.get(name)
        if isinstance(value, str):
            yield Reference(value, f"{path}.{name}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield Reference(item, f"{path}.{name}[{index}]")


def _nested(record: Record, items: str, field: str, path: str) -> Iterator[Reference]:
    for index, item in enumerate(record.get(items, [])):
        if field in item:
            yield Reference(item[field], f"{path}.{items}[{index}].{field}")
