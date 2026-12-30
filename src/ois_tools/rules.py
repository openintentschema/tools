"""Integrity rules of spec section 5 on input that passed the schema, read as fixtures/README.md in
the specification fixes. A check skips what an unresolved reference hides; R10 reports it."""

from collections.abc import Callable, Iterator
from datetime import datetime

from ois_tools import digests
from ois_tools.document import Document, Entry, Record
from ois_tools.report import Level, Report

Rule = Callable[[Document], Iterator[Report]]


def r1_approval(document: Document) -> Iterator[Report]:
    """R1: an approved intent has an approved intent-approval decision bound to its digest.

    The approving actor SHOULD be human (info).
    """
    for entry in document.of_type("intent"):
        intent = entry.record
        if intent["status"] != "approved":
            continue
        subject = f"{intent['id']}@{intent['version']}"
        approvals = [
            decision
            for decision in document.of_type("decision")
            if decision.record["gate"] == "intent-approval"
            and decision.record["subject"] == subject
            and decision.record["outcome"] == "approved"
            and digests.equal(decision.record.get("subjectDigest", {}), intent["digest"])
        ]
        if not approvals:
            message = (
                f"{subject} is approved, but no intent-approval decision approves it "
                "with a subjectDigest equal to its digest"
            )
            yield Report(Level.VIOLATION, "R1", message, entry.path)
        for decision in approvals:
            decided_by = decision.record["decidedBy"]
            if _is_human(document, decided_by) is False:
                message = f"{subject} SHOULD be approved by a human, not {decided_by}"
                yield Report(Level.INFO, "R1", message, f"{decision.path}.decidedBy")


def r2_criterion_references(document: Document) -> Iterator[Report]:
    """R2: a criterion reference names a key that exists in that intent version."""
    for reference in document.references():
        intent_ref, _, key = reference.value.partition("#")
        intent = document.record(intent_ref) if key else None
        if intent is not None and criterion(intent, key) is None:
            message = f"{intent_ref} has no criterion {key!r}"
            yield Report(Level.VIOLATION, "R2", message, reference.path)


def r3_evidence_targets(document: Document) -> Iterator[Report]:
    """R3: evidence names an artifact of kind test as test, and code or build as subject."""
    for entry in document.of_type("evidence"):
        for name, kinds in (("test", ("test",)), ("subject", ("code", "build"))):
            if name not in entry.record:
                continue
            target = document.record(entry.record[name])
            if target is not None and (target["type"] != "artifact" or target["kind"] not in kinds):
                expected = " or ".join(kinds)
                message = f"{name} must be an artifact of kind {expected}, not {_kind(target)}"
                yield Report(Level.VIOLATION, "R3", message, f"{entry.path}.{name}")


def r4_derivation(document: Document) -> Iterator[Report]:
    """R4: a test derived from the intent saw the criterion and no code.

    Its context includes the criterion, or a version of the intent whose criterion with the same
    key has the same digest or carries over to it, and no artifact of kind code.
    """
    for entry, intent, required, test in _derived_from_intent(document):
        for message in _r4(document, entry.record, intent, required, test):
            yield Report(Level.VIOLATION, "R4", message, f"{entry.path}.derivedFrom")


def r5_independence(document: Document) -> Iterator[Report]:
    """R5: a test derived from the intent was not produced by the actor that produced the
    subject, in any version."""
    for entry, _, _, test in _derived_from_intent(document):
        if (message := _r5(document, entry.record, test)) is not None:
            yield Report(Level.VIOLATION, "R5", message, f"{entry.path}.derivedFrom")


def derivation_problems(document: Document, evidence: Record) -> list[str]:
    """Why `evidence` may not claim derivedFrom intent under R4 and R5; empty if it may."""
    parts = _derivation(document, evidence)
    if parts is None:
        return [f"{evidence['criterion']} or test {evidence['test']} does not resolve"]
    intent, required, test = parts
    r5 = _r5(document, evidence, test)
    return [*_r4(document, evidence, intent, required, test), *([r5] if r5 else [])]


def _r4(
    document: Document, evidence: Record, intent: Record, required: Record, test: Record
) -> Iterator[str]:
    context = test.get("context", [])
    if not context:
        yield f"test {test['id']} has no context"
        return
    for reference in context:
        seen = document.record(reference)
        if seen is not None and seen["type"] == "artifact" and seen["kind"] == "code":
            yield f"the context of test {test['id']} includes code {reference}"
    if not any(_covers(document, reference, intent, required) for reference in context):
        yield (
            f"the context of test {test['id']} includes neither {evidence['criterion']} "
            "nor a version of the intent with the same criterion digest, "
            "nor an earlier one it carries over from"
        )


