#!/usr/bin/env python3
"""Qualify native database storage and persistence through ordinary Compose down."""
import json
import secrets
import subprocess
import tempfile
from pathlib import Path
import smoke
from deployment import compose_base, engine_command  # smoke.py puts scripts/ on sys.path


smoke.COMPOSE = smoke.compose_command('private-hermes-storage-test')


def main():
    marker = secrets.token_hex(16)
    targets = [('setup', '/opt/hermes/.venv/bin/python', '/opt/data'),
               ('x402_treazury-admin', 'python3', '/var/lib/x402')]
    with smoke.storage_fixture() as bind_root:
        try:
            # The stock image normally puts this user-writable directory on
            # PATH. Root setup must use its own trusted tool search path.
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c',
                          "from pathlib import Path; p=Path('/opt/data/.local/bin/ssh-keygen'); p.parent.mkdir(parents=True); p.write_text('#!/bin/sh\\nexit 99\\n'); p.chmod(0o755)")
            install_model = 'neardirect:qualification/arbitrary-model'
            smoke.compose('run', '--rm', '-T', '--no-deps', '-e', 'TEEP_ENABLED=true',
                          '-e', 'TEEP_INSTALL_MODEL=' + install_model, '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c', """
import os
import sys
from pathlib import Path
from unittest.mock import patch
import hermes_yaml as yaml

sys.path.insert(0, '/opt/private-hermes/provisioning')
import setup

model = sys.argv[1]
sys.argv = ['setup', 'init']
config = Path('/opt/data/config.yaml')
link = os.link

def interrupt_config(source, destination):
    if Path(destination) == config:
        template = yaml.safe_load(Path(source).read_text())
        assert template['model']['default'] == model
        assert model in template['providers']['teep']['models']
        raise OSError('injected config publication failure')
    return link(source, destination)

with patch('private_files.os.link', side_effect=interrupt_config):
    try:
        setup.main()
    except OSError as error:
        assert str(error) == 'injected config publication failure'
    else:
        raise AssertionError('Expected interrupted config publication')
assert not config.exists()
assert not list(config.parent.glob('tmp*'))
""", install_model)
            smoke.compose('run', '--rm', '-T', '--no-deps', '-e', 'TEEP_ENABLED=true',
                          '-e', 'TEEP_INSTALL_MODEL=' + install_model, 'setup', 'init')
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c', """
from pathlib import Path
import sys
import hermes_yaml as yaml
from hermes_cli.runtime_provider import frozen_runtime_config, resolve_runtime_provider

config = yaml.safe_load(Path('/opt/data/config.yaml').read_text())
assert config['model'] == {'provider': 'custom:teep', 'default': sys.argv[1]}
assert sys.argv[1] in config['providers']['teep']['models']
with frozen_runtime_config(config):
    assert resolve_runtime_provider()['base_url'] == config['providers']['teep']['base_url']
