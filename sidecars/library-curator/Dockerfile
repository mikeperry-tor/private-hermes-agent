# Stdlib-only HTTP MCP sidecar for agent library curation.
FROM python:3.12-slim-bookworm

RUN set -eu; \
    groupadd -g 10000 curator; \
    useradd -u 10000 -g 10000 -M -d /tmp -s /usr/sbin/nologin curator; \
    install -d -o 0 -g 0 -m 0755 /opt/library-curator

COPY --chown=0:0 --chmod=0644 curator_mcp.py /opt/library-curator/curator_mcp.py

WORKDIR /opt/library-curator
USER 10000:10000

ENTRYPOINT ["python3", "/opt/library-curator/curator_mcp.py"]