def _r5(document: Document, evidence: Record, test: Record) -> str | None:
    subject = document.record(evidence.get("subject", ""))
    if subject is None or subject["type"] != "artifact":
        return None
    producer = _actor_id(test["producedBy"])
    if producer == _actor_id(subject["producedBy"]):
        return f"test and subject are both produced by {producer}"
    return None


def r8_production_data(document: Document) -> Iterator[Report]:
    """R8: evidence that uses a production dataset is reported (warning)."""
    for entry in document.of_type("evidence"):
        for index, reference in enumerate(entry.record.get("inputs", [])):
            dataset = document.record(reference)
            if (
                dataset is not None
                and dataset["type"] == "artifact"
                and dataset.get("classification") == "production"
            ):
                message = f"input {reference} is a dataset classified as production"
                yield Report(Level.WARNING, "R8", message, f"{entry.path}.inputs[{index}]")


def r9_waivers(document: Document) -> Iterator[Report]:
    """R9: a waiver SHOULD be made by a human (info). The rationale is in Appendix B."""
    for entry in document.of_type("decision"):
        decided_by = entry.record["decidedBy"]
        if entry.record["outcome"] == "waived" and _is_human(document, decided_by) is False:
            message = f"a waiver SHOULD be made by a human, not {decided_by}"
            yield Report(Level.INFO, "R9", message, f"{entry.path}.decidedBy")


def r10_resolution(document: Document) -> Iterator[Report]:
    """R10: every reference resolves to exactly one record; no conflicting duplicates."""
    for reference in document.references():
        if not document.resolve(reference.value):
            yield Report(
                Level.VIOLATION, "R10", f"{reference.value} resolves to no record", reference.path
            )
    seen: dict[tuple[str, str], tuple[Record, str]] = {}
    for entry in document.entries:
        key = (entry.record["id"], str(entry.record.get("version", "")))
        if key not in seen:
            seen[key] = (content(entry.record), entry.path)
        elif seen[key][0] != content(entry.record):
            message = f"same id as {seen[key][1]}, but different content"
            yield Report(Level.VIOLATION, "R10", message, entry.path)


def r11_revocation(document: Document) -> Iterator[Report]:
    """R11: an evidence-revocation decision revokes evidence. Rationale and outcome are in
    Appendix B."""
    for entry in document.of_type("decision"):
        if entry.record["gate"] != "evidence-revocation":
            continue
        subject = document.record(entry.record["subject"])
        if subject is not None and subject["type"] != "evidence":
            message = f"evidence-revocation must have evidence as subject, not {_kind(subject)}"
            yield Report(Level.VIOLATION, "R11", message, f"{entry.path}.subject")


def r12_context_attestation(document: Document) -> Iterator[Report]:
    """R12: a context counts as attested only if another actor recorded it and signed the bundle
    or passport that carries it. Otherwise it is self-declared (warning)."""
    for entry in document.of_type("artifact"):
        reason = self_declared(entry.record, document)
        if reason is not None:
            message = f"context is self-declared: {reason}"
            yield Report(Level.WARNING, "R12", message, f"{entry.path}.context")


def r13_open_findings(document: Document) -> Iterator[Report]:
    """R13: a passport lists an intent that a current, unresolved high or critical finding
    references directly or through a criterion (warning)."""
    if document.passport is None:
        return
    findings = list(document.of_type("finding"))
    superseded = {f.record["supersedes"] for f in findings if "supersedes" in f.record}
    for index, listed in enumerate(document.passport["intents"]):
        for entry in findings:
            finding = entry.record
            if finding["id"] in superseded or finding["severity"] not in ("high", "critical"):
                continue
            concerns = finding.get("intent") == listed or (
                finding.get("criterion", "").partition("#")[0] == listed
            )
            if concerns and not _resolved(document, finding):
                message = f"{listed} has an open {finding['severity']} finding {finding['id']}"
                yield Report(Level.WARNING, "R13", message, f"$.predicate.intents[{index}]")


