"""Compose handles dotenv interpolation; this module validates feature settings."""
from dataclasses import dataclass, field
from functools import cache
import io
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'components/network'))
sys.path.insert(0, str(ROOT / 'components/webapp'))
sys.path.insert(0, str(ROOT / 'scripts/vendor/dotenv'))
from addressing import (Addresses, DEFAULT_NETWORK_PREFIX, DEFAULT_PROJECT_NAME,
                        validate_network_prefix, validate_project_name)
from settings import Settings, proxy_config
from parser import parse_stream  # vendored python-dotenv parser, see scripts/vendor/dotenv/SOURCE.md


SELECTOR = 'CONTAINER_ENGINE'
ENGINES = ('docker', 'podman')
# Endpoint overrides that would point Podman, or the Compose provider that
# `podman compose` starts, at another engine. `podman compose` passes an
# inherited DOCKER_HOST to the provider even with --remote=false.
PODMAN_OVERRIDES = ('DOCKER_HOST', 'DOCKER_CONTEXT', 'CONTAINER_HOST', 'CONTAINER_CONNECTION')
_AMBIENT_OVERRIDES = []
# The nonempty space keeps Compose from expanding TEEP_SERVE_ARGS and
# parses as no arguments after the Teep command's fixed `serve` word.
TEEP_RENDER_PLACEHOLDERS = {'PRIVATE_HERMES_TEEP_PORT_OVERRIDE': '8337',
                            'PRIVATE_HERMES_TEEP_ARGS_OVERRIDE': ' '}
# Partial-model Compose calls omit optional overlays (such as Funnel and
# sidecars). Pair COMPOSE_IGNORE_ORPHANS=true with COMPOSE_REMOVE_ORPHANS=false
# so Docker Compose v2 neither warns about containers from omitted overlays nor
# fails when COMPOSE_REMOVE_ORPHANS=true is exported in the environment.
IGNORE_ORPHANS_ENV = {
    'COMPOSE_IGNORE_ORPHANS': 'true',
    'COMPOSE_REMOVE_ORPHANS': 'false',
}
MAINTENANCE_PLACEHOLDERS = {
    'WEBAPP_TERMINAL_ENVIRONMENT': 'code',
    'TOR_ONION_ENABLED': 'false',
    'TAILSCALE_FUNNEL_ENABLED': 'false',
    'WEBAPP_EXTERNAL_CONTENT': 'off',
    'WEBAPP_BIND': '127.0.0.1',
    'WEBAPP_PORT': '9120',
    'WEBAPP_USERNAME': 'admin',
    'TAILSCALE_FUNNEL_HOST': '',
    'TAILSCALE_FUNNEL_PORT': '443',
    'TAILSCALE_HOSTNAME': 'private-hermes',
    **TEEP_RENDER_PLACEHOLDERS,
}


class EngineError(RuntimeError):
    pass


def missing_engine_error(selected=None):
    selected = engine() if selected is None else selected
    if selected == 'docker':
        return EngineError(
            'The docker command was not found on PATH. '
            'Start Docker Desktop (with WSL integration enabled on Windows) or install Docker Engine, '
            'or set CONTAINER_ENGINE=podman.'
        )
    return EngineError(
        'The podman command was not found on PATH. '
        'Install Podman 5.4 or later, or set CONTAINER_ENGINE=docker.'
    )


def require_engine_executable(selected=None):
    """Ensure the selected engine executable is available on PATH."""
    selected = engine() if selected is None else selected
    executable = 'docker' if selected == 'docker' else 'podman'
    if shutil.which(executable) is None:
        raise missing_engine_error(selected)


def subprocess_exit(error):
    """Print any captured diagnostic from a failed subprocess and exit without a traceback."""
    if error.returncode == 127:
        try:
            require_engine_executable()
        except EngineError as missing:
            raise SystemExit(str(missing)) from None
    code = error.returncode or 1
    stdout = ''
    if error.stdout:
        raw_stdout = error.stdout.decode('utf-8', 'replace') if isinstance(error.stdout, bytes) else error.stdout
        stdout = raw_stdout.strip()
    if error.stderr is None:
        if stdout:
            print(stdout, file=sys.stderr)
        raise SystemExit(code) from None
    stderr = error.stderr.decode('utf-8', 'replace') if isinstance(error.stderr, bytes) else error.stderr
    detail = stderr.strip() or stdout
    print(detail or f'Command failed with exit status {code}.', file=sys.stderr)
    raise SystemExit(code) from None


def _output(*args):
    try:
        return subprocess.run(args, cwd=ROOT, text=True, capture_output=True, check=True).stdout
    except FileNotFoundError:
        require_engine_executable()
        raise
    except subprocess.CalledProcessError as error:
        if error.returncode == 127:
            require_engine_executable()
        raise


