"""Shared Playwright readiness waits for Hermes WebApp chat and Portal shells."""
import time


def watch_gateway_ready(page):
    """Attach a WebSocket listener before navigation so gateway.ready frames are never missed."""
    frames = []
    def on_ws(ws):
        if '/api/ws' in ws.url:
            ws.on('framereceived', lambda frame: frames.append(frame))
    page.on('websocket', on_ws)
    return frames


def wait_for_gateway_ready(page, frames, timeout_ms=30000):
    """Wait until the gateway WebSocket delivers gateway.ready."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        if any('gateway.ready' in str(frame) for frame in frames):
            return
        page.wait_for_timeout(150)
    raise TimeoutError('Timed out waiting for gateway.ready over WebSocket')


def _read_shell_state(page):
    return page.evaluate("""() => {
        const root = document.documentElement;
        const splashAttr = root.hasAttribute('data-discovery-splash');
        const splashLayer = document.querySelector('[data-slot="discovery-splash-layer"]');
        const routeCovered = root.hasAttribute('data-route-covered')
            || Boolean(document.querySelector('[data-route-covered]'));
        const overlay = document.querySelector('[data-glass-opaque][class*="z-(--z-connecting)"]');
        const overlayBlocking = Boolean(overlay && getComputedStyle(overlay).pointerEvents !== 'none');
        const skipBtn = [...document.querySelectorAll('button')].some(
            b => b.textContent && b.textContent.trim() === 'Continue without setup'
        );
        const composer = document.querySelector('[data-slot="composer-rich-input"]');
        let topmost = false;
        const editable = Boolean(
            composer && composer.isContentEditable && composer.getAttribute('aria-disabled') !== 'true'
        );
        if (composer) {
            const box = composer.getBoundingClientRect();
            if (box.width > 0 && box.height > 0) {
                const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
                topmost = Boolean(hit && (composer === hit || composer.contains(hit)));
            }
        }
        return {
            shell: root.dataset.shell || 'classic',
            splashAttr,
            splashLayer: Boolean(splashLayer),
            routeCovered,
            overlayBlocking,
            skipBtn,
            composerPresent: Boolean(composer),
            editable,
            topmost,
        };
    }""")


def _dismiss_overlay(page, state, last_escape):
    if state['skipBtn']:
        skip = page.get_by_role('button', name='Continue without setup', exact=True)
        if skip.is_visible():
            skip.click()
            return True, last_escape
    if (state['splashAttr'] or state['routeCovered']) and time.monotonic() - last_escape >= 0.5:
        page.keyboard.press('Escape')
        return True, time.monotonic()
    return False, last_escape


def wait_for_chat_ready(page, timeout_ms=30000):
    """Dismiss any discovery splash or route cover and wait until the composer is editable and topmost."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_escape = 0.0
    last_state = None
    while time.monotonic() < deadline:
        state = _read_shell_state(page)
        last_state = state
        dismissed, last_escape = _dismiss_overlay(page, state, last_escape)
        if not dismissed and (
            state['topmost'] and state['editable']
            and not state['splashAttr'] and not state['routeCovered']
            and not state['overlayBlocking']
        ):
            return page.locator('[data-slot="composer-rich-input"]').first
        time.sleep(0.15)
    raise TimeoutError(f'Timed out waiting for Hermes WebApp composer readiness: {last_state}')


def wait_for_chat_text(page, text, timeout_ms=30000, *, exact=False):
    """Wait until chat text is visible, dismissing any late Portal splash or route cover."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_escape = 0.0
    last_state = None
    locator = page.get_by_text(text, exact=exact).first
    while time.monotonic() < deadline:
        if locator.is_visible():
            return locator
        state = _read_shell_state(page)
        last_state = state
        _, last_escape = _dismiss_overlay(page, state, last_escape)
        time.sleep(0.15)
    attached = page.get_by_text(text, exact=exact).count()
    raise TimeoutError(
        f'Timed out waiting for visible chat text {text!r} (matched={attached}, shell={last_state})'
    )
