# Architecture

How `ois-tools` is built, and why. For setup, checks and releases see
[development.md](development.md).

## One command

`ois` is a thin dispatcher (`cli.py`): the first argument names the command, the rest goes to
that command's own `main(argv)` with its own argparse parser, whose `prog` is `ois <command>`.
Each command stays a module that can be called and tested on its own. Up to 0.5.0 they were
six separate console scripts in a package called `ois-validator`; one entry point is easier to
discover (`ois --help`) and leaves room for further commands.

## The validator implements the specification

What is valid is decided in the
[specification repository](https://github.com/openintentschema/openintentschema): the
specification text, the JSON Schema (Appendix B) and the conformance fixtures. Where the text
leaves a choice to the validator, `fixtures/README.md` there fixes it (scope of each rule,
reference resolution, levels). This repository copies schema, examples and fixtures at the
commit named in `spec.lock` and must pass every fixture exactly. If the validator and the
specification disagree, the specification wins; a gap in the specification is fixed there, by
RFC, not worked around here.

## Flow of one check

```
input JSON ──► schema.check ──► conforms? ──no──► reports (rule "schema")
                                    │
                                   yes
                                    ▼
                            Document.of(input)
                                    │
                    ┌───────────────┴───────────────┐
                    ▼                               ▼
             RECORD_RULES (R17)          CONTAINER_RULES (R1–R5, R8–R20)
             any input                   bundles and passports only
                    │                    declared.check (R21), passports only
                    └───────────────┬───────────────┘
                                    ▼
                         Result(reports: list[Report])
```

`validate()` in `validator.py` opens an envelope first (see Signatures), then runs the schema.
The integrity rules, the check of declared coverage and the profiles run only on input that passed
it, so they can rely on its structure.

## Modules

| Module | Responsibility |
| --- | --- |
| `report.py` | `Level` (violation, warning, info; spec section 11.1), `Report` (level, rule, message, JSONPath) and `Result`. `conforms` is false only for violations. Every command prints through `say`, `note` and `cell`, which keep the text of a document on its line. |
| `schema.py` | Appendix B check of a record, a bundle or a passport statement. |
| `document.py` | `Document`: the records of the input with their JSONPaths, reference resolution, every Ref-typed field. |
| `rules.py` | One function per integrity rule, in rule order, registered in `RECORD_RULES` or `CONTAINER_RULES`. |
| `digests.py` | Criterion and intent `sha256` over RFC 8785 (JCS), the normal form of a statement, digest-set equality. |
| `validator.py` | `validate()`: signatures, schema, then rules, declared coverage and profiles. |
| `cli.py` | `ois`: the entry point; passes the arguments after the command name to that command's `main`. |
| `validate_cli.py` | `ois validate`: exit 0 conforms, 1 violation (also a file that is not JSON, rule `json`) or unmet expectation, 2 unreadable file. |
| `expectations.py` | What the caller expects beside conformance: `--signer` and `--artifact`. |
| `sarif.py` | SARIF 2.1.0 output of `ois validate`. |
| `cucumber.py`, `cucumber_cli.py` | Gherkin scenarios as criteria (`ois intent from-gherkin`) and Cucumber runs as evidence (`ois cucumber`). |
| `profiles.py` | Known profiles (`regulated/v0.3`, `autonomy/v0.2`) and their rules, applied when listed or asked for. |
| `keyless.py` | Sigstore bundles: offline verification against trusted roots, certificate identity. |
| `trust_cli.py` | `ois trust update`: a Sigstore trusted root through TUF, the only command with network access. |
| `signing.py`, `sign_cli.py`, `key_cli.py` | DSSE envelopes: keys and key ids, signing, verification under trusted keys; `ois sign`, `ois key`. |
| `formats.py` | Test reports by content: JUnit XML, TRX, Playwright JSON, Jest and Vitest JSON, `go test -json`. |
| `measures.py`, `measure_cli.py` | `ois measure`: k6 summaries and JMeter results as measures against criterion targets. |
| `junit.py`, `junit_cli.py` | `ois junit`: test reports to a Level 1 bundle (spec section 11.4), or with `--intent` to evidence for approved intents. |
| `authoring.py` | Reads authored JSON, and YAML with the JSON schema of YAML 1.2 (section 7); walks input directories. |
| `intents.py`, `intent_cli.py` | `ois intent`: seal, approve, next version, compare. |
| `passports.py`, `passport_cli.py` | `ois passport build`: collect records, assemble and validate a passport. |
| `coverage.py`, `coverage_cli.py` | Intent coverage by the reference method of Appendix D and its variants; `ois coverage`. |
| `declared.py` | R21: the coverage a passport declares under the method, compared with the computed one; used by `validate()` and `ois coverage`. |
| `records.py`, `record_cli.py` | `ois record`: artifacts, actors, evidence, decisions, findings, finding chains and bundles. |
| `schemas/ois-0.3.schema.json` | Copy of Appendix B, shipped in the package. |

## Design decisions

**Each record against its own type.** The schema's root is `oneOf` record or bundle, so a
broken record inside a bundle surfaces as one bare `oneOf` error. `schema.py` therefore checks
each record against `#/$defs/<type>` and the bundle or passport predicate only for its own
members. The report points at the failing field, for example
`$.records[7].criteria[0].notation`.

**No false "unexpected" fields.** Under JSON Schema 2020-12, when an `allOf` branch fails, its
properties count as not evaluated, so `unevaluatedProperties` also flags valid common fields
such as `ois` and `id`. `schema.py` reports only names the definition does not declare.

**Passports.** A passport is an in-toto Statement v1, recognised by `_type`. Appendix B covers its
`predicate` only, so the statement's `subject` digests are read defensively for R16.

**Reference resolution.** `<id>@<version>` resolves to the intent or actor with that id and
version; `<id>` to a record with that id and no version; `<id>@<version>#<key>` to the intent
version, the key being R2's concern. A plain reference to an agent therefore does not resolve.

**No cascades.** A rule that needs the record behind an unresolved reference skips it; R10
reports the reference once. A reference may resolve to a record of another type than expected,
so rules check a resolved record's `type` before reading type-specific fields. A test points
every reference of every valid fixture at every other record to make sure no rule crashes.

**Rule scope.** R17 also applies to a single record. All other rules relate records to each
other and run on bundles and passports only; R13, R15 and R16 only on passports.

**R12 and signatures.** A recorded `context` is attested when the document's envelope carries a
verified signature by the recorder (see Signatures). Otherwise it is reported as self-declared
(warning), with the reason: no recorder, recorded by its own producer, or no verified signature
by the recorder.

**Rules of draft 5.** R16 (release decision), R17 (digests), the rule IDs `schema` and
`signature` and the narrower R10 comparison (only intents ignore `status` and digests) came with
draft 5 of the specification.

**One version.** The tools check the specification version they were built for (`OIS_VERSION`,
0.3 since draft 7) and reject records of another: section 7 counts each minor version of 0.x as
its own major version. Records of v0.2 are checked with `ois-tools` 0.17 and 0.18, those of v0.1
with `ois-tools` up to 0.16.

**Rules of draft 6.**

- **R16** asks for one release decision whose build covers every statement subject, by its own
  digest or that of an artifact in its `inputs`; `rules.released_build` finds it, and coverage
  and `passports.build` use the same function. Inputs of inputs do not count, and two decisions
  do not add up.
- **R17** hashes a criterion over the normal form of its statement (`digests.normal_form`: NFC,
  LF line ends, no trailing spaces or tabs, no empty lines at the start or end), so that a
  reformatted statement keeps its digest.
- **R18** reads a decision's `authority`: the delegation is an approved decision of the gate
  `delegation` for the deciding actor, grants the gate and, where it limits them, the subject
  and every model of the decision, and was decided before the decision and not ended by
  `validUntil`. `grants.subjects` and `grants.models` are compared as written; they are not
  references, so R10 does not ask for the records they name. A delegation by an agent is
  reported as info.
- **R19** asks an artifact produced by an agent and a decision made by one for `models`, and
  every `models` entry to resolve to an actor of kind `model`.

**Rules of draft 7.**

- **R18** also looks for a `delegation-revocation` of the delegation a decision names. Moments are
  compared, not texts, and a withdrawal at the moment of the decision counts.
- **R20 and carry-over.** `rules.carries_over` walks the versions of an intent that the document
  holds, from the earlier one forward, and collects those the criterion has reached: by a digest
  equal to one already reached, or by a `restates` that meets R20 and names a version already
  reached. R4 and coverage both use it. A draft states no criterion digests, so they are computed
  where they are missing. A `restates` that skips the version evidence is for does not vouch for
  that version.
- **R16 and the release subject.** `released_build` returns the build of the latest release
  decision that satisfies R16, since a passport may carry several. `passports.build` refuses to
  declare coverage for a build that is not that one.
- **R21** lives in `declared.py`, since `coverage.py` builds on `rules.py`. A fault of an entry (an
  unknown name or subject) is reported before the question whether its value can be checked.
  `Opened.verified` says whether every signature of the envelope holds, which attested coverage
  needs. The validator reads one document, so external `bundles` are never at hand.

## No network access

No command opens a network connection, with one explicit exception: `ois trust update` fetches a
Sigstore trusted root through TUF when it is run, so that verifiers need not use another tool;
verification itself reads that file. The schema is bundled (`schemas/`) and loaded through a local
`referencing` registry, so no `$ref` is fetched; `ois junit`, `ois cucumber`, `ois measure` and `ois record` run
local `git` commands only (`rev-parse`, `ls-files`, `show`, `diff`, `remote get-url`). This was
verified by running every command and the whole test suite in a sandbox that blocks all network
access, and the container image with `docker run --network none` in CI. A new dependency or feature
must keep it that way, and a command that needs the network must say so in its name or help, as `ois
trust update` does; the specification's [privacy page](https://openintentschema.io/privacy/) states
it to users.

## Authoring intents

`ois intent` exists because digests by hand are error-prone. Design choices:

- **YAML without surprises.** PyYAML reads YAML 1.1, where `yes` is a boolean, `0123` an octal
  number and `2026-10-14T09:12:00Z` a datetime. `authoring.py` replaces its implicit resolvers
  with the JSON schema of YAML 1.2 and refuses tags, merge keys, non-string and duplicate keys,
  because section 7 requires a lossless conversion to JSON and the digest covers the result.
- **Immutability is enforced.** `approve` recomputes the digest of an already approved intent and
  refuses it if the content changed; the way forward is `next`.
- **Every output is validated** (schema and R17) before it is written. The decision's
  `subjectDigest` is copied from the sealed intent, so R1 holds by construction.
- **Repository layout.** Files go to `.ois/intents/` and `.ois/decisions/` as section 7
  recommends; drafts stay YAML, approved records are JSON.

## Assembling passports

- **One record per id.** `collect` merges identical copies from several inputs (the same actor in
  every bundle is normal), keeps the approved state of an intent and refuses different records
  with the same id, using the same comparison as R10 (`rules.content`).
- **Defaults follow the rules.** Without `--intent`, each intent is listed in its latest approved
  version (R15); the subject is the build artifact's digest, so R16 can bind the release decision
  to it.
- **Several subjects** (`--subject`) are taken only from the build and its direct inputs, which
  is what the one release decision covers under R16; anything else is refused with that reason
  before the passport is validated. A subject is named by its artifact's `location` unless the
  caller names it.
- **One release decision.** `--approve-release-by` adds the decision R16 asks for. When the
  records already carry an approved or passed release decision for the build, it is refused: a
  second one would name a second decider for a release that was already decided. A rejected one
  does not stand in the way of a later approval.
- **Nothing non-conforming leaves.** The statement is validated before it is returned; a violation
  raises, warnings are left to the caller to show.
- **Coverage by default.** `assessments` carries the four measurements of Appendix D, computed
  from the passport's own records, intents and scope; `--no-coverage` leaves them out for producers
  who report their own method.
- **Signed as built.** `--sign` wraps the finished statement in DSSE. The attested coverage is
  part of the signed content, so it is computed with the key ids of exactly these keys as
  signers; a signature added later cannot change it.

## Container image

The `Dockerfile` installs the wheel from `dist/`, in a release the one that goes to PyPI, in a slim
Python image with the runtime dependencies exported from `uv.lock` and checked by hash, so the image
holds exactly what the lock file names. git is installed because `ois junit`, `ois cucumber`, `ois measure`
and `ois record` read the checkout; `safe.directory '*'` lets git read a checkout mounted from the host,
which belongs to another user. The image runs as an unprivileged user with `HOME=/tmp`, so `docker
run --user` with the host's ids works and written files belong to the host user. Its entrypoint is
`ois`, so the arguments after the image name are those of the command line; CI systems that run a
script in the image override it (GitLab: `entrypoint: [""]`).

`.github/workflows/container.yml` builds and tests it, for pull requests as for releases:

- **Each platform on a machine of its own type,** because installing the dependencies under
  emulation took most of the time.
- **The conformance tests run in the image,** without network and against the package installed there:
  only `tests/` and pytest are mounted.
- **What was tested is what is published.** The build writes the image with its SBOM to a folder. The
  test pushes that folder to a registry inside the job and runs it from there; the release pushes the
  same folders to the public registry under one name. The digests stay the same.

The image's labels are those of the `Dockerfile`, which a test compares with the package metadata
in `pyproject.toml`: title, description, licence, website and the editors' contact address. The
release adds only version, revision and build time. Passing all labels of
`docker/metadata-action` would replace the title and description by those of the repository.

## Signatures

`validate()` reports what the specification asks for and passes on who signed. Whether that is the
expected signer is a question of the caller (section 8.3 leaves trust to the verifier), so
`expectations.py` answers it apart: an unmet expectation is no violation in the sense of section
11.1 and leaves `conforms` alone, as `ois coverage --min` does. Comparing the signer with `issuedBy`
would show nothing, because a forger names their own identity there. For the same reason
`--artifact` needs `--signer`.

`signing.py` implements DSSE (section 8.3) with `cryptography`; the specification repository's
`fixtures/README.md` fixes the reading, and its signed fixtures were generated independently.

- **Envelope first.** `validate()` opens an envelope before anything else: the signature reports,
  then the usual checks on the payload with the set of key ids whose signatures verified
  (`Document.signers`). An envelope with a `signature` violation passes an empty set, so it
  counts as unsigned and R12 reports its contexts.
- **Key ids** are the hex SHA-256 of the DER SubjectPublicKeyInfo, so `--trusted-key file.pub`
  needs no separate key id; `KEYID=FILE` covers keys with other ids, such as KMS aliases.
- **Trust comes from the command line only.** Keys in a document are never trusted; otherwise a
  producer could attest its own contexts.
- **Attribution** follows section 8.3: a signer key id counts for the actor whose
  `identity.keyId` equals it; certificate identities (`issuer`, `subject`) come from Sigstore
  bundles (see Keyless signatures).
- **Algorithms:** Ed25519 (`ois key generate`) and ECDSA P-256 with SHA-256, the usual choices
  for DSSE and Sigstore. Ed25519 signs deterministically, which the fixtures rely on.
- **Signing validates first.** `ois sign` refuses a document with a violation, so nothing broken
  gets a signature; adding a signature keeps the payload bytes unchanged.

## SARIF

`sarif.py` maps reports to SARIF 2.1.0: violation to `error`, warning to `warning`, info to
`note`, each rule with a link to its explanation. A small JSON scanner turns a report's JSONPath
into the line of that value, or of its nearest existing parent; reports on an envelope's payload
point at the `payload` line. The JSONPath is kept as the logical location.

## Gherkin and Cucumber

`cucumber.py` reads feature files with `gherkin-official` and runs as Cucumber Messages (NDJSON),
whose `gherkinDocument` has the same structure, so one renderer gives the criterion statement
for both: background steps, scenario steps, data tables, doc strings and outline examples.

- **The key is a tag**, matched by `--key-pattern` (default `KEY-1` style), so it stays stable
  across versions while scenario names change.
- **The intent is a tag too** when a run is for several intents: the last part of the intent's
  id, on the feature, a rule or the scenario, since Gherkin tags are inherited. The rules are
  those of `ois junit`. Such a tag fits the default key pattern, so it is left out when the key
  is read; without that, `@INT-7 @AC-1` on one scenario was refused as two keys.
- **Derived from the intent** only when the rendered scenario equals the approved criterion's
  statement. That comparison is what `ois cucumber` observes, so it is `contextRecordedBy` of the
  test artifact and its context lists only those criteria (R4, R12). The adapter actor has no
  identity; `--context-recorded-by` names the pipeline actor that ran it and signs instead.
- **Final attempts only:** a test case finished with `willBeRetried` is ignored. A scenario's
  result is its worst step: failed, then undefined, ambiguous or unknown (`error`), then skipped
  or pending.
- **Records go to `.ois/`** through `records.store`, as with `ois record`; evidence ids hash the
  test, key, row and time, so the rows of an outline stay apart.
- **Cucumber JSON and behave JSON** hold outlines with their values filled in and backgrounds
  merged or repeated, so the statement cannot be rendered from them. The scenario is taken from
  the feature file in the checkout by its line (keyword or example row), the result from the
  report. Neither format records times; the evidence is observed at the report's modification
  time. pytest-bdd leaves out undefined steps, so fewer reported steps than the scenario has is
  an `error`; behave's own scenario status counts with its steps. A scenario without any step
  result, as behave reports deselected ones, was not run and gives no evidence.
- **`classpath:` URIs** of cucumber-jvm resolve to the one file in Git whose path ends with
  them; none or several is refused, since the test artifact must name one file.
- Reports are read for structure and status only; error messages and stack traces are not
  copied.

## Measures

`ois measure` gives non-functional criteria the measure that Appendix D needs to count them.

- **One metric syntax**, `METRIC{TAG:VALUE}:STAT`, taken from k6's submetric names, so JMeter
  results are filtered the same way (`elapsed{label:Checkout}:p(95)`).
- **The measure is named after the target's `metric`**: the intent decides the name, the
  command line only maps a value of the run to it. `result` is the comparison with the target.
- **Units** are known for k6 time metrics (`contains: time`, or the built-in `http_req_*`) and
  JMeter time columns (`ms`). A unit that differs from the target's is refused rather than
  converted; a value of unknown unit against a target with one is compared and noted.
- **Percentiles** of JMeter samples are interpolated between closest ranks, as k6 does, so both
  tools give the same value for the same samples.
- **Conditions of a target.** The measure carries the statistic that `STAT` names in the terms
  of section 4.2 and the period the results cover, rounded down to whole seconds so that a run
  never claims a longer window than it had. `result` stays the comparison of the value: whether
  the evidence covers the criterion under the target's window and environment is Appendix D's
  question, so a run that misses them is recorded and noted, not refused. Another statistic than
  the target's is refused like another unit: it is a different quantity.

## CI building blocks

- **GitHub:** `.github/actions/setup` is a composite action: `setup-uv`, then
  `uv tool install ois-tools[sigstore]==<version>`, with `ois` on the `PATH`. Its `version`
  default is the release it belongs to, so `uses: …/setup@v<version>` installs that version; `source`
  installs a checkout instead, which the CI job `Setup action` uses.
- **GitLab:** `.gitlab/ci/ois.gitlab-ci.yml` defines hidden jobs on the image of the same
  release, with the entrypoint cleared so GitLab can run the script.
- **One version.** `tests/test_ci_templates.py` fails unless `pyproject.toml`, the action's
  default and the template's image tag agree.
- **Placement.** Both live in the hosts' own folders, `.github/` and `.gitlab/`, which keeps the
  root lean; an action outside the root cannot be listed in the GitHub Marketplace.

## Profiles

`profiles.py` checks the profiles it knows after the core rules, on the same `Document`. A
profile applies when a record of the document lists its URI or the verifier names it, and then to
the whole document, as `fixtures/README.md` reads section 10.2. Rules a document can meet only
once signed (`BEFORE_SIGNING`, P3) are left out where a document is checked before signing:
`passports.build` and `ois sign`. `Document.enveloped` tells whether the input came in a signed
envelope; whether the signature verifies is the `signature` rule's concern.

`autonomy/v0.2` holds the autonomy level that the core schema carried up to draft 5: rule A1
asks an agent for a level in the extension `io.openintentschema.autonomy`. It applies to the
agents that list the profile, and to every agent when the verifier names it. P2 of
`regulated/v0.3` is not met by a decision an agent made under a delegation.

## Keyless signatures

`keyless.py` reads Sigstore bundles with the optional `sigstore` package, verifying offline:

- **No provider code.** A provider is a trusted root and an OIDC issuer; `--trusted-root` takes
  any, including the JSON lines of `gh attestation trusted-root`. Organizations with their own
  Sigstore instance pass its trusted root.
- **Identity after verification.** Certificate chain, transparency log entry and signature are
  checked with `Verifier.verify_dsse` and a policy that accepts any identity but records it; the
  identity (OIDC issuer extension, subject alternative name) is then matched to actors by R12, as
  the attribution of section 8.3 requires. Matching is exact; a GitHub workflow's subject includes
  its ref.
- **Same payload rules as DSSE.** The bundle's DSSE envelope goes through `signing.read_payload`,
  so payload type and content are checked alike; `Signers` carries key ids and certificate
  identities together.
- **Optional.** Without the package, `--trusted-root` fails with an install hint; a bundle without
  trusted roots validates as unsigned with a `signature` warning.
- **Tests** use the real provenance bundle of the ois-tools 0.6.0 image and a frozen public-good
  trusted root, so they run offline.

## Intent coverage

`coverage.py` implements the reference method of Appendix D, which is normative for whoever names
its URI. `ois validate` compares the values a passport declares with it (R21); `ois coverage`
shows how they come about. The manifest of the fixtures gives the values of every passport, and
`tests/test_fixtures.py` compares them.

- **One function per condition.** For each criterion in scope, every evidence record for the same
  intent and key is either counted or given the first condition it fails, in the order of
  Appendix D. That reason is what `ois coverage` prints, so a missing figure can be traced.
- **Stale evidence** is read as R4 reads context: evidence for an earlier version counts if that
  version is among the records and its criterion carries over (`rules.carries_over`, section 6.3).
  Evidence for a later version never counts.
- **Several intents.** Appendix D defines coverage for one intent version; a passport lists
  several. The criteria in scope of all listed intents are counted together, as Appendix D says
  since draft 5.
- **The release subject** of a passport is the build of its approved or passed release decision
  that covers the statement's subjects, as R16 finds it; of several, the one decided last.
- **Attested** uses `rules.self_declared`, the reason R12 reports, with the key ids that signed
  the passport under trusted keys.
- **A minimum is the pipeline's policy.** `--min` compares the rounded values with a share the
  caller passes and sets the exit code. It writes no decision record and changes nothing in a
  passport; the release decision stays with `ois record decision`. Without criteria in scope no
  value exists, which does not meet a minimum.
- **Per intent.** `Coverage.per_intent` applies Appendix D to each listed intent version on its
  own. With `--per-intent` the minimum is checked for each intent and not again for all criteria
  together: each of the four values is a ratio of sums over the intents, so it lies between
  their lowest and highest value. `ois passport build --per-intent` declares these values with the
  intent as `subject`.
- **Diverse** follows the text literally: when the test and the subject both list `models`, they
  count if no model of one shares `operator` and `name` with a model of the other, also where a
  human produced one with a model; otherwise one of the two must list none and come from a
  human. Two artifacts of tools therefore do not count.
- **Conditions of a target.** Evidence meets a target only with a measure of the same statistic,
  a window at least as long (`window_seconds`) and, on the evidence, the same environment; a
  condition the target does not state is not asked for. The reason printed names all of them.
- **Values** are exact fractions and are rounded to four decimals only when written. Agreement is
  a distance, not a comparison of rounded values: half a unit of the last declared place, so that
  0.37 and 0.38 both agree with 0.375 whatever way a producer rounds. JSON does not tell `1.0`
  from `1`, so at least two places count; otherwise a declared 1.0 would agree with 0.6.

## Recording the other records

`ois record` closes the gap between `ois intent` and `ois passport`: without it, artifacts,
actors, decisions and findings were written by hand. Design choices:

- **One record per command, its reference on stdout.** A pipeline captures it
  (`BUILD=$(ois record artifact …)`) and passes it to the next command; what was written goes to
  stderr. Records go to `.ois/<type>s/` (`.ois/evidence/` for evidence), next to what `ois intent` writes, so `ois passport build
  .ois/` finds them.
- **Ids that do not depend on the moment.** Actors are named (`actors/ci-build`, versioned by
  `--version`); artifacts take a readable name and the start of their digest; a file in Git and a
  test the start of a hash of location, path and digest, because the same content stands at many
  commits; evidence, decisions and findings a hash of their content without `id` and `createdAt`.
  Recording the same thing twice therefore lands on the same file, which is kept: records never
  change, and a different record under an existing id is refused, as R10 would.
- **Git is the default location.** A file without `--location` must be committed and unchanged
  (`ls-files --error-unmatch`, `diff --quiet HEAD`), so that `sha256`, `gitCommit` and
  `git+<origin>@<HEAD>` describe the same content. The location comes from `records.location_of`,
  which `ois junit` uses too and which strips credentials.
- **Rules where the records at hand allow them.** Each record passes the schema and R17 before it
  is written. R18 and R19 are applied to the new record among the known ones (`_among`), so an
  agent's artifact without `--model` or a decision outside its delegation is refused where it is
  made. `decision` resolves its subject among the output directory and `--records` as
  validators do, copies the subject's digest (R1, R16) and checks the well-known gates of section
  4.6. For `finding-resolution` and `supersede` it applies R14: one successor per finding and a
  confirming actor who did not produce, record or decide any part of the resolution. Everything
  across records that this cannot see is left to `ois validate` and `ois passport`.
- **Written twice, kept once.** Two runs record the same actor or commit at different moments.
  `passports.collect` takes records that differ only in `createdAt` as one and keeps the earlier,
  as `store` keeps the file that is there. Not so for an intent, whose digest covers `createdAt`.
- **Bundles are self-contained.** `bundle` reuses `passports.collect` and refuses a bundle with a
  violation, typically an unresolved reference (R10).

## JUnit adapter

`ois junit` builds what the quick start of spec section 11.4 asks for and validates it before
writing.

- **Stable ids.** Criterion keys are `TC-` plus a hash of class and test name, valid for any
  test name and stable across runs. Artifact ids follow path and content, so a changed test
  file is a new artifact, as R10 requires.
- **Content at the commit.** Test files are found through `git ls-files`: the report's file
  path, also absolute or from another checkout (matched by its tracked suffix); a class name
  that is a path; for Go, the `_test.go` file in the package directory (from `go.mod`) that
  declares the test function; or the longest prefix, or the last part, of the class name that
  names one file. They are read with `git show` at `HEAD`, so `sha256` and `gitCommit` in one
  digest always agree. A test without a file is pinned by `gitCommit` alone, as section 6.4
  allows.
- **Formats** are recognized by content, so one command serves every runner. The native
  reports are read where JUnit XML loses data: tags, categories, per-test times and the final
  attempt of a retried test (Playwright). Only names, results, times, tags and paths are read.
- **Location** is `git+<origin>@<HEAD>`, credentials removed; scp-like remotes become `ssh` URIs.
- **XML** (JUnit, TRX) comes from the producer's own pipeline and is parsed with the standard library, whose
  Expat (2.4.1 and later) refuses entity expansion attacks and loads no external entities.

With `--intent`, `record_run` writes evidence for approved intents instead (Level 2).

- **Keys** come from `criterion` properties, tags and test name. These are the places that reach
  reports in common runners; JUnit `@Tag`, xUnit `[Trait]` and Playwright tags in JUnit XML do
  not. Name matches allow `_` around the key for Go subtests.
- **Several intents.** A key is unique only within its intent, so with several `--intent` a key
  counts for the one intent that has it, and a test names its intent where several do. The name
  is the last part of the intent's id, found where keys are found; no new syntax, because
  `INT-7 AC-1` is how teams already title such tests. The adapter never guesses: a key that fits
  several intents gives no evidence, also when the test names all of them, and a test that
  names an intent among the records that the run is not for counts for no other intent. Without
  that, a run for `INT-7` took a test titled `INT-8 AC-1` as evidence for `AC-1` of `INT-7`.
  Two versions of one intent cannot be told apart by name and are refused in one run.
- **Without `--intent`** the run is for each intent among the records in its latest approved
  version, as `ois passport build` lists them, so a pipeline does not change when an intent is
  added or gets a new version. `--test-producer` then selects this mode; `--suite` alone still
  gives the Level 1 bundle. `records.intents_among`, `by_name` and `criterion_of` hold these
  rules for `ois junit` and `ois cucumber`.
- **One artifact per file.** The context of a new test artifact holds every criterion its tests
  name, of all intents of the run. Recording the intents in separate runs gives the file the
  context of the first run only (a known artifact is reused), so evidence for the others says
  `unknown`.
- **derivedFrom** is claimed as `intent` and kept only if `rules.derivation_problems` (R4, R5)
  finds nothing, so the adapter and the validator cannot disagree.
- **Known test artifacts are reused**, matched by path and `sha256`: a context recorded by an
  agent runtime stays the one that counts, and a second artifact under the same id is avoided.
  `--written-from-intent` only adds a self-declared context to artifacts the adapter creates; the
  adapter cannot observe how a test was written, so it is not `contextRecordedBy`.

## The project's own passport

Each release publishes a Quality Passport for itself, built by `scripts/release_passport.py` in
`release.yml` from the records in `.ois/` and those of the run. The rule for all of it: everything
the passport states is true, also what looks modest.

- **Intent.** `validator@1` has one criterion per rule the validator implements, and `valid` for a
  document that conforms. The conformance tests need no annotation: a fixture's path names its
  rule, and a key pattern takes it from the name of the test. `test_release_records.py` fails when
  a rule has no criterion.
- **Coverage 0.** The same agent wrote code and tests, so evidence says `derivedFrom: unknown`.
  Claiming `intent` would pass: R5 compares the producer of a test with that of its subject, here
  the pipeline that built the wheel, and does not look at the code the build was made from. That
  is a gap in the rule and not used.
- **Producer.** `producedBy` names one version of the agent, but several took part. The `code` and
  `test` artifacts say so in the extension `io.openintentschema.tools`. People who commit get no
  record by themselves; the release text links the history, which names them. Who wants to be named
  is listed as `contributors` in the same extension of the `code` artifact, because `producedBy`
  has room for one actor. The script accepts only pseudonyms: a signed passport cannot be changed,
  so a name in it could never be withdrawn.
- **A merge is the approval.** A new version of the intent comes as a draft in a pull request of its
  own, and the maintainer approves it by merging. `requirements` asks GitHub at the release and
  makes the approved intent and the decision from the answers; the draft in `.ois/` stays as it is,
  because R10 reads both as one record in two states. Nothing is written back, so no job needs
  write access.
- **What counts as a click** (`scripts/intent_approval.py`). GitHub calls a pull request merged, too,
  when its commits reach `main` by a push or through another pull request. Only a merge commit that
  GitHub signed and whose second parent is the head of the pull request shows a click on this one;
  a squash or rebase does not, and an automatic merge could take commits nobody looked at. Who
  merged has to be in `RELEASE_APPROVER`, and the pull request may change only `.ois/` and has to
  add the file as it is now.
- **Only the merge.** An intent or decision in `.ois/` that already claims an approval is refused,
  because whoever can write to the repository could claim it. So is a file that is not one single
  record, an intent outside `.ois/intents/`, and a second file of the same version: they could bring
  in an intent that its pull request never showed. `objection` holds these rules for the pull
  request and for the release. `validator@1` was approved in a terminal before; the script knows
  both files by their content. GitHub knows accounts and not people: whoever merges with the login
  of the maintainer counts as the maintainer.
- **The newest version** has to be approved. An older one nobody approved stays a draft, so a
  mistake is repaired with the next version.
- **Trial.** `checks.yml` tries the passport out before anyone approved. Its decisions say so, and
  `passport` accepts them only with a throwaway key, so never in a release or rehearsal.
- **Actors need no file.** The script makes the records of the agent, of its models and of a
  maintainer who approves from `release-passport.toml` and the secret `RELEASE_APPROVER`. Their
  `createdAt` comes from there too, so that the record of an actor is the same in every passport,
  as R10 asks of records read together. `.ois/actors/` holds those the intent
  and its approval name.
- **One script for both packages.** `release-passport.toml` holds what differs: name, namespace,
  environment, the files with their place of publication, the command that tests them and the
  pattern for the keys. [tools-js](https://github.com/openintentschema/tools-js) has its own and
  runs this script from a release tag, with the intent and its approval from `.ois/` here. The
  intent therefore states only what both validators do. Records of a run have the namespace of
  the package, because `release-workflow@<version>` would otherwise name two actors.
- **A result for every criterion.** Without one there is no passport: the names of the tests or the
  pattern changed.
- **What is released** is `SHA256SUMS`, a build with wheel and sdist as inputs, so that one
  release decision covers both files (R16). They are the subjects of the statement.
- **Who decides.** The maintainer, by approving the environment `pypi`; the pipeline records it.
  Without an approval by the expected person there is no passport. What GitHub reports when an
  administrator bypasses the review is not known, so the environments do not allow it. The records
  name a pseudonym, and `approval` passes on the outcome and the time but no login.
- **When.** GitHub does not say when an approval was given. `decidedAt` is the start of the
  approved job, and the rationale of the decision says so.
- **Read once.** GitHub returns no approvals once a run has a second attempt. `approval` is
  therefore a job of its own, whose result stays when only later jobs run again. If it fails
  itself, or a job before it, only a new run helps (development.md, "Releases").
- **Jobs apart.** A job that can sign or write runs no code of this repository; one that runs such
  code can only read. `image` only pushes what `container` built and tested with read access.
- **PyPI does not depend on the passport,** apart from the approval of the requirements, without
  which nothing is published. It needs the conformance tests to have passed against
  the wheel, because a failure shows a defect of the validator. An error while recording does not
  stop it; the tests then run all the same. Later jobs state their conditions with `!cancelled()`,
  because GitHub otherwise skips a job when any before it failed.
- **Checked before it is published.** `check` verifies the signed file as the README describes, with
  `ois` and independently with cosign, and compares it with what `passport` built. A GitHub release
  is immutable once published, so it is drafted first.
- **Readable without tools.** The signed file is encoded, so `check` writes the release text from the
  passport it has just verified: a table of who did what, and each requirement with its result and
  links to the code and the test. It is an artifact of its own and not an
  asset of the release. When code and tests were written is left out, because their records only say
  when they were recorded. The job summary shows the same, also in a rehearsal.
- **Rehearsal.** Started by hand, the workflow runs up to `check` with the environment `rehearsal`
  in place of `pypi`. A re-run uses the workflow of its tag, so a mistake found only at the
  release would leave that version without a passport. A rehearsal cannot pass for a release:
  version, location and signer differ, and a run started by hand at a tag gets no passport.
