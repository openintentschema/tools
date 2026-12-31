"""Checks a pull request with a new intent of the project and shows what its merge approves, for
checks.yml. The release checks the merge itself (intent_approval.py); docs/architecture.md has the
reasons."""

import argparse
import json
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import PurePath
from types import MappingProxyType
from typing import Any

from intent_approval import FOLDER, INTENTS, objection
from release_passport import row

from ois_tools import records, validate
from ois_tools.authoring import SUFFIXES, AuthoringError, loads
from ois_tools.report import Level

Record = dict[str, Any]

OF_THE_VERSION = {"criteria", "digest", "createdAt", "status", "supersedes", "version"}


def problems(
    changes: Sequence[tuple[str, str]],
    added: Mapping[str, Any],
    intents: Mapping[str, Record] = MappingProxyType({}),
) -> list[str]:
    """Why the merge would not approve an intent: for changes as `git diff --name-status` lists
    them, the files `added` in `.ois/` and all `intents` there, by path."""
    new = [path for path, r in added.items() if path.startswith(INTENTS) or _is_intent(r)]
    found = [
        f"{path}: a new intent comes in a pull request of its own"
        for _, path in changes
        if new and not path.startswith(FOLDER)
    ]
    found += [
        f"{path}: a record never changes; write the next intent with `ois intent next`"
        for status, path in changes
        if status != "A" and _holds_a_record(path)
    ]
    for path, record in added.items():
        if why := objection(path, record):
            found.append(f"{path}: {why}")
            continue
        violations = [r for r in validate(record).reports if r.level is Level.VIOLATION]
        found += [f"{path}: [{r.rule}] {r.path}: {r.message}" for r in violations]
        if _is_intent(record) and not violations:
            version = records.reference(record)
            found += [
                f"{path}: {version.rpartition('/')[2]} exists already in {other}"
                for other, intent in intents.items()
                if other != path and records.reference(intent) == version
            ]
    return found


def _holds_a_record(path: str) -> bool:
    """As the release reads `.ois/`."""
    return path.startswith(FOLDER) and PurePath(path).suffix in SUFFIXES


def _is_intent(record: Any) -> bool:
    return isinstance(record, dict) and record.get("type") == "intent"


def describe(intent: Record, previous: Record | None) -> str:
    """What the merge approves, against the version before: Markdown."""
    before = {c["key"]: c for c in previous["criteria"]} if previous else {}
    after = {c["key"]: c for c in intent["criteria"]}
    rows = [
        (key, "removed", criterion["statement"])
        for key, criterion in before.items()
        if key not in after
    ]
    if previous and (changes := "; ".join(_differences(previous, intent, OF_THE_VERSION))):
        rows.append(("*the intent itself*", "changed", changes))
    same = 0
    for key, criterion in after.items():
        if key not in before:
            others = "; ".join(
                f"{name}: {_text(value)}"
                for name, value in criterion.items()
                if name not in ("key", "statement", "digest")
            )
            rows.append((key, "added", criterion["statement"] + (f" ({others})" if others else "")))
        elif changes := "; ".join(_differences(before[key], criterion, {"digest"})):
            rows.append((key, "changed", changes))
        else:
            same += 1
    lines = [
        f"## {' '.join(intent['title'].split())}, version {intent['version']}",
        "",
        'Merging this pull request with "Create a merge commit" approves these requirements.',
        "",
        "| Requirement | Change | What it says |",
        "| --- | --- | --- |",
        *(row(cells) for cells in rows),
        "",
    ]
    if same:
        lines += [f"{same} requirements stay as they are.", ""]
    return "\n".join(lines)


def _differences(old: Record, new: Record, without: set[str]) -> Iterator[str]:
    for name in [*old, *(name for name in new if name not in old)]:
        if name not in without and old.get(name) != new.get(name):
            yield f"{name}: {_text(old.get(name))} → {_text(new.get(name))}"


def _text(value: Any) -> str:
    if value is None:
        return "nothing"
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="the commit the pull request goes to")
    parser.add_argument("head", help="its last commit")
    args = parser.parse_args(argv)
    listed = _git("diff", "--name-status", "--no-renames", "-z", f"{args.base}...{args.head}")
    names = listed.split("\0")[:-1]
    changes = list(zip(names[::2], names[1::2], strict=True))
    there = _git("ls-tree", "-r", "--name-only", "-z", args.head, INTENTS).split("\0")[:-1]
    try:
        new = [path for status, path in changes if status == "A" and _holds_a_record(path)]
        added = {path: _read(args.head, path) for path in new}
        files = {path: _read(args.head, path) for path in there if _holds_a_record(path)}
        intents = {path: record for path, record in files.items() if _is_intent(record)}
        found = problems(changes, added, intents)
    except AuthoringError as error:
        found = [str(error)]
    if found:
        print("The merge would not approve the intent:\n")
        print("\n".join(f"- {problem}" for problem in found))
        print("\n".join(found), file=sys.stderr)
        return 1
    versions = {records.reference(intent): intent for intent in intents.values()}
    for record in added.values():
        if _is_intent(record):
            print(describe(record, versions.get(record.get("supersedes", ""))))
    return 0


def _read(commit: str, path: str) -> Any:
    try:
        return loads(_git("show", f"{commit}:{path}"), json_only=path.endswith(".json"))
    except AuthoringError as error:
        raise AuthoringError(f"{path}: {error}") from error


def _git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], check=True, capture_output=True, text=True).stdout


if __name__ == "__main__":
    sys.exit(main())
