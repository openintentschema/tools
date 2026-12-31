"""The command `requirements`: each drafted intent is approved by the merge of its pull request."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import release_passport
import yaml
from intent_approval import Merge, NotApproved, blob
from release_passport import APPROVED_IN_TERMINAL, TRIAL, ReleaseError, main, requirements

from ois_tools import intents, records, validate
from ois_tools.authoring import files, load
from ois_tools.passports import collect

ROOT = Path(__file__).parent.parent
TOOLS = "https://openintentschema.io/records/tools"
FIRST = json.loads((ROOT / ".ois/intents/validator-v1.ois.json").read_text(encoding="utf-8"))
DRAFTED = datetime(2026, 12, 30, 20, tzinfo=UTC)
MERGED = datetime(2026, 12, 30, 21, tzinfo=UTC)
MAINTAINER = {"name": "maintainer-7d31"}
SECOND = {"name": "maintainer-2c9a", "since": "2026-12-30T12:00:00Z"}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """`.ois/` as it was with the first intent only, whatever stands there by now."""
    made = tmp_path / "tools" / ".ois"
    shutil.copytree(ROOT / ".ois" / "actors", made / "actors")
    for name in ("intents/validator-v1.ois.json", "decisions/validator-v1-approval.ois.json"):
        (made / name).parent.mkdir()
        shutil.copy(ROOT / ".ois" / name, made / name)
    return made


def draft(folder: Path, version: int, /, **changes: Any) -> dict[str, Any]:
    """The next version of the intent, as `ois intent next` writes it."""
    made = intents.next_version(FIRST | {"version": version - 1}, created_at=DRAFTED) | changes
    path = folder / "intents" / f"validator-v{version}.ois.yaml"
    path.write_text(yaml.safe_dump(made, sort_keys=False), encoding="utf-8")
    return made


def merges(**refused: Exception) -> Callable[[Path], Merge]:
    """Every file was merged by the maintainer, apart from the versions in `refused`."""

    def merge(path: Path) -> Merge:
        version = path.name.split("-")[1].split(".")[0]
        if version in refused:
            raise refused[version]
        return Merge(12, MERGED, MAINTAINER)

    return merge


def of(found: list[dict[str, Any]], type_: str) -> list[dict[str, Any]]:
    return [record for record in found if record["type"] == type_]


def test_without_a_draft_nothing_is_asked(folder: Path) -> None:
    assert requirements(folder, merges(v1=AssertionError())) == []


def test_a_merged_draft_is_approved(folder: Path) -> None:
    draft(folder, 2)
    [approved, decision] = requirements(folder, merges())
    assert (approved["version"], approved["status"]) == (2, "approved")
    assert decision["gate"] == "intent-approval"
    assert decision["subject"] == f"{TOOLS}/intents/validator@2"
    assert decision["subjectDigest"] == approved["digest"]
    assert decision["decidedBy"] == f"{TOOLS}/actors/maintainer-7d31"
    assert decision["decidedAt"] == decision["createdAt"] == "2026-12-30T21:00:00Z"
    assert decision["rationale"] == (
        "Approved by merging pull request #12 of openintentschema/tools."
    )


def test_a_new_maintainer_gets_a_record(folder: Path) -> None:
    draft(folder, 2)
    found = requirements(folder, lambda path: Merge(12, MERGED, SECOND))
    [person] = of(found, "actor")
    assert (person["name"], person["createdAt"]) == ("maintainer-2c9a", "2026-12-30T12:00:00Z")
    assert of(found, "decision")[0]["decidedBy"] == f"{TOOLS}/actors/maintainer-2c9a"


def test_the_draft_and_its_approval_can_be_read_together(folder: Path) -> None:
    draft(folder, 2)
    first, second = requirements(folder, merges()), requirements(folder, merges())
    assert first == second  # the same in every passport
    together = collect([*(load(path) for path in files([folder])), *first, *second])
    assert [r["status"] for r in of(together, "intent")] == ["approved", "approved"]
    bundle = records.bundle(together, created_at=datetime.now(UTC), namespace=TOOLS)
    assert validate(bundle).reports == []


def test_the_newest_version_has_to_be_approved(folder: Path) -> None:
    draft(folder, 2)
    with pytest.raises(NotApproved, match="no click"):
        requirements(folder, merges(v2=NotApproved("no click")))


def test_an_older_version_nobody_approved_stays_a_draft(folder: Path) -> None:
    draft(folder, 2)
    draft(folder, 3)
    found = requirements(folder, merges(v2=NotApproved("no click")))
    assert [r["version"] for r in of(found, "intent")] == [3]


def test_no_answer_from_github_is_no_refusal(folder: Path) -> None:
    draft(folder, 2)
    draft(folder, 3)
    with pytest.raises(ReleaseError, match="no answer"):
        requirements(folder, merges(v2=ReleaseError("no answer")))


def approve_by_hand(folder: Path) -> None:
    by = f"{TOOLS}/actors/maintainer-7d31"
    approved, decision = intents.approve(draft(folder, 2), decided_by=by, decided_at=MERGED)
    (folder / "intents" / "validator-v2.ois.json").write_text(json.dumps(approved))
    (folder / "decisions" / "validator-v2-approval.ois.json").write_text(json.dumps(decision))


def only_the_intent(folder: Path) -> None:
    approve_by_hand(folder)
    (folder / "decisions" / "validator-v2-approval.ois.json").unlink()


def only_the_decision(folder: Path) -> None:
    approve_by_hand(folder)
    (folder / "intents" / "validator-v2.ois.json").unlink()


def another_first_intent(folder: Path) -> None:
    changed = intents.seal(FIRST | {"title": "Another title"})
    (folder / "intents" / "validator-v1.ois.json").write_text(json.dumps(changed))


def the_old_digest_on_another_intent(folder: Path) -> None:
    changed = FIRST | {"title": "Another title"}
    (folder / "intents" / "validator-v1.ois.json").write_text(json.dumps(changed))


def another_first_approver(folder: Path) -> None:
    path = folder / "decisions" / "validator-v1-approval.ois.json"
    path.write_text(path.read_text().replace("maintainer-7d31", "maintainer-ffff"))


def a_copy_of_the_first_approval(folder: Path) -> None:
    path = folder / "decisions" / "validator-v1-approval.ois.json"
    shutil.copy(path, folder / "actors" / "x.ois.json")


BY_HAND = [
    approve_by_hand,
    only_the_intent,
    only_the_decision,
    another_first_intent,
    the_old_digest_on_another_intent,
    another_first_approver,
    a_copy_of_the_first_approval,
]


@pytest.mark.parametrize("change", BY_HAND)
def test_only_the_merge_approves(folder: Path, change: Callable[[Path], None]) -> None:
    change(folder)
    for merge in (merges(), None):
        with pytest.raises(ReleaseError, match="only the merge"):
            requirements(folder, merge)


@pytest.mark.parametrize("claimed", [True, False], ids=["approved", "draft"])
def test_a_bundle_cannot_hide_an_intent(folder: Path, claimed: bool) -> None:
    by = f"{TOOLS}/actors/maintainer-7d31"
    hidden = draft(folder, 2)
    (folder / "intents" / "validator-v2.ois.yaml").unlink()
    found = list(intents.approve(hidden, decided_by=by, decided_at=MERGED)) if claimed else [hidden]
    bundle = {"ois": "0.3", "type": "bundle", "id": f"{TOOLS}/bundles/extra", "records": found}
    (folder / "actors" / "extra.ois.json").write_text(json.dumps(bundle))
    with pytest.raises(ReleaseError, match=r"extra\.ois\.json: expected a single record"):
        requirements(folder, merges())


@pytest.mark.parametrize("content", ["[]", '{"_type": "https://in-toto.io/Statement/v1"}', '"x"'])
def test_a_file_that_is_no_record_is_refused(folder: Path, content: str) -> None:
    (folder / "actors" / "extra.json").write_text(content)
    with pytest.raises(ReleaseError, match=r"extra\.json: expected a single record"):
        requirements(folder, merges())


def test_a_record_without_an_id_is_named(folder: Path) -> None:
    broken = {"ois": "0.3", "type": "intent", "status": "draft"}
    (folder / "intents" / "validator-v2.ois.json").write_text(json.dumps(broken))
    with pytest.raises(ReleaseError, match=r"validator-v2\.ois\.json: 'id' is missing"):
        requirements(folder, merges())


def test_an_intent_stands_where_the_pull_request_shows_it(folder: Path) -> None:
    draft(folder, 2)
    (folder / "intents" / "validator-v2.ois.yaml").rename(folder / "actors" / "model.ois.yaml")
    with pytest.raises(ReleaseError, match=r"model\.ois\.yaml: .*\.ois/intents/"):
        requirements(folder, merges())


def test_two_files_of_one_version_are_named(folder: Path) -> None:
    made = draft(folder, 2)
    again = made | {"title": "Another title"}
    (folder / "intents" / "validator-v2.ois.json").write_text(json.dumps(again))
    with pytest.raises(ReleaseError, match=r"validator-v2\.ois\.json and \S+v2\.ois\.yaml"):
        requirements(folder, merges())


def test_the_newest_version_is_that_of_each_intent(folder: Path) -> None:
    draft(folder, 2)
    draft(folder, 3)
    other = draft(folder, 4, id=f"{TOOLS}/intents/other", version=1, supersedes=None)
    del other["supersedes"]
    (folder / "intents" / "validator-v4.ois.yaml").unlink()
    (folder / "intents" / "other-v1.ois.json").write_text(json.dumps(other))
    with pytest.raises(NotApproved, match="no click"):
        requirements(folder, merges(v1=NotApproved("no click")))


def test_a_draft_of_another_version_of_the_standard_is_refused(folder: Path) -> None:
    draft(folder, 2, ois="0.2")  # approving would change it
    with pytest.raises(NotApproved, match=r"OIS 0\.2"):
        requirements(folder, merges())


def test_a_trial_says_that_nobody_approved(folder: Path) -> None:
    draft(folder, 2)
    [_, decision] = requirements(folder, None)
    assert decision["rationale"] == TRIAL


def test_the_first_intent_and_its_approval_are_known_by_their_content() -> None:
    found = {path: blob((ROOT / ".ois" / path).read_bytes()) for path in APPROVED_IN_TERMINAL}
    assert found == APPROVED_IN_TERMINAL


# --- the command ------------------------------------------------------------------------------

GH = """#!/usr/bin/env python3
import json, os, pathlib, sys
calls = pathlib.Path(os.environ["CALLS"])
with calls.open("a") as log:
    log.write(sys.argv[2] + "\\n")
