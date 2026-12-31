# `anymd` sidecar

Multi-format document reader and Tor-routed remote URL reader using
`ghcr.io/sylphxai/anymd:latest`, listening on `<prefix>.84.3:8080`.

`anymd` mounts your host document tree read-only at `/data/library` (which is
also its working directory, so both `/data/library/...` absolute paths and
root-relative paths match `bibliotheque` when `ANYMD_DOCS_DIR` and
`BIBLIOTHEQUE_DOCS_DIR` point to the same host directory). Remote URL fetches
route through Tor via `sidecar-egress-net`.

## Quick start (recommended)

1. **Create `sidecars/anymd/.env`** (`chmod 600`) and set the two required
   keys:

   ```sh
   cp sidecars/anymd/.env.example sidecars/anymd/.env
   chmod 600 sidecars/anymd/.env
   ```

   ```env
   ANYMD_DOCS_DIR=/path/to/documents
   MCP_API_KEY=<output of openssl rand -hex 32>
   ```

   On Linux hosts with private (`0600`/`0700`) document trees, see
   [Linux document-directory permissions](../README.md#linux-document-directory-permissions)
   (`anymd` runs as UID `10001`).

2. **Allowlist port `8080`** in `config/network/mcp-allowlist.json` (adjusting
   `10.203` for `NETWORK_PREFIX`):

   ```json
   [
     {"ip": "10.203.84.3", "port": 8080}
   ]
   ```

3. **Enable the sidecar in root `.env` and start the stack:**

   ```env
   ENABLED_SIDECARS=anymd
   ```

   ```sh
   make down && make up
   ```

   `make up` starts every sidecar listed in `ENABLED_SIDECARS` and applies the
   updated allowlist. `make down` stops and removes managed sidecar containers
   while preserving persistent data.

4. **Register the MCP endpoint in Hermes** (via `hermes-config` or the WebApp
   MCP settings):

   - **Server name:** `anymd` (for example, `mcp_servers.anymd`). Keeping the
     exact name `anymd` registers toolset `mcp-anymd` and automatically
     activates the bundled `anymd-sidecar` conditional skill when
     `tools.tool_search.enabled` is `"off"` (Private Hermes's default profile
     template; when Tool Search is `"auto"` or `"on"`, Hermes defers MCP tools
     behind `tool_call` and omits `mcp-anymd` from the skill index). A
     different server name still serves tools, but does not activate the skill.
   - **URL:** `http://10.203.84.3:8080/mcp` (adjusting `10.203` for
     `NETWORK_PREFIX`)
   - **Header:** `X-API-Key: <MCP_API_KEY>` (the packaged `anymd` binary
     requires `X-API-Key`, not `Authorization: Bearer`)

## Configuration reference (`sidecars/anymd/.env`)

- `ANYMD_DOCS_DIR` (required): Absolute host path to the read-only document
  tree mounted at `/data/library`.
- `MCP_API_KEY` (required): `X-API-Key` secret for HTTP MCP access
  (`openssl rand -hex 32`).

After editing `sidecars/anymd/.env`, recreate the sidecar (`make down && make
up`, or `down` then `up` via `./scripts/sidecars.py`).

## MCP tools

- `read`: Converts a file or directory listing under `/data/library`, or a
  public `http(s)` URL, into Markdown (PDF, DOCX, PPTX, XLSX/XLS/ODS, CSV, EPUB,
  HTML, Markdown/text, images, audio/video, SRT/VTT) with page, slide, or sheet
  markers and cursor pagination (`pages`, `node`, `max_tokens`, `cursor`,
  `ocr`, `images`, `revisions`, and optional `transcript`).
- `outline`: Returns a document heading tree with stable node IDs, title paths,
  and page, slide, or chapter ranges (`format` `json` or `tree`) for passing
  to `read`.
- `search`: Searches one file, multiple files, directories (recursive and
  `.gitignore`-aware), or URLs with `mode` (`auto`, `literal`, or `ranked`
  BM25) and optional `glob` filtering, returning file paths, page, slide, or
  sheet locators, and matched snippets.
- `inspect`: Document evidence operations for PDFs (`inspect`, `render_page`,
  `extract_regions`, `ocr_pages`, `analyze_regions`, `structure`, and
  `compare`). `cite_check`, `video_timeline`, and `render_frame` require an
  `anymd Pro` license (not configured by default).

## Limitations and bundled agent skill

- **Read-only `/data/library` scope only:** `anymd` only mounts `ANYMD_DOCS_DIR`
  read-only at `/data/library` and cannot see files inside the SSH executor
  (`/workspace`, `/home/runner`, or `CODE_EXECUTOR_BIND_MOUNTS`). Do not bind
  executor-writable directories into `anymd`: the executor runs untrusted code,
  whereas `anymd` holds `MCP_API_KEY`, mounts `ANYMD_DOCS_DIR`, and shares
  `sidecar-egress-net`. Concurrent executor writes also expose `anymd`'s
  path-admission checks to symlink TOCTOU races and bypass Hermes's SSH
  protected-file denials on shared projects.
- **Fixed 30-second remote URL timeout:** Upstream `anymd` enforces a hardcoded
  30-second total deadline across DNS resolution, TLS handshakes, redirects,
  and downloading the full response body, with no runtime override. Larger or
  slower remote PDFs frequently time out over Tor.
- **Bundled `anymd-sidecar` skill:** Private Hermes packages a conditional skill
  at `/opt/hermes/skills/research/anymd-sidecar/SKILL.md` that Hermes syncs
  into profiles and shows in the system prompt only when the `mcp-anymd`
  toolset is active. It warns the agent about both limits so it downloads and
  extracts timed-out remote PDFs inside the SSH executor instead of trying to
  read executor paths through `anymd`. Existing named profiles pick up newly
  bundled skills on their next CLI or TUI launch (see
  [Inspect and reset bundled skills](../../docs/updates-and-plugins.md#inspect-and-reset-bundled-skills));
  profiles created with `--no-skills` sync essential skills only.

## Manual management, updating, and backups

Using `ENABLED_SIDECARS` in root `.env` is strongly recommended so `make up`
recreates `anymd` together with `bibliotheque` and `library-curator` and keeps
mounts and shared library paths synchronized across updates. If you manage
`anymd` manually instead, recreate it after `make up`:

```sh
./scripts/sidecars.py anymd up
./scripts/sidecars.py anymd down
```

`compose.yaml` tracks `:latest`. To update the upstream image:

```sh
docker pull ghcr.io/sylphxai/anymd:latest   # or podman pull
./scripts/sidecars.py anymd down && ./scripts/sidecars.py anymd up
```

`anymd-cache` is a named volume (`/home/anymd`, UID `10001`) preserved across
`down` and `up` and included automatically in `make backup` and `make restore`.
