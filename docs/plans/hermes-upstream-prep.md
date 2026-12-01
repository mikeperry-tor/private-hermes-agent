# Hermes Upstream Preparation Plan

## Objective and status

Prepare the Private Hermes upstream candidate topics in
`upstream_work/hermes-agent/` for clean submission to
`NousResearch/hermes-agent` (`origin`) under author identity
`Mike Perry <mikeperry-git@untrusted.systems>`, while keeping release-pinned
`stack-patches/<release>/combined` replays aligned with packaged Private Hermes
upgrades.

- **Plan path:** `docs/plans/hermes-upstream-prep.md`
- **Wrapper branch and starting commit:** `hermes-v0.23.5` at `a35b41c`
- **Current status:** Stage 1 and the Private Hermes `v0.23.5` stack upgrade
  are complete (`v0.23.5` wave branches `W1-1` through `W3-3` and
  `stack-patches/v0.23.5/combined` at `5e66fe393` verified and independently
  reviewed; Private Hermes `v0.23.5` stack upgrade passed full cross-engine
  qualification on macOS Docker Desktop ARM64, Debian 13 ARM64 native Linux
  Docker, and Debian 13 ARM64 rootless Podman; ready for Phase 3). All 11 prior
  `04be1bc06` heads are preserved under `backup/04be1bc06/*`, alongside
  `backup/88a1c1f4b/*`, `backup/v0.23.4/*`, `stack-patches/v0.23.4/combined`
  (`1cdcf6a54338c0f02b2a09f280a688ff20ad5ad7`), and the `v0.23.3` release
  replay (`1d3dec980055f3bbffaa15e5eabf7a998520d962`).
