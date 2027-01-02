# Updates, plugins, and privacy defaults

Private Hermes pins Hermes, Tor, HAProxy, and Tailscale by container image
digest, and pins Teep and `x402_treazury` by Git commit. Operator settings in
`.env` do not choose component versions. User plugins use Hermes's own plugin
manager and persist inside `hermes-data`.

## Check plugin and skill updates

With the stack running:

```sh
make check-updates
make check-updates PROFILE=<name>
python3 scripts/check-updates.py -p <name>
```

`make check-updates` runs `hermes plugins check-updates` and
`hermes skills check` as UID/GID `10000` inside Hermes's Tor-routed namespace.
It checks for updates without applying plugin or skill updates; Hermes may
still run its normal startup migrations and refresh check and catalog cache
metadata inside `hermes-data` as UID/GID `10000`. Pass `PROFILE=<name>` (or
`-p <name>`, `--profile <name>`, or `--profile=<name>`, using `default` when a
sticky active profile is set) to target a specific profile.

- **Scope:** `skills check` checks hub-installed skills recorded in
  `.hub/lock.json` only (not bundled skills checked with `make skills-diff`,
  local user-authored skills, or trusted project skills). When no hub skills
  are installed, `skills check` makes no network requests.
- **Inspect table output, not exit code alone:** Upstream
  `plugins check-updates` and `skills check` exit `0` even when rows report
  `unknown`, `unavailable`, `needs fixing`, `revoked`, or `orphaned`. During a
  Tor outage, catalog-backed plugins fall back to cached or packaged pins and
  can still report `up to date`. Non-catalog Git plugins pinned with `--ref`
  also report `up to date` without comparing upstream, and non-catalog
  subdirectory installs (which omit `.git`) report `unknown` with a
  provenance-drift warning.
- **Apply updates explicitly:** `make up` does not update user plugin code or
  hub skills, and `plugins.auto_apply` is disabled by default. Apply updates
  from the host shell with
  `python3 scripts/plugins.py [-p <name>] update [NAME]` and
  `python3 scripts/skills.py [-p <name>] update [NAME]`, or use the WebApp
  **Plugins** and **Skills** pages.

## Check pinned stack versions (maintainer check)

To compare the repository's Dockerfile image digests and Git source pins
against upstream without modifying any pins, run the developer target while the
stack is running:

```sh
make check-pins
python3 scripts/check-pins.py --json
```

The pin checker runs as UID/GID `10000` inside Hermes's Tor-routed namespace
and makes anonymous `GET` requests to Docker Hub and GitHub without using
provider keys or stored registry credentials (public pull tokens stay in
memory). For each pinned component, it reports:

- **`matches`:** The published manifest or commit matches the repository pin
  (including a pinned platform manifest inside a multi-platform index).
- **`different`:** The upstream image channel or default source branch differs
  from the pin. This signals a change to review, not proof of a newer or
  compatible release.
- **`error`:** Metadata could not be fetched (for example, anonymous rate
  limiting). The command exits nonzero rather than reporting the pin as current.

Hermes and Tor track `latest`, the desktop executor tracks `desktop` (following
`hermes-sandbox`), Tailscale tracks `stable`, and HAProxy tracks its pinned
release channel. Unpinned build-base tags are listed separately. The pin
checker modifies no pins, installs no packages, and pulls no image layers.

## Apply stack updates

