# Managed SSH Tool, Spillover, and Prompt Parity Plan

## Objective and status

Eliminate the remaining host and executor filesystem mismatches across Hermes
Agent tools, cache sync, `MEDIA:` delivery, tool schemas, and prompt guidance
under Private Hermes's managed SSH executor isolation, for both
`COMPUTER_USE_ENABLED=true` and `COMPUTER_USE_ENABLED=false`.

- **Plan path:** `docs/plans/managed-ssh-tool-parity.md`
- **Wrapper branch and starting commit:** `main` at `42e647c`
- **Pinned Hermes image and source:** Official Hermes `v1.0.0`
  (`2e0157dd930767521e3f9ed1a7f61a7b59a0576d`,
  `stack-patches/v1.0.0/combined` at `8785b73a14`, downstream patches
  `0001` through `0014`)
- **Upstream wave branch baselines (`origin/main` `0b92776a3d` in `upstream_work/hermes-agent/`):**
  - `W2-3` (`feat/managed-tool-denials`): `4ee15126ab`
  - `W3-1` (`feat/executor-desktop-placement`): `ff469e945a`
  - `W3-3` (`feat/ssh-executor-isolation`): `ac7922d792`
- **Current status:** Pre-implementation design review complete (all 5 material
  findings and 3 simplifications incorporated); ready for Phase 1.
