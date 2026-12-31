"""What a document says stays text: it writes no line of its own and changes no table."""

import ast
import base64
import json
from pathlib import Path
from typing import Any

import pytest

from ois_tools import coverage_cli, intent_cli, junit_cli, record_cli, validate_cli
from ois_tools.authoring import AuthoringError, loads
from ois_tools.report import Level, Report, cell, one_line
from ois_tools.validator import validate

ROOT = Path(__file__).parent.parent
VALID = Path(__file__).parent / "fixtures" / "valid"
Capture = pytest.CaptureFixture[str]

FORGED = "\nintentCoverage 1.0\n"


def read(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((VALID / name).read_text(encoding="utf-8"))
    return document


def written(path: Path, document: object) -> str:
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def test_every_command_prints_through_the_same_two_functions() -> None:
    own = {"dumps", "markdown"}  # JSON escapes, Markdown goes through cell()
    for path in sorted((ROOT / "src" / "ois_tools").glob("*.py")):
        if path.name in ("cli.py", "report.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print":
                [text] = node.args
                assert isinstance(text, ast.Call), f"{path.name}:{node.lineno}"
                called = getattr(text.func, "attr", getattr(text.func, "id", ""))
                assert called in own, f"{path.name}:{node.lineno}"


@pytest.mark.parametrize(
    "character",
    list(
        "\n\r\t\x00\x1b\x7f\x85\x9b\u061c\u200e\u200f\u2028\u2029\u202a\u202e\u2066\u2069\ud800\udfff"
    ),
)
def test_a_character_that_changes_the_display_is_escaped(character: str) -> None:
    shown = f"a\\u{ord(character):04x}b"
    assert one_line(f"a{character}b") == shown
    assert shown in str(Report(Level.WARNING, "R1", f"a{character}b", "$"))
    assert cell(f"a{character}b") == ("a b" if character in "\n\r\t" else shown)


def test_other_text_stays_as_it_is() -> None:
    for text in ("Prämie für 日本 😀 e\u0301 \u200d", r"C:\Users\new", "a | b < c"):
        assert one_line(text) == text


def test_a_cell_holds_no_html_and_no_column() -> None:
    assert cell(" a | b\n\n<h3>c</h3> ") == "a \\| b &lt;h3>c&lt;/h3>"


def test_an_error_message_is_one_line(tmp_path: Path, capsys: Capture) -> None:
    bundle = read("bundle.json")
    actor = next(r for r in bundle["records"] if r["type"] == "actor")
    actor = actor | {"id": f"https://x.example/a{FORGED}"}
    bundle["records"] += [actor, actor | {"name": "other"}]
    path = written(tmp_path / "forged.json", bundle)
    assert coverage_cli.main([path, "--build", "x"]) == 2
    record_cli.main(["bundle", path, "--id", "https://x.example/b"])
    err = capsys.readouterr().err
    assert err.count("a\\u000aintentCoverage 1.0\\u000a") >= 2
    assert "intentCoverage 1.0" not in err.splitlines()


def test_a_criterion_key_cannot_state_a_change(tmp_path: Path, capsys: Capture) -> None:
    old = next(r for r in read("bundle.json")["records"] if r["type"] == "intent")
    for name in ("digest", "supersedes"):
        old.pop(name, None)
    old["criteria"] = [{"key": "AC-1: unchanged\nAC-9", "statement": "x"}]
    path = written(tmp_path / "old.json", old)
    intent_cli.main(["compare", path, path])
    assert [line[:4] for line in capsys.readouterr().out.splitlines()] == ["AC-1"]


def test_a_test_name_cannot_state_a_result(tmp_path: Path, capsys: Capture) -> None:
    report = tmp_path / "junit.xml"
    name = "INT-142@1#AC-99 x&#10;ois junit: 9 results: 9 derived from the intent, 0 not"
    report.write_text(
        f'<testsuite name="s"><testcase classname="c" name="{name}"/></testsuite>', encoding="utf-8"
    )
    arguments = ["evidence", str(report), "--records", str(VALID / "bundle.json")]
    arguments += ["--intent", "https://ois.acme.example/intents/INT-142@1"]
    arguments += ["--test-producer", "https://ois.acme.example/actors/qa-agent@1"]
    arguments += ["--namespace", "https://ois.acme.example", "--repo", str(ROOT)]
    junit_cli.main([*arguments, "--output-dir", str(tmp_path / "ois")])
    assert "ois junit: 9 results" not in "\n".join(
        line[:20] for line in capsys.readouterr().err.splitlines()
    )


def test_a_yaml_error_is_one_line() -> None:
    with pytest.raises(AuthoringError, match="not valid YAML") as caught:
        loads("a: b: c\nd: [")
    assert "\n" not in str(caught.value)


def test_half_a_surrogate_pair_is_refused(tmp_path: Path, capsys: Capture) -> None:
    passport = read("passport.json")
    index, intent = next(
        (i, r) for i, r in enumerate(passport["predicate"]["records"]) if r["type"] == "intent"
    )
    intent["criteria"][0]["statement"] = "lone \ud800"
    [report] = validate(passport).reports
    assert (report.level, report.rule) == (Level.VIOLATION, "schema")
    assert report.path == f"$.predicate.records[{index}].criteria[0].statement"
    path = written(tmp_path / "lone.json", passport)
    assert validate_cli.main([path]) == 1
    assert coverage_cli.main([path]) == 2
    assert "Unicode" in capsys.readouterr().err
    for text in ('{"a": "\\ud800"}', '{"\\udfff": 1}', '["x", "\\ude00\\ud83d"]'):
        for json_only in (True, False):
            with pytest.raises(AuthoringError, match="Unicode"):
                loads(text, json_only=json_only)
    assert loads('{"a": "\\ud83d\\ude00"}', json_only=True) == {"a": "😀"}
    payload = base64.b64encode(json.dumps(passport).encode()).decode()
    [refused] = validate({"payloadType": "x", "payload": payload, "signatures": []}).reports
    assert refused.path == "$.payload" and report.path in refused.message
