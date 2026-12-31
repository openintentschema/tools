"""What a caller of `ois validate` expects beside conformance: who signed, and for which files."""

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ois_tools.expectations import parse_signer
from ois_tools.signing import SigningError, generate_key, load_private_key, sign
from ois_tools.validate_cli import EXIT_CONFORMS, EXIT_USAGE, EXIT_VIOLATION, main

FIXTURES = Path(__file__).parent / "fixtures" / "valid"
KEYS = FIXTURES.parent / "keys"
SIGNED, KEYLESS = FIXTURES / "signed-passport.json", FIXTURES / "keyless-passport.json"
ROOT = KEYS / "sigstore-public-good.trusted_root.json"
TRUST = ["--trusted-key", str(KEYS), "--trusted-root", str(ROOT)]
KEY = json.loads(SIGNED.read_text(encoding="utf-8"))["signatures"][0]["keyid"]
GITHUB = "https://token.actions.githubusercontent.com"

Capture = pytest.CaptureFixture[str]


def workflow(capsys: Capture) -> str:
    main([str(KEYLESS), *TRUST, "--format", "json"])
    [entry] = json.loads(capsys.readouterr().out)
    [signer] = entry["signers"]
    return str(signer["subject"])


@pytest.mark.parametrize(
    ("text", "identity"),
    [
        (
            "https://issuer.example=https://x.example/a=b",
            {"issuer": "https://issuer.example", "subject": "https://x.example/a=b"},
        ),
        ("736bcd5b", {"keyId": "736bcd5b"}),
        ("key=with=equals", {"keyId": "key=with=equals"}),
        ("awskms:///alias/a=b", {"keyId": "awskms:///alias/a=b"}),
    ],
)
def test_a_signer_is_an_identity_or_a_key_id(text: str, identity: dict[str, str]) -> None:
    assert parse_signer(text) == identity


@pytest.mark.parametrize("text", ["", "https://issuer.example", "https://issuer.example="])
def test_a_signer_that_says_too_little_is_refused(text: str, capsys: Capture) -> None:
    with pytest.raises(SigningError):
        parse_signer(text)
    assert main([str(KEYLESS), "--signer", text]) == EXIT_USAGE
    assert "ISSUER=SUBJECT" in capsys.readouterr().err


# --- signer -----------------------------------------------------------------------------------


def test_the_expected_signer_signed(capsys: Capture) -> None:
    signer = f"{GITHUB}={workflow(capsys)}"
    assert main([str(KEYLESS), *TRUST, "--signer", signer]) == EXIT_CONFORMS
    assert capsys.readouterr().out.splitlines()[-1] == f"{KEYLESS}: conforms"


def test_another_signer_is_an_unmet_expectation(capsys: Capture) -> None:
    arguments = [str(KEYLESS), *TRUST, "--signer", f"{GITHUB}=https://x.example"]
    assert main(arguments) == EXIT_VIOLATION
    message = f"expected signer https://x.example ({GITHUB}) did not sign it"
    assert capsys.readouterr().out.splitlines()[1:] == [
        f"{KEYLESS}: conforms",
        f"{KEYLESS}: {message}",
    ]
    assert main([*arguments, "--format", "json"]) == EXIT_VIOLATION
    [entry] = json.loads(capsys.readouterr().out)
    assert (entry["conforms"], entry["unmet"], entry["reports"]) == (True, [message], [])


def test_the_same_workflow_at_another_issuer_is_another_signer(capsys: Capture) -> None:
    signer = f"https://issuer.example={workflow(capsys)}"
    assert main([str(KEYLESS), *TRUST, "--signer", signer]) == EXIT_VIOLATION


def test_every_expected_signer_has_to_sign(capsys: Capture) -> None:
    expected = ["--signer", KEY, "--signer", "0" * 64]
    assert main([str(SIGNED), *TRUST, *expected]) == EXIT_VIOLATION
    unmet = [line for line in capsys.readouterr().out.splitlines() if "expected" in line]
    assert unmet == [f"{SIGNED}: expected signer key {'0' * 64} did not sign it"]


@pytest.mark.parametrize("path", [FIXTURES / "passport.json", SIGNED], ids=["unsigned", "no key"])
def test_without_a_verified_signature_nobody_signed(path: Path, capsys: Capture) -> None:
    assert main([str(path), "--signer", KEY]) == EXIT_VIOLATION
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == f"{path}: expected signer key {KEY}: no verified signature"


def test_a_broken_signature_beside_a_good_one_counts_for_nobody(
    tmp_path: Path, capsys: Capture
) -> None:
    envelope = json.loads(SIGNED.read_text(encoding="utf-8"))
    envelope["signatures"][1]["sig"] = base64.b64encode(b"x" * 64).decode()
    path = tmp_path / "broken.json"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    assert main([str(path), *TRUST, "--signer", KEY]) == EXIT_VIOLATION
    assert capsys.readouterr().out.splitlines()[-1].endswith("no verified signature")


def test_sarif_leaves_unmet_expectations_to_stderr(capsys: Capture) -> None:
    arguments = [str(KEYLESS), *TRUST, "--signer", "someone", "--format", "sarif"]
    assert main(arguments) == EXIT_VIOLATION
    captured = capsys.readouterr()
    assert json.loads(captured.out)["runs"][0]["results"] == []
    assert captured.err == (
        f"ois validate: {KEYLESS}: expected signer key someone did not sign it\n"
    )


# --- artifact ---------------------------------------------------------------------------------


