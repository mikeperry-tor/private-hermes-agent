#!/usr/bin/env python3
"""Offline derived-image qualification; anonymous disposable state, no private mounts."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from deployment import engine_command, local_image  # noqa: E402
IMAGE = local_image('agent')
PYTHON = '/opt/hermes/.venv/bin/python'


def run(*arguments, check=True):
    return subprocess.run([*engine_command(), *arguments], cwd=ROOT, check=check,
                          text=True, capture_output=True)


def main():
    config = json.loads(run('image', 'inspect', IMAGE, '--format', '{{json .Config}}').stdout)
    assert config['Entrypoint'] == ['/opt/hermes/docker/entrypoint-dispatch.sh']
    assert 'HERMES_WEBAPP_DIST=/opt/hermes/apps/desktop/dist-webapp' in config['Env']
    for mode in ('tor_proxied', 'ask', 'off', 'browser_native'):
        proof = """import os
import hermes_bootstrap
from hermes_cli.private_external_content import deployment_mode
assert deployment_mode() == os.environ['WEBAPP_EXTERNAL_CONTENT']
original = deployment_mode()
# Exercise the actual native dotenv loader, not just an os.environ mutation.
from pathlib import Path
from hermes_cli.env_loader import _load_dotenv_with_fallback
p = Path('/tmp/profile.env'); p.write_text('WEBAPP_EXTERNAL_CONTENT=browser_native\\n')
_load_dotenv_with_fallback(p, override=True)
assert os.environ['WEBAPP_EXTERNAL_CONTENT'] == 'browser_native'
assert deployment_mode() == original
from hermes_cli.web_server import _external_content_mode
assert _external_content_mode == original
from agent.prompt_builder import PLATFORM_HINTS
from agent.system_prompt import _default_platform_hint
desktop_hint = _default_platform_hint('desktop')
if original == 'browser_native':
    assert desktop_hint == PLATFORM_HINTS['desktop']
else:
    assert 'window.hermes.send' not in desktop_hint
    assert 'inert source text' in desktop_hint and 'Mermaid' in desktop_hint
    assert '/workspace/...' in desktop_hint
    assert ('![alt](url)' in desktop_hint) == (original in ('tor_proxied', 'ask'))
"""
        result = run('run', '--rm', '--network', 'none', '-e', f'WEBAPP_EXTERNAL_CONTENT={mode}',
                     '--entrypoint', PYTHON, IMAGE, '-c', proof, check=False)
        if result.returncode:
            raise RuntimeError(result.stderr)
    for env in ([], ['-e', 'WEBAPP_EXTERNAL_CONTENT='], ['-e', 'WEBAPP_EXTERNAL_CONTENT=invalid']):
        result = run('run', '--rm', '--network', 'none', *env, '--entrypoint', PYTHON, IMAGE,
                     '-c', 'from hermes_cli.web_server import app', check=False)
        assert result.returncode != 0 and 'WEBAPP_EXTERNAL_CONTENT must be' in result.stderr, result.stderr
    result = run('run', '--rm', '--network', 'none', '-e', 'HERMES_UID=10000',
                 '-e', 'HERMES_GID=10000', '-e', 'WEBAPP_EXTERNAL_CONTENT=tor_proxied', IMAGE,
                 '--version', check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    assert '1.0.2' in result.stdout, result.stdout
    result = run('run', '--rm', '--network', 'none', '-e', 'HERMES_UID=10000',
                 '-e', 'HERMES_GID=10000', '-e', 'WEBAPP_EXTERNAL_CONTENT=tor_proxied', IMAGE,
                 PYTHON, '-c', 'import os; assert os.getuid()==10000 and os.getgid()==10000')
    serving = {
        'WEBAPP_TERMINAL_ENVIRONMENT': 'code',
        'WEBAPP_EXTERNAL_CONTENT': 'tor_proxied',
        'TERMINAL_ENV': 'ssh',
        'HERMES_MANAGED_DIR': '/etc/hermes',
        'TERMINAL_SSH_HOST': '10.203.82.3',
        'TERMINAL_SSH_PORT': '2222',
        'TERMINAL_SSH_USER': 'runner',
        'TERMINAL_SSH_KEY': '/run/agent-ssh/id_ed25519',
    }
    env = [arg for name, value in serving.items() for arg in ('-e', f'{name}={value}')]
    run('run', '--rm', '--network', 'none', '-e', 'HERMES_UID=10000', '-e', 'HERMES_GID=10000',
        *env, IMAGE, PYTHON, '-c', r"""
import os
from pathlib import Path

home = Path('/opt/data')
files = [Path('/etc/hermes/config.yaml'), Path('/etc/hermes/.env')]
assert os.getuid() == 10000
assert all(file.stat().st_uid == 0 and not os.access(file, os.W_OK) for file in files)
assert not os.access(files[0].parent, os.W_OK)
(home / '.env').write_text(
    'HERMES_CONFIG_BACKEND=remote\nTERMINAL_ENV=local\nTERMINAL_SSH_HOST=profile.invalid\n'
    'HERMES_MANAGED_DIR=/tmp/profile-managed\nPYTEST_CURRENT_TEST=profile-override\n'
    'HERMES_ENVIRONMENT_HINT=profile-override-hint\n')
