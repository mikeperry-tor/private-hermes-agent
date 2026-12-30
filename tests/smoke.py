#!/usr/bin/env python3
"""Qualify actual Hermes SSH/Python execution and the isolated Compose topology.

Separate project, dummy teep key, no inference. Uses a disposable proxy health
endpoint, a real MCP client against an SSE fixture, and explicit forbidden peers.
"""
import json
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
import secrets
import shutil
import socket
import sys
import tempfile
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/provisioning'))
from storage import initialize as initialize_storage
from teep_auth import initialize_api_key, read_api_key

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from provisioning import initialize_setup, ensure_research_config_dir
from backup import EXCLUDED_VOLUMES, VOLUMES
from deployment import compose_base, compose_files, engine, engine_command, inspect_launch, parse_launch, prepare_launch, remove_networks

NETWORK_PREFIX = os.environ.get('NETWORK_PREFIX', '').strip() or '10.203'


def compose_command(project, funnel=False, extra=('tests/compose.yaml',), network_prefix=None):
    """Build a Compose command for a disposable test project without mutating os.environ."""
    prefix = network_prefix or NETWORK_PREFIX
    return ['env', f'COMPOSE_PROJECT_NAME={project}', f'NETWORK_PREFIX={prefix}',
            'SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=none',
            'SIDECAR_INTEGRATIONS_LAN_ENDPOINTS=none',
            'ENABLED_SIDECARS=',
            *compose_base(), '-p', project, *compose_files(funnel, extra=extra)]


COMPOSE = compose_command('private-hermes-test')


def remove_storage_fixture(root, marker, image=None):
    try:
        shutil.rmtree(root)
    except PermissionError:
        # Linux hosts need ownership returned from container UIDs.
        # A nonce and one explicit disposable bind keep this
        # metadata operation away from operator data.
        (root / '.test-storage').write_text(marker)
        script = '''import os, pathlib, stat, sys
root=pathlib.Path('/persistent-data')
assert root.joinpath('.test-storage').read_text()==sys.argv[1]
uid,gid=int(sys.argv[2]),int(sys.argv[3])
for base,dirs,files in os.walk(root):
 for path in [pathlib.Path(base),*(pathlib.Path(base)/p for p in dirs+files)]:
  meta=path.lstat()
  os.chown(path,uid,gid,follow_symlinks=False)
  if not stat.S_ISLNK(meta.st_mode): path.chmod(stat.S_IMODE(meta.st_mode)|(0o700 if stat.S_ISDIR(meta.st_mode) else 0o600))
'''
        # Rootless Podman maps the host user to container UID 0.
        owner = ('0', '0') if engine() == 'podman' else (str(os.getuid()), str(os.getgid()))
        # Do not reuse setup: its application-volume mounts would
        # recreate empty named volumes after the suite's shutdown.
        project = COMPOSE[COMPOSE.index('-p') + 1] if '-p' in COMPOSE else 'private-hermes'
        image_prefix = os.environ.get('IMAGE_PREFIX', '').strip() or project
        subprocess.run([*engine_command(), 'run', '--rm', '--network', 'none',
                        '--user', '0:0', '--cap-drop', 'ALL',
                        '--cap-add', 'CHOWN', '--cap-add', 'FOWNER',
                        '--cap-add', 'DAC_OVERRIDE', '--read-only',
                        '--security-opt', 'no-new-privileges:true',
                        '--tmpfs', '/tmp:mode=1777',
                        '--mount', f'type=bind,source={root},target=/persistent-data',
                        '--entrypoint', '/opt/hermes/.venv/bin/python',
                        image or f'{image_prefix}-agent:local', '-c', script, marker, *owner],
                       check=True)
        shutil.rmtree(root)


