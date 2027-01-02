'use strict';
(() => {
  const button = document.getElementById('fullscreen-toggle');
  if (!button) return;
  const enter = '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>';
  const leave = '<path d="M3 8h5V3m8 0v5h5M8 21v-5H3m13 5v-5h5"/>';
  function update() {
    const active = Boolean(document.fullscreenElement);
    const label = active ? '退出网页全屏' : '进入网页全屏';
    const iconSvg = `<svg viewBox="0 0 24 24" aria-hidden="true">${active ? leave : enter}</svg>`;
    button.innerHTML = button.classList.contains('fg-menu-item')
      ? `${iconSvg}<span>${label}</span>`
      : iconSvg;
    button.setAttribute('aria-pressed', String(active));
    button.setAttribute('aria-label', active ? '退出全屏' : '进入全屏');
    button.title = active ? '退出全屏（Esc）' : '进入全屏';
  }
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (document.fullscreenEnabled && document.documentElement.requestFullscreen) await document.documentElement.requestFullscreen();
      else toast('此浏览器暂不支持网页全屏；电脑端可使用 F11');
    } catch (_) {
      toast('浏览器未允许进入全屏，请再次点击或使用 F11', true);
    } finally { button.disabled = false; update(); }
  });
  document.addEventListener('fullscreenchange', update);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.fullscreenElement) {
      document.exitFullscreen().catch(() => {}).finally(update);
    }
  });
  update();
})();