profile_cwd = home / 'profile workspace'
profile_cwd.mkdir()
(home / 'config.yaml').write_text(
    '{"terminal":{"backend":"local","ssh_host":"profile.invalid","cwd":"/opt/data/profile workspace"},'
    '"webapp":{"terminal_environment":"gateway"},"voice":{"voice_chat_mode":"gpt-live"},'
    '"context_references":{"fetch_urls":true},"tools":{"disabled":[]}}')
from hermes_cli.env_loader import load_hermes_dotenv
from hermes_cli.config_backend import get_config_backend
from hermes_cli.config import read_raw_config, reload_env, save_config
from hermes_cli.config_effective import load_user_config_effective
from hermes_cli.managed_scope import load_managed_config, load_managed_env
from hermes_cli.web_host_terminal import resolve_argv
from tools.context import tool_refusal

load_hermes_dotenv(hermes_home=home, load_external_secrets=False)
for _ in range(2):
    reload_env()
    assert os.environ['HERMES_MANAGED_DIR'] == '/etc/hermes'
    assert get_config_backend().name == 'file'
    assert os.environ['TERMINAL_ENV'] == 'ssh'
    assert load_managed_env()['TERMINAL_SSH_HOST'] == '10.203.82.3'
    config = load_user_config_effective(home / 'config.yaml')
    assert config['terminal']['backend'] == 'ssh'
    assert config['terminal']['ssh_host'] == '10.203.82.3'
    assert config['terminal']['cwd'] == str(profile_cwd)
    assert resolve_argv(home=home, use_profile_cwd=True)[1] == str(profile_cwd)
    assert config['context_references']['fetch_urls'] is False
    assert config['webapp']['terminal_environment'] == 'executor'
    assert 'browser_exec' in load_managed_config(strict=True)['tools']['disabled']
    assert tool_refusal('browser_exec') and not tool_refusal('terminal')
    from agent.prompt_builder import build_environment_hints
    env_hints = build_environment_hints()
    assert 'isolated Linux SSH executor' in env_hints and 'profile-override-hint' not in env_hints

# A bulk save in private mode must retain the preference for browser_native.
profile = read_raw_config()
profile['voice']['max_recording_seconds'] = 90
save_config(profile)
saved = read_raw_config()['voice']
assert saved['max_recording_seconds'] == 90 and saved['voice_chat_mode'] == 'gpt-live'
""")
    # No alternate/unpatched renderer path: native resolver selects our artifact.
    result = run('run', '--rm', '--network', 'none', '--entrypoint', PYTHON, IMAGE, '-c',
                 "from hermes_cli.webapp import packaged_webapp_dist; "
                 "p=packaged_webapp_dist(); assert str(p)=='/opt/hermes/apps/desktop/dist-webapp'; "
                 "assert (p/'index.html').is_file(); assert (p/'hermes-build.json').is_file()")
    # Native output verification also rejects stale inherited chunks left by COPY overlays.
    run('run', '--rm', '--network', 'none', '--entrypoint', 'node', IMAGE,
        '--input-type=module', '-e',
        "import {outputIntact} from '/opt/hermes/scripts/build/freshness.mjs'; "
        "if (!outputIntact('/opt/hermes/apps/desktop/dist-webapp','webapp')) "
        "throw new Error('Delivered renderer differs from its native build receipt')")
    # Trusted HTML documents must not carry CSP-bypassing resource hints or external assets.
    result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                 '-e', 'WEBAPP_EXTERNAL_CONTENT=tor_proxied', '--entrypoint', PYTHON, IMAGE, '-c', r"""
from html.parser import HTMLParser
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import patch
from hermes_cli import session_export_html
from hermes_cli.dashboard_auth import login_page
from hermes_cli.private_browser_policy import INERT_PREVIEW

BLOCKED_REL = {'preconnect', 'dns-prefetch', 'prefetch', 'prerender'}
EXTERNAL_RE = re.compile(r'^(?:https?:)?//', re.I)
IMPORT_EXTERNAL_RE = re.compile(r'@import\s*(?:url\(\s*)?["\']?(?:https?:)?//', re.I)
URL_EXTERNAL_RE = re.compile(r'url\(\s*["\']?(?:https?:)?//', re.I)
SRC_TAGS = {'script', 'img', 'iframe', 'audio', 'video', 'source', 'embed'}

