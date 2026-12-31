# Reproducible remote-embeddings build of dyiapanis/bibliotheque pinned to
# c181e05ea8a18f6642355c5ffcc779161108aad5 with narrow build-time patches and
# the pinned anymd binary for PDF extraction.

FROM ghcr.io/sylphxai/anymd:8.5.19@sha256:9928810850b66b417af6e5f835a20db9adcfdaf6cc618c962c842085e656b523 AS anymd

FROM python:3.12-slim-bookworm

ARG BIBLIOTHEQUE_REPO=https://github.com/dyiapanis/bibliotheque.git
ARG BIBLIOTHEQUE_COMMIT=c181e05ea8a18f6642355c5ffcc779161108aad5

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates git tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

COPY --from=anymd /usr/local/bin/anymd /usr/local/bin/anymd

RUN set -eu; \
    git clone --filter=blob:none "${BIBLIOTHEQUE_REPO}" /opt/bibliotheque; \
    git -C /opt/bibliotheque checkout --detach "${BIBLIOTHEQUE_COMMIT}"; \
    test "$(git -C /opt/bibliotheque rev-parse HEAD)" = "${BIBLIOTHEQUE_COMMIT}"; \
    rm -rf /opt/bibliotheque/.git

ARG BIBLIOTHEQUE_REMOTE_EMBEDDINGS=1
ENV HF_HOME=/opt/bibliotheque/model-cache

RUN set -eu; \
    if [ "${BIBLIOTHEQUE_REMOTE_EMBEDDINGS}" = "1" ]; then \
      pip install --no-cache-dir numpy pypdf "firecrawl-anydoc>=0.2.4,<0.3" sqlite-vec; \
    else \
      pip install --no-cache-dir -r /opt/bibliotheque/requirements.txt sqlite-vec; \
      python3 /opt/bibliotheque/scripts/fetch_model.py; \
      python3 -c 'import os, sys; sys.path.insert(0, "/opt/bibliotheque"); from core import engine; d = os.path.join(engine._snapshot_dir(), "onnx"); [os.replace(os.path.realpath(p), p) for fn in os.listdir(d) if os.path.islink(p := os.path.join(d, fn))]; assert not engine._external_escapes(d)'; \
      chmod -R a+rX /opt/bibliotheque/model-cache; \
    fi; \
    groupadd -g 10006 bibliotheque; \
    useradd -u 10006 -g 10006 -M -d /var/lib/bibliotheque -s /usr/sbin/nologin bibliotheque; \
    install -d -o 10006 -g 10006 -m 0750 /var/lib/bibliotheque

COPY --chmod=0755 entrypoint.py /usr/local/bin/bibliotheque-entrypoint
COPY patches /tmp/patches

RUN set -eu; \
    cd /opt/bibliotheque; \
    for p in \
      0001-remote-embeddings.patch \
      0002-anymd-pdf-extractor.patch \
      0003-path-prefix-filter-and-readonly.patch \
      0004-sqlite-vec-option.patch \
      0005-mcp-reindex-trigger.patch \
      0006-move-reuse.patch; do \
      test -f "/tmp/patches/${p}" || exit 1; \
      git apply --check "/tmp/patches/${p}" || exit 1; \
      git apply "/tmp/patches/${p}" || exit 1; \
    done; \
    rm -rf /tmp/patches; \
    apt-get purge -y --auto-remove git; \
    rm -rf /var/lib/apt/lists/*

WORKDIR /opt/bibliotheque
USER 10006:10006

ENTRYPOINT ["python3", "/usr/local/bin/bibliotheque-entrypoint"]