def r14_finding_chain(document: Document) -> Iterator[Report]:
    """R14: a finding has at most one superseding finding."""
    first: dict[str, str] = {}
    for entry in document.of_type("finding"):
        previous = entry.record.get("supersedes")
        if previous is None:
            continue
        if previous in first:
            message = f"{previous} is already superseded by the finding at {first[previous]}"
            yield Report(Level.VIOLATION, "R14", message, f"{entry.path}.supersedes")
        else:
            first[previous] = entry.path


def r15_passport_intents(document: Document) -> Iterator[Report]:
    """R15: a passport lists approved intent versions that are not withdrawn, and SHOULD list the
    latest version approved before issuedAt (info)."""
    if document.passport is None:
        return
    issued_at = _time(document.passport["issuedAt"])
    for index, listed in enumerate(document.passport["intents"]):
        intent = document.record(listed)
        if intent is None or intent["type"] != "intent":
            continue
        path = f"$.predicate.intents[{index}]"
        later = [
            e.record
            for e in document.of_type("intent")
            if e.record["id"] == intent["id"] and e.record["version"] > intent["version"]
        ]
        withdrawn = [r["version"] for r in later if r["status"] == "withdrawn"]
        if intent["status"] != "approved":
            message = f"{listed} is {intent['status']}, not approved"
            yield Report(Level.VIOLATION, "R15", message, path)
        elif withdrawn:
            message = f"{listed} is withdrawn by version {min(withdrawn)}"
            yield Report(Level.VIOLATION, "R15", message, path)
        elif newer := [r["version"] for r in later if _approved_before(document, r, issued_at)]:
            message = f"{listed} SHOULD be the latest approved version, which is {max(newer)}"
            yield Report(Level.INFO, "R15", message, path)


def r16_release_decision(document: Document) -> Iterator[Report]:
    """R16: a passport carries an approved or passed release decision for a build that covers
    every subject of the statement, by its own digest or that of one of its inputs."""
    if document.passport is None or released_build(document, document.subjects) is not None:
        return
    message = (
        "no release decision with outcome approved or passed for a build "
        "that covers every subject of the statement"
    )
    yield Report(Level.VIOLATION, "R16", message, "$.predicate.records")


def r17_digests(document: Document) -> Iterator[Report]:
    """R17: intent and criterion digests match their content (section 6.4)."""
    for entry in document.of_type("intent"):
        intent = entry.record
        for index, item in enumerate(intent["criteria"]):
            stored = item.get("digest", {}).get("sha256")
            if stored is not None and stored != digests.criterion_sha256(item):
                message = f"criterion {item['key']!r}: sha256 does not match its content"
                yield Report(
                    Level.VIOLATION, "R17", message, f"{entry.path}.criteria[{index}].digest"
                )
        stored = intent.get("digest", {}).get("sha256")
        if stored is not None and stored != digests.intent_sha256(intent):
            message = "sha256 does not match the intent's content"
            yield Report(Level.VIOLATION, "R17", message, f"{entry.path}.digest")


def r18_delegation(document: Document) -> Iterator[Report]:
    """R18: a decision that names an authority rests on an approved delegation to its deciding
    actor that grants its gate, subject and models and holds when it is decided. A delegation
    rests on none and names another actor than its own; a withdrawal names a delegation. Both
    SHOULD be made by a human (info)."""
    for entry in document.of_type("decision"):
        decision = entry.record
        if "authority" in decision:
            for message in _authority(document, decision):
                yield Report(Level.VIOLATION, "R18", message, f"{entry.path}.authority")
        if decision["gate"] not in ("delegation", "delegation-revocation"):
            continue
        if _is_human(document, decision["decidedBy"]) is False:
            message = f"a {decision['gate']} SHOULD be made by a human, not {decision['decidedBy']}"
            yield Report(Level.INFO, "R18", message, f"{entry.path}.decidedBy")
        subject = document.record(decision["subject"])
        if decision["gate"] == "delegation-revocation":
            if subject is not None and subject.get("gate") != "delegation":
                message = f"a delegation-revocation withdraws a delegation, not {_gate(subject)}"
                yield Report(Level.VIOLATION, "R18", message, f"{entry.path}.subject")
            continue
        if "authority" in decision:
            message = "a delegation rests on no delegation: a delegate cannot pass its authority on"
            yield Report(Level.VIOLATION, "R18", message, f"{entry.path}.authority")
        if subject is not None and subject["type"] != "actor":
            message = f"a delegation names an actor, not {_kind(subject)}"
            yield Report(Level.VIOLATION, "R18", message, f"{entry.path}.subject")
        elif _actor_id(decision["subject"]) == _actor_id(decision["decidedBy"]):
            message = f"{decision['decidedBy']} delegates to itself"
            yield Report(Level.VIOLATION, "R18", message, f"{entry.path}.subject")