def _configured_env_paths(path=None, root=None):
    base = ROOT if root is None else Path(root)
    if path is not None:
        if isinstance(path, (tuple, list)):
            return tuple(Path(entry) for entry in path)
        return (Path(path),)
    env_files = os.environ.get('COMPOSE_ENV_FILES', '')
    entries = [entry.strip() for entry in env_files.split(',') if entry.strip()]
    if not entries:
        return (base / '.env',)
    return tuple(Path(entry) if Path(entry).is_absolute() else base / entry for entry in entries)


def read_env_binding(key, path=None, *, root=None, error_type=ValueError):
    if key in os.environ:
        return os.environ[key], 'the environment'
    value, source = None, None
    for candidate in _configured_env_paths(path, root=root):
        try:
            text = candidate.read_text(encoding='utf-8')
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as error:
            raise error_type(
                f'Cannot read {candidate}: {getattr(error, "strerror", None) or error.__class__.__name__}'
            ) from None
        for binding in parse_stream(io.StringIO(text)):
            if binding.error:
                raise error_type(f'{candidate}, line {binding.original.line}: not a valid assignment')
            if binding.key == key:
                value = binding.value if binding.value is not None else ''
                source = str(candidate)
    return value, source


def read_selector(path=None):
    """Return the engine that CONTAINER_ENGINE selects: docker or podman.

    An exported value takes precedence over the Compose env files (default .env).
    Without either, the engine is Docker. A blank or other value is an error,
    never a fallback. Only this key is read; nothing is exported or interpolated.
    """
    value, source = read_env_binding(SELECTOR, path=path, error_type=EngineError)
    if value is None:
        return 'docker'
    if value not in ENGINES:
        raise EngineError(f'{SELECTOR} in {source} must be docker or podman')
    return value


@cache
def engine():
    """Return the selected engine. With Podman, remove endpoint overrides.

    The overrides are removed from this process's environment, so every child
    command and the Compose provider use the local rootless Podman. They are
    recorded, and a networked launch refuses to start while they are set.
    """
    selected = read_selector()
    if selected == 'podman':
        for name in PODMAN_OVERRIDES:
            if name in os.environ:
                _AMBIENT_OVERRIDES.append(name)
                del os.environ[name]
    return selected


def engine_command():
    """The engine command: the Docker CLI, or local Podman."""
    return ['docker'] if engine() == 'docker' else ['podman', '--remote=false']


def compose_base():
    return [*engine_command(), 'compose']


def _version(text):
    parts = text.strip().lstrip('v').split('-')[0].split('.')
    try:
        return tuple(int(part) for part in parts[:3])
    except ValueError:
        return (0,)


@cache
def check_engine():
    """Check the selected engine before a networked launch.

    Docker: the endpoint is Docker Engine 28+ (not Podman behind a docker
    command), with Compose 2.36+. Podman: local and rootless, 5.4+, its user API
    socket exists, its Compose provider is Docker Compose 2.36+, and no endpoint
    override is set.
    """
    if engine() == 'podman':
        if _AMBIENT_OVERRIDES:
            raise EngineError('Unset ' + ', '.join(_AMBIENT_OVERRIDES) + ' before starting the stack with Podman: '
                              'the stack runs on the local rootless Podman only.')
        try:
            info = json.loads(_output(*engine_command(), 'info', '--format', 'json'))
        except FileNotFoundError as error:
            raise missing_engine_error('podman') from error
        except (OSError, subprocess.CalledProcessError, ValueError) as error:
            raise EngineError('The podman command is required with CONTAINER_ENGINE=podman.') from error
        host = info.get('host') or {}
        if not (host.get('security') or {}).get('rootless'):
            raise EngineError('Podman must run rootless: rootful bridge gateways are host addresses.')
        if _version((info.get('version') or {}).get('Version', '')) < (5, 4, 0):
            raise EngineError('Podman 5.4 or later is required.')
        if not (host.get('remoteSocket') or {}).get('exists'):
            raise EngineError('Enable the user Podman API socket: systemctl --user enable --now podman.socket')
        try:
            provider = subprocess.run([*engine_command(), '--log-level=debug', 'compose', 'version'],
                                      cwd=ROOT, text=True, capture_output=True, check=True,
                                      env={**os.environ, 'PODMAN_COMPOSE_WARNING_LOGS': 'true'})
        except FileNotFoundError as error:
            raise missing_engine_error('podman') from error
        except (OSError, subprocess.CalledProcessError) as error:
            raise EngineError('podman compose needs Docker Compose 2.36 or later as its provider.') from error
        if 'Docker Compose' not in provider.stdout or _version(provider.stdout.rsplit(' ', 1)[-1]) < (2, 36, 0):
            raise EngineError('podman compose needs Docker Compose 2.36 or later as its provider '
                              '(PODMAN_COMPOSE_PROVIDER or compose_providers in containers.conf).')
        return info, provider.stderr
    reaches_podman = EngineError('The docker command reaches Podman. Set CONTAINER_ENGINE=podman to use Podman.')
    try:
        if _output('docker', '--version').lower().startswith('podman'):
            raise reaches_podman
        components = json.loads(_output('docker', 'version', '--format', '{{json .Server.Components}}'))
        server = _output('docker', 'version', '--format', '{{.Server.Version}}')
    except FileNotFoundError as error:
        raise missing_engine_error('docker') from error
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        raise EngineError('Docker Engine is required with CONTAINER_ENGINE=docker.') from error
    names = [entry.get('Name') for entry in components or [] if isinstance(entry, dict)]
    if 'Podman Engine' in names:
        raise reaches_podman
    if _version(server) < (28, 0, 0):
        raise EngineError('Docker Engine 28 or later is required.')
    if _version(_output('docker', 'compose', 'version', '--short')) < (2, 36, 0):
        raise EngineError('Docker Compose 2.36 or later is required.')


