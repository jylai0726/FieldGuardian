'use strict';
(() => {
  const e = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const gradeColor = g => ({A:'excellent',B:'good',C:'warn',D:'stop'}[g] || 'good');
  const gradeTitle = g => ({A:'极佳适飞',B:'良好可飞',C:'临界谨慎',D:'禁止飞行'}[g] || '未评估');
  const sevColors = ['excellent','good','warn','warn','stop'];
  const dispenseLabels = {queued:'排队中',dosing:'抽液计量中',mixing:'恒速混匀中',verifying:'浓度校验中',ready:'配液就绪'};
  const sprayLabels = {waiting_liquid:'等待配液',preflight_check:'二次适喷校验',loading:'自动装药中',spraying:'无人机喷洒中',returning:'自动返航中',completed:'喷洒完成',aborted:'已中止'};
  const verdictLabels = {excellent:'显著有效 (≥70%)',effective:'有效 (40–69%)',poor:'效果不佳 (<40%)',worsened:'病情扩散预警'};

  window.v2Zones = [];
  window.v2SoilTypes = ['潮土','褐土','砂壤土','黏土','黑土','紫色土','砂姜黑土','黄褐土','盐碱土'];
  window.routesHubTab = 'routing';
  window.closedLoopTab = 'pipeline';
  let autoSyncTimer = null;
  let autoSyncRemain = 3;
  let autoSyncBusy = false;
  let activeHeroZoneId = null;
  let heroMotionPaused = sessionStorage.getItem('fg-aerial-motion-paused') === '1';

  const HERO_PARCEL_SLOTS_2 = [
    { poly: '322,226 502,196 522,318 334,336', cx: 422, cy: 266, pillW: 158 },
    { poly: '528,196 718,224 704,338 540,320', cx: 626, cy: 268, pillW: 158 },
  ];
  const HERO_PARCEL_SLOTS_4 = [
    { poly: '326,162 504,148 514,236 334,244', cx: 420, cy: 196, pillW: 152 },
    { poly: '526,150 714,166 704,246 534,236', cx: 622, cy: 198, pillW: 152 },
    { poly: '334,258 514,252 522,340 342,346', cx: 428, cy: 298, pillW: 152 },
    { poly: '532,254 710,264 700,346 540,340', cx: 622, cy: 300, pillW: 152 },
  ];

  function resolveHeroZone(zones) {
    const list = Array.isArray(zones) ? zones : [];
    if (!list.length) return null;
    if (activeHeroZoneId && list.some(z => z.id === activeHeroZoneId)) {
      return list.find(z => z.id === activeHeroZoneId);
    }
    activeHeroZoneId = list[0].id;
    return list[0];
  }

  function renderAerialParcelSvg(zones, activeId) {
    const list = (zones || []).slice(0, 4);
    const slots = list.length <= 2 ? HERO_PARCEL_SLOTS_2 : HERO_PARCEL_SLOTS_4;
    const parcels = list.map((z, idx) => {
      const s = slots[idx];
      const a = z.latest_assessment || {};
      const sev = z.latest_severity;
      const lvl = sev ? Math.max(0, Math.min(4, Number(sev.effective_level ?? sev.severity_level ?? 0))) : 0;
      const sel = z.id === activeId ? ' is-selected' : '';
      const shortName = String(z.name || `区域${idx + 1}`).replace(/^区域\d+[·\-\s]*/, '');
      const scoreFmt = a.ml_score != null ? `${Number(a.ml_score).toFixed(1)}分` : '';
      const meta = `${cropName(z.crop)} · ${z.area_mu}亩 · ${a.grade || '-'}级 ${scoreFmt}`.trim();
      return `
        <g class="lg-svg-parcel sev-${lvl}${sel}" data-lg-zone="${e(z.id)}" tabindex="0" role="button" aria-label="选中监测地块 ${e(z.name)}">
          <polygon class="lg-svg-parcel-poly" points="${s.poly}" />
          <rect class="lg-svg-parcel-pill" x="${s.cx - s.pillW / 2}" y="${s.cy - 20}" width="${s.pillW}" height="38" rx="19" />
          <text class="lg-svg-parcel-title" x="${s.cx}" y="${s.cy - 3}" text-anchor="middle">${e(shortName.slice(0, 10))}</text>
          <text class="lg-svg-parcel-meta" x="${s.cx}" y="${s.cy + 12}" text-anchor="middle">${e(meta)}</text>
        </g>`;
    }).join('');

    return `
      <svg class="lg-aerial-svg" viewBox="0 0 760 480" preserveAspectRatio="xMidYMid meet" role="img" aria-label="动态航拍地块态势与无人机巡检航线">
        <path class="lg-svg-route" d="M 310 342 Q 418 228 525 256 T 668 232" />
        ${parcels}
        <g transform="translate(310, 342)">
          <circle class="lg-svg-radar" cx="0" cy="0" r="11" />
          <circle class="lg-svg-wp" cx="0" cy="0" r="9" />
          <text class="lg-svg-wp-txt" x="0" y="3" text-anchor="middle">01</text>
        </g>
        <g transform="translate(525, 256)">
          <circle class="lg-svg-wp" cx="0" cy="0" r="9" />
          <text class="lg-svg-wp-txt" x="0" y="3" text-anchor="middle">02</text>
        </g>
        <g transform="translate(668, 232)">
          <circle class="lg-svg-wp" cx="0" cy="0" r="9" />
          <text class="lg-svg-wp-txt" x="0" y="3" text-anchor="middle">03</text>
        </g>
        <g class="lg-svg-drone" aria-hidden="true">
          <circle class="lg-svg-drone-halo" cx="0" cy="0" r="8" />
          <circle class="lg-svg-drone-core" cx="0" cy="0" r="3" />
        </g>
      </svg>`;
  }

  function renderHeroReadout(z) {
    if (!z) {
      return `
        <div class="lg-hero-kicker"><span class="lg-hero-kicker-dot"></span>实时适飞监测</div>
        <h1 class="lg-hero-title">环境感知与适飞总览</h1>
        <p class="lg-hero-sub">请先新增监测区域或点击上方同步实时天气。</p>`;
    }
    const a = z.latest_assessment || {};
    const r = z.latest_reading || {};
    const fc = a.feature_contributions?.weather_summary || r.weather_api_json || {};
    const scoreTxt = a.ml_score != null ? Number(a.ml_score).toFixed(1) : '';
    const wx = fc.weather || '实时监测';
    const temp = r.air_temp_c != null ? `${Number(r.air_temp_c).toFixed(1)}℃` : '-';
    const hum = r.air_humidity_pct != null ? `${Number(r.air_humidity_pct).toFixed(0)}%` : '-';
    const wind = r.wind_speed_ms != null ? `${Number(r.wind_speed_ms).toFixed(1)} m/s` : '-';
    const dotTone = a.grade === 'D' ? ' is-stop' : a.grade === 'C' ? ' is-warn' : '';
    return `
      <div class="lg-hero-kicker"><span class="lg-hero-kicker-dot${dotTone}"></span>${e(z.region || '监测区')} · ${e(z.name)}</div>
      <div class="lg-hero-title">${a.grade ? `适飞 ${e(a.grade)} 级 · <span data-fg-num-key="cockpit-hero-score" data-fg-roll-enter="1">${e(scoreTxt)}</span> 分` : '待完成适飞评估'}</div>
      <p class="lg-hero-sub">${e(wx)} · 温度 ${e(temp)} · 湿度 ${e(hum)} · 风速 ${e(wind)} · ${e(z.soil_type || '潮土')} pH ${e(z.soil_ph ?? 7.1)}</p>
      <div class="lg-hero-cta-row">
        <button class="lg-glass-btn is-primary" type="button" data-v2="auto-dispatch" data-zone="${e(z.id)}">自动检索并派发 →</button>
        <button class="lg-glass-btn" type="button" data-v2="manual-dispatch" data-zone="${e(z.id)}" data-grade="${e(a.grade || 'C')}">人工确认派发</button>
        <button class="lg-glass-btn" type="button" data-v2="sync-zone" data-zone="${e(z.id)}">刷新气象</button>
      </div>`;
  }

  function renderHeroZoneSeg(zones, active) {
    return (zones || []).map(z => `<button type="button" class="lg-zone-chip ${active && z.id === active.id ? 'is-active' : ''}" data-lg-pick-zone="${e(z.id)}">${e(z.name)}</button>`).join('');
  }

  function renderHeroRailZone(zones, active) {
    if (!active) return '<div class="v2-muted">暂无启用监测地块。</div>';
    const a = active.latest_assessment || {};
    const r = active.latest_reading || {};
    const s = active.latest_severity;
    const sevNames = ['健康', '轻度', '中度', '重度', '极重度'];
    const lvl = s ? Math.max(0, Math.min(4, Number(s.effective_level ?? s.severity_level ?? 0))) : 0;
    const cls = gradeColor(a.grade);
    const diseaseTxt = s ? `${s.primary_target} (${sevNames[lvl] || `${lvl}级`})` : '正常巡测 · 无告警';
    const fmt1 = v => (v != null && Number.isFinite(Number(v))) ? Number(v).toFixed(1) : '-';
    const fmt0 = v => (v != null && Number.isFinite(Number(v))) ? Number(v).toFixed(0) : '-';
    return `
      <div class="fg-rail-head">
        <div>
          <div class="fg-rail-kicker">地块实时遥测</div>
          <h3>${e(active.name)}</h3>
        </div>
        <span class="v2-grade-pill ${cls}">${e(a.grade || '-')} 级 · ${a.ml_score != null ? Number(a.ml_score).toFixed(1) : '-'} 分</span>
      </div>
      <div class="fg-telemetry-grid">
        <div class="fg-telemetry-cell"><small>当前病害态势</small><strong>${e(diseaseTxt)}</strong></div>
        <div class="fg-telemetry-cell"><small>作物 / 面积 / 土壤</small><strong>${e(cropName(active.crop))} ${e(active.area_mu)}亩 · pH ${e(active.soil_ph ?? '-')}</strong></div>
        <div class="fg-telemetry-cell"><small>实时温湿度</small><strong>${fmt1(r.air_temp_c)}℃ / ${fmt0(r.air_humidity_pct)}%</strong></div>
        <div class="fg-telemetry-cell"><small>风速 / 阵风 / 降雨</small><strong>${fmt1(r.wind_speed_ms)} / ${fmt1(r.wind_gust_ms)} m/s · ${fmt1(r.rainfall_mm ?? 0)}mm</strong></div>
      </div>
      <div class="fg-rail-actions">
        <button type="button" class="btn primary" data-lg-ask-zone="${e(active.name)}">✦ 问 AI 副驾驶诊治</button>
        <button type="button" class="btn" data-v2="assess-spray" data-zone="${e(active.id)}">适喷校验</button>
      </div>`;
  }

  function renderHeroCopilotNote(active) {
    if (!active) return '随时向 AI 农艺副驾驶查询适飞评估、病害诊断与轮换处方建议。';
    const a = active.latest_assessment || {};
    const soilAdv = a.feature_contributions?.soil_profile?.advisory;
    if (soilAdv) return `${active.name}：${soilAdv}`;
    if (a.summary) return `${active.name}：${a.summary}`;
    return `已连接「${active.name}」实时气象与土壤数据，可直接提问飞防窗口或用药复检建议。`;
  }

  function getAutoSyncSec() {
    const saved = sessionStorage.getItem('farmguard-autosync-sec');
    if (saved === null) return 3;
    return Number(saved) === 0 ? 0 : 3;
  }
  function stopCockpitAutoSync() {
    if (autoSyncTimer) { clearInterval(autoSyncTimer); autoSyncTimer = null; }
  }
  function fmtDelta(val, unit = '') {
    if (val == null || Math.abs(Number(val)) < 0.05) return '';
    const n = Number(val);
    return `<span class="delta-tag ${n > 0 ? 'up' : 'down'}">${n > 0 ? '↑+' : '↓'}${n.toFixed(1)}${unit}</span>`;
  }

  function renderFlightGauge(assess, reading, delta = null, zoneId = '') {
    if (!assess) {
      return `<div class="v2-warning">尚未完成天气同步或适飞评估，请点击「同步实时天气并评估」。</div>`;
    }
    const cls = gradeColor(assess.grade);
    const score = Number(assess.ml_score ?? 0);
    const fc = assess.feature_contributions?.weather_summary || reading?.weather_api_json || {};
    const breakdown = assess.feature_contributions?.breakdown || [];
    const soilProf = assess.feature_contributions?.soil_profile || null;
    const hardReasons = Array.isArray(assess.hard_gate_reasons) ? assess.hard_gate_reasons : [];
    const probs = assess.feature_contributions?.probabilities || {};

    const pct = Math.max(4, Math.min(100, score));
    const dashTotal = 263.89;
    const dashOffset = (dashTotal * (1 - pct / 100)).toFixed(1);
    const zKey = zoneId || assess.zone_id || '';

    return `
      <div class="wx-banner">
        <span><strong>实时气象：</strong>${e(fc.weather || '晴')} · 温度 <strong>${e(reading?.air_temp_c ?? '-')}℃</strong>${fmtDelta(delta?.air_temp_c)} · 湿度 <strong>${e(reading?.air_humidity_pct ?? '-')}%</strong>${fmtDelta(delta?.air_humidity_pct)} · 风速 <strong>${e(reading?.wind_speed_ms ?? '-')} m/s</strong>${fmtDelta(delta?.wind_speed_ms)}（阵风 ${e(reading?.wind_gust_ms ?? '-')}）</span>
        <span class="v2-muted">未来2h降雨 ${e(fc.next2h_total_rain ?? 0)} mm · 来源：${e(fc.provider || reading?.source || '本地')} · ${e(when(reading?.recorded_at))}</span>
      </div>
      <div class="flight-gauge-box ${cls}">
        <div class="flight-ring">
          <svg class="flight-ring-svg" viewBox="0 0 100 100" aria-hidden="true">
            <circle class="flight-ring-bg" cx="50" cy="50" r="42" />
            <circle class="flight-ring-fg" cx="50" cy="50" r="42" stroke-dasharray="${dashTotal}" stroke-dashoffset="${dashOffset}" ${zKey ? `data-fg-ring-key="zone-${e(zKey)}" data-fg-ring-target="${dashOffset}"` : ''} />
          </svg>
          <div class="flight-ring-inner">
            <span class="grade">${e(assess.grade)}级</span>
            <span class="score" ${zKey ? `data-fg-num-key="zone-score-${e(zKey)}" data-fg-num-flash="1"` : ''}>${score.toFixed(1)}分</span>
          </div>
        </div>
        <div>
          <div class="v2-gauge-meta">
            <span class="v2-grade-pill ${cls}">${e(assess.grade)} · ${e(assess.grade_label || gradeTitle(assess.grade))}</span>${fmtDelta(delta?.score, '分')}
            <span class="v2-muted">ML 适飞概率 ${(Number(assess.ml_probability || 0) * 100).toFixed(1)}% · 模型 ${e(assess.model_version)}</span>
          </div>
          <p class="v2-summary">${e(assess.summary || '')}</p>
          <div class="v2-muted v2-sub-note">等级分布：A ${(Number(probs.A||0)*100).toFixed(0)}% · B ${(Number(probs.B||0)*100).toFixed(0)}% · C ${(Number(probs.C||0)*100).toFixed(0)}% · D ${(Number(probs.D||0)*100).toFixed(0)}%</div>
        </div>
      </div>
      ${hardReasons.length ? `<div class="v2-danger"><strong>硬安全护栏拦截：</strong>${hardReasons.map(e).join('；')}</div>` : ''}
      ${breakdown.length ? `<div class="factor-grid">${breakdown.map(f => `<div class="factor-chip ${e(f.status)}"><b>${e(f.label)}</b><span>${e(f.value)} ${f.tag ? `(${e(f.tag)})` : (f.penalty > 0 ? `(-${f.penalty}分)` : '(优)')}</span></div>`).join('')}</div>` : ''}
      ${soilProf ? `<div class="soil-advisory ${soilProf.alerts?.length ? 'warn' : ''}"><strong>土壤与微肥评估：</strong>${e(soilProf.advisory)}</div>` : ''}
    `;
  }

  /* ================= 1. Merged Cockpit: Overview + Real-Time Multi-Location Weather + ML Flight Grader ================= */
  window.cockpitPage = async () => {
    stopCockpitAutoSync();
    const data = await api('/api/v2/cockpit');
    window.v2Zones = data.zones || [];
    window.v2CityPresets = data.city_presets || [];
    if (Array.isArray(data.soil_types) && data.soil_types.length) window.v2SoilTypes = data.soil_types;
    const c = data.counts || {};
    const fm = data.flight_model || {};
    const scenarios = data.scenarios || {};
    const syncSec = getAutoSyncSec();
    const activeZone = resolveHeroZone(window.v2Zones);
    const motionCls = heroMotionPaused ? ' is-motion-paused' : '';
    const mlAcc = fm.test_accuracy ? `${(fm.test_accuracy * 100).toFixed(1)}%` : '-';

    return `
    <div class="v2-page">
      <header class="fg-cockpit-header">
        <div class="fg-cockpit-header-left">
          <h1>环境感知与适飞总览</h1>
          <div id="fg-cockpit-zone-seg" class="fg-cockpit-zone-seg" role="tablist" aria-label="切换监测地块">
            ${renderHeroZoneSeg(window.v2Zones, activeZone)}
          </div>
        </div>
        <div class="fg-cockpit-controls">
          <span class="auto-sync-bar"><span id="auto-sync-dot" class="live-dot ${syncSec ? '' : 'paused'}"></span><select id="auto-sync-mode" aria-label="自动同步频率"><option value="3" ${syncSec===3?'selected':''}>每 3 秒自动同步</option><option value="0" ${syncSec===0?'selected':''}>暂停自动同步</option></select><span id="auto-sync-countdown" class="v2-muted">${syncSec ? `${syncSec}s` : '停'}</span></span>
          <button id="lg-motion-toggle" class="btn ${heroMotionPaused ? '' : 'is-active'}" type="button" aria-pressed="${heroMotionPaused ? 'false' : 'true'}" title="切换动态航拍微动效">${heroMotionPaused ? '动效已停' : '动态航拍'}</button>
          <button class="btn" type="button" data-v2="sync-all">同步天气</button>
          <button class="btn primary" type="button" data-v2="open-new-zone">+ 新增地区</button>
        </div>
      </header>

      <section id="lg-cockpit-hero" class="lg-cockpit-hero">
        <div id="lg-aerial-stage" class="lg-aerial-stage${motionCls}">
          <div class="lg-aerial-media">
            <img class="lg-aerial-photo" src="/static/images/aerial-farmland-backdrop.jpg" alt="" aria-hidden="true">
          </div>
          <div class="lg-aerial-atmosphere" aria-hidden="true"></div>
          <div class="lg-aerial-sunveil" aria-hidden="true"></div>
          <div id="lg-aerial-svg-wrap" class="lg-aerial-svg-wrap">${renderAerialParcelSvg(window.v2Zones, activeZone?.id)}</div>

          <div class="lg-hero-bottom-hud">
            <div id="lg-hero-readout" class="lg-hero-readout">
              ${renderHeroReadout(activeZone)}
            </div>
            <div class="lg-hud-stats">
              <div class="lg-hud-stat">
                <small>适飞区域 (A/B 级)</small>
                <strong data-kpi-flyable data-fg-num-key="cockpit-flyable" data-fg-roll-enter="1">${c.zones_flyable || 0} / ${c.zones_total || 0}</strong>
                <span>ML 准确率 ${e(mlAcc)}</span>
              </div>
              <div class="lg-hud-stat">
                <small>活跃模型 / 派发</small>
                <strong>${c.active_models || 0} / ${c.dispatched_tasks || 0}</strong>
                <span>待审 ${c.pending_routes || 0} · 闭环 ${c.efficacy_closed || 0}</span>
              </div>
            </div>
          </div>
        </div>

        <aside class="lg-cockpit-rail" aria-label="地块遥测与快速协同面板">
          <div id="lg-rail-zone-card" class="fg-rail-section">
            ${renderHeroRailZone(window.v2Zones, activeZone)}
          </div>

          <div class="fg-rail-section">
            <div class="fg-rail-head">
              <div>
                <div class="fg-rail-kicker">闭环调度队列</div>
                <h3>全闭环运行态势</h3>
              </div>
              <a href="#closedloop" class="btn link-btn">进入闭环 →</a>
            </div>
            <div class="fg-loop-strip">
              <a class="fg-loop-tile ${(c.pending_routes || 0) > 0 ? 'is-pending' : ''}" href="#routes"><strong data-fg-num-key="ck-routes" data-fg-roll-enter="1">${c.pending_routes || 0}</strong><small>待审路由</small></a>
              <a class="fg-loop-tile ${(c.pending_prescriptions || 0) > 0 ? 'is-pending' : ''}" href="#closedloop"><strong data-fg-num-key="ck-rx" data-fg-roll-enter="1">${c.pending_prescriptions || 0}</strong><small>待签处方</small></a>
              <a class="fg-loop-tile ${(c.active_sprays || 0) > 0 ? 'is-pending' : ''}" href="#closedloop"><strong data-fg-num-key="ck-spray" data-fg-roll-enter="1">${c.active_sprays || 0}</strong><small>喷洒中</small></a>
              <a class="fg-loop-tile ${(c.pending_followups || 0) > 0 ? 'is-pending' : ''}" href="#closedloop"><strong data-fg-num-key="ck-follow" data-fg-roll-enter="1">${c.pending_followups || 0}</strong><small>待复检</small></a>
            </div>
          </div>

          <div class="fg-rail-section">
            <div class="lg-copilot-strip-head">
              <strong>✦ 场景速问 AI 副驾驶</strong>
              <span class="small muted">点选直达抽屉</span>
            </div>
            <p id="lg-copilot-note" class="lg-copilot-note">${e(renderHeroCopilotNote(activeZone))}</p>
            <div class="lg-copilot-chip-row">
              <button type="button" class="lg-copilot-chip" data-cockpit-ai-prompt="结合未来 48 小时气象窗口，评估${e(activeZone?.name || '各监测区')}最佳适飞时段与作业建议。">48h 适飞窗口</button>
              <button type="button" class="lg-copilot-chip" data-cockpit-ai-prompt="排查${e(activeZone?.name || '当前地块')}近期高危病害与土壤微肥风险，给出防控建议。">病害与微肥研判</button>
            </div>
          </div>
        </aside>
      </section>

      <div class="lg-section-divider">
        <h2>各监测区域传感器、土壤理化配置与快捷工况演练</h2>
        <span class="v2-muted">点击上方航拍地块可切换焦点，下方保留完整 8 维传感与土壤微肥调参能力</span>
      </div>

      <div class="v2-grid">
        ${data.zones.map(z => {
          const r = z.latest_reading || {};
          const a = z.latest_assessment;
          return `<section class="v2-card" data-zone-card="${e(z.id)}">
            <div class="v2-card-head">
              <div>
                <h3>${e(z.name)}</h3>
                <p class="v2-muted v2-meta-line">${e(z.region || '自定义地区')} · 作物 ${e(cropName(z.crop))}（${e(z.growth_stage || '生长期')}）· ${e(z.area_mu)} 亩 · 土壤 <strong>${e(z.soil_type || '潮土')}</strong> (pH ${e(z.soil_ph ?? 7.1)})</p>
                <p class="v2-muted v2-meta-line">坐标 ${e(z.latitude)}, ${e(z.longitude)} · 常规间隔 ${e(z.scout_interval_hours)}h · ${z.hours_since_last_flight != null ? `距上次飞行 ${z.hours_since_last_flight}h` : '尚无历史飞行记录（可立即首飞）'}</p>
              </div>
              <div class="v2-row-tight">
                <button class="btn primary" data-v2="sync-zone" data-zone="${e(z.id)}">同步实时天气</button>
                ${!['zone_1','zone_2'].includes(z.id) ? `<button class="btn danger" data-v2="del-zone" data-zone="${e(z.id)}" data-hold-confirm="800" data-hold-hint="高危操作：请长按 0.8 秒移除监测区域">移除<span class="fg-hold-badge">长按</span></button>` : ''}
              </div>
            </div>

            <div data-zone-gauge="${e(z.id)}">${renderFlightGauge(a, r, null, z.id)}</div>

            <div class="v2-presets">
              <span class="v2-muted v2-preset-label">快捷工况演练：</span>
              ${Object.entries(scenarios).map(([k, s]) => `<button class="btn" type="button" data-v2="scenario" data-zone="${e(z.id)}" data-scenario="${e(k)}" title="${e(s.description)}">${e(s.label.split('（')[0])}</button>`).join('')}
            </div>

            <details class="v2-details">
              <summary class="v2-muted v2-summary-toggle">展开 / 手动微调 8 项田间气象传感器指标</summary>
              <form class="v2-form sensor-form" data-zone="${e(z.id)}">
                <label>冠层温度℃<input name="air_temp_c" type="number" step="0.1" value="${e(r.air_temp_c ?? 22)}"></label>
                <label>相对湿度%<input name="air_humidity_pct" type="number" step="0.1" value="${e(r.air_humidity_pct ?? 60)}"></label>
                <label>近地风速m/s<input name="wind_speed_ms" type="number" step="0.1" value="${e(r.wind_speed_ms ?? 2.0)}"></label>
                <label>阵风峰值m/s<input name="wind_gust_ms" type="number" step="0.1" value="${e(r.wind_gust_ms ?? 3.1)}"></label>
                <label>光照强度lux<input name="illuminance_lux" type="number" step="100" value="${e(r.illuminance_lux ?? 32000)}"></label>
                <label>土壤含水%<input name="soil_moisture_pct" type="number" step="0.1" value="${e(r.soil_moisture_pct ?? 35)}"></label>
                <label>叶面露水%<input name="leaf_wetness_pct" type="number" step="0.1" value="${e(r.leaf_wetness_pct ?? 20)}"></label>
                <label>现场降雨mm/h<input name="rainfall_mm" type="number" step="0.1" value="${e(r.rainfall_mm ?? 0)}"></label>
                <button class="btn primary" type="submit">保存传感并重新评分</button>
              </form>
            </details>

            <details class="v2-details-sm">
              <summary class="v2-muted v2-summary-toggle">展开 / 配置土壤种类与微量元素（pH / N / Zn / B / Fe）</summary>
              <form class="v2-form soil-form" data-zone="${e(z.id)}">
                <label>土壤种类<select name="soil_type">${window.v2SoilTypes.map(st => `<option value="${e(st)}" ${st===(z.soil_type||'潮土')?'selected':''}>${e(st)}</option>`).join('')}</select></label>
                <label>土壤 pH<input name="soil_ph" type="number" step="0.1" min="3.5" max="10" value="${e(z.soil_ph ?? 7.1)}"></label>
                <label>速效氮 N (mg/kg)<input name="soil_n_mgkg" type="number" step="1" min="5" max="400" value="${e(z.soil_n_mgkg ?? 92)}"></label>
                <label>有效锌 Zn (mg/kg)<input name="soil_zn_mgkg" type="number" step="0.05" min="0.05" max="20" value="${e(z.soil_zn_mgkg ?? 1.35)}"></label>
                <label>有效硼 B (mg/kg)<input name="soil_b_mgkg" type="number" step="0.05" min="0.05" max="10" value="${e(z.soil_b_mgkg ?? 0.65)}"></label>
                <label>有效铁 Fe (mg/kg)<input name="soil_fe_mgkg" type="number" step="0.5" min="0.5" max="150" value="${e(z.soil_fe_mgkg ?? 14.5)}"></label>
                <button class="btn primary" type="submit">保存土壤指标并更新评估</button>
              </form>
            </details>

            <div class="v2-actions">
              <button class="btn primary" data-v2="auto-dispatch" data-zone="${e(z.id)}">自动检索间隔并派发</button>
              <button class="btn" data-v2="manual-dispatch" data-zone="${e(z.id)}" data-grade="${e(a?.grade || 'C')}">人工确认派发</button>
              <button class="btn" data-v2="assess-spray" data-zone="${e(z.id)}">查看适喷校验</button>
            </div>
          </section>`;
        }).join('')}
      </div>

      <section class="v2-card">
        <div class="v2-card-head">
          <h3>最近无人机派发与间隔校验记录</h3>
          <a href="#upload" class="btn">前往航拍采集与回传 →</a>
        </div>
        <div class="v2-scroll-x">
          <table class="v2-table">
            <thead><tr><th>时间</th><th>监测区域</th><th>任务类型</th><th>触发方式</th><th>距上次飞行</th><th>状态</th><th>说明 / 关联任务</th></tr></thead>
            <tbody>
              ${data.dispatches.length ? data.dispatches.map(d => `<tr>
                <td class="v2-muted">${e(when(d.created_at))}</td>
                <td>${e(d.zone_name)}</td>
                <td>${e({scout:'常规巡田',recheck:'24h药效复检',spray:'植保喷洒'}[d.mission_type] || d.mission_type)}</td>
                <td>${e({auto:'自动调度',manual:'人工派发',manual_override:'人工确认/放行'}[d.trigger_mode] || d.trigger_mode)}</td>
                <td>${d.hours_since_last != null ? `${d.hours_since_last}h / ${d.required_interval_hours}h` : '首轮'}</td>
                <td><span class="v2-grade-pill ${d.status==='dispatched'?'excellent':d.status==='skipped_interval'?'warn':'stop'}">${e({dispatched:'已派发',skipped_interval:'冷却期跳过',blocked:'拦截禁飞',completed:'已完成'}[d.status] || d.status)}</span></td>
                <td>${e(d.reason || '')}${d.task_id ? ` · <button class="btn link-btn" data-action="task" data-id="${d.task_id}">任务 #${d.task_id}</button>` : ''}</td>
              </tr>`).join('') : '<tr><td colspan="7" class="v2-muted">暂无派发记录。点击上方「自动检索间隔并派发」或「人工确认派发」即可体验。</td></tr>'}
            </tbody>
          </table>
        </div>
      </section>
    </div>`;
  };

  function openNewZoneDialog() {
    const presets = window.v2CityPresets || [];
    openDialog(dialogHead('新增监测地区（支持任意城市实时天气 API）') + `
      <div class="dialog-body compact">
        <div class="v2-form v2-form-search">
          <label>搜索城市或地区名称<input id="geocode-query" placeholder="例如：洛阳、开封、武汉、成都、哈尔滨"></label>
          <button class="btn" type="button" id="geocode-btn">查询经纬度</button>
        </div>
        <div id="geocode-results" class="city-chips">
          ${presets.slice(0, 8).map(c => `<button type="button" class="btn" data-pick-city data-name="${e(c.name)}" data-region="${e(c.region)}" data-lat="${c.latitude}" data-lon="${c.longitude}" data-soil="${e(c.soil_type||'潮土')}" data-ph="${c.soil_ph??7.1}" data-n="${c.soil_n_mgkg??92}" data-zn="${c.soil_zn_mgkg??1.35}" data-b="${c.soil_b_mgkg??0.65}" data-fe="${c.soil_fe_mgkg??14.5}">${e(c.name)}</button>`).join('')}
        </div>
        <form id="new-zone-form" class="v2-form">
          <label class="v2-full">监测区域名称<input name="name" required placeholder="例如：区域3·洛阳小麦监测点"></label>
          <label>所属地区<input name="region" placeholder="例如：河南洛阳"></label>
          <label>种植作物<select name="crop">${cropOptions('wheat','选择作物',true)}</select></label>
          <label>生育期<input name="growth_stage" value="拔节期"></label>
          <label>面积 (亩)<input name="area_mu" type="number" step="0.5" value="15"></label>
          <label>纬度 (WGS84)<input name="latitude" type="number" step="0.0001" required value="34.6197"></label>
          <label>经度 (WGS84)<input name="longitude" type="number" step="0.0001" required value="112.4540"></label>
          <label>土壤种类<select name="soil_type">${window.v2SoilTypes.map(st => `<option value="${e(st)}">${e(st)}</option>`).join('')}</select></label>
          <label>土壤 pH<input name="soil_ph" type="number" step="0.1" value="7.1"></label>
          <label>速效氮 N (mg/kg)<input name="soil_n_mgkg" type="number" step="1" value="92"></label>
          <label>有效锌 Zn (mg/kg)<input name="soil_zn_mgkg" type="number" step="0.05" value="1.35"></label>
          <label>有效硼 B (mg/kg)<input name="soil_b_mgkg" type="number" step="0.05" value="0.65"></label>
          <label>有效铁 Fe (mg/kg)<input name="soil_fe_mgkg" type="number" step="0.5" value="14.5"></label>
          <label>常规巡检间隔 (h)<input name="scout_interval_hours" type="number" value="48"></label>
          <div class="form-actions v2-full">
            <button type="button" class="btn" data-action="close-dialog">取消</button>
            <button type="submit" class="btn primary">创建并立即同步实时天气</button>
          </div>
        </form>
      </div>`);

    const bindPicks = () => {
      $$('[data-pick-city]', dialog).forEach(btn => btn.addEventListener('click', () => {
        const form = $('#new-zone-form');
        form.elements.name.value = `监测区·${btn.dataset.name}`;
        form.elements.region.value = btn.dataset.region;
        form.elements.latitude.value = btn.dataset.lat;
        form.elements.longitude.value = btn.dataset.lon;
        if (btn.dataset.soil) form.elements.soil_type.value = btn.dataset.soil;
        if (btn.dataset.ph) form.elements.soil_ph.value = btn.dataset.ph;
        if (btn.dataset.n) form.elements.soil_n_mgkg.value = btn.dataset.n;
        if (btn.dataset.zn) form.elements.soil_zn_mgkg.value = btn.dataset.zn;
        if (btn.dataset.b) form.elements.soil_b_mgkg.value = btn.dataset.b;
        if (btn.dataset.fe) form.elements.soil_fe_mgkg.value = btn.dataset.fe;
      }));
    };
    bindPicks();
    $('#geocode-btn')?.addEventListener('click', async () => {
      const q = $('#geocode-query').value.trim();
      try {
        const res = await api(`/api/weather/geocode?q=${encodeURIComponent(q)}`);
        const box = $('#geocode-results');
        box.innerHTML = res.results.length
          ? res.results.map(c => `<button type="button" class="btn" data-pick-city data-name="${e(c.name)}" data-region="${e(c.region)}" data-lat="${c.latitude}" data-lon="${c.longitude}" data-soil="${e(c.soil_type||'潮土')}" data-ph="${c.soil_ph??7.1}" data-n="${c.soil_n_mgkg??92}" data-zn="${c.soil_zn_mgkg??1.35}" data-b="${c.soil_b_mgkg??0.65}" data-fe="${c.soil_fe_mgkg??14.5}">${e(c.name)} (${e(c.region)})</button>`).join('')
          : '<span class="v2-muted">未查到该地名，可直接填写经纬度。</span>';
        bindPicks();
      } catch (err) { toast(err.message, true); }
    });
    $('#new-zone-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      const form = ev.target;
      const body = formObject(form);
      for (const k of ['latitude','longitude','area_mu','scout_interval_hours','soil_ph','soil_n_mgkg','soil_zn_mgkg','soil_b_mgkg','soil_fe_mgkg']) {
        body[k] = Number(body[k]);
      }
      try {
        const created = await api('/api/zones', {method:'POST', body});
        dialog.close();
        toast(created.weather_synced ? `已新增「${created.name}」并同步实时天气！` : `已新增「${created.name}」（当前离线，已载入基线工况）`);
        await render();
      } catch (err) { setFormError(form, err.message); }
    });
  }

  async function runCockpitLiveTick() {
    if (autoSyncBusy || !$('#auto-sync-countdown')) return;
    autoSyncBusy = true;
    const label = $('#auto-sync-countdown');
    if (label) label.textContent = '正在同步…';
    try {
      const res = await api('/api/zones/live-tick', {method:'POST', body:{}});
      window.v2Zones = res.zones || [];
      const flyEl = $('[data-kpi-flyable]');
      if (flyEl) {
        const flyTxt = `${res.zones_flyable} / ${res.zones_total}`;
        if (window.fgMotion?.rollNumber) window.fgMotion.rollNumber(flyEl, flyTxt, { key: 'cockpit-flyable', flash: true });
        else flyEl.textContent = flyTxt;
      }
      refreshHeroFocus();
      for (const z of res.zones || []) {
        const gaugeWrap = $(`[data-zone-gauge="${z.id}"]`);
        if (gaugeWrap) {
          gaugeWrap.innerHTML = renderFlightGauge(z.latest_assessment, z.latest_reading, res.deltas?.[z.id], z.id);
          window.fgMotion?.scanAndRollNumbers(gaugeWrap);
          const ringFg = gaugeWrap.querySelector('.flight-ring-fg[data-fg-ring-target]');
          if (ringFg && window.fgMotion?.animateSvgRing) {
            window.fgMotion.animateSvgRing(ringFg, Number(ringFg.dataset.fgRingTarget));
          }
          const cardEl = gaugeWrap.closest('[data-zone-card]');
          if (cardEl && !window.fgMotion) {
            cardEl.classList.remove('v2-pulse');
            void cardEl.offsetWidth;
            cardEl.classList.add('v2-pulse');
          }
        }
        // Keep sensor form inputs fresh unless the user is actively editing one
        const sForm = $(`.sensor-form[data-zone="${z.id}"]`);
        if (sForm && z.latest_reading && !sForm.contains(document.activeElement)) {
          for (const k of ['air_temp_c','air_humidity_pct','wind_speed_ms','wind_gust_ms','illuminance_lux','soil_moisture_pct','leaf_wetness_pct','rainfall_mm']) {
            if (sForm.elements[k] && z.latest_reading[k] != null) sForm.elements[k].value = z.latest_reading[k];
          }
        }
      }
    } catch (_) {
      // Silent retry next interval so background sync never disrupts user
    } finally {
      autoSyncBusy = false;
      const sec = getAutoSyncSec();
      autoSyncRemain = sec;
      if (label) label.textContent = sec ? `${autoSyncRemain}s 后同步` : '已暂停';
    }
  }

  function startCockpitAutoSync() {
    stopCockpitAutoSync();
    const sec = getAutoSyncSec();
    const dot = $('#auto-sync-dot');
    const label = $('#auto-sync-countdown');
    if (dot) dot.classList.toggle('paused', !sec);
    if (!sec) {
      if (label) label.textContent = '已暂停';
      return;
    }
    autoSyncRemain = sec;
    if (label) label.textContent = `${autoSyncRemain}s 后同步`;
    autoSyncTimer = setInterval(() => {
      if (!$('#auto-sync-countdown')) { stopCockpitAutoSync(); return; }
      if (autoSyncBusy || document.hidden) return;
      autoSyncRemain -= 1;
      if (autoSyncRemain <= 0) {
        runCockpitLiveTick();
      } else {
        $('#auto-sync-countdown').textContent = `${autoSyncRemain}s 后同步`;
      }
    }, 1000);
  }

  function bindHeroZoneInteractions() {
    $$('[data-lg-zone]').forEach(node => {
      const pick = () => {
        activeHeroZoneId = node.getAttribute('data-lg-zone');
        refreshHeroFocus();
      };
      node.addEventListener('click', pick);
      node.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(); }
      });
    });
    $$('[data-lg-pick-zone]').forEach(btn => {
      btn.addEventListener('click', () => {
        activeHeroZoneId = btn.getAttribute('data-lg-pick-zone');
        refreshHeroFocus();
      });
    });
    const askBtn = $('[data-lg-ask-zone]');
    if (askBtn) {
      askBtn.addEventListener('click', () => {
        const zName = askBtn.getAttribute('data-lg-ask-zone');
        if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
          window.fgAgent.ask(`帮我分析「${zName}」今天适不适合飞防打药，结合近期病害给出合规用药或复检建议。`);
        }
      });
    }
  }

  function refreshHeroFocus() {
    if (!$('#lg-cockpit-hero')) return;
    const active = resolveHeroZone(window.v2Zones);
    const segWrap = $('#fg-cockpit-zone-seg');
    const svgWrap = $('#lg-aerial-svg-wrap');
    const readout = $('#lg-hero-readout');
    const railCard = $('#lg-rail-zone-card');
    const noteEl = $('#lg-copilot-note');
    if (segWrap) segWrap.innerHTML = renderHeroZoneSeg(window.v2Zones, active);
    if (svgWrap) svgWrap.innerHTML = renderAerialParcelSvg(window.v2Zones, active?.id);
    if (readout) readout.innerHTML = renderHeroReadout(active);
    if (railCard) railCard.innerHTML = renderHeroRailZone(window.v2Zones, active);
    if (noteEl) noteEl.textContent = renderHeroCopilotNote(active);
    bindHeroZoneInteractions();
    window.fgMotion?.syncAllTabLenses(segWrap || document);
    window.fgMotion?.scanAndRollNumbers(readout || document);
  }

  window.mountCockpitPage = () => {
    bindHeroZoneInteractions();

    const motionBtn = $('#lg-motion-toggle');
    if (motionBtn) {
      motionBtn.addEventListener('click', () => {
        heroMotionPaused = !heroMotionPaused;
        sessionStorage.setItem('fg-aerial-motion-paused', heroMotionPaused ? '1' : '0');
        const stage = $('#lg-aerial-stage');
        if (stage) stage.classList.toggle('is-motion-paused', heroMotionPaused);
        motionBtn.classList.toggle('is-active', !heroMotionPaused);
        motionBtn.setAttribute('aria-pressed', heroMotionPaused ? 'false' : 'true');
        motionBtn.textContent = heroMotionPaused ? '动效已停' : '动态航拍';
      });
    }

    const quickForm = $('#lg-copilot-quick-form');
    if (quickForm) {
      quickForm.addEventListener('submit', ev => {
        ev.preventDefault();
        const input = $('#lg-copilot-quick-input');
        const q = (input?.value || '').trim();
        if (!q) return;
        if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
          window.fgAgent.ask(q);
          input.value = '';
        }
      });
    }

    $('#auto-sync-mode')?.addEventListener('change', ev => {
      sessionStorage.setItem('farmguard-autosync-sec', ev.target.value);
      startCockpitAutoSync();
      if (Number(ev.target.value) > 0) runCockpitLiveTick();
    });
    startCockpitAutoSync();

    $$('.sensor-form').forEach(form => form.addEventListener('submit', async ev => {
      ev.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      for (const k of Object.keys(data)) data[k] = Number(data[k]);
      try {
        const res = await api(`/api/zones/${form.dataset.zone}/sensors/inject`, {method:'POST', body:data});
        toast(`传感已保存，ML 适飞评级 ${res.assessment.grade} 级（${res.assessment.ml_score}分）`);
        await render();
      } catch (err) { toast(err.message, true); }
    }));

    $$('.soil-form').forEach(form => form.addEventListener('submit', async ev => {
      ev.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      for (const k of ['soil_ph','soil_n_mgkg','soil_zn_mgkg','soil_b_mgkg','soil_fe_mgkg']) data[k] = Number(data[k]);
      try {
        const res = await api(`/api/zones/${form.dataset.zone}/soil`, {method:'PATCH', body:data});
        toast(`土壤指标已更新（${data.soil_type} · pH ${data.soil_ph}），重新评估为 ${res.assessment.grade} 级（${res.assessment.ml_score}分）`);
        await render();
      } catch (err) { toast(err.message, true); }
    }));
  };

  /* ================= 2. Consolidated Smart Routing & Photo Review Hub ================= */
  window.routesHubPage = async () => {
    const tab = window.routesHubTab || 'routing';
    const subCopy = {
      routing: '综合监测区作物、季节、实时微气候与历史病史完成 5 步选模推理，支持人工确认或改选任意已注册模型。',
      photos: '集中浏览田间原图、来源渠道、模型分析状态与病斑叠加框，支持批量分析与长按高危删除。',
      review: '聚焦待人工确认与纠偏的重点田间影像，人工记录独立留存，不覆盖模型原始输出。',
    }[tab] || '';

    const hubHeader = `
      <header class="fg-routes-header">
        <div>
          <h1>智能路由与复核中心</h1>
          <p>${e(subCopy)}</p>
        </div>
        <div class="heading-actions">
          ${tab !== 'routing' ? scopeSelect() : ''}
          <a href="#upload" class="btn primary">+ 上传新航拍批次</a>
        </div>
      </header>
      <nav class="fg-routes-subnav" aria-label="路由与复核子视图">
        <button type="button" class="btn ${tab==='routing'?'active':''}" data-v2="routes-tab" data-tab="routing">Agent 模型路由审核</button>
        <button type="button" class="btn ${tab==='photos'?'active':''}" data-v2="routes-tab" data-tab="photos">照片库与病斑复核</button>
        <button type="button" class="btn ${tab==='review'?'active':''}" data-v2="routes-tab" data-tab="review">待人工复核队列</button>
      </nav>`;

    if (tab === 'photos' || tab === 'review') {
      const inner = await photosPage(tab === 'review', true);
      return `<div class="v2-page">${hubHeader}${inner}</div>`;
    }

    const [routes, models, tasks] = await Promise.all([
      api('/api/routes'),
      api('/api/registry/models'),
      api('/api/tasks?scope=all'),
    ]);
    const activeModels = models.filter(m => m.enabled);
    const routableTasks = tasks.filter(t => t.saved > 0).slice(0, 12);

    return `
    <div class="v2-page">
      ${hubHeader}
      ${routableTasks.length ? `<form id="trigger-route-form" class="fg-route-trigger-bar">
        <label><span>航拍批次</span><select name="task_id">${routableTasks.map(t => `<option value="${t.id}">#${t.id} ${e(t.name)} (${t.saved}张 · ${e(t.field_name || '未绑区域')})</option>`).join('')}</select></label>
        <label><span>审核策略</span><select name="strategy"><option value="human_always">强制人工审核确认</option><option value="local_agent">本地规则 Agent（高置信自动放行）</option><option value="llm_agent">LLM 智能体路由（离线自动降级）</option></select></label>
        <button class="btn primary" type="submit">执行选模推理</button>
      </form>` : ''}

      ${routes.length ? routes.map(r => {
        const trace = Array.isArray(r.agent_trace) ? r.agent_trace : [];
        const cands = Array.isArray(r.candidates_json) ? r.candidates_json : [];
        const isPending = r.approval_status === 'pending';
        const badgeCls = isPending ? 'warn' : r.approval_status === 'rejected' ? 'stop' : 'excellent';
        const statusText = {pending:'待人工确认',approved:'人工已同意',overridden:'人工已改选',auto_approved:'高置信自动放行',rejected:'已驳回'}[r.approval_status] || r.approval_status;

        return `<section class="v2-card fg-route-card">
          <div class="fg-route-card-head">
            <div>
              <div class="fg-route-meta">路由 #${r.id} · ${r.photo_id ? '单图路由' : `批次路由 (${r.photo_count || 0} 张)`} · ${e(when(r.created_at))}</div>
              <h3>${e(r.task_name)}${r.zone_name ? ` · ${e(r.zone_name)}` : ''}</h3>
              <div class="fg-route-meta">推荐模型 <strong>${e(r.recommended_model_id)}</strong> · 当前选定 <strong>${e(r.selected_model_id || '-')}</strong></div>
            </div>
            <span class="v2-grade-pill ${badgeCls}">${statusText}</span>
          </div>

          <div class="fg-route-split">
            <div class="fg-route-pane">
              <div class="fg-route-pane-title">Agent 5 步推理轨迹</div>
              <div class="fg-route-timeline">
                ${trace.map(st => `<div class="fg-trace-step"><div class="fg-trace-num">${e(st.step)}</div><div class="fg-trace-body"><strong>${e(st.title || st.tool)}</strong><span>${e(st.result)}</span></div></div>`).join('')}
              </div>
            </div>
            <div class="fg-route-pane">
              <div class="fg-route-pane-title">候选模型综合评分对比</div>
              <div class="fg-cand-list">
                ${cands.map(c => {
                  const scorePct = Math.min(100, Math.max(0, Math.round(Number(c.score || 0) * 100)));
                  const isBest = c.model_id === r.recommended_model_id;
                  return `<div class="fg-cand-item ${isBest ? 'is-best' : ''}">
                    <div class="fg-cand-top"><strong>${e(c.name || c.model_id)}</strong><strong>${(Number(c.score||0)*100).toFixed(1)} 分</strong></div>
                    <progress class="v2-meter ${isBest ? 'good' : ''}" value="${scorePct}" max="100"></progress>
                    <div class="v2-muted v2-sub-note">${e(c.reason || '')}</div>
                  </div>`;
                }).join('')}
              </div>
            </div>
          </div>

          <div class="fg-route-footer">
            <select class="route-model-select" data-route-select="${r.id}" aria-label="选择执行推理模型">
              ${activeModels.map(m => `<option value="${e(m.model_id)}" ${m.model_id===(r.selected_model_id||r.recommended_model_id)?'selected':''}>${e(m.name)} (${e(m.model_id)})</option>`).join('')}
            </select>
            <button class="btn primary" data-v2="approve-route" data-route="${r.id}">${isPending ? '确认并执行推理' : '改选并重新推理'}</button>
            ${isPending ? `<button class="btn danger" data-v2="reject-route" data-route="${r.id}">驳回</button>` : ''}
            <button class="btn" data-action="task" data-id="${r.task_id}">查看批次照片</button>
          </div>
        </section>`;
      }).join('') : `<section class="v2-card"><p class="v2-muted">暂无路由记录。前往「航拍采集与回传」选择监测区域上传图片，系统将自动触发本地 Agent 5 步选模。</p></section>`}
    </div>`;
  };

  window.mountRoutesHubPage = () => {
    window.fgMotion?.staggerEnter(document.querySelectorAll('.fg-trace-step'), 5, 36);
    $('#trigger-route-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      const d = formObject(ev.target);
      try {
        await api(`/api/tasks/${d.task_id}/route`, {method:'POST', body:{strategy:d.strategy, force:true}});
        toast('Agent 路由推理已更新');
        await render();
      } catch (err) { toast(err.message, true); }
    });
  };

  /* ================= 3. Pluggable Model Registry Center ================= */
  window.registryPage = async () => {
    const models = await api('/api/registry/models');
    return heading(
      '插件式模型注册中心',
      '采用标准热插拔注册机制：当前已内置 2 个核心主监测模型（小麦病害 + 玉米病害）并支持随时注册新作物、新病害或虫害的检测/分割/分类模型。',
      `<button class="btn" data-v2="scan-registry">扫描本地插件目录</button><button class="btn primary" data-v2="open-register-model">+ 注册新模型插件</button>`
    ) + `
    <div class="v2-page">
      <div class="v2-grid">
        ${models.map(m => {
          const crops = Array.isArray(m.applicable_crops) ? m.applicable_crops : [];
          const months = Array.isArray(m.applicable_months) ? m.applicable_months : [];
          const labels = m.labels_json && typeof m.labels_json === 'object' ? Object.values(m.labels_json) : [];
          const metrics = m.metrics_json || {};
          const climate = m.climate_profile || {};
          return `<section class="v2-card">
            <div class="v2-card-head">
              <div>
                <div class="v2-kicker">${e(m.model_id)} · ${e(m.task_type.toUpperCase())} · ${e({disease:'病害监测',pest:'虫害监测',weed:'杂草监测'}[m.target_type] || m.target_type)}</div>
                <h3>${e(m.name)}</h3>
              </div>
              <span class="v2-grade-pill ${m.enabled ? 'excellent' : 'warn'}">${m.enabled ? '已启用' : '已停用'}</span>
            </div>
            <p class="v2-muted">适用作物：<strong>${e(crops.map(cropName).join('、') || '通用')}</strong> · 高发月份：${e(months.join(',') || '全年')}</p>
            <p class="v2-muted">气候先验：${e(climate.desc || (climate.temp_range ? `${climate.temp_range[0]}–${climate.temp_range[1]}℃` : '全气候'))} · 严重度方式：<code>${e(m.severity_mode)}</code></p>
            ${metrics.test_top1 ? `<p class="v2-muted">历史独立测试 Top-1：<strong>${(metrics.test_top1*100).toFixed(1)}%</strong> · 宏F1：<strong>${(metrics.test_macro_f1*100).toFixed(1)}%</strong> · 耗时 ${metrics.mean_inference_ms} ms</p>` : `<p class="v2-muted">运行时：<code>${e(m.runtime)}</code> · 版本 ${e(m.version)}</p>`}
            <div class="v2-badges-wrap">${labels.map(l => `<span class="badge">${e(l)}</span>`).join('')}</div>
            <div class="v2-actions">
              <button class="btn ${m.enabled ? '' : 'primary'}" data-v2="toggle-model" data-model="${e(m.model_id)}" data-enabled="${!m.enabled}">${m.enabled ? '停用模型' : '启用模型'}</button>
              ${m.enabled ? `<button class="btn" data-v2="test-model" data-model="${e(m.model_id)}" data-name="${e(m.name)}">传图试跑</button>` : ''}
              ${!m.is_builtin ? `<button class="btn danger" data-v2="delete-model" data-model="${e(m.model_id)}" data-hold-confirm="800" data-hold-hint="高危操作：请长按 0.8 秒卸载模型插件">卸载插件<span class="fg-hold-badge">长按</span></button>` : ''}
            </div>
          </section>`;
        }).join('')}
      </div>
      <div class="v2-card">
        <div class="v2-card-head"><h3>模型插件热插拔说明</h3><span class="v2-muted">目录：models/registry/&lt;model_id&gt;/plugin.json</span></div>
        <p class="v2-muted">系统支持直接上传 Ultralytics YOLOv8 <code>detect / segment / classify</code> 权重（<code>.pt</code>）在线注册；即便暂未上传权重，也可先注册作物/虫害插件包并启用视觉病斑分割启发式演练模式，Agent 路由会自动发现并纳入候选列表。</p>
      </div>
    </div>`;
  };

  function openRegisterModelDialog() {
    openDialog(dialogHead('注册新监测模型插件（热插拔接入）') + `
      <div class="dialog-body compact">
        <form id="register-model-form" class="v2-form">
          <label>模型唯一 ID<input name="model_id" required placeholder="例如：pest_aphid_det_v1"></label>
          <label>模型显示名称<input name="name" required placeholder="例如：麦田蚜虫目标检测模型"></label>
          <label>任务类型<select name="task_type"><option value="detect">目标检测 (detect)</option><option value="segment">实例分割 (segment)</option><option value="classify">图像分类 (classify)</option></select></label>
          <label>监测对象<select name="target_type"><option value="pest">虫害 (pest)</option><option value="disease">病害 (disease)</option><option value="weed">杂草 (weed)</option></select></label>
          <label>适用作物 (逗号分隔)<input name="applicable_crops" value="wheat" placeholder="wheat,corn,rice"></label>
          <label>高发月份 (逗号分隔)<input name="applicable_months" value="4,5,6,7,8" placeholder="4,5,6"></label>
          <label class="v2-full">识别标签 (逗号分隔)<input name="labels" required value="蚜虫,玉米螟,健康" placeholder="蚜虫,健康"></label>
          <label class="v2-full">可选上传模型权重 (.onnx 推荐 / .pt)<input name="weights" type="file" accept=".onnx,.pt"><small class="v2-muted">留空则以启发式病斑/目标插件模式立即可用；支持最大 100MB 的安全 .onnx 或可信 .pt 权重。</small></label>
          <label class="v2-full v2-check-row"><input name="trust_pt" type="checkbox" value="true"> 上传 .pt 时确认来源完全可信（.pt 含 Pickle 序列化，生产环境推荐优先使用 .onnx）</label>
          <div class="form-actions v2-full">
            <button type="button" class="btn" data-action="close-dialog">取消</button>
            <button type="submit" class="btn primary">立即注册并启用</button>
          </div>
        </form>
      </div>`);
    $('#register-model-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      try {
        const res = await api('/api/registry/models', {method:'POST', body:fd});
        dialog.close();
        toast(`模型「${res.name}」已热注册并启用，路由中心立即可选！`);
        await render();
      } catch (err) { setFormError(ev.target, err.message); }
    });
  }

  function openTestModelDialog(modelId, modelName) {
    openDialog(dialogHead(`在线试跑：${modelName}`) + `
      <div class="dialog-body compact">
        <form id="test-model-form" class="v2-form">
          <label class="v2-full">选择田间测试图片<input name="file" type="file" required accept=".jpg,.jpeg,.png,.webp"></label>
          <button type="submit" class="btn primary">运行推理与严重度评估</button>
        </form>
        <div id="test-model-out" class="v2-mt-md"></div>
      </div>`);
    $('#test-model-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      const out = $('#test-model-out');
      out.innerHTML = '<div class="loading">正在推理与分割计算…</div>';
      try {
        const res = await api(`/api/registry/models/${encodeURIComponent(modelId)}/test`, {method:'POST', body:new FormData(ev.target)});
        out.innerHTML = `<div class="v2-ok">
          <strong>识别结论：${e(res.primary_label)}（置信度 ${(Number(res.disease_confidence||0)*100).toFixed(1)}%）</strong><br>
          严重度：<strong>${res.severity_level} 级 · ${e(res.grade_label)}</strong> · 病斑面积占比 ${(Number(res.lesion_area_ratio||0)*100).toFixed(1)}% · 检出区域 ${res.detection_count || 0} 处 · 耗时 ${res.inference_ms} ms
        </div>`;
      } catch (err) { out.innerHTML = `<div class="v2-danger">${e(err.message)}</div>`; }
    });
  }

  /* ================= 4. Severity -> Prescription -> Dispensing -> Spraying -> 24h Closed Loop ================= */
  window.closedLoopPage = async () => {
    const [severities, prescriptions, dispenses, sprays, followups, efficacies, pesticides] = await Promise.all([
      api('/api/severity'),
      api('/api/prescriptions'),
      api('/api/dispense'),
      api('/api/spray'),
      api('/api/followups'),
      api('/api/efficacy'),
      api('/api/pesticides'),
    ]);
    const batchSevs = severities.filter(s => s.photo_id == null);

    return heading(
      '分级配药与 24h 药效闭环',
      '从区域病情指数 (DI) 分级 → 历史药效与抗药性轮换智能配药 → 自动配药机 → 二次适喷校验与无人喷洒 → 24h 自动复检与防效反哺。'
    ) + `
    <div class="v2-page">
      <!-- Stage 1: Batch Severity Reports -->
      <section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">STEP 1 · SEVERITY GRADING (DI)</div><h3>区域病虫害严重度分级报告（批次综合 DI）</h3></div>
          <span class="v2-muted">公式：DI = Σ(各级样本数 × 级值) / (总样本 × 4) × 100</span>
        </div>
        <div class="v2-scroll-x">
          <table class="v2-table">
            <thead><tr><th>报告 / 任务</th><th>监测区域</th><th>主导病虫害</th><th>病斑面积比 / 检出数</th><th>病情指数 DI</th><th>综合等级</th><th>操作</th></tr></thead>
            <tbody>
              ${batchSevs.length ? batchSevs.map(s => `<tr>
                <td>#${s.id} · ${e(s.task_name)}</td>
                <td>${e(s.zone_name)} (${e(s.area_mu || 10)}亩)</td>
                <td><strong>${e(s.primary_target)}</strong></td>
                <td>${(Number(s.lesion_area_ratio||0)*100).toFixed(1)}% / ${s.detection_count || 0} 处</td>
                <td><strong>${Number(s.disease_index || 0).toFixed(1)}</strong></td>
                <td><span class="v2-grade-pill ${sevColors[s.severity_level] || 'good'}">${s.severity_level}级 · ${e(s.grade_label)}</span></td>
                <td>
                  ${s.severity_level > 0 ? `<button class="btn primary" data-v2="gen-rx" data-sev="${s.id}">生成智能配药处方</button>` : '<span class="v2-muted">健康无需施药</span>'}
                  <button class="btn" data-v2="override-sev" data-sev="${s.id}" data-cur="${s.severity_level}">人工调级</button>
                </td>
              </tr>`).join('') : '<tr><td colspan="7" class="v2-muted">暂无批次分级报告。上传图片并完成模型推理后，系统自动计算单图与区域综合 DI。</td></tr>'}
            </tbody>
          </table>
        </div>
      </section>

      <!-- Stage 2: Smart Prescriptions + Stage 3: Auto Dispensing -->
      <div class="v2-grid">
        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">STEP 2 · SMART PRESCRIPTION</div><h3>历史驱动智能配药处方单</h3></div>
            <span class="v2-muted">${prescriptions.length} 条</span>
          </div>
          ${prescriptions.length ? prescriptions.map(pr => {
            const basis = pr.decision_basis || {};
            const notes = basis.notes || [];
            const hasDisp = dispenses.some(d => d.prescription_id === pr.id);
            return `<div class="v2-subcard">
              <div class="v2-row-between">
                <strong>处方 #${pr.id} · ${e(pr.pesticide_name)}</strong>
                <span class="v2-grade-pill ${pr.approval_status==='approved'?'excellent':'warn'}">${pr.approval_status==='approved'?'已签发':'待人工审核'}</span>
              </div>
              <p class="v2-muted v2-rx-line">${e(pr.zone_name)} · ${e(pr.primary_target)} (${pr.severity_level}级) · 机理 ${e(pr.moa_group)}</p>
              <p class="v2-rx-formula"><strong>配比方案：</strong>母液 <strong>${pr.concentrate_ml} mL</strong> + 兑水 <strong>${pr.water_liters} L</strong>（稀释 ${e(pr.dilution_ratio)}，总药液 ${pr.total_liquid_liters} L / ${pr.area_mu} 亩）</p>
              <ul class="v2-muted v2-notes-list">${notes.map(n => `<li>${e(n)}</li>`).join('')}</ul>
              <div class="v2-actions">
                ${pr.approval_status!=='approved' ? `<button class="btn primary" data-v2="approve-rx" data-rx="${pr.id}">农技审核签发处方</button>` : !hasDisp ? `<button class="btn primary" data-v2="start-dispense" data-rx="${pr.id}">下发自动配药机器人</button>` : '<span class="v2-muted">已下发至自动配药平台</span>'}
                <a class="btn" href="/api/prescriptions/${pr.id}/report.pdf?download=1" target="_blank">导出标准 PDF 处方单</a>
              </div>
            </div>`;
          }).join('') : '<p class="v2-muted">暂无处方单。在上方严重度报告点击「生成智能配药处方」即可结合历史防效与抗药性轮换生成。</p>'}
        </section>

        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">STEP 3 · EMBODIED DISPENSING</div><h3>自动配药机 / 具身机器人状态</h3></div>
            <span class="v2-muted">${dispenses.length} 条</span>
          </div>
          ${dispenses.length ? dispenses.map(o => {
            const hasSpray = sprays.some(sp => sp.dispense_order_id === o.id);
            return `<div class="v2-subcard">
              <div class="v2-row-between">
                <strong>配药单 #${o.id} · ${e(o.pesticide_name)}</strong>
                <span class="v2-grade-pill ${o.state==='ready'?'excellent':'good'}">${e(dispenseLabels[o.state] || o.state)} (${o.progress_pct}%)</span>
              </div>
              <progress class="v2-meter ${o.state==='ready'?'good':''}" value="${Number(o.progress_pct)||0}" max="100"></progress>
              <p class="v2-muted">${e(o.zone_name)} · 目标母液 ${o.actual_concentrate_ml} mL · 兑水 ${o.actual_water_liters} L · 适配器 <code>${e(o.adapter_type)}</code></p>
              <div class="v2-actions">
                ${o.state!=='ready' ? `<button class="btn primary" data-v2="advance-dispense" data-order="${o.id}" data-complete="true">一键完成混匀就绪</button><button class="btn" data-v2="advance-dispense" data-order="${o.id}" data-complete="false">推进下一步</button>` : !hasSpray ? `<button class="btn primary" data-v2="dispatch-spray" data-order="${o.id}">执行适喷校验并起飞喷洒</button>` : '<span class="v2-muted">已装药并转入无人喷洒平台</span>'}
              </div>
            </div>`;
          }).join('') : '<p class="v2-muted">暂无自动配药工单。签发处方后点击「下发自动配药机器人」。</p>'}
        </section>
      </div>

      <!-- Stage 4: Unmanned Spraying + Stage 5: 24h Followup & Efficacy Closed Loop -->
      <div class="v2-grid">
        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">STEP 4 · AUTONOMOUS SPRAYING</div><h3>自动值守无人机喷洒作业</h3></div>
            <span class="v2-muted">${sprays.length} 条</span>
          </div>
          ${sprays.length ? sprays.map(sp => `<div class="v2-subcard">
            <div class="v2-row-between">
              <strong>喷洒单 #${sp.id} · ${e(sp.zone_name)}</strong>
              <span class="v2-grade-pill ${sp.state==='completed'?'excellent':'good'}">${e(sprayLabels[sp.state] || sp.state)} (${sp.progress_pct}%)</span>
            </div>
            <progress class="v2-meter ${sp.state==='completed'?'good':''}" value="${Number(sp.progress_pct)||0}" max="100"></progress>
            <p class="v2-muted">药剂：${e(sp.pesticide_name)} · 起飞适喷校验：<strong>${e(sp.preflight_grade || '-')}级 (${sp.preflight_score || '-'}分)</strong> · 已喷 ${sp.sprayed_area_mu}/${sp.area_mu} 亩</p>
            <div class="v2-actions">
              ${sp.state!=='completed' ? `<button class="btn primary" data-v2="advance-spray" data-spray="${sp.id}" data-complete="true">完成喷洒并自动建 24h 复检</button><button class="btn" data-v2="advance-spray" data-spray="${sp.id}" data-complete="false">推进进度</button>` : '<span class="v2-muted">作业完成 · 已自动生成 T+24h 药效复检计划</span>'}
            </div>
          </div>`).join('') : '<p class="v2-muted">暂无喷洒作业。配液就绪后将自动执行严格适喷校验并派发植保无人机。</p>'}
        </section>

        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">STEP 5 · 24H RECHECK CLOSED LOOP</div><h3>24 小时后药效复检调度</h3></div>
            <span class="v2-muted">${followups.length} 条</span>
          </div>
          ${followups.length ? followups.map(f => `<div class="v2-subcard">
            <div class="v2-row-between">
              <strong>复检 #${f.id} · ${e(f.zone_name)}</strong>
              <span class="v2-grade-pill ${f.status==='evaluated'?'excellent':f.status==='dispatched'?'good':'warn'}">${e({scheduled:'等待 24h 窗口',waiting_weather:'待适飞气象',dispatched:'复飞任务已派发',evaluated:'闭环评估完成'}[f.status] || f.status)}</span>
            </div>
            <p class="v2-muted">原病害：${e(f.primary_target)} (施药前 DI=${f.before_di}) · 药剂：${e(f.pesticide_name)} · 计划时间：${e(when(f.due_at))}</p>
            <div class="v2-actions">
              ${f.status==='scheduled' ? `<button class="btn" data-v2="ff-followup" data-fup="${f.id}">模拟快进 24 小时</button><button class="btn primary" data-v2="trigger-followup" data-fup="${f.id}">触发适飞评估并复飞</button>` : ''}
              ${f.status==='waiting_weather' ? `<button class="btn primary" data-v2="trigger-followup" data-fup="${f.id}">重新检测适飞并复飞</button>` : ''}
              ${f.status==='dispatched' ? `<button class="btn primary" data-v2="eval-efficacy" data-fup="${f.id}" data-before="${f.before_di}">录入复检结果并评估药效</button>` : ''}
              ${f.status==='evaluated' ? '<span class="v2-muted">已闭环归档并反哺药剂历史防效</span>' : ''}
            </div>
          </div>`).join('') : '<p class="v2-muted">喷洒完成后将自动创建 T+24h 药效复检任务，回归适飞调度形成闭环。</p>'}
        </section>
      </div>

      <!-- Stage 6: Efficacy Evaluations & Pesticide Feedback Ledger -->
      <section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">STEP 6 · DATA FEEDBACK LEDGER</div><h3>药效评估结果与药剂库历史防效反哺</h3></div>
        </div>
        <div class="v2-scroll-x-gap">
          <table class="v2-table">
            <thead><tr><th>评估时间</th><th>区域 / 病害</th><th>使用药剂</th><th>施药前 DI</th><th>24h 复检 DI</th><th>病情减退率</th><th>防治评级</th><th>闭环动作</th></tr></thead>
            <tbody>
              ${efficacies.length ? efficacies.map(ev => `<tr>
                <td class="v2-muted">${e(when(ev.evaluated_at))}</td>
                <td>${e(ev.zone_name)} · ${e(ev.primary_target)}</td>
                <td>${e(ev.pesticide_name)}<div class="v2-muted">${e(ev.moa_group)}</div></td>
                <td>${ev.before_di} (${e(ev.before_grade)})</td>
                <td>${ev.after_di} (${e(ev.after_grade)})</td>
                <td><strong>${ev.reduction_rate_pct}%</strong></td>
                <td><span class="v2-grade-pill ${ev.verdict==='excellent'?'excellent':ev.verdict==='effective'?'good':'stop'}">${e(verdictLabels[ev.verdict] || ev.verdict)}</span></td>
                <td>${ev.next_action==='rotate_pesticide_respray' ? `<button class="btn primary" data-v2="rotate-rx" data-sev="${ev.after_report_id}" data-moa="${e(ev.moa_group)}">一键轮换药剂复喷</button>` : '<span class="v2-muted">已反哺药效台账 · 结案</span>'}</td>
              </tr>`).join('') : '<tr><td colspan="8" class="v2-muted">完成 24h 复检评估后，此处展示施药前后 DI 对比、减退率与数据闭环反哺记录。</td></tr>'}
            </tbody>
          </table>
        </div>
        <details>
          <summary class="v2-muted v2-summary-toggle">查看农药知识库与实时闭环实测防效权重（${pesticides.length} 种药剂）</summary>
          <table class="v2-table v2-table-mt">
            <thead><tr><th>药剂名称</th><th>作用机理 (MOA)</th><th>适用病虫害</th><th>基准防效</th><th>闭环实测防效</th><th>样本数</th></tr></thead>
            <tbody>
              ${pesticides.map(p => `<tr>
                <td><strong>${e(p.name)}</strong></td>
                <td>${e(p.moa_group)}</td>
                <td class="v2-muted">${e((p.target_labels||[]).slice(0,5).join('、'))}</td>
                <td>${(Number(p.base_efficacy_score||0)*100).toFixed(0)}%</td>
                <td>${p.measured_efficacy_score != null ? `<strong>${(Number(p.measured_efficacy_score)*100).toFixed(1)}%</strong>` : '待闭环采样'}</td>
                <td>${p.efficacy_samples || 0}</td>
              </tr>`).join('')}
            </tbody>
          </table>
        </details>
      </section>
    </div>`;
  };

  /* ================= 5. Live Drone Camera Simulator (frame_source + Decoupled MJPEG & Async AI) ================= */
  let camPollTimer = null;
  let camAutoSnapTimer = null;
  let camAutoSnapOn = false;

  window.stopLiveCameraPolling = () => {
    if (camPollTimer) { clearInterval(camPollTimer); camPollTimer = null; }
    if (camAutoSnapTimer) { clearInterval(camAutoSnapTimer); camAutoSnapTimer = null; }
    camAutoSnapOn = false;
  };

  function renderCamResultHtml(st) {
    const res = st?.latest_result;
    if (!st?.running) {
      return `<div class="v2-muted">启动摄像头图传后，后台异步推理线程将每 ${e(st?.infer_interval ?? 0.6)} 秒自动抽帧识别，完全不阻塞画面流畅度。</div>`;
    }
    if (!st.infer_enabled) {
      return `<div class="v2-muted">实时 AI 识别已暂停（画面保持纯图传模式）。</div>`;
    }
    if (!res) {
      return `<div class="v2-muted">等待首帧异步识别结果…</div>`;
    }
    if (res.error) {
      return `<div class="v2-danger">识别异常：${e(res.error)}</div>`;
    }
    const lv = Number(res.severity_level ?? 0);
    const sevCls = sevColors[lv] || 'good';
    const cands = Array.isArray(res.disease_candidates) ? res.disease_candidates.slice(0, 3) : [];
    return `
      <div class="cam-res-head">
        <div>
          <div class="v2-kicker">REAL-TIME INFERENCE</div>
          <strong class="cam-res-title">${e(res.primary_label || '未知')}</strong>
        </div>
        <span class="v2-grade-pill ${sevCls}">${lv}级 · ${e(res.grade_label || '健康')}</span>
      </div>
      <div class="v2-muted cam-res-meta">
        病斑占比 <strong>${(Number(res.lesion_area_ratio || 0) * 100).toFixed(1)}%</strong> · 检出区域 <strong>${res.detection_count || 0}</strong> 处 · 推理耗时 <strong>${res.inference_ms || '-'} ms</strong>
      </div>
      <div class="v2-badges-wrap">
        ${res.inference_backend ? `<span class="badge">${e(res.inference_backend === 'onnx_runtime' ? 'ONNX Runtime' : res.inference_backend)}</span>` : ''}
        ${res.smoothed ? `<span class="badge">防抖平滑 (${res.smooth_window || 5}帧)</span>` : ''}
        ${res.temperature && Math.abs(Number(res.temperature) - 1.0) > 0.001 ? `<span class="badge">温度校准 T=${e(res.temperature)}</span>` : ''}
        ${res.ood_suspected ? `<span class="v2-grade-pill stop">OOD 分布外告警</span>` : ''}
      </div>
      <div class="cam-cand-list">
        ${cands.map(c => {
          const pct = Math.min(100, Math.max(0, Math.round(Number(c.confidence || 0) * 100)));
          const isTop = c.label === res.primary_label;
          return `<div class="cam-cand-item"><div class="cam-cand-row"><span>${e(c.label)}</span><span>${(Number(c.confidence || 0) * 100).toFixed(1)}%</span></div><progress class="cam-cand-meter ${isTop ? 'is-primary' : ''}" value="${pct}" max="100"></progress></div>`;
        }).join('')}
      </div>
      <div class="v2-muted cam-res-foot">模型：<code>${e(res.model_id || st.model_id)}</code> · 更新于 ${e(when(res.analyzed_at))}</div>
    `;
  }

  function syncCamHud(st) {
    const hud = $('#live-cam-hud');
    const fpsEl = $('#live-cam-fps');
    const box = $('#live-cam-result');
    const taskInfo = $('#live-cam-task-info');
    if (fpsEl) {
      if (st.reconnecting) {
        fpsEl.textContent = `RECONNECTING · 第 ${st.reconnect_attempt || 1} 次自动重连中…`;
      } else if (st.running) {
        const capFps = st.capture_fps ?? st.fps ?? 0;
        const preFps = st.preview_fps ? ` / 预览 ${st.preview_fps} FPS` : '';
        fpsEl.textContent = `LIVE · ${st.width}×${st.height} · 采集 ${capFps} FPS${preFps}${st.recording ? ` · REC (${st.recording_frames || 0}帧)` : ''}`;
      } else {
        fpsEl.textContent = '未连接视频源';
      }
    }
    if (hud) {
      const r = st.latest_result;
      if (st.running && r && !r.error) {
        const lv = Number(r.severity_level ?? 0);
        hud.classList.remove('is-hidden');
        hud.innerHTML = `<span class="v2-kicker">实时识别 HUD</span><strong>${e(r.primary_label)} · ${(Number(r.disease_confidence||0)*100).toFixed(0)}%</strong><span class="v2-grade-pill ${sevColors[lv]||'good'}">${lv}级 ${e(r.grade_label)} · 占比 ${(Number(r.lesion_area_ratio||0)*100).toFixed(1)}%</span>`;
      } else {
        hud.classList.add('is-hidden');
      }
    }
    if (box) box.innerHTML = renderCamResultHtml(st);
    if (taskInfo) {
      taskInfo.innerHTML = st.active_task_id
        ? `当前抓拍批次：<strong>任务 #${st.active_task_id}</strong>（已入库 <strong>${st.captured_count}</strong> 张） · <a href="#routes" class="btn link-btn">去路由审核</a> · <a href="#closedloop" class="btn link-btn">去分级配药</a>`
        : '点击「抓拍入库并进入闭环」自动创建航拍任务并触发 Agent 路由与 DI 分级。';
    }
  }

  window.liveCameraShell = () => `
    <div id="live-camera-root" class="v2-page">
      <div class="cam-stage-grid">
        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">UAV SIMULATED LIVE FEED · FRAME_SOURCE</div><h3>实时无人机图传画面（外接摄像头 / RTSP 流）</h3></div>
            <span id="cam-conn-pill" class="v2-grade-pill warn">待启动</span>
          </div>
          <div class="cam-viewport" id="cam-viewport">
            <div class="cam-placeholder">
              <h3>外接摄像头待接入</h3>
              <p>选择右侧识别到的 USB 外接摄像头（支持 MJPG 60/90 FPS 高速采集）或内置演示源，点击「启动实时图传」即可开启采集与异步 AI 病害识别。</p>
            </div>
            <div id="live-cam-hud" class="cam-hud-badge is-hidden"></div>
            <span id="live-cam-fps" class="cam-hud-fps">未连接视频源</span>
          </div>
          <div class="cam-toolbar">
            <div class="cam-btn-group">
              <button class="btn primary" type="button" id="cam-start-btn">启动实时图传</button>
              <button class="btn danger" type="button" id="cam-stop-btn" disabled>停止图传</button>
              <button class="btn blue" type="button" id="cam-snap-btn" disabled>抓拍入库并进入闭环</button>
              <button class="btn" type="button" id="cam-autosnap-btn" disabled>开启每5秒自动巡拍</button>
              <button class="btn" type="button" id="cam-record-btn" disabled>开始本地录像</button>
            </div>
            <div class="cam-toggles">
              <label><input type="checkbox" id="cam-infer-toggle" checked> 异步 AI 识别</label>
              <label><input type="checkbox" id="cam-overlay-toggle" checked> 画面叠加病斑框</label>
            </div>
          </div>
          <p id="live-cam-task-info" class="v2-muted cam-task-info">点击「抓拍入库并进入闭环」自动创建航拍任务并触发 Agent 路由与 DI 分级。</p>
        </section>

        <div class="cam-side-col">
          <section class="v2-card">
            <div class="v2-card-head">
              <h3>摄像头与图传参数</h3>
              <button class="btn" type="button" id="cam-probe-btn">重新扫描设备</button>
            </div>
            <form id="cam-config-form" class="v2-form cam-config-form">
              <label class="cam-field-full">选择摄像头 / 视频源
                <select name="source" id="cam-source-select"><option value="0">正在扫描摄像头…</option></select>
              </label>
              <label class="cam-field-full">或手动输入 RTSP / 本地视频路径（可选）
                <input name="custom_source" placeholder="留空则使用上方下拉选择，如 rtsp://192.168.1.10/live">
              </label>
              <label>Windows 采集后端
                <select name="backend"><option value="msmf" selected>msmf (高帧率推荐 · 60/90FPS)</option><option value="dshow">dshow (老设备兼容)</option><option value="auto">auto (自动选择)</option></select>
              </label>
              <label>画面分辨率
                <select name="resolution"><option value="1280x720" selected>1280×720 (720p 高速推荐)</option><option value="640x480">640×480 (480p 极限90帧)</option><option value="1920x1080">1920×1080 (1080p 全高清)</option><option value="960x540">960×540 (紧凑)</option></select>
              </label>
              <label>目标采集帧率
                <select name="fps"><option value="90" selected>90 FPS (高速外接推荐)</option><option value="60">60 FPS (高清流畅)</option><option value="120">120 FPS (超高帧率)</option><option value="30">30 FPS (标准兼容)</option></select>
              </label>
              <label>采集视频编码
                <select name="codec"><option value="MJPG" selected>MJPG (高帧率必须)</option><option value="YUYV">YUYV (无压缩/低帧)</option><option value="H264">H264 (硬件编码)</option></select>
              </label>
              <label class="cam-field-full">关联监测区域（抓拍自动归属）
                <select name="zone_id" id="cam-zone-select">${zoneOptions(zones[0]?.id || 'zone_1')}</select>
              </label>
              <label class="cam-field-full">实时识别模型（热切换）
                <select name="model_id" id="cam-model-select"><option value="wheat_disease_v2">正在读取注册表…</option></select>
              </label>
              <label>识别频率
                <select name="infer_interval"><option value="0.4">极快 (0.4s)</option><option value="0.6" selected>均衡 (0.6s)</option><option value="1.0">节能 (1.0s)</option><option value="2.0">低频 (2.0s)</option></select>
              </label>
              <label>高危自动抓拍
                <select name="auto_capture_severity"><option value="0" selected>关闭</option><option value="3">≥3级重度自动抓拍</option><option value="4">4级极重度自动抓拍</option></select>
              </label>
            </form>
          </section>

          <section class="v2-card">
            <div class="v2-card-head"><h3>实时病害与严重度监测</h3></div>
            <div id="live-cam-result" class="cam-result-box"><div class="v2-muted">等待摄像头启动…</div></div>
          </section>
        </div>
      </div>
    </div>`;

  window.mountLiveCamera = async () => {
    window.stopLiveCameraPolling();
    const root = $('#live-camera-root');
    if (!root) return;

    const form = $('#cam-config-form');
    const sourceSel = $('#cam-source-select');
    const modelSel = $('#cam-model-select');
    const startBtn = $('#cam-start-btn');
    const stopBtn = $('#cam-stop-btn');
    const snapBtn = $('#cam-snap-btn');
    const autoSnapBtn = $('#cam-autosnap-btn');
    const recordBtn = $('#cam-record-btn');
    const inferToggle = $('#cam-infer-toggle');
    const overlayToggle = $('#cam-overlay-toggle');
    const connPill = $('#cam-conn-pill');
    let isRecording = false;

    const applyRunningUI = (st) => {
      const on = !!st.running;
      isRecording = !!st.recording;
      startBtn.disabled = on;
      stopBtn.disabled = !on;
      snapBtn.disabled = !on;
      autoSnapBtn.disabled = !on;
      if (recordBtn) {
        recordBtn.disabled = !on;
        recordBtn.textContent = isRecording ? `停止录像 (${st.recording_frames || 0}帧)` : '开始本地录像';
        recordBtn.className = isRecording ? 'btn danger' : 'btn';
      }
      connPill.className = `v2-grade-pill ${st.reconnecting ? 'warn' : (on ? 'excellent' : (st.error ? 'stop' : 'warn'))}`;
      connPill.textContent = st.reconnecting ? `重连中 (${st.reconnect_attempt || 1})` : (on ? (isRecording ? '图传+录像中' : '实时图传中') : (st.error ? '采集异常' : '待启动'));
      const vp = $('#cam-viewport');
      if (vp) {
        const existingImg = $('#live-cam-feed', vp);
        if (on && !existingImg) {
          vp.querySelector('.cam-placeholder')?.remove();
          const img = document.createElement('img');
          img.id = 'live-cam-feed';
          img.alt = '实时无人机图传画面';
          img.src = `/api/camera/stream?t=${Date.now()}`;
          vp.prepend(img);
        } else if (!on && existingImg) {
          existingImg.remove();
          const ph = document.createElement('div');
          ph.className = 'cam-placeholder';
          ph.innerHTML = `<h3>${st.error ? '视频流已中断' : '实时图传已停止'}</h3><p>${e(st.error || '选择摄像头设备后点击「启动实时图传」即可重新连接。')}</p>`;
          vp.prepend(ph);
        }
      }
      syncCamHud(st);
    };

    const loadDevicesAndModels = async () => {
      try {
        const [devRes, models] = await Promise.all([api('/api/camera/devices'), api('/api/registry/models')]);
        const devs = devRes.devices || [];
        sourceSel.innerHTML = devs.length
          ? devs.map(d => `<option value="${e(d.id)}" ${d.id===devRes.status?.source?'selected':''}>${e(d.label)}</option>`).join('')
          : '<option value="0">摄像头 #0（未检测到，可点击重新扫描）</option><option value="demo:samples">内置农田航拍演示源</option>';
        const enabledModels = (models || []).filter(m => m.enabled);
        modelSel.innerHTML = enabledModels.map(m => `<option value="${e(m.model_id)}" ${m.model_id===devRes.status?.model_id?'selected':''}>${e(m.name)}</option>`).join('');
        if (devRes.status) {
          inferToggle.checked = !!devRes.status.infer_enabled;
          overlayToggle.checked = !!devRes.status.overlay_enabled;
          applyRunningUI(devRes.status);
        }
      } catch (err) { toast(err.message, true); }
    };

    await loadDevicesAndModels();

    $('#cam-probe-btn')?.addEventListener('click', async () => {
      toast('正在扫描可用摄像头设备…');
      await loadDevicesAndModels();
      toast('摄像头设备列表已刷新');
    });

    startBtn?.addEventListener('click', async () => {
      const fd = formObject(form);
      const [w, h] = String(fd.resolution || '1280x720').split('x').map(Number);
      const fps = Number(fd.fps || 90);
      const codec = fd.codec || 'MJPG';
      const source = (fd.custom_source || '').trim() || fd.source || '0';
      startBtn.disabled = true;
      try {
        const st = await api('/api/camera/start', {
          method: 'POST',
          body: {
            source, backend: fd.backend || 'msmf', width: w, height: h, fps, codec,
            zone_id: fd.zone_id || 'zone_1', model_id: fd.model_id || 'wheat_disease_v2',
            infer_enabled: inferToggle.checked, overlay_enabled: overlayToggle.checked,
            infer_interval: Number(fd.infer_interval || 0.6),
            auto_capture_severity: Number(fd.auto_capture_severity || 0),
          },
        });
        applyRunningUI(st);
        toast(`实时图传已启动（视频源：${source}）`);
      } catch (err) {
        startBtn.disabled = false;
        toast(err.message, true);
      }
    });

    stopBtn?.addEventListener('click', async () => {
      if (camAutoSnapTimer) { clearInterval(camAutoSnapTimer); camAutoSnapTimer = null; camAutoSnapOn = false; autoSnapBtn.textContent = '开启每5秒自动巡拍'; }
      try {
        const st = await api('/api/camera/stop', {method:'POST'});
        applyRunningUI(st);
        toast('已停止图传并释放摄像头');
      } catch (err) { toast(err.message, true); }
    });

    const doSnapshot = async (silent = false) => {
      try {
        const res = await api('/api/camera/snapshot', {method:'POST', body:{zone_id:form.elements.zone_id.value}});
        if (!silent) toast(res.message);
        const st = await api('/api/camera/status');
        syncCamHud(st);
        if (typeof loadUploadTasks === 'function') loadUploadTasks();
      } catch (err) { if (!silent) toast(err.message, true); }
    };

    snapBtn?.addEventListener('click', async () => {
      snapBtn.disabled = true;
      await doSnapshot(false);
      snapBtn.disabled = false;
    });

    autoSnapBtn?.addEventListener('click', () => {
      if (camAutoSnapOn) {
        clearInterval(camAutoSnapTimer);
        camAutoSnapTimer = null;
        camAutoSnapOn = false;
        autoSnapBtn.textContent = '开启每5秒自动巡拍';
        toast('已关闭自动巡拍');
      } else {
        camAutoSnapOn = true;
        autoSnapBtn.textContent = '停止自动巡拍 (5s)';
        doSnapshot(false);
        camAutoSnapTimer = setInterval(() => {
          if (!$('#live-camera-root')) { window.stopLiveCameraPolling(); return; }
          doSnapshot(true);
        }, 5000);
      }
    });

    recordBtn?.addEventListener('click', async () => {
      recordBtn.disabled = true;
      try {
        if (isRecording) {
          const rec = await api('/api/camera/record/stop', { method: 'POST' });
          toast(rec.saved_file ? `巡检录像已保存：${rec.saved_file}（${rec.frames || 0} 帧）` : '已停止录像');
        } else {
          const rec = await api('/api/camera/record/start', { method: 'POST', body: { with_overlay: overlayToggle.checked } });
          toast(`开始本地 MP4 巡检录像：${rec.filename || ''}`);
        }
        const st = await api('/api/camera/status');
        applyRunningUI(st);
      } catch (err) {
        toast(err.message, true);
        recordBtn.disabled = false;
      }
    });

    const pushLiveOptions = async () => {
      try {
        const st = await api('/api/camera/options', {
          method: 'PATCH',
          body: {
            zone_id: form.elements.zone_id.value,
            model_id: modelSel.value,
            infer_enabled: inferToggle.checked,
            overlay_enabled: overlayToggle.checked,
            infer_interval: Number(form.elements.infer_interval.value || 0.6),
            auto_capture_severity: Number(form.elements.auto_capture_severity?.value || 0),
          },
        });
        syncCamHud(st);
      } catch (_) {}
    };
    [form.elements.zone_id, modelSel, form.elements.infer_interval, form.elements.auto_capture_severity, inferToggle, overlayToggle].forEach(el => {
      el?.addEventListener('change', pushLiveOptions);
    });

    camPollTimer = setInterval(async () => {
      if (!$('#live-camera-root')) { window.stopLiveCameraPolling(); return; }
      try {
        const st = await api('/api/camera/status');
        applyRunningUI(st);
      } catch (_) {}
    }, 650);
  };

  /* ================= Unified v2 Click Dispatcher ================= */
  document.addEventListener('click', async event => {
    const btn = event.target.closest('[data-v2]');
    if (!btn || btn.disabled) return;
    const act = btn.dataset.v2;
    const instantActions = new Set(['open-new-zone', 'open-register-model', 'test-model', 'routes-tab', 'manual-dispatch', 'override-sev', 'eval-efficacy']);
    if (!instantActions.has(act)) {
      if (window.fgMotion?.setButtonState) window.fgMotion.setButtonState(btn, 'loading', '处理中…');
      else btn.disabled = true;
    } else {
      btn.disabled = true;
    }
    try {
      if (act === 'open-new-zone') { btn.disabled = false; openNewZoneDialog(); return; }
      if (act === 'open-register-model') { btn.disabled = false; openRegisterModelDialog(); return; }
      if (act === 'test-model') { btn.disabled = false; openTestModelDialog(btn.dataset.model, btn.dataset.name); return; }
      if (act === 'routes-tab') { window.routesHubTab = btn.dataset.tab; btn.disabled = false; await render(); return; }

      if (act === 'sync-zone') {
        const res = await api(`/api/zones/${btn.dataset.zone}/sensors/sync`, {method:'POST', body:{}});
        toast(res.message);
        await render();
      } else if (act === 'sync-all') {
        const res = await api('/api/zones/sync-all', {method:'POST', body:{}});
        toast(`已同步 ${res.synced.length} 个地区实时天气${res.errors.length ? `（${res.errors.length} 个失败）` : ''}`);
        await render();
      } else if (act === 'del-zone') {
        await api(`/api/zones/${btn.dataset.zone}`, {method:'DELETE'});
        toast('监测区域已移除');
        await render();
      } else if (act === 'scenario') {
        const res = await api(`/api/zones/${btn.dataset.zone}/sensors/scenario`, {method:'POST', body:{scenario:btn.dataset.scenario}});
        toast(`已切换工况，当前适飞评级 ${res.assessment.grade} 级（${res.assessment.ml_score}分）`);
        await render();
      } else if (act === 'auto-dispatch') {
        const res = await api('/api/dispatches/auto-check', {method:'POST', body:{zone_id:btn.dataset.zone, mission_type:'scout'}});
        toast(res.dispatch.reason, res.dispatch.status !== 'dispatched');
        await render();
      } else if (act === 'manual-dispatch') {
        const grade = btn.dataset.grade;
        const reason = prompt(`当前适飞等级 ${grade} 级，请输入人工派发原因：`, grade === 'C' ? '现场复核风速可控，人工确认派发巡检' : '紧急病害排查人工派发');
        if (!reason) { btn.disabled = false; return; }
        const forceOverride = grade === 'D' ? confirm('当前为 D 级禁飞，是否以演练强制放行模式记录审计并派发？') : false;
        const res = await api('/api/dispatches/manual', {method:'POST', body:{zone_id:btn.dataset.zone, mission_type:'scout', reason, force_override:forceOverride}});
        toast(res.dispatch.reason, res.dispatch.status !== 'dispatched');
        await render();
      } else if (act === 'assess-spray') {
        const res = await api('/api/flight/assess', {method:'POST', body:{zone_id:btn.dataset.zone, mission_type:'spray'}});
        toast(`喷洒适喷校验：${res.grade}级（${res.ml_score}分）— ${res.hard_gate_reasons.length ? res.hard_gate_reasons.join('；') : res.summary}`, res.grade === 'D');
        if (window.fgMotion?.setButtonState) window.fgMotion.setButtonState(btn, res.grade === 'D' ? 'error' : 'success', res.grade === 'D' ? '' : `${res.grade}级通过`);
        else btn.disabled = false;
      } else if (act === 'approve-route') {
        const sel = document.querySelector(`[data-route-select="${btn.dataset.route}"]`);
        const modelId = sel ? sel.value : null;
        const res = await api(`/api/routes/${btn.dataset.route}/approve`, {method:'POST', body:{model_id:modelId}});
        toast(`已选定 ${res.model_id}，触发 ${res.queued_photos} 张照片推理与严重度计算`);
        await render();
      } else if (act === 'reject-route') {
        await api(`/api/routes/${btn.dataset.route}/reject`, {method:'POST', body:{note:'人工驳回待重选'}});
        toast('路由已驳回');
        await render();
      } else if (act === 'toggle-model') {
        await api(`/api/registry/models/${encodeURIComponent(btn.dataset.model)}`, {method:'PATCH', body:{enabled:btn.dataset.enabled === 'true'}});
        toast('模型状态已更新');
        await render();
      } else if (act === 'delete-model') {
        await api(`/api/registry/models/${encodeURIComponent(btn.dataset.model)}`, {method:'DELETE'});
        toast('插件已卸载');
        await render();
      } else if (act === 'scan-registry') {
        const res = await api('/api/registry/scan', {method:'POST'});
        toast(res.message);
        await render();
      } else if (act === 'gen-rx') {
        const res = await api('/api/prescriptions/generate', {method:'POST', body:{severity_report_id:Number(btn.dataset.sev)}});
        toast(`已生成智能配药处方 #${res.id}（稀释 ${res.dilution_ratio}），请审核签发`);
        await render();
      } else if (act === 'override-sev') {
        const lv = prompt('请输入人工复核严重度等级（0=健康, 1=轻度, 2=中度, 3=重度, 4=极重度）：', btn.dataset.cur);
        if (lv === null) { btn.disabled = false; return; }
        await api(`/api/severity/${btn.dataset.sev}`, {method:'PATCH', body:{severity_level:Number(lv)}});
        toast('严重度等级已人工修正');
        await render();
      } else if (act === 'approve-rx') {
        await api(`/api/prescriptions/${btn.dataset.rx}/approve`, {method:'POST'});
        toast('处方已签发，可下发自动配药机器人');
        await render();
      } else if (act === 'start-dispense') {
        const res = await api(`/api/dispense/${btn.dataset.rx}/start`, {method:'POST', body:{adapter_type:'sim_robot'}});
        toast(`自动配药单 #${res.id} 已启动`);
        await render();
      } else if (act === 'advance-dispense') {
        const res = await api(`/api/dispense/${btn.dataset.order}/advance`, {method:'POST', body:{complete:btn.dataset.complete === 'true'}});
        toast(`配药进度更新：${dispenseLabels[res.state] || res.state} (${res.progress_pct}%)`);
        await render();
      } else if (act === 'dispatch-spray') {
        const res = await api('/api/spray/dispatch', {method:'POST', body:{dispense_order_id:Number(btn.dataset.order)}});
        toast(`二次适喷校验通过（${res.preflight_assessment.grade}级），喷洒无人机已起飞！`);
        await render();
      } else if (act === 'advance-spray') {
        const res = await api(`/api/spray/${btn.dataset.spray}/advance`, {method:'POST', body:{complete:btn.dataset.complete === 'true'}});
        toast(res.followup ? '喷洒完成！已自动生成 T+24h 药效复检计划' : `喷洒进度：${sprayLabels[res.mission.state]} (${res.mission.progress_pct}%)`);
        await render();
      } else if (act === 'ff-followup') {
        const res = await api(`/api/followups/${btn.dataset.fup}/fast-forward`, {method:'POST'});
        toast(res.message);
        await render();
      } else if (act === 'trigger-followup') {
        const res = await api(`/api/followups/${btn.dataset.fup}/trigger`, {method:'POST', body:{}});
        toast(res.dispatch.reason, res.dispatch.status !== 'dispatched');
        await render();
      } else if (act === 'eval-efficacy') {
        const before = Number(btn.dataset.before || 50);
        const suggested = Math.max(0, Math.round(before * 0.22));
        const val = prompt(`施药前病情指数 DI=${before}。如已上传复检图将自动读取；若为快速演示，请输入 24h 复检病情指数 DI (0–100)：`, String(suggested));
        if (val === null) { btn.disabled = false; return; }
        const res = await api('/api/efficacy/evaluate', {method:'POST', body:{followup_id:Number(btn.dataset.fup), simulated_after_di:Number(val)}});
        toast(`闭环评估完成：减退率 ${res.reduction_rate_pct}%（${verdictLabels[res.verdict]}），已自动反哺药剂历史防效！`);
        await render();
      } else if (act === 'rotate-rx') {
        const res = await api('/api/prescriptions/generate', {method:'POST', body:{severity_report_id:Number(btn.dataset.sev), force_rotate_moa:btn.dataset.moa}});
        toast(`已自动避让 ${btn.dataset.moa}，生成轮换复喷处方 #${res.id}`);
        await render();
      }
    } catch (err) {
      toast(err.message, true);
      if (window.fgMotion?.setButtonState) window.fgMotion.setButtonState(btn, 'error');
      else btn.disabled = false;
    }
  });
})();