def _authority(document: Document, decision: Record) -> Iterator[str]:
    """Why the record a decision names as authority does not carry it (R18)."""
    delegation = document.record(decision["authority"])
    if delegation is None:
        return
    name = delegation["id"]
    if delegation["type"] != "decision" or delegation["gate"] != "delegation":
        yield f"{name} is no delegation, but {_gate(delegation)}"
        return
    grants = delegation["grants"]
    if delegation["outcome"] != "approved":
        yield f"delegation {name} is {delegation['outcome']}, not approved"
    if delegation["subject"] != decision["decidedBy"]:
        yield f"delegation {name} is to {delegation['subject']}, not to {decision['decidedBy']}"
    if decision["gate"] not in grants["gates"]:
        yield f"delegation {name} does not grant the gate {decision['gate']}"
    if "subjects" in grants and decision["subject"] not in grants["subjects"]:
        yield f"delegation {name} does not cover the subject {decision['subject']}"
    if "models" in grants:
        for model in decision.get("models", []):
            if model not in grants["models"]:
                yield f"delegation {name} does not cover the model {model}"
    decided = _time(decision["decidedAt"])
    if _time(delegation["decidedAt"]) > decided:
        yield f"delegation {name} was decided at {delegation['decidedAt']}, after this decision"
    if "validUntil" in grants and _time(grants["validUntil"]) < decided:
        yield f"delegation {name} ended at {grants['validUntil']}, before this decision"
    for entry in document.of_type("decision"):
        withdrawal = entry.record
        if (
            withdrawal["gate"] == "delegation-revocation"
            and withdrawal["subject"] == name
            and _time(withdrawal["decidedAt"]) <= decided
        ):
            yield (
                f"delegation {name} was withdrawn at {withdrawal['decidedAt']} by "
                f"{withdrawal['id']}, no later than this decision"
            )


def r19_models(document: Document) -> Iterator[Report]:
    """R19: `models` lists actors of kind model, and an artifact produced or a decision made by
    an agent lists at least one."""
    by = {"artifact": "producedBy", "decision": "decidedBy"}
    for entry in document.entries:
        record = entry.record
        if record["type"] not in ("intent", "artifact", "decision"):
            continue
        for index, reference in enumerate(record.get("models", [])):
            model = document.record(reference)
            if model is not None and (model["type"] != "actor" or model["kind"] != "model"):
                message = f"models lists actors of kind model, not {_a(_kind(model))}"
                yield Report(Level.VIOLATION, "R19", message, f"{entry.path}.models[{index}]")
        actor = document.record(record[by[record["type"]]]) if record["type"] in by else None
        if (
            "models" not in record
            and actor is not None
            and actor["type"] == "actor"
            and actor["kind"] == "agent"
        ):
            name = by[record["type"]]
            message = f"{name} is an agent, so the {record['type']} names the models it ran on"
            yield Report(Level.VIOLATION, "R19", message, entry.path)


def r20_restatement(document: Document) -> Iterator[Report]:
    """R20: `restates` names the criterion with the same key in an earlier version of the same
    intent, with the same kind and target. Without another digest it says nothing (info)."""
    for entry in document.of_type("intent"):
        for index, item in enumerate(entry.record["criteria"]):
            if "restates" not in item:
                continue
            path = f"{entry.path}.criteria[{index}].restates"
            earlier, problems = _restatement(document, entry.record, item)
            for message in problems:
                yield Report(Level.VIOLATION, "R20", message, path)
            if not problems and earlier is not None and _same_digest(earlier, item):
                message = (
                    f"{item['restates']} has the same digest, so the criterion carries over "
                    "and SHOULD NOT restate it"
                )
                yield Report(Level.INFO, "R20", message, path)


RECORD_RULES: tuple[Rule, ...] = (r17_digests,)  # also for a single record
CONTAINER_RULES: tuple[Rule, ...] = (
    r1_approval,
    r2_criterion_references,
    r3_evidence_targets,
    r4_derivation,
    r5_independence,
    r8_production_data,
    r9_waivers,
    r10_resolution,
    r11_revocation,
    r12_context_attestation,
    r13_open_findings,
    r14_finding_chain,
    r15_passport_intents,
    r16_release_decision,
    r18_delegation,
    r19_models,
    r20_restatement,
)  # bundles and passports only; R21 is in declared.py


