#!/usr/bin/env python3
"""Exercise an in-place upgrade and fresh restore from a prior git archive."""
import argparse
import os
from pathlib import Path
import pty
import secrets
import socket
import subprocess
import sys
import tarfile
import tempfile

from backup_smoke import PROJECT, _copy_checkout, _project_volumes
import smoke


def qualify(prior, base):
    source, fresh = base / 'deployment', base / 'recovery'
    source.mkdir()
    with tarfile.open(prior) as archive:
        archive.extractall(source, filter='data')
    _copy_checkout(fresh)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    backend = smoke.engine()
    env = dict(os.environ, CONTAINER_ENGINE=backend, COMPOSE_ENV_FILES='', IMAGE_PREFIX=PROJECT,
               NETWORK_PREFIX=os.environ.get('NETWORK_PREFIX', '10.207'), TEEP_ENABLED='false',
               WEBAPP_BIND='127.0.0.1', WEBAPP_PORT=str(port), COMPUTER_USE_ENABLED='false',
               TAILSCALE_FUNNEL_ENABLED='false', TOR_ONION_ENABLED='false', CODE_EXECUTOR_BIND_MOUNTS='',
               SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS='none', SIDECAR_INTEGRATIONS_LAN_ENDPOINTS='none',
               ENABLED_SIDECARS='')
    env.pop('COMPOSE_PROJECT_NAME', None)
    (source / '.env').write_text(f'COMPOSE_PROJECT_NAME={PROJECT}\nCONTAINER_ENGINE={backend}\n'
                                 f'TEEP_ENABLED=false\nWEBAPP_PORT={port}\n')
    if _project_volumes():
        raise RuntimeError('Refusing to reuse an existing test project.')

    def identities(root):
        def digest(service, key):
            return subprocess.check_output(
                [sys.executable, 'scripts/stack.py', 'compose', 'exec', '-T', service, 'sha256sum', key],
                cwd=root, env=env)
        return (digest('hermes', '/run/agent-ssh/id_ed25519'),
                digest('executor', '/run/executor-auth/ssh_host_ed25519_key'),
                (root / 'config/webapp/auth.json').read_bytes(), (root / '.env').read_bytes())

    def start_and_stop(root):
        try:
            subprocess.run(['make', 'up'], cwd=root, env=env, check=True)
            return identities(root)
        finally:
            subprocess.run(['make', 'down'], cwd=root, env=env, check=True)

    try:
        before = start_and_stop(source)
        assert (source / 'data/ssh/agent').is_dir()
        _copy_checkout(source)
        assert start_and_stop(source) == before
        assert not (source / 'data/ssh').exists()
        print('PASS: make up migrates service files and preserves credentials and SSH keys', flush=True)
        path = base / 'snapshot.tar.gz'
        env['BACKUP_FILE'] = str(path)
        subprocess.run(['make', 'backup'], cwd=source, env=env, check=True)
        subprocess.run([*smoke.engine_command(), 'volume', 'rm', *_project_volumes()], check=True)
        assert not _project_volumes()
        subprocess.run(['make', 'build'], cwd=fresh, env=env, check=True)
        master, slave = pty.openpty()
        try:
            os.write(master, b'yes\n')
            subprocess.run(['make', 'restore'], cwd=fresh, env=env, stdin=slave, check=True)
        finally:
            os.close(slave)
            os.close(master)
        assert start_and_stop(fresh) == before
        print('PASS: make restore and make up preserve credentials and SSH keys', flush=True)
    finally:
        for root in (source, fresh):
            if (root / 'data').is_dir():
                smoke.remove_storage_fixture(root / 'data', secrets.token_hex(16), image=f'{PROJECT}-agent:local')
        remaining = _project_volumes()
        if remaining:
            subprocess.run([*smoke.engine_command(), 'volume', 'rm', *remaining], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior', type=Path, help='Tar file from git archive of a revision with the old bind layout')
    args = parser.parse_args()
    parent = Path('/private/tmp') if sys.platform == 'darwin' else Path.home()
    with tempfile.TemporaryDirectory(dir=parent, prefix='hermes-upgrade-') as folder:
        qualify(args.prior, Path(folder))
