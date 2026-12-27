# x402_treazury MCP integration

`x402_treazury` gives Hermes paid research APIs as an alternative to browsing
websites that block or CAPTCHA Tor traffic. It funds rotating Base USDC payment
wallets from a shielded Zcash treasury and binds Tor circuit isolation to each
payer identity, reducing wallet and network linkability across API calls.

- **Catalog and metadata downloads:** By default, each download makes one origin
  attempt and two retries on fresh Tor circuits, then falls back to up to two
  paid relay GET requests. Relay fallback is enabled for source discovery and
  provider metadata, and disabled for API requests themselves.
- **Funding privacy:** Funding swaps run over isolated Tor circuits using Zcash
  with a unique shielded refund address per swap. The main remaining funding
  linkability is correlation by timing and amount against overall Near Intents
  ZEC-to-Base USDC swap volume when volume is low. To reduce linkability within
  a wallet, `x402_treazury` sizes small swaps automatically from each group's
  per-call payment cap (up to $3, adjusted for the current bridge minimum) and
  rotates early at a randomized 25%-50% threshold of initial credit before the
  active wallet runs dry. To reduce timing linkability across swaps, it staggers
  background refill delays across three tiers: 30 seconds to 48 hours while a
  group has a healthy active wallet or funded reserve, 30 seconds to 2 hours
  when an uncredited deferred group needs its first wallet, and 30-120 seconds
  when a group runs low without a funded reserve. Deferred first-use funding
  spreads initial swaps out, though calls made before a group's first funding
  share the `general` payer and later separation cannot undo earlier links.
- **Key isolation:** Wallet keys stay inside the `x402_treazury` container;
  Hermes receives authenticated MCP tool access only.

## Architecture, endpoints, and wallet groups

`compose.yaml` runs one `x402_treazury` container sharing `agent-net`'s network
namespace with Hermes. Its twelve HTTP MCP listeners bind to
`127.0.0.1:3010-3021` with no published host ports, forwarding proxies, or
extra firewall grants. Serving and Hermes MCP registration activate only after
staged wallet preparation; Hermes and its WebApp work normally beforehand.

| Hermes MCP name | Local port | Wallet group (after funding) |
| --- | --- | --- |
| `x402_treazury_toolbox` | 3010 | `general` |
| `x402_treazury_web` | 3011 | `general` |
| `x402_treazury_science` | 3012 | `general` |
| `x402_treazury_shopping` | 3013 | `general` |
| `x402_treazury_world` | 3014 | `personal` |
| `x402_treazury_social` | 3015 | `personal` |
| `x402_treazury_property` | 3016 | `personal` |
| `x402_treazury_travel` | 3017 | `personal` |
| `x402_treazury_health` | 3018 | `health` |
| `x402_treazury_business` | 3019 | `financial` |
| `x402_treazury_finance` | 3020 | `financial` |
| `x402_treazury_security` | 3021 | `financial` |

Wallet groups separate payment linkability across broad topics (`general`,
`personal`, `health`, and `financial`). They are upstream payment policies, not
separate MCP access-control roles.

