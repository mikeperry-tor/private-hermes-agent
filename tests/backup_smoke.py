#!/usr/bin/env python3
"""Live end-to-end backup and restore qualification in an isolated checkout."""
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
from deployment import engine_command  # noqa: E402
import smoke  # noqa: E402
import shared_permissions  # noqa: E402
from backup import VOLUMES  # noqa: E402

PROJECT = 'private-hermes-backup-' + secrets.token_hex(8)
IMAGE_PREFIX = os.environ.get('IMAGE_PREFIX', '').strip() or 'private-hermes-test'


def _copy_checkout(destination):
    for name in ('components', 'scripts'):
        shutil.copytree(ROOT / name, destination / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    for name in [p.name for p in ROOT.glob('compose*.yaml')] + ['Makefile', '.env.example', '.gitignore', '.dockerignore']:
        shutil.copy2(ROOT / name, destination / name)


def _project_volumes():
    names = subprocess.check_output([*engine_command(), 'volume', 'ls', '-q'], text=True).splitlines()
    return sorted(name for name in names if name.startswith(PROJECT + '_'))


def _run_checkout(checkout, args, *, env, check=True):
    result = subprocess.run(args, cwd=checkout, env=env, text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f'Command failed ({result.returncode}): {args}\n{result.stderr or result.stdout}')
    return result


def main():
    marker = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(prefix='private-hermes-backup-qual-') as directory:
        base = Path(directory)
        source_checkout = base / 'source'
        fresh_checkout = base / 'fresh'
        _copy_checkout(source_checkout)
        _copy_checkout(fresh_checkout)

        env = {
            **os.environ,
            'IMAGE_PREFIX': IMAGE_PREFIX,
            'COMPOSE_ENV_FILES': '',
            'CONTAINER_ENGINE': smoke.engine(),
            'BACKUP_FILE': '',
            'NETWORK_PREFIX': os.environ.get('NETWORK_PREFIX', '10.203'),
        }
        env.pop('COMPOSE_PROJECT_NAME', None)
        (source_checkout / '.env').write_text(
            (ROOT / '.env.example').read_text()
            + f'\nCOMPOSE_PROJECT_NAME={PROJECT}\nWEBAPP_PORT=19125\n'
        )
        if _project_volumes():
            raise RuntimeError('Refusing to reuse an existing test project.')
        acls = shared_permissions.enabled()
        try:
            _run_checkout(source_checkout, [sys.executable, 'scripts/init-config.py', '--host-only'], env=env)
            smoke.initialize_api_key(source_checkout)
            teep_key = (source_checkout / 'config/teep/api_key').read_bytes()
            # Seed gitignored sidecar .env and custom sidecar overlay to verify host/sidecars.tar round-trip.
            (source_checkout / 'sidecars/anymd').mkdir(parents=True, exist_ok=True)
            anymd_env = source_checkout / 'sidecars/anymd/.env'
            anymd_env.write_text(f'MCP_API_KEY=anymd-{marker}\n')
            anymd_env.chmod(0o600)
            (source_checkout / 'sidecars/custom/my-tool').mkdir(parents=True, exist_ok=True)
            (source_checkout / 'sidecars/custom/my-tool/compose.yaml').write_text(f'# custom-{marker}\nservices: {{}}\n')
            custom_env = source_checkout / 'sidecars/custom/my-tool/.env'
            custom_env.write_text(f'CUSTOM_TOKEN=custom-{marker}\n')
            custom_env.chmod(0o600)
            # Run offline setup and seed representative state across all 7 named
            # volumes and executor bind directories.
            compose = [
                'env', f'COMPOSE_PROJECT_NAME={PROJECT}', f'IMAGE_PREFIX={IMAGE_PREFIX}',
                *smoke.compose_base(), '-f', 'compose.yaml',
            ]
            if smoke.engine() == 'podman':
                compose += ['-f', 'compose.podman.yaml']
            _run_checkout(source_checkout, [*compose, 'run', '--rm', '-T', '--no-deps', 'setup', 'init'], env=env)
            seed_script = f"""
import os, sqlite3, subprocess, sys
from pathlib import Path

marker = {marker!r}
with sqlite3.connect('/opt/data/backup-check.sqlite') as db:
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE proof(value)')
    db.execute('INSERT INTO proof VALUES(?)', (marker,))
    db.commit()
Path('/opt/data/backup-link').symlink_to('backup-check.sqlite')
python = Path('/opt/data/installs/fixture/venv/bin/python')
python.parent.mkdir(parents=True)
python.symlink_to('/opt/hermes/.venv/bin/python')
Path('/var/lib/x402/wallet.key').write_text('wallet-' + marker)
os.chown('/var/lib/x402/wallet.key', 10003, 10003)
os.chmod('/var/lib/x402/wallet.key', 0o600)
Path('/var/lib/private-hermes/x402_treazury-auth/token').write_text('token-' + marker + '\\n')
os.chown('/var/lib/private-hermes/x402_treazury-auth/token', 10003, 10003)
os.chmod('/var/lib/private-hermes/x402_treazury-auth/token', 0o600)
onion = Path('/var/lib/private-hermes/tor/onion-service')
onion.mkdir(mode=0o700, exist_ok=True)
(onion / 'hostname').write_text('backup-onion-' + marker + '.onion\\n')
os.chown(onion, 101, 102)
os.chown(onion / 'hostname', 101, 102)
os.chmod(onion / 'hostname', 0o600)
Path('/var/lib/private-hermes/tailscale/tailscaled.state').write_text('ts-' + marker)
os.chmod('/var/lib/private-hermes/tailscale/tailscaled.state', 0o600)
ws = Path('/persistent-data/executor/workspace')
(ws / 'work.txt').write_text('workspace-' + marker)
(ws / 'work-link').symlink_to('work.txt')
os.chown(ws / 'work.txt', 10000, 10000)
home = Path('/persistent-data/executor/home')
(home / '.profile-marker').write_text('home-' + marker)
os.chown(home / '.profile-marker', 10000, 10000)
subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(ws / '.venv')], check=True)
assert any(p.is_symlink() and os.path.isabs(os.readlink(p)) for p in (ws / '.venv/bin').glob('python*'))
if {acls!r}:
    from struct import pack
    acl = pack('<I', 2) + b''.join(pack('<HHI', *entry) for entry in (
        (1, 7, 0xffffffff), (2, 5, 10001), (4, 5, 0xffffffff), (16, 5, 0xffffffff), (32, 0, 0xffffffff)))
    for path in (home, ws):
        for kind in ('access', 'default'):
            os.setxattr(path, 'system.posix_acl_' + kind, acl)
"""
            _run_checkout(source_checkout, [
                *compose, 'run', '--rm', '-T', '--no-deps',
                '--entrypoint', '/opt/hermes/.venv/bin/python', 'setup-storage', '-c', seed_script,
            ], env=env)
            # Also seed an extra Compose-created sidecar volume (simulating a built-in
            # or custom sidecar) to verify generalized project-volume backup and restore.
            sidecar_overlay = source_checkout / 'compose.sidecar-fixture.yaml'
            sidecar_overlay.write_text(
                'services:\n'
                '  sidecar-seed:\n'
                f'    image: {IMAGE_PREFIX}-agent:local\n'
                '    network_mode: none\n'
                '    volumes:\n'
                '      - custom-sidecar-data:/sidecar-vol\n'
                'volumes:\n'
                '  custom-sidecar-data: {}\n'
            )
            try:
                _run_checkout(source_checkout, [
                    *compose, '-f', str(sidecar_overlay), 'run', '--rm', '-T', '--no-deps',
                    '--entrypoint', '/opt/hermes/.venv/bin/python', 'sidecar-seed', '-c',
                    f"import os; from pathlib import Path; os.chown('/sidecar-vol', 101, 101); "
                    f"p = Path('/sidecar-vol/state.dat'); "
                    f"p.write_text('sidecar-' + {marker!r}); os.chown(p, 101, 101); os.chmod(p, 0o600)",
                ], env=env)
            finally:
                sidecar_overlay.unlink(missing_ok=True)
            ssh_before = _run_checkout(source_checkout, [
                *compose, 'run', '--rm', '-T', '--no-deps',
                '--entrypoint', '/opt/hermes/.venv/bin/python', 'setup-storage', '-c',
                "import hashlib; from pathlib import Path; print(hashlib.sha256(Path('/var/lib/private-hermes/ssh/agent/id_ed25519').read_bytes()).hexdigest())",
            ], env=env).stdout.strip()

            # Negative check: refuse backup while a project container (including one-off) exists.
            cid = _run_checkout(
                source_checkout,
                [*engine_command(), 'create', '--label', f'com.docker.compose.project={PROJECT}',
                 f'{IMAGE_PREFIX}-agent:local', 'true'],
                env=env,
            ).stdout.strip()
            try:
                refused = _run_checkout(source_checkout, [sys.executable, 'scripts/backup.py', 'backup'], env=env, check=False)
                assert refused.returncode != 0 and 'make down' in refused.stderr, refused.stderr
            finally:
                _run_checkout(source_checkout, [*engine_command(), 'rm', '-f', cid], env=env, check=False)

            # Take default backup into backups/ and verify permissions.
            created = _run_checkout(source_checkout, ['make', 'backup'], env=env)
            backups_dir = source_checkout / 'backups'
            assert stat.S_IMODE(backups_dir.stat().st_mode) == 0o700
            archives = list(backups_dir.glob('*.tar.gz'))
            assert len(archives) == 1, created.stdout
            archive = archives[0]
            assert stat.S_IMODE(archive.stat().st_mode) == 0o600
            with tarfile.open(archive, 'r:gz') as outer:
                manifest = json.loads(outer.extractfile('manifest.json').read().decode('utf-8'))
            assert manifest['items'].get('volumes/custom-sidecar-data.tar') is True, manifest['items']
            assert manifest['items'].get('host/sidecars.tar') is True, manifest['items']
            assert 'volumes/teep-auth.tar' not in manifest['items'], manifest['items']
            assert 'volumes/tor-x402_treazury.tar' not in manifest['items'], manifest['items']
            assert 'volumes/library-drop.tar' not in manifest['items'], manifest['items']
            print(f'PASS: make backup produced 0600 archive in 0700 backups/: {archive.name}', flush=True)

            # Negative check: corrupted/traversal archive is rejected before mutating live state.
            bad_archive = base / 'bad.tar.gz'
            with tarfile.open(bad_archive, 'w:gz') as outer:
                info = tarfile.TarInfo('unexpected.txt')
                info.size = 3
                outer.addfile(info, __import__('io').BytesIO(b'bad'))
            rejected = _run_checkout(
                source_checkout,
                [sys.executable, 'scripts/backup.py', 'restore', str(bad_archive), '--yes'],
                env=env, check=False,
            )
            assert rejected.returncode != 0 and 'Unexpected archive member' in rejected.stderr, rejected.stderr

            # Wipe all named volumes, then restore into a completely fresh checkout
            # (no .env, no config/, no data/) verifying custom COMPOSE_PROJECT_NAME
            # resolution from the restored .env.
            volumes = _project_volumes()
            assert set(volumes) >= {f'{PROJECT}_{name}' for name in VOLUMES} | {f'{PROJECT}_custom-sidecar-data'}, volumes
            subprocess.run([*engine_command(), 'volume', 'rm', *volumes], check=True, capture_output=True)
            assert not _project_volumes()
            _run_checkout(
                fresh_checkout,
                [sys.executable, 'scripts/backup.py', 'restore', str(archive), '--yes'],
                env=env,
            )
            assert f'COMPOSE_PROJECT_NAME={PROJECT}' in (fresh_checkout / '.env').read_text()
            assert (fresh_checkout / 'config/webapp/auth.json').is_file()
            restored_key = fresh_checkout / 'config/teep/api_key'
            assert stat.S_IMODE(restored_key.lstat().st_mode) == 0o600
            assert hmac.compare_digest(restored_key.read_bytes(), teep_key)
            restored_anymd_env = fresh_checkout / 'sidecars/anymd/.env'
            assert restored_anymd_env.read_text() == f'MCP_API_KEY=anymd-{marker}\n'
            assert stat.S_IMODE(restored_anymd_env.lstat().st_mode) == 0o600
            assert (fresh_checkout / 'sidecars/custom/my-tool/compose.yaml').read_text() == f'# custom-{marker}\nservices: {{}}\n'
            restored_custom_env = fresh_checkout / 'sidecars/custom/my-tool/.env'
            assert restored_custom_env.read_text() == f'CUSTOM_TOKEN=custom-{marker}\n'
            assert stat.S_IMODE(restored_custom_env.lstat().st_mode) == 0o600

            verify_script = f"""
import hashlib, os, sqlite3, stat
from pathlib import Path

marker = {marker!r}
with sqlite3.connect('/opt/data/backup-check.sqlite') as db:
    assert db.execute('SELECT value FROM proof').fetchall() == [(marker,)]
assert os.readlink('/opt/data/backup-link') == 'backup-check.sqlite'
assert os.readlink('/opt/data/installs/fixture/venv/bin/python') == '/opt/hermes/.venv/bin/python'
wkey = Path('/var/lib/x402/wallet.key')
assert wkey.read_text() == 'wallet-' + marker
assert (wkey.stat().st_uid, wkey.stat().st_gid) == (10003, 10003)
assert stat.S_IMODE(wkey.stat().st_mode) == 0o600
tok = Path('/var/lib/private-hermes/x402_treazury-auth/token')
assert tok.read_text() == 'token-' + marker + '\\n'
assert (tok.stat().st_uid, tok.stat().st_gid) == (10003, 10003)
onion = Path('/var/lib/private-hermes/tor/onion-service/hostname')
assert onion.read_text() == 'backup-onion-' + marker + '.onion\\n'
assert (onion.stat().st_uid, onion.stat().st_gid) == (101, 102)
assert stat.S_IMODE(onion.stat().st_mode) == 0o600
assert Path('/var/lib/private-hermes/tailscale/tailscaled.state').read_text() == 'ts-' + marker
assert hashlib.sha256(Path('/var/lib/private-hermes/ssh/agent/id_ed25519').read_bytes()).hexdigest() == {ssh_before!r}
ws = Path('/persistent-data/executor/workspace')
assert (ws / 'work.txt').read_text() == 'workspace-' + marker
assert os.readlink(ws / 'work-link') == 'work.txt'
assert (ws / 'work.txt').stat().st_uid == 10000
home = Path('/persistent-data/executor/home')
assert (home / '.profile-marker').read_text() == 'home-' + marker
assert (home / '.profile-marker').stat().st_uid == 10000
assert any(p.is_symlink() and os.path.isabs(os.readlink(p)) for p in (ws / '.venv/bin').glob('python*'))
if {acls!r}:
    from struct import iter_unpack
    for path in (home, ws):
        for kind in ('access', 'default'):
            acl = os.getxattr(path, 'system.posix_acl_' + kind)
            assert (2, 5, 10001) in list(iter_unpack('<HHI', acl[4:]))
"""
            _run_checkout(fresh_checkout, [
                *compose, 'run', '--rm', '-T', '--no-deps',
                '--entrypoint', '/opt/hermes/.venv/bin/python', 'setup-storage', '-c', verify_script,
            ], env=env)
            # Verify the auto-detected sidecar volume was restored with its Compose labels and UID/mode.
            sidecar_vol_info = json.loads(_run_checkout(
                fresh_checkout,
                [*engine_command(), 'volume', 'inspect', f'{PROJECT}_custom-sidecar-data'],
                env=env,
            ).stdout)[0]
            assert (sidecar_vol_info.get('Labels') or {}).get('com.docker.compose.project') == PROJECT
            assert (sidecar_vol_info.get('Labels') or {}).get('com.docker.compose.volume') == 'custom-sidecar-data'
            _run_checkout(fresh_checkout, [
                *engine_command(), 'run', '--rm', '--network', 'none',
                '-v', f'{PROJECT}_custom-sidecar-data:/sidecar-vol:ro',
                '--entrypoint', '/opt/hermes/.venv/bin/python',
                f'{IMAGE_PREFIX}-agent:local', '-c',
                f"import os, stat; from pathlib import Path; "
                f"root_st = os.stat('/sidecar-vol'); assert (root_st.st_uid, root_st.st_gid) == (101, 101); "
                f"p = Path('/sidecar-vol/state.dat'); "
                f"assert p.read_text() == 'sidecar-' + {marker!r}; "
                f"assert (p.stat().st_uid, p.stat().st_gid) == (101, 101); "
                f"assert stat.S_IMODE(p.stat().st_mode) == 0o600",
            ], env=env)
            # Re-running offline setup on the restored checkout preserves all identities.
            _run_checkout(fresh_checkout, [*compose, 'run', '--rm', '-T', '--no-deps', 'setup', 'init'], env=env)
            ssh_after = _run_checkout(fresh_checkout, [
                *compose, 'run', '--rm', '-T', '--no-deps',
                '--entrypoint', '/opt/hermes/.venv/bin/python', 'setup-storage', '-c',
                "import hashlib; from pathlib import Path; print(hashlib.sha256(Path('/var/lib/private-hermes/ssh/agent/id_ed25519').read_bytes()).hexdigest())",
            ], env=env).stdout.strip()
            assert ssh_after == ssh_before
            print('PASS: fresh-checkout make restore preserves SQLite DB, wallet, onion, SSH, MCP token, Tailscale, and executor state', flush=True)
        finally:
            for checkout in (source_checkout, fresh_checkout):
                if (checkout / 'compose.yaml').exists():
                    subprocess.run([*smoke.compose_base(), '-p', PROJECT, '-f', 'compose.yaml',
                                    '--profile', '*', 'down', '--volumes', '--remove-orphans'],
                                   cwd=checkout, env=env, check=False, capture_output=True)
                data_dir = checkout / 'data'
                if data_dir.is_dir():
                    smoke.remove_storage_fixture(data_dir, marker, image=f'{IMAGE_PREFIX}-agent:local')
            remaining = _project_volumes()
            if remaining:
                subprocess.run([*engine_command(), 'volume', 'rm', *remaining], check=True)


if __name__ == '__main__':
    main()
