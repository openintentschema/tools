# Changelog

`ois-tools`, called `ois-validator` up to 0.5.0. [Semantic Versioning](https://semver.org/);
during 0.x any release may change behaviour.

## Unreleased

## 0.19.3 (2026-12-30)

- Records of several runs can be read together, such as those of two jobs of a pipeline or the
  passports of two releases. `ois passport build`, `ois coverage` and `--records` refused them with
  "R10: two records … differ in content", for two reasons:
  - A record written twice, for example the actor of `ois junit`, differed in `createdAt`. It now
    counts once, with the earlier time. Two intents that differ in it are still refused, because
    their digest covers it.
  - A test file that did not change had one id at every commit. The id of a file in Git and of a
    test now follows its location and path as well. **Such artifacts get another id than before**;
    a test already among the records keeps its own.

## 0.19.2 (2026-12-30)

- The text of each GitHub release shows who did what: who wrote and approved the requirements, wrote
  code and tests, built and tested the package and approved the release. Below it stands each
  requirement with its result, with links to the code and the test. All of it is made from the
  signed passport.
- People who wrote code can be named in the passport, under a pseudonym: `[[contributors]]` in
  `release-passport.toml`.
- `ois junit` also reads the tests outside of `describe` in a report of the test runner of Node.js
  (`node --test --test-reporter=junit`). They stand outside of a `testsuite` and were left out
  without a message.

## 0.19.1 (2026-12-30)

No change to the commands or to what the validator reports.

- Each release is published on GitHub as well, with a signed Quality Passport for the wheel and
  the sdist: what the validator has to do, how the conformance tests of this wheel ended and who
  approved the release. The README shows how to verify it.

## 0.19.0 (2026-12-30)

Draft 7 of the specification, which is version 0.3: records carry `"ois": "0.3"`, and the
passport predicate type, the schema `$id` and the coverage method URI end in `v0.3`. Records and
passports of version 0.2 are rejected; check them with `ois-tools` 0.17 or 0.18.

- R21, declared coverage: `ois validate` compares the coverage a passport declares under the
  method of Appendix D with the one its records show, and reports a difference, an unknown name
  or a `subject` the passport does not list as a violation. Attested coverage is checked only when
  every signature of the passport is verified, and nothing is checked while the passport lists
  external `bundles`; both are reported as info. `ois sign` refuses a passport that breaks R21.
- `ois coverage` follows R21 and shows the coverage declared for one intent (`subject`). A declared
  value agrees within half a unit of its last decimal place, so 0.37 and 0.38 both agree with
  0.375. Attested coverage of a passport without verified signatures is shown as not checked;
  before, a difference there made the command fail. Coverage declared without a criterion in
  scope now fails.
- R20, restated criteria: evidence carries over to a criterion that restates an earlier one with
  `restates`, also through several versions; R4 and coverage follow it. `ois intent compare` shows
  such a criterion as restated, `ois intent approve` refuses a `restates` that breaks R20, and
  `ois intent next` leaves it out of the new draft. Between versions that do not follow each other,
  `compare` says that a version in between may restate a changed criterion.
- R18, withdrawing a delegation: `ois record decision --gate delegation-revocation` with
  `--rationale`; a decision made under the delegation from then on is refused.
- R10: the `subject` of a measurement and the `restates` of a criterion are references that must
  resolve.
- `ois passport build --per-intent` declares the coverage of each listed intent as well. The
  release subject is the build of the latest release decision that covers the statement's
  subjects; the command refuses to declare coverage for another build.
- Profiles: `regulated/v0.3` replaces `regulated/v0.2`, and `autonomy/v0.2` replaces
  `autonomy/v0.1`; their rules are unchanged.
- SARIF output describes R20 and R21.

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
