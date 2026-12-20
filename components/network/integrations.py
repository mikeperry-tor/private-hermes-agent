"""Exact IPv4 TCP exceptions shared by the agent, sidecars, and their trusted gateway."""
import ipaddress
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from addressing import HOST_ALIAS, network_prefix, reserved_subnets

HOST_PORTS = 'HERMES_INTEGRATIONS_ALLOWED_HOST_PORTS'
LAN_ENDPOINTS = 'HERMES_INTEGRATIONS_LAN_ENDPOINTS'
SIDECAR_HOST_PORTS = 'SIDECAR_INTEGRATIONS_ALLOWED_HOST_PORTS'
SIDECAR_LAN_ENDPOINTS = 'SIDECAR_INTEGRATIONS_LAN_ENDPOINTS'
RFC1918 = tuple(map(ipaddress.IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def entries(environment, name):
    value = environment.get(name, 'none').strip()
    return [] if value == 'none' else [entry.strip() for entry in value.split(',')]


def port(value, name):
    if not re.fullmatch(r'[0-9]{1,5}', value) or not 1 <= int(value) <= 65535:
        raise ValueError(f'{name} must contain exact numeric TCP ports from 1 to 65535, or none')
    return int(value)


def grants(environment, connected=(), *, host_var=HOST_PORTS, lan_var=LAN_ENDPOINTS):
    host = sorted({port(value, host_var) for value in entries(environment, host_var)})
    excluded = (*reserved_subnets(network_prefix(environment)), *map(ipaddress.IPv4Network, connected))
    lan = set()
    for entry in entries(environment, lan_var):
        address, _, number = entry.partition(':')
        try:
            address = ipaddress.IPv4Address(address)
        except ValueError:
            raise ValueError(f'{lan_var} must contain literal RFC1918 IPv4 address:port pairs, or none') from None
        if not any(address in network for network in RFC1918) or any(address in network for network in excluded):
            raise ValueError(f'{lan_var} targets must be RFC1918 addresses outside container networks')
        lan.add((str(address), port(number, lan_var)))
    return host, sorted(lan)


def sidecar_grants(environment, connected=()):
    return grants(environment, connected, host_var=SIDECAR_HOST_PORTS, lan_var=SIDECAR_LAN_ENDPOINTS)
