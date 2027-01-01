#!/usr/bin/env python3
"""Manage opt-in sidecars attached to sidecar-egress-net.

Usage: ./scripts/sidecars.py <name|custom/<name>> <up|down|build|reindex|ls|link|logs|ps|config> [args...]
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))

import deployment  # noqa: E402

NAME_RE = re.compile(r'^[a-z0-9][a-z0-9_-]*\Z')
SERVICE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*\Z')
SIDECAR_LABEL = 'private-hermes.sidecar'
SIDECAR_SPEC_LABEL = 'private-hermes.sidecar.spec'
ENV_REQUIRED_BUILTINS = frozenset({'gitlab', 'anymd', 'bibliotheque', 'library-curator'})
_BUILTIN_SERVICE_SPECS = {
    'anymd': 'anymd',
    'bibliotheque': 'bibliotheque',
    'gitlab-mcp': 'gitlab',
    'library-curator': 'library-curator',
    'signal-cli': 'signal',
}
ALLOWED_SHARED_VOLUMES = {'library-curator': frozenset({'library-drop'})}
_CURATOR_PREFIX_ENV = 'PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX'
_CURATOR_MAX_DEPTH = 16
_CURATOR_MAX_SEGMENT_BYTES = 200
_LIBRARY_PEER_DOCS = (
    ('anymd', 'ANYMD_DOCS_DIR'),
    ('bibliotheque', 'BIBLIOTHEQUE_DOCS_DIR'),
)
_LIBRARY_PEER_NAMES = frozenset(peer for peer, _ in _LIBRARY_PEER_DOCS)

USAGE = """Usage: ./scripts/sidecars.py <name|custom/<name>> <up|down|build|reindex|ls|link|logs|ps|config> [args...]

Built-in sidecars (under sidecars/<name>/):
  gitlab           zereight050/gitlab-mcp (port 3002)
  anymd            ghcr.io/sylphxai/anymd (port 8080)
  bibliotheque     bibliotheque HTTP MCP (port 8601)
  library-curator  curated library HTTP MCP (port 8602)
  signal           signal-cli HTTP JSON-RPC daemon (port 8085)

Custom sidecars:
  custom/<name> User-defined overlay under sidecars/custom/<name>/compose.yaml

Commands:
  up           Attach and start the sidecar on the running stack's sidecar-egress-net
  down         Stop and remove only this sidecar (make down also stops managed sidecars)
  build [...]  Build the sidecar image (for source-built overlays such as bibliotheque)
  reindex ...  Run bibliotheque scripts/reindex.py against mounted paths (bibliotheque only)
  ls           List /data/library in a fresh bibliotheque container (bibliotheque only)
  link [...]   Link a Signal device interactively (signal only)
  logs [...]   Show sidecar logs (passes extra flags to compose logs)
  ps           Show sidecar container status
  config       Validate the combined Compose configuration (defaults to --quiet)
