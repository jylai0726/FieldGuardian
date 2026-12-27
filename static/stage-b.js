/* Stage B Enhancements: Precision Farmland Vector GIS Heatmap, Command Center 16:9 Overlay, and Before/After Reinspection Slider */
(() => {
  const CROP_ZH = { wheat: '小麦', corn: '玉米', soybean: '大豆' };
  const SEV_LABELS = ['健康', '轻度', '中度', '重度', '极重度'];
  const GRADE_CLS = { A: 'excellent', B: 'good', C: 'warn', D: 'stop' };

  let selectedZoneId = null;
  let cmdOpen = false;
  let cmdClockTimer = null;

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function safeApi(url) {
    const resp = await fetch(url, { credentials: 'same-origin' });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `请求失败 (${resp.status})`);
    return data;
  }

  /* ================= 1. Precision Farmland Vector GIS Heatmap ================= */
  const PARCEL_SLOTS = [
    { poly: '68,46 292,38 308,144 58,150', cx: 184, cy: 96 },
    { poly: '326,38 566,44 554,148 334,144', cx: 446, cy: 94 },
    { poly: '586,48 784,56 774,154 576,148', cx: 680, cy: 102 },
    { poly: '72,174 306,170 296,266 64,260', cx: 185, cy: 218 },
    { poly: '332,170 558,174 568,264 324,266', cx: 446, cy: 218 },
    { poly: '580,174 776,178 786,262 590,264', cx: 682, cy: 220 },
  ];

  function buildFarmlandSvg(zones, activeId) {
    const parcels = (zones || []).slice(0, 6).map((z, idx) => {
      const slot = PARCEL_SLOTS[idx];
      const sev = z.latest_severity;
      const lvl = sev ? Math.max(0, Math.min(4, Number(sev.effective_level ?? sev.severity_level ?? 0))) : 0;
      const grade = (z.latest_assessment || {}).grade || '-';
      const wind = (z.latest_reading || {}).wind_speed_ms ?? '-';
      const sel = z.id === activeId ? ' is-selected' : '';
      const diseaseTxt = sev ? `${sev.primary_target} · ${SEV_LABELS[lvl] || lvl + '级'}` : '暂无病害报告 · 正常巡测';
      return `
        <g class="gis-parcel sev-${lvl}${sel}" data-gis-zone="${esc(z.id)}" tabindex="0" role="button" aria-label="${esc(z.name)}">
          <polygon class="gis-parcel-poly" points="${slot.poly}" />
          <text class="gis-parcel-title" x="${slot.cx}" y="${slot.cy - 12}" text-anchor="middle">${esc(z.name)}</text>
          <text class="gis-parcel-sub" x="${slot.cx}" y="${slot.cy + 6}" text-anchor="middle">${esc(CROP_ZH[z.crop] || z.crop || '作物')} · ${esc(z.area_mu)}亩 · 适飞 ${esc(grade)}级</text>
          <text class="gis-parcel-tag" x="${slot.cx}" y="${slot.cy + 24}" text-anchor="middle">${esc(diseaseTxt)} · 风${esc(wind)}m/s</text>
        </g>`;
    }).join('');

    const routes = (zones || []).slice(0, 6).map((_z, idx) => {
      const s = PARCEL_SLOTS[idx];
      return `<line class="gis-route-line" x1="420" y1="22" x2="${s.cx}" y2="${s.cy - 34}" />`;
    }).join('');

    return `
      <svg class="gis-svg" viewBox="0 0 840 290" role="img" aria-label="电子农田矢量地块热力态势图">
        <g class="gis-bg-grid">
          <line x1="0" y1="60" x2="840" y2="60" /><line x1="0" y1="120" x2="840" y2="120" />
          <line x1="0" y1="180" x2="840" y2="180" /><line x1="0" y1="240" x2="840" y2="240" />
          <line x1="140" y1="0" x2="140" y2="290" /><line x1="280" y1="0" x2="280" y2="290" />
          <line x1="420" y1="0" x2="420" y2="290" /><line x1="560" y1="0" x2="560" y2="290" />
          <line x1="700" y1="0" x2="700" y2="290" />
        </g>
        <path class="gis-contour" d="M 10 278 Q 220 245 430 272 T 830 256" />
        <path class="gis-canal" d="M 18 160 Q 260 156 440 162 T 824 166" />
        ${routes}
        ${parcels}
        <g transform="translate(420, 22)">
          <circle class="gis-base-ring" cx="0" cy="0" r="14" />
          <circle class="gis-base-dot" cx="0" cy="0" r="4.5" />
          <text class="gis-base-txt" x="20" y="4">无人机起降基地</text>
        </g>
      </svg>`;
  }

  function buildZoneDetailHtml(z) {
    if (!z) return '<div class="v2-muted">暂无启用监测地块。</div>';
    const r = z.latest_reading || {};
    const a = z.latest_assessment || {};
    const s = z.latest_severity;
    const lvl = s ? (s.effective_level ?? s.severity_level ?? 0) : 0;
    const gradeCls = GRADE_CLS[a.grade] || 'warn';
    const sevCls = lvl >= 3 ? 'stop' : (lvl === 2 ? 'warn' : 'excellent');
    return `
      <div>
        <div class="gis-detail-head">
          <div>
            <div class="v2-kicker">PARCEL TELEMETRY · ${esc(z.id)}</div>
            <strong>${esc(z.name)}</strong>
          </div>
          <span class="v2-grade-pill ${gradeCls}">适飞 ${esc(a.grade || '-')} 级 · ${esc(a.ml_score ?? '-')}分</span>
        </div>
        <div class="gis-detail-metrics v2-mt-md">
          <div class="gis-metric-tile"><small>当前病害态势</small><strong>${s ? `${esc(s.primary_target)} (${esc(SEV_LABELS[lvl] || lvl + '级')})` : '健康 / 待巡检'}</strong></div>
          <div class="gis-metric-tile"><small>地块面积 / 土壤</small><strong>${esc(z.area_mu)} 亩 · ${esc(z.soil_type || '潮土')} pH ${esc(z.soil_ph ?? '-')}</strong></div>
          <div class="gis-metric-tile"><small>实时温湿度</small><strong>${esc(r.air_temp_c ?? '-')}℃ / ${esc(r.air_humidity_pct ?? '-')}%</strong></div>
          <div class="gis-metric-tile"><small>风速 / 阵风 / 降雨</small><strong>${esc(r.wind_speed_ms ?? '-')} / ${esc(r.wind_gust_ms ?? '-')} m/s · ${esc(r.rainfall_mm ?? 0)}mm</strong></div>
        </div>
        <div class="v2-badges-wrap">
          <span class="v2-grade-pill ${sevCls}">${s ? `病情指数 DI ${esc(s.disease_index ?? '-')}` : '无活跃病害告警'}</span>
          <span class="badge">${a.hard_gate_passed ? '硬安全阈值通过' : '气象硬阈值拦截'}</span>
        </div>
      </div>
      <div class="gis-detail-actions">
        <button type="button" class="btn primary" data-gis-ask="${esc(z.name)}">✦ 问 AI 副驾驶诊治该地块</button>
        <button type="button" class="btn" data-gis-goto="closedloop">进入配药闭环</button>
      </div>`;
  }

  function mountFarmlandMapInto(container, zones) {
    if (!container || !Array.isArray(zones) || !zones.length) return;
    if (!selectedZoneId || !zones.some(z => z.id === selectedZoneId)) {
      selectedZoneId = zones[0].id;
    }

    const renderMap = () => {
      const active = zones.find(z => z.id === selectedZoneId) || zones[0];
      container.innerHTML = `
        <div class="v2-card-head">
          <div>
            <div class="v2-kicker">PRECISION FARMLAND GIS HEATMAP</div>
            <h3>电子农田矢量地块热力态势图</h3>
          </div>
          <span class="badge demo">全离线矢量 · 点击地块联动 AI 副驾驶</span>
        </div>
        <div class="gis-layout">
          <div class="gis-stage">
            ${buildFarmlandSvg(zones, selectedZoneId)}
            <div class="gis-legend">
              <span class="gis-legend-item"><span class="gis-swatch sev-0"></span>0级 健康</span>
              <span class="gis-legend-item"><span class="gis-swatch sev-1"></span>1级 轻度</span>
              <span class="gis-legend-item"><span class="gis-swatch sev-2"></span>2级 中度预警</span>
              <span class="gis-legend-item"><span class="gis-swatch sev-3"></span>3-4级 重度告警</span>
            </div>
          </div>
          <div class="gis-detail">${buildZoneDetailHtml(active)}</div>
        </div>`;

      container.querySelectorAll('[data-gis-zone]').forEach(node => {
        const pick = () => {
          selectedZoneId = node.getAttribute('data-gis-zone');
          renderMap();
        };
        node.addEventListener('click', pick);
        node.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); } });
      });

      const askBtn = container.querySelector('[data-gis-ask]');
      if (askBtn) {
        askBtn.addEventListener('click', () => {
          const zName = askBtn.getAttribute('data-gis-ask');
          if (cmdOpen) setCommandOpen(false);
          if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
            window.fgAgent.ask(`帮我分析「${zName}」今天适不适合飞防打药，结合近期病害给出合规用药或复检建议。`);
          }
        });
      }

      const gotoBtn = container.querySelector('[data-gis-goto]');
      if (gotoBtn) {
        gotoBtn.addEventListener('click', () => {
          if (cmdOpen) setCommandOpen(false);
          location.hash = gotoBtn.getAttribute('data-gis-goto');
        });
      }
    };
    renderMap();
  }

  function injectCockpitFarmlandMap() {
    const page = document.querySelector('#main .v2-page');
    if (!page || !Array.isArray(window.v2Zones) || !window.v2Zones.length) return;
    if (document.getElementById('cockpit-gis-card')) return;
    const firstCard = page.querySelector('.v2-card');
    if (!firstCard) return;
    const gisCard = document.createElement('section');
    gisCard.id = 'cockpit-gis-card';
    gisCard.className = 'v2-card gis-card';
    firstCard.insertAdjacentElement('afterend', gisCard);
    mountFarmlandMapInto(gisCard, window.v2Zones);
  }

  /* ================= 2. CSP-Safe Before / After Reinspection Slider ================= */
  function buildLeafHeatmapVisual(side, di, ratio, photoId, targetName, gradeLabel) {
    const pct = Math.max(0, Math.min(100, Math.round((Number(ratio || 0) || (Number(di || 0) / 140)) * 100)));
    if (photoId) {
      return `<image href="/api/photos/${esc(photoId)}/file" x="0" y="0" width="600" height="320" preserveAspectRatio="xMidYMid slice" />`;
    }
    const isBefore = side === 'before';
    const bg = isBefore ? '#17120e' : '#0b1812';
    const leafFill = isBefore ? '#3d6b35' : '#25854b';
    const spots = isBefore
      ? [
          { cx: 215, cy: 132, rx: 34, ry: 18, c: '#f59e0b' },
          { cx: 295, cy: 162, rx: 46, ry: 22, c: '#ef4444' },
          { cx: 368, cy: 145, rx: 32, ry: 16, c: '#f97316' },
          { cx: 258, cy: 196, rx: 28, ry: 14, c: '#ef4444' },
          { cx: 342, cy: 195, rx: 36, ry: 15, c: '#f59e0b' },
          { cx: 412, cy: 170, rx: 22, ry: 12, c: '#ef4444' },
        ]
      : [
          { cx: 292, cy: 160, rx: 14, ry: 7, c: '#eab308' },
          { cx: 356, cy: 148, rx: 10, ry: 5, c: '#84cc16' },
        ];
    const spotSvg = spots.map(s => `<ellipse cx="${s.cx}" cy="${s.cy}" rx="${s.rx}" ry="${s.ry}" fill="${s.c}" fill-opacity="0.72" />`).join('');
    return `
      <rect x="0" y="0" width="600" height="320" fill="${bg}" />
      <path d="M 96 230 Q 250 75 510 132 Q 360 268 96 230 Z" fill="${leafFill}" stroke="#4ade80" stroke-opacity="0.4" stroke-width="2" />
      <path d="M 110 222 Q 290 165 492 138" fill="none" stroke="#bbf7d0" stroke-opacity="0.45" stroke-width="2" />
      ${spotSvg}
      <text x="300" y="294" text-anchor="middle" fill="#cbd5d0" font-size="12">${esc(targetName)} · ${esc(gradeLabel)} · 病斑估算 ${pct}%</text>`;
  }

  async function injectClosedLoopBeforeAfterSlider() {
    const page = document.querySelector('#main .v2-page');
    if (!page || document.getElementById('ba-efficacy-card')) return;
    if ((location.hash || '').replace(/^#/, '') !== 'closedloop') return;

    let evals = [];
    try {
      evals = await safeApi('/api/efficacy');
    } catch (_) {
      evals = [];
    }

    const items = Array.isArray(evals) && evals.length ? evals : [{
      id: 0,
      zone_name: '示范对照（执行闭环复检后自动替换为真实记录）',
      primary_target: '条锈病',
      pesticide_name: '戊唑醇悬浮剂 (430g/L)',
      moa_group: 'FRAC-3 (三唑类)',
      before_di: 58.0,
      after_di: 14.2,
      before_grade: '重度',
      after_grade: '轻度',
      before_ratio: 0.28,
      after_ratio: 0.05,
      reduction_rate_pct: 75.5,
      verdict: '防效显著（示例对照）',
      before_photo_id: null,
      after_photo_id: null,
    }];

    let currentIdx = 0;
    const card = document.createElement('section');
    card.id = 'ba-efficacy-card';
    card.className = 'v2-card ba-card';
    page.prepend(card);

    const renderSlider = () => {
      const ev = items[currentIdx] || items[0];
      const clipId = `ba-clip-${ev.id}`;
      const selector = items.length > 1
        ? `<select id="ba-eval-select" class="v2-route-select" aria-label="选择防效评估记录">${items.map((it, i) => `<option value="${i}" ${i === currentIdx ? 'selected' : ''}>评估 #${it.id} · ${esc(it.zone_name)} · ${esc(it.primary_target)} (-${it.reduction_rate_pct}%)</option>`).join('')}</select>`
        : `<span class="badge green">${esc(ev.verdict || '闭环量化对比')}</span>`;

      card.innerHTML = `
        <div class="v2-card-head">
          <div>
            <div class="v2-kicker">CLOSED-LOOP EFFICACY COMPARATOR</div>
            <h3>施药前后复检疗效 Before / After 对比滑块</h3>
          </div>
          ${selector}
        </div>
        <div class="ba-layout">
          <div class="ba-viewport">
            <svg class="ba-svg" viewBox="0 0 600 320" role="img" aria-label="施药前后叶片病斑对比视图">
              <defs>
                <clipPath id="${clipId}">
                  <rect id="ba-clip-rect" x="0" y="0" width="300" height="320" />
                </clipPath>
              </defs>
              <g>${buildLeafHeatmapVisual('after', ev.after_di, ev.after_ratio, ev.after_photo_id, ev.primary_target, ev.after_grade)}</g>
              <g clip-path="url(#${clipId})">${buildLeafHeatmapVisual('before', ev.before_di, ev.before_ratio, ev.before_photo_id, ev.primary_target, ev.before_grade)}</g>
              <rect class="ba-tag-bg" x="14" y="14" width="152" height="28" rx="6" />
              <text class="ba-tag-txt" x="24" y="32">施药前 · DI ${esc(ev.before_di)} (${esc(ev.before_grade)})</text>
              <rect class="ba-tag-bg" x="434" y="14" width="152" height="28" rx="6" />
              <text class="ba-tag-txt" x="444" y="32">复检后 · DI ${esc(ev.after_di)} (${esc(ev.after_grade)})</text>
              <line id="ba-divider-line" class="ba-divider-line" x1="300" y1="0" x2="300" y2="320" />
              <circle id="ba-handle-circle" class="ba-handle-circle" cx="300" cy="160" r="16" />
              <text id="ba-handle-arrows" class="ba-handle-arrows" x="300" y="164" text-anchor="middle">⇄</text>
            </svg>
            <div class="ba-slider-bar">
              <span>施药前</span>
              <input id="ba-range" class="ba-range" type="range" min="0" max="100" value="50" aria-label="拖动对比施药前后病斑变化">
              <span>复检后</span>
            </div>
          </div>
          <div class="ba-summary-box">
            <div class="ba-delta-hero">
              <small>量化病情指数下降率（${esc(ev.zone_name)}）</small>
              <strong>-${esc(ev.reduction_rate_pct)}%</strong>
            </div>
            <div class="ba-compare-grid">
              <div class="ba-stat before"><small>施药前病情指数 (DI)</small><strong>${esc(ev.before_di)} · ${esc(ev.before_grade)}</strong></div>
              <div class="ba-stat after"><small>复检后病情指数 (DI)</small><strong>${esc(ev.after_di)} · ${esc(ev.after_grade)}</strong></div>
            </div>
            <div class="v2-subcard">
              <div class="v2-kicker">TREATMENT RECORD</div>
              <p class="v2-summary"><strong>靶标病害：</strong>${esc(ev.primary_target)} · <strong>施用药剂：</strong>${esc(ev.pesticide_name)}</p>
              <p class="v2-muted">作用机理：${esc(ev.moa_group || '-')} · 判定结论：${esc(ev.verdict || '-')}</p>
            </div>
          </div>
        </div>`;

      const range = card.querySelector('#ba-range');
      const clipRect = card.querySelector('#ba-clip-rect');
      const divLine = card.querySelector('#ba-divider-line');
      const handleCircle = card.querySelector('#ba-handle-circle');
      const handleArrows = card.querySelector('#ba-handle-arrows');

      const updateSplit = (pct) => {
        const x = Math.round((Number(pct) / 100) * 600);
        if (clipRect) clipRect.setAttribute('width', String(x));
        if (divLine) { divLine.setAttribute('x1', String(x)); divLine.setAttribute('x2', String(x)); }
        if (handleCircle) handleCircle.setAttribute('cx', String(x));
        if (handleArrows) handleArrows.setAttribute('x', String(x));
      };
      if (range) range.addEventListener('input', () => updateSplit(range.value));

      const sel = card.querySelector('#ba-eval-select');
      if (sel) {
        sel.addEventListener('change', () => {
          currentIdx = Number(sel.value) || 0;
          renderSlider();
        });
      }
    };
    renderSlider();
  }

  /* ================= 3. Command Center 16:9 Presentation Mode ================= */
  function ensureCommandOverlay() {
    let ov = document.getElementById('cmd-overlay');
    if (ov) return ov;
    ov = document.createElement('div');
    ov.id = 'cmd-overlay';
    ov.className = 'cmd-overlay';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-label', '农田卫士智慧指挥大屏');
    ov.innerHTML = `
      <div class="cmd-topbar">
        <div class="cmd-title-group">
          <span class="badge green">LIVE COMMAND</span>
          <strong>农田卫士 · 智慧植保 16:9 汇报指挥大屏</strong>
        </div>
        <div class="v2-row">
          <span id="cmd-clock" class="cmd-clock">--:--:--</span>
          <button type="button" class="btn" id="cmd-refresh-btn">刷新态势</button>
          <button type="button" class="btn primary" id="cmd-open-agent-btn">✦ 唤起 AI 副驾驶</button>
          <button type="button" class="btn danger" id="cmd-exit-btn">退出大屏 (Esc)</button>
        </div>
      </div>
      <div class="cmd-grid">
        <div class="cmd-col">
          <div class="cmd-kpi-row" id="cmd-kpi-row"></div>
          <div class="cmd-panel" id="cmd-gis-mount"></div>
        </div>
        <div class="cmd-col">
          <div class="cmd-panel">
            <div class="cmd-panel-head">
              <h3>多区气象与适飞遥测</h3>
              <span class="badge demo" id="cmd-model-tag">flight-hgb-mlp-v3.0</span>
            </div>
            <div class="cmd-zone-list" id="cmd-zone-list"></div>
          </div>
          <div class="cmd-panel">
            <div class="cmd-panel-head">
              <h3>AI 农艺副驾驶快捷指挥</h3>
              <span class="badge green">双引擎就绪</span>
            </div>
            <div class="cmd-agent-quick" id="cmd-agent-quick"></div>
          </div>
        </div>
      </div>`;
    document.body.appendChild(ov);

    ov.querySelector('#cmd-exit-btn').addEventListener('click', () => setCommandOpen(false));
    ov.querySelector('#cmd-refresh-btn').addEventListener('click', () => refreshCommandData());
    ov.querySelector('#cmd-open-agent-btn').addEventListener('click', () => {
      setCommandOpen(false);
      if (window.fgAgent) window.fgAgent.open();
    });
    return ov;
  }

  async function refreshCommandData() {
    const ov = ensureCommandOverlay();
    try {
      const [cockpit, agentSt] = await Promise.all([
        safeApi('/api/v2/cockpit'),
        safeApi('/api/agent/status'),
      ]);
      const zones = cockpit.zones || [];
      const c = cockpit.counts || {};
      const fm = cockpit.flight_model || {};
      ov.querySelector('#cmd-model-tag').textContent = `${fm.model_version || 'flight-hgb-mlp-v3.0'} · ${fm.test_accuracy ? (fm.test_accuracy * 100).toFixed(1) + '%' : '94.2%'}`;

      ov.querySelector('#cmd-kpi-row').innerHTML = `
        <div class="cmd-kpi good"><small>当前适飞区域 (A/B)</small><strong>${c.zones_flyable || 0} / ${c.zones_total || 0}</strong></div>
        <div class="cmd-kpi accent"><small>活跃视觉/检测模型</small><strong>${c.active_models || 0}</strong></div>
        <div class="cmd-kpi warn"><small>待审批处方 / 复检</small><strong>${c.pending_prescriptions || 0} / ${c.pending_followups || 0}</strong></div>
        <div class="cmd-kpi"><small>Agent 领域工具数</small><strong>${(agentSt.tools || []).length}</strong></div>`;

      mountFarmlandMapInto(ov.querySelector('#cmd-gis-mount'), zones);

      ov.querySelector('#cmd-zone-list').innerHTML = zones.map(z => {
        const r = z.latest_reading || {};
        const a = z.latest_assessment || {};
        const cls = GRADE_CLS[a.grade] || 'warn';
        return `
          <div class="cmd-zone-row">
            <div>
              <strong>${esc(z.name)}</strong>
              <div class="v2-muted">${esc(r.air_temp_c ?? '-')}℃ · 湿 ${esc(r.air_humidity_pct ?? '-')}% · 风 ${esc(r.wind_speed_ms ?? '-')}m/s · ${esc(z.soil_type || '潮土')}</div>
            </div>
            <span class="v2-grade-pill ${cls}">${esc(a.grade || '-')}级 · ${esc(a.ml_score ?? '-')}分</span>
          </div>`;
      }).join('');

      const qBox = ov.querySelector('#cmd-agent-quick');
      qBox.innerHTML = (agentSt.quick_prompts || []).map((q, i) => (
        `<button type="button" class="btn" data-cmd-prompt="${i}">✦ ${esc(q.label)}</button>`
      )).join('');
      qBox.querySelectorAll('[data-cmd-prompt]').forEach(btn => {
        btn.addEventListener('click', () => {
          const item = (agentSt.quick_prompts || [])[Number(btn.getAttribute('data-cmd-prompt'))];
          if (item && window.fgAgent) {
            setCommandOpen(false);
            window.fgAgent.ask(item.prompt);
          }
        });
      });
    } catch (err) {
      if (typeof window.toast === 'function') window.toast(err.message, true);
    }
  }

  function setCommandOpen(flag) {
    cmdOpen = Boolean(flag);
    const ov = ensureCommandOverlay();
    ov.classList.toggle('is-open', cmdOpen);
    if (cmdClockTimer) { clearInterval(cmdClockTimer); cmdClockTimer = null; }
    if (cmdOpen) {
      const tickClock = () => {
        const el = document.getElementById('cmd-clock');
        if (el) el.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
      };
      tickClock();
      cmdClockTimer = setInterval(tickClock, 1000);
      refreshCommandData();
    }
  }

  /* ================= Automatic Mount Observer ================= */
  document.addEventListener('DOMContentLoaded', () => {
    const cmdBtn = document.getElementById('command-toggle');
    if (cmdBtn) {
      cmdBtn.addEventListener('click', () => setCommandOpen(!cmdOpen));
    }

    document.addEventListener('keydown', ev => {
      if (ev.altKey && ev.key.toLowerCase() === 'p') {
        ev.preventDefault();
        setCommandOpen(!cmdOpen);
      } else if (ev.key === 'Escape' && cmdOpen) {
        setCommandOpen(false);
      }
    });

    const mainEl = document.getElementById('main');
    if (mainEl) {
      const observer = new MutationObserver(() => {
        const hash = (location.hash || '#cockpit').replace(/^#/, '') || 'cockpit';
        if (hash === 'cockpit') injectCockpitFarmlandMap();
        if (hash === 'closedloop') injectClosedLoopBeforeAfterSlider();
      });
      observer.observe(mainEl, { childList: true, subtree: false });
    }
  });

  window.fgStageB = {
    openCommandCenter: () => setCommandOpen(true),
    closeCommandCenter: () => setCommandOpen(false),
  };
})();
