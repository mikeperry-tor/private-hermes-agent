# Optional MCP sidecars

This directory holds opt-in Compose overlays for third-party services attached
to `sidecar-egress-net`. Setting `ENABLED_SIDECARS` in root `.env` is strongly
recommended (especially for `anymd`, `bibliotheque`, and `library-curator`) so
`make up` rebuilds images, updates mounts, and synchronizes derived library
paths together across updates without desync. You can also manage individual
sidecars manually with `./scripts/sidecars.py`. `make down` automatically stops
and removes all managed sidecar containers in the project (tagged with
`private-hermes.sidecar=true`, covering both `ENABLED_SIDECARS` and sidecars
started manually via `./scripts/sidecars.py`) while preserving named volumes.
At the end of `make up`, Private Hermes prints an advisory notice if any
existing managed sidecar container is omitted from `ENABLED_SIDECARS` or if an
obsolete container remains from a renamed or removed service in an enabled
sidecar overlay (run `make down && make up` to clean up obsolete containers).
Overlays launched directly outside `./scripts/sidecars.py` and
`ENABLED_SIDECARS` remain unmanaged and must be stopped separately before
`make down`.

| Sidecar | Port on `<prefix>.84.3` | Purpose | Guide |
| --- | --- | --- | --- |
| `gitlab` | `3002` | GitLab Streamable HTTP MCP over Tor | [gitlab/README.md](gitlab/README.md) |
| `anymd` | `8080` | Multi-format document reader and Tor-routed remote URL reader | [anymd/README.md](anymd/README.md) |
| `bibliotheque` | `8601` | Hybrid semantic and BM25 document search over SQLite with remote embeddings and `anymd` | [bibliotheque/README.md](bibliotheque/README.md) |
| `library-curator` | `8602` | Curated document library MCP for Tor-routed fetches, notes, drop promotion, and reorganization | [library-curator/README.md](library-curator/README.md) |
| `signal` | `8085` | `signal-cli` HTTP JSON-RPC daemon over Tor for the Hermes Signal connector | [signal/README.md](signal/README.md) |

## General workflow

Each built-in sidecar has step-by-step instructions in its own README linked
above. The shared lifecycle across all sidecars is:

1. **Allowlist sidecar ports** in `config/network/mcp-allowlist.json`
   (adjusting `10.203` for `NETWORK_PREFIX`), for example:

   ```json
   [
     {"ip": "10.203.84.3", "port": 8080},
     {"ip": "10.203.84.3", "port": 8601}
   ]
   ```

   If a sidecar needs host or LAN access (such as `bibliotheque` reaching a
   host or Teep embedding port), also configure
   `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS` or
   `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS` in root `.env`. Recreate the stack with
   `make down && make up` to apply firewall changes.
2. **Create `sidecars/<name>/.env`** (`chmod 600`) from `.env.example` (not
   required for `signal`). Sidecar-specific environment variables belong in
   `sidecars/<name>/.env`, never in root `.env`. Recreate the sidecar (`down`
   then `up`) after editing its `.env`.
3. **Run any one-time initialization** (such as `bibliotheque build` or
   `signal link`) and start the sidecar:

   ```sh
   ./scripts/sidecars.py <name> up
   ```

   Or set `ENABLED_SIDECARS` in root `.env` (for example,
   `ENABLED_SIDECARS=anymd,bibliotheque,custom/my-tool`) so `make up` builds
   and starts them automatically after `sidecar-egress-net` is healthy.
4. **Register the sidecar in Hermes** (`scripts/sidecars.py` does not edit
   Hermes configuration; see each sidecar's README for exact URLs, auth
   headers, or per-profile variables).
5. **Stop sidecars:** `make down` stops and removes all managed sidecar
   containers automatically while preserving named volumes. To stop a single
   sidecar without stopping the stack:

   ```sh
   ./scripts/sidecars.py <name> down
   ```

Other commands supported by `./scripts/sidecars.py <name>`: `config`, `build`,
`logs`, `ps`, `ls` and `reindex` (`bibliotheque`), and `link` (`signal`).

## Custom user sidecars

To add your own sidecar without conflicting with future built-in sidecars or
polluting `git status`, place it under the gitignored `sidecars/custom/<name>/`
directory (containing `compose.yaml` and an optional mode-`0600` `.env`) and
reference it explicitly as `custom/<name>` in both `ENABLED_SIDECARS` and
`./scripts/sidecars.py`.