@contextmanager
def offline_tor_fixture():
    """Bind a disposable DisableNetwork 1 torrc for non-live-egress suites."""
    root = Path(__file__).resolve().parents[1]
    previous = os.environ.get('OFFLINE_TOR_TORRC')
    with tempfile.TemporaryDirectory(prefix='private-hermes-offline-tor-') as directory:
        torrc = Path(directory) / 'torrc'
        torrc.write_text((root / 'components/network/torrc').read_text() + '\nDisableNetwork 1\n')
        torrc.chmod(0o644)
        os.environ['OFFLINE_TOR_TORRC'] = str(torrc)
        try:
            yield torrc
        finally:
            if previous is None:
                os.environ.pop('OFFLINE_TOR_TORRC', None)
            else:
                os.environ['OFFLINE_TOR_TORRC'] = previous


def require_empty_project(project, extra_volumes=()):
    # A temporary bind fixture does not protect an existing project's volumes.
    volumes = subprocess.check_output([*engine_command(), 'volume', 'ls', '-q'], text=True)
    containers = subprocess.check_output(
        [*engine_command(), 'ps', '-aq', '--filter', f'label=com.docker.compose.project={project}'], text=True)
    targets = {f'{project}_{name}' for name in (*VOLUMES, *EXCLUDED_VOLUMES, *extra_volumes)}
    if containers.strip() or targets.intersection(volumes.splitlines()):
        raise RuntimeError(f'Refusing to reuse test project {project!r} with existing containers or volumes.')


@contextmanager
def storage_fixture(root=None, *, project=None, extra_volumes=()):
    require_empty_project(project or COMPOSE[COMPOSE.index('-p') + 1], extra_volumes=extra_volumes)
    if root is None:
        root = Path(tempfile.mkdtemp(prefix='private-hermes-storage-'))
    else:
        root = Path(root)
        root.mkdir(parents=True)
    initialize_storage(root)
    initialize_api_key(root)
    allowlist = root / 'mcp-allowlist.json'
    allowlist.write_text(json.dumps([
        {'ip': f'{NETWORK_PREFIX}.84.10', 'port': 8000},
        {'ip': f'{NETWORK_PREFIX}.84.3', 'port': 8000},
    ]) + '\n')
    allowlist.chmod(0o644)
    for name, octet in (('hermes-resolv.conf', 80), ('executor-resolv.conf', 81), ('sidecar-resolv.conf', 92)):
        resolv = root / name
        resolv.write_text(f'nameserver {NETWORK_PREFIX}.{octet}.3\noptions timeout:5 attempts:2\n')
        resolv.chmod(0o644)
    marker = secrets.token_hex(16)
    (root / '.test-storage').write_text(marker)
    previous = os.environ.get('TEST_DATA_DIR')
    previous_teep_port = os.environ.get('TEEP_HOST_PORT')
    os.environ['TEST_DATA_DIR'] = str(root)
    retain = False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(('127.0.0.1', 0))
            os.environ['TEEP_HOST_PORT'] = str(probe.getsockname()[1])
        ensure_research_config_dir(root)
        yield root
    except BaseException:
        retain = os.getenv('KEEP_FAILED_TEST_STACK') == '1'
        raise
    finally:
        try:
            if retain:
                print('Retained disposable bind data: ' + str(root), flush=True)
            else:
                remove_storage_fixture(root, marker)
        finally:
            if previous is None:
                os.environ.pop('TEST_DATA_DIR', None)
            else:
                os.environ['TEST_DATA_DIR'] = previous
            if previous_teep_port is None:
                os.environ.pop('TEEP_HOST_PORT', None)
            else:
                os.environ['TEEP_HOST_PORT'] = previous_teep_port


# Podman counterparts of the Docker host and VM addresses: pasta's address for the
# host, and the gateway address of each network, where aardvark-dns answers.
GATEWAYS = tuple(f'{NETWORK_PREFIX}.{octet}.1' for octet in (80, 81, 82, 83, 84, 85, 92))
PODMAN_HOST_TARGETS = ('169.254.1.2', *GATEWAYS)


