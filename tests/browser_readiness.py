"""Shared Playwright readiness wait for Hermes WebApp chat and Portal shells."""
import time


def wait_for_chat_ready(page, timeout_ms=30000):
    """Dismiss any first-time discovery splash and wait until the composer is topmost."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    last_escape = 0.0
    last_state = None
    while time.monotonic() < deadline:
        state = page.evaluate("""() => {
            const root = document.documentElement;
            const splashAttr = root.hasAttribute('data-discovery-splash');
            const splashLayer = document.querySelector('[data-slot="discovery-splash-layer"]');
            const overlay = document.querySelector('[data-glass-opaque][class*="z-(--z-connecting)"]');
            const overlayBlocking = Boolean(overlay && getComputedStyle(overlay).pointerEvents !== 'none');
            const skipBtn = [...document.querySelectorAll('button')].some(
                b => b.textContent && b.textContent.trim() === 'Continue without setup'
            );
            const composer = document.querySelector('[data-slot="composer-rich-input"]');
            let topmost = false;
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
                overlayBlocking,
                skipBtn,
                composerPresent: Boolean(composer),
                topmost,
            };
        }""")
        last_state = state
        if state['skipBtn']:
            skip = page.get_by_role('button', name='Continue without setup', exact=True)
            if skip.is_visible():
                skip.click()
        elif state['splashAttr'] and time.monotonic() - last_escape >= 0.5:
            page.keyboard.press('Escape')
            last_escape = time.monotonic()
        elif state['topmost'] and not state['splashAttr'] and not state['overlayBlocking']:
            return page.locator('[data-slot="composer-rich-input"]').first
        time.sleep(0.15)
    raise TimeoutError(f'Timed out waiting for Hermes WebApp composer readiness: {last_state}')
