"""R21: the coverage a passport declares under the method of Appendix D, compared with the one its
records show."""

import math
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from ois_tools.coverage import METHOD, NAMES, document_coverage
from ois_tools.document import Document
from ois_tools.report import Level, Report
from ois_tools.rules import released_build


@dataclass(frozen=True)
class Declared:
    """One entry of `assessments` under the method."""

    path: str
    name: str
    subject: str | None  # one intent version; None for all listed intents together
    value: object
    fault: str | None = None  # how it breaks R21
    unchecked: str | None = None  # why it cannot be compared


def compare(document: Document) -> list[Declared]:
    """Every entry of a passport under the method; none without a release subject (R16)."""
    if document.passport is None or released_build(document, document.subjects) is None:
        return []
    listed = [
        (f"$.predicate.assessments[{index}]", entry)
        for index, entry in enumerate(document.passport.get("assessments", []))
        if entry.get("method") == METHOD
    ]
    if not listed:
        return []
    result = document_coverage(document)
    each = result.per_intent()
    found = []
    for path, entry in listed:
        name, subject, value = entry["name"], entry.get("subject"), entry["value"]
        fault = None
        unchecked = _unchecked(document, name)
        if name not in NAMES:
            path, fault = f"{path}.name", f"the method defines no measurement {name}"
        elif subject is not None and subject not in document.passport["intents"]:
            path, fault = f"{path}.subject", f"{subject} is not one of the passport's intents"
        elif unchecked is None:
            part = result if subject is None else each.get(subject)
            computed = part.shares().get(name) if part is not None else None
            if not agrees(value, computed):
                shown = f"declared {name} {value}" + (f" of {subject}" if subject else "")
                path = f"{path}.value"
                fault = (
                    f"{shown}, but no criterion is in scope"
                    if computed is None
                    else f"{shown}, computed {float(round(computed, 4))}"
                )
        found.append(Declared(path, name, subject, value, fault, None if fault else unchecked))
    return found


def check(document: Document) -> Iterator[Report]:
    for entry in compare(document):
        if entry.fault is not None:
            yield Report(Level.VIOLATION, "R21", entry.fault, entry.path)
        elif entry.unchecked is not None:
            message = f"declared {entry.name} is not checked: {entry.unchecked}"
            yield Report(Level.INFO, "R21", message, entry.path)


def agrees(declared: object, computed: Fraction | None) -> bool:
    """Whether the two differ by at most half a unit of the last decimal place declared, counted as
    two places at least and four at most."""
    if (
        computed is None
        or not isinstance(declared, int | float)
        or isinstance(declared, bool)
        or not math.isfinite(declared)
    ):
        return False
    written = Decimal(str(declared)).normalize()
    exponent = written.as_tuple().exponent
    assert isinstance(exponent, int)  # finite
    places = max(2, min(4, -exponent))
    return abs(Fraction(written) - computed) <= Fraction(1, 2 * 10**places)


def _unchecked(document: Document, name: str) -> str | None:
    assert document.passport is not None
    if bundles := document.passport.get("bundles"):
        return f"the listed bundle {bundles[0]['location']} is not at hand"
    if name == "intentCoverageAttested" and not document.verified:
        if not document.enveloped:
            return "the passport is not signed"
        return "not every signature of the passport is verified"
    return None
