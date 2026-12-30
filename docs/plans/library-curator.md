# Agent-Curated Library Sidecar Plan

## Objective and status

Add an opt-in `library-curator` HTTP MCP sidecar and companion `bibliotheque`
reindex trigger so Hermes agents can curate documents and notes into an
isolated operator-selected subdirectory of the library served by `anymd` and
`bibliotheque`, without granting the SSH executor direct write access to the
library or weakening Private Hermes isolation boundaries.

- **Plan path:** `docs/plans/library-curator.md`
- **Working branch and starting baseline SHA:** `agent_curated_rag` at
  `3f5f8f17e409b81892539337e46c2b0760a202c1`
- **Status:** Phases 1 through 4 implemented, locally squashed (`ab0d3ff`,
  `642e66a`, `fa97463`, `bd1c1ea`), verified across macOS Docker Desktop ARM64
  (including FUSE-T SMB, WebDAV, Cryptomator, and iCloud Drive), native Linux
  Docker 29.10.0 (with `setfacl 2.3.2` POSIX ACLs), and rootless Podman 5.4.2
  (with `podman unshare setfacl` POSIX ACLs) on Debian 13 ARM64, and approved
  by independent post-squash review; ready for plan cleanup.

## Agent handoff protocol

If an agent resumes this plan without prior conversation history:

1. Reconcile the checkout with this plan using read-only commands:
   `git status --short --branch`,
   `git log --oneline 3f5f8f17e409b81892539337e46c2b0760a202c1..HEAD`,
   and `git diff --stat`.
