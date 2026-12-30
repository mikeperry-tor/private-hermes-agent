# `library-curator` sidecar

Stdlib-only Streamable HTTP MCP server for agent document curation into an
operator-selected curated directory (`/data/curated`), listening on
`<prefix>.84.3:8602`.

`library-curator` lets Hermes agents save notes, fetch public HTTP(S) documents
over Tor without `anymd`'s 30-second URL timeout, promote binary files staged
by the SSH executor in the shared `library-drop` volume (`/mnt/library-drop`),
and organize curated subdirectories without granting `executor` or
`library-curator` write access to the operator's primary library, or exposing
`./data/executor/workspace` to `anymd` or `bibliotheque`.

## 1. Allowlist the MCP port

Add port `8602` to `config/network/mcp-allowlist.json` (adjusting `10.203` for
`NETWORK_PREFIX`):

```json
[
  {"ip": "10.203.84.3", "port": 8602}
]
```

Recreate the stack (`make down && make up`) so the firewall applies the updated
allowlist.

## 2. Configure `sidecars/library-curator/.env`

Create the curated directory on the host first (typically a dedicated
subdirectory inside `BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR`, such as
`/path/to/documents/curated`; `compose.yaml` sets `create_host_path: false` so
an unmounted path such as a locked Cryptomator vault fails startup visibly).

```sh
cp sidecars/library-curator/.env.example sidecars/library-curator/.env
chmod 600 sidecars/library-curator/.env
```

Key settings in `sidecars/library-curator/.env`:

- `CURATOR_DOCS_DIR`: Absolute host path mounted read-write at `/data/curated`.
  `library-curator` never mounts the parent document library. Keep
  `CURATOR_DOCS_DIR` disjoint from executor-writable host shares
  (`CODE_EXECUTOR_BIND_MOUNTS` and `./data/executor/`).
- `CURATOR_HTTP_TOKEN`: Required bearer token for HTTP MCP access
  (`openssl rand -hex 32`).
- `CURATOR_LIBRARY_SUBPATH`: Relative subpath under `/data/pdfs` (default
  `curated`) used to compute returned `anymd_path` values
  (`/data/pdfs/<subpath>/<relpath>`). Leave empty if `CURATOR_DOCS_DIR` lives
  outside `BIBLIOTHEQUE_DOCS_DIR` and `ANYMD_DOCS_DIR`.
- `CURATOR_ALLOW_REORG`: Enables `curated_move`, `curated_replace`, and
  `curated_archive` (default `true`). Set `false` for strict append-only
  curation.
- `CURATOR_MAX_FILE_MB`: Fail-closed `max + 1` byte limit for
  `curated_fetch_url` and `curated_promote` (default `250`).
- `CURATOR_FETCH_TIMEOUT`: Socket connect and read inactivity timeout in
  seconds for `curated_fetch_url` (default `120`; not a whole-download
  deadline). Hermes enforces its own default 300-second MCP tool call timeout,
  so very large or slow Tor downloads may still finish in the background after
  Hermes times out; stage slow downloads in `/mnt/library-drop` from the
  executor and call `curated_promote` when needed.
- `CURATOR_ALLOW_MEDIA`: Set `true` to add `bibliotheque`'s image, audio, and
  video extensions (for local EmbeddingGemma-2 indexing). Mutually exclusive
  with `CURATOR_ALLOWED_EXTENSIONS`.
- `CURATOR_ALLOWED_EXTENSIONS`: Optional comma-separated extension list
  overriding the default document set (mutually exclusive with
  `CURATOR_ALLOW_MEDIA=true`).

After editing `sidecars/library-curator/.env`, recreate the sidecar (`down`
then `up`).

### Linux and rootless Podman host permissions

`library-curator` runs as UID `10000` with `umask(0o022)` and creates files and
directories without post-creation `chmod` calls so default POSIX ACLs stay
intact. On macOS (Docker Desktop), file sharing works without extra ACL setup.

On Linux, grant write access to UID `10000` and read access to `anymd` (UID
`10001`) and `bibliotheque` (UID `10006`) alongside your host user on
`CURATOR_DOCS_DIR` (with default ACLs so newly created files inherit access; on
Debian and Ubuntu, install the `acl` package if `setfacl` is missing):

