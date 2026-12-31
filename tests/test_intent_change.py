"""The check of a pull request with a new intent: it comes alone, and it shows what changes."""

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from intent_change import describe, main, problems

from ois_tools import intents

ROOT = Path(__file__).parent.parent
FIRST = json.loads((ROOT / ".ois/intents/validator-v1.ois.json").read_text(encoding="utf-8"))
DRAFT = intents.next_version(FIRST, created_at=datetime(2026, 12, 30, 20, tzinfo=UTC))
V1, V2 = ".ois/intents/validator-v1.ois.json", ".ois/intents/validator-v2.ois.yaml"
ACTOR = ".ois/actors/x.ois.json"
APPROVAL = ".ois/decisions/validator-v2-approval.ois.json"
DECISION = {"type": "decision", "gate": "intent-approval"}
PERSON = json.loads((ROOT / ".ois/actors/maintainer-7d31.ois.json").read_text(encoding="utf-8"))
RECORDS = {V2: DRAFT, ACTOR: PERSON}
CLICK = 'Merging this pull request with "Create a merge commit" approves these requirements.'


@pytest.mark.parametrize(
    "changes",
    [
        [("M", "src/x.py"), ("A", "docs/x.md")],
        [("A", ACTOR), ("M", "src/x.py")],
        [("A", V2), ("A", ACTOR)],
    ],
    ids=["no intent", "an actor", "a draft"],
)
def test_nothing_to_object_to(changes: list[tuple[str, str]]) -> None:
    added = {path: record for path, record in RECORDS.items() if ("A", path) in changes}
    assert problems(changes, added) == []


@pytest.mark.parametrize(
    ("changes", "added", "named"),
    [
        ([("A", V2), ("M", "CHANGELOG.md")], {V2: DRAFT}, ["CHANGELOG.md: "]),
        ([("M", V1)], {}, [f"{V1}: "]),
        ([("D", V1)], {}, [f"{V1}: "]),
        ([("D", V1), ("A", V2)], {V2: DRAFT}, [f"{V1}: "]),
        ([("A", V2)], {V2: DRAFT | {"status": "approved"}}, [f"{V2}: "]),
        ([("A", V2)], {V2: ["no record"]}, [f"{V2}: "]),
        ([("A", V2)], {V2: None}, [f"{V2}: "]),
        ([("A", V2)], {V2: {k: v for k, v in DRAFT.items() if k != "id"}}, [f"{V2}: [schema] "]),
        ([("A", ACTOR)], {ACTOR: DRAFT}, [f"{ACTOR}: "]),
        ([("A", ACTOR), ("M", "a.py")], {ACTOR: DRAFT}, ["a.py: ", f"{ACTOR}: "]),
        ([("A", ACTOR)], {ACTOR: {"type": "bundle", "records": [DRAFT]}}, [f"{ACTOR}: "]),
        ([("M", APPROVAL), ("M", "src/x.py")], {}, [f"{APPROVAL}: "]),
        ([("A", APPROVAL), ("M", "src/x.py")], {APPROVAL: DECISION}, [f"{APPROVAL}: "]),
        ([("A", V2), ("A", APPROVAL)], {V2: DRAFT, APPROVAL: DECISION}, [f"{APPROVAL}: "]),
    ],
)
def test_what_a_merge_would_not_approve_is_named(
    changes: list[tuple[str, str]], added: dict[str, Any], named: list[str]
) -> None:
    found = problems(changes, added)
    assert [message[: len(start)] for message, start in zip(found, named, strict=True)] == named


def changed() -> dict[str, Any]:
    """R1 says something else, R2 is of another kind, R3 is gone and R99 is new."""
    draft: dict[str, Any] = json.loads(json.dumps(DRAFT)) | {"title": "Another title"}
    criteria = {c["key"]: c for c in draft["criteria"]}
    criteria["R1"]["statement"] = "Now | with <b>columns</b>."
    criteria["R2"]["kind"] = "non-functional"
    del criteria["R3"]
    criteria["R99"] = {**criteria["R4"], "key": "R99", "statement": "R99 holds."}
    return draft | {"criteria": list(criteria.values())}


