"""Run Linux ACL preparation with access limited to the shared directories."""
import json
import os
import subprocess
import sys

from deployment import ROOT, check_bind_sources, engine, engine_command
from project_mounts import mount_override, nonrecursive_bind


def enabled():
    if sys.platform != 'linux':
        return False
    if engine() == 'podman':
        return True
    info = json.loads(subprocess.check_output(['docker', 'info', '--format', '{{json .}}'], text=True))
    return info['OperatingSystem'] != 'Docker Desktop' and not any(
        option.startswith(('name=rootless', 'name=userns')) for option in info['SecurityOptions'] or ())


def prepare(command, image, workspace, shares):
    operator = os.getuid()
    if engine() == 'podman':
        # The default rootless namespace maps container root to the host operator.
        uid_map = subprocess.check_output([*engine_command(), 'unshare', 'cat', '/proc/self/uid_map'], text=True)
        ranges = [tuple(map(int, row.split())) for row in uid_map.splitlines()]
        if (0, operator, 1) not in ranges or not any(start <= 10000 < start + count for start, _, count in ranges):
            raise RuntimeError('Shared permissions require the default rootless Podman UID mapping.')
        operator = 0
    umask = os.umask(0)
    os.umask(umask)
    if workspace.resolve(strict=True) != workspace:
        raise ValueError(f'{workspace}: the workspace path must not contain symlinks')
    info = workspace.lstat()
    sources = {workspace: (info.st_dev, info.st_ino), **shares}
    arguments = [str(operator), str(umask)]
    volumes = []
    for index, (path, (device, inode)) in enumerate(sources.items()):
        arguments.append(f'{device}:{inode}:{path}'.replace('$', '$$'))
        volumes.append(nonrecursive_bind(path, f'/shares/{index}'))
    script = ROOT / 'components/provisioning/shared_permissions.py'
    volumes.append({**nonrecursive_bind(script, '/prepare.py'), 'read_only': True})
    service = {
        'image': image, 'network_mode': 'none', 'read_only': True, 'user': '0:0',
        'cap_drop': ['ALL'], 'cap_add': ['DAC_OVERRIDE', 'FOWNER', 'FSETID'],
        'security_opt': ['no-new-privileges:true'], 'entrypoint': ['python3', '/prepare.py'],
        'command': arguments, 'volumes': volumes,
    }
    if engine() == 'podman':
        service['userns_mode'] = 'host'
    with mount_override({'services': {'shared-permissions': service}}, ROOT) as path:
        launch = [*command, '-f', str(path)]
        action = ['run', '--rm', '--no-deps', '-T', 'shared-permissions']
        check_bind_sources(launch, action)
        result = subprocess.run([*launch, *action], cwd=ROOT)
        if result.returncode:
            raise RuntimeError('Shared filesystem permission setup failed. Correct the reported error and run make up.')
