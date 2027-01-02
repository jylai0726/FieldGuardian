/* FieldGuardian AI Agronomy Copilot Drawer (Multimodal ONNX + Dual-Engine ReAct + HITL Approvals) */
(() => {
  const SPARK_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/></svg>';
  const GEAR_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
  const EXPAND_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
  const CLOSE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
  const IMAGE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>';
  const MIC_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 19v3m-4 0h8"/></svg>';
  const SEARCH_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>';

  const state = {
    open: false,
    wide: false,
    busy: false,
    status: null,
    sessions: [],
    currentSessionId: null,
    messages: [],
    pendingFiles: [],
    pendingFileUrls: [],
    llmConfig: null,
    alerts: [],
    alertsMeta: { total: 0, critical_count: 0, high_count: 0, page: 1, page_size: 10, pages: 1, has_more: false },
    recording: false,
    speechRec: null,
    speechBaseText: '',
    paletteOpen: false,
    paletteQuery: '',
    paletteIndex: 0,
    paletteZones: [],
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
      const err = new Error(data.error || `请求失败 (${resp.status})`);
      err.httpStatus = resp.status;
      err.payload = data;
      throw err;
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
      s = s.replace(/\[([^\]]+)\]\(((?:#|\/|https?:\/\/)[^)\s]+)\)/g, (_, label, url) => {
        if (url.startsWith('#')) {
          return `<a class="agent-md-link" href="${url}" data-agent-hash="1">${label}</a>`;
        }
        if (url.startsWith('/')) {
          return `<a class="agent-md-link" href="${url}" target="_blank" rel="noopener">${label}</a>`;
        }
        return `<a class="agent-md-link" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
      });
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
          <button type="button" class="agent-mini-btn" id="agent-quick-toggle-btn" aria-expanded="true" title="展开或收起快捷提问指令">✦ 快捷</button>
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

      <details id="agent-alerts-panel" class="agent-alerts-panel is-hidden">
        <summary class="agent-alerts-summary">
          <span id="agent-alerts-title">🚨 主动巡检预警（0）</span>
          <span class="agent-mini-btn">展开 / 收起</span>
        </summary>
        <div class="agent-alerts-list" id="agent-alerts-list"></div>
      </details>

      <div class="agent-quick-bar" id="agent-quick-bar"></div>
      <div class="agent-messages" id="agent-messages"></div>

      <form class="agent-composer" id="agent-composer">
        <div class="agent-preview-strip is-hidden" id="agent-preview-strip">
          <div class="agent-preview-head">
            <span id="agent-preview-name"></span>
            <button type="button" class="agent-mini-btn" id="agent-preview-clear">清空</button>
          </div>
          <div class="agent-preview-thumbs" id="agent-preview-thumbs"></div>
        </div>
        <div class="agent-input-row">
          <button type="button" class="agent-icon-btn" id="agent-attach-btn" title="上传或拖入 1–5 张农田叶片图片（支持多图会诊+土壤缺素鉴别）">${IMAGE_SVG}</button>
          <button type="button" class="agent-icon-btn" id="agent-voice-btn" title="语音问诊（浏览器原生中文语音识别）">${MIC_SVG}</button>
          <input type="file" id="agent-file-input" class="agent-file-input" multiple accept="image/jpeg,image/png,image/webp,image/bmp">
          <textarea id="agent-input" class="agent-textarea" rows="1" placeholder="提问多图会诊、48h 联防排班、病害防治或拖入 1–5 张叶片照…"></textarea>
          <button type="submit" class="btn primary agent-send-btn" id="agent-send-btn">发送</button>
        </div>
        <div class="agent-foot-hint">
          <span>SSE 流式响应 · 支持 1–5 图土壤联合会诊与 48h 联防排班 · 写操作需审批</span>
          <span>Ctrl+J 副驾驶 · Ctrl+K 命令</span>
        </div>
      </form>
    `;

    document.body.appendChild(backdrop);
    document.body.appendChild(drawer);
    bindEvents(drawer, backdrop);
    buildCommandPalette();
  }

  function renderActionCard(act) {
    const cls = [
      'agent-action-card',
      act.blocked_by_safety ? 'is-blocked' : '',
      act.status === 'executed' ? 'is-executed' : '',
      act.status === 'rejected' ? 'is-rejected' : '',
      act.status === 'needs_reapproval' ? 'is-reapproval' : '',
    ].filter(Boolean).join(' ');

    const statusBadge = act.blocked_by_safety
      ? '<span class="badge red">安全红线拦截</span>'
      : act.status === 'executed'
        ? '<span class="badge green">已审批执行</span>'
        : act.status === 'rejected'
          ? '<span class="badge">已取消</span>'
          : act.status === 'needs_reapproval'
            ? '<span class="badge red">依据已变·需重审</span>'
            : '<span class="badge yellow">待人工审批</span>';

    const notesHtml = (act.safety_notes || []).length
      ? `<ul class="agent-safety-list">${act.safety_notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>`
      : '';

    let previewHtml = '';
    const pv = act.preview || {};
    if (pv.kind === 'joint_prescription') {
      const foliarPills = (pv.foliar_items || []).map(f => (
        `<span class="agent-pv-pill is-foliar">🌿 ${esc((f.product || '').split('（')[0])} ${esc(f.total_amount)}${esc(f.unit)}</span>`
      )).join('');
      const rxPill = pv.recommended_pesticide
        ? `<span class="agent-pv-pill is-rx">💊 ${esc(pv.recommended_pesticide)}${pv.est_concentrate_ml ? ` · ${esc(pv.est_concentrate_ml)}mL` : ''}</span>`
        : '';
      previewHtml = `
        <div class="agent-card-preview">
          <div class="agent-pv-row">
            <span class="agent-pv-pill">📊 DI ${esc(pv.parcel_disease_index ?? '-')} · ${esc(pv.grade_label || '-')}</span>
            <span class="agent-pv-pill">🖼️ ${esc(pv.photo_count || 1)} 样本</span>
            ${pv.est_water_liters ? `<span class="agent-pv-pill">💧 兑水 ${esc(pv.est_water_liters)} L</span>` : ''}
          </div>
          <div class="agent-pv-row">${rxPill}${foliarPills}</div>
        </div>`;
    } else if (pv.kind === 'batch_flight_dispatch' && Array.isArray(pv.sorties) && pv.sorties.length) {
      const planMeta = pv.plan_id
        ? `<div class="agent-pv-row"><span class="agent-pv-pill">🆔 ${esc(pv.plan_id)} v${esc(pv.plan_version || 1)}</span>${pv.expires_at ? `<span class="agent-pv-pill">⏳ 有效期至 ${esc(String(pv.expires_at).slice(5, 16).replace('T', ' '))}</span>` : ''}</div>`
        : '';
      const srcPills = Array.isArray(pv.zone_forecast_sources) && pv.zone_forecast_sources.length
        ? `<div class="agent-pv-row">${pv.zone_forecast_sources.map(zs => `<span class="agent-pv-pill ${zs.is_live_forecast ? 'is-rx' : ''}">${esc(zs.zone_name)}：${esc(zs.forecast_source_label || zs.forecast_source)}</span>`).join('')}</div>`
        : '';
      const rowsHtml = pv.sorties.slice(0, 6).map(s => `
        <div class="agent-sortie-row">
          <span class="agent-sortie-uav">${esc(s.uav_id)}</span>
          <span class="agent-sortie-time">${esc(s.window_label)}</span>
          <span class="agent-sortie-zone">${esc(s.zone_name)} (${esc(s.area_mu)}亩)</span>
          <span class="agent-sortie-meta">${esc(s.window_score)}分 · 🔋${esc(s.battery_packs)}${s.tank_refills ? ` · 🧴${esc(s.tank_refills)}` : ''}</span>
        </div>`).join('');
      previewHtml = `
        <div class="agent-card-preview">
          ${planMeta}
          <div class="agent-pv-row">
            <span class="agent-pv-pill">🚁 ${esc(pv.scheduled_count)} 航次 / ${esc(pv.total_area_mu)} 亩</span>
            <span class="agent-pv-pill">🔋 电池 ${esc(pv.total_battery_packs)} 组</span>
            ${pv.total_tank_refills ? `<span class="agent-pv-pill is-foliar">🧴 补液 ${esc(pv.total_tank_refills)} 次 (${esc(pv.total_water_liters)}L)</span>` : ''}
          </div>
          ${srcPills}
          <div class="agent-sortie-list">${rowsHtml}</div>
        </div>`;
    }

    let diffHtml = '';
    if (act.revalidation_diff && Array.isArray(act.revalidation_diff.changes) && act.revalidation_diff.changes.length) {
      const diffRows = act.revalidation_diff.changes.slice(0, 5).map(ch => `
        <div class="agent-diff-row">
          <strong>${esc(ch.zone_name || ch.zone_id || '-')}</strong>
          <span>${esc(ch.reason || ch.field || '依据变化')}</span>
        </div>`).join('');
      diffHtml = `
        <div class="agent-diff-box">
          <strong>⚠️ 确认前复核检测到依据变化，请重新规划并确认：</strong>
          ${diffRows}
        </div>`;
    }

    let buttonsHtml = '';
    if (act.status === 'pending' && !act.blocked_by_safety) {
      buttonsHtml = `
        <div class="agent-action-btns">
          <button type="button" class="btn primary" data-agent-confirm="${esc(act.action_id)}">✓ 确认执行</button>
          <button type="button" class="btn" data-agent-reject="${esc(act.action_id)}">取消</button>
        </div>`;
    } else if (act.status === 'needs_reapproval') {
      buttonsHtml = `
        <div class="agent-action-btns">
          <button type="button" class="btn" data-agent-reject="${esc(act.action_id)}">关闭旧审批单</button>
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
        ${previewHtml}
        ${diffHtml}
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

  let lastRenderedMsgCount = 0;
  let userQuickPinned = null;

  function syncQuickBarVisibility() {
    const qbar = document.getElementById('agent-quick-bar');
    const qbtn = document.getElementById('agent-quick-toggle-btn');
    if (!qbar) return;
    const hasMsgs = state.messages.length > 0;
    const shouldShow = userQuickPinned !== null ? userQuickPinned : !hasMsgs;
    qbar.classList.toggle('is-collapsed', !shouldShow);
    if (qbtn) qbtn.setAttribute('aria-expanded', String(shouldShow));
  }

  function renderMessages() {
    const box = document.getElementById('agent-messages');
    const composer = document.getElementById('agent-composer');
    const anyStreaming = state.messages.some(m => m.streaming);
    if (composer) composer.classList.toggle('fg-beam-active', anyStreaming);
    syncQuickBarVisibility();
    if (!box) return;
    if (!state.messages.length) {
      lastRenderedMsgCount = 0;
      const toolCount = state.status ? state.status.tools.length : 16;
      box.innerHTML = `
        <div class="agent-empty">
          <strong>农田卫士 AI 农艺副驾驶已就绪</strong>
          <p>已挂载 <strong>${toolCount}</strong> 个确定性农田工具（实时气象适飞、48h 多田块联防排班、多图 ONNX 会诊与土壤缺素联合处方、MoA 抗性轮换库与复检排程）。</p>
          <p>点击上方快捷指令，或一次拖入 1–5 张农田叶片照片开启多图土壤联合会诊。</p>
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
      const modeLabel = m.streaming
        ? 'SSE 实时流式推理'
        : (isLlm ? 'LLM Function Calling' : '离线确定性双引擎');
      const actionsHtml = (m.actions || []).map(renderActionCard).join('');
      const liveToolHtml = m.streaming && m.activeTool
        ? `<div class="agent-stream-live"><span class="agent-stream-spinner"></span><span>正在调用工具：<strong>${esc(m.activeTool)}</strong>…</span></div>`
        : '';
      const bubbleHtml = m.content
        ? renderSafeMarkdown(m.content) + (m.streaming ? '<span class="agent-stream-cursor"></span>' : '')
        : (m.streaming ? '<p>正在调度农田工具并生成研判结论…<span class="agent-stream-cursor"></span></p>' : '');
      return `
        <div class="agent-msg assistant">
          <div class="agent-msg-meta">
            <span class="agent-mode-pill ${isLlm || m.streaming ? 'is-llm' : ''}">${modeLabel}</span>
            ${m.streaming ? '<span>流式输出中…</span>' : `<span>${esc(Math.round(m.latency_ms || 0))} ms</span>`}
            ${(m.trace || []).length ? `<span>· ${m.trace.length} 次工具调用</span>` : ''}
          </div>
          ${liveToolHtml}
          ${renderTraceAccordion(m.trace)}
          <div class="agent-bubble">${bubbleHtml}</div>
          ${actionsHtml}
        </div>`;
    }).join('');
    if (state.messages.length > lastRenderedMsgCount) {
      const lastMsg = box.querySelector('.agent-msg:last-child');
      if (lastMsg) lastMsg.classList.add('fg-list-enter');
    }
    lastRenderedMsgCount = state.messages.length;
    window.fgMotion?.bindSmoothDetails(box);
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

  function clearPendingFiles() {
    (state.pendingFileUrls || []).forEach(u => {
      try { URL.revokeObjectURL(u); } catch (_) {}
    });
    state.pendingFileUrls = [];
    state.pendingFiles = [];
    const strip = document.getElementById('agent-preview-strip');
    const thumbs = document.getElementById('agent-preview-thumbs');
    const fileInput = document.getElementById('agent-file-input');
    if (thumbs) thumbs.innerHTML = '';
    if (strip) strip.classList.add('is-hidden');
    if (fileInput) fileInput.value = '';
  }

  function renderPendingFiles() {
    const strip = document.getElementById('agent-preview-strip');
    const thumbs = document.getElementById('agent-preview-thumbs');
    const nameEl = document.getElementById('agent-preview-name');
    if (!strip || !thumbs || !nameEl) return;
    if (!state.pendingFiles.length) {
      strip.classList.add('is-hidden');
      thumbs.innerHTML = '';
      return;
    }
    const cnt = state.pendingFiles.length;
    nameEl.textContent = cnt >= 2
      ? `已选 ${cnt}/5 张 · 多图田间会诊 + 土壤缺素联合处方模式`
      : `已选 1/5 张（可继续加选最多 5 张触发多图会诊）`;
    thumbs.innerHTML = state.pendingFiles.map((f, idx) => `
      <div class="agent-preview-thumb">
        <img src="${esc(state.pendingFileUrls[idx] || '')}" alt="${esc(f.name)}">
        <span title="${esc(f.name)}">${esc(f.name)}</span>
        <button type="button" class="agent-preview-remove" data-remove-file="${idx}" aria-label="移除 ${esc(f.name)}">×</button>
      </div>`).join('');
    strip.classList.remove('is-hidden');
  }

  function addPendingFiles(fileList) {
    const incoming = Array.from(fileList || []).filter(f => f && /^image\//i.test(f.type || ''));
    if (!incoming.length) return;
    const remain = Math.max(0, 5 - state.pendingFiles.length);
    if (remain <= 0) {
      notify('单次多图田间会诊最多支持 5 张叶片图片', true);
      return;
    }
    const accepted = incoming.slice(0, remain);
    accepted.forEach(f => {
      state.pendingFiles.push(f);
      state.pendingFileUrls.push(URL.createObjectURL(f));
    });
    if (incoming.length > remain) {
      notify('已自动保留前 5 张叶片照片用于多图会诊');
    }
    renderPendingFiles();
  }

  function removePendingFile(index) {
    const idx = Number(index);
    if (Number.isNaN(idx) || idx < 0 || idx >= state.pendingFiles.length) return;
    const url = state.pendingFileUrls[idx];
    if (url) { try { URL.revokeObjectURL(url); } catch (_) {} }
    state.pendingFiles.splice(idx, 1);
    state.pendingFileUrls.splice(idx, 1);
    renderPendingFiles();
  }

  function renderProactiveAlerts() {
    const badge = document.getElementById('agent-alert-badge');
    const fabBadge = document.getElementById('fg-agent-fab-badge');
    const panel = document.getElementById('agent-alerts-panel');
    const titleEl = document.getElementById('agent-alerts-title');
    const listEl = document.getElementById('agent-alerts-list');
    const total = Number(state.alertsMeta.total || 0);
    [badge, fabBadge].forEach((b) => {
      if (!b) return;
      b.textContent = String(total > 99 ? '99+' : total);
      b.classList.toggle('is-hidden', total <= 0);
    });
    if (!panel || !listEl || !titleEl) return;
    if (!total || !state.alerts.length) {
      panel.classList.add('is-hidden');
      return;
    }
    panel.classList.remove('is-hidden');
    const curPage = Number(state.alertsMeta.page || 1);
    const totalPages = Number(state.alertsMeta.pages || 1);
    titleEl.textContent = `🚨 主动巡检预警（共 ${total} 条 · 严重 ${state.alertsMeta.critical_count || 0}${totalPages > 1 ? ` · 第 ${curPage}/${totalPages} 页` : ''}）`;
    const rowsHtml = state.alerts.map((al, idx) => {
      const linksHtml = Array.isArray(al.evidence_links) && al.evidence_links.length
        ? `<div class="agent-evidence-links">${al.evidence_links.map(lk => (
          lk.url && lk.url.startsWith('#')
            ? `<a class="agent-ev-link" href="${esc(lk.url)}">🔗 ${esc(lk.label)}</a>`
            : `<a class="agent-ev-link" href="${esc(lk.url || '#')}" target="_blank" rel="noopener">🖼️ ${esc(lk.label)}</a>`
        )).join('')}</div>`
        : '';
      const todoBtns = al.todo_id
        ? `<div class="agent-todo-actions">
            <button type="button" class="agent-mini-btn" data-todo-id="${esc(al.todo_id)}" data-todo-act="acknowledge">确认</button>
            <button type="button" class="agent-mini-btn" data-todo-id="${esc(al.todo_id)}" data-todo-act="snooze">稍后</button>
            <button type="button" class="agent-mini-btn" data-todo-id="${esc(al.todo_id)}" data-todo-act="complete">完成</button>
          </div>`
        : '';
      return `
      <div class="agent-alert-item is-${esc(al.severity || 'medium')}">
        <div class="agent-alert-body">
          <strong>${esc(al.title)}</strong>
          <small>${esc(al.detail)}</small>
          ${linksHtml}
          ${todoBtns}
        </div>
        <button type="button" class="agent-mini-btn is-accent agent-alert-go" data-alert-idx="${idx}">${esc(al.action_label || 'AI 处置')}</button>
      </div>`;
    }).join('');
    const pagerHtml = totalPages > 1
      ? `<div class="agent-alerts-pager">
          <button type="button" class="agent-mini-btn" data-alert-page="${curPage - 1}" ${curPage <= 1 ? 'disabled' : ''}>上一页</button>
          <span class="v2-muted">第 ${curPage} / ${totalPages} 页（共 ${total} 条）</span>
          <button type="button" class="agent-mini-btn" data-alert-page="${curPage + 1}" ${curPage >= totalPages ? 'disabled' : ''}>下一页</button>
        </div>`
      : '';
    listEl.innerHTML = rowsHtml + pagerHtml;
  }

  async function refreshProactiveAlerts(pageOverride = null) {
    try {
      const targetPage = Math.max(1, Number(pageOverride || state.alertsMeta.page || 1));
      const pageSize = Number(state.alertsMeta.page_size || 10);
      const data = await agentFetch(`/api/agent/alerts?page=${targetPage}&page_size=${pageSize}`);
      state.alerts = Array.isArray(data.alerts) ? data.alerts : [];
      state.alertsMeta = {
        total: data.total || 0,
        critical_count: data.critical_count || 0,
        high_count: data.high_count || 0,
        page: data.page || 1,
        page_size: data.page_size || pageSize,
        pages: data.pages || 1,
        has_more: Boolean(data.has_more),
      };
      renderProactiveAlerts();
    } catch (_) {
      // Ignore silent polling errors when logged out
    }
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
      refreshProactiveAlerts();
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

  async function streamAgentTurn(fetchOptions, assistantMsg) {
    const headers = { 'X-CSRF-Token': csrfToken(), Accept: 'text/event-stream', ...(fetchOptions.headers || {}) };
    const resp = await fetch('/api/agent/chat/stream', {
      credentials: 'same-origin',
      method: 'POST',
      ...fetchOptions,
      headers,
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      const err = new Error(errData.error || `流式请求失败 (${resp.status})`);
      err.httpStatus = resp.status;
      throw err;
    }
    if (!resp.body || typeof resp.body.getReader !== 'function') {
      throw new Error('STREAM_UNSUPPORTED');
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let finalDone = null;

    const processEventBlock = (block) => {
      let evName = 'message';
      const dataLines = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith('event:')) evName = rawLine.slice(6).trim();
        else if (rawLine.startsWith('data:')) dataLines.push(rawLine.slice(5).trim());
      }
      if (!dataLines.length) return;
      let payload;
      try {
        payload = JSON.parse(dataLines.join('\n'));
      } catch (_) {
        return;
      }

      if (evName === 'session' && payload.session_id) {
        state.currentSessionId = payload.session_id;
      } else if (evName === 'tool_start') {
        assistantMsg.activeTool = payload.title || payload.tool;
        renderMessages();
      } else if (evName === 'tool_result') {
        assistantMsg.activeTool = null;
        assistantMsg.trace.push(payload);
        renderMessages();
      } else if (evName === 'action_card' && payload.action_id) {
        if (!assistantMsg.actions.some(a => a.action_id === payload.action_id)) {
          assistantMsg.actions.push(payload);
        }
        renderMessages();
      } else if (evName === 'token' && payload.delta) {
        assistantMsg.activeTool = null;
        assistantMsg.content += payload.delta;
        renderMessages();
      } else if (evName === 'done') {
        finalDone = payload;
        state.currentSessionId = payload.session_id || state.currentSessionId;
        assistantMsg.streaming = false;
        assistantMsg.activeTool = null;
        assistantMsg.content = payload.reply || assistantMsg.content;
        assistantMsg.engine_mode = payload.engine_mode || 'deterministic_offline';
        assistantMsg.trace = payload.trace || assistantMsg.trace;
        assistantMsg.actions = payload.actions || assistantMsg.actions;
        assistantMsg.latency_ms = payload.latency_ms || 0;
        renderMessages();
      } else if (evName === 'error') {
        throw new Error(payload.error || '流式推理异常');
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || '';
      for (const block of parts) {
        if (block.trim()) processEventBlock(block);
      }
    }
    if (buffer.trim()) processEventBlock(buffer);
    if (!finalDone) {
      assistantMsg.streaming = false;
      assistantMsg.activeTool = null;
      renderMessages();
    }
    return finalDone;
  }

  async function sendMessage(textOverride = null) {
    if (state.busy) return;
    stopVoiceRecognition();
    const input = document.getElementById('agent-input');
    const sendBtn = document.getElementById('agent-send-btn');
    const text = (textOverride !== null ? textOverride : (input ? input.value : '')).trim();
    const files = state.pendingFiles.slice();
    if (!text && !files.length) {
      notify('请输入问题或拖入 1–5 张叶片图片', true);
      return;
    }

    state.busy = true;
    if (sendBtn) { sendBtn.disabled = true; sendBtn.textContent = '流式推理…'; }
    if (input && textOverride === null) input.value = '';

    const attachLabel = files.length > 1
      ? `${files.length} 张叶片图：${files.map(f => f.name).join('、')}`
      : (files.length === 1 ? files[0].name : null);
    const displayUserText = text || (
      files.length >= 2
        ? `请对这 ${files.length} 张叶片照片进行多图田间会诊，汇总病情指数并结合土壤微素起草联合处方`
        : `请诊断叶片图片（${files[0].name}）并给出分级处置建议`
    );
    state.messages.push({ role: 'user', content: displayUserText, attachment_name: attachLabel });
    const assistantMsg = {
      role: 'assistant',
      content: '',
      engine_mode: 'deterministic_offline',
      trace: [],
      actions: [],
      latency_ms: 0,
      streaming: true,
      activeTool: files.length >= 2 ? '批量 ONNX 推理与土壤微素鉴别' : '初始化农田上下文',
    };
    state.messages.push(assistantMsg);
    renderMessages();

    try {
      let fetchOpts;
      if (files.length) {
        const fd = new FormData();
        fd.append('message', text);
        if (state.currentSessionId) fd.append('session_id', state.currentSessionId);
        fd.append('context', JSON.stringify(currentUiContext()));
        files.forEach(f => fd.append('files', f));
        fetchOpts = { body: fd };
        clearPendingFiles();
      } else {
        fetchOpts = {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message: text,
            session_id: state.currentSessionId,
            context: currentUiContext(),
          }),
        };
      }

      try {
        await streamAgentTurn(fetchOpts, assistantMsg);
      } catch (streamErr) {
        const shouldFallback = !files.length && (
          (streamErr && streamErr.message === 'STREAM_UNSUPPORTED')
          || (streamErr && Number(streamErr.httpStatus) >= 500)
          || (streamErr && !streamErr.httpStatus)
        );
        if (shouldFallback) {
          assistantMsg.trace = [];
          assistantMsg.actions = [];
          assistantMsg.content = '';
          const resp = await agentFetch('/api/agent/chat', {
            method: 'POST',
            body: { message: text, session_id: state.currentSessionId, context: currentUiContext() },
          });
          state.currentSessionId = resp.session_id;
          assistantMsg.streaming = false;
          assistantMsg.activeTool = null;
          assistantMsg.content = resp.reply;
          assistantMsg.engine_mode = resp.engine_mode;
          assistantMsg.trace = resp.trace || [];
          assistantMsg.actions = resp.actions || [];
          assistantMsg.latency_ms = resp.latency_ms;
          renderMessages();
        } else {
          throw streamErr;
        }
      }
      await refreshStatusAndSessions(false);
    } catch (err) {
      assistantMsg.streaming = false;
      assistantMsg.activeTool = null;
      assistantMsg.content = `执行失败：${err.message}`;
      renderMessages();
      notify(err.message, true);
    } finally {
      state.busy = false;
      if (sendBtn) { sendBtn.disabled = false; sendBtn.textContent = '发送'; }
    }
  }

  function stopVoiceRecognition() {
    if (state.speechRec) {
      try { state.speechRec.stop(); } catch (_) {}
      state.speechRec = null;
    }
    state.recording = false;
    const btn = document.getElementById('agent-voice-btn');
    if (btn) btn.classList.remove('is-recording');
  }

  function toggleVoiceRecognition() {
    if (state.recording) {
      stopVoiceRecognition();
      return;
    }
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      notify('当前浏览器内核暂不支持 Web Speech 语音识别，请在 Edge / Chrome 桌面环境或直接键入提问', true);
      return;
    }
    const input = document.getElementById('agent-input');
    const btn = document.getElementById('agent-voice-btn');
    const rec = new SpeechRec();
    rec.lang = 'zh-CN';
    rec.interimResults = true;
    rec.continuous = false;
    state.speechRec = rec;
    state.recording = true;
    state.speechBaseText = input ? input.value.trim() : '';
    if (btn) btn.classList.add('is-recording');
    notify('🎙️ 正在聆听中文语音问诊，请直接说出农田指令…');

    rec.onresult = (ev) => {
      let transcript = '';
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        transcript += ev.results[i][0].transcript;
      }
      if (input) {
        input.value = state.speechBaseText ? `${state.speechBaseText} ${transcript}`.trim() : transcript.trim();
        input.focus();
      }
    };
    rec.onerror = (ev) => {
      const code = ev && ev.error ? ev.error : 'unknown';
      if (code === 'not-allowed') notify('麦克风权限被拒绝，请在系统/浏览器中允许麦克风访问', true);
      else if (code !== 'no-speech' && code !== 'aborted') notify(`语音识别中断：${code}`, true);
      stopVoiceRecognition();
    };
    rec.onend = () => {
      stopVoiceRecognition();
    };
    try {
      rec.start();
    } catch (err) {
      stopVoiceRecognition();
      notify(`无法启动语音识别：${err.message}`, true);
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
      if (decision === 'confirm' && res.idempotent_replay) {
        notify('该审批单已执行过，已幂等返回既有执行结果');
      } else {
        notify(decision === 'confirm' ? '已审批确认并执行落库（已记入审计日志）' : '已取消该待审批操作');
      }
      if (decision === 'confirm' && typeof window.render === 'function') {
        window.render();
      }
    } catch (err) {
      if (err && err.httpStatus === 409 && err.payload && err.payload.requires_reapproval) {
        for (const m of state.messages) {
          for (const act of m.actions || []) {
            if (act.action_id === actionId) {
              act.status = 'needs_reapproval';
              act.revalidation_diff = err.payload.diff || null;
            }
          }
        }
        renderMessages();
      }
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
    if (!state.open) stopVoiceRecognition();
    const drawer = document.getElementById('agent-drawer');
    const backdrop = document.getElementById('agent-backdrop');
    if (drawer) drawer.classList.toggle('is-open', state.open);
    if (backdrop) backdrop.classList.toggle('is-open', state.open);
    document.body.classList.toggle('agent-drawer-open', state.open);
    if (state.open) {
      refreshStatusAndSessions(true);
      setTimeout(() => {
        const inp = document.getElementById('agent-input');
        if (inp) inp.focus();
      }, 150);
    }
  }
  window.fgAgentOpen = setOpen;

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
    drawer.querySelector('#agent-quick-toggle-btn')?.addEventListener('click', () => {
      const qbar = drawer.querySelector('#agent-quick-bar');
      const currentlyCollapsed = qbar ? qbar.classList.contains('is-collapsed') : false;
      userQuickPinned = currentlyCollapsed;
      syncQuickBarVisibility();
    });
    drawer.querySelector('#agent-new-session-btn').addEventListener('click', () => {
      state.currentSessionId = null;
      state.messages = [];
      userQuickPinned = null;
      clearPendingFiles();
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
      const hashLink = ev.target.closest('a[data-agent-hash]');
      if (hashLink) {
        setOpen(false);
        return;
      }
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
    drawer.querySelector('#agent-voice-btn').addEventListener('click', toggleVoiceRecognition);
    drawer.querySelector('#agent-alerts-list').addEventListener('click', async (ev) => {
      const pageBtn = ev.target.closest('[data-alert-page]');
      if (pageBtn) {
        await refreshProactiveAlerts(Number(pageBtn.dataset.alertPage));
        return;
      }
      const todoBtn = ev.target.closest('[data-todo-id][data-todo-act]');
      if (todoBtn) {
        try {
          await agentFetch(
            `/api/agent/reinspection/todos/${encodeURIComponent(todoBtn.dataset.todoId)}/${encodeURIComponent(todoBtn.dataset.todoAct)}`,
            { method: 'POST', body: {} },
          );
          notify('复检待办状态已更新');
          await refreshProactiveAlerts();
        } catch (err) {
          notify(err.message, true);
        }
        return;
      }
      const btn = ev.target.closest('[data-alert-idx]');
      if (!btn) return;
      const al = state.alerts[Number(btn.dataset.alertIdx)];
      if (al && al.suggested_prompt) sendMessage(al.suggested_prompt);
    });
    fileInput.addEventListener('change', () => {
      if (fileInput.files && fileInput.files.length) addPendingFiles(fileInput.files);
      fileInput.value = '';
    });
    drawer.querySelector('#agent-preview-clear').addEventListener('click', clearPendingFiles);
    drawer.querySelector('#agent-preview-thumbs').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-remove-file]');
      if (btn) removePendingFile(btn.dataset.removeFile);
    });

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
      drawer.classList.add('is-dragover', 'fg-drop-active');
    });
    drawer.addEventListener('dragover', (ev) => ev.preventDefault());
    drawer.addEventListener('dragleave', () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) drawer.classList.remove('is-dragover', 'fg-drop-active');
    });
    drawer.addEventListener('drop', (ev) => {
      ev.preventDefault();
      dragDepth = 0;
      drawer.classList.remove('is-dragover', 'fg-drop-active');
      const composerEl = drawer.querySelector('#agent-composer');
      if (composerEl && !window.fgMotion?.prefersReducedMotion?.()) {
        composerEl.classList.remove('fg-drop-settled');
        void composerEl.offsetWidth;
        composerEl.classList.add('fg-drop-settled');
        setTimeout(() => composerEl.classList.remove('fg-drop-settled'), 320);
      }
      const dropped = ev.dataTransfer && ev.dataTransfer.files ? Array.from(ev.dataTransfer.files).filter(f => /^image\//i.test(f.type || '')) : [];
      if (dropped.length) {
        addPendingFiles(dropped);
        notify(
          dropped.length >= 2
            ? `已载入 ${dropped.length} 张叶片影像，点击发送即可开启多图+土壤联合会诊`
            : `已载入叶片影像「${dropped[0].name}」（可再拖入最多 5 张开启多图会诊）`,
        );
      }
    });
  }

  function buildPaletteCommands() {
    const cmds = [
      // 1. Agent & Presentation Actions
      { group: '智能体与演示控制', title: '打开 / 切换 AI 农艺副驾驶', sub: '多步 SSE 流式工具编排 + 多图会诊 + 48h 联防排班', kbd: 'Ctrl+J', run: () => setOpen(true) },
      { group: '智能体与演示控制', title: '地块复检助手（补拍与可比性核查）', sub: '只读核查已处理地块的补拍清单、前后原图证据与人工/算法判定', kbd: 'Recheck', run: () => { setOpen(true); sendMessage('昨天处理过的地块，今天哪些需要补拍？为什么？'); } },
      { group: '智能体与演示控制', title: '多图会诊 + 土壤缺素联合处方', sub: '鉴别真菌侵染与 N/Zn/B/Fe 缺素，起草杀菌剂+叶面微肥联施单', kbd: 'Joint', run: () => { setOpen(true); sendMessage('请结合 1 号小麦田的土壤微素档案与近期病害情况，做一次侵染性病害与缺素鉴别，并起草杀菌剂+叶面微肥联合处方。'); } },
      { group: '智能体与演示控制', title: '48h 多田块协同联防排班规划', sub: '统筹未来 48h 气象窗口、无人机航次、电池与药箱补给', kbd: 'Fleet', run: () => { setOpen(true); sendMessage('结合未来 48 小时逐小时气象预报，帮我统筹规划所有监测区的无人机联防飞防航次、电池与药箱补给，并生成批量排班审批单。'); } },
      { group: '智能体与演示控制', title: '启动语音问诊（中文语音转指令）', sub: '打开 AI 副驾驶并调用 Web Speech API 麦克风', kbd: 'Voice', run: () => { setOpen(true); setTimeout(toggleVoiceRecognition, 180); } },
      { group: '智能体与演示控制', title: '进入 / 退出 16:9 汇报指挥大屏', sub: '答辩投影总控大屏（矢量农田热力图 + 适飞遥测）', kbd: 'Alt+P', run: () => { const b = document.getElementById('command-toggle'); if (b) b.click(); } },
      { group: '智能体与演示控制', title: '启动 7 步只读分步演示（G4）', sub: '采集→作物路由→病害识别→图鉴→复核→Agent解读→通知归档（零写入）', kbd: 'Demo', run: () => { if (typeof window.fgStartGuidedDemo === 'function') window.fgStartGuidedDemo(0); } },
      { group: '智能体与演示控制', title: '切换深色 / 强光投影浅色主题', sub: 'Linear 精密农艺双主题一键切换', kbd: 'Theme', run: () => { const b = document.getElementById('theme-toggle'); if (b) b.click(); } },
      { group: '智能体与演示控制', title: '刷新主动巡检预警扫描', sub: '立即复查气象红线、重度病害、摄像头告警与复检到期', kbd: 'Alerts', run: async () => { await refreshProactiveAlerts(); setOpen(true); const p = document.getElementById('agent-alerts-panel'); if (p) p.open = true; } },
      // 2. Workbench Module Navigation
      { group: '工作台模块跳转', title: '系统工作流程 (3D)', sub: 'Three.js 农田闭环流程动效展示', kbd: '#showcase', run: () => { location.hash = '#showcase'; } },
      { group: '工作台模块跳转', title: '环境感知与适飞总览', sub: '电子农田热力图、气象土壤适飞决策 (HGB+MLP v3.0)', kbd: '#cockpit', run: () => { location.hash = '#cockpit'; } },
      { group: '工作台模块跳转', title: '航拍采集与回传', sub: '本地批量上传、手机扫码、外接/RTSP 实时摄像头巡检', kbd: '#upload', run: () => { location.hash = '#upload'; } },
      { group: '工作台模块跳转', title: '智能路由与复核', sub: 'ONNX 路由、温度校准、OOD 拒识与人工复核', kbd: '#routes', run: () => { location.hash = '#routes'; } },
      { group: '工作台模块跳转', title: '分级配药与闭环复检', sub: '合规处方、A4 PDF 报告、复检 Before/After 拉帘滑块', kbd: '#closedloop', run: () => { location.hash = '#closedloop'; } },
      { group: '工作台模块跳转', title: '模型注册中心', sub: 'YOLOv8n-cls v2 ONNX 与病斑检测插件管理', kbd: '#registry', run: () => { location.hash = '#registry'; } },
      { group: '工作台模块跳转', title: '病害知识档案', sub: '20 类小麦/玉米/大豆病害症状与药剂轮换档案', kbd: '#calendar', run: () => { location.hash = '#calendar'; } },
      { group: '工作台模块跳转', title: '数据与闭环分析', sub: '识别分布、复检防效曲线与主动学习纠偏队列', kbd: '#analytics', run: () => { location.hash = '#analytics'; } },
      { group: '工作台模块跳转', title: '权限与系统治理', sub: 'RBAC 角色管理、SQLite 在线热备份与审计日志', kbd: '#governance', run: () => { location.hash = '#governance'; } },
    ];

    // 3. Dynamic Farmland Zones
    const zList = (Array.isArray(window.v2Zones) && window.v2Zones.length) ? window.v2Zones : state.paletteZones;
    for (const z of zList.slice(0, 6)) {
      const zName = z.name || z.id;
      cmds.push({
        group: '监测地块 AI 快捷研判',
        title: `研判 ${zName} 适飞与病害态势`,
        sub: `唤起 AI 副驾驶评估 ${zName}（${z.crop || '-'}）并校核施药安全`,
        kbd: z.id,
        run: () => { setOpen(true); setTimeout(() => sendMessage(`帮我评估 ${zName} 今天适不适合飞防打药，并查询近期病害严重度与合规处方建议。`), 120); },
      });
    }

    // 4. Preset AI Copilot Prompts
    const quick = (state.status && state.status.quick_prompts) || [
      { label: '巡检态势日报', prompt: '帮我汇总所有监测区今天的气象适飞状态、待复核病害和闭环工单进度。' },
      { label: '导出含 AI 摘要的 PDF 处方报告', prompt: '导出最新处方 PDF 审计报告' },
    ];
    for (const q of quick) {
      cmds.push({
        group: 'AI 副驾驶快捷指令',
        title: `AI：${q.label}`,
        sub: q.prompt,
        kbd: 'Agent',
        run: () => { setOpen(true); setTimeout(() => sendMessage(q.prompt), 120); },
      });
    }
    cmds.push({
      group: 'AI 副驾驶快捷指令',
      title: 'AI：导出含副驾驶研判摘要的 PDF 审计报告',
      sub: '定位最新处方记录并生成附带 AI 综合研判与复检建议的 A4 PDF',
      kbd: 'PDF',
      run: () => { setOpen(true); setTimeout(() => sendMessage('导出最新处方 PDF 审计报告'), 120); },
    });
    return cmds;
  }

  function filteredPaletteCommands() {
    const q = state.paletteQuery.trim().toLowerCase();
    const all = buildPaletteCommands();
    if (!q) return all;
    return all.filter(c => (
      c.title.toLowerCase().includes(q)
      || c.sub.toLowerCase().includes(q)
      || c.group.toLowerCase().includes(q)
      || String(c.kbd || '').toLowerCase().includes(q)
    ));
  }

  function renderPaletteList() {
    const listEl = document.getElementById('fg-palette-list');
    if (!listEl) return;
    const items = filteredPaletteCommands();
    if (!items.length) {
      listEl.innerHTML = '<div class="fg-palette-empty">未找到匹配命令，按 Enter 可直接交由 AI 副驾驶处理该问题</div>';
      return;
    }
    state.paletteIndex = Math.max(0, Math.min(state.paletteIndex, items.length - 1));
    let html = '';
    let lastGroup = '';
    items.forEach((item, idx) => {
      if (item.group !== lastGroup) {
        lastGroup = item.group;
        html += `<div class="fg-palette-group">${esc(item.group)}</div>`;
      }
      html += `
        <button type="button" class="fg-palette-item ${idx === state.paletteIndex ? 'is-active' : ''}" data-pal-idx="${idx}">
          <div class="fg-palette-item-main">
            <strong>${esc(item.title)}</strong>
            <small>${esc(item.sub)}</small>
          </div>
          <kbd>${esc(item.kbd || '↵')}</kbd>
        </button>`;
    });
    listEl.innerHTML = html;
    const active = listEl.querySelector('.fg-palette-item.is-active');
    if (active && typeof active.scrollIntoView === 'function') {
      active.scrollIntoView({ block: 'nearest' });
    }
  }

  function setPaletteOpen(flag) {
    state.paletteOpen = Boolean(flag);
    const wrap = document.getElementById('fg-palette-backdrop');
    const inp = document.getElementById('fg-palette-input');
    if (!wrap) return;
    wrap.classList.toggle('is-open', state.paletteOpen);
    if (state.paletteOpen) {
      state.paletteQuery = '';
      state.paletteIndex = 0;
      if (inp) inp.value = '';
      if (!state.paletteZones.length && !(Array.isArray(window.v2Zones) && window.v2Zones.length)) {
        agentFetch('/api/zones').then(z => {
          if (Array.isArray(z)) { state.paletteZones = z; renderPaletteList(); }
        }).catch(() => {});
      }
      renderPaletteList();
      setTimeout(() => { if (inp) inp.focus(); }, 40);
    }
  }

  function runPaletteSelection() {
    const items = filteredPaletteCommands();
    if (!items.length) {
      const q = state.paletteQuery.trim();
      setPaletteOpen(false);
      if (q) { setOpen(true); setTimeout(() => sendMessage(q), 120); }
      return;
    }
    const chosen = items[state.paletteIndex] || items[0];
    setPaletteOpen(false);
    if (chosen && typeof chosen.run === 'function') chosen.run();
  }

  function buildCommandPalette() {
    if (document.getElementById('fg-palette-backdrop')) return;
    const wrap = document.createElement('div');
    wrap.id = 'fg-palette-backdrop';
    wrap.className = 'fg-palette-backdrop';
    wrap.innerHTML = `
      <div class="fg-palette-modal" role="dialog" aria-modal="true" aria-label="全局命令面板">
        <div class="fg-palette-head">
          <span class="agent-brand-icon">${SEARCH_SVG}</span>
          <input id="fg-palette-input" class="fg-palette-input" type="text" placeholder="搜索模块、监测区、AI 指令，或直接输入问题回车提问…">
          <kbd>Esc</kbd>
        </div>
        <div id="fg-palette-list" class="fg-palette-list"></div>
        <div class="fg-palette-foot">
          <span>↑↓ 选择 · Enter 执行 · Esc 关闭</span>
          <span>FieldGuardian v4.3 命令面板</span>
        </div>
      </div>`;
    document.body.appendChild(wrap);

    wrap.addEventListener('click', (ev) => {
      if (ev.target === wrap) setPaletteOpen(false);
    });
    const inp = wrap.querySelector('#fg-palette-input');
    inp.addEventListener('input', () => {
      state.paletteQuery = inp.value;
      state.paletteIndex = 0;
      renderPaletteList();
    });
    inp.addEventListener('keydown', (ev) => {
      const items = filteredPaletteCommands();
      if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        state.paletteIndex = items.length ? (state.paletteIndex + 1) % items.length : 0;
        renderPaletteList();
      } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        state.paletteIndex = items.length ? (state.paletteIndex - 1 + items.length) % items.length : 0;
        renderPaletteList();
      } else if (ev.key === 'Enter') {
        ev.preventDefault();
        runPaletteSelection();
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        setPaletteOpen(false);
      }
    });
    wrap.querySelector('#fg-palette-list').addEventListener('click', (ev) => {
      const btn = ev.target.closest('[data-pal-idx]');
      if (!btn) return;
      state.paletteIndex = Number(btn.dataset.palIdx);
      runPaletteSelection();
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    buildShell();
    const toggleBtn = document.getElementById('agent-toggle');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => setOpen(!state.open));
    }
    const fabBtn = document.getElementById('fg-agent-fab');
    if (fabBtn) {
      fabBtn.addEventListener('click', () => setOpen(!state.open));
    }
    const palBtn = document.getElementById('cmd-palette-toggle');
    if (palBtn) {
      palBtn.addEventListener('click', () => setPaletteOpen(!state.paletteOpen));
    }
    refreshProactiveAlerts();
    setInterval(refreshProactiveAlerts, 60000);

    document.addEventListener('keydown', (ev) => {
      const key = ev.key.toLowerCase();
      if ((ev.ctrlKey || ev.metaKey) && key === 'k') {
        ev.preventDefault();
        setPaletteOpen(!state.paletteOpen);
      } else if ((ev.ctrlKey || ev.metaKey) && key === 'j') {
        ev.preventDefault();
        if (state.paletteOpen) setPaletteOpen(false);
        setOpen(!state.open);
      } else if (ev.key === 'Escape') {
        if (state.paletteOpen) setPaletteOpen(false);
        else if (state.open) { stopVoiceRecognition(); setOpen(false); }
      }
    });
  });

  window.fgAgent = {
    open: () => setOpen(true),
    close: () => { stopVoiceRecognition(); setOpen(false); },
    ask: (prompt) => {
      setOpen(true);
      setTimeout(() => sendMessage(prompt), 120);
    },
    refreshAlerts: refreshProactiveAlerts,
    startVoice: () => { setOpen(true); setTimeout(toggleVoiceRecognition, 180); },
  };
  window.fgPalette = {
    open: () => setPaletteOpen(true),
    close: () => setPaletteOpen(false),
    toggle: () => setPaletteOpen(!state.paletteOpen),
  };
})();