2. Inspect [Execution checkpoints](#execution-checkpoints) and skip any item
   already marked `Done` whose recorded commit SHA and validation evidence
   match the checkout.
3. Preserve unrelated untracked or modified files in the worktree; stage only
   named intended files.
4. Update the checkpoint table in place (no dated prose logs), prune resolved
   items from `#### Open findings and next action`, and commit checkpoint
   updates at boundary or handoff points per
   [the planning workflow](../workflows/planning.md).
5. Run verification commands from the repository root:
   - Baseline checks: `make check`
   - Built-image Hermes skill checks: `python3 tests/hermes_build.py`
   - `bibliotheque` patch unit tests:
     `./scripts/sidecars.py bibliotheque build` followed by running
     `python3 -m unittest tests/test_remote_reindex.py tests/test_anymd_pdf_extractor.py tests/test_browse_and_readonly.py tests/test_sqlite_vec.py tests/test_mcp_reindex.py`
     inside `private-hermes-bibliotheque:local`
   - Curator runtime smoke test (Phase 4):
     `python3 tests/library_curator_smoke.py` (Docker on macOS or Linux, and
     `CONTAINER_ENGINE=podman` on Linux)

### Execution checkpoints

| Phase or item | Target | Commit or ref | Validation | Review | Status |
| --- | --- | --- | --- | --- | --- |
| Plan creation and design review | `docs/plans/library-curator.md` | `6f5683d` | Link check, ASCII check, 80-column prose check, and `git diff --check` | Approved in Round 3 (0 material defects after Round 1 and Round 2 fixes) | Done |
| Phase 1: `library-drop` volume setup and `sidecars.py` allowlist | `compose.yaml`, `components/provisioning/storage.py`, `scripts/backup.py`, `scripts/sidecars.py`, tests, docs | `ab0d3ff` | `make check` (all five Compose models and `compileall`) and `git diff --check` | Approved (0 material defects; sidecar volume guard and `library-drop` upgrade note folded) | Done |
| Phase 2: `sidecars/library-curator/` MCP server, Dockerfile, Compose overlay, and unit tests | `sidecars/library-curator/`, `sidecars/README.md`, `tests/test_library_curator.py`, `tests/test_sidecars.py` | `642e66a` | `make check`, `tests/test_library_curator.py` (18 tests), `sidecars.py config`, Docker build, and Linux container probe (`PR_SET_DUMPABLE=0`, `renameat2`, FUSE `_fsync_dir`) | Converged across per-commit, simplification, external-audit, and FUSE/Podman fixup reviews (0 unresolved material defects) | Done |
| Phase 3: Opt-in `bibliotheque_reindex` MCP trigger | `sidecars/bibliotheque/patches/0005-mcp-reindex-trigger.patch`, `Dockerfile`, `.env.example`, `README.md`, `docs/configuration.md`, tests | `fa97463` | `make check`, `private-hermes-bibliotheque:local` build, and all 27 in-image tests across all 5 patch suites | Converged across per-commit and fixup reviews (0 unresolved material defects) | Done |
| Phase 4: Bundled `library-curator` skill, runtime smoke test, and owning docs | `components/hermes/skills/research/library-curator/`, `anymd-sidecar/SKILL.md`, `tests/hermes_build.py`, `tests/library_curator_smoke.py`, `Makefile`, docs | `bd1c1ea` | `make check` (431 tests), `tests/hermes_build.py`, `make library-curator-test` (Hermes MCP SDK 2.3.0, live `teep`, `CURATOR_SMOKE_DOCS_PARENT`, cross-engine checks, live FUSE-T/WebDAV/Cryptomator/iCloud, and Linux/Podman `setfacl`) | Converged across Phase 4, external-audit, and cross-engine fixup reviews (0 unresolved material defects) | Done |
| Final integration boundary and whole-changeset review | `3f5f8f17e409b81892539337e46c2b0760a202c1..bd1c1ea` | `bd1c1ea` | Implementation tree parity vs. pre-squash `c73bdac`, `make check` (431 tests), `tests/hermes_build.py`, 27 in-image `bibliotheque` tests, `make library-curator-test`, `git diff --check` | Fixup reviews and fresh post-squash review approved (0 material defects) | Done |
| Plan cleanup | Remove `docs/plans/library-curator.md` after user review | Pending | Link check and `git diff --check` | Plan-free cleanup review pending | Pending |

#### Open findings and next action

- Zero unresolved material findings on `agent_curated_rag` (`bd1c1ea`).
- Qualified on macOS Docker Desktop ARM64 (APFS, FUSE-T SMB, and WebDAV
  Cryptomator/iCloud Drive), native Linux Docker 29.10.0 (Debian 13 ARM64:
  `make check`, `library-curator-test` with and without `setfacl 2.3.2`, 27
  in-image `bibliotheque` tests, `backup-test`, and `storage-test`), and
  rootless Podman 5.4.2 (Debian 13 ARM64: `library-curator-test` with and
  without `podman unshare setfacl`, 27 in-image `bibliotheque` tests,
  `backup-test`, and `storage-test`).
- Next action: await operator review of the finished branch before removing
  `docs/plans/library-curator.md` in the plan-cleanup commit.

## Intent and scope

### Current baseline

- `sidecars/anymd/` (UID `10001`, port `8080` on `<prefix>.84.3`) and
  `sidecars/bibliotheque/` (UID `10006`, port `8601` on `<prefix>.84.3`) mount
  the operator's host document tree read-only at `/data/pdfs`.
- `sidecars/anymd/README.md` forbids mounting executor-writable directories
  into `anymd`, because concurrent executor writes expose `anymd`'s
  path-admission checks to symlink TOCTOU races against sidecar secrets
  (`MCP_API_KEY` in `/proc/self/environ`), FIFO hangs, and bypasses of Hermes's
  SSH protected-file denials.
- `sidecars/bibliotheque/` runs with `BIBLIOTHEQUE_READ_ONLY=1`, exposing only
  `bibliotheque_search`, `bibliotheque_browse`, and `bibliotheque_status`.
  Reindexing runs either manually via
  `./scripts/sidecars.py bibliotheque reindex /data/pdfs` or periodically via
  `BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES` in
  `sidecars/bibliotheque/entrypoint.py`, staging into `.reindex-stage` under
  `.reindex.lock` and publishing atomically via SQLite `backup()`.
- `scripts/sidecars.py` requires built-in and custom sidecars to attach to
  `sidecar-egress-net`, drop all Linux capabilities, omit `cap_add` and
  `privileged`, and mount zero core named volumes (`core.volumes`).
- `components/hermes/skills/research/anymd-sidecar/SKILL.md` is bundled into
  `/opt/hermes/skills/` and shown conditionally when toolset `mcp-anymd` is
  active.
- `scripts/backup.py` excludes `tor-x402_treazury` and `teep-auth` from
  backups via `EXCLUDED_VOLUMES`, while backing up `sidecars/*/.env` and
  project-labeled sidecar volumes. Neither `tor-x402_treazury` nor `teep-auth`
  is mounted on `setup-storage`, so `make backup` and `make restore` do not
  auto-create unused runtime volumes.

### Intended behavior

- Add a built-in opt-in sidecar `sidecars/library-curator/` on
  `<prefix>.84.3:8602` that owns read-write access only to an operator-chosen
  curated host directory (`CURATOR_DOCS_DIR`, typically a dedicated
  subdirectory inside `BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR`, such as
  `<DOCS_DIR>/curated`) mounted at `/data/curated`.
- Keep `anymd` and `bibliotheque` mounted read-only at `/data/pdfs` with zero
  executor-writable host bind mounts shared with them.
- Add a shared named volume `library-drop` mounted at `/mnt/library-drop` in
  `executor` and `library-curator` (and initialized by `setup init`, not
  `setup-storage`) as a synchronous handoff buffer for executor-generated or
  browser-downloaded binary files. `curated_promote` reads a requested file
  from `/mnt/library-drop` via `O_NOFOLLOW` and `fstat(S_ISREG)`, streams it
  with a `max + 1` byte cap and inline SHA-256 into a fresh inode in
  `/data/curated`, and unlinks the source via `dir_fd` after verifying inode
  parity so the volume stays empty at rest.
- Provide stateless Streamable HTTP MCP tools on `/mcp` (pure Python stdlib,
  zero pip dependencies, including JSON-RPC `ping` returning `{}`):
  - Always enabled when `library-curator` is running:
    - `curated_list`: metadata-only (`os.scandir` and `fstatat`) paginated
      listing of directories and files under `/data/curated`, skipping hidden
      dot-entries (such as `.trash`, `.ingest-*.tmp`, and `.DS_Store`) and
      non-regular or symlink entries instead of failing, with opt-in
      `include_sha256` so listing over FUSE-T, Cryptomator, and iCloud Drive
      does not trigger bulk file reads or cloud downloads.
    - `curated_fetch_url`: Tor-routed public IPv4 HTTP(S) download with
      explicit SSRF, DNS-pinning, and redirect validation, socket inactivity
      timeout, fail-closed `max + 1` byte cap, `Content-Length` truncation
      check, staging in `/tmp` outside the mutation lock, and atomic publish
      into `/data/curated` (auto-creating missing parent subdirectories).
    - `curated_save_text`: direct UTF-8 text and Markdown write into
      `/data/curated` restricted to text extensions in the active allowlist
      (auto-creating missing parent subdirectories).
    - `curated_promote`: synchronous promotion of a regular file from
      `/mnt/library-drop` into `/data/curated` (auto-creating missing parent
      subdirectories), returning the companion `/data/pdfs/<subpath>/...` path
      and SHA-256.
    - `curated_status`: reports configured `library_subpath`, `allow_reorg`,
      `max_file_mb`, allowed extensions, and a bounded non-following count of
      pending top-level or bounded-depth entries in `/mnt/library-drop`
      (omitting unbounded recursive curated directory walks).
  - Controlled by `CURATOR_ALLOW_REORG` (default `true`; when `false`, tools
    are omitted from `tools/list` and rejected on `tools/call` for strict
    append-only mode):
    - `curated_move`: moves or renames either a regular file or a directory
      within `/data/curated`, enforcing the active extension allowlist on file
      destinations, refusing overwrites (including existing empty directories
      via `renameat2(RENAME_NOREPLACE)`) and self-descendant directory moves,
      auto-creating missing destination parent directories only after
      pre-flight checks pass, and validating optional `expected_sha256` on
      file moves (rejecting `expected_sha256` on directory moves).
    - `curated_replace`: compare-and-swap file replacement requiring
      `expected_sha256` and exactly one source (`drop_path` or `content`),
      enforcing the extension allowlist (and text-extension subset for inline
      `content`), staging `drop_path` into `/tmp` outside the mutation lock,
      then under the mutation lock verifying `dst` matches `expected_sha256`,
      staging `.ingest-<8hex>.tmp`, copying old `dst` into a collision-free
      `/data/curated/.trash/<utc-stamp[-n]>/<relpath>`, atomically swapping
      with `os.replace`, and unlinking `drop_path` via `dir_fd` after inode
      verification.
    - `curated_archive`: soft-deletes a file or directory by moving it into
      `/data/curated/.trash/<utc-stamp>/<relpath>` (never hard `rm`), where
      `bibliotheque` ignores it and the host operator retains full recovery.
- Add an opt-in `BIBLIOTHEQUE_ALLOW_MCP_REINDEX` setting (default `false`) in
  `sidecars/bibliotheque/` via a narrow build-time patch
  `0005-mcp-reindex-trigger.patch`. When enabled alongside
  `BIBLIOTHEQUE_READ_ONLY=1`, it exposes a zero-path-argument
  `bibliotheque_reindex` tool that triggers a single-flight background
  incremental reindex via the existing flock-serialized staged
  `scripts/reindex.py --summary-only` targeting configured
  `BIBLIOTHEQUE_REINDEX_PATH`, probes `.reindex.lock` non-blockingly for
  external runs, drains bounded child output on a dedicated waiter thread,
  reaps cleanly on `SIGTERM`, updates `_server_instructions()`, and reports
  status in `bibliotheque_status`.
- Bundle a conditional Hermes skill at
  `components/hermes/skills/research/library-curator/SKILL.md`
  (`requires_toolsets: [mcp-library-curator]`) and update
  `components/hermes/skills/research/anymd-sidecar/SKILL.md` with a brief
  non-conflicting pointer.

### Named deferrals

- Direct curation or reorganization of the operator's read-only primary library
  outside `CURATOR_DOCS_DIR` is out of scope; the curator container never
  mounts the parent library directory.
- Background `inotify` or polling watcher daemons on `library-drop` are
  intentionally omitted because synchronous `curated_promote` eliminates
  partial-write races and background watcher complexity.
- Upstream submission of `0005-mcp-reindex-trigger.patch` or `library-curator`
  to `dyiapanis/bibliotheque` is out of scope (upstream `bibliotheque` at
  `1ceec8a` intentionally limits its tool surface to read-only indexing and
  search; `0005` stays a narrow opt-in patch removable if upstream adds an
  equivalent trigger).
- Native Linux Docker and rootless Podman live runtime qualification of
  `tests/library_curator_smoke.py` will run on a Linux host after macOS Docker
  Desktop verification; macOS runs cannot substitute for Linux UID, POSIX ACL,
  and Podman user-namespace verification.

## Preserved boundaries and security invariants

- **Executor and library separation:** `executor` never mounts
  `BIBLIOTHEQUE_DOCS_DIR`, `ANYMD_DOCS_DIR`, or `CURATOR_DOCS_DIR`, and
  `anymd` and `bibliotheque` never mount `library-drop` or
  `./data/executor/workspace`. Untrusted executor code cannot race `anymd` or
  `bibliotheque` with symlinks or FIFOs, and cannot directly damage the
  operator's primary library.
- **Symlink TOCTOU and `/proc/self/environ` containment in `library-curator`:**
  - `library-curator` runs as UID `10000:10000`, `cap_drop: [ALL]`,
    `security_opt: [no-new-privileges:true]`, `read_only: true`,
    `tmpfs: [/tmp:mode=1777]`, sets process `umask(0o022)`, and calls
    `prctl(PR_SET_DUMPABLE, 0)` at startup (failing closed on Linux if `prctl`
    fails) so `/proc/self/environ` is owned by `0:0` (`0400`) and unreadable to
    UID `10000`.
  - Every access into `/mnt/library-drop` and `/data/curated` walks each path
    segment via `os.open(..., O_RDONLY | O_DIRECTORY | O_NOFOLLOW, dir_fd=...)`
    and opens leaf files with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, checking
    `stat.S_ISREG(os.fstat(fd).st_mode)` before reading. Symlinks, FIFOs,
    sockets, device nodes, hidden dot-segments (`.trash`, `.git`, `.obsidian`,
    `.DS_Store`, `.env`), `..`, NUL bytes, control characters, depth > 16, and
    UTF-8 segment lengths > 200 bytes (Cryptomator-safe) are rejected.
  - `curated_promote` and `curated_replace` (when using `drop_path`) enforce
    `max_bytes + 1` and compute SHA-256 over the actual streamed bytes into a
    private `/tmp` staging file outside the mutation lock (retaining
    `(parent_fd, leaf_name, st_dev, st_ino)` and never trusting `st_size` or
    rereading). Inside the mutation lock, after verifying destination rules and
    conflicts, they copy to a fresh inode in `/data/curated` via a short
    `.ingest-<8hex>.tmp` file, `fsync` file and parent directory, publish
    atomically (bounded retry on transient FUSE-T and VirtioFS `ESTALE` or
    `EBUSY`), and unlink the source via `os.unlink(leaf_name, dir_fd=parent_fd)`
    only after verifying `lstat(leaf_name, dir_fd=parent_fd)` matches the
    opened fd's `(st_dev, st_ino)` (treating `ENOENT` cleanly if already
    removed).
  - Process `umask(0o022)` combined with
    `os.open(..., O_CREAT | O_EXCL | O_WRONLY | O_NOFOLLOW, 0o666)` for staged
    and archived files and `os.mkdir(..., 0o777)` for directories (including
    `.trash` and its timestamped subdirectories, with no post-creation
    `chmod(0o644)` or `chmod(0o755)`) yields `0644` files and `0755`
    directories on standard filesystems while preserving `rw` and `rwx`
    `ACL_MASK` bits when Linux default POSIX ACLs grant host-user write access.
  - **Single mutation-lock invariant:** Every write inside `/data/curated`
    (including `.ingest-<8hex>.tmp` creation and `fsync`, `.trash/` archiving,
    and `rename` or `os.replace`) runs strictly inside the in-process mutation
    lock so concurrent `curated_move` or `curated_archive` calls cannot sweep
    in-flight temp files or redirect parent fds. Only slow Tor downloads and
    private `/tmp` staging and hashing run outside the mutation lock, and HTTP
    handling uses no global lock around slow network I/O so concurrent
    `curated_list`, `curated_status`, and `curated_save_text` requests stay
    responsive during Tor transfers.