1. Allowlist `<prefix>.84.3` and the sidecar's listening port in
   `config/network/mcp-allowlist.json` (adjusting `10.203` for
   `NETWORK_PREFIX`), then recreate the stack (`make down && make up`):

   ```json
   [
     {"ip": "10.203.84.3", "port": 3030}
   ]
   ```

2. Create `sidecars/custom/my-sidecar/.env` (`chmod 600`, if needed) and
   `sidecars/custom/my-sidecar/compose.yaml`:

   ```yaml
   services:
     my-sidecar:
       image: example/my-sidecar:<pinned-tag>
       network_mode: service:sidecar-egress-net
       depends_on:
         sidecar-egress-net:
           condition: service_healthy
       user: "10006:10006"
       env_file:
         - path: sidecars/custom/my-sidecar/.env
           required: false
       environment:
         HOST: "${NETWORK_PREFIX:-10.203}.84.3"
         PORT: "3030"
         HOME: "/tmp"
         HTTP_PROXY: ""
         HTTPS_PROXY: ""
         ALL_PROXY: ""
         http_proxy: ""
         https_proxy: ""
         all_proxy: ""
       cap_drop: [ALL]
       security_opt: [no-new-privileges:true]
       read_only: true
       tmpfs:
         - /tmp:mode=1777
       volumes:
         # Required: sidecar-egress-net drops engine DNS, so queries route through Tor.
         - type: bind
           source: ./config/network/sidecar-resolv.conf
           target: /etc/resolv.conf
           read_only: true
           bind:
             create_host_path: false
       restart: unless-stopped
   ```

   Adjust the transport, port, and writable-directory settings to match the
   image, and enable server authentication when supported. If an HTTP server
   enforces a `Host` header allowlist that defaults to `localhost`, add
   `<prefix>.84.3` to its allowed hosts.

3. Validate and start the sidecar (or add `custom/my-sidecar` to
   `ENABLED_SIDECARS` in root `.env` so `make up` starts it automatically):

   ```sh
   ./scripts/sidecars.py custom/my-sidecar config
   ./scripts/sidecars.py custom/my-sidecar up
   ```

4. Register the endpoint in Hermes (for an HTTP MCP server, use `hermes-config`
   or the WebApp MCP settings, then restart the `hermes` gateway):

   ```sh
   python3 scripts/stack.py compose run --rm --no-deps hermes-config \
     set mcp_servers.my_sidecar.url 'http://10.203.84.3:3030/mcp'
   ```

   For a named profile, pass `-e HERMES_HOME=/opt/data/profiles/<profile>` right
   after `--no-deps`.

Custom Compose files remain trusted operator input: `./scripts/sidecars.py`
validates `network_mode: service:sidecar-egress-net`, `cap_drop: [ALL]`,
absence of `cap_add` and `privileged`, and core service, volume, and
build-image collisions, while `no-new-privileges`, the resolver mount, and
listener addresses remain operator responsibilities.

## Linux document-directory permissions

`anymd` (UID `10001`) and `bibliotheque` (UID `10006`) mount the host document
tree read-only at `/data/library`. On macOS (Docker Desktop) and on Linux trees
with standard `0644`/`0755` permissions, both sidecars read files without extra
setup.

On Linux, if your document directory uses private permissions (`0600`/`0700`)
and either sidecar reports `Permission denied`, grant read-only access to those
UIDs (with default ACLs so newly added files inherit read access):

- **Native Linux Docker** (no `sudo` required when you own the files):

  ```sh
  setfacl -R -m u:10001:rX,u:10006:rX -m d:u:10001:rX,d:u:10006:rX /path/to/documents
  ```

- **Rootless Podman** (runs inside your user namespace without `sudo`):

  ```sh
  podman unshare setfacl -R -m u:10001:rX,u:10006:rX -m d:u:10001:rX,d:u:10006:rX /path/to/documents
  ```

On filesystems without POSIX ACL support, use `chmod -R a+rX /path/to/documents`
if the directory does not need to stay private from other local users.

See [Tor-routed sidecars](../docs/configuration.md#tor-routed-sidecars) for
isolation boundaries, host and LAN grant rules, `bibliotheque` patch details,
and backup scope.