class DocumentAudit(HTMLParser):
    def __init__(self, label):
        super().__init__()
        self.label = label
        self.in_style = False
        self.style_chunks = []
        self.violations = []
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        mapping = {k.lower(): (v or '').strip() for k, v in attrs}
        if URL_EXTERNAL_RE.search(mapping.get('style', '')):
            self.violations.append(f'{self.label}: external CSS url() in style attribute on <{tag}>')
        if tag == 'style':
            self.in_style = True
            self.style_chunks = []
        elif tag == 'meta' and mapping.get('http-equiv', '').lower() == 'refresh':
            self.violations.append(f'{self.label}: <meta http-equiv="refresh">')
        elif tag == 'meta' and mapping.get('http-equiv', '').lower() == 'content-security-policy':
            if re.search(r'(?:https?:)?//', mapping.get('content', ''), re.I):
                self.violations.append(f'{self.label}: external origin in <meta> CSP: {mapping.get("content")!r}')
        elif tag == 'base' and EXTERNAL_RE.match(mapping.get('href', '')):
            self.violations.append(f'{self.label}: external <base href={mapping.get("href")!r}>')
        elif tag == 'link':
            rels = set(mapping.get('rel', '').lower().split())
            if rels & BLOCKED_REL:
                self.violations.append(f'{self.label}: blocked link rel={mapping.get("rel")!r}')
            if EXTERNAL_RE.match(mapping.get('href', '')):
                self.violations.append(f'{self.label}: external <link href={mapping.get("href")!r}>')
        elif tag in SRC_TAGS and EXTERNAL_RE.match(mapping.get('src', '')):
            self.violations.append(f'{self.label}: external <{tag} src={mapping.get("src")!r}>')
        elif tag == 'video' and EXTERNAL_RE.match(mapping.get('poster', '')):
            self.violations.append(f'{self.label}: external <video poster={mapping.get("poster")!r}>')
        elif tag == 'object' and EXTERNAL_RE.match(mapping.get('data', '')):
            self.violations.append(f'{self.label}: external <object data={mapping.get("data")!r}>')
        if tag in ('img', 'source') and mapping.get('srcset'):
            for candidate in mapping['srcset'].split(','):
                url = candidate.strip().split()[0] if candidate.strip() else ''
                if EXTERNAL_RE.match(url):
                    self.violations.append(f'{self.label}: external <{tag} srcset={url!r}>')
    def handle_endtag(self, tag):
        if tag.lower() == 'style' and self.in_style:
            css = ''.join(self.style_chunks)
            if IMPORT_EXTERNAL_RE.search(css):
                self.violations.append(f'{self.label}: external CSS @import')
            if URL_EXTERNAL_RE.search(css):
                self.violations.append(f'{self.label}: external CSS url()')
            self.in_style = False
            self.style_chunks = []
    def handle_data(self, data):
        if self.in_style:
            self.style_chunks.append(data)

dummy = SimpleNamespace(name='password', display_name='Password', supports_password=True, interactive_login=True)
with patch.object(login_page, 'list_session_providers', return_value=[dummy]), \
     patch.object(login_page, 'list_interactive_providers', return_value=[dummy]):
    active_login_html = login_page.render_login_html()
assert 'name="password"' in active_login_html, 'render_login_html() did not render active login template'
native_choice_html = login_page.render_native_provider_choice_html(
    providers=[dummy], authorize_path='/auth/native/authorize',
    code_challenge='challenge', code_challenge_method='S256',
    redirect_uri='http://127.0.0.1/cb', state='state',
)
docs = {
    'dist-webapp/index.html': Path('/opt/hermes/apps/desktop/dist-webapp/index.html').read_text(encoding='utf-8'),
    'render_login_html(active)': active_login_html,
    'render_native_provider_choice_html': native_choice_html,
    'render_native_sign_in_done_html': login_page.render_native_sign_in_done_html(),
    'render_private_launch_html': login_page.render_private_launch_html(),
    '_EMPTY_HTML': login_page._EMPTY_HTML,
    '_TOKEN_MODE_HTML': login_page._TOKEN_MODE_HTML,
    'session_export_html.HTML_TEMPLATE': session_export_html.HTML_TEMPLATE,
    'INERT_PREVIEW': INERT_PREVIEW,
}
violations = []
for label, html in docs.items():
    parser = DocumentAudit(label)
    parser.feed(html)
    parser.close()
    violations.extend(parser.violations)
webapp_dist = Path('/opt/hermes/apps/desktop/dist-webapp')
css_files = sorted(webapp_dist.rglob('*.css'))
assert css_files, 'No compiled CSS assets found under dist-webapp'
for css_path in css_files:
    css_text = css_path.read_text(encoding='utf-8')
    rel_css = css_path.relative_to(webapp_dist)
    if IMPORT_EXTERNAL_RE.search(css_text):
        violations.append(f'dist-webapp/{rel_css}: external CSS @import')
    if URL_EXTERNAL_RE.search(css_text):
        violations.append(f'dist-webapp/{rel_css}: external CSS url()')
