/* FieldGuardian AI Agronomy Copilot Drawer (Multimodal ONNX + Dual-Engine ReAct + HITL Approvals) */
(() => {
  const SPARK_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/></svg>';
  const GEAR_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
  const EXPAND_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  const CLOSE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  const IMAGE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>';

  const state = {
    open: false,
    wide: false,
    busy: false,
    status: null,
    sessions: [],
    currentSessionId: null,
    messages: [],
    pendingFile: null,
    pendingFileUrl: null,
    llmConfig: null,
  };

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  async function agentFetch(url, options = {}) {
    const headers = { 'X-CSRF-Token': csrfToken(), ...(options.headers || {}) };
    if (options.body && !(options.body instanceof FormData) && typeof options.body === 'object') {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(options.body);
    }
    const resp = await fetch(url, { credentials: 'same-origin', ...options, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `请求失败 (${resp.status})`);
    }
    return data;
  }

  function notify(msg, isErr = false) {
    if (typeof window.toast === 'function') {
      window.toast(msg, isErr);
    }
  }

  function renderSafeMarkdown(text) {
    const lines = String(text || '').split('\n');
    const out = [];
    let inList = false;

    function fmtInline(raw) {
      let s = esc(raw);
      s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
      s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
      return s;
    }

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        if (inList) { out.push('</ul>'); inList = false; }
        continue;
      }
      if (trimmed.startsWith('### ')) {
        if (inList) { out.push('</ul>'); inList = false; }
        out.push(`<h4>${fmtInline(trimmed.slice(4))}</h4>`);
      } else if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
        if (!inList) { out.push('<ul>'); inList = true; }
        const body = trimmed.replace(/^([-*]|\d+\.)\s+/, '');
        out.push(`<li>${fmtInline(body)}</li>`);
      } else {
        if (inList) { out.push('</ul>'); inList = false; }
        out.push(`<p>${fmtInline(trimmed)}</p>`);
      }
    }
    if (inList) out.push('</ul>');
    return out.join('');
  }

  function currentUiContext() {
    const page = (location.hash || '#cockpit').replace(/^#/, '') || 'cockpit';
    const firstZone = Array.isArray(window.v2Zones) && window.v2Zones.length ? window.v2Zones[0].id : null;
    return { page, zone_id: firstZone };
  }

  function buildShell() {
    if (document.getElementById('agent-drawer')) return;
    const backdrop = document.createElement('div');
    backdrop.id = 'agent-backdrop';
    backdrop.className = 'agent-backdrop';

    const drawer = document.createElement('aside');
    drawer.id = 'agent-drawer';
    drawer.className = 'agent-drawer';
    drawer.setAttribute('aria-label', 'AI 农艺副驾驶');
    drawer.innerHTML = `
      <div class="agent-head">
        <div class="agent-head-top">
          <div class="agent-brand">
            <span class="agent-brand-icon">${SPARK_SVG}</span>
            <div class="agent-brand-text">
              <strong>AI 农艺副驾驶 · Agent</strong>
              <small id="agent-engine-subtitle">正在读取双引擎状态…</small>
            </div>
          </div>
          <div class="agent-head-actions">
            <button type="button" class="agent-icon-btn" id="agent-settings-btn" title="配置云端 / 本地 Ollama 模型">${GEAR_SVG}</button>
            <button type="button" class="agent-icon-btn" id="agent-wide-btn" title="切换宽屏视图">${EXPAND_SVG}</button>
            <button type="button" class="agent-icon-btn" id="agent-close-btn" title="关闭副驾驶 (Esc)">${CLOSE_SVG}</button>
          </div>
        </div>
        <div class="agent-session-bar">
          <select id="agent-session-select" class="agent-session-select" aria-label="选择历史会话"></select>
          <button type="button" class="agent-mini-btn is-accent" id="agent-new-session-btn">+ 新对话</button>
          <button type="button" class="agent-mini-btn" id="agent-del-session-btn" title="删除当前会话">删除</button>
        </div>
      </div>

      <div id="agent-settings-panel" class="agent-settings is-hidden">
        <div class="agent-settings-presets" id="agent-llm-presets"></div>
        <div class="agent-settings-grid">
          <label class="full">OpenAI 兼容 Base URL（留空则自动启用零依赖离线确定性引擎）
            <input id="agent-cfg-url" type="url" placeholder="例如 http://127.0.0.1:11434/v1 或 https://api.deepseek.com/v1">
          </label>
          <label>模型名称
            <input id="agent-cfg-model" type="text" placeholder="qwen2.5:7b / deepseek-chat">
          </label>
          <label>API Key（本地 Ollama 可留空）
            <input id="agent-cfg-key" type="password" placeholder="sk-... 或留空">
          </label>
        </div>
        <div class="agent-settings-foot">
          <span id="agent-cfg-status" class="agent-settings-status">支持 DeepSeek / 通义千问 / Ollama；无网自动降级离线引擎</span>
          <div class="v2-row">
            <button type="button" class="agent-mini-btn" id="agent-cfg-test-btn">测试连通性</button>
            <button type="button" class="btn primary" id="agent-cfg-save-btn">保存配置</button>
          </div>
        </div>
      </div>

      <div class="agent-quick-bar" id="agent-quick-bar"></div>
      <div class="agent-messages" id="agent-messages"></div>

      <form class="agent-composer" id="agent-composer">
        <div class="agent-preview-strip is-hidden" id="agent-preview-strip">
          <img id="agent-preview-img" alt="待诊叶片缩略图">
          <span id="agent-preview-name"></span>
          <button type="button" class="agent-mini-btn" id="agent-preview-clear">移除</button>
        </div>
        <div class="agent-input-row">
          <button type="button" class="agent-icon-btn" id="agent-attach-btn" title="上传或拖入农田叶片图片即时 ONNX 问诊">${IMAGE_SVG}</button>
          <input type="file" id="agent-file-input" class="agent-file-input" accept="image/jpeg,image/png,image/webp,image/bmp">
          <textarea id="agent-input" class="agent-textarea" rows="1" placeholder="提问巡检适飞、病害防治、起草处方，或直接拖入叶片图…"></textarea>
          <button type="submit" class="btn primary agent-send-btn" id="agent-send-btn">发送</button>
        </div>
        <div class="agent-foot-hint">
          <span>支持拖入病叶图片 · 写操作均需人工审批确认</span>
          <span>快捷键 Ctrl+J</span>
        </div>
      </form>
    `;

    document.body.appendChild(backdrop);
    document.body.appendChild(drawer);
    bindEvents(drawer, backdrop);
  }

  function renderActionCard(act) {
    const cls = [
      'agent-action-card',
      act.blocked_by_safety ? 'is-blocked' : '',
      act.status === 'executed' ? 'is-executed' : '',
      act.status === 'rejected' ? 'is-rejected' : '',
    ].filter(Boolean).join(' ');

    const statusBadge = act.blocked_by_safety
      ? '<span class="badge red">安全红线拦截</span>'
      : act.status === 'executed'
        ? '<span class="badge green">已审批执行</span>'
        : act.status === 'rejected'
          ? '<span class="badge">已取消</span>'
          : '<span class="badge yellow">待人工审批</span>';

    const notesHtml = (act.safety_notes || []).length
      ? `<ul class="agent-safety-list">${act.safety_notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>`
      : '';

    let buttonsHtml = '';
    if (act.status === 'pending' && !act.blocked_by_safety) {
      buttonsHtml = `
        <div class="agent-action-btns">
          <button type="button" class="btn primary" data-agent-confirm="${esc(act.action_id)}">✓ 确认执行</button>
          <button type="button" class="btn" data-agent-reject="${esc(act.action_id)}">取消</button>
        </div>`;
    } else if (act.status === 'executed' && act.result) {
      const pdfLink = act.result.pdf_url
        ? `<a class="btn blue" href="${esc(act.result.pdf_url)}" target="_blank">📄 下载 PDF 审计报告</a>`
        : '';
      buttonsHtml = `
        <div class="agent-action-btns">
          <span class="v2-muted">执行人：${esc(act.decided_by || '-')} · 已记入审计日志</span>
          ${pdfLink}
        </div>`;
    }

    return `
      <div class="${cls}" data-action-card="${esc(act.action_id)}">
        <div class="agent-action-head">
          <strong>${esc(act.title)}</strong>
          ${statusBadge}
        </div>
        <p class="agent-action-summary">${esc(act.summary)}</p>
        ${notesHtml}
        ${buttonsHtml}
      </div>`;
  }

  function renderTraceAccordion(trace) {
    if (!Array.isArray(trace) || !trace.length) return '';
    const items = trace.map((t, idx) => `
      <div class="agent-trace-item">
        <span class="agent-trace-dot ${esc(t.status || 'ok')}"></span>
        <div>
          <strong>${idx + 1}. ${esc(t.title || t.tool)}</strong>
          <small>${esc(t.summary || '')}</small>
        </div>
        <span class="agent-trace-ms">${esc(t.elapsed_ms ?? 0)} ms</span>
      </div>`).join('');
    return `
      <details class="agent-trace-box">
        <summary>🔧 工具调用轨迹（共 ${trace.length} 步，点击展开核查）</summary>
        <div class="agent-trace-list">${items}</div>
      </details>`;
  }

  function renderMessages() {
    const box = document.getElementById('agent-messages');
    if (!box) return;
    if (!state.messages.length) {
      const toolCount = state.status ? state.status.tools.length : 12;
      box.innerHTML = `
        <div class="agent-empty">
          <strong>农田卫士 AI 农艺副驾驶已就绪</strong>
          <p>已挂载 <strong>${toolCount}</strong> 个确定性农田工具（实时气象适飞、本地 ONNX 病叶识别、病害知识与 MoA 轮换库、分级处方起草与复检排程）。</p>
          <p>点击上方快捷指令，或直接把农田病叶图片拖入此处开始问诊。</p>
        </div>`;
      return;
    }

    box.innerHTML = state.messages.map(m => {
      if (m.role === 'user') {
        const attach = m.attachment_name ? `<div class="agent-attach-tag">📎 ${esc(m.attachment_name)}</div>` : '';
        return `
          <div class="agent-msg user">
            ${attach}
            <div class="agent-bubble">${esc(m.content)}</div>
          </div>`;
      }
      const isLlm = m.engine_mode === 'llm_function_calling';
      const modeLabel = isLlm ? 'LLM Function Calling' : '离线确定性双引擎';
      const actionsHtml = (m.actions || []).map(renderActionCard).join('');
      return `
        <div class="agent-msg assistant">
          <div class="agent-msg-meta">
            <span class="agent-mode-pill ${isLlm ? 'is-llm' : ''}">${modeLabel}</span>
            <span>${esc(Math.round(m.latency_ms || 0))} ms</span>
            ${(m.trace || []).length ? `<span>· ${m.trace.length} 次工具调用</span>` : ''}
          </div>
          ${renderTraceAccordion(m.trace)}
          <div class="agent-bubble">${renderSafeMarkdown(m.content)}</div>
          ${actionsHtml}
        </div>`;
    }).join('');
    box.scrollTop = box.scrollHeight;
  }

  function renderSessionSelect() {
    const sel = document.getElementById('agent-session-select');
    if (!sel) return;
    if (!state.sessions.length) {
      sel.innerHTML = '<option value="">新对话（发送消息自动保存）</option>';
      return;
    }
    sel.innerHTML = state.sessions.map(s => (
      `<option value="${esc(s.id)}" ${s.id === state.currentSessionId ? 'selected' : ''}>${esc(s.title)} (${s.msg_count || 0})</option>`
    )).join('');
  }

  function updateSubtitle() {
    const el = document.getElementById('agent-engine-subtitle');
    if (!el || !state.status) return;
    if (state.status.llm && state.status.llm.configured) {
      el.textContent = `LLM 已连接 · ${state.status.llm.model} · ${state.status.tools.length} 工具`;
    } else {
      el.textContent = `离线确定性双引擎 · ${state.status.tools.length} 个确定性工具就绪`;
    }
  }

  function renderQuickPrompts() {
    const bar = document.getElementById('agent-quick-bar');
    if (!bar || !state.status) return;
    bar.innerHTML = (state.status.quick_prompts || []).map((q, idx) => (
      `<button type="button" class="agent-chip" data-quick-idx="${idx}">${esc(q.label)}</button>`
    )).join('');
  }

  function clearPendingFile() {
    if (state.pendingFileUrl) {
      URL.revokeObjectURL(state.pendingFileUrl);
      state.pendingFileUrl = null;
    }
    state.pendingFile = null;
    const strip = document.getElementById('agent-preview-strip');
    const fileInput = document.getElementById('agent-file-input');
    if (strip) strip.classList.add('is-hidden');
    if (fileInput) fileInput.value = '';
  }

  function setPendingFile(file) {
    if (!file) return;
    clearPendingFile();
    state.pendingFile = file;
    state.pendingFileUrl = URL.createObjectURL(file);
    const strip = document.getElementById('agent-preview-strip');
    const img = document.getElementById('agent-preview-img');
    const nameEl = document.getElementById('agent-preview-name');
    if (img) img.src = state.pendingFileUrl;
    if (nameEl) nameEl.textContent = `${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`;
    if (strip) strip.classList.remove('is-hidden');
  }

  async function refreshStatusAndSessions(loadLatest = false) {
    try {
      const [status, sessions] = await Promise.all([
        agentFetch('/api/agent/status'),
        agentFetch('/api/agent/sessions'),
      ]);
      state.status = status;
      state.sessions = sessions;
      updateSubtitle();
      renderQuickPrompts();
      if (loadLatest && !state.currentSessionId && sessions.length) {
        state.currentSessionId = sessions[0].id;
        await loadSessionMessages(state.currentSessionId);
      } else {
        renderSessionSelect();
        renderMessages();
      }
    } catch (err) {
      notify(`加载副驾驶状态失败：${err.message}`, true);
    }
  }

  async function loadSessionMessages(sid) {
    if (!sid) {
      state.currentSessionId = null;
      state.messages = [];
      renderSessionSelect();
      renderMessages();
      return;
    }
    try {
      const data = await agentFetch(`/api/agent/sessions/${encodeURIComponent(sid)}/messages`);
      state.currentSessionId = sid;
      state.messages = data.messages || [];
      renderSessionSelect();
      renderMessages();
    } catch (err) {
      notify(err.message, true);
    }
  }

  async function sendMessage(textOverride = null) {
    if (state.busy) return;
    const input = document.getElementById('agent-input');
    const sendBtn = document.getElementById('agent-send-btn');
    const text = (textOverride !== null ? textOverride : (input ? input.value : '')).trim();
    const file = state.pendingFile;
    if (!text && !file) {
      notify('请输入问题或拖入一张叶片图片', true);
      return;
    }

    state.busy = true;
    if (sendBtn) { sendBtn.disabled = true; sendBtn.textContent = '推理中…'; }
    if (input && textOverride === null) input.value = '';

    const displayUserText = text || `请诊断叶片图片（${file.name}）并给出分级处置建议`;
    state.messages.push({ role: 'user', content: displayUserText, attachment_name: file ? file.name : null });
    renderMessages();

    try {
      let resp;
      if (file) {
        const fd = new FormData();
        fd.append('message', text);
        if (state.currentSessionId) fd.append('session_id', state.currentSessionId);
        fd.append('context', JSON.stringify(currentUiContext()));
        fd.append('file', file);
        resp = await agentFetch('/api/agent/chat', { method: 'POST', body: fd });
        clearPendingFile();
      } else {
        resp = await agentFetch('/api/agent/chat', {
          method: 'POST',
          body: {
            message: text,
            session_id: state.currentSessionId,
            context: currentUiContext(),
          },
        });
      }

      state.currentSessionId = resp.session_id;
      state.messages.push({
        role: 'assistant',
        content: resp.reply,
        engine_mode: resp.engine_mode,
        trace: resp.trace || [],
        actions: resp.actions || [],
        latency_ms: resp.latency_ms,
      });
      renderMessages();
      await refreshStatusAndSessions(false);
    } catch (err) {
      state.messages.push({
        role: 'assistant',
        content: `执行失败：${err.message}`,
        engine_mode: 'deterministic_offline',
        trace: [],
        actions: [],
        latency_ms: 0,
      });
      renderMessages();
      notify(err.message, true);
    } finally {
      state.busy = false;
      if (sendBtn) { sendBtn.disabled = false; sendBtn.textContent = '发送'; }
    }
  }

  async function handleActionDecision(actionId, decision) {
    try {
      const endpoint = decision === 'confirm'
        ? `/api/agent/actions/${encodeURIComponent(actionId)}/confirm`
        : `/api/agent/actions/${encodeURIComponent(actionId)}/reject`;
      const res = await agentFetch(endpoint, { method: 'POST', body: {} });
      for (const m of state.messages) {
        for (const act of m.actions || []) {
          if (act.action_id === actionId) {
            act.status = res.status;
            act.decided_by = res.decided_by;
            act.result = res.result || null;
          }
        }
      }
      renderMessages();
      notify(decision === 'confirm' ? '已审批确认并执行落库（已记入审计日志）' : '已取消该待审批操作');
      if (decision === 'confirm' && typeof window.render === 'function') {
        window.render();
      }
    } catch (err) {
      notify(err.message, true);
    }
  }

  async function loadLlmSettings() {
    const statusEl = document.getElementById('agent-cfg-status');
    try {
      const cfg = await agentFetch('/api/agent/llm-config');
      state.llmConfig = cfg;
      const urlEl = document.getElementById('agent-cfg-url');
      const modelEl = document.getElementById('agent-cfg-model');
      const keyEl = document.getElementById('agent-cfg-key');
      const presetsEl = document.getElementById('agent-llm-presets');
      if (urlEl) urlEl.value = cfg.base_url || '';
      if (modelEl) modelEl.value = cfg.model || 'qwen2.5:7b';
      if (keyEl) keyEl.value = cfg.api_key_masked || '';
      if (presetsEl) {
        presetsEl.innerHTML = (cfg.presets || []).map((p, i) => (
          `<button type="button" class="agent-chip" data-llm-preset="${i}">${esc(p.label)}</button>`
        )).join('');
      }
      if (statusEl) {
        statusEl.className = 'agent-settings-status';
        statusEl.textContent = cfg.configured
          ? `当前已启用外部 LLM（${cfg.model} · 来源 ${cfg.source}）`
          : '当前使用零依赖离线确定性引擎（填写 Base URL 即可启用外部 LLM）';
      }
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'agent-settings-status err';
        statusEl.textContent = err.message;
      }
    }
  }

  function setOpen(flag) {
    state.open = Boolean(flag);
    const drawer = document.getElementById('agent-drawer');
    const backdrop = document.getElementById('agent-backdrop');
    if (drawer) drawer.classList.toggle('is-open', state.open);
    if (backdrop) backdrop.classList.toggle('is-open', state.open);
    if (state.open) {
      refreshStatusAndSessions(true);
      setTimeout(() => {
        const inp = document.getElementById('agent-input');
        if (inp) inp.focus();
      }, 150);
    }
  }

  function bindEvents(drawer, backdrop) {
    backdrop.addEventListener('click', () => setOpen(false));
    drawer.querySelector('#agent-close-btn').addEventListener('click', () => setOpen(false));
    drawer.querySelector('#agent-wide-btn').addEventListener('click', () => {
      state.wide = !state.wide;
      drawer.classList.toggle('is-wide', state.wide);
    });
    drawer.querySelector('#agent-settings-btn').addEventListener('click', () => {
      const panel = drawer.querySelector('#agent-settings-panel');
      const hidden = panel.classList.toggle('is-hidden');
      if (!hidden) loadLlmSettings();
    });
    drawer.querySelector('#agent-new-session-btn').addEventListener('click', () => {
      state.currentSessionId = null;
      state.messages = [];
      clearPendingFile();
      renderSessionSelect();
      renderMessages();
    });
    drawer.querySelector('#agent-del-session-btn').addEventListener('click', async () => {
      if (!state.currentSessionId) return;
      try {
        await agentFetch(`/api/agent/sessions/${encodeURIComponent(state.currentSessionId)}`, { method: 'DELETE' });
        state.currentSessionId = null;
        state.messages = [];
        notify('已删除该副驾驶会话');
        await refreshStatusAndSessions(true);
      } catch (err) {
        notify(err.message, true);
      }
    });
    drawer.querySelector('#agent-session-select').addEventListener('change', (ev) => {
      loadSessionMessages(ev.target.value);
    });

    drawer.querySelector('#agent-quick-bar').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-quick-idx]');
      if (!btn || !state.status) return;
      const item = (state.status.quick_prompts || [])[Number(btn.dataset.quickIdx)];
      if (item) sendMessage(item.prompt);
    });

    drawer.querySelector('#agent-messages').addEventListener('click', (ev) => {
      const confirmBtn = ev.target.closest('[data-agent-confirm]');
      if (confirmBtn) {
        handleActionDecision(confirmBtn.dataset.agentConfirm, 'confirm');
        return;
      }
      const rejectBtn = ev.target.closest('[data-agent-reject]');
      if (rejectBtn) {
        handleActionDecision(rejectBtn.dataset.agentReject, 'reject');
      }
    });

    drawer.querySelector('#agent-llm-presets').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-llm-preset]');
      if (!btn || !state.llmConfig) return;
      const preset = (state.llmConfig.presets || [])[Number(btn.dataset.llmPreset)];
      if (!preset) return;
      drawer.querySelector('#agent-cfg-url').value = preset.base_url;
      drawer.querySelector('#agent-cfg-model').value = preset.model;
    });

    drawer.querySelector('#agent-cfg-test-btn').addEventListener('click', async () => {
      const statusEl = drawer.querySelector('#agent-cfg-status');
      statusEl.className = 'agent-settings-status';
      statusEl.textContent = '正在测试连通性…';
      try {
        const res = await agentFetch('/api/agent/llm-config/test', {
          method: 'POST',
          body: {
            base_url: drawer.querySelector('#agent-cfg-url').value.trim(),
            model: drawer.querySelector('#agent-cfg-model').value.trim(),
            api_key: drawer.querySelector('#agent-cfg-key').value.trim(),
          },
        });
        if (res.ok) {
          statusEl.className = 'agent-settings-status ok';
          statusEl.textContent = `✓ 连接成功（${res.model} · ${res.latency_ms} ms）`;
        } else {
          statusEl.className = 'agent-settings-status err';
          statusEl.textContent = res.error || '连接失败';
        }
      } catch (err) {
        statusEl.className = 'agent-settings-status err';
        statusEl.textContent = err.message;
      }
    });

    drawer.querySelector('#agent-cfg-save-btn').addEventListener('click', async () => {
      const statusEl = drawer.querySelector('#agent-cfg-status');
      try {
        const saved = await agentFetch('/api/agent/llm-config', {
          method: 'PUT',
          body: {
            enabled: true,
            base_url: drawer.querySelector('#agent-cfg-url').value.trim(),
            model: drawer.querySelector('#agent-cfg-model').value.trim(),
            api_key: drawer.querySelector('#agent-cfg-key').value.trim(),
          },
        });
        statusEl.className = 'agent-settings-status ok';
        statusEl.textContent = saved.configured
          ? `已保存并启用 LLM：${saved.model}`
          : '已清空 Base URL，当前使用离线确定性引擎';
        await refreshStatusAndSessions(false);
        notify('LLM 副驾驶配置已保存');
      } catch (err) {
        statusEl.className = 'agent-settings-status err';
        statusEl.textContent = err.message;
        notify(err.message, true);
      }
    });

    const fileInput = drawer.querySelector('#agent-file-input');
    drawer.querySelector('#agent-attach-btn').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
      if (fileInput.files && fileInput.files[0]) setPendingFile(fileInput.files[0]);
    });
    drawer.querySelector('#agent-preview-clear').addEventListener('click', clearPendingFile);

    drawer.querySelector('#agent-composer').addEventListener('submit', (ev) => {
      ev.preventDefault();
      sendMessage();
    });

    drawer.querySelector('#agent-input').addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        sendMessage();
      }
    });

    // Drag & drop image directly onto the Copilot drawer
    let dragDepth = 0;
    drawer.addEventListener('dragenter', (ev) => {
      ev.preventDefault();
      dragDepth += 1;
      drawer.classList.add('is-dragover');
    });
    drawer.addEventListener('dragover', (ev) => ev.preventDefault());
    drawer.addEventListener('dragleave', () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) drawer.classList.remove('is-dragover');
    });
    drawer.addEventListener('drop', (ev) => {
      ev.preventDefault();
      dragDepth = 0;
      drawer.classList.remove('is-dragover');
      const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
      if (file && /^image\//i.test(file.type || '')) {
        setPendingFile(file);
        notify(`已载入叶片影像「${file.name}」，点击发送即可调用本地 ONNX 诊断`);
      }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    buildShell();
    const toggleBtn = document.getElementById('agent-toggle');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => setOpen(!state.open));
    }
    document.addEventListener('keydown', (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'j') {
        ev.preventDefault();
        setOpen(!state.open);
      } else if (ev.key === 'Escape' && state.open) {
        setOpen(false);
      }
    });
  });

  window.fgAgent = {
    open: () => setOpen(true),
    close: () => setOpen(false),
    ask: (prompt) => {
      setOpen(true);
      setTimeout(() => sendMessage(prompt), 120);
    },
  };
})();
