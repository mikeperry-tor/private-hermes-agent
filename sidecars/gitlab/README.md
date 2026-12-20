# `gitlab` sidecar

Tor-routed Streamable HTTP MCP server for GitLab using
`zereight050/gitlab-mcp:latest`, listening on `<prefix>.84.3:3002`.

## 1. Allowlist the MCP port

Add an entry to `config/network/mcp-allowlist.json` (adjusting `10.203` if you
changed `NETWORK_PREFIX` in root `.env`):

```json
[
  {"ip": "10.203.84.3", "port": 3002}
]
```

If the stack is already running, recreate it (`make down && make up`) so the
firewall picks up the new allowlist entry.

## 2. Configure `sidecars/gitlab/.env`

```sh
cp sidecars/gitlab/.env.example sidecars/gitlab/.env
chmod 600 sidecars/gitlab/.env
```

Edit `sidecars/gitlab/.env`:

- `GITLAB_API_URL`: Your GitLab API base URL (default
  `https://gitlab.com/api/v4`).
- `GITLAB_PERSONAL_ACCESS_TOKEN`: Your GitLab personal access token. It stays
  inside this sidecar and is not mounted into `hermes` or `executor`.
- `STREAMABLE_HTTP_AUTH_TOKEN`: Optional bearer token to require on incoming
  MCP requests from `hermes` (recommended when other sidecars share
  `sidecar-egress-net`).
- Optional upstream `gitlab-mcp` variables (such as
  `GITLAB_PERMISSION_MODE=readonly` and `GITLAB_TOOLSETS`) can be set directly
  in `sidecars/gitlab/.env` and are passed through to the container. Do not put
  them in root `.env`.

After editing `sidecars/gitlab/.env`, recreate the sidecar (`down` then `up`).

## 3. Start the sidecar

Start manually:

```sh
./scripts/sidecars.py gitlab up
```

Or add `gitlab` to `ENABLED_SIDECARS` in root `.env` so `make up` starts it
automatically.

## 4. Register the MCP endpoint in Hermes

In `hermes-config` or the WebApp MCP settings, add an HTTP MCP server:

- **URL:** `http://10.203.84.3:3002/mcp` (adjusting `10.203` for
  `NETWORK_PREFIX`)
- **Header:** `Authorization: Bearer <STREAMABLE_HTTP_AUTH_TOKEN>` (if set in
  `sidecars/gitlab/.env`)

## Updating and stopping

`compose.yaml` tracks `:latest`. To update:

```sh
docker pull zereight050/gitlab-mcp:latest   # or podman pull
./scripts/sidecars.py gitlab down && ./scripts/sidecars.py gitlab up
```

`make down` stops and removes this container automatically. To stop only
`gitlab`:

```sh
./scripts/sidecars.py gitlab down
```
