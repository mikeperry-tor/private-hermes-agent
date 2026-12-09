# Test performance improvements

- **Status:** In progress (Phases 1-5 implemented, documented, and passed final
  whole-changeset code review at `bf38544`; pending cross-engine runtime
  validation on `debvml` before plan removal)
- **Working branch:** `test-perf-improvements` (starting commit `16cd2af`;
  baseline measurements authored at `eecbea8`)
- **Plan path:** `docs/plans/test-perf-improvements.md`
- **Owning guides:** [development and qualification](../development.md),
  [architecture and isolation](../architecture.md), [webapp](../webapp.md)

## Intent and scope

Full cross-engine qualification took roughly 39 minutes on Native Linux Docker
and roughly 69 minutes on Rootless Podman (both on Debian 13 ARM64 in
`debvml`). This plan identifies the largest measured time sinks and organizes
low-risk, verifiable optimizations to cut full-suite wall-clock time without
weakening any security, isolation, upgrade, or browser-containment assertion.

### Observed baseline timings (`debvml`, Debian 13 ARM64, commit `eecbea8`)

| Suite | Native Linux Docker | Rootless Podman | Primary time sinks observed |
| --- | --- | --- | --- |
| `make check` | 8s | 9s | Runs 9+ times across a full run because each `make *-test` target depends on `check`. |
| `hermes` image build (cold) | 2m 21s | 2m 10s | Base pull, `pnpm`, Vite webapp, and TUI build. |
| `tests/hermes_build.py` | 29s | 31s | Fast container check. |
| `make test` | 6m 53s | 8m 57s | Cold `teep`/`x402_treazury` builds, live Tor bootstrap, outage/restart. |
| `make webapp-test` | 8m 45s | 10m 36s | Per-project image re-commit, live Tor wait, 9+ `hermes` restarts, 3 browsers x 4 modes serially, NetLog, 12-endpoint MCP reload. |
| `make computer-use-test` | 5m 20s | 7m 42s | `executor-true` pull/build, full Tor egress + outage/restart + desktop checks. |
| `make browser-use-test` | 3m 00s | 4m 51s | Full `smoke.start_stack()` (including live Tor, `teep`, `fixture`, `x402_treazury`) even though tests use local endpoints. |
| `make onion-test` | 1m 55s | 5m 26s | On Podman, ~3.5m was spent re-committing `private-hermes-onion-test-agent:local`; runtime itself uses `DisableNetwork 1`. |
| `make storage-test` | 26s | 1m 46s | On Podman, ~80s was spent re-committing `agent` and `x402_treazury` under `private-hermes-storage-test`. |
| `make images-test` | 23s | 1m 43s | On Podman, ~80s was spent re-committing `agent` under `private-hermes-images-test`. |
| `make plugins-test` | 2m 34s | 6m 15s | Re-commits `agent` (~1m 40s on Podman) and waits for live Tor bootstrap (~4m) even though the fixture installs a local `file://` wheel. |
| `tests/project_mount_lifecycle.py` (`--variant lean --prior-ref a35b41c`) | 6m 09s | 12m 55s | Builds and boots both `a35b41c` and `HEAD` sequentially; Podman classic builder doubles build cost. |
| 5 fast standalone smoke scripts | ~50s total | ~55s total | `bind_mount_smoke`, `desktop_startup_smoke`, `desktop_tools_smoke`, `capability_bootstrap`, `project_mount_smoke`. |
| `make podman-paths-test` (including `make up`) | N/A | 3m 56s | Requires `make up` (with placeholder inference key) and live Tor check on Podman (39/39 passed). |

### Preserved boundaries and explicit non-goals

- **No cross-engine image reuse:** Docker and Rootless Podman maintain separate
  local image stores and have had compatibility issues when reusing images
  across engines. Every build reuse in this plan is strictly **within the same
  container engine**.
- **Operator images and state remain isolated from test images:** Default
  operator builds continue to use `${COMPOSE_PROJECT_NAME:-private-hermes}`
  (`private-hermes-*:local`). Test builds use a separate test prefix
  (`private-hermes-test-*:local`) and distinct per-suite `COMPOSE_PROJECT_NAME`
  values so test networks, volumes, and containers never collide with operator
  deployments.
- **No reduction in security or engine coverage:** Live Tor bootstrap, egress,
  outage, and recovery remain required in `make test`, `make computer-use-test`,
  `make webapp-live-test`, `make onion-live-test`, and `make podman-paths-test`.
  Browser-containment coverage across Chromium, Firefox, and WebKit in all four
  content modes remains unchanged.
