# Hermes Upstream Preparation Plan

## Objective and status

Prepare the Private Hermes upstream candidate topics in
`upstream_work/hermes-agent/` for clean submission to
`NousResearch/hermes-agent` (`origin`) under author identity
`Mike Perry <mikeperry-git@untrusted.systems>`, while keeping release-pinned
`stack-patches/<release>/combined` replays aligned with packaged Private Hermes
upgrades.

- **Plan path:** `docs/plans/hermes-upstream-prep.md`
- **Wrapper branch and starting commit:** `hermes-v1.0.2` at `c39aa59`
- **Current status:** Stage 1 (`0b92776a3d -> v1.0.2` `750c82d8c6ea29fe0d431cd71d4baef86692eb64`),
  the Private Hermes `v1.0.2` stack upgrade and full cross-engine qualification
  (`stack-patches/v1.0.2/combined` at `a61a967fbe`, `0001-upstream-candidates.patch`
  `aff9d95af7e8`), and Stage 2 Phase 3 (all 17 active wave branches `W1-1`
  through `W4-6` rebased onto `origin/main` `59e88db4b9323b328228fc2cccfb37e8a13d4d18`,
  verified across the combined stack in offline Docker, independently reviewed,
  and with submission drafts refreshed) are complete. Prior heads are
  preserved under `backup/v1.0.2/*`, `backup/0b92776a3d/*`, `backup/v1.0.0/*`,
  `backup/v0.23.5/*`, `backup/04be1bc06/*`, `backup/88a1c1f4b/*`,
  `backup/v0.23.4/*`, `stack-patches/v1.0.2/combined` (`a61a967fbe`),
  `stack-patches/v1.0.0/combined` (`8785b73a1`),
  `stack-patches/v0.23.5/combined` (`5e66fe393`),
  `stack-patches/v0.23.4/combined` (`1cdcf6a54338c0f02b2a09f280a688ff20ad5ad7`),
  and the `v0.23.3` release replay (`1d3dec980055f3bbffaa15e5eabf7a998520d962`).