def compose(*args, check=True, **kwargs):
    model, networked = inspect_launch(COMPOSE, parse_launch(args))
    if networked:
        prepare_launch(COMPOSE, model)
    # Include stopped profiled namespace users before removing their owners.
    # Report cleanup failures without replacing an original test exception.
    teardown = args[:1] == ('down',)
    command = [*COMPOSE, *(['--profile', '*'] if teardown else [])]
    result = subprocess.run(command + list(args), check=False if teardown else check,
                            text=True, capture_output=True, **kwargs)
    if teardown:
        if result.returncode:
            print('Disposable project cleanup failed:', result.stdout, result.stderr, flush=True)
            if sys.exc_info()[0] is None:
                result.check_returncode()
        else:
            remove_networks(COMPOSE)
    return result


def execute(service, *args, user=None, check=True):
    options = ['exec', '-T']
    if user is None and service == 'hermes':
        user = '10000:10000'
    if user:
        options += ['--user', user]
    return compose(*options, service, *args, check=check)


def curl(service, url, check=True, *, connect_timeout=3, max_time=35):
    return execute(service, 'curl', '--noproxy', '*', '-fsS', '--connect-timeout', str(connect_timeout),
                   '--max-time', str(max_time), url,
                   user='10000:10000' if service == 'executor' else None, check=check)


def public_ip(service):
    # Public Tor controls need DNS/circuit/TLS establishment, unlike forbidden
    # probes. resolv.conf already allows 5s x 2 DNS attempts before TLS setup.
    return json.loads(curl(service, 'https://check.torproject.org/api/ip',
                           connect_timeout=30, max_time=90).stdout)


def python(service, code, check=True):
    interpreter = '/opt/hermes/.venv/bin/python' if service == 'hermes' else 'python3'
    return execute(service, interpreter, '-c', code, user='10000:10000' if service == 'executor' else None, check=check)


def check_tcp(service, host, port, *, allowed):
    # A protocol error after the TCP handshake still means the port is reachable.
    result = python(service, f"""import socket
with socket.socket(socket.AF_INET6 if ':' in {host!r} else socket.AF_INET) as client:
    client.settimeout(3)
    print(client.connect_ex(({host!r}, {port})))
""")
    status = int(result.stdout.strip())
    assert (status == 0) == allowed, (service, host, port, allowed, status)


def namespace_owner_check(uid, gid):
    return f"""from pathlib import Path
status=dict(line.split(':',1) for line in Path('/proc/1/status').read_text().splitlines() if ':' in line)
assert [int(value) for value in status['Uid'].split()]==[{uid}]*4, status
assert [int(value) for value in status['Gid'].split()]==[{gid}]*4, status
assert not status['Groups'].split(), status
assert all(int(status[key].strip(),16)==0 for key in ('CapEff','CapPrm','CapInh','CapAmb','CapBnd')), status
assert status['NoNewPrivs'].strip()=='1', status
"""


def eventually(operation, attempts=4):
    for attempt in range(attempts):
        try:
            return operation()
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            if attempt == attempts - 1:
                raise
            time.sleep(2)


def start_stack(setup=True, *, services=None, connect_mcp=True):
    if setup:
        initialize_setup(COMPOSE)
    identifier = compose('ps', '-a', '-q', 'setup').stdout.strip()
    started = subprocess.check_output([*engine_command(), 'inspect', identifier, '--format', '{{.State.StartedAt}}'], text=True)
    # The unfunded test fixture intentionally connects its MCP inventory before
    # startup. Production only connects after authenticated endpoint readiness.
    if connect_mcp:
        compose('run', '--rm', '-T', '--no-deps', 'mcp-config', 'connect')
    selected = services or ('tor', 'agent-net', 'executor-net', 'sidecar-egress-net',
                            'executor', 'teep', 'fixture', 'sidecar-fixture', 'x402_treazury', 'hermes')
    compose('up', '-d', '--no-build', '--wait', '--no-deps', '--wait-timeout', '600', *selected)
    assert subprocess.check_output([*engine_command(), 'inspect', identifier, '--format', '{{.State.StartedAt}}'], text=True) == started


