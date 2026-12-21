#!/usr/bin/env python3
"""Pinned-image ingress checks with simulated TLS and deterministic local inference."""
import json
from contextlib import ExitStack
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import smoke
from browser_steps import browser_steps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'components/webapp'))
from auth import hash_password
from settings import Settings, proxy_config
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from deployment import compose_base, engine_command  # noqa: E402

PROJECT = 'private-hermes-webapp-test'
smoke.COMPOSE = smoke.compose_command(PROJECT, funnel=True,
                                      extra=('tests/compose.yaml', 'tests/webapp-compose.yaml'))


def http(path, headers=None, data=None):
    try:
        response = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:19120' + path,
                                          headers=headers or {}, data=data), timeout=3)
        return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def render_proxy(values):
    # Rootless Podman's port forwarder connects over loopback; see proxy_config().
    return proxy_config(Settings.read(values), loopback_forwarder=smoke.engine() == 'podman')


def proxy_exited_with_error(identifier, since):
    if smoke.engine() == 'podman':
        # Automatic restarts can clear State.ExitCode before the next inspect.
        exits = subprocess.check_output([
            *engine_command(), 'events', '--stream=false', '--since', since,
            '--filter', f'container={identifier}', '--filter', 'event=died',
            '--format', '{{.ContainerExitCode}}',
        ], text=True)
        return '1' in exits.splitlines()
    code = subprocess.check_output([
        *engine_command(), 'inspect', '--format', '{{.State.ExitCode}}', identifier,
    ], text=True)
    return code.strip() == '1'


def wait_ready():
    for attempt in range(480):
        try:
            if http('/login')[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.25)
    else:
        raise RuntimeError('Native gateway webapp did not become ready')
    # The dashboard serves login during the gateway's restart backoff.
    # gateway/status.py caps that delay at 300 seconds. Allow the same
    # additional startup time as the project mount lifecycle test.
    result = smoke.python('hermes', '''
import time
from hermes_cli.gateway_runtime import discover_gateway_endpoint
from hermes_constants import get_hermes_home
deadline = time.monotonic() + 300 + 75
while True:
    gateway = discover_gateway_endpoint(get_hermes_home())
    if gateway.state == 'ready':
        break
    if time.monotonic() >= deadline:
        raise RuntimeError(f'Gateway unavailable: {gateway.state} ({gateway.reason_code})')
    time.sleep(.5)
''', check=False)
    if result.returncode:
        raise RuntimeError(result.stderr or 'Cannot check gateway readiness')


def browser_checks(password_path, mode="full"):
    browser_python = os.environ.get('WEBAPP_BROWSER_PYTHON', sys.executable)
    if not Path(browser_python).is_file():
        raise RuntimeError('Set WEBAPP_BROWSER_PYTHON to a Python environment with Playwright and Chromium; see docs/webapp.md')
    subprocess.run([browser_python, str(ROOT / 'tests/webapp_browser.py'), str(password_path), mode], check=True)


def live_egress_checks(folder):
    # Separate real-route evidence: Tor exit control plus transparent
    # redirect counters around an actual authenticated image retrieval.
    exit_response = smoke.eventually(lambda: smoke.curl('hermes', 'https://check.torproject.org/api/ip'))
    assert json.loads(exit_response.stdout)['IsTor'] is True
    def tor_redirect_count():
        table = smoke.compose('exec','-T','tor','iptables','-t','nat','-L','PREROUTING','-n','-v','-x').stdout
        return sum(int(line.split()[0]) for line in table.splitlines()
                   if 'REDIRECT' in line and '10.204.80.2' in line and 'tcp' in line)
    before = tor_redirect_count()
    command = [os.environ.get('WEBAPP_BROWSER_PYTHON', sys.executable),
               str(ROOT / 'tests/content_tor_browser.py'), str(folder / 'password')]
    # Allow the live Tor test window for each stage, including up to four
    # retrieval attempts with separate DNS, connection, and read waits.
    with browser_steps(command, timeout=600) as step:
        step('READY_TOR_DOWN')
        assert tor_redirect_count() > before, 'No agent transparent Tor redirect activity during real image retrieval'
        smoke.compose('stop', 'tor')
        step('READY_TOR_RESTART', send='down')
        smoke.compose('up', '-d', '--no-deps', '--wait', '--wait-timeout', '600', 'tor')
        step(send='restart')
        print('PASS: real image retrieval has separate Tor exit and transparent-route counter evidence', flush=True)


