"""release.yml: who may sign and publish, what a rehearsal leaves out, and that a problem with the
passport does not reach PyPI."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = Path(__file__).parent.parent / ".github" / "workflows" / "release.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
JOBS: dict[str, dict[str, Any]] = yaml.safe_load(TEXT)["jobs"]
CHECKS: dict[str, dict[str, Any]] = yaml.safe_load(
    (WORKFLOW.parent / "checks.yml").read_text(encoding="utf-8")
)["jobs"]
CONTAINER = yaml.safe_load((WORKFLOW.parent / "container.yml").read_text(encoding="utf-8"))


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
    assert holding("packages") == {"image"}
    assert CONTAINER["permissions"] == {"contents": "read"}
    assert "permissions" not in CONTAINER["jobs"]["build"]


def test_the_jobs_that_sign_or_write_run_no_project_code() -> None:
    downloads = "actions/download-artifact"
    assert set(used("publish")) == {downloads, "pypa/gh-action-pypi-publish"}
    assert set(used("sign")) == {downloads, "actions/attest", "actions/upload-artifact"}
    assert set(used("release")) == {downloads}
    assert scripts("publish") == scripts("sign") == ""
    assert "gh release create" in scripts("release")
    assert "docker buildx imagetools create" in scripts("image")
    for name in ("release", "image"):
        assert "actions/checkout" not in used(name)
        assert not re.search(r"\b(uv|uvx|python3?|pip|bash|sh|ois|build) ", scripts(name))


def test_a_rehearsal_publishes_nothing() -> None:
    assert "github.event_name == 'push'" in JOBS["publish"]["if"]
    assert "github.event_name == 'workflow_dispatch'" in JOBS["rehearsal"]["if"]
    for name in ("image", "action", "release"):
        assert "needs.publish.result == 'success'" in JOBS[name]["if"]
    assert JOBS["publish"]["environment"]["name"] == "pypi"
    assert JOBS["rehearsal"]["environment"] == "rehearsal"


def test_the_tested_image_is_the_one_published() -> None:
    build = CONTAINER["jobs"]["build"]
    assert {m["platform"]: m["runner"] for m in build["strategy"]["matrix"]["include"]} == {
        "amd64": "ubuntu-latest",
        "arm64": "ubuntu-24.04-arm",
    }
    steps = [s.get("name") or s.get("uses", "").partition("@")[0] for s in build["steps"]]
    tested = steps.index("The conformance tests, against the package in the image")
    assert steps.index("docker/build-push-action") < tested < steps.index("actions/upload-artifact")
    for jobs in (JOBS, CHECKS):
        assert jobs["container"]["uses"] == "./.github/workflows/container.yml"
        assert "dist" in str(jobs[jobs["container"]["needs"]]["steps"])
    assert set(needs("image")) == {"publish"}
    [download] = [s["with"] for s in JOBS["image"]["steps"] if "download-artifact" in str(s)]
    [upload] = [s["with"] for s in build["steps"] if "upload-artifact" in str(s)]
    assert upload["name"].startswith(download["pattern"].rstrip("*"))


def test_the_conformance_tests_in_the_image_count_and_cannot_be_hidden() -> None:
    build = CONTAINER["jobs"]["build"]
    [test] = [s for s in build["steps"] if str(s.get("name")).startswith("The conformance tests")]
    assert test["run"].rstrip().endswith("-m pytest -q -p no:cacheprovider tests/test_fixtures.py")
    mounted = re.findall(r'-v "\$PWD/?([^:]*):([^"]*)"', test["run"])
    assert mounted == [("testing", "/testing:ro"), ("tests", "/work/tests:ro")]
    assert "--network none" in test["run"] and "PYTHONPATH=/testing " in test["run"]
    for step in build["steps"]:
        assert step.get("if") in (None, "inputs.keep")
    [checkout] = [s for s in build["steps"] if "actions/checkout" in str(s)]
    assert "with" not in checkout  # the commit of the run
    [upload] = [s["with"] for s in build["steps"] if "upload-artifact" in str(s)]
    assert upload["name"] == "image-${{ matrix.platform }}"


def test_both_images_are_published_and_nothing_else() -> None:
    assert JOBS["container"]["with"] == {"keep": True}
    assert "for folder in image-*; do" in scripts("image")
    assert '"${tags[@]}" --metadata-file pushed.json "${images[@]}"' in scripts("image")


def test_a_skipped_or_failed_job_does_not_skip_the_rest() -> None:
    # without a status function GitHub adds success(), which counts every earlier job
    later = {"publish", "rehearsal"} | after("publish") | after("rehearsal")
    assert later >= {"approval", "passport", "sign", "check", "release", "image", "action"}
    for name in later:
        condition = JOBS[name]["if"]
        assert "!cancelled()" in condition
        required = re.findall(r"needs\.(\w+)\.result == 'success'", condition)
        assert required and set(required) <= set(needs(name))


def test_only_a_wheel_that_passed_the_conformance_tests_is_published() -> None:
    for name in ("publish", "rehearsal"):
        condition = JOBS[name]["if"]
        assert "needs.build.result == 'success'" in condition
        assert "needs.evidence.outputs.conformance == 'passed'" in condition
        assert "needs.evidence.result" not in condition  # recording may fail
        assert "needs.container.result == 'success'" in condition
        assert set(needs(name)) == {"build", "evidence", "container"}


def test_nothing_is_published_without_approved_requirements() -> None:
    assert JOBS["requirements"]["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert set(needs("evidence")) == {"build", "requirements"}
    # no condition: without requirements it is skipped, and publish waits for its output
    assert "if" not in JOBS["evidence"]
    assert "--requirements requirements.json" in scripts("evidence")


def test_every_pull_request_is_checked_for_a_new_intent() -> None:
    job = CHECKS["intent"]
    assert job["if"] == "github.event_name == 'pull_request'"
    assert '"$BASE" "$HEAD"' in job["steps"][-1]["run"]


def test_a_release_is_no_trial() -> None:
    assert "--trial" not in TEXT


def test_the_signer_is_checked_by_two_programs() -> None:
    for wanted in ("cosign verify-blob-attestation", "--signer", "--artifact", '"${files[@]}"'):
        assert wanted in scripts("check")
    identity = "https://github.com/$GITHUB_WORKFLOW_REF"
    assert f'--certificate-identity "{identity}"' in scripts("check")
    assert f'--signer "https://token.actions.githubusercontent.com={identity}"' in scripts("check")


def test_no_step_hides_a_failure() -> None:
    for name in ("release.yml", "container.yml", "checks.yml"):
        text = (WORKFLOW.parent / name).read_text(encoding="utf-8")
        assert not re.search(r"continue-on-error|\|\| *(true|:|echo)", text), name


def test_the_logins_of_the_maintainers_reach_these_steps_only() -> None:
    holders = [
        (name, step)
        for name, job in JOBS.items()
        for step in job.get("steps", [])
        if "RELEASE_APPROVER" in str(step)
    ]
    assert [name for name, _ in holders] == ["requirements", "approval"]
    for name, step in holders:  # one command, whose failure and output nothing else touches
        command = "uv run --locked --no-dev python scripts/release_passport.py"
        assert step["run"].startswith(f"{command} {name} ")
        assert len(step["run"].replace("\\\n", "").splitlines()) == 1
        assert not re.search(r"[|;&<>]", step["run"])
    assert TEXT.count("secrets.RELEASE_APPROVER") == 2


def test_the_approved_job_is_named_as_it_is_called() -> None:
    [step] = [step for step in JOBS["approval"]["steps"] if "approval --" in step.get("run", "")]
    for name in ("publish", "rehearsal"):
        assert JOBS[name]["name"] in step["env"]["JOB"]


GH = """#!/bin/bash
case "$2" in
  */approvals) name=approvals answer='[{"state": "approved"}]' ;;
  *) name=jobs answer='{"jobs": []}' ;;
