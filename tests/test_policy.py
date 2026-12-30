"""Reject grants that could accidentally turn MCP access into host/VM access."""
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('policy', Path(__file__).parents[1] / 'components/network/network.py')
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class MCPPolicyTests(unittest.TestCase):
    def grants(self, value):
        with patch.dict(os.environ, NETWORK_PREFIX=''), patch.object(Path, 'read_text', return_value=json.dumps(value)):
            return policy.mcp_grants()

    def sidecar_grants(self, value, prefix=''):
        with patch.dict(os.environ, NETWORK_PREFIX=prefix), patch.object(Path, 'read_text', return_value=json.dumps(value)):
            return policy.sidecar_mcp_grants()

    def test_no_grants_by_default(self):
        self.assertEqual(self.grants([]), [])
        self.assertEqual(self.sidecar_grants([]), [])

    def test_exact_selected_service_is_accepted(self):
        self.assertEqual(len(self.grants([{'ip': '10.203.84.10', 'port': 8000}])), 1)

    def test_sidecar_input_grants_match_only_sidecar_address_and_deduplicate_ports(self):
        entries = [
            {'ip': '10.203.84.10', 'port': 8000},
            {'ip': '10.203.84.3', 'port': 3002},
            {'ip': '10.203.84.3', 'port': 3002},
            {'ip': '10.203.84.3', 'port': 3003},
        ]
        self.assertEqual(self.sidecar_grants(entries), [
            '-A INPUT -s 10.203.84.2/32 -d 10.203.84.3/32 -p tcp --dport 3002 -j ACCEPT',
            '-A INPUT -s 10.203.84.2/32 -d 10.203.84.3/32 -p tcp --dport 3003 -j ACCEPT',
        ])
        self.assertEqual(
            self.sidecar_grants([{'ip': '10.205.84.3', 'port': 3002}], prefix='10.205'),
            ['-A INPUT -s 10.205.84.2/32 -d 10.205.84.3/32 -p tcp --dport 3002 -j ACCEPT'],
        )

    def test_host_vm_router_and_reserved_addresses_are_rejected(self):
        for address in ('172.17.0.1', '192.168.65.254', '127.0.0.1', '169.254.169.254',
                        '10.203.80.3', '10.203.84.0', '10.203.84.1', '10.203.84.2',
                        '10.203.84.255', '::1', 'example.com', '10.203.84.10/24', 'sk-secret-mcp-ip-token'):
            with self.subTest(address=address), self.assertRaises(ValueError) as ctx:
                self.grants([{'ip': address, 'port': 8000}])
            if 'secret' in address:
                self.assertNotIn(address, str(ctx.exception))
                self.assertIsNone(ctx.exception.__cause__)

    def test_ambiguous_or_broad_grants_are_rejected(self):
        for value in ({}, ['10.203.84.10'], [{'ip': '10.203.84.10'}],
                      [{'ip': '10.203.84.10', 'port': 8000, 'allow_all': True}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.grants(value)
        for port in (True, 0, -1, 65536, '8000', '*', [8000, 8001]):
            with self.subTest(port=port), self.assertRaises(ValueError):
                self.grants([{'ip': '10.203.84.10', 'port': port}])


class LocalIntegrationPolicyTests(unittest.TestCase):
    def test_optional_forwarding_write_failure_requires_confirmed_closed_state(self):
        sysctl = Mock()
        sysctl.write_text.side_effect = PermissionError(13, 'Permission denied')
        with patch.object(policy, 'IP_FORWARD', sysctl):
            sysctl.read_text.return_value = '0\n'
            self.assertIn('Local grants closed', policy.enable_local_forwarding())
            sysctl.read_text.return_value = '1\n'
            with self.assertRaises(PermissionError):
                policy.enable_local_forwarding()
            sysctl.read_text.side_effect = OSError('readback unavailable')
            with self.assertRaisesRegex(OSError, 'readback unavailable'):
                policy.enable_local_forwarding()

    def test_exact_host_ports_and_literal_lan_endpoints(self):
        self.assertEqual(policy.grants({}), ([], []))
        self.assertEqual(policy.sidecar_grants({}), ([], []))
        self.assertEqual(policy.grants({
            'HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS': '11434, 443, 443',
            'HERMES_INTEGRATIONS_LAN_ENDPOINTS': '192.168.1.10:8000, 10.8.9.10:443',
        }), ([443, 11434], [('10.8.9.10', 443), ('192.168.1.10', 8000)]))
        self.assertEqual(policy.sidecar_grants({
            'SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS': '8081, 8337, 8081',
            'SIDECAR_INTEGRATIONS_LAN_ENDPOINTS': '192.168.1.20:8080, 10.8.9.20:443',
        }), ([8081, 8337], [('10.8.9.20', 443), ('192.168.1.20', 8080)]))

    def test_invalid_and_reserved_targets_are_rejected(self):
        for value in ('', 'all', '0', '65536', '80-90', '80,', 'none,443'):
            with self.subTest(role='agent', value=value), self.assertRaises(ValueError):
                policy.grants({'HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS': value})
            with self.subTest(role='sidecar', value=value), self.assertRaises(ValueError):
                policy.sidecar_grants({'SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS': value})
        for value in ('lan.example:80', '192.168.1.0/24:80', '169.254.169.254:80', '[::1]:80',
                      '100.64.0.1:80', '10.203.87.10:443', '10.203.89.2:80', '10.203.90.3:80',
                      '10.203.91.2:80', '10.203.92.2:80', '10.204.81.2:80', '10.204.82.2:80', '192.168.1.2:8000/udp'):
            with self.subTest(role='agent', value=value), self.assertRaises(ValueError):
                policy.grants({'HERMES_INTEGRATIONS_LAN_ENDPOINTS': value})
            with self.subTest(role='sidecar', value=value), self.assertRaises(ValueError):
                policy.sidecar_grants({'SIDECAR_INTEGRATIONS_LAN_ENDPOINTS': value})

    def test_local_forwarding_binds_rules_to_the_selected_gre_interface(self):
        raw, nat, forwarding = policy.local_forwarding(
            '10.204.82.2', 'eth0',
            [('198.18.255.254', '192.168.65.254', 8081)], '10.203.88.2',
            iface='client-2',
        )
        self.assertEqual(raw, ['-A PREROUTING -i client-2 -s 10.204.82.2/32 -p tcp -d 198.18.255.254/32 --dport 8081 -j ACCEPT'])
        self.assertTrue(any('-i client-2 -s 10.204.82.2/32' in rule and '--to-destination 192.168.65.254' in rule for rule in nat))
        self.assertTrue(any('-i client-2 -s 10.204.82.2/32' in rule and '-o eth0' in rule for rule in forwarding))
        self.assertTrue(any('-o client-2' in rule and '-d 10.204.82.2/32' in rule for rule in forwarding))
        self.assertFalse(any('client-0' in rule for rule in (*raw, *nat, *forwarding)))


if __name__ == '__main__':
    unittest.main()