def run_suite():
    browser_python = os.environ.get('WEBAPP_BROWSER_PYTHON', sys.executable)
    ready = subprocess.run([browser_python, '-c',
        'from pathlib import Path; from playwright.sync_api import sync_playwright; '        'p=sync_playwright().start(); assert Path(p.chromium.executable_path).is_file(); p.stop()'],
        capture_output=True)
    if ready.returncode:
        raise RuntimeError('Install tests/requirements-browser.txt and Chromium, then set WEBAPP_BROWSER_PYTHON; see docs/webapp.md')
    failed = True
    with tempfile.TemporaryDirectory(prefix='private-hermes-ingress-') as directory, ExitStack() as resources:
        folder = Path(directory)
        # Only disposable credentials enter this project, never operator auth files.
        password = secrets.token_urlsafe(32)
        auth = {'password_hash': hash_password(password), 'secret': secrets.token_urlsafe(48)}
        (folder / 'auth.json').write_text(json.dumps(auth))
        (folder / 'password').write_text(password)
        values = dict(external_content='tor_proxied', onion_enabled='false', funnel_enabled='true', webapp_bind='127.0.0.1',
                      webapp_port='19120', webapp_username='admin', funnel_host='webapp-test.example.ts.net',
                      funnel_port='10000', tailscale_hostname='private-hermes')
        (folder / 'proxy.cfg').write_text(render_proxy(values))
        tls = folder / 'tls'
        tls.mkdir()
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-keyout', str(tls / 'key.pem'), '-out', str(tls / 'cert.pem'),
                        '-subj', '/CN=webapp-test.example.ts.net', '-addext',
                        'subjectAltName=DNS:webapp-test.example.ts.net'], check=True, capture_output=True)
        (tls / 'key.pem').chmod(0o644)  # disposable fixture key; readable by unprivileged TLS server
        os.environ.update(WEBAPP_PORT='19120', WEBAPP_USERNAME='admin',
                          WEBAPP_EXTERNAL_CONTENT='tor_proxied',
                          TAILSCALE_FUNNEL_ENABLED='true', TAILSCALE_FUNNEL_HOST='webapp-test.example.ts.net',
                          TAILSCALE_FUNNEL_PORT='10000', TS_AUTHKEY='',
                          WEBAPP_TERMINAL_ENVIRONMENT='code',
                          WEBAPP_TEST_CONFIG=str(folder), WEBAPP_TEST_PROXY=str(folder / 'proxy.cfg'),
                          WEBAPP_TEST_TLS=str(tls))
        resources.enter_context(smoke.storage_fixture())
        if '--live-egress' not in sys.argv:
            resources.enter_context(smoke.offline_tor_fixture())
            smoke.COMPOSE = smoke.compose_command(
                PROJECT, funnel=True,
                extra=('tests/compose.yaml', 'tests/webapp-compose.yaml', 'tests/offline-tor-compose.yaml'),
            )
        else:
            smoke.COMPOSE = smoke.compose_command(
                PROJECT, funnel=True,
                extra=('tests/compose.yaml', 'tests/webapp-compose.yaml'),
            )
        try:
            print('Starting real pinned Hermes with local and simulated HTTPS ingress...', flush=True)
            smoke.compose('up', '-d', '--no-build', '--wait', '--wait-timeout', '600')
            assert not smoke.compose('ps', '-q', 'tailscale').stdout.strip(), 'Real Tailscale must never start in tests'
            wait_ready()
            if '--image-download-only' in sys.argv:
                smoke.execute('hermes', '/opt/hermes/.venv/bin/python', '-c',
                              (ROOT / 'tests/fixtures/content-session.py').read_text(), '--download-icon', user='10000:10000')
                for content_mode in ('tor_proxied', 'ask', 'off', 'browser_native'):
                    os.environ['WEBAPP_EXTERNAL_CONTENT'] = content_mode
                    values['external_content'] = content_mode
                    (folder / 'proxy.cfg').write_text(render_proxy(values))
                    smoke.compose('up', '-d', '--no-deps', '--force-recreate', 'hermes', 'webapp-proxy')
                    wait_ready()
                    subprocess.run([browser_python, str(ROOT / 'tests/image_download_browser.py'),
                                    str(folder / 'password'), content_mode], check=True)
                failed = False
                return
            if '--live-egress' in sys.argv:
                live_egress_checks(folder)
                failed = False
                return
            if os.environ.get('COMPUTER_USE_ENABLED', 'false') == 'true' and '--terminal-only' not in sys.argv:
                origins = ('http://127.0.0.1:19120', 'https://webapp-test.example.ts.net:10000')
                for origin in origins:
                    subprocess.run([browser_python, str(ROOT / 'tests/computer_use_browser.py'),
                                    str(folder / 'password'), 'full', origin], check=True)
                import browser_use_smoke
                browser_use_smoke.check()
                for origin in origins:
                    subprocess.run([browser_python, str(ROOT / 'tests/browser_use_webapp.py'),
                                    str(folder / 'password'), origin], check=True)
                if '--browser-only' in sys.argv:
                    failed = False
                    return
            assert not smoke.compose('ps', '-q', 'x402_treazury').stdout.strip(), 'Unprepared research service must not start'
            smoke.python('hermes', "from hermes_cli.config import load_config,load_env; assert not any(k.startswith('x402_treazury_') for k in load_config().get('mcp_servers',{})); assert not load_env().get('X402_TREAZURY_MCP_TOKEN')")
            print('PASS: fresh authenticated Hermes webapp starts without wallet or research MCP registration', flush=True)
            smoke.compose('exec', '-T', '--user', '10005:10005', 'webapp-proxy', 'python3', '-c', """import pathlib,socket
status=dict(line.split(':',1) for line in pathlib.Path('/proc/1/status').read_text().splitlines() if ':' in line)
assert set(status['Uid'].split())=={'10005'}, status['Uid']
for key in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb'):
 assert int(status[key].strip(),16)==0, (key,status[key])
with socket.create_connection(('10.203.85.2',9120),timeout=2): pass
for host,port in (('10.203.85.2',22),('10.203.87.2',10000),('10.203.83.3',8337),('10.203.82.3',2222),('1.1.1.1',443),('192.168.1.1',80),('169.254.169.254',80)):
 try: socket.create_connection((host,port),timeout=.4)
 except OSError: pass
 else: raise AssertionError(('Proxy escaped fixed backend',host,port))
""")
            # Probe from the Funnel side: only its HTTPS-semantics listener is reachable.
            smoke.python('tls-fixture', """import socket
with socket.create_connection(('10.203.87.3',8443),timeout=2): pass
try: socket.create_connection(('10.203.87.3',19120),timeout=.4)
except OSError: pass
else: raise AssertionError('Funnel reached localhost frontend')
""")
            smoke.compose('restart', 'webapp-proxy')
            wait_ready()
            print('PASS: consolidated proxy drops all capabilities; fixed-backend egress and separate local/Funnel listeners survive restart', flush=True)
            for path in ('/api/config', '/api/config/defaults', '/api/config/schema',
                         '/api/model/info', '/api/dashboard/themes', '/api/dashboard/plugins',
                         '/api/fs/list?path=/workspace', '/api/fs/read-text?path=/workspace/test.txt',
                         '/api/fs/download?path=/workspace/test.txt', '/api/webapp/socket-ticket?socket=host-terminal',
                         '/api/ops/backup/chunk?archive=absent.zip', '/api/ops/transfer/profiles',
                         '/api/ops/transfer/profiles/status?action_id=absent'):
                code, _ = http(path)
                assert code in (401, 403), (path, code)
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *args, **kwargs):
                    return None
            no_redir = urllib.request.build_opener(_NoRedirect)
            for bypass in ('/login-x', '/login/anything', '/auth/login-x'):
                try:
                    with no_redir.open(urllib.request.Request('http://127.0.0.1:19120' + bypass), timeout=3) as resp:
                        raise AssertionError((bypass, resp.status))
                except urllib.error.HTTPError as error:
                    assert error.code in (302, 303, 307, 401, 403), (bypass, error.code)
            for path in ('/api/ops/transfer/chunk', '/api/ops/transfer/restore',
                         '/api/ops/transfer/pack', '/api/ops/transfer/pack/discard',
                         '/api/ops/transfer/profiles', '/api/ops/transfer/profiles/undo',
                         '/api/webapp/experiments/evaluate'):
                code, _ = http(path, headers={'Content-Type': 'application/json'}, data=b'{}')
                assert code in (401, 403), (path, code)
            assert http('/api/peer/health')[0] == 404  # No native peer-pass provider is configured.
            for host in ('attacker.invalid', 'localhost:1', 'localhost:19120.attacker.invalid'):
                assert http('/login', headers={'Host': host})[0] == 421, host
            print('PASS: real native auth guards API/file/ticket routes; exact Host enforcement rejects forged authorities', flush=True)
            # Mode changes use ordinary Compose environment reconciliation, without force-recreate.
            previous_mode = 'code'
            for terminal_mode in ('code', 'agent', 'code'):
                before = smoke.compose('ps', '-q', 'hermes').stdout.strip()
                os.environ['WEBAPP_TERMINAL_ENVIRONMENT'] = terminal_mode
                smoke.compose('up', '-d', '--no-deps', 'hermes')
                wait_ready()
                after = smoke.compose('ps', '-q', 'hermes').stdout.strip()
                if terminal_mode != previous_mode:
                    assert before != after, 'Terminal environment did not recreate Hermes'
                previous_mode = terminal_mode
                subprocess.run([browser_python, str(ROOT / 'tests/code_terminal_browser.py'),
                                str(folder / 'password'), terminal_mode], check=True)
            if '--terminal-only' in sys.argv:
                failed = False
                return
            browser_checks(folder / 'password')
            smoke.compose('restart', 'hermes')
            wait_ready()
            browser_checks(folder / 'password', 'restart')
            password = secrets.token_urlsafe(32)
            auth = {'password_hash': hash_password(password), 'secret': secrets.token_urlsafe(48)}
            (folder / 'auth.json').write_text(json.dumps(auth))
            (folder / 'password').write_text(password)
            # Seed real native history, privacy-assets plugin, and SSH media files
            # before the password-rotation restart so the plugin loads without an
            # extra recreate before the tor_proxied content-mode checks.
            content_fixture = (ROOT / 'tests/fixtures/content-session.py').read_text()
            smoke.python('hermes', content_fixture)
            smoke.python('executor', """import base64,wave
from pathlib import Path
Path('/workspace/private-content-local.png').write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC'))
with wave.open('/workspace/private-content-local.wav','wb') as f:
 f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b'\\x00\\x00'*8000)
""")
            video = smoke.execute('hermes', '/opt/hermes/.venv/bin/python', '-c', """import base64,subprocess
from pathlib import Path
p=Path('/tmp/private-content-local.mp4')
subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','color=black:s=16x16:d=1','-an','-c:v','libx264','-pix_fmt','yuv420p','-y',str(p)],check=True)
print(base64.b64encode(p.read_bytes()).decode())
""").stdout.strip()
            smoke.python('executor', "from pathlib import Path; import base64; Path('/workspace/private-content-local.mp4').write_bytes(base64.b64decode(" + repr(video) + "))")
            smoke.compose('run', '--rm', 'setup')
            smoke.compose('restart', 'hermes')
            wait_ready()
            browser_checks(folder / 'password', 'rotation')
            smoke.python('hermes', "from pathlib import Path; assert not Path('/tmp/webapp-browser-proof').exists()")
            smoke.python('executor', "from pathlib import Path; assert Path('/tmp/webapp-browser-proof').read_text().strip()=='browser-terminal'; assert Path('/workspace/webapp-browser-file.txt').read_text()=='browser file proof'")
            smoke.python('executor', """import pathlib,socket
for path in ('/run/webapp/auth.json','/opt/data/config.yaml','/run/tailscale/tailscaled.sock'):
 assert not pathlib.Path(path).exists(),path
for host,port in (('10.203.85.2',9120),('10.203.85.3',8080),('10.203.85.3',19120),('10.203.87.3',8443)):
 try: socket.create_connection((host,port),timeout=.5)
 except OSError: pass
 else: raise AssertionError('Executor reached private ingress')
""")
            print('PASS: default browser terminal and file API use SSH; executor cannot reach private ingress or credentials', flush=True)
            for content_mode in ('tor_proxied', 'ask', 'off', 'browser_native'):
                os.environ['WEBAPP_EXTERNAL_CONTENT'] = content_mode
                values['external_content'] = content_mode
                if content_mode != 'tor_proxied':
                    (folder / 'proxy.cfg').write_text(render_proxy(values))
                    smoke.compose('up', '-d', '--no-deps', '--force-recreate', 'hermes', 'webapp-proxy')
                    wait_ready()
                subprocess.run([os.environ.get('WEBAPP_BROWSER_PYTHON', sys.executable),
                                str(ROOT / 'tests/private_content_browser.py'), str(folder / 'password'),
                                content_mode], check=True)
                if os.environ.get('COMPUTER_USE_ENABLED', 'false') == 'true':
                    for screen_origin in ('http://127.0.0.1:19120', 'https://webapp-test.example.ts.net:10000'):
                        subprocess.run([browser_python, str(ROOT / 'tests/computer_use_browser.py'),
                                        str(folder / 'password'), 'capture', screen_origin], check=True)
                        subprocess.run([browser_python, str(ROOT / 'tests/browser_use_webapp.py'),
                                        str(folder / 'password'), screen_origin], check=True)
            # One live ask document crosses gateway restart and a policy change.
            os.environ['WEBAPP_EXTERNAL_CONTENT'] = 'ask'
            values['external_content'] = 'ask'
            (folder / 'proxy.cfg').write_text(render_proxy(values))
            smoke.compose('up', '-d', '--no-deps', '--force-recreate', 'hermes', 'webapp-proxy')
            wait_ready()
            command = [browser_python, str(ROOT / 'tests/content_stale_browser.py'), str(folder / 'password')]
            # Each local stage gets the WebApp readiness window. Restarts
            # and gateway backoff happen between browser stages.
            with browser_steps(command, timeout=120) as step:
                step('READY_RESTART')
                smoke.compose('restart', 'hermes')
                wait_ready()
                step('READY_OFF', send='restart')
                # A soft stop waits for the browser's open gateway WebSocket.
                smoke.compose('stop', '--timeout', '-1', 'webapp-proxy', timeout=15)
                os.environ['WEBAPP_EXTERNAL_CONTENT'] = 'off'
                values['external_content'] = 'off'
                (folder / 'proxy.cfg').write_text(render_proxy(values))
                smoke.compose('up', '-d', '--no-deps', '--force-recreate', 'hermes', 'webapp-proxy')
                wait_ready()
                step(send='off')
            # Restore the default for the remaining integrated activation checks.
            os.environ['WEBAPP_EXTERNAL_CONTENT'] = 'tor_proxied'
            values['external_content'] = 'tor_proxied'
            (folder / 'proxy.cfg').write_text(render_proxy(values))
            smoke.compose('up', '-d', '--no-deps', '--force-recreate', 'hermes', 'webapp-proxy')
            wait_ready()
            subprocess.run([os.environ.get('WEBAPP_BROWSER_PYTHON', sys.executable),
                            str(ROOT / 'tests/content_dns_browser.py'), str(folder / 'password')], check=True)
            # A mismatched ingress header is refused by the gateway; a stale
            # generated mode marker prevents HAProxy from listening at all.
            correct_proxy = render_proxy(values)
            (folder / 'proxy.cfg').write_text(correct_proxy.replace(
                'X-Private-Hermes-Content-Mode tor_proxied', 'X-Private-Hermes-Content-Mode off'))
            smoke.compose('restart', 'webapp-proxy')
            for attempt in range(480):
                try:
                    if http('/login')[0] == 503:
                        break
                except OSError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError('Gateway did not refuse mismatched ingress policy')
            (folder / 'proxy.cfg').write_text(correct_proxy.replace(
                'http-request set-header X-Private-Hermes-Content-Mode tor_proxied',
                'http-request del-header X-Private-Hermes-Content-Mode'))
            smoke.compose('restart','webapp-proxy')
            for attempt in range(480):
                try:
                    if http('/login')[0] == 503:
                        break
                except OSError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError('Gateway did not refuse missing ingress policy')
            (folder / 'proxy.cfg').write_text(correct_proxy.replace(
                '# WEBAPP_EXTERNAL_CONTENT=tor_proxied', '# WEBAPP_EXTERNAL_CONTENT=off', 1))
            since = datetime.now(timezone.utc).isoformat()
            smoke.compose('restart', 'webapp-proxy')
            identifier = smoke.compose('ps','-q','--all','webapp-proxy').stdout.strip()
            assert identifier, 'Missing proxy container after restart'
            for attempt in range(480):
                if proxy_exited_with_error(identifier, since):
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError('Proxy did not visibly refuse stale generated policy')
            assert 'External-content policy mismatch' in smoke.compose('logs','webapp-proxy').stdout
            try:
                http('/login')
            except OSError:
                pass
            else:
                raise AssertionError('Proxy exposed HTTP with mismatched generated policy')
            (folder / 'proxy.cfg').write_text(correct_proxy)
            smoke.compose('up','-d','--no-deps','--force-recreate','webapp-proxy')
            wait_ready()
            print('PASS: gateway/ingress mismatch and stale generated policy fail closed; corrected recreation restores access',flush=True)
            # Financial preparation is represented by a controlled result here;
            # serving is the real unfunded Rust fixture, with native Hermes RPC.
            sys.path.insert(0, str(ROOT / 'scripts'))
            from x402_treazury import Controller
            controller = Controller(smoke.COMPOSE)
            # Exercise detached runner exit-status/cleanup with a genuinely
            # absent wallet: production preparation must fail before funding.
            try:
                controller.wallet_command('prepare')
            except RuntimeError as error:
                assert 'exit 1' in str(error), error
            else:
                raise AssertionError('Missing wallet did not stop preparation')
            assert http('/login')[0] == 200
            print('PASS: detached preparation reports failure and cleans up without touching a wallet or stopping Hermes', flush=True)
            # An unrelated MCP entry must survive activation and disconnection.
            smoke.compose('run', '--rm', '-T', '--no-deps', '--entrypoint', '/opt/hermes/.venv/bin/python',
                          'setup', '-c',
                          "from pathlib import Path; import hermes_yaml as yaml; p=Path('/opt/data/config.yaml'); c=yaml.safe_load(p.read_text()); c.setdefault('mcp_servers',{})['unrelated']={'url':'http://10.203.84.10:8000/mcp'}; p.write_text(yaml.safe_dump(c,sort_keys=False))")
            controller.inspect = lambda: {'prepared': True}
            controller.activate()
            smoke.python('hermes', "from hermes_cli.config import load_config; assert len([k for k in load_config()['mcp_servers'] if k.startswith('x402_treazury_')])==12")
            controller.disconnect()
            smoke.compose('stop', '--timeout', '-1', 'x402_treazury')
            smoke.python('hermes', "from hermes_cli.config import load_config; assert not any(k.startswith('x402_treazury_') for k in load_config()['mcp_servers']); assert load_config()['mcp_servers']['unrelated']['url']=='http://10.203.84.10:8000/mcp'")
            assert http('/login')[0] == 200
            print('PASS: staged fixture activation probes twelve real MCP endpoints and reloads/disconnects native Hermes without restarting it', flush=True)
            # A missing provider must fail startup instead of serving an unguarded UI.
            smoke.python('hermes', """from hermes_cli.web_server import app, _configure_auth_gate
from hermes_cli.dashboard_auth import clear_providers
clear_providers()
try: _configure_auth_gate('0.0.0.0',False,None,None)
except SystemExit: pass
else: raise AssertionError('Missing authentication provider did not refuse startup')
""")
            # Invalid credentials must never replace the authenticated profile.
            (folder / 'auth.json').write_text('{}')
            result = smoke.compose('run', '--rm', 'setup', check=False)
            assert result.returncode != 0, 'Invalid credentials were accepted'
            smoke.python('hermes', "from hermes_cli.config import load_config; assert load_config()['webapp']['enabled'] is True")
            smoke.compose('stop', 'webapp-proxy')
            try:
                http('/login')
            except OSError:
                pass
            else:
                raise AssertionError('Stopped ingress remained reachable')
            print('PASS: invalid credentials refuse provisioning; stopping ingress closes local access; no real Tailscale node was enrolled', flush=True)
            failed = False
        except subprocess.CalledProcessError as error:
            # Logs may include gateway metadata, but test credentials are never printed.
            print((error.stdout or '')[-4000:], (error.stderr or '')[-4000:], flush=True)
            print(smoke.compose('logs','--tail','12','hermes','executor','webapp-proxy','setup','tls-fixture',check=False).stdout, flush=True)
            raise
        finally:
            if failed and os.getenv('KEEP_FAILED_TEST_STACK') == '1':
                print('Retained disposable ingress project; fixture files are under ' + directory, flush=True)
                # Preserve files while debugging; no operator secrets are present.
                import shutil
                shutil.copytree(folder, Path('/tmp/private-hermes-ingress-debug'), dirs_exist_ok=True)
            else:
                smoke.compose('down','--volumes','--remove-orphans',check=False)


def main():
    run_suite()


if __name__ == '__main__':
    main()