- **SSRF and HTTP hygiene on shared `sidecar-egress-net`:** Because sidecars
  on `sidecar-egress-net` share loopback (`127.0.0.1`), `<prefix>.84.3`, and
  any operator-configured `SIDECAR_INTEGRATIONS_*` host or LAN grants,
  `curated_fetch_url` must not rely solely on the firewall:
  - Accept only `http://` and `https://` URLs without `user:pass@` authority,
    fragments, control characters, backslashes, or alternate numeric IP
    encodings (hex, octal, or decimal forms); strip trailing dots before
    rejecting `localhost`, `.localhost`, `.local`, and `.onion` hosts.
  - Resolve IPv4 only (`socket.AF_INET`) because `sidecar-egress-net` drops
    non-loopback IPv6 while Tor DNS answers AAAA queries.
  - Validate every A record returned by `socket.getaddrinfo`; reject the host
    if any resolved IP fails `ip.is_global` or falls within
    `components/network/network.py`'s denied networks (loopback, RFC1918,
    CGNAT `100.64.0.0/10`, link-local, `192.0.0.0/24`, `198.18.0.0/15`
    covering `host.docker.internal`, multicast, unspecified, and reserved).
  - Pin the socket connection to the validated IPv4 address while preserving
    the original `Host` header and TLS SNI and certificate verification.
  - Follow redirects manually (max 10 hops), re-validating scheme, host, DNS,
    and IP on every hop. Send no caller-supplied auth headers or cookies (no
    cookie jar), send `Accept-Encoding: identity`, accept absent or explicit
    `Content-Encoding: identity` (case-insensitive) while rejecting compressed
    `Content-Encoding` responses, enforce `max_bytes + 1` fail-closed reads,
    fail closed on `http.client.IncompleteRead` for chunked responses and
    verify `bytes_read == Content-Length` when `Content-Length` is present so
    dropped Tor circuits cannot publish truncated files, and keep untrusted
    upstream error bodies and redirect `Location` headers out of logs and MCP
    error text.
  - Stage downloads in `/tmp` (holding up to `CURATOR_MAX_FILE_MB` in tmpfs
    RAM so aborted Tor transfers never touch Cryptomator or iCloud Drive), then
    copy from `/tmp` to `/data/curated/<parent>/.ingest-<8hex>.tmp` (avoiding
    cross-device `EXDEV`), `fsync`, and publish atomically via
    `renameat2(RENAME_NOREPLACE)` (falling back to `lstat`-checked `os.replace`
    only on `ENOSYS`, `EINVAL`, or `EOPNOTSUPP`, never on `EEXIST`).
