"""Shared Playwright readiness waits for Hermes WebApp chat and Portal shells."""
from dataclasses import dataclass
import time


@dataclass
class GatewayWatch:
    ready: bool = False
    sockets: int = 0
    frames: int = 0
    closes: int = 0
    socket_errors: int = 0
    page_errors: int = 0
    failed_requests: int = 0
    server_errors: int = 0


def watch_gateway_ready(page, *, on_frame=None):
    """Observe gateway traffic before navigation. Keep payloads out of diagnostics."""
    watch = GatewayWatch()

    def received(frame):
        watch.frames += 1
        if 'gateway.ready' in str(frame):
            watch.ready = True
        if on_frame is not None:
            on_frame(frame)

    def closed(_):
        watch.closes += 1

    def socket_error(_):
        watch.socket_errors += 1

    def on_ws(ws):
        if '/api/ws' in ws.url:
            watch.sockets += 1
            ws.on('framereceived', received)
            ws.on('close', closed)
            ws.on('socketerror', socket_error)

    def page_error(_):
        watch.page_errors += 1

    def failed_request(_):
        watch.failed_requests += 1

    def response_seen(response):
        if response.status >= 500:
            watch.server_errors += 1

    page.on('websocket', on_ws)
    page.on('pageerror', page_error)
    page.on('requestfailed', failed_request)
    page.on('response', response_seen)
    return watch


def wait_for_gateway_ready(page, watch, timeout_ms=30000):
    """Wait until the gateway WebSocket delivers gateway.ready."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while not watch.ready:
        if time.monotonic() >= deadline:
            browser = page.context.browser
            engine = browser.browser_type.name if browser else 'unknown'
            transport = 'HTTPS' if page.url.startswith('https://') else 'HTTP'
            raise TimeoutError(
                f'Timed out waiting for gateway.ready over WebSocket '
                f'after {timeout_ms} ms ({engine}, {transport}) {watch}'
            )
        page.wait_for_timeout(150)


def _read_shell_state(page):
    return page.evaluate("""() => {
        const root = document.documentElement;
        const splashAttr = root.hasAttribute('data-discovery-splash');
        const splashLayer = document.querySelector('[data-slot="discovery-splash-layer"]');
        const composer = document.querySelector('[data-slot="composer-rich-input"]');
        const routeCovered = Boolean(composer?.closest('[data-route-covered="true"], [inert]'));
        const overlay = document.querySelector('[data-glass-opaque][class*="z-(--z-connecting)"]');
        const overlayBlocking = Boolean(overlay && getComputedStyle(overlay).pointerEvents !== 'none');
        const skipBtn = [...document.querySelectorAll('button')].some(
            b => b.textContent && b.textContent.trim() === 'Continue without setup'
        );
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
        from playwright.sync_api import TimeoutError
        skip = page.get_by_role('button', name='Continue without setup', exact=True)
        if skip.is_visible():
            try:
                skip.click(timeout=2000)
            except TimeoutError:
                pass
            return True, last_escape
    if (state['splashAttr'] or state['splashLayer']) and time.monotonic() - last_escape >= 0.5:
        page.evaluate("""() => {
            const splash = document.querySelector('[data-slot="discovery-splash"]');
            if (splash && typeof splash.focus === 'function') {
                splash.focus({ preventScroll: true });
            }
        }""")
        page.keyboard.press('Escape')
        return True, time.monotonic()
    return False, last_escape


def _uncovered(state):
    return not any(state[key] for key in ('splashAttr', 'splashLayer', 'routeCovered', 'overlayBlocking'))


def wait_for_chat_ready(page, timeout_ms=30000):
    """Dismiss any discovery splash or route cover and wait until the composer is editable and topmost."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_escape = 0.0
    last_state = None
    while time.monotonic() < deadline:
        state = _read_shell_state(page)
        last_state = state
        dismissed, last_escape = _dismiss_overlay(page, state, last_escape)
        if not dismissed and _uncovered(state) and state['topmost'] and state['editable']:
            return page.locator('[data-slot="composer-rich-input"]').first
        page.wait_for_timeout(150)
    raise TimeoutError(f'Timed out waiting for Hermes WebApp composer readiness: {last_state}')


def wait_for_chat_text(page, text, timeout_ms=30000, *, exact=False):
    """Wait until chat text is visible, dismissing any late Portal splash or route cover."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_escape = 0.0
    last_state = None
    matches = page.get_by_text(text, exact=exact).and_(
        page.locator(':not([inert], [inert] *, [data-route-covered="true"], [data-route-covered="true"] *)')
    )
    while time.monotonic() < deadline:
        state = _read_shell_state(page)
        last_state = state
        dismissed, last_escape = _dismiss_overlay(page, state, last_escape)
        if not dismissed and _uncovered(state):
            for index in range(matches.count()):
                candidate = matches.nth(index)
                if candidate.is_visible():
                    return candidate
        page.wait_for_timeout(150)
    attached = matches.count()
    hidden_info = None
    if attached:
        try:
            hidden_info = matches.first.evaluate("""el => {
                const chain = [];
                let cur = el;
                while (cur && cur.nodeType === 1) {
                    const cs = getComputedStyle(cur);
                    const r = cur.getBoundingClientRect();
                    if (cs.display === 'none' || cs.visibility !== 'visible' || cs.contentVisibility === 'hidden'
                        || cs.opacity === '0' || r.width === 0 || r.height === 0 || cur === el) {
                        chain.push({
                            tag: cur.tagName,
                            slot: cur.getAttribute('data-slot'),
                            cls: (cur.className || '').toString().slice(0, 60),
                            display: cs.display, vis: cs.visibility, cv: cs.contentVisibility,
                            op: cs.opacity, w: Math.round(r.width), h: Math.round(r.height),
                        });
                    }
                    cur = cur.parentElement;
                }
                return chain;
            }""")
        except Exception as err:
            hidden_info = str(err)
    raise TimeoutError(
        f'Timed out waiting for visible chat text {text!r} (matched={attached}, shell={last_state}, chain={hidden_info})'
    )


def scroll_thread_to(locator):
    """Scroll a transcript element into center view with reader wheel intent so bottom-follow holds."""
    locator.evaluate("""async (el) => {
        let scroller = el.parentElement;
        while (scroller && scroller !== document.documentElement) {
            const oy = getComputedStyle(scroller).overflowY;
            if ((oy === 'auto' || oy === 'scroll') && scroller.scrollHeight > scroller.clientHeight + 1) {
                break;
            }
            scroller = scroller.parentElement;
        }
        if (scroller && scroller !== document.documentElement) {
            scroller.dispatchEvent(new WheelEvent('wheel', { deltaY: -120, bubbles: true }));
        }
        el.scrollIntoView({ block: 'center' });
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