"""


@dataclass(frozen=True)
class CoreModelInfo:
    project_name: str
    services: frozenset[str]
    volumes: frozenset[str]
    images: frozenset[str]


@dataclass(frozen=True)
class SidecarSpec:
    spec: str
    directory: Path
    compose_file: Path
    env_file: Path
    services: tuple[str, ...]
    build_services: tuple[str, ...]
    is_custom: bool
    build_args: tuple[str, ...] = ()


def validate_spec(spec: str) -> tuple[bool, str]:
    """Validate `<name>` or `custom/<name>` and return (is_custom, leaf_name)."""
    if '/' in spec:
        parts = spec.split('/')
        if len(parts) != 2 or parts[0] != 'custom' or not NAME_RE.match(parts[1]):
            raise ValueError(
                'Invalid sidecar name; use <name> for built-in sidecars '
                'or custom/<name> for custom sidecars (lowercase letters, digits, hyphens, underscores).'
            )
        return True, parts[1]
    if spec == 'custom' or not NAME_RE.match(spec):
        raise ValueError(
            'Invalid sidecar name; use <name> for built-in sidecars '
            'or custom/<name> for custom sidecars (lowercase letters, digits, hyphens, underscores).'
        )
    return False, spec


def parse_enabled_sidecars(raw: str | None) -> list[str]:
    """Parse comma-separated sidecar specs from ENABLED_SIDECARS."""
    if raw is None:
        return []
    text = raw.strip()
    if not text or text.lower() == 'none':
        return []
    seen: set[str] = set()
    specs: list[str] = []
    for part in text.split(','):
        item = part.strip()
        if not item:
            raise ValueError('ENABLED_SIDECARS contains an empty entry; use comma-separated names or leave empty.')
        validate_spec(item)
        if item not in seen:
            seen.add(item)
            specs.append(item)
    return specs


def read_enabled_sidecars(root: Path = ROOT) -> list[str]:
    """Read and parse ENABLED_SIDECARS using deployment.read_env_binding."""
    value, _ = deployment.read_env_binding('ENABLED_SIDECARS', root=root)
    return parse_enabled_sidecars(value)


def _env_file_flags(root: Path, env_file: Path) -> list[str]:
    flags: list[str] = []
    root_env = root / '.env'
    if root_env.is_file():
        flags += ['--env-file', str(root_env)]
    if env_file.is_file():
        flags += ['--env-file', str(env_file)]
    return flags


def _default_capture(command: list[str], root: Path = ROOT) -> str:
    deployment.require_engine_executable()
    return subprocess.run(command, cwd=root, check=True, text=True, capture_output=True).stdout


def _default_run(command: list[str], root: Path = ROOT) -> None:
    deployment.require_engine_executable()
    subprocess.run(command, cwd=root, check=True)


def _canonical_image_ref(ref: str) -> str:
    """Normalize a Docker/OCI image reference for collision comparison."""
    name = ref.strip()
    if not name:
        return ''
    digest = ''
    if '@' in name:
        name, digest = name.split('@', 1)
        digest = '@' + digest
    parts = name.split('/')
    if len(parts) == 1:
        registry, repo = 'docker.io', f'library/{parts[0]}'
    elif '.' in parts[0] or ':' in parts[0] or parts[0] == 'localhost':
        registry = parts[0].lower()
        if registry == 'index.docker.io':
            registry = 'docker.io'
        repo = '/'.join(parts[1:])
        if registry == 'docker.io' and '/' not in repo:
            repo = f'library/{repo}'
    else:
        registry, repo = 'docker.io', name
    last = repo.rsplit('/', 1)[-1]
    if not digest and ':' not in last:
        repo = f'{repo}:latest'
    return f'{registry}/{repo}{digest}'


def core_model_info(core_model: dict) -> CoreModelInfo:
    """Extract managed project name and protected core services, volumes, and built images."""
    project_name = (core_model.get('name') or '').strip()
    services_map = core_model.get('services') or {}
    volumes_map = core_model.get('volumes') or {}
    volumes: set[str] = set()
    for vol_key, vol_def in volumes_map.items():
        volumes.add(vol_key)
        if isinstance(vol_def, dict) and vol_def.get('name'):
            volumes.add(str(vol_def['name']))
    images: set[str] = set()
    for svc_def in services_map.values():
        if not isinstance(svc_def, dict) or not svc_def.get('build'):
            continue
        if svc_def.get('image'):
            images.add(_canonical_image_ref(str(svc_def['image'])))
        build = svc_def.get('build')
        if isinstance(build, dict):
            for tag in build.get('tags') or []:
                images.add(_canonical_image_ref(str(tag)))
    return CoreModelInfo(
        project_name=project_name,
        services=frozenset(services_map.keys()),
        volumes=frozenset(volumes),
        images=frozenset(images),
    )


def discover_sidecar(
    root: Path,
    spec: str,
    *,
    core: CoreModelInfo,
    capture_fn=None,
    require_env_file: bool = False,
) -> SidecarSpec:
    """Discover declared services in a sidecar overlay and validate service names."""
    is_custom, leaf = validate_spec(spec)
    directory = root / 'sidecars' / 'custom' / leaf if is_custom else root / 'sidecars' / leaf
    compose_file = directory / 'compose.yaml'
    env_file = directory / '.env'
    if not compose_file.is_file():
        raise ValueError(f'Sidecar {spec!r} not found (missing {compose_file.relative_to(root)}).')
    if require_env_file and (not is_custom) and spec in ENV_REQUIRED_BUILTINS and not env_file.is_file():
        raise ValueError(
            f'Missing {env_file.relative_to(root)} for sidecar {spec!r}. '
            f'Copy sidecars/{spec}/.env.example to sidecars/{spec}/.env (chmod 600) and fill in required values.'
        )

    cap = capture_fn or (lambda cmd: _default_capture(cmd, root))
    cmd = [
        *deployment.compose_base(),
        '--project-directory', str(root),
        *_env_file_flags(root, env_file),
        '-f', str(compose_file),
        'config', '--no-consistency', '--format', 'json',
    ]
    model = json.loads(cap(cmd))
    services_map = model.get('services') or {}
    if not isinstance(services_map, dict) or not services_map:
        raise ValueError(f'No services defined in {compose_file.relative_to(root)}.')

    services: list[str] = []
    build_services: list[str] = []
    for svc_name, svc_def in services_map.items():
        if not SERVICE_RE.match(svc_name):
            raise ValueError(
                f'Sidecar {spec!r} defines invalid service name {svc_name!r}; '
                'service names must start with an alphanumeric character.'
            )
        if svc_name in core.services:
            raise ValueError(
                f'Sidecar {spec!r} defines service {svc_name!r}, which conflicts with a core stack service.'
            )
        services.append(svc_name)
        if (svc_def or {}).get('build'):
            build_services.append(svc_name)

    return SidecarSpec(
        spec=spec,
        directory=directory,
        compose_file=compose_file,
        env_file=env_file,
        services=tuple(services),
        build_services=tuple(build_services),
        is_custom=is_custom,
    )


def validate_merged_sidecar_model(sidecar: SidecarSpec, merged_model: dict, core: CoreModelInfo) -> None:
    """Validate the effective merged Compose model for isolation and core-state safety."""
    services_map = merged_model.get('services') or {}
    volumes_map = merged_model.get('volumes') or {}
    for svc_name in sidecar.services:
        svc_def = services_map.get(svc_name) or {}
        net_mode = svc_def.get('network_mode')
        if net_mode != 'service:sidecar-egress-net':
            raise ValueError(
                f'Sidecar {sidecar.spec!r} service {svc_name!r} must set '
                f'network_mode: service:sidecar-egress-net in the effective model (found {net_mode!r}).'
            )
        if svc_def.get('privileged'):
            raise ValueError(
                f'Sidecar {sidecar.spec!r} service {svc_name!r} cannot run with privileged: true.'
            )
        cap_drop = [str(cap).upper() for cap in (svc_def.get('cap_drop') or [])]
        if 'ALL' not in cap_drop:
            raise ValueError(
                f'Sidecar {sidecar.spec!r} service {svc_name!r} must set cap_drop: [ALL].'
            )
        if svc_def.get('cap_add'):
            raise ValueError(
                f'Sidecar {sidecar.spec!r} service {svc_name!r} cannot add Linux capabilities (cap_add).'
            )
        if svc_def.get('volumes_from'):
            raise ValueError(
                f'Sidecar {sidecar.spec!r} service {svc_name!r} cannot use volumes_from.'
            )
        allowed_shared = frozenset() if sidecar.is_custom else ALLOWED_SHARED_VOLUMES.get(sidecar.spec, frozenset())
        for vol in svc_def.get('volumes') or []:
            if isinstance(vol, dict) and vol.get('type') == 'volume':
                src = vol.get('source')
                vol_def = volumes_map.get(src) if isinstance(src, str) else None
                resolved_name = vol_def.get('name') if isinstance(vol_def, dict) else None
                if src in core.volumes or (resolved_name and resolved_name in core.volumes):
                    canonical_ok = (
                        isinstance(src, str)
                        and src in allowed_shared
                        and (vol_def is None or isinstance(vol_def, dict))
                        and (
                            resolved_name is None
                            or (bool(core.project_name) and resolved_name == f'{core.project_name}_{src}')
                        )
                        and not (vol_def or {}).get('external')
                        and not (vol_def or {}).get('driver_opts')
                        and (vol_def or {}).get('driver') in (None, '', 'local')
                    )
                    if not canonical_ok:
                        raise ValueError(
                            f'Sidecar {sidecar.spec!r} service {svc_name!r} cannot mount core volume {src!r}.'
                        )
        build = svc_def.get('build')
        if build:
            out_tags = []
            if svc_def.get('image'):
                out_tags.append(str(svc_def['image']))
            if isinstance(build, dict):
                out_tags.extend(str(tag) for tag in (build.get('tags') or []))
            for tag in out_tags:
                if _canonical_image_ref(tag) in core.images:
                    raise ValueError(
                        f'Sidecar {sidecar.spec!r} service {svc_name!r} cannot overwrite core image {tag!r}.'
                    )


@contextmanager
def label_override(sidecar: SidecarSpec):
    """Yield a temporary Compose override tagging every sidecar service as managed."""
    override = {
        'services': {
            svc: {'labels': {SIDECAR_LABEL: 'true', SIDECAR_SPEC_LABEL: sidecar.spec}}
            for svc in sidecar.services
        }
    }
    fd, path = tempfile.mkstemp(prefix='.sidecar-override-', suffix='.json', dir=str(sidecar.directory))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(override, handle)
        yield Path(path)
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def _insert_env_flags(base_cmd: list[str], env_flags: list[str]) -> list[str]:
    if not env_flags:
        return list(base_cmd)
    idx = base_cmd.index('-f') if '-f' in base_cmd else len(base_cmd)
    return [*base_cmd[:idx], *env_flags, *base_cmd[idx:]]


def _pinned_env_prefix(
    config,
    prefix: list[str] | tuple[str, ...] = (),
    extra_env: dict[str, str] | None = None,
) -> list[str]:
    env_pin: list[str] = []
    if config is not None:
        env_pin = [
            'env',
            f'COMPOSE_PROJECT_NAME={config.project_name}',
            f'NETWORK_PREFIX={config.network_prefix}',
            *(f'{key}={value}' for key, value in deployment.IGNORE_ORPHANS_ENV.items()),
        ]
    elif extra_env:
        env_pin = ['env']
    if extra_env:
        for key, value in extra_env.items():
            env_pin.append(f'{key}={value}')
    return [*env_pin, *prefix]


def _extract_bind_source(model: dict, service_name: str, target: str) -> str | None:
    svc = (model.get('services') or {}).get(service_name)
    if not isinstance(svc, dict):
        return None
    for vol in svc.get('volumes') or []:
        if not isinstance(vol, dict) or vol.get('type') != 'bind':
            continue
        vol_target = vol.get('target')
        vol_source = vol.get('source')
        if (
            isinstance(vol_target, str)
            and vol_target.replace('$$', '$') == target
            and isinstance(vol_source, str)
            and vol_source
        ):
            return vol_source.replace('$$', '$')
    return None


def _compose_bind_source(
    root: Path,
    service_name: str,
    target: str,
    *,
    compose_file: Path,
    env_file: Path,
    config=None,
    prefix: list[str] | tuple[str, ...] = (),
    capture_fn=None,
) -> str | None:
    cap = capture_fn or (lambda cmd: _default_capture(cmd, root))
    cmd = [
        *_pinned_env_prefix(config, prefix),
        *deployment.compose_base(),
        '--project-directory', str(root),
        *_env_file_flags(root, env_file),
        '-f', str(compose_file),
        'config', '--no-consistency', '--format', 'json',
    ]
    model = json.loads(cap(cmd))
    return _extract_bind_source(model, service_name, target)


def _resolve_host_dir(root: Path, raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = root / path
    return Path(os.path.realpath(path))


def _valid_curator_subpath_parts(parts: tuple[str, ...]) -> bool:
    if len(parts) > _CURATOR_MAX_DEPTH:
        return False
    for seg in parts:
        if not seg or seg in ('.', '..') or seg.startswith('.'):
            return False
        if '\x00' in seg or '\\' in seg or any(ord(ch) < 32 or ord(ch) == 127 for ch in seg):
            return False
        try:
            seg_bytes = seg.encode('utf-8')
        except UnicodeEncodeError:
            return False
        if len(seg_bytes) > _CURATOR_MAX_SEGMENT_BYTES:
            return False
    return True


def derive_curator_library_prefix(
    root: Path,
    sidecar: SidecarSpec,
    *,
    config=None,
    prefix: list[str] | tuple[str, ...] = (),
    enabled_peers: frozenset[str] | None = None,
    capture_fn=None,
) -> str:
    """Derive library-curator's /data/library prefix from effective Compose bind sources.

    Returns '/data/library' when library-curator's /data/curated bind matches
    active anymd / bibliotheque /data/library binds, '/data/library/<rel>' when it is
    a valid subdirectory, or '' for standalone mode when unmapped, mismatched,
    or invalid.
    """
    curator_raw = _compose_bind_source(
        root,
        'library-curator',
        '/data/curated',
        compose_file=sidecar.compose_file,
        env_file=sidecar.env_file,
        config=config,
        prefix=prefix,
        capture_fn=capture_fn,
    )
    if not curator_raw:
        return ''
    curator_path = _resolve_host_dir(root, curator_raw)

    if enabled_peers is not None:
        selected_peers = [
            (peer, env_key) for peer, env_key in _LIBRARY_PEER_DOCS if peer in enabled_peers
        ]
    else:
        enabled_specs: list[str] = []
        try:
            enabled_specs = read_enabled_sidecars(root)
        except (ValueError, OSError):
            print(
                'Warning: could not read ENABLED_SIDECARS while deriving library-curator prefix; '
                'checking configured peer sidecar files.',
                file=sys.stderr,
            )
        enabled_set = set(enabled_specs)
        selected_peers = [
            (peer, env_key)
            for peer, env_key in _LIBRARY_PEER_DOCS
            if not enabled_set or peer in enabled_set
        ]

    peer_roots: list[tuple[str, Path]] = []
    for peer, env_key in selected_peers:
        peer_dir = root / 'sidecars' / peer
        peer_compose = peer_dir / 'compose.yaml'
        peer_env = peer_dir / '.env'
        if not peer_compose.is_file():
            continue
        if enabled_peers is None and not (peer_env.is_file() or os.environ.get(env_key)):
            continue
        try:
            raw = _compose_bind_source(
                root,
                peer,
                '/data/library',
                compose_file=peer_compose,
                env_file=peer_env,
                config=config,
                prefix=prefix,
                capture_fn=capture_fn,
            )
            if raw:
                peer_roots.append((peer, _resolve_host_dir(root, raw)))
        except (subprocess.CalledProcessError, OSError, ValueError, RuntimeError, json.JSONDecodeError):
            print(
                f'Warning: ignoring {peer} docs dir while deriving library-curator prefix '
                '(could not resolve peer Compose configuration).',
                file=sys.stderr,
            )

    if not peer_roots:
        return ''
    unique_roots = {path for _, path in peer_roots}
    if len(unique_roots) > 1:
        print(
            'Warning: ANYMD_DOCS_DIR and BIBLIOTHEQUE_DOCS_DIR resolve to different directories; '
            'library-curator will use standalone relative paths.',
            file=sys.stderr,
        )
        return ''

    docs_root = next(iter(unique_roots))
    try:
        rel = curator_path.relative_to(docs_root)
    except ValueError:
        return ''
    if rel == Path('.'):
        return '/data/library'
    parts = rel.parts
    if not _valid_curator_subpath_parts(parts):
        print(
            'Warning: CURATOR_DOCS_DIR relative path inside the document library contains '
            'disallowed or overly deep segments; library-curator will use standalone relative paths.',
            file=sys.stderr,
        )
        return ''
    return f"/data/library/{'/'.join(parts)}"


def sidecar_runtime_env(
    root: Path,
    sidecar: SidecarSpec,
    *,
    config=None,
    prefix: list[str] | tuple[str, ...] = (),
    enabled_peers: frozenset[str] | None = None,
    capture_fn=None,
) -> dict[str, str]:
    """Return wrapper-derived Compose interpolation overrides for a sidecar."""
    if sidecar.spec == 'library-curator' and not sidecar.is_custom:
        return {
            _CURATOR_PREFIX_ENV: derive_curator_library_prefix(
                root,
                sidecar,
                config=config,
                prefix=prefix,
                enabled_peers=enabled_peers,
                capture_fn=capture_fn,
            )
        }
    return {}


def sidecar_compose_command(
    root: Path,
    config,
    prefix: list[str],
    sidecar: SidecarSpec,
    override_file: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> list[str]:
    """Build a Compose command inheriting the managed project identity and network prefix."""
    extra = [str(sidecar.compose_file)]
    if override_file is not None:
        extra.append(str(override_file))
    base_cmd = deployment.compose(config, extra=extra)
    env_flags = _env_file_flags(root, sidecar.env_file)
    return [*_pinned_env_prefix(config, prefix, extra_env), *_insert_env_flags(base_cmd, env_flags)]


def sidecar_maintenance_command(root: Path, sidecar: SidecarSpec, project_name: str) -> list[str]:
    """Build a maintenance Compose command pinned to the core model's project identity."""
    base_cmd = deployment.maintenance_compose(all_ingress=True, extra=[str(sidecar.compose_file)])
    env_flags = _env_file_flags(root, sidecar.env_file)
    pinned = _insert_env_flags(base_cmd, env_flags)
    if project_name:
        return ['env', f'COMPOSE_PROJECT_NAME={project_name}', *pinned]
    return pinned


