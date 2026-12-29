"""Publish the serving container's native Hermes managed configuration."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


SSH_CONFIG = "/etc/ssh/private-hermes-ssh.conf"
MODES = {"code": "executor", "agent": "gateway"}
# Keep JSON valid in the YAML reader, including paths outside the BMP.
YAML_ESCAPES = {ord(char): f"\\u{ord(char):04x}" for char in "\u2028\u2029\ufffe\uffff"}


def policy(env):
    mode = env["WEBAPP_TERMINAL_ENVIRONMENT"]
    if mode not in MODES:
        raise ValueError("WEBAPP_TERMINAL_ENVIRONMENT must be code or agent")
    desktop = env.get("COMPUTER_USE_ENABLED", "false")
    if desktop not in ("true", "false"):
        raise ValueError("COMPUTER_USE_ENABLED must be exactly true or false")
    content = env.get("WEBAPP_EXTERNAL_CONTENT")
    if content not in ("tor_proxied", "ask", "off", "browser_native"):
        raise ValueError("WEBAPP_EXTERNAL_CONTENT must be tor_proxied, ask, off or browser_native")

    disabled = [
        "browser_cdp",
        "browser_dialog",
        "browser_vault",
        "manage_connections",
        "read_window_below",
    ]
    if desktop == "false":
        disabled += ["computer_use", "browser_exec"]
    if content != "browser_native":
        disabled += ["desktop_preview", "drive_preview", "annotate_preview"]

    terminal = {
        "backend": "ssh",
        "ssh_host": env["TERMINAL_SSH_HOST"],
        "ssh_port": int(env["TERMINAL_SSH_PORT"]),
        "ssh_user": env["TERMINAL_SSH_USER"],
        "ssh_key": env["TERMINAL_SSH_KEY"],
        "ssh_config": SSH_CONFIG,
    }
    config = {
        "terminal": terminal,
        "webapp": {
            "terminal_environment": MODES[mode],
            "executor_ssh_config": SSH_CONFIG,
            "isolate_listener": False,
        },
        "context_references": {"fetch_urls": False},
        "cron": {"ssh_scripts_base": "/workspace/cron"},
        "tools": {"disabled": disabled},
        "security": {"allow_lazy_installs": False},
        "nous": {"guest": False},
        "model_catalog": {"enabled": False},
        "bot_desktop": {"executor_only": True},
        "computer_use": {"backend": "cua", "permission_mode": "standard"},
        "browser": {
            "require_sandbox": True,
            "executor_python": "/opt/browser-harness/bin/python",
            "executor_workspace": "/workspace/browser-use",
        },
    }
    hint = (
        "terminal, execute_code, read_file, write_file, patch, and search_files run on an isolated "
        "Linux SSH executor without the hermes CLI, HERMES_HOME, or access to the user's browser "
        "(open, xdg-open, and executor localhost are unreachable from the user's browser). "
        "Hermes state (sessions, cron runs and logs, memory, config, and canonical skills) lives in "
        "the Hermes container, not on the executor; executor ~/.hermes/ holds only one-way synced "
        "copies (skills, caches, and declared credentials) and local executor runtime files that "
        "do not sync back, so use session_search, cronjob_manage, memory, skill_view, and "
        "skill_manage for those records. For uploaded images, use vision_analyze with the "
        "original attachment path even when the executor cache is empty. An empty cache "
        "does not tell you whether Hermes received the image. Treat synced attachments as "
        "inputs and save edits in the selected workspace. "
        "write_file, patch, vision_analyze, video_analyze, and MEDIA: on executor-created files "
        "require paths inside the selected workspace (/workspace/... or a mounted project root), "
        "not ~/..., ~/.hermes/..., or /tmp/.... "
        "For permitted public URLs, when a skill references web_search or web_extract and those "
        "built-in tools are unavailable, fail on provider errors, or hit remote-site blocks "
        "(such as 403, 429, or bot walls), substitute available web-search or URL and PDF reader "
        "MCP tools instead; never use MCP tools to bypass Hermes security, secret-URL, "
        "private-network, or website-policy refusals."
    )
    if desktop == "true":
        hint += (
            " computer_use and browser_exec drive the isolated Linux executor desktop (not the "
            "user's host desktop); returned screenshot_path values are for MEDIA: and vision_analyze "
            "rather than executor shell commands."
        )
    dotenv = {
        "HERMES_CONFIG_BACKEND": "file",
        "HERMES_DISABLE_LAZY_INSTALLS": "1",
        "HERMES_ENVIRONMENT_HINT": hint,
        "TERMINAL_ENV": terminal["backend"],
    }
    # Apply after profile dotenv loading so native clients keep using the
    # namespace route and the gateway remains the authority for local grants.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        dotenv[name] = dotenv[name.lower()] = ""
    dotenv.update({f"TERMINAL_{key.upper()}": value for key, value in terminal.items()
                   if key != "backend"})
    roots = env.get("PRIVATE_HERMES_EXECUTOR_ROOTS")
    if roots:
        terminal["ssh_workspace_roots"] = json.loads(roots)
    return config, dotenv


def publish(path, text):
    # The managed directory is root-owned in the image's filesystem. The
    # application UID can read the generated policy but cannot replace it.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    directory = Path("/etc/hermes")
    config, dotenv = policy(os.environ)
    directory.mkdir(mode=0o755, exist_ok=True)
    config_text = json.dumps(config, indent=2, ensure_ascii=False).translate(YAML_ESCAPES)
    publish(directory / "config.yaml", config_text + "\n")
    publish(directory / ".env", "".join(f"{key}={json.dumps(value)}\n" for key, value in dotenv.items()))


if __name__ == "__main__":
    main()