- **Standalone targets stay self-contained:** Running an individual `make
  webapp-test` or `make onion-test` continues to run `check` and build its
  images by default so developers cannot accidentally test stale images.
  Skipping repeated `check` or `build` steps is opt-in (for example, via a
  batch runner or explicit variable after a validated build of the current
  checkout).

## Agent handoff protocol

Before starting or resuming implementation, run these read-only checks to
reconcile the checkout with this plan:

```sh
git status --short
git log -n 5 --oneline
```

Skip any row in `### Execution checkpoints` already marked `Done` whose
recorded commit and validation match the checkout. Update checkpoint rows in
place as phases complete.

### Execution checkpoints

| Phase or item | Target | Commit or ref | Validation | Review | Status |
| --- | --- | --- | --- | --- | --- |
| Baseline measurements | Docker and Rootless Podman timings on `debvml` | `eecbea8` | Docker (~39m) and Rootless Podman (~69m) complete | N/A | Done |
| Pre-implementation design review | Challenge Phases 1-5 and verify same-engine reuse safety | `16cd2af` | Read-only source audit | Passed with revisions | Done |
| Phase 1: Same-engine test image sharing and build-once batching | `compose.yaml`, `compose.funnel.yaml`, `tests/*compose.yaml`, `Makefile`, `scripts/deployment.py`, `tests/smoke.py`, `tests/onion_smoke.py`, `tests/x402_treazury_smoke.py` | `d071207` | Docker Desktop: `make check` (299 tests), `make test-build`, `make images-test`, `tests/hermes_build.py` (Podman pending) | Passed intermediate review | In progress |
| Phase 2: Offline Tor (`DisableNetwork 1`) for non-live suites | `tests/offline-tor-compose.yaml`, `tests/smoke.py`, `tests/browser_use_smoke.py`, `tests/webapp_smoke.py` (non-live) | `19a1b9c` | Docker Desktop: `make check`, `make browser-use-test` (2m 39s) passed; `plugins-test` confirmed to require live Tor (`uv lock` fetches `misaki.git`) (Podman pending) | Passed intermediate review | In progress |
| Phase 3: `webapp-test` polling and redundant-recreate cleanup | `tests/webapp_smoke.py` | `94c5c11`, `bf38544` | Docker Desktop: `make check` (Playwright `webapp-test` and Podman pending) | Passed final review (`bf38544`) | In progress |
| Phase 4: Parameterized `NETWORK_PREFIX` and bounded parallel runner | `Makefile`, port-free suites (`smoke.py`, `browser_use_smoke.py`, `storage_smoke.py`, `plugins_smoke.py`, `x402_treazury_smoke.py`, `images-compose.yaml`, `images_check.py`), `tests/run_qualification.py` | `f1c3507`, `bf38544` | Docker Desktop: `make check`, parallel `browser-use-test` (`10.205`, 159.3s) + `images-test` (`10.206`, 5s) passed with zero collisions (Podman pending) | Passed final review (`bf38544`) | In progress |
| Phase 5: `project_mount_lifecycle.py` current-ref reuse | `tests/project_mount_lifecycle.py`, `docs/development.md` | `857e1f3` | Docker Desktop: `make check` (`--variant lean --prior-ref --reuse-current-images` and Podman pending) | Passed final review (`bf38544`) | In progress |
| Final combined review and cleanup | Net diff over `16cd2af`, guide updates, cross-engine qualification, plan removal | `bf38544` | Pending `debvml` Docker/Podman and Playwright runs | Passed (`16cd2af..bf38544`) | In progress |

#### Open findings and next action

- Pre-implementation design review accepted with five concrete scope
  adjustments incorporated below:
  - Phase 1 also covers `tests/images-compose.yaml`,
    `tests/x402_treazury_smoke.py`, `tests/onion_smoke.py` (`target_env` and
    `project_network_image`), and `scripts/deployment.py:local_image()` (which
    aligns all 10 standalone smoke scripts). Keep `IMAGE_PREFIX` out of
    `.env.example` and `x-deployment`, and keep `test-build` out of `make help`.
  - Phase 2 keeps `teep` running in `browser_use_smoke.py` (so
    `tests/fixtures/browser-use.py` still probes a live listener for its
    forbidden-path check) while omitting `fixture` and `x402_treazury`, and
    guards `webapp_smoke.py --live-egress`.
  - Phase 3 moves `content-session.py` seeding before the password-rotation
    restart so `privacy-assets` loads before skipping the redundant
    `tor_proxied` recreate, and drops browser concurrency in
    `private_content_browser.py` due to shared canary port, global state, and
    `relay_checks` server-side config-write races.
  - Phase 4 uses valid disjoint prefixes `10.203`, `10.205`, and `10.206`
    (never `10.204`, which is reserved for GRE inner addresses), gives
    `computer-use-test` and `browser-use-test` distinct
    `COMPOSE_PROJECT_NAME` values, and serializes `webapp-test` and
    `onion-test` in Slot A on `10.203` + `19120`/`10000` so only port-free
    suites in Slots B and C need `NETWORK_PREFIX` parameterization.
  - Phase 5 keeps operator `scripts/stack.py` untouched and uses `IMAGE_PREFIX`
    only for the `HEAD` phase of `project_mount_lifecycle.py` (never
    `--prior-ref`).