def validate_enabled_sidecars(
    root: Path,
    specs: list[str],
    config,
    prefix: list[str],
    core: CoreModelInfo,
    *,
    capture_fn=None,
) -> list[SidecarSpec]:
    """Discover and validate all enabled sidecars against the effective merged model."""
    cap = capture_fn or (lambda cmd: _default_capture(cmd, root))
    resolved: list[SidecarSpec] = []
    seen_services: dict[str, str] = {}
    seen_build_images: dict[str, str] = {}
    for spec in specs:
        sidecar = discover_sidecar(root, spec, core=core, capture_fn=cap, require_env_file=True)
        for svc in sidecar.services:
            if svc in seen_services:
                raise ValueError(
                    f'Duplicate sidecar service {svc!r} defined by both {seen_services[svc]!r} and {spec!r}.'
                )
            seen_services[svc] = spec
        cmd = sidecar_compose_command(root, config, prefix, sidecar)
        merged = json.loads(cap([*cmd, 'config', '--format', 'json']))
        validate_merged_sidecar_model(sidecar, merged, core)
        services_map = merged.get('services') or {}
        for svc in sidecar.services:
            svc_def = services_map.get(svc) or {}
            build = svc_def.get('build')
            if not build:
                continue
            out_tags = []
            if svc_def.get('image'):
                out_tags.append(str(svc_def['image']))
            if isinstance(build, dict):
                out_tags.extend(str(tag) for tag in (build.get('tags') or []))
            for tag in out_tags:
                canon = _canonical_image_ref(tag)
                if canon in seen_build_images and seen_build_images[canon] != spec:
                    raise ValueError(
                        f'Conflicting build image {tag!r} defined by both '
                        f'{seen_build_images[canon]!r} and {spec!r}.'
                    )
                seen_build_images[canon] = spec
        resolved.append(replace(sidecar, build_args=sidecar_build_args(sidecar, merged)))
    return resolved


