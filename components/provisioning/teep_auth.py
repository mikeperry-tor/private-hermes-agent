"""Teep local API key generation, validation, and runtime TOML rendering."""
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'network'))
from addressing import Addresses
from private_files import publish_default

TEEP_UID = 10002
TEEP_GID = 10002


def validate_api_key(key, source='Teep API key'):
    """Match Teep's ValidateAPIKey: non-empty printable non-whitespace ASCII."""
    if not isinstance(key, str) or not key:
        raise ValueError(f'{source} must not be empty')
    for ch in key:
        code = ord(ch)
        if code < 0x21 or code > 0x7e:
            raise ValueError(f'{source} contains invalid characters (must be printable non-whitespace ASCII)')
    return key


def read_api_key(path, label='config/teep/api_key', *, repair_permissions=False):
    """Read the checked file descriptor. Only the host can repair its mode."""
    path = Path(path)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise ValueError(f'{label} is missing. Run make init or restore it before starting.') from None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'{label} must be a regular file')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as key_file:
        current = os.fstat(key_file.fileno())
        if not os.path.samestat(info, current):
            raise ValueError(f'{label} changed while opening it. Retry after the edit completes.')
        if stat.S_IMODE(current.st_mode) != 0o600:
            if not repair_permissions:
                raise ValueError(f'{label} needs mode 0600. Run make init to repair permissions.')
            if current.st_nlink != 1:
                raise ValueError(f'Cannot change permissions on a hard-linked {label}. Use a private copy.')
            os.fchmod(key_file.fileno(), 0o600)
            print(f'Reset permissions on {label} to 0600.', file=sys.stderr)
        try:
            raw = key_file.read().decode('ascii')
        except UnicodeDecodeError:
            raise ValueError(f'{label} contains invalid characters (must be printable non-whitespace ASCII)') from None
    if raw.endswith('\r\n'):
        key = raw[:-2]
    elif raw.endswith('\n'):
        key = raw[:-1]
    else:
        key = raw
    return validate_api_key(key, label)


def initialize_api_key(root):
    """Create config/teep/api_key (0600) if missing; validate an existing file without replacing it."""
    folder = Path(root) / 'config/teep'
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ValueError('config/teep must be a directory, not a symlink')
    path = folder / 'api_key'
    if not os.path.lexists(path):
        token = secrets.token_urlsafe(32)
        if publish_default(path, (token + '\n').encode('ascii'), 0o600):
            return True
    read_api_key(path, repair_permissions=True)
    return False


def validate_host_port(value, name='TEEP_HOST_PORT'):
    """Require a canonical decimal port in 1..65535 without leading zeros."""
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]*', value):
        raise ValueError(f'{name} must be a canonical integer port from 1 to 65535 without leading zeros')
    port = int(value)
    if port < 1 or port > 65535:
        raise ValueError(f'{name} must be a canonical integer port from 1 to 65535 without leading zeros')
    return port


def allowed_hosts(prefix, host_port):
    """Compute Teep's exact Host header allowlist for internal, healthcheck, and host access."""
    port = validate_host_port(str(host_port))
    addresses = Addresses(prefix)
    candidates = [
        f'{addresses.teep_inference}:8337',
        '127.0.0.1:8337',
    ]
    for host in ('127.0.0.1', 'localhost', 'host.docker.internal'):
        candidates.append(f'{host}:{port}')
        if port == 80:
            candidates.append(host)
    return list(dict.fromkeys(candidates))


def render_teep_config(api_key, hosts):
    """Render minimal Teep TOML with JSON-escaped basic strings (valid TOML for 0x21..0x7e)."""
    validate_api_key(api_key)
    if not hosts:
        raise ValueError('Teep allowed_hosts must not be empty')
    rendered_hosts = ', '.join(json.dumps(host) for host in hosts)
    return f'api_key = {json.dumps(api_key)}\nallowed_hosts = [{rendered_hosts}]\n'


def write_teep_config(target_dir, api_key, hosts):
    """Atomically write teep.toml (0600, UID/GID 10002) into the derived teep-auth volume."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    os.chown(target_dir, TEEP_UID, TEEP_GID)
    target_dir.chmod(0o700)
    content = render_teep_config(api_key, hosts).encode('utf-8')
    target = target_dir / 'teep.toml'
    with tempfile.NamedTemporaryFile(dir=target_dir, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            os.fchmod(stream.fileno(), 0o600)
            os.fchown(stream.fileno(), TEEP_UID, TEEP_GID)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
