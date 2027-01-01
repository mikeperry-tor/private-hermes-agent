#!/usr/bin/env python3
"""Apply validated deployment settings; Funnel is never enabled implicitly."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import subprocess
import sys
from deployment import (IGNORE_ORPHANS_ENV, ROOT, check_bind_sources, check_engine, compose, compose_base,
                        compose_files, engine, engine_command, inspect_launch, maintenance_command,
                        maintenance_compose, prepare_launch, parse_launch, read_env_binding, remove_networks,
                        render, require_engine_executable, settings, split_passthrough, subprocess_exit)
from addressing import DEFAULT_NETWORK_PREFIX, validate_network_prefix
from auth import validate
sys.path.insert(0, str(ROOT / 'components/provisioning'))
# Keep the host shared_permissions helper ahead of the container script.
sys.path.insert(0, str(ROOT / 'scripts'))
from teep_auth import initialize_api_key
from x402_treazury import Controller, operation_lock
from provisioning import initialize_setup, ensure_research_config_dir
import shared_permissions
from project_mounts import (PROJECTS, SETTING, bind_sources, check_project_model, engine_views, parse_mounts,
                            overlaps, project_override, source_ids, valid_destination, validate_sources)
from sidecars import (build_enabled_sidecars, core_model_info, list_managed_sidecars,
                      read_enabled_sidecars, report_extra_managed_sidecars,
                      start_enabled_sidecars, stop_managed_sidecars, validate_enabled_sidecars)


EXECUTOR_ROOTS = 'PRIVATE_HERMES_EXECUTOR_ROOTS'
CHAT_SETTINGS = ('WEBAPP_TERMINAL_ENVIRONMENT', 'WEBAPP_EXTERNAL_CONTENT', 'COMPUTER_USE_ENABLED')
RECOVERY = 'Close open chats and run make down, then make up.'


def run(command, **kwargs):
    require_engine_executable()
    return subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def capture(command):
    return run(command, text=True, capture_output=True).stdout.strip()


def run_preflight(command):
    # Preflight prints its own diagnostic and exits non-zero. Propagate the
    # status without a wrapper traceback.
    try:
        run(command)
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from None


def require_inference_key(command):
    # Teep exits at once without a provider key. Rootless Podman restarts it
    # without backoff and `up --wait` would wait without end, so stop here.
    environment = json.loads(capture(command + ['config', '--format', 'json']))['services']['teep']['environment']
    if not any(value for name, value in environment.items()
               if name.endswith('_API_KEY') and name != 'TEEP_API_KEY'):
        raise RuntimeError('Set at least one inference provider API key in .env, for example NEARAI_API_KEY. '
                           'Teep does not start without one.')


def stop_funnel(all_command):
    identifier = capture(all_command + ['ps', '-q', '--status', 'running', 'tailscale'])
    if identifier:
        result = subprocess.run(all_command + ['exec', '-T', 'tailscale', 'tailscale',
                               '--socket=/tmp/tailscaled.sock', 'funnel', 'reset'],
                                cwd=ROOT, text=True, capture_output=True)
        run(all_command + ['stop', 'tailscale'])
        if result.returncode:
            raise RuntimeError('Stopped Tailscale, but could not confirm persistent Funnel reset. Inspect the node before re-enabling.')
    run(all_command + ['stop', 'tailscale'])
    run(all_command + ['rm', '-f', 'tailscale'])


def require_same_project_mounts(command, mounts):
    expected = {str(target): str(source) for target, source in mounts.items()}
    for executor in capture(command + ['ps', '-a', '-q', 'executor']).splitlines():
        attached = attached_project_mounts(executor)
        if attached != expected:
            raise ValueError(f'Run make down before applying changes to {SETTING}.')


def attached_project_mounts(executor):
    unavailable = f'Could not verify the executor mounts. {RECOVERY}'
    try:
        volumes = json.loads(capture([*engine_command(), 'inspect', '--format', '{{json .Mounts}}', executor]))
    except (subprocess.CalledProcessError, ValueError) as error:
        raise RuntimeError(unavailable) from error
    if not isinstance(volumes, list):
        raise RuntimeError(unavailable)
    attached = {}
    workspace = False
    for volume in volumes:
        target = volume.get('Destination') if isinstance(volume, dict) else None
        if not isinstance(target, str) or not target.startswith('/'):
            raise RuntimeError(unavailable)
        path = PurePosixPath(target)
        if path != PurePosixPath('/workspace') and not path.is_relative_to(PROJECTS):
            continue
        source = volume.get('Source')
        if volume.get('Type') != 'bind' or volume.get('RW') is not True or not isinstance(source, str) or not source.startswith('/'):
            raise RuntimeError(unavailable)
        if target == '/workspace' and not workspace:
            workspace = True
        elif not valid_destination(target) or any(overlaps(path, PurePosixPath(other)) for other in attached):
            raise RuntimeError(unavailable)
        else:
            attached[target] = source
    if not workspace:
        raise RuntimeError(unavailable)
    return attached


def running_service(command, service):
    unavailable = f'Could not identify the running {service} service. {RECOVERY}'
    try:
        # Compose includes one-off chats when ps receives --all or --status.
        containers = capture(command + ['ps', '-q', service]).splitlines()
        if len(containers) == 1:
            container = containers[0]
            if capture([*engine_command(), 'inspect', '--format', '{{.State.Status}}', container]) == 'running':
                return container
    except subprocess.CalledProcessError as error:
        raise RuntimeError(unavailable) from error
    raise RuntimeError(unavailable)


def executor_roots(mounts):
    return ['/workspace', *sorted(map(str, mounts))]


def start_chat(chat_args=()):
    command = maintenance_compose()
    check_engine()
    gateway = running_service(command, 'hermes')
    executor = running_service(command, 'executor')
    mounted = executor_roots(attached_project_mounts(executor))
    unavailable = f'Could not verify the applied chat settings. {RECOVERY}'
    try:
        entries = json.loads(capture([*engine_command(), 'inspect', '--format', '{{json .Config.Env}}', gateway]))
        if not isinstance(entries, list):
            raise ValueError('container environment is not a list')
        applied = dict(entry.split('=', 1) for entry in entries)
        recorded = json.loads(applied[EXECUTOR_ROOTS])
        mode, content, desktop = (applied[name] for name in CHAT_SETTINGS)
        applied_prefix = validate_network_prefix(applied.get('NETWORK_PREFIX') or DEFAULT_NETWORK_PREFIX)
    except (subprocess.CalledProcessError, ValueError, AttributeError, KeyError, TypeError) as error:
        raise RuntimeError(unavailable) from error
    if (recorded != mounted or mode not in ('code', 'agent') or desktop not in ('true', 'false')
            or content not in ('tor_proxied', 'ask', 'off', 'browser_native')):
        raise RuntimeError(unavailable)
    command = maintenance_compose(env={
        **{name: applied[name] for name in CHAT_SETTINGS},
        EXECUTOR_ROOTS: json.dumps(mounted),
        'NETWORK_PREFIX': applied_prefix,
    })
    arguments = ['run', '--rm', '--no-deps', 'hermes', 'chat', *chat_args]
    model, networked = inspect_launch(command, parse_launch(arguments))
    if networked:
        prepare_launch(command, model)
    run(command + arguments)


def main_unlocked():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('build', 'up', 'down', 'config', 'chat', 'compose'))
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.action == 'chat':
        start_chat([*shlex.split(os.environ.get('PRIVATE_HERMES_CHAT_ARGS', '')), *args.arguments])
        return
    if args.action == 'build':
        run(maintenance_compose(all_ingress=True, executor_build=True, validate_project=True)
            + ['--profile', '*', 'build'])
        return
    if args.action == 'down':
        all_command = maintenance_compose(all_ingress=True) + ['--profile', '*']
        errors = []
        try:
            stop_funnel(all_command)
        except Exception as error:
            errors.append(error)
        try:
            raw_model = capture(all_command + ['config', '--format', 'json'])
            parsed = json.loads(raw_model) if raw_model else {}
            project_name = (parsed.get('name') or '').strip() if isinstance(parsed, dict) else ''
            if not project_name:
                errors.append(RuntimeError(
                    'Managed sidecar cleanup failed: could not determine project name (Compose model returned no project name)'
                ))
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            project_name = ''
            errors.append(RuntimeError(
                f'Managed sidecar cleanup failed: could not determine project name: {error}'
            ))
        if project_name:
            try:
                cids = list_managed_sidecars(project_name, engine_command(), capture_fn=capture)
            except (OSError, subprocess.CalledProcessError) as error:
                cids = []
                errors.append(RuntimeError(
                    f'Managed sidecar cleanup failed: could not list managed sidecars: {error}'
                ))
            if cids:
                sidecar_errs = []
                try:
                    if capture(all_command + ['ps', '-q', '--status', 'running', 'hermes']):
                        run(all_command + ['stop', '--timeout', '-1', 'hermes'])
                except (OSError, subprocess.CalledProcessError) as error:
                    sidecar_errs.append(f'could not pre-stop hermes: {error}')
                stop_err = stop_managed_sidecars(cids, engine_command(), run_fn=run)
                if stop_err:
                    sidecar_errs.append(stop_err)
                if sidecar_errs:
                    errors.append(RuntimeError(
                        f'Managed sidecar cleanup failed: {"; ".join(sidecar_errs)}'
                    ))
        try:
            run(all_command + ['down', '--timeout', '-1'])
            remove_networks(all_command)
        except Exception as core_error:
            for prior in errors:
                print(str(prior), file=sys.stderr)
            raise core_error
        if len(errors) == 1:
            raise errors[0]
        if len(errors) > 1:
            raise RuntimeError('; '.join(str(err) for err in errors)) from errors[0]
        return
    if args.action == 'compose':
        if not args.arguments:
            raise ValueError('Provide a Compose command after compose')
        # Global options come before the subcommand. Keep the user's files
        # before the engine files, and use the same project and profiles for
        # network preparation, the command and cleanup.
        files, options, dry_run, rest, launch = split_passthrough(args.arguments)
        if not rest:
            raise ValueError('Provide a Compose command after the global options')
        explicit_project, env_path = launch.project_name, launch.env_path
        project_env = {'COMPOSE_PROJECT_NAME': explicit_project} if explicit_project is not None else None
        project_prefix = ['env', f'COMPOSE_PROJECT_NAME={explicit_project}'] if explicit_project is not None else []
        if rest[0] == 'config':
            # Inspect the actual model, including invalid policy values, without
            # replacing them with maintenance placeholders or pre-validating policy.
            run([*project_prefix, *compose_base(), *compose_files(True, files), *options, *rest])
            return
        if maintenance_command(launch):
            is_build = rest[0] == 'build'
            maint_env = dict(project_env or {})
            if rest[0] == 'run' and not launch.remove_orphans:
                maint_env.update(IGNORE_ORPHANS_ENV)
            command = maintenance_compose(
                all_ingress=True, executor_build=is_build, extra=files,
                validate_project=is_build, env=maint_env or None, env_path=env_path,
            ) + options
            if rest[0] == 'down':
                command += ['--profile', '*']
            inspect_launch(command, launch, dry_run=dry_run, require_offline=True)
            run(command + rest)
            if rest[0] == 'down' and not dry_run:
                remove_networks(command)
            return
        standalone = (launch.action == 'run' and launch.no_deps
                      and launch.targets[0] in ('hermes', 'x402_treazury'))
        config, prefix = settings(extra=files, options=options, allow_unused_teep=standalone, env=project_env)
        command = prefix + compose(config, extra=files) + options
        model, networked = inspect_launch(command, launch, dry_run=dry_run)
        if not dry_run and networked:
            prepare_launch(command, model, build_missing=launch.build)
        if launch.action == 'run' and not launch.remove_orphans:
            run(command + rest, env={**os.environ, **IGNORE_ORPHANS_ENV})
        else:
            run(command + rest)
        return
    config, prefix = settings(allow_unused_teep=args.action == 'up')
    mounts = parse_mounts(config.executor_bind_mounts)
    original_sources = {}
    if args.action == 'up':
        # Validate project sources before any build or container creation.
        if mounts:
            views, protected, mac_mounts = engine_views(engine(), Path.home().resolve())
            base_command = prefix + compose(config, all_ingress=True)
            model = json.loads(capture(base_command + ['--profile', '*', 'config', '--format', 'json']))
            mounts, original_sources = validate_sources(mounts, ROOT, views,
                                                         (*protected, *bind_sources(model)), mac_mounts)
        check_engine()
    with project_override(mounts, ROOT) as extra:
        command = prefix + compose(config, extra=extra)
        if mounts:
            check_project_model(json.loads(capture(command + ['config', '--format', 'json'])), mounts)
        if args.action == 'config':
            if not mounts:
                run(command + ['config', '--quiet'])
        else:
            start_stack(config, prefix, command, mounts, original_sources)


def start_stack(config, prefix, command, mounts, original_sources):
    enabled_specs = read_enabled_sidecars(ROOT)
    enabled_sidecars = []
    sidecar_core = None
    if enabled_specs:
        core_model = json.loads(capture(prefix + compose(config, all_ingress=True) + ['--profile', '*', 'config', '--format', 'json']))
        sidecar_core = core_model_info(core_model)
        enabled_sidecars = validate_enabled_sidecars(
            ROOT, enabled_specs, config, prefix, sidecar_core, capture_fn=capture
        )
    if mounts:
        require_same_project_mounts(command, mounts)
    inference = ['teep'] if config.teep else []
    funnel = ['tailscale'] if config.funnel else []
    network_endpoints = ['agent-net', 'executor-net', 'sidecar-egress-net']
    infrastructure = ['tor', *network_endpoints, 'executor']
    application = ['webapp-proxy', 'hermes']
    selected = [*infrastructure, *inference, *application, *funnel]
    run_preflight([*prefix, sys.executable, 'scripts/preflight.py', *(['--funnel'] if funnel else []),
                   '--services', *selected])
    path = ROOT / 'config/webapp/auth.json'
    if not path.is_file():
        raise RuntimeError('Run make init before starting the stack.')
    validate(json.loads(path.read_text()))
    if inference:
        if initialize_api_key(ROOT):
            print('Created config/teep/api_key with mode 0600.')
        require_inference_key(command)
    # Build shared images before setup consumes them or services are changed.
    # Include treasury even before preparation: startup inspection and opt-in
    # config checks need it.
    build = [service for service in selected if service not in network_endpoints] + ['x402_treazury']
    run(command + ['build', *build])
    if enabled_sidecars:
        build_enabled_sidecars(ROOT, config, prefix, enabled_sidecars, run)
    if not funnel:
        stop_funnel(prefix + compose(config, all_ingress=True))
    # A changed bind-mounted credential file does not itself recreate a
    # completed container. Always apply current settings and migrate legacy
    # directories before rendering ingress configuration or starting services.
    ensure_research_config_dir(ROOT)
    workspace_acls = shared_permissions.enabled()
    prev_orphan_env = {key: os.environ.get(key) for key in IGNORE_ORPHANS_ENV}
    os.environ.update(IGNORE_ORPHANS_ENV)
    try:
        initialize_setup(command, workspace_acls=workspace_acls)
        render(config)
        model = check_bind_sources(command, ['up', '--no-deps', *selected])
        if mounts:
            check_project_model(model, mounts)
            for source, identity in source_ids(mounts).items():
                if identity != original_sources[source]:
                    raise ValueError(f'{SETTING} source changed before creation: {source}.')
        if workspace_acls:
            shared_permissions.prepare(command, model['services']['executor']['image'],
                                       ROOT / 'data/executor/workspace', original_sources)
            if source_ids(mounts) != original_sources:
                raise ValueError(f'{SETTING} source changed before creation.')
        prepare_launch(command, model)
        run(command + ['up', '-d', '--wait', '--no-deps', *infrastructure])
        if inference:
            # Force-recreate Teep so changes to config/teep/api_key or TEEP_HOST_PORT
            # written into teep-auth/teep.toml by setup always take effect.
            run(command + ['up', '-d', '--wait', '--no-deps', '--force-recreate', *inference])
        executor = running_service(command, 'executor')
        attached = attached_project_mounts(executor)
        if attached != {str(target): str(source) for target, source in mounts.items()}:
            raise RuntimeError(f'Executor mounts differ from the validated configuration. {RECOVERY}')
        try:
            run(command + ['exec', '-T', '--user', '65534:65534', 'tor', 'cat', '/tmp/local-grant-warnings'])
        except subprocess.CalledProcessError:
            print('Could not read local grant warnings. Check the tor service logs.', file=sys.stderr)
        if enabled_sidecars:
            start_enabled_sidecars(ROOT, config, prefix, enabled_sidecars, sidecar_core, run, capture_fn=capture)
        controller = Controller(command, ROOT)
        # Setup already removed research registrations. The recreated gateway
        # reads that configuration without needing an old gateway's control RPC.
        run(command + ['up', '-d', '--no-deps', '--force-recreate', *application],
            env={**os.environ, EXECUTOR_ROOTS: json.dumps(executor_roots(attached))})
        if funnel:
            run(command + ['up', '-d', '--no-deps', *funnel])
        controller.startup()
        report_extra_managed_sidecars(
            config.project_name, enabled_sidecars, engine_command(), capture_fn=capture
        )
    finally:
        for key, value in prev_orphan_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ('up', 'down'):
        with operation_lock(ROOT):
            main_unlocked()
    else:
        main_unlocked()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except subprocess.CalledProcessError as error:
        subprocess_exit(error)