""", install_model)
            print('PASS: interrupted publication retries with the selected install model and Teep catalog', flush=True)
            smoke.compose('run', '--rm', '-T', '--no-deps', 'hermes-config',
                          'set', 'model.default', 'setup-qualification-model')
            smoke.compose('run', '--rm', '-T', '--no-deps', '-e', 'TEEP_ENABLED=false',
                          '-e', 'TEEP_INSTALL_MODEL=fixture-ignored', 'setup', 'init')
            smoke.compose('run', '--rm', '-T', '--no-deps', '-e', 'HERMES_HOME=/tmp/setup-probe',
                          '--entrypoint', '/opt/hermes/.venv/bin/python', 'setup', '-c', r"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hermes_yaml as yaml
from hermes_cli.main import _has_any_provider_configured

sys.path.insert(0, '/opt/private-hermes/provisioning')
import setup

saved = yaml.safe_load(Path('/opt/data/config.yaml').read_text())
assert saved['model']['default'] == 'setup-qualification-model'
assert 'fixture-ignored' not in saved['providers']['teep']['models']
sys.argv = ['setup', 'init']
for enabled, model in [('true', ''), ('false', 'fixture-disabled')]:
    with TemporaryDirectory(dir='/tmp') as folder, patch.dict(
            os.environ, HERMES_HOME=folder, TEEP_ENABLED=enabled, TEEP_INSTALL_MODEL=model):
        setup.HERMES = Path(folder)
        setup.main()
        config = yaml.safe_load((setup.HERMES / 'config.yaml').read_text())
        assert 'model' not in config
        assert not _has_any_provider_configured(strict_profile_scope=True)
        if enabled == 'true':
            teep = config['providers']['teep']
            assert teep['base_url'] == f"http://{os.environ.get('NETWORK_PREFIX', '10.203')}.83.3:8337/v1"
            assert teep['discover_models'] and 'models' not in teep
        else:
            assert config['providers'] == {}
with TemporaryDirectory(dir='/tmp') as folder:
    setup.HERMES = Path(folder)
    path = setup.HERMES / 'config.yaml'
    secret = 'fixture-credential-must-not-appear-in-setup-errors'
    malformed = 'providers:\n  fixture:\n    api_key: ' + secret + '\n    api_key: duplicate\n'
    path.write_text(malformed)
    try:
        setup.main()
    except SystemExit as error:
        message = str(error)
        assert 'Invalid Hermes config.yaml at line' in message and secret not in message
    else:
        raise AssertionError('Expected malformed config refusal')
    assert path.read_text() == malformed
""")
            print('PASS: blank install model leaves fresh profiles unselected and preserves saved choices', flush=True)
            for job, interpreter, uid, forbidden in (
                    ('hermes-config', '/opt/hermes/.venv/bin/python', 10000,
                     ['/var/lib/x402/state', '/persistent-data', '/run/webapp/auth.json']),
                    ('x402_treazury-inspect', 'python3', 10003,
                     ['/opt/data', '/persistent-data', '/run/webapp/auth.json'])):
                smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint', interpreter, job, '-c',
                              "import os,socket; from pathlib import Path; "
                              f"assert os.getuid()=={uid}; "
                              "assert len(Path('/proc/net/route').read_text().splitlines())==1; "
                              "assert all(l.split()[-1]=='lo' for l in Path('/proc/net/if_inet6').read_text().splitlines()); "
                              f"assert not any(Path(p).exists() for p in {forbidden!r}); "
                              "assert int(next(l.split()[1] for l in Path('/proc/self/status').read_text().splitlines() if l.startswith('CapEff:')),16)==0; "
                              f"s=socket.socket(); s.settimeout(.5); assert s.connect_ex(({smoke.NETWORK_PREFIX + '.83.3'!r},8337))!=0; s.close()")
            print('PASS: maintenance jobs use unprivileged identities, zero effective capabilities, no unrelated private mounts or internal network access', flush=True)
            snapshot = """import hashlib,json
from pathlib import Path
import hermes_yaml as yaml
root=Path('/var/lib/private-hermes')
config=Path('/opt/data/config.yaml')
assert config.stat().st_uid==10000
assert yaml.safe_load(config.read_text())['model']['default']=='setup-qualification-model'
assert not Path('/var/lib/x402/state').exists()
print(json.dumps({name:hashlib.sha256((' '.join((root/name).read_text().split()[:2]).encode() if name.endswith('.pub') else (root/name).read_bytes())).hexdigest() for name in
 ('ssh/agent/id_ed25519.pub','ssh/executor/ssh_host_ed25519_key.pub',
  'ssh/agent/id_ed25519','ssh/executor/ssh_host_ed25519_key')}))
"""
            def identities():
                return smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                                     '/opt/hermes/.venv/bin/python', 'setup', '-c', snapshot).stdout
            original_identities = identities()
            # Exercise this release's native schema transition on populated
            # state, retaining an operator-chosen timeout and deployment routes.
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'hermes-config', '-c', """
from pathlib import Path
import hermes_yaml as yaml
from hermes_cli.config import migrate_config, load_config
p = Path('/opt/data/config.yaml')
before = yaml.safe_load(p.read_text())
before['_config_version'] = 60
before.setdefault('agent', {})['clarify_timeout'] = 777
before.setdefault('voice', {}).setdefault('gpt_live', {})['model'] = 'gpt-live-1.1'
p.write_text(yaml.safe_dump(before))
migrate_config(interactive=False, quiet=True)
disk = yaml.safe_load(p.read_text())
after = load_config()
assert after['_config_version'] == 61
assert after['agent']['clarify_timeout'] == 777
assert 'model' not in (disk.get('voice') or {}).get('gpt_live', {})
assert after['voice']['gpt_live']['model'] == ''
for section in ('terminal', 'model'):
    assert all(after[section][key] == value for key, value in before[section].items())
""")
            smoke.initialize_setup(smoke.COMPOSE)
            assert identities() == original_identities
            print('PASS: populated schema-60 profile migrates natively (removing stale gpt-live-1.1), preserving operator timeout, SSH/Teep configuration and identities', flush=True)
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c',
                          "from pathlib import Path; root=Path('/var/lib/private-hermes'); (root/'ssh/agent/id_ed25519.pub').write_bytes(b''); (root/'ssh/executor/ssh_host_ed25519_key.pub').write_bytes(b'ssh-ed25519 partial')")
            smoke.initialize_setup(smoke.COMPOSE)
            assert identities() == original_identities
            print('PASS: real setup reconstructs incomplete SSH public sidecars without replacing private identities', flush=True)
            smoke.compose('run', '--rm', '-T', '--no-deps', 'hermes-config',
                          'set', 'terminal.backend', 'local')
            smoke.initialize_setup(smoke.COMPOSE)
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c',
                          "from pathlib import Path; import hermes_yaml as yaml; assert yaml.safe_load(Path('/opt/data/config.yaml').read_text())['terminal']['backend']=='local'")
            status = smoke.compose('run', '--rm', '-T', '--no-deps', 'x402_treazury-inspect', 'status')
            assert 'has not been initialized' in status.stdout
            assert identities() == original_identities
            print('PASS: setup preserves saved terminal settings and identities; wallet inspection remains available', flush=True)
            # Maintenance must reuse successful setup, without rerunning init
            # and disconnecting a live research configuration.
            smoke.compose('run', '--rm', '-T', '--no-deps', 'mcp-config', 'connect')
            smoke.compose('run', '--rm', '-T', '--no-deps', 'x402_treazury-inspect', 'status')
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c',
                          "import hermes_yaml as yaml; from pathlib import Path; c=yaml.safe_load(Path('/opt/data/config.yaml').read_text()); assert len([n for n in c['mcp_servers'] if n.startswith('x402_treazury_')])==12")
            from x402_treazury import Controller
            with tempfile.TemporaryDirectory(prefix='private-hermes-mcp-maintenance-') as folder:
                override = Path(folder) / 'bad-webapp.json'
                override.write_text(json.dumps({'services': {'setup': {'volumes': [
                    {'type': 'bind', 'source': str(Path(folder) / 'absent-webapp'),
                     'target': '/run/webapp', 'read_only': True, 'bind': {'create_host_path': False}}]}}}))
                controller = Controller([*smoke.COMPOSE, '-f', str(override)])
                controller.call('run', '--rm', '-T', '--no-deps', 'setup-storage', capture_output=True)
                controller.configure('connect')
                held = bind_root.with_name(bind_root.name + '-held')
                bind_root.rename(held)
                try:
                    assert controller.configure('disconnect')
                finally:
                    held.rename(bind_root)
                controller.configure('connect')
            print('PASS: root MCP publication needs no webapp/wallet mount; UID10000 disconnect publishes profile changes without any bind-data/auth path', flush=True)
            print('PASS: repeated offline setup preserves SSH identities and native CLI settings; wallet stays absent; maintenance reuses completed setup', flush=True)
            for service, interpreter, root in targets:
                script = """import sqlite3, sys
from pathlib import Path
root=Path(sys.argv[1]); marker=sys.argv[2]
with sqlite3.connect(root/'persistence-test.sqlite') as db:
 db.execute('PRAGMA journal_mode=WAL')
 db.execute('CREATE TABLE proof(value)')
 db.execute('INSERT INTO proof VALUES(?)',(marker,))
 db.commit()
(root/'persistence-test.txt').write_text(marker)
"""
                smoke.compose('run', '--rm', '-T', '--no-deps', '--user', '10000:10000' if service=='setup' else '10003:10003', '--entrypoint', interpreter,
                              service, '-c', script, root, marker)
            smoke.compose('down', '--timeout', '-1')
            for name in ('hermes-data', 'x402_treazury-data', 'ssh-agent', 'ssh-executor',
                         'x402_treazury-auth', 'tor-data', 'tailscale-data'):
                result = subprocess.run([*engine_command(), 'volume', 'inspect',
                                         'private-hermes-storage-test_' + name],
                                        text=True, capture_output=True, check=True)
                assert json.loads(result.stdout)[0]['Labels']['com.docker.compose.project'] == 'private-hermes-storage-test'
            # Recreating the initializer and application containers must reuse
            # the same data; initialization must preserve existing files.
            smoke.initialize_setup(smoke.COMPOSE)
            for service, interpreter, root in targets:
                script = """import sqlite3, sys
from pathlib import Path
root=Path(sys.argv[1]); marker=sys.argv[2]
assert (root/'persistence-test.txt').read_text()==marker
with sqlite3.connect(root/'persistence-test.sqlite') as db:
 assert db.execute('SELECT value FROM proof').fetchall()==[(marker,)]
"""
                smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint', interpreter,
                              service, '-c', script, root, marker)
            print('PASS: native volume locks enforced; files and SQLite data survive Compose down and container recreation', flush=True)
            # Live populated legacy-migration qualification: seed legacy bind
            # directories, clear internal volumes, inject an interrupted staging
            # directory on one volume, and verify setup migrates all identities
            # and preserves ownership/modes without regenerating keys.
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c', """
import os, shutil
from pathlib import Path