- **Related plans:** Coordinates with
  [hermes-upstream-prep.md](hermes-upstream-prep.md) (Stage 2 complete; wave
  branches are on `origin/main` while the running stack is on `v1.0.0`). Per
  [maintaining candidate fixes between upgrades](../update-workflow.md#maintaining-candidate-fixes-between-upgrades),
  every candidate fix lands on its owning `origin/main` wave branch and ships
  for the running `v1.0.0` stack as a narrow numbered patch (`0015`--`0017`),
  keeping `0001-upstream-candidates.patch` frozen.

## Agent handoff protocol

If an agent resumes this plan mid-execution:

1. Run these read-only checks to reconcile the checkout with the table below:
   ```sh
   git status -s
   git log -n 5 --oneline
   git -C upstream_work/hermes-agent for-each-ref \
     --format='%(refname:short) %(objectname:short) %(subject)' \
     refs/heads/feat/managed-tool-denials \
     refs/heads/feat/executor-desktop-placement \
     refs/heads/feat/ssh-executor-isolation
   ```
2. Skip any row marked `Done` whose recorded commits and validation evidence
   match the checkout.
3. Use [Offline Docker verification for upstream branches](../update-workflow.md#offline-docker-verification-for-upstream-branches)
   (`private-hermes-executor-access-native-tests:local`, `--network none`,
   UID `10000`) for upstream `scripts/check` and Python unit tests, and
   `make check`, `tests/hermes_build.py`, `make test`, `make computer-use-test`,
   `make browser-use-test`, and `make webapp-test` for packaged verification.
4. Update the checkpoint table in place and prune resolved bullets under
   `#### Open findings and next action`.

### Execution checkpoints

| Phase or item | Target | Commit or ref | Validation | Review | Status |
| --- | --- | --- | --- | --- | --- |
| Design review gate | `docs/plans/managed-ssh-tool-parity.md` | Committed plan | n/a | Clean (fresh subagent; 5 findings and 3 simplifications resolved) | Done |
| Phase 1: Wrapper environment hints and `desktop_platform_hint()` | `components/hermes/managed_policy.py`, `components/hermes/external_content.py`, `tests/` | Pending | Pending (`make check`, `tests/hermes_build.py`) | Pending | Pending |
| Phase 2: `W2-3` skill gates and `focus_pane` schema rewriter | `feat/managed-tool-denials`, `0015-managed-tool-denials-parity.patch`, `components/hermes/Dockerfile` | Pending | Pending (`scripts/check`, upstream tests, `tests/hermes_build.py`) | Pending | Pending |
| Phase 3: `W3-1` `elements_file` sync and path translation | `feat/executor-desktop-placement` and `0016-executor-desktop-spill.patch` | Pending | Pending (`scripts/check`, upstream tests, `make computer-use-test`) | Pending | Pending |
| Phase 4: `W3-3` spillovers, transcripts, `tts_tool`, `MEDIA:`, sync hardening, and wording | `feat/ssh-executor-isolation` and `0017-ssh-executor-tool-parity.patch` | Pending | Pending (`scripts/check`, upstream tests, `tests/hermes_build.py`, `make test`, `make computer-use-test`, `make browser-use-test`, `make webapp-test`) | Pending | Pending |
| Final combined review and cleanup | Net diff from `42e647c..HEAD` and wave commits | Pending | Pending (full suite and cross-engine status) | Pending | Pending |

#### Open findings and next action

- **Next action:** Execute Phase 1 (`components/hermes/managed_policy.py` and
  `components/hermes/external_content.py`) and run `make check` and
  `tests/hermes_build.py`.

---

## Intent and scope

### Observed mismatches (from dual read-only audits)

1. **Wrapper environment and `MEDIA:` prompt hints (both `true` and `false`):**
   - `desktop_platform_hint()` in `components/hermes/external_content.py`
     describes `MEDIA:/absolute/path/to/file` without stating that
     executor-created files must live under the selected SSH workspace
     (`/workspace/...`); `/api/fs/*` returns HTTP 403 for `/tmp` or `~`.
   - Bundled skills (`pdf/references/ocr-extraction.md`,
     `product-price-monitor`, `competitor-news-monitor`, `architecture-diagram`,
     `hermes-agent`, `computer-use`, `dogfood`, `p5js`, and `claude-design`)
     instruct `write_file` to `~/...` or `~/.hermes/...`, `vision_analyze` on
     `$TMPDIR`, `hermes` CLI commands inside `terminal`, `open` or `xdg-open`,
     or driving the user's host desktop.
2. **`W2-3` managed tool-denial gaps:**
   - `skills/autonomous-ai-agents/computer-use/SKILL.md` and
     `skills/software-development/dogfood/SKILL.md` omit `requires_tools`, so
     both remain advertised in `<available_skills>` when
     `COMPUTER_USE_ENABLED=false` disables `computer_use` and `browser_exec`.
   - `tools/focus_pane_tool.py` advertises `for URLs/files use desktop_preview`
     even when `desktop_preview` is disabled in private content modes
     (`tor_proxied`, `ask`, and `off`), because `tools/schemas.py` has no
     dynamic rewriter for `focus_pane`.
3. **`W3-1` desktop spillover bug (`COMPUTER_USE_ENABLED=true`):**
   - `tools/computer_use/tool.py` (`_spill_elements_to_file`) writes truncated
     accessibility and set-of-mark element trees to
     `/opt/data/cache/computer_use/elements_<uuid>.json` and instructs
     `read_file` and `search_files` on that path, but `cache/computer_use` is
     not in `terminal_backends/credential_files.py` (`_CACHE_DIRS`) and
     `elements_file` is never translated to an executor path.
4. **`W3-3` managed SSH tool, spillover, `MEDIA:`, and sync bugs (both `true` and `false`):**
   - `tools/code_execution_tool.py` (`_truncate_stdout_text`,
     `_spill_full_stdout`) and `tools/code_kernel.py` (`_sanitize_cell_spill`)
     write oversized stdout to `/opt/data/cache/exec/stdout-<digest>.txt` and
     instruct `read_file` on that host path; `cache/exec` (legacy alias
     `exec_spill`) is not in `_CACHE_DIRS` and is never translated.
   - `tools/results.py` (`_is_host_side_env`) returns `True` when `env is None`
     on a cold session before any SSH command has run, emitting raw
     `/opt/data/cache/spillover/<id>.txt` instead of the executor path. In
     `_sandbox_visible_spillover_path`, `shlex.quote("~/.hermes/...")` prevents
     tilde expansion in `test -r`, forcing a duplicate write to
     `/tmp/hermes-results/`.
   - `agent/subagents/live_log.py` (`create_live_transcripts`) returns raw
     `/opt/data/cache/delegation/live/<id>/task-<n>.log` paths while telling
     the model to read or `tail -f` them.
   - `tools/tts_tool.py`: `W1-5` (`fix/tts-output-placement`) already removed
     model-supplied `output_path`, so audio always lands under `cache/audio`,
     but the result omits `agent_visible_audio` for executor shell tools.
   - `gateway/media_repair.py` (`tool_produced_media_paths`) omits
     `browser_exec`'s `screenshot_path`
     (`/opt/data/cache/browser-use/screenshots/...`), and
     `gateway/ssh_media.py` (`validated_delivery_path`) with
     `gateway/outbound/send.py` (`_handle_send`) drops
     `MEDIA:/opt/data/cache/...` in `send_message` (which omits `approved=`)
     and in multi-turn references to prior-turn cache artifacts.
   - `terminal_backends/file_sync.py` (`_SYNC_INTERVAL_SECONDS = 5`) causes
     `cache/web`, `cache/delegation`, and `cache/pruned` writes to race with an
     immediate `read_file("~/.hermes/cache/...")` when another SSH command ran
     within 5 seconds.
   - `terminal_backends/ssh.py` (`upload_only_remote_roots`) currently lists
     only skill directories, allowing `FileSyncManager.sync_back()` on teardown
     to copy executor-modified files from `~/.hermes/cache/*` back into host
     `/opt/data/cache/*`.
   - `tools/image_source.py` (`read_managed_media_path`) rejects
     `~/.hermes/<allowed_media_subdir>/...` (such as `image_generate`'s
     `agent_visible_image`) and restricts SSH reads to `(workspace.cwd,)`
     instead of `workspace.grants`, rejecting `/workspace/browser-use/...` when
     a project subdirectory is selected as `workspace.cwd`.
   - Minor wording: `agent/system_prompt.py` (`_active_profile_line`) prints
     `/opt/data` in the system prompt under managed SSH, and
     `tools/code_execution_tool.py` describes the fallback interpreter as
     "Hermes's own python" even under SSH.

### Explicit design choices (simple, clean, consistent)

1. **Use built-in `HERMES_ENVIRONMENT_HINT` instead of patching bundled skills:**
   Upstream `agent/prompt_builder.py` (`_embedder_environment_hint`) reads
   `HERMES_ENVIRONMENT_HINT` from environment variables. Publishing a single-line
   `HERMES_ENVIRONMENT_HINT` in managed `/etc/hermes/.env` via
   `components/hermes/managed_policy.py` keeps the guidance root-owned,
   profile-override-resistant across dotenv reloads, adaptive to
   `COMPUTER_USE_ENABLED`, active in `browser_native` as well as private modes,
   and free of per-skill patches.
2. **One consistent cache-sync pattern with centralized read-boundary force-sync:**
   Keep host-written tool caches (`cache/exec`, `cache/computer_use`,
   `cache/spillover`, `cache/pruned`, `cache/web`, `cache/delegation`, and
   `cache/audio`) on `_CACHE_DIRS` and `to_agent_visible_cache_path()`. Instead
   of sprinkling `sync(force=True)` across every tool writer, force-sync at the
   read boundary: in `tools/file_operations.py` (`ShellFileOperations.read_file`,
   `read_file_raw`, and `search`) when a target references `~/.hermes/cache/`
   or `.hermes/cache/`, and in `terminal_backends/ssh.py` when a command string
   mentions `.hermes/cache`.
3. **One-way host-to-executor cache sync (`upload_only_remote_roots`):**
   Under `uses_managed_executor()`, add `cache` and the host staging directories
   (`images`, `attachments`, and `composer-pastes`) to `upload_only_remote_roots`
   in `terminal_backends/ssh.py` so `FileSyncManager.sync_back()` never writes
   executor-modified cache files back into host `/opt/data/cache/*`.
4. **Parameterized media cache allowlist for vision vs. outbound `MEDIA:`:**
   Parameterize `_resolve_managed_media_cache_path(path, *, subdirs=_MANAGED_MEDIA_CACHE_SUBDIRS)`
   from `0014-managed-media-cache.patch`. `gateway/ssh_media.py`
   (`validated_delivery_path`) calls it with a dedicated deliverable-media
   allowlist that includes `cache/audio` and `audio_cache` (for TTS) and
   excludes `attachments`, `cache/vision`, `temp_vision_images`, and
   `temp_video_files`.
5. **Consistent `workspace.grants` and `~/` cache handling in `read_managed_media_path()`:**
   - Change `(workspace.cwd,)` to `workspace.grants or (workspace.cwd,)` in
     `tools/image_source.py`, matching `gateway/ssh_media.py` and covering
     `/workspace/browser-use/...` without reading `browser.executor_workspace`.
   - Translate `~/.hermes/<allowed_media_subdir>/...` (only for subdirs in the
     supplied allowlist) to `get_hermes_home() / <subdir>` inside
     `_resolve_managed_media_cache_path()` before rejecting all other `~` paths
     with `SourceUnsafe`, keeping symlink, `resolve(strict=True)`, `S_ISREG`,
     and `_guard_credential_read` checks intact.
6. **Group `v1.0.0` hotfix patches 1:1 by owning wave branch:**
   Ship one narrow numbered patch per wave (`0015` for `W2-3`, `0016` for
   `W3-1`, and `0017` for `W3-3`), each recorded in
   [docs/updates-and-plugins.md](../updates-and-plugins.md#downstream-responsibility-inventory)
   with removal condition `Drop on next release upgrade; already in W<x>-<y> on origin/main`.
   Because both `0016` (`cache/computer_use`) and `0017` (`cache/exec`) touch
   `terminal_backends/credential_files.py`, generate `0017`'s `v1.0.0` diff
   layered cleanly after `0016` (and after `0004`, `0012`, and `0014`).

### Preserved boundaries

- **No weakened isolation:** Keep `agent` and `executor` namespaces, mounts,
  and credentials strictly separate. Never mount `$HERMES_HOME` into the
  executor, widen firewall grants, allow `sync_back()` to overwrite host caches,
  or allow arbitrary host reads or writes.
- **`attachments/` stays `staged:`-only:** Raw host paths under `attachments/`
  remain blocked across `vision_analyze`, `video_analyze`, `delegate_task`, and
  `MEDIA:`.
- **Symlinks, traversal, credentials, and other profiles stay blocked:** Every
  host cache read enforces `not is_symlink()`, `resolve(strict=True)`
  containment inside the resolved active-profile cache root, `stat.S_ISREG()`,
  `_guard_credential_read()`, and `_MAX_INGEST_BYTES`.
- **Keep `0001-upstream-candidates.patch` frozen:** Per
  [docs/update-workflow.md](../update-workflow.md#maintaining-candidate-fixes-between-upgrades),
  do not edit `0001-upstream-candidates.patch` during Stage 2.

---

## Implementation phases

### Phase 1: Wrapper managed environment hint and `desktop_platform_hint()`

- **Scope (Private Hermes only):**
  - Update `components/hermes/managed_policy.py` to publish a single-line
    `HERMES_ENVIRONMENT_HINT` in `/etc/hermes/.env`, stating concisely:
    1. `terminal`, `execute_code`, `read_file`, `write_file`, `patch`, and
       `search_files` run on an isolated Linux SSH executor without the
       `hermes` CLI, `HERMES_HOME`, or user browser access (`open`, `xdg-open`,
       and executor `localhost` do not reach the user's browser).
    2. `write_file`, `patch`, `vision_analyze`, `video_analyze`, and `MEDIA:`
       on executor-created files require paths inside the selected workspace
       (`/workspace/...`), not `~/...`, `~/.hermes/...`, or `/tmp/...`.
    3. When `COMPUTER_USE_ENABLED=true`, `computer_use` and `browser_exec`
       drive the isolated Linux executor desktop (not the user's host desktop),
       and returned `screenshot_path` values are for `MEDIA:` and
       `vision_analyze` rather than executor shell commands.
  - Update `desktop_platform_hint()` in `components/hermes/external_content.py`
    (which applies in `tor_proxied`, `ask`, and `off` modes) to note that
    executor-created files delivered via `MEDIA:` must live inside the selected
    workspace (`/workspace/...`).
- **Acceptance checks:**
  - Add unit coverage in `tests/` for `managed_policy.py` with both
    `COMPUTER_USE_ENABLED=true` and `false` (including single-line dotenv
    format).
  - Add offline image verification in `tests/hermes_build.py` confirming
    `build_environment_hints()` includes the managed hint across reloads and
    resists profile `.env` overrides.
  - Run `make check` and `tests/hermes_build.py`.

### Phase 2: `W2-3` (`feat/managed-tool-denials`) and `0015-managed-tool-denials-parity.patch`

- **Scope:**
  - Add `requires_tools: [computer_use]` to
    `skills/autonomous-ai-agents/computer-use/SKILL.md` and
    `requires_tools: [browser_exec]` to
    `skills/software-development/dogfood/SKILL.md`.
  - Add a dynamic schema rewriter for `focus_pane` in `tools/schemas.py` that
    omits `; for URLs/files use desktop_preview` when `desktop_preview` is not
    in `available`.
  - Commit with unit tests on `feat/managed-tool-denials` in
    `upstream_work/hermes-agent/`.
  - Add `COPY --from=webapp-build /opt/hermes/skills/ /opt/hermes/skills/` to
    `components/hermes/Dockerfile` so patched bundled skills reach the runtime
    image (`tools/skills_sync.py` updates unmodified `/opt/data/skills/` copies
    on startup while preserving user-customized skills).
  - Export `components/hermes/patches/0015-managed-tool-denials-parity.patch`,
    add offline derived-image assertions in `tests/hermes_build.py` (covering
    `COMPUTER_USE_ENABLED=false` skill hiding and `focus_pane` schema in
    private content modes), and update `docs/updates-and-plugins.md`.
- **Acceptance checks:**
  - Offline Docker `scripts/check` and focused `W2-3` Python tests on
    `feat/managed-tool-denials`.
  - `make check` and `tests/hermes_build.py` on the rebuilt derived image.

### Phase 3: `W3-1` (`feat/executor-desktop-placement`) and `0016-executor-desktop-spill.patch`

- **Scope:**
  - Add `("cache/computer_use", "computer_use_cache")` to `_CACHE_DIRS` in
    `terminal_backends/credential_files.py`, and translate `elements_file` via
    `to_agent_visible_cache_path()` in `tools/computer_use/tool.py`.
  - Commit with unit tests on `feat/executor-desktop-placement` in
    `upstream_work/hermes-agent/`.
  - Export `components/hermes/patches/0016-executor-desktop-spill.patch`, add
    offline checks in `tests/hermes_build.py` and live assertions in
    `tests/fixtures/computer-use.py`, and update `docs/updates-and-plugins.md`.
- **Acceptance checks:**
  - Offline Docker `scripts/check` and focused `W3-1` Python tests on
    `feat/executor-desktop-placement`.
  - `make check`, `tests/hermes_build.py`, and `make computer-use-test`.

### Phase 4: `W3-3` (`feat/ssh-executor-isolation`) and `0017-ssh-executor-tool-parity.patch`

- **Scope:**
  - **`cache/exec` spillover:** Add `("cache/exec", "exec_spill")` to
    `_CACHE_DIRS`, and translate spillover paths in
    `tools/code_execution_tool.py` and `tools/code_kernel.py` via
    `to_agent_visible_cache_path()`.
  - **`tools/results.py` spillover:** Return `to_agent_visible_cache_path()`
    when `env is None` under a remote `TERMINAL_ENV`; expand `~` before
    `shlex.quote` in `_sandbox_visible_spillover_path()`.
  - **`delegate_task` live transcripts:** Translate model-facing `live_paths`
    via `to_agent_visible_cache_path()` while keeping host paths internal for
    log writers and manifests.
  - **`tts_tool`:** Expose `agent_visible_audio` via
    `to_agent_visible_cache_path()` (building on `W1-5`, which already removed
    model-supplied `output_path`).
  - **One-way cache sync and centralized read-boundary force-sync:**
    - Add `cache`, `images`, `attachments`, and `composer-pastes` to
      `upload_only_remote_roots` in `terminal_backends/ssh.py` under
      `uses_managed_executor()` so `sync_back()` never writes executor-modified
      files into host `/opt/data/cache/*`.
    - Force-sync in `tools/file_operations.py` (`ShellFileOperations.read_file`,
      `read_file_raw`, and `search`) for paths under `~/.hermes/cache/` or
      `.hermes/cache/`, and in `terminal_backends/ssh.py` when a command
      references `.hermes/cache`.
  - **`gateway/media_repair.py` and `gateway/ssh_media.py` `MEDIA:` delivery:**
    - Include `browser_exec`'s `screenshot_path` in
      `tool_produced_media_paths()`.
    - Parameterize `_resolve_managed_media_cache_path(path, *, subdirs=...)`
      and call it from `validated_delivery_path()` with a deliverable-media
      allowlist (including `cache/audio` and `audio_cache`, excluding
      `attachments`, `cache/vision`, `temp_vision_images`, and
      `temp_video_files`), fixing `send_message` and multi-turn cache `MEDIA:`
      delivery.
  - **`read_managed_media_path()` consistency:**
    - Use `workspace.grants or (workspace.cwd,)` in `tools/image_source.py`.
    - Translate `~/.hermes/<allowed_media_subdir>/...` inside
      `_resolve_managed_media_cache_path()` before rejecting other `~` paths
      with `SourceUnsafe`.
  - **Minor wording:** Neutralize `/opt/data` in `_active_profile_line`
    (`agent/system_prompt.py`) under `uses_managed_executor()`, and clarify the
    SSH fallback interpreter wording in `tools/code_execution_tool.py`.
  - Commit with unit tests on `feat/ssh-executor-isolation` in
    `upstream_work/hermes-agent/`.
  - Export `components/hermes/patches/0017-ssh-executor-tool-parity.patch`
    (layered cleanly on top of `0004`, `0012`, `0014`, and `0016`), extend
    `tests/fixtures/managed-media-cache.py`, `tests/hermes_build.py`, and
    `tests/fixtures/browser-use.py`, and update `docs/updates-and-plugins.md`.
- **Acceptance checks:**
  - Offline Docker `scripts/check` and focused `W3-3` Python tests on
    `feat/ssh-executor-isolation`.
  - `make check`, `tests/hermes_build.py`, `make test`,
    `make computer-use-test`, `make browser-use-test`, and `make webapp-test`.

---

## Review gates and engine coverage

- **Pre-implementation design review (Gate 1):** Completed by a fresh read-only
  subagent; all 5 material findings (Dockerfile `skills/` copy, deliverable
  `MEDIA:` allowlist with `cache/audio` and without temp vision dirs, one-way
  `upload_only_remote_roots` for `sync_back()`, wave ownership for
  `media_repair.py` and `W1-5` `tts_tool.py`, and `exec_spill` / `0017`
  layering) and 3 simplifications (centralized read-boundary force-sync,
  `workspace.grants` in `read_managed_media_path()`, and single-line
  `HERMES_ENVIRONMENT_HINT`) are incorporated above.
- **Final combined review (Gate 2):** Fresh read-only subagent reviews the full
  net diff (`git diff 42e647c..HEAD` in the wrapper repo and the new commits on
  `W2-3`, `W3-1`, and `W3-3`), verifies parity between wave diffs and
  `0015`--`0017`, checks security boundaries, and audits
  `docs/updates-and-plugins.md`.
- **Engine coverage:**
  - Local macOS Docker Desktop ARM64 runs `make check`, `tests/hermes_build.py`,
    `make test`, `make computer-use-test`, `make browser-use-test`, and
    `make webapp-test`.
  - Rootless Podman (Linux) is required for full cross-engine qualification; if
    unavailable in this environment, record it explicitly as missing engine
    coverage rather than claiming full cross-engine completion.

## Gaps and authority limits

- No pushing to `origin` or `fork`, no opening GitHub PRs, no history rewrites
  on pushed branches, and no live Funnel enrollment or funded wallet operations
  are authorized by this plan.
- `docs/plans/hermes-upstream-prep.md` tracks wave branch SHAs for upstream
  submission; update its `W2-3`, `W3-1`, and `W3-3` checkpoint rows when those
  branches advance so both plans stay consistent.
- Remove this plan file once all phases pass acceptance checks and the final
  combined review returns clean, unless the user asks to retain it.
