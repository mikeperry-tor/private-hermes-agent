# Named volumes for internal state and backup and restore commands

## Objective and status

Status: in progress. Phase 1 and Phase 2 are implemented and qualified on macOS
Docker Desktop ARM64; Linux rootless Podman runtime qualification remains
pending on a Linux host.

Move internal service state (`data/ssh/`, `data/tailscale/`,
`data/x402_treazury-auth/`, and `data/tor/`) from host bind mounts into
Compose named volumes with automatic, retry-safe migration on `make up`, and
add `make backup` and `make restore` commands so operators can back up and
restore a stopped deployment in one step.

Working branch: `main`. Starting commit:
`8dbe762e16f25feadce366db3b3b57cc468ad785`. Plan path:
`docs/plans/named-volumes-and-backup.md`.

## Agent handoff protocol

1. Run `git status --short`, `git branch --show-current`, and
   `git log --oneline 8dbe762e16f25feadce366db3b3b57cc468ad785..HEAD`.
   Read this plan and the [planning workflow](../planning-workflow.md).
2. Run `git diff 8dbe762e16f25feadce366db3b3b57cc468ad785..HEAD` and inspect any
   uncommitted changes before resuming. Skip a checkpoint marked `Done` when
   its commit and recorded evidence match the checkout.
3. Use the commands and fixture requirements under
   [Phases and acceptance](#phases-and-acceptance). Keep raw logs in ignored
   local storage and update the checkpoint rows in place.

### Execution checkpoints

| Phase or item | Target | Commit or ref | Validation | Review | Status |
| --- | --- | --- | --- | --- | --- |
| Design | Volume layout, upgrade migration, and backup and restore design | `2522cf0` | Plan links, ASCII, and `git diff --check` | Independent design reviews passed (clean after Round 2 revisions) | Done |
| P1 | Named volumes for internal state and in-place upgrade migration | `7b1d710`, `3fcb39c` | macOS Docker Desktop ARM64 passed `make check` (313 tests), `make storage-test`, `make test`, `make webapp-test`, and `make onion-test`; Podman Compose models validated (Podman runtime pending on Linux host) | Phase 1 review findings fixed in `3fcb39c` | In progress |
| P2 | `make backup` and `make restore` commands, archive verification, and docs | `f06e60f` (revising) | macOS Docker Desktop ARM64 passed `make check` (322 tests) and `make backup-test`; Podman Compose models validated (Podman runtime and workspace ACL qualification pending on Linux host) | Combined review findings fixed; pending fresh clean re-review | In progress |

#### Open findings and next action

- Complete fresh combined re-review after the Phase 2 fixup commit.
- Run Linux rootless Podman runtime qualification (`make check`,
  `make storage-test`, `make backup-test`, `make test`, `make webapp-test`,
  and `make onion-test` with `CONTAINER_ENGINE=podman`) on a Linux host, then
  remove this plan per [planning workflow](../planning-workflow.md#resolve-findings-and-finish).

## Current behavior

Hermes state (`hermes-data`) and `x402_treazury` wallet state
(`x402_treazury-data`) already live in Compose named volumes because Docker
Desktop's bind filesystem fails fresh-file `flock` and SQLite WAL writer locks
(see [persistent data layout](../configuration.md#persistent-data-layout)).
Six other persistent trees remain host bind mounts under `data/`:

- `data/executor/workspace/` and `data/executor/home/`, which operators inspect
  and share with host workflows (including Linux POSIX ACLs prepared by
  `scripts/shared_permissions.py`).
- `data/ssh/agent/` (UID 10000, mode `0700`, mounted read-only in `hermes`) and
  `data/ssh/executor/` (UID 0, mode `0755`, mounted read-only in `executor`).
- `data/x402_treazury-auth/` (UID 10003, mode `0700`, mounted read-only in
  `x402_treazury` and read-write in `setup` and `mcp-config`).
- `data/tor/` (UID 101, GID 102, mode `0700`, mounted in `tor`, `onion-inspect`,
  and `onion-init`).
- `data/tailscale/` (UID 0, mode `0700`, mounted in `tailscale` via
  `compose.funnel.yaml`).

Because those four internal service trees are bind mounts, operators must manage
host-side ownership and permissions across Docker Desktop `fakeowner` extended
attributes, native Linux `root` and service UIDs, rootless Podman subordinate
UIDs (`podman unshare`), and Windows NTFS mounts under WSL. Backups currently
require manual multi-step copies covering `.env`, `config/`, `data/`, the two
named volumes, and the Git commit hash
(see [backup scope](../configuration.md#backup-scope)).

## Proposed design

### 1. Named volumes for internal service state (P1)

Keep `data/executor/workspace/` and `data/executor/home/` as host bind mounts.
Move the four internal service state trees into five Compose named volumes
declared in `compose.yaml`:

| Legacy bind path | New named volume | Owner and mode | Runtime consumers | Maintenance consumers |
| --- | --- | --- | --- | --- |
| `data/ssh/agent/` | `ssh-agent` | `10000:10000`, `0700` | `hermes` (`/run/agent-ssh:ro`) | `setup`, `setup-storage` |
| `data/ssh/executor/` | `ssh-executor` | `0:0`, `0755` | `executor` (`/run/executor-auth:ro`) | `setup`, `setup-storage` |
| `data/x402_treazury-auth/` | `x402_treazury-auth` | `10003:10003`, `0700` | `x402_treazury` (`/run/x402_treazury-auth:ro`) | `setup`, `setup-storage`, `mcp-config` |
| `data/tor/` | `tor-data` | `101:102`, `0700` | `tor` (`/var/lib/tor`) | `setup`, `setup-storage`, `onion-inspect`, `onion-init` |
| `data/tailscale/` | `tailscale-data` | `0:0`, `0700` | `tailscale` (`/var/lib/tailscale`) | `setup`, `setup-storage` |

Design choices and simplicity rationale:

- **Two separate SSH volumes instead of `volume.subpath`:** Splitting
  `ssh-agent` and `ssh-executor` preserves strict separation between the
  Hermes client private key and the executor host private key without depending
  on Compose `volume.subpath`, which behaves inconsistently across Compose and
  Podman versions.
- **Declare `tailscale-data` in `compose.yaml`:** Declaring the volume in the
  base file lets `setup` and `setup-storage` prepare, migrate, and back up
  `tailscale-data` consistently even when Funnel is disabled or toggled later,
  while `tailscale` itself remains scoped to `compose.funnel.yaml`.
- **Keep filesystem lock probes scoped to database volumes:** Run
  `verify_filesystem()` (`flock` and SQLite WAL probes) only on `hermes-data`
  and `x402_treazury-data`. The five new volumes only need directory creation,
  ownership, and mode enforcement.
- **Fresh installs stop creating legacy bind subdirs:** `make init` and
  `components/provisioning/storage.py` create only `data/`,
  `data/executor/home/`, and `data/executor/workspace/` on the host. Gate
  `initialize_storage(...)` in `scripts/init-config.py` under
  `if not wallet_only:` (so `make x402_treazury-init` creates no unrelated
  executor host paths once `tor` is a named volume) and remove `paths=('tor',)`
  from `scripts/onion_address.py`. `setup` and `setup-storage` still mount
  `./data` at `/persistent-data` (for executor directories and one-time legacy
  migration), while `mcp-config` drops its `./data` bind mount in favor of
  mounting only `hermes-data` and `x402_treazury-auth`.
- **Onion inspection without a host `data/tor` check:** Update
  `scripts/onion_address.py` so `inspect_address()` no longer short-circuits on
  `(ROOT / 'data/tor').exists()` on the host; it runs `onion-inspect` against
  `tor-data` (which already returns exit code `3` when no onion identity
  exists).

### 2. Retry-safe in-place upgrade migration (P1)

Existing deployments upgrade by running `make down`, taking a backup, running
`git pull`, and running `make up`. Migration runs inside the networkless `root`
`setup` container during `make up`:

- **Startup and command ordering:**
  - In `scripts/stack.py:start_stack()`, keep `if not funnel: stop_funnel(...)`
    before `initialize_setup()` (so a disabled Funnel container is stopped
    without resetting an enabled Funnel, and never races with `tailscale-data`
    migration), then run `initialize_setup()` (which migrates legacy
    directories before any reads), and then run `render(config)` (which calls
    `onion_address.saved_address()` when `TOR_ONION_ENABLED=true`).
  - Before `make onion-address`, `make init` (when `TOR_ONION_ENABLED=true`),
    or `make x402_treazury-init` starts `tor` or accesses `tor-data`, check on
    the host whether a legacy `data/tor/` directory exists using `os.lstat`
    (rejecting symlinks). Because `data/tor/` is owned by `101:102` with mode
    `0700`, treat `PermissionError` when listing `data/tor/` on native Linux
    Docker or rootless Podman as present and potentially non-empty. Whenever
    `data/tor/` is non-empty or unreadable, refuse cleanly and instruct the
    operator to run `make up` first to migrate persistent state. This avoids
    duplicating migration logic across both `*hermes-image` and
    `-network:local`, and prevents `tor` or `onion-init` from populating
    `tor-data` before migration runs.
- **Copy semantics, staging, and retry safety:** For each of the five targets,
  inspect the legacy path under `/persistent-data/` and the target named
  volume:
  1. Reject symlinks at the legacy root path and intermediate parent `data/ssh`
     (`lstat` directory checks, matching `tests/test_storage.py`).
  2. Ignore missing or empty legacy directories without warning (remove empty
     legacy directories cleanly if safe, or leave them untouched).
  3. Reserve a dedicated staging directory name inside each target volume
     (`.private-hermes-migration-staging`). If
     `.private-hermes-migration-staging` exists anywhere inside the target
     volume while its legacy directory is still present and non-empty, treat
     that as an interrupted migration (whether killed during copy or mid-move),
     clear the incomplete volume contents including the staging directory, and
     retry from the intact legacy directory.
  4. When the target volume is empty and the legacy directory is non-empty,
     copy contents preserving numeric UID and GID, modes, and timestamps into
     `.private-hermes-migration-staging`, move entries into place, remove the
     staging directory, and enforce expected top-level ownership and modes.
  5. Rename the migrated legacy directory under `data/.migrated/<name>`
     (appending a UTC timestamp suffix if `data/.migrated/<name>` already
     exists) only after the copy succeeds, remove `data/ssh` with `rmdir` if
     empty after migrating both SSH leaves, and print one concise notice
     telling the operator that the old directory can be removed after verifying
     the upgrade (noting that `sudo` or `podman unshare` may be needed on
     Linux).
- **Conflict safety:** If both the target named volume (excluding any staging
  directory) and the legacy bind path are non-empty, never overwrite the named
  volume and never delete the legacy directory; preserve the named volume and
  print a clear warning pointing to the legacy path.
- **No silent identity loss:** Never generate fresh SSH keys, a fresh MCP
  token, or a fresh onion identity while a non-empty legacy bind directory has
  not been migrated.

### 3. `make backup` and `make restore` commands (P2)

Add two user-facing `Makefile` targets backed by a small Python host helper
(`scripts/backup.py`) using only the Python standard library, reusing the
existing offline `setup-storage` service (`*hermes-image`,
`network_mode: none`) rather than adding a new static Compose service:

- **Why reuse `setup-storage`:** `setup-storage` already mounts all seven
  named volumes plus `./data`, runs offline as `0:0` with minimal
  capabilities, is already whitelisted in
  `scripts/deployment.py:maintenance_command()`, and ensures newly created
  volumes on a fresh checkout receive Compose project and volume labels
  (`com.docker.compose.project` and `com.docker.compose.volume`). Add `FSETID`
  to `setup-storage` capabilities (or its backup and restore override)
  alongside `CHOWN`, `FOWNER`, and `DAC_OVERRIDE` to preserve setgid bits.
- **Operator interface:**
  - `make backup` writes a timestamped archive to
    `backups/<COMPOSE_PROJECT_NAME>-<YYYYMMDDTHHMMSSZ>.tar.gz` (creating
    `backups/` with mode `0700` and the archive with mode `0600`) and prints
    the saved path.
  - `make backup BACKUP_FILE=/path/to/archive.tar.gz` writes to the specified
    path and fails if that file already exists.
  - `make restore BACKUP_FILE=/path/to/archive.tar.gz` restores the specified
    archive.
  - `make restore` (without `BACKUP_FILE`) selects the newest `.tar.gz` archive
    in `backups/`.
  - Both restore forms print the archive path and manifest metadata (backup
    timestamp, Compose project name, Git commit hash, and included items) and
    require interactive confirmation before replacing live state (with a
    non-interactive `--yes` flag on `scripts/backup.py` for automated tests, not
    advertised as a default bypass in `Makefile`).
  - In `Makefile`, pass `BACKUP_FILE` via
    `export PRIVATE_HERMES_BACKUP_FILE := $(value BACKUP_FILE)` (matching
    `CHAT_ARGS` on `make chat`) so spaces or special characters in paths are
    not word-split by the shell.
- **Preconditions, availability, and locking:**
  - Use `maintenance_compose()` so invalid ingress or inference settings in
    `.env` never block backup or restore.
  - Acquire `.operation.lock` for both backup and restore.
  - Check for any existing containers (running, paused, restarting, stopped, or
    one-off such as `make chat` or onboarding) using
    `[*engine_command(), 'ps', '-a', '-q', '--filter', f'label=com.docker.compose.project={project}']`.
    Refuse to run if any exist and tell the operator to run `make down` first.
  - Before `make backup` runs, check for any non-empty or unreadable
    (`PermissionError`) legacy bind directory (`data/ssh/agent`,
    `data/ssh/executor`, `data/x402_treazury-auth`, `data/tor`, or
    `data/tailscale`). If any exists, refuse cleanly and instruct the operator
    to migrate first (`make up` then `make down`) or back up legacy `data/`
    manually so `make backup` never archives empty named volumes while leaving
    unmigrated keys or identities behind.
  - Check that `*hermes-image` exists for both `make backup` and
    `make restore`. On a fresh checkout, `make restore` creates `data/`
    (`0700`) and `data/executor/` before launching `setup-storage` (satisfying
    `create_host_path: false`). When restoring into a custom
    `COMPOSE_PROJECT_NAME` whose `<target-project>-agent:local` image has not
    been built yet and `IMAGE_PREFIX` is unset, fall back to
    `IMAGE_PREFIX=private-hermes` for `setup-storage` if
    `private-hermes-agent:local` is available (so `make build` followed by
    `make restore` works on a fresh checkout, and the next `make up` builds
    `<target-project>-agent:local`); otherwise print a clear instruction to run
    `make build` (or `COMPOSE_PROJECT_NAME=<target-project> make build`).
- **Host and container ownership split and archive layout:**
  - Add `/backups/` to `.gitignore` (`.dockerignore` already excludes
    everything outside `components/`).
  - Write a single outer `.tar.gz` containing:
    - `manifest.json` (format version, UTC timestamp, `COMPOSE_PROJECT_NAME`,
      Git commit hash and dirty indicator, explicit lists of present and absent
      optional items, and whether Linux workspace ACLs were captured).
    - `host/env` (`.env`, if present) and `host/config.tar` (`config/`), read
      and restored directly by host Python (`scripts/backup.py`), because these
      files are host-owned.
    - `executor/home.tar` (`data/executor/home/`) and
      `executor/workspace.tar` (`data/executor/workspace/`), read and restored
      by the offline `setup-storage` container with `--numeric-owner` (and
      `--acls` on Linux), because native Linux Docker and rootless Podman
      store UID-10000 and subordinate-UID files that host Python cannot read or
      re-own.
    - `volumes/<name>.tar` for each persistent named volume: `hermes-data`,
      `x402_treazury-data`, `ssh-agent`, `ssh-executor`, `x402_treazury-auth`,
      `tor-data`, and `tailscale-data` (explicitly excluding
      `tor-x402_treazury` and `.operation.lock`), streamed with
      `--numeric-owner`.
  - **Stream container tar over stdout and stdin:** Do not write archives
    directly from a `root` container into a host bind mount. `scripts/backup.py`
    opens the host output file as the invoking user with mode `0600`
    (atomically via a temporary file in the destination directory) and streams
    inner tarballs from `setup-storage` over `stdout` (and back over `stdin` on
    restore). This avoids `root:root` archives on native Linux Docker and
    `fakeowner` quirks on macOS Docker Desktop and WSL.
- **Archive validation and safe restore rules:**
  - **Two-level validation before any mutation:** Validate the entire archive
    before modifying any live file or volume. For the outer `.tar.gz`, allow
    only the exact expected regular-file member paths (`manifest.json`,
    `host/env`, `host/config.tar`, `executor/*.tar`, `volumes/*.tar`) and
    verify `manifest.json` schema and version. For every inner tarball, reject
    absolute paths, `..` traversal, device and FIFO nodes, and symlinks or
    hardlinks whose resolved targets escape the archive root, while allowing
    legitimate in-tree relative symlinks (such as Python venvs, plugins, and
    Git or `node_modules` links in `hermes-data` and executor trees).
  - **`COMPOSE_PROJECT_NAME` consistency:** Resolve the target project name for
    `make restore` with explicit precedence: shell `COMPOSE_PROJECT_NAME`
    override > `COMPOSE_PROJECT_NAME` in the archive's `host/env` >
    `private-hermes`. This ensures a fresh checkout with no `.env` restores
    volumes under the project name that the restored `.env` will activate on
    the next `make up`. Whenever the resolved target project name differs from
    the current checkout's project name or `manifest.json`, print a clear
    warning before confirmation and verify that no containers exist for either
    the current or target project name.
  - **Staging and partial-restore contract:**
    - Host Python restores `.env` atomically via sibling temp file and restores
      `config/` via sibling staging directory swap.
    - `setup-storage` restores `data/executor/home/` and
      `data/executor/workspace/` into sibling staging directories under
      `/persistent-data/executor/` before swapping them into place.
    - `setup-storage` restores each named volume by clearing existing volume
      contents and extracting the verified inner tar. Because full validation
      runs before any write and the backup archive itself is never modified, an
      interrupted restore can be safely retried by re-running `make restore`.
    - Absent optional items recorded in `manifest.json` (such as `.env`,
      `config/x402_treazury/`, or an unused volume) are handled cleanly without
      error.
  - On Linux engines where `shared_permissions.enabled()` is true, extract
    `data/executor/workspace/` with POSIX ACLs preserved (using a temporary
    override with `userns_mode: host` on rootless Podman, matching
    `scripts/shared_permissions.py`).
  - Print next steps after restore: check the recorded Git commit if rolling
    back across versions, and run `make up`.

## Preserved security boundaries

- **Agent and executor isolation:** `executor` mounts only `ssh-executor`
  read-only alongside `data/executor/home/` and `data/executor/workspace/`. It
  never mounts `ssh-agent`, `hermes-data`, `x402_treazury-data`,
  `x402_treazury-auth`, `tor-data`, or `tailscale-data`.
- **Least-privilege maintenance:** `mcp-config` mounts only `hermes-data` and
  `x402_treazury-auth` (never `x402_treazury-data`, `config/webapp`, or
  `data/`). `onion-inspect` mounts only `tor-data` read-only. `onion-init`
  mounts only `tor-data`. Backup and restore containers run via
  `setup-storage` with `network_mode: none`, `cap_drop: [ALL]` plus only
  `DAC_OVERRIDE`, `CHOWN`, `FOWNER`, and `FSETID`, and
  `security_opt: [no-new-privileges:true]`.
- **Tor egress and ingress unchanged:** Network topology, firewall rules,
  HAProxy backend checks, Funnel opt-in, and browser content policy do not
  change.
- **Backup secrecy:** Backups contain provider API keys, WebApp credentials,
  the onion private key, SSH keys, and `wallet.key`. `backups/` is `0700`,
  archives are `0600`, `.gitignore` excludes `/backups/`, and `make backup`
  never prints secret contents. `CODE_EXECUTOR_BIND_MOUNTS` external host
  directories remain outside `make backup` and must still be backed up
  separately.

## Engine and platform coverage

Runtime changes must be qualified on both Docker and rootless Podman.

- **Docker Desktop (macOS):** Moving `ssh`, `tor`, `tailscale`, and
  `x402_treazury-auth` off `fakeowner` bind mounts into Linux VM named volumes
  removes host-filesystem permission edge cases. Streaming tarballs over
  stdout and stdin keeps archive ownership with the macOS operator.
- **Native Linux Docker:** Container `root` matches host `root`, so bind-to-
  volume migration preserves exact numeric UID and GID ownership, and stdout
  and stdin streaming avoids `root:root` backup files in the checkout.
- **Rootless Podman (Linux):**
  - Migration inside `setup` runs in the rootless user namespace, where
    existing `./data/<dir>` files already map to container UIDs and GIDs.
  - For `data/executor/workspace/` during `make backup` and `make restore`,
    apply a temporary override with `userns_mode: host` on Podman (matching
    `scripts/shared_permissions.py`) so host-mapped POSIX ACLs and subordinate
    UIDs are preserved without requiring the operator to run `podman unshare`
    manually.
  - Verify GNU `tar --acls` support inside `*hermes-image` during P2
    implementation.
- **WSL (Docker Desktop with WSL2 backend):** Named volumes live on the WSL2
  ext4 disk, avoiding Windows `/mnt/c/...` 9p permission failures for Tor, SSH,
  and Tailscale. Document that `chmod 0600` on backup files stored on
  Windows-backed `/mnt/c/...` paths depends on WSL `metadata` mount options.
  Record WSL coverage as a platform qualification limit unless tested directly
  on a Windows WSL host.

## Shared-interface check across existing plans

Checked active plans under `docs/plans/`:

- `docs/plans/host-tcp-ingress.md`, `docs/plans/changing-mcp-listeners.md`,
  `docs/plans/webapp-interactive-content.md`, `docs/plans/document-search.md`,
  and `docs/plans/hermes-upstream-prep.md` do not depend on
  `data/{ssh,tailscale,x402_treazury-auth,tor}` being bind mounts.
- `docs/plans/readonly-configuration.md` references backup scope for policy
  sources under `config/`; keeping `config/` in `make backup` and
  `make restore` stays compatible with it.

## Phases and acceptance

### Phase 1: Named volumes for internal state and upgrade migration

**Scope:**
- Declare `ssh-agent`, `ssh-executor`, `x402_treazury-auth`, `tor-data`, and
  `tailscale-data` in `compose.yaml` and wire them into `setup`,
  `setup-storage`, `mcp-config`, `tor`, `onion-inspect`, `onion-init`,
  `hermes`, `executor`, `x402_treazury`, and `tailscale` (`compose.funnel.yaml`).
- Update `components/provisioning/storage.py`, `components/provisioning/setup.py`,
  `components/provisioning/bootstrap.py`, `scripts/init-config.py`,
  `scripts/stack.py`, `scripts/onion_address.py`, `scripts/x402_treazury.py`,
  and `components/network/onion.py` for the new volume layout, startup
  ordering (`stop_funnel` -> `initialize_setup` -> `render`), unmigrated
  `data/tor/` guards, and retry-safe in-place migration.
- Update `tests/compose.yaml`, `tests/test_storage.py`,
  `tests/storage_smoke.py`, `tests/onion_smoke.py`, and other smoke tests that
  mount those paths; add unit and live-fixture tests for populated-state upgrade
  migration
  (preserving SSH keys, MCP token, Tor onion identity, and Tailscale state),
  interrupted-migration retry (including leftover staging directory), and
  non-empty volume conflict preservation.
- Update maintained docs (`README.md`, `docs/configuration.md`,
  `docs/architecture.md`, `docs/webapp.md`, `docs/x402_treazury.md`).

**Acceptance checks:**
- `make check` passes (unit tests, all four Compose models, Python compile).
- `make storage-test`, `make test`, `make webapp-test`, and `make onion-test`
  pass on both Docker and rootless Podman (with isolated test projects).
- Populated prior-release fixture test proves `make up` migrates legacy
  `data/{ssh,tailscale,x402_treazury-auth,tor}` without regenerating
  identities, retries cleanly after an interrupted staging copy, and refuses
  `make onion-address` or `make x402_treazury-init` cleanly when legacy
  `data/tor/` is unmigrated.
- Independent implementation and security review over P1 passes with no
  unresolved material findings.

### Phase 2: `make backup` and `make restore` commands

**Scope:**
- Add `scripts/backup.py`, reuse offline `setup-storage` for volume and
  executor archiving and restoration, add `make backup` and `make restore`
  targets in `Makefile` (including `make help`), and add `/backups/` to
  `.gitignore`.
- Implement preconditions (`make down` container-label check,
  `.operation.lock`, `maintenance_compose`, fresh-checkout directory and image
  checks), manifest and two-level archive validation, atomic `0600` host
  output via stdout and stdin streaming, `COMPOSE_PROJECT_NAME` handling,
  staged restore, and Linux workspace ACL handling on native Docker and
  rootless Podman.
- Add unit tests in `tests/test_backup.py` (argument handling, archive
  validation, path-traversal and escaping-symlink rejection, in-tree symlink
  preservation, refusal while containers exist, project-name mismatch, and
  manifest checks) and a live backup and restore qualification test covering
  Hermes state, wallet state, onion identity, SSH keys, MCP token, Tailscale
  state, executor workspace and home, and workspace ACLs on Docker and rootless
  Podman.
- Update `README.md`, `docs/configuration.md`, and `docs/development.md`
  (removing superseded manual multi-step backup boilerplate while keeping
  off-machine copy guidance and external `CODE_EXECUTOR_BIND_MOUNTS` caveats).

**Acceptance checks:**
- `make check` passes.
- Backup and restore qualification suite passes on both Docker and rootless
  Podman: stop stack, `make backup`, wipe state and volumes, `make restore`,
  `make up`, and verify preserved identities, databases, permissions, and
  running services (including fresh-checkout restore with a custom
  `COMPOSE_PROJECT_NAME`).
- Negative tests confirm `make backup` and `make restore` refuse while
  containers exist (including one-off containers), reject corrupted or
  path-traversal archives without modifying live state, and leave `backups/`
  at `0700` and archives at `0600`.
- Final independent combined review over `git diff 8dbe762e16f25feadce366db3b3b57cc468ad785..HEAD`
  passes with no unresolved material findings, followed by plan removal per
  [planning workflow](../planning-workflow.md#resolve-findings-and-finish).

## Gaps and authority limits

- **WSL testing:** WSL2 and Windows host behavior is analyzed by design; live
  WSL testing requires a Windows host and will be recorded as a qualification
  limit if unavailable during execution.
- **No destructive actions on operator state:** All upgrade, backup, and
  restore tests must run against isolated temporary Compose projects and
  temporary directories, never against the operator's default `private-hermes`
  volumes, `.env`, `config/`, or `data/`.
- **Standing authority limits:** Do not push, merge, enroll live Tailscale
  Funnel, publish live onion services, or perform funded wallet operations
  without separate task authorization.