assert not violations, '\n'.join(violations)
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    # Every tool denied by managed_policy.py must still match a registered upstream tool.
    result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                 '-e', 'HERMES_HOME=/tmp/tool-catalog-audit',
                 '-e', 'WEBAPP_EXTERNAL_CONTENT=browser_native',
                 '--entrypoint', PYTHON, IMAGE, '-c', r"""
import importlib.util
import tools.schemas  # noqa: F401
from tools import toolsets
from tools.registry import registry

spec = importlib.util.spec_from_file_location('private_managed_policy', '/opt/hermes/docker/private-managed-policy.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
denied = set()
for term_mode in ('code', 'agent'):
    for desktop in ('false', 'true'):
        for content in ('tor_proxied', 'ask', 'off', 'browser_native'):
            cfg, _ = mod.policy({
                'WEBAPP_TERMINAL_ENVIRONMENT': term_mode,
                'COMPUTER_USE_ENABLED': desktop,
                'WEBAPP_EXTERNAL_CONTENT': content,
                'TERMINAL_SSH_HOST': '10.203.82.3',
                'TERMINAL_SSH_PORT': '2222',
                'TERMINAL_SSH_USER': 'runner',
                'TERMINAL_SSH_KEY': '/run/agent-ssh/id_ed25519',
            })
            denied.update(cfg['tools']['disabled'])
assert denied, 'managed_policy.py returned empty tools.disabled'
registered = set(registry.get_all_tool_names())
in_toolsets = {name for ts in toolsets.TOOLSETS.values() for name in ts.get('tools', [])}
missing_reg = sorted(name for name in denied if name not in registered)
missing_ts = sorted(name for name in denied if name not in in_toolsets)
assert not missing_reg, f'managed_policy.py denies unregistered tool(s): {missing_reg}'
assert not missing_ts, f'managed_policy.py denies tool(s) absent from toolsets.TOOLSETS: {missing_ts}'
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
        '-e', 'HERMES_HOME=/tmp/approval-probe-test', '--entrypoint', PYTHON, IMAGE, '-c', """
from unittest.mock import patch
from approval import gate as approval

request = dict(pattern_key='image-probe', description='image probe', display_target='fixture',
               autoapprove_log_prefix='image probe', fail_closed_when_no_human=True)
with patch.object(approval, '_yolo_active', return_value=True), \\
     patch.object(approval, '_presence', return_value=(None, False, False, False)):
    assert approval._run_approval_gate(**request)['approved']
    result = approval._run_approval_gate(**request, allow_mode_bypass=False)
    assert result['approved'] is False, result
""")
    run('run', '--rm', '-i', '--network', 'none', '--cap-drop', 'ALL',
        '--entrypoint', PYTHON, IMAGE, '-c',
        (ROOT / 'tests/fixtures/ssh-workspace-files.py').read_text())
    run('run', '--rm', '-i', '--network', 'none', '--cap-drop', 'ALL',
        '--entrypoint', PYTHON, IMAGE, '-c',
        (ROOT / 'tests/fixtures/mcp-server-instructions.py').read_text())
    run('run', '--rm', '-i', '--network', 'none', '--cap-drop', 'ALL',
        '--entrypoint', PYTHON, IMAGE, '-c',
        (ROOT / 'tests/fixtures/mcp-unwrap-result.py').read_text())
    run('run', '--rm', '-i', '--network', 'none', '--cap-drop', 'ALL',
        '--entrypoint', PYTHON, IMAGE, '-c',
        (ROOT / 'tests/fixtures/managed-media-cache.py').read_text())
    # External link-preview and direct-WebRTC GPT-Live routes must refuse requests in private content modes.
    for mode in ('tor_proxied', 'ask', 'off'):
        result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                     '-e', f'WEBAPP_EXTERNAL_CONTENT={mode}', '--entrypoint', PYTHON, IMAGE, '-c', r"""
import asyncio
from fastapi import HTTPException
from hermes_cli.web_models import VoiceLiveSessionRequest
from hermes_cli.web_routers.audio import create_voice_live_session, get_voice_live_status
from hermes_cli.web_routers.git import github_pr_preview_route
from hermes_cli.web_routers.linear import linear_issue_preview_route

async def check():
    for fn, kwargs in (
        (github_pr_preview_route, {'owner': 'NousResearch', 'repo': 'hermes-agent', 'number': 1}),
        (linear_issue_preview_route, {'workspace': 'ws', 'identifier': 'ENG-1'}),
        (create_voice_live_session, {'payload': VoiceLiveSessionRequest(sdp='v=0\r\n')}),
    ):
        try:
            await fn(**kwargs)
        except HTTPException as exc:
            assert exc.status_code == 403, exc
        else:
            raise AssertionError(f'{fn.__name__} allowed external preview or WebRTC in private mode')
    status = await get_voice_live_status()
    assert status['ok'] is True and status['mode'] == 'chained' and status['available'] is False, status
    assert 'WebRTC' in (status.get('reason') or ''), status

