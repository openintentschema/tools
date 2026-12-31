"""What the caller expects beside conformance: who signed a document, and which files a passport is
about. An unmet expectation is no violation of the specification, so it is no `Report`."""

from collections.abc import Iterable, Mapping

from ois_tools.report import Result
from ois_tools.signing import SigningError


def parse_signer(text: str) -> dict[str, str]:
    """ISSUER=SUBJECT of a certificate, whose issuer is a web address, or otherwise a key id."""
    issuer, _, subject = text.partition("=")
    if text and not issuer.startswith(("https://", "http://")):
        return {"keyId": text}
    if not subject:
        raise SigningError(f"{text!r}: expected ISSUER=SUBJECT or a key id as signer")
    return {"issuer": issuer, "subject": subject}


def unmet(
    result: Result, signers: Iterable[Mapping[str, str]], artifacts: Mapping[str, str]
) -> list[str]:
    """Each of `signers` that did not sign, and each file of `artifacts` (name to SHA-256) the
    passport does not name."""
    why = " did not sign it" if result.signers else ": no verified signature"
    messages = [
        f"expected signer {_name(signer)}{why}"
        for signer in signers
        if signer not in result.signers
    ]
    named = [digest.get("sha256") for digest in result.subjects]
    messages += [
        f"{name} (sha256 {digest}) is not a file this passport names"
        for name, digest in artifacts.items()
        if digest not in named
    ]
    return messages


def _name(signer: Mapping[str, str]) -> str:
    if "keyId" in signer:
        return f"key {signer['keyId']}"
    return f"{signer['subject']} ({signer['issuer']})"
