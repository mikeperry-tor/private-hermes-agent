#!/usr/bin/env python3
"""Create an offline onion identity or display its saved public address."""
import json
import subprocess
import sys

from deployment import (ROOT, check_bind_sources, engine_image_available,
                        maintenance_compose, require_engine_executable)

sys.path.insert(0, str(ROOT / 'components/network'))
sys.path.insert(0, str(ROOT / 'components/provisioning'))
from onion import hostname
from storage import legacy_state_present


def _require_migrated_tor():
    if legacy_state_present(ROOT / 'data', 'tor'):
        raise RuntimeError('Legacy data/tor/ has not been migrated to the tor-data named volume yet. '
                           'Run make up first to migrate persistent state.')


def maintenance(arguments, *, check=True):
    require_engine_executable()
    try:
        command = maintenance_compose()
        check_bind_sources(command, arguments)
        return subprocess.run([*command, *arguments], cwd=ROOT, text=True,
                              capture_output=True, check=check)
    except subprocess.CalledProcessError as error:
        raise RuntimeError('Onion maintenance command failed:\n' + (error.stderr or str(error))) from None


def _ensure_network_image():
    require_engine_executable()
    command = maintenance_compose(validate_project=True)
    try:
        output = subprocess.check_output([*command, 'config', '--format', 'json'],
                                         cwd=ROOT, text=True, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        raise RuntimeError('Cannot resolve tor image configuration:\n' + (error.stderr or str(error))) from None
    image = json.loads(output)['services']['tor']['image']
    if not engine_image_available(image):
        try:
            subprocess.run([*command, 'build', 'tor'], cwd=ROOT, check=True)
        except subprocess.CalledProcessError:
            raise RuntimeError(f'Failed to build local tor image ({image}) for onion initialization.') from None


def inspect_address():
    _require_migrated_tor()
    result = maintenance(['run', '--rm', '--no-deps', '--pull', 'never', 'onion-inspect'], check=False)
    if result.returncode == 3:
        return None
    if result.returncode:
        raise RuntimeError('Cannot inspect onion address. Build its local image with '
                           'make build if absent.\n' + result.stderr)
    return hostname(result.stdout)


def saved_address():
    address = inspect_address()
    if address is None:
        raise ValueError('Onion address is missing. Run make onion-address before enabling onion ingress.')
    return address


def ensure_address(*, build_missing=False):
    _require_migrated_tor()
    if build_missing:
        _ensure_network_image()
    address = inspect_address()
    if address is None:
        from x402_treazury import operation_lock
        with operation_lock(ROOT):
            # Another completed operation may have published the hostname.
            address = inspect_address()
            if address is None:
                # A restarting/paused container can become a writer again
                # without another managed operation. Require make down, which
                # removes that engine restart authority, before offline writes.
                result = maintenance(['ps', '-a', '-q', 'tor'])
                if result.stdout.strip():
                    raise RuntimeError('Stop runtime Tor with make down before creating or repairing the onion identity; '
                                       'remove its container even if it is paused, restarting or stopped.')
                result = maintenance(['run', '--rm', '--no-deps', '--pull', 'never', 'onion-init'], check=False)
                if result.returncode:
                    raise RuntimeError('Offline onion initialization failed. Build the local image with '
                                       'make build if absent.\n' + result.stderr)
                address = hostname(result.stdout)
    return address


def main():
    print('http://' + ensure_address(build_missing=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as error:
        raise SystemExit(str(error))