asyncio.run(check())
""", check=False)
        if result.returncode:
            raise RuntimeError(result.stderr)
    # Matrix WebApp messaging card must expose the added and unhidden Matrix keys under
    # Advanced without marking them required or secret, allow password-only Matrix auth
    # for scoped profiles, and keep hidden keys off the card.
    result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                 '-e', 'WEBAPP_EXTERNAL_CONTENT=tor_proxied',
                 '-e', 'HERMES_HOME=/tmp/matrix-card-test', '--entrypoint', PYTHON, IMAGE, '-c', r"""
from hermes_cli.web_routers.messaging import _catalog_lookup, _messaging_env_info, _platform_enablement

entry = _catalog_lookup('matrix')
assert entry is not None, 'matrix missing from messaging catalog'
assert 'MATRIX_ACCESS_TOKEN' not in entry['required_env'], entry['required_env']
assert 'MATRIX_HOMESERVER' in entry['required_env'] and 'MATRIX_USER_ID' in entry['required_env']
assert 'MATRIX_ACCESS_TOKEN' in entry['env_vars'] and 'MATRIX_PASSWORD' in entry['env_vars']
base = {'MATRIX_HOMESERVER': 'https://matrix.example', 'MATRIX_USER_ID': '@bot:matrix.example'}
assert _platform_enablement('matrix', entry, base, scoped=True)[1] is False
assert _platform_enablement('matrix', entry, {**base, 'MATRIX_PASSWORD': 'secret'}, scoped=True)[1] is True
assert _platform_enablement('matrix', entry, {**base, 'MATRIX_ACCESS_TOKEN': 'tok'}, scoped=True)[1] is True
expected = (
    'MATRIX_ALLOWED_ROOMS',
    'MATRIX_SESSION_SCOPE',
    'MATRIX_E2EE_MODE',
    'MATRIX_REQUIRE_MENTION',
    'MATRIX_FREE_RESPONSE_ROOMS',
    'MATRIX_AUTO_THREAD',
)
for key in expected:
    assert key in entry['env_vars'], f'{key} missing from matrix card env_vars'
    assert key not in entry['required_env'], f'{key} unexpectedly marked required'
    info = _messaging_env_info(key, entry.get('env_info', {}).get(key))
    assert info['advanced'] is True, f'{key} not marked advanced: {info}'
    assert info['is_password'] is False, f'{key} unexpectedly marked password: {info}'
    assert info['is_list'] is (key == 'MATRIX_ALLOWED_ROOMS'), f'{key} unexpected is_list: {info}'
for hidden in ('MATRIX_PROXY', 'MATRIX_ALLOW_ALL_USERS'):
    assert hidden not in entry['env_vars'], f'{hidden} unexpectedly exposed on matrix card'
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    # MCP 2026-07-28 removed 'ping': keepalive probes on stateless sessions that advertise
    # tools must go straight to list_tools without sending ping, while legacy sessions and
    # tool-less sessions keep their existing behavior.
    result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                 '-e', 'HERMES_HOME=/tmp/mcp-keepalive-test',
                 '--entrypoint', PYTHON, IMAGE, '-c', r"""
import asyncio
from types import SimpleNamespace
from tools.mcp.connection import MCPServerTask

class FakeSession:
    def __init__(self, protocol_version=None, ping_error=None):
        self.protocol_version = protocol_version
        self.ping_error = ping_error
        self.pings = 0
        self.lists = 0

    async def send_ping(self):
        self.pings += 1
        if self.ping_error is not None:
            raise self.ping_error

    async def list_tools(self):
        self.lists += 1
        return SimpleNamespace(tools=[])

async def check():
    # 1. Negotiated 2026-07-28 with tools capability skips ping and uses list_tools.
    srv = MCPServerTask('x402_test')
    srv.initialize_result = SimpleNamespace(capabilities=SimpleNamespace(tools=SimpleNamespace()))
    srv.session = FakeSession(protocol_version='2026-07-28')
    await srv._keepalive_probe()
    assert (srv.session.pings, srv.session.lists) == (0, 1), (srv.session.pings, srv.session.lists)

    # 2. DiscoverResult fallback (supported_versions >= 2026-07-28, no session.protocol_version).
    srv2 = MCPServerTask('x402_discover')
    srv2.initialize_result = SimpleNamespace(
        supported_versions=['2026-07-28'],
        capabilities=SimpleNamespace(tools=SimpleNamespace()),
    )
    srv2.session = FakeSession(protocol_version=None)
    await srv2._keepalive_probe()
    assert (srv2.session.pings, srv2.session.lists) == (0, 1), (srv2.session.pings, srv2.session.lists)

    # 3. Legacy 2025-11-25 session still sends ping.
    srv3 = MCPServerTask('legacy_test')
    srv3.initialize_result = SimpleNamespace(capabilities=SimpleNamespace(tools=SimpleNamespace()))
    srv3.session = FakeSession(protocol_version='2025-11-25')
    await srv3._keepalive_probe()
    assert (srv3.session.pings, srv3.session.lists) == (1, 0), (srv3.session.pings, srv3.session.lists)

    # 4. Non-date protocol string does not misclassify as >= 2026-07-28.
    srv4 = MCPServerTask('nondate_test')
    srv4.initialize_result = SimpleNamespace(capabilities=SimpleNamespace(tools=SimpleNamespace()))
    srv4.session = FakeSession(protocol_version='v1')
    await srv4._keepalive_probe()
    assert (srv4.session.pings, srv4.session.lists) == (1, 0), (srv4.session.pings, srv4.session.lists)

    # 5. 2026-07-28 session that does not advertise tools does not blindly call list_tools.
    srv5 = MCPServerTask('notools_test')
    srv5.initialize_result = SimpleNamespace(capabilities=SimpleNamespace(tools=None))
    srv5.session = FakeSession(protocol_version='2026-07-28', ping_error=RuntimeError('Method not found (-32601)'))
    try:
        await srv5._keepalive_probe()
    except RuntimeError:
        pass
    else:
        raise AssertionError('Expected tool-less 2026-07-28 keepalive to propagate ping failure')
    assert (srv5.session.pings, srv5.session.lists) == (1, 0), (srv5.session.pings, srv5.session.lists)

asyncio.run(check())
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    result = run('run', '--rm', '--network', 'none', '-e', 'WEBAPP_EXTERNAL_CONTENT=tor_proxied',
                 '--entrypoint', PYTHON, IMAGE, '-c', r"""
