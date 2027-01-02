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
    assert '1.1.1' in result.stdout, result.stdout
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
    assert 'For permitted public URLs, when a skill references web_search or web_extract' in env_hints
    assert 'never use MCP tools to bypass Hermes security' in env_hints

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
     patch.object(login_page, 'list_interactive_entries', return_value=[('password', dummy)]):
    active_login_html = login_page.render_login_html()
assert 'name="password"' in active_login_html, 'render_login_html() did not render active login template'
native_choice_html = login_page.render_native_provider_choice_html(
    providers=[('password', dummy)], authorize_path='/auth/native/authorize',
    code_challenge='challenge', code_challenge_method='S256',
    redirect_uri='http://127.0.0.1/cb', state='state',
)
from hermes_cli import oauth_callback_page
assert 'fonts.googleapis.com' not in oauth_callback_page.CALLBACK_SECURITY_HEADERS['Content-Security-Policy']
assert 'fonts.gstatic.com' not in oauth_callback_page.CALLBACK_SECURITY_HEADERS['Content-Security-Policy']
docs = {
    'dist-webapp/index.html': Path('/opt/hermes/apps/desktop/dist-webapp/index.html').read_text(encoding='utf-8'),
    'render_login_html(active)': active_login_html,
    'render_native_provider_choice_html': native_choice_html,
    'render_native_sign_in_done_html': login_page.render_native_sign_in_done_html(),
    'render_private_launch_html': login_page.render_private_launch_html(),
    'render_oauth_callback_page': oauth_callback_page.render_oauth_callback_page(heading='Signed in', status='success'),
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
        (ROOT / 'tests/fixtures/managed-media-cache.py').read_text())
    # External link-preview and direct-WebRTC GPT-Live routes must refuse requests in private content modes.
    for mode in ('tor_proxied', 'ask', 'off'):
        result = run('run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                     '-e', f'WEBAPP_EXTERNAL_CONTENT={mode}', '--entrypoint', PYTHON, IMAGE, '-c', r"""
import asyncio
from fastapi import HTTPException
from hermes_cli.web_models import VoiceLiveReleaseRequest, VoiceLiveSessionRequest
from hermes_cli.web_routers.audio import (
    create_voice_live_session,
    get_gemini_live_models,
    get_voice_live_status,
    release_voice_live_session,
)
from hermes_cli.web_routers.git import github_pr_preview_route
from hermes_cli.web_routers.linear import linear_issue_preview_route

async def check():
    for fn, kwargs in (
        (github_pr_preview_route, {'owner': 'NousResearch', 'repo': 'hermes-agent', 'number': 1}),
        (linear_issue_preview_route, {'workspace': 'ws', 'identifier': 'ENG-1'}),
        (create_voice_live_session, {'payload': VoiceLiveSessionRequest(sdp='v=0\r\n')}),
        (release_voice_live_session, {'payload': VoiceLiveReleaseRequest(engine='gpt-live', release_id='r1')}),
        (get_gemini_live_models, {}),
    ):
        try:
            await fn(**kwargs)
        except HTTPException as exc:
            assert exc.status_code == 403, exc
        else:
            raise AssertionError(f'{fn.__name__} allowed external preview or WebRTC in private mode')
    status = await get_voice_live_status()
    assert status['ok'] is True and status['mode'] == 'chained' and status['available'] is False, status
    assert status['engines'] == {}, status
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
import asyncio, inspect, json, os, shutil
from fastapi import HTTPException
from approval.context import get_cron_job_context
from gateway.config import GatewayConfig
from hermes_cli.config_defaults import DEFAULT_CONFIG
from hermes_cli.plugins_cadence import auto_apply_enabled
from hermes_cli.web_routers import audio as audio_routes
from plugins.platforms.google_chat.adapter import GoogleChatAdapter
from plugins.platforms.signal.adapter import _encode_attachment_data_uri
from plugins.platforms.simplex.adapter import _SHARED_FILES
from speech.synthesis.openai_compatible import _is_response_format_rejection
from tools import browser_use_cli
from tools.calls import CallIds, _pre_dispatch_guards
from tools.mcp.manager import get_mcp_server_instructions
from tools.mcp.policy import _McpUnwrappedResult
from unittest.mock import patch

# Downstream 0004: unattended plugin auto-apply stays disabled by default, with explicit opt-in preserved.
assert DEFAULT_CONFIG['plugins']['auto_apply'] is False
assert auto_apply_enabled(lambda _s, _k: None) is False
assert auto_apply_enabled(lambda _s, _k: True) is True

# Downstream 0008: all live-voice routes fail closed in private content modes.
async def check_voice_live_routes():
    status = await audio_routes.get_voice_live_status()
    assert status['ok'] is True and status['mode'] == 'chained' and status['available'] is False
    assert status['engines'] == {}, status
    for call in (
        audio_routes.create_voice_live_session(audio_routes.VoiceLiveSessionRequest(engine='gpt-live', sdp='v=0\r\n')),
        audio_routes.release_voice_live_session(audio_routes.VoiceLiveReleaseRequest(engine='gpt-live', release_id='r1')),
        audio_routes.get_gemini_live_models(),
    ):
        try:
            await call
        except HTTPException as exc:
            assert exc.status_code == 403, exc
        else:
            raise AssertionError('Expected 403 for live-voice route in tor_proxied mode')

asyncio.run(check_voice_live_routes())

# Combined W3-1 + W4-5: executor-only browser_exec enforces cron deny and always_llm guardian before dispatch.
dispatched = []
guardian_calls = []

def fake_browser_exec(cache_key, code, session, timeout_s, task_id):
    dispatched.append(code)
    return json.dumps({'success': True})

with patch.dict(os.environ, {'HERMES_CRON_SESSION': '1', 'HERMES_CRON_JOB_ID': 'build-probe'}), \
     patch('bots.desktop.placement.executor_only', return_value=True), \
     patch('tools.browser_use_executor.execute', side_effect=fake_browser_exec):
    with patch('approval.context._get_cron_approval_mode', return_value='deny'):
        res = json.loads(browser_use_cli.browser_exec(code='print(1)', task_id='build-probe'))
        assert 'error' in res and not dispatched, (res, dispatched)
    with patch('approval.context._get_cron_approval_mode', return_value='always_llm'), \
         patch('approval.smart._smart_approve', side_effect=lambda cmd, _d: (guardian_calls.append(cmd), 'deny')[1]):
        res = json.loads(browser_use_cli.browser_exec(code='print(2)', task_id='build-probe'))
        assert 'error' in res and not dispatched and len(guardian_calls) == 1, (res, dispatched, guardian_calls)
    guardian_calls.clear()
    with patch('approval.context._get_cron_approval_mode', return_value='always_llm'), \
         patch('approval.smart._smart_approve', side_effect=lambda cmd, _d: (guardian_calls.append(cmd), 'approve')[1]):
        res = json.loads(browser_use_cli.browser_exec(code='print(3)', task_id='build-probe'))
        assert res.get('success') is True and dispatched == ['print(3)'] and len(guardian_calls) == 1, (res, dispatched, guardian_calls)

# Built-image smoke checks for promoted Wave 4 upstream candidates (full behavioral
# coverage runs in upstream pytest on W4-3, W4-4, and W4-5).
assert shutil.which('ffmpeg') and shutil.which('ffprobe')
assert GatewayConfig().stt_include_audio_path is True
assert callable(get_cron_job_context) and 'cron_smart_policy' in DEFAULT_CONFIG['approvals']
assert 'mimetypes.guess_type' in inspect.getsource(GoogleChatAdapter.send_voice)
assert _SHARED_FILES == '/mnt/simplex-files'
assert callable(_encode_attachment_data_uri) and callable(_is_response_format_rejection)
assert callable(get_mcp_server_instructions) and getattr(_McpUnwrappedResult('ok'), '_mcp_is_ok', False) is True
with patch('hermes_cli.plugins._dispatch_pre_tool_call_hooks', side_effect=RuntimeError('sentinel')):
    _, blocked = _pre_dispatch_guards('terminal', {'command': 'ls'}, False, CallIds(), [])
assert blocked is not None and blocked[1] == 'plugin_block' and 'sentinel' not in blocked[2], blocked
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    # Downstream 0008: skills hub search/preview (stock and plugin provider) fail closed in off mode,
    # and /api/skills/hub/sources skips hermes-index availability/featured network fetches.
    result = run('run', '--rm', '--network', 'none', '-e', 'WEBAPP_EXTERNAL_CONTENT=off',
                 '--entrypoint', PYTHON, IMAGE, '-c', r"""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import HTTPException
from hermes_cli.skill_catalog import http as skill_catalog_http
from hermes_cli.web_routers import skills as skills_routes

async def check():
    for path in ('/api/skills/hub/search', '/api/skills/hub/preview'):
        req = SimpleNamespace(url=SimpleNamespace(path=path), query_params={}, method='GET')
        try:
            await skill_catalog_http.delegate(req, lambda _r: None)
        except HTTPException as exc:
            assert exc.status_code == 403, exc
        else:
            raise AssertionError(f'Expected 403 from CatalogRoute.delegate for {path} in off mode')
    for call in (
        skills_routes.search_skills_hub(q='weather', source='all'),
        skills_routes.preview_skill_hub(identifier='plugin.corp:weather'),
    ):
        try:
            await call
        except HTTPException as exc:
            assert exc.status_code == 403, exc
        else:
            raise AssertionError('Expected 403 from skills hub route in off mode')

    class ForbiddenIndexSource:
        def source_id(self):
            return 'hermes-index'

        @property
        def is_available(self):
            raise AssertionError('hermes-index is_available must not be read in off mode')

        def search(self, *args, **kwargs):
            raise AssertionError('hermes-index search must not run in off mode')

    with patch.object(skills_routes, '_hub_sources', return_value=[ForbiddenIndexSource()]), \
         patch.object(skills_routes, '_installed_hub_identifiers', return_value={'official/demo': {'name': 'demo'}}), \
         patch('tools.skills_hub_search.searched_sources', side_effect=lambda srcs: srcs):
        payload = await skills_routes.list_skills_hub_sources()
        assert payload['index_available'] is False and payload['featured'] == [], payload
        assert payload['sources'] == [{'id': 'hermes-index', 'label': 'Hermes Index', 'available': False, 'searchable': True}], payload
        assert payload['installed'] == {'official/demo': {'name': 'demo'}}, payload

asyncio.run(check())
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    # Standalone candidates 0011-0013, synced wave hotfixes 0014-0015, and bundled skills reach the runtime image as UID 10000.
    result = run('run', '--rm', '--user', '10000:10000', '--network', 'none', '-e', 'HERMES_HOME=/tmp/web-candidates-smoke',
                 '--entrypoint', PYTHON, IMAGE, '-c', r"""
import importlib.util
import os
from pathlib import Path
import stat
from unittest.mock import patch
from tools import web_tools

# 0015: skills_config category picker preserves mixed categories on cancel and excludes essential skills.
from hermes_cli import skills_config
with patch('hermes_cli.curses_ui.curses_checklist', lambda _t, _l, pre, **kw: set(kw['cancel_returns'])):
    kept = skills_config._toggle_by_category(
        [{'name': 'alpha', 'category': 'research'}, {'name': 'beta', 'category': 'research'}],
        {'beta'},
    )
assert kept == {'beta'}, kept
with patch('hermes_cli.curses_ui.curses_checklist',
           lambda _t, labels, pre, **_kw: {0} if pre == set() and labels == ['autonomous-ai-agents (1 skills)'] else set()):
    reenabled = skills_config._toggle_by_category(
        [{'name': 'hermes-agent', 'category': 'autonomous-ai-agents'}, {'name': 'codex', 'category': 'autonomous-ai-agents'}],
        {'codex'},
    )
assert reenabled == set(), reenabled

# 0014: host-owned profile read routing reaches session_files and files routers in the runtime image.
from hermes_cli.web_routers import files as files_routes, session_files
smoke_home = Path('/tmp/web-candidates-smoke')
smoke_skill = smoke_home / 'skills' / 'smoke-demo' / 'SKILL.md'
smoke_skill.parent.mkdir(parents=True, exist_ok=True)
smoke_skill.write_text('# smoke\n', encoding='utf-8')
assert session_files.host_read_profile_candidate(
    str(smoke_skill), smoke_home, smoke_home / 'cache' / 'documents' / 'native-inputs'
) == 'skill'
assert session_files.is_host_read_file(
    str(smoke_skill), None, file_url_path=files_routes._file_url_path,
    profile_scope=files_routes._config_profile_scope, get_hermes_home=lambda: smoke_home,
) is True
assert hasattr(files_routes, '_remote_read_request')
assert hasattr(session_files, 'resolve_remote_read_request')

# 0011: unconfigured web_extract skips baked-in ddgs and reaches the keyless ring,
# and search-only Firecrawl with keyless_fallback=false does not unlock anonymous extract.
from plugins.web.firecrawl import provider as firecrawl_provider
with patch.object(web_tools, '_load_web_config', return_value={}), \
     patch.object(web_tools, 'read_selection', return_value=None), \
     patch.object(web_tools, '_is_tool_gateway_ready', return_value=False), \
     patch('tools.managed_tool_gateway.peek_nous_access_token', return_value=None), \
     patch('agent.web_search_registry._keyless_tier_enabled', return_value=True):
    assert web_tools._ddgs_package_importable() is True
    assert web_tools._get_search_backend() == 'ddgs'
    assert web_tools._get_extract_backend() in ('exa', 'parallel', 'firecrawl', 'keenable')
with patch.object(web_tools, '_load_web_config', return_value={'search_backend': 'firecrawl', 'keyless_fallback': False}), \
     patch('agent.web_search_registry._keyless_tier_enabled', return_value=False):
    assert firecrawl_provider._get_direct_firecrawl_config('extract') is None

# 0012: grounded-citations ingest decodes concatenated JSON and classifies Exa and Markdown shapes.
spec = importlib.util.spec_from_file_location(
    'gc_sources_smoke', '/opt/hermes/skills/research/grounded-citations/scripts/sources.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
payloads = mod.load_json_payloads('{"url":"https://a.example","markdown":"body","next":[{"url":"https://skip.example"}]}\n{"x402_pricing":{"amount":"0.002"}}\n')
assert [u for u, _ in mod.urls_from_json(payloads)] == ['https://a.example']
assert mod.read_events_from_json(payloads) == [('https://a.example', 'retrieved', '')]

# 0013: blocked-page-recovery documents auth-wall redirects.
skill_text = Path('/opt/hermes/skills/web/blocked-page-recovery/SKILL.md').read_text(encoding='utf-8')
assert 'Auth-wall redirects' in skill_text

# Packaged Private Hermes host helper modules and SSH config are root-owned 0644
# and readable/importable by UID 10000 regardless of host checkout umask.
import importlib
for helper_path in (
    '/opt/hermes/hermes_cli/private_addressing.py',
    '/opt/hermes/docker/private-managed-policy.py',
    '/opt/hermes/hermes_cli/private_external_content.py',
    '/opt/hermes/hermes_cli/private_public_images.py',
    '/opt/hermes/hermes_cli/private_browser_policy.py',
    '/etc/ssh/private-hermes-ssh.conf',
):
    info = Path(helper_path).stat()
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 0, 0o644), (
        helper_path, info.st_uid, info.st_gid, oct(info.st_mode)
    )
    assert Path(helper_path).read_text(encoding='utf-8')
for mod_name in (
    'hermes_cli.private_addressing',
    'hermes_cli.private_external_content',
    'hermes_cli.private_public_images',
    'hermes_cli.private_browser_policy',
):
    importlib.import_module(mod_name)

# Bundled Private Hermes conditional skills: research/anymd-sidecar and
# research/library-curator have normalized root-owned world-readable
# permissions, sync as UID 10000, and gate on their MCP toolsets.
from agent import prompt_builder
from tools import skills_sync
assert os.geteuid() == 10000
research_dir = Path('/opt/hermes/skills/research')
anymd_dir = research_dir / 'anymd-sidecar'
anymd_skill = anymd_dir / 'SKILL.md'
curator_dir = research_dir / 'library-curator'
curator_skill = curator_dir / 'SKILL.md'
assert anymd_skill.is_file()
assert curator_skill.is_file()
for directory in (research_dir, anymd_dir, curator_dir):
    info = directory.stat()
    assert info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o755, (directory, info.st_uid, oct(info.st_mode))
for skill_file in (anymd_skill, curator_skill):
    skill_info = skill_file.stat()
    assert skill_info.st_uid == 0 and stat.S_IMODE(skill_info.st_mode) == 0o644, (
        skill_file, skill_info.st_uid, oct(skill_info.st_mode)
    )
bundled_names = {name for name, _ in skills_sync._discover_bundled_skills(Path('/opt/hermes/skills'))}
assert 'anymd-sidecar' in bundled_names
assert 'library-curator' in bundled_names
assert 'grounded-citations' in bundled_names
synced = skills_sync.sync_skills(quiet=True)
assert 'anymd-sidecar' in synced['copied']
assert 'library-curator' in synced['copied']
skills_dir = Path('/tmp/web-candidates-smoke/skills')
hidden_prompt = prompt_builder.build_skills_system_prompt(
    available_tools={'skill_view', 'terminal'},
    available_toolsets={'skills', 'terminal'},
    skills_dir_override=skills_dir,
)
assert 'anymd-sidecar' not in hidden_prompt
assert 'library-curator' not in hidden_prompt
shown_prompt = prompt_builder.build_skills_system_prompt(
    available_tools={'skill_view', 'terminal', 'mcp_anymd_read'},
    available_toolsets={'skills', 'terminal', 'mcp-anymd'},
    skills_dir_override=skills_dir,
)
assert 'anymd-sidecar: Read, search, OCR /data/library and URLs to Markdown.' in shown_prompt
assert 'library-curator' not in shown_prompt
curator_prompt = prompt_builder.build_skills_system_prompt(
    available_tools={'skill_view', 'terminal', 'mcp_library_curator_curator_list'},
    available_toolsets={'skills', 'terminal', 'mcp-library-curator'},
    skills_dir_override=skills_dir,
)
assert 'library-curator: Curate /data/library via library-curator, drop, and reindex.' in curator_prompt
assert 'anymd-sidecar' not in curator_prompt
""", check=False)
    if result.returncode:
        raise RuntimeError(result.stderr)
    print('PASS: downstream plugin auto-apply default, live-voice/catalog route guards, and Wave 4 built-image smoke checks')
    print('PASS: native dispatch/version, selected rebuilt renderer, strict modes and profile-override resistance')


if __name__ == '__main__':
    main()