internal = Path('/var/lib/private-hermes')
legacy = Path('/persistent-data')
for rel in ('ssh/agent', 'ssh/executor', 'x402_treazury-auth', 'tor', 'tailscale'):
    src = internal / rel
    dst = legacy / rel
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)
    for child in list(src.iterdir()):
        shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
(legacy / 'tor/onion-service').mkdir(mode=0o700, exist_ok=True)
(legacy / 'tor/onion-service/hostname').write_text('legacy-onion-marker\\n')
os.chown(legacy / 'tor/onion-service', 101, 102)
os.chown(legacy / 'tor/onion-service/hostname', 101, 102)
(legacy / 'tor/onion-service/hostname').chmod(0o600)
(legacy / 'tailscale/tailscaled.state').write_text('legacy-tailscale-marker')
(legacy / 'tailscale/tailscaled.state').chmod(0o600)
(legacy / 'x402_treazury-auth/token').write_text('legacy-mcp-token\\n')
os.chown(legacy / 'x402_treazury-auth/token', 10003, 10003)
(legacy / 'x402_treazury-auth/token').chmod(0o600)
# Simulate an interrupted mid-move migration on ssh/agent.
(internal / 'ssh/agent/.private-hermes-migration-staging').mkdir(mode=0o700)
shutil.copy2(legacy / 'ssh/agent/id_ed25519', internal / 'ssh/agent/id_ed25519')
""")
            smoke.initialize_setup(smoke.COMPOSE)
            assert identities() == original_identities
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint',
                          '/opt/hermes/.venv/bin/python', 'setup', '-c', """