- Runtime testing of Phase 2 on Docker Desktop established that `plugins-test`
  requires live Tor egress (`hermes plugins install --enable --yes-deps` runs
  `uv lock`, which fetches `https://github.com/NousResearch/misaki.git` over
  Tor), so `tests/plugins_smoke.py` remains on live Tor and will stay in the
  live-Tor slot in Phase 4.
- `storage-test` on Docker Desktop hit a pre-existing `install.lock` permission
  error at line 187 of `tests/storage_smoke.py` (unrelated to `IMAGE_PREFIX`).
- Final combined review of `16cd2af..857e1f3` caught hardcoded `10.203`
  `/etc/resolv.conf` binds in `tests/compose.yaml` (which broke DNS in Slot B
  on `10.205`); fixed by generating `hermes-resolv.conf` and
  `executor-resolv.conf` in `tests/smoke.py:storage_fixture()` and adding
  defensive `WEBAPP_EXTERNAL_CONTENT='tor_proxied'` in `tests/webapp_smoke.py`.
- Next action: run cross-engine qualification on `debvml` (Native Linux Docker
  ARM64 and Rootless Podman ARM64) including `python3 tests/run_qualification.py`
  with Playwright (`WEBAPP_BROWSER_PYTHON`), `tests/project_mount_lifecycle.py
  --variant lean --prior-ref <ref> --reuse-current-images`, and full timing
  comparison, then remove this plan once all acceptance gates pass.

## Proposed implementation phases

### Phase 1: Same-engine test image tag sharing and build-once batching

**Problem:** `compose.yaml` tags every service image with
`${COMPOSE_PROJECT_NAME:-private-hermes}-<service>:local`. The `Makefile`
defines seven distinct test `COMPOSE_PROJECT_NAME` values across nine
`make *-test` targets, and every target unconditionally runs `check` and
`$(COMPOSE) -f compose.yaml build ...`. On Rootless Podman (classic builder via
`docker-compose`), each distinct project name re-commits and re-exports the
4.4 GB `agent` image (adding ~3.5 minutes to `onion-test` and ~80 seconds each
to `storage-test`, `images-test`, and `plugins-test`). Standalone scripts
(`tests/hermes_build.py`, `tests/desktop_startup_smoke.py`,
`tests/desktop_tools_smoke.py`, and `tests/project_mount_smoke.py`) also
default to `private-hermes-*:local`, forcing extra tags or builds.

**Simplest design:**

1. Add an optional `IMAGE_PREFIX` variable in `compose.yaml`,
   `compose.funnel.yaml`, `tests/compose.yaml`, `tests/webapp-compose.yaml`,
   and `tests/images-compose.yaml` that defaults to
   `${COMPOSE_PROJECT_NAME:-private-hermes}`. When unset, operator behavior and
   Compose models remain unchanged. Do not add `IMAGE_PREFIX` to `.env.example`
   or `x-deployment`.
2. Set `IMAGE_PREFIX=private-hermes-test` on all `Makefile` test targets while
   keeping each target's distinct `COMPOSE_PROJECT_NAME` for containers,
   volumes, and networks. Update `tests/smoke.py:remove_storage_fixture`,
   `tests/onion_smoke.py` (`project_network_image` and `target_env`),
   `tests/x402_treazury_smoke.py`, and `scripts/deployment.py:local_image()` to
   respect `IMAGE_PREFIX` (defaulting to the project name when unset).
3. Add a focused `test-build` target (in `.PHONY` and `docs/development.md`,
   not `make help`) that builds all test images including both lean and desktop
   executors, plus explicit opt-in `SKIP_CHECK=1` and `SKIP_BUILD=1` flags for
   batch qualification runs (never skipping `preflight.py`). Standalone
   `make <suite>-test` invocations keep `check` and `build` enabled by default.

