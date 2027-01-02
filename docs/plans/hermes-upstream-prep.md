# Hermes Upstream Preparation Plan

## Objective and status

Prepare the Private Hermes upstream candidate topics in
`upstream_work/hermes-agent/` for clean submission to
`NousResearch/hermes-agent` (`origin`) under author identity
`Mike Perry <mikeperry-git@untrusted.systems>`, while keeping release-pinned
`stack-patches/<release>/combined` replays aligned with packaged Private Hermes
upgrades.

- **Plan path:** `docs/plans/hermes-upstream-prep.md`
- **Wrapper branch and starting commit:** `hermes_v111` at `e113d21`
- **Stage 1 (`v1.1.1`)** replay, packaging, and cross-engine qualification are
  complete across macOS Docker Desktop ARM64, Debian 13 ARM64 native Linux
  Docker, and Debian 13 ARM64 rootless Podman. **Stage 2 (`origin/main`
  `6f45ed3342`)** wave rebases, temporary combined verification (`a3a6d57736`),
  and submission-draft refreshes are complete. Prior heads are preserved under
  `backup/v1.1.1/*`, `backup/5ed9f859d0/*`,
  `backup/v1.0.8/*`, `backup/35d95cbeab/*`,
  `backup/v1.0.6/*`, `backup/59e88db4b9/*`, `backup/v1.0.2/*`,
  `backup/0b92776a3d/*`, `backup/v1.0.0/*`, `backup/v0.23.5/*`,
  `backup/04be1bc06/*`, `backup/88a1c1f4b/*`, `backup/v0.23.4/*`,
  `stack-patches/v1.1.1/combined` (`6322613102`),
  `stack-patches/v1.0.8/combined` (`3684e0e8ae`),
  `stack-patches/v1.0.6/combined` (`cfdc4c6123`),
  `stack-patches/v1.0.2/combined` (`a61a967fbe`),
  `stack-patches/v1.0.0/combined` (`8785b73a1`),
  `stack-patches/v0.23.5/combined` (`5e66fe393`),
  `stack-patches/v0.23.4/combined` (`1cdcf6a54338c0f02b2a09f280a688ff20ad5ad7`),
  and the `v0.23.3` release replay (`1d3dec980055f3bbffaa15e5eabf7a998520d962`).