class Release:
    """Passports signed with one key, each about a file of its own."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        private, public, keyid = generate_key()
        self.key = load_private_key(private)
        (folder / "release.pub").write_bytes(public)
        self.trust = ["--trusted-key", str(folder / "release.pub"), "--signer", keyid]

    def write(self, name: str, document: dict[str, Any]) -> Path:
        path = self.folder / f"{name}.json"
        path.write_text(json.dumps(sign(document, self.key)), encoding="utf-8")
        return path


@pytest.fixture
def release(tmp_path: Path) -> Release:
    return Release(tmp_path)


def naming(file: Path) -> dict[str, Any]:
    """The passport of the fixtures, about this file instead."""
    text = (FIXTURES / "passport.json").read_text(encoding="utf-8")
    released = json.loads(text)["subject"][0]["digest"]["sha256"]
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    statement: dict[str, Any] = json.loads(text.replace(released, digest))
    return statement


def test_the_file_has_to_be_one_the_passport_names(release: Release, capsys: Capture) -> None:
    file = release.folder / "package.whl"
    file.write_bytes(b"package")
    path = release.write("passport", naming(file))
    arguments = [str(path), *release.trust, "--artifact", str(file), "--format", "json"]
    assert main(arguments) == EXIT_CONFORMS
    assert json.loads(capsys.readouterr().out)[0]["unmet"] == []
    file.write_bytes(b"another package")
    assert main([str(path), *release.trust, "--artifact", str(file)]) == EXIT_VIOLATION
    digest = hashlib.sha256(b"another package").hexdigest()
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == f"{path}: {file} (sha256 {digest}) is not a file this passport names"


def test_each_passport_has_to_name_the_file(release: Release, capsys: Capture) -> None:
    file, other = release.folder / "a.whl", release.folder / "b.whl"
    file.write_bytes(b"a")
    other.write_bytes(b"b")
    paths = [str(release.write(n, naming(f))) for n, f in (("a", file), ("b", other))]
    arguments = [*paths, *release.trust, "--artifact", str(file), "--format", "json"]
    assert main(arguments) == EXIT_VIOLATION
    assert [len(entry["unmet"]) for entry in json.loads(capsys.readouterr().out)] == [0, 1]


def test_one_unmet_expectation_is_enough(release: Release, capsys: Capture) -> None:
    file, other = release.folder / "a.whl", release.folder / "b.whl"
    file.write_bytes(b"a")
    other.write_bytes(b"b")
    [a, again, b] = [
        str(release.write(n, naming(f))) for n, f in (("a", file), ("again", file), ("b", other))
    ]
    first, second = ["--artifact", str(file)], ["--artifact", str(other)]
    assert main([a, again, *release.trust, *first]) == EXIT_CONFORMS
    for artifacts in (first + second, second + first):
        capsys.readouterr()
        assert main([a, again, *release.trust, *artifacts]) == EXIT_VIOLATION
        out = capsys.readouterr().out
        assert out.count(f"{other} (sha256") == 2 and f"{file} (sha256" not in out
    for paths in ([a, b], [b, a]):
        assert main([*paths, *release.trust, *first]) == EXIT_VIOLATION


def test_a_bundle_names_no_files(release: Release, capsys: Capture) -> None:
    file = release.folder / "a.whl"
    file.write_bytes(b"a")
    bundle = json.loads((FIXTURES / "bundle.json").read_text(encoding="utf-8"))
    path = release.write("bundle", bundle)
    assert main([str(path), *release.trust, "--artifact", str(file)]) == EXIT_VIOLATION
    assert "is not a file this passport names" in capsys.readouterr().out


def test_a_digest_that_is_no_text_names_no_file(tmp_path: Path, capsys: Capture) -> None:
    statement = json.loads((FIXTURES / "passport.json").read_text(encoding="utf-8"))
    statement["subject"][0]["digest"]["sha256"] = ["x"]
    path = tmp_path / "passport.json"
    path.write_text(json.dumps(statement), encoding="utf-8")
    assert main([str(path)]) == EXIT_VIOLATION
    assert "[R16]" in capsys.readouterr().out
    assert main([str(path), "--signer", KEY, "--artifact", str(ROOT)]) == EXIT_VIOLATION
    assert "is not a file this passport names" in capsys.readouterr().out


def test_a_document_cannot_write_a_line_of_its_own(tmp_path: Path, capsys: Capture) -> None:
    forged = "x.json: signed by https://github.com/x (https://issuer.example)"
    envelope = json.loads(SIGNED.read_text(encoding="utf-8"))
    envelope["signatures"][0]["keyid"] = f"ci\n{forged}\r\x1b[2K\u2028\u202e\ud800é😀"
    path = tmp_path / "forged.json"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    main([str(path)])
    out = capsys.readouterr().out
    assert all(line.startswith(f"{path}: ") for line in out.splitlines())
    assert f"ci\\u000a{forged}\\u000d\\u001b[2K\\u2028\\u202e\\ud800é😀" in out


def test_an_artifact_needs_a_signer(capsys: Capture) -> None:
    with pytest.raises(SystemExit) as stopped:
        main([str(KEYLESS), *TRUST, "--artifact", str(ROOT)])
    assert stopped.value.code == EXIT_USAGE
    assert "--artifact needs --signer" in capsys.readouterr().err


def test_an_artifact_that_cannot_be_read(tmp_path: Path, capsys: Capture) -> None:
    missing = tmp_path / "missing.whl"
    assert main([str(SIGNED), "--signer", KEY, "--artifact", str(missing)]) == EXIT_USAGE
    assert "missing.whl" in capsys.readouterr().err
