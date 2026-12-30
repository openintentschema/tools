"""Command line interface: ois passport build INPUT... (see --help)"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ois_tools.authoring import AuthoringError, files, load
from ois_tools.document import Signers
from ois_tools.passports import PassportError, Release, build, collect
from ois_tools.signing import TrustedKey, key_id, load_private_key, sign
from ois_tools.validator import validate

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ois passport",
        description="Assemble a Quality Passport (specification section 8) from OIS records.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    building = commands.add_parser("build", help="assemble a passport, signed with --sign")
    building.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        metavar="INPUT",
        help="record or bundle files, or directories such as .ois/",
    )
    building.add_argument("--release-name", required=True)
    building.add_argument("--release-version", required=True)
    building.add_argument("--release-location", help="URI of the release")
    building.add_argument("--build", required=True, help="id of the released build artifact")
    building.add_argument("--issuer", required=True, help="reference of the issuing actor")
    building.add_argument(
        "--intent",
        action="append",
        dest="intents",
        help="versioned intent to list (default: latest approved of each)",
    )
    building.add_argument("--scope", action="append", help="criterion reference in scope")
    building.add_argument("--subject-name", help="name of the statement subject (default: release)")
    building.add_argument(
        "--subject", action="append", metavar="[NAME=]REF",
        help="a released artifact to list as statement subject: the build or one of its inputs "
        "(default: the build); repeatable, named by its location unless NAME is given",
    )  # fmt: skip
    building.add_argument(
        "--approve-release-by",
        help="add a release decision for the build by this actor; refused when the records "
        "already carry an approved or passed one",
    )
    building.add_argument("--release-outcome", choices=("approved", "passed"), default="approved")
    building.add_argument("--release-decision-id")
    building.add_argument(
        "--no-coverage",
        action="store_true",
        help="leave out the intent coverage of Appendix D (assessments)",
    )
    building.add_argument(
        "--per-intent",
        action="store_true",
        help="also declare the coverage of each listed intent on its own, with its subject",
    )
    building.add_argument(
        "--sign",
        action="append",
        default=[],
        type=Path,
        metavar="KEY",
        help="sign with this private key (DSSE); repeatable. Attested coverage counts these keys",
    )
    building.add_argument(
        "--keyless-signer",
        action="append",
        default=[],
        metavar="ISSUER=SUBJECT",
        help="certificate identity that will sign the passport keylessly (e.g. with actions/attest)"
        "; attested coverage counts it",
    )
    building.add_argument("--at", help="issuedAt, RFC 3339 (default now)")
    building.add_argument("--output", type=Path, help="write the passport here instead of stdout")
    args = parser.parse_args(argv)

    try:
        documents = [load(path) for path in files(args.inputs)]
        issued_at = _moment(args.at)
        passphrase = os.environ.get("OIS_KEY_PASSPHRASE")
        keys = [
            load_private_key(path.read_bytes(), passphrase.encode() if passphrase else None)
            for path in args.sign
        ]
    except (OSError, AuthoringError, ValueError) as error:
        print(f"ois passport: {error}", file=sys.stderr)
        return EXIT_USAGE
    try:
        passport = build(
            collect(documents),
            release=Release(args.release_name, args.release_version, args.release_location),
            build=args.build,
            issued_by=args.issuer,
            issued_at=issued_at,
            intents=args.intents,
            scope=args.scope,
            subject_name=args.subject_name,
            subjects=args.subject,
            approve_release_by=args.approve_release_by,
            release_outcome=args.release_outcome,
            release_decision_id=args.release_decision_id,
            assess_coverage=not args.no_coverage,
            per_intent=args.per_intent,
            signers=Signers(
                keyids=frozenset(key_id(key.public_key()) for key in keys),
                identities=frozenset(_identity(text) for text in args.keyless_signer),
            ),
        )
    except PassportError as error:
        print(f"ois passport: {error}", file=sys.stderr)
        return EXIT_INVALID

    trusted = [TrustedKey(key_id(key.public_key()), key.public_key()) for key in keys]
    for key in keys:
        passport = sign(passport, key)
    for report in validate(passport, trusted_keys=trusted).reports:
        print(
            f"ois passport: {report.level} [{report.rule}] {report.path}: {report.message}",
            file=sys.stderr,
        )
    _emit(passport, args.output)
    return EXIT_OK


def _identity(text: str) -> tuple[str, str]:
    issuer, separator, subject = text.partition("=")
    if not (separator and issuer and subject):
        raise PassportError(f"{text!r}: expected ISSUER=SUBJECT")
    return issuer, subject


def _emit(passport: dict[str, Any], path: Path | None) -> None:
    text = json.dumps(passport, indent=2, ensure_ascii=False) + "\n"
    if path is None:
        sys.stdout.write(text)
    else:
        path.write_text(text, encoding="utf-8")


def _moment(text: str | None) -> datetime:
    if text is None:
        return datetime.now(UTC)
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError(f"{text} has no time zone offset")
    return moment
