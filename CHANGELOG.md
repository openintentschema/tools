# Changelog

`ois-tools`, called `ois-validator` up to 0.5.0. [Semantic Versioning](https://semver.org/);
during 0.x any release may change behaviour.

## Unreleased

## 0.20.1 (2026-12-31)

- A document can no longer write lines of its own into the text output.
- Broken Unicode in a document is reported instead of ending in a crash.
- The container image holds the package from PyPI and passes the conformance tests before it is published.

## 0.20.0 (2026-12-31)

- `ois validate` shows who signed a document.
- `ois validate --signer` and `--artifact`: check the expected signer and the file a passport is about.
- An intent of this project is approved by merging its pull request.

## 0.19.3 (2026-12-30)

- Records of several runs or releases can be read together.
- **Changed:** artifacts of files in Git and of tests get new ids.

## 0.19.2 (2026-12-30)

- The text of a release shows who did what, and each requirement with its result.
- `ois junit` reads tests outside of `describe` in reports of Node.js.

## 0.19.1 (2026-12-30)

- Each release carries a signed Quality Passport.

## 0.19.0 (2026-12-30)

- **Breaking:** version 0.3 of the specification. Check records of version 0.2 with 0.18.
- New rules: restated criteria (R20), declared coverage (R21), withdrawn delegations (R18).
- `ois passport build --per-intent`: coverage of each intent.

## 0.18.1 (2026-12-15)

- `ois coverage` compares declared values at two decimals or more.

## 0.18.0 (2026-12-15)

- `ois junit` and `ois cucumber` record evidence for several intents in one run.

## 0.17.0 (2026-12-15)

- **Breaking:** version 0.2 of the specification. Check records of version 0.1 with 0.16.
- Delegation (R18), models as actors (R19), conditions on targets, profile `autonomy/v0.1`.
- **Breaking:** `ois record actor --kind model` replaces `ois record actor --model`.

## 0.16.0 (2026-12-15)

- `ois coverage --min` and `--per-intent`.
- `ois passport build` refuses a second release decision for a build.

## 0.15.0 (2026-11-24)

- **Breaking:** draft 5 of the specification, with identifiers under `https://openintentschema.io/`.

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
