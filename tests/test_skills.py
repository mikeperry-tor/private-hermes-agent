"""Unit and filesystem regression tests for skills CLI and bundled skills helpers."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import deployment


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


skills_cli = _load_module('skills_native_cli', ROOT / 'scripts/skills.py')
host_cli = _load_module('bundled_skills_host_cli', ROOT / 'scripts/bundled_skills.py')
container_ops = _load_module('skills_container_ops', ROOT / 'components/hermes/skills_ops.py')


class NativeSkillsCliTests(unittest.TestCase):
    def test_native_arguments_are_forwarded_without_automatic_consent_or_force(self):
        for argv, expected_tail in (
            ([], ['skills']),
            (['config'], ['skills', 'config']),
            (['install', 'owner/repo/path/to/skill'], ['skills', 'install', 'owner/repo/path/to/skill']),
            (['diff', 'grounded-citations'], ['skills', 'diff', 'grounded-citations']),
            (['reset', 'grounded-citations', '--restore'], ['skills', 'reset', 'grounded-citations', '--restore']),
            (['list', '--enabled-only'], ['skills', 'list', '--enabled-only']),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                        patch.object(deployment, 'require_engine_executable'), \
                        patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                        patch.object(deployment.subprocess, 'run',
                                     return_value=subprocess.CompletedProcess([], 0)) as run, \
                        patch.object(sys.stdin, 'isatty', return_value=False), \
                        patch.object(sys.stdout, 'isatty', return_value=False), \
                        patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False):
                    with self.assertRaises(SystemExit) as stopped:
                        skills_cli.main(argv)
                self.assertEqual(stopped.exception.code, 0)
                self.assertEqual(run.call_args.args[0], [
                    'docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                    'hermes', '/opt/hermes/.venv/bin/hermes', *expected_tail,
                ])

    def test_interactive_tty_and_exit_code_propagation(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                patch.object(deployment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 23)) as run, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(sys.stdout, 'isatty', return_value=True), \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': 'research'}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                skills_cli.main(['config'])
        self.assertEqual(stopped.exception.code, 23)
        self.assertEqual(run.call_args.args[0], [
            'docker', 'compose', 'exec', '--user', '10000:10000',
            'hermes', '/opt/hermes/.venv/bin/hermes', '--profile=research', 'skills', 'config',
        ])

    def test_leading_cli_profile_flags_override_env_and_forward_before_skills(self):
        for argv, expected_tail in (
            (['-p', 'research', 'list'], ['--profile=research', 'skills', 'list']),
            (['--profile', 'research', 'uninstall', 'my-skill'],
             ['--profile=research', 'skills', 'uninstall', 'my-skill']),
            (['--profile=default', 'config'], ['--profile=default', 'skills', 'config']),
            (['--help'], ['--profile=env-profile', 'skills', '--help']),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                        patch.object(deployment, 'require_engine_executable'), \
                        patch.object(deployment.subprocess, 'check_output', return_value='agent-container\n'), \
                        patch.object(deployment.subprocess, 'run',
                                     return_value=subprocess.CompletedProcess([], 0)) as run, \
                        patch.object(sys.stdin, 'isatty', return_value=False), \
                        patch.object(sys.stdout, 'isatty', return_value=False), \
                        patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': 'env-profile'}, clear=False):
                    with self.assertRaises(SystemExit) as stopped:
                        skills_cli.main(argv)
                self.assertEqual(stopped.exception.code, 0)
                self.assertEqual(run.call_args.args[0], [
                    'docker', 'compose', 'exec', '-T', '--user', '10000:10000',
                    'hermes', '/opt/hermes/.venv/bin/hermes', *expected_tail,
                ])

    def test_invalid_leading_profile_flags_fail_before_running_compose(self):
        for argv, pattern in (
            (['-p'], 'Missing profile name'),
            (['--profile'], 'Missing profile name'),
            (['-p', '   ', 'list'], 'Missing profile name'),
            (['--profile=', 'list'], 'cannot be empty'),
            (['-p', 'one', '--profile=two', 'list'], 'only one profile'),
        ):
            with self.subTest(argv=argv):
                with patch.object(deployment, 'maintenance_compose') as mcomp, \
                        patch.object(deployment.subprocess, 'run') as run:
                    with self.assertRaisesRegex(ValueError, pattern):
                        skills_cli.main(argv)
                mcomp.assert_not_called()
                run.assert_not_called()

    def test_stopped_agent_does_not_start_a_container(self):
        with patch.object(deployment, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(deployment, 'require_engine_executable'), \
                patch.object(deployment.subprocess, 'check_output', return_value=''), \
                patch.object(deployment.subprocess, 'run') as run, \
                patch.dict(deployment.os.environ, {'PRIVATE_HERMES_PROFILE': ''}, clear=False):
            with self.assertRaisesRegex(SystemExit, 'make up'):
                skills_cli.main(['config'])
        run.assert_not_called()


class BundledSkillsHostCliTests(unittest.TestCase):
    def test_parse_yes_handles_valid_and_invalid_values(self):
        for truthy in ('1', 'true', 'TRUE', 'yes', 'y', ' 1 '):
            self.assertTrue(host_cli.parse_yes(truthy))
        for falsy in ('', '0', 'false', 'no', 'n', '  '):
            self.assertFalse(host_cli.parse_yes(falsy))
        with self.assertRaisesRegex(ValueError, 'YES must be') as ctx:
            host_cli.parse_yes('secret-maybe-token')
        self.assertNotIn('secret-maybe-token', str(ctx.exception))

    def test_diff_forwards_pull_never_and_equals_syntax_offline(self):
        completed = subprocess.CompletedProcess([], 0, stdout='', stderr='')
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']) as mcomp, \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli.subprocess, 'run', return_value=completed) as run, \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '--weird-skill',
                                                 'PRIVATE_HERMES_PROFILE': '-weird-profile'}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                host_cli.main(['diff'])
        self.assertEqual(stopped.exception.code, 0)
        mcomp.assert_called_once_with(allow_invalid_network=True, validate_project=False)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:11], [
            'docker', 'compose', 'run', '--rm', '-T', '--no-deps', '--pull', 'never',
            '--entrypoint', '/opt/hermes/.venv/bin/python', 'hermes-config',
        ])
        self.assertEqual(argv[11], '-c')
        self.assertEqual(argv[13:], ['diff', '--profile=-weird-profile', '--skill=--weird-skill'])

    def test_missing_local_image_reports_make_build_hint(self):
        missing = subprocess.CompletedProcess(
            [], 1, stdout='', stderr='Error response from daemon: No such image: private-hermes-agent:local\n',
        )
        err = io.StringIO()
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli.subprocess, 'run', return_value=missing), \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '', 'PRIVATE_HERMES_PROFILE': ''}, clear=False), \
                redirect_stderr(err):
            with self.assertRaises(SystemExit) as stopped:
                host_cli.main(['diff'])
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('Run make build (or make up) first.', err.getvalue())

        captured_err = subprocess.CalledProcessError(
            1, ['docker', 'compose'], output='', stderr='image does not exist locally (pull policy never)',
        )
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli.subprocess, 'run', side_effect=captured_err), \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '', 'PRIVATE_HERMES_PROFILE': '',
                                                 'PRIVATE_HERMES_YES': '1'}, clear=False):
            with self.assertRaisesRegex(RuntimeError, 'Run make build'):
                host_cli.main(['reset'])

    def test_bulk_reset_refuses_non_tty_without_yes(self):
        listing = json.dumps({'profile': 'default', 'initialized': True, 'modified': ['arxiv', 'pdf']})
        err = io.StringIO()
        out = io.StringIO()
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli.subprocess, 'run',
                             return_value=subprocess.CompletedProcess([], 0, stdout=listing, stderr='')) as run, \
                patch.object(sys.stdin, 'isatty', return_value=False), \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '', 'PRIVATE_HERMES_PROFILE': '',
                                                 'PRIVATE_HERMES_YES': ''}, clear=False), \
                redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit) as stopped:
                host_cli.main(['reset'])
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('YES=1', err.getvalue())
        self.assertEqual(run.call_count, 1)
        self.assertIn('--pull', run.call_args.args[0])

    def test_bulk_reset_interactive_cancel_and_eof_make_no_changes(self):
        listing = json.dumps({'profile': 'default', 'initialized': True, 'modified': ['arxiv']})
        for side_effect in (['n'], EOFError()):
            out = io.StringIO()
            prompts = []

            def fake_input(prompt):
                prompts.append(prompt)
                if isinstance(side_effect, BaseException):
                    raise side_effect
                return side_effect[0]

            with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                    patch.object(host_cli, 'require_engine_executable'), \
                    patch.object(host_cli.subprocess, 'run',
                                 return_value=subprocess.CompletedProcess([], 0, stdout=listing, stderr='')) as run, \
                    patch.object(sys.stdin, 'isatty', return_value=True), \
                    patch('builtins.input', side_effect=fake_input), \
                    patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '', 'PRIVATE_HERMES_PROFILE': '',
                                                     'PRIVATE_HERMES_YES': ''}, clear=False), \
                    redirect_stdout(out):
                with self.assertRaises(SystemExit) as stopped:
                    host_cli.main(['reset'])
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn('Canceled', out.getvalue())
            self.assertIn('make backup', prompts[0])
            self.assertEqual(run.call_count, 1)

    def test_bulk_reset_interactive_yes_passes_confirmed_list_under_lock(self):
        listing = json.dumps({'profile': 'research', 'initialized': True, 'modified': ['arxiv', 'pdf']})
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            if kwargs.get('capture_output'):
                return subprocess.CompletedProcess(argv, 0, stdout=listing, stderr='')
            return subprocess.CompletedProcess(argv, 0, stdout='', stderr='')

        prompts = []
        out = io.StringIO()
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli, 'operation_lock') as lock, \
                patch.object(host_cli.subprocess, 'run', side_effect=fake_run), \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch('builtins.input', side_effect=lambda p: prompts.append(p) or 'yes'), \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '', 'PRIVATE_HERMES_PROFILE': 'research',
                                                 'PRIVATE_HERMES_YES': ''}, clear=False), \
                redirect_stdout(out):
            with self.assertRaises(SystemExit) as stopped:
                host_cli.main(['reset'])
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn('make skills-diff', prompts[0])
        lock.assert_called_once_with(host_cli.ROOT)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0][13:], ['list', '--profile=research'])
        self.assertEqual(calls[1][0][13:], ['reset', '--profile=research', '--', 'arxiv', 'pdf'])

    def test_single_skill_reset_skips_bulk_list_and_locks(self):
        completed = subprocess.CompletedProcess([], 0, stdout='', stderr='')
        with patch.object(host_cli, 'maintenance_compose', return_value=['docker', 'compose']), \
                patch.object(host_cli, 'require_engine_executable'), \
                patch.object(host_cli, 'operation_lock') as lock, \
                patch.object(host_cli.subprocess, 'run', return_value=completed) as run, \
                patch.dict(host_cli.os.environ, {'PRIVATE_HERMES_SKILL': '--help',
                                                 'PRIVATE_HERMES_PROFILE': '', 'PRIVATE_HERMES_YES': ''}, clear=False):
            with self.assertRaises(SystemExit) as stopped:
                host_cli.main(['reset'])
        self.assertEqual(stopped.exception.code, 0)
        lock.assert_called_once_with(host_cli.ROOT)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][13:], ['reset', '--skill=--help'])


def _real_dir_hash(directory: Path) -> str:
    hasher = hashlib.md5(usedforsecurity=False)
    for fpath in sorted(directory.rglob('*')):
        if fpath.is_file():
            hasher.update(str(fpath.relative_to(directory)).encode('utf-8'))
            hasher.update(fpath.read_bytes())
    return hasher.hexdigest()


def _make_fs_hermes(root: Path, *, bundled_files=None, local_files=None, manifest=None,
                    suppressed=(), external=(), hub_names=(), hub_paths=(), opted_out=False,
                    diffs=None, fail_copy_for=None, drop_manifest_write=False):
    """Build a real-filesystem Hermes sync harness mirroring pinned tools/skills_sync.py."""
    skills_dir = root / 'skills'
    skills_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = skills_dir / '.bundled_manifest'
    bundled_dir = root / 'bundled'
    bundled_dir.mkdir(parents=True, exist_ok=True)

    bundled_by_name = {}
    for name, (rel, files) in (bundled_files or {}).items():
        src = bundled_dir / rel
        src.mkdir(parents=True, exist_ok=True)
        for rel_file, content in files.items():
            target = src / rel_file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
        bundled_by_name[name] = src

    for rel, files in (local_files or {}).items():
        dest = skills_dir / rel
        dest.mkdir(parents=True, exist_ok=True)
        for rel_file, content in files.items():
            target = dest / rel_file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')

    if opted_out:
        (root / '.no-bundled-skills').write_text('opt-out\n', encoding='utf-8')

    def read_manifest():
        if not manifest_file.exists():
            return {}
        entries = {}
        for line in manifest_file.read_text(encoding='utf-8').splitlines():
            if ':' in line:
                k, _, v = line.partition(':')
                entries[k.strip()] = v.strip()
        return entries

    def write_manifest(entries):
        if drop_manifest_write:
            return
        manifest_file.write_text(
            ''.join(f'{k}:{v}\n' for k, v in sorted(entries.items())),
            encoding='utf-8',
        )

    if manifest is not None:
        write_manifest(manifest)

    def read_reference_inventory(mfile):
        inv_path = mfile.with_name('.bundled_references.json')
        if not inv_path.exists():
            return {}
        return json.loads(inv_path.read_text(encoding='utf-8'))

    def write_reference_inventory(mfile, inventory):
        mfile.with_name('.bundled_references.json').write_text(
            json.dumps(inventory, sort_keys=True) + '\n', encoding='utf-8',
        )

    def reference_paths(directory: Path):
        refs = directory / 'references'
        if not refs.exists():
            return set()
        return {p.relative_to(directory) for p in refs.rglob('*') if p.is_file()}

    def replace_skill_dir(skill_src: Path, dest: Path, local_references=()):
        backup = dest.with_suffix('.bak')
        if backup.exists() or backup.is_symlink():
            raise OSError(f'{backup} already exists; move it aside to resume updates')
        shutil.move(str(dest), str(backup))
        try:
            if fail_copy_for and dest.name in fail_copy_for:
                dest.mkdir(parents=True, exist_ok=True)
                (dest / 'PARTIAL').write_text('partial\n', encoding='utf-8')
                raise OSError('No space left on device')
            shutil.copytree(skill_src, dest)
        except OSError:
            if backup.exists():
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.move(str(backup), str(dest))
            raise
        shutil.rmtree(backup)

    skills_sync = types.SimpleNamespace(
        NO_BUNDLED_SKILLS_MARKER='.no-bundled-skills',
        ESSENTIAL_SKILLS={'hermes-agent'},
        _manifest_file=lambda: manifest_file,
        _skills_dir=lambda: skills_dir,
        _hermes_home=lambda: root,
        _read_manifest=read_manifest,
        _write_manifest=write_manifest,
        _read_suppressed_names=lambda: set(suppressed),
        _build_external_skill_index=lambda: set(external),
        _compute_relative_dest=lambda src, bdir: skills_dir / src.relative_to(bdir),
        _rel_skills_posix=lambda p: p.relative_to(skills_dir).as_posix(),
        _replace_skill_dir=replace_skill_dir,
        dir_hash=_real_dir_hash,
        reference_paths=reference_paths,
        read_reference_inventory=read_reference_inventory,
        write_reference_inventory=write_reference_inventory,
    )

    def list_modified():
        entries = read_manifest()
        result = []
        for name, src in sorted(bundled_by_name.items()):
            origin = entries.get(name, '')
            dest = skills_dir / src.relative_to(bundled_dir)
            if origin and dest.exists() and _real_dir_hash(dest) != origin:
                result.append({'name': name, 'dest': dest, 'bundled_src': src})
        return result

    def fake_diff(name):
        if diffs and name in diffs:
            return diffs[name]
        src = bundled_by_name.get(name)
        if src is None:
            return {'ok': False, 'name': name, 'found': False, 'modified': False,
                    'diffs': [], 'message': f"'{name}' is not a tracked bundled skill."}
        dest = skills_dir / src.relative_to(bundled_dir)
        if not dest.exists():
            return {'ok': False, 'name': name, 'found': True, 'modified': False,
                    'diffs': [], 'message': f"No local copy of '{name}' found at {dest}."}
        if _real_dir_hash(dest) == _real_dir_hash(src):
            return {'ok': True, 'name': name, 'found': True, 'modified': False,
                    'diffs': [], 'message': f"'{name}' matches the stock version."}
        return {'ok': True, 'name': name, 'found': True, 'modified': True,
                'diffs': [{'path': 'SKILL.md', 'status': 'modified',
                           'diff': '--- stock/SKILL.md\n+++ yours/SKILL.md\n@@ -1 +1 @@\n-stock\n+local\n'}],
                'message': f"'{name}' differs."}

    bundled_ops = types.SimpleNamespace(
        _bundled_state=lambda: (skills_sync, read_manifest(), bundled_dir, bundled_by_name),
        list_user_modified_bundled_skills=list_modified,
        diff_bundled_skill=fake_diff,
    )
    skill_usage = types.SimpleNamespace(is_hub_installed=lambda name: name in set(hub_names))
    skills_sync_optional = types.SimpleNamespace(_read_hub_install_paths=lambda: set(hub_paths))
    return skills_sync, bundled_ops, skill_usage, skills_sync_optional


class SkillsContainerOpsTests(unittest.TestCase):
    def test_format_make_cmd(self):
        self.assertEqual(container_ops._format_make_cmd('skills-reset', skill='<name>', profile='research'),
                         'make skills-reset SKILL=<name> PROFILE=research')

    def test_resolve_profile_delegates_to_hermes_resolve_profile_env(self):
        fake_profiles = types.ModuleType('hermes_cli.profiles')
        fake_profiles.normalize_profile_name = lambda name: name.strip().lower()

        def fake_resolve(name):
            canon = name.strip().lower()
            if canon == 'default':
                return '/opt/data'
            if canon == 'research':
                return '/opt/data/profiles/research'
            if canon == 'deleted':
                raise FileNotFoundError("Profile 'deleted' does not exist.")
            raise ValueError(f'Invalid profile name {name!r}')

        fake_profiles.resolve_profile_env = fake_resolve
        fake_pkg = types.ModuleType('hermes_cli')
        fake_pkg.profiles = fake_profiles

        with patch.dict(sys.modules, {'hermes_cli': fake_pkg, 'hermes_cli.profiles': fake_profiles}), \
                patch.dict(container_ops.os.environ, {'HERMES_HOME': '/opt/data'}, clear=False):
            self.assertEqual(container_ops._resolve_profile('DEFAULT'), '')
            self.assertEqual(container_ops.os.environ['HERMES_HOME'], '/opt/data')
            self.assertEqual(container_ops._resolve_profile('Research'), 'research')
            self.assertEqual(container_ops.os.environ['HERMES_HOME'], '/opt/data/profiles/research')
            with self.assertRaisesRegex(SystemExit, 'does not exist'):
                container_ops._resolve_profile('deleted')
            with self.assertRaisesRegex(SystemExit, 'Invalid profile name'):
                container_ops._resolve_profile('../escape')

    def test_uninitialized_diff_and_reset_exit_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = _make_fs_hermes(
                Path(tmp),
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
            )
            for argv in (['diff'], ['reset', '--skill=arxiv'], ['reset']):
                out = io.StringIO()
                with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stdout(out):
                    code = container_ops.main(argv)
                self.assertEqual(code, 0)
                self.assertIn('No synced bundled skills found yet', out.getvalue())

    def test_reset_refuses_user_authored_and_hub_installed_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={
                    'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'}),
                    'pdf': ('productivity/pdf', {'SKILL.md': '# stock pdf\n'}),
                    'maps': ('productivity/maps', {'SKILL.md': '# stock maps\n'}),
                },
                local_files={
                    'research/arxiv': {'SKILL.md': '# my user-authored arxiv\n'},
                    'productivity/pdf': {'SKILL.md': '# hub installed pdf\n'},
                    'productivity/maps': {'SKILL.md': '# hub path maps\n'},
                },
                # arxiv is intentionally absent from manifest (user-authored local skill);
                # pdf is hub-installed by name; maps is hub-installed by install_path.
                manifest={'pdf': 'old-hash', 'maps': 'old-hash'},
                hub_names=('pdf',),
                hub_paths=('productivity/maps',),
            )
            for target, expected in (
                ('arxiv', 'not tracked in .bundled_manifest; refusing to overwrite'),
                ('pdf', 'installed from the skills hub'),
                ('maps', 'installed from the skills hub'),
            ):
                err = io.StringIO()
                with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                    code = container_ops.main(['reset', f'--skill={target}'])
                self.assertEqual(code, 1)
                self.assertIn(expected, err.getvalue())

            # Every local file must remain completely untouched.
            self.assertEqual((root / 'skills/research/arxiv/SKILL.md').read_text(encoding='utf-8'),
                             '# my user-authored arxiv\n')
            self.assertEqual((root / 'skills/productivity/pdf/SKILL.md').read_text(encoding='utf-8'),
                             '# hub installed pdf\n')
            self.assertEqual((root / 'skills/productivity/maps/SKILL.md').read_text(encoding='utf-8'),
                             '# hub path maps\n')

    def test_single_skill_reset_replaces_only_selected_skill_and_updates_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={
                    'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n', 'references/r.md': 'ref\n'}),
                    'pdf': ('productivity/pdf', {'SKILL.md': '# stock pdf\n'}),
                },
                local_files={
                    'research/arxiv': {'SKILL.md': '# edited arxiv\n'},
                    'productivity/pdf': {'SKILL.md': '# edited pdf\n'},
                },
                manifest={'arxiv': 'old-arxiv', 'pdf': 'old-pdf'},
            )
            out = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stdout(out):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 0)
            self.assertEqual((root / 'skills/research/arxiv/SKILL.md').read_text(encoding='utf-8'),
                             '# stock arxiv\n')
            self.assertEqual((root / 'skills/research/arxiv/references/r.md').read_text(encoding='utf-8'), 'ref\n')
            # Unselected pdf must keep both its local content and its old manifest hash.
            self.assertEqual((root / 'skills/productivity/pdf/SKILL.md').read_text(encoding='utf-8'),
                             '# edited pdf\n')
            updated = mods[0]._read_manifest()
            self.assertEqual(updated['arxiv'], _real_dir_hash(root / 'bundled/research/arxiv'))
            self.assertEqual(updated['pdf'], 'old-pdf')
            inv = mods[0].read_reference_inventory(mods[0]._manifest_file())
            self.assertEqual(inv['arxiv']['paths'], ['references/r.md'])

    def test_copy_failure_rolls_back_preserving_original_skill_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# precious local edits\n'}},
                manifest={'arxiv': 'old-arxiv'},
                fail_copy_for={'arxiv'},
            )
            err = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 1)
            self.assertIn('No space left on device', err.getvalue())
            # Original skill and manifest must be preserved intact, with no partial artifacts left behind.
            self.assertEqual((root / 'skills/research/arxiv/SKILL.md').read_text(encoding='utf-8'),
                             '# precious local edits\n')
            self.assertFalse((root / 'skills/research/arxiv/PARTIAL').exists())
            self.assertEqual(mods[0]._read_manifest()['arxiv'], 'old-arxiv')

    def test_existing_bak_sibling_and_manifest_write_failure_return_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# edited arxiv\n'}},
                manifest={'arxiv': 'old-arxiv'},
            )
            bak = root / 'skills/research/arxiv.bak'
            bak.mkdir(parents=True)
            (bak / 'KEEP.txt').write_text('do not delete\n', encoding='utf-8')
            err = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 1)
            self.assertIn('already exists', err.getvalue())
            self.assertEqual((bak / 'KEEP.txt').read_text(encoding='utf-8'), 'do not delete\n')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# edited arxiv\n'}},
                manifest={'arxiv': 'old-arxiv'},
                drop_manifest_write=True,
            )
            # Pre-seed manifest file directly before simulating dropped write.
            (root / 'skills/.bundled_manifest').write_text('arxiv:old-arxiv\n', encoding='utf-8')
            err = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 1)
            self.assertIn('Could not persist updated manifest entry', err.getvalue())

    def test_diff_refuses_symlinks_and_exits_nonzero_on_inspection_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret = root / 'secret.env'
            secret.write_text('SECRET_TOKEN=do-not-print\n', encoding='utf-8')
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# edited arxiv\n'}},
                manifest={'arxiv': 'old-arxiv'},
            )
            (root / 'skills/research/arxiv/leak.txt').symlink_to(secret)

            for argv in (['diff', '--skill=arxiv'], ['diff']):
                out, err = io.StringIO(), io.StringIO()
                with patch.object(container_ops, '_load_hermes_modules', return_value=mods), \
                        redirect_stdout(out), redirect_stderr(err):
                    code = container_ops.main(argv)
                self.assertEqual(code, 1)
                self.assertIn('contains a symlink', err.getvalue())
                self.assertNotIn('SECRET_TOKEN', out.getvalue())
                self.assertNotIn('make skills-reset', out.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# edited arxiv\n'}},
                manifest={'arxiv': 'old-arxiv'},
                diffs={'arxiv': {'ok': False, 'message': 'unreadable skill'}},
            )
            out, err = io.StringIO(), io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), \
                    redirect_stdout(out), redirect_stderr(err):
                code = container_ops.main(['diff'])
            self.assertEqual(code, 1)
            self.assertIn('unreadable skill', err.getvalue())
            self.assertNotIn('make skills-reset', out.getvalue())

    def test_reset_rejects_deleted_suppressed_external_and_opted_out_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={
                    'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'}),
                    'pdf': ('productivity/pdf', {'SKILL.md': '# stock pdf\n'}),
                    'maps': ('productivity/maps', {'SKILL.md': '# stock maps\n'}),
                },
                local_files={
                    'research/arxiv': {'SKILL.md': '# edited\n'},
                    'productivity/pdf': {'SKILL.md': '# edited\n'},
                },
                manifest={'arxiv': 'old', 'pdf': 'old', 'maps': 'old'},
                suppressed=('arxiv',),
                external=('pdf',),
            )
            for target, expected in (
                ('custom-skill', 'not a bundled skill'),
                ('--help', 'not a bundled skill'),
                ('arxiv', 'pruned by the curator'),
                ('pdf', 'skills.external_dirs'),
                ('maps', 'no local copy'),
            ):
                err = io.StringIO()
                with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                    code = container_ops.main(['reset', f'--skill={target}'])
                self.assertEqual(code, 1)
                self.assertIn(expected, err.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            mods = _make_fs_hermes(
                Path(tmp),
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# local\n'}},
                manifest={'arxiv': 'old'},
                opted_out=True,
            )
            err = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stderr(err):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 1)
            self.assertIn('opted out of bundled skills', err.getvalue())

    def test_pristine_single_skill_reset_is_noop_and_stale_manifest_diff_hints_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = _make_fs_hermes(
                root,
                bundled_files={'arxiv': ('research/arxiv', {'SKILL.md': '# stock arxiv\n'})},
                local_files={'research/arxiv': {'SKILL.md': '# stock arxiv\n'}},
                manifest={'arxiv': 'stale-old-hash'},
            )
            diff_out = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stdout(diff_out):
                code = container_ops.main(['diff', '--skill=arxiv'])
            self.assertEqual(code, 0)
            self.assertIn('manifest tracks an older origin hash', diff_out.getvalue())

            # Now write the exact current stock hash and confirm single-skill reset is a clean no-op.
            stock_hash = _real_dir_hash(root / 'bundled/research/arxiv')
            mods[0]._write_manifest({'arxiv': stock_hash})
            reset_out = io.StringIO()
            with patch.object(container_ops, '_load_hermes_modules', return_value=mods), redirect_stdout(reset_out):
                code = container_ops.main(['reset', '--skill=arxiv'])
            self.assertEqual(code, 0)
            self.assertIn('already matches packaged defaults', reset_out.getvalue())


if __name__ == '__main__':
    unittest.main()
