import json
import re
from importlib.metadata import version
from pathlib import Path

import pytest

from ois_tools.cli import main as ois
from ois_tools.validate_cli import EXIT_CONFORMS, EXIT_USAGE, EXIT_VIOLATION, main

EXAMPLES = Path(__file__).parent / "examples"
FIXTURES = Path(__file__).parent / "fixtures" / "valid"
KEYS = FIXTURES.parent / "keys"
SIGNED, KEYLESS = FIXTURES / "signed-passport.json", FIXTURES / "keyless-passport.json"
ROOT = KEYS / "sigstore-public-good.trusted_root.json"
TRUST = ["--trusted-key", str(KEYS), "--trusted-root", str(ROOT)]


def test_conforming_files(capsys: pytest.CaptureFixture[str]) -> None:
    names = ("level-1-bundle.json", "intent.json", "finding.json")
    files = [str(FIXTURES / name) for name in names]
    assert main(files) == EXIT_CONFORMS
    assert capsys.readouterr().out.splitlines() == [f"{name}: conforms" for name in files]


def test_violation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "record.json"
    path.write_text('{"type": "requirement"}', encoding="utf-8")
    assert main([str(path)]) == EXIT_VIOLATION
    assert capsys.readouterr().out.startswith(f"{path}: violation [schema] $.type: ")


def test_invalid_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{", encoding="utf-8")
    assert main([str(path), "--format", "json"]) == EXIT_VIOLATION
    [entry] = json.loads(capsys.readouterr().out)
    assert entry["conforms"] is False
    assert entry["reports"][0]["rule"] == "json"


def test_missing_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "missing.json")]) == EXIT_USAGE
    assert "missing.json" in capsys.readouterr().err


def test_stdin(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    text = (EXAMPLES / "finding.json").read_text(encoding="utf-8")
    monkeypatch.setattr("sys.stdin.read", lambda: text)
    assert main(["-"]) == EXIT_CONFORMS
    assert capsys.readouterr().out == "-: conforms\n"


def test_a_verified_signer_is_shown_before_the_result(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(KEYLESS), *TRUST]) == EXIT_CONFORMS
    first, last = capsys.readouterr().out.splitlines()
    workflow = r"https://github\.com/\S+ \(https://token\.actions\.githubusercontent\.com\)"
    assert re.fullmatch(rf"{re.escape(str(KEYLESS))}: signed by {workflow}", first)
    assert last == f"{KEYLESS}: conforms"


def test_each_key_that_signed_is_shown(capsys: pytest.CaptureFixture[str]) -> None:
    main([str(SIGNED), *TRUST])
    keys = sorted(s["keyid"] for s in json.loads(SIGNED.read_text(encoding="utf-8"))["signatures"])
    shown = capsys.readouterr().out.splitlines()[:2]
    assert shown == [f"{SIGNED}: signed with key {key}" for key in keys]


def test_json_names_only_verified_signers(capsys: pytest.CaptureFixture[str]) -> None:
    main([str(SIGNED), str(FIXTURES / "passport.json"), *TRUST, "--format", "json"])
    signed, unsigned = json.loads(capsys.readouterr().out)
    assert [list(signer) for signer in signed["signers"]] == [["keyId"], ["keyId"]]
    assert unsigned["signers"] == []
    main([str(SIGNED), "--format", "json"])  # without a trusted key
    assert json.loads(capsys.readouterr().out)[0]["signers"] == []


# --- the ois command --------------------------------------------------------------------------

COMMANDS = (
    "validate",
    "junit",
    "cucumber",
    "intent",
    "record",
    "passport",
    "coverage",
    "sign",
    "key",
    "trust",
)


def test_ois_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert ois(["--version"]) == 0
    assert capsys.readouterr().out.strip() == version("ois-tools")


def test_ois_lists_its_commands(capsys: pytest.CaptureFixture[str]) -> None:
    assert ois(["--help"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: ois <command>")
    for name in COMMANDS:
        assert f"\n  {name} " in out


def test_ois_without_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert ois([]) == EXIT_USAGE
    assert "usage: ois <command>" in capsys.readouterr().err


def test_ois_runs_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert ois(["validate", str(FIXTURES / "intent.json")]) == EXIT_CONFORMS
    assert capsys.readouterr().out.strip().endswith("intent.json: conforms")


def test_ois_refuses_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert ois(["validator", "x.json"]) == EXIT_USAGE
    assert "unknown command 'validator'" in capsys.readouterr().err


@pytest.mark.parametrize("name", COMMANDS)
def test_each_command_is_named_ois_command(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        ois([name, "--help"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith(f"usage: ois {name}")
