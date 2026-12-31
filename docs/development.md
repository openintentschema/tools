# Development

How to work on `ois-tools`. How it is built: [architecture.md](architecture.md). Rules for
contributions: [CONTRIBUTING.md](../.github/CONTRIBUTING.md).

## Setup and checks

Requires [uv](https://docs.astral.sh/uv/); it installs the Python version in `.python-version`.

```bash
uv sync                              # .venv from uv.lock
uv run pytest                        # all tests
uv run ruff check && uv run ruff format --check
uv run mypy src tests scripts        # strict
```

CI (`.github/workflows/checks.yml`) runs the same on Python 3.13, 3.14 and 3.15, plus a job that
checks the copies from the specification (below), one that builds the passport of a release and
signs it with a throwaway key, two that build the container image, for linux/amd64 and linux/arm64,
and run the conformance tests in it, and one that installs `ois` with the setup action. Locally:

```bash
uv build --wheel --clear             # the image installs the wheel from dist/
docker build -t ois-tools:dev .
docker run --rm --network none -v "$PWD:/work" --user "$(id -u):$(id -g)" ois-tools:dev \
  validate tests/fixtures/valid/passport.json
```

## Layout

```
src/ois_tools/   the package (modules: architecture.md)
  schemas/           copy of Appendix B
Dockerfile           the container image (.dockerignore keeps the build context small)
tests/
  fixtures/          copy of the conformance fixtures, run by test_fixtures.py
  examples/          copy of the Appendix A examples
  sigstore/          a real Sigstore bundle and a frozen trusted root, for the keyless tests
  test_*.py          unit tests per module; test_robustness.py points references anywhere
scripts/sync_spec.py copies schema, examples and fixtures from the specification
spec.lock            the specification commit the copies come from
scripts/release_passport.py  records a release for its passport (architecture.md)
scripts/intent_approval.py   who merged an intent with a click
scripts/intent_change.py     checks a pull request with a new intent
release-passport.toml  what the script needs to know: files, tests, who wrote them
.ois/                the project's own records: actors, the intent of the validator, its approval
docs/                this file and architecture.md
.github/             CI and release workflows, the setup action (actions/setup), templates,
                     contributing guide, Code of Conduct, security policy
.gitlab/ci/          the GitLab CI template
```

## Copies from the specification

The schema, the examples and the conformance fixtures are copies from the
[specification repository](https://github.com/openintentschema/openintentschema). Never edit
them here. To update them, check out the specification next to this repository, commit there,
and run:

```bash
uv run scripts/sync_spec.py ../openintentschema
```

The script refuses a checkout with uncommitted changes and records its commit in `spec.lock`.
CI checks out the specification at that commit and fails if a copy differs
(`sync_spec.py --check`). Push the specification first, then this repository.

## Changing what the validator reports

What the validator accepts and reports is defined by the specification and its fixtures, so a
change starts there:

1. **Specification:** an RFC issue for a new or changed rule. Fixtures for it are added to
   `fixtures/generate.py`; their expected reports go into `fixtures/manifest.json` by running the
   generator. How the rule is read goes into `fixtures/README.md`.
2. **Sync** the fixtures here and watch them fail: `tests/test_fixtures.py` compares every
   fixture with the manifest for the rules in `IMPLEMENTED`.
3. **Implement** the rule in `rules.py` as one function `Document -> Iterator[Report]`, in rule
   order, and register it in `RECORD_RULES` (applies to single records too) or
   `CONTAINER_RULES`; R21 alone lives in `declared.py`, because it needs the coverage. Check a
   resolved record's `type` before reading its fields, and skip what an unresolved reference
   hides (R10 reports it).
4. **Enable** a new rule in `IMPLEMENTED` once its fixtures pass.
5. **Require** it, best before step 3: `tests/test_release_records.py` asks for a criterion for each
   rule in `IMPLEMENTED`.
   - `ois intent next` drafts the next version of the intent in `.ois/intents/`. It comes in a pull
     request that changes nothing outside `.ois/`; the job `intent` shows what is new and names what
     would keep the merge from approving it.
   - The maintainer approves it by merging with *Create a merge commit*. Squash, rebase and
     auto-merge do not count, nor does `ois intent approve`.
   - From then on the intent never changes, and no release has a passport until each criterion has a
     test. A fix that cannot wait starts at the last tag and is tagged there.

A bug that is not a question of reading the specification gets a unit test here first, then the
fix.

## Releases

1. Add the changes under a new version in `CHANGELOG.md` and set the version in `pyproject.toml`,
   in the `version` default of `.github/actions/setup/action.yml` and in the image tag of
   `.gitlab/ci/ois.gitlab-ci.yml`; `tests/test_ci_templates.py` checks that they agree. The
   version also stands in the README (image tags, action ref, GitLab include URL) and in the
   header comment of the GitLab template; then run `uv lock`.
2. Say who wrote what: `release-passport.toml` names the version of the agent that made the latest
   change and every model that took part, each with `since`, the time it was first named. Agents
   enter themselves (AGENTS.md); the script makes the records. Use the same lines in `tools-js`.
   People who wrote code and want to be named add `[[contributors]]` with a pseudonym and `since`.
   A known defect of the validator is recorded with `ois record finding` while it is open.
3. Merge to `main` and wait for CI.
4. Rehearse if the release jobs, `scripts/release_passport.py`, `release-passport.toml`, `.ois/` or
   the secret `RELEASE_APPROVER` changed: *Actions →
   Publish to PyPI and the container registry → Run workflow* on `main`, then approve
   `rehearsal`. It ends with `check` and publishes no package and no release; the signature is
   entered in the public transparency log all the same.
5. Push a tag: `git tag v<version> && git push origin v<version>`. Approve `pypi` once the job
   `evidence` is green, not before.

The workflow `.github/workflows/release.yml` checks that tag and version match, builds the
package, smoke-tests the installed wheel and publishes to PyPI with trusted publishing: no
stored token, and PyPI records signed attestations of where the package was built. Beside the tests
it builds the container image from the same wheel for linux/amd64 and linux/arm64 and runs the
conformance tests in it. After the PyPI job it pushes these images to
`ghcr.io/openintentschema/ois-tools` (tags `<version>`, `<major>.<minor>`, `latest`) with an SBOM,
attests the build provenance and runs the image once without network. A last job installs the
release from PyPI with the setup action. The
`pypi` environment asks a maintainer to approve each release and accepts only tags `v*`
(*Settings → Environments → pypi*). A published version cannot be replaced; fix forward with a
new version.

Beside it, the workflow publishes the signed passport of the release as a GitHub release (reasons
and jobs: [architecture.md](architecture.md#the-projects-own-passport)). For that:

- **Approve `pypi` as a person in the secret `RELEASE_APPROVER`.** Without the approval of such a
  person there is no passport.
- **If `evidence` is red, reject the release.** `pypi` still asks for the approval when the tests
  passed and only recording them failed; approving then gives a version without a passport.
- **If `container` is red,** look before you approve. A failed test is a defect: reject the release. A
  failed download is none: approve, and choose *Re-run failed jobs* once `approval` is green.
- **If `passport`, `sign`, `check`, `release`, `image` or `action` fails,** choose *Re-run failed
  jobs*, never *Re-run all jobs*.
- **If `requirements` fails,** its message says why the newest intent is not approved. Merge the next
  version in a pull request of its own, then delete the tag and push it again. If GitHub did not
  answer, only the latter.
- **If `build`, `evidence`, `publish` or `approval` fails,** a re-run cannot give a passport, because
  GitHub returns no approval once a run has a second attempt. Delete the tag, push it again and
  approve the new run. If PyPI has the files already, do so soon: two builds of one commit are
  identical while the build backend is the same, and PyPI should accept a file it already has
  (expected from its source, not yet tried).
- **The pseudonym `maintainer-7d31` is no secret.** Whoever looks at `MAINTAINERS.md` and at the
  reviews on GitHub can resolve it. It keeps names out of records, which never change.

A new maintainer needs no file and no commit: add the person as required reviewer of the
environments and to the secret `RELEASE_APPROVER`, one line per person with the login, a pseudonym
of `maintainer-` and four random hexadecimal digits, and the current time. The pipeline makes the
record. The secret is the same in every repository of the project, and a line stays as it is while
an intent holds that this person approved; otherwise passports contradict each other. Who may no
longer approve loses the write access and the place at the environments. A login alone stands for
`maintainer-7d31`. A line in the wrong form stops a release before
anything is published; a wrong login shows only afterwards and costs that version its passport, so
rehearse after a change.

```
<login of the first maintainer>
<login> maintainer-2c9a 2026-12-31T00:00:00Z
```

Set once, on GitHub in *Settings*: the secret `RELEASE_APPROVER` with the login of the maintainer
(*Secrets and variables → Actions*), the environment `rehearsal` with the same person as required
reviewer (*Environments*), and *Enable release immutability* (*General → Releases*). In the
environments `pypi` and `rehearsal`, *Allow administrators to bypass configured protection rules*
is off, so that no release goes out without a review. On PyPI, the
trusted publisher names the environment `pypi`; otherwise every job with `id-token: write` could
publish.

The first image push created the package on GitHub as private; it was made public once under
*Packages → ois-tools → Package settings → Change visibility* and is linked to this repository
through the image label `org.opencontainers.image.source`.

After a release, update the guides on the website (specification repository,
`site/src/content/docs/`) that describe a changed command, set `OIS_TOOLS` in the comparison job
of [tools-js](https://github.com/openintentschema/tools-js) when what the validator reports
changed, and install the new version from PyPI
once to check it (`uvx --refresh --from ois-tools==<version> ois --version`; shields.io caches the PyPI
badge for up to six hours).

## Conventions

- Newest released versions of Python, libraries, tools and GitHub Actions, looked up rather than
  remembered. Actions are pinned to a commit SHA, base images in the `Dockerfile` to a digest,
  each with the version as a comment or tag. Dependencies are
  updated by hand, without bots.
- Python 3.13 or later, ruff with line length 100, mypy strict, pytest.
- English in code and documentation; rule IDs and levels exactly as in the specification.
- Every commit carries a DCO sign-off: `git commit -s -m "<what changed>"`, one line.
- No network access at run time: commands read local files and the local Git checkout only. The
  one exception, `ois trust update`, fetches a trusted root when asked; keep it that way.
  Verify a new feature in a sandbox that blocks the network before stating otherwise.
