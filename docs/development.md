# Development and qualification

For operator setup, see [the README](../README.md). For network design and
execution boundaries, see [architecture and isolation](architecture.md). Read
[AGENTS.md](../AGENTS.md) before changing the stack, and follow the
[planning workflow](workflows/planning.md) for substantial staged work.

## Repository layout and build behavior

- `components/`: tracked Dockerfiles, container scripts, and component defaults.
- `.env`: private operator settings, explicitly mapped per service (add new
  settings to `.env.example`; keep image and source pins in Compose and
  Dockerfiles).
- `config/`: private editable bind-mount configuration, initialized from
  defaults.
- `data/`: persistent bind directories for identities and executor work.
- `scripts/`: host-side initialization, lifecycle, and check helpers.
- `tests/`: qualification suites, unit tests, and fixtures under
  `tests/fixtures/`.

### Build and policy-diff behavior

- `make init` creates missing local configuration while preserving existing
  files.
- `make up` prepares host configuration, validates startup settings, builds
  images for enabled services and `x402_treazury`, runs offline `setup`, and
  starts services.
  `x402_treazury` is always built because its image supplies the default
  research policy.
- `make x402_treazury-prepare` builds only the `x402_treazury` image before
  checking preparation history or stopping services.
- Build failures abort before runtime state changes. The container engine owns
  build caching; no extra freshness markers are stored.
- `make build` builds images only (no state initialization or policy
  validation). Inspection, backup, and shutdown never trigger builds.