- **Two-stage `v1.0.2` strategy:** Follow
  [Rebuild the candidate patch for a new release](../update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
  and
  [planned pauses and multi-stage transitions](../workflows/planning.md#planned-pauses-and-multi-stage-transitions):
  - **Stage 1 (`0b92776a3d` -> `v1.0.2` `750c82d8c6ea29fe0d431cd71d4baef86692eb64`):**
    Snapshot `backup/0b92776a3d/*`, rebase `W1-1` through `W3-3` onto `v1.0.2`
    while folding the 4 synced wave hotfix commits (`0014`-`0017`) into their
    owning logical commits on `W2-3`, `W3-1`, and `W3-3`, create and verify the
    6 new Wave 4 branches (`W4-1` through `W4-6`) directly on `v1.0.2`, build
    and review `stack-patches/v1.0.2/combined`, then pause this plan to execute
    the Private Hermes `v1.0.2` stack upgrade (exporting Waves 1-4 into
    `0001-upstream-candidates.patch`, dropping `0011`-`0020`, rebasing
    `0002`-`0004` and `0008`-`0010`, and running full-scope audits and
    cross-engine qualification under
    [docs/update-workflow.md](../update-workflow.md)).
  - **Stage 2 (`v1.0.2` `750c82d8c6` -> latest `origin/main`):** Hold Stage 2
    until Stage 1 packaging, full-scope security and privacy audits, and
    cross-engine qualification complete and the operator confirms Stage 2
    timing. Then verify wave sync, hop `W1-1` through `W4-6` onto latest
    `origin/main`, fold any accumulated small fixup commits into their owning
    logical commits, and refresh submission drafts and wrapper docs.
- **Wave structure:** 4 waves (17 active PRs and 1 deferred design) using
  wave-numbered drafts (`W1-*.md`, `W2-*.md`, `W3-*.md`, `W4-*.md`,
  `deferred-*.md`). Waves 1-3 cover managed configuration and SSH executor
  isolation, keeping each security and isolation boundary whole in a single PR
  with clean, sequential commits so component maintainers can review their
  range or split off a tail cleanly if requested. Wave 4 contains independent
  `main`-based MCP, WebApp Technical-mode, and Matrix card improvements with no
  dependency on Waves 1-3.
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
| Phase 0: Pre-flight, `backup/0b92776a3d/*`, image verification, overlap scan, and patch triage | `v1.0.2` (`750c82d8c6`) | `v1.0.2` (`750c82d8c6`) | `750c82d8c6` (`2e0157dd9 -> 0b92776a3d -> 750c82d8c6 -> 59e88db4b9`) | 11 `backup/0b92776a3d/*` refs saved; official `v1.0.2` digest (`sha256:08cb9e4a7470`), source commit (`750c82d8c6`, `dirty: false`), and renderer `sourceHash` (`46ef4edb54d3`) verified; zero `uv.lock`/`pnpm-lock.yaml` changes | n/a | n/a | Done |
| `W1-1` Managed config | `fix/managed-config` | `v1.0.2` (`750c82d8c6`) | `6d9aad6475` (2 commits) | `scripts/check` 25/25 ok; 119 passed (2 skipped) across 14 files (`W1-W2-batch.log` + `combined-recheck.log`) | `W1-1-managed-config.md` | Clean (fresh subagent; nit fixed) | Done |
| `W1-2` SSH workspace fixes | `fix/ssh-workspace` | `v1.0.2` (`750c82d8c6`) | `6b4f6503b9` (6 commits) | `scripts/check` 25/25 ok; 14 Python files passed (`W1-2.log`); `test_ssh_sync_browser_profile.py` re-verified after `browser-profile.hermes-launch.lock` exclude; `ui-tui` `tsc` and 28/28 | `W1-2-ssh-workspace-fixes.md` | Clean (fresh subagent) | Done |
| `W1-3` Desktop and browser fixes | `fix/executor-desktop-browser` | `v1.0.2` (`750c82d8c6`) | `5f806a8295` (3 commits) | `scripts/check` 25/25 ok; 145/145 Python across 8 touched files (`W2-W3-batch.log`); `test_browser_sandbox_stop_identity.py` re-verified after `_CLEAR_STALE_SINGLETON` flattened-cmdline fix | `W1-3-executor-desktop-browser-fixes.md` | Clean (fresh subagent) | Done |
| `W1-4` Literal SSH and OSC 7 `cwd` | `fix/terminal-ssh-cwd` | `v1.0.2` (`750c82d8c6`) | `4137ce99d9` (1 commit) | `scripts/check` 25/25 ok; Desktop UI and Electron Vitest passed in `combined-ui-tui.log` | `W1-4-terminal-ssh-cwd.md` | Clean (fresh subagent) | Done |
| `W1-5` Speech output placement | `fix/tts-output-placement` | `v1.0.2` (`750c82d8c6`) | `06076819dc` (1 commit) | `scripts/check` 25/25 ok; 18/18 passed across 5 files (`W1-W2-batch.log`) | `W1-5-tts-output-placement.md` | Clean (fresh subagent) | Done |
| `W2-1` Explicit SSH client config | `feat/ssh-client-config` | Rebased `W1-1` (`6d9aad6475`) | `435b1fc557` (1 commit) | `scripts/check` 25/25 ok; focused SSH/terminal doctor tests 6/6 passed (`W2-W3-batch.log`) | `W2-1-ssh-client-config.md` | Clean (fresh subagent) | Done |
| `W2-2` URL reference opt-out | `feat/url-reference-fetching` | Rebased `W1-1` (`6d9aad6475`) | `cf0539c324` (1 commit) | `scripts/check` 25/25 ok; 69/69 passed across 3 files (`W2-W3-batch.log`) | `W2-2-url-reference-fetching.md` | Clean (fresh subagent) | Done |
| `W2-3` Managed tool denials | `feat/managed-tool-denials` | Rebased `W1-1` (`6d9aad6475`) | `b9369911b6` (6 commits; `0015` folded) | `scripts/check` 25/25 ok; 128/128 passed across 5 files including `test_prompt_surface.py` (`W23-W3-W4-batch.log`) | `W2-3-managed-tool-denials.md` | Clean (fresh subagent) | Done |
| `W3-1` Executor desktop and browser | `feat/executor-desktop-placement` | Rebased `W2-1` and `W1-3` | `769146421e` (4 commits; `0016` folded) | `scripts/check` 25/25 ok; 100/100 passed across 5 files (`W3-W4-batch.log`) | `W3-1-executor-desktop-placement.md` | Clean (fresh subagent) | Done |
| `W3-2` Operator shells and terminals | `feat/webapp-executor-terminals` | Rebased `W1-1` and `W1-4` | `7d284143fa` (6 commits) | `scripts/check` 25/25 ok; 117/117 passed across 7 files (`W32-W4-batch.log` + `combined-recheck.log`) | `W3-2-webapp-executor-terminals.md` | Clean (fresh subagent; finding fixed) | Done |
| `W3-3` Managed SSH isolation (workspaces, skills, and cron) | `feat/ssh-executor-isolation` | Rebased `W2-1` and `W1-2` | `dd09939c24` (10 commits; `0014` and `0017` folded before skills and cron tails) | `scripts/check` 25/25 ok; 134/134 passed across 9 files (`W33-W4-batch.log` + `combined-recheck.log`) | `W3-3-ssh-executor-isolation.md` | Clean (fresh subagent; finding fixed) | Done |
| `W4-1` MCP probe redirect boundary | `fix/mcp-probe-redirects` | `v1.0.2` (`750c82d8c6`) | `4b8a42b89d` (1 commit, from `0011`) | `scripts/check` 25/25 ok; 12/12 passed across 2 files (`W4-batch.log`) | `W4-1-mcp-probe-redirects.md` | Clean (fresh subagent) | Done |
| `W4-2` MCP 2026-07-28 keepalive | `fix/mcp-stateless-keepalive` | `v1.0.2` (`750c82d8c6`) | `15d5f3a03e` (1 commit, from `0020`) | `scripts/check` 25/25 ok; 22/22 passed (`W4-batch.log`) | `W4-2-mcp-stateless-keepalive.md` | Clean (fresh subagent) | Done |
| `W4-3` MCP server instructions | `feat/mcp-server-instructions` | `v1.0.2` (`750c82d8c6`) | `22ce3f622b` (1 commit, from `0012`) | `scripts/check` 25/25 ok; 19/19 passed across 3 files (`W43-46-batch.log`) | `W4-3-mcp-server-instructions.md` | Clean (fresh subagent) | Done |
| `W4-4` Unwrapped model-facing MCP results | `feat/mcp-unwrap-result` | `v1.0.2` (`750c82d8c6`) | `5d30e1faea` (1 commit, from `0013` backend) | `scripts/check` 25/25 ok; 129/129 passed (2 skipped) across all 17 `tests/tools/mcp/` files (`W44-46-batch.log`) | `W4-4-mcp-unwrap-result.md` | Clean (fresh subagent) | Done |
| `W4-5` WebApp Technical-mode JSON highlighting | `feat/webapp-technical-json-highlighting` | `v1.0.2` (`750c82d8c6`) | `436377c908` (1 commit, from `0013` frontend and `0018`) | `scripts/check` 25/25 ok; 28/28 `ui-node` Vitest passed (`W4-5-vitest.log`) | `W4-5-webapp-technical-json-highlighting.md` | Clean (fresh subagent) | Done |
| `W4-6` Matrix WebApp card and E2EE setup | `feat/matrix-advanced-card-env` | `v1.0.2` (`750c82d8c6`) | `a4ea23fca0` (1 commit, from `0019`) | `scripts/check` 25/25 ok; 5/5 passed across 2 files (`W4-6.log` + `combined-recheck.log`) | `W4-6-matrix-advanced-card-env.md` | Clean (fresh subagent; nit fixed) | Done |
| Phase 2: Combined `v1.0.2` replay, `stack-patches/v1.0.2/combined`, and review | `stack-patches/v1.0.2/combined` | `v1.0.2` (`750c82d8c6`) | `a61a967fbe` (526 files) | `scripts/check` 25/25 ok (484 files, 0 blocking, 2 advisory); 46 Python files (619/619, 3 skipped), 15 recheck files (172/172, 1 skipped), and 9/9 updated `W1-2` and `W1-3` browser tests; 10 Desktop and Electron Vitest files (303/303, 4 skipped); `ui-tui` `tsc` and 44/44; OpenRPC and ledger zero diff | n/a | Clean (fresh subagent; 3 findings and 2 nits fixed and re-verified) | Done |
| Pause: Private Hermes `v1.0.2` stack upgrade and cross-engine qualification | `0001-upstream-candidates.patch` and wrapper pin | `v1.0.2` (`750c82d8c6`) | `a61a967fbe` -> `0001` (`aff9d95af7e8`) | macOS Docker Desktop ARM64, Debian 13 native Linux Docker ARM64, and Debian 13 rootless Podman ARM64 passed `make check` (308 tests), `tests/hermes_build.py`, `make test`, `make webapp-test`, `make computer-use-test`, `make browser-use-test`, `make onion-test`, `make storage-test`, `make images-test`, `make plugins-test`, `make x402_treazury-test`, and all 5 standalone smoke scripts (`bind_mount_smoke.py`, `capability_bootstrap.py`, `context_refs_smoke.py`, `desktop_startup_smoke.py`, `desktop_tools_smoke.py`); macOS passed `make hermes-ui-test` (439 tests across 22 files); rootless Podman passed `make podman-paths-test` (39/39) | n/a | Clean (fresh subagent) | Done |
| Phase 3: Verify wave sync, clean history, and hop `W1-1` through `W4-6` onto `origin/main` | `W1-1` through `W4-6` plus combined check | `origin/main` (`59e88db4b9`) | 17 branches rebased (`backup/v1.0.2/*` saved); combined check `61b352fcac` (deleted after verification) | `scripts/check --base 59e88db4b9` 25/25 ok (481 files, 0 blocking, 2 advisory); 27 focused Python suites (486 passed, 12 skipped, 0 failed); Desktop `tsc --noEmit` (0 errors) and 17 Desktop and Electron Vitest files (432 passed, 4 skipped); `ui-tui` `hermes-ink` build, `tsc --noEmit`, and 3 Vitest files (44/44); OpenRPC and `serve_handler_ledger.json` zero diff | All 17 `W*.md` drafts refreshed | Clean (fresh subagent; draft SHAs, paths, and counts fixed) | Done |

#### Open findings and next action

- **Next action:** Review and push the 17 `origin/main`-based submission
  branches (`W1-1` through `W4-6`) and `stack-patches/v1.0.2/combined`
  (`a61a967fbe`) to `fork` (`git@github.com:mikeperry-tor/hermes-agent.git`),
  then open upstream PRs in wave order (starting with `W1-1`
  `fix/managed-config`) using the refreshed drafts under
  `upstream_work/submissions/W*.md`.
- **Standalone candidates pending wave triage:**
  - `components/hermes/patches/0011-stt-audio-marker.patch` (adds
    `stt.include_audio_path` with the `HERMES_STT_INCLUDE_AUDIO_PATH`
    environment fallback to omit the trailing `[User sent audio: <path>]` line
    after successful voice transcription. Slack and Mattermost audio uploads
    retain their paths. Private Hermes defaults
    `HERMES_STT_INCLUDE_AUDIO_PATH=false` in `compose.yaml` while keeping
    upstream's default `true`).
  - `components/hermes/patches/0012-signal-attachment-data-uri.patch` (encodes
    outbound Signal attachments as inline data URIs and converts voice notes
    from both `text_to_speech` and `/voice on` to AAC in M4A without a filename
    for Signal iOS).
  - `components/hermes/patches/0013-tts-opus-fallback.patch` (switches to MP3
    on OpenAI-compatible format, Opus encoder, and sample rate errors before the SDK
    retries, then uses Hermes's local Ogg/Opus conversion).
  - `components/hermes/patches/0014-google-chat-audio-mime.patch` (sets the
    Google Chat audio upload type from the file extension).
  - `components/hermes/patches/0015-simplex-transfers.patch` (shares files
    with a separate SimpleX daemon through an opt-in directory).
  - `components/hermes/patches/0017-pre-tool-call-fail-closed.patch` (fails
    closed with a warning and block verdict when `_dispatch_pre_tool_call_hooks`
    raises in `tools/calls.py`, `agent/tool_executor.py`, or
    `agent/agent_runtime_helpers.py`).
  - `components/hermes/patches/0018-cron-smart-approval.patch` (adds `smart`
    and `always_llm` modes to `approvals.cron_mode`, adds
    `approvals.cron_smart_policy`, binds per-run approval session keys in
    `_CronRunScope`, and passes the raw cron job prompt inside
    `<cron_job_task>` for guardian scope review).
  - `components/hermes/patches/0019-voice-reply-delivery.patch` (restores
    `[[audio_as_voice]]` when a model echoes a current-turn voice-compatible
    `text_to_speech` `MEDIA:` path without the marker, and adds a per-turn
    auto-TTS mode sidecar note on state changes).
  Promote these to later wave branches on the next release upgrade or drop them
  if upstream adopts equivalent changes.
- **One-time test migration on the next release upgrade:** Audit existing
  Private Hermes `tests/` for behavioral tests of upstream candidates that
  predate
  [test ownership for upstream candidates](../update-workflow.md#test-ownership-for-upstream-candidates),
  move them onto the owning wave branches or standalone `00NN` patches, and keep
  Private Hermes tests focused on built-image smoke checks and wrapper
  integration (remove this item once completed).

## 1. Branches to submit

The working clone is `upstream_work/hermes-agent/`, the fork remote is `fork`
(`git@github.com:mikeperry-tor/hermes-agent.git`), and submission drafts live
under `upstream_work/submissions/`.

Wave 1 contains independent `main`-based fixes and the managed-config
foundation. Wave 2 contains standalone controls built on `W1-1` that operate on
existing Hermes features immediately without requiring Wave 3. Wave 3 contains
the three complete executor-isolation boundaries, each introducing its own
configuration keys alongside all consumers that enforce them. Wave 4 contains
independent `main`-based MCP, WebApp Technical-mode, and Matrix card
improvements with no dependency on Waves 1-3.

| ID | Draft (`upstream_work/submissions/`) | Local branch | Current head (`origin/main` `59e88db4b9` base) | Review base | Current scope (`base..HEAD`) | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `W1-1` | `W1-1-managed-config.md` | `fix/managed-config` | `1af44cd304` | `origin/main` (`59e88db4b9`) | 2 commits | Verified on `origin/main`; carries `contributors/emails/mikeperry-git@untrusted.systems`. |
| `W1-2` | `W1-2-ssh-workspace-fixes.md` | `fix/ssh-workspace` | `9291d06e0e` | `origin/main` (`59e88db4b9`) | 6 commits | Verified on `origin/main` (adapted to `tools/builtin/files/` and `FileLedger`). |
| `W1-3` | `W1-3-executor-desktop-browser-fixes.md` | `fix/executor-desktop-browser` | `f938fc409d` | `origin/main` (`59e88db4b9`) | 3 commits | Verified on `origin/main` (includes `_CLEAR_STALE_SINGLETON` NUL normalization). |
| `W1-4` | `W1-4-terminal-ssh-cwd.md` | `fix/terminal-ssh-cwd` | `c7c7cc9852` | `origin/main` (`59e88db4b9`) | 1 commit | Verified on `origin/main`. |
| `W1-5` | `W1-5-tts-output-placement.md` | `fix/tts-output-placement` | `228ba8d237` | `origin/main` (`59e88db4b9`) | 1 commit | Verified on `origin/main`. |
| `W2-1` | `W2-1-ssh-client-config.md` | `feat/ssh-client-config` | `051b836bae` | `W1-1` (`1af44cd304`) | 1 commit | Verified on `origin/main`; enables `terminal.ssh_config` via `hermes_cli/terminal_env.py`. |
| `W2-2` | `W2-2-url-reference-fetching.md` | `feat/url-reference-fetching` | `06ff19d355` | `W1-1` (`1af44cd304`) | 1 commit | Verified on `origin/main`; enables `context_references.fetch_urls: false`. |
| `W2-3` | `W2-3-managed-tool-denials.md` | `feat/managed-tool-denials` | `77d1bb6fd0` | `W1-1` (`1af44cd304`) | 6 commits (`0015` folded) | Verified on `origin/main`; 6 linear commits enabling `tools.disabled`. |
| `W3-1` | `W3-1-executor-desktop-placement.md` | `feat/executor-desktop-placement` | `164b494228` | `W2-1` and `W1-3` | 5 commits | The RFB profile fix passes 25 checks and 109 tests. The v1.0.2 package carries it in `0016-rfb-profile-scope.patch`. |
| `W3-2` | `W3-2-webapp-executor-terminals.md` | `feat/webapp-executor-terminals` | `197d10e1a6` | `W1-1` and `W1-4` | 6 commits | Verified on `origin/main`; 6 sequential commits (adapted to `runsElsewhere` and `host_terminal` surface policy). |
| `W3-3` | `W3-3-ssh-executor-isolation.md` | `feat/ssh-executor-isolation` | `3892bac265` | `W2-1` and `W1-2` | 10 commits (`0014` and `0017` folded) | Verified on `origin/main`; 10 sequential commits with splittable skills #9 and cron #10 tails. |
| `W4-1` | `W4-1-mcp-probe-redirects.md` | `fix/mcp-probe-redirects` | `64e693f95c` | `origin/main` (`59e88db4b9`) | 1 commit (from `0011`) | Verified on `origin/main`. |
| `W4-2` | `W4-2-mcp-stateless-keepalive.md` | `fix/mcp-stateless-keepalive` | `956a3878f6` | `origin/main` (`59e88db4b9`) | 1 commit (from `0020`) | Verified on `origin/main`. |
| `W4-3` | `W4-3-mcp-server-instructions.md` | `feat/mcp-server-instructions` | `427b8a62f6` | `origin/main` (`59e88db4b9`) | 1 commit (from `0012`) | Verified on `origin/main`. |
| `W4-4` | `W4-4-mcp-unwrap-result.md` | `feat/mcp-unwrap-result` | `a96fe8d3b7` | `origin/main` (`59e88db4b9`) | 1 commit (from `0013` backend) | Verified on `origin/main`. |
| `W4-5` | `W4-5-webapp-technical-json-highlighting.md` | `feat/webapp-technical-json-highlighting` | `8b7266e3b8` | `origin/main` (`59e88db4b9`) | 1 commit (from `0013` frontend and `0018`) | Verified on `origin/main`. |
| `W4-6` | `W4-6-matrix-advanced-card-env.md` | `feat/matrix-advanced-card-env` | `4661e09b45` | `origin/main` (`59e88db4b9`) | 1 commit (from `0019`) | Verified on `origin/main`. |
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
during both Stage 1 (`v1.0.2`) and Stage 2 (`origin/main`). Always include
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
| `W4-1` | `tests/tools/mcp/test_mcp_http_lifecycle.py`, `tests/tools/mcp/test_mcp_pure_contracts.py`, and new redirect-probe unit tests | None | None |
| `W4-2` | `tests/tools/mcp/test_mcp_keepalive_probe.py` | None | None |
| `W4-3` | `tests/tools/mcp/test_mcp_pure_contracts.py`, new MCP server-instructions system-prompt tests, `tests/ci/test_prompt_surface.py`, `tests/ci/test_docs_drift.py` | None | None |
| `W4-4` | Full `tests/tools/mcp/`, `tests/agent/test_display*.py` and `tests/agent/test_tool_guardrails*.py` (or focused MCP failure classification tests) | None | None |
| `W4-5` | None | Desktop `tsc`, `fallback.test.ts`, and `status-roles.test.ts` (`--project ui`) | None |
| `W4-6` | Messaging catalog, `setup_hidden_env`, and scoped Matrix enablement Python tests; `tests/ci/test_docs_drift.py` | Desktop `tsc` and touched messaging tests (`--project ui`) | None |

## 4. Phased execution plan

Always set `GIT_COMMITTER_NAME="Mike Perry"` and
`GIT_COMMITTER_EMAIL="mikeperry-git@untrusted.systems"` and use clean temporary
worktrees under `upstream_work/worktrees/` for every rebase and combined merge.

### Phase 0: Pre-flight, safety refs, overlap scan, and patch triage (`0b92776a3d -> v1.0.2`)

1. **Snapshot `0b92776a3d` heads locally:** Create read-only backup refs
   `backup/0b92776a3d/<branch-leaf>` for all 11 existing branches (`W1-1`
   through `W3-3`) in `upstream_work/hermes-agent/`.
2. **Verify `v1.0.2` ancestry, image metadata, and worktree hygiene:** Confirm
   `git -C upstream_work/hermes-agent rev-parse v1.0.2^{commit}` equals
   `750c82d8c6ea29fe0d431cd71d4baef86692eb64`, confirm linear ancestry
   `2e0157dd9 -> 0b92776a3d -> 750c82d8c6 -> origin/main`, verify the official
   `nousresearch/hermes-agent:v1.0.2` image digest, source stamp, and renderer
   hash, check `nousresearch/hermes-sandbox` tags, and prune stale worktrees.
   Do not modify prior `stack-patches/*` or `backup/*` refs.
3. **Scan `0b92776a3d..750c82d8c6` overlaps and build inputs:** Check commits in
   `0b92776a3d..750c82d8c6` against `W1-1` through `W3-3`, promoted Wave 4
   patches (`0011`-`0013`, `0018`-`0020`), and retained downstream patches
   (`0002`-`0004`, `0008`-`0010`) to identify superseded fixes, behavioral
   conflicts, and dependency changes in `pyproject.toml`, `uv.lock`, root
   `package.json`, `pnpm-lock.yaml`, `apps/desktop/package.json`, and
   `ui-tui/package.json` affecting the offline Docker test images or wrapper
   Dockerfile.
4. **Phase 0 gate:** `backup/0b92776a3d/*` refs saved, `v1.0.2` (`750c82d8c6`)
   verified, overlap and build-input notes recorded, and Phase 0 marked `Done`
   in `### Execution checkpoints`.

### Phase 1: Rebase `W1-1` through `W3-3` and create `W4-1` through `W4-6` on `v1.0.2` (`750c82d8c6`)

Rebuild `private-hermes-executor-access-native-tests:local` and
`private-hermes-webapp-build:qualification` first if Phase 0 detects Python or
npm lockfile changes. Save Phase 1 verification logs under
`upstream_work/wave-rebase-evidence/v1.0.2/`.

1. **Wave 1 (base = `750c82d8c6`):** Rebase `W1-1` through `W1-5` onto
   `750c82d8c6`, preserving sequential commits.
2. **Wave 2 (base = rebased `W1-1`):** Rebase `W2-1`, `W2-2`, and `W2-3` onto
   rebased `W1-1`. On `W2-3`, fold trailing hotfix commit `8e0316973f` (`0015`)
   into its owning logical commits (`c718c3e579` for skill gating and
   `d5cb500ec3` for `focus_pane` schema refresh), restoring 6 clean commits.
3. **Wave 3 (clean prerequisite bases on `750c82d8c6`):**
   - `W3-1` onto a clean merge of rebased `W2-1` and `W1-3`, folding trailing
     hotfix commit `43e3e932d7` (`0016`) into `c03fdbeaec` (`feat(desktop): ...`)
     to restore 4 clean commits.
   - `W3-2` onto a clean merge of rebased `W1-1` and `W1-4` (6 sequential
     commits; regenerate OpenRPC contracts and serve-handler ledger inside
     Docker if touched).
   - `W3-3` onto a clean merge of rebased `W1-1`, `W1-2`, and `W2-1`, folding
     trailing hotfix commits `ac7922d792` (`0014`) and `4c66f61376` (`0017`)
     into their owning commits before the splittable skills (#9) and cron (#10)
     tails to restore 10 clean commits (regenerate OpenRPC contracts and
     serve-handler ledger inside Docker if touched).
4. **Wave 4 (base = `750c82d8c6`, independent of Waves 1-3):** Create `W4-1`
   through `W4-6` directly on `750c82d8c6` from `0011`-`0013` and `0018`-`0020`
   (splitting `0013` into backend `W4-4` and frontend `W4-5` combined with
   `0018`, rebasing `W4-2` over `ef18c9bd0d`, and updating `tests/tools/mcp/*`
   for `W4-4`), with native upstream unit tests and submission drafts under
   `upstream_work/submissions/W4-*.md`.
5. **Phase 1 gate:** All 17 active branches pass `scripts/check` (0 blocking,
   including `ty-gate`), `git show --check` on every commit, and their
   [Section 3](#3-per-branch-verification-targets) Docker checks; checkpoint
   rows updated and committed.

### Phase 2: Combined `v1.0.2` replay, review, and pause for stack upgrade

1. **Build and verify `stack-patches/v1.0.2/combined`:** Merge all 17
   `v1.0.2`-based wave branches (`W1-1` through `W4-6`) onto `750c82d8c6`
   (keeping the 17 individual branches untouched), resolve shared paths per
   [Shared-path conflict rules](../update-workflow.md#shared-path-conflict-rules),
   and run `scripts/check --base 750c82d8c6`, cross-topic Python tests, and
   Desktop and `ui-tui` `tsc --noEmit` plus Vitest.
2. **Independent subagent review:** Spawn a fresh read-only subagent to audit
   all 17 `v1.0.2` branches (`750c82d8c6..HEAD`) and
   `stack-patches/v1.0.2/combined` for commit cleanliness, `scripts/check`
   results, absence of leaked wrapper paths, and parity against
   `backup/0b92776a3d/*` and the promoted `0011`-`0020` patches.
3. **Pause for the Private Hermes `v1.0.2` stack upgrade:** Resolve any review
   findings, update this plan in place per
   [planned pauses and multi-stage transitions](../workflows/planning.md#planned-pauses-and-multi-stage-transitions),
   and commit. Then execute the Private Hermes `v1.0.2` stack upgrade under
   [docs/update-workflow.md](../update-workflow.md): audit
   `2e0157dd9..750c82d8c6`, update `components/hermes/Dockerfile` and
   `verify-build.mjs`, export `0001-upstream-candidates.patch` from
   `stack-patches/v1.0.2/combined`, drop standalone patches `0011`-`0020`,
   rebase remaining downstream patches (`0002`-`0004` and `0008`-`0010`), run
   full-scope security and privacy audits, and run live cross-engine
   qualification on macOS Docker Desktop ARM64, native Linux Docker
   (`ssh debvml`), and rootless Podman (`ssh debvml`) including populated
   `v1.0.0 -> v1.0.2` migration.
4. **Resume handoff from the `v1.0.2` upgrade:** Any candidate-topic fix
   discovered during `v1.0.2` qualification or daily use must follow
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades)
   (committed directly on the owning wave branch on `750c82d8c6`, re-merged
   into `stack-patches/v1.0.2/combined`, and re-exported into
   `0001-upstream-candidates.patch`). When the stack upgrade completes, update
   `Current status`, mark the `Pause` row `Done` with the `v1.0.2` wrapper
   commit SHA, and add `### v1.0.2 build provenance` to
   [Section 5](#5-packaged-release-provenance).

### Phase 3: Post-`v1.0.2` hop onto `origin/main` for upstream submission

Resume here only after the `v1.0.2` stack upgrade passes full-scope audits and
cross-engine qualification and the operator confirms Stage 2 timing:

1. **Verify wave sync before hopping:** Confirm `stack-patches/v1.0.2/combined`
   contains no commits outside `W1-1` through `W4-6` and that any `00NN-*.patch`
   hotfixes targeting active wave topics are already present on their owning
   wave branches per
   [Maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades).
2. **Snapshot, fetch `origin/main`, and audit structural moves:** Save
   `backup/v1.0.2/<branch-leaf>` refs for all 17 branches, fetch latest
   `origin/main` (`MAIN_SHA`), and audit `750c82d8c6..MAIN_SHA` for any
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

### v1.0.2 build provenance

`stack-patches/v1.0.2/combined` (`a61a967fbe16208f55cb1457fc5a7b54d4aedc23`)
in `upstream_work/hermes-agent/` merges all 17 verified `v1.0.2` wave branches
(`W1-1` through `W4-6`, listed in [Section 1](#1-branches-to-submit)) onto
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
