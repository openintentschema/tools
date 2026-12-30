"""Command line interface: ois validate FILE..."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from ois_tools.expectations import parse_signer, unmet
from ois_tools.keyless import load_trusted_roots
from ois_tools.profiles import ProfileError, resolve
from ois_tools.report import Level, Report, Result
from ois_tools.sarif import to_sarif
from ois_tools.signing import SigningError, TrustedKey, load_trusted
from ois_tools.validator import validate

EXIT_CONFORMS = 0
EXIT_VIOLATION = 1
EXIT_USAGE = 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ois validate",
        description="Validate OIS records, bundles and Quality Passports.",
    )
    parser.add_argument("files", nargs="+", metavar="FILE", help="JSON file, or - for stdin")
    parser.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    parser.add_argument(
        "--trusted-key",
        action="append",
        default=[],
        metavar="KEY",
        help="public key (PEM) to verify signatures; a directory of *.pub files, or KEYID=FILE",
    )
    parser.add_argument(
        "--trusted-root",
        action="append",
        default=[],
        metavar="FILE",
        help="Sigstore trusted root (JSON, or JSON lines from gh attestation trusted-root)",
    )
    parser.add_argument(
        "--profile",
        action="append",
        default=[],
        metavar="PROFILE",
        help="also check this profile, by URI or name (regulated/v0.3, autonomy/v0.2); "
        "records may list it too",
    )
    parser.add_argument(
        "--signer",
        action="append",
        default=[],
        metavar="SIGNER",
        help="who has to have signed: ISSUER=SUBJECT of a certificate, or a key id; "
        "each one given has to",
    )
    parser.add_argument(
        "--artifact",
        action="append",
        default=[],
        type=Path,
        metavar="FILE",
        help="a file the passport has to name by its digest; needs --signer, because anyone can "
        "write a passport about a file",
    )
    args = parser.parse_args(argv)
    if args.artifact and not args.signer:
        parser.error("--artifact needs --signer")
    try:
        signers = [parse_signer(text) for text in args.signer]
        artifacts = {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in args.artifact
        }
        profiles = [resolve(name) for name in args.profile]
        trusted = load_trusted(args.trusted_key)
        roots = load_trusted_roots(args.trusted_root)
    except (OSError, SigningError, ProfileError) as error:
        print(f"ois validate: {error}", file=sys.stderr)
        return EXIT_USAGE

    results: dict[str, Result] = {}
    texts: dict[str, str] = {}
    for name in args.files:
        try:
            text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"ois validate: {name}: {error}", file=sys.stderr)
            return EXIT_USAGE
        texts[name] = text
        results[name] = _validate_text(text, trusted, roots, profiles)
    unexpected = {name: unmet(result, signers, artifacts) for name, result in results.items()}

    if args.format == "sarif":
        sarif = to_sarif({name: (texts[name], result) for name, result in results.items()})
        print(json.dumps(sarif, indent=2))
        for name, messages in unexpected.items():
            for message in messages:
                print(f"ois validate: {name}: {message}", file=sys.stderr)
    elif args.format == "json":
        out = [
            {
                "file": name,
                "conforms": r.conforms,
                "signers": r.signers,
                "unmet": unexpected[name],
                "reports": [x.as_dict() for x in r.reports],
            }
            for name, r in results.items()
        ]
        print(json.dumps(out, indent=2))
    else:
        for name, result in results.items():
            for signer in result.signers:
                print(f"{name}: {_signature(signer)}")
            if not result.reports:
                print(f"{name}: conforms")
            for report in result.reports:
                print(f"{name}: {report.level} [{report.rule}] {report.path}: {report.message}")
            for message in unexpected[name]:
                print(f"{name}: {message}")

    passed = all(r.conforms for r in results.values()) and not any(unexpected.values())
    return EXIT_CONFORMS if passed else EXIT_VIOLATION


def _signature(signer: dict[str, str]) -> str:
    if "keyId" in signer:
        return f"signed with key {signer['keyId']}"
    return f"signed by {signer['subject']} ({signer['issuer']})"


def _validate_text(
    text: str, trusted: list[TrustedKey], roots: list[Any], profiles: list[str]
) -> Result:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        return Result([Report(Level.VIOLATION, "json", f"not valid JSON: {error}", "$")])
    return validate(document, trusted_keys=trusted, trusted_roots=roots, profiles=profiles)


if __name__ == "__main__":
    sys.exit(main())