- `x402_treazury` uses its packaged image default unless an operator opts in to
  a local override with `make x402_treazury-config` (which creates
  `config/x402_treazury/research_desk.toml` and `.research_desk.toml.base`).
  When a local override exists and differs from an updated packaged default (or
  lacks a base snapshot), `make up` and `make x402_treazury-prepare` print an
  advisory notice at the end of startup (after `Research services prepared and
  connected to Hermes.`, or after pending-preparation and activation-error
  messages) using a networkless container with no private mounts.
  `make x402_treazury-config-diff`, `make x402_treazury-config-merge`, and
  `make x402_treazury-config-reset` run standalone offline without building and
  exit nonzero on inspection, merge, or validation failure. See
  [editing research configuration](x402_treazury.md#edit-the-research-configuration).

Hermes and wallet databases use named volumes (`hermes-data` and
`x402_treazury-data`), while Tor socket IPC uses a runtime named volume. See
[configuration and backups](configuration.md) for the full storage layout.

## Qualification and maintenance

```sh
make check
make test
```

Stop any running deployment before running live test targets: tests reuse the
pinned stack subnets, and preflight rejects overlapping subnets before creating
resources. For how upstream-candidate Hermes tests split between upstream
suites and Private Hermes image or integration checks, see
[test ownership for upstream candidates](update-workflow.md#test-ownership-for-upstream-candidates).

### Makefile test targets

`make help` (the default goal) lists everyday user-facing operator commands
only; keep `make build` documented where offline or pre-build workflows need it
and keep all development, qualification, and live-network targets here. All
development and qualification `make` targets are indexed below; pass
`CONTAINER_ENGINE=docker` or `CONTAINER_ENGINE=podman` to select the engine
without editing `.env`.

| Target | Scope | Owning details |
| --- | --- | --- |
| `make check` | Unit tests, `make help`, Docker and Podman Compose models, and Python compilation | [Core unit and smoke suites](#core-unit-and-smoke-suites) |
| `make test-build` | Build shared same-engine test images (`private-hermes-test-*:local`, lean and desktop) | [Core unit and smoke suites](#core-unit-and-smoke-suites) |
| `make test` | Isolated live stack (SSH executor, secret separation, Tor, Teep, and MCP) | [Core unit and smoke suites](#core-unit-and-smoke-suites) |
| `make webapp-test` | Isolated WebApp auth, Code and Agent terminals, and browser content containment | [WebApp verification](webapp.md#verification-and-qualification) |
| `make webapp-live-test` | Live public-network Tor image retrieval, outage, and recovery | [WebApp verification](webapp.md#verification-and-qualification) |
| `make onion-test` | Offline (`DisableNetwork=1`) onion identity, routing, auth, WebSockets, and recovery | [Onion ingress qualification](#onion-ingress-qualification) |
| `make onion-live-test` | Temporary live authenticated onion service and separate Tor client rendezvous | [Onion ingress qualification](#onion-ingress-qualification) |
| `make computer-use-test` | Desktop executor GUI actions over SSH, Tor routing, and forbidden-path checks | [Executor desktop qualification](#executor-desktop-qualification) |
| `make browser-use-test` | Executor browser harness, Chromium namespace sandboxing, named tabs, and recovery | [Browser harness and results](#browser-harness-and-results) |
| `make storage-test` | Named-volume, bind-mount, and legacy-migration persistence across `make down` and container restarts | [Persistent data layout](configuration.md#why-databases-stay-in-named-volumes) |
| `make backup-test` | Offline `make backup` and `make restore` archive creation, validation, and fresh-checkout recovery | [Backup scope](configuration.md#backup-scope) |
| `make x402_treazury-test` | Treasury image build, bearer-token auth, and MCP integration on an unfunded fixture | [Shutdown and testing](x402_treazury.md#shutdown-and-testing) |
| `make plugins-test` | Wheel-backed user plugin install, update, reload, and persistence | [Manage persistent user plugins](updates-and-plugins.md#manage-persistent-user-plugins) |
| `make images-test` | Isolated HTTP and TLS canaries for authenticated image proxy destination and DNS checks | [WebApp qualification](webapp.md#qualification) |
| `make hermes-ui-test` | Frontend TypeScript type-checking and renderer terminal, gateway, and session tests | [Code terminal qualification](#code-terminal-qualification) |
| `make podman-paths-test` | Allowed and forbidden network paths of a running stack on rootless Podman | [Core unit and smoke suites](#core-unit-and-smoke-suites) |

Test targets share same-engine image tags under `IMAGE_PREFIX=private-hermes-test`
while keeping distinct per-suite Compose project names for containers, volumes,
and networks. Standalone `make <suite>-test` invocations run `make check` and
build their images by default. After running `make check` and `make test-build`
for the current checkout on one engine, pass `SKIP_CHECK=1 SKIP_BUILD=1` to
avoid repeating unit checks and image builds across suites (preflight checks
still run). Pass `IMAGE_PREFIX=private-hermes-test` when invoking standalone
`tests/*_smoke.py` scripts directly against those images.

For multi-suite runs on one engine, `python3 tests/run_qualification.py` runs
`make check` and `make test-build` once, then executes suites across three
disjoint network prefixes (`10.203` for `webapp-test` and `onion-test`, `10.205`
for `test`, `computer-use-test`, `x402_treazury-test`, and `plugins-test`, and
`10.206` for `storage-test`, `images-test`, and `browser-use-test`). Non-live
`make browser-use-test` and `make webapp-test` runs use `DisableNetwork 1` via
`tests/offline-tor-compose.yaml`; live Tor routing remains required in
`make test`, `make computer-use-test`, `make webapp-live-test`,
`make onion-live-test`, `make plugins-test`, `make x402_treazury-test`, and
`make podman-paths-test`.

### Preflight checks

Every network subnet is pinned in `compose.yaml` (and `compose.funnel.yaml` for
Funnel), and preflight rejects networks that omit a subnet. If a subnet overlaps
another stack or an existing network has a mismatched subnet, preflight exits
with instructions, including configuring Docker's `default-address-pools`
(`~/.docker/daemon.json` or Docker Desktop Engine settings) or Podman's
`default_subnet_pools` (`containers.conf`) when the overlap came from automatic
allocation.

During `make up`, preflight also checks `TEEP_HOST_PORT`, `WEBAPP_BIND`, and
`WEBAPP_PORT` for duplicate stack bindings or host port conflicts. Test targets
pass `--skip-ports` so they check fixed subnets without probing operator `.env`
ports that test overlays do not bind.

### Core unit and smoke suites

Run tests against each engine by setting `CONTAINER_ENGINE=docker` or
`CONTAINER_ENGINE=podman` (no `.env` edit needed). Tests always use isolated
project volumes and temporary bind directories. Suites using the shared storage
fixture refuse to start if containers or volumes already exist for their test
project. Inspect any retained project before removing its resources.

- **`make check`:** Validates Docker and Podman Compose models, `make help`,
  Python syntax, and unit tests without requiring initialized operator state
  (`tests/test_bind_sources.py` covers bind-source checks; `tests/test_engine.py`
  covers engine selection, version floors, `stack.py compose` flag parsing,
  Podman network creation, and proxy firewall rules without a running engine;
  `tests/test_makefile.py` checks default `make help` execution and target
  consistency).
- **`make test`:** Runs the full live stack in a temporary project using the
  pinned Hermes image, SSH executor, Tor, Teep (dummy key), and `x402_treazury`
  (unfunded fixture wallet). Covers SSH terminal and Python execution, secret
  separation in the executor, Tor vs. Teep egress, blocked host, VM, RPC, and
  private targets, Streamable HTTP MCP with SSE, and Tor outage and recovery.
  The fixture enables Teep on a disposable loopback port even when the
  operator disables it. It checks the Host allowlist and Bearer authentication
  from the host and verifies the credential Hermes resolves internally with
  an empty request that cannot start inference.
  The suite verifies that internal TCP listeners accept permitted connections
  before checking which ports Hermes, the executor, and sidecars cannot reach.
- **`make backup-test`:** Checks an offline restore into a fresh checkout with
  empty volumes, including interpreter symlinks and Linux access and default
  ACLs on both executor directories. It checks the restored local Teep key
  and its permissions before setup runs again.
- **`python3 tests/backup_lifecycle.py prior.tar`:** Use
  `git archive 726d156 -o prior.tar` to supply the previous bind layout. The
  test starts that revision, upgrades the stopped checkout, and starts a fresh
  restore using the same project and engine. It compares the deployment
  settings, WebApp credentials, and both SSH keys. Run with Docker and with
  `CONTAINER_ENGINE=podman` on Linux. It uses live Tor and defaults to network
  prefix `10.207`.
- **`python3 tests/multi_instance_smoke.py`:** Launches two isolated checkouts
  concurrently with distinct `COMPOSE_PROJECT_NAME`, `NETWORK_PREFIX`
  (`10.205` and `10.206`), and host ports. Verifies independent SSH execution,
  Tor DNS configuration, Teep reachability, and WebApp authentication; verifies
  cross-instance bridge, proxy, executor, and Teep denial; verifies preflight
  rejection of overlapping `NETWORK_PREFIX`, host ports, cross-instance LAN
  grants, and reused project names; confirms stopping one instance leaves the
  other instance's containers, networks, volumes, and `<project>-*:local` images
  intact; and verifies offline onion identity creation, `NETWORK_PREFIX`
  migration (`10.205` to `10.207`) with onion ingress, host-port integration
  grants (allowed on engines permitting `ip_forward`, fail-closed otherwise),
  `stack.py chat`, and `x402_treazury` status, prefix detection, and private
  Tor SOCKS namespace isolation alongside the running second instance.
  Qualified on Docker (Docker Desktop and native Linux Docker 29.10.0) and
  rootless Podman 5.4.2.
- **`python3 tests/bind_mount_smoke.py`:** Networkless check confirming missing
  required bind sources fail before creating directories, containers, or
  networks while valid, overridden, and unrelated offline jobs still run. Run on
  each engine before core and browser suites.
- **`python3 tests/launch_smoke.py`:** After building Hermes, verifies cold
  passthrough runs, dependency and owner network creation, truly offline runs,
  rejected maintenance overrides, `--dry-run` handling, Podman `isolate=strict`
  inspection, and network cleanup. Serialize with fixed-subnet tests.
- **`make podman-paths-test`:** On Podman only, verifies allowed and forbidden
  paths of a running stack, including isolation from a client on a non-isolated
  Podman network, with positive controls for DNS, TCP, and host loopback.
- **`tests/capability_bootstrap.py`:** Networkless Hermes privilege probe in a
  temporary volume testing s6 supervision, profile registration, warm permission
  repair, CLI, and clean stop. Supports `--omit GRANT`, `--probe-path`,
  `--expect-closed`, and `--path` to verify required capabilities and `PATH`
  ordering; cleans up its container and volume on exit.
- **`make webapp-test` and `make webapp-live-test`:** Run serially.
  `make webapp-test` covers UI, auth, terminals, and content containment;
  `make webapp-live-test` verifies live Tor image retrieval, outage, and
  recovery. When a browser keeps a page open across service changes, each
  browser step has a separate deadline of 120 seconds for local checks or
  600 seconds for live Tor checks. Service restarts and gateway readiness
  checks run between steps. See [webapp verification and qualification](webapp.md#verification-and-qualification).

### Security-boundary test rules

Treat production bypasses and test helpers as part of the security boundary so
test shortcuts cannot mask regressions or weaken runtime isolation:

- **Tests verify contracts, not vice versa:** Never loosen security or
  isolation contracts, weaken fixtures or sandboxes, change version pins, or
  trim contract documentation just to make checks pass.
- **Assert absent forbidden side effects:** Fail-closed, preflight, retry, and
  isolation tests must assert that forbidden side effects stay absent (such as
  no direct egress packets, no containers or networks created on failed
  preflight, and no credential or wallet mutation on failed setup), not just
  that an error was returned.
- **Exercise production enforcement and verified TLS:** Production code must
  not add test-only bypass switches that weaken authentication, isolation,
  egress enforcement, or TLS verification. Positive-path integration tests must
  exercise production checks rather than weakened policy overrides (preserving
  isolated test fixtures such as offline `DisableNetwork=1` Tor), and TLS
  client or verification tests must use verified test CAs rather than skipping
  certificate verification.
- **Isolate test state and preserve regression suites:** Prefer explicit
  dependency injection or isolated subprocesses over mutating process-global
  state; when a serial `unittest` case must override process environment,
  working directory, or umask for an API that reads it directly, scope the
  override cleanly (`unittest.mock.patch` or `try`/`finally`) so later tests
  never inherit leaked state, and never mutate shared operator files or global
  host state. Keep prior regression suites intact during refactors instead of
  deleting or duplicating them, and never add unreviewed security-lint or
  boundary-audit exemptions.
- **Cover interleavings, progress, and nonzero filtered runs:** Include
  concurrent interleaving coverage when changing shared-state, lock, or failure
  policy, and test slow progress vs. stalls when changing timeout behavior so
  slow Tor work continues while hung connections fail. Confirm that filtered
  test commands (`python3 -m unittest -k`, `pytest -k`, or `vitest`) execute
  nonzero tests (`unittest` exits 0 on `Ran 0 tests`).
- **Assert contracts, not prose:** Assert behavior, status codes, redaction,
  and structured flags rather than exact prose wording in docs, logs, or
  comments (retaining exact-string checks only where an explicit upstream
  interface requires them, as in `tests/endpoint_readiness_smoke.py`).

### Project mount tests

The two-way sharing fixture covers both executor images on ARM64 macOS with
Docker Desktop (Docker Engine 29.9.3) and on ARM64 Debian 13 with native Docker
29.10.0 and rootless Podman 5.4.2. It passes with Docker Compose 2.36.0 and
5.7.1. Docker Desktop shares directories from APFS, and the Linux fixtures use
ext4 with POSIX ACLs. Creating a device node requires host permission, which
was unavailable on the test hosts. See
[native Linux Docker checks](#native-linux-docker-checks) for
the scope of the other native Docker checks. Project mounts on Docker Desktop
through WSL were last qualified on November 29, 2026.

Run `make check` for mount list and admission checks. To test read-write
sharing on your engine, build the executor images and run the scratch
projects:

```sh
COMPUTER_USE_ENABLED=false make build
COMPUTER_USE_ENABLED=true make build
python3 tests/project_mount_smoke.py
```

For rootless Podman, set `CONTAINER_ENGINE=podman` for the builds and the
test. Use `--variant lean` or `--variant desktop` for one image,
or `--compose-binary /path/to/docker-compose` to test another Compose
version. Linux requires `libacl.so.1` and a local filesystem with POSIX
ACLs. The test uses temporary projects and covers Compose path handling,
source checks, Git operations, two-way edits, and behavior after source
deletion. It prints the engine and Compose version and reports what the
engine does if the source disappears just before creation.

The managed startup test covers model file edits and instruction approvals
through CLI and WebApp chat, host access after WebApp editor saves, and
authenticated Code terminal writes. It checks two-way editing in a project
supplied without preset ACLs and host write access to a workspace upgraded
from a prior Linux revision. It also checks executor recovery
through `make up` and clearing all shares without shutting down the stack.
Stop stacks that use the fixed subnets before running the test.

```sh
python3 tests/project_mount_lifecycle.py --variant lean
python3 tests/project_mount_lifecycle.py --variant desktop
```

Use the Playwright environment from [WebApp verification](webapp.md#verification-and-qualification)
for chat, editor, and Code terminal checks. With `--skip-browser`, the test
skips those checks and still exercises chat through `make chat`. Pass `--prior-ref <local-git-revision>` to populate the
disposable checkout using an older wrapper before testing the in-place
upgrade. The scratch checkout uses the committed source at `HEAD` for the
new wrapper; pass `--reuse-current-images` after `make test-build` to reuse the
same-engine `private-hermes-test` images for the `HEAD` phase while keeping
`--prior-ref` isolated. The tested `--prior-ref` values for lean upgrades are
`5131b69` on Docker Desktop and `a6a6f642` on Debian 13 ARM64. On Debian, native Docker
and rootless Podman pass both variants with `--skip-browser`, including the
lean upgrade. With browser checks enabled, the WebApp can read the shared
file but the editor check can time out waiting for **Edit** after
**Open preview** on either engine. On native Docker, Git status and review
requests also return HTTP 502.

### Handling shared-namespace interruptions in tests

Keep `agent-net`, `executor-net`, and `sidecar-egress-net` running while their
application containers exist. Restarting only a namespace owner leaves attached
containers stranded on
Docker and is unsupported on Podman (see
[failure behavior and shared-namespace restarts](architecture.md#failure-behavior-and-shared-namespace-restarts)).
If a test run interrupts a namespace owner, collect diagnostics and tear down
and recreate the whole test project rather than restarting the owner alone.
Tor runs in its own namespace, so Tor-only outage and restart tests remain
valid.

References:
[Hermes backends](https://hermes-agent.nousresearch.com/docs/user-guide/configuration/#terminal-backend-configuration),
[Hermes security](https://hermes-agent.nousresearch.com/docs/user-guide/security/),
[Dockurr Tor](https://github.com/dockur/tor),
[Docker isolated networks](https://docs.docker.com/engine/network/port-publishing/#gateway-modes),
and [Teep](https://github.com/13rac1/teep).

## Qualification status

The [packaged Hermes checks](#packaged-hermes-qualification) cover Private
Hermes `f9aff1a` on Debian 13 ARM64, with the Bot Screen fix from `8d81fa8`
for desktop WebApp checks.
For native Docker's host-port and LAN limits, see
[native Linux Docker checks](#native-linux-docker-checks).

| Tested target | Engine and Compose provider | Filesystem and browser matrix |
| --- | --- | --- |
| macOS 26.7.1 ARM64, Linux `7.0.14-linuxkit` VM | Docker Desktop 29.9.3 and Compose 5.7.0 | Named volumes for Hermes and wallet databases; Playwright 1.64.1 (Chromium 156.0.8078.4, Firefox 157.0, WebKit 27.2) |
| Debian 13 ARM64, kernel `6.12.116+deb13-arm64` | Native Docker 29.10.0 and Compose 5.7.1 | ext4 binds and named volumes with the same Playwright browsers |
| Debian 13 ARM64, kernel `6.12.116+deb13-arm64` | Rootless Podman 5.4.2 (netavark, overlay) and official Docker Compose 5.7.1 | ext4 binds and named volumes; same Playwright browser matrix |

### Storage upgrades and recovery

The upgrade from `726d156` and fresh restore pass on macOS ARM64 with Docker
Desktop 29.9.3 and on Debian 13 ARM64 with Docker 29.10.0 and rootless Podman
5.4.2. All three use Compose 5.7.1. The
[storage and backup checks](#core-unit-and-smoke-suites) cover migration
retries, Linux ACLs, and startup after restore. The Linux upgrade check uses
ext4 under the host user's home directory.
This storage workflow has no WSL runtime coverage.

### Native Linux Docker checks

On Debian 13 ARM64:

- **Docker Engine 26.1.5** passes unit and Compose model checks, is rejected by
  preflight (minimum Engine 28), and leaves an internal bridge with a host-side
  IPv4 address even under `gateway_mode_ipv4=isolated`.
- **Docker Engine 29.10.0** passes `make check` and preflight, leaves isolated
  bridges without a host-side IPv4 address, and enforces default denial,
  executor denial, and literal LAN denial. Its default AppArmor profile blocks
  the `tor` gateway from enabling IPv4 forwarding for host-port grants. With the
  [gateway-scoped AppArmor profile](configuration.md#native-linux-docker-with-apparmor)
  under AppArmor 4.1, exact TLS host grants, ungranted socket and executor
  denial, gateway restart, and grant removal all pass while neighboring sysctls
  remain denied.

### Coverage boundaries

Automated fixture runs do not exercise live public ingress, live provider
attestation, paid inference calls, or funded treasury settlement. Building Tor or
Teep images does not verify live provider compatibility or attestation.

Separately from automated fixtures, live qualification covers:

- **Live Tailscale Funnel enrollment and onion ingress setup:** Last qualified
  on November 18, 2026 (see [live Funnel qualification](webapp.md#live-funnel-qualification)
  and [onion ingress qualification](#onion-ingress-qualification)).
- **Live Teep provider attestation and paid inference calls:** Qualified on
  November 14, 2026.
- For `x402_treazury`, see the [tested pins and scope of live financial
  testing](x402_treazury.md#current-qualification).
- **Docker Desktop via WSL:** Last qualified on November 29, 2026.

Outside qualification: Electron browser privacy and untested platforms and
architectures (including untested Linux Docker hosts, AMD64 runtimes, other
distributions, and third-party Compose providers).

- **HAProxy checks** cover authentication, exact-host enforcement, capability
  drops, fixed-backend egress, separate local, Funnel, and onion listeners, and
  proxy restart.
- **Offline Tailscale checks** cover missing enrollment keys, userspace daemon
  startup (`NeedsLogin`), and refusal to publish without an enrolled node map;
  they do not test live Funnel enrollment.
- **Browser vs. transport checks:** Controlled browser fixtures prove rendered
  bytes, consent, and request placement; socket and live Tor fixtures separately
  prove network destinations and Tor routing. Keep those proofs distinct when
  reusing evidence.

### Local inference and HTTP MCP

`tests/local_integration_smoke.py HOST_BIND LAN_ADDRESS` tests host-port and
literal LAN grants with temporary inference and MCP listeners while the pinned
subnets are free:

- On a rootless Podman VM, bind host listeners to the VM's reachable interface.
  Pass `--lan-ports ALLOWED DENIED` with a separate LAN peer when the engine
  cannot route to the VM's own literal LAN address.
- The script builds network and Hermes test tags unless `--no-build` is passed.
- Pass `--expect-lan-closed` on native Linux Docker to test default denial,
  host-port grants, and LAN denial using only the network image.

Qualified coverage on Docker Desktop 4.99.0 (Engine 29.9.3 / Compose 5.7.0) and
Debian 13 ARM64 rootless Podman 5.4.2 (Compose 5.7.1) includes:

- Original TLS SNI and HTTP `Host` preservation, independent positive controls,
  exact port and UID checks, executor denial, and denial of retained connections
  after grant removal.
- Clearing inherited and profile `HTTP_PROXY`, `HTTPS_PROXY`, and `ALL_PROXY`
  across profile reload, model discovery, streamed inference, MCP `initialize`,
  `list`, and `call`, and redirected `HEAD`, `GET`, and `POST` diagnostic
  boundaries.
- IPv4 path-MTU feedback for 64 KiB bidirectional transfers through a 630-byte
  bottleneck, LAN-only startup without a host mapping, gateway health when
  forwarding enablement is denied, local forwarding while Tor is suspended
  (Docker Desktop), and authenticated WebApp switching between Teep and a local
  provider (plus blank-`TEEP_INSTALL_MODEL` discovery in **Settings -> Model**).
- Lifecycle checks for `TEEP_ENABLED=false` (including malformed unused Teep
  settings and an occupied Teep uplink subnet), port and subnet conflict
  rejection when Teep is enabled, and preserving running containers during
  treasury init with a pending grant edit.

## Packaged Hermes qualification

The wrapper pins Hermes v1.1.1. See the
[release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance)
for the base image, combined commit, and candidate patch digest, and the
[patch inventory](updates-and-plugins.md#downstream-responsibility-inventory)
for the changes applied to that release.

The table records the v1.1.1 qualification matrix across macOS Docker Desktop
ARM64 and Debian 13 ARM64 native Linux Docker and rootless Podman.

| Check or contract | Docker Desktop ARM64 | Native Linux Docker ARM64 | Rootless Podman ARM64 |
| --- | --- | --- | --- |
| `make check` (unit tests, four Compose models, and compilation) | Passed, 377 tests | Passed, 377 tests | Passed, 377 tests |
| Derived image build, source verification, and delivered renderer receipt (`tests/hermes_build.py`) | Passed | Passed | Passed |
| `make hermes-ui-test` (TypeScript and Vitest renderer tests) | Passed, 614 tests | Passed, 614 tests | Not run directly (`podman build` rejects the short base image name without `unqualified-search-registries`; verified on both Docker engines) |
| `make test` (SSH execution, remote Python, Teep and MCP, forbidden paths, Tor outage) | Passed | Passed | Passed |
| `make webapp-test` with the lean executor (four content modes, terminals, DNS, and MCP) | Untested locally (no local Playwright environment) | Passed | Passed |
| `COMPUTER_USE_ENABLED=true make webapp-test` | Untested locally (no local Playwright environment) | Passed | Passed |
| `make computer-use-test` (SSH desktop CUA, takeover leases, Chromium sandbox, idle stop, variant switching) | Passed | Passed | Passed |
| `make browser-use-test` (executor `browser-harness==0.1.16`, Chromium namespace and seccomp layers, named tabs, recovery) | Passed | Passed | Passed |
| `make onion-test` (offline onion identity, corruption refusal, Chromium onion login, localhost and HTTPS, restart) | Untested locally (no local Playwright environment) | Passed | Passed |
| `make storage-test`, `make backup-test`, `make images-test`, `make plugins-test`, `make x402_treazury-test` | Passed | Passed | Passed |
| Populated in-place `v1.0.8 -> v1.1.1` upgrade (`make down`, `make backup`, upgrade, two `make up` loads preserving schema 60->61 migration, transcripts, plugin state, WebApp auth, SSH, onion, and wallet identities) | Passed | Not run separately (covered by Docker Desktop ARM64 + `make storage-test` on Linux) | Not run separately (covered by Docker Desktop ARM64 + `make storage-test` on Linux) |
| `tests/bind_mount_smoke.py`, `capability_bootstrap.py`, `context_refs_smoke.py`, `desktop_startup_smoke.py`, `desktop_tools_smoke.py` | Passed | Passed | Passed |
| `make podman-paths-test` (allowed and forbidden paths on a running stack) | n/a | n/a | Passed, 40 checks |

Simulated TLS covers authenticated HTTPS checks, Tor routing is verified
separately from browser containment, and `make onion-test` runs offline with
`DisableNetwork=1`. Live public ingress, provider attestation, funded treasury
actions, and AMD64 runtimes are outside this table.

On both Debian engines, Bot Screen streams RFB pixels over localhost and
simulated HTTPS. The desktop WebApp checks cover ticket expiry and reuse,
view-only input denial, keyboard control after takeover, revocation of the
previous viewer's input, and display restart. The separate terminal and
image download checks pass on both engines.

The built-image checks in `tests/hermes_build.py` cover the downstream plugin
auto-apply default, live-voice and `off`-mode skills-catalog route guards,
executor-only `browser_exec` cron approval and guardian checks, and Wave 4
built-image smoke checks on all three targets. Detailed behavioral tests for
upstream-candidate topics live in the upstream test suites on their owning wave
branches. Live providers and messengers remain unverified for these cases.

## Onion ingress qualification

- **`make onion-test`:** Runs with `DisableNetwork=1` and a test-only byte
  proxy into Tor's namespace (no descriptor published). Covers identity
  creation, retry, and repair, malformed-secret refusal, backup restore, exact
  host routing, login, refresh, and logout, WebSockets, origin-scoped image
  consent, forbidden paths, restart and outage recovery, and withdrawal. Passes
  on both qualified engines.
- **`make onion-live-test`:** Publishes a temporary authenticated onion service
  and connects through a separate Tor client for live rendezvous, login, and
  API access. Requires explicit public-network test authority and is excluded
  from `make check`. Recorded live rendezvous passes on both engines with Tor
  0.4.9.16 clients (reverify if Tor pin changes; bootstrap health alone does not
  prove reachability).
- **Browser testing:** Set `WEBAPP_BROWSER_PYTHON` (installed from
  `tests/requirements-browser.txt`) and optional `PLAYWRIGHT_BROWSERS_PATH`.
  Chromium consent checks supply Fetch Metadata explicitly for the fixture's
  HTTP onion origin. Local Tor Browser 15.0.26 (Gecko 140.17.0) checks against
  Docker cover native private-cookie partitioning and Fetch Metadata using
  explicit `TOR_BROWSER_PYTHON` (with Selenium), `TOR_BROWSER_BINARY`, and
  `GECKODRIVER` (no Selenium Manager auto-download; the test profile disables
  the bundled Tor launcher and inspects only cookie flags, never session
  values).

## Executor desktop qualification

For daemon capabilities and runner restrictions, see
[executor capability requirements](architecture.md#executor-capability-requirements).
Always test OpenSSH, PTY, or Chromium changes on both engines rather than
inferring behavior from Compose models.

Compose tags the lean and desktop executors separately
(`<COMPOSE_PROJECT_NAME>-executor-false:local` and
`<COMPOSE_PROJECT_NAME>-executor-true:local`, defaulting to
`private-hermes-executor-false:local` and `private-hermes-executor-true:local`)
so both coexist cleanly. Direct `tests/*_smoke.py` scripts expect the matching
image to be built already; `make *-test` targets build first:

- `python3 tests/desktop_tools_smoke.py`: checks the `WEBAPP_EXTERNAL_CONTENT`
  x `COMPUTER_USE_ENABLED` tool-denial matrix.
- `make computer-use-test`: builds selected images and verifies desktop actions
  over SSH alongside Tor and forbidden-path checks (`tests/computer_use_smoke.py --desktop-only`
  isolates GUI checks while debugging).
- `python3 tests/desktop_startup_smoke.py`: runs the desktop startup script in
  a networkless read-only container with the SSH bounding set to verify
  non-recursive removal of stale Chromium lock files (`SingletonLock`,
  `SingletonSocket`, `SingletonCookie`, `DevToolsActivePort`), preservation of
  cookies, identities, and symlink targets, and refusal on unexpected
  directories.

### Docker seccomp baseline

Docker's desktop executor uses a checked-in Moby seccomp baseline (commit
`7b5ccfab2d6b4e0aa64c6cce401a2705788eafeb`,
[default.json](https://github.com/moby/profiles/blob/7b5ccfab2d6b4e0aa64c6cce401a2705788eafeb/seccomp/default.json),
license in `components/executor/seccomp-LICENSE`) with one added rule allowing
`clone`, `setns`, and `unshare`, keeping `clone3` returning `ENOSYS` and
blocking `io_uring`. Compose selects it via `compose.executor.yaml`; Podman's
overlay replaces it with Podman's default seccomp policy. Review the baseline on
engine upgrades and drop the custom file once Docker's default policy supports
Chromium's namespace sandbox without weakening other restrictions.

Desktop runtime support is qualified on ARM64; the pinned base image ships
AMD64 and ARM64 binaries, but AMD64 runtime remains untested.

### Browser harness and results

`make browser-use-test` verifies the executor browser harness: remote Python
and child-process execution (with the executor's clean launch environment and
per-task workspace), DOM interaction, navigation, typing, and downloads, named
and unnamed tabs (strict setup before model code, repinning after daemon
restart, preserved tracebacks and `__main__` globals), concurrent startup,
screenshots and vision, SSH cache sync excluding the live browser profile,
takeover refusal, cancellation, owner and daemon death, and missing-harness
recovery.

- Run manual probes as UID 10000; running `exec` as root can create install
  locks owned by root and break restart checks.
- Chromium diagnostics confirm user, PID, and network namespaces plus
  seccomp-BPF; root inside a nested user namespace cannot join the parent
  network namespace or open raw sockets there.
- Switching between lean and desktop executors preserves SSH identity,
  `/workspace`, cookies, and `localStorage` on both engines.
- Coverage is limited to one default-profile screen and programmatic display
  transport; concurrent profile screens, interactive noVNC pane testing, and
  `browser_cdp`, `browser_dialog`, and `browser_vault` are unsupported.

## Native Podman desktop support

Podman uses its default seccomp policy for both lean and desktop executors,
whereas Docker uses the pinned Moby-derived desktop profile. Both enforce
seccomp, `no-new-privileges`, Chromium sandboxing, and parent-namespace
isolation, but their syscall filters are not identical:

| Invalid-operation control | Docker desktop profile | Podman 5.4.2 native default |
| --- | --- | --- |
| `keyctl` | `EPERM` (filter) | `EOPNOTSUPP` (kernel) |
| `clone3` | `ENOSYS` | `EINVAL` (kernel) |
| `io_uring_setup` | `EPERM` | `ENOSYS` |
| `bpf` | `EPERM` | `EPERM` |

- `compose.podman.yaml` mounts empty `/tmp` and `/run` tmpfs directories with
  `notmpcopyup` so upstream UID-1000 files do not block runner UID 10000.
- Custom seccomp files are unsupported via Compose on Podman because Compose
  sends inline JSON while Podman expects a file path; preflight reports such
  overrides.
- Retain `SYS_CHROOT` on the desktop executor: removing it breaks Chromium's
  namespace chroot under Podman's default filter even though runner capability
  sets stay empty.

Run the desktop qualification commands on Podman (with Playwright installed and
other fixed-network stacks stopped):

```sh
CONTAINER_ENGINE=podman make computer-use-test
CONTAINER_ENGINE=podman make browser-use-test
CONTAINER_ENGINE=podman python3 tests/desktop_startup_smoke.py
CONTAINER_ENGINE=podman COMPUTER_USE_ENABLED=true WEBAPP_BROWSER_PYTHON=/path/to/browser-test/python python3 tests/webapp_smoke.py --browser-only
```

## Code terminal qualification

- **`make check`** verifies managed terminal settings and Hermes-only Compose
  mappings across Docker and Podman overlays.
- **`make hermes-ui-test`** runs terminal transport, saved-gateway,
  mode-specific tab restoration, exact `cwd` persistence, session tests, and
  TypeScript checks.
- **`make webapp-test`** tests Code -> Agent -> Code across local and simulated
  HTTPS on lean and desktop executors: placement parity, mount separation, `cwd`
  and file-parent validation (including Unicode, quotes, shell metacharacters,
  and trailing spaces), replay and reattach, resize, Ctrl-C, explicit close,
  mid-handshake tab close reaping the local SSH process, SSH key and host-key
  failures, executor outage, and fresh-shell recovery.
- At local ingress, Chromium verifies that model reads follow the selected
  Code tab, checks the visible output and bounded scrollback, and confirms that
  requesting Agent output is refused. It also sends selected Agent output
  through **Add to chat**.
- For targeted terminal reruns, use
  `python3 tests/webapp_smoke.py --terminal-only` (lean executor) or with
  `COMPUTER_USE_ENABLED=true` (desktop executor).

## Diagnostic messages

Error and status messages should name the operation or capability, its impact,
the cause or uncertainty, and a concrete next step in plain language without
forcing readers to decode internal stage names. Never expose or persist
credentials, private keys, private payloads, raw protocol dumps, or unredacted
sensitive upstream text across any leak surface: logs, wrapped or formatted
external errors, HTTP error bodies, headers, URLs or query strings, caches,
previews, or unencrypted state. Redact rejected root or sidecar `.env` and
config values at the parse boundary (name the key or line number and expected
format without echoing the rejected value), and fix logging-policy violations
encountered in touched code.

Choose log severity at the layer that knows the final outcome after retries:

- **`ERROR`:** Required service or endpoint functionality is unavailable.
- **`WARN`:** A requested operation failed terminally or functionality degraded
  unexpectedly.
- **`INFO`:** Lifecycle, progress, or recovery milestones.
- **`DEBUG` / `TRACE`:** Routine retry attempts and diagnostic detail.

An intermediate retryable failure is not a terminal error, and elapsed time or
repetition alone does not raise severity. Scope errors to the failing capability
rather than declaring whole-stack failure, and when a financial outcome is
uncertain, state that clearly instead of implying a payment is safe to repeat.

### Threat model, sensitive classes, and scope

These rules protect normal stack setup, operation, backup and restore, WebApp
serving, and expected error handling from accidental credential, key, or
private-payload disclosure. They do not attempt to defeat an adversarial
operator or client that deliberately places secrets into public metadata fields
(such as service names, image tags, or public catalog keys) or a malicious
upstream that embeds private data inside public version metadata.

Treat three classes of runtime data as sensitive across every leak surface:

- **Credentials and cryptographic keys:** WebApp passwords, session signing
  keys, and credential files; Teep local API keys and upstream provider API
  keys; SSH host and client private keys; Tor onion private keys;
  `x402_treazury` wallet keys, seeds, and bearer tokens; sidecar `.env`
  secrets; and rejected root or sidecar `.env` and config values.
- **Private user and session payloads:** Hermes chat and agent transcripts,
  WebApp terminal output, mounted project file contents, and private image URLs
  or fetched payloads.
- **Untrusted upstream error prose:** Non-200 HTTP error bodies and untrusted
  redirect `Location` headers from external origins (for example, in the
  authenticated image proxy), which can echo tokens or inject control
  characters into diagnostics.

Scope and bounded-read invariants:

- **Unauthenticated public metadata paths:** Endpoints, manifests, and
  diagnostics carrying neither credentials nor private user payloads (such as
  anonymous registry or GitHub version checks in `components/updates/check.py`,
  pinned image digests, Compose service and network names, and public catalog
  metadata) sit outside credential-redaction scope so operational logs remain
  useful; they still require clean diagnostic formatting and any justified read
  bounds.
- **Fail-closed enforcement of justified read bounds:** Never introduce
  arbitrary size limits or quotas; where a read or body bound is explicitly
  justified and configured (such as the native 25 MiB limit in
  `components/hermes/public_images.py`), enforce it fail-closed by reading
  `max + 1` bytes and rejecting oversize input with a visible error rather than
  silently truncating with a bare `read(max)` (except documented opt-in
  truncation limits such as bounded terminal scrollback). Visibility alone
  never justifies adding an arbitrary limit.

### `x402_treazury` endpoint readiness observer

Because the pinned `x402_treazury` commit exposes no typed endpoint-readiness
event, activation follows container logs from `StartedAt` and recognizes only
the two exact terminal endpoint diagnostics from `deployment.rs` and
`deployment/deferred.rs` (recoverable `ERROR` log lines do not fail activation).
Reverify those messages with `tests/endpoint_readiness_smoke.py` whenever
updating the treasury commit, and replace log matching once upstream adds a
typed readiness signal. Closing the controller's input pipe cancels remote
probes immediately with no extra startup deadline.

## Local upstream candidate qualification

The [submission plan](plans/hermes-upstream-prep.md#1-branches-to-submit)
tracks local branch heads in `upstream_work/hermes-agent/`. The
[offline test commands](update-workflow.md#offline-docker-verification-for-upstream-branches)
use disposable Linux ARM64 containers on Docker Desktop, isolated homes,
read-only source mounts, and no network or engine socket.

For v1.1.1, all 17 rebased wave branches (`W1-1` through `W4-6`) pass
`git show --check`, `scripts/check --base` (0 blocking), and Section 3 focused
Python suites in offline Linux ARM64 Docker
(`upstream_work/wave-rebase-evidence/v1.1.1/`).
The initial combined replay (`stack-patches/v1.1.1/combined` at `5ea9831780`)
passes `scripts/check --base 4f19896848` (24 checks, 1 skipped, 0 blocking, 2
known advisory env checks in `hermes_cli/env_loader.py` and
`tools/browser_use_executor_runner.py`), 383/383 non-container-quirk combined
Python test files (7,100 passed, 24 skipped across contracts, docs drift,
prompt surface, approval, cron, MCP, desktop, browser, gateway, voice, and SSH
suites; the 4 file-mode failures in `tests/cron/test_file_permissions.py`
reproduce identically on unmodified v1.1.1 in the same container), Desktop
`tsc --noEmit` plus Vitest (47 files, 641 tests), and `ui-tui` `tsc --noEmit`
plus Vitest (2 files, 16 tests). After merging the review-remediation fixes on
`W3-1` (`95ce1807b9`) and `W3-3` (`cbb5f5a0d2`, `69548f5a9b`) into
`stack-patches/v1.1.1/combined` (`6322613102`), the affected wave checks and
combined `W3-1`/`W3-3`/`W4-5` suites (including the `browser_exec` cron
`always_llm` guardian probe, `test_cronjob_edit_approval.py`,
`test_executor_script.py`, `test_ssh_attachments.py`, `test_browser_use_cli.py`,
and wire-contract suites) pass. With downstream patches `0002`-`0004` and
`0008`-`0010` applied, `make hermes-ui-test` typechecks the full renderer and
passes 31 files (614 tests). Cross-engine qualification for v1.1.1 is recorded
in [Packaged Hermes qualification](#packaged-hermes-qualification).

For v1.0.8, the combined Python run at `edb40ae37b` covers changed tests,
cron, MCP, and related suites. It reports 5,352 passes, 45 skips, and 28
failures across 406 files. The same tests fail on unmodified v1.0.8 in
Doctor, file permissions, browser cleanup, browser screenshots, and the
update command. After the remaining gateway, SSH, and cron fixes, the
focused run at `6845c3e6ea` passes 400 tests across 41 files with eight
skips (on top of the 881-test run at `8f2e8f4f1f`). Regenerating the OpenRPC
contracts and serve-handler ledger produces no changes.

Two environment checks in the combined replay are advisory.
`hermes_cli/env_loader.py` uses the process environment to resolve
configuration in the current process. The browser runner copies the
executor environment that `tools/browser_use_executor.py` builds with
`env -i`. Neither site passes the gateway environment to model code.

The combined Desktop and Electron suites pass 492 tests and
skip four. The TUI passes 46 tests. Both TypeScript projects typecheck.
With the downstream patches and private content renderer in place, the
Desktop project typechecks and passes 687 tests across 34 files with four
skips. These runs overlap.

The downstream WebApp route suites pass 195 tests. One upstream relay test
expects exactly one Content Security Policy header. Private Hermes keeps
the upstream `sandbox` header and adds two policies. Separate fixture checks
confirm all three headers, attachment handling, cache restrictions, blocked
redirects, and authentication on transfer and experiment routes. Cross-engine
qualification for v1.0.8 passed on all three targets before being superseded by
v1.1.1 above.

For `origin/main` (`6f45ed3342`), all 17 rebased wave branches (`W1-1` through
`W4-6`) pass `git show --check` (all 110 commits), `scripts/check --base`
(0 blocking), and focused Python and Desktop suites in offline Linux ARM64
Docker (`upstream_work/wave-rebase-evidence/main/`). A tree-equivalent
temporary 17-branch combined merge (`a3a6d57736`, removed after verification;
subsequent `W1-2` intermediate commit-3 cleanup and `W4-1` and `W4-4`
commit-message cleanups left identical branch trees) passes
`scripts/check --base 6f45ed3342` (24 checks, 1 skipped, 0 blocking, 2 known
advisory env checks), combined Python suites (621 passed and 10 skipped across
two batches, including zero-diff OpenRPC contracts, prompt surface,
serve-handler ledger, and docs drift), Desktop and Electron `tsc --noEmit` (0
errors), and Desktop and Electron Vitest (22 files, 615 passed, 4 skipped),
plus the 11 `W4-4` voice Desktop Vitest suites (157 passed in
`main/W4-4-desktop.log`). `ui-tui` `tsc` and Vitest were not re-run on this
`origin/main` hop because the offline Desktop build image omits
`ui-tui/node_modules`. Earlier `origin/main` (`5ed9f859d0`) verification
(`000c7b08be`) also passed `scripts/check --base 5ed9f859d0` (25 checks, 0
blocking), Desktop and Electron Vitest (19 `ui-node` and 119 `electron`
passed, 4 skipped), and `ui-tui` `tsc --noEmit` plus 16 Vitest tests.

For v1.0.6 the review covers all 17 branches and the remaining downstream
patches. The combined Desktop and Electron run passes 485 tests with four
skips. The TUI passes 46 tests. Both TypeScript projects typecheck.
The renderer with downstream changes also typechecks and passes 632 tests
across 29 files with four skips. Regenerating the gateway contracts and
serve-handler ledger produces no diff.

The combined Python run covers changed test files, cron, MCP, configuration,
and related suites. It reports 5,814 passes, 49 skips, and 28 failures across
452 files. The same environment reproduces 26 failures on unmodified v1.0.6
in file permission, configuration, update, and Doctor checks. The two other
failures involve a desktop probe fixture and the supervisor registry during
cloud browser replacement. After fixes, 316 tests pass and 12 skip across
14 focused files, including both failures. The final SSH and cron run passes
259 tests across 15 files. These runs overlap.

Two separate Matrix updater fixtures also fail on the release baseline.
The offline container lacks `uv` on the default search path and a cached
wheel needed for installation. Windows path checks use `PureWindowsPath`
on Linux.

### Earlier upstream test results

The table below covers the v1.0.2 replay. The Wave 4 topics and branch
names in that release differ from the current submission plan.

| Candidate | Recorded passing checks (`v1.0.2` `750c82d8c6`) | Scope |
| --- | --- | --- |
| `W1-1`: managed configuration (`fix/managed-config`) | 25/25 `scripts/check`, 119 Python tests across 14 config, dotenv, and managed-scope files (2 skipped) | Strict reads, dotenv bootstrap and reload precedence, routed interpolation, secret ownership |
| `W1-2`: SSH workspace fixes (`fix/ssh-workspace`) | 25/25 `scripts/check`, Python tests across 14 files, `ui-tui` `tsc` and 28 Vitest tests | Browser-profile and launch-lock sync exclusion, checkpoint host refusal, read baselines, search filtering, executor version and path checks before edits |
| `W1-3`: desktop and browser fixes (`fix/executor-desktop-browser`) | 25/25 `scripts/check`, 145 Python tests across 8 files | Dependency probe vs. screen liveness, active desktop and permission-mode pinning, Chromium ownership, singleton cleanup, and restart recovery |
| `W1-4`: literal SSH and OSC 7 `cwd` (`fix/terminal-ssh-cwd`) | 25/25 `scripts/check`, Desktop UI and Electron Vitest tests | Literal working-directory preservation across OSC 7, shell quoting, and SSH terminal launches |
| `W1-5`: speech output placement (`fix/tts-output-placement`) | 25/25 `scripts/check`, 18 tests across 5 files | Profile cache placement, gateway audio attachments, and explicit internal playback destinations |
| `W2-1`: explicit SSH client config (`feat/ssh-client-config`) | 25/25 `scripts/check`, 6 focused SSH and Doctor tests | Pinned `terminal.ssh_config` options across terminal, workspace, streams, and Doctor |
| `W2-2`: selectable URL context (`feat/url-reference-fetching`) | 25/25 `scripts/check`, 69 reference and gateway-turn tests across 3 files | Managed `context_references.fetch_urls: false` in normal and bypass sessions, validated snapshots, fail-closed malformed config handling |
| `W2-3`: managed tool denials (`feat/managed-tool-denials`) | 25/25 `scripts/check`, 128 policy, prompt-surface, and skill-gating tests across 5 files | CLI readiness, catalogs, prompt guidance, skill gating, `focus_pane` schema rewriting, connectors, background review, direct and deferred schemas, dispatch enforcement |
| `W3-1`: executor desktop and browser (`feat/executor-desktop-placement`) | 25/25 `scripts/check`, 100 Python tests across 5 files, plus v1.0.2 live SSH desktop and Chromium E2E across all 3 engines | `browser.require_sandbox`, executor browser harness, `computer_use` element-tree spill translation, managed `bot_desktop.executor_only`, owner binding, raw CDP refusal, vault lease checks |
| `W3-2`: operator shells and terminals (`feat/webapp-executor-terminals`) | 25/25 `scripts/check`, 117 Python tests across 7 files, Desktop UI Vitest tests | Placement pinning, viewer ownership, relayed `terminal.read` scoping, managed `!` shell and `shell.cwd` routing, TUI paste, queue, and cancel, CLI reconnects |
| `W3-3`: managed SSH isolation (`feat/ssh-executor-isolation`) | 25/25 `scripts/check`, 134 Python tests across 9 files, Desktop UI Vitest tests | Applied SSH write roots, project selection, context files, `@` references, `/init`, `/diff`, WebApp files and Git, delegation, Kanban, gateway media and active-profile media caches, remote Python `cwd`, project skills and inline shells, and managed cron execution |
| `W4-1`: MCP probe redirect boundary (`fix/mcp-probe-redirects`) | 25/25 `scripts/check`, 12 tests across 2 files | Leaves HTTP redirects to the MCP SDK and treats redirected diagnostic `initialize` probes as inconclusive |
| `W4-2`: MCP 2026-07-28 keepalive (`fix/mcp-stateless-keepalive`) | 25/25 `scripts/check`, 22 tests in `test_mcp_keepalive_probe.py` | Uses `list_tools()` directly for keepalive probes on MCP protocol version `2026-07-28` or later when `tools` are advertised |
| `W4-3`: MCP server instructions (`feat/mcp-server-instructions`) | 25/25 `scripts/check`, 19 tests across 3 files | Surfaces eager MCP servers' `InitializeResult.instructions` in the volatile system-prompt tier with scope gating, Tool Search awareness, threat scanning, and caps |
| `W4-4`: unwrapped model-facing MCP results (`feat/mcp-unwrap-result`) | 25/25 `scripts/check`, 129 tests across all 17 `tests/tools/mcp/` files (2 skipped) | Returns plain MCP `tools/call` results unwrapped when no non-duplicate `structuredContent` or `_meta` is present, tracks MCP errors out-of-band, and disables prose failure heuristics for MCP tools |
| `W4-5`: WebApp Technical-mode JSON highlighting (`feat/webapp-technical-json-highlighting`) | 25/25 `scripts/check`, 28 `ui-node` Vitest tests | Pretty-prints embedded JSON lines and colorizes JSON tokens inside WebApp Technical-mode tool disclosures with light and dark theme classes |
| `W4-6`: Matrix WebApp card and E2EE setup (`feat/matrix-advanced-card-env`) | 25/25 `scripts/check`, 5 tests across 2 files | Registers advanced Matrix room, session-scope, and E2EE env keys, unhides Matrix thread and mention keys, allows password-only Matrix card setup, and adds E2EE token reuse warnings |
| Combined 17-branch merge on `v1.0.2` (`a61a967fbe`) | 25/25 `scripts/check` (484 files, 0 blocking, 2 advisory), 619 Python tests across 46 files (3 skipped), 303 Desktop and Electron Vitest tests across 10 files (4 skipped), `ui-tui` `tsc` and 44 Vitest tests, zero-diff OpenRPC and ledger | Full cross-wave compatibility check powering `0001-upstream-candidates.patch` |
| Combined 17-branch merge on `origin/main` (`59e88db4b9`) | 25/25 `scripts/check` (481 files, 0 blocking, 2 advisory), 486 Python tests across 27 focused files (12 skipped), Desktop `tsc --noEmit` and 432 Desktop and Electron Vitest tests across 17 files (4 skipped), `ui-tui` `tsc` and 44 Vitest tests, zero-diff OpenRPC and ledger | Cross-wave compatibility check for the 17 active submission branches on `origin/main` |
| Deferred: WebApp content privacy (`upstream-pr/webapp-content-privacy`) | Design review only | Shared renderer ownership and authenticated consent storage and API remain open |

### Limits and test ownership

- Native upstream suites cover duplicate dependency checks, browser ownership
  internals, and queued-action, lease, and cancellation regressions. Private
  Hermes keeps packaged stack checks for live SSH file `ENOENT` and 404, allowed
  and forbidden actions, takeover denial, HTTP file delivery, sandboxing,
  startup cleanup, terminal deployment modes, auth, and pinned keys, gateway
  URL no-fetch, the `desktop_tools_smoke.py` matrix, and all private raster and
  browser containment tests while WebApp content privacy remains deferred.
- On the pristine `main` submission base in Linux ARM64 Docker, the full
  upstream suite has pre-existing container-environment failures (file modes,
  service management, Doctor checks, and two gateway profile copy tests
  outside this stack's executor-only contract). Focused candidate suites cover
  the changed code directly, and `tests/fixtures/session-resume-active-turn.json`
  supplies the fixture omitted from the runtime image (clearing inherited
  frontend output first avoids overlay `EXDEV` rename errors).
- `W1-4` and `W3-2` Windows encoding tests do not qualify native Windows shell
  behavior. Native macOS and Windows runtimes, live providers, public ingress,
  OS clipboard integration, and financial operations are outside candidate
  evidence.
- Keep verification logs in the ignored `upstream_work/wave-rebase-evidence/`
  directory, grouped by target branch or release.
