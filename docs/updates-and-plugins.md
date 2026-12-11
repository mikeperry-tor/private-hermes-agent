# Updates, plugins, and privacy defaults

Private Hermes pins Hermes, Tor, HAProxy, and Tailscale by container image
digest, and pins Teep and `x402_treazury` by Git commit. Operator settings in
`.env` do not choose component versions. User plugins use Hermes's own plugin
manager and persist inside `hermes-data`.

## Check stack versions

With the stack running:

```sh
make check-updates
python3 scripts/check-updates.py --json
```

The checker runs as UID 10000 inside Hermes's Tor-routed namespace and makes
anonymous `GET` requests to Docker Hub and GitHub without using provider keys or
stored registry credentials (public pull tokens stay in memory). For each
pinned component, it reports:

- **`matches`:** The published manifest or commit matches the repository pin
  (including a pinned platform manifest inside a multi-platform index).
- **`different`:** The upstream image channel or default source branch differs
  from the pin. This signals a change to review, not proof of a newer or
  compatible release.
- **`error`:** Metadata could not be fetched (for example, anonymous rate
  limiting). The command exits nonzero rather than reporting the pin as current.

Hermes and Tor track `latest`, the desktop executor tracks `desktop` (following
`hermes-sandbox`), Tailscale tracks `stable`, and HAProxy tracks its pinned
release channel. Unpinned build-base tags are listed separately. The checker
modifies no pins, installs no packages, and pulls no image layers.

## Apply stack updates

