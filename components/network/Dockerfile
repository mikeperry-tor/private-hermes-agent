FROM dockurr/tor:0.4.9.18@sha256:71fee4a190be2506c81c43c756b1dadc4c8c33c02966685486532b37c6c23c16
RUN apk add --no-cache python3 iptables iproute2 util-linux
COPY components/network/addressing.py components/network/network.py components/network/integrations.py components/network/tor-health.py components/network/onion.py /opt/
ENTRYPOINT ["python3", "/opt/network.py"]