def prepare_launch(command, model, *, build_missing=False):
    """Prepare engine-specific network prerequisites for a launch."""
    check_engine()
    if model is None:
        return
    ensure_networks(model)
    tor = model['services'].get('tor')
    if tor is None:
        return
    environment = tor.get('environment') or {}
    host_requested = (
        environment.get('HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS', 'none').strip() != 'none'
        or environment.get('SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS', 'none').strip() != 'none'
    )
    lan_requested = (
        environment.get('HERMES_INTEGRATIONS_LAN_ENDPOINTS', 'none').strip() != 'none'
        or environment.get('SIDECAR_INTEGRATIONS_LAN_ENDPOINTS', 'none').strip() != 'none'
    )
    platform = engine()
    if platform == 'docker' and lan_requested and docker_desktop():
        platform = 'docker-desktop'
    address = None
    if host_requested:
        if build_missing and not engine_image_available(tor['image']):
            subprocess.run([*command, 'build', 'tor'], cwd=ROOT, check=True)
        if platform == 'podman':
            uplink = model['networks']['tor-uplink']['name']
            address = engine_host_address(tor['image'], uplink, '--hosts-file=none')
        else:
            address = engine_host_address(tor['image'], 'none')
    procfs = ''
    if address is not None or (lan_requested and platform != 'docker'):
        procfs = 'unmask=/proc/sys' if platform == 'podman' else 'systempaths=unconfined'
    os.environ.update(PRIVATE_HERMES_NETWORK_PLATFORM=platform,
                      PRIVATE_HERMES_ENGINE_HOST_ADDRESS=str(address) if address is not None else '',
                      PRIVATE_HERMES_TOR_PROCFS_OPTION=procfs)


def docker_desktop():
    result = subprocess.run([*engine_command(), 'info', '--format', '{{.OperatingSystem}}'],
                            cwd=ROOT, text=True, capture_output=True)
    return result.returncode == 0 and result.stdout.strip() == 'Docker Desktop'