def sidecar_build_args(sidecar: SidecarSpec, merged: dict) -> tuple[str, ...]:
    """Derive build arguments from the resolved runtime container environment."""
    if sidecar.spec != 'bibliotheque':
        return ()
    svc = (merged.get('services') or {}).get('bibliotheque') or {}
    env = svc.get('environment') or {}
    url = str(env.get('BIBLIOTHEQUE_EMBEDDING_BASE_URL') or '').strip()
    return ('--build-arg', f'BIBLIOTHEQUE_REMOTE_EMBEDDINGS={1 if url else 0}')


def build_enabled_sidecars(root: Path, config, prefix: list[str], sidecars: list[SidecarSpec], run_fn) -> None:
    """Build any source-built enabled sidecars before runtime startup."""
    for sidecar in sidecars:
        if not sidecar.build_services:
            continue
        cmd = sidecar_compose_command(root, config, prefix, sidecar)
        run_fn([*cmd, 'build', *sidecar.build_args, *sidecar.build_services])


def launch_sidecar(
    root: Path,
    config,
    prefix: list[str],
    sidecar: SidecarSpec,
    core: CoreModelInfo,
    *,
    action: str = 'up',
    extra: list[str] | tuple[str, ...] = (),
    run_fn=None,
    capture_fn=None,
    prepare: bool = False,
    enabled_peers: frozenset[str] | None = None,
) -> None:
    """Shared launch path for automatic startup and manual up, reindex, ls, and link."""
    runner = run_fn or (lambda c: _default_run(c, root))
    cap = capture_fn or (lambda c: _default_capture(c, root))
    if action == 'up':
        launch_args = ['up', '-d', '--no-deps', *sidecar.services]
        bind_args = ['up', '--no-deps', *sidecar.services]
    elif action == 'reindex':
        paths = list(extra) if extra else ['/data/library']
        launch_args = [
            'run', '--rm', '--no-deps', '--entrypoint', 'python3',
            sidecar.services[0], 'scripts/reindex.py', *paths,
        ]
        bind_args = launch_args
    elif action == 'ls':
        launch_args = [
            'run', '--rm', '--no-deps', '--entrypoint', 'ls',
            sidecar.services[0], '-la', '/data/library',
        ]
        bind_args = launch_args
    elif action == 'link':
        link_args = list(extra) if extra else ['-n', 'HermesAgent']
        launch_args = [
            'run', '--rm', '--no-deps',
            sidecar.services[0], '--config', '/var/lib/signal-cli', 'link', *link_args,
        ]
        bind_args = launch_args
    else:
        raise ValueError(f'Unsupported sidecar launch action: {action!r}')

    extra_env = (
        sidecar_runtime_env(
            root, sidecar, config=config, prefix=prefix, enabled_peers=enabled_peers, capture_fn=cap
        )
        if action == 'up'
        else None
    )
    override_ctx = label_override(sidecar) if action == 'up' else nullcontext(None)
    with override_ctx as ov:
        cmd = sidecar_compose_command(root, config, prefix, sidecar, override_file=ov, extra_env=extra_env)
        if prepare:
            deployment.check_engine()
        bind_model = deployment.check_bind_sources(cmd, bind_args)
        if prepare:
            deployment.prepare_launch(cmd, bind_model)
            _require_sidecar_net(cmd, root)
        # Validate the complete merged model (including scale: 0 services) right before launch.
        merged = json.loads(cap([*cmd, 'config', '--format', 'json']))
        validate_merged_sidecar_model(sidecar, merged, core)
        if action == 'link':
            existing_signal = cap([*cmd, 'ps', '-a', '-q', *sidecar.services]).strip()
            if existing_signal:
                raise RuntimeError(
                    'Stop and remove the signal sidecar before linking so signal-cli does not '
                    'access /var/lib/signal-cli concurrently (keep the main stack running for Tor):\n'
                    '  ./scripts/sidecars.py signal down\n'
                    '  ./scripts/sidecars.py signal link -n HermesAgent\n'
                    '  ./scripts/sidecars.py signal up'
                )
        runner([*cmd, *launch_args])