- **MCP authentication and request bounds:** Non-loopback binds require
  `CURATOR_HTTP_TOKEN` checked via `hmac.compare_digest`. Enforce strict
  `Host` validation matching `<bind_host>:<port>` (plus bare `<bind_host>`
  only when port is `80`) and full `Origin` scheme, host, and port validation
  when `Origin` is present. Reject any `Transfer-Encoding` header and any
  missing, duplicate, negative, or non-integer `Content-Length`, and enforce
  fail-closed `max + 1` byte limits on both JSON requests (10 MiB cap for
  `curated_save_text`) and streamed files (`CURATOR_MAX_FILE_MB`, default
  `250`). Redact invalid configuration values at parse boundaries.
- **Core volume protection in `scripts/sidecars.py`:**
  `validate_merged_sidecar_model()` continues rejecting all core volumes for
  every custom and built-in sidecar, with one explicit narrow allowlist
  granting only built-in `library-curator` access to `library-drop`. The check
  must verify `not sidecar.is_custom`, `src in allowed`, `resolved_name` is
  `None` or (`bool(core.project_name)` and
  `resolved_name == f'{core.project_name}_{src}'`), `driver` is `None`, `''`,
  or `'local'`, and no `external: true` or `driver_opts` override exists,
  preventing volume aliasing to another core volume. Sensitive core volumes
  (`hermes-data`, `x402_treazury-data`, `ssh-*`, `teep-auth`, `tor-*`,
  `tailscale-data`) remain unreachable to all sidecars.
- **Fail-closed host mount safety:** `CURATOR_DOCS_DIR` binds with
  `create_host_path: false` so an unmounted host path (such as a locked
  Cryptomator vault) halts startup visibly instead of writing unencrypted files
  into a local stub directory.
- **Backup and upgrade compatibility:** Adding `library-drop` to
  `EXCLUDED_VOLUMES` in `scripts/backup.py` and omitting it from
  `setup-storage` matches `teep-auth`: `make backup` and `make restore` never
  back up or auto-create `library-drop`. Existing deployments without
  `library-curator` enabled experience no behavior change, no extra network
  ports, and no `bibliotheque` tool changes (since
  `BIBLIOTHEQUE_ALLOW_MCP_REINDEX` defaults to `false`).

## Simplest design

- **Why a standalone `library-curator` sidecar instead of patching
  `bibliotheque`:** Upstream `bibliotheque` (`c181e05` pinned, `1ceec8a`
  current `main`) explicitly removed content-writing and URL-fetching tools
  (`#30`, `#35`) and treats source trees as read-only inputs. Putting curation
  tools in a small, zero-dependency Python sidecar avoids a permanent
  non-upstreamable `bibliotheque` fork, keeps `:rw` host library access out of
  the container that holds `BIBLIOTHEQUE_EMBEDDING_API_KEY` and runs PDF and
  Office parsers, and reuses Private Hermes's existing sidecar lifecycle
  (`ENABLED_SIDECARS`, `scripts/sidecars.py`, and `make backup` of
  `sidecars/*/.env`).