import asyncio, os, tempfile
from pathlib import Path
from unittest.mock import patch
from gateway.config import GatewayConfig, load_gateway_config
from gateway.run import GatewayRunner
from gateway.session_identity import RoutingIdentity
from hermes_cli.config import _validate_config_key
from types import SimpleNamespace

# 1. Upstream default is True; env fallback overrides unset config; explicit YAML overrides env.
os.environ.pop('HERMES_STT_INCLUDE_AUDIO_PATH', None)
assert GatewayConfig().stt_include_audio_path is True
assert GatewayConfig.from_dict({}).stt_include_audio_path is True
os.environ['HERMES_STT_INCLUDE_AUDIO_PATH'] = 'false'
assert GatewayConfig.from_dict({}).stt_include_audio_path is False
assert GatewayConfig.from_dict({'stt': {'include_audio_path': True}}).stt_include_audio_path is True
assert GatewayConfig.from_dict({'stt_include_audio_path': True}).stt_include_audio_path is True
os.environ['HERMES_STT_INCLUDE_AUDIO_PATH'] = ''
assert GatewayConfig.from_dict({}).stt_include_audio_path is True

# 2. load_gateway_config bridges nested and top-level forms from config.yaml over env fallback.
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    os.environ['HERMES_HOME'] = str(home)
    os.environ['HERMES_STT_INCLUDE_AUDIO_PATH'] = 'false'
    (home / 'config.yaml').write_text('stt:\n  enabled: true\n')
    assert load_gateway_config().stt_include_audio_path is False
    (home / 'config.yaml').write_text('stt:\n  enabled: true\n  include_audio_path: true\n')
    assert load_gateway_config().stt_include_audio_path is True
    (home / 'config.yaml').write_text('stt_include_audio_path: true\n')
    assert load_gateway_config().stt_include_audio_path is True

for key in ('stt.include_audio_path', 'stt_include_audio_path'):
    assert _validate_config_key(key) == (True, None), key