- **Native Linux Docker:**

  ```sh
  setfacl -R -m u:"$USER":rwX,u:10000:rwX,u:10001:rX,u:10006:rX \
    -m d:u:"$USER":rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX \
    /path/to/documents/curated
  ```

- **Rootless Podman** (inside your user namespace, where container UID `0`
  maps to your host user):

  ```sh
  podman unshare setfacl -R -m u:0:rwX,u:10000:rwX,u:10001:rX,u:10006:rX \
    -m d:u:0:rwX,d:u:10000:rwX,d:u:10001:rX,d:u:10006:rX \
    /path/to/documents/curated
  ```

On filesystems such as Cryptomator mounted via FUSE-T over iCloud Drive, unlock
the vault before starting Docker Desktop and running `make up` or
`./scripts/sidecars.py library-curator up` (if you lock and remount the vault
while Docker Desktop is already running, restart Docker Desktop so VirtioFS
clears its cached mountpoint vnode). Note that `create_host_path: false`
catches a missing host directory, not an empty unmounted mountpoint directory
left behind while a vault is locked. `curated_list` uses metadata-only
directory scans by default so browsing does not trigger bulk FUSE-T reads or
iCloud downloads.

### Concurrent host editing limits

Concurrent host or cloud-sync edits to files inside `CURATOR_DOCS_DIR` while
the agent is writing or running `curated_replace` are unsupported.
`curated_replace` uses stage-first `os.replace` so `anymd` and `bibliotheque`
never see a missing file mid-read; however, because POSIX has no atomic
compare-and-swap rename against an external host writer, a host edit or cloud
sync that lands between the SHA-256 check and `os.replace` could be overwritten
while `.trash/` retains only the earlier inode. If you ever need multi-writer
preservation at the cost of a brief missing-file window, moving the existing
destination into `.trash/` before publishing the staged file preserves any
displaced host edit instead of unlinking it.

## 3. Build and start

```sh
./scripts/sidecars.py library-curator build
./scripts/sidecars.py library-curator up
```

Or add `library-curator` to `ENABLED_SIDECARS` in root `.env` (for example
`ENABLED_SIDECARS=anymd,bibliotheque,library-curator`) so `make up` builds and
starts it automatically.

## 4. Register the MCP endpoint in Hermes

In `hermes-config` or the WebApp MCP settings, add an HTTP MCP server named
`library-curator`:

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

## MCP tools

- `curated_list`: Paginated metadata-only directory and file listing under
  `/data/curated` (set `include_sha256=true` only when hashes are needed).
- `curated_fetch_url`: Tor-routed public IPv4 HTTP(S) download with explicit
  SSRF and redirect validation, `/tmp` staging, and atomic create-only publish
  (auto-creates missing parent directories).
- `curated_save_text`: Writes UTF-8 text or Markdown notes directly into
  `/data/curated` (restricted to allowed text extensions; auto-creates missing
  parent directories).
- `curated_promote`: Promotes a regular file staged in `/mnt/library-drop` via
  `O_NOFOLLOW`, `fstat(S_ISREG)`, and streamed `max + 1` bounds, copies it to a
  fresh inode in `/data/curated`, and unlinks the verified drop file.
- `curated_status`: Reports configuration, extension allowlists, and a bounded
  pending drop count.
- `curated_move` (when `CURATOR_ALLOW_REORG=true`): Moves or renames a file or
  directory within `/data/curated`, auto-creating missing destination parents
  and refusing overwrites or self-descendant directory moves.
- `curated_replace` (when `CURATOR_ALLOW_REORG=true`): Compare-and-swap file
  replacement requiring `expected_sha256`, archiving the prior version to
  `.trash/<utc-stamp>/<relpath>` before atomic replacement.
- `curated_archive` (when `CURATOR_ALLOW_REORG=true`): Soft-deletes a file or
  directory into `.trash/<utc-stamp>/<relpath>` (never hard `rm`).

## Stopping and backups

`make down` stops and removes this container automatically. To stop only
`library-curator`:

```sh
./scripts/sidecars.py library-curator down
```

`make backup` includes `sidecars/library-curator/.env` automatically and
excludes the transient `library-drop` volume. Back up `CURATOR_DOCS_DIR` with
your host document library separately from `make backup`.
