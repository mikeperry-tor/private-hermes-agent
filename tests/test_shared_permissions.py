import importlib.util
import os
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'components/provisioning/{name}.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


permissions = module('shared_permissions')
storage = module('storage')


class SharedPermissionsTests(unittest.TestCase):
    def test_add_grant_preserves_other_effective_rights(self):
        acl = permissions.base_acl(0o774)
        group = (permissions.NAMED_GROUP, 2000)
        existing_user = (permissions.USER, 2001)
        mask = (permissions.MASK, permissions.UNDEFINED)
        acl.update({group: 7, existing_user: 6, mask: 5})

        encoded = permissions.add_users(acl, {10000})
        updated = {(tag, identity): mode for tag, mode, identity in permissions.ENTRY.iter_unpack(encoded[4:])}
        self.assertEqual(updated[mask], 7)
        self.assertEqual(updated[group] & updated[mask], 5)
        self.assertEqual(updated[existing_user] & updated[mask], 4)
        self.assertEqual(updated[permissions.GROUP, permissions.UNDEFINED], 5)
        self.assertEqual(updated[permissions.USER, 10000], 7)
        self.assertIsNone(permissions.add_users(updated, {10000}))

    def test_unmapped_identity_is_not_rewritten(self):
        acl = permissions.base_acl(0o644)
        acl[permissions.USER, permissions.UNDEFINED] = 6
        with self.assertRaisesRegex(ValueError, 'outside the engine user namespace'):
            permissions.add_users(acl, {10000})

    def test_new_named_user_cannot_override_broader_group_access(self):
        acl = permissions.base_acl(0o460)
        self.assertIsNone(permissions.add_users(acl, {10000}))

    def test_storage_leaves_workspace_mode_to_acl_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder) / 'data'
            paths = (storage.WORKSPACE,)
            previous = os.umask(0o027)
            try:
                storage.initialize(parent, paths=paths, host_workspace=True)
            finally:
                os.umask(previous)
            workspace = parent / storage.WORKSPACE
            self.assertEqual(workspace.stat().st_uid, os.getuid())
            self.assertEqual(workspace.stat().st_mode & 0o777, 0o750)
            workspace.chmod(0o711)
            owner = workspace.stat().st_uid
            storage.initialize(parent, ownership=True, paths=paths, host_workspace=True)
            self.assertEqual(workspace.stat().st_uid, owner)
            self.assertEqual(workspace.stat().st_mode & 0o777, 0o711)


if __name__ == '__main__':
    unittest.main()