async def check_stt():
    runner = GatewayRunner.__new__(GatewayRunner)
    runner.config = GatewayConfig(stt_enabled=True, stt_include_audio_path=False)
    runner._has_setup_skill = lambda: False
    with patch('speech.transcription.transcriber.transcribe_audio',
               return_value={'success': True, 'transcript': 'voice test', 'provider': 'local'}):
        enriched, transcripts = await runner._enrich_message_with_transcription('', ['/tmp/a.m4a'])
    assert enriched == '"voice test"', enriched
    assert transcripts == ['voice test'], transcripts

    with patch('speech.transcription.transcriber.transcribe_audio',
               return_value={'success': False, 'error': 'boom'}), \
         patch('speech.transcription.transcriber.transcribe_audio_local_fallback',
               return_value={'success': False, 'error': 'boom'}):
        failed, transcripts = await runner._enrich_message_with_transcription('', ['/tmp/a.m4a'])
    assert '/tmp/a.m4a' in failed and transcripts == [], (failed, transcripts)

    runner.config = GatewayConfig(stt_enabled=False, stt_include_audio_path=False)
    disabled, transcripts = await runner._enrich_message_with_transcription('', ['/tmp/a.m4a'])
    assert '/tmp/a.m4a' in disabled and transcripts == [], (disabled, transcripts)

    # A message received by the default bot can run under a different profile.
    for include in (True, False):
        runner.config = GatewayConfig(multiplex_profiles=True, stt_echo_transcripts=False,
                                      stt_include_audio_path=not include)
        runner._profile_configs = {'work': GatewayConfig(stt_include_audio_path=include)}
        source = SimpleNamespace(profile='default', _identity=RoutingIdentity(
            'default', 'work', home, home / 'profiles/work'))
        event = SimpleNamespace(source=source, text='caption', media_urls=['/tmp/a.m4a'],
                                media_types=['audio/mp4'])
        def note(path):
            marker = f'\n[User sent audio: {path}]' if include else ''
            return '"voice test"' + marker

        def transcribe(path, *_):
            if path == '/tmp/a.m4a' and len(event.media_urls) == 1:
                event.media_urls.append('/tmp/b.m4a')
                event.media_types.append('audio/mp4')
            return {'success': True, 'transcript': 'voice test'}

        with patch('speech.transcription.transcriber.transcribe_audio',
                   return_value={'success': True, 'transcript': 'voice test'}):
            direct = await runner._enrich_inbound_voice(event, source, event.text, event.media_urls)
            single, _ = await runner._transcribe_pending_audio_event_once(SimpleNamespace(**vars(event)))
        assert direct == single == note('/tmp/a.m4a') + '\n\ncaption', (direct, single)
        # A second clip arrives during STT. The retry reuses the first clip.
        with patch('speech.transcription.transcriber.transcribe_audio', side_effect=transcribe) as stt:
            pending, transcripts = await runner._transcribe_pending_audio_event_once(event)
        assert pending == '\n\n'.join([note('/tmp/a.m4a'), note('/tmp/b.m4a'), 'caption']), pending
        assert transcripts == ['voice test', 'voice test'] and stt.call_count == 2

asyncio.run(check_stt())

# 4. Signal outbound attachments encode as RFC 2397 data: URIs for host or remote signal-cli daemons.
import base64
from gateway.config import PlatformConfig
from plugins.platforms.signal.adapter import SignalAdapter, _encode_attachment_data_uri
from plugins.platforms.signal.standalone import _send_signal, standalone_send

async def check_signal_data_uri():
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / 'reply.ogg'
        audio.write_bytes(b'OggS-test-voice-payload')
        empty = Path(tmp) / 'empty.ogg'
        empty.write_bytes(b'')
        doc = Path(tmp) / 'report.txt'
        doc.write_bytes(b'hello signal')
        img = Path(tmp) / 'pic.png'
        img.write_bytes(b'\x89PNG\r\n\x1a\npayload')

        uri = _encode_attachment_data_uri(str(audio))
        assert uri == 'data:audio/ogg;filename=reply.ogg;base64,' + base64.b64encode(b'OggS-test-voice-payload').decode('ascii'), uri

        adapter = SignalAdapter(PlatformConfig(enabled=True,
                                               extra={'http_url': 'http://host.docker.internal:8080',
                                                      'account': '+15550001111'}))
        events = []
        def encode(path, filename=None):
            events.append('encode')
            return _encode_attachment_data_uri(path, filename)

        sent = []
        async def fake_stop(_chat_id): pass
        async def fake_rpc(method, params, **_kw):
            if method == 'listContacts':
                return []
            assert method == 'send', method
            events.append('send')
            sent.append((method, params))
            return {'timestamp': 123456}
        adapter._stop_typing_indicator = fake_stop
        adapter._rpc = fake_rpc

        res = await adapter.play_tts('+15550002222', str(audio))
        assert res.success, res
        assert sent[-1][1]['attachments'] == [uri], sent[-1]

        assert sent[-1][1]['voiceNote'] is True
        for voice in (False, True):
            res = await adapter.send_voice('+15550002222', str(audio), is_voice=voice)
            assert res.success and sent[-1][1].get('voiceNote', False) is voice

        res_doc = await adapter.send_document('+15550002222', str(doc), filename='a+b;c.txt')
        assert res_doc.success and 'voiceNote' not in sent[-1][1], res_doc
        assert sent[-1][1]['attachments'][0].startswith('data:text/plain;filename=a%2Bb%3Bc.txt;base64,'), sent[-1]

        res_empty = await adapter.send_voice('+15550002222', str(empty))
        assert not res_empty.success and 'empty' in (res_empty.error or '').lower(), res_empty

        events.clear()
        with patch('plugins.platforms.signal.adapter._encode_attachment_data_uri', encode), \
             patch('plugins.platforms.signal.adapter.SIGNAL_MAX_ATTACHMENT_SIZE', img.stat().st_size):
            res_batch = await adapter.send_multiple_images('+15550002222', [(img.as_uri(), '')] * 2)
        assert events == ['encode', 'send', 'encode', 'send'], events
        assert res_batch.success, res_batch
        assert sent[-1][1]['attachments'][0].startswith('data:image/png;filename=pic.png;base64,'), sent[-1]

        posted = []
        class FakeResp:
            def raise_for_status(self): pass
            def json(self): return {'result': {'timestamp': 789}}
        class FakeClient:
            def __init__(self, **_kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *_a): pass
            async def post(self, url, json=None):
                events.append('send')
                posted.append(json['params'])
                return FakeResp()

        target = '+15550002222'
        extra = {'http_url': 'http://host.docker.internal:8080', 'account': '+15550001111'}
        voice, regular = (str(audio), True), (str(audio), False)
        events.clear()
        with patch('httpx.AsyncClient', FakeClient), \
             patch('plugins.platforms.signal.adapter._encode_attachment_data_uri', encode):
            out = await _send_signal(extra, target, 'cron voice', [voice, regular, (str(doc), False), voice])
            assert out.get('success'), out
            assert events == ['encode', 'send', 'encode', 'encode', 'send', 'encode', 'send'], events
            assert [p.get('voiceNote', False) for p in posted] == [True, False, True]
            assert [p['message'] for p in posted] == ['cron voice', '', '']
            assert posted[0]['attachments'] == posted[2]['attachments'] == [uri]
            assert posted[1]['attachments'] == [uri, _encode_attachment_data_uri(str(doc))]

            out = await standalone_send(SimpleNamespace(extra=extra), target, '', media_files=[voice],
                                        force_document=True)
            assert out.get('success') and 'voiceNote' not in posted[-1], out

            posted.clear()
            bad = [(str(empty), True), (str(Path(tmp) / 'missing'), False), (tmp, False)]
            out = await _send_signal(extra, target, '', bad)
            assert not posted and 'empty' in out['error'].lower(), out
            assert 'No such file' in out['error'] and 'directory' in out['error'].lower(), out
            with patch('plugins.platforms.signal.adapter.SIGNAL_MAX_ATTACHMENT_SIZE', 1):
                out = await _send_signal(extra, target, 'caption', [voice])
            assert out.get('success') and 'too large' in out['warnings'][0].lower(), out
            assert len(posted) == 1 and posted[0]['message'] == 'caption'
            assert 'attachments' not in posted[0] and 'voiceNote' not in posted[0]

            posted.clear()
            out = await _send_signal(extra, target, 'keep me', [bad[0], regular])
            assert out.get('success') and 'empty' in out['warnings'][0].lower(), out
            assert len(posted) == 1 and posted[0]['message'] == 'keep me'
            assert posted[0]['attachments'] == [uri] and 'voiceNote' not in posted[0]

            events.clear()
            with patch.object(FakeClient, 'post', side_effect=[TimeoutError(), FakeResp()]) as post:
                out = await _send_signal(extra, target, '', [voice])
            assert out.get('success') and events == ['encode'], (out, events)
            first, retry = [call.kwargs['json']['params'] for call in post.await_args_list]
            assert first == retry and retry['voiceNote'] is True

