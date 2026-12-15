# Changelog

`ois-tools`, called `ois-validator` up to 0.5.0. [Semantic Versioning](https://semver.org/);
during 0.x any release may change behaviour.

## Unreleased

## 0.18.1 (2026-12-15)

- `ois coverage`: a declared value is compared at two decimals or more. Before, a value
  written without decimals was compared after rounding to a whole number, so a passport that
  declared `intentCoverage` 1.0 agreed with a computed 0.6, and 0.0 with 0.4.
- `ois --help` says that `ois cucumber` records evidence for intents, not for one.

## 0.18.0 (2026-12-15)

- `ois junit` and `ois cucumber` take `--intent` more than once. A key counts for the one
  intent that has such a criterion; where several have it, the test names its intent too, by
  the last part of the intent's id: `INT-7 AC-1` in a `criterion` property, a tag or the name of
  a test, the tag `@INT-7` on a feature, a rule or a scenario. A key that fits several intents
  gives no evidence and is reported.
- `ois junit` and `ois cucumber` without `--intent` record evidence for each intent among the
  records in its latest approved version. For `ois junit`, `--test-producer` selects this, and
  `--suite` alone still writes the Level 1 bundle.
- `ois junit` and `ois cucumber`: a test that names an intent among the records which the run
  is not for gives no evidence, and such tests are counted. Before, a run for `INT-7` took a
  test named `INT-8 AC-1` as evidence for `AC-1` of `INT-7`.
- `ois intent from-gherkin` and `ois cucumber` do not take a tag that names the intent for a
  second key tag.
- `ois cucumber`: a scenario with several key tags gives no evidence and is reported; before,
  the run was refused.
- `ois junit`: a test file with tests for several intents gets the criteria of all of them as
  its context when they are recorded in one run.

## 0.17.0 (2026-12-15)

Draft 6 of the specification, which is version 0.2: records carry `"ois": "0.2"`, and the
passport predicate type, the schema `$id` and the coverage method URI end in `v0.2`. Records and
passports of version 0.1 are rejected; check them with `ois-tools` up to 0.16.

- R16: the build of one release decision covers every subject of the statement, by its own
  digest or that of one of its inputs. `ois passport build --subject [NAME=]REF` lists the parts
  of a release as subjects.
- R17: a criterion digest is computed over the normal form of its statement, so a statement that
  was only reformatted keeps its digest and its evidence.
- R18, delegation: `ois record decision --gate delegation` with `--grant-gate`,
  `--grant-subject`, `--grant-model` and `--valid-until`, and `--authority` on the decision made
  under it.
- R19, models as actors: `ois record actor --kind model --operator`, and `--model` on
  `ois record artifact`, `ois record decision` and `ois intent from-gherkin`; `--test-model` on
  `ois junit`, `ois cucumber` and `ois measure`. `ois record actor --model` is gone.
  `intentCoverageDiverse` compares the models of the test and of the subject.
- Conditions on a target: `statistic`, `window` and `environment`. Coverage counts evidence only
  under the same statistic, a window at least as long and the same environment. `ois measure`
  records statistic and window and takes `--window` and `--environment`; `ois record evidence`
  takes `--measure NAME[:STATISTIC][:WINDOW]=VALUE` and `--environment`.
- Profiles: `regulated/v0.2` replaces `regulated/v0.1`. The autonomy level is the profile
  `autonomy/v0.1` with rule `autonomy/A1`; `ois record actor --autonomy-level` writes its
  extension.
- SARIF output describes R18, R19 and `autonomy/A1` and links each profile rule to the page of
  its profile.

## 0.16.0 (2026-12-15)

- `ois coverage --min NAME=VALUE`: exit code 1 below a minimum, for a pipeline that blocks a
  release on its coverage.
- `ois coverage --per-intent`: the coverage of each intent, with the minimum applied to each of
  them.
- `ois passport build --approve-release-by` is refused when the records already carry an
  approved or passed release decision for the build; it added a second one before.
- `ois junit --help` names every report format it reads.
- The package and the container image name the editors as authors, with a contact address and
  the website. The image is titled `ois-tools`; the release had replaced the labels of the
  Dockerfile by those of the repository.
- The README no longer names Reqnroll among the runners of `ois cucumber`: no report of a real
  run is tested.

## 0.15.0 (2026-11-24)

- Draft 5 of the specification: the passport predicate type, the schema `$id` and the coverage
  method URI are under `https://openintentschema.io/`; passports with the old placeholder type
  are rejected.
- R16, R17 and the rule IDs `schema` and `signature` are rules of the specification.

## 0.14.0 (2026-10-29)

- `ois cucumber` reads Cucumber JSON (cucumber-jvm, Godog, pytest-bdd) and behave JSON, with the
  scenarios taken from the feature files, so their runs can count as derived from the intent.
- `ois cucumber` finds the feature files that cucumber-jvm names on the class path; Cucumber
  Messages of cucumber-jvm were refused before.

## 0.13.0 (2026-10-29)

- `ois junit` reads the namespace from `OIS_NAMESPACE`, as the other commands do.
- `ois cucumber --context-recorded-by`: the signing pipeline as recorder, so contexts count as
  attested.
- `ois measure` notes a value without unit measured against a target with one.
- The setup action leaves the uv cache off; it no longer warns in repositories without Python files.

## 0.12.0 (2026-10-29)

- `ois junit --intent`: evidence for the criteria that tests name by key.
- `ois junit` also reads Playwright, Jest and Vitest JSON, `go test -json` and TRX.
- `ois measure`: k6 and JMeter results as measures against the targets of criteria.
- `ois coverage --format markdown`: tables for CI job summaries and pull request comments.

## 0.11.0 (2026-10-29)

- `ois validate --format sarif`: SARIF 2.1.0 for GitHub code scanning and IDEs, with line numbers.

## 0.10.0 (2026-10-29)

- `ois intent from-gherkin`: a draft intent from feature files, one criterion per key-tagged
  scenario.
- `ois cucumber`: evidence from a Cucumber Messages run; `derivedFrom: intent` where a scenario is
  worded as its criterion.
- R10 compares intents without their criteria's digests too: a draft as authored and its approved
  record are one record. New dependency: `gherkin-official`.

## 0.9.0 (2026-10-29)

- GitHub Action `.github/actions/setup`: installs `ois` in the version of its tag.
- GitLab CI template `.gitlab/ci/ois.gitlab-ci.yml` with `.ois` and `.ois-junit`.
- Profile `regulated/v0.1`, rules P1–P4: applied when a record lists it or with
  `ois validate --profile`.

## 0.8.0 (2026-10-28)

- Sigstore keyless signatures: Sigstore bundles verified offline with `--trusted-root`; the
  signer is the certificate identity (`identity.issuer`, `identity.subject`).
- `ois trust update`: fetches a Sigstore trusted root through TUF; the only command with network
  access.
- `ois passport build --keyless-signer ISSUER=SUBJECT` for signing with `actions/attest`.
- Optional extra `ois-tools[sigstore]`, included in the container image.
- Passes the keyless conformance fixtures.

## 0.7.0 (2026-10-28)

- DSSE signatures with Ed25519 or ECDSA P-256 keys: `ois key`, `ois sign`,
  `ois passport build --sign`; verification with `--trusted-key`.
- Proposed rule ID `signature`; R12 counts contexts signed by their recorder as attested.
- `ois record actor --public-key`.
- Passes the signed conformance fixtures. New dependency: `cryptography`.

## 0.6.0 (2026-10-28)

- Renamed to `ois-tools` (module `ois_tools`, repository `openintentschema/tools`);
  `ois-validator` stays at 0.5.0.
- One command `ois` with subcommands replaces the six commands; options are unchanged.
- Container image `ghcr.io/openintentschema/ois-tools` (linux/amd64, linux/arm64) with build
  provenance and SBOM.
- `ois record artifact --commit` names the artifact after the origin repository.

## 0.5.0 (2026-10-28)

- Intent coverage by the reference method of Appendix D, with its variants.
- `ois-passport build` records it in `assessments`; `--no-coverage` leaves it out.
- `ois-coverage`: coverage per criterion; checks what a passport declares.

## 0.4.0 (2026-10-28)

- `ois-record`: artifact, actor, evidence, decision and finding records, finding chains and
  bundles, with computed digests and ids; refuses changed records and R14 breaches.

## 0.3.0 (2026-10-28)

- `ois-passport build`: assemble a validated Quality Passport.

## 0.2.0 (2026-10-28)

- `ois-intent`: seal, approve, version and compare intents in YAML or JSON.
- `--version` for every command.

## 0.1.0 (2026-10-28)

- `ois-validator`: Appendix B and rules R1–R5, R8–R17 for records, bundles and passports.
- `ois-junit`: JUnit XML to a Level 1 bundle.
- Python API `ois_validator.validate()`.