def engine_image_available(image):
    result = subprocess.run([*engine_command(), 'image', 'inspect', image],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return result.returncode == 0


def engine_host_address(image, network, *options):
    # Podman's host mapping depends on the bridge and rootless uplink. Its
    # probe supplies an empty base hosts file so inherited entries cannot win.
    result = subprocess.run([*engine_command(), 'run', '--rm', '--pull', 'never',
                             '--network', network, *options, '--read-only', '--cap-drop', 'ALL',
                             '--security-opt', 'no-new-privileges', '--add-host',
                             'private-hermes-engine-host:host-gateway', '--entrypoint', 'awk',
                             image, '$2 == "private-hermes-engine-host" && $1 !~ /:/ {print $1}',
                             '/etc/hosts'], cwd=ROOT, text=True, capture_output=True)
    if result.returncode:
        return None
    try:
        address = ipaddress.IPv4Address(result.stdout.strip())
    except ValueError:
        return None
    return None if address.is_loopback else address


def remove_networks(command):
    """On Podman, remove the project networks that Compose `down` left.

    The full model covers networks left by older launches. Only networks with
    this project's Compose label are removed. A failure is reported and does
    not block shutdown.
    """
    if engine() != 'podman':
        return
    try:
        config = json.loads(_output(*command, '--profile', '*', 'config', '--format', 'json'))
    except (EngineError, OSError, subprocess.CalledProcessError, ValueError) as error:
        print(f'Could not list the project networks to remove: {error}', file=sys.stderr, flush=True)
        return
    for network in (config.get('networks') or {}).values():
        if network.get('external'):
            continue
        name = network['name']
        found = subprocess.run([*engine_command(), 'network', 'inspect', name], cwd=ROOT, text=True, capture_output=True)
        if found.returncode != 0:
            continue
        labels = json.loads(found.stdout)[0].get('labels') or {}
        if labels.get('com.docker.compose.project') != config['name']:
            continue
        removed = subprocess.run([*engine_command(), 'network', 'rm', name], cwd=ROOT, text=True, capture_output=True)
        if removed.returncode:
            print(f'Could not remove Podman network {name}: {removed.stderr.strip()}', file=sys.stderr, flush=True)


def ensure_networks(config):
    """On Podman, create the project's networks with their declared options.

    Compose creates networks through Podman's Docker-compatible API, which sets
    only isolate=true and drops other bridge options such as isolate=strict and
    no_default_route. Networks created here carry Compose's labels, so Compose
    adopts them and `down` removes them. An existing network without the
    declared options stops startup.
    """
    if engine() != 'podman':
        return
    for key, network in (config.get('networks') or {}).items():
        if network.get('external'):
            continue
        name = network['name']
        options = {option: str(value) for option, value in (network.get('driver_opts') or {}).items()}
        subnets = sorted(entry['subnet'] for entry in (network.get('ipam') or {}).get('config') or []
                         if 'subnet' in entry)
        internal = bool(network.get('internal'))
        if options.get('isolate') != 'strict':
            # Without strict isolation, netavark forwards from other networks.
            raise RuntimeError(f'Network {key} has no isolate: strict for Podman. Declare it in compose.podman.yaml.')
        found = subprocess.run([*engine_command(), 'network', 'inspect', name], cwd=ROOT, text=True, capture_output=True)
        if found.returncode == 0:
            actual = json.loads(found.stdout)[0]
            labels = actual.get('labels') or {}
            if (actual.get('driver') != 'bridge' or labels.get('com.docker.compose.project') != config['name']
                    or labels.get('com.docker.compose.network') != key):
                raise RuntimeError(f'Podman network {name} is not a bridge network of this project. '
                                   'Remove it or choose another project name.')
            actual_options = actual.get('options') or {}
            actual_subnets = sorted(entry['subnet'] for entry in actual.get('subnets') or [])
            if (any(actual_options.get(option) != value for option, value in options.items())
                    or bool(actual.get('internal')) != internal
                    or (subnets and actual_subnets != subnets)):
                raise RuntimeError(f'Podman network {name} does not have the options the stack declares. '
                                   'Run make down so that it is created again.')
            continue
        arguments = [*engine_command(), 'network', 'create',
                     '--label', f"com.docker.compose.project={config['name']}",
                     '--label', f'com.docker.compose.network={key}']
        if internal:
            arguments.append('--internal')
        for subnet in subnets:
            arguments += ['--subnet', subnet]
        for option, value in options.items():
            arguments += ['--opt', f'{option}={value}']
        subprocess.run([*arguments, name], cwd=ROOT, text=True, capture_output=True, check=True)


def compose_files(funnel, extra=()):
    """Return Compose file arguments. The Podman files must stay last."""
    files = ['compose.yaml', *(['compose.funnel.yaml'] if funnel else []), *extra]
    if engine() == 'podman':
        files += ['compose.podman.yaml', *(['compose.podman.funnel.yaml'] if funnel else [])]
    return [argument for name in files for argument in ('-f', name)]


def settings(extra=(), options=(), *, allow_unused_teep=False, env=None):
    """Read deployment settings and return any command prefix needed for this launch."""
    command = [*compose_base(), *compose_files(False, extra), *options, 'config', '--format', 'json']
    extra_env = [f'{name}={value}' for name, value in (env or {}).items()]
    prefix = ['env', *extra_env, *(f'{name}=' for name in TEEP_RENDER_PLACEHOLDERS)]
    result = subprocess.run(prefix + command, cwd=ROOT, text=True, capture_output=True)
    if result.returncode == 127:
        require_engine_executable()
    if result.returncode and allow_unused_teep:
        # Compose parses commands and ports for unselected services too. Retry
        # with placeholders only when reading a managed launch that omits Teep.
        disabled = ['env', *extra_env, *(f'{name}={value}' for name, value in TEEP_RENDER_PLACEHOLDERS.items())]
        retry = subprocess.run(disabled + command, cwd=ROOT, text=True, capture_output=True)
        if retry.returncode == 0:
            config = Settings.read(json.loads(retry.stdout)['x-deployment'])
            if not config.teep:
                return config, disabled
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip()
                           or 'Compose could not render the deployment settings.')
    return Settings.read(json.loads(result.stdout)['x-deployment']), prefix


def compose(config, all_ingress=False, extra=()):
    return [*compose_base(), *compose_files(config.funnel or all_ingress, extra)]


def configured_env_value(key, default='', path=None):
    """Read one key from process environment or Compose env files without exporting it."""
    value, _ = read_env_binding(key, path=path, error_type=ValueError)
    return value or default


def local_image(component, path=None):
    """Return the local image tag for a component in the configured project."""
    prefix = os.environ.get('IMAGE_PREFIX', '').strip()
    if not prefix:
        prefix = configured_env_value('COMPOSE_PROJECT_NAME', DEFAULT_PROJECT_NAME, path=path)
    return f'{prefix}-{component}:local'