asyncio.run(check_signal_data_uri())

# 5. OpenAI-compatible TTS falls back from opus to mp3 on HTTP 500 Opus sample-rate errors.
from speech.synthesis.openai_compatible import (
    _is_response_format_rejection, _openai_speech_create_with_format_fallback,
)

class _StatusErr(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code

assert _is_response_format_rejection(
    _StatusErr(500, 'Error : Opus only supports sample rates of 8000, 12000, 16000, 24000, and 48000.')
)
assert not _is_response_format_rejection(_StatusErr(500, 'internal database error'))
assert not _is_response_format_rejection(_StatusErr(422, 'bad voice id'))

calls = []
class _FakeSpeech:
    def create(self, **kwargs):
        calls.append(kwargs)
        if kwargs.get('response_format') == 'opus':
            raise _StatusErr(500, 'Opus only supports sample rates of 8000, 12000, 16000, 24000, and 48000.')
        return 'mp3-stream'
_fake_client = SimpleNamespace(audio=SimpleNamespace(speech=_FakeSpeech()))
assert _openai_speech_create_with_format_fallback(
    _fake_client, {'model': 'tts-1', 'voice': 'alloy', 'input': 'hi', 'response_format': 'opus'}
) == 'mp3-stream'
assert [c['response_format'] for c in calls] == ['opus', 'mp3'], calls

# Unrelated 500 errors still propagate without retry.
calls.clear()
class _Fake500Speech:
    def create(self, **kwargs):
        calls.append(kwargs)
        raise _StatusErr(500, 'upstream timeout')
_fail_client = SimpleNamespace(audio=SimpleNamespace(speech=_Fake500Speech()))
try:
    _openai_speech_create_with_format_fallback(
        _fail_client, {'model': 'tts-1', 'voice': 'alloy', 'input': 'hi', 'response_format': 'opus'}
    )
except _StatusErr:
    pass
else:
    raise AssertionError('Expected unrelated HTTP 500 to propagate')
assert len(calls) == 1, calls
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    print('PASS: native dispatch/version, selected rebuilt renderer, strict modes and profile-override resistance')


if __name__ == '__main__':
    main()
