"""Digests of criteria and intents (spec section 6.4), over their RFC 8785 canonical form."""

import hashlib
import unicodedata
from typing import Any

import rfc8785

Digest = dict[str, str]  # in-toto DigestSet: algorithm -> lowercase hex

CRITERION_FIELDS = ("key", "statement", "notation", "kind", "target", "language")


def normal_form(statement: str) -> str:
    """A statement as its criterion digest reads it: NFC, LF line ends, no white space at the end
    of a line, no empty lines at the start or the end."""
    text = unicodedata.normalize("NFC", statement).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def criterion_sha256(criterion: dict[str, Any]) -> str:
    """Over the criterion's own key, statement in normal form, notation, kind, target and
    language."""
    fields = {k: criterion[k] for k in CRITERION_FIELDS if k in criterion}
    if isinstance(fields.get("statement"), str):
        fields["statement"] = normal_form(fields["statement"])
    return hashlib.sha256(rfc8785.dumps(fields)).hexdigest()


def intent_sha256(intent: dict[str, Any]) -> str:
    """Over the intent without its top-level digest and status, criterion digests included."""
    content = {k: v for k, v in intent.items() if k not in ("digest", "status")}
    return hashlib.sha256(rfc8785.dumps(content)).hexdigest()


def equal(a: Digest, b: Digest) -> bool:
    """Two digest sets name the same content: they share an algorithm and agree on each."""
    shared = a.keys() & b.keys()
    return bool(shared) and all(a[name] == b[name] for name in shared)
