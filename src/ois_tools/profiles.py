"""Profiles this validator knows (section 10.2). A profile applies when a record lists it or the
verifier asks for it; its rules are reported as violations under the profile's rule IDs."""

from collections.abc import Iterable, Iterator

from ois_tools.document import Document, Record
from ois_tools.report import Level, Report

REGULATED = "https://openintentschema.io/profiles/regulated/v0.2"
AUTONOMY = "https://openintentschema.io/profiles/autonomy/v0.1"
AUTONOMY_EXTENSION = "io.openintentschema.autonomy"
NAMES = {"regulated/v0.2": REGULATED, "autonomy/v0.1": AUTONOMY}
BEFORE_SIGNING = frozenset({"regulated/P3"})  # rules a document can meet only once it is signed


class ProfileError(ValueError):
    """The profile is not known."""


def resolve(name: str) -> str:
    """The URI of a profile given by URI or short name, such as `regulated/v0.2`."""
    uri = NAMES.get(name, name)
    if uri not in NAMES.values():
        known = ", ".join(NAMES)
        raise ProfileError(f"unknown profile {name!r}; known: {known}")
    return uri


def check(document: Document, profiles: Iterable[str] = ()) -> Iterator[Report]:
    asked = set(profiles)
    listed = {uri for entry in document.entries for uri in entry.record.get("profiles", [])}
    if REGULATED in asked | listed:
        yield from _regulated(document)
    yield from _autonomy(document, every_agent=AUTONOMY in asked)


def autonomy_level(actor: Record) -> int | None:
    """The autonomy level an actor carries in the profile's extension, if it is one of 0 to 3."""
    extensions = actor.get("extensions")
    extension = extensions.get(AUTONOMY_EXTENSION) if isinstance(extensions, dict) else None
    level = extension.get("level") if isinstance(extension, dict) else None
    return level if type(level) is int and 0 <= level <= 3 else None


def _autonomy(document: Document, every_agent: bool) -> Iterator[Report]:
    """A1 applies to the agents that list the profile, or to every agent when the verifier asks."""
    for entry in document.of_type("actor"):
        actor = entry.record
        applies = every_agent or AUTONOMY in actor.get("profiles", [])
        if actor["kind"] == "agent" and applies and autonomy_level(actor) is None:
            message = (
                f"an agent carries its autonomy level, 0 to 3, in extensions.{AUTONOMY_EXTENSION}"
            )
            yield Report(Level.VIOLATION, "autonomy/A1", message, entry.path)


def _regulated(document: Document) -> Iterator[Report]:
    for entry in document.of_type("intent"):
        if "risk" not in entry.record:
            yield _violation("P1", "an intent carries risk", entry.path)
    if document.container:
        for entry in document.of_type("decision"):
            decision = entry.record
            if decision["gate"] not in ("intent-approval", "release"):
                continue
            actor = document.record(decision["decidedBy"])
            if actor is not None and actor["type"] == "actor" and actor["kind"] != "human":
                kind = (
                    f"an {actor['kind']}" if actor["kind"][0] in "aeiou" else f"a {actor['kind']}"
                )
                message = f"a {decision['gate']} decision is made by a human, not {kind}"
                yield _violation("P2", message, f"{entry.path}.decidedBy")
        for entry in document.of_type("evidence"):
            for index, reference in enumerate(entry.record.get("inputs", [])):
                dataset = document.record(reference)
                if (
                    dataset is not None
                    and dataset["type"] == "artifact"
                    and dataset["kind"] == "dataset"
                    and dataset.get("classification") == "production"
                ):
                    message = f"no production dataset as test input: {reference}"
                    yield _violation("P4", message, f"{entry.path}.inputs[{index}]")
    if document.passport is not None and not document.enveloped:
        yield _violation("P3", "a passport is signed (DSSE envelope or Sigstore bundle)", "$")


def _violation(rule: str, message: str, path: str) -> Report:
    return Report(Level.VIOLATION, f"regulated/{rule}", message, path)
