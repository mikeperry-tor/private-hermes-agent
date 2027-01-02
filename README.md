# Private Hermes

<p align="center">
  <img src="docs/images/PrivateHermes.jpg" alt="Private Hermes" width="50%">
</p>

Private Hermes is a Docker and Podman Compose stack for running
[Hermes Agent](https://github.com/NousResearch/hermes-agent)
with private research tools, code execution in a separate container, and an
authenticated web interface. It brings together Tor-routed Internet access,
confidential-computing inference through either
[Teep](https://github.com/13rac1/teep) or local inference, and paid research
APIs through [x402_treazury](https://github.com/mikeperry-tor/x402_treazury).

The goal is to let an agent research and write code while keeping your network
address, inference requests, and agent payment history private, and
[sandboxing the agent](#service-hardening) from accessing your local machine.
You can use Hermes through your browser or terminal, and optionally enable
public HTTPS access through Tailscale Funnel or access through a Tor onion
service.

By default, the webapp also prevents
[displayed content](docs/configuration.md#web-page-previews)
from bypassing Tor through your browser: supported external images load through
the stack's Tor gateway, and active external content is blocked. You can use a
normal browser with these protections; external links you click still use your
browser's connection.

## Components and the problems they solve

- **[Hermes Agent v1.1.1](https://github.com/NousResearch/hermes-agent)**
  provides chat, tool use, skills, and subagent orchestration. Its webapp and
  terminal client let you work with the same persistent agent. This stack
  supports both Docker and rootless Podman with
  [hardened services](#service-hardening): strong network isolation between
  containers, no host access by default, an SSH executor, and least-privilege
  operation.
- **[Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel)**
  provides access to the Hermes Admin WebApp over public HTTPS, including on the
  free plan. The deploying node joins a tailnet, while visitors connect from a
  regular browser without joining the tailnet or installing Tailscale. The
  stack's Tailscale node terminates TLS with a local private key and a Let's
  Encrypt certificate, so Tailscale cannot decrypt your traffic. Funnel relays
  forward encrypted traffic, and Tailscale controls the public `ts.net` domain.
  See the
  [Tailscale launch blogpost](https://tailscale.com/blog/introducing-tailscale-funnel)
  for more detail.
- **[Tor](https://hub.docker.com/r/dockurr/tor)** routes TCP traffic and DNS
  from Hermes and its executor through Tor, hiding their source network address
  from Internet destinations. Network rules block direct Internet fallback, and
  local network destinations require a
  [host or LAN grant](#local-inference-and-http-mcp). Optional
  [Tor onion service ingress](#tor-onion-service) lets you reach the Hermes
  Admin WebApp via an onion URL using
  [Tor Browser](https://www.torproject.org/download/) or
  [Brave's Tor Window](https://support.brave.app/hc/en-us/articles/360018121491-What-is-a-Private-Window-with-Tor-Connectivity).
- **[x402_treazury](https://github.com/mikeperry-tor/x402_treazury)** gives
  Hermes research tools backed by paid information APIs. These provide an
  alternative to browsing websites directly, where Tor users face extra
  CAPTCHAs, rate limits, or bans. It pays for x402 APIs using **Zcash-funded
  rotating Base USDC wallets**, with **Tor circuit isolation tied to each
  payment identity**. Rotating wallets and changing the Tor isolation identity
  reduce the linkability of API usage across payments. Hermes receives
  authenticated tool access while wallet files and spending keys stay in a
  separate container. You can start using Hermes before creating or funding the
  research treasury.
- **[Teep](https://github.com/13rac1/teep)** connects Hermes to
  confidential-computing inference providers through an OpenAI-compatible API.
  It handles provider credentials and upstream attestation checks in a separate
  service with its own direct Internet connection. The stack preserves Teep's
  upstream verification policy, including its allowed failures. Teep is not
  required; [local inference](#local-inference-and-http-mcp) is also supported.

## Prerequisites

You need a container engine, Compose 2.36+, `make`, and Python 3. Use either:

- **Docker Engine 28+** with Linux containers, or
- **rootless Podman 5.4+** on Linux, with the user API socket enabled:
  `systemctl --user enable --now podman.socket`.
  Rootless Podman runs no root daemon, and container root maps to
  your unprivileged user.

### Using Rootless Podman

On rootless Podman, Compose 2.36+ must be the provider of `podman compose`;
Debian 13's `docker-compose` package is older. Install the Compose release binary
for your user and set `PODMAN_COMPOSE_PROVIDER` to its path, or name it in
`compose_providers` in `~/.config/containers/containers.conf`.

Containers stop when you log out unless lingering is enabled for your user
(`loginctl enable-linger`, which may need an administrator). After a reboot, run
`make up` to start the stack again.

## Getting Started

If you use Docker, `.env` is copied into place for you during initialization:

```sh
make init
```

For Podman, run `CONTAINER_ENGINE=podman make init` instead, then set
`CONTAINER_ENGINE=podman` in the generated `.env` for subsequent commands.
Initialization uses your engine's Compose command to render configuration, so
that command must already be installed. Rerunning initialization preserves your
settings.

Set a provider API key in the generated root `.env` to use Teep. The example
selects `neardirect:z-ai/glm-5.3-flash` for NearAI with `NEARAI_API_KEY`. Set
`TEEP_INSTALL_MODEL` to a model your provider serves, or leave it blank to choose
in Hermes after startup. See
[inference configuration](docs/configuration.md#host-inference-access) for Teep
settings, or configure [local inference](#local-inference-and-http-mcp).

To build and start the stack:

```sh
make up
```

> **NOTE**: Use the documented `make` commands to operate the stack (run
> `make` or `make help` for a summary). `make up` prepares local state,
> validates the engine setup, and starts the enabled services. `make down`
> shuts the stack down.

Builds need Internet access and use your host's default networking, not Tor.

Once the stack is up, open **[http://localhost:9120](http://localhost:9120)**
and log in as `admin` (or your configured `WEBAPP_USERNAME`) with the generated
password in `config/webapp/password`. To generate a new random password and
revoke all active browser sessions, run `make webapp-rotate` and `make up`. To
set your own password instead, write a single-line password to
`config/webapp/password` (choose a unique password and keep mode `0600`,
because the file stays in plaintext on disk) and run `make up`; changing the
password already ends all active sessions (run `make webapp-rotate` before
editing `config/webapp/password` if you also want to replace the base signing
secret in `config/webapp/auth.json`). See
[WebApp authentication](docs/webapp.md#authentication-origins-and-authority)
for details.

With Teep enabled and `TEEP_INSTALL_MODEL` blank, choose **I'll choose a
provider later** if prompted in the WebApp. Open **Settings -> Model**, select
**Teep**, choose a model, and apply the selection.

When Teep is enabled, host OpenAI-compatible clients can also reach Teep at
`http://127.0.0.1:8337/v1` (or the configured `TEEP_HOST_PORT`) using the
generated Bearer API key in `config/teep/api_key` (`0600`). See
[host loopback port publication](docs/configuration.md#host-loopback-port-publication)
for details.

If you prefer terminal use, open the terminal client with:

```sh
make chat
```

The browser's Code terminal and `!command` in `make chat` run in the same SSH
executor as the agent. For an administration shell, set
`WEBAPP_TERMINAL_ENVIRONMENT=agent`, run `make up`, then reload the browser and
reopen `make chat`. See
[terminal operation](docs/webapp.md#terminal-environment).

## Sharing directories with Private Hermes agents

Without any extra configuration, you can copy files or projects into
`data/executor/workspace/` on the host and work on them with the agent at
`/workspace` inside the code executor sandbox.

Any directory shared with the code executor (including the built-in
`data/executor/workspace/` and `data/executor/home/` directories) can be read,
changed, or deleted by the agent and any software it runs. Keep credentials
outside shared folders, and review changes in the WebApp's **Code** terminal (or
with the agent's terminal tool) before using host tools that can run
build scripts, Git hooks, or editor tasks. See
[security considerations for shared projects](docs/configuration.md#security-considerations-for-shared-projects)
for details and safe Git review commands.

To let the agent work on existing host directories in place without copying
them, add a comma-separated list of `host:executor` pairs to `.env`. Each pair
starts with the absolute path on your computer followed by the path inside the
executor, which must sit under `/mnt/projects/` so bind mounts cannot shadow
system files in the executor container:

```dotenv
CODE_EXECUTOR_BIND_MOUNTS="/home/me/my-app:/mnt/projects/my-app,/home/me/notes:/mnt/projects/notes"
```

Replace the example paths with your own, then run `make down && make up`. Ask
the agent to work in `/mnt/projects/my-app` or `/mnt/projects/notes`, or select
the project in the WebApp. Include mounted host folders in your
[backups](docs/configuration.md#backup-scope).

See [shared project setup](docs/configuration.md#shared-project-setup) for
applying or removing shares, Linux permission grants and troubleshooting, and
filesystem requirements.

## Paid Research APIs and Cryptocurrency Wallet

Private Hermes works without enabling any paid APIs, but setting up
[x402_treazury](https://github.com/mikeperry-tor/x402_treazury/) is recommended
for reliable web research. It gives your agent paid APIs for web search, page
access, and data services using privacy-enhanced
[x402 micropayments](https://x402.org/), avoiding the HTTP 403s, 429s,
CAPTCHAs, and bot challenges that routinely block Tor traffic and automated
agents in general.

To create a treasury and back it up before depositing ZEC:

```sh
make x402_treazury-init
```

The packaged `research_desk.toml` configuration inside the `x402_treazury` image
defines 12 MCP endpoints covering web, science, shopping, world, social,
property, travel, health, business, finance, security, and general API
discovery, automatically connected to your Hermes Agent. Starting with $5 worth
of ZEC covers the initial bootstrap wallet and fees, enabling all 12 endpoints
right away on the shared `general` wallet; adding around $20 worth of ZEC
supports sustained use and funds four independent topic-based wallet groups as
your agent uses them, avoiding linking research across broad topic areas.

USDC wallets are automatically sized from each group's per-call payment cap (up
to $3) and rotate early with staggered background refill delays to reduce
linkability over time. Keeping the stack running between sessions lets those
background refill delays finish. See the
[x402_treazury README](https://github.com/mikeperry-tor/x402_treazury/#how-it-works)
for details on this process and its privacy properties.

After funding the displayed shielded receive address with sufficient ZEC, ensure
the stack is up (`make up`), then run:

```sh
make x402_treazury-prepare
```

Preparation funds a single initial shared bootstrap wallet, warms provider
catalogs, and connects research tools without restarting Hermes. The 12 MCP
endpoints are added to Hermes Agent automatically, and become ready once
funding and catalog warming complete.

Use `make x402_treazury-status` to inspect wallet funding status and the
shielded ZEC funding address (this also works while the stack is down).

See the
[x402_treazury README](https://github.com/mikeperry-tor/x402_treazury/blob/main/README.md),
[README_ADVANCED.md](https://github.com/mikeperry-tor/x402_treazury/blob/main/README_ADVANCED.md),
and this repository's
[x402_treazury onboarding guide](docs/x402_treazury.md) for more information.

For config changes after the stack is running, create an editable local copy
with `make x402_treazury-config` if you have not already, stop with `make down`,
edit `config/x402_treazury/research_desk.toml`, and restart with `make up`;
there is no hot reload.

### Living Dangerously: Full wallet access

You can give the agent a general-purpose cryptocurrency wallet by running
`make x402_treazury-config` to create an editable local copy and uncommenting
the `[servers.toolbox.swap_control]` stanza at the bottom of
`config/x402_treazury/research_desk.toml`.

This gives your agent **full control over its ZEC wallet**: it can send and
receive shielded ZEC using single-use shielded addresses, create
exact-input-amount cryptocurrency addresses on Near Intents for any supported
cryptocurrency, and execute Near Intents swaps of any amount to any
cryptocurrency destination address supported by Near Intents.

**This allows your Hermes agent to conduct arbitrary cryptocurrency activity**.
The default outgoing limit is 0.5 ZEC, and if you leave that commented, there is
no outgoing limit other than whatever ZEC you send to your agent's wallet. Send
and receive swap tools can be enabled independently.

These tools live on the `x402_treazury_toolbox` MCP endpoint, which also
provides tools for arbitrary x402 raw calls by default, even without this swap
option enabled. You can assign this toolbox endpoint to individual agent
profiles in the Hermes agent profile configuration tools panel.

As with everything else in this stack, all swaps run over Tor using
independently isolated Tor circuits.

> *NOTE*: There is no built-in command to transfer ZEC out of `x402_treazury`
> other than enabling this feature and politely asking your agent to send you
> its remaining ZEC. **Be kind to your agents!**

## Additional features

### Local inference and HTTP MCP

To use local inference or local MCP servers, allow their ports in `.env`:

```dotenv
# Set false if you only need local inference. Keep true to switch at runtime.
TEEP_ENABLED=false

# Allow port 11434 and 8080 to be accessed on the host by the hermes framework:
HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS=11434,8080

# Allow these three LAN endpoints to be accessed by the hermes framework:
HERMES_INTEGRATIONS_LAN_ENDPOINTS=192.168.1.50:8765,192.168.1.50:8766,192.168.1.51:9000
```

> **NOTE**: Docker's default AppArmor profile can keep host port grants closed
> on Linux hosts (including Debian). Rootless Podman supports host and LAN
> grants on Linux. If you need to keep Docker, see the
> [gateway-only AppArmor workaround](docs/configuration.md#native-linux-docker-with-apparmor)
> for host port grants.

Run `make down` followed by `make up` after changing either allow list or Teep
mode.

To configure local inference, use Hermes
[provider setup](http://localhost:9120/#/settings?tab=providers&pview=custom-endpoints)
to add an OpenAI-compatible provider for the local endpoint. You can configure
HTTP MCP services and credentials in Hermes as well. **Use
`host.docker.internal` for host endpoints rather than `localhost`**, and
configure your host inference or MCP server to accept
`Host: host.docker.internal` (with its port) if it validates the `Host` header.
See the
[configuration guide](docs/configuration.md#local-inference-and-http-mcp) for
provider and MCP setup.

> **NOTE**: Agent-created code can still invoke allowlisted Hermes tools by RPC
> from the code sandbox container, including tools that access a local backend.
> By default, none of these tools can access host or LAN addresses, but plugin
> tools you add may not block access to your allowed host or LAN endpoints.

### Optional Tor-routed sidecars

Private Hermes includes opt-in sidecars that attach to the Tor-routed
`sidecar-egress-net` namespace, keeping third-party MCP servers and messaging
daemons separated from the `hermes` container, its credentials, and the code
executor:

- **[`bibliotheque`](sidecars/bibliotheque/README.md):** Hybrid semantic and
  BM25 document search and directory browsing over SQLite (`<prefix>.84.3:8601`),
  using either an OpenAI-compatible remote embedding server or built-in local
  multimodal EmbeddingGemma-2, plus optional CPU Tesseract OCR for scanned PDFs.
- **[`anymd`](sidecars/anymd/README.md):** Multi-format document reader and
  Tor-routed remote URL reader (`<prefix>.84.3:8080`). Register the MCP server
  under the name `anymd` so Hermes enables the bundled `anymd-sidecar` skill
  covering its `/data/library`-only scope and 30-second Tor URL timeout; see
  [anymd limitations](sidecars/anymd/README.md#limitations-and-bundled-agent-skill).
- **[`library-curator`](sidecars/library-curator/README.md):** Opt-in document
  curation MCP (`<prefix>.84.3:8602`) for Tor-routed downloads, Markdown notes,
  promoting files staged by the executor, and reorganizing a configured host
  directory (`CURATOR_DOCS_DIR`, either a dedicated subdirectory or the full
  library) while keeping `anymd` and `bibliotheque` read-only. Register the MCP
  server under the name `library-curator` so Hermes enables the bundled
  `library-curator` skill.
- **[`gitlab`](sidecars/gitlab/README.md):** GitLab Streamable HTTP MCP server
  over Tor (`<prefix>.84.3:3002`).
- **[`signal`](sidecars/signal/README.md):** `signal-cli` HTTP JSON-RPC daemon
  over Tor (`<prefix>.84.3:8085`) for the Hermes Signal connector.

Together, **`bibliotheque` and `anymd`** give the agent RAG (hybrid search,
browsing, and full-document reading) over most document formats, including PDFs
(with optional OCR), Office documents, EPUB, Markdown, text, HTML, email, and
(when using built-in local EmbeddingGemma-2) images, audio, and video. Running
them as sidecars provides stronger isolation than the in-gateway `bibliotheque`
Hermes plugin: they run in separate containers with read-only document mounts,
dedicated UIDs and volumes, and no access to Hermes secrets or wallet state.
Adding **`library-curator`** lets the agent curate a dedicated subdirectory or
the whole document library while keeping `anymd` and `bibliotheque` read-only.

Set `ENABLED_SIDECARS` in root `.env` (for example,
`ENABLED_SIDECARS=anymd,bibliotheque`) to build and start selected sidecars
automatically on `make up`, and `make down` stops and removes all managed
sidecar containers automatically while preserving their volumes. You can also
manage individual sidecars manually with `./scripts/sidecars.py`, and add your
own sidecars under `sidecars/custom/<name>/`; see
[sidecars/README.md](sidecars/README.md),
[creating a custom sidecar](sidecars/README.md#custom-user-sidecars), and
[Tor-routed sidecars](docs/configuration.md#tor-routed-sidecars).

`make backup` and `make restore` include sidecar `.env` files, custom sidecar
overlays, and supported persistent sidecar named volumes automatically; see
[Updates and Backups](#updates-and-backups).

### Browser and Computer Use

To give Hermes Agent a full Linux graphical desktop environment inside an
isolated container service, set `COMPUTER_USE_ENABLED=true` in `.env`, then run
`make down` and `make up`.

This selects a substantially larger image and enables computer-use and browser
automation tools for the agent.

### Remote WebApp Ingress

Local access at **[http://localhost:9120](http://localhost:9120)** is always
enabled. Remote ingress is optional: you can enable a Tor onion service,
Tailscale Funnel, or both. Each hostname requires its own login as `admin` with
the password in `config/webapp/password`.

#### Tor onion service

Create or display your onion address offline (after `make build`, with the stack
stopped for first creation):

```sh
make onion-address
```

Set `TOR_ONION_ENABLED=true` in `.env`, run `make down && make up`, and open
the printed `http://...onion` URL in Tor Browser. If `TOR_ONION_ENABLED=true`
is already set when you run `make init`, it builds the local `tor` image if
absent and creates or prints the onion address automatically. Back up the
`tor-data` volume (`onion-service/`) with its ownership and permissions intact.
See [optional onion ingress](docs/webapp.md#optional-onion-ingress) for identity
repair, disabling ingress, and security details.

#### Public HTTPS with Tailscale Funnel

Tailscale Funnel provides a **public HTTPS** URL accessible from any browser
without a Tailscale account (including on Tailscale's free plan). To enable it,
permit Funnel for `tag:private-hermes` in your tailnet policy, generate a tagged
auth key, add the `TAILSCALE_*` settings and `TS_AUTHKEY` to `.env`, and run
`make down && make up`.

See [optional public Funnel](docs/webapp.md#optional-public-funnel) for the
required tailnet policy JSON, `.env` variables, key expiry notes, and DNS
troubleshooting.

### Running multiple instances

You can run multiple Private Hermes instances on the same host using separate
repository checkouts with distinct `.env` project, subnet, and port settings;
see [running multiple instances](docs/configuration.md#running-multiple-instances).
For lighter-weight separation among trusted contacts within a single instance,
see
[messaging connectors and named profiles](docs/configuration.md#messaging-connectors-and-named-profiles).

## Updates and Backups

Keep the same checkout, container engine, Compose project, and `data/` tree.
Before you start, review the [Bot Desktop and scheduled script instructions](docs/updates-and-plugins.md#apply-stack-updates).
If you use LAN grants or internal MCP servers, check the
[reserved network addresses](docs/configuration.md#reserved-network-addresses).
If you are upgrading from a version without a local Teep key, review
[Teep key changes](docs/configuration.md#changing-the-local-teep-key)
before starting. Host clients and named profiles may need the new key, and
some Teep chats may require a new session.

1. Stop the stack with `make down`.
2. Run `make backup`. Skip this step only if your checkout lacks the command.
3. Run `git pull`.
4. Copy any scheduled scripts that still run inside Hermes to the executor.
5. Run `make up`. It migrates service files into named volumes as needed.

If you skipped the backup, run `make down`, `make backup`, and `make up`
after the upgrade succeeds. This first archive restores the upgraded state.
Rolling back to the old storage layout requires a copy from before migration.

`make backup` saves a timestamped `0600` archive under `backups/`. It includes
`.env`, `config/`, sidecar `.env` files, custom overlays under
`sidecars/custom/`, the executor home and workspace, persistent named volumes
(including supported sidecar volumes), and the Git commit hash. Use
`make backup BACKUP_FILE=/path/to/archive.tar.gz` to save it elsewhere.

With the stack stopped, run `make restore` to restore the newest archive in
`backups/` or `make restore BACKUP_FILE=/path/to/archive.tar.gz` to choose one.
Run `make up` after the restore succeeds.

By default, `x402_treazury` tracks the `research_desk.toml` packaged inside each
new image so upgrades pick up updated defaults automatically. If you opted in to
a local copy with `make x402_treazury-config`, `make up` notifies you when image
defaults change; see
[editing research configuration](docs/x402_treazury.md#edit-the-research-configuration)
for diff, merge, and reset commands.

Use `make check-updates` to check installed plugins and hub skills for updates,
`make plugins` to manage persistent Hermes plugins, `make skills` to toggle
Hermes skills interactively, and `make skills-diff` and `make skills-reset` to
inspect or restore bundled skills modified locally (including by the curator)
so they receive packaged updates again. See
[updates, plugins, and privacy defaults](docs/updates-and-plugins.md) for
installing skills and plugins from the host shell, applying plugin and skill
updates, keeping a subset of skill edits, and understanding plugin authority.

Back up any directories listed in `CODE_EXECUTOR_BIND_MOUNTS` separately. Copy
archives off-machine for disaster recovery. See
[backup scope](docs/configuration.md#backup-scope).

## Service hardening

Private Hermes adds substantially stronger containment than the
[stock Hermes v1.1.1 Compose setup](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/docker-compose.yml),
which uses host networking.

The additional controls limit what malicious tool output, prompt-injected
commands, or a compromised service can reach:

- **Network containment:** Hermes and its executor have isolated networks and
  default-deny firewalls. Host, VM, private network, and cloud metadata
  addresses are blocked by default, while you can grant Hermes exact host or LAN
  TCP sockets. The firewalls prevent direct Internet fallback if Tor fails. Tor
  egress does not cover Teep's direct provider connection or your browser's
  connection to the webapp.
- **Code and secret separation:** Agent code, managed workspaces, skill shell
  commands, scheduled scripts, and optional desktop or browser sessions run as
  an unprivileged user in the SSH executor, without mounts for agent config,
  provider keys, or wallets. This limits theft or modification of those files by
  generated code. Different agent profiles share the same code and desktop
  environment.
- **Tool and approval guardrails:** Managed configuration disables host-local
  tools that would bypass executor boundaries and refuses automatic URL fetching
  on `@` context references. Private Hermes also changes the default for
  unattended plugin auto-apply (`plugins.auto_apply`) to disabled (opt-in via
  `config.yaml`). Tool execution fails closed if a `pre_tool_call` hook raises
  an error, and unattended cron jobs support `smart` and `always_llm` guardian
  review with separate `cron_smart_policy` rules, `<cron_job_task>` scope
  context, and per-run denial counters.
- **Reduced service privileges:** Services drop default container capabilities
  and receive only those needed for their work, with privilege escalation
  through setuid executables and file capabilities blocked. The executor and
  most supporting services have read-only root filesystems, limiting system-file
  modification while keeping designated state and work directories writable.
- **Protected browser rendering:** The default webapp content policy prevents
  automatic external content from exposing the viewing browser's network
  address, including when you use a normal browser, and disables automatic
  external link previews and direct-browser live voice transports in private
  modes.

These controls reduce exposure and the damage a compromise can cause; they do
not protect against kernel or container-engine exploits or a compromised host.

For exact grants and trust boundaries, see
[architecture and isolation](docs/architecture.md). For build procedures and
test coverage, see [development and qualification](docs/development.md).
