/* Persistent Dark / Light Dual-Theme Controller (100% CSP-compliant, no inline script) */
(() => {
  const STORAGE_KEY = 'fg_theme';
  const root = document.documentElement;
  const metaScheme = document.querySelector('meta[name="color-scheme"]');

  const SUN_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/></svg>';
  const MOON_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';

  function currentTheme() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === 'light' || saved === 'dark') return saved;
    } catch (_) {}
    return 'light';
  }

  function applyTheme(theme) {
    const mode = theme === 'dark' ? 'dark' : 'light';
    root.setAttribute('data-theme', mode);
    if (metaScheme) metaScheme.setAttribute('content', mode);
    try {
      localStorage.setItem(STORAGE_KEY, mode);
    } catch (_) {}
    const btn = document.getElementById('theme-toggle');
    if (btn) {
      const isLight = mode === 'light';
      const label = isLight ? '切换深色主题' : '切换浅色主题';
      btn.innerHTML = btn.classList.contains('fg-menu-item')
        ? `${isLight ? MOON_SVG : SUN_SVG}<span>${label}</span>`
        : (isLight ? MOON_SVG : SUN_SVG);
      btn.setAttribute('aria-pressed', isLight ? 'false' : 'true');
      btn.title = isLight ? '切换为深色液态玻璃主题' : '切换为浅色液态玻璃主题';
      btn.setAttribute('aria-label', btn.title);
    }
    window.dispatchEvent(new CustomEvent('fg:theme-change', { detail: { theme: mode } }));
    document.querySelectorAll('iframe').forEach(frame => {
      try {
        if (frame.contentWindow) {
          frame.contentWindow.postMessage({ type: 'fg-theme', theme: mode }, window.location.origin);
        }
      } catch (_) {}
    });
  }

  applyTheme(currentTheme());

  document.addEventListener('DOMContentLoaded', () => {
    applyTheme(currentTheme());
    const btn = document.getElementById('theme-toggle');
    if (btn) {
      btn.addEventListener('click', () => {
        const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
        applyTheme(next);
        if (typeof window.toast === 'function') {
          window.toast(next === 'light' ? '已切换至浅色液态玻璃主题' : '已切换至深色液态玻璃主题');
        }
      });
    }
  });

  window.fgTheme = {
    get: () => root.getAttribute('data-theme') || 'dark',
    set: applyTheme,
  };
})();