**Validation of same-engine reuse safety:**

- Verify that `compose.yaml` and all four Compose models resolve to
  `private-hermes-*:local` when `IMAGE_PREFIX` is unset.
- Verify that `COMPUTER_USE_ENABLED=false` and `COMPUTER_USE_ENABLED=true`
  continue to tag distinct executor images
  (`private-hermes-test-executor-false:local` vs.
  `private-hermes-test-executor-true:local`).
- Confirm no test mutates an image tag in place and that changing a Dockerfile
  or patch triggers a normal rebuild when `SKIP_BUILD` is not set.
- Confirm Docker and Podman never share an image store or exported archive.

**Expected savings:** ~10-15 minutes on Rootless Podman and ~2-4 minutes on
Native Linux Docker per full run.

### Phase 2: Offline Tor (`DisableNetwork 1`) for non-live-egress suites

**Problem:** `tests/onion_smoke.py` already configures `DisableNetwork 1` in
`torrc` when `--live` is not passed, keeping its test execution fast and
immune to Tor network latency. In contrast, three other offline suites wait for
live Tor bootstrap (`--wait --wait-timeout 600` on `tor`) without making any
live Tor network requests:

- `tests/plugins_smoke.py` installs a local
  `file:///opt/data/qualification-plugin-source` wheel.
- `tests/browser_use_smoke.py` tests Chromium and the browser harness against
  local fixture URLs (`127.0.0.1` and `fixture.invalid`), while live Tor outage
  and recovery for the browser harness are covered in `make computer-use-test`.
  It also calls `smoke.start_stack()`, which starts `teep`, `fixture`, and
  `x402_treazury` even though the browser-use checks do not use them (verify
  each assertion in `tests/fixtures/browser-use.py` before trimming services).
- `tests/webapp_smoke.py` (default mode without `--live-egress`) uses local
  TLS/proxy canaries and local inference; live Tor image retrieval is tested
  separately by `make webapp-live-test`.

**Simplest design:**

- Share the existing `onion_smoke.py` offline `torrc` override pattern
  (`DisableNetwork 1` and control-socket healthcheck) via
  `tests/offline-tor-compose.yaml` and a small helper in `tests/smoke.py`, and
  enable it for `browser_use_smoke.py` and non-`--live-egress`
  `webapp_smoke.py` (`onion_smoke.py` keeps `tests/onion-compose.yaml`, and
  `plugins_smoke.py` stays on live Tor because `uv lock` fetches
  `NousResearch/misaki.git` over Tor).
- In `browser_use_smoke.py`, omit unused `fixture`, `x402_treazury`, and
  `mcp-config connect`, while keeping `teep` running so
  `tests/fixtures/browser-use.py` still probes a live inference listener for
  its forbidden-path assertion.
- Confirm `tor`'s container healthcheck succeeds promptly with
  `DisableNetwork 1` and that agent/executor namespace firewall setup
  (`agent-net`, `executor-net`) still runs identically.

**Expected savings:** ~3-6 minutes per engine, plus elimination of Tor
consensus/bootstrap flake in offline suites.

### Phase 3: `webapp-test` restart and browser-loop optimizations

**Problem:** `make webapp-test` is the single slowest suite (8m 45s on Docker,
10m 36s on Podman). It restarts or force-recreates `hermes` at least nine times
(polling `wait_ready()` once per second), force-recreates `hermes` and
`webapp-proxy` for `tor_proxied` even though `tor_proxied` is already the
running mode at line 249 of `tests/webapp_smoke.py`, and runs Chromium,
Firefox, and WebKit sequentially in `tests/private_content_browser.py` across
all four content modes.

**Simplest design:**

1. Tighten `wait_ready()` and the three policy-mismatch polling loops in
   `tests/webapp_smoke.py` from `1s` polling to `0.25s` (preserving the 120s
   total timeout).
2. Move `content-session.py` and local media fixture seeding before the
   existing password-rotation restart so the `privacy-assets` plugin is loaded
   by that restart, then skip the redundant `tor_proxied` force-recreate at the
   start of the content-mode loop (keeping force-recreate for the mode
   transitions to `ask`, `off`, and `browser_native`).
3. Keep Chromium, Firefox, and WebKit serialized inside
   `tests/private_content_browser.py` (browser concurrency is dropped because
   of the baked-in canary port, module-global request/tunnel logs, and
   `relay_checks` server-side config-write races; Phase 4 overlaps `webapp-test`
   with other suites instead).

