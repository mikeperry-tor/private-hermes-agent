"""Regression tests for opt-in sidecars, scripts/sidecars.py, and network guards."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from components.network import network
from tests import smoke

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / 'scripts') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scripts'))

import deployment  # noqa: E402
import sidecars as sidecars_mod  # noqa: E402


class SidecarOverlayTests(unittest.TestCase):
    def test_anymd_and_bibliotheque_share_document_root_for_relative_paths(self):
        anymd_compose = (ROOT / 'sidecars' / 'anymd' / 'compose.yaml').read_text()
        self.assertIn('working_dir: /data/library', anymd_compose)
        self.assertIn('--allow-dir=/data/library', anymd_compose)
        bib_compose = (ROOT / 'sidecars' / 'bibliotheque' / 'compose.yaml').read_text()
        self.assertIn('BIBLIOTHEQUE_REINDEX_PATH: "/data/library"', bib_compose)
        self.assertIn('init: true', bib_compose)

    def test_anymd_env_example_documents_x_api_key(self):
        text = (ROOT / 'sidecars' / 'anymd' / '.env.example').read_text()
        self.assertIn('X-API-Key', text)
        self.assertNotIn('bearer/X-API-Key', text)

    def test_anymd_conditional_skill_and_dockerfile_copy(self):
        skill_path = ROOT / 'components' / 'hermes' / 'skills' / 'research' / 'anymd-sidecar' / 'SKILL.md'
        text = skill_path.read_text(encoding='utf-8')
        self.assertTrue(text.isascii())
        self.assertTrue(text.startswith('---\n'))
        parts = text.split('---', 2)
        self.assertEqual(len(parts), 3)
        frontmatter = parts[1]
        self.assertIn('\nname: anymd-sidecar\n', frontmatter)
        self.assertIn('requires_toolsets: [mcp-anymd]', frontmatter)
        desc_lines = [line for line in frontmatter.splitlines() if line.startswith('description:')]
        self.assertEqual(len(desc_lines), 1)
        desc = desc_lines[0].split(':', 1)[1].strip().strip('"').strip("'")
        self.assertGreater(len(desc), 0)
        self.assertLessEqual(len(desc), 60)

        dockerfile = (ROOT / 'components' / 'hermes' / 'Dockerfile').read_text(encoding='utf-8')
        upstream_copy = 'COPY --from=webapp-build /opt/hermes/skills/ /opt/hermes/skills/'
        local_copy = 'COPY --chown=0:0 components/hermes/skills/ /opt/hermes/skills/'
        chmod_step = 'RUN chmod -R a+rX,go-w /opt/hermes/skills'
        self.assertIn(upstream_copy, dockerfile)
        self.assertIn(local_copy, dockerfile)
        self.assertIn(chmod_step, dockerfile)
        self.assertLess(dockerfile.index(upstream_copy), dockerfile.index(local_copy))
        self.assertLess(dockerfile.index(local_copy), dockerfile.index(chmod_step))

        dockerignore = (ROOT / '.dockerignore').read_text(encoding='utf-8').splitlines()
        self.assertIn('!components/**', dockerignore)

    def test_bibliotheque_dockerfile_and_dockerignore(self):
        dockerfile = (ROOT / 'sidecars' / 'bibliotheque' / 'Dockerfile').read_text()
        self.assertIn('RUN set -eu;', dockerfile)
        self.assertIn('apply --check "/tmp/patches/${p}" || exit 1;', dockerfile)
        self.assertIn('apply "/tmp/patches/${p}" || exit 1;', dockerfile)
        self.assertNotIn('done &&', dockerfile)
        for name in (
            '0001-remote-embeddings.patch',
            '0002-anymd-pdf-extractor.patch',
            '0003-path-prefix-filter-and-readonly.patch',
            '0004-sqlite-vec-option.patch',
            '0005-mcp-reindex-trigger.patch',
            '0006-move-reuse.patch',
        ):
            self.assertIn(name, dockerfile)
            self.assertTrue((ROOT / 'sidecars' / 'bibliotheque' / 'patches' / name).is_file())
        bib_env = (ROOT / 'sidecars' / 'bibliotheque' / '.env.example').read_text()
        self.assertIn('BIBLIOTHEQUE_ALLOW_MCP_REINDEX=false', bib_env)
        self.assertIn('BIBLIOTHEQUE_SKIP_FAILED_FILES=false', bib_env)
        dockerignore = (ROOT / 'sidecars' / 'bibliotheque' / '.dockerignore').read_text().splitlines()
        self.assertIn('*', dockerignore)
        self.assertIn('!Dockerfile', dockerignore)
        self.assertIn('!entrypoint.py', dockerignore)
        self.assertIn('!patches/*.patch', dockerignore)

    def test_library_curator_overlay_dockerfile_and_env_example(self):
        compose_text = (ROOT / 'sidecars' / 'library-curator' / 'compose.yaml').read_text()
        self.assertIn('network_mode: service:sidecar-egress-net', compose_text)
        self.assertIn('user: "10000:10000"', compose_text)
        # curator_mcp.py spawns no child processes and handles SIGTERM and
        # SIGINT directly as PID 1; omitting init: true ensures docker-init
        # does not retain a dumpable /proc/1/environ copy of
        # CURATOR_HTTP_TOKEN.
        self.assertNotIn('init: true', compose_text)
        self.assertIn('cap_drop: [ALL]', compose_text)
        self.assertIn('read_only: true', compose_text)
        self.assertIn('CURATOR_HTTP_PORT: "8602"', compose_text)
        self.assertIn(
            'PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX: "${PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX:-}"',
            compose_text,
        )
        self.assertIn('library-drop:/mnt/library-drop', compose_text)
        self.assertIn('create_host_path: false', compose_text)
        self.assertIn('HTTP_PROXY: ""', compose_text)

        # Under Podman, deployment.compose_files appends compose.podman.yaml last
        # so Podman overrides apply cleanly alongside the library-curator overlay.
        with mock.patch.object(sidecars_mod.deployment, 'engine', return_value='podman'):
            files = sidecars_mod.deployment.compose_files(
                False, extra=('sidecars/library-curator/compose.yaml',)
            )
        self.assertEqual(
            files,
            ['-f', 'compose.yaml', '-f', 'sidecars/library-curator/compose.yaml', '-f', 'compose.podman.yaml'],
        )

        dockerfile = (ROOT / 'sidecars' / 'library-curator' / 'Dockerfile').read_text()
        self.assertIn('USER 10000:10000', dockerfile)
        self.assertIn('curator_mcp.py', dockerfile)

        dockerignore = (ROOT / 'sidecars' / 'library-curator' / '.dockerignore').read_text().splitlines()
        self.assertIn('*', dockerignore)
        self.assertIn('!Dockerfile', dockerignore)
        self.assertIn('!curator_mcp.py', dockerignore)

        env_example = (ROOT / 'sidecars' / 'library-curator' / '.env.example').read_text()
        for key in (
            'CURATOR_DOCS_DIR=',
            'CURATOR_HTTP_TOKEN=',
            'CURATOR_ALLOW_REORG=true',
            'CURATOR_MAX_FILE_MB=250',
            'CURATOR_FETCH_TIMEOUT=120',
            'CURATOR_ALLOW_MEDIA=false',
        ):
            self.assertIn(key, env_example)
        self.assertNotIn('CURATOR_LIBRARY_SUBPATH', env_example)

    def test_library_curator_conditional_skill_frontmatter(self):
        skill_path = ROOT / 'components' / 'hermes' / 'skills' / 'research' / 'library-curator' / 'SKILL.md'
        text = skill_path.read_text(encoding='utf-8')
        self.assertTrue(text.isascii())
        self.assertTrue(text.startswith('---\n'))
        parts = text.split('---', 2)
        self.assertEqual(len(parts), 3)
        frontmatter = parts[1]
        self.assertIn('\nname: library-curator\n', frontmatter)
        self.assertIn('requires_toolsets: [mcp-library-curator]', frontmatter)
        desc_lines = [line for line in frontmatter.splitlines() if line.startswith('description:')]
        self.assertEqual(len(desc_lines), 1)
        desc = desc_lines[0].split(':', 1)[1].strip().strip('"').strip("'")
        self.assertGreater(len(desc), 0)
        self.assertLessEqual(len(desc), 60)

    def test_smoke_compose_command_isolates_sidecar_grants_and_enabled_sidecars(self):
        cmd = smoke.compose_command('private-hermes-test')
        self.assertIn('SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS=none', cmd)
        self.assertIn('SIDECAR_INTEGRATIONS_LAN_ENDPOINTS=none', cmd)
        self.assertIn('ENABLED_SIDECARS=', cmd)

    def test_require_empty_project_rejects_extra_sidecar_volumes(self):
        with mock.patch.object(smoke, 'engine_command', return_value=['docker']):
            for vol in ('anymd-cache', 'bibliotheque-data'):
                with mock.patch.object(
                    smoke.subprocess,
                    'check_output',
                    side_effect=[f'private-hermes-curator-test_{vol}\n', ''],
                ):
                    with self.assertRaisesRegex(RuntimeError, 'Refusing to reuse test project'):
                        smoke.require_empty_project(
                            'private-hermes-curator-test',
                            extra_volumes=('anymd-cache', 'bibliotheque-data'),
                        )

    def test_parse_enabled_sidecars_validation(self):
        self.assertEqual(sidecars_mod.parse_enabled_sidecars(''), [])
        self.assertEqual(sidecars_mod.parse_enabled_sidecars('none'), [])
        self.assertEqual(
            sidecars_mod.parse_enabled_sidecars('anymd, custom/my-tool, anymd'),
            ['anymd', 'custom/my-tool'],
        )
        for bad in ('custom', 'custom/', 'custom/../x', '../gitlab', 'GitLab', 'anymd,,signal'):
            with self.assertRaises(ValueError, msg=f'expected failure for {bad!r}'):
                sidecars_mod.parse_enabled_sidecars(bad)
        for secret in ('SecretTokenValue', 'custom/secret-token-value!'):
            with self.assertRaises(ValueError) as ctx:
                sidecars_mod.parse_enabled_sidecars(secret)
            self.assertNotIn(secret, str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            sidecars_mod.validate_spec('secret-token-value\n')
        self.assertNotIn('secret-token-value', str(ctx.exception))

    def test_discover_and_merged_model_reject_collisions_flags_volumes_images_and_caps(self):
        core = sidecars_mod.core_model_info({
            'name': 'private-hermes',
            'services': {
                'hermes': {'build': {'context': '.'}, 'image': 'private-hermes-agent:local'},
                'hermes-config': {},
                'x402_treazury': {},
                'tor': {},
            },
            'volumes': {
                'hermes-data': {'name': 'private-hermes_hermes-data'},
                'x402_treazury-data': {},
            },
        })
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cdir = root / 'sidecars' / 'custom' / 'bad'
            cdir.mkdir(parents=True)
            (cdir / 'compose.yaml').write_text('services: {}\n')

            # Reject leading-hyphen service names (option injection)
            flag_name = json.dumps({'services': {'--help': {'network_mode': 'service:sidecar-egress-net'}}})
            with self.assertRaisesRegex(ValueError, 'invalid service name'):
                sidecars_mod.discover_sidecar(root, 'custom/bad', core=core, capture_fn=lambda _c: flag_name)

            # Reject profiled core service collisions (e.g., x402_treazury, hermes-config)
            core_collision = json.dumps({
                'services': {'x402_treazury': {'network_mode': 'service:sidecar-egress-net'}}
            })
            with self.assertRaisesRegex(ValueError, 'conflicts with a core stack service'):
                sidecars_mod.discover_sidecar(root, 'custom/bad', core=core, capture_fn=lambda _c: core_collision)

            # Merged-model checks: network_mode, capabilities, core volumes, canonical core image tags
            spec = sidecars_mod.SidecarSpec(
                spec='custom/bad', directory=cdir, compose_file=cdir / 'compose.yaml',
                env_file=cdir / '.env', services=('evil',), build_services=('evil',), is_custom=True,
            )
            base_svc = {'network_mode': 'service:sidecar-egress-net', 'cap_drop': ['ALL']}
            with self.assertRaisesRegex(ValueError, 'network_mode: service:sidecar-egress-net'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec, {'services': {'evil': {'network_mode': 'bridge', 'cap_drop': ['ALL']}}}, core
                )
            with self.assertRaisesRegex(ValueError, 'cap_drop'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec, {'services': {'evil': {'network_mode': 'service:sidecar-egress-net'}}}, core
                )
            with self.assertRaisesRegex(ValueError, 'privileged'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec, {'services': {'evil': {**base_svc, 'privileged': True}}}, core
                )
            with self.assertRaisesRegex(ValueError, 'cap_add'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec, {'services': {'evil': {**base_svc, 'cap_add': ['NET_RAW']}}}, core
                )
            with self.assertRaisesRegex(ValueError, 'cannot mount core volume'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec,
                    {'services': {'evil': {
                        **base_svc,
                        'volumes': [{'type': 'volume', 'source': 'hermes-data', 'target': '/x'}],
                    }}},
                    core,
                )
            for colliding_tag in (
                'private-hermes-agent:local',
                'docker.io/library/private-hermes-agent:local',
                'index.docker.io/library/private-hermes-agent:local',
            ):
                with self.assertRaisesRegex(ValueError, 'cannot overwrite core image'):
                    sidecars_mod.validate_merged_sidecar_model(
                        spec,
                        {'services': {'evil': {
                            **base_svc,
                            'build': {'context': '.', 'tags': [colliding_tag]},
                            'image': 'custom:local',
                        }}},
                        core,
                    )
            with self.assertRaisesRegex(ValueError, 'cannot mount core volume'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec,
                    {
                        'services': {'evil': {
                            **base_svc,
                            'volumes': [{'type': 'volume', 'source': 'alias-vol', 'target': '/x'}],
                        }},
                        'volumes': {'alias-vol': {'name': 'private-hermes_hermes-data'}},
                    },
                    core,
                )
            with self.assertRaisesRegex(ValueError, 'cannot use volumes_from'):
                sidecars_mod.validate_merged_sidecar_model(
                    spec,
                    {'services': {'evil': {**base_svc, 'volumes_from': ['hermes']}}},
                    core,
                )

    def test_validate_build_start_scale_zero_and_graceful_stop_lifecycle(self):
        core = sidecars_mod.core_model_info({
            'name': 'private-hermes',
            'services': {'hermes': {'build': {'context': '.'}, 'image': 'private-hermes-agent:local'}, 'tor': {}},
            'volumes': {'hermes-data': {}},
        })
        cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203', funnel=False)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / '.env').write_text('ENABLED_SIDECARS=signal,custom/my-tool # inline comment\n')
            (root / 'sidecars' / 'signal').mkdir(parents=True)
            (root / 'sidecars' / 'signal' / 'compose.yaml').write_text('services: {}\n')
            (root / 'sidecars' / 'custom' / 'my-tool').mkdir(parents=True)
            (root / 'sidecars' / 'custom' / 'my-tool' / 'compose.yaml').write_text('services: {}\n')
            (root / 'sidecars' / 'custom' / 'my-tool' / '.env').write_text('TOKEN=abc\n')

            signal_model = {
                'services': {
                    'signal-cli': {'network_mode': 'service:sidecar-egress-net', 'cap_drop': ['ALL']}
                }
            }
            tool_model = {
                'services': {
                    'tool': {
                        'network_mode': 'service:sidecar-egress-net',
                        'cap_drop': ['ALL'],
                        'build': {'context': '.'},
                        'image': 'custom-tool:local',
                    },
                    'idle-helper': {
                        'network_mode': 'service:sidecar-egress-net',
                        'cap_drop': ['ALL'],
                        'scale': 0,
                    },
                }
            }

            def fake_capture(cmd):
                if str(root / 'sidecars' / 'signal' / 'compose.yaml') in cmd:
                    return json.dumps(signal_model)
                return json.dumps(tool_model)

            # Simulate check_bind_sources filtering out scale: 0 services from its returned model
            def fake_bind_check(cmd, args):
                if str(root / 'sidecars' / 'signal' / 'compose.yaml') in cmd:
                    return dict(signal_model)
                return {'services': {'tool': tool_model['services']['tool']}}

            with mock.patch.dict(os.environ, {}, clear=False), \
                 mock.patch.object(deployment, 'compose', side_effect=lambda c, extra=(), **kw: ['docker', 'compose', *[x for f in extra for x in ('-f', f)]]), \
                 mock.patch.object(deployment, 'compose_base', return_value=['docker', 'compose']):
                os.environ.pop('ENABLED_SIDECARS', None)
                os.environ.pop('COMPOSE_ENV_FILES', None)
                specs = sidecars_mod.read_enabled_sidecars(root)
                resolved = sidecars_mod.validate_enabled_sidecars(
                    root, specs, cfg, [], core, capture_fn=fake_capture
                )
                self.assertEqual([s.spec for s in resolved], ['signal', 'custom/my-tool'])
                self.assertEqual(resolved[0].build_services, ())
                self.assertEqual(resolved[1].build_services, ('tool',))

                built_cmds = []
                started_cmds = []
                with mock.patch.object(deployment, 'check_bind_sources', side_effect=fake_bind_check) as m_binds:
                    sidecars_mod.build_enabled_sidecars(root, cfg, [], resolved, built_cmds.append)
                    sidecars_mod.start_enabled_sidecars(
                        root, cfg, [], resolved, core, started_cmds.append, capture_fn=fake_capture
                    )
                self.assertEqual(m_binds.call_count, 2)

            self.assertEqual(len(built_cmds), 1)
            self.assertIn('COMPOSE_PROJECT_NAME=private-hermes', built_cmds[0])
            self.assertIn('NETWORK_PREFIX=10.203', built_cmds[0])
            self.assertIn('COMPOSE_REMOVE_ORPHANS=false', built_cmds[0])
            self.assertIn('COMPOSE_IGNORE_ORPHANS=true', built_cmds[0])
            self.assertEqual(built_cmds[0][-2:], ['build', 'tool'])

            self.assertEqual(len(started_cmds), 2)
            self.assertIn('COMPOSE_REMOVE_ORPHANS=false', started_cmds[0])
            self.assertIn('COMPOSE_IGNORE_ORPHANS=true', started_cmds[0])
            self.assertNotIn(str(root / 'sidecars' / 'custom' / 'my-tool' / '.env'), started_cmds[0])
            self.assertIn(str(root / 'sidecars' / 'custom' / 'my-tool' / '.env'), started_cmds[1])
            self.assertEqual(started_cmds[0][-4:], ['up', '-d', '--no-deps', 'signal-cli'])
            self.assertEqual(started_cmds[1][-5:], ['up', '-d', '--no-deps', 'tool', 'idle-helper'])

        # Graceful label-based cleanup routes strictly through capture_fn/run_fn and reports failures
        run_calls = []
        cids = sidecars_mod.list_managed_sidecars(
            'private-hermes', ['docker'], capture_fn=lambda cmd: 'cid1\ncid2\n'
        )
        err = sidecars_mod.stop_managed_sidecars(cids, ['docker'], run_fn=run_calls.append)
        self.assertIsNone(err)
        self.assertEqual(run_calls, [['docker', 'stop', 'cid1', 'cid2'], ['docker', 'rm', 'cid1', 'cid2']])

        err_fail = sidecars_mod.stop_managed_sidecars(
            ['cid1'], ['docker'], run_fn=mock.Mock(side_effect=OSError('boom'))
        )
        self.assertIn('boom', err_fail)

    def test_cli_config_quiet_and_signal_link_and_down(self):
        core = sidecars_mod.core_model_info({
            'name': 'private-hermes',
            'services': {'hermes': {'build': {'context': '.'}, 'image': 'private-hermes-agent:local'}, 'tor': {}},
            'volumes': {'hermes-data': {}},
        })
        cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203', funnel=False)
        spec = sidecars_mod.SidecarSpec(
            spec='signal',
            directory=ROOT / 'sidecars' / 'signal',
            compose_file=ROOT / 'sidecars' / 'signal' / 'compose.yaml',
            env_file=ROOT / 'sidecars' / 'signal' / '.env',
            services=('signal-cli',),
            build_services=(),
            is_custom=False,
        )
        merged_json = json.dumps({
            'services': {'signal-cli': {'network_mode': 'service:sidecar-egress-net', 'cap_drop': ['ALL']}}
        })
        ran = []
        ps_output = ['']
        def fake_cap(cmd, root):
            if 'ps' in cmd:
                return ps_output[0]
            return merged_json
        with mock.patch.object(deployment, 'settings', return_value=(cfg, [])), \
             mock.patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
             mock.patch.object(deployment, 'compose', side_effect=lambda c, extra=(), **kw: ['docker', 'compose', *[x for f in extra for x in ('-f', f)]]), \
             mock.patch.object(deployment, 'compose_base', return_value=['docker', 'compose']), \
             mock.patch.object(deployment, 'check_engine'), \
             mock.patch.object(deployment, 'prepare_launch'), \
             mock.patch.object(deployment, 'check_bind_sources', return_value=json.loads(merged_json)), \
             mock.patch.object(sidecars_mod, '_load_core_info', return_value=core), \
             mock.patch.object(sidecars_mod, 'discover_sidecar', return_value=spec), \
             mock.patch.object(sidecars_mod, '_default_capture', side_effect=fake_cap), \
             mock.patch.object(sidecars_mod, '_require_sidecar_net'), \
             mock.patch.object(sidecars_mod, '_default_run', side_effect=lambda cmd, root: ran.append(cmd)):
            self.assertEqual(sidecars_mod.cli(['signal', 'config']), 0)
            self.assertEqual(ran[-1][-2:], ['config', '--quiet'])
            # No temporary label override file created for config or link
            self.assertFalse(any('.sidecar-override-' in tok for tok in ran[-1]))

            self.assertEqual(sidecars_mod.cli(['signal', 'link']), 0)
            self.assertEqual(
                ran[-1][-9:],
                ['run', '--rm', '--no-deps', 'signal-cli', '--config', '/var/lib/signal-cli', 'link', '-n', 'HermesAgent'],
            )
            self.assertNotIn('-it', ran[-1])
            self.assertFalse(any('.sidecar-override-' in tok for tok in ran[-1]))

            # Refuse signal link while the signal daemon container exists
            ps_output[0] = 'sig-cid-123\n'
            with self.assertRaisesRegex(RuntimeError, 'Stop and remove the signal sidecar before linking'):
                sidecars_mod.cli(['signal', 'link'])
            ps_output[0] = ''

            self.assertEqual(sidecars_mod.cli(['signal', 'down']), 0)
            self.assertIn('COMPOSE_PROJECT_NAME=private-hermes', ran[-2])
            self.assertEqual(ran[-2][-2:], ['stop', 'signal-cli'])
            self.assertEqual(ran[-1][-3:], ['rm', '-f', 'signal-cli'])

    def test_stack_down_preserves_empty_project_and_combined_funnel_sidecar_errors(self):
        import stack
        with mock.patch.object(sys, 'argv', ['stack.py', 'down']), \
             mock.patch.object(stack, 'maintenance_compose', return_value=['compose']), \
             mock.patch.object(stack, 'stop_funnel'), \
             mock.patch.object(stack, 'capture', return_value='{}'), \
             mock.patch.object(stack, 'run') as m_run, \
             mock.patch.object(stack, 'remove_networks') as m_net:
            with self.assertRaisesRegex(RuntimeError, 'returned no project name'):
                stack.main_unlocked()
            self.assertIn('down', m_run.call_args.args[0])
            m_net.assert_called_once()

        with mock.patch.object(sys, 'argv', ['stack.py', 'down']), \
             mock.patch.object(stack, 'maintenance_compose', return_value=['compose']), \
             mock.patch.object(stack, 'stop_funnel', side_effect=RuntimeError('funnel boom')), \
             mock.patch.object(stack, 'capture', return_value='{}'), \
             mock.patch.object(stack, 'run') as m_run, \
             mock.patch.object(stack, 'remove_networks') as m_net:
            with self.assertRaisesRegex(RuntimeError, 'funnel boom.*returned no project name'):
                stack.main_unlocked()
            self.assertIn('down', m_run.call_args.args[0])
            m_net.assert_called_once()

        import io
        with mock.patch.object(sys, 'argv', ['stack.py', 'down']), \
             mock.patch.object(stack, 'maintenance_compose', return_value=['compose']), \
             mock.patch.object(stack, 'stop_funnel', side_effect=RuntimeError('funnel boom')), \
             mock.patch.object(stack, 'capture', return_value='{}'), \
             mock.patch.object(stack, 'run', side_effect=subprocess.CalledProcessError(7, ['compose', 'down'])), \
             mock.patch.object(stack, 'remove_networks'), \
             mock.patch('sys.stderr', new_callable=io.StringIO) as err_out:
            with self.assertRaises(subprocess.CalledProcessError) as ctx:
                stack.main_unlocked()
            self.assertEqual(ctx.exception.returncode, 7)
            self.assertIn('funnel boom', err_out.getvalue())
            self.assertIn('returned no project name', err_out.getvalue())

    def test_bibliotheque_build_args_follow_resolved_runtime_env(self):
        bib_spec = sidecars_mod.SidecarSpec(
            spec='bibliotheque',
            directory=ROOT / 'sidecars' / 'bibliotheque',
            compose_file=ROOT / 'sidecars' / 'bibliotheque' / 'compose.yaml',
            env_file=ROOT / 'sidecars' / 'bibliotheque' / '.env',
            services=('bibliotheque',),
            build_services=('bibliotheque',),
            is_custom=False,
        )
        # Unit check across empty, whitespace, omitted, and non-empty resolved runtime envs.
        for env_map, expected in (
            ({}, '0'),
            ({'BIBLIOTHEQUE_EMBEDDING_BASE_URL': ''}, '0'),
            ({'BIBLIOTHEQUE_EMBEDDING_BASE_URL': '   \t '}, '0'),
            ({'BIBLIOTHEQUE_EMBEDDING_BASE_URL': 'http://host.docker.internal:8081/v1'}, '1'),
        ):
            merged = {'services': {'bibliotheque': {'environment': env_map}}}
            self.assertEqual(
                sidecars_mod.sidecar_build_args(bib_spec, merged),
                ('--build-arg', f'BIBLIOTHEQUE_REMOTE_EMBEDDINGS={expected}'),
            )

        # End-to-end Compose config check across exported shell env vs sidecar .env matrix.
        compose_bin = [*deployment.engine_command(), 'compose']
        cases = (
            (None, 'BIBLIOTHEQUE_EMBEDDING_BASE_URL=\n', '0'),
            ('http://exported.invalid/v1', '# omitted in sidecar .env\n', '0'),
            ('', 'BIBLIOTHEQUE_EMBEDDING_BASE_URL=http://sidecar.invalid/v1\n', '1'),
            (None, 'BIBLIOTHEQUE_EMBEDDING_BASE_URL="   "\n', '0'),
        )
        compose_src = (ROOT / 'sidecars' / 'bibliotheque' / 'compose.yaml').read_text()
        for exported, env_text, expected in cases:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                sdir = root / 'sidecars' / 'bibliotheque'
                sdir.mkdir(parents=True)
                (root / 'base.yaml').write_text('services:\n  sidecar-egress-net:\n    image: scratch\n')
                (sdir / 'compose.yaml').write_text(compose_src)
                (sdir / '.env').write_text(env_text)
                proc_env = {k: v for k, v in os.environ.items() if k != 'BIBLIOTHEQUE_EMBEDDING_BASE_URL'}
                if exported is not None:
                    proc_env['BIBLIOTHEQUE_EMBEDDING_BASE_URL'] = exported
                out = subprocess.check_output(
                    [*compose_bin, '-f', str(root / 'base.yaml'), '-f', str(sdir / 'compose.yaml'),
                     '--env-file', str(sdir / '.env'), 'config', '--format', 'json'],
                    cwd=root,
                    env=proc_env,
                    text=True,
                )
                merged = json.loads(out)
                self.assertEqual(
                    sidecars_mod.sidecar_build_args(bib_spec, merged),
                    ('--build-arg', f'BIBLIOTHEQUE_REMOTE_EMBEDDINGS={expected}'),
                    msg=f'exported={exported!r} env={env_text!r}',
                )

    def test_validate_enabled_sidecars_rejects_conflicting_build_images(self):
        core = sidecars_mod.core_model_info({'name': 'private-hermes', 'services': {}, 'volumes': {}})
        cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203', funnel=False)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name in ('one', 'two'):
                d = root / 'sidecars' / 'custom' / name
                d.mkdir(parents=True)
                (d / 'compose.yaml').write_text('services: {}\n')

            def fake_capture(cmd):
                svc = 'svc_one' if str(root / 'sidecars' / 'custom' / 'one' / 'compose.yaml') in cmd else 'svc_two'
                return json.dumps({
                    'services': {
                        svc: {
                            'network_mode': 'service:sidecar-egress-net',
                            'cap_drop': ['ALL'],
                            'build': {'context': '.'},
                            'image': 'shared-custom:local',
                        }
                    }
                })

            with mock.patch.object(deployment, 'compose', side_effect=lambda c, extra=(), **kw: ['docker', 'compose', *[x for f in extra for x in ('-f', f)]]), \
                 mock.patch.object(deployment, 'compose_base', return_value=['docker', 'compose']):
                with self.assertRaisesRegex(ValueError, 'Conflicting build image'):
                    sidecars_mod.validate_enabled_sidecars(
                        root, ['custom/one', 'custom/two'], cfg, [], core, capture_fn=fake_capture
                    )

    def test_bibliotheque_entrypoint_interval_parsing_and_execv(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'bibliotheque_entrypoint', ROOT / 'sidecars' / 'bibliotheque' / 'entrypoint.py'
        )
        ep = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ep)

        self.assertEqual(ep.parse_interval_minutes(None), 60)
        self.assertEqual(ep.parse_interval_minutes(''), 60)
        self.assertEqual(ep.parse_interval_minutes('0'), 0)
        self.assertEqual(ep.parse_interval_minutes('60'), 60)
        for bad in ('-1', 'abc', '1.5', 'secret-interval-token'):
            with self.assertRaises(ValueError) as ctx:
                ep.parse_interval_minutes(bad)
            self.assertNotIn(bad, str(ctx.exception))
        with mock.patch.dict(os.environ, {'BIBLIOTHEQUE_REINDEX_ON_START': 'secret-bool-token'}):
            with self.assertRaises(ValueError) as ctx:
                ep.parse_bool_env('BIBLIOTHEQUE_REINDEX_ON_START', True)
            self.assertNotIn('secret-bool-token', str(ctx.exception))

        with mock.patch.dict(os.environ, {'BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES': '0'}), \
             mock.patch.object(os, 'execv') as m_execv:
            ep.main(['--extra'])
            m_execv.assert_called_once_with(
                sys.executable, [sys.executable, 'scripts/mcp_http_server.py', '--extra']
            )

        # Unset BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES defaults to 60m background scheduling.
        import threading
        env_no_interval = {
            k: v for k, v in os.environ.items()
            if k not in ('BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES', 'BIBLIOTHEQUE_REINDEX_ON_START')
        }
        seen_default_waits = []
        default_done = threading.Event()
        default_server = mock.Mock()
        default_server.wait.side_effect = lambda: (default_done.wait(timeout=2), 0)[1]
        default_server.poll.return_value = None
        default_reindex = mock.Mock()
        default_reindex.wait.return_value = 0
        default_reindex.poll.return_value = 0
        default_calls = []
        def _fake_default_popen(cmd, *a, **kw):
            default_calls.append(cmd)
            return default_server if len(default_calls) == 1 else default_reindex
        orig_wait_default = threading.Event.wait
        def _capture_default_wait(self_ev, timeout=None):
            if timeout == 3600:
                seen_default_waits.append(timeout)
                default_done.set()
                return True
            return orig_wait_default(self_ev, timeout)
        with mock.patch.dict(os.environ, env_no_interval, clear=True), \
             mock.patch.object(subprocess, 'Popen', side_effect=_fake_default_popen), \
             mock.patch.object(threading.Event, 'wait', _capture_default_wait), \
             mock.patch.object(ep.signal, 'signal'):
            self.assertEqual(ep.main([]), 0)
        self.assertEqual(seen_default_waits, [3600])
        self.assertEqual(len(default_calls), 2)
        self.assertEqual(default_calls[1][-1], '/data/library')

        # Transient OSError launching reindex must not kill the scheduler thread; verify retry
        server_proc = mock.Mock()
        retried = threading.Event()
        def _wait_server():
            retried.wait(timeout=2)
            return 0
        server_proc.wait.side_effect = _wait_server
        server_proc.poll.return_value = None
        reindex_ok = mock.Mock()
        reindex_ok.wait.return_value = 0
        reindex_ok.poll.return_value = 0
        calls = []
        def _fake_popen(cmd, *a, **kw):
            calls.append(cmd)
            if len(calls) == 1:
                return server_proc
            if len(calls) == 2:
                raise OSError('EAGAIN')
            retried.set()
            return reindex_ok
        waits = [False, True]
        orig_wait = threading.Event.wait
        def _fast_wait(self_ev, timeout=None):
            if timeout == 60:
                return waits.pop(0) if waits else True
            return orig_wait(self_ev, timeout)
        with mock.patch.dict(os.environ, {
                 'BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES': '1',
                 'BIBLIOTHEQUE_REINDEX_ON_START': 'true',
             }), \
             mock.patch.object(subprocess, 'Popen', side_effect=_fake_popen), \
             mock.patch.object(threading.Event, 'wait', _fast_wait), \
             mock.patch.object(ep.signal, 'signal'):
            self.assertEqual(ep.main([]), 0)
        self.assertEqual(len(calls), 3)
        self.assertIn('--summary-only', calls[1])
        self.assertIn('--summary-only', calls[2])
        self.assertEqual(calls[1][-1], '/data/library')

        # Custom BIBLIOTHEQUE_REINDEX_PATH is honored and hung reindex child is killed after join timeout.
        hung_release = threading.Event()
        hung_started = threading.Event()
        hung_server = mock.Mock()
        hung_server.wait.side_effect = lambda: (hung_started.wait(timeout=2), 0)[1]
        hung_server.poll.return_value = None
        hung_reindex = mock.Mock()
        hung_reindex.poll.return_value = None
        hung_reindex.wait.side_effect = lambda timeout=None: (hung_release.wait(timeout=2.0), -9)[1] if timeout is None else -9
        hung_reindex.kill.side_effect = lambda: hung_release.set()
        hung_calls = []
        def _fake_hung_popen(cmd, *a, **kw):
            hung_calls.append(cmd)
            if len(hung_calls) == 1:
                return hung_server
            hung_started.set()
            return hung_reindex
        orig_join = threading.Thread.join
        def _fast_join(self_t, timeout=None):
            return orig_join(self_t, timeout=0.01)
        with mock.patch.dict(os.environ, {
                 'BIBLIOTHEQUE_REINDEX_INTERVAL_MINUTES': '60',
                 'BIBLIOTHEQUE_REINDEX_ON_START': 'true',
                 'BIBLIOTHEQUE_REINDEX_PATH': '/custom/docs',
             }), \
             mock.patch.object(subprocess, 'Popen', side_effect=_fake_hung_popen), \
             mock.patch.object(threading.Thread, 'join', _fast_join), \
             mock.patch.object(ep.signal, 'signal'):
            self.assertEqual(ep.main([]), 0)
        self.assertEqual(hung_calls[1][-1], '/custom/docs')
        hung_reindex.terminate.assert_called_once()
        hung_reindex.kill.assert_called_once()

    def test_launch_sidecar_reindex_and_ls_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bib = sidecars_mod.SidecarSpec(
                spec='bibliotheque',
                directory=root / 'sidecars' / 'bibliotheque',
                compose_file=root / 'sidecars' / 'bibliotheque' / 'compose.yaml',
                env_file=root / 'sidecars' / 'bibliotheque' / '.env',
                services=('bibliotheque',),
                build_services=('bibliotheque',),
                is_custom=False,
            )
            core = sidecars_mod.CoreModelInfo(
                project_name='private-hermes',
                services=frozenset(),
                volumes=frozenset(),
                images=frozenset(),
            )
            fake_merged = json.dumps({'services': {'bibliotheque': {}}})

            def _capture_for(extra):
                seen = []
                with mock.patch.object(sidecars_mod, 'sidecar_compose_command', return_value=['compose']), \
                     mock.patch.object(sidecars_mod.deployment, 'check_bind_sources', return_value=None), \
                     mock.patch.object(sidecars_mod, 'validate_merged_sidecar_model'):
                    sidecars_mod.launch_sidecar(
                        root, {}, '10.203', bib, core,
                        action='reindex',
                        extra=extra,
                        run_fn=seen.append,
                        capture_fn=lambda _cmd: fake_merged,
                    )
                return seen[0]

            default_cmd = _capture_for([])
            self.assertEqual(
                default_cmd,
                ['compose', 'run', '--rm', '--no-deps', '--entrypoint', 'python3', 'bibliotheque', 'scripts/reindex.py', '/data/library'],
            )

            replace_cmd = _capture_for(['--replace', '/data/library'])
            self.assertIn('--replace', replace_cmd)

            ls_seen = []
            with mock.patch.object(sidecars_mod, 'sidecar_compose_command', return_value=['compose']), \
                 mock.patch.object(sidecars_mod.deployment, 'check_bind_sources', return_value=None), \
                 mock.patch.object(sidecars_mod, 'validate_merged_sidecar_model'):
                sidecars_mod.launch_sidecar(
                    root, {}, '10.203', bib, core,
                    action='ls',
                    run_fn=ls_seen.append,
                    capture_fn=lambda _cmd: fake_merged,
                )
            self.assertEqual(
                ls_seen[0],
                ['compose', 'run', '--rm', '--no-deps', '--entrypoint', 'ls', 'bibliotheque', '-la', '/data/library'],
            )
            self.assertEqual(sidecars_mod.cli(['signal', 'ls']), 2)
            self.assertEqual(sidecars_mod.cli(['bibliotheque', 'ls', '/extra']), 2)

    def test_checksum_failure_warning_names_only_failed_namespace(self):
        tor_uplink = network.Addresses('10.203').tor_uplink

        def fake_run(*args, **kwargs):
            if args[:4] == ('ip', '-j', '-4', 'addr'):
                return mock.Mock(stdout=f'[{{"ifname":"eth0","addr_info":[{{"local":"{tor_uplink}"}}]}}]')
            return mock.Mock(stdout='')

        def fake_repair(inner, destinations, *, iface='client-0'):
            if iface == 'client-2':
                raise subprocess.CalledProcessError(1, ['tc'])

        env = {
            'NETWORK_PREFIX': '10.203',
            'HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS': '11434',
            'HERMES_INTEGRATIONS_LAN_ENDPOINTS': 'none',
            'SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS': '8081',
            'SIDECAR_INTEGRATIONS_LAN_ENDPOINTS': 'none',
            'PRIVATE_HERMES_NETWORK_PLATFORM': 'docker-desktop',
            'TOR_ONION_ENABLED': 'false',
        }
        with tempfile.TemporaryDirectory() as td:
            ip_fwd = Path(td) / 'ip_forward'
            ip_fwd.write_text('0\n')
            warn_file = Path(td) / 'warnings'
            with mock.patch.dict('os.environ', env, clear=False), \
                 mock.patch.object(network, 'IP_FORWARD', ip_fwd), \
                 mock.patch.object(network, 'LOCAL_GRANT_WARNINGS', warn_file), \
                 mock.patch.object(network, 'tunnel'), \
                 mock.patch.object(network, 'connected', return_value=['10.203.80.0/24']), \
                 mock.patch.object(network, 'run', side_effect=fake_run), \
                 mock.patch.object(network, 'host_backend', return_value='192.168.65.254'), \
                 mock.patch.object(network, 'repair_gre_reply_checksums', side_effect=fake_repair), \
                 mock.patch.object(network, 'local_forwarding', return_value=([], [], ['-A FORWARD'])) as m_fwd, \
                 mock.patch.object(network, 'enable_local_forwarding', return_value=None), \
                 mock.patch.object(Path, 'mkdir', side_effect=RuntimeError('stop')):
                with self.assertRaisesRegex(RuntimeError, 'stop'):
                    network.router()
            self.assertEqual(m_fwd.call_count, 1)
            self.assertEqual(m_fwd.call_args.kwargs['iface'], 'client-0')
            self.assertEqual(
                warn_file.read_text().splitlines(),
                ['GRE TCP checksum repair unavailable for sidecar-egress-net. Local forwarding closed for sidecar-egress-net.'],
            )

    def test_shared_library_drop_volume_allowlist_is_narrow_and_fail_closed(self):
        core = sidecars_mod.core_model_info({
            'name': 'private-hermes',
            'services': {'executor': {}, 'hermes': {}},
            'volumes': {
                'hermes-data': {'name': 'private-hermes_hermes-data'},
                'library-drop': {'name': 'private-hermes_library-drop'},
            },
        })
        base_svc = {'network_mode': 'service:sidecar-egress-net', 'cap_drop': ['ALL']}
        drop_mount = [{'type': 'volume', 'source': 'library-drop', 'target': '/mnt/library-drop'}]

        def _spec(name, *, is_custom=False):
            return sidecars_mod.SidecarSpec(
                spec=name,
                directory=Path('/tmp/sidecar'),
                compose_file=Path('/tmp/sidecar/compose.yaml'),
                env_file=Path('/tmp/sidecar/.env'),
                services=('svc',),
                build_services=(),
                is_custom=is_custom,
            )

        # Allowed: built-in library-curator with canonical local library-drop volume.
        for vol_def in ({}, {'name': 'private-hermes_library-drop'}, {'name': 'private-hermes_library-drop', 'driver': 'local'}):
            sidecars_mod.validate_merged_sidecar_model(
                _spec('library-curator', is_custom=False),
                {'services': {'svc': {**base_svc, 'volumes': drop_mount}}, 'volumes': {'library-drop': vol_def}},
                core,
            )

        # Denied: custom sidecar (even with matching leaf name) or other built-in sidecars.
        for denied_spec in (_spec('custom/library-curator', is_custom=True), _spec('anymd', is_custom=False)):
            with self.assertRaisesRegex(ValueError, 'cannot mount core volume'):
                sidecars_mod.validate_merged_sidecar_model(
                    denied_spec,
                    {'services': {'svc': {**base_svc, 'volumes': drop_mount}},
                     'volumes': {'library-drop': {'name': 'private-hermes_library-drop'}}},
                    core,
                )

        # Denied: other core volumes, volume-name aliasing, external/driver_opts/non-local overrides, or empty project.
        bad_cases = [
            ({'volumes': [{'type': 'volume', 'source': 'hermes-data', 'target': '/x'}]},
             {'hermes-data': {'name': 'private-hermes_hermes-data'}}, core),
            ({'volumes': drop_mount},
             {'library-drop': {'name': 'private-hermes_hermes-data'}}, core),
            ({'volumes': [{'type': 'volume', 'source': 'alias', 'target': '/mnt/library-drop'}]},
             {'alias': {'name': 'private-hermes_library-drop'}}, core),
            ({'volumes': drop_mount},
             {'library-drop': {'name': 'private-hermes_library-drop', 'external': True}}, core),
            ({'volumes': drop_mount},
             {'library-drop': {'name': 'private-hermes_library-drop', 'driver_opts': {'device': '/etc'}}}, core),
            ({'volumes': drop_mount},
             {'library-drop': {'name': 'private-hermes_library-drop', 'driver': 'nfs'}}, core),
            ({'volumes': drop_mount},
             {'library-drop': {'name': '_library-drop'}},
             sidecars_mod.core_model_info({'name': '', 'services': {}, 'volumes': {'library-drop': {}}})),
        ]
        for svc_extra, vols, test_core in bad_cases:
            with self.assertRaisesRegex(ValueError, 'cannot mount core volume'):
                sidecars_mod.validate_merged_sidecar_model(
                    _spec('library-curator', is_custom=False),
                    {'services': {'svc': {**base_svc, **svc_extra}}, 'volumes': vols},
                    test_core,
                )

    def test_derive_curator_library_prefix_layouts_defaults_and_edge_cases(self):
        import io
        from contextlib import redirect_stderr

        clean_env = {
            k: v for k, v in os.environ.items()
            if k not in (
                'COMPOSE_ENV_FILES',
                'CURATOR_DOCS_DIR',
                'ANYMD_DOCS_DIR',
                'BIBLIOTHEQUE_DOCS_DIR',
                'ENABLED_SIDECARS',
                'PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX',
                'SHELF',
            )
        }
        with tempfile.TemporaryDirectory(prefix='curator-prefix-') as td, \
                mock.patch.dict(os.environ, clean_env, clear=True):
            root = Path(td)
            docs = root / 'docs'
            curated = docs / 'curated'
            nested = docs / 'a' / 'b'
            spaced = docs / 'docs ' / 'curated'
            dollar = docs / '$notes'
            outside = root / 'standalone'
            for d in (curated, nested, spaced, dollar, outside, root / 'data' / 'documents' / 'curated'):
                d.mkdir(parents=True)
            for name in ('library-curator', 'anymd', 'bibliotheque'):
                sdir = root / 'sidecars' / name
                sdir.mkdir(parents=True)
                (sdir / 'compose.yaml').write_text((ROOT / 'sidecars' / name / 'compose.yaml').read_text())

            cur_env = root / 'sidecars' / 'library-curator' / '.env'
            any_env = root / 'sidecars' / 'anymd' / '.env'
            bib_env = root / 'sidecars' / 'bibliotheque' / '.env'
            spec = sidecars_mod.SidecarSpec(
                spec='library-curator',
                directory=cur_env.parent,
                compose_file=cur_env.parent / 'compose.yaml',
                env_file=cur_env,
                services=('library-curator',),
                build_services=('library-curator',),
                is_custom=False,
            )

            # 1. No peer .env -> standalone (''). Empty ambient peer env vars stay unconfigured.
            cur_env.write_text(f'CURATOR_DOCS_DIR={curated}\n')
            with mock.patch.dict(os.environ, {'ANYMD_DOCS_DIR': '', 'BIBLIOTHEQUE_DOCS_DIR': ''}):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')

            # 2. Whole library (CURATOR_DOCS_DIR == BIBLIOTHEQUE_DOCS_DIR) -> '/data/library'.
            bib_env.write_text(f'BIBLIOTHEQUE_DOCS_DIR={docs}\n')
            cur_env.write_text(f'CURATOR_DOCS_DIR={docs}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library')

            # 3. Single-level, nested, Compose-interpolated ${VAR}, literal $, and trailing-space subdirs.
            any_env.write_text(f'ANYMD_DOCS_DIR={docs}\n')
            cur_env.write_text(f'CURATOR_DOCS_DIR={curated}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/curated')
            cur_env.write_text(f'SHELF=curated\nCURATOR_DOCS_DIR={docs}/${{SHELF}}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/curated')
            cur_env.write_text(f"CURATOR_DOCS_DIR='{dollar}'\n")
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/$notes')
            cur_env.write_text(f'CURATOR_DOCS_DIR={nested}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/a/b')
            cur_env.write_text(f'CURATOR_DOCS_DIR="{spaced}"\n')
            self.assertEqual(
                sidecars_mod.derive_curator_library_prefix(root, spec),
                '/data/library/docs /curated',
            )

            # 4. Outside or parent of docs dir -> standalone ('').
            cur_env.write_text(f'CURATOR_DOCS_DIR={outside}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            cur_env.write_text(f'CURATOR_DOCS_DIR={root}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')

            # 5. Symlink (including literal $ name) inside docs pointing outside -> standalone ('').
            sym_out = docs / 'escape'
            sym_out.symlink_to(outside, target_is_directory=True)
            cur_env.write_text(f'CURATOR_DOCS_DIR={sym_out}\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            sym_dollar = docs / '$escape'
            sym_dollar.symlink_to(outside, target_is_directory=True)
            cur_env.write_text(f"CURATOR_DOCS_DIR='{sym_dollar}'\n")
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')

            # 6. Compose :- defaults honored when *_DOCS_DIR is omitted/empty in existing .env files.
            cur_env.write_text('CURATOR_HTTP_TOKEN=tok\n')
            bib_env.write_text('BIBLIOTHEQUE_HTTP_TOKEN=tok\n')
            any_env.write_text('MCP_API_KEY=tok\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/curated')

            # 7. Peer mismatch (ANYMD_DOCS_DIR != BIBLIOTHEQUE_DOCS_DIR) warns and falls back to ''.
            any_env.write_text(f'ANYMD_DOCS_DIR={docs}\n')
            bib_env.write_text(f'BIBLIOTHEQUE_DOCS_DIR={outside}\n')
            cur_env.write_text(f'CURATOR_DOCS_DIR={curated}\n')
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            self.assertIn('different directories', err_buf.getvalue())

            # 7b. ENABLED_SIDECARS scopes derivation to enabled peers (disabled peers ignored).
            (root / '.env').write_text('ENABLED_SIDECARS=anymd,library-curator\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/curated')

            # Enabled curator-only ignores disabled readers even when their paths match.
            bib_env.write_text(f'BIBLIOTHEQUE_DOCS_DIR={docs}\n')
            (root / '.env').write_text('ENABLED_SIDECARS=library-curator\n')
            self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')

            # Explicit enabled_peers (managed make up) scopes strictly to passed peers and
            # catches ~nonexistent RuntimeError without blocking library-curator.
            def _fake_tilde_peer(cmd):
                joined = ' '.join(cmd)
                if 'sidecars/library-curator/' in joined:
                    return json.dumps({
                        'services': {'library-curator': {'volumes': [
                            {'type': 'bind', 'source': str(curated), 'target': '/data/curated'}
                        ]}}
                    })
                if 'sidecars/anymd/' in joined:
                    return json.dumps({
                        'services': {'anymd': {'volumes': [
                            {'type': 'bind', 'source': str(docs), 'target': '/data/library'}
                        ]}}
                    })
                if 'sidecars/bibliotheque/' in joined:
                    return json.dumps({
                        'services': {'bibliotheque': {'volumes': [
                            {'type': 'bind', 'source': '~nonexistent_user_99999/docs', 'target': '/data/library'}
                        ]}}
                    })
                raise AssertionError(f'unexpected cmd: {cmd}')

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(
                    sidecars_mod.derive_curator_library_prefix(
                        root,
                        spec,
                        enabled_peers=frozenset({'anymd', 'bibliotheque'}),
                        capture_fn=_fake_tilde_peer,
                    ),
                    '/data/library/curated',
                )
            self.assertIn('ignoring bibliotheque docs dir', err_buf.getvalue())
            self.assertEqual(
                sidecars_mod.derive_curator_library_prefix(root, spec, enabled_peers=frozenset()),
                '',
            )

            # Pinned Compose config (NETWORK_PREFIX) is honored identically on manual derivation.
            pinned_cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203')
            net_dir = docs / '10.203'
            net_dir.mkdir()
            bib_env.write_text(f'BIBLIOTHEQUE_DOCS_DIR={docs}\n')
            any_env.write_text(f'ANYMD_DOCS_DIR={docs}\n')
            cur_env.write_text(f'CURATOR_DOCS_DIR={docs}/${{NETWORK_PREFIX:-old}}\n')
            (root / '.env').unlink()
            self.assertEqual(
                sidecars_mod.derive_curator_library_prefix(root, spec, config=pinned_cfg),
                '/data/library/10.203',
            )

            # 8. Invalid segments (dot-prefixed, > 200 UTF-8 bytes, or > 16 depth) warn and fall back to ''.
            hidden = docs / '.hidden'
            hidden.mkdir()
            cur_env.write_text(f'CURATOR_DOCS_DIR={hidden}\n')
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            self.assertIn('disallowed or overly deep', err_buf.getvalue())

            long_seg = docs / ('x' * 201)
            long_seg.mkdir()
            cur_env.write_text(f'CURATOR_DOCS_DIR={long_seg}\n')
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            self.assertIn('disallowed or overly deep', err_buf.getvalue())

            deep_17 = docs.joinpath(*[f'd{i}' for i in range(17)])
            deep_17.mkdir(parents=True)
            cur_env.write_text(f'CURATOR_DOCS_DIR={deep_17}\n')
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '')
            self.assertIn('disallowed or overly deep', err_buf.getvalue())

            # 9. Malformed optional peer .env warns without leaking secrets or blocking library-curator.
            any_env.write_text('MCP_API_KEY="UNTERMINATED_SECRET_TOKEN_XYZ\n')
            cur_env.write_text(f'CURATOR_DOCS_DIR={curated}\n')
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                self.assertEqual(sidecars_mod.derive_curator_library_prefix(root, spec), '/data/library/curated')
            self.assertIn('ignoring anymd docs dir', err_buf.getvalue())
            self.assertNotIn('UNTERMINATED_SECRET_TOKEN_XYZ', err_buf.getvalue())

            # 10. Malformed library-curator .env itself still fails closed.
            cur_env.write_text('CURATOR_HTTP_TOKEN="UNTERMINATED\n')
            with self.assertRaises((subprocess.CalledProcessError, ValueError)):
                sidecars_mod.derive_curator_library_prefix(root, spec)

    def test_curator_prefix_injected_on_up_and_config_and_preserves_dollar_sign(self):
        cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203')
        core = sidecars_mod.core_model_info({'name': 'private-hermes', 'services': {}, 'volumes': {}})
        seen_cmds: list[list[str]] = []

        def _fake_capture(cmd):
            seen_cmds.append(cmd)
            return json.dumps({
                'services': {
                    'library-curator': {
                        'network_mode': 'service:sidecar-egress-net',
                        'cap_drop': ['ALL'],
                    }
                }
            })

        def _fake_run(cmd):
            seen_cmds.append(cmd)

        # Verify Compose config and launch_sidecar in an isolated temp project
        # (never reading operator checkout .env or writing temp override files into ROOT):
        # 1) literal $ inside PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX is not interpolated to $notes;
        # 2) an injected empty PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX= overrides any stray value in .env.
        compose_src = (ROOT / 'sidecars' / 'library-curator' / 'compose.yaml').read_text()
        with tempfile.TemporaryDirectory(prefix='curator-compose-') as td:
            root = Path(td)
            sdir = root / 'sidecars' / 'library-curator'
            sdir.mkdir(parents=True)
            (root / 'base.yaml').write_text('services:\n  sidecar-egress-net:\n    image: scratch\n')
            (sdir / 'compose.yaml').write_text(compose_src)
            (sdir / '.env').write_text('PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=/data/library/stray\n')
            spec = sidecars_mod.SidecarSpec(
                spec='library-curator',
                directory=sdir,
                compose_file=sdir / 'compose.yaml',
                env_file=sdir / '.env',
                services=('library-curator',),
                build_services=('library-curator',),
                is_custom=False,
            )

            with mock.patch.object(sidecars_mod, 'derive_curator_library_prefix', return_value='/data/library/$notes'), \
                    mock.patch.object(sidecars_mod.deployment, 'compose', return_value=['docker', 'compose', '-f', 'c.yaml']), \
                    mock.patch.object(sidecars_mod.deployment, 'check_bind_sources', return_value={}):
                sidecars_mod.launch_sidecar(
                    root, cfg, [], spec, core, action='up', run_fn=_fake_run, capture_fn=_fake_capture
                )
            self.assertTrue(any('PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=/data/library/$notes' in c for c in seen_cmds))

            base_cmd = [
                *sidecars_mod.deployment.compose_base(),
                '--project-directory', str(root),
                '--env-file', str(sdir / '.env'),
                '-f', str(root / 'base.yaml'),
                '-f', str(sdir / 'compose.yaml'),
                'config', '--format', 'json',
            ]
            rendered = json.loads(
                subprocess.check_output(
                    ['env', 'PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=/data/library/$notes', 'notes=WRONG', *base_cmd],
                    cwd=root,
                    text=True,
                )
            )
            env_map = rendered['services']['library-curator']['environment']
            self.assertIn(
                env_map['PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX'],
                ('/data/library/$notes', '/data/library/$$notes'),
            )
            self.assertNotIn('WRONG', env_map['PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX'])

            rendered_empty = json.loads(
                subprocess.check_output(
                    ['env', 'PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=', *base_cmd],
                    cwd=root,
                    text=True,
                )
            )
            self.assertEqual(
                rendered_empty['services']['library-curator']['environment']['PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX'],
                '',
            )

            # Verify cli() injects derived prefix on `config` but not on `build`.
            cli_cmds: list[list[str]] = []
            with mock.patch.object(sidecars_mod.deployment, 'settings', return_value=(cfg, [])), \
                    mock.patch.object(sidecars_mod, '_load_core_info', return_value=core), \
                    mock.patch.object(sidecars_mod, 'discover_sidecar', return_value=spec), \
                    mock.patch.object(sidecars_mod, 'derive_curator_library_prefix', return_value='/data/library/curated') as m_drv, \
                    mock.patch.object(sidecars_mod.deployment, 'compose', return_value=['docker', 'compose', '-f', 'c.yaml']), \
                    mock.patch.object(sidecars_mod, '_default_capture', side_effect=lambda c, _r: (cli_cmds.append(c), _fake_capture(c))[1]), \
                    mock.patch.object(sidecars_mod, '_default_run', side_effect=lambda c, _r: cli_cmds.append(c)):
                self.assertEqual(sidecars_mod.cli(['library-curator', 'config']), 0)
                self.assertEqual(m_drv.call_count, 1)
                self.assertTrue(any('PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=/data/library/curated' in c for c in cli_cmds))
                cli_cmds.clear()
                self.assertEqual(sidecars_mod.cli(['library-curator', 'build']), 0)
                self.assertEqual(m_drv.call_count, 1)
                self.assertFalse(any('PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=' in tok for c in cli_cmds for tok in c))

    def test_managed_enabled_sidecars_reuses_merged_docs_dir_and_ignores_disabled_peers(self):
        cfg = mock.Mock(project_name='private-hermes', network_prefix='10.203', funnel=False)
        core = sidecars_mod.core_model_info({'name': 'private-hermes', 'services': {}, 'volumes': {}})
        with tempfile.TemporaryDirectory(prefix='curator-managed-') as td:
            root = Path(td)
            docs = root / 'docs'
            curated = docs / '$notes'
            curated.mkdir(parents=True)
            for name in ('library-curator', 'anymd', 'bibliotheque'):
                sdir = root / 'sidecars' / name
                sdir.mkdir(parents=True)
                (sdir / 'compose.yaml').write_text('services: {}\n')
                (sdir / '.env').write_text('DUMMY=1\n')
            # Disabled bibliotheque has a broken .env that must never be read when not enabled.
            (root / 'sidecars' / 'bibliotheque' / '.env').write_text('BROKEN="UNTERMINATED\n')

            def _fake_capture(cmd):
                joined = ' '.join(cmd)
                if 'sidecars/library-curator/' in joined:
                    return json.dumps({
                        'services': {
                            'library-curator': {
                                'network_mode': 'service:sidecar-egress-net',
                                'cap_drop': ['ALL'],
                                'volumes': [
                                    {'type': 'bind', 'source': f'{docs}/$$notes', 'target': '/data/curated'}
                                ],
                            }
                        }
                    })
                if 'sidecars/anymd/' in joined:
                    return json.dumps({
                        'services': {
                            'anymd': {
                                'network_mode': 'service:sidecar-egress-net',
                                'cap_drop': ['ALL'],
                                'volumes': [
                                    {'type': 'bind', 'source': str(docs), 'target': '/data/library'}
                                ],
                            }
                        }
                    })
                raise AssertionError(f'unexpected compose call: {cmd}')

            ran_cmds: list[list[str]] = []
            # Order independence + live launch-time resolution + disabled peer ignored.
            with mock.patch.object(sidecars_mod.deployment, 'compose_base', return_value=['docker', 'compose']), \
                    mock.patch.object(sidecars_mod.deployment, 'compose', return_value=['docker', 'compose', '-f', 'c.yaml']), \
                    mock.patch.object(sidecars_mod.deployment, 'check_bind_sources', return_value={}):
                validated = sidecars_mod.validate_enabled_sidecars(
                    root, ['library-curator', 'anymd'], cfg, [], core, capture_fn=_fake_capture
                )
                sidecars_mod.start_enabled_sidecars(
                    root, cfg, [], validated, core, run_fn=ran_cmds.append, capture_fn=_fake_capture
                )
            curator_up = [c for c in ran_cmds if 'library-curator' in c]
            self.assertEqual(len(curator_up), 1)
            self.assertIn('PRIVATE_HERMES_CURATOR_LIBRARY_PREFIX=/data/library/$notes', curator_up[0])

    def test_label_override_and_unlisted_managed_sidecar_notice(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td)
            spec = sidecars_mod.SidecarSpec(
                spec='custom/my-tool',
                directory=sdir,
                compose_file=sdir / 'compose.yaml',
                env_file=sdir / '.env',
                services=('tool', 'helper'),
                build_services=(),
                is_custom=True,
            )
            with sidecars_mod.label_override(spec) as ov_path:
                override = json.loads(ov_path.read_text(encoding='utf-8'))
            self.assertEqual(
                override,
                {
                    'services': {
                        'tool': {
                            'labels': {
                                sidecars_mod.SIDECAR_LABEL: 'true',
                                sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool',
                            }
                        },
                        'helper': {
                            'labels': {
                                sidecars_mod.SIDECAR_LABEL: 'true',
                                sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool',
                            }
                        },
                    }
                },
            )

        enabled = [
            sidecars_mod.SidecarSpec(
                spec='anymd', directory=Path('/tmp/anymd'), compose_file=Path('/tmp/anymd/compose.yaml'),
                env_file=Path('/tmp/anymd/.env'), services=('anymd',), build_services=(), is_custom=False,
            ),
            sidecars_mod.SidecarSpec(
                spec='custom/my-tool', directory=Path('/tmp/t'), compose_file=Path('/tmp/t/compose.yaml'),
                env_file=Path('/tmp/t/.env'), services=('tool',), build_services=(), is_custom=True,
            ),
        ]

        # No managed containers -> empty, no inspect call, no output.
        calls = []
        def _empty_cap(cmd):
            calls.append(cmd)
            return ''
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', enabled, ['docker'], capture_fn=_empty_cap)
        self.assertEqual(len(calls), 1)
        self.assertEqual(out.getvalue(), '')
        self.assertEqual(err.getvalue(), '')

        # All managed containers belong to ENABLED_SIDECARS -> silent.
        def _all_enabled_cap(cmd):
            if 'ps' in cmd:
                return 'cid1\ncid2\n'
            return '\n'.join([
                json.dumps({'com.docker.compose.service': 'anymd', sidecars_mod.SIDECAR_SPEC_LABEL: 'anymd'}),
                json.dumps({'com.docker.compose.service': 'tool', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool'}),
            ])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', enabled, ['docker'], capture_fn=_all_enabled_cap)
        self.assertEqual(out.getvalue(), '')
        self.assertEqual(err.getvalue(), '')

        # Mix of unlisted containers (new labeled, legacy built-in signal-cli/gitlab-mcp,
        # legacy custom, missing labels) and obsolete renamed service of an enabled spec.
        def _mixed_cap(cmd):
            if 'ps' in cmd:
                return 'cid1\ncid2\ncid3\ncid4\ncid5\ncid6\n1234567890abcdef\n'
            return '\n'.join([
                json.dumps({'com.docker.compose.service': 'anymd'}),
                json.dumps({'com.docker.compose.service': 'signal-cli'}),
                json.dumps({'com.docker.compose.service': 'gitlab-mcp'}),
                json.dumps({'com.docker.compose.service': 'bibliotheque', sidecars_mod.SIDECAR_SPEC_LABEL: 'bibliotheque'}),
                json.dumps({'com.docker.compose.service': 'legacy-custom'}),
                json.dumps({'com.docker.compose.service': 'old-helper', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool'}),
                json.dumps({}),
            ])
        unlisted, obsolete = sidecars_mod.find_extra_managed_sidecars(
            'private-hermes', enabled, ['docker'], capture_fn=_mixed_cap
        )
        self.assertEqual(
            unlisted,
            ['1234567890ab', 'bibliotheque', 'gitlab', 'legacy-custom', 'signal'],
        )
        self.assertEqual(obsolete, ['custom/my-tool (old-helper)'])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', enabled, ['docker'], capture_fn=_mixed_cap)
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn('existing managed sidecars are not listed in ENABLED_SIDECARS:', lines[0])
        self.assertIn('bibliotheque', lines[0])
        self.assertIn('signal', lines[0])
        self.assertIn('gitlab', lines[0])
        self.assertNotIn('old-helper', lines[0])
        self.assertIn('strongly recommended', lines[0])
        self.assertIn('make down && make up', lines[0])
        self.assertNotIn('./scripts/sidecars.py', lines[0])
        self.assertIn('an obsolete managed sidecar container remains from an enabled sidecar: custom/my-tool (old-helper).', lines[1])
        self.assertIn('make down && make up', lines[1])
        self.assertNotIn('./scripts/sidecars.py', lines[1])
        self.assertEqual(err.getvalue(), '')

        # Overlapping service names across replaced custom overlays recommend make down && make up,
        # never ./scripts/sidecars.py <old> down (which would stop the replacement service too).
        replacement = [
            sidecars_mod.SidecarSpec(
                spec='custom/new', directory=Path('/tmp/new'), compose_file=Path('/tmp/new/compose.yaml'),
                env_file=Path('/tmp/new/.env'), services=('api',), build_services=(), is_custom=True,
            ),
        ]
        def _overlap_cap(cmd):
            if 'ps' in cmd:
                return 'cid-api\ncid-worker\n'
            return '\n'.join([
                json.dumps({'com.docker.compose.service': 'api', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/new'}),
                json.dumps({'com.docker.compose.service': 'worker', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/old'}),
            ])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', replacement, ['docker'], capture_fn=_overlap_cap)
        self.assertIn('Notice: an existing managed sidecar is not listed in ENABLED_SIDECARS: custom/old.', out.getvalue())
        self.assertIn('make down && make up', out.getvalue())
        self.assertNotIn('./scripts/sidecars.py', out.getvalue())
        self.assertEqual(err.getvalue(), '')

        # Singular phrasing for a single unlisted sidecar.
        def _single_cap(cmd):
            if 'ps' in cmd:
                return 'cid1\n'
            return json.dumps({'com.docker.compose.service': 'bibliotheque'})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', [], ['docker'], capture_fn=_single_cap)
        self.assertIn('Notice: an existing managed sidecar is not listed in ENABLED_SIDECARS: bibliotheque.', out.getvalue())
        self.assertEqual(err.getvalue(), '')

        # Plural phrasing for multiple obsolete containers from enabled sidecars.
        def _multi_obsolete_cap(cmd):
            if 'ps' in cmd:
                return 'cid1\ncid2\n'
            return '\n'.join([
                json.dumps({'com.docker.compose.service': 'old-a', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool'}),
                json.dumps({'com.docker.compose.service': 'old-b', sidecars_mod.SIDECAR_SPEC_LABEL: 'custom/my-tool'}),
            ])
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            sidecars_mod.report_extra_managed_sidecars('private-hermes', enabled, ['docker'], capture_fn=_multi_obsolete_cap)
        self.assertIn(
            'Notice: obsolete managed sidecar containers remain from enabled sidecar configuration: '
            'custom/my-tool (old-a), custom/my-tool (old-b). Run make down && make up to remove them.',
            out.getvalue(),
        )
        self.assertNotIn('./scripts/sidecars.py', out.getvalue())
        self.assertEqual(err.getvalue(), '')

        # Inspection failure (including EngineError) or empty inspect output warns on stderr without raising.
        for bad_cap in (
            lambda cmd: (_ for _ in ()).throw(OSError('engine unavailable')),
            lambda cmd: (_ for _ in ()).throw(deployment.EngineError('docker missing')),
            lambda cmd: 'cid1\n' if 'ps' in cmd else '',
        ):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                sidecars_mod.report_extra_managed_sidecars('private-hermes', [], ['docker'], capture_fn=bad_cap)
            self.assertEqual(out.getvalue(), '')
            self.assertIn('Warning: could not check for managed sidecars outside ENABLED_SIDECARS:', err.getvalue())

    def test_start_stack_sets_orphan_env_before_setup_and_restores_on_exit_and_error(self):
        import stack
        from types import SimpleNamespace

        cfg = SimpleNamespace(
            teep=False,
            funnel=False,
            project_name='private-hermes',
            network_prefix='10.203',
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            auth = root / 'config/webapp/auth.json'
            auth.parent.mkdir(parents=True)
            auth.write_text('{}')

            observed = {}
            def _record_setup(*_a, **_kw):
                observed['setup'] = (
                    os.environ.get('COMPOSE_REMOVE_ORPHANS'),
                    os.environ.get('COMPOSE_IGNORE_ORPHANS'),
                )
            def _record_run(cmd, **kw):
                if 'up' in cmd:
                    env = kw.get('env', os.environ)
                    observed.setdefault('ups', []).append((
                        env.get('COMPOSE_REMOVE_ORPHANS'),
                        env.get('COMPOSE_IGNORE_ORPHANS'),
                    ))

            with mock.patch.dict(os.environ, {'COMPOSE_REMOVE_ORPHANS': 'true', 'COMPOSE_IGNORE_ORPHANS': 'false'}, clear=False), \
                 mock.patch.object(stack, 'ROOT', root), \
                 mock.patch.object(stack, 'read_enabled_sidecars', return_value=[]), \
                 mock.patch.object(stack, 'run_preflight'), \
                 mock.patch.object(stack, 'validate'), \
                 mock.patch.object(stack, 'stop_funnel'), \
                 mock.patch.object(stack, 'ensure_research_config_dir'), \
                 mock.patch.object(stack.shared_permissions, 'enabled', return_value=False), \
                 mock.patch.object(stack, 'initialize_setup', side_effect=_record_setup), \
                 mock.patch.object(stack, 'render'), \
                 mock.patch.object(stack, 'check_bind_sources', return_value={'services': {}}), \
                 mock.patch.object(stack, 'prepare_launch'), \
                 mock.patch.object(stack, 'running_service', return_value='exec-cid'), \
                 mock.patch.object(stack, 'attached_project_mounts', return_value={}), \
                 mock.patch.object(stack, 'run', side_effect=_record_run), \
                 mock.patch.object(stack, 'Controller') as m_ctrl, \
                 mock.patch.object(stack, 'engine_command', return_value=['docker']), \
                 mock.patch.object(stack, 'report_extra_managed_sidecars') as m_report:
                m_ctrl.return_value.startup.side_effect = lambda: observed.__setitem__(
                    'controller',
                    (os.environ.get('COMPOSE_REMOVE_ORPHANS'), os.environ.get('COMPOSE_IGNORE_ORPHANS')),
                )
                stack.start_stack(cfg, [], ['docker', 'compose'], {}, {})
                self.assertEqual(os.environ.get('COMPOSE_REMOVE_ORPHANS'), 'true')
                self.assertEqual(os.environ.get('COMPOSE_IGNORE_ORPHANS'), 'false')

            self.assertEqual(observed['setup'], ('false', 'true'))
            self.assertTrue(observed['ups'])
            self.assertTrue(all(pair == ('false', 'true') for pair in observed['ups']))
            self.assertEqual(observed['controller'], ('false', 'true'))
            m_report.assert_called_once_with('private-hermes', [], ['docker'], capture_fn=stack.capture)

            # Restores unset env vars even when initialize_setup raises.
            clean_env = {k: v for k, v in os.environ.items() if k not in ('COMPOSE_REMOVE_ORPHANS', 'COMPOSE_IGNORE_ORPHANS')}
            with mock.patch.dict(os.environ, clean_env, clear=True), \
                 mock.patch.object(stack, 'ROOT', root), \
                 mock.patch.object(stack, 'read_enabled_sidecars', return_value=[]), \
                 mock.patch.object(stack, 'run_preflight'), \
                 mock.patch.object(stack, 'validate'), \
                 mock.patch.object(stack, 'stop_funnel'), \
                 mock.patch.object(stack, 'ensure_research_config_dir'), \
                 mock.patch.object(stack.shared_permissions, 'enabled', return_value=False), \
                 mock.patch.object(stack, 'initialize_setup', side_effect=RuntimeError('setup boom')), \
                 mock.patch.object(stack, 'run'):
                with self.assertRaisesRegex(RuntimeError, 'setup boom'):
                    stack.start_stack(cfg, [], ['docker', 'compose'], {}, {})
                self.assertNotIn('COMPOSE_REMOVE_ORPHANS', os.environ)
                self.assertNotIn('COMPOSE_IGNORE_ORPHANS', os.environ)


if __name__ == '__main__':
    unittest.main()
