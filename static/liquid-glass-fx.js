/* ==========================================================================
 * FieldGuardian Apple Liquid Glass Optical Pointer & Press Sheen Engine (v5)
 * Zero dependencies, 100% CSP-compliant (CSSOM custom properties only),
 * idle at rest (0 background RAF loops), honors prefers-reduced-motion.
 * ========================================================================== */
(() => {
  'use strict';

  const GLASS_SELECTOR = [
    '.btn',
    '.topbar-agent-btn',
    '.topbar-kbd-btn',
    '.topbar-cmd-btn',
    '.logout-button',
    '.lg-glass-btn',
    '.agent-send-btn',
    '.gd-btn',
    '.login-submit',
  ].join(',');

  const reducedMotionQuery = window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null;

  function prefersReducedMotion() {
    return Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  }

  let activeTarget = null;
  let pendingX = 0;
  let pendingY = 0;
  let rafId = 0;

  function flushSpecular() {
    rafId = 0;
    if (!activeTarget || !activeTarget.isConnected) return;
    const rect = activeTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const x = Math.max(0, Math.min(rect.width, pendingX - rect.left));
    const y = Math.max(0, Math.min(rect.height, pendingY - rect.top));
    activeTarget.style.setProperty('--lg-mx', `${x.toFixed(1)}px`);
    activeTarget.style.setProperty('--lg-my', `${y.toFixed(1)}px`);
  }

  function resolveGlassEl(node) {
    if (!node || typeof node.closest !== 'function') return null;
    return node.closest(GLASS_SELECTOR);
  }

  document.addEventListener(
    'pointermove',
    ev => {
      if (prefersReducedMotion() || ev.pointerType === 'touch') return;
      const el = resolveGlassEl(ev.target);
      if (!el) {
        activeTarget = null;
        return;
      }
      activeTarget = el;
      pendingX = ev.clientX;
      pendingY = ev.clientY;
      if (!rafId) rafId = window.requestAnimationFrame(flushSpecular);
    },
    { passive: true },
  );

  let pressedEl = null;

  function clearPressed() {
    if (pressedEl) {
      pressedEl.removeAttribute('data-lg-pressed');
      pressedEl = null;
    }
  }

  document.addEventListener(
    'pointerdown',
    ev => {
      if (prefersReducedMotion()) return;
      const el = resolveGlassEl(ev.target);
      if (!el) return;
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        el.style.setProperty('--lg-mx', `${(ev.clientX - rect.left).toFixed(1)}px`);
        el.style.setProperty('--lg-my', `${(ev.clientY - rect.top).toFixed(1)}px`);
      }
      clearPressed();
      pressedEl = el;
      el.setAttribute('data-lg-pressed', '1');
    },
    { passive: true },
  );

  document.addEventListener('pointerup', clearPressed, { passive: true });
  document.addEventListener('pointercancel', clearPressed, { passive: true });
  window.addEventListener('blur', clearPressed, { passive: true });
})();