New Hermes profiles disable Hermes Tool Search while keeping
`discover_on_demand = true` on every `x402_treazury` endpoint except `web`
(which advertises its API tools directly). See
[tool discovery default](configuration.md#tool-discovery-default) for details.

### Upstream pin and deferred funding policy

The image builds unmodified upstream commit
`f11f8d9559ff0c0c873b43a09e1567c73067aa72` (Rust 1.99.1, locked dependencies).
The wrapper overrides only the Tor SOCKS socket path, persistent state path, and
HTTP `Host` allowlists; wallet groups, rotation, funding, payment caps, and tool
lists follow upstream policy
([upstream wallet rotation guide](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/wallet-rotation.md)).

> [!IMPORTANT]
> Upgrading from an earlier pin moves the Zcash SDK to Zingolib v9 (supporting
> Zcash NU8 V7 transactions). Existing Zingolib v8 format-45 snapshots open
> directly in v9, but snapshots saved by v9 cannot be downgraded back to v8. Back
> up `x402_treazury-data` (or run `wallet backup` as shown under
> [wallet creation and backup](#create-the-wallet-and-deposit-when-ready)) before
> upgrading if rollback may be needed, and never roll back to a pre-upgrade
> backup after new financial work has occurred. See
> [upstream database schema and upgrade compatibility](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/wallet-cli.md#database-schema-and-upgrade-compatibility).

The packaged `research_desk.toml` sets `[wallet_bootstrap]` with
`bootstrap_group = "general"` and
`deferred_groups = ["personal", "health", "financial"]`:

- **Initial funding and reserve sizing:** `make x402_treazury-prepare` funds
  only `general`'s initial small reserve (plus Zcash and bridge fees). Each
  group uses automatic small reserve sizing: the target starts at the group's
  per-call payment cap ($0.50 for `general`, $0.25 for `health`, and $1.00 for
  `personal` and `financial`) or the current bridge minimum if higher, and draws
  randomly up to twice that floor, capped at $3.00. Keeping `general` (the
  shared bootstrap group) at $0.50 and `health` at $0.25 gives them smaller
  reserve targets and faster wallet rotation to reduce content linkability
  within a wallet. Allow up to $3 nominal per small wallet, plus Zcash fees,
  bridge costs, relay payments, and later replacements.
- **Deferred group activation and refill delays:** Until a deferred group
  receives its first positive credit, its API calls use `general`'s payer and
  $0.50 cap. The first validated API call in a deferred group (even a free
  response or cache hit) triggers funding on the bootstrap refill tier (an
  independent 30-second to 2-hour wait while `general` serves its calls). Once
  funded, future calls permanently use that group's own payer and cap ($1.00
  for `personal` and `financial`; $0.25 for `health`), even if later depleted.
  During ongoing serving, groups with a healthy active wallet or funded reserve
  schedule replacement swaps on the lazy tier (30 seconds to 48 hours),
  shortening to the urgent tier (30-120 seconds) when a group runs low without
  a funded reserve. Restarting `x402_treazury` re-schedules pending refill
  delays.
- **Metadata relays:** Paid metadata relays for catalogs, pricing, help, and
  discovery always pay from `general` under this policy (overriding
  `relay_fallback.wallet`) and do not trigger deferred group funding.
- **Customizing bootstrap behavior:** By default, `x402_treazury` tracks the
  packaged image default across upgrades. To pin and customize the policy, run
  `make x402_treazury-config` and edit `config/x402_treazury/research_desk.toml`
  (existing saved files are preserved across updates). To fund every group
  separately from the start, remove the `[wallet_bootstrap]` table. Omitted or
  empty small reserve tables use upstream's automatic cap-aware sizing (up to
  $3).

Inspect the packaged default policy offline before funding (no private mounts;
replace `private-hermes` with your `COMPOSE_PROJECT_NAME` if customized):

```sh
# Docker
docker run --rm --network none private-hermes-x402_treazury:local config show

# Rootless Podman
podman --remote=false run --rm --network none private-hermes-x402_treazury:local config show
```

## Start Hermes first

```sh
make init
# Set NEARAI_API_KEY in .env (or configure local inference).
make up
```

Log in at `http://127.0.0.1:9120` (see [webapp setup](webapp.md)). No wallet or
MCP token is needed yet. `make up` runs cached builds (including the treasury
image so default policy is available) and automatically activates
`x402_treazury` on later startups once preparation is complete.

## Edit the research configuration

By default, `x402_treazury` uses the rendered `research_desk.toml` packaged
inside the `x402_treazury` image (`/opt/x402/defaults/deployments/research_desk.toml`).
No file is written to `config/x402_treazury/` unless you opt in, so upgrades
automatically pick up updated providers, discovery keywords, wallet bounds, and
bootstrap defaults from each new image.

To opt in to a local editable copy (without creating a wallet), run:

```sh
make x402_treazury-config
```

This creates `config/x402_treazury/research_desk.toml` together with its base
snapshot `config/x402_treazury/.research_desk.toml.base` (if `research_desk.toml`
already exists, it is preserved untouched). Once a local copy exists,
`x402_treazury` loads it instead of the image default and keeps it pinned across
upgrades.

When a local copy exists, `make up` and `make x402_treazury-prepare` print a
concise notice at the end of startup (after `Research services prepared and
connected to Hermes.`, or after pending-preparation and activation-error
messages) whenever the packaged image default has changed relative to
`.research_desk.toml.base`, or when a pre-existing copy without a base file
differs from the packaged image default. When the packaged image default has not
changed since your local copy was created or last merged, startup stays quiet.

Use these offline commands to manage a local copy (run `make build` first if
comparing, merging, or seeding against a new source pin before `make up`):

```sh
# Compare local research_desk.toml against the packaged image default.
make x402_treazury-config-diff

# 3-way merge packaged image updates into your local copy and validate offline.
make x402_treazury-config-merge

# Return to tracking packaged image defaults (saves an edited copy to .bak).
make x402_treazury-config-reset
```

- `make x402_treazury-config-diff` prints a unified diff containing saved
  configuration values, so inspect it before sharing logs. In default mode (no
  local copy), it reports that packaged image defaults are active.
- `make x402_treazury-config-merge` runs a 3-way merge (`git merge-file`) using
  `.research_desk.toml.base` and validates a clean merge offline in a
  networkless, read-only container with no wallet mount before updating
  `research_desk.toml` and `.research_desk.toml.base`. If merge conflicts or
  validation errors occur, the live `research_desk.toml` and base file remain
  untouched and the candidate is written to
  `config/x402_treazury/research_desk.toml.merge`. If you resolve conflicts
  manually by copying `.merge` over `research_desk.toml`, `make up` continues
  showing the advisory notice until you reset to image defaults. Pre-existing
  copies created before `.research_desk.toml.base` existed cannot 3-way merge;
  review them with `config-diff` or reset with `config-reset`.
- `make x402_treazury-config-reset` removes `research_desk.toml` and
  `.research_desk.toml.base` so `x402_treazury` returns to tracking the packaged
  image default automatically. If the local file differs from the packaged
  default (or the local image is unavailable), it writes a backup to
  `config/x402_treazury/research_desk.toml.bak` first. Restart with `make down
  && make up` to apply the reset.

### Tool names on upgrade

The `x402_treazury_toolbox` server drops the `_remote` suffix from two tools.
Update callers to use `x402_treazury_providers_search` and
`x402_treazury_provider_details`. The server rejects the old names.
The tool arguments and the `providers_search_remote_tool_instructions_text`
setting stay the same.

The catalog collapses repeated adjacent path segments in tool names. For
example, `lonestar_rates_rates` becomes `lonestar_rates`. Before restarting,
update custom `include_tools`, `recommended_tools`, tool overrides, and
callers to use the published names. Check Hermes MCP filters too. An old
name in `tools.exclude` no longer blocks a renamed tool.

In `x402_treazury`, routing rules (`send_tools`) and `exclude_tools`
recognize both forms. Check the order of custom `send_tools` rules.
An earlier rule that matches the shorter name can route the tool to a
different listener and wallet group. Only the published name is callable.
See the [upstream tool filter rules](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/configuration.md#source-selection-and-tool-filters).

### Applying edits

There is no hot reload. Stop the stack, edit
`config/x402_treazury/research_desk.toml`, validate it offline, and restart:

```sh
make down
# Edit config/x402_treazury/research_desk.toml.
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-admin config show
make up
```

- Relative `../../providers/` paths resolve against the image's bundled provider
  definitions. You can also place custom provider files in
  `config/x402_treazury/` and reference them relative to the TOML. Keep the
  directory and files readable by container UID 10003 (`0755`/`0644`), and
  include `config/x402_treazury/` in backups. Custom provider files and
  `[sources.NAME]` overrides that still use the retired standalone `pricing_key`
  field fail validation; migrate them per the
  [upstream pricing migration guide](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/configuration.md#pre-release-pricing-migration).
- Keep the fixed deployment fields intact: Tor mode, private SOCKS socket with
  extended auth, treasury state and key paths, and the twelve loopback listeners
  with their `Host` checks and token variable. Wallet pools, payment caps,
  sources, tools, and instructions are editable.
- Invalid configuration blocks networked init, preparation, and serving without
  falling back to defaults, while offline wallet inspection stays available.
- Editing policy does not invalidate prior preparation. On restart, `serve`
  applies the new policy and may fund newly added groups or download new
  catalogs if ZEC and automatic funding are available.

### Rename a wallet group without replacing it

Back up the treasury first, stop the stack, rename the group offline **before**
starting with the new name, and update every reference in `research_desk.toml`:

```sh
make down
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-admin wallet rename general research
# Update [wallets.general] -> [wallets.research], source/listener references,
# and wallet_bootstrap entries in config/x402_treazury/research_desk.toml.
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-admin wallet preview --json
make up
```

Renaming preserves the group's UUID, payer keys, funds, history, and pending
work (as well as its historical payer correlation). The destination name must be
unused. Changing the name only in TOML creates a brand-new empty group on
startup and leaves the old group's funds unused. See the
[upstream wallet rename guide](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/wallet-cli.md#rename-a-managed-wallet-group).

## Create the wallet and deposit when ready

```sh
make x402_treazury-init
```

On first run, this connects through Tor for wallet birthday discovery, prints
the shielded ZEC receive address, and exits without funding, serving, or
registering MCP endpoints. It starts `tor` and `agent-net` if needed (reusing
running containers). On subsequent runs, it inspects saved state offline and
prints the existing status and address without starting services or touching
unrelated host config. Unreadable or corrupted wallet state always raises an
error and never triggers replacement wallet creation.

Back up the wallet before depositing ZEC:

```sh
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-inspect wallet backup --help
```

Stop the stack first (`make down`) if `x402_treazury` is running, because
`wallet backup` requires exclusive wallet ownership. Mount a private host
destination for the backup (the container root filesystem is read-only), and
never write recovery material into the Hermes or executor workspace.

Check the receive address, saved balances, and preparation and activation state
at any time, even while serving or while WebApp or serving config is invalid:

```sh
make x402_treazury-status
```

Status runs offline without exclusive wallet ownership, reading saved
observations (not live spendability) via temporary snapshot files in the
`x402_treazury-inspect` container's `/tmp`. The human-readable output prints a
compact summary by default, collapsing completed swaps, settled ZEC
transactions, and empty disabled pools into a `History:` count line. To expand
full history offline:

```sh
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-inspect wallet status --all --state-dir /var/lib/x402/state --key-file /var/lib/x402/state/wallet.key
```

To compare saved wallet groups against your policy offline:

```sh
python3 scripts/stack.py compose run --rm --no-deps --entrypoint /usr/local/bin/x402_treazury x402_treazury-admin wallet preview --json
```

See the
[upstream wallet CLI guide](https://github.com/mikeperry-tor/x402_treazury/blob/f11f8d9559ff0c0c873b43a09e1567c73067aa72/docs/wallet-cli.md)
for `wallet preview` and `wallet rename` constraints.

## Prepare and connect research tools

After depositing ZEC and ensuring Hermes is up, run:

```sh
make x402_treazury-prepare
```

`x402_treazury` uses its built-in Base RPC endpoints over Tor (no RPC URL
setting is needed). The command first runs a cached build of the treasury image
without restarting Hermes; a build failure stops before changing any running
services.

If matching preparation already succeeded, the command skips straight to step 4
(serving and Hermes activation). Otherwise, it runs five steps in order:

1. Disconnect managed Hermes research MCP clients and stop any running
   `x402_treazury` serving container gracefully.
2. Run `wallet bootstrap --json`, waiting for ZEC confirmation and funding
   `bootstrap_group` (or every group if `[wallet_bootstrap]` is absent). This
   spends ZEC according to your policy.
3. Run `catalog warm` over Tor (never `--direct`; paid relay fallback can spend
   USDC). Cached entries are saved under `http-cache/` in `x402_treazury-data`
   (subject to upstream cache lifetime and revalidation rules; warming does not
   guarantee later discovery or API calls stay offline). A zero exit completes
   this step even if some remote sources are degraded or unavailable, so partial
   degradation never replays bootstrap or repeats paid swaps.
4. Start `serve` and run authenticated MCP `initialize` and `tools/list` checks
   on all twelve endpoints (without making paid research calls).
5. Install the bearer token and twelve MCP entries into Hermes and invoke
   Hermes's `reload.mcp` RPC so tools appear without restarting Hermes or its
   network namespace. Unrelated MCP entries are preserved.

### Readiness diagnostics, cancellation, and retries

All twelve endpoints must become ready before Hermes registration occurs. While
waiting, the command streams `x402_treazury` startup logs and prints a status
line every 30 seconds with no artificial startup deadline:

- **Terminal vs. retryable errors:** Native terminal catalog-startup or
  endpoint-tool-selection errors fail activation visibly even if other endpoints
  stay up. Retryable errors (such as temporary SOCKS checks with retries
  remaining) do not fail activation. Missing selections, unsupported operations,
  and empty inventories report reduced coverage without failing activation when
  `initialize` and `tools/list` succeed. Packaged remote sources set
  `allow_catalog_failure = true` so unavailable sources degrade gracefully;
  required sources keep strict startup failure. Keep `wait_for_catalogs = true`
  for endpoints that should publish settled inventories.
- **Process loss and cancellation:** Container exit, restart, or loss of the log
  observer fails activation while keeping Hermes running and preserving
  preparation history. Inspect logs
  (`python3 scripts/stack.py compose logs -f x402_treazury`), fix the cause, and
  rerun `make x402_treazury-prepare`. Pressing Ctrl-C during activation cancels
  only the readiness probe and log observer without stopping the serving
  treasury or replaying financial work.
- **Financial safety on failure or Ctrl-C:** Cancellation, disconnect, or a
  missing status message never proves a financial action did nothing. Signed
  transactions and pending swaps stay owned by `x402_treazury`'s native
  journals. Inspect `make x402_treazury-status` before retrying, and never
  delete `x402_treazury-data` or manually repeat deposits to force recovery.
- **Graceful stop and orphaned one-shot containers:** Ctrl-C waits for graceful
  cleanup with no force-kill timeout. One-shot jobs have no auto-restart policy.
  If a host crash leaves a `*-x402-onboarding` container running, stop it
  gracefully before retrying:

  ```sh
  # Docker
  docker stop --timeout -1 CONTAINER

  # Rootless Podman
  podman --remote=false stop --timeout -1 CONTAINER
  ```

### Completion record and offline jobs

Preparation completion is saved atomically under `/var/lib/x402/onboarding/` in
`x402_treazury-data`, tied to the wallet identity and successful bootstrap and
catalog warming. Code rebuilds and routine policy edits do not invalidate it.
On subsequent `make up` runs, a prepared stack automatically starts
`x402_treazury` and connects Hermes; invalid runtime policy blocks activation
with an explanation without erasing preparation history.

Helper containers keep minimal privileges and mounts:

- `x402_treazury-inspect`: mounts only `x402_treazury-data` for offline status
  and activation bookkeeping.
- `x402_treazury-admin`: adds read-only `config/x402_treazury/` for offline
  config and wallet administration.
- `x402_treazury-setup`: one-shot container in `agent-net` (no restart policy)
  for Tor-routed wallet init and preparation.
- `mcp-config`: networkless job mounting `hermes-data` and
  `x402_treazury-auth` (never the wallet, WebApp credentials, or host `data/`)
  to install the bearer token and twelve MCP registrations. Disconnection runs
  as UID 10000 with only `hermes-data`, so missing auth files cannot block
  removal.

## Secrets and execution boundary

- **Process and filesystem isolation:** `x402_treazury` runs as UID 10003 with
  its own PID and mount namespaces, empty capability sets, read-only root
  filesystem, and private `x402_treazury-data` volume. Hermes mounts neither the
  wallet volume nor `x402_treazury-auth`.
- **Tor SOCKS isolation:** Tor exposes a group-restricted Unix SOCKS socket only
  to `x402_treazury` (keeping Tor's control socket and cookie private to Tor).
  `x402_treazury`'s Tor policy and SOCKS auth stay enabled, and the shared
  `agent-net` namespace retains transparent Tor routing and private-network
  denials.
- **Executor boundary:** The SSH executor runs in a separate network namespace
  with no access to `127.0.0.1:3010-3021`, no wallet or agent mounts, no MCP
  bearer token, and SSH forwarding disabled. Hermes's `execute_code` RPC
  allowlist excludes dynamic MCP tools; widening that allowlist or copying
  secrets into the executor changes this boundary.
- **Shared namespace and token scope:** All twelve MCP endpoints share one
  bearer token, so Hermes (and its subagents) hold authority over all twelve;
  client-side tool filters do not create separate server credentials. Sharing
  `agent-net` lets Hermes and `x402_treazury` reach each other's loopback
  listeners. Container isolation protects wallet files from normal agent code,
  not from kernel or container-engine compromise or vulnerabilities in the MCP
  API itself.

## Shutdown and testing

Run `make down` to stop the stack gracefully while preserving
`x402_treazury-data` and `x402_treazury-auth` (never use `down -v` on a
deployment whose wallet you need). Because `wallet.key` sits alongside the
encrypted wallet in `x402_treazury-data` (and is included in `wallet backup`),
treat both full volume backups and native wallet backups as secrets. A missing
onboarding record requires rerunning `make x402_treazury-prepare` and never
triggers wallet replacement.

With normal deployments stopped, run the test suites:

```sh
make check
python3 tests/endpoint_readiness_smoke.py
make x402_treazury-test
python3 tests/research_config_smoke.py
make test
```

- **`tests/endpoint_readiness_smoke.py`:** Networkless fixture with ephemeral
  unfunded keys covering delayed readiness, terminal endpoint errors alongside
  healthy siblings, restart without stale-error replay, empty-inventory
  activation, and probe cleanup.
- **`tests/research_config_smoke.py`:** Offline policy tests using the built
  image and a temporary unfunded wallet covering default-mode fallback, opt-in
  seeding, atomic edits, invalid TOML and dangling-symlink refusal, 3-way merge
  validation, reset backup and recovery, offline status availability under
  broken policy or ingress config, `wallet preview`, and `wallet rename` error
  paths.
- **`make x402_treazury-test`:** Builds the treasury image and tests bearer-token
  auth, MCP `initialize` and `tools/list` on all twelve endpoints, HTTPS through
  Tor's Unix SOCKS socket against a free Tor-check API, executor isolation, RPC
  denial, disabled SSH forwarding, and Tor failure without direct fallback. No
  paid calls or wallet funding occur.

### Current qualification

The [packaged Hermes checks](development.md#packaged-hermes-qualification)
include the unfunded `make x402_treazury-test` on Docker Desktop, native
Docker, and rootless Podman. On Debian 13 ARM64, both engines pass with
upstream `b16d5df2`. These checks do not cover live wallet sync, funded
bootstrap, paid relay downloads, or settlement.

The documented live financial tests cover upstream
`7456c610cd5fba87378660a0998bb7c4ef0665f0` with Private Hermes `08d5b729`
on Linux ARM64 under Docker Desktop 29.9.3 with Compose 5.7.1.
Live testing exercises wallet birthday discovery, ZEC deposit receipt, managed
Base USDC swaps, funded catalog warming, authenticated readiness on all twelve
MCP endpoints, live Hermes registration without restarting the gateway,
`make x402_treazury-status`, automatic reconnection across `make down` and
`make up`, and paid research calls.

## Live financial qualification

When re-running live financial qualification on a new release or pin:

1. Confirm Hermes works normally before initializing or funding a treasury.
2. Run `make x402_treazury-init`, record the shielded ZEC address, back up the
   wallet before depositing, and verify that rerunning `make x402_treazury-init`
   preserves the wallet identity.
3. Deposit ZEC, run `make x402_treazury-prepare`, and confirm bootstrap, catalog
   warming, authenticated readiness on all twelve MCP endpoints, and live Hermes
   registration without restarting the gateway.
4. Verify `make x402_treazury-status` and automatic reconnection after
   `make down` and `make up`. If a step fails, diagnose and retry against the
   same wallet without discarding state or repeating payments manually.
5. Record the tested revision and results privately without committing seeds,
   keys, bearer tokens, or financial identifiers. Test paid research calls
   separately from MCP listing.

Upstream: [x402_treazury](https://github.com/mikeperry-tor/x402_treazury).
