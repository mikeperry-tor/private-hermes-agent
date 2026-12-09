# Hermes Upstream Preparation Plan

## Objective and status

Prepare the Private Hermes upstream candidate topics in
`upstream_work/hermes-agent/` for clean submission to
`NousResearch/hermes-agent` (`origin`) under author identity
`Mike Perry <mikeperry-git@untrusted.systems>`, while keeping release-pinned
`stack-patches/<release>/combined` replays aligned with packaged Private Hermes
upgrades.

- **Plan path:** `docs/plans/hermes-upstream-prep.md`
- **Wrapper branch and starting commit:** `hermes-v1.0` at `fdd0046`
- **Current status:** Stage 1 Phase 0 is complete for `v0.23.5 -> v1.0.0`
  (`2e0157dd930767521e3f9ed1a7f61a7b59a0576d`, 8,743 commits; `v0.23.6` at
  `a6d60eda2` is skipped as a packaged release and kept available as a
  temporary git stepping stone for shim-heavy waves). Paused at the Phase 0
  gate before rebasing any wave branches. All 11 `v0.23.5` heads are preserved
  under `backup/v0.23.5/*`, alongside `backup/04be1bc06/*`,
  `backup/88a1c1f4b/*`, `backup/v0.23.4/*`, `stack-patches/v0.23.5/combined`
  (`5e66fe393`), `stack-patches/v0.23.4/combined`
  (`1cdcf6a54338c0f02b2a09f280a688ff20ad5ad7`), and the `v0.23.3` release
  replay (`1d3dec980055f3bbffaa15e5eabf7a998520d962`).
