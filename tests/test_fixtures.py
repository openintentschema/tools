"""The conformance fixtures (section 11.3): exactly the (rule, level) pairs of the manifest, for the
rules in IMPLEMENTED."""

import json
from pathlib import Path
from typing import Any

import pytest

from ois_tools import validate
from ois_tools.coverage import passport_coverage
from ois_tools.keyless import load_trusted_roots
from ois_tools.signing import load_public_key

FIXTURES = Path(__file__).parent / "fixtures"
IMPLEMENTED = {
    "schema",
    "signature",
    *(f"R{n}" for n in range(1, 22) if n not in (6, 7)),
    *(f"regulated/P{n}" for n in range(1, 5)),
    "autonomy/A1",
}

_MANIFEST: dict[str, Any] = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
MANIFEST: list[dict[str, Any]] = _MANIFEST["fixtures"]
TRUSTED = [load_public_key((FIXTURES / path).read_bytes()) for path in _MANIFEST["trustedKeys"]]
ROOTS = load_trusted_roots(str(FIXTURES / path) for path in _MANIFEST["trustedRoots"])


@pytest.mark.parametrize("entry", MANIFEST, ids=[entry["path"] for entry in MANIFEST])
def test_fixture(entry: dict[str, Any]) -> None:
    document = json.loads((FIXTURES / entry["path"]).read_text(encoding="utf-8"))
    expected = {(e["rule"], e["level"]) for e in entry["expect"] if e["rule"] in IMPLEMENTED}
    result = validate(document, trusted_keys=TRUSTED, trusted_roots=ROOTS)
    reported = {(r.rule, str(r.level)) for r in result.reports}
    assert reported == expected, entry["description"]


COVERED = [entry for entry in MANIFEST if "coverage" in entry]


@pytest.mark.parametrize("entry", COVERED, ids=[entry["path"] for entry in COVERED])
def test_coverage_of_a_fixture(entry: dict[str, Any]) -> None:
    document = json.loads((FIXTURES / entry["path"]).read_text(encoding="utf-8"))
    result = passport_coverage(document, TRUSTED, ROOTS)
    each = result.per_intent()
    found = result.measurements()
    if any("subject" in expected for expected in entry["coverage"]):
        found += [m for intent, part in each.items() for m in part.measurements(intent)]
    assert [{k: v for k, v in m.items() if k != "method"} for m in found] == entry["coverage"]


def test_every_fixture_is_in_the_manifest() -> None:
    fixtures = [p for folder in ("valid", "invalid") for p in (FIXTURES / folder).glob("**/*.json")]
    on_disk = {str(p.relative_to(FIXTURES)) for p in fixtures}
    assert on_disk == {entry["path"] for entry in MANIFEST}
