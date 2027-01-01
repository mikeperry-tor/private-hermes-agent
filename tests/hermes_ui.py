#!/usr/bin/env python3
"""Focused native renderer qualification in the disposable derived build stage."""
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from deployment import engine_command  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'private-hermes-webapp-build:qualification'
# The runtime image omits this file, imported by an upstream TypeScript test.
# Copied verbatim from source 750c82d8c6ea29fe0d431cd71d4baef86692eb64 (v1.0.2):
# tests/fixtures/session-resume-active-turn.json. Not used by runtime services.
FIXTURE = ROOT / 'tests/fixtures/session-resume-active-turn.json'
WORKSPACE = '/opt/hermes/.build/webapp-workspace/apps/desktop'


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    run(*engine_command(), 'build', '--target', 'webapp-build', '-f', 'components/hermes/Dockerfile', '-t', IMAGE, '.')
    # The full native TypeScript tree exhausted Node's default 2 GiB heap on
    # this target. This compiler-only setting does not limit runtime containers.
    # Link schemas and worker-slot declarations already in /opt/hermes, and
    # exclude wing.test.tsx whose target app (apps/bootstrap-installer) is
    # omitted from the official upstream container image.
    run(*engine_command(), 'run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
        '--mount', f'type=bind,source={FIXTURE},target=/run/public-fixture.json,readonly',
        '--entrypoint', '/bin/sh', '--workdir', WORKSPACE, IMAGE, '-c',
        'mkdir -p ../../tests/fixtures ../../hermes_cli/observability ../../scripts && '
        'cp /run/public-fixture.json ../../tests/fixtures/session-resume-active-turn.json && '
        'ln -sfn /opt/hermes/hermes_cli/observability/schemas ../../hermes_cli/observability/schemas && '
        'ln -sfn /opt/hermes/scripts/vitest-worker-slots.mjs ../../scripts/vitest-worker-slots.mjs && '
        'ln -sfn /opt/hermes/scripts/vitest-worker-slots.d.mts ../../scripts/vitest-worker-slots.d.mts && '
        'printf \'{"extends":"./tsconfig.json","exclude":["e2e","electron","playwright.config.ts","src/components/chat/wing.test.tsx"]}\\n\' > tsconfig.qualification.json && '
        'exec node --max-old-space-size=4096 node_modules/typescript/bin/tsc -p tsconfig.qualification.json --noEmit')
    run(*engine_command(), 'run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
        '--mount', f'type=bind,source={FIXTURE},target=/run/public-fixture.json,readonly',
        '--entrypoint', '/bin/sh', '--workdir', WORKSPACE, IMAGE, '-c',
        'mkdir -p ../../tests/fixtures ../../scripts && '
        'cp /run/public-fixture.json ../../tests/fixtures/session-resume-active-turn.json && '
        'ln -sfn /opt/hermes/scripts/vitest-worker-slots.mjs ../../scripts/vitest-worker-slots.mjs && '
        'for test_file in "$@"; do test -f "$test_file" || { echo "Missing renderer test: $test_file" >&2; exit 1; }; done && '
        'exec node node_modules/vitest/vitest.mjs run --project ui --project ui-node "$@"', 'vitest',
        'src/lib/private-link-previews.test.ts',
        'src/lib/private-image-download.test.ts', 'src/lib/browser-image-copy.test.ts',
        'src/lib/browser-desktop-bridge-ownership-download.test.ts',
        'src/lib/browser-session-workspace-files.test.tsx',
        'src/plugins/hermes-bots/screen-pane-status-events.test.tsx',
        'src/plugins/hermes-bots/screen-portal-status-request.test.tsx',
        'src/lib/browser-terminal.test.ts', 'src/lib/browser-desktop-bridge-saved-connections.test.ts',
        'src/app/right-sidebar/terminal/terminals.test.ts',
        'src/app/right-sidebar/terminal/terminal-ownership.test.ts',
        'src/app/right-sidebar/terminal/use-terminal-session.test.tsx',
        'src/app/session/hooks/use-message-stream/gateway-event/server-requests.test.ts',
        'src/store/gateway.test.ts',
        'src/hooks/use-media-image.test.tsx', 'src/lib/media.remote.test.ts',
        'src/app/chat/right-rail/preview-pane.test.tsx',
        'src/app/chat/right-rail/preview-file-readonly.test.tsx',
        'src/api/skill-catalog.test.ts',
        'src/app/capabilities/catalog/catalog-data.test.ts',
        'src/app/capabilities/catalog/catalog-download.test.ts',
        'src/app/capabilities/catalog/catalog-idle-prefetch.test.ts',
        'src/app/capabilities/catalog/private-catalog.test.ts',
        'src/app/capabilities/catalog/private-provider-catalog.test.tsx',
        'src/app/capabilities/catalog/provider-catalog.slim.test.tsx',
        'src/app/capabilities/catalog/skill-catalog.providers.test.tsx',
        'src/app/capabilities/catalog/skill-catalog.provider-regressions.test.tsx',
        'src/app/settings/private-voice-settings.test.tsx',
        'src/lib/private-voice.test.ts', 'src/lib/voice-live.routing.test.ts',
        'src/app/redesign/status-roles.test.ts',
        'src/components/assistant-ui/tool/fallback.test.ts')
    print('PASS: full renderer TypeScript check and focused media, preview, and terminal tests')


if __name__ == '__main__':
    main()