def start_enabled_sidecars(
    root: Path,
    config,
    prefix: list[str],
    sidecars: list[SidecarSpec],
    core: CoreModelInfo,
    run_fn,
    *,
    capture_fn=None,
) -> None:
    """Start validated enabled sidecars through the shared launch path."""
    enabled_peers = frozenset(
        s.spec for s in sidecars if (not s.is_custom) and s.spec in _LIBRARY_PEER_NAMES
    )
    for sidecar in sidecars:
        launch_sidecar(
            root, config, prefix, sidecar, core,
            action='up', run_fn=run_fn, capture_fn=capture_fn, prepare=False,
            enabled_peers=enabled_peers,
        )


def list_managed_sidecars(project: str, engine_cmd: list[str], *, capture_fn) -> list[str]:
    """Return container IDs of managed sidecars in this project."""
    out = capture_fn([
        *engine_cmd, 'ps', '-a',
        '--filter', f'label=com.docker.compose.project={project}',
        '--filter', f'label={SIDECAR_LABEL}=true',
        '-q',
    ])
    return [line.strip() for line in out.splitlines() if line.strip()]


def find_extra_managed_sidecars(
    project: str,
    enabled_sidecars: list[SidecarSpec],
    engine_cmd: list[str],
    *,
    capture_fn,
) -> tuple[list[str], list[str]]:
    """Return sorted (unlisted, obsolete) managed sidecar names for this project.

    ``unlisted`` contains managed sidecars not listed in ENABLED_SIDECARS.
    ``obsolete`` contains leftover containers whose sidecar spec is enabled but
    whose Compose service name is no longer defined in that overlay.
    """
    cids = list_managed_sidecars(project, engine_cmd, capture_fn=capture_fn)
    if not cids:
        return [], []
    enabled_specs = {sidecar.spec for sidecar in enabled_sidecars}
    enabled_services = {svc for sidecar in enabled_sidecars for svc in sidecar.services}
    raw = capture_fn([*engine_cmd, 'inspect', '--format', '{{json .Config.Labels}}', *cids])
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        raise ValueError('Container inspection returned no label entries.')
    unlisted: set[str] = set()
    obsolete: set[str] = set()
    for index, line in enumerate(lines):
        labels = json.loads(line)
        if not isinstance(labels, dict):
            labels = {}
        svc = labels.get('com.docker.compose.service')
        svc_name = svc.strip() if isinstance(svc, str) else ''
        if svc_name and svc_name in enabled_services:
            continue
        spec = labels.get(SIDECAR_SPEC_LABEL)
        spec_name = spec.strip() if isinstance(spec, str) else ''
        if spec_name and spec_name in enabled_specs:
            suffix = svc_name or (cids[index][:12] if index < len(cids) else 'unknown')
            obsolete.add(f'{spec_name} ({suffix})')
        elif spec_name:
            unlisted.add(spec_name)
        elif svc_name:
            unlisted.add(_BUILTIN_SERVICE_SPECS.get(svc_name, svc_name))
        elif index < len(cids):
            unlisted.add(cids[index][:12])
        else:
            unlisted.add('unknown')
    return sorted(unlisted), sorted(obsolete)