**Expected savings:** ~2-4 minutes per engine on `make webapp-test`.

### Phase 4: Parameterized `NETWORK_PREFIX` and bounded parallel suite runner

**Problem:** `tests/smoke.py:28` hardcodes `NETWORK_PREFIX=10.203` and
`GATEWAYS = ('10.203.80.1', ...)`, while `tests/webapp_smoke.py` and
`tests/onion_smoke.py` hardcode `10.203.85.2` / `10.203.87.x` and host ports
`19120` / `10000`. Because of those fixed constants, every suite must run
serially even on multi-core hosts with abundant RAM.

**Simplest design:**

- Keep `webapp-test` and `onion-test` serialized in Slot A on `10.203` with
  their existing host ports `19120` and `10000` (avoiding churn across 13
  browser scripts).
- Give `computer-use-test` and `browser-use-test` distinct
  `COMPOSE_PROJECT_NAME` values in `Makefile` (`private-hermes-computer-use-test`
  and `private-hermes-browser-use-test`).
- Read `NETWORK_PREFIX` from the environment (defaulting to `10.203`) in the
  port-free suites (`tests/smoke.py`, `tests/fixtures/browser-use.py`,
  `tests/storage_smoke.py`, `tests/plugins_smoke.py`,
  `tests/x402_treazury_smoke.py`, `tests/images-compose.yaml`, and
  `tests/images_check.py`), deriving gateway and service IPs from that prefix
  (leaving GRE inner address `10.204.80.2` constant).
- Provide a small bounded parallel runner (`tests/run_qualification.py`) with 3
  fixed slots on valid disjoint prefixes `10.203`, `10.205`, and `10.206`
  (never `10.204`, which is reserved for GRE inner addresses): Slot A for
  `webapp-test` and `onion-test`, Slot B for live-Tor and desktop suites
  (`test`, `computer-use-test`, `browser-use-test`, `x402_treazury-test`,
  `plugins-test`), and Slot C for offline suites (`storage-test`,
  `images-test`), running after `make test-build` with
  `SKIP_CHECK=1 SKIP_BUILD=1`.

**Expected savings:** ~40-55% reduction in remaining wall-clock time on
multi-core hosts (for example, overlapping `webapp-test`, `test` /
`computer-use-test`, and `onion-test` / `plugins-test` / `storage-test`).

### Phase 5: `project_mount_lifecycle.py` current-ref image reuse

**Problem:** `tests/project_mount_lifecycle.py --variant lean --prior-ref
a35b41c` builds both `a35b41c` and `HEAD` (6m 09s on Docker, 12m 55s on
Rootless Podman). When run as part of a full qualification pass, `HEAD` images
have already been built on the same engine.

**Simplest design:**

- Allow `project_mount_lifecycle.py` to accept an opt-in flag
  (`--reuse-current-images`) that sets `IMAGE_PREFIX` for the `HEAD` phase only
  (never `--prior-ref`) after verifying the `private-hermes-test` images exist
  on the selected engine, without modifying operator `scripts/stack.py`. Update
  `remove_storage_fixture` cleanup image selection in
  `project_mount_lifecycle.py` to respect `IMAGE_PREFIX`.

**Expected savings:** ~1.5-2.5 minutes on Docker and ~4-5 minutes on Rootless
Podman during full qualification.

## Review gates and engine coverage

- **Pre-implementation design review:** Required before Phase 1 to challenge
  `IMAGE_PREFIX` safety, offline-Tor scope in Phase 2, browser concurrency
  isolation in Phase 3, and whether Phase 4's parallelism introduces flake on
  Rootless Podman.
- **Intermediate review:** Required after Phase 2 if `compose.yaml` or
  `tests/smoke.py` network/Tor test contracts change materially.
- **Final combined review:** Required over the net diff before updating
  [docs/development.md](../development.md) and removing this plan.
- **Engine coverage:** Every phase must be validated on Native Linux Docker
  ARM64 and Rootless Podman ARM64 (`debvml`), plus macOS Docker Desktop ARM64
  for Phases 1-3 and 5.

## Gaps and authority limits

- Parallelizing live-Tor suites (`make test` alongside `make
  computer-use-test`) should be measured for Tor circuit contention before
  deciding whether live-Tor suites stay serialized in one slot while offline
  suites run in the other slots.
- This plan authorizes no pushes, merges, live Funnel enrollment, or changes to
  operator state.