esac
echo call >> "$name.calls"
if [ "$(wc -l < "$name.calls")" -lt "$WORKS_FROM" ]; then echo '{"message": "no"}'; exit 1; fi
echo "$answer"
"""


@pytest.mark.skipif(not (shutil.which("jq") and shutil.which("bash")), reason="needs jq and bash")
@pytest.mark.parametrize(("works_from", "status"), [(1, 0), (2, 0), (99, 1)])
def test_the_approval_is_asked_for_until_github_answers(
    tmp_path: Path, works_from: int, status: int
) -> None:
    [script] = [
        step["run"] for step in JOBS["approval"]["steps"] if "gh api" in step.get("run", "")
    ]
    for name, content in (("gh", GH), ("sleep", "#!/bin/bash\n")):
        (tmp_path / name).write_text(content)
        (tmp_path / name).chmod(0o755)
    path = f"{tmp_path}:{os.environ['PATH']}"
    environment = {"PATH": path, "API": "repos/x", "WORKS_FROM": str(works_from)}
    run = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=environment)
    assert run.returncode == status
    if status == 0:
        assert json.loads((tmp_path / "approvals.json").read_text()) == [{"state": "approved"}]
        assert json.loads((tmp_path / "jobs.json").read_text()) == {"jobs": []}


def test_the_release_text_comes_from_the_checked_passport() -> None:
    names = [step.get("name", "") for step in JOBS["check"]["steps"]]
    assert names.index("Who did what") > names.index("States what was built")
    assert "GITHUB_STEP_SUMMARY" in scripts("check")  # so that a rehearsal shows it too
    downloads = [s["with"] for s in JOBS["release"]["steps"] if "uses" in s]
    [files] = [d["path"] for d in downloads if "checked" in d.get("pattern", "")]
    [text] = [d["path"] for d in downloads if d.get("name") == "summary"]
    assert files != text  # the text is not an asset
    assert f"cat {text}summary.md" in scripts("release")
    assert "--notes-file" in scripts("release")


@pytest.mark.parametrize("path", sorted(WORKFLOW.parent.glob("*.yml")), ids=lambda path: path.name)
def test_every_action_is_pinned(path: Path) -> None:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if "uses:" in line]
    remote = [line for line in lines if "uses: ./" not in line]
    assert remote
    assert all(re.search(r"uses: [\w./-]+@[0-9a-f]{40} # v\d", line) for line in remote)