- **Two-stage `v0.23.5` strategy:** Follow
  [Rebuild the candidate patch for a new release](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
  and
  [planned pauses and multi-stage transitions](../planning-workflow.md#planned-pauses-and-multi-stage-transitions):
  - **Stage 1 (`04be1bc06 -> v0.23.5` `a428f5344f777ccafe389c79d5b09384abef1437`,
    554 commits, 540 files):** Rebase the 11 already-clean wave branches onto
    `v0.23.5`, build and review `stack-patches/v0.23.5/combined`, then pause
    this plan to execute the separate Private Hermes `v0.23.5` stack upgrade
    and live cross-engine qualification under
    [docs/update-workflow.md](../update-workflow.md).
  - **Stage 2 (`v0.23.5 -> origin/main`, currently `e440767da0`, 1,159 commits,
    2,944 files):** After `v0.23.5` passes live qualification, verify wave sync,
    hop `W1-1` through `W3-3` onto latest `origin/main` across upstream's
    post-`v0.23.5` package moves (`browser/`, `speech/`, `tools/mcp/`,
    `agent/subagents/`, `tools/results.py`, `tools/context.py`,
    `utils/url_safety.py`, and slash-command retirements), and fold any
    accumulated small fixup commits into their owning logical commits so each
    branch stays clean for upstream review. If upstream PR submission is not
    immediate, Stage 2 can wait until right before opening PRs so rapid `main`
    churn is absorbed once.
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
  Packaged Private Hermes cross-engine runtime qualification on Docker Desktop,
  native Linux Docker, and rootless Podman runs in the separate `v0.23.5`
  upgrade plan during the Pause between Stage 1 and Stage 2.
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
| Phase 0: Pre-flight, `backup/04be1bc06/*`, and overlap scan | `v0.23.5` (`a428f5344`) | `v0.23.5` (`a428f5344`) | `a428f5344` (`04be1bc06 -> a428f5344 -> origin/main`) | 11 `backup/04be1bc06/*` refs saved; 0 build-input changes (`pyproject.toml`, `uv.lock`, `package.json` TS `6.0.3`, `pnpm-lock.yaml`); 0 topics superseded in `04be1bc06..a428f5344`; offline Docker test images verified present | n/a | n/a | Done |
| `W1-1` Managed config | `fix/managed-config` | `a428f5344` (`v0.23.5`) | `7b8efdc04` (2 commits) | `scripts/check` 22/22 ok (0 blocking, 1 advisory); 60/61 Python files, 657 passed, 4 skipped (`v0.23.5/W1-1.log`; 1 container-only mode check in `test_config_edit_seed.py`) | `W1-1-managed-config.md` | Clean | Done |
| `W1-2` SSH workspace fixes | `fix/ssh-workspace` | `a428f5344` (`v0.23.5`) | `da4f1b9f5` (7 commits) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 15 Python files, 144 passed, 14 skipped (`v0.23.5/W1-2.log`); Desktop `tsc` and `ui-tui` `tsc`/8 passed (`v0.23.5/W1-ui.log`) | `W1-2-ssh-workspace-fixes.md` | Clean | Done |
| `W1-3` Desktop and browser fixes | `fix/executor-desktop-browser` | `a428f5344` (`v0.23.5`) | `027b4ee52` (3 commits) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 107/110 Python files, 1,227 passed (`v0.23.5/W1-3.log`; 3 ambient-container files); Desktop `tsc` and 6 passed (`v0.23.5/W1-W3-ui.log`) | `W1-3-executor-desktop-browser-fixes.md` | Clean | Done |
| `W1-4` Literal SSH and OSC 7 `cwd` | `fix/terminal-ssh-cwd` | `a428f5344` (`v0.23.5`) | `99d2d45e9` (1 commit) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 6 Python files, 44 passed (`v0.23.5/W1-4.log`); Desktop `tsc`, 3 UI and 117 Electron passed, 4 skipped (`v0.23.5/W1-W3-ui.log`) | `W1-4-terminal-ssh-cwd.md` | Clean | Done |
| `W1-5` Speech output placement | `fix/tts-output-placement` | `a428f5344` (`v0.23.5`) | `149480824` (1 commit) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 5 Python files, 18 passed (`v0.23.5/W1-5.log`) | `W1-5-tts-output-placement.md` | Clean | Done |
| `W2-1` Explicit SSH client config | `feat/ssh-client-config` | `W1-1` (`7b8efdc04`) | `aa586c24f` (1 commit) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 4/5 Python files, 113 passed, 20 skipped (`v0.23.5/W2-1.log`; 3 baseline `test_doctor.py` failures) | `W2-1-ssh-client-config.md` | Clean | Done |
| `W2-2` URL reference opt-out | `feat/url-reference-fetching` | `W1-1` (`7b8efdc04`) | `aec9645c7` (1 commit) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 3 Python files, 69 passed (`v0.23.5/W2-2.log`) | `W2-2-url-reference-fetching.md` | Clean | Done |
| `W2-3` Managed tool denials | `feat/managed-tool-denials` | `W1-1` (`7b8efdc04`) | `e9261ae44` (6 commits) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 17/18 Python files, 1,102 passed, 8 skipped (`v0.23.5/W2-3.log` plus `test_managed_tool_policy.py` 57/57) | `W2-3-managed-tool-denials.md` | Clean | Done |
| `W3-1` Executor desktop and browser | `feat/executor-desktop-placement` | `W2-1` and `W1-3` (`f7247915d`) | `9c2c43dd2` (4 commits) | `scripts/check` 22/22 ok (0 blocking, 1 advisory); 9 Python files, 188 passed (`v0.23.5/W3-1.log`) | `W3-1-executor-desktop-placement.md` | Clean | Done |
| `W3-2` Operator shells and terminals | `feat/webapp-executor-terminals` | `W1-1` and `W1-4` (`58bf13cc8`) | `fab702f44` (6 commits) | `scripts/check` 22/22 ok (0 blocking, 0 advisory); 23 Python files, 316 passed (`v0.23.5/W3-2-python.log`); Desktop `tsc` and 248 passed, `ui-tui` `tsc` ok (`v0.23.5/W1-W3-ui.log`) | `W3-2-webapp-executor-terminals.md` | Clean | Done |
| `W3-3` Managed SSH isolation (workspaces, skills, and cron) | `feat/ssh-executor-isolation` | `W1-1`, `W1-2`, and `W2-1` (`a57a75a20`) | `cdf4ca078` (10 commits) | `scripts/check` 22/22 ok (185 files, 0 blocking, 0 advisory); 21 Python files, 204 passed, 14 skipped (`v0.23.5/W3-3-python.log`); `tests/cron/` 202/203 files, 1,840 passed, 10 skipped (`v0.23.5/W3-3-cron.log`) | `W3-3-ssh-executor-isolation.md` | Clean | Done |
| Phase 2: Combined `v0.23.5` replay, `stack-patches/v0.23.5/combined`, and review | `stack-patches/v0.23.5/combined` | `a428f5344` (`v0.23.5`) | `5e66fe393` (all 11 wave branches merged) | `scripts/check` 22/22 ok (448 files, 0 blocking, 2 advisory); 175 Python files, 1,843 passed, 18 skipped (`v0.23.5/Phase2-combined-python.log`); Desktop `tsc`, 300 UI and 117 Electron passed, `ui-tui` `tsc` and 36 passed (`v0.23.5/Phase2-combined-ui.log`); `test_managed_tool_policy.py` 57/57 | n/a | Clean (0 blocking, 0 material) | Done |
| Pause: Private Hermes `v0.23.5` stack upgrade and cross-engine qualification | `0001-upstream-candidates.patch` and wrapper pin | `a428f5344` (`v0.23.5`) | `eecbea8` (`0001` SHA-256 `eb5bcdbbe9b3`) | Passed on macOS Docker Desktop ARM64, Debian 13 ARM64 native Linux Docker, and Debian 13 ARM64 rootless Podman: `make check` (298), `make hermes-ui-test` (305 Vitest), `tests/hermes_build.py` (HTML, CSS, and `tools.disabled` audits), `make test`, `make webapp-test`, `make computer-use-test`, `make browser-use-test`, `make onion-test`, `make storage-test`, `make images-test`, `make plugins-test`, all 5 standalone smoke scripts, `project_mount_lifecycle.py` (`v0.23.4 -> v0.23.5`), and `make podman-paths-test` (39/39) | n/a | Clean (all upgrade and audit passes) | Done |
| Phase 3: Verify wave sync, clean history, and hop `W1-1` through `W3-3` onto `origin/main` | `W1-1` through `W3-3` plus combined check | `origin/main` (TBD) | Pending | Pending | Pending refresh | Pending | Pending |

#### Open findings and next action

- Next action: confirm whether to run Stage 2 (Phase 3 hop of `W1-1` through
  `W3-3` onto latest `origin/main` with commit-history cleanup) now or hold it
  until right before opening upstream PRs (because `v0.23.5..origin/main`
  already spans 1,159 commits and multiple package moves).
- Standalone downstream candidate held back from Waves 1-3:
  `components/hermes/patches/0013-mcp-unwrap-result.patch` (unwrapping plain
  model-facing MCP `tools/call` results, out-of-band MCP handler error tracking,
  disabling prose and shape failure heuristics for MCP tools, and pretty-printing
  JSON lines inside multi-block or `<untrusted_tool_result>` outputs in WebApp
  Technical mode) stays as a standalone downstream patch so stack users can
  exercise it before deciding on an upstream PR. If upstreamed later, account
  for the post-`v0.23.5` move into `tools/mcp/` and update upstream
  `tests/tools/test_mcp_structured_content.py` (which asserts the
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
during both Stage 1 (`v0.23.5`) and Stage 2 (`origin/main`). Always include
`scripts/check --base <BASE_SHA>` and `git show --check` on every commit.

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

### Phase 0: Pre-flight, safety refs, and overlap scan (`04be1bc06 -> v0.23.5`)

1. **Snapshot `04be1bc06` heads locally:** Create read-only backup refs
   `backup/04be1bc06/<branch-leaf>` for all 11 active branches (`W1-1` through
   `W3-3`) in `upstream_work/hermes-agent/`.
2. **Verify `v0.23.5` ancestry and worktree hygiene:** Confirm
   `git -C upstream_work/hermes-agent rev-parse v0.23.5^{commit}` equals
   `a428f5344f777ccafe389c79d5b09384abef1437`, confirm linear ancestry
   `04be1bc06 -> a428f5344 -> origin/main`, and prune stale worktrees. Do not
   modify any `stack-patches/v0.23.3/*`, `stack-patches/v0.23.4/*`,
   `backup/88a1c1f4b/*`, or `backup/v0.23.4/*` refs.
3. **Scan `04be1bc06..a428f5344` overlaps and build inputs:** Check the 554
   commits in `04be1bc06..a428f5344` against the files touched by `W1-1` through
   `W3-3` to identify any superseded fixes or behavioral conflicts, and check
   `pyproject.toml`, `uv.lock`, root `package.json`
   (`devDependencies.typescript`, currently `6.0.3`), and npm lockfiles for
   compatibility with the offline Docker test images.
4. **Phase 0 gate:** `backup/04be1bc06/*` refs saved, `v0.23.5` (`a428f5344`)
   verified, overlap notes recorded, and Phase 0 marked `Done` in
   `### Execution checkpoints`.

### Phase 1: Rebase `W1-1` through `W3-3` onto `v0.23.5` (`a428f5344`)

Save Phase 1 verification logs under `upstream_work/wave-rebase-evidence/v0.23.5/`.

1. **Wave 1 (base = `a428f5344`):** Rebase `W1-1` through `W1-5` onto
   `a428f5344`, preserving their existing sequential commits.
2. **Wave 2 (base = rebased `W1-1`):** Rebase `W2-1`, `W2-2`, and `W2-3` onto
   rebased `W1-1`.
3. **Wave 3 (clean prerequisite bases on `a428f5344`):**
   - `W3-1` onto a clean merge of rebased `W2-1` and `W1-3` (4 sequential
     commits).
   - `W3-2` onto a clean merge of rebased `W1-1` and `W1-4` (6 sequential
     commits; regenerate OpenRPC contracts and serve-handler ledger if needed).
   - `W3-3` onto a clean merge of rebased `W1-1`, `W1-2`, and `W2-1` (10
     sequential commits with splittable skills #9 and cron #10 tails;
     regenerate OpenRPC contracts and serve-handler ledger if needed).
4. **Phase 1 gate:** All 11 branches pass `scripts/check` (0 blocking),
   `git show --check` on every commit, and their [Section 3](#3-per-branch-verification-targets)
   Docker checks; checkpoint rows updated and committed.

### Phase 2: Combined `v0.23.5` replay, review, and pause for stack upgrade

1. **Build and verify `stack-patches/v0.23.5/combined`:** Merge all 11
   `v0.23.5`-rebased wave branches onto `a428f5344` (keeping the 11 individual
   branches untouched), resolve shared paths per
   [Shared-path conflict rules](../update-workflow.md#shared-path-conflict-rules),
   and run `scripts/check --base a428f5344`, cross-topic Python tests, and
   Desktop and `ui-tui` `tsc --noEmit` plus Vitest.
2. **Independent subagent review:** Spawn a fresh read-only subagent to audit
   all 11 `v0.23.5`-rebased branches (`a428f5344..HEAD`) and
   `stack-patches/v0.23.5/combined` for commit cleanliness, `scripts/check`
   results, absence of leaked wrapper paths, and parity against
   `backup/04be1bc06/*` (accounting for `04be1bc06..a428f5344` conflict
   resolutions).
3. **Pause for the Private Hermes `v0.23.5` stack upgrade:** Resolve any review
   findings, update this plan in place per
   [planned pauses and multi-stage transitions](../planning-workflow.md#planned-pauses-and-multi-stage-transitions)
   (marking Phase 0, `W1-1` through `W3-3`, and Phase 2 `Done` on `v0.23.5` and
   updating `## 1. Branches to submit` to the `v0.23.5` heads), and commit.
   Then execute the separate Private Hermes `v0.23.5` stack upgrade under
   [docs/update-workflow.md](../update-workflow.md): audit `8fc037444..a428f5344`,
   verify the official `v0.23.5` image digest and contents, export
   `0001-upstream-candidates.patch` from `stack-patches/v0.23.5/combined`,
   rebase downstream patches `0002`-`0013`, and run live cross-engine
   qualification (including populated `v0.23.4 -> v0.23.5` migration).
4. **Resume handoff from the `v0.23.5` upgrade:** Any candidate-topic fix
   discovered during `v0.23.5` qualification or daily use must follow
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades)
   (committed directly on the owning wave branch on `a428f5344`, re-merged into
   `stack-patches/v0.23.5/combined`, and re-exported into
   `0001-upstream-candidates.patch`). When the stack upgrade completes,
   restrict edits in this plan to updating `Current status`, marking the
   `Pause` row `Done` with the `v0.23.5` wrapper commit SHA, noting any
   follow-up items under `#### Open findings and next action`, and adding
   `### v0.23.5 build provenance` to
   [Section 5](#5-packaged-release-provenance).

### Phase 3: Post-`v0.23.5` hop onto `origin/main` for upstream submission

Resume here after the `v0.23.5` stack upgrade passes cross-engine qualification
(and when ready to prepare or publish upstream PRs):

1. **Verify wave sync before hopping:** Confirm `stack-patches/v0.23.5/combined`
   contains no commits outside `W1-1` through `W3-3` and that any
   `00NN-*.patch` hotfixes targeting a candidate topic are already present on
   their owning wave branches per
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades).
2. **Snapshot, fetch `origin/main`, and audit structural moves:** Save
   `backup/v0.23.5/<branch-leaf>` refs for all 11 branches, fetch latest
   `origin/main` (`MAIN_SHA`), and audit `a428f5344..MAIN_SHA` for package
   moves and renames (`browser/`, `speech/`, `tools/mcp/`, `agent/subagents/`,
   `tools/results.py`, `tools/context.py`, `utils/url_safety.py`, and
   slash-command retirements) plus any newly superseded topics. Refresh offline
   Docker test images if npm or Python test dependencies changed.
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