- **Two-stage `v1.0.0` strategy:** Follow
  [Rebuild the candidate patch for a new release](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
  and
  [planned pauses and multi-stage transitions](../planning-workflow.md#planned-pauses-and-multi-stage-transitions):
  - **Stage 1 (`v0.23.5` `a428f5344` -> `v1.0.0` `2e0157dd930767521e3f9ed1a7f61a7b59a0576d`,
    8,743 commits):** Rebase the 11 active wave branches onto `v1.0.0` (using
    `v0.23.6` `a6d60eda2` only as a temporary git stepping stone for individual
    branches hit heavily by `v0.23.6`'s shim-backed package reorganization),
    build and review `stack-patches/v1.0.0/combined`, then pause this plan to
    execute the Private Hermes `v1.0.0` stack upgrade, full-scope security and
    privacy audits, and cross-engine qualification under
    [docs/update-workflow.md](../update-workflow.md).
  - **Stage 2 (`v1.0.0` `2e0157dd9` -> `origin/main`, currently `0b92776a3d`,
    593 commits):** Hold Stage 2 until Stage 1 packaging, full-scope security
    and privacy audits, and cross-engine qualification complete and the
    operator confirms Stage 2 timing. Then verify wave sync, hop `W1-1` through
    `W3-3` onto latest `origin/main`, and fold any accumulated small fixup
    commits into their owning logical commits so each branch stays clean for
    upstream review.
- **Wave structure:** 3 waves (11 active PRs and 1 deferred design) using
  wave-numbered drafts (`W1-*.md`, `W2-*.md`, `W3-*.md`, `deferred-*.md`). Each
  security and isolation boundary stays whole in a single PR with clean,
  sequential commits so component maintainers can review their range or split
  off a tail cleanly if requested.
- **Engine and qualification scope:** Upstream native branch verification runs
  in offline Linux ARM64 Docker containers (`--network none`, with UID 10000
  for Python, `scripts/check`, and contract-generation runs and `/src:ro` for
  Desktop and `ui-tui` runs) using
  [Offline Docker verification for upstream branches](../update-workflow.md#offline-docker-verification-for-upstream-branches).
  Packaged Private Hermes cross-engine runtime qualification on macOS Docker
  Desktop ARM64, native Linux Docker (`ssh debvml`), and rootless Podman
  (`ssh debvml`) runs during the Pause between Stage 1 and Stage 2.
- **Hard constraints:**
  - Never weaken isolation boundaries, fail-closed checks, or existing wrapper
    security contracts (`AGENTS.md`).
  - Keep wrapper-only deployment settings in Private Hermes; keep upstream
    changes generic and independent of Private Hermes paths.
  - Do not push to `origin`, open GitHub PRs, or force-push `fork` without
    explicit user authorization.
  - Keep `reference_repos/` read-only. Never store secrets or live credentials
    in branches, drafts, or evidence logs.
  - Every modified branch must pass `scripts/check` (0 blocking findings),
    `git show --check` on every commit, Conventional Commits (80-column wrap,
    two-paragraph past-then-present body for substantial changes), and offline
    Docker native tests (`--network none`, UID 10000 for Python and
    `scripts/check`).

## Agent handoff protocol

If an agent stops mid-plan (for example, due to usage limits), the next agent
must:

1. Read the [Execution checkpoints](#execution-checkpoints) table below and run
   `git -C upstream_work/hermes-agent for-each-ref --format='%(refname:short) %(objectname:short) %(subject)' refs/heads/fix/ refs/heads/feat/`
   along with `ls upstream_work/submissions/`.
2. Never redo branches already marked `Done` against the row's current
   `Target base` with matching SHAs and saved logs under
   `upstream_work/wave-rebase-evidence/`. Use
   [Offline Docker verification for upstream branches](../update-workflow.md#offline-docker-verification-for-upstream-branches)
   and [Section 3](#3-per-branch-verification-targets) for all `scripts/check`,
   Python, OpenRPC, Desktop, and TUI checks.
3. Update the checkpoint table in place (do not append dated progress
   narratives), prune resolved bullets from
   `#### Open findings and next action`, and commit the plan update at phase or
   milestone boundaries (or as a single handoff commit when pausing mid-phase).

### Execution checkpoints

Update this table in place as each phase and branch completes.

| Phase or item | Target branch | Target base | Commit or ref | Validation (`scripts/check` and Docker tests) | Draft | Review | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Phase 0: Pre-flight, `backup/v0.23.5/*`, image verification, and overlap scan | `v1.0.0` (`2e0157dd9`) | `v1.0.0` (`2e0157dd9`) | `2e0157dd9` (`a428f5344 -> a6d60eda2 -> 2e0157dd9 -> 0b92776a3d`) | 11 `backup/v0.23.5/*` refs saved; official `v1.0.0` digest (`sha256:0e964bd756f0`), source commit (`2e0157dd9`, `dirty: false`), and renderer hash (`72372e272567`) verified; no `v1.0.0-desktop` sandbox tag (only weekly `desktop` and `v0.23.6-desktop`); 1 `W1-2` commit superseded (`7f781074e8` -> `09d1125bd1`); 0 downstream patches adopted; both offline Docker test images require rebuild | n/a | n/a | Done |
| `W1-1` Managed config | `fix/managed-config` | `2e0157dd9` (`v1.0.0`) | `7b8efdc04` (`v0.23.5`; 2 commits) | Pending | `W1-1-managed-config.md` | Pending | Pending |
| `W1-2` SSH workspace fixes | `fix/ssh-workspace` | `2e0157dd9` (`v1.0.0`) | `da4f1b9f5` (`v0.23.5`; 7 commits) | Pending | `W1-2-ssh-workspace-fixes.md` | Pending | Pending |
| `W1-3` Desktop and browser fixes | `fix/executor-desktop-browser` | `2e0157dd9` (`v1.0.0`) | `027b4ee52` (`v0.23.5`; 3 commits) | Pending | `W1-3-executor-desktop-browser-fixes.md` | Pending | Pending |
| `W1-4` Literal SSH and OSC 7 `cwd` | `fix/terminal-ssh-cwd` | `2e0157dd9` (`v1.0.0`) | `99d2d45e9` (`v0.23.5`; 1 commit) | Pending | `W1-4-terminal-ssh-cwd.md` | Pending | Pending |
| `W1-5` Speech output placement | `fix/tts-output-placement` | `2e0157dd9` (`v1.0.0`) | `149480824` (`v0.23.5`; 1 commit) | Pending | `W1-5-tts-output-placement.md` | Pending | Pending |
| `W2-1` Explicit SSH client config | `feat/ssh-client-config` | Rebased `W1-1` | `aa586c24f` (`v0.23.5`; 1 commit) | Pending | `W2-1-ssh-client-config.md` | Pending | Pending |
| `W2-2` URL reference opt-out | `feat/url-reference-fetching` | Rebased `W1-1` | `aec9645c7` (`v0.23.5`; 1 commit) | Pending | `W2-2-url-reference-fetching.md` | Pending | Pending |
| `W2-3` Managed tool denials | `feat/managed-tool-denials` | Rebased `W1-1` | `e9261ae44` (`v0.23.5`; 6 commits) | Pending | `W2-3-managed-tool-denials.md` | Pending | Pending |
| `W3-1` Executor desktop and browser | `feat/executor-desktop-placement` | Rebased `W2-1` and `W1-3` | `9c2c43dd2` (`v0.23.5`; 4 commits) | Pending | `W3-1-executor-desktop-placement.md` | Pending | Pending |
| `W3-2` Operator shells and terminals | `feat/webapp-executor-terminals` | Rebased `W1-1` and `W1-4` | `fab702f44` (`v0.23.5`; 6 commits) | Pending | `W3-2-webapp-executor-terminals.md` | Pending | Pending |
| `W3-3` Managed SSH isolation (workspaces, skills, and cron) | `feat/ssh-executor-isolation` | Rebased `W1-1`, `W1-2`, and `W2-1` | `cdf4ca078` (`v0.23.5`; 10 commits) | Pending | `W3-3-ssh-executor-isolation.md` | Pending | Pending |
| Phase 2: Combined `v1.0.0` replay, `stack-patches/v1.0.0/combined`, and review | `stack-patches/v1.0.0/combined` | `2e0157dd9` (`v1.0.0`) | Pending | Pending | n/a | Pending | Pending |
| Pause: Private Hermes `v1.0.0` stack upgrade and cross-engine qualification | `0001-upstream-candidates.patch` and wrapper pin | `2e0157dd9` (`v1.0.0`) | Pending | Pending | n/a | Pending | Pending |
| Phase 3: Verify wave sync, clean history, and hop `W1-1` through `W3-3` onto `origin/main` | `W1-1` through `W3-3` plus combined check | `origin/main` (TBD) | Pending | Pending | Pending refresh | Pending | Pending |

#### Open findings and next action

- **Next action:** Review the Phase 0 scan and confirm proceeding to rebuild
  both offline Docker test images and start Stage 1 Phase 1 rebases onto
  `v1.0.0` (`2e0157dd9`).
- **Offline Docker test images to rebuild before Phase 1 checks:**
  - `private-hermes-executor-access-native-tests:local`: `scripts/check` now
    runs `ty-gate` (`scripts/ci/lint_baseline.py ty-gate`) as a blocking diff
    guard, and `pyproject.toml` bumped `ty` from `0.0.89` to `1.1.0` and added
    `qrcode==7.4.2` to core dependencies (`defusedxml==0.7.1`,
    `aiohttp==3.14.5`, and `ruff==0.15.22` are already present).
  - `private-hermes-webapp-build:qualification`: `pnpm-lock.yaml` and
    `apps/desktop/package.json` added `pixelarticons@2.4.2`, bumped
    `dompurify` (`3.5.0`), `react-router` (`8.5.2`), and `ws` (`8.23.0`),
    added the `--project ui-node` Vitest project, and switched lint and
    typecheck scripts to `oxlint`, `oxfmt`, and `tsrs` (root
    `devDependencies.typescript` remains `6.0.3`).
- **Wave rebase findings (`a428f5344..2e0157dd9`):**
  - Nearly all wave file moves occurred in `v0.23.5 -> v0.23.6` (`a6d60eda2`)
    with 34-line compatibility shims left at old paths (`terminal_backends/`,
    `bots/`, `browser/`, `approval/`, `tools/{schemas,calls,context,results,toolsets,deferral}.py`,
    `agent/tool_snapshot.py`, `agent/subagents/`, `hermes_cli/working_diff.py`).
    Use `v0.23.6` (`a6d60eda2`) as a temporary git stepping stone for
    `W1-1`, `W1-3`, `W2-1`, `W2-3`, `W3-1`, and `W3-3` (optional for `W1-2`
    and `W3-2`; direct to `v1.0.0` for `W1-4`, `W1-5`, and `W2-2`).
  - `W1-2` commit `7f781074e8` (`ENOENT` for missing GNU `realpath` targets) is
    superseded by upstream `09d1125bd1` and can be dropped.
  - Reconcile semantic upstream additions during rebase: `W1-1` strict managed
    YAML (`cdf7f4ca5f`, `1fecc797a6`) and `_LAUNCH_ENVIRON` (`73e9777cbf`);
    `W1-3` and `W2-3` `device="user"` desktop paths (`6495b585e3`) and
    parked-MCP toolset revival (`aff536c213`); `W3-1` `unshare(CLONE_NEWUSER)`
    sandbox-bypass probe (`74a19c5eac`, `678ac6ee32`) in `browser/launcher.py`;
    `W3-2` `tui_gateway/ws.py` lane extraction and `webapp_relay_proxy.py`
    Cloud auth; `W3-3` `/api/fs/stat`, File Browser rename, and worktree
    rebuild paths.
- **Downstream patches (`0002`-`0013`) and wrapper Dockerfile:**
  - Upstream adopted none of `0002`-`0013`. Update `components/hermes/Dockerfile`
    to `COPY --from=webapp-build` the new top-level packages (`approval/`,
    `bots/`, `browser/`, `terminal_backends/`, plus `speech/` or `utils/` if
    touched after rebase).
  - Retarget moved files in `0002` (`terminal_backends/workspace_paths.py`),
    `0003` (`bots/desktop/*` and `browser.session_cdp` / `browser.session_cloud`
    imports), `0011` (`tools/mcp/transport.py`), `0012` (`tools/mcp/manager.py`),
    and `0013` (`tools/mcp/{handlers,policy,schema}.py` and `tools.results`).
  - Reconcile `0009` against `_GATE_PUBLIC_ICONS` -> `_GATE_PUBLIC_FILES` in
    `hermes_cli/dashboard_auth/middleware.py` and audit
    `has_plugin_activation_token(request)` plus `scripts/build/webapp.mjs`'s
    new `preloadMainBundle()` plugin. Reconcile 14 conflicting files in `0010`
    and audit 6 new media components in `apps/desktop/src/`.
- **Standalone downstream candidate held back from Waves 1-3:**
  `components/hermes/patches/0013-mcp-unwrap-result.patch` (unwrapping plain
  model-facing MCP `tools/call` results, out-of-band MCP handler error tracking,
  disabling prose and shape failure heuristics for MCP tools, and pretty-printing
  JSON lines inside multi-block or `<untrusted_tool_result>` outputs in WebApp
  Technical mode) stays as a standalone downstream patch so stack users can
  exercise it before deciding on an upstream PR. If upstreamed later, target
  `tools/mcp/{handlers,policy,schema}.py` and `tools.results` and update
  upstream `tests/tools/test_mcp_structured_content.py` (which asserts the
  `{"result": ...}` wrapper on `native_images=True` handlers).

## 1. Branches to submit

The working clone is `upstream_work/hermes-agent/`, the fork remote is `fork`
(`git@github.com:mikeperry-tor/hermes-agent.git`), and submission drafts live
under `upstream_work/submissions/`.

Wave 1 contains independent `main`-based fixes and the managed-config
foundation. Wave 2 contains standalone controls built on `W1-1` that operate on
existing Hermes features immediately without requiring Wave 3. Wave 3 contains
the three complete executor-isolation boundaries, each introducing its own
configuration keys alongside all consumers that enforce them.

| ID | Draft (`upstream_work/submissions/`) | Local branch | Current head (`v0.23.5` base) | Review base | Current scope (`base..HEAD`) | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `W1-1` | `W1-1-managed-config.md` | `fix/managed-config` | `7b8efdc046e4e839cd3cd8bae9397b84ca116330` | `v0.23.5` (`a428f5344`) | 2 commits, 19 files (+684 / -167) | Verified on `v0.23.5`; carries `contributors/emails/mikeperry-git@untrusted.systems`. |
| `W1-2` | `W1-2-ssh-workspace-fixes.md` | `fix/ssh-workspace` | `da4f1b9f54499074a021563dd63afb023fd0af3f` | `v0.23.5` (`a428f5344`) | 7 commits, 53 files (+3,314 / -338) | Verified on `v0.23.5`; 7 linear commits. |
| `W1-3` | `W1-3-executor-desktop-browser-fixes.md` | `fix/executor-desktop-browser` | `027b4ee526f73d0c4d29b33cc8a7e45b17231dac` | `v0.23.5` (`a428f5344`) | 3 commits, 31 files (+1,430 / -247) | Verified on `v0.23.5`; 3 linear commits. |
| `W1-4` | `W1-4-terminal-ssh-cwd.md` | `fix/terminal-ssh-cwd` | `99d2d45e968768bb0a2b11d6d76e2e013f1a6b57` | `v0.23.5` (`a428f5344`) | 1 commit, 11 files (+57 / -15) | Verified on `v0.23.5`. |
| `W1-5` | `W1-5-tts-output-placement.md` | `fix/tts-output-placement` | `149480824573aff924b465dc137d489ce43906e3` | `v0.23.5` (`a428f5344`) | 1 commit, 6 files (+110 / -19) | Verified on `v0.23.5`. |
| `W2-1` | `W2-1-ssh-client-config.md` | `feat/ssh-client-config` | `aa586c24f30f58eeefe80eb915cb25e74d155cbc` | `W1-1` (`7b8efdc04`) | 1 commit, 17 files (+206 / -19) | Verified on `v0.23.5`; enables `terminal.ssh_config`. |
| `W2-2` | `W2-2-url-reference-fetching.md` | `feat/url-reference-fetching` | `aec9645c7bf8461d8bb5fbf9ebda21d6f1b2276c` | `W1-1` (`7b8efdc04`) | 1 commit, 6 files (+333 / -6) | Verified on `v0.23.5`; enables `context_references.fetch_urls: false`. |
| `W2-3` | `W2-3-managed-tool-denials.md` | `feat/managed-tool-denials` | `e9261ae4458eff80f1cfaab9356d6b843ccac145` | `W1-1` (`7b8efdc04`) | 6 commits, 60 files (+2,198 / -464) | Verified on `v0.23.5`; 6 linear commits enabling `tools.disabled`. |
| `W3-1` | `W3-1-executor-desktop-placement.md` | `feat/executor-desktop-placement` | `9c2c43dd2b5e31af643c29e917cddb610cf5dfa6` | `W2-1` and `W1-3` (`f7247915d`) | 4 commits (`f7247915d..9c2c43dd2`), 53 files (+3,101 / -283) | Verified on `v0.23.5`; 4 sequential commits. |
| `W3-2` | `W3-2-webapp-executor-terminals.md` | `feat/webapp-executor-terminals` | `fab702f44b47e9dbded61176358fa671b1afc01c` | `W1-1` and `W1-4` (`58bf13cc8`) | 6 commits (`58bf13cc8..fab702f44`), 97 files (+4,342 / -661) | Verified on `v0.23.5`; 6 sequential commits. |
| `W3-3` | `W3-3-ssh-executor-isolation.md` | `feat/ssh-executor-isolation` | `cdf4ca0783c948aebd3da21540f6a90cb5d0a06a` | `W1-1`, `W1-2`, and `W2-1` (`a57a75a20`) | 10 commits (`a57a75a20..cdf4ca078`), 196 files (+7,486 / -1,001) | Verified on `v0.23.5`; 10 sequential commits with splittable skills (#9) and cron (#10) tails. |
| Deferred | `deferred-webapp-content-privacy.md` | `upstream-pr/webapp-content-privacy` | `25a1302eacb563c59eb3b7454c1a53f8c89f274c` | Deferred | Design only (0 commits) | Downstream patches `0008`-`0010` remain until upstream design settles. |

## 2. Upstream submission and merge-order checklist

1. **Wave 1 (`W1-1` through `W1-5`):** Submit `W1-1` (`fix/managed-config`)
   first because it carries `contributors/emails/mikeperry-git@untrusted.systems`
   and unblocks Wave 2. `W1-2`, `W1-3`, `W1-4`, and `W1-5` have no code
   dependency on `W1-1` and can open in parallel once `W1-1` lands (or carry the
   contributor email file if opened earlier).
2. **Wave 2 (`W2-1`, `W2-2`, `W2-3`):** Open after `W1-1` merges (rebasing from
   `W1-1` onto updated `main` so `W1-1` commits stay out of each PR diff).
3. **Wave 3 (`W3-1`, `W3-2`, `W3-3`):** Open once their prerequisites land:
   - `W3-1` after `W2-1` and `W1-3` (keep `W1-2`'s Chromium sync-exclusion fix
     when testing or shipping `W3-1` with live Chromium and SSH sync-back).
   - `W3-2` after `W1-1` and `W1-4`.
   - `W3-3` after `W1-1`, `W1-2`, and `W2-1`. Point component maintainers to
     the sequential commit ranges listed in `W3-3-ssh-executor-isolation.md`; if
     maintainers request smaller PRs, split commits 9 (skills) and 10 (cron) off
     cleanly without disturbing commits 1-8.
4. **Shared-path conflict rules:** Apply
   [Shared-path conflict rules](../update-workflow.md#shared-path-conflict-rules)
   across rebases and combined merges.
5. **Pre-PR GitHub checks:** Follow upstream
   [CONTRIBUTING.md](https://github.com/NousResearch/hermes-agent/blob/main/CONTRIBUTING.md#pull-request-process)
   and the upstream
   [PR template](https://github.com/NousResearch/hermes-agent/blob/main/.github/PULL_REQUEST_TEMPLATE.md).
   Search open and merged upstream PRs and issues for duplicates before filing,
   use `Fixes #<n>` only when the PR fully closes the issue, evaluate any
   security-sensitive finding against upstream `SECURITY.md`, and strip local
   submission notes and issue drafts from the pasted PR body.
6. **Post-merge downstream cleanup:** Once an official Hermes release includes a
   merged topic, run its native regression tests on the shipped source, rerun
   matching Private Hermes packaged tests, and drop the superseded portion of
   `components/hermes/patches/0001-upstream-candidates.patch` along with any
   wrapper test that only repeats native unit coverage.

## 3. Per-branch verification targets

Run these targets with the container commands in
[Offline Docker verification for upstream branches](../update-workflow.md#offline-docker-verification-for-upstream-branches)
during both Stage 1 (`v1.0.0`) and Stage 2 (`origin/main`). Always include
`scripts/check --base <BASE_SHA>` and `git show --check` on every commit, and
adjust moved test paths (`tests/terminal_backends/`, `tests/bots/desktop/`,
`tests/browser/`) after the `v0.23.6` package reorganization.

| ID | Python test paths | Desktop and TUI checks | Generated artifacts |
| --- | --- | --- | --- |
| `W1-1` | `tests/hermes_cli/test_managed_scope*.py`, `tests/hermes_cli/test_config*.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | None | None |
| `W1-2` | `tests/tools/test_ssh_environment.py`, `tests/tools/test_file_tools*.py`, `tests/hermes_cli/test_ssh_workspace*.py`, `tests/agent/test_subprocess_env_guard.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | Desktop `tsc`; `ui-tui` `tsc` and touched TUI tests | None |
| `W1-3` | `tests/tools/test_computer_use*.py`, `tests/tools/test_browser*.py`, `tests/tools/test_bot_desktop*.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | Desktop `tsc` and touched desktop tests | None |
| `W1-4` | Terminal and SSH `cwd` Python tests | Desktop `tsc`, `cwd-tracking.test.ts` and `terminals.test.ts` (`--project ui`), and `apps/desktop/electron/ssh-connection.test.ts` and `windows-remote-lifecycle.test.ts` (`--project electron`) | None |
| `W1-5` | `tests/tools/test_tts_output_placement.py`, `tests/tools/test_tts_output_dir_profile_scope.py`, `tests/tools/test_tts_path_traversal.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` (adjust paths if moved under `speech/` in Stage 2) | None | None |
| `W2-1` | `tests/tools/test_ssh_environment.py`, `tests/hermes_cli/test_doctor.py`, `tests/hermes_cli/test_managed_scope_env.py`, `tests/hermes_cli/test_ssh_workspace_fs.py`, `tests/ci/test_docs_drift.py` | None | None |
| `W2-2` | `tests/agent/test_context_references.py`, `tests/gateway/test_local_context_ref_turn_text.py`, `tests/ci/test_docs_drift.py` | None | None |
| `W2-3` | Managed tool-denial, prompt-surface, MCP, and worker tests | None | None |
| `W3-1` | All touched `tests/tools/test_browser*.py`, `tests/tools/test_bot_desktop*.py`, `test_managed_executor_desktop.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | None | None |
| `W3-2` | `test_managed_operator_shell.py`, `test_executor_terminal.py`, `test_webapp_relay_proxy.py`, `test_session_shell.py`, `test_session_terminal_cwd_owner.py`, `test_serve_handler_ledger.py`, `test_canonical_wire_contract.py`, `test_generated.py`, `test_docs_drift.py`, `test_prompt_surface.py` | Desktop `tsc` and terminal and gateway Vitest; `ui-tui` `tsc` and `submissionDestinationRenderer.test.tsx` | Regenerate OpenRPC contracts and serve-handler ledger if touched |
| `W3-3` | Touched workspace, delegation, Kanban, media, and skill tests; full `tests/cron/`; `test_serve_handler_ledger.py`, `test_canonical_wire_contract.py`, `test_generated.py`, `test_docs_drift.py`, `test_prompt_surface.py` | Desktop `tsc` and touched workspace Vitest; `ui-tui` `tsc` and `canonicalGateway.test.ts` | Regenerate OpenRPC contracts and serve-handler ledger if touched |

## 4. Phased execution plan

Always set `GIT_COMMITTER_NAME="Mike Perry"` and
`GIT_COMMITTER_EMAIL="mikeperry-git@untrusted.systems"` and use clean temporary
worktrees under `upstream_work/worktrees/` for every rebase and combined merge.

### Phase 0: Pre-flight, safety refs, and overlap scan (`v0.23.5 -> v1.0.0`)

1. **Snapshot `v0.23.5` heads locally:** Create read-only backup refs
   `backup/v0.23.5/<branch-leaf>` for all 11 active branches (`W1-1` through
   `W3-3`) in `upstream_work/hermes-agent/`.
2. **Verify `v1.0.0` ancestry, image metadata, and worktree hygiene:** Confirm
   `git -C upstream_work/hermes-agent rev-parse v1.0.0^{commit}` equals
   `2e0157dd930767521e3f9ed1a7f61a7b59a0576d`, confirm linear ancestry
   `a428f5344 -> a6d60eda2 -> 2e0157dd9 -> origin/main`, verify the official
   `nousresearch/hermes-agent:v1.0.0` image digest, source stamp, and renderer
   hash, check `nousresearch/hermes-sandbox` tags, and prune stale worktrees.
   Do not modify prior `stack-patches/*` or `backup/*` refs.
3. **Scan `a428f5344..2e0157dd9` overlaps and build inputs:** Check the 8,743
   commits in `a428f5344..2e0157dd9` against `W1-1` through `W3-3` and
   downstream patches `0002`-`0013` to identify superseded fixes, shim-backed
   package moves, and behavioral conflicts, and check `Dockerfile`,
   `docker/stage2-hook.sh`, `docker/s6-rc.d/`, `pyproject.toml`, `uv.lock`,
   root `package.json`, `pnpm-lock.yaml`, `apps/desktop/package.json`, and
   `ui-tui/package.json` for compatibility with the offline Docker test images
   and wrapper Dockerfile.
4. **Phase 0 gate:** `backup/v0.23.5/*` refs saved, `v1.0.0` (`2e0157dd9`)
   verified, overlap and build-input notes recorded, and Phase 0 marked `Done`
   in `### Execution checkpoints`.

### Phase 1: Rebase `W1-1` through `W3-3` onto `v1.0.0` (`2e0157dd9`)

Rebuild `private-hermes-executor-access-native-tests:local` (with `ty==1.1.0`
and `qrcode==7.4.2`) and `private-hermes-webapp-build:qualification` (from
`v1.0.0`'s `pnpm-lock.yaml`) before running Phase 1 checks. Save Phase 1
verification logs under `upstream_work/wave-rebase-evidence/v1.0.0/`.

1. **Wave 1 (base = `2e0157dd9`):** Rebase `W1-1` through `W1-5` onto
   `2e0157dd9` (using `v0.23.6` `a6d60eda2` as a temporary stepping stone for
   `W1-1`, `W1-3`, and optionally `W1-2`), dropping superseded `W1-2` commit
   `7f781074e8` and preserving remaining sequential commits.
2. **Wave 2 (base = rebased `W1-1`):** Rebase `W2-1`, `W2-2`, and `W2-3` onto
   rebased `W1-1` (using `v0.23.6` as a temporary stepping stone for `W2-1` and
   `W2-3`).
3. **Wave 3 (clean prerequisite bases on `2e0157dd9`):**
   - `W3-1` onto a clean merge of rebased `W2-1` and `W1-3` (4 sequential
     commits; use `v0.23.6` as a temporary stepping stone and override the new
     `unshare(CLONE_NEWUSER)` bypass in `browser/launcher.py`).
   - `W3-2` onto a clean merge of rebased `W1-1` and `W1-4` (6 sequential
     commits; regenerate OpenRPC contracts and serve-handler ledger inside
     Docker).
   - `W3-3` onto a clean merge of rebased `W1-1`, `W1-2`, and `W2-1` (10
     sequential commits with splittable skills #9 and cron #10 tails; use
     `v0.23.6` as a temporary stepping stone and regenerate OpenRPC contracts
     and serve-handler ledger inside Docker).
4. **Phase 1 gate:** All 11 branches pass `scripts/check` (0 blocking,
   including `ty-gate`), `git show --check` on every commit, and their
   [Section 3](#3-per-branch-verification-targets) Docker checks; checkpoint
   rows updated and committed.

### Phase 2: Combined `v1.0.0` replay, review, and pause for stack upgrade

1. **Build and verify `stack-patches/v1.0.0/combined`:** Merge all 11
   `v1.0.0`-rebased wave branches onto `2e0157dd9` (keeping the 11 individual
   branches untouched), resolve shared paths per
   [Shared-path conflict rules](../update-workflow.md#shared-path-conflict-rules),
   and run `scripts/check --base 2e0157dd9`, cross-topic Python tests, and
   Desktop and `ui-tui` `tsc --noEmit` plus Vitest.
2. **Independent subagent review:** Spawn a fresh read-only subagent to audit
   all 11 `v1.0.0`-rebased branches (`2e0157dd9..HEAD`) and
   `stack-patches/v1.0.0/combined` for commit cleanliness, `scripts/check`
   results, absence of leaked wrapper paths, and parity against
   `backup/v0.23.5/*` (accounting for `a428f5344..2e0157dd9` conflict
   resolutions and dropped superseded commits).
3. **Pause for the Private Hermes `v1.0.0` stack upgrade:** Resolve any review
   findings, update this plan in place per
   [planned pauses and multi-stage transitions](../planning-workflow.md#planned-pauses-and-multi-stage-transitions)
   (marking Phase 0, `W1-1` through `W3-3`, and Phase 2 `Done` on `v1.0.0` and
   updating `## 1. Branches to submit` to the `v1.0.0` heads), and commit.
   Then execute the Private Hermes `v1.0.0` stack upgrade under
   [docs/update-workflow.md](../update-workflow.md): audit `a428f5344..2e0157dd9`,
   update `components/hermes/Dockerfile` (`COPY --from=webapp-build` for new
   top-level packages) and `verify-build.mjs`, export
   `0001-upstream-candidates.patch` from `stack-patches/v1.0.0/combined`,
   rebase downstream patches `0002`-`0013`, run full-scope security and privacy
   audits, and run live cross-engine qualification on macOS Docker Desktop
   ARM64, native Linux Docker (`ssh debvml`), and rootless Podman (`ssh debvml`)
   including populated `v0.23.5 -> v1.0.0` migration.
4. **Resume handoff from the `v1.0.0` upgrade:** Any candidate-topic fix
   discovered during `v1.0.0` qualification or daily use must follow
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades)
   (committed directly on the owning wave branch on `2e0157dd9`, re-merged into
   `stack-patches/v1.0.0/combined`, and re-exported into
   `0001-upstream-candidates.patch`). When the stack upgrade completes,
   restrict edits in this plan to updating `Current status`, marking the
   `Pause` row `Done` with the `v1.0.0` wrapper commit SHA, noting any
   follow-up items under `#### Open findings and next action`, and adding
   `### v1.0.0 build provenance` to
   [Section 5](#5-packaged-release-provenance).

### Phase 3: Post-`v1.0.0` hop onto `origin/main` for upstream submission

Resume here only after the `v1.0.0` stack upgrade passes full-scope audits and
cross-engine qualification and the operator confirms Stage 2 timing:

1. **Verify wave sync before hopping:** Confirm `stack-patches/v1.0.0/combined`
   contains no commits outside `W1-1` through `W3-3` and that any
   `00NN-*.patch` hotfixes targeting a candidate topic are already present on
   their owning wave branches per
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades).
2. **Snapshot, fetch `origin/main`, and audit structural moves:** Save
   `backup/v1.0.0/<branch-leaf>` refs for all 11 branches, fetch latest
   `origin/main` (`MAIN_SHA`), and audit `2e0157dd9..MAIN_SHA` for any
   additional package moves, renames, or newly superseded topics. Refresh
   offline Docker test images if npm or Python test dependencies changed.
3. **Transition checkpoints, rebase, and clean commit history onto `MAIN_SHA`:**
   Transition per-branch checkpoint rows in place per
   [planned pauses and multi-stage transitions](../planning-workflow.md#planned-pauses-and-multi-stage-transitions).
   Rebase all 11 branches onto `MAIN_SHA` in wave dependency order, folding any
   accumulated small fixup commits into their owning logical commits as each
   wave is rebased (before rebasing dependent waves onto it, and before opening
   upstream PRs; never rewrite or force-push a branch that already has an open
   PR on `fork` without explicit user authorization) so every wave branch
   presents a clean, coherent commit sequence for upstream review (preserving
   intentional subsystem commit boundaries across multi-commit branches and the
   splittable tails of `W3-3`). Run `scripts/check`, `git show --check`, and
   [Section 3](#3-per-branch-verification-targets) Docker checks (saving logs
   under `upstream_work/wave-rebase-evidence/main/`), and verify a temporary
   combined merge on `MAIN_SHA`.
4. **Refresh drafts, wrapper docs, and run final review:** Update branch and
   base SHAs, commit counts, and diffstats in `upstream_work/submissions/W*.md`,
   `## 1. Branches to submit`, `docs/development.md`, and
   `docs/updates-and-plugins.md`. Run `make check`, local link checks, and
   `git diff --check`, then spawn a fresh read-only subagent to audit the
   `MAIN_SHA`-rebased branches, drafts, and wrapper doc edits. Resolve any
   findings, mark Phase 3 `Done`, commit the wrapper updates, and report the
   exact `git -C upstream_work/hermes-agent push ...` command for the operator.

## 5. Packaged release provenance

### v0.23.5 build provenance

`stack-patches/v0.23.5/combined` (`5e66fe39362f244cbb07882da78494d912e6e816`)
in `upstream_work/hermes-agent/` merges all 11 verified `v0.23.5` wave branches (`W1-1` through `W3-3`, listed
in [Section 1](#1-branches-to-submit)) onto official Hermes v0.23.5
(`a428f5344f777ccafe389c79d5b09384abef1437`, multiarch index
`sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854`).
Exporting `a428f5344..5e66fe393` (excluding `tests/`, `website/`,
`contributors/`, `apps/desktop/electron/`, `ui-tui/src/__tests__/`, `scripts/`,
and `cli-config.yaml.example`) produces
`components/hermes/patches/0001-upstream-candidates.patch` (321 paths, SHA-256
`399f55e50ad47cb58118b29087ea714b6d0df9508df8cc26371a26499848cf90`).

### v0.23.4 build provenance

`stack-patches/v0.23.4/combined` (`1cdcf6a54338c0f02b2a09f280a688ff20ad5ad7`)
in `upstream_work/hermes-agent/` merges all 11 verified `v0.23.4` wave branches
(`W1-1` through `W3-3`, preserved at `v0.23.4` under `backup/v0.23.4/*`; see
[Section 1](#1-branches-to-submit) for the topic list) onto official Hermes
v0.23.4 (`8fc0374447313e276f6b9a2764bfc750190c966a`). Exporting
`8fc037444..1cdcf6a54` (excluding `tests/`, `website/`, `contributors/`,
`apps/desktop/electron/`, `ui-tui/src/__tests__/`, `scripts/`, and
`cli-config.yaml.example`) produces `components/hermes/patches/0001-upstream-candidates.patch`
(SHA-256 `a00e7af5e12012b242d61ac43dd8f2b53499d9f1971f861f42285f672461f1f4`).

### v0.23.3 build provenance

The `stack-patches/v0.23.3/*` refs in `upstream_work/hermes-agent/` preserve the
release-based source history exported into Private Hermes's tracked patch
series (`components/hermes/patches/0001-upstream-candidates.patch`). For a later
official Hermes release, follow
[Rebuild the candidate patch for a new release](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release).

| Local branch under `stack-patches/v0.23.3/` | Head | Commits from `caafe5389` | Scope |
| --- | --- | ---: | --- |
| `managed-config` | `32abdfde7c1968d4d8ebd6cd3e16a3d35e4b04d7` | 3 | Strict managed YAML reader and dotenv authority |
| `executor-desktop-browser` | `3d38202f915671b5b656900406a04104a6f71616` | 19 | SSH file reads, searches, edits, checkpoint refusal, explicit SSH config, and desktop and browser placement |
| `executor-terminals` | `b886b1b648231e528a174a01c35f733548debf11` | 13 | WebApp terminals, model terminal reads, pinned forwarding, and managed chat shells |
| `url-reference-fetching` | `90a40b357b1c0ed9ba8cafae3fe8209373a098b4` | 5 | Selectable inline `@url:` context fetching |
| `deployment-restrictions` | `a414ff274857412d7d4b42b96596beb7b4cbde10` | 7 | Managed `tools.disabled` policy across discovery, prompts, background review, and dispatch |
| `tts-output-placement` | `9aa64cfdf3e692d097a33c9b70f7b9e86813098b` | 1 | Model speech output inside the active profile audio cache |
| `ssh-project-workspaces` | `761b2893c2e72e13a0908a2f431cd3c278b92e9d` | 21 | Managed SSH write grants and permission-preserving publisher |
| `executor-project-integration` | `1d3dec980055f3bbffaa15e5eabf7a998520d962` | 66 | Exported combined v0.23.3 replay: all upstream candidates, project workspaces, context, Git, skills, cron, legacy session adoption and files, and regression fixes |

- **Exact release base:** Hermes v0.23.3
  `caafe5389ae585ef77387a962aee05b1bcf17029` (multiarch index
  `sha256:3e9fe4c6ef36490f43aa0d0d80f9df64e9c92a576eee3042f1a97c8813c05355`).
- **Exported candidate patch:** `components/hermes/patches/0001-upstream-candidates.patch`
  (318 paths, SHA-256
  `8e9ca5672881552e11f8c546c23ddfcfed7ae5ce7bc956faba77f82c03973e53`).
- **Packaged qualification status:** Cross-engine runtime qualification on macOS
  Docker Desktop 29.9.3, Debian 13 ARM64 native Docker 29.10.0, and Debian 13
  ARM64 rootless Podman 5.4.2 is recorded in
  [Packaged Hermes qualification](../development.md#packaged-hermes-qualification).
