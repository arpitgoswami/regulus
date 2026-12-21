# Changelog

All notable changes to Regulus land here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning follows [SemVer](https://semver.org/spec/v2.0.0.html). Until `1.0.0`, the
API may change between minor versions.

## [Unreleased]

### Added
- Python adapter: `RegulusPlugin` now supports async context manager protocol (`async with`), allowing proper resource cleanup and following Python async best practices (#128).

- Kill-switch scopes are validated client-side before any request is sent: `global` or `app:`/`tenant:`/`agent:` with a non-blank name, with a `ValueError` naming the accepted forms instead of a confusing 404/400 from the server (#187).
- Model inventory: `AutoxgbInventoryReader` reads an autoxgb inventory record into a `ModelRegistryEntry` (#218).
- `regulus-server serve --model-inventory <file>` registers models from autoxgb inventory records; the tier still comes from `--model-tier` (#219).
- **Durable audit hash chain in Postgres.** Audit integrity is now persisted and verifiable
  from storage. `SealedAuditEvent` carries `chainId` and each writer (process or replica)
  appends its own chain; `HashChainAuditChain` resumes from the last committed `ChainHead`
  after a restart (`ChainHeadStore`, implemented by `DatabaseAuditSink` from `audit_events`)
  instead of restarting at genesis and colliding across replicas, and
  `regulus.ai.observability.audit.integrity.chain-id` makes the chain id stable across
  restarts. `DatabaseAuditSink.writeSealed` stores the chain identity, position, previous
  and event hashes, signature columns and the canonical event JSON that was hashed (`id` is
  now the event's `eventId`), and is scoped by `tenant_id` and `jurisdiction`; migration
  `V003__audit_events_chain.sql` adds the columns, a unique `(chain_id, chain_index)`
  constraint, a completeness check and an append-only trigger rejecting `UPDATE` and
  `DELETE` on `audit_events`. `KafkaAuditSink.writeSealed` publishes the sealed wrapper
  as the record value, repeats chain fields as headers and keys by `chainId` so a chain
  stays in one partition. `regulus audit verify` now also accepts `--jdbc-url` /
  `--db-user` / `--db-password` (`REGULUS_DB_PASSWORD`) / `--chain-id` to verify the
  chain straight from `audit_events`, and groups JSONL lines by chain id so a file may
  hold several chains. See `docs/decisions/ADR-015-durable-audit-chain.md` (#31).
- **A policy language for Regulus guards.** New module `regulus-ai-policy-language` (pure
  Java, SnakeYAML only) defines a small strict YAML policy format (`apiVersion:
  regulus.esploro.io/v1`, `kind: PolicySet`, ordered `spec.rules`) whose rules match a call's
  tenant, jurisdiction, purpose, target (`model`/`tool` by kind and id), identity claims and
  attributes, and decide `allow`, `block` or `require_confirmation` with a code, reason and
  cited regulation clause. Conditions accept a value, a list (any-of) or `{absent: true}`;
  the first matching rule decides and no match allows; unknown keys, duplicate YAML keys,
  duplicate rule ids and missing required fields fail with the document location. The three
  built-in guards (`purpose-binding`, `automated-decisions-safeguards`,
  `vulnerable-customer-handling`) are now shipped rules (`policies/builtin-policy.yaml`) bound
  to the active profile's clause per mechanism, and `PolicyDecider.fromPolicySet(PolicySet)`
  evaluates any set against a `PolicyContext` (`PolicyDecision.RequireConfirmation` now
  carries the clause citation; `PolicyContextBridge` exposes `regulus.principal_type` and
  `regulus.claims.<name>`). The CLI gains `regulus policy test <rules> <fixtures>` (per-fixture
  PASS/FAIL, exit 0 pass / 1 fail / 2 invalid input) and the Gradle task
  `regulusPolicyCompile` validates every declared `policySources` path, failing the build with
  the file and problem. See `docs/decisions/ADR-014-policy-language.md` (#37).
- **Reliable GRC evidence delivery.** `regulus-ai-grc-adapters` gains a delivery layer between the
  governance plugin and the adapters: `ReliableEvidenceDelivery` writes each envelope to a durable
  file outbox (`FileEvidenceOutbox`, fsynced temp file + atomic move) before the first attempt and
  removes it only after the receiver answers 2xx; an entry with an attempt in progress is skipped
  by other threads and an attempt re-checks `EvidenceOutbox.isPending` before sending, so neither
  an overlapping drain tick nor a drain working from a stale listing can send the same evidence
  twice; transient failures (transport error, 429, 5xx) are retried with
  exponential backoff capped per `RetryPolicy`, honouring `Retry-After`; permanent failures (other
  4xx) or entries that reach the cap move to a dead-letter state. The four HTTP adapters now throw
  a typed `GrcDeliveryException` (status, `Retry-After`, retry verdict) instead of one opaque
  exception, through a shared `VendorHttp` exchange. In the Spring Boot ADK starter,
  `regulus.grc.outbox-dir` wraps every configured adapter in reliable delivery and a drain thread,
  and the dead-letter handler raises a `grc-evidence-dead-lettered` audit event on the `AuditSink`
  (`GrcDeadLetterAudit`). The vendor adapters are marked experimental in the GRC docs until their
  endpoints are verified against live tenants; WireMock contract tests cover success, 400/401, 429
  and 5xx for each (#33).
- **GRC adapters send an `Idempotency-Key`.** Each HTTP adapter sends the envelope's `eventId` as
  an `Idempotency-Key` header on the shared `VendorHttp` exchange. A GRC receiver that supports
  idempotency keys collapses an at-least-once re-delivery on its own; a vendor that ignores
  unknown headers is unaffected, and the docs keep the de-duplicate-on-`eventId` guidance for
  those receivers (#116).
- **The Regulus controls run inside ADK.** Policy, privacy, audit, kill switch, model risk, data
  residency and the identity-expiry guard implement ADK callbacks (#4). `RegulusPlugins` builds
  them in a fixed order (audit, kill switch, identity expiry, residency, policy, model risk,
  privacy); each control records its decision on the audit plugin, so blocked calls are audited.
  A block is a refusal the model or user sees, citing the clause; a required confirmation on a
  tool uses ADK `ToolConfirmation`; the kill switch also ends the invocation. Callers pass their
  purpose code, tenant, region, token expiry and policy attributes in ADK session state
  (`RegulusState`). `RegulusControlsInRunnerTest` runs every control in a real `Runner`.
- Audit events are sealed on the SHA-256 hash chain as they are written; the new `jsonl` sink
  (`AuditSink.jsonl`, `regulus.adk.audit.sink: jsonl`) writes a file `regulus audit verify` checks.
  Calls to models missing from the registry are recorded (`model_unregistered`).
- The Spring Boot starter creates an ADK `Runner` with the plugins registered when the application
  defines a `BaseAgent` bean and no `Runner`; the session service's `location` is the deployment
  region, and a location outside the residency allowlist stops start-up.
- `examples/adk-quickstart` is a working agent that runs offline with a stub model.
- `regulus-server` (`platform/server/regulus-server`): the controls and the audit chain over a
  local HTTP API (OpenAPI 3.1), for ADK agents in other languages. Built as a fat jar; not
  published. See ADR-013.
- `adapters/python` (`regulus-adk`): a `google-adk` 2.x plugin that calls `regulus-server` and
  fails closed, with an offline example agent. Not on PyPI yet.
- GRC and API-key secrets are masked as `******` in `/actuator/configprops` and `/actuator/env`
  whatever the endpoint's `show-values` setting, and never appear in logs or exception messages.
  The masking is a `SanitizingFunction` in each Spring Boot starter, keyed on the property name
  so it covers values supplied as environment variables or mounted files
  (`spring.config.import=configtree:`). The secret properties and the three supported sources
  (mounted files, environment variables, a Spring Cloud secret manager) are listed under
  [Secrets](documentation/docs/reference/configuration.md#secrets) (#66).
- A runnable `examples/audit-chain/` with a valid hash-chained audit trail and a tampered copy, so `regulus audit verify` can be tried without writing Java; a test checks both files and the example is linked from the CLI reference (#30).

### Changed

- `regulus-ai-observability` no longer puts Spring on the runtime classpath of non-Spring consumers (#236).
- `regulus-ai-observability` no longer leaks Spring Boot, Actuator and AOP to consumers as `api` dependencies; they are now `implementation` details, so a plain Google ADK app using only the audit and tiering pieces stays framework-free (#88).
- **`regulus audit verify --db-password` now prompts interactively without echoing.** Passing
  `--db-password` with no value reads the password from the terminal without echoing (or from
  stdin when no console is attached) so it does not leak into shell history, process listings
  or CI logs. `REGULUS_DB_PASSWORD` remains the recommended non-interactive option for scripts
  and CI (#176).
- **Unregistered models are now blocked.** A model missing from the registry is refused with code
  `model_unregistered` (fail closed) instead of being allowed at the least restrictive tier; the
  refusal is still written to the audit trail. `#86`.
- Google ADK (Java) moves from 1.2.0 to 2.0.0. The version is set once, as `adkVersion` in
  `gradle.properties`, and the BOM, the examples, the CLI scaffold (`--adk-version` default) and
  the Gradle plugin's `adkVersion` default all read it. The `Plugin` callback signatures Regulus
  uses are the same in 1.16.0 and 2.0.0; 1.16.0 already has `onRunErrorCallback`, the only
  addition since 1.2.0 (#10).
- The nightly ADK job reads versions from `maven-metadata.xml` instead of the search index (which
  still reported 1.4.0), and builds and tests against the newest 1.x and the newest release (#9).
- Workflows use the Node 24 majors of `checkout`, `setup-java`, `cache`, `setup-python` and
  `github-script`.

### Removed

- **Unused persistence audit retention setting.** `regulus.ai.persistence.audit.retention-days`
  (default 365) never deleted or archived anything, and with `audit_events` now append-only
  it could not be enforced by deleting rows. The property is removed; the
  [durable audit chain guide](documentation/docs/advanced/durable-audit-chain.md#retention)
  describes how to retain and retire audit data by archiving whole chains and treating
  retention periods as storage partitions (#171).
- **Built-in guard precedence follows the rule file.** When several built-in guards match one
  call, the first rule in `policies/builtin-policy.yaml` now decides, not the order of the
  profile's controls. A call missing its purpose code is therefore blocked with
  `missing_purpose` even when it is also flagged `vulnerable_customer` under a profile that
  lists vulnerable-customer handling first; it previously got `require_confirmation` (#37).
- **Empty pipeline DSL stubs.** `platform/dsl/regulus-ai-dsl-yaml` and
  `platform/dsl/regulus-ai-dsl-kotlin` declared parsers without an implementation; they are
  removed from the build, the BOM and the docs, and `documentation/docs/advanced/dsl-configuration.md`
  is replaced by `advanced/policy-language.md`, which documents the policy language that is
  actually implemented (#37).
- **Breaking:** the deprecated `group.esploro.regulus.adk.plugins.PolicyContext` record and
  `PolicyContextBridge.toAdkPlugin(...)`. `PolicyDecider.decide(...)` and `DefaultPolicyEngine`
  now take `group.esploro.regulus.policy.model.PolicyContext`; the target of a call is carried in
  the `PolicyDecider.TARGET_KIND` and `PolicyDecider.TARGET_ID` attributes. Build the context
  from an `Identity` with `PolicyContextBridge.toPolicyModel(...)`. `regulus-ai-identity-bridge`
  no longer depends on `regulus-ai-adk-plugins` (#13).
- Every module declares `junit-platform-launcher` as `testRuntimeOnly`, clearing the Gradle 9
  deprecation about implicit test-framework loading (#13).

### Fixed

- The relative-link checker no longer reports Markdown links written inside inline code as broken (#244).
- The Java adapter reads an identity expiry stored as a ZonedDateTime or OffsetDateTime as that instant instead of treating it as expired, matching the Python adapter (#242).
- The Python adapter's `RegulusClient` rejects a base URL with a non-numeric or out-of-range port when it is created, naming `base_url` or `REGULUS_SERVER_URL`, instead of failing later (#239).
- scripts/check_relative_links.py skips hidden folders such as .venv, and node_modules and build output, so it passes locally after the Python adapter quickstart (#232).
- Python adapter: an unknown decision value from the server fails closed as control_plane_unreachable instead of a refusal with no control or code (#234).
- The policy language now rejects unquoted YAML 1.1 booleans and numbers in identifier fields (`tenant`, `jurisdiction`, `purpose`, `target.kind`, `target.id`, claim values) with a message naming the location and the exact spelling, e.g. `rules[0].when.jurisdiction: NO was read as a boolean; quote it ("NO")`. `jurisdiction: NO` no longer silently becomes `false` (and `[SE, NO]` no longer becomes `[SE, false]`). Attributes still accept `true`/`false` but reject other YAML boolean spellings (`yes`, `no`, `on`, `off`) and numbers with a leading zero (`010`). Attribute numbers are canonicalised to the adapters' spelling (`1.50` / `1e3` / `+5` / `1_000` become `1.5` / `1000.0` / `5` / `1000`) so policy values keep matching (#172).
- check_relative_links.py skips links inside ~~~ fenced code blocks, not only backtick fences (#213).
- check_relative_links.py resolves links that start with / against the repository root, not the filesystem root (#212).
- `regulus init` rejects invalid `--package` values with exit code 2 before creating project files (#190).
- **Audit events are validated before sealing.** An event the database would reject (such as one missing a required field or with a value longer than its column) was previously sealed into the hash chain before validation, leaving a gap in the chain when the write failed. `AuditLogger` now rejects invalid events before sealing, checking the required fields and the field lengths defined in `AuditLimits` without truncating values. The rejected event is logged with its event id for now (#46).
- The Python adapter's `RegulusClient` rejects a base URL that is not `http://` or `https://` when it is created, instead of blocking every call as "control plane unreachable" (#208).
- The Python adapter's `RegulusClient.record()` and kill-switch methods raise `RegulusUnavailableError` when the server answers 200 with JSON that is not an object, as `health()` already does (#205).
- `regulus policy test` rejects two fixtures with the same name in one file, so every PASS/FAIL line names exactly one fixture (#204).
- `regulus doctor` now writes every line through picocli's `out` writer, so the output can be captured in tests and redirected by the Gradle task (#200).
- The Python adapter's `Decision.from_json()` now raises `TypeError` when `decision` is not a string, when `control`, `code`, `reason`, `clause`, or `message` is neither a string nor `None`, or when `audit` is neither a mapping nor `None` (so `check()` fails closed), and `RegulusClient.health()` now raises `RegulusUnavailableError` (`Could not read health: unexpected response`) when `/v1/health` returns valid JSON that is not an object (#198).
- `regulus init` now writes messages through picocli's `out`/`err` writers (and `Scaffold.create(req, out, err)`, falling back to `System.out`/`System.err` when called directly) instead of printing directly to global streams (#195).
- The Python adapter now converts plain context fields (`regulus.purpose_code`,
  `regulus.subject_id`, `regulus.tenant_id`, and `regulus.region`) with the same scalar
  formatting as policy attributes (`bool` as `"true"` / `"false"` and `float` via Java's
  `Double.toString` spelling) instead of `str()`, matching Java's `RegulusState` (#168).
- `regulus init` now rejects agent names that are blank, `.` or `..`, or contain characters outside `[A-Za-z0-9._-]` (such as `/`, `\` or `:`), exiting 2 without creating files instead of resolving paths outside `--dir` (#194).
- Both adapters now drop non-scalar policy attributes (anything other than string, boolean,
  integer, float, or `Decimal` / Java `Number`, such as lists, dicts/maps, and datetimes) with
  a warning naming the key and its type, instead of sending adapter-specific `str()` /
  `String.valueOf()` spellings that do not match across Python and Java (#178).
- `regulus audit verify` now names the first broken event (`chainIndex` and reason: index gap, chain-id mismatch, previous-hash mismatch or event-hash mismatch) instead of a bare "chain integrity broken", via the new `HashChainAuditChain.firstFailure()`. An empty or whitespace-only file, or a database with no events, now reports `no events found` and exits 2 instead of reporting `OK (0 events)` (#25).
- The Python adapter now rejects explicit timeout values that are zero, negative, non-finite, boolean, or non-numeric, matching the existing environment-variable validation (#165).
- The Python adapter's kill-switch calls now raise `RegulusUnavailableError` naming the action and scope, such as `Could not activate kill switch app:bank: unreadable response`, when the server answers 200 with a body that is not JSON, instead of a bare `json.JSONDecodeError`. HTTP error statuses still raise `httpx.HTTPStatusError` (#182).

- The Python adapter's `RegulusPlugin.after_model_callback()` now calls `_end_invocation()`
  when a `model_output` check returns a `halt` decision (kill switch), matching
  `before_model_callback` and the Java plugins so the invocation ends instead of continuing to
  subsequent tools or turns (#163).
- The Python adapter now treats compact dates, space-separated timestamps and times without
  seconds in `regulus.identity.expires_at` as expired, matching Java. It sends valid expiries
  in UTC and preserves up to nine fractional digits in timestamp strings (#160).
- The Python adapter's `RegulusClient.record()` raises `RegulusUnavailableError` when the control
  plane answers 200 with a body that is not JSON, such as a proxy error page or a truncated
  response, instead of letting `json.JSONDecodeError` escape. `health()` does the same for an
  unreadable 200 answer (#158).
- Both adapters drop a policy attribute whose name is blank (`regulus.attr.` or
  `regulus.attr. `) instead of sending an empty or blank attribute name to the server (#152).
- The Python adapter sends a `bool` policy attribute as `"true"` / `"false"`, as Java does, instead of
  Python's `"True"` / `"False"`. Before, a Python agent that set `vulnerable_customer` or
  `automated_legal_effect` to `True` lost those controls, because the policy engine compares against
  `"true"`. Blank attribute values are now dropped, as in Java (#145).
- The starter no longer fails to start when no `GovernanceFramework` bean is defined.
- The CLI and generated projects use the Regulus version from the CLI JAR manifest (#7).

- The `eu-ai-act` profile keeps raw audit events for 184 days, up from 180, so that it covers the six-calendar-month minimum in Art. 19(1) and Art. 26(6) of Regulation (EU) 2024/1689 (#27).

- `iso20022_validate` now checks IBAN country-specific lengths
  and MOD 97-10 check digits, fixing false positives and rejection
  of valid 32- and 33-character IBANs (#40).
- `risk_score` and `iso20022_validate` now accept numeric and boolean
  strings where applicable and report invalid arguments by name and
  expected type instead of exposing Java cast errors (#45).
- `risk_score` and `iso20022_validate` treat explicit JSON `null` as a
  missing argument, so optional fields use their defaults instead of
  producing type errors. Null required fields report the same required-argument
  errors as missing fields, and other invalid types remain rejected (#56).
- The `card-number` PII rule only redacts numbers that pass the Luhn check, so
  epoch-millisecond timestamps and long references are no longer masked as
  cards (#52).

### Changed

- **Moved to Esploro.** The repository is now `esploro-group/regulus`. The Maven
  groupId, Java packages and Gradle plugin id move from `com.neullabs` to
  `group.esploro` (for example `group.esploro.regulus.compliance.ComplianceProfiles`
  and plugin id `group.esploro.compliance`). Nothing had been published under
  `com.neullabs`, so no artefact coordinates change for users of the v0.2.1 CLI jar.
  Docs move to `docs.esploro.group/regulus/` and the site to `regulus.esploro.group`
  (neither is live yet; see #11).

### Fixed

- `regulus doctor` also accepts `src/main/resources/application.yml` (Spring Boot reads both
  extensions) and names the file it found; `application.yaml` still wins when both exist.

### Documentation

- README and docs now state what works today and what does not: the ADK plugins do
  not yet override ADK callbacks (#4), RFC 9421 A2A signing (#22) and per-event
  audit signatures (#23) are not implemented, and nothing is on Maven Central yet.
  New `documentation/docs/status.md` page; the quickstart now uses the build-from-source
  and `publishToMavenLocal` route (#5, #6).
- README, `install.sh`, the CLI and the scaffold template link to the docs on GitHub
  until the docs site is deployed (#11).

## [0.2.1] — 2026-05-26

Patch release fixing two CI-breakers discovered after the `v0.2.0` merge.

### Fixed

- `risk_score` reports invalid currency codes and missing FX rates instead of treating unrecognised amounts as GBP (#43).
- **CLI audit verify** — `SealedAuditEvent` contains `Optional<String>` for the
  per-event signature slot; Jackson needs `jackson-datatype-jdk8` to
  (de)serialize it. Added the dependency to `regulus-cli` and
  `regulus-ai-observability`, and registered `Jdk8Module` in
  `AuditVerifyCommand` and its test.
- **OIDC starter test compilation** — `OidcIdentityEndToEndTest` called
  `assertThat(Object).contains(...)` on a map value; AssertJ has no such
  overload. Cast the value to `String` before the chain.

## [0.2.0] — 2026-05-23

The **enterprise security plane** release. Regulus now ships a canonical
identity model that OIDC, SAML, mTLS, and service-account JWTs plug into
as adapters; tamper-evident audit chains with an offline verifier; RFC
9421 HTTP Message Signing for cross-org A2A calls; and identity-backed
dual control. One substrate, regulator-shaped from the inbound JWT all
the way to the GRC sink.

### Added — Canonical identity plane

- **`regulus-ai-identity`** — new leaf module (zero Spring, zero AOP)
  with the canonical primitive every internal path consumes:
  - `Principal(id, displayName, type {HUMAN, SERVICE, AGENT})`
  - `Claims(tenantId, jurisdiction, purposeCodes, roles, lawfulBases, extensions)`
  - `Identity(principal, claims, Provenance(adapterId, mintedAt, tokenExpiry, tokenIssuer))`
  - `IdentityAdapter` SPI + `RequestContext` + `AuthenticationException`
  - `IdentityHolder` thread-local for request-scoped propagation
  - `KeyProvider` + `SigningKey` / `VerificationKey` sealed handles
    (shared with A2A signing and audit integrity)
- **`regulus-ai-identity-bridge`** — `PolicyContextBridge` derives both
  legacy `PolicyContext` shapes (`policy.model` + `adk.plugins`) from an
  `Identity`. Single chokepoint so the rest of the codebase reads one
  source of truth.
- **`regulus-ai-identity-oidc-spring-boot-starter`** — reference OIDC
  adapter. Maps Spring Security `JwtAuthenticationToken` → `Identity`
  (`sub`, `regulus.tenant` w/ `tid` fallback, `regulus.jurisdiction`,
  `regulus.purpose`, `regulus.lawful_basis`, `scope` ∪ `roles` ∪
  `realm_access.roles`, pass-through extensions). `OidcSecurityContextFilter`
  binds the Identity to `IdentityHolder` per request. Spring Security is
  `compileOnly` — non-OIDC tenants don't pay for it.

### Added — A2A request signing (RFC 9421)

- **`com.neullabs.regulus.adk.a2a.signing`** package: `A2ARequestSigner`
  SPI, `A2AEnvelope`, `SignedEnvelope`, `VerifiedCaller`,
  `SignatureException`.
- **`HttpMessageSignatureSigner`** — RFC 9421 skeleton with Ed25519
  over canonicalised `@method`, `@target-uri`, `content-digest`,
  `regulus-tenant`, `regulus-correlation-id`, `regulus-identity-adapter`.
  Replay protection: nonce + 5-minute timestamp window (configurable).
  The actual canonicalisation/sign body is the next milestone — the SPI
  contract is locked.
- `RegulusRemoteA2AAgent` and `RegulusAgentExecutor` now take
  `Optional<A2ARequestSigner>` instead of an unimplemented boolean
  `signRequests` flag. The inbound verification filter places the
  verified caller's `Identity` into `IdentityHolder` before any policy
  guard runs.

### Added — Opt-in audit integrity

- **`audit.integrity`** package in `regulus-ai-observability`:
  `AuditChain` SPI, `SealedAuditEvent(event, chainIndex,
  previousEventHash, eventHash, signature, keyId)`, default
  `HashChainAuditChain` (SHA-256 over canonical JSON with sorted map
  keys; thread-safe atomic-ref to the previous hash). Per-event
  signature slot ready for the `KeyProvider` integration.
- `AuditLogger` accepts an optional `AuditChain`; when present, every
  event is sealed before sink fan-out. `AuditSink` gains a default
  `writeSealed(SealedAuditEvent)` so existing sinks keep working
  unchanged. The default logging sink writes the sealed wrapper so the
  log line itself is the verifiable record.
- `ObservabilityProperties.AuditConfig.IntegrityConfig` —
  `regulus.ai.observability.audit.integrity.enabled` and `keyId`.
- Auto-configuration registers the `AuditChain` bean when the flag is
  set and wires it into the existing `AuditLogger` bean.

### Added — Identity-backed kill-switch authorization

- **`killswitch.authz`** package: `KillSwitchAuthorizer` SPI +
  `RoleBasedKillSwitchAuthorizer` with canonical default roles
  (`regulus.killswitch.requester`, `.approver`, `.emergency`) and
  constructor for tenant-configurable names.
- `DualControlKillSwitch` gains `Identity` overloads for
  `requestGlobalActivation` and `approve`. Approver-distinctness is now
  enforced on `Principal.id`, not on opaque strings — same human under
  two typed display names cannot defeat 4-eyes. The String overloads
  remain functional but are `@Deprecated`.

### Added — Token expiry enforcement

- **`RegulusIdentityExpiryGuard`** — ADK `BasePlugin` (BeforeModel),
  registered first in the chain. Reads `IdentityHolder`; returns
  `PolicyDecision.Block` with code `regulus.identity.token_expired` when
  `Provenance.tokenExpiry` is past. Absent-Identity is permitted so
  non-policy callers (audit-log enrichment reading historical Identity)
  are not broken. Injectable `Clock` for tests.

### Added — CLI: `regulus audit verify`

- `regulus audit verify <chain.jsonl>` — auditor-facing offline
  verifier. Parses a JSONL file of `SealedAuditEvent` records and
  validates contiguous chain indexes, predecessor hashes, and
  recomputed event hashes. Exit codes: `0` intact, `1` tampered, `2`
  I/O / parse error. Pulls in `regulus-ai-observability` with Spring
  transitives excluded to keep the shadow jar small.

### Added — Documentation

- **`concepts/security-model.md`** — narrative-first entrance ramp on
  Regulus' canonical identity primitive, adapter pattern, trust
  boundaries, and what Regulus refuses to do. Cites GDPR Art. 5(1)(b),
  Art. 30, EU AI Act Art. 12 for the regulatory anchor.
- **`advanced/security-architecture.md`** — full threat model, identity
  contract with field-by-field regulatory-anchor table, `IdentityAdapter`
  SPI walkthrough with SAML adapter example, OIDC claim-mapping table,
  Mermaid trust-boundary diagram (Caller → Spring Boot → ADK runtime →
  Plugins → {External IdP, GRC sinks, Remote A2A}), A2A signing scheme,
  audit integrity construction, kill-switch authorization, failure-modes
  table, out-of-scope list.
- New top-level **Advanced** nav section in `mkdocs.yml` (also rescues
  four previously-orphaned `advanced/*.md` files: custom-policy-guards,
  custom-privacy-filters, dsl-configuration, production-hardening).
- Cross-references added on `concepts/audit-trails.md`,
  `concepts/dual-control.md`, `concepts/controller-processor-deployer.md`,
  `concepts/index.md`, `advanced/production-hardening.md`,
  `guides/integration/a2a-protocol.md`, `compliance/eu/eu-ai-act.md`
  (Art. 12 + Art. 15).

### Added — Enterprise messaging across the funnel

- **README** auditor JSON sample now shows `tenant_id`, `jurisdiction`,
  `identity_adapter`, `chain_index`, `prev_event_hash`, `event_hash`.
  New "Built for regulated enterprises" section covers SSO out-of-the-box,
  multi-tenant + multi-jurisdiction, tamper-evident audit, signed
  cross-org A2A, identity-backed dual control, threat-model link. ADK
  seam table gains the inbound HTTP / Spring SecurityContext row and the
  `RegulusIdentityExpiryGuard`. "Choose your path" gains a
  security-architect / enterprise-IT row.
- **`why-regulus.md`** leads its "What Google ADK leaves to you" list
  with the enterprise identity plane; A2A bullet mentions RFC 9421.
- **`show-me.md`** explains the JWT → Identity → PolicyContext flow on
  the inbound side and surfaces the new audit-event fields.
- **`docs/index.md`** cost-table adds three new lines (SSO → identity
  model, audit chain + offline verifier, RFC 9421 A2A signing) and the
  enterprise-IT audience row.

### Changed

- **Breaking — A2A constructors.** `RegulusRemoteA2AAgent` and
  `RegulusAgentExecutor` now take `Optional<A2ARequestSigner>` (or
  the no-signer convenience constructor) instead of the previous
  unimplemented `boolean signRequests` flag. Migration: replace
  `new RegulusRemoteA2AAgent(endpoint, sink, false)` with
  `new RegulusRemoteA2AAgent(endpoint, sink)`; replace `..., true`
  with `..., signer` where `signer` is your `A2ARequestSigner`.
- **`Jurisdiction` enum moved.** `com.neullabs.regulus.compliance.Jurisdiction`
  has been migrated to `com.neullabs.regulus.identity.Jurisdiction`.
  All ten shipped compliance profiles + `CompositeComplianceProfile`
  + `ComplianceProfile.jurisdiction()` updated. The compliance module
  now depends on `regulus-ai-identity`. Callers using the old import
  must update; no other behavioural change.
- **`com.neullabs.regulus.adk.plugins.PolicyContext` is now `@Deprecated`.**
  New code should build a `com.neullabs.regulus.policy.model.PolicyContext`
  from an `Identity` via `PolicyContextBridge`. The deprecated record
  remains functional through 0.2.x.

### Tests

- 33 new test methods across 9 test files: identity holder + expiry
  + claim-copy defensive, bridge mapping (both PolicyContext shapes),
  A2A signer stub round-trip, audit chain append/tamper/reorder/empty,
  kill-switch role gating + custom role names, expiry-guard
  absent/live/null-expiry/expired paths, OIDC claim mapping with
  missing-claim rejection + realm_access merge + extensions
  pass-through, CLI `audit verify` exit codes, end-to-end JWT →
  Identity → PolicyContext.

### Known limitations

- `HttpMessageSignatureSigner.sign()` / `.verify()` throw
  `UnsupportedOperationException` / `SignatureException` until the
  next milestone — the SPI surface and replay-protection plumbing are
  stable; the canonicalisation + Ed25519 body lands separately.
- Per-event audit signature population through `KeyProvider` is wired
  but not finalised. The chain's hash integrity is complete and
  verifiable today; per-event signatures are the next step.
- `RegulusIdentityExpiryGuard` is not yet auto-wired into
  `RegulusAdkAutoConfiguration` alongside the other plugins —
  callers must register it explicitly until the broader plugin
  auto-config refresh.
- A full Spring Boot integration test with an embedded OAuth2
  resource server is on the next-milestone list; the included
  end-to-end test exercises the JWT → Identity → PolicyContext path
  without booting a Spring context.

## [0.1.0] — 2026-05-14

First complete public release. Where Google ADK ends, regulated builds begin.

### Added — ADK extension surface

- **6 ADK `BasePlugin`s** in `platform/core/regulus-ai-adk-plugins`:
  `RegulusPolicyPlugin`, `RegulusPrivacyPlugin`, `RegulusAuditPlugin`,
  `RegulusKillSwitchPlugin`, `RegulusModelRiskPlugin`, `RegulusDataResidencyPlugin`.
- **6 ADK service extensions** in `platform/core/regulus-ai-adk-services`:
  `RegulusVertexAiSessionService`, `RegulusFirestoreSessionService`,
  `RegulusFirestoreMemoryService`, `RegulusGcsArtifactService`,
  `RegulusRetentionEventCompactor`, `RegulusComplianceBaseComputer`.
- **A2A envelope** (`regulus-ai-adk-a2a`): `RegulusAgentExecutor` wraps inbound
  JSON-RPC; `RegulusRemoteA2AAgent` wraps outbound. HMAC-signed cross-org variant.
- **Optional Spring Boot starter** (`regulus-ai-adk-spring-boot-starter`)
  auto-wires the plugin suite from `regulus.adk.*` YAML.

### Added — Compliance regulations

10 shipped `ComplianceProfile`s in `regulus-ai-compliance`, each with
retention windows, residency policy, and audit schema derived from the
regulation: `eu-ai-act`, `gdpr`, `uk-gdpr`, `dora`, `nis2`, `fca-sysc`,
`pra-ss1-23`, `pra-ss2-21`, `nhs-dspt`, `ehds`.
`CompositeComplianceProfile` picks the *stricter* setting when profiles
disagree (longest retention, smallest residency allowlist intersection,
strongest immutability).

### Added — Governance frameworks

`platform/core/regulus-ai-governance` introduces `GovernanceFramework` as a
distinct concept from `ComplianceProfile` (voluntary vs mandatory). Six
shipped implementations:

- `NistAiRmfFramework` — AI RMF 1.0 (GOVERN/MAP/MEASURE/MANAGE).
- `NistAiRmfGenAiProfile` — AI 600-1 GenAI Profile (12 GAI risks).
- `NistAiRmfAgentInteropProfile` — provisional, Q4 2026 planned NIST profile.
- `Iso42001Framework` — AIMS with Annex A inventory + `StatementOfApplicability` generator.
- `Iso23894Framework` — AI risk management.
- `Iso23053Framework` — AI/ML system framework.

`GovernanceProgramState` tracks per-control implementation status and
produces gap analyses; `StatementOfApplicability` generates the artefact
ISO 42001 certification requires.

### Added — GRC integration

`platform/core/regulus-ai-grc-adapters` introduces `GrcEvidenceAdapter` and a
canonical `GrcEvidenceEnvelope`. Six adapters:

- `ServiceNowIrmAdapter` — control-evidence table with OAuth2 or basic auth.
- `OneTrustAiGovernanceAdapter` — AI Governance module evidence intake.
- `MetricStreamAdapter` — tenant-bound mini-app intake.
- `WebhookAdapter` — generic HMAC-SHA256 signed JSON.
- `StdoutAdapter` — development.
- `KafkaAdapter` — placeholder for the Spring Kafka-backed implementation.

Each vendor adapter exposes `fieldMappings` for tenant-customised schemas.
`AdapterHealthCheck` is fail-loud at startup (consistent with ADR-008).

New ADK plugin `RegulusGovernanceEvidencePlugin` fans audit events into
configured adapters per framework binding.

### Added — CLI + Gradle plugin

- **`regulus-cli`** (`platform/cli/regulus-cli`): Picocli-based fat jar.
  `regulus init <name>` scaffolds a working ADK + Regulus project in 12
  files. `regulus doctor` sanity-checks an existing project.
- **Gradle plugin `com.neullabs.compliance`** with:
  `regulusComplianceScan` (fails build if no profile declared),
  `regulusPolicyCompile`, `regulusComplianceMatrix` (renders the matrix),
  `regulusAdkDoctor`, `initRegulusAgent` (wraps the CLI's `Scaffold`).

### Added — Documentation

~55 MkDocs pages anchored on the regtech-explainer template (ADR-009):

- 4 funnel pages: `Why Regulus`, `Show me — the diff`, `Install the CLI`,
  CLI reference.
- 11 Concepts pages (regtech intro, AI governance intro, GRC intro,
  frameworks-vs-regulations, EU/UK landscape, controller/processor/deployer,
  risk tiers, audit trails, data residency, dual control, glossary).
- 10 regulation pages (5 EU + 5 UK), each with the 12-section template and
  a Framework Mapping callout linking to NIST/ISO control IDs.
- 6 plugin pages + 7 service pages.
- 14 Governance section pages (frameworks, three-lines-of-defence, GRC
  adapters, evidence schema, program operating model).
- Coverage matrix with NIST AI RMF + ISO 42001 columns; auto-generated
  from `ComplianceProfile.controls()` + `GovernanceFramework.bindings()`.
- 3 codelab-shaped example READMEs.
- 12 ADRs (5 from launch + 7 added in 0.1.0).

### Added — Distribution

- Root `build.gradle.kts` wires `gradle-nexus-publish-plugin` 2.0.0 + per-
  module `maven-publish` + `signing`.
- `gradle.properties` declares the version property; `regulusVersion`
  override via CI.
- `.github/workflows/release.yml` runs Sonatype OSSRH publish, Gradle
  Plugin Portal publish, and Jib push to GHCR on `v*` tag.
- `install.sh` at repo root: curl-piped installer for the CLI fat jar.
  `curl -fsSL https://raw.githubusercontent.com/esploro-group/regulus/main/install.sh | sh`

### Repository conventions

- License: MIT.
- Domains: docs at `docs.neullabs.com`, marketing at `regulus.neullabs.com`,
  installer served natively from `raw.githubusercontent.com`.
- ADRs: 12 in `docs/decisions/`; ADR-006 supersedes ADR-004 (LangChain4j
  demoted to alternative runtime, not removed).
- Editorial standard: ADR-009 fixes the 12-section regtech-explainer
  template for every compliance / plugin / framework page.

### Tests

~40 smoke test classes added across the new modules — construction
correctness, binding integrity, residency validation, scaffold output,
HMAC signing, kill-switch dual-control. JUnit 5 + AssertJ; ADK runtime
required only for the plugin classes themselves (CI exercises them
against the real ADK jar).

### CI + release plumbing

- `.github/workflows/ci.yml` builds + tests on every PR and `main` push.
- `.github/workflows/release.yml` split into Tier 1 (always — GitHub
  Release + CLI jar) and Tier 3 (gated on secrets — Sonatype + Plugin
  Portal). Tier 2 (GHCR) is `continue-on-error` until the first-push
  package permissions are wired.
- `.github/workflows/nightly-adk.yml` resolves latest ADK 1.x at 03:17
  UTC daily, builds against it, files an `adk-drift` issue on
  regression.
- `regulus.adkVersion` Gradle property (default `1.2.0`) honoured by
  the BOM and example builds; `-PadkVersion=...` overrides for the
  nightly job.

### Known limitations

- ADK 1.2.0 must be resolvable from Maven Central for `./gradlew build`
  to succeed on a fresh checkout. The nightly workflow surfaces drift.
- The `RegulusGovernanceEvidencePlugin`'s adapter dispatch path is unit-
  covered for serialisation + HMAC; not exercised against live vendor
  sandboxes. Field-mapping defaults reflect documented surfaces; tenant
  schemas vary.
- The NIST AI RMF Agent Interoperability Profile (`nist-ai-rmf-agent-interop`)
  uses provisional control IDs from NIST's April 2026 concept note. Final
  IDs land when NIST publishes (target Q4 2026).
- Maven Central publication requires Sonatype OSSRH namespace verification
  for `com.neullabs` — a one-time admin task tracked outside this release.
- `docs.neullabs.com` and `regulus.neullabs.com` DNS not yet live. Manual
  jar download path documented in `getting-started/install-cli.md` works
  meanwhile.

### Migration

Greenfield release. Users coming from the LangChain4j-only path (the
demoted `regulus-ai-llm` module): see
[Reference → Migration from LangChain4j](https://docs.neullabs.com/reference/migration-langchain4j/).

[Unreleased]: https://github.com/esploro-group/regulus/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/esploro-group/regulus/releases/tag/v0.2.1
[0.2.0]: https://github.com/esploro-group/regulus/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/esploro-group/regulus/releases/tag/v0.1.0