Review repository pin updates and upstream release notes, back up your state
(see [backup scope](configuration.md#backup-scope)), and run:

```sh
make build
make down
make up
```

- **Pre-upgrade step from v0.23.1:** If upgrading from the v0.23.1 wrapper with
  Bot Desktop running, stop Bot Desktop from each profile's WebApp screen pane
  before shutting down so the old image clears its desktop owner record. If an
  upgrade already left a desktop stuck, temporarily revert to the v0.23.1
  wrapper with the same saved state, stop the desktop there, and retry the
  upgrade while keeping `data/executor/home/` and `hermes-data`.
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
  updates, so its built-in core version check reports an unsupported install;
  use `make check-updates` instead.

### Move scheduled scripts to the executor

When upgrading from a Private Hermes build that runs cron scripts inside
Hermes to the v0.23.3-based build that runs them over SSH, keep the job records,
run history, and original profile scripts. The [pre-upgrade backup](configuration.md#backup-scope)
covers the Hermes named volume and the executor workspace.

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

## Manage persistent user plugins

```sh
make plugins
python3 scripts/plugins.py list
python3 scripts/plugins.py install OWNER/REPOSITORY
python3 scripts/plugins.py update PLUGIN_NAME
python3 scripts/plugins.py disable PLUGIN_NAME
```

`scripts/plugins.py` runs the Hermes CLI as UID/GID 10000 inside Hermes's Tor
namespace, keeping interactive dependency and capability consent prompts
intact. For non-interactive installs, pass `--enable --yes-deps` explicitly;
the wrapper never adds consent, scan-bypass, or force flags automatically.

- **Persistence:** Plugin code lives under `/opt/data/plugins`, and enablement,
  provenance, and Python virtual environments live under `/opt/data/installs/`
  inside `hermes-data`. They survive container recreation and `make down`
  without modifying the container image. Plugins that require OS packages or
  external services still need deployment-level changes.
- **Update cadence:** Hermes checks for plugin updates every 24 hours without
  auto-applying them. Apply updates explicitly and follow Hermes's reload or
  restart instructions.
- **Bundled vs. user plugins:** Bundled plugins ship inside the pinned Hermes
  image, with standalone add-ons disabled by default (`plugins.enabled: []`). A
  user plugin with the same name can override a bundled plugin, so keep
  overrides intentional rather than shadowing bundled code unintentionally. For
  bundled messaging platform adapters, per-profile environment variables, and
  multi-profile gateway limits, see
  [messaging connectors and named profiles](configuration.md#messaging-connectors-and-named-profiles)
  and
  [per-profile Hermes environment variables](configuration.md#per-profile-hermes-environment-variables).
- **Authority:** Plugins run inside Hermes with full agent privileges, outside
  the SSH executor sandbox, though without access to the `x402_treazury` wallet
  volume.

`make plugins-test` tests installing, updating, and reloading a wheel-backed
plugin across container recreation in a temporary Compose project with no
inference or paid calls.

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
  snapshots stay available.
- **Font and style CSP:** HAProxy adds a `Content-Security-Policy` restricting
  fonts and styles to local resources and inline styles, which browsers
  intersect with Hermes's own CSP. This blocks Google Fonts on local, Funnel,
  and onion ingress while preserving bundled and system font fallbacks and
  agent-side Tor requests.
- **Scope:** Because profile files are writable, these are explicit defaults
  rather than immutable controls against arbitrary agent or plugin code.

## Derived Hermes build and patch maintenance

The derived Hermes image (`<COMPOSE_PROJECT_NAME>-agent:local`, default
`private-hermes-agent:local`) builds from official Hermes v1.0.0 (source
commit `2e0157dd930767521e3f9ed1a7f61a7b59a0576d`). In a separate frontend
build stage, `components/hermes/verify-build.mjs` verifies the base image's
install stamp, source hash, and renderer receipt before applying the ordered
patch series under `components/hermes/patches/`.

That build stage installs a hash-verified `pnpm` pin for the frozen-lockfile
WebApp and Ink TUI builds, clears stale frontend outputs, and copies patched
Python files, the rebuilt WebApp (`HERMES_WEBAPP_DIST`), and the rebuilt Ink
TUI bundles (`ui-tui/dist` and `hermes_cli/tui_dist`) into the final runtime
image. The runtime image omits `pnpm`; its advisory warning about missing
`pnpm` does not affect Python plugin setup.

`0001-upstream-candidates.patch` is exported from the release replay recorded
in [packaged release provenance](plans/hermes-upstream-prep.md#5-packaged-release-provenance),
excluding upstream Python and TUI tests, website files, contributor metadata,
Electron-only files, `scripts/`, and `cli-config.yaml.example`. The Docker
build uses only the tracked patches and pinned official image, never local
reference checkouts. See
[Hermes update workflow](update-workflow.md) and
[rebuilding the candidate patch](update-workflow.md#rebuild-the-candidate-patch-for-a-new-release)
for upgrade steps.

### Downstream responsibility inventory

| Patch | Responsibility | Checks and removal condition |
| --- | --- | --- |
| `0001-upstream-candidates` | Managed configuration and SSH trust, workspace selection and project operations, guarded file tools, executor shells and Python, SSH checkpoint refusal, desktop and browser transport, skills and cron placement, and artifact delivery. | Drop adopted portions once the official Hermes release includes them and packaged tests pass. |
| `0002-managed-policy` | Generates root-owned files in `/etc/hermes` at startup and requires applied workspace grants for managed SSH writes. | Verify effective settings under conflicting profile input, reloads, and offline jobs. Keep the missing-grant check until Hermes can require the list for a managed deployment. |
| `0003-desktop-and-terminal-policy` | Enforces explicit desktop enablement and recovery diagnostics, local Code and Agent terminal labels and startup acknowledgement, and safe absolute Code `cwd` handling. | Keep until upstream deployment controls satisfy the desktop and terminal checks. |
| `0004-deployment-policy` | Captures `WEBAPP_EXTERNAL_CONTENT` and `COMPUTER_USE_ENABLED` before profile dotenv loading, validates WebApp content policy, and replaces the desktop HTML-widget system-prompt hint with Mermaid, SVG, and `MEDIA:` PNG guidance in private modes. | Keep until upstream deployment config preserves the same authority. |
| `0008-private-image-routes` | Authenticated Tor image proxy (bounded public IPv4 raster retrieval), Market catalog JSON proxy (`/api/private-content/catalog/{plugins,skills}`), and origin-consent APIs, plus HTTP 403 gating of automatic GitHub PR and Linear link-preview fetches (`/api/git/github-pr`, `/api/linear/issue`) in private content modes. | Verify with `make images-test`, CDN consumer, outage, and `tests/hermes_build.py` link-preview checks. |
| `0009-browser-response-policy` | Response CSP, trusted bootstrap headers (including `/webapp/launch` and `/webapp/window`), clickjacking and CSP headers on `native_auth` HTML pages (including `/webapp/gateway-connections/oauth/callback`), exact-origin WebSockets, inert private previews, anchored non-prefix auth routes, authentication on metadata API routes, and removal of Google Fonts preconnect and stylesheet tags from the login, private-launch, and exported session HTML templates. | Verify with browser response, WebSocket, active-file, pre-auth route, HTML export, and cross-browser external-tunnel checks. |
| `0010-browser-content` | Shared content rendering (including media attachments, library views, agent orb, and portal agent screens), Tor-proxied Market catalog fetches (with idle prefetch suppressed in `ask` and `off` modes), image consent UI, and image Save and Copy through the Tor proxy. | Verify with renderer unit tests (`make hermes-ui-test`) and cross-browser tests across all four content modes. |
| `0011-mcp-probe-redirects` | Leaves HTTP redirects to the MCP SDK and treats redirected `initialize` responses in Hermes's separate diagnostic probe as inconclusive. | Verify `HEAD`, `GET`, and `initialize` redirects in `tests/local_integration_smoke.py`; remove once upstream's diagnostic respects the SDK's redirect boundary. |
| `0012-mcp-server-instructions` | Surfaces connected MCP servers' `InitializeResult.instructions` in Hermes's volatile system-prompt tier with tool and scope gating, Tool Search awareness, threat scanning, delimiter neutralization, and strict size caps (eager servers only; `lazy: true` servers omit instructions until connected and rebuilt). | Verify extraction, scope isolation, Tool Search, sanitization, delimiter neutralization, and caps in `tests/hermes_build.py`; remove once upstream Hermes natively surfaces MCP server instructions. |
| `0013-mcp-unwrap-result` | Returns plain MCP `tools/call` results unwrapped for the model when no non-duplicate `structuredContent` or `_meta` is present, tracks MCP handler errors out-of-band, avoids mutating unwrapped JSON on native-image refusal notes, disables prose and shape failure heuristics for MCP tools, and pretty-prints JSON lines inside multi-block or `<untrusted_tool_result>` outputs in WebApp Technical mode (`ctx.call_mcp`, `resources/read`, and `structuredContent` or `_meta` envelopes remain wrapped). | Verify unwrapping, envelope preservation, breaker accounting, native-image notes, and MCP failure classification in `tests/hermes_build.py`, and Technical-view JSON formatting in `make hermes-ui-test`; remove once upstream Hermes stops JSON-wrapping plain model-facing MCP tool results and formats multi-line JSON results in Technical mode. |
| `0014-managed-media-cache` | Allows `read_managed_media_path()` to read regular, non-symlink files inside the active profile's media cache subdirectories (`cache/images`, `cache/browser-use/screenshots`, `cache/vision`, `cache/generated`, `cache/screenshots`, `cache/videos`, `cache/video`, `images`, and legacy aliases) under managed SSH isolation while keeping `attachments/` strictly `staged:`-scoped and keeping symlinks, traversal, non-media caches, credential files, and other profiles blocked. | Verify active-profile cache reads and forbidden-path rejections in `tests/hermes_build.py`; drop on next release upgrade (already in `W3-3` on `origin/main`). |
| `0015-managed-tool-denials-parity` | Adds `requires_tools` metadata to the bundled `computer-use` and `dogfood` skills so they stay hidden when `COMPUTER_USE_ENABLED=false`, and adds a dynamic schema rewriter for `focus_pane` that omits `desktop_preview` when disabled in private content modes. | Verify skill gating and `focus_pane` schema rewriting in `tests/hermes_build.py`; drop on next release upgrade (already in `W2-3` on `origin/main`). |
| `0016-executor-desktop-spill` | Adds `cache/computer_use` to `_CACHE_DIRS` and translates `computer_use`'s `elements_file` spill path via `to_agent_visible_cache_path()` so SSH `read_file` and `search_files` can read truncated element trees. | Verify `elements_file` sync and translation in `tests/hermes_build.py` and `make computer-use-test`; drop on next release upgrade (already in `W3-1` on `origin/main`). |
| `0017-ssh-executor-tool-parity` | Syncs and translates `execute_code` stdout spills (`cache/exec` and legacy `exec_spill`), translates cold-session `tools/results.py` spillover and expands `~` in readability probes, translates `delegate_task` live transcripts and `tts_tool` `agent_visible_audio`, marks cache and staging roots upload-only on SSH teardown, force-syncs `.hermes/cache` reads and searches on SSH, adds `browser_exec` screenshots and deliverable active-profile media caches to gateway `MEDIA:`, allows `workspace.grants` and `~/.hermes` media cache paths in `read_managed_media_path()`, and neutralizes `/opt/data` and host Python wording under managed SSH. | Verify in `tests/hermes_build.py`, `make test`, `make computer-use-test`, and `make browser-use-test`; drop on next release upgrade (already in `W3-3` on `origin/main`). |
| `0018-technical-json-color` | Colorizes pretty-printed JSON tokens (keys, strings, numbers, booleans, and `null`) and `Arguments:` and `Result:` headers inside the WebApp Technical-mode tool payload disclosure with light and dark theme classes. Plain text, wrapper lines, malformed lines, truncation notices, and payloads above 150,000 characters stay uncolored. | Verify token classification, embedded JSON lines, truncation handling, and the `status-roles.test.ts` palette allowlist in `make hermes-ui-test`; remove once upstream Hermes colorizes Technical-mode tool payloads. |
| `0019-matrix-advanced-card-env` | Registers `MATRIX_ALLOWED_ROOMS`, `MATRIX_SESSION_SCOPE`, and `MATRIX_E2EE_MODE` in `hermes_cli/config_defaults.py` (`OPTIONAL_ENV_VARS`, `advanced=True`), unhides `MATRIX_REQUIRE_MENTION`, `MATRIX_FREE_RESPONSE_ROOMS`, and `MATRIX_AUTO_THREAD` in `hermes_cli/setup_hidden_env.py`, makes `MATRIX_ACCESS_TOKEN` optional on the Matrix card while requiring either `MATRIX_ACCESS_TOKEN` or `MATRIX_PASSWORD` for scoped profiles (`hermes_cli/web_server_messaging.py`, `hermes_cli/web_routers/messaging.py`), and warns in the Matrix card copy (`apps/desktop/src/app/messaging/platform-copy.ts`, `config_defaults.py`) against reusing an active Element session token with E2EE. | Verify catalog membership, `required_env`, scoped enablement with password or token, `advanced=True`, `is_password=False`, `is_list` classification, and hidden-key exclusion in `tests/hermes_build.py`, plus `make hermes-ui-test`; remove once upstream Hermes exposes these keys and allows password-only Matrix setup on the WebApp card. |
| `0020-mcp-stateless-keepalive` | Skips `session.send_ping()` in `MCPServerTask._keepalive_probe()` (`tools/mcp/connection.py`) and uses `session.list_tools()` directly when the negotiated MCP protocol version is `2026-07-28` or later (which removed `ping`) and the server advertises `tools`, avoiding `-32601` server warnings on `x402_treazury` endpoints while preserving legacy `ping` keepalives and tool-less server behavior. | Verify `2026-07-28`, `DiscoverResult`, legacy `2025-11-25`, non-date version, and tool-less server keepalive behavior in `tests/hermes_build.py`; remove once upstream Hermes skips `ping` on `2026-07-28` or later MCP sessions. |

### Managed container config and executor packaging

At startup, the Hermes entrypoint writes `/etc/hermes/config.yaml` and
`/etc/hermes/.env` to pin:

- The SSH file backend, endpoint, and OpenSSH client config, plus executor-only
  desktop, Chromium sandbox, operator terminal mode, `context_references.fetch_urls: false`,
  and the `tools.disabled` list.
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

Upstream submission drafts for the 3 waves (`W1-1` through `W3-3`) and the
deferred WebApp content-privacy design live under `upstream_work/submissions/`
(`W*.md` and `deferred-webapp-content-privacy.md`) and use the local `fix/*`
and `feat/*` submission branches in `upstream_work/hermes-agent/`. The fork
also carries release and qualification refs. Submissions target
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
| `W3-1` | `feat/executor-desktop-placement` | Executor-only desktop and browser placement, executor browser harness, SSH transport, and `browser.require_sandbox` (builds on `W2-1` and `W1-3`). |
| `W3-2` | `feat/webapp-executor-terminals` | Executor and gateway terminal selection backing Code and Agent modes, relayed `terminal.read` scoping, and managed `!` operator shell routing across gateway, Ink TUI, and classic CLI (builds on `W1-1` and `W1-4`). |
| `W3-3` | `feat/ssh-executor-isolation` | Managed SSH project workspaces, context files, `@` references, `/init`, `/diff`, WebApp files and read-only Git, delegation, Kanban boundaries, gateway media, remote Python `cwd`, project skills and inline shells, and managed cron execution (builds on `W1-1`, `W1-2`, and `W2-1`). |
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