def test_the_table_shows_every_change() -> None:
    before = {c["key"]: c["statement"] for c in FIRST["criteria"]}
    text = describe(changed(), FIRST)
    rows = {r.split(" | ")[0].strip("| "): r for r in text.splitlines() if r.startswith("| ")}
    assert set(rows) == {"Requirement", "---", "R1", "R2", "R3", "R99", "*the intent itself*"}
    assert "| changed |" in rows["R1"] and before["R1"].split("|")[0][:40] in rows["R1"]
    assert "Now \\| with &lt;b>columns&lt;/b>." in rows["R1"]
    assert "| changed | kind: functional → non-functional |" in rows["R2"]
    assert "| removed |" in rows["R3"]
    assert "| added | R99 holds. (notation: ears; kind: " in rows["R99"]
    assert f"{len(FIRST['criteria']) - 3} requirements stay as they are." in text
    assert f"| changed | title: {FIRST['title']} → Another title |" in rows["*the intent itself*"]
    assert text.startswith("## Another title, version 2\n")
    assert CLICK in text


def test_a_first_version_lists_every_requirement() -> None:
    text = describe(FIRST, None)
    assert text.count("| added |") == len(FIRST["criteria"])
    assert "stay as they are" not in text


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "t")
    git("config", "user.email", "t@example.com")
    commit({V1: json.dumps(FIRST), "README.md": "x"})
    git("switch", "-q", "-c", "intent")
    return tmp_path


def git(*arguments: str) -> str:
    run = subprocess.run(["git", *arguments], check=True, capture_output=True, text=True)
    return run.stdout.strip()


def commit(written: dict[str, str]) -> None:
    for name, text in written.items():
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(text, encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "--no-gpg-sign", "-m", "t")


def test_the_command_shows_what_the_merge_approves(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit({V2: yaml.safe_dump(changed(), sort_keys=False)})
    git("switch", "-q", "main")
    commit({"README.md": "changed on main in the meantime"})
    assert main([git("rev-parse", "main"), git("rev-parse", "intent")]) == 0
    printed = capsys.readouterr()
    assert "| R99 | added |" in printed.out and CLICK in printed.out
    assert printed.err == ""


def test_text_of_the_intent_stays_text(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    titled = changed() | {"title": "New</h2>\n\n| R9 | added | x |"}
    assert describe(titled, FIRST).startswith(
        "## New&lt;/h2> \\| R9 \\| added \\| x \\|, version 2\n"
    )
    twice = '{"a\\n::error::<b>": 1, "a\\n::error::<b>": 2}'
    commit({V2.replace(".yaml", ".json"): twice})
    assert main(["main", "intent"]) == 1
    printed = capsys.readouterr()
    assert "a\\u000a::error::<b>" in printed.err and "a ::error::&lt;b>" in printed.out


def test_the_command_refuses_a_mixed_pull_request(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit({V2: yaml.safe_dump(DRAFT, sort_keys=False), "README.md": "y"})
    assert main(["main", "intent"]) == 1
    printed = capsys.readouterr()
    assert "README.md: " in printed.err and "README.md: " in printed.out
    assert CLICK not in printed.out


def test_a_renamed_intent_is_a_changed_one(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git("mv", V1, ".ois/intents/renamed.ois.json")
    git("commit", "-q", "--no-gpg-sign", "-m", "t")
    assert main(["main", "intent"]) == 1
    assert f"{V1}: a record never changes" in capsys.readouterr().err


def test_a_version_that_exists_is_refused(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit({V2: yaml.safe_dump(DRAFT, sort_keys=False)})
    git("switch", "-q", "-c", "later")
    again = V2.replace(".yaml", ".json")
    commit({again: json.dumps(DRAFT | {"title": "Another title"})})
    assert main(["intent", "later"]) == 1
    assert f"{again}: validator@2 exists already in {V2}" in capsys.readouterr().err


def test_a_note_beside_the_intents_stops_no_later_pull_request(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git("switch", "-q", "main")
    commit({".ois/intents/README.md": "Note: no: YAML", ".ois/intents/x.json": "[]"})
    git("switch", "-q", "-c", "later")
    commit({V2: yaml.safe_dump(DRAFT, sort_keys=False)})
    assert main(["main", "later"]) == 0
    assert CLICK in capsys.readouterr().out


def test_the_command_says_nothing_about_other_pull_requests(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit({"README.md": "y"})
    assert main(["main", "intent"]) == 0
    assert capsys.readouterr().out == ""


def test_a_file_that_is_no_record_is_named(
    checkout: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit({V2: "a: b: c"})
    assert main(["main", "intent"]) == 1
    assert V2 in capsys.readouterr().err