def check(document: Document) -> Iterator[Report]:
    for rule in RECORD_RULES:
        yield from rule(document)
    if document.container:
        for rule in CONTAINER_RULES:
            yield from rule(document)


def released_build(document: Document, subjects: list[dict[str, str]]) -> Record | None:
    """R16: the build of an approved or passed release decision that covers every subject digest,
    by its own digest or that of an artifact its inputs list; of several, the one decided last."""
    found: list[tuple[datetime, Record]] = []
    for entry in document.of_type("decision"):
        decision = entry.record
        if decision["gate"] != "release" or decision["outcome"] not in ("approved", "passed"):
            continue
        build = document.record(decision["subject"])
        if build is None or build["type"] != "artifact" or build["kind"] != "build":
            continue
        parts = [document.record(reference) for reference in build.get("inputs", [])]
        released = [build["digest"]] + [
            part["digest"] for part in parts if part is not None and part["type"] == "artifact"
        ]
        if subjects and all(
            any(digests.equal(digest, subject) for digest in released) for subject in subjects
        ):
            found.append((_time(decision["decidedAt"]), build))
    return max(found, key=lambda item: item[0])[1] if found else None


def self_declared(artifact: Record, document: Document) -> str | None:
    """R12: why an artifact's context is self-declared, or None if it has none or it is attested:
    recorded by another actor whose `identity` signed the document: its key id under a trusted
    key, or its certificate issuer and subject under a trusted root."""
    if "context" not in artifact:
        return None
    recorder = artifact.get("contextRecordedBy")
    if recorder is None:
        return "no contextRecordedBy"
    if _actor_id(recorder) == _actor_id(artifact["producedBy"]):
        return "recorded by its own producer"
    actor = document.record(recorder)
    if (
        actor is not None
        and actor["type"] == "actor"
        and document.signers.include(actor.get("identity"))
    ):
        return None
    if not document.signers:
        return f"the document is not signed by {recorder}"
    return f"no verified signature by {recorder} among the document's signatures"


def criterion(record: Record, key: str) -> Record | None:
    """The criterion with that key, if the record is an intent that has one."""
    if record["type"] != "intent":
        return None
    return next((c for c in record["criteria"] if c["key"] == key), None)


def _split(reference: str) -> tuple[str, str, str]:
    """The id, version and criterion key of a reference; empty where it names none."""
    base, _, rest = reference.partition("@")
    version, _, key = rest.partition("#")
    return base, version, key


def version_number(version: str) -> int | None:
    """The version a reference names, or None if it is no number Python reads."""
    try:
        return int(version)
    except ValueError:
        return None


def carries_over(document: Document, intent: str, key: str, earlier: int, later: int) -> bool:
    """Section 6.3: whether the criterion of an earlier version stands for that of a later one,
    in any number of steps, each an equal digest or a `restates` that meets R20."""
    versions: dict[int, Record] = {}
    for entry in document.of_type("intent"):
        if entry.record["id"] == intent and earlier <= entry.record["version"] <= later:
            versions.setdefault(entry.record["version"], entry.record)
    reached: dict[int, Record] = {}
    for version in sorted(versions):
        item = criterion(versions[version], key)
        if item is None:
            continue
        if version == earlier or any(_same_digest(seen, item) for seen in reached.values()):
            reached[version] = item
        elif "restates" in item and version_number(_split(item["restates"])[1]) in reached:
            _, problems = _restatement(document, versions[version], item)
            if not problems:
                reached[version] = item
    return earlier in reached and later in reached


def _restatement(
    document: Document, intent: Record, item: Record
) -> tuple[Record | None, list[str]]:
    """The criterion that `item` of `intent` restates, if it resolves, and how that breaks R20."""
    base, version, key = _split(item["restates"])
    number, problems = version_number(version), []
    if base != intent["id"]:
        problems.append(f"{item['restates']} is a criterion of another intent")
    elif number is None or number >= intent["version"]:
        problems.append(f"{item['restates']} is not in an earlier version")
    if key != item["key"]:
        problems.append(f"{item['restates']} has another key than {item['key']!r}")
    earlier = document.record(f"{base}@{version}")
    restated = criterion(earlier, key) if earlier is not None else None
    if restated is not None:
        problems += [
            f"{item['restates']} has another {name}, so this criterion changes more than wording"
            for name in ("kind", "target")
            if restated.get(name) != item.get(name)
        ]
    return restated, problems


