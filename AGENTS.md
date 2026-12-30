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

| Change area | Read first | Main files |
| --- | --- | --- |
| User overview, setup, and operator commands | [README.md](README.md) | `Makefile`, `scripts/stack.py`, `scripts/init-config.py` |
| Network isolation, GRE, Tor, Teep, and executor topology | [architecture and isolation](docs/architecture.md) | `compose*.yaml`, `components/network/`, `components/executor/`, `components/teep/`, `sidecars/` |
| `.env` settings, offline setup, local inference, and backups | [configuration and backups](docs/configuration.md) | `.env.example`, `scripts/deployment.py`, `scripts/backup.py`, `components/provisioning/` |
| Local webapp, Funnel, onion ingress, content policy, and terminals | [webapp](docs/webapp.md) | `components/webapp/`, `components/tailscale/`, `components/hermes/` |
| Paid research MCP endpoints, wallet preparation, and funding policy | [x402_treazury](docs/x402_treazury.md) | `components/x402_treazury/`, `scripts/x402_treazury.py` |
| Derived Hermes image, patches, plugins, and privacy defaults | [updates, plugins, and privacy](docs/updates-and-plugins.md) | `components/hermes/`, `components/updates/`, `scripts/plugins.py`, `scripts/skills.py` |
| Upgrading to a new official Hermes release | [Hermes update workflow](docs/update-workflow.md) | `components/hermes/Dockerfile`, `components/hermes/patches/`, `tests/hermes_build.py` |
| Test commands, engine parity, and qualification status | [development and qualification](docs/development.md) | `Makefile`, `tests/` |
| Independent subagent review, fixups, and integration boundaries | [review workflow](docs/workflows/review.md) | `docs/workflows/review.md` |
| Creating, executing, revising, or completing a staged plan | [planning workflow](docs/workflows/planning.md) | `docs/plans/` |
| Documentation maintenance, prose rules, and defined terms | [writing style](docs/writing-style.md) | `tests/test_agents_md.py` |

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
  private-network grants, or direct-egress fallbacks, because those break
  container containment or expose the host or clearnet. Dependency failure must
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
  settings are invalid so operators can recover a misconfigured stack instead
  of being locked out; validate network and serving policy before those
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
  for Docker vs. rootless Podman differences. Prefer dependency injection over
  mutable globals, route each shared trust boundary through one owner with
  parameterized caller policy, and preserve equivalent security and locking
  contracts across Linux and macOS (never silent OS no-ops).
