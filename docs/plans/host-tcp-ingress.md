# Host-only TCP ingress for Hermes integrations

## Objective and status

Status: proposed. Independent design and plan review are complete.
Implementation and runtime qualification are pending.

Let services on the container engine host call selected TCP listeners in
Hermes. The first use is BlueBubbles on the same Mac as Docker Desktop. Preserve
the bytes on the connection and let the integration handle its own protocol
and authentication.

Working branch: `main`. Starting commit:
`57eeebcbc1d6f0efd82b2401f98c8b10140d7177`. Plan path:
`docs/plans/host-tcp-ingress.md`.

## Agent handoff protocol

1. Run `git status --short`, `git branch --show-current`, and
   `git log --oneline 57eeebcbc1d6f0efd82b2401f98c8b10140d7177..HEAD`.
   Read this plan and the [planning workflow](../workflows/planning.md).
2. Run `git diff 57eeebcbc1d6f0efd82b2401f98c8b10140d7177..HEAD` and
   inspect any uncommitted changes before resuming. Skip a checkpoint marked
   Done when its commit and recorded evidence match the checkout.
3. Use the commands and fixture requirements under
   [Phases and acceptance](#phases-and-acceptance). Keep evidence in ignored
   local storage and update the checkpoint rows in place.

### Execution checkpoints

| Phase or item | Target | Commit or ref | Validation | Review | Status |
| --- | --- | --- | --- | --- | --- |
| Design | Loopback publications and exact firewall grants | `4126fdd` | Pinned sources, plan links, and diff checked | Independent design and combined plan reviews passed | Done |
| P1 | Wire the setting into the supported launch workflow | Pending | Focused checks and effective Compose models | Implementation and security review | Pending |
| P2 | Qualify and document host ingress | Pending | Both engines, upgrade, and denied paths | Final combined review | Pending |

#### Open findings and next action

- Resume at P1 when implementation is authorized. Live BlueBubbles and Apple
  account setup are outside the current request.

## Current behavior

The WebApp proxy publishes a host-loopback port and connects to the fixed
Hermes WebApp backend at `<prefix>.85.2:9120`. The agent namespace admits new
WebApp traffic only from the proxy's backend address. Funnel and onion use
separate frontends. The current host integration grants control connections
initiated by Hermes. See the [network architecture](../architecture.md#network-and-execution-boundaries)
and [local integration settings](../configuration.md#local-inference-and-http-mcp).

The bundled BlueBubbles adapter in Hermes v0.23.4, source
`8fc0374447313e276f6b9a2764bfc750190c966a`, binds a webhook at
`127.0.0.1:8645` by default. It advertises `localhost` for a wildcard or
loopback bind and includes the listener port and a password query parameter.
The adapter uses the same server password for outgoing REST requests and
checks it on incoming webhooks. The Mac's loopback and the agent namespace's
loopback are separate. Confirm this contract in
`reference_repos/hermes-agent/plugins/platforms/bluebubbles/adapter.py` and the
[packaged release provenance](hermes-upstream-prep.md#5-packaged-release-provenance).
HAProxy is pinned to 3.4.7 in `components/webapp/proxy.Dockerfile`.

## Proposed operator contract

- Add `HERMES_INTEGRATIONS_ALLOWED_INGRESS_PORTS` to the root `.env.example`.
  Match the existing `HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS` syntax and
  Compose precedence. The default is `none`. Otherwise accept a
  comma-separated list of decimal TCP ports from 1 to 65535, with whitespace
  trimmed and duplicates collapsed. Reject blank values, empty entries, and
  invalid ports. Each number maps the same host and Hermes backend port.

  ```dotenv
  HERMES_INTEGRATIONS_ALLOWED_INGRESS_PORTS=8645,18090
  ```

- Publish on IPv4 `127.0.0.1` on the engine host. The operator selects a port
  for each authenticated integration. Any host process can connect to every
  endpoint on each selected port. Always reject the WebApp backend port
  `9120` and the configured `WEBAPP_PORT`. Reject `8080` with onion enabled and
  `8443` with Funnel enabled because Podman binds local frontends on all proxy
  addresses. Check other stack-owned listeners on the proxy backend network
  before fixing the reserved ports. Use the existing preflight checks for
  Teep, other containers, and host process binding conflicts.
- Apply changes with `make down` followed by `make up`. Use `none` to
  remove all publications. With BlueBubbles on the engine host, include
  `8645` in the list and set `BLUEBUBBLES_WEBHOOK_HOST=0.0.0.0` and
  `BLUEBUBBLES_WEBHOOK_PORT=8645` in the Hermes launch profile. The host
  publication is still loopback-only. Keep
  `BLUEBUBBLES_SERVER_URL`, `BLUEBUBBLES_PASSWORD`, and
  `BLUEBUBBLES_ALLOWED_USERS` in the Hermes profile and use an exact outgoing
  grant for the separate BlueBubbles REST API port. A loopback-only REST
  listener on the engine host is reachable through Docker Desktop's host
  mapping. Native rootless Podman's outbound alias requires a reachable host
  interface. That limitation concerns the REST API and leaves the proposed
  callback publication on loopback.
- Defer remote callbacks, alternate bind addresses, protocol inspection,
  transport termination, and BlueBubbles on a multiplexed secondary profile.
  Secondary profiles share the primary listener and skip the dedicated bind.
  A BlueBubbles server on another machine is outside the host-loopback contract.

## Route and boundaries

Reuse HAProxy with one dedicated TCP frontend and a fixed backend per port on
the existing WebApp backend network. Compose interpolation substitutes scalar
values and a CSV setting cannot add entries to `ports`. For a nonempty list,
render one small, temporary Compose overlay with an explicit `host_ip`,
published port, TCP protocol, and target for each `webapp-proxy` publication.
Keep it for the serving command and preflight, and remove it on exit.
Rootless publication follows the host's unprivileged port floor. Port parsing
and bind permission are separate checks. Keep host binding in Compose and
reuse the existing proxy service. Publishing directly on `hermes` conflicts
with its shared network namespace. Publishing on `agent-net` would require
giving the namespace owner a publication network. Reuse the proxy that
already owns that network and the cross-engine forwarding logic.

Scope the proxy's outbound rule and the agent's inbound rule to the exact
existing backend addresses and selected ports. Reuse Docker's publication
interface check and Podman's loopback forwarder check on the proxy. Keep the
existing WebApp frontend, headers, authentication, origin checks, and browser
content policy. Keep TCP request bytes out of access logs, including the
BlueBubbles password in the callback URL. The proxy adds no application
authentication. The integration owns its listener and credentials.

Keep HAProxy as the sole managed member of `webapp-publish`. The Docker
publication interface also receives traffic from any container an engine
administrator attaches to that bridge. Engine administrators and changes to
the managed networks are outside the isolation boundary.

Keep executor mounts, namespace membership, and network rules as they are.
Reject any ingress port that also appears in this deployment's
`HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS` when serving starts. On Docker
Desktop, that outgoing grant could reach the new loopback publication.
Report the conflict without changing either setting. Keep the fixed proxy
backend on `<prefix>.85.2` so it cannot reach x402_treazury's loopback
listeners in the same namespace. Existing approved tool RPCs and Hermes's
SSH access remain separate from direct executor socket access. Preserve Tor
routing and the current separation of the proxy, Teep, and x402_treazury.
Validate that the effective publications, proxy config, and scoped firewall
rules use the same set of ports. The proxy must fail closed on a stale config.

The setting is absent from existing deployments. Keep the existing Compose
project, bind paths, volumes, credentials, and upgrade workflow. Maintenance
operations use the base model with the optional publication absent whenever
they do not serve ingress. Keep inspection, backups, credential repair,
wallet maintenance, and shutdown available with an invalid ingress value.

## Phases and acceptance

### P1. Publish the selected ports

- Parse the list using the existing host-port rules. Trace the normalized
  list through `make up`, preflight, proxy rendering, and the effective
  model. Keep Podman overlays last. Pass the same generated overlay to
  launch and to the separate Compose model built by `scripts/preflight.py`.
  Check that inspection of the serving model shows the same publications.
  Preserve raw model inspection when the policy is invalid. Verify all
  selected publications before starting the proxy. Pass the normalized list
  explicitly into the proxy and `agent-net` from the same launch input so a
  subsequent `.env` read cannot change the applied set. Keep generated listener
  configuration within the existing proxy render path. `make init` can
  render settings without acquiring a socket or starting a network service.
- Update `components/webapp/settings.py`, `proxy-start.py`, and the agent
  firewall in `components/network/network.py` as needed. Validate matching
  listener and firewall settings at startup with the existing fail-closed
  checks. Preserve the exact `9120` WebApp rule and the existing ingress
  frontends when the setting is empty.
- Use `make check` and focused tests in `tests/test_engine.py` or the nearest
  existing settings and firewall suites. Check enabled and disabled models,
  multiple ports with whitespace and duplicates, removal of one port,
  combinations with Funnel and onion, malformed inputs, reserved ports,
  conflicting host publications, and maintenance with invalid settings.
- Update the owning sections of [WebApp](../webapp.md),
  [architecture](../architecture.md), and [development](../development.md)
  alongside the code. Describe the setting in the WebApp guide alongside
  local ingress and link from [configuration](../configuration.md).
- Obtain an independent security review of the exact commit before lifecycle
  qualification. Trace both directions, failure paths, the full launch
  consumer chain, the raw byte stream, and existing WebApp trust boundaries.

### P2. Qualify, document, and review

- Extend an existing isolated ingress smoke fixture with two TCP listeners
  in Hermes's namespace and a simulated BlueBubbles server using a fixture
  password in the launch profile. Prove byte-for-byte delivery and distinct
  routing on both ports. Inspect the callback URL the adapter
  registers, and verify an authorized callback reaches Hermes while missing or
  wrong passwords return `401`. Gateway startup can succeed when webhook
  registration fails, so require delivery evidence. Verify logs omit the query
  secret. Use local fixtures with no Apple account, public publication, or
  spending.
- Run the focused fixture plus `make check`, `make test`,
  `make webapp-test`, and `make onion-test` on Docker Desktop, native Linux
  Docker, and rootless Podman. Select each engine with
  `CONTAINER_ENGINE=docker` or `CONTAINER_ENGINE=podman`. Reuse existing
  isolated projects and serialize shared subnets. Record engine, platform,
  Compose provider, and any coverage gaps.
- Test host loopback access and reject connections from the executor,
  non-loopback host interfaces, unauthorized namespaces, LAN, Funnel, and
  onion paths. Test the advertised `localhost` hostname on Docker Desktop
  against the IPv4 publication. Use positive controls for reachability probes
  from another host or a separate test network. Cover host-grant overlap,
  unrelated backend ports and service bind limits, Tor outage, missing or
  stopped listeners, proxy restart, and mismatched config. Verify that removing
  a port closes both new connections and a connection established before
  shutdown. Verify that the retained port works after startup and that
  setting `none` closes both publications. Check existing WebApp login,
  origins, and WebSockets. Verify that the host-port collision diagnostic
  identifies the new setting and that shutdown and repair work with an
  invalid value.
- Use a populated prior-release fixture with the documented
  [upgrade workflow](../../README.md#updates-and-backups). Check the unset
  default, enable, remove, and retry paths while comparing saved credentials
  and identity. Record the focused fixture command and evidence once added.
- Record qualification results in the owning guides. Keep this independent of
  the [treasury listener](changing-mcp-listeners.md),
  [read-only configuration](readonly-configuration.md),
  [browser content](webapp-interactive-content.md), and
  [alternate network topology](deferred/alternate-network-topologies.md) plans.
- Run a fresh independent combined review of
  `git diff 57eeebcbc1d6f0efd82b2401f98c8b10140d7177..HEAD` and reconcile all
  findings. Remove the plan after the checks and review pass, following the
  planning workflow.
