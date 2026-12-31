"""The GitHub Action and the GitLab CI template install the same version as the package, and
the container image describes itself as the package does."""

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parent.parent
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
ACTION = ROOT / ".github" / "actions" / "setup" / "action.yml"
LABEL = "org.opencontainers.image."
PINNED = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")


def load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_the_action_installs_this_version() -> None:
    action = load(ACTION)
    assert action["runs"]["using"] == "composite"
    assert action["inputs"]["version"]["default"] == VERSION
    assert "ois-version" in action["outputs"]


def test_the_action_pins_what_it_uses() -> None:
    action = load(ACTION)
    used = [step["uses"] for step in action["runs"]["steps"] if "uses" in step]
    assert used and all(PINNED.match(ref) for ref in used)
    text = ACTION.read_text(encoding="utf-8")
    assert all(re.search(rf"{re.escape(ref)} # v\d", text) for ref in used)


def test_the_gitlab_template_uses_the_image_of_this_version() -> None:
    template = load(ROOT / ".gitlab" / "ci" / "ois.gitlab-ci.yml")
    image = template[".ois"]["image"]
    assert image["name"] == f"ghcr.io/openintentschema/ois-tools:{VERSION}"
    assert image["entrypoint"] == [""]
    junit = template[".ois-junit"]
    assert junit["extends"] == ".ois"
    assert any("ois junit" in line for line in junit["script"])
    assert junit["artifacts"]["when"] == "always"


def test_the_image_describes_itself_as_the_package_does() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    labels = dict(re.findall(rf'{re.escape(LABEL)}(\w+)="([^"]*)"', dockerfile))
    [author] = PROJECT["authors"]
    assert labels["title"] == PROJECT["name"]
    assert labels["description"] == PROJECT["description"]
    assert labels["authors"] == f"{author['name']} <{author['email']}>"
    assert labels["vendor"] == "Open Intent Schema"
    assert labels["url"] == PROJECT["urls"]["Homepage"]
    assert labels["licenses"] == PROJECT["license"]


def test_the_image_holds_the_package_that_was_tested() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY dist/*.whl " in dockerfile
    assert "uv build" not in dockerfile and "COPY src" not in dockerfile
    context = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert [line for line in context if line.startswith("!")] == [
        "!pyproject.toml",
        "!uv.lock",
        "!dist/*.whl",
    ]


def test_the_build_adds_only_what_the_dockerfile_cannot_know() -> None:
    workflow = load(ROOT / ".github" / "workflows" / "container.yml")
    steps = workflow["jobs"]["build"]["steps"]
    [push] = [step for step in steps if "build-push-action" in step.get("uses", "")]
    names = {line.partition("=")[0] for line in push["with"]["labels"].splitlines()}
    assert names == {f"{LABEL}version", f"{LABEL}revision", f"{LABEL}created"}
