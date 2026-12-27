'use strict';
(() => {
  const root = document.getElementById('docs-list');
  const tagsEl = document.getElementById('docs-tags');
  const searchEl = document.getElementById('docs-search');
  const statsEl = document.getElementById('docs-stats');
  let spec = null;
  let activeTag = 'ALL';

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function render() {
    if (!spec) return;
    const kw = (searchEl.value || '').trim().toLowerCase();
    const groups = new Map();
    let total = 0;

    for (const [path, methods] of Object.entries(spec.paths || {})) {
      for (const [method, op] of Object.entries(methods)) {
        const tag = (op.tags && op.tags[0]) || 'General';
        if (activeTag !== 'ALL' && tag !== activeTag) continue;
        const hay = `${method} ${path} ${op.summary || ''} ${tag}`.toLowerCase();
        if (kw && !hay.includes(kw)) continue;
        if (!groups.has(tag)) groups.set(tag, []);
        groups.get(tag).push({ path, method: method.toUpperCase(), op });
        total += 1;
      }
    }

    statsEl.textContent = `OpenAPI ${spec.openapi} · 显示 ${total} 个接口`;
    const tagDesc = Object.fromEntries((spec.tags || []).map(t => [t.name, t.description || '']));
    root.innerHTML = Array.from(groups.entries()).map(([tag, items]) => `
      <section class="docs-group">
        <div class="docs-group-head">
          <h2>${esc(tag)}</h2>
          <span>${esc(tagDesc[tag] || '')} · ${items.length} 项</span>
        </div>
        ${items.map((item, idx) => {
          const canTry = item.method === 'GET' && !item.path.includes('{') && item.path !== '/api/camera/stream';
          const outId = `try-${tag.replace(/\W+/g, '')}-${idx}`;
          return `<div class="docs-op">
            <div class="docs-op-row">
              <span class="method-pill method-${item.method.toLowerCase()}">${item.method}</span>
              <code class="op-path">${esc(item.path)}</code>
              <span class="op-summary">${esc(item.op.summary || '')}</span>
              ${canTry ? `<button type="button" class="try-btn" data-try-url="${esc(item.path)}" data-out="${outId}">在线测试 GET</button>` : ''}
            </div>
            ${canTry ? `<pre id="${outId}" class="try-out is-hidden"></pre>` : ''}
          </div>`;
        }).join('')}
      </section>
    `).join('') || '<p class="docs-stats">未匹配到接口。</p>';
  }

  root.addEventListener('click', async ev => {
    const btn = ev.target.closest('[data-try-url]');
    if (!btn) return;
    const out = document.getElementById(btn.dataset.out);
    if (!out) return;
    out.classList.remove('is-hidden');
    out.textContent = '请求中…';
    try {
      const resp = await fetch(btn.dataset.tryUrl, { credentials: 'same-origin' });
      const reqId = resp.headers.get('X-Request-ID') || '-';
      const ms = resp.headers.get('X-Response-Time-Ms') || '-';
      const text = await resp.text();
      let pretty = text;
      try { pretty = JSON.stringify(JSON.parse(text), null, 2); } catch (_) {}
      out.textContent = `HTTP ${resp.status} · X-Request-ID: ${reqId} · ${ms}ms\n${pretty.slice(0, 4000)}`;
    } catch (err) {
      out.textContent = `请求失败：${err.message || err}`;
    }
  });

  tagsEl.addEventListener('click', ev => {
    const btn = ev.target.closest('[data-tag]');
    if (!btn) return;
    activeTag = btn.dataset.tag;
    tagsEl.querySelectorAll('.docs-tag').forEach(b => b.classList.toggle('active', b === btn));
    render();
  });
  searchEl.addEventListener('input', render);

  fetch('/api/openapi.json', { credentials: 'same-origin' })
    .then(r => r.json())
    .then(data => {
      spec = data;
      const allTags = ['ALL', ...(spec.tags || []).map(t => t.name)];
      tagsEl.innerHTML = allTags.map(t => `<button type="button" class="docs-tag ${t === 'ALL' ? 'active' : ''}" data-tag="${esc(t)}">${t === 'ALL' ? '全部模块' : esc(t)}</button>`).join('');
      render();
    })
    .catch(err => {
      root.textContent = `加载 OpenAPI 规范失败：${err.message || err}`;
    });
})();
