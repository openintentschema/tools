# AGENTS.md

Guidance for coding agents and new contributors. Start with [README.md](README.md).

## What this repository is

The reference tools of the Open Intent Schema (OIS): one command, `ois`, with `validate` (the
reference validator), the tools that write records (`junit`, `cucumber`, `measure`, `intent`,
`record`, `passport`), `coverage` (computes and checks intent coverage) and signing (`sign` and `key` for DSSE with own keys, `trust`
for Sigstore trusted roots; Sigstore bundles are verified with the `sigstore` extra). Published on PyPI as `ois-tools`
(Python 3.13+, Apache-2.0) and as the container image
`ghcr.io/openintentschema/ois-tools`. Up to 0.5.0 it was called `ois-validator`.

The standard lives in [openintentschema/openintentschema](https://github.com/openintentschema/openintentschema),
usually checked out next to this one as `../openintentschema`. **The validator implements the
specification; it never defines it.** What is valid, which rule applies and at which level is
decided there; `fixtures/README.md` there fixes how each rule is read. If the two disagree, the
specification wins and a gap is fixed there by RFC, not worked around here. Nothing here may
depend on, name or favour a product or vendor. Records under `.ois/` state who produced what,
with agent, model and provider, because the specification requires it (R19); that is a fact and no
preference. The release text made from them repeats it. A second implementation of the validator,
for Node.js, lives in [openintentschema/tools-js](https://github.com/openintentschema/tools-js); a
rule change lands in both.

## Where things are

| Path | Content |
| --- | --- |
| `src/ois_tools/` | the package; one module per concern, see [docs/architecture.md](docs/architecture.md) |
| `tests/` | unit tests per module; `fixtures/` and `examples/` are copies from the specification; `junit/`, `cucumber/`, `measures/` are reports of real runs |
| `scripts/sync_spec.py`, `spec.lock` | copy schema, examples and fixtures; the specification commit they come from |
| `.ois/`, `release-passport.toml`, `scripts/release_passport.py` | the project's own records, who wrote the code, and the script that builds the passport of a release from them, see [docs/architecture.md](docs/architecture.md#the-projects-own-passport) |
| `Dockerfile` | the container image `ghcr.io/openintentschema/ois-tools`, built and tested by `.github/workflows/container.yml`, published by `release.yml` |
| `.github/actions/setup/`, `.gitlab/ci/` | the GitHub Action and the GitLab CI template; their versions follow `pyproject.toml` |
| `docs/` | [architecture.md](docs/architecture.md) (design decisions), [development.md](docs/development.md) (setup, adding a rule, releases) |
| `.github/` | CI and release workflows, templates, contributing guide, Code of Conduct, security policy |

## Commands

```bash
uv sync                                         # .venv from uv.lock
uv run pytest                                   # all tests, including every conformance fixture
uv run ruff check && uv run ruff format --check
uv run mypy src tests scripts                   # strict
uv run scripts/sync_spec.py ../openintentschema # update the copies from a clean checkout
```

## Rules for changes

- Never edit the copies in `tests/fixtures/`, `tests/examples/` or `src/ois_tools/schemas/`;
  change the specification repository and sync.
- A new or changed rule starts as an RFC there; then fixtures, sync, implementation, and the rule
  in `IMPLEMENTED` of `tests/test_fixtures.py` (see docs/development.md).
- Tests first; a bug fix starts with a test that shows the bug.
- A report format is supported from a real run of the newest release of its tool, kept in
  `tests/junit/`, `tests/cucumber/` or `tests/measures/` with error texts shortened and local paths
  replaced; the test module's docstring names the versions.
- Every command validates what it writes and opens no network connection; the one exception is
  `ois trust update`, which fetches a Sigstore trusted root when run.
- Code comments and docstrings state only the essentials; rationale goes to
  `docs/architecture.md`.
- Keep `docs/architecture.md` current with design decisions, `CHANGELOG.md` with user-visible
  changes, and the README and the website guides with every changed command.
- Open work stands in [ROADMAP.md](https://github.com/openintentschema/openintentschema/blob/main/ROADMAP.md)
  of the specification repository, for all three repositories.
- Changelog: one short line per change that a user notices, at most three or four per version, no
  reasons and no internals; breaking changes marked **Breaking**.
- English everywhere; rule IDs and levels exactly as in the specification.
- Newest released versions of Python, libraries, tools and GitHub Actions, looked up rather than
  remembered; Actions pinned to a commit SHA with the version as a comment; no update bots.
- An agent that writes code or tests enters itself in `release-passport.toml`: its version, its
  model if it is not listed yet, and the time as `since`. Nobody else has to do anything.
- Records in `.ois/` never change: a new version of the intent is a new draft in a pull request of
  its own, and only the maintainer approves it, by merging.
- Commits: one line, with DCO sign-off: `git commit -s -m "<what changed>"`.