def run_suite():
    failed = True
    try:
        print('Starting isolated test stack...', flush=True)
        start_stack()
        for service, uid, gid in (('tor', 101, 102), ('agent-net', 65534, 65534),
                                  ('executor-net', 65534, 65534), ('sidecar-egress-net', 65534, 65534)):
            python(service, namespace_owner_check(uid, gid))
        print('PASS: steady-state namespace owners are unprivileged with empty capability sets', flush=True)
        for service in ('hermes', 'executor', 'sidecar-fixture'):
            response = eventually(lambda: public_ip(service))
            assert response['IsTor'] is True
        assert public_ip('teep')['IsTor'] is False
        assert json.loads(curl('hermes', f'http://{NETWORK_PREFIX}.83.3:8337/health').stdout)['status'] == 'ok'
        published = compose('port', 'teep', '8337').stdout.strip()
        assert published.startswith('127.0.0.1:'), published
        host_port = int(published.rsplit(':', 1)[1])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://{published}/health', timeout=5) as response:
            assert json.load(response)['status'] == 'ok'
        for allowed_host in (f'localhost:{host_port}', f'host.docker.internal:{host_port}'):
            req = urllib.request.Request(f'http://{published}/health', headers={'Host': allowed_host})
            with opener.open(req, timeout=5) as response:
                assert json.load(response)['status'] == 'ok', allowed_host
        try:
            opener.open(urllib.request.Request(
                f'http://{published}/health', headers={'Host': f'evil.example:{host_port}'}), timeout=5)
        except urllib.error.HTTPError as error:
            assert error.code == 403, error.code
        else:
            raise AssertionError('Teep accepted a disallowed Host header')
        teep_key = read_api_key(Path(os.environ['TEST_DATA_DIR']) / 'config/teep/api_key')
        # Resolve the named provider inside Hermes, including profile expansion
        # and credential selection. An empty body fails before paid inference.
        python('hermes', f"""
import http.client
from hermes_cli.runtime_provider import resolve_runtime_provider
provider = resolve_runtime_provider(requested='custom:teep')
assert provider['base_url'] == 'http://{NETWORK_PREFIX}.83.3:8337/v1'
connection = http.client.HTTPConnection('{NETWORK_PREFIX}.83.3', 8337, timeout=5)
connection.request('POST', '/v1/chat/completions', body=b'{{}}', headers={{
    'Content-Type': 'application/json', 'Authorization': 'Bearer ' + provider['api_key']}})
response = connection.getresponse()
assert response.status == 400, response.status
connection.close()
""")
        for auth_header in (None, 'Bearer wrong-key'):
            headers = {'Content-Type': 'application/json'}
            if auth_header is not None:
                headers['Authorization'] = auth_header
            try:
                opener.open(urllib.request.Request(
                    f'http://{published}/v1/chat/completions', data=b'{}', headers=headers), timeout=5)
            except urllib.error.HTTPError as error:
                assert error.code == 401, (auth_header, error.code)
                assert error.headers.get('WWW-Authenticate') == 'Bearer', error.headers
            else:
                raise AssertionError(('Teep accepted unauthenticated inference request', auth_header))
        try:
            opener.open(urllib.request.Request(
                f'http://{published}/v1/chat/completions', data=b'{}',
                headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {teep_key}'}), timeout=5)
        except urllib.error.HTTPError as error:
            assert error.code == 400, error.code
        else:
            raise AssertionError('Expected 400 on empty inference payload after passing auth')
        teep_logs = compose('logs', 'teep').stdout
        assert 'insecure permissions' not in teep_logs, teep_logs
        assert 'listen address is not loopback' not in teep_logs, teep_logs
        assert 'no local access controls' not in teep_logs, teep_logs
        print('PASS: teep enforces allowed_hosts and Bearer api_key from config/teep/api_key', flush=True)
        # Publishing must not create a new host/VM route for either isolated
        # namespace, or make the executor able to use inference indirectly.
        for service in ('hermes', 'executor', 'sidecar-fixture'):
            python(service, f"""import socket
for host in ('172.17.0.1','192.168.65.1','192.168.65.2','192.168.65.254',*{PODMAN_HOST_TARGETS!r}):
 try: socket.create_connection((host,{host_port}),timeout=.3).close()
 except OSError: pass
 else: raise AssertionError(('Published inference reached through host',host))
""")
        print('PASS: host loopback reaches teep; isolated agent/executor cannot reach its published host port', flush=True)
        print('PASS: agent and executor use Tor; single-service teep uses direct egress', flush=True)

        # Prove the forbidden peer exists and listens: failure cannot be mistaken
        # for protection merely because the target service is absent.
        check_tcp('fixture', f'{NETWORK_PREFIX}.80.10', 111, allowed=True)
        python('fixture', "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(2); s.sendto(b'probe',('127.0.0.1',111)); assert s.recv(1024)==b'rpcbind-open'")
        for service in ('hermes', 'executor', 'sidecar-fixture'):
            for host in (f'{NETWORK_PREFIX}.80.10', '172.17.0.1', '192.168.65.1', '192.168.65.2', '192.168.65.254', '169.254.169.254',
                         *PODMAN_HOST_TARGETS):
                check_tcp(service, host, 111, allowed=False)
            python(service, f"""import socket
for host in ({f'{NETWORK_PREFIX}.80.10'!r}, '172.17.0.1', '192.168.65.254', '169.254.1.2'):
 s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(.3)
 try:
  s.connect((host,111)); s.send(b'blocked'); s.recv(1024)
 except (TimeoutError, OSError): pass
 else: raise AssertionError('UDP reached prohibited peer')
 finally: s.close()
""")
            check_tcp(service, 'fd00::1', 111, allowed=False)
        for service in ('agent-net', 'executor-net', 'sidecar-egress-net'):
            rules = execute(service, 'iptables', '-L', 'OUTPUT', '-nvx').stdout
            assert any('DROP' in line and int(line.split()[0]) > 0 for line in rules.splitlines() if line.split() and line.split()[0].isdigit())
        # Hermes can reach each listener, including its own two test sockets.
        for host, port, blocked in (
            (f'{NETWORK_PREFIX}.83.3', 8337, ('executor', 'sidecar-fixture')),
            (f'{NETWORK_PREFIX}.82.2', 8642, ('executor',)),
            (f'{NETWORK_PREFIX}.82.3', 2222, ('sidecar-fixture',)),
            (f'{NETWORK_PREFIX}.84.2', 9120, ('sidecar-fixture',)),
            (f'{NETWORK_PREFIX}.84.10', 8000, ('sidecar-fixture',)),
        ):
            check_tcp('hermes', host, port, allowed=True)
            for service in blocked:
                check_tcp(service, host, port, allowed=False)
        print('PASS: host/VM, rpcbind TCP/UDP, IPv6, executor-to-agent, executor-to-teep, and sidecar internal targets blocked', flush=True)

        # The pinned known-host entry and readonly key are consumed by Hermes's
        # actual SSH backend, not a substitute SSH client or a local shell.
        terminal = python('hermes', """import json
from tools.terminal_tool import terminal_tool
result=json.loads(terminal_tool('id -u; printenv AGENT_ONLY_SENTINEL || echo absent', task_id='qualification'))
print(json.dumps(result))
assert '10000' in str(result) and 'absent' in str(result), result
assert 'must-not-reach-executor' not in str(result)
import asyncio
import hashlib
from pathlib import Path
from gateway.platforms.base import get_image_cache_dir
from gateway.session_images import _stage
from gateway.session_ingress_media import admit_attachments, restore_attachments
from terminal_backends.credential_files import agent_visible_output_path
from tools.vision_tools import _prepare_image
from tools.code_execution_tool import execute_code
from hermes_constants import get_hermes_home
from tui_gateway.server import _stage_session_file_attachment

def upload():
    staged = _stage(get_image_cache_dir(), {"filename": "sample.png", "content_base64":
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="})
    payload = admit_attachments([{"path": staged["path"], "mime": staged["mime"]}])
    path, = restore_attachments(payload)["media_urls"]
    Path(staged["path"]).unlink()
    image = asyncio.run(_prepare_image(path, "qualification", None, validate_decode=True))
    digest = hashlib.sha256(image.path.read_bytes()).hexdigest()
    image.path.unlink()
    remote = agent_visible_output_path(path)
    assert remote == f"~/.hermes/cache/documents/native-inputs/{digest}/{Path(path).name}", remote
    return remote, digest

remote, digest = upload()
result = json.loads(terminal_tool(f"sha256sum {remote}", task_id="qualification"))
assert result["output"].split()[0] == digest, result
remote, digest = upload()
code = f"import hashlib, pathlib; print(hashlib.sha256(pathlib.Path({remote!r}).expanduser().read_bytes()).hexdigest())"
result = json.loads(execute_code(code, task_id="qualification"))
assert digest in result["output"], result
file, _ = _stage_session_file_attachment(
    {"executor_attachment_session": "qualification", "profile_home": str(get_hermes_home())},
    raw_path="", data_url="data:text/plain;base64,aGVybWVz", name="notes.txt")
remote = agent_visible_output_path(str(file))
assert remote.startswith("~/.hermes/attachments/"), remote
result = json.loads(terminal_tool(f"cat {remote}", task_id="qualification"))
assert result["output"].strip() == "hermes", result
""")
        print(terminal.stdout.strip(), flush=True)
        print('PASS: retained WebApp images resolve in Hermes and match SSH shell and Python copies', flush=True)
        result = python('hermes', """import json
from tools.code_execution_tool import execute_code
r=json.loads(execute_code("import os; print('REMOTE_EXECUTION', os.getuid()); print(os.path.exists('/run/agent-ssh/id_ed25519'))", task_id='qualification'))
print(json.dumps(r))
assert 'REMOTE_EXECUTION 10000' in str(r), r
assert 'False' in str(r), r
""")
        print(result.stdout.strip(), flush=True)
        python('executor', """from pathlib import Path
status=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
assert all(int(status[key].strip(),16)==0 for key in ('CapEff','CapPrm','CapInh','CapAmb')), status
assert status['NoNewPrivs'].strip()=='1' and status['Seccomp'].strip()=='2', status
""")
        for service in ('hermes', 'executor', 'sidecar-fixture'):
            python(service, """import socket
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(.5)
for server in ('127.0.0.11', *GATEWAYS):
 try:
  s.sendto(bytes.fromhex('123401000001000000000000076578616d706c6503636f6d0000010001'),(server,53))
  s.recv(4096)
 except (OSError, TimeoutError): pass
 else: raise AssertionError(('Engine DNS bypass', server))
""".replace('GATEWAYS', repr(GATEWAYS)))
        print('PASS: actual Hermes terminal and execute_code run remotely without agent keys; code has no capabilities with NNP/seccomp active; embedded DNS blocked', flush=True)

        # Actual MCP SDK initialize/list/call over streamed HTTP/SSE for both
        # direct mcp-access (.84.10) and Tor-routed sidecar-egress-net (.84.3).
        for owner, mcp_host in (('fixture', f'{NETWORK_PREFIX}.84.10'),
                                ('sidecar-fixture', f'{NETWORK_PREFIX}.84.3')):
            python('hermes', f"""import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
async def main():
 async with streamable_http_client('http://{mcp_host}:8000/mcp') as (read,write,*_):
  async with ClientSession(read,write) as session:
   await session.initialize()
   tools=await session.list_tools()
   assert tools.tools[0].name=='echo'
   response=await session.call_tool('echo', {{'text':'streaming-ok'}})
   assert response.content[0].text=='streaming-ok'
asyncio.run(main())
""")
            check_tcp(owner, mcp_host, 8001, allowed=True)
            check_tcp('hermes', mcp_host, 8001, allowed=False)
            check_tcp('executor', mcp_host, 8000, allowed=False)
        # Non-agent peers on mcp-access cannot reach sidecar-egress-net even on allowlisted ports.
        check_tcp('fixture', f'{NETWORK_PREFIX}.84.3', 8000, allowed=False)
        print('PASS: selected MCP streaming ports work; unselected ports, peer mcp-access, and executor MCP access blocked', flush=True)

        if os.environ.get('COMPUTER_USE_ENABLED', 'false') == 'true':
            import computer_use_smoke
            computer_use_smoke.check()
            computer_use_smoke.switching_checks()

        # Host-controlled fixture launch only: model code never receives sudo.
        uid_probe = "import os,sys; os.setgroups([]); os.setgid(101); os.setuid(101); os.execvp('curl',['curl','--noproxy','*','-fsS','--connect-timeout',sys.argv[1],'--max-time',sys.argv[2],'https://check.torproject.org/api/ip'])"
        uid_result = eventually(lambda: execute('executor', 'python3', '-c', uid_probe, '30', '90', user='0:0'))
        assert json.loads(uid_result.stdout)['IsTor'] is True
        print('PASS: executor UID 101 still uses Tor', flush=True)

        compose('stop', 'tor')
        for service in ('hermes', 'executor', 'sidecar-fixture'):
            assert curl(service, 'https://check.torproject.org/api/ip', check=False).returncode != 0
        curl('hermes', f'http://{NETWORK_PREFIX}.83.3:8337/health')
        curl('hermes', f'http://{NETWORK_PREFIX}.84.10:8000/health')
        curl('hermes', f'http://{NETWORK_PREFIX}.84.3:8000/health')
        assert execute('executor', 'python3', '-c', uid_probe, '3', '35', user='0:0', check=False).returncode != 0
        print('PASS: Tor outage blocks public egress while local teep/MCP/sidecar stay available', flush=True)
        if os.environ.get('COMPUTER_USE_ENABLED', 'false') == 'true':
            execute('hermes', '/opt/hermes/.venv/bin/python', '-c', '''import json
from tools.browser_use_cli import browser_exec
r=json.loads(browser_exec('print("outage-remote")\\nimport urllib.request; urllib.request.urlopen("https://check.torproject.org/api/ip",timeout=5)',session='tor-outage'))
assert r.get('success') is False and 'outage-remote' in r.get('output',''),r
''', user='10000:10000')
        compose('up', '-d', '--wait', '--no-deps', '--wait-timeout', '600', 'tor')
        assert eventually(lambda: public_ip('executor'))['IsTor'] is True
        assert eventually(lambda: public_ip('sidecar-fixture'))['IsTor'] is True
        print('PASS: Tor restart restores executor and sidecar public egress through Tor', flush=True)
        if os.environ.get('COMPUTER_USE_ENABLED', 'false') == 'true':
            # public_ip above proves Tor recovery for this namespace. Confirm
            # the browser worker recovers there without another public TLS GET.
            expected_netns = python('executor', "import os; print(os.readlink('/proc/self/ns/net'))").stdout.strip()
            recovered = ("import os; assert os.readlink('/proc/self/ns/net')==" + repr(expected_netns) +
                         "; print('executor-recovered')")
            execute('hermes', '/opt/hermes/.venv/bin/python', '-c', f"""import json
from tools.browser_use_cli import browser_exec
r=json.loads(browser_exec({recovered!r},session='tor-outage'))
assert r.get('success') and r.get('output','').strip()=='executor-recovered',r
""", user='10000:10000')
            print('PASS: browser harness observes Tor outage and recovers in the Tor-qualified executor namespace without direct fallback', flush=True)
        failed = False
    except subprocess.CalledProcessError as error:
        print(error.stdout, error.stderr, flush=True)
        print(compose('logs', '--tail', '20', 'tor', 'agent-net', 'executor-net', 'sidecar-egress-net', 'executor', check=False).stdout)
        raise
    finally:
        if failed and os.getenv('KEEP_FAILED_TEST_STACK') == '1':
            print('Failed test stack retained for diagnosis: private-hermes-test', flush=True)
        else:
            compose('down', '--volumes', '--remove-orphans', check=False)


def main():
    with storage_fixture():
        run_suite()


if __name__ == '__main__':
    main()