Review repository pin updates and upstream release notes. Follow
[Updates and Backups](../README.md#updates-and-backups) for the update
commands. Check these steps before you start.

- **Before `make down`:** If your checkout uses Hermes v0.23.1 and Bot Desktop
  is running, stop Bot Desktop from each profile's WebApp screen pane
  before shutting down so the old image clears its desktop owner record. If an
  upgrade left a desktop stuck, return to that checkout only with its intact
  pre-upgrade state, including `data/executor/home/` and `hermes-data`. Stop
  the desktop there and retry the upgrade. If storage migration has started
  and you lack a pre-upgrade copy, keep the stack stopped and avoid reverting
  to a checkout that expects the old directories.
- **Before `make up`:** If your scheduled scripts run inside Hermes,
  [copy them to the executor](#move-scheduled-scripts-to-the-executor).
- **Automatic builds:** `make up` runs cached builds for enabled services and
  `x402_treazury` before setup or container changes; `make x402_treazury-prepare`
  also runs a cached treasury build first. Running `make build` ahead of
  `make down` builds all images (including optional Funnel) while the stack
  stays up. Build failures abort before runtime state changes. Builds may need
  host Internet access and never search for newer commits or force base pulls.
- **State preservation:** `make down` waits for graceful treasury shutdown and
  preserves named volumes, bind directories, and any opt-in
  `config/x402_treazury/research_desk.toml`. `make up` reruns offline setup,
  reconnects a prepared treasury, and prints an advisory notice at the end of
  startup if an opt-in local research policy differs from updated packaged
  defaults (see [editing research configuration](x402_treazury.md#edit-the-research-configuration)).
  Invalid treasury policy blocks research activation without discarding
  preparation history.
- **In-place Hermes updates:** The official Hermes image disables in-place core
  updates, so its built-in core version check reports an unsupported install.
  Update the stack with `git pull` and `make up` per
  [Updates and Backups](../README.md#updates-and-backups), or run
  `make check-pins` to compare the repository's Dockerfile pins against
  upstream.

### Move scheduled scripts to the executor

When upgrading from a Private Hermes build that runs cron scripts inside
Hermes to one that runs them over SSH, keep the job records, run history, and
original profile scripts.

Before starting the upgraded gateway, copy any script that is due to the
matching profile's `data/executor/workspace/cron/<profile>/scripts/` directory.
Use `default` for the default profile or the profile's saved name. Copy its
supporting files and give `runner` access as described in
[shared project filesystem permissions](configuration.md#shared-project-filesystem-permissions).
For example, a default profile job saved as `check.sh` looks for
`/workspace/cron/default/scripts/check.sh` in the executor.

Check saved pre-run and monitor paths, explicit workdirs, and Python
interpreters. A relative script name uses the new directory. Absolute script
paths must resolve inside it, and `~/` means the executor user's home. Pause
jobs with old Hermes paths before the upgrade. After startup, use the owning
profile's cron editor to select the copied script by relative name and set an
executor Python interpreter if required. The job's explicit workdir must be
an applied directory in the executor.

Run `hermes cron doctor` from the Hermes administration shell to see the
expected script location and interpreter errors. A failed one-shot can consume
its scheduled occurrence. Check its run history before scheduling another.

## Manage skills

With the stack running, you can browse, install, toggle, and remove Hermes
skills either through the WebApp or from the host shell. Both paths run inside
Hermes over Tor and share persistent profile storage in `hermes-data`.

### Toggle and install from the WebApp

Use the WebApp **Skills** page to inspect or toggle installed skills. When
`WEBAPP_EXTERNAL_CONTENT` is not `off` (see
[external content policy](webapp.md#external-content-policy)), use the WebApp
**Market** to browse and install hub skills (`tor_proxied` and `ask` fetch
catalog metadata through Hermes over Tor).

### Toggle and manage from the host shell

As a terminal alternative to the WebApp, run commands from the host shell:

```sh
make skills                                             # Open the interactive skill toggle menu
make skills PROFILE=<name>                              # Open the skill toggle menu for a named profile
python3 scripts/skills.py list                          # List installed skills
python3 scripts/skills.py -p <name> list --enabled-only # List enabled skills for a named profile
python3 scripts/skills.py install OWNER/REPO/PATH       # Install a skill directory from GitHub
python3 scripts/skills.py uninstall SKILL_NAME          # Remove a hub-installed skill
python3 scripts/skills.py --help                        # Show all native hermes skills subcommands
```

`make skills` runs `hermes skills config` to open Hermes's interactive skill
enable and disable menu in a terminal (changes apply to new sessions or after
`/reset`). `python3 scripts/skills.py` runs `hermes skills` subcommands as
UID/GID `10000` inside Hermes's Tor namespace while preserving interactive scan
and confirmation prompts without adding `--yes` or `--force`. Passing no
arguments to `python3 scripts/skills.py` prints Hermes's usage line rather than
opening the toggle menu; use `make skills` or `python3 scripts/skills.py config`
to toggle skills interactively.

Pass `PROFILE=<name>` to `make skills`, or pass a leading `-p <name>`,
`--profile <name>`, or `--profile=<name>` before the subcommand on
`python3 scripts/skills.py`, to target a specific profile (including `default`
when a sticky active profile is set). Note that `snapshot` file paths and
`publish` paths operate inside the `hermes` container filesystem rather than on
the host (except `snapshot export -`, which writes JSON to stdout).

### Install multi-file skill repositories and project skills

Hermes does not run `git clone` during `hermes skills install`; choose the
source format that matches the repository layout:

- **GitHub repositories:** Pass the shorthand identifier
  `OWNER/REPO/path/to/skill` (or `OWNER/REPO/<skill-name>`). For a single-skill
  repository whose `SKILL.md` sits at the repository root, pass `OWNER/REPO/`
  (with a trailing slash) or `OWNER/REPO/<skill-name>`. Hermes downloads the
  skill directory from the repository's default branch at one resolved tree
  revision over Tor via the GitHub API and `raw.githubusercontent.com`,
  skipping dotfiles and symlinks (and rejecting bundles whose linked files are
  symlinks). If the GitHub tree API is unavailable or truncated, Hermes falls
  back to unpinned, link-only fetching, and if an individual support-file
  download fails, Hermes logs a warning and installs a partial bundle (clearing
  the recorded revision so a later update check can retry); inspect the install
  output when a skill relies on bundled scripts. Full
  `https://github.com/OWNER/REPO` URLs route to the direct URL adapter instead
  of GitHub and fail.
- **Direct Markdown URLs:** Pass a raw Markdown URL such as
  `https://raw.githubusercontent.com/.../SKILL.md` (not a GitHub `/blob/...`
  HTML page). Hermes downloads `SKILL.md` and explicitly linked files under
  `references/`, `templates/`, `scripts/`, `assets/`, `examples/`, or
  same-directory `./FILE` paths on the same host, without enumerating
  unreferenced files.
- **SSH executor sync and limits:** Profile skills live in `hermes-data`
  (`/opt/data/skills/` or `/opt/data/profiles/<name>/skills/`). With
  `terminal.ssh_sync_files` enabled (the default), Hermes syncs regular
  non-symlink files one-way to `~/.hermes/skills/` on the SSH executor,
  excluding `.git`, `.hub`, `.venv`, `node_modules`, `__pycache__`, and similar
  dependency or cache directories. Edits made under `~/.hermes/skills/` on the
  executor do not sync back, and skill scripts run on the executor without the
  `hermes` CLI, `HERMES_HOME`, or provider keys, using only packages installed
  in the executor. If `terminal.ssh_sync_files` is disabled, profile skill files
  do not sync and inline skill shell commands for profile skills are refused.
- **Trusted project skills in the executor:** For repositories that need a full
  Git checkout, symlinks, local dependencies, or large file trees, clone the
  repository inside an applied executor workspace and trust it using its
  absolute executor path (such as `/workspace/<repo>` or `/mnt/projects/<repo>`,
  never a host path):

  ```sh
  python3 scripts/skills.py trust /workspace/<repo>
  python3 scripts/skills.py untrust /workspace/<repo>
  ```

  `trust` requires the `executor` container to be running and verifies the path
  against applied workspace grants (canonicalizing to the Git worktree root).
  `untrust` works without SSH and matches the stored canonical path. Keep large
  file trees, symlinks, and local dependencies in the surrounding repository
  checkout rather than inside `.hermes/skills/<skill>/` or
  `.agents/skills/<skill>/`: Hermes snapshots each discovered skill directory
  for security scanning (skipping symlinks and skipping or rejecting skill
  directories over 50 entries, 256 KB per file, or 5 MB total). Trusted project
  skills load only in sessions using that checkout and cannot request profile
  environment variables, credential files, or packages.

## Inspect and reset bundled skills

Hermes automatically syncs bundled skills from `/opt/hermes/skills/` in the
packaged image into `hermes-data` (`/opt/data/skills/`) on container startup,
tracking each skill's synced directory hash in
`/opt/data/skills/.bundled_manifest`. If any file inside a bundled skill is
edited locally (by you, the agent, or Hermes's built-in curator), Hermes marks
that skill as user-modified and skips updating the entire skill directory on
future upgrades, including bundled helper scripts.

Use `make skills-diff` and `make skills-reset` to inspect those differences and
restore modified bundled skills to the packaged image versions. Both commands
run offline as UID/GID `10000` in the networkless `hermes-config` service (so
they work whether the stack is running or stopped) and never touch user-authored
local skills, hub-installed skills, or curator-pruned skills:

```sh
make skills-diff                                # Show diffs for all modified bundled skills
make skills-diff SKILL=grounded-citations       # Diff one bundled skill against the image
make skills-reset                               # Prompt and reset all modified bundled skills
make skills-reset SKILL=grounded-citations      # Reset one bundled skill to packaged defaults
```

Pass `PROFILE=<name>` to target a named profile instead of the default profile,
and pass `YES=1` to skip the interactive confirmation prompt on bulk
`make skills-reset`. `make skills-reset` overwrites modified bundled skills
with the packaged versions; inspect changes with `make skills-diff` first, and
run `make backup` while the stack is stopped if you want a restorable backup.

### Keep a subset of modified skills (per-skill commands)

To keep some local or curator skill edits and restore only a chosen subset, run
`make skills-reset SKILL=<name>` (with optional `PROFILE=<name>`) for each
bundled skill you want to restore. It works whether the stack is running or
stopped, verifies manifest ownership, refuses to overwrite hub-owned,
external-directory, curator-pruned, and opted-out skills, and attempts to
restore the original directory if copying fails.

To inspect modified bundled skills directly against the running stack:

```sh
# List bundled skills currently marked user-modified
python3 scripts/skills.py list-modified

# Diff one skill against the packaged image version
python3 scripts/skills.py diff <skill>
```

For a named profile, pass `-p <profile>` before the subcommand on
`python3 scripts/skills.py` (using `-p default` if a sticky active profile is
set). Avoid native `python3 scripts/skills.py reset <skill>` in favor of
`make skills-reset SKILL=<name>`: without `--restore`, upstream `reset` removes
the `.bundled_manifest` entry and runs `sync_skills()`, which can reinstall
missing bundled skills while leaving a modified local copy untracked (causing
`make skills-reset` to refuse to overwrite it later); with `--restore`,
upstream deletes the local copy before calling `sync_skills()` without rollback
or opt-out checks, which can delete a non-essential skill without restoring it
on a profile opted out of bundled skills.

## Manage persistent user plugins

With the stack running, you can install, toggle, update, and remove persistent
user plugins either through the WebApp or from the host shell. Both paths run
inside Hermes over Tor and share the same persistent storage in `hermes-data`.

### Install and manage from the WebApp

Use the WebApp **Plugins** page to enable, disable, or configure installed
plugins. When `WEBAPP_EXTERNAL_CONTENT` is not `off` (see
[external content policy](webapp.md#external-content-policy)), use the WebApp
**Market** to browse and install catalog plugins (`tor_proxied` and `ask` fetch
the catalog through Hermes over Tor). You do not need `make plugins` or
`scripts/plugins.py` when managing plugins through the WebApp. Private Hermes's
`security.allow_lazy_installs: false` setting blocks automatic plugin installs,
not explicit Market or CLI installs.

### Install and manage from the host shell

As a terminal alternative to the WebApp, run individual commands from the host
shell as needed:

```sh
make plugins                                          # Open the interactive plugin toggle menu
make plugins PROFILE=<name>                           # Open the plugin toggle menu for a named profile
python3 scripts/plugins.py list                       # List installed plugins
python3 scripts/plugins.py -p <name> list             # List installed plugins for a named profile
python3 scripts/plugins.py install PLUGIN_OR_REPO     # Install a catalog plugin or OWNER/REPOSITORY
python3 scripts/plugins.py update PLUGIN_NAME         # Update an installed plugin
python3 scripts/plugins.py disable PLUGIN_NAME        # Disable an installed plugin
```

`make plugins` opens Hermes's interactive plugin toggle menu in a terminal, and
`python3 scripts/plugins.py` runs `hermes plugins` subcommands (including
`--help`) as UID/GID `10000` inside Hermes's Tor namespace while keeping
interactive dependency and capability consent prompts intact. Pass
`PROFILE=<name>` to `make plugins`, or pass a leading `-p <name>`,
`--profile <name>`, or `--profile=<name>` before the subcommand on
`python3 scripts/plugins.py`, to target a specific profile (including `default`
when a sticky active profile is set). For non-interactive installs, pass
`--enable --yes-deps` explicitly; the wrapper never adds consent, scan-bypass,
or force flags automatically.

### Run plugin-provided CLI subcommands

`scripts/plugins.py` wraps only `hermes plugins` subcommands. When an installed
plugin adds its own CLI subcommand (for example, an interactive sign-in flow),
run it through either:

- The WebApp **Agent** terminal (or `!` in `make chat`) when
  `WEBAPP_TERMINAL_ENVIRONMENT=agent` (see
  [WebApp terminal environment](configuration.md#webapp-terminal-environment)).
  Do not use the default **Code** terminal, which runs in the SSH executor
  without the Hermes CLI or `/opt/data`.
- An interactive container exec as UID/GID `10000` from the host shell:

  ```sh
  python3 scripts/stack.py compose exec --user 10000:10000 hermes /opt/hermes/.venv/bin/hermes <subcommand>
  ```

  Keep `--user 10000:10000` so session and config files written under
  `/opt/data` stay readable by Hermes rather than becoming owned by `root`. For
  a named profile, pass `-p <profile>` before `<subcommand>`.

### Persistence, updates, and authority

- **Persistence:** Plugin code and install provenance live per profile under
  `/opt/data/plugins/` (or `/opt/data/profiles/<name>/plugins/`), enablement
  lives in each profile's `config.yaml`, per-profile plugin data lives under
  `/opt/data/plugin-data/` (or `/opt/data/profiles/<name>/plugin-data/`), and
  shared install state and Python virtual environments live under
  `/opt/data/installs/` inside `hermes-data`. They survive container recreation
  and `make down` without modifying the container image. Plugins that require OS
  packages or external services still need deployment-level changes.
- **Update cadence:** Hermes checks for plugin updates every 24 hours without
  auto-applying them by default. Apply updates explicitly and follow Hermes's
  reload or restart instructions.
- **Rebuilding plugin Python environments after Hermes upgrades:** When a Hermes
  image upgrade changes `uv.lock` or the baked extras, Hermes's container
  startup (`stage2-hook.sh`) automatically refreshes enabled plugins' Python
  environment generation over Tor as UID/GID `10000` before starting the
  gateway, then removes unused generations. If that refresh fails (for example,
  during a Tor outage or low disk space), Hermes falls back to
  `/opt/hermes/.venv` and marks the generation stale so the next restart
  retries. To retry or recover manually once Tor is reachable, restart `hermes`:

  ```sh
  python3 scripts/stack.py compose restart hermes
  ```

  To rebuild the Python environment explicitly (for example, if a plugin was
  copied into `/opt/data/plugins` and enabled in `config.yaml` without using
  the Market or plugin CLI), run `hermes pm install venv` and restart `hermes`:

  ```sh
  python3 scripts/stack.py compose exec --user 10000:10000 hermes /opt/hermes/.venv/bin/hermes pm install venv
  python3 scripts/stack.py compose restart hermes
  ```

  Avoid bare `hermes pm install`, which also downloads default non-Python tools
  (such as `cua-driver`) that are not baked into the `hermes` image. If an
  existing generation is damaged without an image upgrade, run
  `hermes pm repair` in place of `hermes pm install venv`, followed by the same
  `restart hermes` command.
- **Bundled vs. user plugins:** Bundled plugins ship inside the pinned Hermes
  image, with standalone add-ons disabled by default (`plugins.enabled: []`). A
  user plugin with the same name can override a bundled plugin, so keep
  overrides intentional rather than shadowing bundled code unintentionally. For
  bundled messaging platform adapters, per-profile environment variables, and
  multi-profile gateway limits, see
  [messaging connectors and named profiles](configuration.md#messaging-connectors-and-named-profiles)
  and
  [per-profile Hermes environment variables](configuration.md#per-profile-hermes-environment-variables).
- **Authority and toolset limits:** Plugins run inside Hermes with full agent
  privileges, outside the SSH executor sandbox, though without access to the
  `x402_treazury` wallet volume. When a plugin separates read and write
  toolsets, add its write toolset name to `agent.disabled_toolsets` in the
  profile's `config.yaml` to disable writes while keeping read tools (see
  [named profiles on the multiplexed gateway](configuration.md#named-profiles-on-the-multiplexed-gateway)).

`make plugins-test` tests installing, updating, and reloading a wheel-backed
plugin across container recreation in a temporary Compose project with no
inference or paid calls.

### Example: third-party plugin with interactive CLI setup (`hermes-proton`)

`hermes-proton` (`Maytrella007/hermes-proton`) is an unbundled community catalog
plugin for Proton Mail, Calendar, Contacts, and Drive that illustrates how
third-party plugins with terminal sign-in and optional OS dependencies behave in
Private Hermes:

1. **Install:** Install `hermes-proton` from the WebApp **Market**, or install
   the pinned catalog entry from the host shell:

   ```sh
   python3 scripts/plugins.py install hermes-proton
   ```

   Use `make plugins` to toggle installed plugins interactively from the host
   shell, or pass `Maytrella007/hermes-proton` to install directly from the
   repository's default branch.
2. **Sign in interactively:** `hermes-proton` requires a terminal login rather
   than taking your password in chat. Run the login command either in the WebApp
   **Agent** terminal (`hermes proton login --user you@proton.me`) or from the
   host shell as UID/GID `10000`:

   ```sh
   python3 scripts/stack.py compose exec --user 10000:10000 hermes /opt/hermes/.venv/bin/hermes proton login --user you@proton.me
   ```

   For a named profile, pass `-p <profile>` before `proton`. Because Hermes
   exits through Tor, Proton typically prompts for a `verify.proton.me`
   human-verification link that you open in a browser and confirm back in the
   terminal. Verify the saved session with `hermes proton status` using the same
   command path.
3. **Optional read-only restriction:** Sending stays disabled until
   `allowed_recipients` is configured, and outbound or irreversible actions go
   through Hermes approval, but recoverable writes (such as drafts, labels, and
   trashing messages) remain enabled by default. To restrict the agent to read
   tools, add `proton_mail_write` to `agent.disabled_toolsets` in the profile's
   `config.yaml`. Note that `proton_read` (in `proton_mail`) still accepts an
   optional `mark_read: true` argument.
4. **Immutable-image OS dependency limit:** The Hermes image does not include
   `gpg`. Mail, contacts, existing calendars, and listing, downloading, moving,
   renaming, and deleting existing Drive items work in Python without `gpg`, but
   provisioning a new calendar, creating a new Drive folder, or uploading a new
   Drive file fails until you add `gnupg` to `components/hermes/Dockerfile`,
   rebuild the image with `make build`, and restart the stack with `make down`
   and `make up`.

## Privacy defaults

- **Telemetry and background fetches off:** Hermes shared-metrics collection is
  disabled with the consent prompt marked declined. OTLP diagnostics export,
  computer-use telemetry, and browser telemetry environment flags are disabled
  in Hermes and the executor. Managed container policy also pins
  `security.allow_lazy_installs: false` (`HERMES_DISABLE_LAZY_INSTALLS=1`),
  `nous.guest: false`, and `model_catalog.enabled: false` to prevent unattended
  startup plugin-catalog fetches, remote-triggered default plugin installs,
  automatic Nous guest registration, and 20-minute background model-catalog
  polling. Explicit operator plugin installs (`make plugins`) and local model
  snapshots stay available. Upstream v1.1.1's skill-revocation checker
  (`tools/skill_revocation.py`) stays silent when no skills-hub lockfile
  (`.hub/lock.json`) is present; on explicit skills-hub install and update
  commands, and during prompt builds or skill loads once a `.hub/lock.json`
  exists (caching successful background refreshes for an hour and retrying
  failed refreshes after 60 seconds), it fetches
  `https://hermes-assets.nousresearch.com/api/revoked-skills.json` (with
  fallback to `https://hermes-agent.nousresearch.com/docs/api/revoked-skills.json`)
  over Tor (upstream exposes no config opt-out).
- **Font and style CSP:** HAProxy adds a `Content-Security-Policy` restricting
  fonts and styles to local resources and inline styles, which browsers
  intersect with Hermes's own CSP. This blocks Google Fonts on local, Funnel,
  and onion ingress while preserving bundled and system font fallbacks and
  agent-side Tor requests.
- **Scope:** Because profile files are writable, these are explicit defaults
  rather than immutable controls against arbitrary agent or plugin code.

## Derived Hermes build and patch maintenance

The derived Hermes image (`<COMPOSE_PROJECT_NAME>-agent:local`, default
`private-hermes-agent:local`) builds from official Hermes v1.1.1 (source
commit `4f19896848cf7d09d934ec99c12f1c2e6c7de6ec`). In a separate frontend
build stage, `components/hermes/verify-build.mjs` verifies the base image's
install stamp, source hash, and renderer receipt before applying the ordered
patch series under `components/hermes/patches/`.

That build stage installs a hash-verified `pnpm` pin for the frozen-lockfile
WebApp and Ink TUI builds, clears stale frontend outputs, and copies patched
Python files, the rebuilt WebApp (`HERMES_WEBAPP_DIST`), and the rebuilt Ink
TUI bundles (`ui-tui/dist` and `hermes_cli/tui_dist`) into the final runtime
image. The final stage also copies Private Hermes's bundled conditional skills
from `components/hermes/skills/` into `/opt/hermes/skills/` (such as
`research/anymd-sidecar` and `research/library-curator`). The runtime image
omits `pnpm`; its advisory warning
about missing `pnpm` does not affect Python plugin setup.

`0001-upstream-candidates.patch` is exported from the release replay recorded
in [packaged release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance),
excluding upstream Python and TUI tests, website and docs files, contributor metadata,
Electron-only files, `scripts/`, and `cli-config.yaml.example`. The Docker
build uses only the tracked patches and pinned official image, never local
reference checkouts. See
[Hermes update workflow](update-workflow.md) and
[rebuilding the candidate patch](update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
for upgrade steps.

### Downstream responsibility inventory

| Patch | Responsibility | Checks and removal condition |
| --- | --- | --- |
| `0001-upstream-candidates` | Managed configuration and SSH trust, workspace selection and project operations, guarded file tools, executor shells and Python, SSH checkpoint refusal, desktop and browser transport (including whole-script approval before executor-only `browser_exec`), host QuickJS `computer_use` program refusal under executor-only placement, skills and cron placement (including single-snapshot SSH script consent reads, pre-lock remote inspection, and `/api/peer/files` and `/api/peer/p/<profile>/files` refusal under managed SSH), checks for ambiguous script paths and concurrent job edits, preserved `native-inputs` SSH attachment paths and prompt guidance, artifact delivery, MCP redirects and keepalive handling, MCP server instructions and unwrapped tool results, WebApp Technical-mode JSON highlighting, Matrix card settings and validation, session cleanup and desktop control, saved gateway and live voice ownership, Signal inline data-URI attachments and AAC voice notes, Google Chat audio MIME detection, SimpleX opt-in transfer directory, `stt.include_audio_path`, OpenAI-compatible TTS MP3 fallback, voice conversation options (`voice.spoken_acks`, `voice.cap_spoken_replies`), CommonMark fenced-code speech chunking, voice reply delivery preservation, fail-closed `pre_tool_call` hook dispatch, cron `smart`/`always_llm` approval guardrails, and platform-filtered PM baseline gap refreshes. | Drop adopted portions once the official Hermes release includes them and packaged tests pass. |
| `0002-managed-policy` | Generates root-owned files in `/etc/hermes` at startup and requires applied workspace grants for managed SSH writes. | Verify effective settings under conflicting profile input, reloads, and offline jobs. Keep the missing-grant check until Hermes can require the list for a managed deployment. |
| `0003-desktop-and-terminal-policy` | Enforces explicit desktop enablement and recovery diagnostics, local Code and Agent terminal labels and startup acknowledgement, and safe absolute Code `cwd` handling. | Keep until upstream deployment controls satisfy the desktop and terminal checks. |
| `0004-deployment-policy` | Captures `WEBAPP_EXTERNAL_CONTENT` and `COMPUTER_USE_ENABLED` before profile dotenv loading, validates WebApp content policy, keeps `plugins.auto_apply` disabled by default (while allowing explicit opt-in in `config.yaml`), and replaces the desktop HTML-widget system-prompt hint with Mermaid, SVG, and `MEDIA:` PNG guidance in private modes. | Keep until upstream deployment config preserves the same authority and default. |
| `0008-private-image-routes` | Authenticated Tor image proxy (bounded public IPv4 raster retrieval), Market catalog JSON proxy (`/api/private-content/catalog/{plugins,skills}`), and origin-consent APIs, plus private-mode gating of automatic GitHub PR and Linear link-preview fetches (`/api/git/github-pr`, `/api/linear/issue`), direct-browser live voice endpoints (`/api/audio/voice-live/status`, `/api/audio/voice-live/session`, `/api/audio/voice-live/release`, `/api/audio/voice-live/gemini/models`), and `off`-mode refusal of skills-hub and provider discovery/preview routes (`/api/skills/hub/search`, `/api/skills/hub/preview`, and `hermes-index` availability and featured fetches on `/api/skills/hub/sources`). | Verify with `make images-test`, CDN consumer, outage, and `tests/hermes_build.py` route checks. |
| `0009-browser-response-policy` | Response CSP, trusted bootstrap headers (including `/webapp/launch` and `/webapp/window`), clickjacking and CSP headers on `native_auth` HTML pages (including `/webapp/gateway-connections/oauth/callback`), exact-origin WebSockets, inert private previews, authentication on metadata API routes, and removal of Google Fonts preconnect and stylesheet tags from the login, private-launch, and exported session HTML templates. | Verify with browser response, WebSocket, active-file, pre-auth route, HTML export, and cross-browser external-tunnel checks. |
| `0010-browser-content` | Shared content rendering (including media attachments, library views, agent orb, and portal agent screens), Tor-proxied Market catalog fetches (with idle prefetch suppressed in `ask` and `off` modes) and local-policy gating of Market provider discovery and previews in `off` mode (for both local and saved gateways while preserving installed-skill management), image consent UI, image Save and Copy through the Tor proxy, saved gateway previews and speech through the local WebApp, and local policy checks for all live voice engines (GPT-Live, Grok Voice, Gemini Live, and ElevenLabs Realtime). | Verify with renderer unit tests (`make hermes-ui-test`) and cross-browser tests across all four content modes. |
| `0011-web-extract-keyless-fallback` | Skips search-only backends (`ddgs`, `searxng`, `brave-free`, and search-only custom plugins) during unconfigured `web_extract` autodetection so `web_extract` reaches Hermes's four-provider keyless ring (`exa`, `parallel`, `firecrawl`, `keenable`) when `ddgs` is baked into the image, scopes direct Firecrawl keyless selection by capability and `keyless_fallback`, and keeps explicit `web.backend` and `web.extract_backend` pins strict. | Verify with upstream `tests/tools/test_web_extract_keyless_fallback.py` and `tests/hermes_build.py`. Drop once promoted and adopted in an official Hermes release. |
| `0012-grounded-citations-ingest` | Extends `grounded-citations` (`sources.py` and `citation_provenance.py`) to decode concatenated and NDJSON tool outputs (such as multi-block MCP results), prefer `finalUrl` and `metadata.url` on redirects, classify HTTP `>= 400` status codes and `metadata.error` as `unavailable`, classify Exa and Markdown extractor fields (`text` on result-shaped entries, `markdown`, `highlights`, `summary`, `truncated`, and `statuses[]` errors), and skip non-source `next`, `related`, `entities`, and link-list subtrees. | Verify with upstream `tests/skills/test_grounded_citations_ingest.py` and `tests/hermes_build.py`. Drop once promoted and adopted in an official Hermes release. |
| `0013-blocked-page-auth-wall` | Adds a manual auth-wall-redirect check to `blocked-page-recovery/SKILL.md` so HTTP 200 redirects to login, SSO, or sign-up pages are treated as blocked fetches rather than page content. | Verify with `tests/hermes_build.py`. Drop once promoted and adopted in an official Hermes release. |
| `0014-ssh-host-profile-files` | Routes read-only WebApp `/api/fs/*` and `/api/files/{stream,ticket}` requests for existing non-symlink host files under the requesting profile's `skills/` (excluding dot-prefixed metadata such as `.hub/` and `.bundled_manifest`), flat `attachments/`, `<document_cache>/native-inputs/<sha256>/`, and `cache/generated/{images,videos}/` to the Hermes host on both stock and managed SSH profiles without lifting `HERMES_DASHBOARD_FILES_ROOT`, refuses `POST /api/fs/write-text` to those files with HTTP 403 across both SSH modes (without dialing SSH), marks those text previews `readOnly: true` from the same routing decision so the workspace preview editor hides Edit and ignores the edit hotkey, and returns HTTP 404 directly for genuinely missing skills under managed SSH. | Verify with upstream `tests/hermes_cli/test_web_server_fs_ssh_host_files.py`, `make hermes-ui-test` (`preview-file-readonly.test.tsx`), and `tests/hermes_build.py`. Drop on next release upgrade; already in `W3-3` on `origin/main`. |
| `0015-skills-config-category-cancel` | Excludes `ESSENTIAL_SKILLS` from configurable category membership (omitting essential-only categories) and skips unchanged categories in `hermes_cli/skills_config.py::_toggle_by_category()` so pressing Escape or toggling an unrelated category preserves individually disabled skills in untouched mixed categories while allowing categories with essential skills to be disabled and re-enabled. | Verify with upstream `tests/hermes_cli/test_skills_config.py` and `tests/hermes_build.py`. Drop on next release upgrade; already in `W4-6` on `origin/main`. |

### Managed container config and executor packaging

At startup, the Hermes entrypoint writes `/etc/hermes/config.yaml` and
`/etc/hermes/.env` to pin:

- The SSH file backend, endpoint, and OpenSSH client config, plus executor-only
  desktop, Chromium sandbox, operator terminal mode, `webapp.isolate_listener: false`
  (preserving the wrapper's fixed `0.0.0.0` backend listener behind HAProxy),
  `context_references.fetch_urls: false`, and the `tools.disabled` list.
- The executor workspace destinations. `make up` verifies the attached mounts
  and publishes only `/workspace` and the exact project destinations.
  `make chat` compares the running gateway's list with the executor's mounts
  before copying the destinations into its managed config.
- The SSH cron base directory at `/workspace/cron`. Hermes resolves relative
  script names under the owning profile's `scripts/` directory there.
- Cleared `HTTP_PROXY`, `HTTPS_PROXY`, and `ALL_PROXY` values (applied on top
  of Compose defaults and reapplied across profile reloads) so the namespace
  firewall and `tor` gateway remain the single enforcement point for local
  grants and Tor routing.
- Derived `tools.disabled` entries:

| Deployment setting | Disabled tools |
| --- | --- |
| Every deployment | `browser_cdp`, `browser_dialog`, `browser_vault`, `manage_connections`, `read_window_below` |
| `COMPUTER_USE_ENABLED=false` | Add `computer_use`, `browser_exec` |
| `WEBAPP_EXTERNAL_CONTENT` is `tor_proxied`, `ask`, or `off` | Add `desktop_preview`, `drive_preview`, `annotate_preview` |

The desktop executor pairs the pinned `hermes-sandbox` image with OpenSSH and a
hash-locked browser harness under `/opt/browser-harness` (following Hermes's
Python lockfile plus the Pillow 13 `--no-deps` override). Hermes sends the
runner and screenshot helper over SSH, and excludes the live browser profile
from SSH sync archives.

The image rebuilds the WebApp and TUI from the patched source. The TUI launcher
uses the rebuilt bundle at either packaged lookup path. The runtime image pins
`HERMES_MANAGED_DIR` to `/etc/hermes`, so a missing managed policy prevents chat
shell startup.

Run `make hermes-ui-test` to execute TypeScript type-checking and focused
renderer tests in the build stage (using `tests/fixtures/session-resume-active-turn.json`,
which the official runtime omits). Run the
[packaged Hermes checks](development.md#packaged-hermes-qualification) on both
engines after modifying patches or base pins.

### Local preparation package dispositions

The 17 local `fix/*` and `feat/*` branches in `upstream_work/hermes-agent/`
and their drafts in `upstream_work/submissions/W*.md` target `origin/main`
(`6f45ed3342`), while `stack-patches/v1.1.1/combined` (`6322613102`) and
`backup/v1.1.1/*` preserve the packaged Hermes v1.1.1 replay. The deferred
WebApp design lives alongside them in `deferred-webapp-content-privacy.md`.
The fork also carries release and qualification refs. Submissions target
`NousResearch/hermes-agent` (`origin`) under author identity
`Mike Perry <mikeperry-git@untrusted.systems>`. Follow the branch heads and
merge order in the
[submission plan](plans/hermes-upstream-prep.md#1-branches-to-submit) and
[merge-order checklist](plans/hermes-upstream-prep.md#2-upstream-submission-and-merge-order-checklist).

| Wave ID | Branch | Scope in Private Hermes |
| --- | --- | --- |
| `W1-1` | `fix/managed-config` | Strict managed config reads, dotenv bootstrap and reload precedence, and profile-specific interpolation. |
| `W1-2` | `fix/ssh-workspace` | Browser-profile SSH sync exclusion, missing-path `ENOENT` and 404 classification, checkpoint host refusal, and guarded SSH reads, searches, and edits. |
| `W1-3` | `fix/executor-desktop-browser` | Dependency probe vs. screen liveness, active desktop and permission-mode pinning, and Chromium ownership and restart recovery. |
| `W1-4` | `fix/terminal-ssh-cwd` | Literal working-directory preservation across OSC 7 and SSH terminal launches. |
| `W1-5` | `fix/tts-output-placement` | Keeps model TTS audio inside the active profile's audio cache. |
| `W2-1` | `feat/ssh-client-config` | Explicit `terminal.ssh_config` client options across SSH backend, workspace browser, streams, and Doctor (builds on `W1-1`; prerequisite for `W3-1` and `W3-3`). |
| `W2-2` | `feat/url-reference-fetching` | Managed `context_references.fetch_urls: false` for normal and config-bypass turns (builds on `W1-1`). |
| `W2-3` | `feat/managed-tool-denials` | Managed `tools.disabled` enforcement across discovery, prompt guidance, background review, CLI banners, and connectors without dropping registered MCP servers (builds on `W1-1`). |
| `W3-1` | `feat/executor-desktop-placement` | Executor-only desktop and browser placement, host QuickJS `computer_use` program refusal under executor-only placement, executor browser harness, SSH transport, and `browser.require_sandbox` (builds on `W2-1` and `W1-3`). |
| `W3-2` | `feat/webapp-executor-terminals` | Executor and gateway terminal selection backing Code and Agent modes, relayed `terminal.read` scoping, and managed `!` operator shell routing across gateway, Ink TUI, and classic CLI (builds on `W1-1` and `W1-4`). |
| `W3-3` | `feat/ssh-executor-isolation` | Managed SSH project workspaces, context files, `@` references, `/init`, `/diff`, WebApp files (including `/api/peer/files` and `/api/peer/p/<profile>/files` refusal under managed SSH, and read-only host routing with consistent write refusal and read-only previews for profile skills, retained inputs and flat attachment copies, and generated media) and read-only Git, delegation and task-aligned transcripts, Kanban boundaries, gateway media, remote Python `cwd`, project skills, SSH file-sync opt-out across results, hooks, images, TTS, and profile commands, preserved `native-inputs` executor attachment paths and sync, and managed cron execution including single-snapshot SSH script consent reads and pre-lock inspection (builds on `W1-1`, `W1-2`, and `W2-1`). |
| `W4-1` | `feat/mcp-improvements` | Handles redirects and stateless keepalive probes, scopes server instructions to the active profile and available tools, and preserves plain results and explicit errors. |
| `W4-2` | `feat/webapp-technical-json-highlighting` | Highlights JSON in Technical mode, preserves numeric tokens, and limits formatting work on large traces. |
| `W4-3` | `feat/messaging-connectors` | Adds Matrix card settings, Signal attachment and voice note handling, Google Chat audio detection, and an opt-in SimpleX transfer directory (`platforms.simplex.extra.files_folder`). |
| `W4-4` | `feat/voice-stt-tts` | Controls audio paths in transcripts, handles MP3 fallback, adds `voice.spoken_acks` and `voice.cap_spoken_replies` conversation options, uses CommonMark fenced-code speech chunking, preserves stored JSON media during bare-path extraction, and restores voice delivery only when all selected audio files qualify. |
| `W4-5` | `feat/tool-call-approval-hardening` | Blocks dispatch after hook failures and applies guardian policy to scheduled jobs, including the script supplied to the gateway browser harness. |
| `W4-6` | `fix/general-bugfixes` | Validates Matrix encryption and session settings, records saved manual cron report paths in the execution ledger (including external-worker runs), repairs mixed-case screenshot media tags, filters unsupported platform extras during PM baseline gap refreshes, preserves mixed categories on `hermes skills config` cancel and unrelated category toggles, and fixes browser retirement, desktop control, SSH file inspection and cleanup, saved gateway removal, and live voice ownership. |
| Deferred | `upstream-pr/webapp-content-privacy` | Design only. Private Hermes retains its downstream content, raster-proxy, and consent patches (`0008`-`0010`). |

WebApp content privacy (`deferred-webapp-content-privacy.md`) is not
submission-ready: it still needs decisions on shared Ask and Always
renderer ownership and authenticated consent storage and API while preserving
upstream's CDN consumer and IPv6 support (private audio and video streaming and
interactive frames stay out of scope).

Related upstream issues and PRs tracked for conflict checks include `#156336`,
`#130878`, `#130946` (renderer and consent), `#130023` (provenance), `#156728`
(managed-policy readers), `#95247` (profile tool approvals), `#156598` (browser
module move), `#156368` (Chromium cleanup), `#128539` (CDN consumer), and
`#102667` (large gateway-local rasters). Recheck their status on GitHub before
submitting or adopting changes.

Remove a downstream patch only after a pinned official Hermes release ships the
equivalent behavior and both Docker and rootless Podman qualification passes.
Keep deployment choices, network grants, state preservation, and unsupported
tool exclusions intact; an upstream merge alone does not qualify a stack update.
See [local upstream candidate qualification](development.md#local-upstream-candidate-qualification)
for candidate-level test coverage.
