# Configuration ownership and backups

## Repository files and local files

Tracked component files and defaults live under `components/`, grouped by
service. Image digest pins and source commits live in Dockerfiles and Compose
files, not in `.env`. Hermes's base digest and source checks live in
`components/hermes/Dockerfile` and `components/hermes/verify-build.mjs`;
runtime and offline maintenance jobs share the derived
`<COMPOSE_PROJECT_NAME>-agent:local` image (default
`private-hermes-agent:local`). All local component images are namespaced by
`COMPOSE_PROJECT_NAME`, so separate checkouts on different commits or upgrade
schedules do not overwrite each other's tags while still sharing content-addressed
build cache layers when checkouts share a commit.

The root `.env` file is the unified operator input to Compose. Run `make init`
to create a missing `.env` from `.env.example` with mode `0600`, then edit the
settings you need. Rerunning `make init` leaves an existing `.env` and its
permissions untouched; add new settings manually using `.env.example` as a
reference. Exported shell variables override `.env` values according to standard
Compose precedence.

Compose passes each setting only to the services that need it:

| Settings | Recipient |
| --- | --- |
| `COMPOSE_PROJECT_NAME` (default `private-hermes`) | Compose project name, volume prefix, and `<project>-*:local` image tags |
| `NETWORK_PREFIX` (default `10.203`) | Compose bridge subnets and static IPs, `setup`, `tor`, `agent-net`, `executor-net`, `sidecar-egress-net`, `executor`, `hermes`, `webapp-proxy`, and `tailscale` |
| Inference provider API keys | `teep` |
| `TEEP_ENABLED` (default `true`) | Managed startup (includes or omits Teep) |
| `TEEP_INSTALL_MODEL` | Offline `setup` when creating a fresh Hermes profile with Teep enabled |
| `TEEP_HOST_PORT` | Compose loopback port publication for `teep` and offline `setup` (`allowed_hosts`) |
| `TEEP_SERVE_ARGS` | Compose command arguments for `teep serve` |
| `HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS`, `HERMES_INTEGRATIONS_LAN_ENDPOINTS` (default `none`) | Direct IPv4 TCP socket grants for Hermes |
| `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS`, `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS` (default `none`) | Direct IPv4 TCP socket grants for `sidecar-egress-net` |
| `COMPUTER_USE_ENABLED` | Executor image and seccomp selection, and Hermes desktop and browser tool policy |
| `CODE_EXECUTOR_BIND_MOUNTS` | Extra read-write directory mounts for the executor during managed startup |
| `TS_AUTHKEY` | Optional `tailscale` container |
| `WEBAPP_TERMINAL_ENVIRONMENT` | Deployment validation and `hermes` |
| `WEBAPP_EXTERNAL_CONTENT` | Deployment validation, `hermes`, offline `setup`, and `webapp-proxy` |
| `WEBAPP_BIND`, `WEBAPP_PORT`, `WEBAPP_USERNAME`, and Funnel settings | Deployment workflow and ingress services |
| `TOR_ONION_ENABLED` (default `false`) | Deployment validation, `tor`, and `webapp-proxy` |

No service loads the entire root `.env`. Hermes and the SSH executor never
receive inference provider keys or Tailscale credentials; keep provider keys out
of the Hermes workspace, skills, and profile. Add any future deployment setting
to `.env.example` and explicit Compose service mappings together.

### Local editable directories

- **`config/`** holds private editable and rendered files mounted into
  containers. `make init` copies `components/network/mcp-allowlist.json` to
  `config/network/mcp-allowlist.json` if missing, without overwriting existing
  policy. `make init` and `make up` render `config/network/hermes-resolv.conf`,
  `config/network/executor-resolv.conf`, and `config/network/sidecar-resolv.conf`
  atomically from `NETWORK_PREFIX` so each instance points only at its own Tor
  `DNSPort`. Required bind sources
  are checked before container creation; run `make init` on a fresh checkout
  before `make up`.
- **`config/webapp/`** holds generated WebApp credentials (`password`,
  `auth.json`) and rendered HAProxy configuration (`proxy.cfg`). `make init`
  creates missing credentials and renders proxy config while preserving existing
  credentials. Offline `setup` installs authentication into `hermes-data`
  without exposing it to the executor. See [webapp setup](webapp.md).
- **Implementation defaults** (Tor and SSH configuration, default `10.203`
  resolver files used by isolated test overlays, and the initial Hermes config
  template) stay under `components/` and are delivered by image `COPY`
  instructions or read-only bind mounts.

## Offline setup and maintenance

Offline maintenance jobs use minimal mounts and have no network access (except
`x402_treazury-setup`, which runs Tor-routed wallet operations):

| Job | Purpose and mounts |
| --- | --- |
| `setup` | Full stack provisioning. Shares `<COMPOSE_PROJECT_NAME>-agent:local` with read-only root, no network, and `CHOWN`, `FOWNER`, `DAC_OVERRIDE`. Mounts persistent directories, `./config/webapp`, `./config/teep`, `hermes-data`, `x402_treazury-data`, the five internal service named volumes (`ssh-agent`, `ssh-executor`, `x402_treazury-auth`, `tor-data`, and `tailscale-data`), the derived `teep-auth` volume, and the `library-drop` handoff volume for ownership, lock checks, Teep runtime config rendering, and legacy bind migration, without running the wallet CLI. |
| `hermes-config` | Runs the Hermes configuration CLI as UID/GID 10000 with only `hermes-data` mounted and no startup validation. Repairs incompatible settings without touching webapp credentials, executor paths, or wallet state. |
| `setup-storage` | Prepares storage outside the executor workspace, runs named-volume filesystem lock probes, and provides the offline container helper (with `FSETID` alongside `CHOWN`, `FOWNER`, and `DAC_OVERRIDE`) used by `make backup` and `make restore`. |
| `mcp-config` | Publishes the MCP bearer token and Hermes registrations using `hermes-data` and `x402_treazury-auth` (no webapp credentials, wallet, or host `data/` mounts). Disconnection runs as UID 10000 via `hermes-config` so missing auth paths never block removal. |
| `x402_treazury-inspect` | Reads wallet state using only `x402_treazury-data` (no serving policy bind mount). |
| `x402_treazury-admin` | Runs offline, policy-aware treasury administration (`config show`, `wallet preview`, `wallet rename`). |
| `x402_treazury-setup` | Runs Tor-routed wallet initialization and preparation in `agent-net`. |

`setup`'s `PATH` excludes the writable Hermes profile, and SSH key generation
calls `/usr/bin/ssh-keygen` directly so profile-installed binaries cannot execute
as root.

### Startup sequence and retry safety

`make up` runs cached image builds for the enabled services and treasury, runs
`setup` once, checks its exit code, and then starts runtime services with
`--no-deps` so `setup` does not run a second time. During initialization,
`setup`:

1. Prepares storage permissions and verifies locking on named volumes.
2. Generates missing SSH keys in temporary storage, atomically publishes private
   keys before deriving public keys, and repairs missing or truncated public
   keys from intact private keys (preserving matching public keys and comments).
   SSH client and host keys live in separate directories, and the executor host
   key is pinned.
3. Creates a missing Hermes `config.yaml` from
   `components/hermes/config.example.yaml` via atomic temporary-file write,
   applying `TEEP_INSTALL_MODEL` when Teep is enabled. On subsequent runs,
   setup updates the managed addresses and local Teep key in the default
   profile while preserving the model selection.
4. Installs WebApp authentication into `hermes-data` and clears managed research
   MCP registrations before the gateway starts. Treasury activation reconnects
   MCP only after authenticated endpoint readiness succeeds.

At runtime, the Hermes container writes root-owned managed SSH settings before
loading profiles, pinning the executor endpoint, client key, known-hosts file,
and workspace across profile reloads. `make gateway` uses the same startup path.
After `make up`, `make chat` reuses the running namespaces without rerunning
`setup`, and Tailscale starts without rerunning completed dependencies.

