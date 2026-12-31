"""Who approved an intent of the project by merging its pull request with a click, from GitHub's
answers. The reasons are in docs/architecture.md; no message repeats a login."""

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

REPOSITORY = "openintentschema/tools"
FOLDER = ".ois/"
INTENTS = f"{FOLDER}intents/"
SINGLE = {"intent", "artifact", "actor", "evidence", "decision", "finding"}
PAGE = 100  # files per answer, the most GitHub gives

Ask = Callable[[str], Any]  # a path of GitHub's REST API to its answer


class NotApproved(ValueError):
    """Nobody who may approve merged this file with a click."""


@dataclass(frozen=True)
class Merge:
    number: int
    at: datetime
    person: Mapping[str, str]  # as `maintainers` in release_passport.py gives it


def blob(content: bytes) -> str:
    """As `git hash-object`."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


def objection(path: str, record: Any) -> str | None:
    """Why this file in `.ois/` could bring in an intent past the check of its merge."""
    fields = record if isinstance(record, dict) else {}
    kind = fields.get("type")
    if kind not in SINGLE:
        return "expected a single record; anything else could hide an intent"
    if kind == "intent" and not path.startswith(INTENTS):
        return f"expected an intent in {INTENTS}, where its pull request shows it"
    claimed = kind == "intent" and fields.get("status") != "draft"
    if claimed or (kind == "decision" and fields.get("gate") == "intent-approval"):
        return "only the merge of its pull request approves an intent"
    return None


def merge_of(
    path: str, content: bytes, *, commit: str, people: Mapping[str, Mapping[str, str]], ask: Ask
) -> Merge:
    """The click that brought the file at `path` with this content into `main`, as `commit` has
    it; `people` are those who may approve, by login."""
    api = f"repos/{REPOSITORY}"
    commits = ask(f"{api}/commits?path={quote(path)}&sha={commit}&per_page=1")
    listed = ask(f"{api}/commits/{commits[0]['sha']}/pulls") if commits else []
    merged = [p["number"] for p in listed if p["merged_at"] and p["base"]["ref"] == "main"]
    if not merged:
        raise NotApproved(f"{path}: no merged pull request brought it to main")
    if len(merged) > 1:
        raise NotApproved(f"{path}: several merged pull requests contain it")

    pull = ask(f"{api}/pulls/{merged[0]}")
    which = f"{path}: pull request #{pull['number']}"
    if pull["auto_merge"]:
        raise NotApproved(f"{which} was merged automatically")
    # GitHub calls a pull request merged, too, when its commits reached main in another way
    made = ask(f"{api}/commits/{pull['merge_commit_sha']}")
    by_github = (made["committer"] or {}).get("login") == "web-flow"
    parents = [parent["sha"] for parent in made["parents"]]
    clicked = by_github and made["commit"]["verification"]["verified"]
    if not clicked or parents[1:] != [pull["head"]["sha"]]:
        raise NotApproved(f'{which} was not merged with "Create a merge commit" on GitHub')

    person = people.get((pull["merged_by"] or {}).get("login", "").lower())
    if person is None:
        raise NotApproved(f"{which} was merged by nobody in RELEASE_APPROVER")
    at = datetime.fromisoformat(pull["merged_at"])
    if "since" in person and at < datetime.fromisoformat(person["since"]):
        raise NotApproved(f"{which} was merged before {person['name']} could approve")

    files = ask(f"{api}/pulls/{pull['number']}/files?per_page={PAGE}")
    names = [name for f in files for name in (f["filename"], f.get("previous_filename")) if name]
    if len(files) >= PAGE or not all(name.startswith(FOLDER) for name in names):
        raise NotApproved(f"{which} has to change only files in {FOLDER}, and fewer than {PAGE}")
    added = {f["filename"]: f["sha"] for f in files if f["status"] == "added"}
    if path not in added:
        raise NotApproved(f"{which} did not add the file")
    if added[path] != blob(content):
        raise NotApproved(f"{which} added a file that differs from this one")
    return Merge(pull["number"], at, person)
