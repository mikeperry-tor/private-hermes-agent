# `signal` sidecar

Tor-routed `signal-cli` HTTP JSON-RPC daemon using
`registry.gitlab.com/packaging/signal-cli/signal-cli-native:latest`, listening
on `<prefix>.84.3:8085` for the Hermes Signal connector.

## Security and trust boundaries

Read these caveats before linking an account:

- **No built-in HTTP authentication and bidirectional trust boundary:**
  `signal-cli daemon --http` pins the `Host` header to `<prefix>.84.3` and
  loopback, but it does not enforce token or bearer authentication, and its
  HTTP JSON-RPC API exposes administrative operations (such as device
  unregistration) alongside messaging. Two namespaces can reach port `8085`:
  - Any peer sidecar attached to `sidecar-egress-net` (shared loopback and
    `<prefix>.84.3` port space). While `signal` is stopped, restarting, or
    being updated, a compromised sibling sidecar on `sidecar-egress-net` could
    bind port `8085` and impersonate an authorized Signal sender to Hermes.
    Share `sidecar-egress-net` only with mutually trusted sidecars across the
    connector's lifetime.
  - Any process sharing `agent-net` once port `8085` is listed in
    `config/network/mcp-allowlist.json` (which includes `x402_treazury` when
    enabled, in addition to `hermes`).
- **Dedicated account recommended:** `signal-cli` downloads inbound attachments
  into the `signal-cli-data` volume before Hermes checks
  `SIGNAL_ALLOWED_USERS`. Use a dedicated Signal account rather than a personal
  account if you do not want unrelated private media stored in that volume.

## 1. Allowlist port `8085`

Add an entry to `config/network/mcp-allowlist.json` (adjusting `10.203` if you
changed `NETWORK_PREFIX` in root `.env`):

```json
[
  {"ip": "10.203.84.3", "port": 8085}
]
```

If the stack is already running, recreate it (`make down && make up`) so the
firewall picks up the new allowlist entry.

`sidecars/signal/.env` is optional because `signal-cli` stores linked device
keys in its named volume.

## 2. Link a Signal device

Ensure the main stack is running (for `sidecar-egress-net` Tor egress), and if
the `signal` sidecar is already running (for example, via `ENABLED_SIDECARS`),
stop it first so two `signal-cli` processes do not access `/var/lib/signal-cli`
concurrently:

```sh
./scripts/sidecars.py signal down   # if already running
./scripts/sidecars.py signal link -n HermesAgent
```

Scan the printed QR code with Signal, or encode the printed `sgnl://` URI
locally with a trusted QR tool (never submit the URI to an external QR service;
`signal-cli` 0.14.11 native images can render Unicode QR blocks as `???` until
the next upstream release).

## 3. Start the sidecar

Start manually:

```sh
./scripts/sidecars.py signal up
```

Or add `signal` to `ENABLED_SIDECARS` in root `.env` so `make up` starts it
automatically.

## 4. Configure Hermes and verify delivery

Set the per-profile environment variables in Hermes (adjusting the network
prefix and phone numbers), restrict sender authorization with
`SIGNAL_ALLOWED_USERS`, and restart the Hermes gateway (see
[docs/configuration.md](../../docs/configuration.md#per-profile-hermes-environment-variables)):

```dotenv
SIGNAL_HTTP_URL=http://10.203.84.3:8085
SIGNAL_ACCOUNT=+15551234567
SIGNAL_ALLOWED_USERS=+15559876543
```

After starting both `signal` and Hermes, verify delivery with a test message
(Hermes's startup `/api/v1/check` probe returns `200 OK` even when
`SIGNAL_ACCOUNT` is unlinked or mistyped).

## Operational properties

- **Receive mode and log scrubbing:** [compose.yaml](compose.yaml) starts
  `signal-cli` with `--scrub-log` (masking phone numbers in container logs),
  `--receive-mode on-connection` (preventing premature message consumption
  before Hermes subscribes), `--ignore-stories`, `--ignore-avatars`,
  `--ignore-stickers`, and `--no-receive-stdout`. Brief disconnects can still
  drop messages because Hermes's Signal adapter does not send `Last-Event-ID`
  for SSE replay.
- **Tor egress:** All Signal server connections route through Tor. Day-to-day
  messaging and linking an existing phone generally work over Tor, though
  initial account registration, CAPTCHA challenges, or Signal rate limits can
  occasionally fail on Tor exit nodes.
- **Executable `/tmp` and named volume:** `signal-cli-native` extracts
  `libsignal_jni.so` into `/tmp` at startup, so [compose.yaml](compose.yaml)
  mounts `/tmp` as `tmpfs` with `mode=1777,exec`. Linked device keys, account
  databases, and downloaded inbound attachments live in the `signal-cli-data`
  named volume (`/var/lib/signal-cli`, owned by UID `101`), which is preserved
  across `down` and `up` and included automatically in `make backup` and
  `make restore`.

## Updating and stopping

`compose.yaml` tracks `:latest`. To update:

```sh
docker pull registry.gitlab.com/packaging/signal-cli/signal-cli-native:latest   # or podman pull
./scripts/sidecars.py signal down && ./scripts/sidecars.py signal up
```

`make down` stops and removes this container automatically. To stop only
`signal`:

```sh
./scripts/sidecars.py signal down
```