def report_extra_managed_sidecars(
    project: str,
    enabled_sidecars: list[SidecarSpec],
    engine_cmd: list[str],
    *,
    capture_fn,
) -> None:
    """Print advisory notices for unlisted or obsolete managed sidecar containers."""
    try:
        unlisted, obsolete = find_extra_managed_sidecars(
            project, enabled_sidecars, engine_cmd, capture_fn=capture_fn
        )
    except (OSError, ValueError, subprocess.CalledProcessError, deployment.EngineError) as error:
        print(
            f'Warning: could not check for managed sidecars outside ENABLED_SIDECARS: {error}',
            file=sys.stderr,
            flush=True,
        )
        return
    if unlisted:
        names = ', '.join(unlisted)
        subject = 'an existing managed sidecar is' if len(unlisted) == 1 else 'existing managed sidecars are'
        print(
            f'Notice: {subject} not listed in ENABLED_SIDECARS: {names}. '
            'Listing active sidecars in ENABLED_SIDECARS in .env is strongly recommended so '
            'make up keeps images, mounts, and migrations consistent across updates (or run '
            'make down && make up to remove unused sidecars).',
            flush=True,
        )
    if obsolete:
        names = ', '.join(obsolete)
        if len(obsolete) == 1:
            print(
                f'Notice: an obsolete managed sidecar container remains from an enabled sidecar: {names}. '
                'Run make down && make up to remove it.',
                flush=True,
            )
        else:
            print(
                f'Notice: obsolete managed sidecar containers remain from enabled sidecar configuration: '
                f'{names}. Run make down && make up to remove them.',
                flush=True,
            )


