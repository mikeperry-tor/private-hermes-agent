# Official v1.1.1, source 4f19896848cf7d09d934ec99c12f1c2e6c7de6ec.
FROM nousresearch/hermes-agent@sha256:ddd4943cdf27b97202d3d045490bc4413cddfffd7d91ba7b04f06964b977ec6f AS upstream

FROM upstream AS webapp-build
COPY components/hermes/verify-build.mjs /tmp/verify-build.mjs
RUN node /tmp/verify-build.mjs
# Upstream's runtime omits pnpm. Use its own hash-verified PM pin, only in
# this disposable frontend stage, matching the upstream frontend build.
RUN python3 -c 'from pathlib import Path; from pm import ensure, installed_package; ensure("pnpm", explicit=True); Path("/usr/local/bin/pnpm").symlink_to(installed_package("pnpm").binary)'
RUN node apps/desktop/scripts/build-webapp.mjs --deps-only
COPY components/hermes/ui/private-content.tsx /opt/hermes/apps/desktop/src/components/ui/private-content.tsx
COPY components/hermes/patches/ /tmp/private-hermes-patches/
RUN set -e; for patch in /tmp/private-hermes-patches/*.patch; do git apply "$patch"; done
# The inherited output is an overlay lower-layer directory; replacing it by
# rename fails EXDEV. Remove only this disposable build output before compiling.
RUN rm -rf apps/desktop/dist-webapp && \
    node apps/desktop/scripts/build-webapp.mjs --no-install
# Replace the upstream layer's TUI workspace links before pnpm installs them.
RUN rm -rf node_modules ui-tui/node_modules ui-tui/packages/*/node_modules apps/shared/node_modules && \
    pnpm install --frozen-lockfile --filter hermes-tui... && \
    node scripts/build/tui.mjs --source /opt/hermes --out /tmp/private-hermes-tui && \
    rm -rf /opt/hermes/hermes_cli/tui_dist && \
    cp -a /tmp/private-hermes-tui/dist /opt/hermes/hermes_cli/tui_dist && \
    cp /tmp/private-hermes-tui/package.json /opt/hermes/hermes_cli/tui_dist/package.json

FROM upstream
# COPY overlays inherited directories. Remove the old output so obsolete chunks
# cannot survive alongside the qualified rebuilt frontend.
RUN rm -rf /opt/hermes/apps/desktop/dist-webapp /opt/hermes/ui-tui/dist /opt/hermes/hermes_cli/tui_dist
COPY --from=webapp-build /opt/hermes/hermes_bootstrap.py /opt/hermes/hermes_bootstrap.py
COPY --from=webapp-build /opt/hermes/hermes_cli/ /opt/hermes/hermes_cli/
COPY --from=webapp-build /opt/hermes/docker/entrypoint-dispatch.sh /opt/hermes/docker/entrypoint-dispatch.sh
COPY --from=webapp-build /opt/hermes/agent/ /opt/hermes/agent/
COPY --from=webapp-build /opt/hermes/approval/ /opt/hermes/approval/
COPY --from=webapp-build /opt/hermes/bots/ /opt/hermes/bots/
COPY --from=webapp-build /opt/hermes/browser/ /opt/hermes/browser/
COPY --from=webapp-build /opt/hermes/cron/ /opt/hermes/cron/
COPY --from=webapp-build /opt/hermes/gateway/ /opt/hermes/gateway/
COPY --from=webapp-build /opt/hermes/persistence/ /opt/hermes/persistence/
COPY --from=webapp-build /opt/hermes/pm/recovery.py /opt/hermes/pm/recovery.py
COPY --from=webapp-build /opt/hermes/plugins/computer_use/ /opt/hermes/plugins/computer_use/
COPY --from=webapp-build /opt/hermes/plugins/kanban/ /opt/hermes/plugins/kanban/
COPY --from=webapp-build /opt/hermes/plugins/platforms/google_chat/ /opt/hermes/plugins/platforms/google_chat/
COPY --from=webapp-build /opt/hermes/plugins/platforms/mattermost/ /opt/hermes/plugins/platforms/mattermost/
COPY --from=webapp-build /opt/hermes/plugins/platforms/matrix/ /opt/hermes/plugins/platforms/matrix/
COPY --from=webapp-build /opt/hermes/plugins/platforms/signal/ /opt/hermes/plugins/platforms/signal/
COPY --from=webapp-build /opt/hermes/plugins/platforms/simplex/ /opt/hermes/plugins/platforms/simplex/
COPY --from=webapp-build /opt/hermes/plugins/platforms/slack/ /opt/hermes/plugins/platforms/slack/
COPY --from=webapp-build /opt/hermes/plugins/web/ /opt/hermes/plugins/web/
COPY --from=webapp-build /opt/hermes/session_rules/ /opt/hermes/session_rules/
COPY --from=webapp-build /opt/hermes/skills/ /opt/hermes/skills/
COPY --from=webapp-build /opt/hermes/speech/ /opt/hermes/speech/
COPY --from=webapp-build /opt/hermes/terminal_backends/ /opt/hermes/terminal_backends/
COPY --from=webapp-build /opt/hermes/tools/ /opt/hermes/tools/
COPY --from=webapp-build /opt/hermes/tui_gateway/ /opt/hermes/tui_gateway/
COPY --from=webapp-build /opt/hermes/cli.py /opt/hermes/model_tools.py /opt/hermes/run_agent.py /opt/hermes/toolsets.py /opt/hermes/
COPY --from=webapp-build /opt/hermes/apps/desktop/dist-webapp/ /opt/hermes/apps/desktop/dist-webapp/
COPY --from=webapp-build /tmp/private-hermes-tui/dist/ /opt/hermes/ui-tui/dist/
COPY --chown=0:0 --chmod=0644 components/network/addressing.py /opt/hermes/hermes_cli/private_addressing.py
COPY --chown=0:0 --chmod=0644 components/hermes/managed_policy.py /opt/hermes/docker/private-managed-policy.py
COPY --chown=0:0 --chmod=0644 components/hermes/external_content.py /opt/hermes/hermes_cli/private_external_content.py
COPY --chown=0:0 --chmod=0644 components/hermes/public_images.py /opt/hermes/hermes_cli/private_public_images.py
COPY --chown=0:0 --chmod=0644 components/hermes/browser_policy.py /opt/hermes/hermes_cli/private_browser_policy.py
COPY --chown=0:0 --chmod=0644 components/hermes/ssh-client.conf /etc/ssh/private-hermes-ssh.conf
COPY --chown=0:0 components/hermes/skills/ /opt/hermes/skills/
RUN chmod -R a+rX,go-w /opt/hermes/skills
# Keep the user-writable profile wrapper directory last so root s6, cont-init
# and wrapper command lookup cannot execute profile content. Unique profile
# wrapper names still resolve for the unprivileged application.
ENV PATH=/opt/hermes/bin:/opt/hermes/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/data/.local/bin
ENV HERMES_MANAGED_DIR=/etc/hermes
ENV HERMES_WEBAPP_DIST=/opt/hermes/apps/desktop/dist-webapp
