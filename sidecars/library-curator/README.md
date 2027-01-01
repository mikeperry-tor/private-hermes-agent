# `library-curator` sidecar

Stdlib-only Streamable HTTP MCP server for agent document curation into a
configured host folder, listening on `<prefix>.84.3:8602`.

`library-curator` lets Hermes agents fetch public documents over Tor, promote
documents staged by the agent in its SSH executor into your curated folder, and
reorganize curated subdirectories.

`CURATOR_DOCS_DIR` supports three host layouts:

- **Dedicated subdirectory inside your library (recommended):** Set
  `CURATOR_DOCS_DIR` to a subfolder inside `BIBLIOTHEQUE_DOCS_DIR` and
  `ANYMD_DOCS_DIR` (for example `/path/to/documents/hermes_curated`). `anymd`
  and `bibliotheque` keep read-only access to the whole library, while
  `library-curator` can write only inside that subfolder.
- **Whole library:** Set `CURATOR_DOCS_DIR` equal to `BIBLIOTHEQUE_DOCS_DIR`
  and `ANYMD_DOCS_DIR` (for example `/path/to/documents`) to let the agent
  curate the entire tree. Set `CURATOR_ALLOW_REORG=false` if you want the agent
  to add files there without moving, replacing, or archiving existing ones.
- **Standalone folder:** Point `CURATOR_DOCS_DIR` at a disjoint host folder
  (neither inside nor a parent of `BIBLIOTHEQUE_DOCS_DIR` and
  `ANYMD_DOCS_DIR`, or run without them); curated files use relative paths.
  Standalone path formatting alone does not isolate overlapping host trees, so
  keep the folder disjoint when you do not want `anymd` or `bibliotheque` to
  see curated files.

When `CURATOR_DOCS_DIR` matches or sits inside `BIBLIOTHEQUE_DOCS_DIR` and
`ANYMD_DOCS_DIR`, `make up` and `./scripts/sidecars.py library-curator up`
automatically derive the matching `/data/library/...` writable root from the
effective Compose bind mounts so `library-curator`, `bibliotheque`, and `anymd`
share one consistent path view with no extra subpath configuration. When
`ENABLED_SIDECARS` is non-empty, only enabled `anymd` and `bibliotheque`
sidecars participate in path derivation; when `ENABLED_SIDECARS` is empty,
whichever of `sidecars/anymd/.env` and `sidecars/bibliotheque/.env` exist are
used.

## Quick start (recommended)

1. **Create the curated subdirectory** inside your document library (for
   example `mkdir -p /path/to/documents/hermes_curated`). `compose.yaml` sets
   `create_host_path: false`, so an unmounted path such as a locked Cryptomator
   vault fails startup visibly instead of creating an empty folder.

