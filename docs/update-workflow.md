# Hermes update workflow

Use this workflow alongside
[derived Hermes build and patch maintenance](updates-and-plugins.md#derived-hermes-build-and-patch-maintenance)
and the [planning workflow](workflows/planning.md) when upgrading the pinned
Hermes Agent release.

## Review the upstream diff and build inputs

1. **Inspect the full revision range:** Record the wrapper's starting commit and
   the upstream commit range. Review the full upstream diff, including new HTTP
   routes, WebSocket handlers, and tool dispatch paths outside existing patch
   targets; a clean patch apply does not guarantee policy coverage for new code
   paths.
2. **Verify the official image contents:** Resolve the official image digest and
   inspect its source stamp, renderer receipt, and computed source hash. Check
   copied helpers, omitted test fixtures, and executor Python and browser pins
   against that same revision. Keep `reference_repos/` read-only; a checkout tag
   alone does not prove what shipped in the container image.
3. **Update user-facing version links and hardening summary:** Update the Hermes
   version in `README.md` and its stock Compose comparison link together.
   Inspect upstream's new `docker-compose.yml` and update `README.md`'s
   `Service hardening` section when upstream defaults change or when Private
   Hermes adds or retires security patches.
4. **Verify the build recipe:** Check upstream's WebApp and Ink TUI build
   recipes and hash-verified `pnpm` pin in a separate build stage before
   rebasing patches. Confirm every patched Python file, the rebuilt WebApp
   bundle (`apps/desktop/dist-webapp`), and the rebuilt Ink TUI bundles
   (`ui-tui/dist` and `hermes_cli/tui_dist`) reach the final runtime image.
5. **Trace trust boundaries:** Audit upstream changes against the stack's
   boundaries: SSH execution placement and firewall denials, Teep routing, early
   deployment-policy capture, tool registration and stale-tool dispatch, HTTP
   and WebSocket authentication, browser content headers, and configuration
   loading and migration. Check upstream's own guarantees before adding wrapper
   enforcement.
6. **Map hazards to focused tests:** Reuse existing test suites and add small
   behavioral fixtures for any uncovered route. Testing unrelated upstream
   features is outside this wrapper's scope.

## Rebuild the candidate patch for a new release

`stack-patches/<release>/*` refs on the `fork` remote
([mikeperry-tor/hermes-agent](https://github.com/mikeperry-tor/hermes-agent))
preserve each release's topic commits and combined replay so maintainers can
reproduce `0001-upstream-candidates.patch` even after active submission
branches (`fix/*` and `feat/*`) advance. The local working clone is
`upstream_work/hermes-agent/`; see
[packaged release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance).

When active upstream submission branches sit on a commit that is an ancestor of
the new official release, upgrade in two stages: target the new release commit
first to package and live-qualify the Private Hermes stack, then hop the
qualified branches onto latest `origin/main` when preparing upstream PRs. This
avoids rebasing across post-release `main` churn while qualifying a release and
lets any live-stack fixes land directly on the owning branches on `<release>`
before hopping to `origin/main`.

If active submission branches are not ancestors of `<release-commit>` (for
example, after hopping to `origin/main` ahead of a patch release or a separate
release branch), keep the `origin/main` submission branches untouched and
replay or cherry-pick the needed topics onto `<release-commit>` from
`stack-patches/<prev-release>/combined` or `backup/<prev-release>/*` to build
`stack-patches/<release>/combined`.

### Stage 1: Rebase onto the new release and package the stack

1. **Snapshot and scan overlaps:** Save local `backup/<prev-base>/*` refs for
   every active submission branch, prune stale worktrees, and confirm linear
   ancestry (`<prev-base> -> <release-commit> -> origin/main`). Inspect
   `<prev-base>..<release-commit>` for upstream changes that overlap or
   supersede any active topic, and check whether upstream changed Python test
   dependencies (`pyproject.toml` and `uv.lock`), bumped
   `devDependencies.typescript` in root `package.json`, or changed npm
   lockfiles used by the offline test images.
2. **Triage accumulated downstream patches and plan wave consolidation:** Before
   rebasing, review every `components/hermes/patches/00NN-*.patch` file added
   since the prior release:
   - **Synced wave hotfixes:** For patches already committed on an active wave
     branch (marked `Drop on next release upgrade; already in W<x>-<y> on
     origin/main`), plan to fold their trailing fixup commits into their owning
     logical commits during the rebase, preserving intentional subsystem commit
     boundaries and splittable tails (such as `W3-3`'s skills and cron commits).
     Never rewrite a branch that already has an open upstream PR on `fork`
     without explicit user authorization. Drop those standalone `00NN` patch
     files once `0001-upstream-candidates.patch` is re-exported.
   - **Standalone upstream candidates:** Check each standalone candidate patch
     against `<prev-base>..<release-commit>` and `origin/main` for overlaps or
     test-contract changes, then confirm with the operator which patches to
     promote into an existing wave or a new independent wave branch (splitting
     unrelated backend and frontend pieces when they target different upstream
     maintainers or test contracts) and which ones stay downstream.
   - **Wrapper-only and deferred patches:** Keep deployment-policy (`0002`-
     `0004`) and deferred content-privacy (`0008`-`0010`) patches downstream for
     rebasing during the stack upgrade.
3. **Rebase active topics and create promoted wave branches on the release
   commit:** Rebase each active submission branch that the new release still
   lacks onto the exact source commit shipped in the new official image (keeping
   shared prerequisite bases clean for dependent waves and folding planned
   trailing wave hotfixes into their owning logical commits). Create any newly
   promoted wave branches directly on `<release-commit>` with native upstream
   tests and submission drafts under `upstream_work/submissions/`. Use clean
   temporary worktrees under `upstream_work/worktrees/`. For any topic upstream
   has adopted, verify it with upstream's tests and our packaged checks, then
   drop that candidate branch and duplicate tests while keeping wrapper tests
   for configuration, isolation, ingress, and storage. Verify each retained or
   new branch with `scripts/check`, `git show --check`, and focused tests using
   [Offline Docker verification for upstream branches](#offline-docker-verification-for-upstream-branches).
4. **Build and review the combined release replay:** Merge the verified wave
   branches onto `<release-commit>` as `stack-patches/<release>/combined`
   (leaving individual `fix/*` and `feat/*` branches untouched), resolve shared
   paths using [Shared-path conflict rules](#shared-path-conflict-rules), and
   run `scripts/check` plus cross-topic Python, Desktop, and `ui-tui` tests.
   Run an independent review over the rebased and new branches and the combined
   replay before packaging.
5. **Pause for the stack upgrade, export the patch, and qualify:** Pause the
   upstream preparation plan per
   [planned pauses and multi-stage transitions](workflows/planning.md#planned-pauses-and-multi-stage-transitions),
   then execute the Private Hermes stack upgrade. Export
   `<release-commit>..stack-patches/<release>/combined` as
   `components/hermes/patches/0001-upstream-candidates.patch`. Exclude upstream
   Python and TUI tests (`tests/`, `ui-tui/src/__tests__/`), `website/`,
   `apps/docs/`, `contributors/`, `apps/desktop/electron/`, `scripts/`, and
   `cli-config.yaml.example`, while keeping renderer tests used by
   `make hermes-ui-test`. Drop the standalone `00NN` patch files whose changes
   are now exported in `0001-upstream-candidates.patch`. If upstream has adopted
   all candidate changes, remove `0001-upstream-candidates.patch` and its build
   input instead. Rebase remaining downstream deployment and privacy patches
   (`0002`+) and verify the full series against the packaged source. Before
   running cross-engine qualification, pause and ask the operator whether to run
   an optional independent review over all carried Hermes patches (active wave
   branches and remaining downstream patches) on `<release-commit>` for latent
   bugs and test coverage gaps, then run cross-engine qualification.
6. **Record provenance and keep live-stack fixes in sync:** Record the release
   commit, combined replay head, and patch SHA-256 in
   [packaged release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance),
   and push `stack-patches/<release>/combined` to `fork` when authorized. If
   live qualification surfaces a bug in a candidate topic, follow
   [Maintaining candidate fixes between upgrades](#maintaining-candidate-fixes-between-upgrades):
   commit the fix on the owning wave branch on `<release-commit>`, re-merge
   `stack-patches/<release>/combined` (never squash it), re-export
   `0001-upstream-candidates.patch`, and update the combined replay head and
   patch SHA-256 in provenance.

### Stage 2: Hop qualified branches onto `origin/main`

Run Stage 2 after the release stack passes cross-engine qualification. If
upstream PR submission is not immediate, Stage 2 can wait until right before
opening PRs so rapid `origin/main` refactors are absorbed once.

1. **Verify wave sync, snapshot, and fetch `origin/main`.** Confirm every
   wave head is an ancestor of `stack-patches/<release>/combined`. Account for
   merge resolutions and verify tree parity for any earlier commits retained
   after a wave squash. Keep all candidate fixes on their owning branches,
   including any shipped in separate `00NN-*.patch` files. Save `backup/<release>/*`
   refs for all active submission branches, fetch latest `origin/main`, and
   scan `<release-commit>..origin/main` for package moves, file renames, or
   newly adopted topics.
2. **Transition checkpoints, rebase, and clean commit history:** Transition
   per-branch checkpoints in the upstream preparation plan per
   [planned pauses and multi-stage transitions](workflows/planning.md#planned-pauses-and-multi-stage-transitions),
   and rebase all active wave branches from `<release-commit>` onto
   `origin/main` in wave dependency order. As each wave branch is rebased (and
   before rebasing dependent waves onto it), fold any accumulated small fixup
   commits into their owning logical commits so every wave branch presents a
   clean, coherent commit sequence for upstream review without a trailing pile
   of incremental fixes (preserving intentional subsystem commit boundaries
   across multi-commit branches and splittable tails). Perform history cleanup
   before opening upstream PRs; never rewrite or force-push a branch that
   already has an open PR on `fork` without explicit user authorization. Verify
   each branch plus a temporary combined merge with `scripts/check`,
   `git show --check`, and focused offline Docker tests (saving logs under a
   separate `main/` evidence subdirectory so `<release>` logs stay intact).
3. **Refresh drafts, docs, and run final review:** Update base and branch SHAs,
   commit counts, and diffstats in `upstream_work/submissions/W*.md`, the
   upstream preparation plan, and wrapper docs (`docs/development.md` and
   `docs/updates-and-plugins.md`). Run a fresh independent review over the
   rebased branches, drafts, and doc edits, keeping active submission branches
   intact for open PRs.

### Maintaining candidate fixes between upgrades

Never hand-edit `components/hermes/patches/0001-upstream-candidates.patch`,
never squash `stack-patches/<release>/combined`, and never leave a
candidate-topic fix only on `stack-patches/<release>/combined`. Keep the
running stack and the upstream wave branches in sync in the same task:

1. **Between Stage 1 and Stage 2 (wave branches are still on `<release>`):**
   Commit any fix to an active candidate topic directly on the owning wave
   branch (`fix/*` or `feat/*`) on `<release>` with upstream tests and
   `scripts/check`. Re-merge `stack-patches/<release>/combined` from the wave
   branches, re-export `0001-upstream-candidates.patch`, and update the combined
   replay head and patch SHA-256 in
   [packaged release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance).
2. **After Stage 2 (wave branches are on `origin/main`, stack is on `<release>`):**
   Commit the fix on the owning `origin/main` wave branch in the same task so
   upstream PRs stay current. For the running `<release>` stack, keep
   `0001-upstream-candidates.patch` frozen and ship the hotfix as a narrow
   numbered patch `components/hermes/patches/00NN-<topic>.patch` applied after
   existing patches, recorded in the
   [downstream responsibility inventory](updates-and-plugins.md#downstream-responsibility-inventory)
   with removal condition `Drop on next release upgrade; already in W<x>-<y> on origin/main`.
3. **New standalone upstream candidates (outside active waves):**
   Ship as a narrow numbered patch `components/hermes/patches/00NN-<topic>.patch`,
   document its purpose, validation, and removal condition in the
   [downstream responsibility inventory](updates-and-plugins.md#downstream-responsibility-inventory),
   and list it under `#### Open findings and next action` in
   [hermes-upstream-prep.md](plans/hermes-upstream-prep.md) until promoted to a
   wave branch or dropped.

### Test ownership for upstream candidates

Split tests for upstream-candidate Hermes changes between upstream suites and
Private Hermes checks rather than duplicating unit coverage across both:

- **Upstream behavior and edge cases:** Put behavioral and regression tests in
  upstream `pytest` or `vitest` suites. For active wave topics, commit those
  tests on the owning wave branch in `upstream_work/hermes-agent/` (and keep
  them out of `0001-upstream-candidates.patch`). For standalone
  `components/hermes/patches/00NN-<topic>.patch` candidates, carry focused
  upstream `tests/` files directly in the patch (they apply in the disposable
  `webapp-build` stage and are omitted from the final runtime image). Verify
  them alongside `scripts/check` using
  [Offline Docker verification for upstream branches](#offline-docker-verification-for-upstream-branches).
- **Built-image and wrapper integration:** Keep Private Hermes `tests/`
  (`tests/hermes_build.py`, `make test`, `make webapp-test`, and related
  suites) focused on what upstream tests cannot prove: that patches apply and
  reach the final built runtime image (a minimal smoke check against copied
  runtime modules or rebuilt frontend bundles), and that Private Hermes's
  Compose configuration, managed policy, mounts, and network or browser
  boundaries connect to the patched behavior.

### Shared-path conflict rules

Apply these rules across both release rebases and combined merges:

- `website/docs/user-guide/managed-scope.md`: preserve strict-reader and
  configuration documentation from all active waves (`W3-1`, `W3-2`, and
  `W3-3`).
- `tools/browser_use_cli.py` (or its relocated module path after upstream
  package moves): preserve both `W3-1` executor routing and `W2-3`
  `tool_refusal` checks.
- `tools/mcp_tool_agent.py` (or its relocated path under `tools/mcp/`):
  preserve native `_refresh_name_dependent_defs` and `W2-3`'s managed
  `permitted` filter.
- `apps/shared/src/gateway-contract.{generated.ts,openrpc.json}` and
  `tests/hermes_cli/serve_handler_ledger.json`: always regenerate with
  `scripts/gen_gateway_contracts.py` and `scripts/gen_serve_handler_ledger.py`
  inside Docker rather than hand-editing merge conflicts.

## Offline Docker verification for upstream branches

Run upstream native checks in temporary container checkouts (`--network none`
and `--init`) with read-only host mounts so host worktrees and host `~/.hermes`
are never mutated. Python, `scripts/check`, and contract-generation containers
run as UID `10000:10000` with `--tmpfs /workspace:ro,mode=000` so the
container's stale `/workspace` directory cannot trigger false failures in
`test_web_server_fs_session_workspace.py`. Desktop and `ui-tui` containers
mount `/src:ro` and overwrite container-local copies inside `/opt/hermes`.

### Python tests and `scripts/check`

Image `private-hermes-executor-access-native-tests:local` provides the Python
test venv at `/opt/executor-access-test-env/bin/python` and cached TypeScript
`6.0.3` at `/opt/hermes/node_modules/typescript`.

```bash
set -o pipefail
mkdir -p upstream_work/wave-rebase-evidence/<SUBDIR>
docker run --rm --init --entrypoint "" --user 10000:10000 --network none \
  --tmpfs /workspace:ro,mode=000 \
  -v "$(pwd)/upstream_work/hermes-agent:/src-repo:ro" \
  -e HOME=/tmp/home -e HERMES_HOME=/tmp/hermes-home \
  -e HERMES_PYTHON=/opt/executor-access-test-env/bin/python \
  -e PATH=/opt/executor-access-test-env/bin:/usr/local/bin:/usr/bin:/bin \
  private-hermes-executor-access-native-tests:local \
  sh -c '
    mkdir -p /tmp/home/.cache/hermes-code-health/typescript-6.0.3/node_modules /tmp/hermes-home /tmp/work &&
    ln -s /opt/hermes/node_modules/typescript /tmp/home/.cache/hermes-code-health/typescript-6.0.3/node_modules/typescript &&
    git clone -q --no-checkout /src-repo /tmp/work &&
    cd /tmp/work &&
    git checkout -q "<TARGET_SHA>" &&
    python3 scripts/check --base "<BASE_SHA>" &&
    scripts/run_tests.sh <TEST_PATHS...>
  ' 2>&1 | tee "upstream_work/wave-rebase-evidence/<SUBDIR>/<NAME>.log"
```

- **TypeScript pin:** `scripts/code_health/ts_measure.py` reads
  `devDependencies.typescript` from root `package.json`. If upstream bumps that
  version, update the `typescript-<version>` cache directory name above (or
  rebuild the offline test image if a newer compiler is required).
- **Container-specific results:** Compare unexpected failures, including file
  mode assertions in `tests/cron/test_file_permissions.py`, against the
  unmodified target base in the same container before treating them as
  regressions. Windows-only tests skip on Linux.

### Regenerating OpenRPC contracts and serve-handler ledger

Whenever `tui_gateway/contracts/` or `hermes_cli/web_routers/` changes (`W3-2`,
`W3-3`, or a combined merge), regenerate the tracked artifacts inside Docker
and copy only the generated files back into the worktree. Grant write access on
the temporary output directory so UID `10000` can write on both macOS Docker
Desktop and native Linux Docker:

```sh
OUT_DIR="$(mktemp -d)"
chmod 777 "$OUT_DIR"
docker run --rm --init --entrypoint "" --user 10000:10000 --network none \
  -v "<WORKTREE_ABS_PATH>:/work:ro" \
  -v "$OUT_DIR:/out" \
  -e HOME=/tmp/home -e HERMES_HOME=/tmp/hermes-home \
  -e PATH=/opt/executor-access-test-env/bin:/usr/local/bin:/usr/bin:/bin \
  private-hermes-executor-access-native-tests:local \
  sh -c '
    mkdir -p /tmp/home /tmp/hermes-home /tmp/src /out/gen &&
    cp -a /work/. /tmp/src/ && rm -f /tmp/src/.git &&
    cd /tmp/src &&
    python3 scripts/gen_gateway_contracts.py &&
    python3 scripts/gen_serve_handler_ledger.py &&
    cp apps/shared/src/gateway-contract.generated.ts /out/gen/ &&
    cp apps/shared/src/gateway-contract.openrpc.json /out/gen/ &&
    cp tests/hermes_cli/serve_handler_ledger.json /out/gen/
  '
# Copy files from "$OUT_DIR/gen/" into "<WORKTREE_ABS_PATH>", then remove "$OUT_DIR".
```

### Desktop and TUI TypeScript and Vitest

Image `private-hermes-webapp-build:qualification` (built by `make hermes-ui-test`
from the `webapp-build` target of `components/hermes/Dockerfile`) holds frozen
`node_modules` for `apps/desktop` (under
`/opt/hermes/.build/webapp-workspace/apps/desktop`) and `ui-tui` (under
`/opt/hermes/ui-tui`). Replace `apps/shared/src`, `apps/shared/package.json`,
`apps/desktop/src`, and `ui-tui/src` cleanly inside a temporary
`--network none` container before running `tsc --noEmit` and `vitest`:

```sh
docker run --rm --init --entrypoint "" --network none \
  -v "<WORKTREE_ABS_PATH>:/src:ro" \
  private-hermes-webapp-build:qualification \
  sh -c '
    rm -rf /opt/hermes/.build/webapp-workspace/apps/shared/src /opt/hermes/.build/webapp-workspace/apps/desktop/src &&
    cp -a /src/apps/shared/src /opt/hermes/.build/webapp-workspace/apps/shared/src &&
    cp /src/apps/shared/package.json /opt/hermes/.build/webapp-workspace/apps/shared/package.json &&
    cp -a /src/apps/desktop/src /opt/hermes/.build/webapp-workspace/apps/desktop/src &&
    cd /opt/hermes/.build/webapp-workspace &&
    mkdir -p scripts tests/fixtures hermes_cli/observability apps/bootstrap-installer &&
    cp /src/scripts/vitest-worker-slots.* /src/scripts/worker_slots.py scripts/ &&
    cp -a /src/hermes_cli/observability/schemas hermes_cli/observability/ &&
    cp -a /src/apps/bootstrap-installer/src apps/bootstrap-installer/ &&
    ln -s ../desktop/node_modules apps/bootstrap-installer/node_modules &&
    export HERMES_PYTHON=/opt/hermes/.venv/bin/python &&
    cp /src/tests/fixtures/session-resume-active-turn.json /opt/hermes/.build/webapp-workspace/tests/fixtures/ &&
    cd /opt/hermes/.build/webapp-workspace/apps/desktop &&
    node --max-old-space-size=4096 node_modules/typescript/bin/tsc -p tsconfig.json --noEmit &&
    node node_modules/vitest/vitest.mjs run --project ui --project ui-node <DESKTOP_TEST_PATHS...>
  '
```

For branches that touch `apps/desktop/electron/` (such as `W1-4`'s
`apps/desktop/electron/ssh-connection.test.ts`), also replace
`/opt/hermes/.build/webapp-workspace/apps/desktop/electron` from
`/src/apps/desktop/electron` and run Vitest with `--project electron` (or omit
both project filters to include the UI, Node, and Electron tests).

For `ui-tui`:

```sh
docker run --rm --init --entrypoint "" --network none \
  -v "<WORKTREE_ABS_PATH>:/src:ro" \
  private-hermes-webapp-build:qualification \
  sh -c '
    rm -rf /opt/hermes/apps/shared/src /opt/hermes/ui-tui/src &&
    cp -a /src/apps/shared/src /opt/hermes/apps/shared/src &&
    cp /src/apps/shared/package.json /opt/hermes/apps/shared/package.json &&
    cp -a /src/ui-tui/src /opt/hermes/ui-tui/src &&
    mkdir -p /opt/hermes/scripts &&
    cp /src/scripts/vitest-worker-slots.* /src/scripts/worker_slots.py /opt/hermes/scripts/ &&
    export HERMES_PYTHON=/opt/hermes/.venv/bin/python &&
    pnpm --dir /opt/hermes/ui-tui/packages/hermes-ink run build &&
    cd /opt/hermes/ui-tui &&
    /opt/hermes/node_modules/.bin/tsc -p tsconfig.json --noEmit &&
    /opt/hermes/.build/webapp-workspace/apps/desktop/node_modules/.bin/vitest run <TUI_TEST_PATHS...>
  '
```

If upstream adds npm dependencies to `apps/desktop`, `apps/shared`, or `ui-tui`
that are absent from `private-hermes-webapp-build:qualification`, rebuild that
image from the updated lockfile (`make hermes-ui-test` or `--target webapp-build`
of `components/hermes/Dockerfile`) before running UI tests.

## Qualification and regression checklist

### Frontend, routes, and dispatch

Any issue affecting Private Hermes's security or privacy properties is in scope
for these audits, even if it was introduced in an earlier upstream release and
missed during a prior upgrade; do not exclude findings merely because they
predate the current release diff.

- Build the WebApp and Ink TUI bundles with upstream's frozen lockfile and
  hash-verified `pnpm` pin in a separate build stage. The runtime image may
  omit `pnpm` (its missing-binary warning is advisory), while dependency or
  build errors must fail the build. Qualify Python plugin environment setup
  separately from frontend tooling.
- Audit saved-gateway HTTP and WebSocket relays, inline `browser_vault`
  dispatch, peer routes, and backup-transfer routes in addition to patched
  files. Verify authentication, exact host and origin checks, response headers,
  and refusal of unauthorized or invalid requests without state mutation. Test
  unconfigured-provider refusal directly rather than enabling a provider or
  widening grants to exercise a route.
- Audit browser containment across `apps/desktop/`, `hermes_cli/dashboard_auth/`,
  `hermes_cli/web_routers/`, `hermes_cli/webapp*.py`, and
  `hermes_cli/web_server*.py` (including both the release diff and existing
  code paths). Scan for HTML resource hints that bypass CSP
  (`rel="preconnect"`, `rel="dns-prefetch"`, `rel="prefetch"`,
  `rel="prerender"`, external `rel="modulepreload"`, and
  `<meta http-equiv="refresh">`) and for external URLs in HTML templates, CSS
  `@import` or `url()`, theme font loaders, `navigator.sendBeacon`, `WebSocket`,
  `EventSource`, and `window.open`. Also audit `HTMLResponse`, `FileResponse`,
  `Link`, and `Refresh` producers, as well as pre-auth routes (especially under
  `native_auth` paths in `components/hermes/browser_policy.py`), and confirm
  `tests/hermes_build.py` trusted-HTML and compiled-CSS checks plus
  cross-browser tunnel checks in `make webapp-test` pass without external
  connections.
- Audit upstream tools across `tools/`, `toolsets.py`, and `plugins/` (both
  newly added or renamed tools and existing registered tools) to confirm
  whether each runs in the SSH executor, respects `WEBAPP_EXTERNAL_CONTENT`, or
  belongs in `tools.disabled` in `components/hermes/managed_policy.py`. Confirm
  `tests/hermes_build.py` verifies that every denied tool name in
  `managed_policy.py` still matches a registered upstream tool and toolset
  entry.
- Audit subprocess invocations (`subprocess`, `create_subprocess`), host
  workspace file writes, and outbound telemetry, analytics, or update-check
  endpoints across `hermes_cli/`, `gateway/`, `cron/`, `agent/`, and
  `tui_gateway/`. Confirm host-side commands touch only Hermes profile state
  (routing workspace operations to the SSH executor) and that telemetry and
  automatic update-apply paths remain disabled by default.
- Audit tool file-location handling, prompts, tool schemas, and bundled skills
  across `tools/`, `agent/`, `skills/`, and `plugins/` for both
  `COMPUTER_USE_ENABLED=true` and `COMPUTER_USE_ENABLED=false` under managed
  SSH isolation:
  - Trace every path produced on one side of the Hermes and SSH executor
    boundary and consumed on the other (including active-profile media caches,
    screenshots, browser captures, large tool-result spillovers, and
    `execute_code` or file tool paths). Confirm that host-only paths (such as
    `/opt/data/...` or host `/tmp/...`) do not leak into executor-side
    instructions or tool outputs, that media inspection routes through
    `tools/image_source.py` (`read_managed_media_path`), and that executor-side
    cache mirrors remain upload-only (`upload_only_remote_roots` in
    `terminal_backends/ssh.py` and `terminal_backends/file_sync.py`).
  - Review `agent/prompt_builder.py`, tool descriptions and parameter schemas
    under `tools/`, and bundled skills under `skills/` (including
    `computer-use` and `dogfood`) for single-filesystem assumptions, host
    OS or non-Linux platform claims (`HERMES_ENVIRONMENT_HINT` and
    `desktop_platform_hint()`), references to disabled tools, or instructions
    that conflict with WebApp content containment (such as asking the model to
    render raw HTML). Confirm that any patched or newly added skills reach the
    runtime image via `components/hermes/Dockerfile`.
- Preserve ARM64 Chromium discovery, no-follow named-tab marker writes, and
  upstream's restricted-client CDN consumer. Per-hop CDN redirect checks do not
  replace bounded raster retrieval, IP pinning, TLS and credential isolation, or
  origin consent.

### Images, SSH files, and state migrations

- **Image Save and Copy:** Test menu dispatch, cancellation, one-time `ask`
  approval, `off` refusal, original and extensionless filenames, saved-gateway
  behavior, and proxy failure without direct browser fallback, plus CORS and
  size behavior in `browser_native`. (A controlled clipboard sink verifies bytes
  and request placement, not OS clipboard permissions or Electron.)
- **SSH file error classification:** Verify `ENOENT` and HTTP 404 for missing
  files and missing parent directories alongside regular files, directories,
  symlinks, and sensitive paths. GNU `realpath` can succeed on a missing final
  path component, so check the exact status code rather than accepting any
  error.
- **Populated profile upgrades:** Upgrade a populated profile from the prior
  official Hermes release (not just an empty profile) and load it twice. Verify
  settings, transcripts, identities, and `.env`, auth, and plugin files survive
  schema migration. Check upstream defaults (such as `agent.clarify_timeout` in
  [tool discovery default](configuration.md#tool-discovery-default)) against
  documented configuration behavior rather than assuming prior defaults held.
- **Build inputs:** Recheck the Python lockfile, executor browser harness,
  screenshot helper, `tests/fixtures/session-resume-active-turn.json`, `pnpm`
  pin, and stock Compose comparison against the new source before reusing older
  test results.

### Evidence discipline

- Rebuild every image used by a test fixture so stale local tags cannot hide
  changes. Keep build failures, service readiness failures, and application
  failures distinct.
- Serialize tests that share fixed subnets or host ports, using isolated test
  projects and dummy credentials. Test both allowed and forbidden paths, plus
  dependency outage and recovery; source inspection alone does not qualify
  isolation.
- When reusing passed evidence across partial reruns, preserve fixture
  prerequisites (for example, screenshot and download checks depend on artifacts
  from earlier browser steps) and note any skipped phases.
- Record the tested source commit, passing checks, and platform or live-service
  limits in
  [packaged Hermes qualification](development.md#packaged-hermes-qualification).
  Keep execution chronology and phase logs in the upgrade plan, not appended to
  maintained guides, and keep private logs out of Git.
