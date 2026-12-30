"""Strict deployment settings shared by the host workflow and config renderer."""
from dataclasses import dataclass
import ipaddress
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'network'))
from addressing import (Addresses, DEFAULT_NETWORK_PREFIX, DEFAULT_PROJECT_NAME,
                        validate_network_prefix, validate_project_name)


def boolean(value, name):
    if value not in ('true', 'false'):
        raise ValueError(f'{name} must be exactly true or false')
    return value == 'true'


def port(value, name):
    if not re.fullmatch(r'[0-9]+', value) or not 1 <= int(value) <= 65535:
        raise ValueError(f'{name} must be an integer port from 1 to 65535')
    return int(value)


@dataclass(frozen=True)
class Settings:
    onion: bool
    funnel: bool
    bind: str
    port: int
    username: str
    funnel_host: str
    funnel_port: int
    node: str
    external_content: str
    teep: bool
    executor_bind_mounts: str = ''
    project_name: str = DEFAULT_PROJECT_NAME
    network_prefix: str = DEFAULT_NETWORK_PREFIX

    @classmethod
    def read(cls, values):
        project_name = validate_project_name(values.get('project_name', DEFAULT_PROJECT_NAME))
        network_prefix = validate_network_prefix(values.get('network_prefix', DEFAULT_NETWORK_PREFIX))
        if values.get('terminal_environment', 'code') not in ('code', 'agent'):
            raise ValueError('WEBAPP_TERMINAL_ENVIRONMENT must be code or agent')
        external_content = values['external_content']
        if external_content not in ('tor_proxied', 'ask', 'off', 'browser_native'):
            raise ValueError('WEBAPP_EXTERNAL_CONTENT must be tor_proxied, ask, off or browser_native')
        funnel = boolean(values['funnel_enabled'], 'TAILSCALE_FUNNEL_ENABLED')
        onion = boolean(values['onion_enabled'], 'TOR_ONION_ENABLED')
        bind = values['webapp_bind']
        try:
            bind_address = ipaddress.IPv4Address(bind)
        except ValueError:
            raise ValueError('WEBAPP_BIND must be an IPv4 loopback address') from None
        if not bind_address.is_loopback:
            raise ValueError('WEBAPP_BIND must be an IPv4 loopback address')
        local_port = port(values['webapp_port'], 'WEBAPP_PORT')
        if onion and local_port == 8080:
            raise ValueError('WEBAPP_PORT must not be 8080 when onion ingress is enabled')
        username = values['webapp_username']
        if not re.fullmatch(r'[A-Za-z0-9_.@-]+', username):
            raise ValueError('WEBAPP_USERNAME must contain only letters, digits, _, ., @ or -')
        node = values['tailscale_hostname']
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', node):
            raise ValueError('TAILSCALE_HOSTNAME must be a lowercase DNS label')
        host = values['funnel_host']
        if host and (len(host) > 253 or not host.endswith('.ts.net') or
                     any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                         for label in host.split('.'))):
            raise ValueError('TAILSCALE_FUNNEL_HOST must be one exact lowercase .ts.net hostname')
        if funnel and not host:
            raise ValueError('TAILSCALE_FUNNEL_HOST is required when Funnel is enabled')
        if funnel and local_port == 8443:
            raise ValueError('WEBAPP_PORT must not be 8443 when Funnel is enabled: the Funnel frontend uses 8443')
        public_port = port(values['funnel_port'], 'TAILSCALE_FUNNEL_PORT')
        if public_port not in (443, 8443, 10000):
            raise ValueError('TAILSCALE_FUNNEL_PORT must be 443, 8443 or 10000')
        teep = boolean(values.get('teep_enabled', 'true'), 'TEEP_ENABLED')
        return cls(onion, funnel, bind, local_port, username, host, public_port, node, external_content,
                   teep, values.get('code_executor_bind_mounts', ''), project_name, network_prefix)


def authorities(host, port_number, default_port):
    result = [f'{host}:{port_number}']
    if port_number == default_port:
        result.append(host)
    return result


def proxy_config(settings, loopback_forwarder=False, onion_host=''):
    """Render HAProxy's configuration.

    Docker delivers published connections on the publication interface.
    Rootless Podman's port forwarder runs inside the proxy namespace and
    connects over loopback to one of the proxy's addresses, so with
    loopback_forwarder the local frontend listens on all proxy addresses and
    the proxy firewall admits new loopback connections only.
    """
    addresses = Addresses(settings.network_prefix)
    local_hosts = sorted({authority for host in ('localhost', settings.bind)
                          for authority in authorities(host, settings.port, 80)})
    forwarder = 'loopback' if loopback_forwarder else 'interface'
    text = (f'# WEBAPP_EXTERNAL_CONTENT={settings.external_content}\n'
            f'# PORT_FORWARDER={forwarder}\n'
            f'# TOR_ONION_ENABLED={str(settings.onion).lower()}\n'
            f'# NETWORK_PREFIX={addresses.prefix}\n') + f'''global
    log stdout format raw local0 notice

defaults
    mode http
    timeout connect 10s
    timeout client 0
    timeout server 0
    timeout tunnel 0

backend hermes
    # Add a second policy: browsers intersect it with Hermes's own CSP, so its
    # script/connect restrictions remain intact while third-party fonts stop.
    http-response add-header Content-Security-Policy "font-src 'self' data:; style-src 'self' 'unsafe-inline'"
    server agent {addresses.agent_webapp_backend}:9120
'''
    def frontend(name, listen, hosts, scheme, peer=None):
        source_rule = f"    http-request deny deny_status 403 unless {{ src {peer} }}\n" if peer else ""
        return f'''
frontend {name}
    bind {listen}
{source_rule}
    http-request deny deny_status 400 unless {{ req.hdr_cnt(host) eq 1 }}
    acl allowed_host req.hdr(host),lower -m str {' '.join(hosts)}
    http-request deny deny_status 421 unless allowed_host
    http-request del-header Forwarded
    http-request del-header x-forwarded- -m beg
    http-request set-header X-Private-Hermes-Content-Mode {settings.external_content}
    http-request set-header X-Forwarded-Proto {scheme}
    http-request set-header X-Forwarded-For %[src]
    default_backend hermes
'''
    listen = f':{settings.port}' if loopback_forwarder else f'${{PRIVATE_HERMES_EDGE_IP}}:{settings.port}'
    text += frontend('localhost', listen, local_hosts, 'http')
    if settings.funnel:
        text += frontend('funnel', f'{addresses.proxy_funnel_link}:8443',
                         authorities(settings.funnel_host, settings.funnel_port, 443), 'https',
                         addresses.tailscale_funnel_link)
    if settings.onion:
        if not re.fullmatch(r'[a-z2-7]{56}\.onion', onion_host):
            raise ValueError('One saved v3 onion hostname is required for onion ingress')
        text += frontend('onion', f'{addresses.proxy_onion_ingress}:8080', authorities(onion_host, 80, 80),
                         'http', addresses.tor_onion_ingress)
    return text
