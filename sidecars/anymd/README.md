# `anymd` sidecar

Multi-format document reader and Tor-routed remote URL reader using
`ghcr.io/sylphxai/anymd:latest`, listening on `<prefix>.84.3:8080`.

`anymd` mounts your host document tree read-only at `/data/pdfs` (which is also
its working directory, so both `/data/pdfs/...` absolute paths and root-relative
paths match `bibliotheque` when `ANYMD_DOCS_DIR` and `BIBLIOTHEQUE_DOCS_DIR`
point to the same host directory). Remote URL fetches route through Tor via
`sidecar-egress-net`.

## 1. Allowlist the MCP port

Add an entry to `config/network/mcp-allowlist.json` (adjusting `10.203` if you
changed `NETWORK_PREFIX` in root `.env`):

```json
[
  {"ip": "10.203.84.3", "port": 8080}
]
```

If the stack is already running, recreate it (`make down && make up`) so the
firewall picks up the new allowlist entry.

## 2. Configure `sidecars/anymd/.env`

```sh
cp sidecars/anymd/.env.example sidecars/anymd/.env
chmod 600 sidecars/anymd/.env
```

Edit `sidecars/anymd/.env`:

- `ANYMD_DOCS_DIR`: Absolute host path to the read-only document tree mounted
  at `/data/pdfs`.
- `MCP_API_KEY`: Required `X-API-Key` secret for HTTP MCP access. Generate one
  with `openssl rand -hex 32`.

On Linux hosts with private (`0600`/`0700`) document trees, see
[Linux document-directory permissions](../README.md#linux-document-directory-permissions)
(`anymd` runs as UID `10001`).

After editing `sidecars/anymd/.env`, recreate the sidecar (`down` then `up`).

## 3. Start the sidecar

Start manually:

```sh
./scripts/sidecars.py anymd up
```

Or add `anymd` to `ENABLED_SIDECARS` in root `.env` so `make up` starts it
automatically.

## 4. Register the MCP endpoint in Hermes

In `hermes-config` or the WebApp MCP settings, add an HTTP MCP server named
`anymd`:

- **Server name:** `anymd` (for example, `mcp_servers.anymd`). Keeping the
  exact name `anymd` registers toolset `mcp-anymd` and automatically activates
  the bundled `anymd-sidecar` conditional skill when `tools.tool_search.enabled`
  is `"off"` (Private Hermes's default profile template; when Tool Search is
  `"auto"` or `"on"`, Hermes defers MCP tools behind `tool_call` and omits
  `mcp-anymd` from the skill index). A different server name still serves
  tools, but does not activate the skill.
- **URL:** `http://10.203.84.3:8080/mcp` (adjusting `10.203` for
  `NETWORK_PREFIX`)
- **Header:** `X-API-Key: <MCP_API_KEY>` (the packaged `anymd` binary requires
  `X-API-Key`, not `Authorization: Bearer`)

## Limitations and bundled agent skill

- **Read-only `/data/pdfs` scope only:** `anymd` only mounts `ANYMD_DOCS_DIR`
  read-only at `/data/pdfs` and cannot see files inside the SSH executor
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

## Storage, updating, and stopping

- `anymd-cache` is a named volume (`/home/anymd`, UID `10001`) preserved across
  `down` and `up` and included automatically in `make backup` and `make restore`.
- `compose.yaml` tracks `:latest`. To update:

```sh
docker pull ghcr.io/sylphxai/anymd:latest   # or podman pull
./scripts/sidecars.py anymd down && ./scripts/sidecars.py anymd up
```

`make down` stops and removes this container automatically. To stop only
`anymd`:

```sh
./scripts/sidecars.py anymd down
```
