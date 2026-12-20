# Agent instructions for Private Hermes

This repository is a small deployment wrapper for Hermes Agent, not a general
agent platform. It combines SSH-isolated code execution, transparent Tor egress,
Teep inference, x402_treazury research tools, and an authenticated webapp with
optional Tailscale Funnel and Tor onion ingress. Do not add framework selection
or unrelated services.

Treat [security boundaries](#security-boundaries),
[state safety and upgrades](#state-safety-and-retryable-setup), and
[authority limits](#authority-limits) as hard non-negotiables; simplicity,
review, workflow, and writing-style rules serve those invariants.

## Guides and references

Read the maintained guide for the area you are changing before editing; detailed
contracts and defaults live there rather than in copies here.

| Change area | Read first |
| --- | --- |
| User overview, setup, and operator commands | [README.md](README.md) |
| Network isolation, GRE, Tor, Teep, and executor topology | [architecture and isolation](docs/architecture.md) |
| `.env` settings, offline setup, local inference, and backups | [configuration and backups](docs/configuration.md) |
| Local webapp, Funnel, onion ingress, content policy, and terminals | [webapp](docs/webapp.md) |
| Paid research MCP endpoints, wallet preparation, and funding policy | [x402_treazury](docs/x402_treazury.md) |
| Derived Hermes image, patches, plugins, and privacy defaults | [updates, plugins, and privacy](docs/updates-and-plugins.md) |
| Upgrading to a new official Hermes release | [Hermes update workflow](docs/update-workflow.md) |
| Test commands, engine parity, and qualification status | [development and qualification](docs/development.md) |
| Independent subagent review, fixups, and integration boundaries | [review workflow](docs/workflows/review.md) |
| Creating, executing, revising, or completing a staged plan | [planning workflow](docs/workflows/planning.md) |
| Documentation maintenance, prose rules, and approved terms | [writing style](docs/writing-style.md) |

- Read plans under `docs/plans/` that touch the area you are changing and
  inspect the implementation before changing a shared interface. Plans describe
  intended work; their existence does not make a proposed feature implemented or
  independently authorize it.
- `reference_repos/` contains read-only reference checkouts. Do not edit them or
  put build or runtime state there. Check exact revisions: a reference checkout
  can differ from the pinned image or source used by the stack.
- Documents supplied from other projects are reference material, not governing
  instructions unless explicitly adopted. Preserve this project's accepted
  design rather than importing their topology, restrictions, or tooling.

## Engineering and security

### Security boundaries

See [architecture and isolation](docs/architecture.md) and
[webapp](docs/webapp.md) for exact grants and topology. Preserve these
invariants across all changes:

- **Never weaken isolation to fix a failure:** Do not add host networking,
  privileged application containers, container-engine socket mounts, broad
  private-network grants, or direct-egress fallbacks. Dependency failure must
  never silently select a weaker transport or policy.
- **Agent and executor separation:** Hermes and its SSH executor keep separate
  mounts, processes, and network namespaces. Model and subagent code runs in the
  executor without agent state, provider keys, or wallet mounts (this is not
  per-task or tenant isolation).
- **Tor egress and exact grants:** Public TCP and DNS from both namespaces route
  through the transparent Tor gateway, denying direct Internet, unsupported UDP,
  non-loopback IPv6, unintended peers, and private destinations by default.
  Operator grants for exact host TCP ports and RFC1918 destinations apply only
  to their configured namespace (`HERMES_INTEGRATIONS_*` to Hermes on
  `agent-net`, `SIDECAR_INTEGRATIONS_*` to Tor-routed sidecars on
  `sidecar-egress-net`), never the executor. Keep internal grants exact for
  SSH, Teep, and enabled MCP services; authorized Hermes tool RPC never widens
  executor network access, and configuration flags alone do not prove these
  boundaries.
- **Teep and treasury separation:** Teep keeps provider keys on its own direct
  uplink and approved host-loopback port without direct-provider fallbacks (a
  health check does not prove attestation; provider choice stays in Hermes).
  `x402_treazury` shares `agent-net` for authenticated loopback MCP while
  keeping separate processes, mounts, wallet ownership, and exclusive access to
  Tor's private SOCKS socket.
- **Ingress and browser containment:** Keep ingress separate from egress:
  HAProxy uses a fixed Hermes backend with restricted outbound access, optional
  Funnel provides public HTTPS (not tailnet authorization), and neither grants
  Hermes host, tailnet, or direct Internet access. Preserve authentication and
  exact host and origin checks for local, Funnel, and onion access, and keep the
  operator's administrative webapp authority distinct from the model's SSH
  executor. Browser-originated remote requests bypass the Tor gateway, so
  preserve the external-content ceiling, authenticated public-raster retrieval,
  origin-scoped image consent, inert private previews, and user-initiated
  external link clicks, and qualify browser containment separately from Tor
  egress.
- **No silent trust-boundary changes:** Explain any new threat and reconcile
  proposed hardening with documented trust decisions. Trusted offline setup may
  handle Hermes and wallet storage; the untrusted SSH executor must never gain
  that authority.

### State safety and retryable setup

- Gate each operation only on its own concrete requirements. Keep inspection,
  backup, repair, and shutdown available when unrelated services or deployment
  settings are invalid; validate network and serving policy before those
  capabilities run, not before reading local state.
- Preserve valid persistent state and completed setup across unrelated source,
  build, and configuration changes. Do not invalidate access, discard
  completion, or repeat setup based on whole-file hashes, build identities,
  timestamps, or arbitrary versions. Require invalidation only for a
  demonstrated incompatibility, and explain the requirement, consequence, and
  recovery.
- Keep prior completion, current readiness, and access to stored data distinct.
  A dependency or policy failure may block an operation, but it never
  invalidates an existing wallet or authorizes initialization, rotation,
  payments, or destructive recovery. Prefer runtime checks over extra persisted
  eligibility markers.
- Distinguish authoritative state from advisory estimates, reporting
  projections, and temporary caches. Missing optional corroboration or stale
  derived data must not veto an established outcome or reopen completed work;
  repair derived data through its owning component while diagnosing conflicting
  required facts directly.
- Make initialization retry-safe with direct, atomic file writes: save
  recoverable inputs before derived outputs, preserve keys, credentials, and
  operator choices, and reconstruct missing derived files from intact
  authoritative state. If recovery is impossible, report the missing material
  and the exact recovery command. Test interruption and retry paths, including
  identity preservation.

### Deployed stack compatibility and upgrades

- The documented `make` entrypoints are the only supported ways for users to
  operate the stack. Direct Compose, container-engine, and helper invocations
  are development or diagnostic interfaces. Malfunctions, security issues, and
  other problems caused by bypassing the `make` entrypoints are outside the
  supported contract and are not bugs in the stack.
- The supported end-user upgrade is the in-place workflow in
  [Updates and Backups](README.md#updates-and-backups). Users run `make down`,
  take the [pre-upgrade backup](docs/configuration.md#backup-scope), then run
  `git pull` and `make up`. They keep their checkout, container engine, Compose
  project, bind mounts, and named volumes. `make up` builds the images and runs
  offline setup against that state. Upgrades outside this workflow are
  unsupported.
- Private Hermes owns its deployment contract: supported root `.env` settings
  and their defaults and precedence, wrapper-owned files under `config/`,
  documented `make` entrypoints, and the storage and identity layout (Compose
  project and volume names, bind paths, permissions, and backup inputs).
  Preserve the meaning of retained settings, especially those governing
  exposure, authentication, and spending. Options may be retired if the
  recommended upgrade workflow leaves existing deployments operational and
  preserves state.
- Hermes and the other components own their own formats, schema migrations, and
  downgrade limits. Keep their state attached to upgraded services with the
  required ownership and mounts, and let the components read and migrate it.
  Private Hermes still owns state written by its setup helpers and downstream
  features, including WebApp credentials and private image consent, even when
  those files live beside component-owned state.
- Preserve supported deployments across updates. When a wrapper-owned change
  requires operator action, name the releases that require it, the smallest safe
  upgrade step, and backup and recovery requirements. Use a focused
  compatibility read or migration when necessary to preserve state or behavior,
  scoped to that format or interface, and regenerate derived files from
  authoritative state when possible.
- Qualify upgrades through this workflow using populated fixtures from a prior
  release. Check effective configuration, credential and identity preservation,
  and safe retry of changed setup or migration steps. Never discard private
  state, rotate credentials, or initialize another wallet to recover from an
  upgrade failure. Document when rollback requires a pre-upgrade backup.

### Simplicity, errors, and timeouts

- Start with each component's built-in capabilities and straightforward code.
  Preserve useful Python setup and lifecycle helpers and the documented Make
  workflow; neither a language ban nor moving code into containers makes a
  design simpler.
- Before adding a service, persistent record, configuration option, or
  abstraction, identify its concrete responsibility and why an existing
  component cannot own it. Prefer fewer responsibilities and state transitions,
  not merely fewer files or containers; keep separate images for genuinely
  separate components rather than merging setup images.
- Check upstream component guarantees before adding wrapper enforcement
  or patches. Add a wrapper check only for a concrete invariant those guarantees
  do not cover; do not mirror component budgets, accounting, readiness, or
  recovery state. An existing limit is not a reason to keep it or add another.
- Do not build generic orchestration, adapter registries, startup journals,
  recovery or compatibility frameworks, configuration engines, speculative state
  machines, or provenance systems. Use Compose directly where suitable, small
  focused helpers where Compose falls short, and documented engine overlays only
  for demonstrated Docker vs. rootless Podman differences.
- Fail visibly with useful reasons and no secret values. Do not mask failures
  with broad exception handling, silent fallback, or unconditional success.
  Reject malformed, ambiguous, or unrecognized entries in active security,
  network, and policy inputs so bad settings cannot silently weaken isolation.
- Do not introduce arbitrary container resource limits, storage quotas, or work
  deadlines. Base safeguards on component requirements and observed failure
  modes, allow for Tor latency, and distinguish slow progress from failure.
- Keep timeout contracts distinct: connection establishment, response
  inactivity, polling and reporting cadences, signed expiry, and test deadlines
  protect different boundaries. Progress must not extend financial authority,
  and a reporting cadence must not become a failure deadline. Let valid work
  continue while it makes progress.

### Repository layout, configuration, and scripts

- Runtime Compose files live at the root. Component Dockerfiles, defaults, and
  container scripts live under `components/`; opt-in third-party MCP sidecar
  overlays live under `sidecars/`; host helpers under `scripts/`; qualification
  code and test fixtures under `tests/`.
- `make help` (the default goal) is a user-facing command index plus the
  primary baseline checks (`make check`, `make test`, and `make webapp-test`).
  Add targets to `make help` only for user-facing operator workflows; do not
  add internal, component-scoped, or live-network developer targets there.
  Document developer targets in
  [docs/development.md](docs/development.md#makefile-test-targets) and
  their owning guides instead.
- Keep host helpers in `scripts/` and unit tests in `tests/test_*.py` on the
  Python standard library (plus repo-local modules) so operator commands and
  `make check` work with bare `python3` and no virtualenv. Keep optional
  browser-test dependencies isolated in `tests/requirements-browser.txt`, and
  use strict error handling (`set -eu`) with quoted expansions in shell scripts.
- Root `.env` is the unified operator input. Add settings to `.env.example` and
  explicit service mappings together. Do not load the entire file into services
  (which leaks unrelated secrets) or put image or source versions there (pins
  live in Compose and Dockerfiles so upgrades do not keep stale pins).
- `config/` holds private editable configuration; `data/` holds persistent bind
  data. Hermes and wallet state use named volumes because the qualified Docker
  Desktop bind filesystem fails database and locking requirements. Do not move
  them to binds without requalifying those requirements. `make down` and Compose
  down without `-v` must preserve persistent data; backups must cover binds and
  named volumes.
- Prefer upstream configuration before patching upstream source. Necessary
  source patches must be narrow, clearly documented, tied to the packaged
  revision, and reproducibly built. Document purpose, validation, and removal
  conditions. Do not edit compiled bundles or patch at startup to conceal an
  unreproducible build.
- Never hand-edit `components/hermes/patches/0001-upstream-candidates.patch` or
  leave candidate-topic fixes only on `stack-patches/<release>/combined`; both
  are regenerated from wave branches and edits there are lost on re-export.
  Keep fixes in sync with their owning wave branches in
  `upstream_work/hermes-agent/` in the same task, following
  [maintaining candidate fixes between upgrades](docs/update-workflow.md#maintaining-candidate-fixes-between-upgrades).
- Preserve intentional plugin installation through Hermes's plugin CLI, prepared
  environments, and persistent storage. Distinguish operator-requested plugin
  management from automatically installing dependencies to repair a broken image
  at startup. Keep core stack updates image-managed and version checks separate
  from applying updates. Disabled telemetry and optional notifications are
  separate decisions.

## Independent review and planning

Use independent subagents for design challenge, audits, and implementation
review without waiting for a separate delegation request.

- **Independent subagent review:** Before substantive implementation or
  architectural changes and for every non-trivial code, Compose, firewall,
  ingress, policy, storage, behavioral, or substantive documentation change
  (including standalone fixes), spawn a fresh full-capability subagent with a
  read-only brief per [docs/workflows/review.md](docs/workflows/review.md).
- **Verify read sites:** Before claiming a consumer lacks a check or requesting
  per-consumer tests on a `.env` setting, Compose variable, config option, or
  field, name the read site. If no code reads it, that unused option or
  unverified field is itself the finding.
- **Multi-phase plans:** Use a committed plan under `docs/plans/` when the user
  requests one, when continuing an open plan, or when staged work spans
  multiple dependent phases with distinct design decisions, commit boundaries,
  and review checkpoints. Follow
  [docs/workflows/planning.md](docs/workflows/planning.md).

## Validation and authority

### Checks and qualification

| Command or check | When to run | Scope and limits |
| --- | --- | --- |
| `make check` | Default fast baseline for code, script, and Compose changes | Unit tests (`tests/test_*.py`), `make help`, all four Compose models, and Python compilation. Does not prove runtime engine behavior. |
| `make test` | Core stack, networking, SSH executor, Teep, or Tor egress changes | Isolated live stack covering SSH execution, secret separation, Tor vs. Teep routing, MCP, and Tor outage. |
| `make webapp-test` | WebApp auth, HAProxy, terminal, or external-content policy changes | Isolated WebApp stack covering login, Code and Agent terminals, and browser content containment. |
| `make onion-test` | Tor onion identity, configuration, or onion ingress changes | Offline (`DisableNetwork=1`) onion identity, routing, auth, WebSockets, image consent, and recovery. |
| `make computer-use-test` | Desktop executor or CUA display changes | Desktop GUI actions over SSH alongside Tor and forbidden-path checks. |
| `make browser-use-test` | Executor browser harness or Chromium sandbox changes | Executor browser harness, Chromium namespace sandboxing, named tabs, and recovery over SSH. |
| `make hermes-ui-test` | Hermes frontend renderer or terminal UI changes | TypeScript type-checking and renderer terminal, gateway, and session tests. |
| Local link check and `git diff --check` | Documentation-only edits | Verifies links, anchors, and whitespace without running container suites. |
| Other `make *-test` and `tests/*_smoke.py` suites | Storage, treasury, plugins, image proxy, live-network, or Podman path changes | See [development and qualification](docs/development.md#qualification-and-maintenance) for the full target index and direct smoke scripts. |

- Compose changes require effective-model validation and runtime checks.
  Security changes need allowed-path and forbidden-path evidence, including
  dependency failure and restart behavior; static inspection is insufficient.
- Qualify runtime behavior on both Docker and rootless Podman using shared
  fixtures. Reuse unchanged evidence across unrelated work, and repeat or
  broaden checks only for new changes, failures, or unresolved concerns.
- Reuse the repository's focused checks and isolated test projects. Serialize
  tests sharing fixed networks or runtime state. Keep live financial secrets out
  of fixtures, qualify filesystem and locking behavior on the target platform,
  and avoid prose snapshots or tests that merely mirror implementation details.
- Put behavioral and regression tests for upstream-candidate Hermes patches in
  upstream `pytest` or `vitest` suites (on the owning wave branch or inside a
  standalone `00NN-*.patch`), and keep Private Hermes `tests/` focused on
  wrapper integration, isolation boundaries, and minimal built-image smoke
  checks (see
  [test ownership for upstream candidates](docs/update-workflow.md#test-ownership-for-upstream-candidates)).
- Record engine, provider, and platform limits, omitted checks, and missing
  coverage. Controlled fixtures do not prove live public ingress, settlement,
  provider attestation, or support for untested platforms.

### Authority limits

- Local development commits do not authorize pushing, merging, publishing, live
  Funnel enrollment, payments, funded wallet operations, or destructive changes
  to private state. Perform these only when task authorization is provided; a
  plan or review recommendation alone grants none of these actions.
- Never shell-source private environment files (`.env` is data, not shell code,
  and sourcing executes expansions or mangles special characters) or print
  private values unnecessarily.

## Git and commits

- **Development commits and fixup lifecycle:** Commit coherent work during
  development and at phase boundaries (standing authorization for local
  commits; never commit failing intermediate work as a completed phase). Keep
  multi-phase history bisectable: track series-introduced defects with
  `git commit --fixup=<introducing-SHA>` and squash them into their introducing
  commits after the next integration-boundary review converges (see
  [docs/workflows/review.md](docs/workflows/review.md)). Only rewrite commits
  within the local unpublished working branch; never rewrite commits prior to
  the branch's starting baseline or any shared, pushed, or open-PR history
  without explicit user authorization, and never squash
  `stack-patches/<release>/combined`.
- **Bug-fix commits:** Put each standalone or pre-existing bug fix in its own
  commit, named as a fix, with a failing-without-fix regression test (for code
  or behavioral defects) and updated docs so fixes stay revertible and
  verifiable (series-introduced defects use `--fixup` commits above). Never mix
  unrelated refactors or features into a bug-fix commit, and never add code
  that preserves known wrong behavior so other work can proceed (fix it or
  record it as deferred work).
- **Commit format:** Use
  [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)
  subjects (for example, `fix(ssh): preserve workspace sync`) and wrap prose to
  80 columns (except long URLs, paths, or hashes). Explain the problem,
  rationale, user-visible effect, and how to verify it (code explains how; the
  owning guide holds the contract). For substantial bugs or limitations, use
  two body paragraphs: describe the prior problem in past tense, then the fix
  in present tense (optional for routine doc or plan updates).
- **Worktree and staging hygiene:** Preserve unrelated tracked, untracked, and
  ignored files. Stage only named intended files (never `git add .` or
  `git add -A`), leave unexpected local edits untouched (ask if they collide),
  and keep reference checkouts, secrets, wallet data, runtime state, and
  private evidence out of commits.
- **Handoff:** Report what changed, the validation and reviews performed, the
  committed revision or remaining uncommitted work, and limits or next steps,
  distinguishing implementation, validation, review completion, and permission
  to push, merge, publish, or perform funded operations.

## Documentation and writing style

Follow [docs/writing-style.md](docs/writing-style.md) for maintained docs,
plans, commits, PR and issue drafts, code comments, user-visible messages, and
handoff notes.

- **Single ownership and accuracy:** Update the owning guide in place and
  remove superseded claims; keep [README.md](README.md) user-facing only, keep
  journals, changelogs, retired plan codes, internal process terms, and opaque
  audit IDs out of docs, commits, comments, and PR drafts, preserve distinct
  `make` targets and Docker vs. Podman behavior, cross-check inbound links and
  diagnostic-string or `.env`-key test assertions before editing them, and keep
  the name `x402_treazury`. Verify security and architecture docs and plans
  against code, Dockerfiles, Compose files, and pinned `reference_repos/`
  revisions (with an adversarial check on security claims) before checking
  style.
- **Plain, exact prose:** Use plain English, active subjects, Oxford commas,
  and plain ASCII punctuation. Omit filler qualifiers, rating words
  (`sanity check`, `simple`, `quick`), dense noun-chains, slash-joined
  compounds, and unnecessary metaphors. Use present tense in docs and comments;
  in commits and PRs, state prior bugs in past tense and fixes in present
  tense. See `docs/writing-style.md` for examples and approved terms (including
  `defense in depth` vs. `double enforcement`).