Use `hermes-config` for offline configuration repair or `setup-storage` to run
storage checks explicitly (for setting per-profile Hermes environment variables
with `hermes-config`, see
[per-profile Hermes environment variables](#per-profile-hermes-environment-variables)):

```sh
python3 scripts/stack.py compose run --rm --no-deps hermes-config set model.default 'neardirect:z-ai/glm-5.3-flash'
python3 scripts/stack.py compose run --rm --no-deps setup-storage
```

### Maintenance resilience

`scripts/stack.py` skips unrelated deployment validation for logs, inspection,
`exec`, `stop`, `down`, and `run --rm --no-deps` maintenance jobs. It includes
the Funnel overlay so optional services remain visible, supplying process-local
placeholder values for unused ingress or inference variables without modifying
`.env` or running containers.

- `make down` uses this maintenance path and shuts down all ingress services
  even if a Teep port or argument setting is malformed.
- `make build` uses only build inputs and never initializes operator state.
- `stack.py compose config` and normal launches still validate operator
  settings. Syntax errors in `.env` or Compose files must still be fixed before
  Compose can identify the project.

## Tool discovery default

New Hermes profiles disable Hermes Tool Search
(`tools.tool_search.enabled: "off"`), exposing enabled built-in and plugin tools
directly in the model's tool list. `x402_treazury` keeps its own endpoint-level
discovery settings, so most research endpoints expose search and call wrappers
while the web endpoint advertises its API tools directly. This avoids nesting
treasury discovery inside Hermes Tool Search; note that enabling extra tools or
plugins increases tool prompt context.

Existing profiles keep their saved setting. To update an existing profile, stop
the stack and edit it offline:

```sh
make down
python3 scripts/stack.py compose run --rm --no-deps hermes-config set tools.tool_search.enabled off
make up
```

Pass `auto` instead of `off` to re-enable Hermes Tool Search. Tool discovery
changes only model presentation; it does not enable disabled tools or alter MCP
auth, wallet policy, or network access.

Hermes's configuration migration also updates the default
`agent.clarify_timeout` from 3600 seconds to 90 seconds while preserving other
explicit values. This governs how long an unanswered clarification pauses a chat
turn and does not affect network or payment deadlines.

## Cron approvals

Scheduled cron jobs run without an interactive user present to answer approval
prompts. In each profile's `config.yaml`, `approvals.cron_mode` controls how
Hermes handles `execute_code` and `terminal` calls during cron runs (default
`deny`):

| `approvals.cron_mode` | Behavior in cron runs |
| --- | --- |
| `deny` (default) | Blocks `execute_code`, flagged `terminal` commands, remote repository writes, and approval-gated writes or plugin actions unless covered by `command_allowlist` (`terminal` only). |
| `approve` | Auto-approves `execute_code`, flagged `terminal` commands, and approval-gated actions during cron runs. |
| `smart` | Routes `execute_code`, flagged `terminal` commands, and remote repository writes (unless covered by `command_allowlist`) to the guardian LLM (`auxiliary.approval`). Blocks any non-`APPROVE` verdict (`DENY`, `ESCALATE`, failed policy read, or LLM error), manual-only findings, scan-incomplete commands, and `_run_approval_gate` actions (such as SSH-config or shell-rc writes and plugin escalations). |
| `always_llm` | Same fail-closed guardian review as `smart`, except it also reviews unflagged and `command_allowlist`-matched `terminal` commands so every `terminal` and `execute_code` call in cron requires guardian approval. |

For shell commands, Hermes enforces catastrophic-command blocks and explicit
`approvals.deny` globs before applying `approvals.cron_mode`. These shell
checks do not inspect the Python source passed to `execute_code`. Global
`approvals.mode: off`, YOLO mode, preconfirmed commands, and backends that
Hermes exempts from approval prompts skip guardian review.

For a managed SSH cron job, use a script or monitor path without `..`
components or trailing whitespace in filenames or symbolic link targets.
Use a single slash after `~`.
Hermes checks the same path when saving, checking, and running a job. If a
saved job fails this check, edit the path in the job. If another edit changes
the job inputs during inspection, reload the job and retry the edit.

To customize the guardian's rules for scheduled jobs without changing
interactive sessions, set `approvals.cron_smart_policy` in the profile's
`config.yaml`. A non-empty `approvals.cron_smart_policy` replaces
`approvals.smart_policy` in the guardian's system prompt during cron runs.
When the cron policy is empty, Hermes uses `approvals.smart_policy`.
Hermes denies the action if the selected policy is not a string or if it
cannot read the configuration. During cron guardian review, Hermes
also passes the job's name and the stored job prompt inside a delimited
`<cron_job_task>` block in the user prompt so the guardian can check whether a
command fits the scheduled task.

Configure these settings per profile with `hermes-config` (or run
`hermes config set` in the WebApp **Agent** terminal when
`WEBAPP_TERMINAL_ENVIRONMENT=agent`):

```sh
# Default profile (/opt/data/config.yaml)
python3 scripts/stack.py compose run --rm --no-deps hermes-config set approvals.cron_mode always_llm
python3 scripts/stack.py compose run --rm --no-deps hermes-config set approvals.cron_smart_policy \
  "This profile triages scheduled intake tasks. DENY any attempt to execute submitted code or PoCs."

# Named profile (/opt/data/profiles/<name>/config.yaml)
python3 scripts/stack.py compose run --rm --no-deps -e HERMES_HOME=/opt/data/profiles/<name> \
  hermes-config set approvals.cron_mode always_llm
```

You can also isolate trusted cron jobs on a dedicated
[named profile](#named-profiles-on-the-multiplexed-gateway) so other profiles
keep `approvals.cron_mode: deny`.

## Optional executor desktop

`COMPUTER_USE_ENABLED` defaults to `false`, selecting the lean Alpine executor
and disabling `computer_use` and `browser_exec`. Set `COMPUTER_USE_ENABLED=true`
in `.env`, then run `make down` and `make up` to build the Debian desktop image
and expose those tools (start a new conversation to refresh the model's tool
list). Individual profiles can still disable either tool. `browser_cdp`,
`browser_dialog`, and `browser_vault` stay disabled in all modes.

Both executor variants share the same Compose service, Tor namespace, runner
UID/GID 10000, SSH keys, and home and workspace mounts. Neither adds sudo, a
writable root filesystem, or extra container capabilities:

- **Seccomp:** Docker applies a pinned Moby-derived seccomp profile that allows
  Chromium's user-namespace sandbox. Rootless Podman uses its default seccomp
  policy for both lean and desktop executors. Both keep `no-new-privileges` and
  Chromium's sandbox. See [engine differences](architecture.md#rootless-podman)
  and [native Podman desktop support](development.md#native-podman-desktop-support).
- **Desktop startup:** Graphical processes launch on demand over SSH and shut
  down when idle. Standard `cua-driver` approvals apply, and modes that would
  spawn a gateway-local driver (including approval-bypass mode) fail with an
  error. All desktop dependencies are baked into the image rather than installed
  at runtime.
- **Browser automation:** Only the executor's packaged Chromium is supported;
  external CDP, cloud browsers, host profiles, and other engines fail before
  execution. The Python harness, daemon, and child processes run as `runner` in
  the executor.
- **Tabs, scratch files, and downloads:** Each named session opens a fresh tab
  on first run and after a harness restart, then keeps that tab (including
  tab switches); failed tab setup aborts before model code runs.
  Scratch files are keyed per profile and task, while browser cookies, logins,
  and `/workspace/browser-use/downloads` are shared across tabs. Files under
  `/workspace/browser-use/` persist across calls, whereas Python variables do
  not, and a cancelled or dropped call can still leave an already-sent browser
  action completed.

### Switching variants and limits

Switching `COMPUTER_USE_ENABLED` back to `false` preserves browser state under
`data/executor/home/.hermes/bot-desktop/browser-profile` and all workspace data
(include both in backups). Because cookies and logins are readable by executor
code, use only accounts you trust the agent with. Switching between Alpine
(musl) and Debian (glibc) can break binaries installed under
`data/executor/home/`; repair those environments rather than deleting home,
workspace, or SSH keys.

Only the default profile with one active desktop is supported. The SSH helper
uses display `:20` for every profile and shares the runner's browser profile, so
concurrent profile desktops can interrupt one another. See
[executor desktop qualification](development.md#executor-desktop-qualification)
for test coverage and platform limits.

## Shared project setup

Set up new shares using the [README workflow](../README.md#sharing-directories-with-private-hermes-agents).
An empty `CODE_EXECUTOR_BIND_MOUNTS` adds no mounts. Paths may contain spaces.
When a path contains literal dollar signs, single-quote the entire value in
`.env`. For agent terminal working directories, use names with letters,
numbers, hyphens, underscores, and spaces between words. Commas and colons
separate entries and paths. Use paths without double quotes or control
characters. Run `make down` before adding a share, changing the list while
keeping shares, or moving or replacing a shared directory, even if its path
stays the same. Then run `make up`. To remove all shares, clear the setting
and run `make up`.

A new `make chat` checks that the executor's attached shares match the running
gateway's policy. Apply changes before opening a chat that needs those shares.

Choose a project with the WebApp workspace picker or run
`make chat 'CHAT_ARGS=--in "/mnt/projects/my-app"'`. A new chat without a
selection starts in `/workspace`. A
resumed chat retains its saved project. After you remove a share, its chats
remain in history. Select an available project before asking the model to do
more work, or restore the share at its saved destination.

With shares configured, the executor stays stopped after an exit. Run
`make up` to check the project sources and start it again. If the executor's
network namespace owner also needs recovery, follow the
[stack recovery procedure](architecture.md#failure-behavior-and-shared-namespace-restarts).

### Shared project filesystem permissions

`make up` gives the SSH file tools and WebApp editor write roots at
`/workspace` and the applied project destinations. The runner needs write
access to the file and its containing directory. The file tools keep
instruction-file approvals and credential denials within shared projects.

| Engine | Permission behavior |
| --- | --- |
| Docker Desktop on macOS | Use the standard local Desktop socket and a directory on the home volume that Docker Desktop can share. Check file sharing and host permissions if the engine cannot mount the directory. |
| Native Docker on Linux | Use the standard local Docker socket and direct UID mapping. The host sees `runner` as UID `10000`. |
| Rootless Podman on Linux | Use the local user API socket and default user namespace. The host sees `runner` as a subordinate UID. |

With native Docker or rootless Podman on Linux, `make up` adds missing POSIX
ACL entries for the host user and the executor in the built-in workspace and
configured projects, including during an upgrade. Use an ACL-capable ext4,
XFS, or Btrfs filesystem mounted at its filesystem root for extra projects.
The host user needs to list and traverse each project directory so startup
can validate the source. On macOS, Docker Desktop handles file sharing.

Startup preserves ownership and adds access for the other writer to files
and directories owned by either writer. It uses the owner's read, write,
and execute permissions for the new grant and preserves existing effective
access for other ACL entries. Startup keeps existing grants for the two
writers and skips owner-only descendants, descendants owned by other
accounts, files with multiple hard links, symlinks, and special files.
If another account owns a share root, startup checks eligible children
without changing the root's ACLs. It preserves
broader group and other access and keeps setgid on entries whose group
rootless Podman cannot map. Startup reports the path and stops if a
required ACL update fails, for example on a filesystem without POSIX ACLs.
Correct the problem and rerun `make up`.

Default ACLs grant both writers access to new entries, subject to the
creation mode. Linux uses these ACLs in place of the process umask for new
entries. A file created explicitly with mode `0600` stays private.
ACLs remain on disk after `make down` or removal from
`CODE_EXECUTOR_BIND_MOUNTS`. Use `getfacl` on the host to inspect them.

The SSH file tools and WebApp editor replace changed files atomically.
Replacement can change ownership to the runner. On Linux, Hermes preserves
effective read, write, and execute permissions through the file ACL. Give the
runner the same effective access as the owner when both users edit a host-owned
file, including execute access for an executable. Use `getfacl` to check the
ACL and effective mask. If Hermes cannot preserve access, it leaves the original
file in place. Docker Desktop on macOS supports the tested executable modes
and host edit access. Native macOS ACLs are outside those checks.

Confirm that the mounted
source is the one you intended, and apply any filesystem security labels
through the host's policy.

If Git refuses a checkout because it belongs to the other user, trust that
exact project path in the account that runs Git. For example, run
`git config --global --add safe.directory /mnt/projects/my-app` in the
executor for a host-owned checkout. Use only paths whose configuration and
hooks you trust. For a checkout the executor can modify, see
[reviewing changes in the executor](#reviewing-changes-in-the-executor).

## Security considerations for shared projects

Host tools can run code from shared folders through build scripts, Git hooks,
or editor tasks.

In particular, when the executor can modify a checkout's `.git` directory,
keep inspection of that checkout in the executor. Git configuration can launch
programs during inspection, including through filesystem monitors or diff
filters. Using `git -c core.hooksPath=/dev/null` on the host will override
traditional hook files, but there are other ways to run code from a malicious
repository's git commands beyond these traditional hooks. See [Git's
security guidance](https://git-scm.com/docs/git#_security).

This means you should always review executor-written files in the executor
before using them on the host. This also applies to files in the built-in
executor workspace and home that the stack bind-mounts in `data/executor`
by default.

### Reviewing changes in the executor

The best way to review changes in the executor is currently through the
WebApp: open the interactive **Code** terminal and go to the project
directory. For example, run the following commands for a project at
`/mnt/projects/my-app`. Use `/workspace` as the starting point for
checkouts in the built-in workspace. See
[terminal environment](webapp.md#terminal-environment) if the WebApp
terminal is labeled **Agent**.

```sh
cd /mnt/projects/my-app
git status --short
git --no-pager diff
git --no-pager diff --cached
git --no-pager log -p -n 5
```

In Code mode, both interfaces in `make chat` run operator shell commands in the
executor. Use `!git -C /mnt/projects/my-app status --short` or
`!git -C /mnt/projects/my-app --no-pager diff`. You can also ask the agent to
run the same commands with its terminal tool in either mode. Use `/diff` for
the chat's executor checkout, or open the WebApp's Git view to inspect and
stage changes. Use the Code terminal for network Git commands and commits.

### Host-side shared project security enforcement

On the host side, the shared project directories must be independent. Keep
host configuration and automation from following links into a share, and keep
hard links to protected files out of it. Keep custom engine storage,
configuration, and host executables outside shares. When preparing a share
from a trusted local Git repository, use `git clone --no-hardlinks` to keep
the object files independent.

With Docker, use share paths that resolve to the same directories for the
engine and the shell running `make up`.

Before attaching an extra project directory, managed startup checks the host
source for existing device nodes, sockets, other special files, and nested
mounts. It rejects a share containing any of these or overlapping the
deployment checkout, host control directories, or known engine storage. This
scan only applies to `CODE_EXECUTOR_BIND_MOUNTS`. The built-in home and
workspace mounts go through [offline setup](#offline-setup-and-maintenance).

### Agent-side code executor shared project security enforcement

All executor sessions can read, change, or delete shared files as host
permissions allow. This includes the built-in `data/executor/workspace/`
and `data/executor/home/` directories, even when you add no project mounts.
Compromised software can change build scripts, Git hooks, or editor tasks
that host tools later run with your account's permissions and network access.

Agent commands run as `runner` with UID/GID `10000:10000` and no effective
Linux capabilities. The `no-new-privileges` setting prevents them from
gaining privileges by running a setuid binary or a binary with file
capabilities.

The root SSH listener uses `CHOWN` to assign ownership of remote terminals,
`SETUID` and `SETGID` to start sessions as `runner`, and `SYS_CHROOT` to
isolate clients before authentication. The desktop variant also uses
`AUDIT_WRITE` to submit audit records for interactive terminals.
See [executor capability requirements](architecture.md#executor-capability-requirements).

While the executor runs, even UID 0 lacks `CAP_MKNOD`, so it cannot create a
block or character device node in a bind mount. Creating a mount in the
executor's main mount namespace requires `CAP_SYS_ADMIN`, which the service
drops. On Linux, private bind propagation also keeps mounts made in the
executor from appearing on the host. Linux allows processes to create named
pipes and pathname sockets without either capability where permissions and
the filesystem allow it. An entry added on either side after startup can
appear on the other side. A later `make up` checks for entries left in an
extra project directory.


## Host inference access

The recommended inference backend is NearAI through Teep's `neardirect` route.
Set `NEARAI_API_KEY` in `.env` (managed startup requires a provider key whenever
`TEEP_ENABLED=true`).

### Choosing an initial model

Set `TEEP_INSTALL_MODEL` in `.env` before the first `make up` to preselect a
model for a fresh profile:

```dotenv
TEEP_INSTALL_MODEL=neardirect:z-ai/glm-5.3-flash
```

Keep the full Teep model ID, including provider prefix and organization path.
When set, setup adds that model to the starter **Teep** picker alongside three
NearAI entries:

- `neardirect:z-ai/glm-5.3-flash` (the `.env.example` default)
- `neardirect:deepseek-ai/DeepSeek-V4.1-Flash-1017-abliterated`
- `neardirect:deepseek-ai/DeepSeek-V4.1-Flash-1017`

If `TEEP_INSTALL_MODEL` is blank or unset, setup still registers the Teep
provider with live model discovery and leaves the initial model unselected; pick
  one later in **Settings -> Model** or in `make chat`.

To list live Teep models or open the terminal picker:

```sh
python3 scripts/stack.py compose exec teep curl -fsS http://127.0.0.1:8337/v1/models
python3 scripts/stack.py compose run --rm --no-deps hermes model
```

For messaging gateways, configure platform credentials and allowlists with
`python3 scripts/stack.py compose run --rm --no-deps hermes setup`, then run
`make gateway`.

### Extra `teep serve` arguments

Pass extra flags to `teep serve` in `.env`:

```dotenv
TEEP_SERVE_ARGS=--log-level debug
```

Apply changes with `make up` (no `make init` or rebuild needed). Leave it blank
for plain `teep serve`. Compose splits quoted arguments directly without a
shell, so shell pipes and substitutions are not executed, though standard `.env`
interpolation applies. Supply only flags after `serve`. Inspect supported flags
with:

```sh
python3 scripts/stack.py compose run --rm --no-deps teep serve --help
```

Teep always listens on `0.0.0.0:8337` inside its container and publishes only on
host loopback. Passing `--offline` disables attestation verification and is
unsupported for normal operation.

### Host loopback port publication

Teep publishes port 8337 on `127.0.0.1:${TEEP_HOST_PORT:-8337}`, so host
OpenAI-compatible clients can use `http://127.0.0.1:8337/v1` (or the configured
`TEEP_HOST_PORT`) with `Authorization: Bearer <key>` using the API key in
`config/teep/api_key` (`0600`). Changing `TEEP_HOST_PORT` updates the published
host port and Teep's `Host` allowlist on the next `make up`.

- **Local API key:** With Teep enabled, `make init` and `make up` generate a
  random ASCII key in `config/teep/api_key` (`0600`) if missing and preserve an
  existing key. If the permissions differ, initialization resets them to
  `0600` and reports the change. Use a private regular file. Rotate the key if
  another user may have read it. Offline `setup` writes the key into Teep's
  private runtime configuration (`teep-auth/teep.toml`, mode `0600`, UID
  `10002`) and into Hermes's managed `providers.teep.api_key` entry. Before
  replacing the key, see [Changing the local Teep key](#changing-the-local-teep-key).
- **Endpoint selection:** Setup updates the key only when the default profile's
  `providers.teep.base_url` points to a stack Teep address. Hermes can prefer
  `api` or `url` over `base_url`. If setup reports conflicting addresses,
  keep the intended endpoint in `base_url`, remove the `api`, `url`, and
  `baseUrl` aliases, and run `make up` again. Give other services separate
  provider names and credentials. Overriding the URL for `custom:teep`,
  including in a fallback, can send the local key to that service.
- **Host header allowlist:** Offline `setup` configures Teep's `allowed_hosts`
  to accept `127.0.0.1:8337` (the container health check),
  `<prefix>.83.3:8337` (Hermes), and `127.0.0.1`, `localhost`, and
  `host.docker.internal` at `TEEP_HOST_PORT` (plus bare hostnames if
  `TEEP_HOST_PORT` is `80`). Requests with unlisted `Host` headers receive HTTP
  `403 Forbidden`, and inference `POST` requests without the matching Bearer
  key receive HTTP `401 Unauthorized`.
- **Port collisions:** If port 8337 is busy, set `TEEP_HOST_PORT` (for example,
  `18337`) before starting. Preflight checks `TEEP_HOST_PORT`, `WEBAPP_BIND`,
  and `WEBAPP_PORT` before startup and identifies the conflicting service or
  container without silently remapping ports.
- **Isolation:** Hermes still connects internally to `<prefix>.83.3:8337`
  (default `10.203.83.3:8337`). The executor cannot reach Teep, and neither
  isolated namespace gains host access through this port publication.
- **Local trust:** Host processes that can read `config/teep/api_key` can call
  `127.0.0.1:${TEEP_HOST_PORT}` using Teep's provider keys; metadata and health
  routes (`/health`, `/v1/models`) stay readable on allowed hosts without the
  key, and Teep is never published through Funnel.

The stack requires Docker Engine 28+, which implements loopback-only port
publishing as documented in
[Docker port publishing](https://docs.docker.com/engine/network/port-publishing/).

### Changing the local Teep key

Any change to the contents of `config/teep/api_key` can interrupt Teep chats.
This includes the first upgrade from a version that used `api_key: unused`,
manual rotation, and regeneration after deleting the file. Follow the
[upgrade and backup procedure](../README.md#updates-and-backups) before
upgrading. If you lose the file and want to keep the same key, restore it
from a trusted backup before running `make init` or `make up`.

To rotate the key, replace its contents with a non-empty string of printable
ASCII characters without whitespace, keep mode `0600`, and run `make up`.
Use a long random key. Hermes can ignore keys shorter than four characters
or values it recognizes as placeholders, even if Teep accepts them.
Avoid expressions such as `${HOME}` or `${env:NAME}` in custom keys. Hermes
can expand them or include unresolved references in warnings, while Teep
reads the literal text. Generated keys use only letters, digits, `-`, and
`_`, so they cannot contain these expressions.

Setup updates the managed provider in the default profile. When it changes
that key, it also checks for named profile configuration files to tailor
the startup notice. It leaves those files untouched.

- Update host clients and any named profiles or manually configured providers
  that use this Teep instance. Use the new local key, including in profiles
  that still have `api_key: unused`.
- If Hermes refuses to resume a chat because its saved Teep credential
  changed, start a new chat with `/new`. Retrying the turn cannot update a
  credential fixed at session creation. Chats that follow the profile's
  current provider settings can use the updated key.

## Reserved network addresses

Private Hermes reserves consecutive bridge subnets from `<prefix>.80.0/24`
through `<prefix>.92.0/24`, including space for optional services. Choose a
`NETWORK_PREFIX` (default `10.203`) that avoids your LAN, VPN, and other
container networks. Leave room for future subnets above `.92` when possible.
The [GRE tunnel addresses](architecture.md#network-isolation-and-default-deny-firewalls)
stay fixed when you change the prefix.

When upgrading from a revision before `a74e6fa`, check these reservations
even if you run no sidecars. Follow the
[upgrade procedure](../README.md#updates-and-backups) and resolve any
conflicts after the backup and before `make up`.

- If `<prefix>.92.0/24` overlaps another network or a LAN grant, change
  `NETWORK_PREFIX` in `.env`. Keep `COMPOSE_PROJECT_NAME` unchanged. Update
  [static MCP addresses](#adding-other-http-mcp-servers) and any Teep URLs
  in [named profiles](#named-profiles-on-the-multiplexed-gateway).
- If a LAN grant targets `10.204.82.0/30`, use a different LAN address for
  that service and update both `HERMES_INTEGRATIONS_LAN_ENDPOINTS` and the
  service URL in Hermes. Remove the grant if you no longer need it.
- If a custom MCP server uses `<prefix>.84.3`, move it to an
  [unused MCP address](#adding-other-http-mcp-servers) and update its
  allowlist entry and URL. The stack assigns `.3` to `sidecar-egress-net`
  under every prefix.

## Local inference and HTTP MCP

To let Hermes reach inference or HTTP MCP servers on the engine host or LAN,
grant exact TCP sockets in `.env`:

- `HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS`: comma-separated TCP ports on
  `host.docker.internal` (default `none`).
- `HERMES_INTEGRATIONS_LAN_ENDPOINTS`: comma-separated literal RFC1918 IPv4
  `address:port` pairs (default `none`).

Each entry authorizes one IPv4 TCP socket for Hermes. LAN grants exclude the
[reserved subnets](#reserved-network-addresses) and container networks checked
at startup. Because a grant can reach any host, VM, or VPN destination the
engine can route to, verify who owns each address before granting it.

### Configuring Hermes providers and MCP URLs

In Hermes, add a named OpenAI-compatible provider (for example, base URL
`http://host.docker.internal:11434/v1`), configure its credentials, and pick a
model. For a host or LAN HTTP MCP server, add its URL under `mcp_servers` in
Hermes's persisted configuration (using `host.docker.internal` for host
endpoints rather than `localhost`):

```yaml
mcp_servers:
  lan_tools:
    url: http://192.168.1.50:8765/mcp
```

- **Host header validation:** Requests from Hermes to host endpoints send
  `Host: host.docker.internal:<port>` rather than `localhost`. Configure host
  inference and HTTP MCP servers that enforce DNS-rebinding or `Host` header
  checks to allow `host.docker.internal` (with the listening port).
- **HTTPS certificates:** Keep TLS verification enabled. Clients verify against
  the hostname or IP in the URL, so a `host.docker.internal` server needs a
  certificate for `host.docker.internal`, and a literal LAN IP server needs that
  IP in its certificate's SANs.
- **HTTP proxy variables:** Managed Hermes clears `HTTP_PROXY`, `HTTPS_PROXY`,
  and `ALL_PROXY` (including values from the engine or profile `.env`) so
  traffic uses the gateway's socket grants for local targets and Tor for public
  targets (including public MCP OAuth issuers). Image builds keep their own
  proxy settings.
- **MCP redirects:** The MCP SDK enforces its origin policy on session requests.
  If an MCP endpoint redirects to another origin, configure the final target URL
  directly.

### Engine reachability and Teep interaction

- **Host mapping:** The gateway uses the engine's IPv4 host mapping. On Docker
  Desktop, it reaches listeners bound to host loopback. On native rootless
  Podman with pasta, bind the host server to a reachable host interface address
  (loopback-only listeners are unreachable). Re-run `make down` and `make up`
  if the daemon's host mapping changes.
- **LAN grants:** Literal LAN grants work on Docker Desktop and rootless Podman;
  on native Linux Docker, LAN grants remain closed. If the host mapping is
  unavailable, host grants stay closed while literal LAN grants remain
  available.
  `make up` warns if any requested grant stayed closed and the gateway logs why.
- **Path MTU:** The gateway forwards IPv4 fragmentation-needed ICMP replies for
  granted flows, though VPNs or firewalls that drop ICMP can still stall large
  transfers.
- **Toggling Teep:** Keep `TEEP_ENABLED=true` to switch between Teep and a local
  provider at runtime. Setting `TEEP_ENABLED=false` skips Teep's image build,
  container, uplink network, published port, local key setup, and provider API
  key check. Fresh profiles start without a default provider. Existing
  profiles retain their saved model.
  To add Teep to a profile created with Teep off, re-enable Teep and add an
  OpenAI-compatible provider with base URL `http://<prefix>.83.3:8337/v1`
  (default `http://10.203.83.3:8337/v1`) and the key in `config/teep/api_key`.

Apply changes to `TEEP_ENABLED` or either allowlist with `make down` followed by
`make up`. Once the stack is running, local grants continue working during a Tor
circuit outage as long as the `tor` gateway container stays running.

Hermes tools and plugins share Hermes's socket grants. The executor has no
direct path to host or LAN sockets, though allowlisted Hermes tool RPC calls
from executor code can invoke a local backend configured in Hermes. Browser
content and image-fetch rules apply independently. See
[network and execution boundaries](architecture.md#network-and-execution-boundaries).

### Native Linux Docker with AppArmor

On native Linux Docker, the default AppArmor profile can block `tor` from
enabling IPv4 forwarding. `make up` then warns that local grants are closed
while Tor egress stays up. Rootless Podman is the recommended Linux engine for
host and LAN grants.

If you need Docker host-port grants on native Linux, attach a dedicated AppArmor
profile to the `tor` service (tested on Debian 13 ARM64 with Docker Engine
29.10.0 and AppArmor 4.1; literal LAN grants on Docker remain Docker Desktop
only):

1. Create `/etc/apparmor.d/private-hermes-tor` from the `baseTemplate` shipped
   with your Docker Engine release
   ([Docker AppArmor guide](https://docs.docker.com/engine/security/apparmor/#understand-the-policies),
   [Engine 29.10.0 template](https://github.com/moby/moby/blob/docker-v29.10.0/vendor/github.com/moby/profiles/apparmor/template.go)).
   On Debian 13, put `abi <abi/3.0>,` and `#include <tunables/global>` above the
   profile declaration and `#include <abstractions/base>` inside it. Keep the
   template's flags and rules from `network,` onward, substituting
   `private-hermes-tor` for `.Name` and `.PeerName`, and the daemon's AppArmor
   label (`unconfined` on the tested host) for `.DaemonProfile`.
2. Add this rule inside the profile so only IPv4 forwarding is writable while
   all other sysctl denials remain intact
   ([AppArmor rule priorities](https://apparmor.net/man/4.1/apparmor.d/)):

   ```text
   priority=1 /proc/sys/net/ipv4/ip_forward rw,
   ```

3. Compile and load the profile:

   ```sh
   sudo apparmor_parser -Q -K /etc/apparmor.d/private-hermes-tor
   sudo apparmor_parser -r -W /etc/apparmor.d/private-hermes-tor
   ```

4. Run `make down`, append `apparmor=private-hermes-tor` to the `tor` service's
   `security_opt` list in `compose.yaml` (keeping existing entries), then run
   `make up` and test the granted endpoint from Hermes.

Keep that `compose.yaml` edit as a local patch to reapply after stack updates,
and refresh the profile from the new template when upgrading Docker. To remove
the workaround, run `make down`, remove the `security_opt` entry, unload the
profile
([Docker profile unloading](https://docs.docker.com/engine/security/apparmor/#load-and-unload-profiles)),
and run `make up`.

## Voice input and output (STT and TTS)

Hermes includes speech-to-text (STT) transcription, text-to-speech (TTS)
synthesis, and WebApp voice conversations. Because the Hermes container runs
headless without host audio hardware and disables runtime lazy package installs
(`HERMES_DISABLE_LAZY_INSTALLS=1`), configure voice through either a local
OpenAI-compatible speech server on the host or LAN (such as oMLX on macOS) or
Hermes's built-in cloud STT and TTS providers routed over Tor.

After successful transcription, the gateway omits the path to a voice note
by default. Set `stt.include_audio_path: true` in the profile that runs the
turn to include it. Slack audio uploads and Mattermost audio files keep their
paths alongside the transcript. Hermes identifies Slack voice clips by the
`slack_audio` subtype or a name starting with `audio_message`.

### WebApp relay and UI settings

In the WebApp, voice settings live under **Settings -> Voice** across three
sub-tabs:

- **Conversation:** `voice.voice_chat_mode`, `voice.max_recording_seconds`, and
  `voice.client_direct` (which applies to non-WebApp surfaces; the WebApp
  surface always relays `chained` STT and TTS).
- **Transcription:** `stt.enabled`, `stt.provider`, `stt.streaming`,
  `stt.echo_transcripts`, and the selected provider's model.
- **Speech:** `voice.auto_tts`, `tts.provider`, and the selected provider's
  model and voice.

For built-in cloud STT and TTS providers at their default endpoints (and free
Edge TTS, which needs no API key), you can configure everything in the WebApp
by adding provider credentials under **Capabilities** and selecting the
provider, model, and voice under **Settings -> Voice**. You only need the
`hermes-config` commands below when pointing `openai` STT or TTS at a custom
host or LAN server.

In the default `chained` mode (`voice.voice_chat_mode: chained`), the WebApp
relays browser voice audio through Hermes's authenticated same-origin
`/api/audio/*` endpoints without exposing provider keys to the browser. Relayed
audio follows the stack's Tor egress (for cloud providers) and granted host or
LAN sockets (for local OpenAI-compatible speech servers), and Private Hermes's
same-origin `connect-src` policy blocks direct browser HTTP and WebSocket
requests in private content modes (`tor_proxied`, `ask`, and `off`).

In private content modes (`tor_proxied`, `ask`, and `off`), Private Hermes
disables `gpt-live` because it opens a direct browser WebRTC
(`RTCPeerConnection`) from your host network to OpenAI, bypassing both
container firewalls and CSP `connect-src`. It remains available when
`WEBAPP_EXTERNAL_CONTENT=browser_native` (see
[external content policy](webapp.md#previews-media-url-chips-and-tools)).

### Configuring a local OpenAI-compatible STT and TTS server

The WebApp Voice UI exposes provider, model, and voice fields, but it does not
expose custom `base_url`, local `api_key`, or `pcm_sample_rate` overrides. Set
the full STT and TTS configuration in Hermes's profile `config.yaml` with
`hermes-config` (no additional changes in **Settings -> Voice** are required
afterward unless you want to adjust optional preferences such as
`voice.auto_tts` or `stt.echo_transcripts`):

1. Grant the speech server's exact host port or LAN socket in `.env` using
   `HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS` or
   `HERMES_INTEGRATIONS_LAN_ENDPOINTS`, then apply the grant with `make down`
   followed by `make up` (see
   [local inference and HTTP MCP](#local-inference-and-http-mcp)). Ensure the
   host server accepts `Host: host.docker.internal:<port>`.

2. Configure Hermes for the server (replace `<port>`, model IDs, and voice name
   with the values your server exposes under `/v1/models` and
   `/v1/audio/voices`; add `-e HERMES_HOME=/opt/data/profiles/<name>` after
   `--no-deps` for a named profile):

   ```sh
   # STT (OpenAI-compatible /v1/audio/transcriptions)
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set stt.enabled true
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set stt.provider openai
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set stt.openai.base_url http://host.docker.internal:<port>/v1
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set stt.openai.api_key local
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set stt.openai.model mlx-community/parakeet-tdt-0.6b-v3

   # TTS (OpenAI-compatible /v1/audio/speech)
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.provider openai
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.openai.base_url http://host.docker.internal:<port>/v1
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.openai.api_key local
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.openai.model mlx-community/Ming-3.0-tts-0.5B-8bit
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.openai.voice US_James
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set tts.openai.pcm_sample_rate 44100
   ```

   `hermes config set` prints a notice that `stt.openai.base_url`,
   `stt.openai.api_key`, `tts.openai.base_url`, and `tts.openai.api_key` are
   not recognized default-schema keys, while still saving them. Hermes reads
   all four keys at runtime.

3. Reload open WebApp tabs so the browser clears its 60-second cached voice
   configuration.

Keep these Hermes and server details in mind:

- **API keys for local servers:** Hermes's OpenAI TTS resolver requires a
  non-empty `tts.openai.api_key` (or `VOICE_TOOLS_OPENAI_KEY` or
  `OPENAI_API_KEY` in the profile `.env`) even when the local server has no
  authentication. OpenAI STT accepts a blank key for `host.docker.internal` and
  RFC1918 addresses, though setting `stt.openai.api_key` works in both cases.
  Replace `local` with your server's token if authentication is enabled.
- **Streaming PCM sample rate:** Hermes's live streaming TTS requests
  `response_format="pcm"` and assumes 24 kHz mono int16 audio unless the server
  sends an `X-Audio-Sample-Rate` header (or `rate=` in `Content-Type`) or you
  set `tts.openai.pcm_sample_rate` (for example, `44100` for 44.1 kHz models
  such as Ming-3.0-TTS).
- **STT model naming:** On `stt.provider: openai`, Hermes remaps the exact bare
  model names `whisper-large-v3`, `whisper-large-v3-turbo`, and
  `distil-whisper-large-v3-en` to `whisper-1`. Use the server's full repository
  model ID (for example, `mlx-community/whisper-large-v3-turbo`) to avoid that
  rewrite.
- **Preset voices versus voice samples:** Hermes's OpenAI-compatible TTS client
  sends `model`, `voice`, `input`, and `response_format` (plus `speed` and
  per-call `instructions` on the non-streaming `text_to_speech` tool), but it
  does not attach `ref_audio` and `ref_text` voice-cloning samples. Models with
  built-in preset voices (such as Ming-3.0-TTS or Breeze TTS 2) work directly;
  models that require reference audio need server-side voice presets or a local
  wrapper.

### Browser and ingress behavior

- **Secure context:** Browsers require a secure context for microphone
  recording, which includes `http://localhost:<WEBAPP_PORT>`,
  `http://127.0.0.1:<WEBAPP_PORT>`, HTTPS through Tailscale Funnel, and
  browsers that treat `.onion` origins as secure.
- **Brave Browser:** Voice recording and playback work over Tailscale Funnel
  and over `.onion` ingress in a Private Window with Tor.
- **Tor Browser:** In-browser microphone recording is unavailable, while audio
  playback and OS-level dictation into the composer still work.
- **Local TTS playback:** Audio created by `text_to_speech` is stored in the
  active profile's audio cache and served over authenticated same-origin paths,
  so inline playback works in all `WEBAPP_EXTERNAL_CONTENT` modes (see
  [local media and generated files](webapp.md#previews-media-url-chips-and-tools)).

## Persistent data layout

Hermes state (`hermes-data`), `x402_treazury` wallet state
(`x402_treazury-data`), and internal service state (`ssh-agent`,
`ssh-executor`, `x402_treazury-auth`, `tor-data`, and `tailscale-data`) live in
container-engine named volumes; host-visible executor files and editable
configuration live in bind directories under `data/` and `config/`.

When working with files from the executor workspace or home on the host,
review the [risks of opening executor-written files](#security-considerations-for-shared-projects).

| Storage | Contents |
| --- | --- |
| `hermes-data` (named volume) | Profiles, settings, credentials, conversations, memory, skills, plugins, uploads, cron jobs and history, legacy profile `scripts/`, and `webapp-image-consent.sqlite3` |
| `x402_treazury-data` (named volume) | Treasury home: encrypted wallet state, decryption key, financial journals, catalog cache, and onboarding record |
| `ssh-agent` (named volume) | Hermes SSH client key and pinned executor host key |
| `ssh-executor` (named volume) | Executor SSH host key and authorized client key |
| `x402_treazury-auth` (named volume) | Persistent MCP bearer token, kept separate from wallet state |
| `tor-data` (named volume) | Tor guard state and optional onion identity under `onion-service/` |
| `tailscale-data` (named volume) | Optional Tailscale Funnel enrollment and node identity |
| `data/executor/workspace/` | Repositories, documents, and active cron scripts under `cron/<profile>/scripts/` |
| `data/executor/home/` | Executor home directory, shell and tool config, browser profile, and caches |
| `config/x402_treazury/` | Optional opt-in research desk policy (`research_desk.toml`), base snapshot (`.research_desk.toml.base`), and any reset backups |

`make init` creates missing directories without overwriting files. On Linux,
it creates a new executor workspace as the host user with that user's
umask. On native Docker and rootless Podman, `make up` preserves workspace
ownership and [sets sharing ACLs](#shared-project-filesystem-permissions).
Offline setup sets ownership and modes on service directories and volumes.
If `data/ssh/agent/`, `data/ssh/executor/`, `data/tailscale/`,
`data/x402_treazury-auth/`, or `data/tor/` contain service files, `make up`
copies them into their named volumes and
moves the originals under `data/.migrated/`. Retry an interrupted migration
with `make up`. Backup and restore both require migration to finish first.

If setup reports conflicting files, run `make down` and preserve both copies.
Keep the stack stopped until you can verify which copy holds the correct
service identity. If the volume is correct, move only the redundant directory
named in the error outside `data/` and retry `make up`. For SSH, keep the
other directory under `data/ssh/` in place. If the volume holds the wrong
identity, recover the correct one before restarting.

- The `data/` parent directory has mode `0700`. Only offline `setup` and
  `setup-storage` mount the whole `data/` parent; runtime containers mount only
  their own directories or named volumes. The executor never mounts Hermes
  state, wallet files, the MCP token, or the agent SSH key.
- The Tor SOCKS Unix socket directory (`tor-x402_treazury`), Teep's derived
  runtime config volume (`teep-auth`, regenerated on `make up` from
  `config/teep/api_key` and `TEEP_HOST_PORT`), and the transient `library-drop`
  handoff volume do not need backup. `/tmp` is ephemeral; `/workspace` is
  durable.
- `.env`, `config/`, and `data/` are Git-ignored and excluded from container
  build contexts (builds receive only `components/`).

### Why databases stay in named volumes

Docker Desktop's host-backed bind filesystem (`fakeowner`) fails fresh-file
exclusive `flock` and competing SQLite WAL writer exclusion
([docker/for-mac#7004](https://github.com/docker/for-mac/issues/7004)), even when
locking an already-existing file succeeds. `setup` verifies both probes on
`hermes-data` and `x402_treazury-data` before startup (`components/provisioning/storage.py:verify_filesystem`).
Preserve Docker's `com.docker.grpcfuse.ownership` extended attribute rather than
stripping ownership metadata as a workaround.

`make storage-test` verifies that files and SQLite databases survive `make down`
and container recreation using a temporary test project without network access.
To test whether a host-backed `data/` bind filesystem passes both locking probes
after a Docker Desktop upgrade, run:

```sh
python3 scripts/stack.py compose run --rm --no-deps setup-storage check-filesystem /persistent-data
```

This creates and deletes temporary probe files without touching application
data. A nonzero exit means the bind filesystem is still unsuitable; a passing
probe is necessary before considering a layout change, not sufficient by itself
to migrate live state.

## Applying configuration changes

Edit `.env` or `config/network/mcp-allowlist.json`, then run `make down`
followed by `make up` so namespace owners and application containers recreate
together while preserving persistent data. Run `make build` after modifying
tracked implementation files.

Use the same full `make down` and `make up` sequence to recover from an
`agent-net`, `executor-net`, or `sidecar-egress-net` failure or an interrupted
deployment. Close
open `make chat` sessions before shutdown. If shutdown fails, correct the
error and repeat `make down`. Once shutdown completes, correct any startup
error, run `make up`, and reopen chat. Restarting only a namespace owner can
leave its application containers attached to an obsolete namespace (see
[failure behavior and shared-namespace restarts](architecture.md#failure-behavior-and-shared-namespace-restarts)).
Never add `--volumes` (`-v`) during recovery.

## Backup scope

Stop the stack before creating an archive so databases and their transaction
logs stay consistent. For an update, follow [Updates and Backups](../README.md#updates-and-backups).

```sh
make down
make backup
# Or write to a custom path outside the checkout:
make backup BACKUP_FILE=/path/to/private-hermes-backup.tar.gz
```

`make backup` creates a `0700` `backups/` directory (Git-ignored) and writes a
`0600` timestamped archive (`backups/<COMPOSE_PROJECT_NAME>-<UTC>.tar.gz`)
containing:

1. Root `.env`, `config/` (including `config/webapp/`, `config/teep/`, and
   `config/x402_treazury/`), and gitignored sidecar configuration
   (`sidecars/<name>/.env` and `sidecars/custom/`, when present).
2. The `data/executor/home/` and `data/executor/workspace/` directories (with
   numeric ownership and Linux POSIX ACLs preserved).
3. The seven core persistent named volumes prefixed by
   `<COMPOSE_PROJECT_NAME>_` (default `private-hermes_`): `hermes-data`,
   `x402_treazury-data`, `ssh-agent`, `ssh-executor`, `x402_treazury-auth`,
   `tor-data` (including `onion-service/` key files), and `tailscale-data`,
   plus any ordinary `local`-driver Compose named volumes (without
   `driver_opts` or custom non-`com.docker.compose.*` labels) whose engine name
   is `<COMPOSE_PROJECT_NAME>_<volume>` and whose `com.docker.compose.project`
   and `com.docker.compose.volume` labels match the active project and volume
   key (such as `anymd-cache`, `bibliotheque-data`, `signal-cli-data`, and
   custom sidecar named volumes).
   Project-labeled sidecar volumes using non-local drivers, `driver_opts`, or
   custom labels are skipped with a warning during `make backup`; unlabeled
   external volumes and custom names outside `<COMPOSE_PROJECT_NAME>_` are not
   discovered. Back those up separately.
4. `manifest.json` recording the UTC timestamp, `COMPOSE_PROJECT_NAME`, and Git
   commit hash so matching images and defaults can be rebuilt.

Keep archives outside `config/`, `sidecars/custom/`, executor directories, and
any host paths shared with the executor. Backup validates the archive before publishing it.
A backup taken right after an unrecovered `bibliotheque` crash during
extraction can include an in-flight document copy under `.ingest-tmp` inside
`bibliotheque-data` (swept on the next reindex start); archives remain `0600`.
Backup preserves symlinks to system interpreters in executor directories and
Hermes plugin environments. Unsupported entries such as named pipes stop backup.

Restore a stopped stack with `make restore` (selects the newest archive in
`backups/`) or `make restore BACKUP_FILE=/path/to/archive.tar.gz`. `make restore`
validates the archive and manifest before changing any live files or volumes,
prints the manifest summary, and asks for confirmation. Verify the engine and
target project. Restore replaces the included items in sequence. If it fails,
keep the stack stopped, correct the error, and retry with the same archive.

Restoring `config/` or sidecar configuration (`sidecars/*/.env` and
`sidecars/custom/`) requires Python's `tarfile` extraction filters, available
in Python 3.12 and newer and in patched releases of older versions.
On a fresh Docker checkout, run `make build` before `make restore`, then run
`make up`. For rootless Podman, select the engine before building or restoring.
The checkout defaults to Docker until you configure it.

```sh
CONTAINER_ENGINE=podman make build
CONTAINER_ENGINE=podman make restore BACKUP_FILE=/path/to/archive.tar.gz
CONTAINER_ENGINE=podman make up
```

An exported engine or project name takes precedence over the archived `.env`.
Keep the same overrides for subsequent commands. Restore stops before replacing
state if the restored settings would switch engines.

Back up the host sources listed in `CODE_EXECUTOR_BIND_MOUNTS` separately.
Preserve ownership, permissions, and access and default ACLs on those shares.
Copy archives off-machine so you can recover even if you lose the checkout.
On WSL, `chmod 0600` on archives written to Windows
NTFS paths under `/mnt/c/` depends on WSL's `metadata` mount option.

Protect all of these artifacts as secrets: `.env` holds provider API keys and
optional Tailscale keys, `tor-data` holds the onion identity private key,
`hermes-data` holds the MCP token and Hermes's own profile `.env`
(distinct from the root deployment `.env`), and `x402_treazury-data` stores
`wallet.key` alongside the encrypted wallet (the `wallet backup` command also
includes that key).

### Consistent backup and restore rules

- **Use `make down`, never `down -v`:** `make down` stops all profiles
  gracefully and preserves both bind directories and named volumes. Compose
  `down -v` permanently deletes all persistent named volumes (`hermes-data`,
  `x402_treazury-data`, `ssh-agent`, `ssh-executor`, `x402_treazury-auth`,
  `tor-data`, and `tailscale-data`).
- **Preserve the Compose project name:** Restarting with the same
  `COMPOSE_PROJECT_NAME` (default `private-hermes`) reattaches existing named
  volumes (`<COMPOSE_PROJECT_NAME>_<volume>`); changing `COMPOSE_PROJECT_NAME`
  on an initialized instance detaches it from its existing volumes and creates a
  separate volume set.
- **Runtime files:** `make backup` excludes the Tor socket volume
  (`tor-x402_treazury`), the derived `teep-auth` volume, the transient
  `library-drop` handoff volume, and the project lock file (`.operation.lock`).
- **Onion identity recovery:** Restore `onion-service/` in the `tor-data` named
  volume with UID 101 / GID 102 and its private permissions. After `make down`,
  `make onion-address` can rebuild a missing `hostname` and public key from an
  intact secret key (if only the public key is missing, `make onion-address`
  still prints the address and enabled Tor regenerates the public key on
  startup); a missing or damaged secret key requires restoring from backup. See
  [optional onion ingress](webapp.md#optional-onion-ingress).

`x402_treazury-data` also contains onboarding records and the catalog cache,
which record past preparation rather than live spendability or cache freshness.
See [x402_treazury integration](x402_treazury.md).

## External-content policy

`WEBAPP_EXTERNAL_CONTENT` accepts `tor_proxied` (default when unset), `ask`,
`off`, or `browser_native`. An explicitly empty or unknown value fails
validation, and the Hermes gateway refuses to start with a missing or invalid
setting. Hermes captures the variable before loading profile dotenv files so
profile edits cannot relax the deployment ceiling.

`make up` regenerates HAProxy configuration and recreates both Hermes and
HAProxy; a mode mismatch between them blocks startup. Reload open browser tabs
after changing modes. See
[external content policy](webapp.md#external-content-policy) for mode behavior
and [webapp qualification](webapp.md#qualification) for test coverage.

Remembered Tor-image origin grants are stored in
`webapp-image-consent.sqlite3` inside `hermes-data` (mode `0600`, not mounted in
the executor). Grants apply only to private image retrieval and are scoped to
the exact browser origin, shared across sessions for that origin, and preserved
across logout and restart until revoked. Backing up `hermes-data` includes this
file. Load-once approvals persist nothing, and policy and image responses use
`no-store` with no server-side image cache.

### Web Page Previews

By default, the Web UI uses a Content Security Policy and an internal Tor proxy
to retrieve supported external raster images. External audio, video, and
interactive web previews are blocked. This policy covers content rendered in the
Web UI; external links you click use your browser's normal connection.

To allow Hermes Agent to show you previews of web pages inside the agent Web UI,
set `WEBAPP_EXTERNAL_CONTENT=browser_native` in `.env`, run `make up`, reload
the webapp, and start a new conversation.

If IP address privacy is important to you, use this mode only with Tor Browser
or Brave Browser's Private Window with Tor. For remote access, choose
[Funnel](webapp.md#optional-public-funnel) or
[onion ingress](webapp.md#optional-onion-ingress); the stack does not detect or
verify browser Tor routing in `browser_native` content access mode.

See the [webapp content policy](webapp.md#external-content-policy) for modes
and limits.

## Adding other HTTP MCP servers

Use [local inference and HTTP MCP](#local-inference-and-http-mcp) for servers on
the host or LAN. To connect an HTTP MCP server deployed on the stack's internal
`mcp-access` network, add it to the separate internal allowlist:

1. Attach the server container only to `mcp-access`. Choose an unused static
   address from `<prefix>.84.4` through `<prefix>.84.254` (for example,
   `10.203.84.10`). The stack reserves `.1` for the engine, `.2` for
   `agent-net`, and `.3` for `sidecar-egress-net`.
2. Add its exact IP and port to `config/network/mcp-allowlist.json` (empty by
   default):

   ```json
   [{"ip": "10.203.84.10", "port": 8000}]
   ```

3. Register its URL under `mcp_servers` in Hermes's persisted configuration:

   ```yaml
   mcp_servers:
     custom_tools:
       url: http://10.203.84.10:8000/mcp
   ```

4. Recreate the namespace and Hermes with `make down` followed by `make up`.

If you change `NETWORK_PREFIX`, update static `<prefix>.84.x` addresses in
your server configuration, `config/network/mcp-allowlist.json`, and
`mcp_servers` before running `make up`. An allowlist entry outside the new
subnet blocks startup. A stale URL prevents Hermes from reaching the server.

Other ports on that MCP container stay blocked, and the executor gets no access.
HTTP streaming and SSE work directly without a forwarding proxy. Do not give an
internal MCP container a direct uplink, host mounts, or container-engine access
unless required; for a containerized MCP server or other sidecar that needs
outbound Internet access over Tor, see
[Tor-routed sidecars](#tor-routed-sidecars). The twelve `x402_treazury`
endpoints activate automatically after preparation and do not use this file.

### Tor-routed sidecars

To run a third-party sidecar container (such as an HTTP MCP server or API
bridge) that needs both outbound Tor egress and inbound access from Hermes,
attach it to the stack's dedicated `sidecar-egress-net` namespace.
`sidecar-egress-net` sits at `<prefix>.84.3` on `mcp-access` and routes public
TCP and DNS transparently through Tor while isolating sidecars from `hermes`,
`teep`, `x402_treazury`, `webapp-proxy`, `executor`, host, and LAN targets.

Both `agent-net` (`OUTPUT`) and `sidecar-egress-net` (`INPUT`) enforce
`config/network/mcp-allowlist.json`. When no entry targets `<prefix>.84.3`,
`sidecar-egress-net` drops all inbound connections. If you change
`NETWORK_PREFIX`, follow the
[static MCP address instructions](#adding-other-http-mcp-servers).

Ready-to-use opt-in overlays live under [sidecars/](../sidecars/README.md)
(`gitlab` on port `3002`, `anymd` on port `8080`, `bibliotheque` on port
`8601`, `library-curator` on port `8602`, and `signal` on port `8085`), and
untracked user-defined overlays live under `sidecars/custom/<name>/` (see
[Custom user sidecars](../sidecars/README.md#custom-user-sidecars) for the
overlay template and step-by-step setup). Both are managed with
`./scripts/sidecars.py <name|custom/<name>> <up|down|build|reindex|ls|link|logs|ps|config>`.
Each sidecar keeps its own gitignored `.env` (`0600`) inside its directory
(optional for `signal`), binds `${NETWORK_PREFIX:-10.203}.84.3`, and mounts
`./config/network/sidecar-resolv.conf` at `/etc/resolv.conf:ro`. Set
`ENABLED_SIDECARS` in root `.env` (using `<name>` for built-in sidecars or
`custom/<name>` for custom overlays) to build and start selected sidecars
automatically on `make up`. Listing active library sidecars (`anymd`,
`bibliotheque`, and `library-curator`) in `ENABLED_SIDECARS` is strongly
recommended so `make up` rebuilds images, updates mounts, and synchronizes
derived library paths together without state or path desync across updates.
`make down` automatically stops and removes all
managed sidecar containers in the project (tagged with
`private-hermes.sidecar=true`) while preserving named volumes. Overlays
launched directly via `scripts/stack.py compose` outside
`./scripts/sidecars.py` and `ENABLED_SIDECARS` remain unmanaged and must be
stopped and removed before `make down` or upgrading so they do not block
namespace removal or stay bound to a dead namespace (see
[failure behavior and shared-namespace restarts](architecture.md#failure-behavior-and-shared-namespace-restarts)).

`sidecars/bibliotheque/` builds pinned `dyiapanis/bibliotheque` commit
`c181e05ea8a18f6642355c5ffcc779161108aad5` with six build-time patches
(`0001-remote-embeddings.patch`, `0002-anymd-pdf-extractor.patch`,
`0003-path-prefix-filter-and-readonly.patch`, `0004-sqlite-vec-option.patch`,
`0005-mcp-reindex-trigger.patch`, and `0006-move-reuse.patch`) and copies the
pinned `anymd` binary for PDF extraction. All six patches are maintained as
general, upstream-aligned improvements rather than stack-specific migration
hooks. Runtime serving runs read-only (`BIBLIOTHEQUE_READ_ONLY=1`) with bearer
authentication (`BIBLIOTHEQUE_HTTP_TOKEN`), a read-only document mount, and a
named `bibliotheque-data` volume for SQLite WAL safety. Bulk indexing runs
automatically on startup and every `BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES`
minutes (default `60`; keeping this non-zero is recommended so startup and
periodic runs keep the index synchronized across library and stack updates,
while `0` disables scheduled reindexing and requires manual runs) or explicitly
via `./scripts/sidecars.py bibliotheque reindex /data/library`. Incremental
runs stage updates when the embedder stamp matches and publish atomically via
SQLite `backup()`. Moved files reuse existing content rows without
re-embedding, and renamed roots reuse them when the old root has no remaining
live indexed files and verified matches are at least as numerous as missing
files (handling hashed, unhashed, and mixed corpora with concurrent edits and
deletions), while new or modified files, incompatible extraction-mode renames,
changed label rows, and renamed media basenames are re-embedded and deleted or
relocated stale URIs are reaped. Pass `--full` to force a full rebuild
(required if a provider changes embedding dimensions or swaps weights behind
the same model name) or `--replace` if you intentionally want to clear a
populated corpus or drop previously indexed roots. Set
`BIBLIOTHEQUE_ALLOW_MCP_REINDEX=true` (default `false`) in
`sidecars/bibliotheque/.env` to also expose a `bibliotheque_reindex` MCP
trigger (accepting an optional validated `path_prefix` subdirectory inside
`/data/library`) that runs the same `.reindex.lock`-serialized staged
incremental reindex in the background without unlocking arbitrary `path` or
`root` arguments. Set `BIBLIOTHEQUE_SKIP_FAILED_FILES=true` (default `false`) in
`sidecars/bibliotheque/.env` (or pass `--skip-failed-files` to `reindex.py`) to
publish updates when per-file `read_error` or `timeout` skips occur (preserving
previously indexed rows on incremental runs; `--full`, `--replace`, and
stamp-change rebuilds omit skipped files and drop their prior rows; systemic
errors still abort publication). Note that the configured
embedding endpoint receives extracted document text, filenames, parent
directory names, and search queries. Drop each patch as upstream `bibliotheque`
adds equivalent support; once all six land upstream, operators can either keep
the unpatched HTTP sidecar for stronger credential isolation or converge on the
upstream in-gateway Hermes plugin (using
`HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS` or the internal `inference` Teep
endpoint).

**Isolation boundaries and limits:**

- **Tor egress and host or LAN grants:** Public TCP and DNS route through
  Tor's transparent proxy (`TransPort` and `DNSPort`) with a separate GRE client
  address (`10.204.82.2`), giving Tor circuit separation from `agent-net` and
  `executor-net`. Private, host, link-local, connected-network, non-loopback
  IPv6, and unsupported UDP targets are dropped by default. `HERMES_INTEGRATIONS_*`
  grants apply only to `agent-net` and never reach `sidecar-egress-net`. To
  allow sidecars on `sidecar-egress-net` to reach exact host TCP ports (via
  `host.docker.internal`) or literal RFC1918 LAN endpoints, set the separate
  `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS` and
  `SIDECAR_INTEGRATIONS_LAN_ENDPOINTS` settings in `.env` (default `none`) and
  recreate the stack with `make down` followed by `make up`. Sidecar grants
  apply only to `sidecar-egress-net` (never `agent-net` or `executor-net`),
  apply to all sidecars sharing `sidecar-egress-net`, and follow the same engine
  rules as Hermes grants (on Docker Desktop, `host.docker.internal` reaches
  host loopback including `TEEP_HOST_PORT`; on rootless Podman and native Linux
  Docker, loopback-only host listeners are not reachable through the engine
  host alias, and Linux Docker closes LAN grants outside Docker Desktop).
- **Internal service isolation:** `sidecar-egress-net` has no direct bridge path
  to `teep`, `webapp-proxy`, `x402_treazury`, `executor`, or other containers on
  `mcp-access` (reaching Teep's host-loopback port on Docker Desktop requires an
  explicit `SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS` grant), and cannot initiate
  outbound connections to `agent-net`. Only
  `agent-net` (`<prefix>.84.2`) can initiate connections to `<prefix>.84.3` on
  allowlisted ports. Each sidecar keeps its own filesystem, process namespace,
  and `env_file`, so neither Hermes nor the executor can read its credentials
  directly. `scripts/sidecars.py` rejects core named-volume mounts for all
  sidecars except the explicit `library-drop` handoff volume shared between
  `executor` and the built-in `library-curator` sidecar (`library-drop` is a
  reserved core volume name excluded from `make backup` and `make restore`
  alongside `teep-auth` and `tor-x402_treazury`; if an existing deployment had
  a custom sidecar volume named `library-drop`, rename it before taking a
  pre-upgrade backup and upgrading, or restore an archive containing it on the
  prior release first).
- **Multiple sidecars on `sidecar-egress-net`:** Sidecars attached to
  `sidecar-egress-net` share loopback (`127.0.0.1`), port space on
  `<prefix>.84.3`, and the same Tor `TransPort` with one another, including
  ports not listed in `config/network/mcp-allowlist.json`. Give each sidecar a
  distinct port, and enforce server authentication when mutually untrusted
  sidecars share `sidecar-egress-net`.
- **Managed startup and user-owned sidecar data:** Sidecars listed in
  `ENABLED_SIDECARS` are built and started automatically by `make up` (after
  `sidecar-egress-net` is healthy and before `hermes`), and `make down`
  gracefully stops and removes all managed sidecar containers in the project
  (including those started manually with `./scripts/sidecars.py`) while
  preserving named volumes. `make backup` and `make restore` automatically
  include gitignored sidecar configuration (`sidecars/<name>/.env` and
  `sidecars/custom/`) and supported project-labeled sidecar named volumes
  (`anymd-cache`, `bibliotheque-data`, `signal-cli-data`, and compatible custom
  sidecar named volumes); see [Backup scope](#backup-scope) for exact discovery
  criteria and exclusions. Host document trees (`ANYMD_DOCS_DIR`,
  `BIBLIOTHEQUE_DOCS_DIR`, `CURATOR_DOCS_DIR`) and any unsupported sidecar
  volumes remain operator-owned and must be backed up separately from
  `make backup`.

### Public OAuth HTTP MCP servers

Public HTTPS MCP servers route outbound through Tor without any allowlist
entries or published callback ports. An OAuth loopback callback is a browser
redirect rather than an inbound connection from the provider, so Tor egress
isolation stays intact.

Providers that support dynamic client registration can authenticate through the
WebApp's MCP settings. Providers that require a pre-registered `client_id` and
a fixed loopback `redirect_port` cannot finish inside the WebApp because Hermes
binds that loopback port inside its isolated container rather than using the
WebApp callback route. Complete those logins from the host terminal with the
CLI paste fallback instead:

1. Write the server stanza to `config.yaml` with `hermes-config` (which runs as
   UID/GID `10000:10000` with no network access):

   ```sh
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set mcp_servers.<name>.url 'https://example.com/mcp'
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set mcp_servers.<name>.auth oauth
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set mcp_servers.<name>.oauth.client_id '<client-id>'
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set mcp_servers.<name>.oauth.redirect_port 9384
   python3 scripts/stack.py compose run --rm --no-deps hermes-config set mcp_servers.<name>.oauth.redirect_host localhost
   ```

   Omit `redirect_host` when the provider registered `127.0.0.1` instead of
   `localhost`, and add `mcp_servers.<name>.oauth.client_secret` only if the
   provider requires a client secret. For a named profile, pass
   `-e HERMES_HOME=/opt/data/profiles/<profile>` right after `--no-deps`.

2. With the stack running (`make up`), run `hermes mcp login` interactively as
   UID/GID `10000:10000` so the saved OAuth tokens keep agent ownership:

   ```sh
   python3 scripts/stack.py compose exec --user 10000:10000 hermes \
     /opt/hermes/.venv/bin/hermes mcp login <name>
   ```

   For a named profile, pass `-e HERMES_HOME=/opt/data/profiles/<profile>`
   after `--user 10000:10000`.

3. Open the printed authorization URL in your browser and approve access. The
   browser redirects to `http://<redirect_host>:<redirect_port>/callback?code=...&state=...`
   and shows a connection error because port `<redirect_port>` is not published
   from the container.
4. Copy the full redirect URL (or just `?code=...&state=...`) from the browser
   address bar and paste it into the `hermes mcp login` prompt. Hermes exchanges
   the authorization code over Tor and saves the tokens under `/opt/data`.
5. Restart the stack (`make down` followed by `make up`) or reconnect the MCP
   server so the running gateway loads the saved tokens. You can verify the
   connection and tool list with:

   ```sh
   python3 scripts/stack.py compose exec --user 10000:10000 hermes \
     /opt/hermes/.venv/bin/hermes mcp test <name>
   ```

   For a named profile, pass `-e HERMES_HOME=/opt/data/profiles/<profile>`
   after `--user 10000:10000`.

Opening the authorization URL in a standard host browser connects directly to
the provider outside the stack's Tor gateway; use Tor Browser if you also want
the interactive approval step over Tor. Outbound discovery, token exchange, and
MCP calls from Hermes still route through Tor, so providers whose edge rules
block Tor exit nodes can fail during login or tool calls.

## Messaging connectors and named profiles

Hermes bundles messaging platform adapters (such as Telegram, Discord, Slack,
Matrix, Signal, and SimpleX) that run inside the `hermes` gateway container.

### Messaging connectors

- **Direct outbound connectors:** Platforms that connect directly outbound from
  Hermes to remote servers (such as Telegram long-polling, Discord Gateway
  WebSockets, Slack Socket Mode, and Matrix sync) route over the transparent
  Tor gateway with no ingress changes.
- **Daemon-backed connectors:** Adapters that talk to a separate local daemon
  (such as Signal via `signal-cli` or SimpleX via `simplex-chat`) are not
  bundled with their external daemons. When you run those daemons on the
  container engine host or LAN, allowlist their endpoints with the
  [local integration settings](#local-inference-and-http-mcp). Alternatively,
  you can run `signal-cli` as a Tor-routed sidecar using
  [sidecars/README.md](../sidecars/README.md) (see
  [Tor-routed sidecars](#tor-routed-sidecars)).
  Use `signal-cli` 0.14.2 or newer for native Signal voice notes. With TTS
  configured, `/voice on` sends spoken replies as voice notes. Regular audio
  files remain attachments. Hermes sends the audio inline, so the daemon
  needs no access to the Hermes filesystem.
- **Inbound webhook and TCP callback connectors:** Platforms that require
  inbound TCP connections or HTTP callbacks (such as BlueBubbles, WhatsApp
  Cloud, Twilio SMS, or LINE) are not currently exposed because `agent-net`
  accepts inbound connections only from HAProxy to the authenticated WebApp.
  Planned support for allowlisting host-loopback TCP ingress ports for local
  integrations (such as BlueBubbles on the container engine host) is tracked in
  [host-only TCP ingress](plans/host-tcp-ingress.md). Remote public webhook
  callbacks remain outside that plan's scope.

#### Matrix end-to-end encryption (E2EE)

The pinned Hermes image includes `libolm` and `mautrix[encryption]`, so Matrix
E2EE works without extra installs. Give Hermes its own dedicated Matrix device
when enabling E2EE:

- **Do not reuse an active Element session's `MATRIX_ACCESS_TOKEN`:** Copying
  the access token from Element Web (**Help & About -> Access Token**) shares
  Element's `device_id` with Hermes while both clients keep separate Olm and
  Megolm crypto stores, causing key conflicts and decryption failures.
- **Dedicated access token (recommended):** Mint a standalone device and access
  token exclusively for Hermes with a one-time `POST /_matrix/client/v3/login`
  request:

  ```bash
  curl -sS -X POST "https://<your-homeserver>/_matrix/client/v3/login" \
    -H "Content-Type: application/json" \
    -d '{
      "type": "m.login.password",
      "identifier": {"type": "m.id.user", "user": "@you:example.org"},
      "password": "<your-password>",
      "initial_device_display_name": "Hermes Agent"
    }'
  ```

  Store the returned `access_token` in `MATRIX_ACCESS_TOKEN` (optionally also
  setting `MATRIX_DEVICE_ID` to the returned `device_id`, though Hermes
  resolves it via `whoami()`) and leave `MATRIX_PASSWORD` unset. On restart,
  Hermes reuses the same device without calling `/login`, your Matrix password
  does not remain in Hermes's configuration, and standalone sends such as cron
  delivery work because they require `MATRIX_ACCESS_TOKEN`.
- **Password login with a fixed `MATRIX_DEVICE_ID`:** Sign in with
  `MATRIX_USER_ID`, `MATRIX_PASSWORD`, and a fixed `MATRIX_DEVICE_ID` (such as
  `HERMES_AGENT`), leaving `MATRIX_ACCESS_TOKEN` empty. Passing a fixed
  `MATRIX_DEVICE_ID` tells the homeserver to reuse that device on each restart
  so Hermes keeps its local Olm crypto store; omitting `MATRIX_DEVICE_ID` with
  password login causes the homeserver to create a new `Hermes Agent` device on
  every restart and resets the local crypto store each time. With password
  login, your password stays in Hermes's configuration, each restart re-runs
  `/login` to issue a fresh token for that device, and standalone sends such as
  cron delivery remain unavailable without `MATRIX_ACCESS_TOKEN`.
- **Matrix settings** accept `off`, `optional`, or `required` for
  `MATRIX_E2EE_MODE` and `auto`, `room`, or `thread` for `MATRIX_SESSION_SCOPE`.
  The dashboard and the adapter reject unknown values. Correct the named
  setting in the affected profile if the adapter cannot start. Leaving
  `MATRIX_E2EE_MODE` unset preserves the legacy `MATRIX_ENCRYPTION` setting.
- **Enabling and switching devices:** Set `MATRIX_E2EE_MODE=required` (and
  `MATRIX_RECOVERY_KEY` so Hermes self-signs its device under cross-signing) in
  the profile's `.env` or under **Channels -> Matrix -> Advanced** (see
  [per-profile Hermes environment variables](#per-profile-hermes-environment-variables)).
  When switching to a new device or away from a shared Element session token,
  sign out any old orphan `Hermes Agent` devices in Element (**Settings ->
  Sessions**), remove that profile's old `platforms/matrix/store/crypto.db*`
  before restarting if you previously shared Element's token, and run
  `/discardsession` in existing Element rooms so Element starts a fresh Megolm
  session with the bot's device.

#### Suppressing shutdown and startup notifications

By default, Hermes sends a shutdown notice to each connector's configured home
channel when the gateway stops and a back-online notice when the gateway starts
again. To suppress these notices for a connector, set
`platforms.<platform>.gateway_restart_notification` to `false` in the profile's
`config.yaml` (replacing `<platform>` with the connector name, such as `matrix`,
`telegram`, `discord`, `slack`, `signal`, or `simplex`):

```sh
# Default profile (/opt/data/config.yaml)
python3 scripts/stack.py compose run --rm --no-deps hermes-config set platforms.<platform>.gateway_restart_notification false

# Named profile (/opt/data/profiles/<name>/config.yaml)
python3 scripts/stack.py compose run --rm --no-deps -e HERMES_HOME=/opt/data/profiles/<name> hermes-config set platforms.<platform>.gateway_restart_notification false
```

To restore the default behavior, run the same command with `true`.

`gateway_restart_notification` is configured per platform (there is no global
toggle or environment variable) and also suppresses shutdown notices for active
chats, interrupted cron jobs, and in-chat `/restart` completion on that
platform. Restart the stack (`make down` followed by `make up`) for the running
gateway to load the updated setting; the shutdown during that first restart
still uses the previously loaded value.

### Named profiles on the multiplexed gateway

The `hermes` service runs `hermes gateway run`, which multiplexes the default
profile and named profiles under `/opt/data/profiles/<name>/` in one gateway
process (`gateway.multiplex_profiles: true` by default in upstream Hermes).
Each named profile keeps its own `config.yaml`, `.env`, `SOUL.md`, `state.db`,
memories, skills, and cron jobs, and can use its own messaging bot token and
user allowlist.

Private Hermes applies these deployment rules and limits across named profiles:

- **Managed policy applies container-wide:** `/etc/hermes/config.yaml` and
  `/etc/hermes/.env` apply to every profile, so all profiles inherit SSH
  executor routing, `ssh_workspace_roots`, `bot_desktop.executor_only: true`,
  `cron.ssh_scripts_base: /workspace/cron`, managed `tools.disabled`
  restrictions, sandboxed browser settings, and cleared proxy environment
  variables. A named profile cannot override `terminal.backend` back to
  `local`.
- **Default-profile-only provisioning:** Offline setup writes and updates
  `providers.teep.base_url` (`http://<NETWORK_PREFIX>.83.3:8337/v1`) and
  `providers.teep.api_key` (from `config/teep/api_key`) only in the default
  profile (`/opt/data/config.yaml`). Copy the `providers.teep` block into a
  named profile's `config.yaml` if it was not inherited at creation time and
  the profile uses Teep. Update the address manually if you change
  `NETWORK_PREFIX`. See [Changing the local Teep key](#changing-the-local-teep-key)
  for upgrades and rotation.
- **`x402_treazury` stays on the default profile:** Offline setup writes
  `x402_treazury` MCP server entries and `X402_TREAZURY_MCP_TOKEN` only to the
  default profile. Creating a named profile without `--clone` omits the
  `mcp_servers` entries, and passing `--no-credentials` also keeps
  `X402_TREAZURY_MCP_TOKEN` out of the new profile's `.env`.
- **Restricting executor tools per profile:** To stop a named profile from
  calling the shared SSH executor, disable executor-backed toolsets under
  `agent.disabled_toolsets` in that profile's `config.yaml` (for example,
  `terminal`, `code_execution`, `file`, `browser`, and `computer_use`).
- **Isolation limits:** All profiles in one instance share UID `10000`, the
  `hermes-data` volume, and the same executor container, so named profiles are
  an operational boundary rather than a hard security boundary. For hard
  multi-user isolation, run separate instances (see
  [Running multiple instances](#running-multiple-instances)).

### Per-profile Hermes environment variables

Hermes reads integration credentials and behavior flags (such as Matrix E2EE or
session settings) from each profile's `.env` inside `hermes-data`:
`/opt/data/.env` for the default profile and `/opt/data/profiles/<name>/.env`
for a named profile. Do not place Hermes profile variables in the repository
root `.env`; Compose never loads the root `.env` into `hermes`.

Configure profile variables through any of these paths, all of which write to
the same per-profile `.env` file so UI and CLI edits stay in sync:

- **WebApp Channels UI:** Configure platform credentials and advanced options
  per profile under **Channels**.
- **Offline `hermes-config set`:** Any bare `UPPER_SNAKE` key routes directly to
  that profile's `.env`, including custom or unlisted Hermes environment
  variables:

  ```sh
  # Default profile (/opt/data/.env)
  python3 scripts/stack.py compose run --rm --no-deps hermes-config set MATRIX_E2EE_MODE required

  # Named profile (/opt/data/profiles/<name>/.env)
  python3 scripts/stack.py compose run --rm --no-deps -e HERMES_HOME=/opt/data/profiles/<name> hermes-config set MATRIX_E2EE_MODE required
  ```

- **Agent terminal (running stack):** When `WEBAPP_TERMINAL_ENVIRONMENT=agent`
  (see [WebApp terminal environment](#webapp-terminal-environment)), open the
  WebApp **Agent** terminal or use `!` in `make chat` to run
  `hermes config set <KEY> <VALUE>` (or `hermes -p <name> config set <KEY> <VALUE>`),
  or edit `/opt/data/.env` or `/opt/data/profiles/<name>/.env` directly.

Restart the gateway (or run `make down` followed by `make up`) for updated
connector variables to take effect. Managed container policy in
`/etc/hermes/.env` (such as cleared proxy variables) still overrides profile
`.env` values.

## Running multiple instances

You can run two or more Private Hermes instances concurrently on the same host
by using a separate repository checkout for each instance. Separate checkouts
keep `.env`, `config/`, `data/`, and Git revisions isolated so instances can
upgrade independently or run different commits without overwriting each other's
images.

Before running `make up` in a new checkout, run `make init` and set distinct
values in `.env` for:

- `COMPOSE_PROJECT_NAME` (default `private-hermes`): isolates containers,
  networks, named volumes, and `<project>-*:local` image tags.
- `NETWORK_PREFIX` (default `10.203`): two-octet RFC1918 IPv4 prefix
  (`10.<0-255>` except `10.204`, `172.<16-31>`, or `192.168`) for the instance's
  [internal bridge subnets](#reserved-network-addresses).
- `WEBAPP_PORT` (default `9120`): host loopback port for the local WebApp.
- `TEEP_HOST_PORT` (default `8337`): host loopback port for Teep when enabled.
- `TAILSCALE_HOSTNAME` (default `private-hermes`) and `TAILSCALE_FUNNEL_HOST`:
  distinct, matching node name and tailnet FQDN when Tailscale Funnel is
  enabled.

Choose `COMPOSE_PROJECT_NAME` before the first `make up` and do not rename it
on an initialized instance: all seven persistent named volumes
(`<COMPOSE_PROJECT_NAME>_<volume>`) are scoped to the project name.

For lighter-weight separation among trusted contacts (such as separate
messaging bots without separate checkouts), one instance can serve multiple
named profiles through Hermes's multiplexed gateway (see
[Named profiles on the multiplexed gateway](#named-profiles-on-the-multiplexed-gateway)).

## WebApp terminal environment

`WEBAPP_TERMINAL_ENVIRONMENT` controls the WebApp terminal and `!command` in
`make chat`. It defaults to `code` when unset.

- **`code`:** Uses a `runner` bash shell in the SSH executor.
- **`agent`:** Opens a shell inside the Hermes container with administrative
  access to `/opt/data` (for example, to run `hermes config set` or edit
  [per-profile Hermes environment variables](#per-profile-hermes-environment-variables)).

Empty or unknown values fail serving validation while leaving inspection,
backup, repair, and shutdown available. After editing `.env`, run `make up`,
reload browser tabs, and reopen `make chat`. Switching modes recreates Hermes,
preserves credentials and executor files, and clears local terminal tabs,
saved working directories, and scrollback from the previous mode. Saved gateway
tabs survive. Running processes stay in their original environment.

The WebApp Code terminal starts at `/workspace` and validates requested
directories inside the executor. Selecting a file opens its parent directory.
The WebApp rejects missing or inaccessible paths, control characters, and
invalid UTF-8. It passes spaces, Unicode, and shell metacharacters as path data.
On SSH errors, fix the executor or SSH keys and open a fresh terminal without
regenerating keys unnecessarily. Upgrading from the pre-v0.23.3 wrapper also
clears previously saved local terminal tabs (saved gateway tabs and executor
files survive).

The profile's `terminal.cwd` setting can choose the starting directory for
executor tools within the applied roots. Agent chat shells use the profile's
Hermes directory. Durable Hermes files live under `/opt/data`. See
[terminal environment](webapp.md#terminal-environment).