2. **Create `sidecars/library-curator/.env`** (`chmod 600`) and set the two
   required keys (the rest have defaults):

   ```sh
   cp sidecars/library-curator/.env.example sidecars/library-curator/.env
   chmod 600 sidecars/library-curator/.env
   ```

   ```env
   CURATOR_DOCS_DIR=/path/to/documents/hermes_curated
   CURATOR_HTTP_TOKEN=<output of openssl rand -hex 32>
   ```

   On Linux with private `0600` or `0700` directories or if you want your host
   user to edit agent-created files directly, run the one-time ACL command in
   [Linux and rootless Podman host permissions](#linux-and-rootless-podman-host-permissions).

3. **Allowlist port `8602`** in `config/network/mcp-allowlist.json` (adjusting
   `10.203` for `NETWORK_PREFIX`):

   ```json
   [
     {"ip": "10.203.84.3", "port": 8602}
   ]
   ```

4. **Enable the sidecar in root `.env` and start the stack:**

   ```env
   ENABLED_SIDECARS=anymd,bibliotheque,library-curator
   ```

   ```sh
   make down && make up
   ```

   `make up` builds and starts every sidecar in `ENABLED_SIDECARS` and applies
   the updated allowlist. `make down` stops and removes managed sidecar
   containers while preserving persistent data.

5. **Register the MCP endpoint in Hermes** (via `hermes-config` or the WebApp
   MCP settings):

   - **Server name:** `library-curator` (for example
     `mcp_servers.library-curator`) so Hermes registers toolset
     `mcp-library-curator` and automatically activates the bundled
     `library-curator` conditional skill when `tools.tool_search.enabled` is
     `"off"` (Private Hermes's default profile template; when Tool Search is
     `"auto"` or `"on"`, Hermes defers MCP tools behind `tool_call` and omits
     `mcp-library-curator` from the skill index). A different server name still
     serves tools, but does not activate the skill.
   - **URL:** `http://10.203.84.3:8602/mcp` (adjusting `10.203` for
     `NETWORK_PREFIX`)
   - **Header:** `Authorization: Bearer <CURATOR_HTTP_TOKEN>`

## Configuration reference (`sidecars/library-curator/.env`)

- `CURATOR_DOCS_DIR` (required): Absolute host path to the folder the agent
  may write into. Point it at a dedicated subdirectory inside
  `BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR` (such as
  `/path/to/documents/hermes_curated`) to isolate writes from the rest of your
  library, at `BIBLIOTHEQUE_DOCS_DIR` itself to curate the whole tree (pair
  with `CURATOR_ALLOW_REORG=false` for append-only whole-library mode), or
  outside the library for standalone curation. Keep it disjoint from
  executor-writable host shares (`CODE_EXECUTOR_BIND_MOUNTS` and
  `./data/executor/`).
- `CURATOR_HTTP_TOKEN` (required): Bearer token for HTTP MCP access
  (`openssl rand -hex 32`).
- `CURATOR_ALLOW_REORG`: Enables `curator_move`, `curator_replace`, and
  `curator_archive` (default `true`). Set `false` for strict append-only
  curation.
- `CURATOR_MAX_FILE_MB`: Fail-closed `max + 1` byte limit for
  `curator_fetch_url` and `curator_promote` (default `250`).
- `CURATOR_FETCH_TIMEOUT`: Socket connect and read inactivity timeout in
  seconds for `curator_fetch_url` (default `120`; not a whole-download
  deadline). Hermes enforces its own default 300-second MCP tool call timeout,
  so very large or slow Tor downloads may still finish in the background after
  Hermes times out; stage slow downloads in `/mnt/library-drop` from the
  executor and call `curator_promote` when needed.
- `CURATOR_ALLOW_MEDIA`: Set `true` to add `bibliotheque`'s image, audio, and
  video extensions (for local EmbeddingGemma-2 indexing). Mutually exclusive
  with `CURATOR_ALLOWED_EXTENSIONS`.
- `CURATOR_ALLOWED_EXTENSIONS`: Optional comma-separated extension list
  overriding the default document set (mutually exclusive with
  `CURATOR_ALLOW_MEDIA=true`).

After editing `sidecars/library-curator/.env` -- or after changing
`BIBLIOTHEQUE_DOCS_DIR`, changing `ANYMD_DOCS_DIR`, or adding or removing
`sidecars/anymd/.env` or `sidecars/bibliotheque/.env` -- recreate
`library-curator` (`make down && make up`, or
`./scripts/sidecars.py library-curator down` followed by
`./scripts/sidecars.py library-curator up`) so the derived path prefix stays in
sync. If you configured `sidecars/library-curator/.env` earlier with
`CURATOR_LIBRARY_SUBPATH`, remove that line before restarting
(`library-curator` rejects unrecognized `CURATOR_*` keys at startup).

## MCP tools

- `curator_list`: Paginated metadata-only directory and file listing of
  `CURATOR_DOCS_DIR` (set `include_sha256=true` only when hashes are needed).
- `curator_fetch_url`: Tor-routed public IPv4 HTTP(S) download with explicit
  SSRF and redirect validation, `/tmp` staging, and atomic create-only publish
  (auto-creates missing parent directories).
- `curator_store_text`: Stores UTF-8 text or Markdown notes directly into
  `CURATOR_DOCS_DIR` (restricted to allowed text extensions; auto-creates
  missing parent directories).
- `curator_promote`: Promotes a regular file staged in `/mnt/library-drop` via
  `O_NOFOLLOW`, `fstat(S_ISREG)`, and streamed `max + 1` bounds, copies it to a
  fresh inode in `CURATOR_DOCS_DIR`, and unlinks the verified drop file.
- `curator_status`: Reports configuration, extension allowlists, and a bounded
  pending drop count.
- `curator_move` (when `CURATOR_ALLOW_REORG=true`): Moves or renames a file or
  directory within `CURATOR_DOCS_DIR`, auto-creating missing destination
  parents and refusing overwrites or self-descendant directory moves.
- `curator_replace` (when `CURATOR_ALLOW_REORG=true`): Compare-and-swap file
  replacement requiring `expected_sha256`, archiving the prior version to
  `.trash/<utc-stamp>/...` under the writable root before atomic replacement.
- `curator_archive` (when `CURATOR_ALLOW_REORG=true`): Soft-deletes a file or
  directory into `.trash/<utc-stamp>/...` under the writable root (never hard
  `rm`).

## Linux and rootless Podman host permissions

On macOS (Docker Desktop), file sharing works without extra ACL setup. On
Linux, `library-curator` runs as UID `10000` with `umask(0o022)` and creates
files and directories without post-creation `chmod` calls so default POSIX ACLs
stay intact.

To keep `CURATOR_DOCS_DIR` private (`0700`) while granting write access to UID
`10000`, read access to `anymd` (UID `10001`) and `bibliotheque` (UID `10006`),
and write access for your host user on newly created files, run this one-time
command (on Debian and Ubuntu, install the `acl` package if `setfacl` is
missing):

- **Native Linux Docker:**

  ```sh
  setfacl -R -m u:"$USER":rwX,u:10000:rwX,u:10001:rX,u:10006:rX \
    -m d:u:"$USER":rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX \
    /path/to/documents/hermes_curated
  ```

- **Rootless Podman** (inside your user namespace, where container UID `0`
  maps to your host user):

  ```sh
  podman unshare setfacl -R -m u:0:rwX,u:10000:rwX,u:10001:rX,u:10006:rX \
    -m d:u:0:rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX \
    /path/to/documents/hermes_curated
  ```

Without the `acl` package, you must fall back to permissive modes (such as
`chmod 0777` on single-user hosts) or group permissions, and your host user
cannot directly edit files created by container UID `10000` without `sudo` or
`podman unshare`.

## Filesystem and concurrency caveats

On filesystems such as Cryptomator mounted via FUSE-T over iCloud Drive, unlock
the vault before starting Docker Desktop and running `make up` or
`./scripts/sidecars.py library-curator up` (if you lock and remount the vault
while Docker Desktop is already running, restart Docker Desktop so VirtioFS
clears its cached mountpoint vnode). Note that `create_host_path: false`
catches a missing host directory, not an empty unmounted mountpoint directory
left behind while a vault is locked. `curator_list` uses metadata-only
directory scans by default so browsing does not trigger bulk FUSE-T reads or
iCloud downloads.

Concurrent host or cloud-sync edits to files inside `CURATOR_DOCS_DIR` while
the agent is writing or running `curator_replace` are unsupported.
`curator_replace` uses stage-first `os.replace` so `anymd` and `bibliotheque`
never see a missing file mid-read; however, because POSIX has no atomic
compare-and-swap rename against an external host writer, a host edit or cloud
sync that lands between the SHA-256 check and `os.replace` could be overwritten
while `.trash/` retains only the earlier inode. If you ever need multi-writer
preservation at the cost of a brief missing-file window, moving the existing
destination into `.trash/` before publishing the staged file preserves any
displaced host edit instead of unlinking it.

## Manual management and backups

Using `ENABLED_SIDECARS` in root `.env` is strongly recommended so `make up`
rebuilds `library-curator` together with `anymd` and `bibliotheque` and keeps
images, mounts, and derived library paths synchronized across updates. If you
manage `library-curator` manually instead, run `build` before `up` after stack
updates so the container picks up image and path changes:

```sh
./scripts/sidecars.py library-curator build
./scripts/sidecars.py library-curator up
./scripts/sidecars.py library-curator down
```

`make backup` includes `sidecars/library-curator/.env` automatically and
excludes the transient `library-drop` volume. Back up `CURATOR_DOCS_DIR` with
your host document library separately from `make backup`.