def _same_digest(a: Record, b: Record) -> bool:
    """Whether two criteria have the same digest, computed where a draft states none."""
    first, second = (c.get("digest") or {"sha256": digests.criterion_sha256(c)} for c in (a, b))
    return digests.equal(first, second)


def _derived_from_intent(document: Document) -> Iterator[tuple[Entry, Record, Record, Record]]:
    """Evidence with derivedFrom intent, with its intent version, criterion and test artifact,
    where all three resolve."""
    for entry in document.of_type("evidence"):
        if entry.record["derivedFrom"] == "intent":
            parts = _derivation(document, entry.record)
            if parts is not None:
                yield entry, *parts


def _derivation(document: Document, evidence: Record) -> tuple[Record, Record, Record] | None:
    """The intent version, criterion and test artifact of an evidence record, if all resolve."""
    intent_ref, _, key = evidence["criterion"].partition("#")
    intent = document.record(intent_ref)
    required = criterion(intent, key) if intent is not None else None
    test = document.record(evidence["test"])
    if intent is None or required is None or test is None or test["type"] != "artifact":
        return None
    return intent, required, test


def _covers(document: Document, reference: str, intent: Record, required: Record) -> bool:
    """Whether a context entry gives the producer the required criterion (R4)."""
    base, version, key = _split(reference)
    if base != intent["id"] or not version or key not in ("", required["key"]):
        return False
    if version == str(intent["version"]):
        return True
    other = document.record(f"{base}@{version}")
    seen = criterion(other, required["key"]) if other is not None else None
    if seen is None:
        return False
    number = version_number(version)
    return _same_digest(seen, required) or (
        number is not None
        and number < intent["version"]
        and carries_over(document, base, required["key"], number, intent["version"])
    )


def _actor_id(reference: str) -> str:
    return reference.partition("@")[0]


def _is_human(document: Document, reference: str) -> bool | None:
    """Whether a reference names a human actor; None if it does not resolve to an actor."""
    actor = document.record(reference)
    if actor is None or actor["type"] != "actor":
        return None
    return bool(actor["kind"] == "human")


def _resolved(document: Document, finding: Record) -> bool:
    """R14: an approved finding-resolution decision for the finding, by an actor that produced,
    recorded or decided none of the records in its resolvedBy."""
    involved = set()
    for reference in finding.get("resolvedBy", []):
        record = document.record(reference)
        for name in ("producedBy", "recordedBy", "decidedBy"):
            if record is not None and name in record:
                involved.add(_actor_id(record[name]))
    return any(
        d.record["gate"] == "finding-resolution"
        and d.record["outcome"] == "approved"
        and d.record["subject"] == finding["id"]
        and _actor_id(d.record["decidedBy"]) not in involved
        for d in document.of_type("decision")
    )


def _approved_before(document: Document, intent: Record, moment: datetime) -> bool:
    """Whether an intent version is approved by an intent-approval decision made before moment."""
    subject = f"{intent['id']}@{intent['version']}"
    return intent["status"] == "approved" and any(
        d.record["gate"] == "intent-approval"
        and d.record["outcome"] == "approved"
        and d.record["subject"] == subject
        and _time(d.record["decidedAt"]) < moment
        for d in document.of_type("decision")
    )


def _time(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp)


def _a(noun: str) -> str:
    return f"an {noun}" if noun[0] in "aeiou" else f"a {noun}"


def _gate(record: Record) -> str:
    """`a decision with gate merge`, or `an artifact`."""
    return _a(record["type"]) + (f" with gate {record['gate']}" if "gate" in record else "")


def _kind(record: Record) -> str:
    return f"{record['type']} of kind {record['kind']}" if "kind" in record else record["type"]


def content(record: Record) -> Record:
    """What R10 compares: intents without status and digests, every other record in full."""
    if record["type"] != "intent":
        return record
    compared = {k: v for k, v in record.items() if k not in ("status", "digest")}
    criteria = compared.get("criteria")
    if isinstance(criteria, list):
        compared["criteria"] = [
            {k: v for k, v in c.items() if k != "digest"} if isinstance(c, dict) else c
            for c in criteria
        ]
    return compared
