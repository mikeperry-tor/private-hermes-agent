"""Deployment settings handed to native Hermes terminal and tool policy."""
import importlib.util
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "managed_policy", ROOT / "components/hermes/managed_policy.py")
managed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(managed)

SERVING = {
    "WEBAPP_TERMINAL_ENVIRONMENT": "code",
    "WEBAPP_EXTERNAL_CONTENT": "tor_proxied",
    "TERMINAL_SSH_HOST": "10.203.82.3",
    "TERMINAL_SSH_PORT": "2222",
    "TERMINAL_SSH_USER": "runner",
    "TERMINAL_SSH_KEY": "/run/agent-ssh/id_ed25519",
}


class ManagedPolicyTests(unittest.TestCase):
    def test_placement_and_launch_selectors(self):
        for selection, mode in (("code", "executor"), ("agent", "gateway")):
            with self.subTest(selection=selection):
                config, env = managed.policy(dict(SERVING, WEBAPP_TERMINAL_ENVIRONMENT=selection))
                self.assertEqual(config["webapp"]["terminal_environment"], mode)
                self.assertEqual(config["webapp"]["executor_ssh_config"], config["terminal"]["ssh_config"])
                self.assertIs(config["webapp"]["isolate_listener"], False)
                self.assertEqual(config["terminal"]["backend"], "ssh")
                self.assertNotIn("cwd", config["terminal"])
                self.assertNotIn("TERMINAL_CWD", env)
                self.assertEqual(env["HERMES_CONFIG_BACKEND"], "file")
                self.assertEqual(env["HERMES_DISABLE_LAZY_INSTALLS"], "1")
                self.assertEqual(env["TERMINAL_ENV"], "ssh")
                for field in ("ssh_host", "ssh_port", "ssh_user", "ssh_key", "ssh_config"):
                    self.assertEqual(env[f"TERMINAL_{field.upper()}"], config["terminal"][field])
                self.assertEqual(config["context_references"], {"fetch_urls": False})
                self.assertEqual(config["cron"], {"ssh_scripts_base": "/workspace/cron"})
                self.assertEqual(config["security"], {"allow_lazy_installs": False})
                self.assertEqual(config["nous"], {"guest": False})
                self.assertEqual(config["model_catalog"], {"enabled": False})
                self.assertTrue(config["bot_desktop"]["executor_only"])
                self.assertTrue(config["browser"]["require_sandbox"])

    def test_desktop_and_preview_selections(self):
        always = {
            "browser_cdp",
            "browser_dialog",
            "browser_vault",
            "manage_connections",
            "read_window_below",
        }
        for mode in ("tor_proxied", "ask", "off", "browser_native"):
            for desktop in ("true", "false"):
                with self.subTest(mode=mode, desktop=desktop):
                    config, _ = managed.policy(dict(SERVING, WEBAPP_EXTERNAL_CONTENT=mode, COMPUTER_USE_ENABLED=desktop))
                    expected = set(always)
                    if desktop == "false":
                        expected.update(("browser_exec", "computer_use"))
                    if mode != "browser_native":
                        expected.update(("desktop_preview", "drive_preview", "annotate_preview"))
                    self.assertNotIn("voice", config)
                    self.assertEqual(set(config["tools"]["disabled"]), expected)

    def test_invalid_mode_refused(self):
        for name in ("WEBAPP_TERMINAL_ENVIRONMENT", "WEBAPP_EXTERNAL_CONTENT", "COMPUTER_USE_ENABLED"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                managed.policy(dict(SERVING, **{name: ""}))

    def test_applied_roots_are_published_as_literal_path_data(self):
        roots = ["/workspace", "/mnt/projects/nested/a ${NAME} $$ \U0001f680"]
        config, dotenv = managed.policy(dict(SERVING, PRIVATE_HERMES_EXECUTOR_ROOTS=json.dumps(roots)))
        self.assertEqual(config["terminal"]["ssh_workspace_roots"], roots)
        self.assertNotIn("TERMINAL_SSH_WORKSPACE_ROOTS", dotenv)

    def test_environment_hint_is_single_line_and_tracks_computer_use(self):
        _, off_env = managed.policy(dict(SERVING, COMPUTER_USE_ENABLED="false"))
        _, on_env = managed.policy(dict(SERVING, COMPUTER_USE_ENABLED="true"))
        for env in (off_env, on_env):
            hint = env["HERMES_ENVIRONMENT_HINT"]
            self.assertNotIn("\n", hint)
            self.assertIn("isolated Linux SSH executor", hint)
            self.assertIn("/workspace/... or a mounted project root", hint)
            for tool in ("session_search", "cronjob_manage", "memory", "skill_view", "skill_manage"):
                self.assertIn(tool, hint)
            self.assertIn("do not sync back", hint)
            self.assertIn("For permitted public URLs, when a skill references web_search or web_extract", hint)
            self.assertIn("never use MCP tools to bypass Hermes security", hint)
        self.assertNotIn("computer_use", off_env["HERMES_ENVIRONMENT_HINT"])
        self.assertIn("computer_use and browser_exec drive the isolated Linux executor desktop",
                      on_env["HERMES_ENVIRONMENT_HINT"])

    def test_runtime_stage_host_file_copies_set_explicit_root_read_only_modes(self):
        dockerfile = (ROOT / "components/hermes/Dockerfile").read_text(encoding="utf-8")
        final_stage = dockerfile.rsplit("\nFROM ", 1)[-1]
        host_copies = [
            line.strip()
            for line in final_stage.splitlines()
            if line.startswith("COPY ") and "--from=" not in line
        ]
        expected_targets = {
            "/opt/hermes/hermes_cli/private_addressing.py",
            "/opt/hermes/docker/private-managed-policy.py",
            "/opt/hermes/hermes_cli/private_external_content.py",
            "/opt/hermes/hermes_cli/private_public_images.py",
            "/opt/hermes/hermes_cli/private_browser_policy.py",
            "/etc/ssh/private-hermes-ssh.conf",
        }
        seen_targets = set()
        for line in host_copies:
            tokens = line.split()
            flags = [tok for tok in tokens[1:] if tok.startswith("--")]
            paths = [tok for tok in tokens[1:] if not tok.startswith("--")]
            self.assertGreaterEqual(len(paths), 2, line)
            target = paths[-1]
            self.assertIn("--chown=0:0", flags, line)
            if not target.endswith("/"):
                self.assertIn("--chmod=0644", flags, line)
                seen_targets.add(target)
        self.assertTrue(expected_targets.issubset(seen_targets), expected_targets - seen_targets)