- Fail visibly with useful reasons and no secret values. Do not mask failures
  with broad exception handling, silent fallback, or unconditional success.
  Reject malformed, ambiguous, or unrecognized entries in active security,
  network, and policy inputs. Follow
  [diagnostic messages and sensitive data](docs/development.md#diagnostic-messages)
  across logs, wrapped errors, HTTP error bodies, headers, URLs, caches, and
  previews: redact rejected `.env` values at the parse boundary, respect the
  public-metadata scope, and fix logging violations in touched code.
- Do not introduce arbitrary container resource limits, storage quotas, or work
  deadlines, because they break valid container workloads, state growth, and
  slow work over Tor. Base safeguards on component requirements and observed
  failure modes, allow for Tor latency, and distinguish slow progress from
  failure. Enforce explicitly justified read or body bounds fail-closed
  (`max + 1` bytes, rejecting oversize input rather than silently truncating).
- Keep timeout contracts distinct: connection establishment, response
  inactivity, polling and reporting cadences, signed expiry, and test deadlines
  protect different boundaries. Progress must not extend financial authority,
  and a reporting cadence must not become a failure deadline. Let valid work
  continue while it makes progress.

### Repository layout, configuration, and scripts

- Runtime Compose files live at the root and opt-in MCP sidecar overlays under
  `sidecars/`; see
  [repository layout](docs/development.md#repository-layout-and-build-behavior)
  for `components/`, `scripts/`, `tests/`, `config/`, and `data/`.
- Keep `make help` (the default goal) to everyday user-facing operator
  workflows; document `make build` where offline or pre-build workflows need it
  and document all development, qualification, and live-network targets in
  [docs/development.md](docs/development.md#makefile-test-targets).
- Keep host helpers in `scripts/` and unit tests in `tests/test_*.py` on the
  Python standard library (plus repo-local modules) so operator commands and
  `make check` work with bare `python3` and no virtualenv. Keep optional
  browser-test dependencies isolated in `tests/requirements-browser.txt`, and
  use strict error handling (`set -eu`) with quoted expansions in shell scripts
  so failed commands and unset variables fail early and paths with spaces do
  not word-split or corrupt state.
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
- **Multi-phase plans:** Use a committed plan under `docs/plans/` when the user
  requests one, when continuing an open plan, or when staged work spans
  multiple dependent phases with distinct design decisions, commit boundaries,
  and review checkpoints. Follow
  [docs/workflows/planning.md](docs/workflows/planning.md).

## Validation and authority

### Checks and qualification

| Command or check | When to run | Scope and limits |
| --- | --- | --- |
| `make check` | Default baseline for code, script, and Compose changes | Unit tests (`tests/test_*.py`), `make help`, all four Compose models, and Python compilation. Does not prove runtime engine behavior. |
| `make test` | Core stack, networking, SSH executor, Teep, or Tor egress changes | Isolated live stack covering SSH execution, secret separation, Tor vs. Teep routing, MCP, and Tor outage. |
| `make webapp-test` | WebApp auth, HAProxy, terminal, or external-content policy changes | Isolated WebApp stack covering login, Code and Agent terminals, and browser content containment. |
| Local link check and `git diff --check` | Documentation-only edits | Verifies links, anchors, and whitespace without running container suites. |
| Other `make *-test` and `tests/*_smoke.py` suites | Onion, desktop, browser, UI, storage, treasury, plugins, image proxy, live-network, or Podman path changes | See [Makefile test targets](docs/development.md#makefile-test-targets) for the full target index and direct smoke scripts. |

- Compose changes require effective-model validation and runtime checks.
  Security changes need allowed-path and forbidden-path evidence, including
  dependency failure and restart behavior; static inspection is insufficient.
- Qualify runtime behavior on both Docker and rootless Podman using shared
  fixtures. Reuse unchanged evidence across unrelated work, and repeat or
  broaden checks only for new changes, failures, or unresolved concerns.
- Reuse focused checks and isolated test projects, serialize shared-network
  suites, keep live financial secrets out of fixtures, and follow
  [security-boundary test rules](docs/development.md#security-boundary-test-rules)
  (tests verify contracts rather than weakening them; assert absent forbidden
  side effects, nonzero filtered runs, concurrent interleavings, and slow
  progress vs. stalls; isolate test state; preserve regression suites; use
  verified TLS fixtures; and avoid unreviewed exemptions or prose assertions).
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

- Local development commits and local-branch `--fixup` squashing do not
  authorize pushing, merging, publishing, rewriting pre-baseline, shared,
  pushed, or open-PR history, live Funnel enrollment, payments, funded wallet
  operations, or destructive changes to private state. Perform these only when
  task authorization is provided; a plan, review recommendation, or subagent
  delegation never grants extra access, spending, or publication authority.
  Existing task authorization remains valid; do not repeatedly ask for approval
  on already authorized work.
- Never shell-source private environment files (`.env` is data, not shell code,
  and sourcing executes expansions or mangles special characters) or print
  private values unnecessarily.

## Git and commits

- **Worktree and staging hygiene:** Preserve unrelated tracked, untracked, and
  ignored files. Stage only named intended files (never `git add .` or
  `git add -A`) to avoid staging secrets, runtime state, or unrelated edits,
  leave unexpected local edits untouched (ask if they collide), and keep
  reference checkouts, secrets, wallet data, runtime state, and private
  evidence out of commits.
- **Commits and handoff:** Commit coherent work locally (standing authorization;
  keep history bisectable by isolating standalone bug fixes, never committing
  failing intermediate work or hiding known wrong behavior, and never squashing
  `stack-patches/<release>/combined`). Use
  [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)
  subjects (`fix(ssh): preserve workspace sync`), wrap prose to 80 columns
  (except long URLs, paths, or hashes), and state the problem, rationale,
  effect, and verification per [writing style](docs/writing-style.md#writing-style).
  End agent-assisted commits with `Ruleset: AGENTS.md` and
  `Co-Authored-By: [Harness] [Model] <[email]>` using the short harness name
  without vendor prefix, exposed model or family without guessing versions, and
  harness email (`<antigravity@google.com>`, `<noreply@openai.com>`, or
  `<noreply@anthropic.com>` for Antigravity, Codex, or Claude Code), with no
  comma, reasoning field, or trailing text after `>` (keep one `Ruleset:` and
  append both `Co-Authored-By:` trailers when squashing cross-agent fixups).
  Follow [review.md](docs/workflows/review.md) for `--fixup` tracking and
  squashing, and
  [report state at handoff](docs/workflows/planning.md#report-state-at-handoff)
  for handoffs.

## Documentation and writing style

Follow [docs/writing-style.md](docs/writing-style.md) for maintained docs,
plans, commits, PR and issue drafts, comments, user-visible messages, and
handoffs. Keep `AGENTS.md` strict ASCII within 24,000 characters
(`tests/test_agents_md.py`), state rule intent inline in owning guides, and
bring code, tests, and docs into compliance when changing rules (no
aspirational rule drift). Update owning guides in place, keep
[README.md](README.md) user-facing only, preserve distinct `make` targets and
Docker vs. Podman behavior, and keep `x402_treazury`. Cross-check inbound links
and exact `.env`-key or diagnostic assertions before editing, verify technical
claims against code, Dockerfiles, Compose files, and pinned `reference_repos/`
revisions before checking style, and use plain ASCII English with defined terms.
