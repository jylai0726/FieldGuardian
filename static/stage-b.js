/* Stage B Enhancements: Precision Farmland Vector GIS Heatmap, Upgraded Dual-Theme 16:9 Live Command Center (1s Tick), and Before/After Reinspection Slider */
(() => {
  const CROP_ZH = { wheat: '小麦', corn: '玉米', soybean: '大豆' };
  const SEV_LABELS = ['健康', '轻度', '中度', '重度', '极重度'];
  const GRADE_CLS = { A: 'excellent', B: 'good', C: 'warn', D: 'stop' };
  const TICK_INTERVAL_MS = 1000;

  let selectedZoneId = null;
  let cmdOpen = false;
  let cmdPaused = false;
  let cmdClockTimer = null;
  let cmdCountdownTimer = null;
  let cmdNextTickAt = 0;
  let cmdTickCount = 0;
  let cmdTickBusy = false;

  // Live state for Command Center
  let cmdZones = [];
  let cmdCounts = {};
  let cmdFlightModel = {};
  let cmdAgentStatus = {};
  let cmdAlerts = { alerts: [], critical_count: 0, warning_count: 0 };
  let cmdCameraStatus = {};
  let cmdModelsReport = {};
  let cmdDeltas = {};
  let cmdHistoryByZone = {};
  let cmdEventFeed = [];
  let cmdLastNumeric = {};

  // ECharts instances
  let cmdTrendChart = null;
  let cmdGaugeChart = null;
  let cmdRadarChart = null;

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') || '' : '';
  }

  function currentThemeMode() {
    if (window.fgTheme && typeof window.fgTheme.get === 'function') {
      return window.fgTheme.get();
    }
    return document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
  }

  function chartPalette() {
    const isLight = currentThemeMode() === 'light';
    return isLight
      ? {
          isLight: true,
          text: '#1d1d1f',
          sub: '#63636c',
          axis: 'rgba(15, 23, 42, 0.16)',
          split: 'rgba(15, 23, 42, 0.075)',
          tooltipBg: 'rgba(255, 255, 255, 0.94)',
          tooltipBorder: 'rgba(15, 23, 42, 0.12)',
          accent: '#007aff',
          accentFillTop: 'rgba(0, 122, 255, 0.24)',
          accentFillBot: 'rgba(0, 122, 255, 0.02)',
          blue: '#3291ff',
          blueFillTop: 'rgba(50, 145, 255, 0.20)',
          blueFillBot: 'rgba(50, 145, 255, 0.02)',
          amber: '#d97706',
          red: '#e02f52',
          green: '#149a68',
          gaugeTrack: '#e6eaf2',
          radarSplit: ['rgba(0, 122, 255, 0.03)', 'rgba(0, 122, 255, 0.07)'],
        }
      : {
          isLight: false,
          text: '#f5f5f7',
          sub: '#989aa6',
          axis: 'rgba(255, 255, 255, 0.18)',
          split: 'rgba(255, 255, 255, 0.07)',
          tooltipBg: 'rgba(24, 26, 34, 0.94)',
          tooltipBorder: 'rgba(255, 255, 255, 0.18)',
          accent: '#5aa8ff',
          accentFillTop: 'rgba(50, 145, 255, 0.30)',
          accentFillBot: 'rgba(50, 145, 255, 0.02)',
          blue: '#7ac0ff',
          blueFillTop: 'rgba(122, 192, 255, 0.24)',
          blueFillBot: 'rgba(122, 192, 255, 0.02)',
          amber: '#fbbf24',
          red: '#fb7185',
          green: '#34d399',
          gaugeTrack: 'rgba(255, 255, 255, 0.12)',
          radarSplit: ['rgba(50, 145, 255, 0.04)', 'rgba(50, 145, 255, 0.09)'],
        };
  }

  async function safeApi(url, opts = {}) {
    const resp = await fetch(url, { credentials: 'same-origin', ...opts });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `请求失败 (${resp.status})`);
    return data;
  }

  async function safePost(url, body = {}) {
    return safeApi(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': csrfToken(),
      },
      body: JSON.stringify(body),
    });
  }

  function shortTime(d = new Date()) {
    return d.toLocaleTimeString('zh-CN', { hour12: false });
  }

  function animateNumber(el, fromVal, toVal, formatter, duration = 420) {
    if (!el) return;
    if (window.fgMotion?.rollNumberFromValue) {
      window.fgMotion.rollNumberFromValue(el, fromVal, toVal, formatter, {
        key: el.id || '',
        duration,
        flash: true,
      });
      return;
    }
    const start = Number(fromVal);
    const end = Number(toVal);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start === end) {
      el.textContent = formatter(end);
      return;
    }
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = formatter(start + (end - start) * eased);
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function flashNode(el) {
    if (!el) return;
    el.classList.remove('is-tick-flash');
    void el.offsetWidth;
    el.classList.add('is-tick-flash');
  }

  function deltaBadge(val, unit = '', decimals = 1, invertGood = false) {
    const num = Number(val);
    if (!Number.isFinite(num) || Math.abs(num) < 0.005) {
      return '<span class="cmd-delta-pill flat">持平</span>';
    }
    const up = num > 0;
    const cls = invertGood ? (up ? 'down' : 'up') : (up ? 'up' : 'down');
    const arrow = up ? '▲' : '▼';
    return `<span class="cmd-delta-pill ${cls}">${arrow} ${up ? '+' : ''}${num.toFixed(decimals)}${unit}</span>`;
  }

  /* ================= 1. Precision Farmland Vector GIS Heatmap ================= */
  const PARCEL_SLOTS_2 = [
    { poly: '56,74 396,64 410,226 42,234', cx: 226, cy: 150, pillW: 258 },
    { poly: '434,64 786,74 798,234 426,226', cx: 612, cy: 150, pillW: 258 },
  ];

  const PARCEL_SLOTS_6 = [
    { poly: '52,58 292,50 304,152 44,156', cx: 174, cy: 105, pillW: 210 },
    { poly: '320,50 546,54 538,154 326,152', cx: 432, cy: 104, pillW: 204 },
    { poly: '566,56 792,62 784,158 558,154', cx: 675, cy: 108, pillW: 204 },
    { poly: '56,178 298,174 288,268 48,262', cx: 172, cy: 222, pillW: 210 },
    { poly: '322,174 548,178 556,266 316,268', cx: 435, cy: 222, pillW: 204 },
    { poly: '568,178 788,182 796,264 576,266', cx: 682, cy: 223, pillW: 204 },
  ];

  function buildFarmlandSvg(zones, activeId) {
    const list = (zones || []).slice(0, 6);
    const slots = list.length <= 2 ? PARCEL_SLOTS_2 : PARCEL_SLOTS_6;
    const isWide = list.length <= 2;

    const parcels = list.map((z, idx) => {
      const slot = slots[idx];
      const sev = z.latest_severity;
      const lvl = sev ? Math.max(0, Math.min(4, Number(sev.effective_level ?? sev.severity_level ?? 0))) : 0;
      const a = z.latest_assessment || {};
      const r = z.latest_reading || {};
      const grade = a.grade || '-';
      const score = a.ml_score != null ? `${Number(a.ml_score).toFixed(0)}分` : '-';
      const wind = r.wind_speed_ms != null ? `${Number(r.wind_speed_ms).toFixed(2)}m/s` : '-';
      const temp = r.air_temp_c != null ? `${Number(r.air_temp_c).toFixed(1)}℃` : '-';
      const sel = z.id === activeId ? ' is-selected' : '';
      const sevLbl = SEV_LABELS[lvl] || `${lvl}级`;
      const diseaseTxt = sev
        ? (sev.primary_target === sevLbl ? sevLbl : `${sev.primary_target} · ${sevLbl}`)
        : '未检出病害 · 正常巡测';
      const yTitle = isWide ? slot.cy - 26 : slot.cy - 18;
      const ySub = isWide ? slot.cy + 2 : slot.cy + 2;
      const yTag = isWide ? slot.cy + 28 : slot.cy + 22;
      const pillX = slot.cx - slot.pillW / 2;
      const pillY = yTag - 14;
      return `
        <g class="gis-parcel sev-${lvl}${sel}" data-gis-zone="${esc(z.id)}" tabindex="0" role="button" aria-label="${esc(z.name)}">
          <polygon class="gis-parcel-poly" points="${slot.poly}" />
          <text class="gis-parcel-title" x="${slot.cx}" y="${yTitle}" text-anchor="middle">${esc(z.name)}</text>
          <text class="gis-parcel-sub" x="${slot.cx}" y="${ySub}" text-anchor="middle">${esc(CROP_ZH[z.crop] || z.crop || '作物')} · ${esc(z.area_mu)}亩 · 适飞 ${esc(grade)}级 (${esc(score)})</text>
          <rect class="gis-parcel-pill" x="${pillX}" y="${pillY}" width="${slot.pillW}" height="21" rx="10.5" />
          <text class="gis-parcel-tag" x="${slot.cx}" y="${yTag}" text-anchor="middle">${esc(diseaseTxt)} · ${esc(temp)} · 风${esc(wind)}</text>
        </g>`;
    }).join('');

    const routes = list.map((_z, idx) => {
      const s = slots[idx];
      const targetY = isWide ? s.cy - 54 : s.cy - 36;
      return `<line class="gis-route-line" x1="420" y1="26" x2="${s.cx}" y2="${targetY}" />`;
    }).join('');

    const canalY = isWide ? 256 : 164;
    return `
      <svg class="gis-svg" viewBox="0 0 840 286" role="img" aria-label="电子农田矢量地块热力态势图">
        <g class="gis-bg-grid">
          <line x1="0" y1="58" x2="840" y2="58" /><line x1="0" y1="116" x2="840" y2="116" />
          <line x1="0" y1="174" x2="840" y2="174" /><line x1="0" y1="232" x2="840" y2="232" />
          <line x1="140" y1="0" x2="140" y2="286" /><line x1="280" y1="0" x2="280" y2="286" />
          <line x1="420" y1="0" x2="420" y2="286" /><line x1="560" y1="0" x2="560" y2="286" />
          <line x1="700" y1="0" x2="700" y2="286" />
        </g>
        <path class="gis-contour" d="M 10 274 Q 220 242 430 268 T 830 252" />
        <path class="gis-canal" d="M 18 ${canalY} Q 260 ${canalY - 5} 440 ${canalY + 3} T 824 ${canalY + 1}" />
        ${routes}
        ${parcels}
        <g transform="translate(420, 26)">
          <circle class="gis-radar-pulse" cx="0" cy="0" r="14" />
          <circle class="gis-base-ring" cx="0" cy="0" r="13" />
          <circle class="gis-base-dot" cx="0" cy="0" r="4.5" />
          <text class="gis-base-txt" x="20" y="4">无人机起降基地 · UAV HUB</text>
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
    if (document.getElementById('lg-cockpit-hero')) return;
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

  /* ================= 3. Upgraded Dual-Theme 16:9 Live Command Center (5s Tick) ================= */
  function pushHistoryPoint(zone, labelTime) {
    if (!zone || !zone.id) return;
    const r = zone.latest_reading || {};
    const a = zone.latest_assessment || {};
    const buf = cmdHistoryByZone[zone.id] || [];
    buf.push({
      time: labelTime,
      score: Number(a.ml_score ?? 0),
      wind: Number(r.wind_speed_ms ?? 0),
      temp: Number(r.air_temp_c ?? 0),
      humidity: Number(r.air_humidity_pct ?? 0),
    });
    while (buf.length > 20) buf.shift();
    cmdHistoryByZone[zone.id] = buf;
  }

  function seedHistoryIfEmpty(zones) {
    const now = Date.now();
    (zones || []).forEach(z => {
      if (cmdHistoryByZone[z.id] && cmdHistoryByZone[z.id].length >= 6) return;
      const r = z.latest_reading || {};
      const a = z.latest_assessment || {};
      const baseScore = Number(a.ml_score ?? 65);
      const baseWind = Number(r.wind_speed_ms ?? 1.8);
      const baseTemp = Number(r.air_temp_c ?? 18);
      const baseHum = Number(r.air_humidity_pct ?? 48);
      const pts = [];
      for (let i = 7; i >= 0; i--) {
        const dt = new Date(now - i * TICK_INTERVAL_MS);
        const wave = Math.sin(i * 0.9);
        pts.push({
          time: shortTime(dt),
          score: Number(Math.max(0, Math.min(100, baseScore + (i === 0 ? 0 : wave * 1.6))).toFixed(1)),
          wind: Number(Math.max(0.1, baseWind + (i === 0 ? 0 : wave * 0.22)).toFixed(2)),
          temp: Number((baseTemp + (i === 0 ? 0 : Math.cos(i) * 0.18)).toFixed(2)),
          humidity: Number(Math.max(5, Math.min(100, baseHum + (i === 0 ? 0 : -wave * 0.9))).toFixed(1)),
        });
      }
      cmdHistoryByZone[z.id] = pts;
    });
  }

  function pushFeedItem(severity, title, detail, isFresh = false) {
    cmdEventFeed.unshift({
      severity,
      title,
      detail,
      time: shortTime(),
      fresh: isFresh,
    });
    if (cmdEventFeed.length > 18) cmdEventFeed.length = 18;
  }

  function updateThemeButtonLabel() {
    const btn = document.getElementById('cmd-theme-btn');
    if (!btn) return;
    const isLight = currentThemeMode() === 'light';
    btn.textContent = isLight ? '🌙 切暗色' : '☀ 切浅色';
    btn.title = isLight ? '切换回 Linear 暗色主题' : '切换为强光投影浅色主题';
  }

  function ensureCommandOverlay() {
    let ov = document.getElementById('cmd-overlay');
    if (ov) return ov;
    ov = document.createElement('div');
    ov.id = 'cmd-overlay';
    ov.className = 'cmd-overlay';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-label', '农田卫士智慧植保 16:9 指挥大屏');
    ov.innerHTML = `
      <header class="cmd-topbar">
        <div class="cmd-title-group">
          <span class="cmd-live-pill" id="cmd-live-pill"><span class="cmd-live-dot"></span><span>LIVE 1S</span></span>
          <div class="cmd-title-text">
            <strong>农田卫士 · 智慧植保 16:9 全域指挥中枢</strong>
            <small id="cmd-subtitle">实时适飞态势 · 田间风险预警 · AI 农艺副驾驶</small>
          </div>
        </div>
        <div class="cmd-sync-strip" id="cmd-sync-strip">
          <span id="cmd-tick-label">1s 实时跳动 · 倒计时 1s</span>
          <div class="cmd-tick-bar"><div class="cmd-tick-bar-fill" id="cmd-tick-fill"></div></div>
          <span id="cmd-tick-seq">#0</span>
        </div>
        <div class="cmd-actions">
          <span id="cmd-clock" class="cmd-clock">--:--:--</span>
          <button type="button" class="cmd-icon-btn" id="cmd-pause-btn">暂停 1s</button>
          <button type="button" class="cmd-icon-btn" id="cmd-theme-btn">☀ 切浅色</button>
          <button type="button" class="cmd-icon-btn" id="cmd-refresh-btn">立即同步</button>
          <button type="button" class="cmd-icon-btn primary" id="cmd-open-agent-btn">✦ 唤起 AI 副驾驶</button>
          <button type="button" class="cmd-icon-btn danger" id="cmd-exit-btn">退出 (Esc)</button>
        </div>
      </header>

      <section class="cmd-kpi-ribbon" id="cmd-kpi-row"></section>

      <div class="cmd-bento">
        <div class="cmd-col">
          <section class="cmd-panel grow-lg">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>多区微气候遥测</h3>
              <span class="cmd-mini-tag" id="cmd-model-tag">flight-hgb-mlp-v3.0</span>
            </div>
            <div class="cmd-zone-list" id="cmd-zone-list"></div>
          </section>

          <section class="cmd-panel grow-md">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>土壤微生态与养分雷达</h3>
              <span class="cmd-mini-tag" id="cmd-soil-tag">潮土</span>
            </div>
            <div class="cmd-chart-box" id="cmd-radar-chart"></div>
          </section>

          <section class="cmd-panel auto-h">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>视觉与适飞模型引擎</h3>
              <span class="cmd-mini-tag">ONNX 就绪</span>
            </div>
            <div class="cmd-engine-grid" id="cmd-engine-grid"></div>
          </section>
        </div>

        <div class="cmd-col">
          <section class="cmd-panel grow-lg">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>高精度电子农田矢量 GIS 态势雷达</h3>
              <span class="cmd-mini-tag">全离线矢量 · 点击切换地块焦点</span>
            </div>
            <div class="cmd-gis-stage" id="cmd-gis-mount"></div>
          </section>

          <section class="cmd-panel grow-md">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>实时微气候与适飞评分 1s 动态波形</h3>
              <span class="cmd-mini-tag" id="cmd-trend-tag">滚动 20 帧 · 1s/次</span>
            </div>
            <div class="cmd-chart-box" id="cmd-trend-chart"></div>
          </section>
        </div>

        <div class="cmd-col">
          <section class="cmd-panel grow-md">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>实时适飞综合评分仪</h3>
              <span class="cmd-mini-tag" id="cmd-gauge-zone">-</span>
            </div>
            <div class="cmd-gauge-box" id="cmd-gauge-chart"></div>
            <div class="cmd-gauge-pills" id="cmd-gauge-pills"></div>
          </section>

          <section class="cmd-panel grow-lg">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>主动预警与实时遥测动态流</h3>
              <span class="cmd-mini-tag" id="cmd-alert-tag">实时监测</span>
            </div>
            <div class="cmd-feed-list" id="cmd-feed-list"></div>
          </section>

          <section class="cmd-panel auto-h">
            <div class="cmd-panel-head">
              <h3><span class="cmd-panel-dot"></span>AI 农艺副驾驶快捷指挥</h3>
              <span class="cmd-mini-tag">双引擎就绪</span>
            </div>
            <div class="cmd-agent-quick" id="cmd-agent-quick"></div>
            <div class="cmd-scenario-bar">
              <span>演练</span>
              <div class="cmd-scenario-btns">
                <button type="button" class="cmd-mini-btn" data-cmd-scenario="optimal_sunny">晴朗适飞</button>
                <button type="button" class="cmd-mini-btn" data-cmd-scenario="high_wind_abort">强风红线</button>
                <button type="button" class="cmd-mini-btn" data-cmd-scenario="morning_dew">晨露谨慎</button>
              </div>
            </div>
          </section>
        </div>
      </div>`;
    document.body.appendChild(ov);

    ov.querySelector('#cmd-exit-btn').addEventListener('click', () => setCommandOpen(false));
    ov.querySelector('#cmd-refresh-btn').addEventListener('click', () => runCommandTick(true));
    ov.querySelector('#cmd-open-agent-btn').addEventListener('click', () => {
      setCommandOpen(false);
      if (window.fgAgent) window.fgAgent.open();
    });
    ov.querySelector('#cmd-theme-btn').addEventListener('click', () => {
      const next = currentThemeMode() === 'light' ? 'dark' : 'light';
      if (window.fgTheme && typeof window.fgTheme.set === 'function') {
        window.fgTheme.set(next);
      } else {
        document.documentElement.setAttribute('data-theme', next);
        window.dispatchEvent(new CustomEvent('fg:theme-change', { detail: { theme: next } }));
      }
      updateThemeButtonLabel();
    });
    ov.querySelector('#cmd-pause-btn').addEventListener('click', () => {
      cmdPaused = !cmdPaused;
      const btn = ov.querySelector('#cmd-pause-btn');
      const pill = ov.querySelector('#cmd-live-pill');
      if (btn) btn.textContent = cmdPaused ? '恢复 1s' : '暂停 1s';
      if (pill) pill.classList.toggle('is-paused', cmdPaused);
      if (!cmdPaused) {
        cmdNextTickAt = Date.now() + TICK_INTERVAL_MS;
        runCommandTick(true);
      }
    });
    ov.querySelectorAll('[data-cmd-scenario]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const scenario = btn.getAttribute('data-cmd-scenario');
        const active = getActiveZone();
        if (!active || !scenario) return;
        try {
          await safePost(`/api/zones/${encodeURIComponent(active.id)}/sensors/scenario`, { scenario });
          pushFeedItem('info', `演练场景切换 · ${active.name}`, `已注入「${btn.textContent.trim()}」气象场景并重算适飞模型`, true);
          await refreshCommandData(false);
        } catch (err) {
          if (typeof window.toast === 'function') window.toast(err.message, true);
        }
      });
    });

    updateThemeButtonLabel();
    return ov;
  }

  function getActiveZone() {
    if (!cmdZones.length) return null;
    if (!selectedZoneId || !cmdZones.some(z => z.id === selectedZoneId)) {
      selectedZoneId = cmdZones[0].id;
    }
    return cmdZones.find(z => z.id === selectedZoneId) || cmdZones[0];
  }

  function renderCommandKpis(isTick) {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const row = ov.querySelector('#cmd-kpi-row');
    if (!row) return;

    const flyable = cmdZones.filter(z => ['A', 'B'].includes((z.latest_assessment || {}).grade)).length;
    const totalZones = cmdZones.length || (cmdCounts.zones_total || 0);
    const avgScore = cmdZones.length
      ? cmdZones.reduce((acc, z) => acc + Number((z.latest_assessment || {}).ml_score || 0), 0) / cmdZones.length
      : 0;
    const scoreDeltas = Object.values(cmdDeltas).map(d => Number(d.score || 0));
    const avgScoreDelta = scoreDeltas.length
      ? scoreDeltas.reduce((a, b) => a + b, 0) / scoreDeltas.length
      : 0;
    const critAlerts = Number(cmdAlerts.critical_count || 0);
    const warnAlerts = Number(cmdAlerts.warning_count || 0);
    const totalAlerts = (cmdAlerts.alerts || []).length;
    const pendingRx = Number(cmdCounts.pending_prescriptions || 0);
    const pendingFu = Number(cmdCounts.pending_followups || 0);
    const closedCnt = Number(cmdCounts.efficacy_closed || 0);

    const flyClass = flyable > 0 ? 'good' : 'warn';
    const alertClass = critAlerts > 0 ? 'danger' : (warnAlerts > 0 ? 'warn' : 'good');

    row.innerHTML = `
      <div class="cmd-kpi ${flyClass}" data-kpi="fly">
        <div class="cmd-kpi-head"><small>当前适飞区域 (A/B)</small><span class="cmd-delta-pill ${flyable > 0 ? 'up' : 'down'}">${flyable > 0 ? '可作业' : '警戒'}</span></div>
        <div class="cmd-kpi-main"><strong id="cmd-kpi-fly">${flyable} / ${totalZones}</strong></div>
        <div class="cmd-kpi-sub">硬安全门控 + HGB·MLP 软投票</div>
      </div>
      <div class="cmd-kpi accent" data-kpi="score">
        <div class="cmd-kpi-head"><small>全域综合适飞均分</small>${deltaBadge(avgScoreDelta, '分', 1)}</div>
        <div class="cmd-kpi-main"><strong id="cmd-kpi-score">${avgScore.toFixed(1)}</strong></div>
        <div class="cmd-kpi-sub">1 秒级微气候重算评分</div>
      </div>
      <div class="cmd-kpi warn" data-kpi="loop">
        <div class="cmd-kpi-head"><small>农艺闭环工单状态</small><span class="cmd-delta-pill flat">闭环 ${closedCnt}</span></div>
        <div class="cmd-kpi-main"><strong id="cmd-kpi-loop">${pendingRx} / ${pendingFu}</strong></div>
        <div class="cmd-kpi-sub">待审批处方 / 待执行复检</div>
      </div>
      <div class="cmd-kpi ${alertClass}" data-kpi="alerts">
        <div class="cmd-kpi-head"><small>主动巡检风险告警</small><span class="cmd-delta-pill ${critAlerts > 0 ? 'down' : 'up'}">${critAlerts > 0 ? `高危 ${critAlerts}` : '受控'}</span></div>
        <div class="cmd-kpi-main"><strong id="cmd-kpi-alerts">${totalAlerts}</strong></div>
        <div class="cmd-kpi-sub">${totalAlerts ? `高危 ${critAlerts} · 提醒 ${warnAlerts}` : '气象/病害/复检全区正常'}</div>
      </div>`;

    const prevScore = cmdLastNumeric.avgScore ?? avgScore;
    animateNumber(row.querySelector('#cmd-kpi-score'), prevScore, avgScore, v => v.toFixed(1));
    cmdLastNumeric.avgScore = avgScore;

    if (window.fgMotion?.rollNumber) {
      window.fgMotion.rollNumber(row.querySelector('#cmd-kpi-fly'), `${flyable} / ${totalZones}`, { key: 'cmd-kpi-fly', flash: isTick });
      window.fgMotion.rollNumber(row.querySelector('#cmd-kpi-loop'), `${pendingRx} / ${pendingFu}`, { key: 'cmd-kpi-loop', flash: isTick });
      window.fgMotion.rollNumber(row.querySelector('#cmd-kpi-alerts'), String(totalAlerts), { key: 'cmd-kpi-alerts', flash: isTick, invertFlash: true });
    }

    if (isTick && !window.fgMotion) {
      row.querySelectorAll('[data-kpi="score"], [data-kpi="fly"], [data-kpi="alerts"], [data-kpi="loop"]').forEach(flashNode);
    }
  }

  function renderCommandZones(isTick) {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const listEl = ov.querySelector('#cmd-zone-list');
    if (!listEl) return;
    const active = getActiveZone();

    listEl.innerHTML = cmdZones.map(z => {
      const r = z.latest_reading || {};
      const a = z.latest_assessment || {};
      const d = cmdDeltas[z.id] || {};
      const cls = GRADE_CLS[a.grade] || 'warn';
      const isActive = active && z.id === active.id;
      return `
        <div class="cmd-zone-card${isActive ? ' is-active' : ''}${isTick ? ' is-tick-flash' : ''}" data-cmd-zone="${esc(z.id)}" tabindex="0" role="button">
          <div class="cmd-zone-top">
            <strong>${esc(z.name)}</strong>
            <span class="v2-grade-pill ${cls}">${esc(a.grade || '-')}级 · ${esc(a.ml_score != null ? Number(a.ml_score).toFixed(1) : '-')}分</span>
          </div>
          <div class="cmd-zone-metrics">
            <div class="cmd-zm"><small>冠层气温</small><span>${esc(r.air_temp_c != null ? Number(r.air_temp_c).toFixed(2) : '-')}℃</span></div>
            <div class="cmd-zm"><small>相对湿度</small><span>${esc(r.air_humidity_pct != null ? Number(r.air_humidity_pct).toFixed(1) : '-')}%</span></div>
            <div class="cmd-zm"><small>近地风速</small><span>${esc(r.wind_speed_ms != null ? Number(r.wind_speed_ms).toFixed(2) : '-')} m/s</span></div>
          </div>
          <div class="cmd-zone-deltas">
            <span>${esc(z.soil_type || '潮土')} pH ${esc(z.soil_ph ?? '-')}</span>
            ${deltaBadge(d.air_temp_c, '℃', 2)}
            ${deltaBadge(d.wind_speed_ms, 'm/s', 2, true)}
          </div>
        </div>`;
    }).join('') || '<div class="v2-muted">暂无启用监测区域。</div>';

    listEl.querySelectorAll('[data-cmd-zone]').forEach(card => {
      const pick = () => {
        selectedZoneId = card.getAttribute('data-cmd-zone');
        renderCommandAll(false);
      };
      card.addEventListener('click', pick);
      card.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); } });
    });
  }

  function renderCommandGis() {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const mount = ov.querySelector('#cmd-gis-mount');
    if (!mount) return;
    const active = getActiveZone();
    if (!active) {
      mount.innerHTML = '<div class="v2-muted">暂无启用监测地块。</div>';
      return;
    }
    const r = active.latest_reading || {};
    const a = active.latest_assessment || {};
    const s = active.latest_severity;
    const lvl = s ? (s.effective_level ?? s.severity_level ?? 0) : 0;

    mount.innerHTML = `
      <div class="cmd-gis-canvas">
        ${buildFarmlandSvg(cmdZones, active.id)}
        <div class="gis-legend">
          <span class="gis-legend-item"><span class="gis-swatch sev-0"></span>0级 健康</span>
          <span class="gis-legend-item"><span class="gis-swatch sev-1"></span>1级 轻度</span>
          <span class="gis-legend-item"><span class="gis-swatch sev-2"></span>2级 中度预警</span>
          <span class="gis-legend-item"><span class="gis-swatch sev-3"></span>3-4级 重度告警</span>
        </div>
      </div>
      <div class="cmd-gis-footer">
        <div class="cmd-gis-info">
          <span>焦点：<strong>${esc(active.name)}</strong></span>
          <span>病害：<strong>${s ? `${esc(s.primary_target)} (${esc(SEV_LABELS[lvl] || lvl + '级')} · DI ${esc(s.disease_index ?? '-')})` : '无活跃病害'}</strong></span>
          <span>土壤：<strong>${esc(active.soil_type || '潮土')} · pH ${esc(active.soil_ph ?? '-')} · 含水 ${esc(r.soil_moisture_pct != null ? Number(r.soil_moisture_pct).toFixed(1) : '-')}%</strong></span>
          <span class="badge">${a.hard_gate_passed ? '硬安全阈值通过' : '气象硬阈值拦截'}</span>
        </div>
        <div class="cmd-gis-btns">
          <button type="button" class="cmd-icon-btn primary" id="cmd-gis-ask-btn">✦ AI 诊治该地块</button>
          <button type="button" class="cmd-icon-btn" id="cmd-gis-loop-btn">进入配药闭环</button>
        </div>
      </div>`;

    mount.querySelectorAll('[data-gis-zone]').forEach(node => {
      const pick = () => {
        selectedZoneId = node.getAttribute('data-gis-zone');
        renderCommandAll(false);
      };
      node.addEventListener('click', pick);
      node.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); } });
    });

    const askBtn = mount.querySelector('#cmd-gis-ask-btn');
    if (askBtn) {
      askBtn.addEventListener('click', () => {
        setCommandOpen(false);
        if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
          window.fgAgent.ask(`帮我分析「${active.name}」今天适不适合飞防打药，结合近期病害给出合规用药或复检建议。`);
        }
      });
    }
    const loopBtn = mount.querySelector('#cmd-gis-loop-btn');
    if (loopBtn) {
      loopBtn.addEventListener('click', () => {
        setCommandOpen(false);
        location.hash = 'closedloop';
      });
    }
  }

  function renderCommandEngines() {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const box = ov.querySelector('#cmd-engine-grid');
    if (!box) return;
    const fmAcc = cmdFlightModel.test_accuracy ? `${(cmdFlightModel.test_accuracy * 100).toFixed(2)}%` : '94.19%';
    const vAcc = cmdModelsReport.pipeline_metrics && cmdModelsReport.pipeline_metrics.end_to_end_accuracy
      ? `${(cmdModelsReport.pipeline_metrics.end_to_end_accuracy * 100).toFixed(2)}%`
      : '84.52%';
    const rAcc = cmdModelsReport.pipeline_metrics && cmdModelsReport.pipeline_metrics.router_accuracy
      ? `${(cmdModelsReport.pipeline_metrics.router_accuracy * 100).toFixed(2)}%`
      : '98.76%';
    box.innerHTML = `
      <div class="cmd-engine-tile"><small>视觉级联 Top-1 (20类)</small><strong class="ok-txt">${vAcc}</strong></div>
      <div class="cmd-engine-tile"><small>作物路由准确率</small><strong class="blue-txt">${rAcc}</strong></div>
      <div class="cmd-engine-tile"><small>适飞 HGB+MLP v3.0</small><strong class="ok-txt">${fmAcc}</strong></div>
      <div class="cmd-engine-tile"><small>温标校准 / OOD 拦截</small><strong class="blue-txt">T=1.325 · 100%</strong></div>`;
  }

  function renderCommandFeed() {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const box = ov.querySelector('#cmd-feed-list');
    const tag = ov.querySelector('#cmd-alert-tag');
    if (!box) return;

    const alertCount = (cmdAlerts.alerts || []).length;
    if (tag) tag.textContent = alertCount > 0 ? `${alertCount} 条活跃告警` : '遥测流正常';

    const items = [];
    (cmdAlerts.alerts || []).forEach(al => {
      items.push({
        severity: al.severity === 'critical' ? 'critical' : 'warning',
        title: al.title || '巡检告警',
        detail: al.summary || '',
        time: '实时预警',
        fresh: false,
      });
    });
    cmdEventFeed.forEach(ev => items.push(ev));

    if (!items.length) {
      box.innerHTML = '<div class="cmd-feed-item"><span class="cmd-feed-dot good"></span><div class="cmd-feed-body"><strong>全域监测正常</strong><div>等待下一次 1 秒级微气候遥测同步……</div></div><span class="cmd-feed-time">--:--:--</span></div>';
      return;
    }

    box.innerHTML = items.slice(0, 12).map(it => `
      <div class="cmd-feed-item${it.fresh ? ' is-fresh' : ''}">
        <span class="cmd-feed-dot ${esc(it.severity)}"></span>
        <div class="cmd-feed-body">
          <strong>${esc(it.title)}</strong>
          <div>${esc(it.detail)}</div>
        </div>
        <span class="cmd-feed-time">${esc(it.time)}</span>
      </div>`).join('');
  }

  function renderCommandQuickAgent() {
    const ov = document.getElementById('cmd-overlay');
    if (!ov) return;
    const qBox = ov.querySelector('#cmd-agent-quick');
    if (!qBox) return;
    const prompts = cmdAgentStatus.quick_prompts || [];
    qBox.innerHTML = prompts.map((q, i) => (
      `<button type="button" class="cmd-quick-chip" data-cmd-prompt="${i}">✦ ${esc(q.label)}</button>`
    )).join('');
    qBox.querySelectorAll('[data-cmd-prompt]').forEach(btn => {
      btn.addEventListener('click', () => {
        const item = prompts[Number(btn.getAttribute('data-cmd-prompt'))];
        if (item && window.fgAgent) {
          setCommandOpen(false);
          window.fgAgent.ask(item.prompt);
        }
      });
    });
  }

  function ensureChart(ref, el) {
    if (!window.echarts || !el) return null;
    if (ref && ref.getDom() === el && !ref.isDisposed()) return ref;
    if (ref && !ref.isDisposed()) ref.dispose();
    return window.echarts.init(el, null, { renderer: 'canvas' });
  }

  function renderCommandCharts() {
    const ov = document.getElementById('cmd-overlay');
    if (!ov || !window.echarts) return;
    const active = getActiveZone();
    if (!active) return;

    const p = chartPalette();
    const r = active.latest_reading || {};
    const a = active.latest_assessment || {};

    // 1. Live 1s Rolling Telemetry Spline
    const trendEl = ov.querySelector('#cmd-trend-chart');
    const trendTag = ov.querySelector('#cmd-trend-tag');
    if (trendTag) trendTag.textContent = `${active.name} · 1s 实时波形`;
    cmdTrendChart = ensureChart(cmdTrendChart, trendEl);
    if (cmdTrendChart) {
      const hist = cmdHistoryByZone[active.id] || [];
      cmdTrendChart.setOption({
        animationDuration: 320,
        animationDurationUpdate: 320,
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.tooltipBorder,
          textStyle: { color: p.text, fontSize: 11.5 },
        },
        legend: {
          top: 0,
          right: 6,
          itemWidth: 10,
          itemHeight: 6,
          textStyle: { color: p.sub, fontSize: 11 },
        },
        grid: { left: 38, right: 40, top: 28, bottom: 24 },
        xAxis: {
          type: 'category',
          boundaryGap: false,
          data: hist.map(h => h.time),
          axisLine: { lineStyle: { color: p.axis } },
          axisLabel: { color: p.sub, fontSize: 10 },
        },
        yAxis: [
          {
            type: 'value',
            min: 0,
            max: 100,
            splitLine: { lineStyle: { color: p.split } },
            axisLabel: { color: p.sub, fontSize: 10 },
          },
          {
            type: 'value',
            splitLine: { show: false },
            axisLabel: { color: p.sub, fontSize: 10, formatter: '{value}' },
          },
        ],
        series: [
          {
            name: '适飞评分',
            type: 'line',
            smooth: true,
            symbol: 'circle',
            symbolSize: 5,
            yAxisIndex: 0,
            data: hist.map(h => h.score),
            lineStyle: { width: 2.2, color: p.accent },
            itemStyle: { color: p.accent },
            areaStyle: {
              color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: p.accentFillTop },
                { offset: 1, color: p.accentFillBot },
              ]),
            },
          },
          {
            name: '相对湿度%',
            type: 'line',
            smooth: true,
            showSymbol: false,
            yAxisIndex: 0,
            data: hist.map(h => h.humidity),
            lineStyle: { width: 1.5, type: 'dashed', color: p.blue },
            itemStyle: { color: p.blue },
          },
          {
            name: '风速 m/s',
            type: 'line',
            smooth: true,
            symbol: 'circle',
            symbolSize: 4,
            yAxisIndex: 1,
            data: hist.map(h => h.wind),
            lineStyle: { width: 2, color: p.amber },
            itemStyle: { color: p.amber },
            markLine: {
              silent: true,
              symbol: 'none',
              label: { formatter: '6m/s 限飞', color: p.red, fontSize: 10, position: 'insideEndTop' },
              lineStyle: { color: p.red, type: 'dotted', width: 1.2 },
              data: [{ yAxis: 6.0 }],
            },
          },
          {
            name: '气温 ℃',
            type: 'line',
            smooth: true,
            showSymbol: false,
            yAxisIndex: 1,
            data: hist.map(h => h.temp),
            lineStyle: { width: 1.6, color: p.green },
            itemStyle: { color: p.green },
          },
        ],
      }, true);
    }

    // 2. Live Precision Suitability Gauge
    const gaugeEl = ov.querySelector('#cmd-gauge-chart');
    const gaugeZoneTag = ov.querySelector('#cmd-gauge-zone');
    const gaugePills = ov.querySelector('#cmd-gauge-pills');
    const score = Number(a.ml_score ?? 0);
    const grade = a.grade || '-';
    if (gaugeZoneTag) gaugeZoneTag.textContent = `${active.name.split('-')[0]} · ${grade}级`;
    if (gaugePills) {
      gaugePills.innerHTML = `
        <div class="cmd-g-pill"><small>风速 / 阵风</small><strong>${Number(r.wind_speed_ms ?? 0).toFixed(1)}/${Number(r.wind_gust_ms ?? 0).toFixed(1)}</strong></div>
        <div class="cmd-g-pill"><small>叶面露水</small><strong>${Number(r.leaf_wetness_pct ?? 0).toFixed(0)}%</strong></div>
        <div class="cmd-g-pill"><small>光照强度</small><strong>${Math.round(Number(r.illuminance_lux ?? 0)).toLocaleString()}</strong></div>`;
    }
    cmdGaugeChart = ensureChart(cmdGaugeChart, gaugeEl);
    if (cmdGaugeChart) {
      const scoreColor = score >= 80 ? p.green : (score >= 65 ? p.blue : (score >= 45 ? p.amber : p.red));
      cmdGaugeChart.setOption({
        animationDurationUpdate: 480,
        series: [
          {
            type: 'gauge',
            startAngle: 205,
            endAngle: -25,
            min: 0,
            max: 100,
            splitNumber: 5,
            radius: '88%',
            center: ['50%', '58%'],
            progress: { show: true, width: 10, roundCap: true, itemStyle: { color: scoreColor } },
            pointer: { show: true, length: '54%', width: 4, itemStyle: { color: scoreColor } },
            axisLine: {
              roundCap: true,
              lineStyle: {
                width: 10,
                color: [
                  [0.45, p.isLight ? 'rgba(220,38,38,0.18)' : 'rgba(239,68,68,0.22)'],
                  [0.65, p.isLight ? 'rgba(217,119,6,0.18)' : 'rgba(245,158,11,0.22)'],
                  [0.80, p.isLight ? 'rgba(2,132,199,0.18)' : 'rgba(56,189,248,0.22)'],
                  [1.00, p.isLight ? 'rgba(22,163,74,0.18)' : 'rgba(34,197,94,0.22)'],
                ],
              },
            },
            axisTick: { distance: 3, length: 4, lineStyle: { color: p.axis, width: 1 } },
            splitLine: { distance: 3, length: 7, lineStyle: { color: p.axis, width: 1.5 } },
            axisLabel: { distance: 11, color: p.sub, fontSize: 9 },
            anchor: { show: true, size: 8, itemStyle: { color: scoreColor, borderColor: p.text, borderWidth: 1.5 } },
            title: { show: true, offsetCenter: [0, '68%'], color: p.sub, fontSize: 11 },
            detail: {
              valueAnimation: true,
              offsetCenter: [0, '42%'],
              fontSize: 21,
              fontWeight: 700,
              color: scoreColor,
              formatter: `{value} 分`,
            },
            data: [{ value: Number(score.toFixed(1)), name: `适飞 ${grade} 级 · ${a.hard_gate_passed ? '门控通过' : '门控拦截'}` }],
          },
        ],
      }, true);
    }

    // 3. Soil Micro-Ecology & Nutrient Radar
    const radarEl = ov.querySelector('#cmd-radar-chart');
    const soilTag = ov.querySelector('#cmd-soil-tag');
    if (soilTag) soilTag.textContent = `${active.soil_type || '潮土'} · pH ${active.soil_ph ?? '-'}`;
    cmdRadarChart = ensureChart(cmdRadarChart, radarEl);
    if (cmdRadarChart) {
      const ph = Number(active.soil_ph ?? 7.0);
      const phScore = Math.max(20, Math.min(100, Math.round(100 - Math.abs(ph - 6.8) * 28)));
      const moistScore = Math.max(10, Math.min(100, Math.round(Number(r.soil_moisture_pct ?? 42))));
      const nScore = Math.max(15, Math.min(100, Math.round((Number(active.soil_n_mgkg ?? 95) / 160) * 100)));
      const znScore = Math.max(15, Math.min(100, Math.round((Number(active.soil_zn_mgkg ?? 1.8) / 3.5) * 100)));
      const microScore = Math.max(
        15,
        Math.min(100, Math.round(((Number(active.soil_fe_mgkg ?? 18) / 35) * 50) + ((Number(active.soil_b_mgkg ?? 0.8) / 1.5) * 50))),
      );
      cmdRadarChart.setOption({
        animationDurationUpdate: 450,
        tooltip: {
          backgroundColor: p.tooltipBg,
          borderColor: p.tooltipBorder,
          textStyle: { color: p.text, fontSize: 11 },
        },
        radar: {
          radius: '64%',
          center: ['50%', '54%'],
          axisName: { color: p.sub, fontSize: 10.5 },
          splitArea: { areaStyle: { color: p.radarSplit } },
          axisLine: { lineStyle: { color: p.axis } },
          splitLine: { lineStyle: { color: p.split } },
          indicator: [
            { name: '土壤墒情', max: 100 },
            { name: '速效氮 N', max: 100 },
            { name: '有效锌 Zn', max: 100 },
            { name: 'pH 适宜', max: 100 },
            { name: '铁硼微素', max: 100 },
          ],
        },
        series: [
          {
            type: 'radar',
            data: [
              {
                value: [moistScore, nScore, znScore, phScore, microScore],
                name: active.name,
                symbol: 'circle',
                symbolSize: 5,
                lineStyle: { width: 2, color: p.accent },
                itemStyle: { color: p.accent },
                areaStyle: { color: p.accentFillTop },
              },
            ],
          },
        ],
      }, true);
    }
  }

  function renderCommandAll(isTick = false) {
    const ov = document.getElementById('cmd-overlay');
    if (!ov || !cmdOpen) return;
    const modelTag = ov.querySelector('#cmd-model-tag');
    if (modelTag) {
      modelTag.textContent = `${cmdFlightModel.model_version || 'flight-hgb-mlp-v3.0'} · ${cmdFlightModel.test_accuracy ? (cmdFlightModel.test_accuracy * 100).toFixed(1) + '%' : '94.2%'}`;
    }
    updateThemeButtonLabel();
    renderCommandKpis(isTick);
    renderCommandZones(isTick);
    renderCommandGis();
    renderCommandEngines();
    renderCommandFeed();
    renderCommandQuickAgent();
    renderCommandCharts();
  }

  async function refreshCommandData(triggerLiveTick = false) {
    if (cmdTickBusy) return;
    cmdTickBusy = true;
    try {
      let tickPayload = null;
      if (triggerLiveTick) {
        try {
          tickPayload = await safePost('/api/zones/live-tick', {});
        } catch (_) {
          // Viewer role or transient network issue gracefully falls back to GET cockpit
          tickPayload = null;
        }
      }

      const [cockpit, agentSt, alertsRes, camRes, repRes] = await Promise.all([
        safeApi('/api/v2/cockpit'),
        safeApi('/api/agent/status').catch(() => ({})),
        safeApi('/api/agent/alerts').catch(() => ({ alerts: [], critical_count: 0, warning_count: 0 })),
        safeApi('/api/camera/status').catch(() => ({})),
        safeApi('/api/models/report').catch(() => ({})),
      ]);

      cmdZones = (tickPayload && tickPayload.zones) || cockpit.zones || [];
      cmdCounts = cockpit.counts || {};
      cmdFlightModel = cockpit.flight_model || {};
      cmdAgentStatus = agentSt || {};
      cmdAlerts = alertsRes || { alerts: [], critical_count: 0, warning_count: 0 };
      cmdCameraStatus = camRes || {};
      cmdModelsReport = repRes || {};
      cmdDeltas = (tickPayload && tickPayload.deltas) || {};

      seedHistoryIfEmpty(cmdZones);
      const stamp = shortTime();
      if (triggerLiveTick) {
        cmdTickCount += 1;
        cmdZones.forEach(z => pushHistoryPoint(z, stamp));
        const active = getActiveZone();
        if (active) {
          const r = active.latest_reading || {};
          const a = active.latest_assessment || {};
          const d = cmdDeltas[active.id] || {};
          const wDelta = d.wind_speed_ms != null ? ` (${d.wind_speed_ms >= 0 ? '+' : ''}${Number(d.wind_speed_ms).toFixed(2)})` : '';
          const sDelta = d.score != null ? ` (${d.score >= 0 ? '+' : ''}${Number(d.score).toFixed(1)})` : '';
          pushFeedItem(
            a.hard_gate_passed ? 'good' : 'warning',
            `#${cmdTickCount} 实时遥测 · ${active.name}`,
            `风速 ${Number(r.wind_speed_ms ?? 0).toFixed(2)}m/s${wDelta} · 气温 ${Number(r.air_temp_c ?? 0).toFixed(2)}℃ · 适飞 ${Number(a.ml_score ?? 0).toFixed(1)}分${sDelta}`,
            true,
          );
        }
      } else if (!cmdEventFeed.length) {
        (cockpit.dispatches || []).slice(0, 4).forEach(dp => {
          pushFeedItem('info', `调度记录 · ${dp.zone_name || dp.zone_id}`, `状态：${dp.status} · 任务 ${dp.task_name || '#' + dp.id}`, false);
        });
        pushFeedItem('good', '指挥中枢已联机', `已接入 ${cmdZones.length} 个监测区 · 1 秒级微气候与适飞模型自动刷新已就绪`, false);
      }

      const seqEl = document.getElementById('cmd-tick-seq');
      if (seqEl) seqEl.textContent = `#${cmdTickCount}`;

      renderCommandAll(triggerLiveTick);
    } catch (err) {
      if (typeof window.toast === 'function') window.toast(err.message, true);
    } finally {
      cmdTickBusy = false;
      if (cmdOpen && !cmdPaused) {
        cmdNextTickAt = Date.now() + TICK_INTERVAL_MS;
      }
    }
  }

  async function runCommandTick(manual = false) {
    if (!cmdOpen) return;
    cmdNextTickAt = Date.now() + TICK_INTERVAL_MS;
    await refreshCommandData(true);
    if (manual && typeof window.toast === 'function') {
      window.toast('指挥大屏已同步最新微气候与适飞遥测');
    }
  }

  function startCommandTimers() {
    stopCommandTimers();
    const tickClock = () => {
      const el = document.getElementById('cmd-clock');
      if (el) el.textContent = shortTime();
    };
    tickClock();
    cmdClockTimer = setInterval(tickClock, 1000);

    cmdNextTickAt = Date.now() + TICK_INTERVAL_MS;
    cmdCountdownTimer = setInterval(() => {
      if (!cmdOpen) return;
      const lbl = document.getElementById('cmd-tick-label');
      const fill = document.getElementById('cmd-tick-fill');
      if (cmdPaused) {
        if (lbl) lbl.textContent = '1s 自动跳动 · 已暂停';
        return;
      }
      const remainMs = Math.max(0, cmdNextTickAt - Date.now());
      const remainSec = Math.ceil(remainMs / 1000);
      if (lbl) lbl.textContent = `1s 自动同步 · ${remainSec}s 后刷新`;
      if (fill) {
        const pct = Math.max(0, Math.min(1, remainMs / TICK_INTERVAL_MS));
        fill.style.transform = `scaleX(${pct.toFixed(3)})`;
      }
      if (remainMs <= 0 && !cmdTickBusy) {
        cmdNextTickAt = Date.now() + TICK_INTERVAL_MS;
        refreshCommandData(true);
      }
    }, 100);
  }

  function stopCommandTimers() {
    if (cmdClockTimer) { clearInterval(cmdClockTimer); cmdClockTimer = null; }
    if (cmdCountdownTimer) { clearInterval(cmdCountdownTimer); cmdCountdownTimer = null; }
  }

  function disposeCommandCharts() {
    [cmdTrendChart, cmdGaugeChart, cmdRadarChart].forEach(ch => {
      if (ch && !ch.isDisposed()) ch.dispose();
    });
    cmdTrendChart = null;
    cmdGaugeChart = null;
    cmdRadarChart = null;
  }

  function setCommandOpen(flag) {
    cmdOpen = Boolean(flag);
    document.body.classList.toggle('command-center-open', cmdOpen);
    const ov = ensureCommandOverlay();
    ov.classList.toggle('is-open', cmdOpen);
    if (cmdOpen) {
      cmdPaused = false;
      const pauseBtn = ov.querySelector('#cmd-pause-btn');
      const pill = ov.querySelector('#cmd-live-pill');
      if (pauseBtn) pauseBtn.textContent = '暂停 1s';
      if (pill) pill.classList.remove('is-paused');
      startCommandTimers();
      refreshCommandData(false).then(() => {
        if (cmdOpen) window.fgMotion?.staggerEnter(ov.querySelectorAll('#cmd-kpi-row .cmd-kpi'), 4, 30);
      });
    } else {
      stopCommandTimers();
      disposeCommandCharts();
    }
  }

  /* ================= Automatic Mount, Theme Sync & Resize Listeners ================= */
  window.addEventListener('fg:theme-change', () => {
    updateThemeButtonLabel();
    if (cmdOpen) {
      renderCommandCharts();
    }
  });

  window.addEventListener('resize', () => {
    if (!cmdOpen) return;
    [cmdTrendChart, cmdGaugeChart, cmdRadarChart].forEach(ch => {
      if (ch && !ch.isDisposed()) ch.resize();
    });
  });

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
    triggerLiveTick: () => runCommandTick(false),
  };
})();