def _atomic_write_text(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def command_env_prefix(command):
    """Return the leading `env` prefix (single-token options and KEY=VALUE assignments)."""
    if not command or command[0] != 'env':
        return []
    index = 1
    while index < len(command):
        token = command[index]
        if token == '--':
            return list(command[:index + 1])
        if token.startswith('-') or '=' in token:
            index += 1
            continue
        break
    return list(command[:index]) if index > 1 else []


def maintenance_compose(all_ingress=False, executor_build=False, extra=(), *,
                        allow_invalid_network=True, validate_project=False, env=None, env_path=None):
    # These operations must not start ingress, inference or the agent with
    # placeholders. Actual treasury policy remains in its mounted configuration.
    # Compose still interpolates unused services and publications.
    overrides = dict(MAINTENANCE_PLACEHOLDERS)
    extra_env = dict(env or {})
    if validate_project:
        if 'COMPOSE_PROJECT_NAME' in extra_env:
            project = extra_env['COMPOSE_PROJECT_NAME']
        else:
            project = configured_env_value('COMPOSE_PROJECT_NAME', DEFAULT_PROJECT_NAME, path=env_path)
        validate_project_name(project)
    if allow_invalid_network:
        overrides['NETWORK_PREFIX'] = DEFAULT_NETWORK_PREFIX
    else:
        prefix = extra_env.get('NETWORK_PREFIX')
        if prefix is None:
            prefix = configured_env_value('NETWORK_PREFIX', DEFAULT_NETWORK_PREFIX, path=env_path)
        validate_network_prefix(prefix)
    if not executor_build:
        # Saved-state inspection/shutdown do not select or build an executor.
        # An invalid optional desktop preference must not block those operations.
        overrides['COMPUTER_USE_ENABLED'] = 'false'
    if not all_ingress:
        # Optional ingress and sidecar overlays are omitted, so running
        # ingress or sidecar containers must not trigger false orphan warnings
        # or conflict with an exported COMPOSE_REMOVE_ORPHANS=true.
        overrides.update(IGNORE_ORPHANS_ENV)
    overrides.update(extra_env)
    return ['env', *(f'{key}={value}' for key, value in overrides.items()),
            *compose_base(), *compose_files(all_ingress, extra)]


def maintenance_command(launch):
    if launch.action in ('build', 'logs', 'ps', 'top', 'port', 'exec', 'stop', 'down', 'rm', 'kill', 'pause', 'unpause'):
        return True
    # Explicit networkless maintenance jobs; do not normalize arbitrary launches.
    return launch.action == 'run' and launch.no_deps and launch.targets[0] in (
        'hermes-config', 'setup-storage', 'mcp-config', 'onion-inspect', 'onion-init',
        'x402_treazury-inspect', 'x402_treazury-admin')


def render(config, *, onion_host=None):
    if config.onion:
        if onion_host is None:
            from onion_address import saved_address
            onion_host = saved_address()
    else:
        onion_host = ''
    addresses = Addresses(config.network_prefix)
    proxy_path = ROOT / 'config/webapp/proxy.cfg'
    _atomic_write_text(
        proxy_path,
        proxy_config(config, loopback_forwarder=engine() == 'podman', onion_host=onion_host),
        mode=0o644,
    )
    network_dir = ROOT / 'config/network'
    network_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(network_dir, 0o755)
    _atomic_write_text(
        network_dir / 'hermes-resolv.conf',
        f'nameserver {addresses.tor_agent_route}\noptions timeout:5 attempts:2\n',
        mode=0o644,
    )
    _atomic_write_text(
        network_dir / 'executor-resolv.conf',
        f'nameserver {addresses.tor_executor_route}\noptions timeout:5 attempts:2\n',
        mode=0o644,
    )
    _atomic_write_text(
        network_dir / 'sidecar-resolv.conf',
        f'nameserver {addresses.tor_sidecar_route}\noptions timeout:5 attempts:2\n',
        mode=0o644,
    )


# Compose global options that the stack.py passthrough accepts before the subcommand.
GLOBAL_OPTIONS = {'-p': 'project', '--project-name': 'project', '--profile': 'profile', '-f': 'file',
                  '--file': 'file', '--env-file': 'env', '--project-directory': 'directory'}
# Compose subcommands that create no network.
NO_NETWORKS = ('config', 'ps', 'ls', 'logs', 'top', 'port', 'images', 'version', 'events', 'exec', 'stop',
               'down', 'rm', 'kill', 'pause', 'unpause', 'build', 'pull', 'push', 'cp', 'wait', 'attach',
               'stats', 'commit', 'export', 'volumes')
# `run` options that take a value, so that the service name can be found.
RUN_VALUE_OPTIONS = ('--entrypoint', '-v', '--volume', '-e', '--env', '--env-from-file', '-u', '--user', '--name',
                     '-w', '--workdir', '-p', '--publish', '-l', '--label', '--cap-add', '--cap-drop', '--pull')
# Only known zero-argument flags may be skipped while finding the service.
# A future option must never classify its value as an offline service. Reject
# unknown options before mutation; native Compose still validates their values.
RUN_FLAG_OPTIONS = ('--build', '-d', '--detach', '--dry-run', '-i', '--interactive', '--no-deps',
                    '--no-recreate', '-T', '--no-tty', '-q', '--quiet', '--quiet-build', '--quiet-pull',
                    '--remove-orphans', '--rm', '-P', '--service-ports', '--use-aliases')


def _run_target(rest, volumes):
    """Find the service and launch flags before a run's container command."""
    arguments, no_deps, dry_run = iter(rest[1:]), False, None
    build = remove_orphans = False
    for value in arguments:
        if value == '--':
            return next(arguments, None), no_deps, dry_run, build, remove_orphans
        if not value.startswith('-'):
            return value, no_deps, dry_run, build, remove_orphans
        name, equals, operand = value.partition('=')
        if name in RUN_VALUE_OPTIONS:
            value = operand if equals else next(arguments, None)
            if value is None:
                return None, no_deps, dry_run, build, remove_orphans
            if name in ('-v', '--volume'):
                volumes.append(value)
        elif name in RUN_FLAG_OPTIONS:
            if name == '--no-deps':
                no_deps = not equals or operand in ('true', '1', 't', 'T', 'TRUE', 'True')
            elif name == '--dry-run':
                dry_run = _compose_flag_enabled(value)
            elif name == '--build':
                build = _compose_flag_enabled(value)
            elif name == '--remove-orphans':
                remove_orphans = _compose_flag_enabled(value)
        elif not value.startswith('--'):
            # Native shorthand clusters, e.g. -Te NAME=value or -eNAME=value.
            # A value-taking option consumes the rest of the token or the next.
            for index, letter in enumerate(value[1:], start=1):
                short = '-' + letter
                if short in RUN_VALUE_OPTIONS:
                    attached = value[index + 1:]
                    operand = attached.removeprefix('=') if attached else next(arguments, None)
                    if operand is None:
                        return None, no_deps, dry_run, build, remove_orphans
                    if short == '-v':
                        volumes.append(operand)
                    break
                if short not in RUN_FLAG_OPTIONS:
                    raise ValueError(f'Unsupported Compose run option {short}; use separate supported flags.')
        else:
            raise ValueError(f'Unsupported Compose run option {name}.')
    return None, no_deps, dry_run, build, remove_orphans


def _compose_flag_enabled(value):
    # Go/pflag's accepted false spellings; malformed values fail in Compose.
    return value.partition('=')[2] not in ('false', 'False', 'FALSE', '0', 'f', 'F')


# These are creation options whose operands must not be mistaken for services.
CREATE_VALUES = ('--attach', '--no-attach', '--exit-code-from', '--pull', '--scale',
                 '-t', '--timeout', '--wait-timeout')
CREATE_FLAGS = ('--abort-on-container-exit', '--abort-on-container-failure',
                '--always-recreate-deps', '--attach-dependencies', '--build', '-d',
                '--detach', '--dry-run', '--force-recreate', '--menu', '--no-build',
                '--no-color', '--no-deps', '--no-log-prefix', '--no-recreate',
                '--no-start', '--quiet-build', '--quiet-pull', '--remove-orphans',
                '-V', '--renew-anon-volumes', '--timestamps', '--wait', '-y', '--yes')


@dataclass
class ComposeLaunch:
    action: str
    targets: list = field(default_factory=list)
    volumes: list = field(default_factory=list)
    scales: dict = field(default_factory=dict)
    no_deps: bool = False
    build: bool = False
    remove_orphans: bool = False
    dry_run: Optional[bool] = None
    project_name: Optional[str] = None
    env_path: Optional[tuple] = None


def parse_launch(rest):
    action = rest[0] if rest else ''
    launch = ComposeLaunch(action)
    if not action or action in NO_NETWORKS or action in ('start', 'restart'):
        return launch
    targets, volumes, scales = launch.targets, launch.volumes, launch.scales
    if action == 'run':
        target, launch.no_deps, launch.dry_run, launch.build, launch.remove_orphans = _run_target(rest, volumes)
        if target is None:
            raise ValueError('Compose run requires a service')
        targets.append(target)
    elif action in ('up', 'create'):
        arguments = iter(rest[1:])
        recreate_dependencies = False
        for value in arguments:
            if value == '--':
                targets.extend(arguments)
                break
            if not value.startswith('-'):
                targets.append(value)
                continue
            name, equals, operand = value.partition('=')
            if name in CREATE_VALUES:
                operand = operand if equals else next(arguments, None)
                if operand is None:
                    raise ValueError(f'{name} needs a value')
                if name == '--scale':
                    service, separator, count = operand.partition('=')
                    if not separator or not count.isdigit():
                        raise ValueError('Use --scale SERVICE=COUNT')
                    scales[service] = int(count)
            elif name in CREATE_FLAGS:
                if name == '--no-deps':
                    launch.no_deps = _compose_flag_enabled(value)
                elif name == '--build':
                    launch.build = _compose_flag_enabled(value)
                elif name == '--dry-run':
                    launch.dry_run = _compose_flag_enabled(value)
                elif name == '--always-recreate-deps':
                    recreate_dependencies = _compose_flag_enabled(value)
            else:
                raise ValueError(f'Unsupported Compose creation option {name}; use separate supported flags.')
        if launch.no_deps and recreate_dependencies:
            raise ValueError('Do not combine --no-deps and --always-recreate-deps')
    elif action == 'scale':
        for value in rest[1:]:
            name, separator, count = value.partition('=')
            if not separator or not count.isdigit() or name.startswith('-'):
                raise ValueError('Use Compose scale SERVICE=COUNT with explicit services')
            targets.append(name)
            scales[name] = int(count)
        if not targets:
            raise ValueError('Compose scale requires SERVICE=COUNT')
    else:
        raise ValueError(f'Unsupported Compose creation command {action}; use up, create or run.')
    return launch


def check_bind_sources(command, rest, *, dry_run=False):
    """Check required binds and return the effective model for container creation."""
    model, _ = inspect_launch(command, parse_launch(rest), dry_run=dry_run)
    return model


def inspect_launch(command, launch, *, dry_run=False, require_offline=False):
    """Render the selected services once and check the requirements for this operation."""
    action, targets = launch.action, launch.targets
    if not action or action in NO_NETWORKS:
        return None, False
    if action in ('start', 'restart'):
        return None, True
    if dry_run and not require_offline:
        return None, False
    model = json.loads(_output(*command, 'config', '--format', 'json',
                               *(['--', *targets] if targets else [])))
    services = model.get('services') or {}
    # Compose can create dependency networks even when --no-deps prevents
    # starting their containers. Check those dependencies before filtering.
    def networked(name):
        service = services.get(name, {})
        return service.get('network_mode') != 'none' or any(
            networked(dep) for dep in service.get('depends_on') or {})

    needs_networks = action != 'run' or networked(targets[0])
    if require_offline and needs_networks:
        raise ValueError('Offline maintenance jobs require network_mode: none for the job and its dependencies. '
                         'Remove the networking/dependency override before running this job.')
    if dry_run:
        return None, False
    # A run override supersedes the target mount, never a dependency's mount.
    overrides = {}
    for volume in launch.volumes:
        parts = volume.split(':')
        if len(parts) == 1:
            overrides[parts[0]] = None  # anonymous volume
        elif len(parts) in (2, 3):
            source, destination = parts[:2]
            if source.startswith(('/', '.', '~')) or '/' in source:
                path = Path(source).expanduser()
                if not path.is_absolute():
                    # CLI run-volume sources use the invocation cwd, independently
                    # of --project-directory (verified with actual mounts).
                    path = ROOT / path
                overrides[destination] = str(path)
            else:
                overrides[destination] = None  # named volume
        else:
            raise ValueError('Unsupported Compose run volume syntax')
    launch_services = {}
    for name, service in services.items():
        if action != 'run' and launch.scales.get(name, service.get('scale', service.get('deploy', {}).get('replicas', 1))) == 0:
            continue
        if launch.no_deps and targets and name not in targets:
            continue
        launch_services[name] = service
        mounts = {mount['target'].replace('$$', '$'): mount for mount in service.get('volumes', [])}
        run_target = action == 'run' and name == targets[0]
        if run_target:
            for destination, source in overrides.items():
                mounts[destination] = {'type': 'bind', 'source': source,
                                       'bind': {'create_host_path': False}} if source else {'type': 'volume'}
        for destination, mount in mounts.items():
            if mount['type'] != 'bind' or mount.get('bind', {}).get('create_host_path', True):
                continue
            source = mount.get('source')
            if source and not (run_target and destination in overrides):
                source = source.replace('$$', '$')
            if not source or not Path(source).exists():
                raise RuntimeError(f'Required bind source missing for service {name}: {source}. '
                                   'Restore the source or run its documented initialization before launching.')
    model['services'] = launch_services
    return model, needs_networks


def split_passthrough(arguments):
    """Split `compose` passthrough arguments into (files, global options, dry run, rest, launch).

    The rest starts with the Compose subcommand. Files are returned apart so that
    the engine files stay last. An unsupported global option is an error: the
    wrapper must know the project and model a launch uses.
    """
    files, options, dry_run = [], [], False
    explicit_project, env_files, project_dir = None, [], None
    rest = list(arguments)
    while rest and rest[0].startswith('-'):
        argument = rest.pop(0)
        if argument == '--dry-run' or argument.startswith('--dry-run='):
            dry_run = _compose_flag_enabled(argument)
            options.append(argument)
            continue
        name, value = argument, None
        if argument.startswith('--') and '=' in argument:
            name, value = argument.split('=', 1)
        elif not argument.startswith('--') and len(argument) > 2:
            name, value = argument[:2], argument[2:].removeprefix('=')
        if name not in GLOBAL_OPTIONS:
            raise ValueError(f'Unsupported Compose global option {name}. Supported before the subcommand: '
                             + ', '.join(sorted(GLOBAL_OPTIONS)) + ', --dry-run.')
        if value is None:
            if not rest:
                raise ValueError(f'{name} needs a value')
            value = rest.pop(0)
        kind = GLOBAL_OPTIONS[name]
        if kind == 'file':
            files.append(value)
        else:
            options += [name, value]
            if kind == 'project':
                explicit_project = value
            elif kind == 'env':
                env_files.append(Path(value) if Path(value).is_absolute() else ROOT / value)
            elif kind == 'directory':
                project_dir = Path(value) if Path(value).is_absolute() else ROOT / value
    launch = parse_launch(rest)
    launch.project_name = explicit_project
    if env_files:
        launch.env_path = tuple(env_files)
    elif project_dir is not None:
        launch.env_path = (project_dir / '.env',)
    if launch.dry_run is not None:
        dry_run = launch.dry_run
    elif launch.action not in ('run', 'up', 'create', 'scale'):
        arguments = iter(rest[1:])
        for argument in arguments:
            if argument == '--':
                break
            name, equals, _ = argument.partition('=')
            if name in CREATE_VALUES:
                # A value spelled --dry-run is still an operand. Native pflag
                # consumes it, so it must neither skip real launch preparation
                # nor override an actual global dry-run flag.
                if not equals:
                    next(arguments, None)
                continue
            if argument == '--dry-run' or argument.startswith('--dry-run='):
                dry_run = _compose_flag_enabled(argument)
    return files, options, dry_run, rest, launch


def parse_hermes_profile_args(argv, env=None):
    """Extract an optional leading profile selector and forwarded Hermes CLI args."""
    args = list(argv)
    profile = None
    while args:
        first = args[0]
        if first in ('-p', '--profile'):
            if profile is not None:
                raise ValueError('Specify only one profile.')
            if len(args) < 2 or not args[1].strip():
                raise ValueError(f'Missing profile name for {first}.')
            profile = args[1].strip()
            args = args[2:]
        elif first.startswith('--profile='):
            if profile is not None:
                raise ValueError('Specify only one profile.')
            value = first.split('=', 1)[1].strip()
            if not value:
                raise ValueError('Profile name cannot be empty for --profile.')
            profile = value
            args = args[1:]
        else:
            break
    if profile is None:
        source = os.environ if env is None else env
        profile = source.get('PRIVATE_HERMES_PROFILE', '').strip()
    return profile, args


def running_hermes_compose(stopped_message):
    """Return the Compose prefix for an already-running hermes container."""
    command = maintenance_compose()
    require_engine_executable()
    running = subprocess.check_output(
        [*command, 'ps', '-q', '--status', 'running', 'hermes'],
        cwd=ROOT,
        text=True,
    ).strip()
    if not running:
        raise SystemExit(stopped_message)
    return command


def run_hermes_exec(command, container_args, *, interactive=True, **kwargs):
    """Run a command inside the running hermes container as UID/GID 10000."""
    terminal = [] if interactive and sys.stdin.isatty() and sys.stdout.isatty() else ['-T']
    return subprocess.run(
        [*command, 'exec', *terminal, '--user', '10000:10000', 'hermes', *container_args],
        cwd=ROOT,
        **kwargs,
    )


def exec_hermes_cli(subcommand, argv=None, *, stopped_message):
    """Run a native Hermes CLI subcommand inside the running container as UID/GID 10000."""
    profile, forwarded = parse_hermes_profile_args(sys.argv[1:] if argv is None else argv)
    command = running_hermes_compose(stopped_message)
    hermes_args = [f'--profile={profile}', subcommand, *forwarded] if profile else [subcommand, *forwarded]
    result = run_hermes_exec(command, ['/opt/hermes/.venv/bin/hermes', *hermes_args], interactive=True)
    return result.returncode


if __name__ == '__main__':
    # For the Makefile: print the selected Compose command.
    if sys.argv[1:] == ['compose-command']:
        try:
            # Make runs this command with its own environment: drop the
            # endpoint overrides there too, as engine() does for this process.
            prefix = ['env', *(f'--unset={name}' for name in PODMAN_OVERRIDES)] if engine() == 'podman' else []
            print(' '.join([*prefix, *compose_base()]))
        except EngineError as error:
            raise SystemExit(str(error)) from None
    else:
        raise SystemExit('usage: deployment.py compose-command')
