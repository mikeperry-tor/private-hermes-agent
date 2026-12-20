#!/usr/bin/env python3
"""Initialize local operator configuration without replacing existing settings."""
from contextlib import nullcontext
from pathlib import Path
import argparse
import stat
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/webapp'))
from auth import initialize_credentials
from x402_treazury import operation_lock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'components/provisioning'))
from storage import initialize as initialize_storage
from private_files import publish_default
from teep_auth import initialize_api_key
from provisioning import ensure_research_config_dir


def initialize(root, wallet_only=False):
    root = Path(root)
    env = root / '.env'
    if not env.exists():
        publish_default(env, (root / '.env.example').read_bytes(), 0o600)

    target = root / 'config/network/mcp-allowlist.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        source = root / 'components/network/mcp-allowlist.json'
        publish_default(target, source.read_bytes(), stat.S_IMODE(source.stat().st_mode))
    if not target.is_file():
        raise SystemExit('config/network/mcp-allowlist.json must be a file')
    ensure_research_config_dir(root)
    if not wallet_only:
        initialize_storage(root / 'data', host_workspace=sys.platform == 'linux')
        initialize_credentials(root)
        # Offline setup mounts this directory even for local-only deployments.
        (root / 'config/teep').mkdir(parents=True, exist_ok=True)


def main(root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wallet', action='store_true', help='Prepare new-wallet Tor/network inputs without unrelated host paths')
    parser.add_argument('--host-only', action='store_true', help='Prepare host files without rendering ingress configuration')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] if root is None else Path(root)
    # --wallet is invoked from x402_treazury.py while operation_lock is already held.
    lock_ctx = nullcontext() if args.wallet else operation_lock(root)
    with lock_ctx:
        initialize(root, wallet_only=args.wallet)
        onion_host = None
        teep_key_initialized = False
        if not args.wallet and not args.host_only:
            from deployment import render, settings
            config, _ = settings(allow_unused_teep=True)
            if config.teep:
                initialize_api_key(root)
                teep_key_initialized = True
            if config.onion:
                from onion_address import ensure_address
                onion_host = ensure_address(build_missing=True, hold_lock=False)
            render(config, onion_host=onion_host)
    print('Initialized local configuration; existing settings and application volumes preserved.')
    if not args.wallet:
        print('Webapp password: config/webapp/password (0600); credentials were not printed.')
    if teep_key_initialized:
        print('Teep API key: config/teep/api_key (0600); credentials were not printed.')
    if onion_host:
        print('Onion address: http://' + onion_host)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