- **Two-stage `v1.1.1` strategy:** Follow
  [Rebuild the candidate patch for a new release](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
  and
  [planned pauses and multi-stage transitions](../workflows/planning.md#planned-pauses-and-multi-stage-transitions):
  - **Stage 1 (`5ed9f859d0` -> `v1.1.1` `4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`):**
    Preserve `backup/5ed9f859d0/*`, rebase Waves 1-4 onto `v1.1.1`, and merge
    all topics into `stack-patches/v1.1.1/combined`. Export `0001`, drop
    `0011`-`0014` (already on `W3-3`, `W4-4`, and `W4-6`), rebase the remaining
    downstream patches (`0002`-`0004`, `0008`-`0010`), audit `v1.0.8..v1.1.1`,
    review the series, and qualify the packaged release.
  - **Stage 2 (`v1.1.1` `4f19896848` -> latest `origin/main`):** Hold Stage 2
    until Stage 1 packaging, audits, and cross-engine qualification complete and
    the operator confirms Stage 2 timing. Then verify wave sync, hop `W1-1`
    through `W4-6` onto latest `origin/main`, clean commit history, and refresh
    submission drafts and wrapper docs.
- **Wave structure:** 4 merge-dependency waves (17 active topics and 1 deferred
  design) using wave-numbered drafts (`W1-*.md`, `W2-*.md`, `W3-*.md`,
  `W4-*.md`, `deferred-*.md`). Waves 1-3 follow the managed-config and SSH
  executor isolation dependency chain; Wave 4 contains independent `main`-based
  thematic multi-commit PRs with no dependency on Waves 1-3, structured with
  clean, splittable commits if upstream requests smaller PRs.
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

| Phase or item | Target branch | Target base | Commit or ref | Validation (`scripts/check` and Docker tests) | Planned draft | Review | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Phase 0: Pre-flight, `backup/5ed9f859d0/*`, `backup/v1.1.1/*`, image verification, and security audit | `v1.1.1` (`4f19896848`) and `origin/main` (`6f45ed3342`) | `4f19896848` and `6f45ed3342` | `6f45ed3342` (`a6a705983d -> 5ed9f859d0 -> 4f19896848 -> 6f45ed3342`) | `backup/5ed9f859d0/*` and `backup/v1.1.1/*` saved; official `v1.1.1` digest (`sha256:ddd4943cdf27`), source commit (`4f19896848`, `dirty: false`), and renderer `sourceHash` (`2dc98b5acb17`) verified; `typescript` 6.0.3 unchanged; `0011`-`0014` confirmed on `W4-6`, `W4-4`, and `W3-3`; security audit completed | n/a | Reviewed | Done |
| `W1-1` Managed config | `fix/managed-config` | `6f45ed3342` | `3d5cd102e3` | 21 checks (0 blocking, 1 advisory) and 317 Python tests (7 skipped; 2 container-only update lock tests deselected; `main/W1-1.log`) | `W1-1-managed-config.md` | Reviewed | Done |
| `W1-2` SSH workspace fixes | `fix/ssh-workspace` | `6f45ed3342` | `5d6c6a10a7` | 23 checks (0 blocking), 137 Python tests (1 skipped; `main/W1-2.log` on tree-identical `e1ced592f6`), Desktop `tsc` (`main/combined-main.log`), and per-commit `git show --check` after commit 3 cleanup | `W1-2-ssh-workspace-fixes.md` | Reviewed | Done |
| `W1-3` Desktop and browser fixes | `fix/executor-desktop-browser` | `6f45ed3342` | `c70f36a493` | 23 checks (0 blocking), 212 Python tests (1 skipped; `main/W1-3.log`), Desktop `tsc`, and 32 Vitest tests (`main/combined-main.log`) | `W1-3-executor-desktop-browser-fixes.md` | Reviewed | Done |
| `W1-4` Literal SSH and OSC 7 `cwd` | `fix/terminal-ssh-cwd` | `6f45ed3342` | `07fd786811` | 22 checks (0 blocking), Python (`main/W1-4.log`), Desktop and Electron `tsc`, and 154 Vitest tests (4 skipped; `main/combined-main.log`) | `W1-4-terminal-ssh-cwd.md` | Reviewed | Done |
| `W1-5` Speech output placement | `fix/tts-output-placement` | `6f45ed3342` | `e8e2829b71` | 22 checks (0 blocking) and 10 focused Python tests (`main/W1-5.log`) | `W1-5-tts-output-placement.md` | Reviewed | Done |
| `W2-1` Explicit SSH client config | `feat/ssh-client-config` | `3d5cd102e3` | `2d8176103a` | 22 checks (0 blocking) and focused SSH and managed Python suites (`main/W2-1.log`; 16 container-baseline Doctor tests fail in Docker) | `W2-1-ssh-client-config.md` | Reviewed | Done |
| `W2-2` URL reference opt-out | `feat/url-reference-fetching` | `3d5cd102e3` | `0699bd3358` | 21 checks (0 blocking) and 66 Python tests (`main/W2-2.log`) | `W2-2-url-reference-fetching.md` | Reviewed | Done |
| `W2-3` Managed tool denials | `feat/managed-tool-denials` | `3d5cd102e3` | `ea2bb3d0cf` | 22 checks (0 blocking), refreshed `surfaces.json`, prompt surface, docs drift, and policy suites (72 passed in `main/combined-main.log`; 535 passed in `main/W2-3.log` with 16 container-baseline Doctor tests) | `W2-3-managed-tool-denials.md` | Reviewed | Done |
| `W3-1` Executor desktop and browser | `feat/executor-desktop-placement` | `3a8dfb9200` | `82fdaf318f` | 22 checks (0 blocking, 1 advisory) and 436 Python tests (1 skipped) including QuickJS refusal and executor-only `browser_exec` approval (`main/W3-1.log`) | `W3-1-executor-desktop-placement.md` | Reviewed | Done |
| `W3-2` Operator shells and terminals | `feat/webapp-executor-terminals` | `c1948f7070` | `ab950aebd9` | 22 checks (0 blocking), regenerated OpenRPC contracts, ledger, 371 Python tests (`main/W3-2.log`) plus 16 contract and ledger tests, Desktop `tsc`, and 203 Vitest tests (`main/combined-main.log`) | `W3-2-webapp-executor-terminals.md` | Reviewed | Done |
| `W3-3` Managed SSH isolation (workspaces, skills, and cron) | `feat/ssh-executor-isolation` | `4ec08a0b52` | `c3c6f58980` | 24 checks (0 blocking, 0 advisory), regenerated OpenRPC contracts, ledger, 901 Python tests plus 99 follow-up tests (`main/W3-3.log` on `a2044a2ede`) plus `test_web_server_fs_ssh_host_files.py` (9 passed), Desktop `tsc`, and 186 Vitest tests (`main/combined-main.log`) plus `preview-file-readonly.test.tsx` (2 passed) | `W3-3-ssh-executor-isolation.md` | Reviewed | Done |
| `W4-1` MCP improvements | `feat/mcp-improvements` | `6f45ed3342` | `3914f82173` | 22 checks (0 blocking) and `tests/tools/mcp/` suites (128 passed in batch and 7 passed standalone for `test_mcp_trust_and_capabilities.py`; `main/W4-1.log` on tree-identical `577eedc101`) | `W4-1-mcp-improvements.md` | Reviewed | Done |
| `W4-2` WebApp Technical-mode JSON highlighting | `feat/webapp-technical-json-highlighting` | `6f45ed3342` | `9415d9faf8` | 10 checks (0 blocking; `main/W4-2.log`), Desktop `tsc`, and 33 Vitest tests (`main/combined-main.log`) | `W4-2-webapp-technical-json-highlighting.md` | Reviewed | Done |
| `W4-3` Messaging connectors | `feat/messaging-connectors` | `6f45ed3342` | `746e3b1a76` | 22 checks (0 blocking), 55 Python tests (`main/W4-3.log`), and Desktop `tsc` (`main/combined-main.log`) | `W4-3-messaging-connectors.md` | Reviewed | Done |
| `W4-4` Voice STT and TTS delivery | `feat/voice-stt-tts` | `6f45ed3342` | `2eaad023a7` | 22 checks (0 blocking), 155 Python tests (12 skipped; `main/W4-4.log` on tree-identical `fbeaf418ac`), Desktop `tsc`, and 11 voice Vitest suites totaling 157 passed (`main/W4-4-desktop.log`) | `W4-4-voice-stt-tts.md` | Reviewed | Done |
| `W4-5` Tool-call and cron approval hardening | `feat/tool-call-approval-hardening` | `6f45ed3342` | `1d341654ad` | 22 checks (0 blocking) and 44 approval and hook Python tests (`main/W4-5.log`) | `W4-5-tool-call-approval-hardening.md` | Reviewed | Done |
| `W4-6` General bug fixes | `fix/general-bugfixes` | `6f45ed3342` | `5392b5389b` | 23 checks (0 blocking, 0 advisory), 253 Python tests (10 skipped; `main/W4-6.log`) plus `test_skills_config.py` (13 passed), Desktop `tsc`, and 8 voice live-grant and routing Vitest tests (`main/combined-main.log`) | `W4-6-general-bugfixes.md` | Reviewed | Done |
| Phase 2: Combined replay | `stack-patches/v1.1.1/combined` | `4f19896848` | `6322613102` | 24 checks (1 skipped), combined W3-1, W3-3, and W4-5 Python suites (including `browser_exec` cron `always_llm` guardian probe, edit-approval, attachments, and contract tests), full Desktop `tsc` and Vitest (`make hermes-ui-test`, 31 files, 614 tests), and prior full-tree 7,100 Python, 641 Desktop, and 16 `ui-tui` baseline | n/a | Reviewed | Done |
| Pause: Private Hermes v1.1.1 | Candidate export and downstream patches | `4f19896848` | `0001`-`0004` and `0008`-`0010` (`0011`-`0014` dropped) | All seven patches apply in order; cross-engine qualification passed on macOS Docker Desktop ARM64, Debian 13 ARM64 native Linux Docker, and Debian 13 ARM64 rootless Podman | n/a | Reviewed | Done |
| Phase 3: Rebase for submission | `W1-1` through `W4-6` | `6f45ed3342` (`origin/main`) | Pre-hotfix temporary combined merge `a3a6d57736` (removed after check; `W3-3` later advanced with `0014` host-profile read routing and `W4-6` with `0015` skills-config category cancel); `stack-patches/v1.1.1/combined` untouched at `6322613102` | 24 checks (1 skipped, 0 blocking, 2 advisory), 621 combined Python tests across two batches (10 skipped, zero-diff OpenRPC contracts, prompt surface, ledger, docs drift), Desktop and Electron `tsc` (0 errors), 22 combined Vitest files (615 passed, 4 skipped), and 11 `W4-4` voice Vitest files (157 passed); `main/combined-main.log` and `main/W4-4-desktop.log` | All 17 drafts refreshed | Reviewed | Done |

#### Open findings and next action

- Stage 1 (`v1.1.1` at `6322613102`) and Stage 2 (`origin/main` at
  `6f45ed3342`) are complete. `backup/v1.1.1/*` preserves all 17 packaged
  v1.1.1 branch heads, and `stack-patches/v1.1.1/combined` (`6322613102`) and
  `components/hermes/patches/0001-upstream-candidates.patch` are unchanged.
  Temporary combined merge `a3a6d57736` verified the Stage 2 rebase across all
  17 waves before `W3-3` advanced with the post-Stage-2 `0014` host-profile
  read-routing hotfix and `W4-6` advanced with the post-Stage-2 `0015`
  skills-config category-cancel hotfix below (only `W1-2` commit 3
  conflict-marker cleanup and `W4-1` and `W4-4` commit-message cleanups
  followed `a3a6d57736` on the other branches, each verified zero-diff on its
  branch tree).
- Evidence lives in `upstream_work/wave-rebase-evidence/v1.1.1/` and
  `upstream_work/wave-rebase-evidence/main/`.
- Standalone upstream candidates added after Stage 2 (outside the 17 active
  waves, pending promotion to wave branches or upstream PRs):
  - `components/hermes/patches/0011-web-extract-keyless-fallback.patch`: skips
    search-only backends during unconfigured `web_extract` autodetection so
    baked-in `ddgs` does not block Hermes's keyless extract ring, and scopes
    direct Firecrawl keyless selection by capability and `keyless_fallback`.
  - `components/hermes/patches/0012-grounded-citations-ingest.patch`: extends
    `grounded-citations` `ingest` for multi-block JSON streams, redirect URL
    priority (`finalUrl` and `metadata.url`), HTTP `>= 400` and `metadata.error`
    classification, Exa and Markdown extractor shapes, and non-source `next`,
    `related`, `entities`, and link-list filtering.
  - `components/hermes/patches/0013-blocked-page-auth-wall.patch`: adds a
    manual auth-wall-redirect check to `blocked-page-recovery/SKILL.md`.
- Synced wave hotfixes added after Stage 2 (already committed on their owning
  wave branches on `origin/main`; fold and drop on next release upgrade when
  `0001-upstream-candidates.patch` is re-exported):
  - `components/hermes/patches/0014-ssh-host-profile-files.patch` (`W3-3`
    `feat/ssh-executor-isolation` commit `c3c6f58980`): routes read-only
    WebApp `/api/fs/*` and `/api/files/{stream,ticket}` requests for existing
    non-symlink host files under the requesting profile's `skills/` (excluding
    dot-prefixed metadata), flat `attachments/`,
    `<document_cache>/native-inputs/<sha256>/`, and
    `cache/generated/{images,videos}/` to the gateway host without lifting
    `HERMES_DASHBOARD_FILES_ROOT`, refuses `POST /api/fs/write-text` with HTTP
    403 across both stock and managed SSH (without dialing SSH), and marks
    those text previews `readOnly: true` from the same routing decision so the
    workspace preview editor hides Edit.
  - `components/hermes/patches/0015-skills-config-category-cancel.patch` (`W4-6`
    `fix/general-bugfixes` commit `5392b5389b`): excludes `ESSENTIAL_SKILLS`
    from configurable category membership and skips unchanged categories in
    `hermes_cli/skills_config.py::_toggle_by_category()` so pressing Escape or
    toggling an unrelated category preserves individually disabled skills in
    untouched mixed categories while allowing categories with essential skills
    to be disabled and re-enabled.
- Next operator action: review the push command and push the refreshed wave
  branches to `fork` when ready to open upstream PRs (do not push or open PRs
  without explicit operator authorization). `ui-tui` `tsc` and Vitest were not
  re-run during Stage 2 because the offline Desktop build image does not carry
  `ui-tui/node_modules`.

## 1. Branches to submit

The working clone is `upstream_work/hermes-agent/`, the fork remote is `fork`
(`git@github.com:mikeperry-tor/hermes-agent.git`), and submission drafts live
under `upstream_work/submissions/`.

| Wave | Theme | Merge base | PRs |
| --- | --- | --- | --- |
| **Wave 1** | Managed-config foundation and standalone executor or placement bug fixes | `main` | `W1-1` through `W1-5` |
| **Wave 2** | Managed policy and security controls on existing features | `W1-1` | `W2-1` through `W2-3` |
| **Wave 3** | Complete SSH executor isolation boundaries | Waves 1-2 | `W3-1` through `W3-3` |
| **Wave 4** | Independent thematic multi-commit PRs (MCP, WebApp, messaging, voice, approval hardening, and general fixes) | `main` | `W4-1` through `W4-6` |

The [checkpoint table](#execution-checkpoints) lists the `origin/main`
(`6f45ed3342`) heads and bases matching the refreshed drafts in
`upstream_work/submissions/W*.md`. See the
[topic inventory](../updates-and-plugins.md#local-preparation-package-dispositions)
for the scope of each branch. WebApp content privacy remains a deferred
design in `deferred-webapp-content-privacy.md`.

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
   - `W3-3` after `W1-1`, `W1-2`, and `W2-1`. If maintainers request smaller
     PRs, keep each skills or cron change with its later fixes and tests.
     Refresh the commit ranges in `W3-3-ssh-executor-isolation.md` after
     rebasing.
4. **Wave 4 (`W4-1` through `W4-6`):** Independent `main`-based PRs with no
   code dependency on Waves 1-3. They can open in any order once `W1-1` lands
   (or carry the contributor email file if opened earlier).
5. **Shared-path conflict rules:** Apply
   [Shared-path conflict rules](../update-workflow.md#shared-path-conflict-rules)
   across rebases and combined merges.
6. **Pre-PR GitHub checks:** Follow upstream
   [CONTRIBUTING.md](https://github.com/NousResearch/hermes-agent/blob/main/CONTRIBUTING.md#pull-request-process)
   and the upstream
   [PR template](https://github.com/NousResearch/hermes-agent/blob/main/.github/PULL_REQUEST_TEMPLATE.md).
   Search open and merged upstream PRs and issues for duplicates before filing,
   use `Fixes #<n>` only when the PR fully closes the issue, evaluate any
   security-sensitive finding against upstream `SECURITY.md`, and strip local
   submission notes and issue drafts from the pasted PR body.
7. **Post-merge downstream cleanup:** Once an official Hermes release includes a
   merged topic, run its native regression tests on the shipped source, rerun
   matching Private Hermes packaged tests, and drop the superseded portion of
   `components/hermes/patches/0001-upstream-candidates.patch` along with any
   wrapper test that only repeats native unit coverage.

## 3. Per-branch verification targets

Run these targets with the container commands in
[Offline Docker verification for upstream branches](../update-workflow.md#offline-docker-verification-for-upstream-branches)
during both Stage 1 (`v1.1.1`) and Stage 2 (`origin/main`). Always include
`scripts/check --base <BASE_SHA>` and `git show --check` on every commit.

| ID | Python test paths | Desktop and TUI checks | Generated artifacts |
| --- | --- | --- | --- |
| `W1-1` | `tests/hermes_cli/test_managed_scope*.py`, `tests/hermes_cli/test_config*.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | None | None |
| `W1-2` | `tests/terminal_backends/test_ssh_environment.py`, `tests/tools/test_file_tools*.py`, `tests/hermes_cli/test_ssh_workspace*.py`, `tests/agent/test_subprocess_env_guard.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | Desktop `tsc`; `ui-tui` `tsc` and touched TUI tests | None |
| `W1-3` | `tests/tools/test_computer_use*.py`, `tests/tools/test_browser*.py`, `tests/bots/desktop/test_bot_desktop*.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | Desktop `tsc` and touched desktop tests | None |
| `W1-4` | Terminal and SSH `cwd` Python tests | Desktop `tsc`, `cwd-tracking.test.ts` (`--project ui-node`), `terminals.test.ts` (`--project ui`), and `apps/desktop/electron/ssh-connection.test.ts` and `windows-remote-lifecycle.test.ts` (`--project electron`) | None |
| `W1-5` | `tests/tools/test_tts_output_placement.py`, `tests/tools/test_tts_output_dir_profile_scope.py`, `tests/tools/test_tts_path_traversal.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` (adjust paths if moved under `speech/` in Stage 2) | None | None |
| `W2-1` | `tests/terminal_backends/test_ssh_environment.py`, `tests/hermes_cli/test_doctor.py`, `tests/hermes_cli/test_managed_scope_env.py`, `tests/hermes_cli/test_ssh_workspace_fs.py`, `tests/ci/test_docs_drift.py` | None | None |
| `W2-2` | `tests/agent/test_context_references.py`, `tests/gateway/test_local_context_ref_turn_text.py`, `tests/ci/test_docs_drift.py` | None | None |
| `W2-3` | Managed tool-denial, prompt-surface, MCP, and worker tests | None | None |
| `W3-1` | All touched `tests/tools/test_browser*.py`, `tests/bots/desktop/test_bot_desktop*.py`, `test_managed_executor_desktop.py`, `tests/ci/test_docs_drift.py`, `tests/ci/test_prompt_surface.py` | None | None |
| `W3-2` | `test_managed_operator_shell.py`, `test_executor_terminal.py`, `test_webapp_relay_proxy.py`, `test_session_shell.py`, `test_session_terminal_cwd_owner.py`, `test_serve_handler_ledger.py`, `test_canonical_wire_contract.py`, `test_generated.py`, `test_docs_drift.py`, `test_prompt_surface.py` | Desktop `tsc` and terminal and gateway Vitest; `ui-tui` `tsc` and `submissionDestinationRenderer.test.tsx` | Regenerate OpenRPC contracts and serve-handler ledger if touched |
| `W3-3` | Touched workspace, delegation, Kanban, media, and skill tests; full `tests/cron/`; `test_serve_handler_ledger.py`, `test_canonical_wire_contract.py`, `test_generated.py`, `test_docs_drift.py`, `test_prompt_surface.py` | Desktop `tsc` and touched workspace Vitest; `ui-tui` `tsc` and `canonicalGateway.test.ts` | Regenerate OpenRPC contracts and serve-handler ledger if touched |
| `W4-1` | Full `tests/tools/mcp/`, prompt surface, docs drift, agent display, and tool guardrail tests | None | None |
| `W4-2` | None | Desktop `tsc`, `fallback.test.ts`, and `status-roles.test.ts` | None |
| `W4-3` | Matrix card, Google Chat, Signal, and SimpleX tests | None | None |
| `W4-4` | STT audio path, OpenAI TTS fallback, gateway voice delivery, and voice schema tests | Desktop `tsc` and voice, settings, and i18n Vitest suites | None |
| `W4-5` | Hook dispatch, cron approval, scheduled browser script, and docs drift tests | None | None |
| `W4-6` | Matrix settings, cron report ledger, mixed-case screenshot repair, saved gateway relay, desktop lease, browser cleanup, and SSH workspace tests | Desktop `tsc` and voice routing, grant, and Gemini tests | None |

## 4. Phased execution plan

Always set `GIT_COMMITTER_NAME="Mike Perry"` and
`GIT_COMMITTER_EMAIL="mikeperry-git@untrusted.systems"` and use clean temporary
worktrees under `upstream_work/worktrees/` for every rebase and combined merge.

### Phases 0 through 2

Use the [release replay workflow](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
for the pre-flight checks, safety refs, topic rebases, combined merge,
and patch export. The [checkpoints](#execution-checkpoints) record the
v1.1.1 replay. Keep all original release refs and the merge history of
`stack-patches/v1.1.1/combined`.

### Phase 3: Post-`v1.1.1` hop onto `origin/main` for upstream submission

Resume here only after the `v1.1.1` stack upgrade passes full-scope audits and
cross-engine qualification and the operator confirms Stage 2 timing:

1. **Verify wave sync** using the [Stage 2 checks](../update-workflow.md#stage-2-hop-qualified-branches-onto-originmain)
   and the [release provenance](#5-packaged-release-provenance). Preserve
   the combined merge history and follow
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades).
2. **Snapshot, fetch `origin/main`, and audit structural moves:** Save
   `backup/v1.1.1/<branch-leaf>` refs for all 17 branches, fetch latest
   `origin/main` (`MAIN_SHA`), and audit `4f19896848..MAIN_SHA` for any
   additional package moves, renames, or newly superseded topics. Refresh
   offline Docker test images if npm or Python test dependencies changed.
3. **Transition checkpoints, rebase, and clean commit history onto `MAIN_SHA`:**
   Transition per-branch checkpoint rows in place per
   [planned pauses and multi-stage transitions](../workflows/planning.md#planned-pauses-and-multi-stage-transitions).
   Rebase all 17 branches onto `MAIN_SHA` in wave dependency order, folding any
   accumulated small fixup commits into their owning logical commits as each
   wave is rebased (never rewriting or force-pushing a branch that already has
   an open PR on `fork` without explicit user authorization). Run
   `scripts/check`, `git show --check`, and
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

### v1.1.1 build provenance

`stack-patches/v1.1.1/combined` (`6322613102`)
includes all 17 local wave branches on Hermes v1.1.1
(`4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`, image index
`sha256:ddd4943cdf27b97202d3d045490bc4413cddfffd7d91ba7b04f06964b977ec6f`,
renderer `sourceHash`
`2dc98b5acb17f3cb60080b3410a6e7133d631e88012fb477ad1e2957f4314d95`). The
[export rules](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
produce `components/hermes/patches/0001-upstream-candidates.patch`
(422 paths, SHA-256
`1f8d966a4a0fae2dbdab3c75a9c142640f68faa2f04eab07b05f4f4e16560a65`).
Standalone patches `0011`-`0014` are folded into `0001` via `W3-3`, `W4-4`, and
`W4-6`. All seven patches (`0001`-`0004` and `0008`-`0010`) apply in order to
the pinned source, and cross-engine qualification is recorded in
[Packaged Hermes qualification](../development.md#packaged-hermes-qualification).

### v1.0.8 build provenance

`stack-patches/v1.0.8/combined` (`3684e0e8ae`)
includes all 17 local wave branches on Hermes v1.0.8
(`a6a705983d77be85fa50121eb5f7768f4f6c321d`, image index
`sha256:9e2becbb852d515be0261ae813bffbfc5bd0389446e90e7518f93b4d58be90a0`,
renderer `sourceHash`
`c1b5d2c3846cf49277a4f9bc665385167bf9d27b4ec481ecee4fb389db2cc783`). The
[export rules](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
produce `components/hermes/patches/0001-upstream-candidates.patch`
(380 paths, SHA-256
`f6a77a2fe5084b319e96af14d1b253086e2472b15c2131d0ad9fb1f6b2c75708`).
All seven patches (`0001`-`0004` and `0008`-`0010`; upstream adopted
`_path_is_public` in `0009`) apply in order to the pinned source (superseded by
the v1.1.1 release above).

### v1.0.6 build provenance

`stack-patches/v1.0.6/combined` (`cfdc4c6123cddfbd93776d92cdfddedc2e441bbe`)
includes all 17 local wave branches on Hermes v1.0.6
(`bfc3c81caa2837c53baa6930c3c9a458b1c0acc0`, image index
`sha256:31757ca295c4f050a47c2712bf9f2dcb5bc5d0ce3478c9709aa730d81388638b`),
including the live-qualification desktop `env` publication fix on `W4-6`
(`a46f34d6b9`). The [export rules](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
produce `components/hermes/patches/0001-upstream-candidates.patch`
(370 paths, SHA-256
`993cfbba4150783cefa0714aad537725ec7c3487fa3a07256b52bcf97235e16f`).
All seven patches apply in order to the pinned source (superseded by the v1.0.8
release above).

### v1.0.2 build provenance

`stack-patches/v1.0.2/combined` (`a61a967fbe16208f55cb1457fc5a7b54d4aedc23`)
in `upstream_work/hermes-agent/` merges all 17 verified `v1.0.2` wave branches
(`W1-1` through `W4-6` under the v1.0.2 numbering) onto
official Hermes v1.0.2 (`750c82d8c6ea29fe0d431cd71d4baef86692eb64`, multiarch
index `sha256:08cb9e4a747055943ab6e7d9c3940c1a622cd032e7bf2f0c63cf9afcb080158a`).
Exporting `750c82d8c6..a61a967fbe` (excluding `tests/`, `website/`,
`apps/docs/`, `contributors/`, `apps/desktop/electron/`,
`ui-tui/src/__tests__/`, `scripts/`, and `cli-config.yaml.example`) produces
`components/hermes/patches/0001-upstream-candidates.patch` (339 paths, SHA-256
`aff9d95af7e8ba12f54fb24b04d5715a6f7382ecb91bd70f379bfad3e78a055f`).

### v1.0.0 build provenance

`stack-patches/v1.0.0/combined` (`8785b73a14bc0c4c3471e1f4e6177f09c5d5468e`)
in `upstream_work/hermes-agent/` merges all 11 verified `v1.0.0` wave branches
(`W1-1` through `W3-3`, listed in [Section 1](#1-branches-to-submit)) onto
official Hermes v1.0.0 (`2e0157dd930767521e3f9ed1a7f61a7b59a0576d`, multiarch
index `sha256:0e964bd756f03328d591d12e5457259fdc494f014defc800dfe36798f9d392a8`).
Exporting `2e0157dd9..8785b73a1` (excluding `tests/`, `website/`,
`contributors/`, `apps/desktop/electron/`, `ui-tui/src/__tests__/`, `scripts/`,
and `cli-config.yaml.example`) produces
`components/hermes/patches/0001-upstream-candidates.patch` (320 paths, SHA-256
`a2f4e5bb75c1c7f887ef27ff1db5c9f0962fc35495f4ff35b8e693c59ee89ab7`).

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