if len(calls.read_text().splitlines()) < int(os.environ["WORKS_FROM"]):
    sys.exit("some-login: HTTP 502")
answers = json.loads(os.environ["ANSWERS"])
print(json.dumps(next(answer for end, answer in answers if sys.argv[2].endswith(end))))
"""


@pytest.fixture
def github(folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout with a second intent, and a `gh` that knows its pull request."""
    draft(folder, 2)
    content = (folder / "intents" / "validator-v2.ois.yaml").read_bytes()
    name = ".ois/intents/validator-v2.ois.yaml"
    for command in (
        ["init", "-q"],
        ["add", "."],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.com"],
        ["commit", "-q", "--no-gpg-sign", "-m", "t"],
    ):
        subprocess.run(["git", "-C", str(folder.parent), *command], check=True)
    head = ["git", "-C", str(folder.parent), "rev-parse", "HEAD"]
    commit = subprocess.run(head, check=True, capture_output=True, text=True).stdout.strip()
    pull = {
        "number": 12, "merged_at": "2026-12-30T21:00:00Z", "merged_by": {"login": "some-login"},
        "auto_merge": None, "base": {"ref": "main"}, "head": {"sha": "b" * 40},
        "merge_commit_sha": "c" * 40,
    }  # fmt: skip
    made = {
        "parents": [{"sha": "d" * 40}, {"sha": "b" * 40}],
        "committer": {"login": "web-flow"},
        "commit": {"verification": {"verified": True}},
    }
    answers = [
        (f"/commits?path={name}&sha={commit}&per_page=1", [{"sha": "a" * 40}]),
        (f"/commits/{'a' * 40}/pulls", [pull]),
        ("/pulls/12", pull),
        (f"/commits/{'c' * 40}", made),
        ("/pulls/12/files?per_page=100",
         [{"filename": name, "status": "added", "sha": blob(content)}]),
    ]  # fmt: skip
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "gh").write_text(GH)
    (tmp_path / "bin" / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("ANSWERS", json.dumps(answers))
    monkeypatch.setenv("RELEASE_APPROVER", "some-login")
    monkeypatch.setattr(release_passport, "COMMITTED", folder)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return tmp_path


@pytest.mark.parametrize(("works_from", "status", "calls"), [(1, 0, 5), (3, 0, 7), (99, 1, 5)])
def test_the_command_asks_again_and_never_prints_a_login(
    github: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str],
    works_from: int, status: int, calls: int,
) -> None:  # fmt: skip
    monkeypatch.setenv("WORKS_FROM", str(works_from))
    output = github / "approved.json"
    assert main(["requirements", "--output", str(output)]) == status
    assert len((github / "calls").read_text().splitlines()) == calls
    written = output.read_text() if status == 0 else ""
    assert output.exists() == (status == 0)
    if status == 0:
        assert [r["type"] for r in json.loads(written)] == ["intent", "decision"]
    printed = capfd.readouterr()
    assert "some-login" not in printed.out + printed.err + written


def test_someone_else_who_merged_stops_the_release_without_being_named(
    github: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WORKS_FROM", "1")
    monkeypatch.setenv("RELEASE_APPROVER", "another-login")
    assert main(["requirements", "--output", str(github / "approved.json")]) == 1
    printed = capfd.readouterr()
    assert "#12 was merged by nobody in RELEASE_APPROVER" in printed.err
    assert "login" not in printed.out + printed.err