def stop_managed_sidecars(cids: list[str], engine_cmd: list[str], *, run_fn) -> str | None:
    """Gracefully stop and remove managed sidecar containers without deleting volumes.

    Returns an error string or None so callers can finish core teardown and
    then fail visibly if cleanup encountered an error.
    """
    if not cids:
        return None
    errors: list[str] = []
    try:
        run_fn([*engine_cmd, 'stop', *cids])
    except (OSError, subprocess.CalledProcessError) as error:
        errors.append(f'could not stop sidecar container(s): {error}')
    try:
        run_fn([*engine_cmd, 'rm', *cids])
    except (OSError, subprocess.CalledProcessError) as error:
        errors.append(f'could not remove sidecar container(s): {error}')
    return '; '.join(errors) if errors else None


def _require_sidecar_net(compose_cmd: list[str], root: Path = ROOT) -> None:
    net_id = _default_capture([*compose_cmd, 'ps', '-q', '--status', 'running', 'sidecar-egress-net'], root).strip()
    if not net_id:
        raise RuntimeError('sidecar-egress-net is not running. Start the stack first with: make up')
    res = subprocess.run(
        [*compose_cmd, 'exec', '-T', 'sidecar-egress-net', 'test', '-f', '/tmp/network-ready'],
        cwd=root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(
            'sidecar-egress-net is not ready yet (firewall initialization still in progress). '
            'Wait for it to become healthy and retry.'
        )


def _load_core_info(base_cmd: list[str], root: Path = ROOT) -> CoreModelInfo:
    model = json.loads(_default_capture([*base_cmd, '--profile', '*', 'config', '--format', 'json'], root))
    return core_model_info(model)


def cli(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ('-h', '--help', 'help'):
        print(USAGE, end='')
        return 0
    if len(args) < 2:
        print(USAGE, end='', file=sys.stderr)
        return 2

    spec, subcmd, extra = args[0], args[1], args[2:]
    if subcmd in ('-h', '--help', 'help'):
        print(USAGE, end='')
        return 0
    if subcmd not in ('up', 'down', 'build', 'reindex', 'ls', 'link', 'logs', 'ps', 'config'):
        print(f'Unknown command: {subcmd}', file=sys.stderr)
        print(USAGE, end='', file=sys.stderr)
        return 2

    if subcmd in ('reindex', 'ls') and spec != 'bibliotheque':
        print(f'{subcmd} is only supported for the bibliotheque sidecar.', file=sys.stderr)
        return 2
    if subcmd == 'ls' and extra:
        print('ls takes no extra arguments.', file=sys.stderr)
        return 2
    if subcmd == 'link' and spec != 'signal':
        print('link is only supported for the signal sidecar.', file=sys.stderr)
        return 2

    # Maintenance operations (down, logs, ps) stay available even with invalid activation settings,
    # pinned to the core maintenance model's project identity.
    if subcmd in ('down', 'logs', 'ps'):
        maint_core = _load_core_info(deployment.maintenance_compose(all_ingress=True), ROOT)
        sidecar = discover_sidecar(ROOT, spec, core=maint_core)
        cmd = sidecar_maintenance_command(ROOT, sidecar, maint_core.project_name)
        if subcmd == 'down':
            _default_run([*cmd, 'stop', *sidecar.services], ROOT)
            _default_run([*cmd, 'rm', '-f', *sidecar.services], ROOT)
        elif subcmd == 'logs':
            _default_run([*cmd, 'logs', *extra, *sidecar.services], ROOT)
        elif subcmd == 'ps':
            _default_run([*cmd, 'ps', *sidecar.services], ROOT)
        return 0

    config, prefix = deployment.settings(allow_unused_teep=True)
    core = _load_core_info([*prefix, *deployment.compose(config, all_ingress=True)], ROOT)
    sidecar = discover_sidecar(
        ROOT,
        spec,
        core=core,
        require_env_file=(subcmd in ('up', 'reindex', 'ls', 'build')),
    )
    if subcmd in ('config', 'build'):
        extra_env = sidecar_runtime_env(ROOT, sidecar, config=config, prefix=prefix) if subcmd == 'config' else None
        cmd = sidecar_compose_command(ROOT, config, prefix, sidecar, extra_env=extra_env)
        merged = json.loads(_default_capture([*cmd, 'config', '--format', 'json'], ROOT))
        validate_merged_sidecar_model(sidecar, merged, core)
        if subcmd == 'config':
            if not extra:
                extra = ['--quiet']
            _default_run([*cmd, 'config', *extra], ROOT)
        else:
            build_args = sidecar_build_args(sidecar, merged)
            _default_run([*cmd, 'build', *build_args, *extra, *sidecar.services], ROOT)
        return 0
    launch_sidecar(
        ROOT, config, prefix, sidecar, core,
        action=subcmd, extra=extra, prepare=True,
    )
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(cli())
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    except subprocess.CalledProcessError as exc:
        deployment.subprocess_exit(exc)