from pathlib import Path
import stat

internal = Path('/var/lib/private-hermes')
legacy = Path('/persistent-data')
assert not (internal / 'ssh/agent/.private-hermes-migration-staging').exists()
assert (internal / 'ssh/agent/id_ed25519').is_file()
onion = internal / 'tor/onion-service/hostname'
assert onion.read_text() == 'legacy-onion-marker\\n'
assert (onion.stat().st_uid, onion.stat().st_gid) == (101, 102)
assert stat.S_IMODE(onion.stat().st_mode) == 0o600
assert (internal / 'tailscale/tailscaled.state').read_text() == 'legacy-tailscale-marker'
token = internal / 'x402_treazury-auth/token'
assert token.read_text() == 'legacy-mcp-token\\n'
assert (token.stat().st_uid, token.stat().st_gid) == (10003, 10003)
assert not (legacy / 'ssh').exists()
for archived in ('ssh-agent', 'ssh-executor', 'x402_treazury-auth', 'tor', 'tailscale'):
    assert (legacy / '.migrated' / archived).is_dir(), archived
""")
            print('PASS: live legacy bind migration preserves SSH, MCP token, Tor onion, and Tailscale state and recovers interrupted staging', flush=True)
        except subprocess.CalledProcessError as error:
            print(error.stderr or '', flush=True)
            print(smoke.compose('logs', '--tail', '30', 'setup', check=False).stdout, flush=True)
            raise
        finally:
            # Only this disposable test project is deliberately erased.
            smoke.compose('down', '--volumes', '--remove-orphans')

    remaining = subprocess.check_output([*engine_command(), 'volume', 'ls', '-q', '--filter',
                                        'label=com.docker.compose.project=private-hermes-storage-test'],
                                       text=True)
    assert not remaining.strip(), 'Disposable application volumes survived final bind-data cleanup'
    print('PASS: final bind-data cleanup leaves no disposable application volumes', flush=True)


if __name__ == '__main__':
    main()
