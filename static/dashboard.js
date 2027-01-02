'use strict';
/* Homepage Embedded Apple Liquid Glass Data Dashboard + Role-Specific Task Workbench + Embedded AI Ask Bar */
(() => {
  const e = (v) => (typeof esc === 'function' ? esc(v ?? '') : String(v ?? ''));
  let chartDisease = null;
  let chartZones = null;
  let lastDashboardData = null;

  const ROLE_PROFILES = {
    admin: {
      greeting: '全域监管与系统治理视图',
      sub: '总览全部田块适飞态势、YOLO 病斑监测结果、多角色账号与系统运行状态。',
      primaryCta: { label: '管理用户与权限', nav: 'governance' },
      prompts: [
        { label: '汇总全域病害与适飞状态', prompt: '请汇总当前所有监测区的适飞状态、高危病害预警和待复核任务概况。' },
        { label: '48h 多田块联防排班', prompt: '结合未来 48 小时气象预报，帮我统筹规划所有监测区的无人机联防飞防航次与排班建议。' },
        { label: '核查已处理地块复检需求', prompt: '昨天或近期处理过的地块，今天哪些需要补拍复检？为什么？' },
        { label: '检查模型运行与校准指标', prompt: '帮我查看当前系统已接入的病害识别模型状态、校准指标与检测插件运行情况。' },
      ],
    },
    agronomist: {
      greeting: '植保技术师诊断与处方工作台',
      sub: '聚焦病害复核、病情指数评估、处方签发与闭环复检，AI 副驾驶随时辅助会诊。',
      primaryCta: { label: '进入智能复核队列', nav: 'routes' },
      prompts: [
        { label: '梳理今日高危病害预警', prompt: '帮我梳理当前所有高危病害预警和待人工复核的重点田间照片。' },
        { label: '多图会诊 + 联合处方起草', prompt: '请结合 1 号小麦田的土壤微素档案与近期病害情况，做一次侵染性病害与缺素鉴别，并起草联合处方建议。' },
        { label: '查看河南近期病害发生日历', prompt: '查询当前月份河南小麦、玉米、大豆的高发关键病害及防治窗口期。' },
        { label: '复检地块补拍清单核查', prompt: '昨天或近期处理过的地块，今天哪些需要补拍复检？给出判断依据。' },
      ],
    },
    operator: {
      greeting: '飞手运维外业采集与调度工作台',
      sub: '聚焦实时微气候护栏、适飞派发、90 FPS 外接摄像头巡检与田间喷洒任务执行。',
      primaryCta: { label: '开启 90 FPS 外接摄像头', nav: 'upload_camera' },
      prompts: [
        { label: '现在适不适合无人机起飞', prompt: '帮我评估当前所有监测区现在适不适合无人机光学巡检或植保喷洒，有没有触发物理安全护栏？' },
        { label: '生成未来 48h 飞防排班', prompt: '结合未来 48 小时逐小时气象窗口，生成各监测区无人机巡检与飞防排班建议。' },
        { label: '查看待执行喷洒与复检任务', prompt: '帮我列出当前待执行的植保配药喷洒任务与需要注意的田间作业限制。' },
        { label: '外接摄像头抓拍巡检建议', prompt: '今天外接摄像头或无人机巡检应该优先飞哪个区域、重点拍哪些叶片部位？' },
      ],
    },
    viewer: {
      greeting: '全域农业监测数据大屏（只读观摩）',
      sub: '实时浏览农田病害检出分布、适飞评估与防治闭环进展，支持报告只读导出。',
      primaryCta: { label: '查看统计分析报表', nav: 'analytics' },
      prompts: [
        { label: '总结当前全域监测态势', prompt: '请用简洁要点总结当前系统内所有田块的适飞情况、病害检出趋势和闭环处置进展。' },
        { label: '解读 YOLO 与分割模型性能', prompt: '介绍一下当前系统内置的 YOLO 视觉模型和适飞评估模型的实测准确率与推理耗时。' },
        { label: '查询河南主要作物高发病害', prompt: '汇总河南小麦、玉米、大豆在不同生长季的重点病害与科学防控要点。' },
      ],
    },
  };

  function getThemeChartPalette() {
    const dark = document.documentElement.getAttribute('data-theme') === 'dark';
    return {
      dark,
      accentTop: dark ? '#2dd496' : '#149a72',
      accentBottom: dark ? '#169868' : '#0e7c5b',
      text: dark ? '#eef5f2' : '#111815',
      muted: dark ? '#9bb0a7' : '#66756f',
      grid: dark ? 'rgba(255,255,255,0.075)' : 'rgba(17,24,21,0.065)',
      tooltipBg: dark ? 'rgba(20,25,23,0.96)' : 'rgba(255,255,255,0.98)',
      tooltipBorder: dark ? 'rgba(255,255,255,0.16)' : 'rgba(17,24,21,0.12)',
    };
  }

  function gradeTone(grade) {
    if (grade === 'A') return 'excellent';
    if (grade === 'B') return 'good';
    if (grade === 'C') return 'warn';
    return 'stop';
  }

  function buildRoleTasks(role, ctx) {
    const { summary, zones, alerts, cam, usersCount } = ctx;
    const flyable = zones.filter((z) => ['A', 'B'].includes((z.latest_assessment || {}).grade)).length;
    if (role === 'admin') {
      return [
        { title: '多角色账号与权限治理', sub: `当前系统共 ${usersCount || '4+'} 个账号 · 支持角色分配、密码重置与审计追踪`, cta: '前往治理', nav: 'governance' },
        { title: '病害待人工复核队列', sub: `待复核 ${summary.pending_review || 0} 张 · 累计已分析 ${summary.completed || 0} 张影像`, cta: '去复核', nav: 'routes' },
        { title: 'YOLO 模型注册与插件管理', sub: '管理小麦病斑检测插件、ONNX 加速会话与温度校准报告', cta: '看模型', nav: 'registry' },
        { title: '90 FPS 外接摄像头实时巡检', sub: cam?.running ? `采集运行中 (${cam.capture_fps || cam.fps || 0} FPS)` : '支持 MJPG 90 FPS 零拷贝内存推理与自动抓拍', cta: '去采图', nav: 'upload_camera' },
      ];
    }
    if (role === 'agronomist') {
      return [
        { title: '待人工复核影像队列', sub: `当前 ${summary.pending_review || 0} 张待确认 · 支持人工纠偏与主动学习入库`, cta: '立即复核', nav: 'routes' },
        { title: '分级配药与处方签发', sub: `待处理闭环通知 ${summary.notifications || 0} 项 · 结合土壤微素开具精准处方`, cta: '签发处方', nav: 'closedloop' },
        { title: '病害图鉴与河南发生日历', sub: '查阅 20 类 47 张本地开源参考图鉴与主产区调查记录', cta: '查图鉴', nav: 'calendar' },
        { title: '识别结果分析与模型洞察', sub: '查看多作物检出分布、混淆矩阵与校准曲线', cta: '看分析', nav: 'analytics' },
      ];
    }
    if (role === 'operator') {
      return [
        { title: '开启 90 FPS 外接摄像头巡检', sub: cam?.running ? `当前实时采集中 (${cam.capture_fps || cam.fps || 0} FPS)` : 'MSMF + MJPG 90 FPS 解耦采集与高危自动抓拍', cta: '打开镜头', nav: 'upload_camera' },
        { title: '微气候同步与适飞派发', sub: `${flyable}/${zones.length} 个监测区满足 A/B 级适飞条件 · 物理安全护栏实时校验`, cta: '去派发', nav: 'cockpit' },
        { title: '航拍照片批量导入 / 手机扫码回传', sub: '支持本地导入、无人机基地目录监听与局域网手机上传', cta: '去上传', nav: 'upload' },
        { title: '待执行植保喷洒与复检闭环', sub: `待执行通知 ${summary.notifications || 0} 项 · 记录施药与回传前后对比`, cta: '查看任务', nav: 'closedloop' },
      ];
    }
    return [
      { title: '多维统计与识别结果分析', sub: `已归档 ${summary.saved || 0} 张田间影像 · 支持图表钻取与 CSV/PDF 导出`, cta: '看报表', nav: 'analytics' },
      { title: '全域适飞与微气候态势', sub: `${flyable}/${zones.length} 个监测区处于 A/B 级适飞状态（只读浏览）`, cta: '看地块', nav: 'cockpit' },
      { title: '3D 智慧植保业务流程对比', sub: '交互对比传统人工巡田与 FieldGuardian YOLO 自动闭环方案', cta: '看 3D', nav: 'showcase' },
      { title: '病害知识图鉴与发生日历', sub: '浏览小麦、玉米、大豆 20 类典型症状与防控建议', cta: '看图鉴', nav: 'calendar' },
    ];
  }

  function buildRoleKpiCard(role, ctx) {
    const { summary, zones, cam, usersCount } = ctx;
    const flyable = zones.filter((z) => ['A', 'B'].includes((z.latest_assessment || {}).grade)).length;
    if (role === 'admin') {
      return {
        label: '多角色账号与治理',
        val: usersCount || 4,
        unit: '个',
        foot: '点击管理角色、重置密码与热备份',
        nav: 'governance',
        cls: 'is-accent',
      };
    }
    if (role === 'agronomist') {
      return {
        label: '我的待复核任务',
        val: summary.pending_review || 0,
        unit: '张',
        foot: `待签发/处理闭环 ${summary.notifications || 0} 项 · 点击直达`,
        nav: 'routes',
        cls: (summary.pending_review || 0) > 0 ? 'is-warn' : 'is-good',
      };
    }
    if (role === 'operator') {
      return {
        label: '外接摄像头与采图',
        val: cam?.running ? (cam.capture_fps || cam.fps || 90) : '90',
        unit: cam?.running ? 'FPS' : 'FPS 就绪',
        foot: `${flyable}/${zones.length} 区适飞 · 点击一键进入采集`,
        nav: 'upload_camera',
        cls: 'is-accent',
      };
    }
    return {
      label: '只读观摩与导出',
      val: summary.completed || 0,
      unit: '条成果',
      foot: '全站只读浏览 · 支持统计导出与 3D 演示',
      nav: 'analytics',
      cls: 'is-accent',
    };
  }

  window.dashboardPage = async () => {
    const user = (typeof config !== 'undefined' && config?.user) || {
      username: '404',
      display_name: '系统管理员',
      role: 'admin',
      role_label: '系统管理员',
    };
    const role = user.role || 'viewer';
    const profile = ROLE_PROFILES[role] || ROLE_PROFILES.viewer;

    const reqs = [
      api('/api/v2/cockpit').catch(() => ({ zones: [], counts: {}, flight_model: {} })),
      api(`/api/summary?scope=${scope}`).catch(() => ({ saved: 0, completed: 0, pending_review: 0, notifications: 0, trend: [] })),
      api('/api/agent/alerts?limit=6').catch(() => ({ alerts: [], critical_count: 0, warning_count: 0, total: 0 })),
      api('/api/agent/status').catch(() => ({})),
      api('/api/camera/status').catch(() => ({ running: false })),
      api(`/api/photos?page=1&per_page=6&scope=${scope}`).catch(() => ({ items: [] })),
      role === 'admin' ? api('/api/users').catch(() => null) : Promise.resolve(null),
    ];
    const [cockpit, summary, alertsRes, agentSt, cam, photosRes, usersData] = await Promise.all(reqs);
    const zonesList = cockpit.zones || [];
    const alerts = alertsRes.alerts || [];
    const photos = Array.isArray(photosRes) ? photosRes : (photosRes.items || photosRes.photos || []);
    const usersCount = usersData?.users?.length || 0;

    lastDashboardData = { user, role, cockpit, summary, alertsRes, agentSt, cam, photos, usersCount };

    const flyableCount = zonesList.filter((z) => ['A', 'B'].includes((z.latest_assessment || {}).grade)).length;
    const totalMu = zonesList.reduce((acc, z) => acc + Number(z.area_mu || 0), 0);
    const critAlerts = Number(alertsRes.critical_count || 0);
    const warnAlerts = Number(alertsRes.warning_count || 0);
    const roleKpi = buildRoleKpiCard(role, { summary, zones: zonesList, alerts, cam, usersCount });
    const roleTasks = buildRoleTasks(role, { summary, zones: zonesList, alerts, cam, usersCount });
    const engineTag = agentSt?.llm?.configured
      ? `已接入外部 LLM (${agentSt.llm.model || 'OpenAI'})`
      : '离线确定性规划引擎就绪 · 20 领域工具';

    return `<div class="dash-page">
      <header class="dash-header">
        <div class="dash-header-copy">
          <div class="dash-header-meta">
            <span class="dash-live-pill"><span class="dash-live-dot"></span>实时联机</span>
            <span class="role-badge role-${e(role)}">${e(user.role_label || role)} · ${e(user.display_name || user.username)}</span>
            <span>${e(cockpit.flight_model?.model_version || 'flight-hgb-mlp-v3.0')} · ONNX CPU</span>
          </div>
          <h1>${e(profile.greeting)}</h1>
          <p class="dash-header-sub">${e(profile.sub)}</p>
        </div>
        <div class="dash-header-actions">
          ${scopeSelect()}
          <button type="button" class="btn" id="dash-refresh-btn">${icon('retry')}刷新</button>
          <button type="button" class="btn" id="dash-open-fullscreen">16:9 大屏</button>
          <button type="button" class="btn primary" data-dash-nav="${e(profile.primaryCta.nav)}">${e(profile.primaryCta.label)} ${icon('arrow')}</button>
        </div>
      </header>

      <section class="dash-metric-strip" aria-label="核心运营指标">
        <button type="button" class="dash-metric-cell" data-dash-nav="${role === 'operator' ? 'upload' : 'analytics'}">
          <div class="dash-metric-label"><span>累计监测影像</span>${icon('image')}</div>
          <div class="dash-metric-value"><span data-fg-num-key="dash-saved" data-fg-num-flash="1" data-fg-roll-enter="1">${summary.saved || 0}</span><small>张</small></div>
          <div class="dash-metric-foot">已完成分析 ${summary.completed || 0} 张 · 覆盖 ${totalMu || 0} 亩示范田</div>
        </button>
        <button type="button" class="dash-metric-cell ${critAlerts > 0 ? 'is-warn' : 'is-good'}" data-dash-nav="${role === 'operator' ? 'closedloop' : 'routes'}">
          <div class="dash-metric-label"><span>高危预警与待复核</span>${icon('bell')}</div>
          <div class="dash-metric-value"><span data-fg-num-key="dash-alerts" data-fg-num-flash="1" data-fg-num-invert="1" data-fg-roll-enter="1">${critAlerts + warnAlerts}</span><small>条预警</small></div>
          <div class="dash-metric-foot">严重 ${critAlerts} 条 · 待人工复核 ${summary.pending_review || 0} 张</div>
        </button>
        <button type="button" class="dash-metric-cell ${flyableCount > 0 ? 'is-good' : 'is-warn'}" data-dash-nav="cockpit">
          <div class="dash-metric-label"><span>全域适飞态势</span>${icon('weather')}</div>
          <div class="dash-metric-value"><span data-fg-num-key="dash-flyable" data-fg-num-flash="1" data-fg-roll-enter="1">${flyableCount}/${zonesList.length}</span><small>区适飞</small></div>
          <div class="dash-metric-foot">融合 Open-Meteo 气象与物理安全护栏</div>
        </button>
        <button type="button" class="dash-metric-cell ${roleKpi.cls}" data-dash-nav="${e(roleKpi.nav)}">
          <div class="dash-metric-label"><span>${e(roleKpi.label)}</span>${icon('review')}</div>
          <div class="dash-metric-value"><span data-fg-num-key="dash-role-kpi" data-fg-num-flash="1" data-fg-roll-enter="1">${e(roleKpi.val)}</span><small>${e(roleKpi.unit)}</small></div>
          <div class="dash-metric-foot">${e(roleKpi.foot)}</div>
        </button>
      </section>

      <div class="dash-workspace">
        <div class="dash-main-col">
          <div class="dash-charts-pair">
            <section class="v2-card">
              <div class="dash-card-head">
                <h3>近期影像入库与识别趋势</h3>
                <span class="dash-card-meta">最近 14 个有记录日</span>
              </div>
              <div id="dash-chart-disease" class="dash-chart-box" aria-label="近期影像入库趋势图"></div>
            </section>
            <section class="v2-card">
              <div class="dash-card-head">
                <h3>监测区适飞综合评分对比</h3>
                <span class="dash-card-meta">HGB+MLP v3.0</span>
              </div>
              <div id="dash-chart-zones" class="dash-chart-box" aria-label="监测区适飞评分图"></div>
            </section>
          </div>

          <section class="v2-card">
            <div class="dash-card-head">
              <h3>监测区实时微气候与适飞等级</h3>
              <button type="button" class="btn link-btn" data-dash-nav="cockpit">进入适飞控制台 →</button>
            </div>
            <div class="dash-zone-list">
              ${zonesList.length ? zonesList.map((z) => {
                const r = z.latest_reading || {};
                const a = z.latest_assessment || {};
                const grade = a.grade || 'C';
                const score = Math.max(0, Math.min(100, Number(a.ml_score || 0)));
                const barCls = grade === 'C' ? 'is-warn' : grade === 'D' ? 'is-stop' : '';
                return `<button type="button" class="dash-zone-row" data-dash-nav="cockpit">
                  <div class="dash-zone-name">
                    <strong>${e(z.name)}</strong>
                    <small>${e(cropName(z.crop))} · ${e(z.area_mu || 0)} 亩 · ${e(a.suitability_label || '待评估')}</small>
                  </div>
                  <div class="dash-zone-wx">
                    <div><span>气温</span>${r.air_temp_c != null ? Number(r.air_temp_c).toFixed(1) + '℃' : '--'}</div>
                    <div><span>风速</span>${r.wind_speed_ms != null ? Number(r.wind_speed_ms).toFixed(1) + 'm/s' : '--'}</div>
                    <div><span>湿度</span>${r.air_humidity_pct != null ? Number(r.air_humidity_pct).toFixed(0) + '%' : (r.humidity_pct != null ? Number(r.humidity_pct).toFixed(0) + '%' : '--')}</div>
                  </div>
                  <div class="dash-zone-bar-wrap">
                    <progress class="dash-zone-bar ${barCls}" value="${score.toFixed(0)}" max="100"></progress>
                  </div>
                  <span class="v2-grade-pill ${gradeTone(grade)}">${e(grade)} 级 · ${score.toFixed(0)} 分</span>
                </button>`;
              }).join('') : '<p class="v2-muted">暂无监测区域数据。</p>'}
            </div>
          </section>
        </div>

        <aside class="dash-rail-col" aria-label="AI 副驾驶与岗位任务">
          <section class="v2-card dash-ai-rail" aria-label="AI 农艺智能体快捷入口">
            <div class="dash-ai-rail-head">
              <div class="dash-ai-rail-title">
                <span class="dash-ai-dot" aria-hidden="true">✦</span>
                <strong>AI 农艺副驾驶</strong>
              </div>
              <button type="button" class="btn link-btn" id="dash-open-agent-drawer">完整抽屉 ↗</button>
            </div>
            <div class="dash-card-meta">${e(engineTag)}</div>
            <form id="dash-agent-form" class="dash-ai-form">
              <input id="dash-agent-input" type="text" placeholder="输入农情问题，例如：现在能起飞吗？" autocomplete="off">
              <button type="submit" class="btn primary">问 AI</button>
            </form>
            <div class="dash-ai-chips">
              ${profile.prompts.slice(0, 3).map((p) => `<button type="button" class="dash-prompt-chip" data-dash-prompt="${e(p.prompt)}">${e(p.label)}</button>`).join('')}
            </div>
          </section>

          <section class="v2-card">
            <div class="dash-card-head">
              <h3>我的岗位任务与快捷入口</h3>
              <span class="dash-card-meta">${e(user.role_label || role)}</span>
            </div>
            <div class="dash-list-rows">
              ${roleTasks.map((t) => `<button type="button" class="dash-list-row" data-dash-nav="${e(t.nav)}">
                <div>
                  <strong>${e(t.title)}</strong>
                  <small>${e(t.sub)}</small>
                </div>
                <span class="dash-list-arrow">${e(t.cta)} →</span>
              </button>`).join('')}
            </div>
          </section>

          <section class="v2-card">
            <div class="dash-card-head">
              <h3>实时预警与最新影像</h3>
              <button type="button" class="btn link-btn" id="dash-ask-alerts">让 AI 解读</button>
            </div>
            <div class="dash-feed-list">
              ${alerts.length ? alerts.slice(0, 3).map((al) => `<div class="dash-feed-row ${al.severity === 'critical' ? 'is-crit' : ''}">
                <div>
                  <strong>${e(al.title || al.category || '巡检预警')}</strong>
                  <small>${e(al.summary || al.message || '')}</small>
                </div>
                ${al.suggested_prompt ? `<button type="button" class="btn" data-dash-prompt="${e(al.suggested_prompt)}">问 AI</button>` : ''}
              </div>`).join('') : '<div class="dash-feed-row"><div><strong>全域运行平稳</strong><small>当前暂无未处理高危巡检预警，AI 保持后台监测。</small></div></div>'}
            </div>
            ${photos.length ? `<div class="dash-recent-strip">
              ${photos.slice(0, 3).map((p) => `<button type="button" class="dash-photo-thumb" data-dash-nav="${role === 'operator' ? 'upload' : 'routes'}" title="${e(p.filename || '')}">
                <img src="/api/photos/${encodeURIComponent(p.id)}/image" alt="${e(p.filename || '田间影像')}" loading="lazy">
                <div class="dash-photo-meta">${e(p.final_label || p.predicted_label || p.filename || '待识别')}</div>
              </button>`).join('')}
            </div>` : ''}
          </section>
        </aside>
      </div>
    </div>`;
  };

  function renderDashboardCharts(instant = false) {
    if (!window.echarts || !lastDashboardData) return;
    const pal = getThemeChartPalette();
    const { summary, cockpit } = lastDashboardData;

    const elTrend = document.getElementById('dash-chart-disease');
    if (elTrend) {
      if (chartDisease && !chartDisease.isDisposed()) chartDisease.dispose();
      chartDisease = window.echarts.init(elTrend, null, { renderer: 'canvas' });
      const trend = [...(summary.trend || [])].reverse();
      const labels = trend.length ? trend.map((x) => String(x.day || '').slice(5)) : ['暂无记录'];
      const values = trend.length ? trend.map((x) => Number(x.count || 0)) : [0];
      chartDisease.setOption({
        animation: !instant,
        animationDuration: 360,
        backgroundColor: 'transparent',
        tooltip: { trigger: 'axis', backgroundColor: pal.tooltipBg, borderColor: pal.tooltipBorder, textStyle: { color: pal.text } },
        grid: { top: 24, right: 16, bottom: 32, left: 36 },
        xAxis: { type: 'category', data: labels, axisLabel: { color: pal.muted, fontSize: 11 }, axisLine: { lineStyle: { color: pal.grid } } },
        yAxis: { type: 'value', minInterval: 1, axisLabel: { color: pal.muted, fontSize: 11 }, splitLine: { lineStyle: { color: pal.grid } } },
        series: [{
          name: '入库影像数',
          type: 'bar',
          barMaxWidth: 24,
          data: values,
          itemStyle: {
            borderRadius: [6, 6, 2, 2],
            color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: pal.accentTop },
              { offset: 1, color: pal.accentBottom },
            ]),
          },
        }],
      });
    }

    const elZones = document.getElementById('dash-chart-zones');
    if (elZones) {
      if (chartZones && !chartZones.isDisposed()) chartZones.dispose();
      chartZones = window.echarts.init(elZones, null, { renderer: 'canvas' });
      const zList = cockpit.zones || [];
      const zNames = zList.length ? zList.map((z) => z.name.replace(/^区域\d+[·\s-]*/, '')) : ['暂无区域'];
      const zScores = zList.length ? zList.map((z) => Number((z.latest_assessment || {}).ml_score || 0)) : [0];
      const zColors = zList.map((z) => {
        const g = (z.latest_assessment || {}).grade;
        if (g === 'A') return pal.dark ? '#22b881' : '#0e7c5b';
        if (g === 'B') return pal.dark ? '#38bdf8' : '#0284c7';
        if (g === 'C') return '#d97706';
        return '#c81e3a';
      });
      chartZones.setOption({
        animation: !instant,
        animationDuration: 360,
        backgroundColor: 'transparent',
        tooltip: { trigger: 'axis', backgroundColor: pal.tooltipBg, borderColor: pal.tooltipBorder, textStyle: { color: pal.text } },
        grid: { top: 24, right: 14, bottom: 40, left: 38 },
        xAxis: {
          type: 'category',
          data: zNames,
          axisLabel: {
            color: pal.muted,
            fontSize: 11,
            interval: 0,
            lineHeight: 14,
            formatter: (v) => {
              const s = String(v || '');
              return s.length > 5 ? `${s.slice(0, 4)}\n${s.slice(4)}` : s;
            },
          },
          axisLine: { lineStyle: { color: pal.grid } },
        },
        yAxis: { type: 'value', max: 100, axisLabel: { color: pal.muted, fontSize: 11 }, splitLine: { lineStyle: { color: pal.grid } } },
        series: [{
          name: '适飞综合评分',
          type: 'bar',
          barMaxWidth: 32,
          data: zScores.map((v, i) => ({ value: Number(v.toFixed(1)), itemStyle: { color: zColors[i] || pal.accentBottom, borderRadius: [6, 6, 2, 2] } })),
          label: { show: true, position: 'top', color: pal.text, fontSize: 11.5, fontWeight: 600, formatter: '{c}分' },
        }],
      });
    }
  }

  function navigateDashboardTarget(target) {
    if (!target) return;
    if (target === 'upload_camera') {
      if (typeof window.fgSetUploadType === 'function') window.fgSetUploadType('live_camera');
      location.hash = 'upload';
      return;
    }
    location.hash = target;
  }

  window.mountDashboardPage = () => {
    renderDashboardCharts();
    window.fgMotion?.staggerEnter(document.querySelectorAll('.dash-feed-row'), 4, 28);

    const refreshBtn = document.getElementById('dash-refresh-btn');
    refreshBtn?.addEventListener('click', () => {
      window.fgMotion?.setButtonState(refreshBtn, 'loading', '刷新中…');
      if (typeof render === 'function') render();
    });
    document.getElementById('dash-open-fullscreen')?.addEventListener('click', () => {
      if (window.fgStageB && typeof window.fgStageB.openCommandCenter === 'function') {
        window.fgStageB.openCommandCenter();
      } else {
        document.getElementById('command-toggle')?.click();
      }
    });
    document.getElementById('dash-open-agent-drawer')?.addEventListener('click', () => {
      if (window.fgAgent && typeof window.fgAgent.open === 'function') window.fgAgent.open();
    });
    document.getElementById('dash-ask-alerts')?.addEventListener('click', () => {
      if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
        window.fgAgent.ask('请解读当前所有高危预警并给出优先处理建议。');
      }
    });

    const askForm = document.getElementById('dash-agent-form');
    askForm?.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const inp = document.getElementById('dash-agent-input');
      const q = (inp?.value || '').trim();
      if (!q) {
        if (window.fgAgent) window.fgAgent.open();
        return;
      }
      if (inp) inp.value = '';
      if (window.fgAgent && typeof window.fgAgent.ask === 'function') {
        window.fgAgent.ask(q);
      }
    });

    document.querySelectorAll('[data-dash-prompt]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const prompt = btn.dataset.dashPrompt || '';
        if (prompt && window.fgAgent && typeof window.fgAgent.ask === 'function') {
          window.fgAgent.ask(prompt);
        }
      });
    });

    document.querySelectorAll('[data-dash-nav]').forEach((el) => {
      el.addEventListener('click', () => navigateDashboardTarget(el.dataset.dashNav));
    });
  };

  window.addEventListener('fg:theme-change', () => {
    if (document.getElementById('dash-chart-disease')) renderDashboardCharts(true);
  });

  window.addEventListener('resize', () => {
    [chartDisease, chartZones].forEach((ch) => {
      if (ch && !ch.isDisposed()) ch.resize();
    });
  });
})();
