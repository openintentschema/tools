"""release.yml: who may sign and publish, what a rehearsal leaves out, and that a problem with the
passport does not reach PyPI."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = Path(__file__).parent.parent / ".github" / "workflows" / "release.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
JOBS: dict[str, dict[str, Any]] = yaml.safe_load(TEXT)["jobs"]


def holding(permission: str) -> set[str]:
    """The jobs that may write with this permission."""
    return {
        name for name, job in JOBS.items() if job.get("permissions", {}).get(permission) == "write"
    }


def needs(name: str) -> list[str]:
    listed = JOBS[name].get("needs", [])
    return [listed] if isinstance(listed, str) else listed


def after(name: str) -> set[str]:
    """The jobs that need this one, directly or not."""
    direct = {other for other in JOBS if name in needs(other)}
    return direct.union(*(after(other) for other in direct))


def used(name: str) -> list[str]:
    return [step["uses"].partition("@")[0] for step in JOBS[name]["steps"] if "uses" in step]


def scripts(name: str) -> str:
    return "\n".join(step["run"] for step in JOBS[name]["steps"] if "run" in step)


def test_only_these_jobs_can_sign_or_write() -> None:
    assert yaml.safe_load(TEXT)["permissions"] == {"contents": "read"}
    assert holding("id-token") == {"publish", "image", "sign"}
    assert holding("attestations") == {"image", "sign"}
    assert holding("contents") == {"release"}


def test_the_jobs_that_sign_or_write_run_no_project_code() -> None:
    downloads = "actions/download-artifact"
    assert set(used("publish")) == {downloads, "pypa/gh-action-pypi-publish"}
    assert set(used("sign")) == {downloads, "actions/attest", "actions/upload-artifact"}
    assert set(used("release")) == {downloads}
    assert scripts("publish") == scripts("sign") == ""
    assert "gh release create" in scripts("release")
    assert not re.search(r"\b(uv|uvx|python3?|pip|bash|sh|ois) ", scripts("release"))


def test_a_rehearsal_publishes_nothing() -> None:
    assert "github.event_name == 'push'" in JOBS["publish"]["if"]
    assert "github.event_name == 'workflow_dispatch'" in JOBS["rehearsal"]["if"]
    for name in ("image", "action", "release"):
        assert "needs.publish.result == 'success'" in JOBS[name]["if"]
    assert JOBS["publish"]["environment"]["name"] == "pypi"
    assert JOBS["rehearsal"]["environment"] == "rehearsal"


def test_a_skipped_or_failed_job_does_not_skip_the_rest() -> None:
    # without a status function GitHub adds success(), which counts every earlier job
    later = {"publish", "rehearsal"} | after("publish") | after("rehearsal")
    assert later >= {"approval", "passport", "sign", "check", "release", "image", "action"}
    for name in later:
        condition = JOBS[name]["if"]
        assert "!cancelled()" in condition
        required = re.findall(r"needs\.(\w+)\.result == 'success'", condition)
        assert required and set(required) <= set(needs(name))


def test_a_failed_conformance_test_stops_publishing_and_a_failed_recording_does_not() -> None:
    for name in ("publish", "rehearsal"):
        condition = JOBS[name]["if"]
        assert "needs.build.result == 'success'" in condition
        assert "needs.evidence.outputs.conformance != 'failed'" in condition
        assert "needs.evidence.result" not in condition
    assert set(needs("publish")) == {"build", "evidence"}


def test_the_login_of_the_approver_reaches_one_step_only() -> None:
    holders = [
        (name, step)
        for name, job in JOBS.items()
        for step in job["steps"]
        if "RELEASE_APPROVER" in str(step)
    ]
    assert [name for name, _ in holders] == ["approval"]
    assert TEXT.count("secrets.RELEASE_APPROVER") == 1


def test_the_approved_job_is_named_as_it_is_called() -> None:
    [step] = [step for step in JOBS["approval"]["steps"] if "approval --" in step.get("run", "")]
    for name in ("publish", "rehearsal"):
        assert JOBS[name]["name"] in step["env"]["JOB"]


@pytest.mark.parametrize("path", sorted(WORKFLOW.parent.glob("*.yml")), ids=lambda path: path.name)
def test_every_action_is_pinned(path: Path) -> None:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if "uses:" in line]
    remote = [line for line in lines if "uses: ./" not in line]
    assert remote
    assert all(re.search(r"uses: [\w./-]+@[0-9a-f]{40} # v\d", line) for line in remote)
