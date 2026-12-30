"""Who merged an intent with a click, from GitHub's answers. The logins are invented."""

from datetime import UTC, datetime
from typing import Any

import pytest
from intent_approval import Ask, NotApproved, blob, merge_of

PATH, CONTENT = ".ois/intents/validator-v2.ois.yaml", b"version: 2\n"
API = "repos/openintentschema/tools"
LAST, HEAD, MERGE, BASE, RELEASED = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
PEOPLE = {
    "some-login": {"name": "maintainer-7d31"},
    "other-login": {"name": "maintainer-2c9a", "since": "2026-12-30T12:00:00Z"},
}
FILE = {"filename": PATH, "status": "added", "sha": blob(CONTENT)}
PULL = {
    "number": 12,
    "merged_at": "2026-12-30T10:00:00Z",
    "merged_by": {"login": "Some-Login"},
    "auto_merge": None,
    "base": {"ref": "main"},
    "head": {"sha": HEAD},
    "merge_commit_sha": MERGE,
}
COMMIT = {
    "parents": [{"sha": BASE}, {"sha": HEAD}],
    "committer": {"login": "web-flow"},
    "commit": {"verification": {"verified": True}},
}


def github(**changed: Any) -> Ask:
    """The answers about a pull request merged with a click, apart from what is changed."""
    pull = PULL | changed.get("pull", {})
    return {
        f"{API}/commits?path={PATH}&sha={RELEASED}&per_page=1": changed.get(
            "commits", [{"sha": LAST}]
        ),
        f"{API}/commits/{LAST}/pulls": changed.get("pulls", [pull]),
        f"{API}/pulls/12": pull,
        f"{API}/commits/{MERGE}": COMMIT | changed.get("merge", {}),
        f"{API}/pulls/12/files?per_page=100": changed.get("files", [FILE]),
    }.__getitem__


def test_a_click_by_a_maintainer_approves() -> None:
    found = merge_of(PATH, CONTENT, commit=RELEASED, people=PEOPLE, ask=github())
    assert (found.number, found.at) == (12, datetime(2026, 12, 30, 10, tzinfo=UTC))
    assert found.person == {"name": "maintainer-7d31"}


def test_other_pull_requests_with_the_commit_do_not_count() -> None:
    open_one = PULL | {"number": 13, "merged_at": None}
    elsewhere = PULL | {"number": 14, "base": {"ref": "next"}}
    ask = github(pulls=[open_one, PULL, elsewhere])
    assert merge_of(PATH, CONTENT, commit=RELEASED, people=PEOPLE, ask=ask).number == 12


def test_a_new_maintainer_approves_from_the_time_in_the_secret_on() -> None:
    at = {"merged_by": {"login": "other-login"}, "merged_at": "2026-12-30T12:00:00Z"}
    found = merge_of(PATH, CONTENT, commit=RELEASED, people=PEOPLE, ask=github(pull=at))
    assert found.person["name"] == "maintainer-2c9a"


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"commits": []}, "no merged pull request"),
        ({"pulls": []}, "no merged pull request"),
        ({"pull": {"merged_at": None}}, "no merged pull request"),
        ({"pull": {"base": {"ref": "next"}}}, "no merged pull request"),
        ({"pulls": [PULL, PULL | {"number": 13}]}, "several"),
        ({"pull": {"auto_merge": {"merge_method": "merge"}}}, "automatically"),
        ({"merge": {"commit": {"verification": {"verified": False}}}}, "Create a merge commit"),
        ({"merge": {"committer": {"login": "some-login"}}}, "Create a merge commit"),
        ({"merge": {"committer": None}}, "Create a merge commit"),
        ({"merge": {"parents": [{"sha": BASE}]}}, "Create a merge commit"),
        ({"merge": {"parents": [{"sha": BASE}, {"sha": LAST}]}}, "Create a merge commit"),
        ({"pull": {"merged_by": {"login": "third-login"}}}, "nobody in RELEASE_APPROVER"),
        ({"pull": {"merged_by": None}}, "nobody in RELEASE_APPROVER"),
        ({"pull": {"merged_by": {"login": "other-login"}}}, "before"),
        ({"files": [FILE, FILE | {"filename": "src/x.py"}]}, "only files in .ois/"),
        ({"files": [FILE, FILE | {"filename": ".oisx/a.json"}]}, "only files in .ois/"),
        (
            {"files": [FILE, FILE | {"filename": ".ois/a", "previous_filename": "src/a"}]},
            "only files in .ois/",
        ),
        ({"files": [FILE | {"filename": f".ois/{n}"} for n in range(100)]}, "only files in .ois/"),
        ({"files": [FILE | {"status": "modified"}]}, "did not add"),
        ({"files": [FILE | {"status": "renamed"}]}, "did not add"),
        ({"files": []}, "did not add"),
        ({"files": [FILE | {"sha": LAST}]}, "differs"),
    ],
)
def test_anything_else_approves_nothing(changed: dict[str, Any], reason: str) -> None:
    with pytest.raises(NotApproved) as refused:
        merge_of(PATH, CONTENT, commit=RELEASED, people=PEOPLE, ask=github(**changed))
    message = str(refused.value)
    assert message.startswith(f"{PATH}: ")
    assert reason in message
    assert "login" not in message.lower()


def test_the_blob_is_that_of_git() -> None:
    assert blob(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