- **Why a synchronous `library-drop` named volume instead of mounting
  `./data/executor/workspace` or running a background watcher:** Mounting
  `./data/executor/workspace` into a sidecar exposes code checkouts and synced
  credentials and bypasses Hermes's SSH protected-file denials. A dedicated
  named volume paired with explicit `curated_promote` gives an opt-in handoff
  surface with zero watcher threads, zero `inotify` or VirtioFS polling races,
  and zero duplicate VM disk usage (files unlink immediately on promotion).
- **Why `0005-mcp-reindex-trigger.patch` is minimal and opt-in:**
  `bibliotheque` already has a flock-serialized, staging-DB, atomic-`backup()`
  incremental `scripts/reindex.py` pipeline. Exposing a single zero-argument
  `bibliotheque_reindex` trigger behind `BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true`
  (default `false`) reuses that exact pipeline without unlocking arbitrary
  `path` or `root` arguments or modifying live-store invariants.

## Configuration and tool contracts

### `sidecars/library-curator/.env.example`

| Variable | Default | Purpose |
| --- | --- | --- |
| `CURATOR_DOCS_DIR` | Required (`/path/to/documents/curated`) | Absolute host path mounted `:rw` at `/data/curated` (`create_host_path: false`). Typically a subdirectory of `BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR`. |
| `CURATOR_HTTP_TOKEN` | Required | Bearer token for HTTP MCP access on `<prefix>.84.3:8602`. |
| `CURATOR_LIBRARY_SUBPATH` | `curated` | Optional relative subpath under `/data/pdfs` used to compute returned `anymd_path` values (`/data/pdfs/<subpath>/<relpath>`). Strictly validated at startup (no leading `/`, `\`, `..`, dot-segments, control chars, or NUL); blank omits `anymd_path`. |
| `CURATOR_ALLOW_REORG` | `true` | Enables `curated_move`, `curated_replace`, and `curated_archive`. Set `false` for strict append-only curation. Strict boolean parsing (invalid values fail startup with redacted errors). |
| `CURATOR_MAX_FILE_MB` | `250` | Fail-closed `max + 1` byte limit for `curated_fetch_url` and `curated_promote`. Positive integer. |
| `CURATOR_FETCH_TIMEOUT` | `120` | Socket connect and read inactivity timeout in seconds for `curated_fetch_url` (not a whole-download deadline). Finite number > 0. |
| `CURATOR_ALLOW_MEDIA` | `false` | Optional boolean adding image, audio, and video extensions matching `bibliotheque` local EG2 mode (`IMAGE_EXT`, `AUDIO_EXT`, `VIDEO_EXT`). Mutually exclusive with `CURATOR_ALLOWED_EXTENSIONS` (setting both fails startup). |
| `CURATOR_ALLOWED_EXTENSIONS` | Empty (uses default document set) | Optional comma-separated extension list (for example `.pdf,.md,.txt`) overriding the default document set when explicitly configured; malformed entries or combining with `CURATOR_ALLOW_MEDIA=true` fail startup. |

- **Default allowed document extensions** (exact match with pinned
  `bibliotheque` `c181e05` text and document loaders in `core/ingest.py`):
  `.pdf`, `.md`, `.txt`, `.rst`, `.html`, `.htm`, `.docx`, `.odt`, `.epub`,
  `.csv`, `.rtf`, `.eml`, `.mbox`, `.mbx`, `.srt`, `.vtt`.
- **Text-extension subset for `curated_save_text` and inline-`content`
  `curated_replace`:** intersection of the active extension allowlist with
  plain UTF-8 text extensions (`.md`, `.txt`, `.rst`, `.html`, `.htm`, `.csv`,
  `.srt`, `.vtt`), preventing raw text writes into binary container formats
  such as `.pdf` or `.docx`.
- **Media extensions added when `CURATOR_ALLOW_MEDIA=true`:** `.jpg`, `.jpeg`,
  `.png`, `.webp`, `.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac`, `.aac`, `.mp4`,
  `.mov`, `.mkv`, `.webm`, `.avi`, `.m4v`.

### `sidecars/bibliotheque/.env.example` addition

| Variable | Default | Purpose |
| --- | --- | --- |
| `BIBLIOTHEQUE_ALLOW_MCP_REINDEX` | `false` | Opt-in strict boolean enabling the zero-argument `bibliotheque_reindex` MCP tool alongside `BIBLIOTHEQUE_READ_ONLY=1`. Invalid values fail startup with redacted errors. |

### Directory, conflict, and trash semantics

- **Auto-creating subdirectories:** `curated_save_text`, `curated_promote`,
  `curated_fetch_url`, and `curated_move` create missing parent directories
  under `/data/curated` step-by-step using `O_DIRECTORY | O_NOFOLLOW` and
  `os.mkdir(..., 0o777)` under `umask(0o022)`. Every segment is validated (no
  `.` or `..`, no leading `.`, no control characters, UTF-8 byte length <= 200,
  max depth 16).
- **Extension and size enforcement across every write and rename path:**
  `curated_fetch_url`, `curated_promote`, `curated_move` (for regular files),
  and `curated_replace` all validate `dst` against the active extension
  allowlist. `curated_save_text` and `curated_replace` with inline `content`
  validate `dst` against the text-extension subset of the active allowlist and
  enforce `min(10 MiB, CURATOR_MAX_FILE_MB)` on encoded UTF-8 bytes.
- **Conflicts on create (`curated_save_text`, `curated_promote`,
  `curated_fetch_url`):** Inside the mutation lock, before writing anything
  into `/data/curated`, check whether the destination file already exists and
  compare SHA-256:
  - Identical hash: return `{"status": "unchanged", ...}` without rewriting
    (unlinking `drop_path` via `dir_fd` after inode verification for
    `curated_promote`).
  - Different hash: fail closed with `conflict` including existing `sha256`,
    `size`, and `anymd_path`; do not overwrite or delete the drop file.
  - Absent destination: stage `.ingest-<8hex>.tmp` inside `/data/curated` and
    publish via glibc `renameat2(RENAME_NOREPLACE)` (falling back to
    `lstat`-checked `os.replace` only on `ENOSYS`, `EINVAL`, or `EOPNOTSUPP`,
    never on `EEXIST`) to protect against concurrent host-side creation.
- **Directory and file moves (`curated_move`):**
  - Validate `src` (via `O_NOFOLLOW`), `dst` extension (for regular files),
    `dst` non-existence, `expected_sha256` (optional 64-char hex compared via
    `hmac.compare_digest` for files; rejected for directories), and
    self-descendant refusal (for directories) *before* creating destination
    parent directories.
  - Perform the rename under the mutation lock using glibc's
    `renameat2(RENAME_NOREPLACE)` via `ctypes.CDLL(None, use_errno=True)`
    (falling back to `lstat`-checked `os.rename` only on `ENOSYS`, `EINVAL`, or
    `EOPNOTSUPP`, never on `EEXIST`) so an existing empty directory at `dst` is
    never silently overwritten. Clean up newly created empty destination
    parents if rename fails, and prune empty source parent directories within
    `/data/curated` (stopping at `/data/curated`) on success.
- **Compare-and-swap replace (`curated_replace`):** Requires 64-char hex
  `expected_sha256` (compared via `hmac.compare_digest`) and exactly one of
  `drop_path` or `content`.
  1. Outside the mutation lock: validate `drop_path` via `O_NOFOLLOW` and
     `fstat(S_ISREG)` (retaining `(parent_fd, leaf_name, st_dev, st_ino)`) and
     stream `max + 1` bytes and SHA-256 into a private `/tmp` staging file, or
     validate inline `content` UTF-8 and size.
  2. Inside the mutation lock: open `dst` from `/data/curated` root with
     `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, verify it is a regular file matching
     `expected_sha256` (failing closed before writing anything to
     `/data/curated` on `not_found` or mismatch); copy from `/tmp` (or write
     `content`) and `fsync` into `/data/curated/<parent>/.ingest-<8hex>.tmp`;
     open and traverse `/data/curated/.trash` and a collision-free
     `<utc-stamp[-n]>/` subdirectory via `O_DIRECTORY | O_NOFOLLOW`, rewind the
     already-opened `dst_fd` (`os.lseek`) to stream-copy and `fsync` old `dst`
     into `/data/curated/.trash/<utc-stamp[-n]>/<relpath>`, and `fsync` its
     parent directory (zero disappearance window); atomically
     `os.replace(tmp, dst_name, src_dir_fd=dst_parent_fd, dst_dir_fd=dst_parent_fd)`
     and `fsync` `dst`'s parent directory; and unlink `drop_path` via
     `os.unlink(leaf_name, dir_fd=parent_fd)` only after verifying
     `lstat(leaf_name, dir_fd=parent_fd)` matches `(st_dev, st_ino)` (treating
     `ENOENT` cleanly).
- **Soft-archive (`curated_archive`):** Opens and traverses
  `/data/curated/.trash` and its timestamped subdirectories with
  `O_DIRECTORY | O_NOFOLLOW` and moves a file (with optional 64-char hex
  `expected_sha256` compared via `hmac.compare_digest`) or directory (rejecting
  `expected_sha256`) into `/data/curated/.trash/<utc-stamp>/<relpath>` (using
  `<utc-stamp>-<n>` on the timestamp directory if a collision occurs so
  original filename segment lengths never grow beyond 200 bytes), pruning empty
  source parent directories within `/data/curated` (stopping at
  `/data/curated`).

## Implementation phases

### Phase 1: Core `library-drop` volume setup and `sidecars.py` allowlist

- **Files:**
  - `compose.yaml`: add `library-drop: {}` under `volumes:`, mount
    `library-drop:/var/lib/private-hermes/library-drop` in `setup` only (not
    `setup-storage`, matching `teep-auth`), and mount
    `library-drop:/mnt/library-drop` (`rw`) in `executor`.
  - `components/provisioning/storage.py` and
    `components/provisioning/setup.py`: initialize `library-drop` as UID
    `10000:10000`, mode `0o700`, `verify_locks=False` during `setup init` only
    (not `setup storage`, and not in `INTERNAL_VOLUMES` so no legacy
    `data/library-drop` migration runs).
  - `scripts/backup.py`: add `'library-drop'` to `EXCLUDED_VOLUMES`.
  - `scripts/sidecars.py`: add `'library-curator'` to `ENV_REQUIRED_BUILTINS`
    and `USAGE`, and add a narrow built-in-only allowlist
    `ALLOWED_SHARED_VOLUMES = {'library-curator': frozenset({'library-drop'})}`
    in `validate_merged_sidecar_model()` verifying `not sidecar.is_custom`,
    `src in allowed`, `resolved_name` is `None` or
    `f'{core.project_name}_{src}'`, `driver` is `None`, `''`, or `'local'`,
    and no `external: true` or `driver_opts` override exists.
  - `tests/test_sidecars.py`, `tests/test_backup.py`, `tests/test_storage.py`,
    and `tests/smoke.py`: update exact core-volume and executor-mount
    assertions (`tests/test_storage.py:248-280`) and `require_empty_project()`
    (`tests/smoke.py:107`), and add unit tests verifying `setup init` vs.
    `setup-storage` handling, backup exclusion, allowlist acceptance for
    built-in `library-curator`, and rejection for custom sidecars, volume
    aliasing overrides, and other core volumes.
  - `docs/configuration.md`: update the `setup` table (line 77), Persistent
    data layout (line 930), Backup scope excluded runtime volumes (line 1066),
    and narrow shared-volume boundary in Tor-routed sidecars.
- **Acceptance checks:** `make check` passes (all four Compose models valid,
  all unit tests green).

### Phase 2: `sidecars/library-curator/` MCP sidecar

- **Files:**
  - `sidecars/library-curator/Dockerfile`: `python:3.12-slim-bookworm`, zero
    pip dependencies, UID/GID `10000:10000`, installs
    `/opt/library-curator/curator_mcp.py`.
  - `sidecars/library-curator/.dockerignore`
  - `sidecars/library-curator/compose.yaml`: attaches to `sidecar-egress-net`,
    binds `<prefix>.84.3:8602`, `user: "10000:10000"` (omitting `init: true`
    so `curator_mcp.py` runs directly as PID 1 with `PR_SET_DUMPABLE=0` and no
    dumpable `docker-init` copy of `/proc/1/environ`), `cap_drop: [ALL]`,
    `security_opt: [no-new-privileges:true]`,
    `read_only: true`, `tmpfs: [/tmp:mode=1777]`, sets `HOME: "/tmp"` and
    clears `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `http_proxy`,
    `https_proxy`, and `all_proxy`, mounts
    `${CURATOR_DOCS_DIR:-./data/documents/curated}` at `/data/curated` (`rw`,
    `create_host_path: false`), `library-drop` at `/mnt/library-drop` (`rw`),
    and `./config/network/sidecar-resolv.conf` at `/etc/resolv.conf` (`ro`,
    `create_host_path: false`), and declares `volumes: {library-drop: {}}`.
  - `sidecars/library-curator/.env.example`
  - `sidecars/library-curator/curator_mcp.py`: stdlib Streamable HTTP MCP
    server implementing `umask(0o022)`, `PR_SET_DUMPABLE=0`, Bearer and strict
    `Host` and `Origin` guards, strict `Content-Length` and `Transfer-Encoding`
    checks, JSON-RPC `ping`, `O_NOFOLLOW` and `openat` path engine with
    `renameat2(RENAME_NOREPLACE)`, SSRF-pinned IPv4 `curated_fetch_url`
    (outside mutation lock, `Accept-Encoding: identity`, `Content-Length`
    check, `/tmp` staging then atomic copy), `curated_list`,
    `curated_save_text`, `curated_promote` (streamed `max + 1`, `dir_fd`
    inode-checked unlink), bounded `curated_status`, and
    `CURATOR_ALLOW_REORG`-gated `curated_move` (file and directory),
    `curated_replace` (stage-first CAS with `.trash/<stamp>/<relpath>`), and
    `curated_archive` (`.trash/<stamp>/<relpath>`).
  - `sidecars/library-curator/README.md` and `sidecars/README.md`: operator
    setup, Linux Docker and rootless Podman `setfacl` and `podman unshare
    setfacl` instructions for `CURATOR_DOCS_DIR` (host user plus UIDs `10000`,
    `10001`, and `10006`), tool reference, and Cryptomator and FUSE-T notes.
  - `tests/test_library_curator.py` and `tests/test_sidecars.py`: thorough
    stdlib unit tests covering every tool, path traversal, symlink and FIFO
    rejection, `dir_fd` unlink TOCTOU protection, streamed `max + 1` growth
    protection, `PR_SET_DUMPABLE`, SSRF, redirect, `Content-Encoding`,
    `Content-Length` truncation, and pinned-IP blocking (including `127.0.0.1`,
    `192.0.0.9`, `198.18.255.254`, `<prefix>.84.3`), directory auto-creation
    and directory moves (including self-descendant refusal and existing empty
    directory non-overwrite), extension enforcement on `move`, `replace`, and
    `save_text`, conflict dedupe and fail-closed rejection, stage-first CAS
    replace and `.trash/<stamp>/<relpath>` archive (including 200-byte
    filenames), `CURATOR_ALLOW_REORG=false` hiding and rejection, `ping`,
    `Host`, `Origin`, `Transfer-Encoding`, `Content-Length`, and Bearer auth,
    and concurrent non-blocking reads during slow fetch.
- **Acceptance checks:** `make check`, `tests/test_library_curator.py`,
  `./scripts/sidecars.py library-curator config`, and
  `./scripts/sidecars.py library-curator build` pass.

### Phase 3: Opt-in `bibliotheque_reindex` MCP trigger

- **Files:**
  - `sidecars/bibliotheque/patches/0005-mcp-reindex-trigger.patch`:
    - Parses `BIBLIOTHEQUE_ALLOW_MCP_REINDEX` strictly (default `false`;
      redacts invalid values at the parse boundary).
    - When `true` in read-only mode, updates `_server_instructions()` and
      exposes zero-argument `bibliotheque_reindex` targeting validated
      `BIBLIOTHEQUE_REINDEX_PATH` (non-symlink absolute directory, matching
      patches `0001` and `0003`) via single-flight background
      `scripts/reindex.py --root <resolved_root> --summary-only <path>`.
    - Resolves `.corpus/.reindex.lock` using the same `BIBLIOTHEQUE_ROOT`
      resolution (`tools._root(None)`) and probes it non-blockingly
      (`LOCK_EX | LOCK_NB`) so an active scheduled (`entrypoint.py`) or CLI
      reindex returns `already_running` without spawning a duplicate worker.
    - Uses a dedicated background waiter thread to drain bounded stdout and
      stderr (preventing pipe deadlocks), reap `proc.wait()`, and update
      `last_reindex` under a lock (exposed in `bibliotheque_reindex` and
      `bibliotheque_status` only when `BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true`,
      omitting secrets and file paths so default `false` deployments keep an
      unchanged `bibliotheque_status` payload).
    - Installs `SIGTERM` and `SIGINT` handlers in `scripts/mcp_http_server.py`
      that stop `ThreadingHTTPServer` without deadlocking `serve_forever()` on
      the main thread (via a shutdown thread or signal-driven exit) and
      terminate and reap any active MCP-triggered child cleanly in `finally`.
    - Omits any post-completion debounce timer, keeps `bibliotheque_ingest_dir`
      and `bibliotheque_add_source` hidden, and rejects any arguments to
      `bibliotheque_reindex`.
    - Includes in-image unit tests (`tests/test_mcp_reindex.py`).
  - `sidecars/bibliotheque/Dockerfile`: apply `0005-mcp-reindex-trigger.patch`
    in the patch loop.
  - `sidecars/bibliotheque/.env.example`, `sidecars/bibliotheque/README.md`
    (updating patch count and unittest command), `docs/configuration.md`
    (updating patch list at lines 1203-1207), and `tests/test_sidecars.py`.
- **Acceptance checks:** `make check`,
  `./scripts/sidecars.py bibliotheque build`, and running all 5 patch unit test
  files inside `private-hermes-bibliotheque:local` pass.

### Phase 4: Bundled Hermes skill, runtime smoke test, and owning docs

- **Files:**
  - `components/hermes/skills/research/library-curator/SKILL.md`: conditional
    Hermes skill (`requires_toolsets: [mcp-library-curator]`) guiding
    `curated_fetch_url`, `curated_save_text` (recommending `.md` or `.txt` for
    searchable notes), staging binary files into `/mnt/library-drop` via
    `terminal`, `execute_code`, or `browser_exec` (noting `/mnt/library-drop`
    is outside SSH `write_file` roots) followed by `curated_promote`,
    `curated_move`, `curated_replace`, `curated_archive`,
    `/data/pdfs/<subpath>/...` alignment with `anymd` and `bibliotheque`, and
    calling `bibliotheque_reindex` when available.
  - `components/hermes/skills/research/anymd-sidecar/SKILL.md`: concise note
    clarifying that when `library-curator` is attached, the agent can promote
    or fetch documents into the curated library so `anymd` can read them.
  - `tests/hermes_build.py` and `tests/test_sidecars.py`: extend UID `10000`
    built-image skill gating tests to verify `library-curator` stays hidden
    without `mcp-library-curator` and activates when registered.
  - `tests/library_curator_smoke.py` and `Makefile` (`library-curator-test`
    target, documented in `docs/development.md` rather than `make help`):
    isolated live-stack runtime smoke test covering:
    - Allowed paths: nested `curated_save_text`, `curated_promote` from
      `/mnt/library-drop` (confirming unlink and fresh inode), `curated_list`,
      `curated_move` (file and directory), `curated_replace` (CAS and
      `.trash/<stamp>/<relpath>`), `curated_archive` (to
      `.trash/<stamp>/<relpath>`), `anymd` reading promoted files under
      `/data/pdfs/<subpath>/...`, and `bibliotheque_reindex` plus
      `bibliotheque_search` finding promoted files and reaping archived ones.
    - Forbidden paths: symlink and FIFO in `/mnt/library-drop` rejected,
      `curated_move` extension bypass rejected, `curated_fetch_url` against
      `127.0.0.1`, `198.18.255.254` (`host.docker.internal`), and
      `<prefix>.84.3:8080` (`anymd`) rejected, unauthenticated and wrong-`Host`
      MCP calls rejected, `CURATOR_ALLOW_REORG=false` rejects `move`,
      `replace`, and `archive`, `executor` cannot connect to
      `<prefix>.84.3:8602`, and `library-curator` cannot connect to `executor`,
      `teep`, or `hermes`.
  - Owning guides: `README.md`, `docs/configuration.md`,
    `docs/updates-and-plugins.md`, `docs/development.md`, `sidecars/README.md`,
    `sidecars/library-curator/README.md`, and `sidecars/bibliotheque/README.md`.
- **Acceptance checks:** `make check`, `python3 tests/hermes_build.py`,
  `python3 tests/library_curator_smoke.py` on Docker, local link check, and
  `git diff --check`.

## Review checkpoints

1. **Pre-implementation design review (plan baseline):**
   - **Scope:** `docs/plans/library-curator.md` against `AGENTS.md`, owning
     guides, Compose files, `scripts/sidecars.py`, `scripts/backup.py`,
     `components/provisioning/storage.py`, and
     `reference_repos/RAG/bibliotheque`.
   - **Required evidence:** Link check, ASCII check, and `git diff --check`.
   - **Exit criteria:** Zero unresolved material findings from a fresh
     independent design reviewer and operator confirmation before Phase 1.
2. **Per-phase reviews (Phases 1 through 4):**
   - **Scope:** Each exact phase commit SHA and any `--fixup` commits produced
     by that review round.
   - **Required evidence:** Passing acceptance checks listed in that phase.
   - **Exit criteria:** Zero unresolved material findings before starting the
     next dependent phase.
3. **Final integration boundary and whole-changeset review:**
   - **Scope:** Full accumulated series `3f5f8f17..HEAD`, unsquashed `--fixup`
     and standalone `fix` commits, complete call chains, and owning guides.
   - **Required evidence:** `make check`, `python3 tests/hermes_build.py`,
     in-image `bibliotheque` unittest suite, `tests/library_curator_smoke.py`
     (with any omitted Linux or Podman runs explicitly recorded), and
     post-squash tree-parity verification (`git diff <pre-squash-HEAD> HEAD`
     empty).
   - **Exit criteria:** Zero unresolved material findings on pre-squash,
     post-squash, and whole-changeset reviews, and zero leftover `fixup!` or
     `amend!` commits.
4. **Plan cleanup:**
   - **Scope:** Removal of `docs/plans/library-curator.md` on
     `agent_curated_rag` after user review and approval.
   - **Required evidence:** Local link check and `git diff --check`.
   - **Exit criteria:** Clean plan-free cleanup review over the final combined
     diff.

## Engine coverage and limits

- **macOS Docker Desktop (ARM64):** Runs full unit, build, and
  `tests/library_curator_smoke.py` live-stack checks, including VirtioFS
  bind-mount latency and real operator validation on FUSE-T, Cryptomator, and
  iCloud Drive. Does not prove Linux cross-UID POSIX ACL enforcement or Podman
  user-namespace mapping.
- **Native Linux Docker and rootless Podman:** Compose models are validated in
  `make check` (`compose.yaml` and `compose.podman.yaml`), and
  `library-curator` runs as UID `10000` with `umask(0o022)` creating `0666`
  files and `0777` directories without post-creation `chmod` so default POSIX
  ACLs preserve host-user write access while `anymd` (`10001`) and
  `bibliotheque` (`10006`) read curated files cleanly. Live runtime execution
  of `tests/library_curator_smoke.py` on native Linux Docker and rootless
  Podman (including host `setfacl` and `podman unshare setfacl` on
  `CURATOR_DOCS_DIR`) remains required before claiming Linux and Podman
  runtime qualification; record omitted engine runs explicitly at handoff if
  executed on macOS only.

## Authority limits

- Local commits and local `--fixup` squashing on `agent_curated_rag` are
  authorized by `AGENTS.md`.
- Do not push, merge, publish, modify `reference_repos/`, touch host
  Cryptomator or iCloud user data during automated tests (always use
  disposable temporary directories in tests), or rewrite pre-baseline history
  without explicit user authorization.
