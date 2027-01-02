/* A1-A4 Recognition Analytics Dashboard, 3 New Charts, Drilldown Pagination, Race Guard & Single-Photo Layers */
'use strict';

let mlSnapshot = null;
let mlFilters = {};
let mlDrill = {};
let mlView = 'overview'; // 'overview' | 'distribution' | 'operations'
let mlRankMode = 'predicted'; // 'predicted' | 'confirmed' | 'corrected'
let mlScoreGroupIdx = 0;
let mlPage = 1;
const mlPageSize = 24;
let mlCharts = [];
let mlReqSeq = 0;
let mlResizeTimer = null;

const mlColors = ['#007aff', '#149a68', '#e58a18', '#e02f52', '#6366f1', '#0ea5e9', '#c07a1a', '#8b5cf6'];
const mlPercent = v => (v != null && Number.isFinite(Number(v))) ? `${(Number(v) * 100).toFixed(1)}%` : '—';

function mlTheme() {
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return isLight
    ? {
        isLight: true,
        text: '#1d1d1f',
        textSub: '#3a3a42',
        muted: '#63636c',
        tooltipBg: 'rgba(255, 255, 255, 0.94)',
        tooltipBorder: 'rgba(15, 23, 42, 0.12)',
        tooltipText: '#1d1d1f',
        splitLine: 'rgba(15, 23, 42, 0.075)',
        axisLine: 'rgba(15, 23, 42, 0.16)',
        itemBorder: '#ffffff',
        heatRange: ['#eef4fc', '#b6d8ff', '#4b9cff', '#0062e6'],
        heatLabel: '#1d1d1f',
        calEmpty: '#eef1f7',
        calBorder: '#ffffff',
        calSplit: 'rgba(15, 23, 42, 0.12)',
        boxFill: 'rgba(0, 122, 255, 0.16)',
        boxBorder: '#007aff',
        exportBg: '#ffffff',
      }
    : {
        isLight: false,
        text: '#f5f5f7',
        textSub: '#d1d3dc',
        muted: '#989aa6',
        tooltipBg: 'rgba(24, 26, 34, 0.94)',
        tooltipBorder: 'rgba(255, 255, 255, 0.16)',
        tooltipText: '#f5f5f7',
        splitLine: 'rgba(255, 255, 255, 0.08)',
        axisLine: 'rgba(255, 255, 255, 0.18)',
        itemBorder: '#181a22',
        heatRange: ['#161a24', '#163866', '#2675e6', '#7ac0ff'],
        heatLabel: '#f5f5f7',
        calEmpty: '#1b1e28',
        calBorder: '#090a0e',
        calSplit: 'rgba(255, 255, 255, 0.15)',
        boxFill: 'rgba(50, 145, 255, 0.22)',
        boxBorder: '#5aa8ff',
        exportBg: '#090a0e',
      };
}

function mlBase() {
  const t = mlTheme();
  return {
    color: mlColors,
    backgroundColor: 'transparent',
    textStyle: { fontFamily: 'Microsoft YaHei, sans-serif', fontSize: 12, color: t.text },
    animationDuration: 260,
    tooltip: {
      trigger: 'item',
      backgroundColor: t.tooltipBg,
      borderColor: t.tooltipBorder,
      textStyle: { color: t.tooltipText, fontSize: 12 },
    },
    legend: { textStyle: { color: t.textSub, fontSize: 11 }, bottom: 2, type: 'scroll' },
    grid: { left: 48, right: 18, top: 18, bottom: 42, containLabel: false },
  };
}

const mlAxis = (name = '') => {
  const t = mlTheme();
  return {
    type: 'value',
    name,
    nameLocation: 'middle',
    nameGap: 30,
    nameTextStyle: { color: t.textSub, fontSize: 11 },
    axisLabel: { color: t.muted, fontSize: 11 },
    splitLine: { lineStyle: { color: t.splitLine } },
    axisLine: { lineStyle: { color: t.axisLine } },
  };
};

function mlBuildQuery(includeCompact = true) {
  const merged = { ...mlFilters, ...mlDrill, scope };
  if (includeCompact) {
    merged.compact = '1';
    merged.page = String(mlPage);
    merged.page_size = String(mlPageSize);
  }
  const clean = Object.entries(merged).filter(([, v]) => v !== '' && v != null);
  return new URLSearchParams(clean);
}

function mlCard(id, title, description, { wide = false, hero = false, controlsHtml = '', summary = '点击图元可下钻查看对应照片，支持导出 PNG。' } = {}) {
  return `<section class="ml-chart-card ${wide ? 'wide' : ''}">
    <div class="ml-chart-title">
      <h2>${title}</h2>
      <div class="ml-chart-controls">
        ${controlsHtml}
        ${controlsHtml ? '<span class="ml-export-sep" aria-hidden="true"></span>' : ''}
        <button type="button" class="ml-mini-btn ml-export-btn" data-ml-export="${id}" aria-label="导出${esc(title)}图片" title="导出图表 PNG">导出 PNG</button>
      </div>
    </div>
    <div class="ml-chart-description">${description}</div>
    <div id="ml-${id}" class="ml-chart ${hero ? 'compact-hero' : ''}" role="img" aria-label="${esc(title)}"></div>
    <div class="ml-chart-summary">${summary}</div>
  </section>`;
}

function mlDrillLabel() {
  const parts = [];
  if (mlDrill.rank_label) {
    const modeName = { predicted: '模型预测', confirmed: '人工确认', corrected: '人工修正' }[mlDrill.rank_mode || 'predicted'];
    parts.push(`${modeName}：${mlDrill.rank_crop ? `${cropName(mlDrill.rank_crop)}·` : ''}${mlDrill.rank_label}`);
  }
  if (mlDrill.matrix_pred || mlDrill.matrix_review) {
    parts.push(`预测→复核：${mlDrill.matrix_crop ? `${cropName(mlDrill.matrix_crop)} ` : ''}${mlDrill.matrix_pred || '*'} → ${mlDrill.matrix_review || '*'}`);
  }
  if (mlDrill.score_bin) {
    parts.push(`分数区间：${mlDrill.score_crop ? `${cropName(mlDrill.score_crop)} ` : ''}${mlDrill.score_bin}`);
  }
  if (mlDrill.drill_day) parts.push(`上传日期：${mlDrill.drill_day}`);
  if (mlDrill.drill_field_name) parts.push(`田块：${mlDrill.drill_field_name === '__unlinked__' ? '未关联' : mlDrill.drill_field_name}`);
  return parts.join(' ｜ ');
}

function disposeModelCharts() {
  mlCharts.forEach(c => { try { c.dispose(); } catch (_) { /* noop */ } });
  mlCharts = [];
}

analyticsDashboard = async function () {
  const reqId = ++mlReqSeq;
  const query = mlBuildQuery(true);
  const exportQuery = mlBuildQuery(false);
  const snap = await api('/api/ml/insights?' + query);
  if (reqId !== mlReqSeq) return main.innerHTML; // Guard against out-of-order response overwriting newer filter
  mlSnapshot = snap;

  const d = mlSnapshot;
  const agg = d.aggregations || {};
  const labels = [...new Set((config.crops || []).flatMap(c => c.labels || []))];
  const versions = d.available_model_versions || [];
  const drillText = mlDrillLabel();
  const paged = d.paged_items || [];
  const pg = d.pagination || { page: 1, pages: 1, total: d.total };

  const rankControls = [
    ['predicted', '模型预测'],
    ['confirmed', '人工确认'],
    ['corrected', '人工修正'],
  ].map(([k, lbl]) => `<button type="button" class="ml-mini-btn ${mlRankMode === k ? 'active' : ''}" data-ml-rank="${k}">${lbl}</button>`).join('');

  const scoreGroups = agg.score_distribution || [];
  if (mlScoreGroupIdx >= scoreGroups.length) mlScoreGroupIdx = 0;
  const scoreControls = scoreGroups.length > 1
    ? `<select class="ml-mini-btn" id="ml-score-group-select" aria-label="切换分数分布分组">${scoreGroups.map((g, i) => `<option value="${i}" ${i === mlScoreGroupIdx ? 'selected' : ''}>${esc(g.crop_name)} · ${g.task_type === 'detect' ? '检测' : '分类'} (${g.total})</option>`).join('')}</select>`
    : (scoreGroups[0] ? `<span class="small muted">${esc(scoreGroups[0].crop_name)} · ${scoreGroups[0].task_type === 'detect' ? '检测' : '分类'}</span>` : '');

  const mat = agg.prediction_review_matrix || {};
  const ex = mat.excluded_counts || {};
  const matSummary = `纳入有效复核 ${mat.included_count || 0} 张（覆盖率 ${mlPercent(mat.review_coverage)}）；排除：未预测 ${ex.no_prediction || 0}、待复核 ${ex.unreviewed || 0}、旧预测过期复核 ${ex.stale_review || 0}、无法判断/补拍 ${ex.uncertain_or_reshoot || 0}。人工复核样本不代表独立测试精度。`;

  const priority = agg.priority_samples || [];
  const priorityCard = `<section class="ml-chart-card">
    <div class="ml-chart-title">
      <h2>重点复核样本缩略图（${priority.length} 张优先待复核）</h2>
      <span class="small muted">按低置信度/异常告警优先排列</span>
    </div>
    <div class="ml-chart-description">点击任意缩略图打开单图详情（支持原图/检测框/Grad-CAM 切换与跳转图鉴）。</div>
    ${priority.length ? `<div class="ml-priority-grid">${priority.map(p => `
      <button type="button" class="ml-priority-item" data-action="photo" data-id="${p.id}">
        <img src="/api/photos/${p.id}/image" alt="${esc(p.filename)}" loading="lazy">
        <div class="ml-priority-meta">
          <strong>${esc(p.crop_name)}·${esc(p.label)}</strong>
          <span>${mlPercent(p.disease_confidence)} · ${esc(p.field_name)}</span>
        </div>
      </button>`).join('')}</div>` : '<div class="ml-load-empty">当前筛选下已无待复核预测样本。</div>'}
    <div class="ml-chart-summary">仅展示当前最新预测尚未完成有效复核的样本。</div>
  </section>`;

  const overviewBody = `
    <div class="ml-grid first-row" id="ml-business-charts">
      ${mlCard('trend', '识别活动趋势', '按上传日期汇总各作物最新预测数量（点击日期下钻）', { hero: true, summary: d.date_rule || '按上传日期统计。' })}
      ${mlCard('ranking', '病害识别数量排行', '横向条形图 · 健康、拒识与无候选单列；点击条形查看对应照片', { hero: true, controlsHtml: rankControls, summary: '照片数不能直接解释为田间发病率。' })}
    </div>
    <div class="ml-grid" id="ml-business-charts-row2">
      ${mlCard('prmatrix', '预测与复核矩阵', '行：最新预测（作物·类别）｜列：当前有效人工结论｜点击单元格下钻并同步导出', { summary: matSummary })}
      ${mlCard('scoredist', '分数与复核分布', '按作物与任务类型分箱 [0,0.5) 至 [0.8,1]，堆叠确认/修正/未有效复核（含阈值标注）', { controlsHtml: scoreControls, summary: '不混用作物分数，缺失分数单列；点击柱段可筛选对应样本。' })}
      ${mlCard('heat', '田块与病害矩阵', '图片数量矩阵（点击单元格按田块筛选）', { summary: '照片数不等于田间发病率。' })}
      ${priorityCard}
    </div>`;

  const distBody = `<div class="ml-grid" id="ml-business-charts">
    ${mlCard('sunburst', '作物与病害谱系', '旭日图 · 从作物逐层查看健康与病害构成')}
    ${mlCard('box', '病害识别分数分布', '箱线图 · 展示中位数、四分位数及极值')}
    ${mlCard('calendar', '上传活动日历', '日历热力图 · 按上传日期展示采集活动', { wide: true })}
    ${mlCard('field', '田块位置与分析量', '气泡图 · 仅展示有真实经纬度的田块，无坐标记录不生成虚构点位', { wide: true })}
  </div>`;

  const opsBody = `<div class="ml-grid" id="ml-business-charts">
    ${mlCard('scatter', '识别分数与推理耗时', '散点图 · 点击数据点打开对应照片详情', { wide: true })}
    ${mlCard('sankey', '从影像到处理通知', '桑基图 · 每张照片仅按当前有效链路进入一条路径', { wide: true })}
    ${mlCard('review', '复核与模型一致情况', '环形图 · 仅统计关联当前最新预测的确认或修正')}
    ${mlCard('notify', '当前链路处理通知进度', '漏斗图 · 仅统计关联当前有效复核的通知进度')}
  </div>`;

  const hasActiveFilters = Object.values(mlFilters).some(v => v !== '' && v != null);

  return `
    <div class="ml-topbar-row">
      <div class="ml-topbar-title">
        <h1>识别结果分析</h1>
        <span>${esc(d.date_rule || '')}</span>
      </div>
      <div class="ml-chart-controls">
        <div class="ml-scope-seg" role="group" aria-label="业务范围切换">
          <button type="button" class="ml-scope-btn ${scope === 'real' ? 'active' : ''}" data-ml-scope="real">真实记录</button>
          <button type="button" class="ml-scope-btn ${scope === 'demo' ? 'active' : ''}" data-ml-scope="demo">演示记录</button>
          <button type="button" class="ml-scope-btn ${scope === 'all' ? 'active' : ''}" data-ml-scope="all">分栏对照</button>
        </div>
        <button type="button" class="btn ml-mobile-filter-toggle" id="ml-mobile-filter-btn" aria-expanded="${hasActiveFilters ? 'true' : 'false'}" aria-controls="ml-filter-form">${icon('search')}筛选${hasActiveFilters ? ' · 已启用' : ''}</button>
        <button type="button" class="btn" data-ml-timeline>复检时间轴</button>
        <button type="button" class="btn" data-ml-refresh>刷新</button>
        <a class="btn primary" id="ml-export-link" href="/api/ml/insights/export?${esc(exportQuery)}">${icon('download')}导出明细 (${pg.total})</a>
      </div>
    </div>

    ${scope === 'demo' ? '<div class="ml-demo-banner"><strong>演示记录视图：</strong>当前指标、图表与导出均限定在演示数据范围内，与真实业务隔离。</div>' : ''}
    ${scope === 'all' && d.scope_split ? `
      <div class="ml-split-ribbon">
        <span><strong>真实业务：</strong>保存 ${d.scope_split.real.total} · 预测 ${d.scope_split.real.predicted} · 复核 ${d.scope_split.real.reviewed}（${mlPercent(d.scope_split.real.review_coverage)}）· 通知 ${d.scope_split.real.notifications}</span>
        <span class="ml-split-sep" aria-hidden="true">|</span>
        <span><strong>演示记录（隔离）：</strong>保存 ${d.scope_split.demo.total} · 预测 ${d.scope_split.demo.predicted} · 复核 ${d.scope_split.demo.reviewed}（${mlPercent(d.scope_split.demo.review_coverage)}）· 通知 ${d.scope_split.demo.notifications}</span>
      </div>` : ''}

    <form id="ml-filter-form" class="panel ml-filter ${hasActiveFilters ? '' : 'is-mobile-collapsed'}">
      <label>作物<select name="crop">${cropOptions(mlFilters.crop || '', '全部作物', true)}</select></label>
      <label>田块<select name="field_id"><option value="">全部田块</option>${fields.map(f => `<option value="${f.id}" ${String(mlFilters.field_id) === String(f.id) ? 'selected' : ''}>${esc(f.name)}</option>`).join('')}</select></label>
      <label>病害<select name="label"><option value="">全部类别</option>${labels.map(l => `<option ${mlFilters.label === l ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
      <label>上传起始<input name="from" type="date" value="${esc(mlFilters.from || '')}"></label>
      <label>上传结束<input name="to" type="date" value="${esc(mlFilters.to || '')}"></label>
      <label>模型版本<select name="model_version"><option value="">全部版本</option>${versions.map(v => `<option value="${esc(v)}" ${mlFilters.model_version === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
      <div class="ml-filter-actions">
        <button class="btn primary" type="submit">筛选</button>
        <button class="btn link-btn" type="button" data-ml-reset>重置</button>
      </div>
    </form>

    <div class="ml-kpis">
      <div class="ml-kpi"><small>已保存照片</small><strong data-fg-num-key="ml-total" data-fg-num-flash="1">${d.total}</strong><span>当前范围未删除成功上传</span></div>
      <div class="ml-kpi"><small>已完成预测</small><strong data-fg-num-key="ml-predicted" data-fg-num-flash="1">${d.predicted}</strong><span>每张照片仅取最新预测</span></div>
      <div class="ml-kpi"><small>复核覆盖率</small><strong data-fg-num-key="ml-coverage" data-fg-num-flash="1">${mlPercent(d.review_coverage)}</strong><span>有效复核 ${d.reviewed} / ${d.predicted}${d.flagged_pending_review > 0 ? `<em class="ml-kpi-alert-pill">告警待办 ${d.flagged_pending_review}</em>` : ` · 未复核 ${d.unreviewed_predicted}`}</span></div>
      <div class="ml-kpi"><small>已通知照片</small><strong data-fg-num-key="ml-notifications" data-fg-num-flash="1">${d.notifications}</strong><span>关联当前有效复核${d.historical_notifications ? ` · 旧历史 ${d.historical_notifications}` : ''}</span></div>
    </div>

    <div class="ml-filters-note">
      <div class="ml-tabs" role="group" aria-label="分析视图切换">
        ${[['overview', '监测总览'], ['distribution', '分布与空间'], ['operations', '效率与协作']].map(([k, lbl]) => `<button type="button" class="btn ${mlView === k ? 'active' : ''}" aria-pressed="${mlView === k}" data-ml-view="${k}">${lbl}</button>`).join('')}
      </div>
      <span class="ml-subtle">模型分数与关注区域均不能换算成病情严重度</span>
    </div>

    ${drillText ? `<div class="ml-drill-bar" id="ml-drill-bar"><span><strong>当前图表下钻：</strong>${esc(drillText)} · 匹配 <strong>${pg.total}</strong> 张照片</span><button type="button" class="btn" data-ml-clear-drill>清除选择</button></div>` : ''}

    ${mlView === 'overview' ? overviewBody : mlView === 'distribution' ? distBody : opsBody}

    <section class="panel ml-table">
      <div class="panel-head">
        <h2>匹配照片明细（共 ${pg.total} 张 · 第 ${pg.page} / ${pg.pages} 页）</h2>
        <div class="ml-chart-controls">
          <button type="button" class="btn" data-ml-page="${pg.page - 1}" ${pg.page <= 1 ? 'disabled' : ''}>上一页</button>
          <button type="button" class="btn" data-ml-page="${pg.page + 1}" ${pg.page >= pg.pages ? 'disabled' : ''}>下一页</button>
        </div>
      </div>
      ${paged.length ? `<div class="table-wrap"><table>
        <thead><tr><th>照片</th><th>范围</th><th>作物 / 最新预测</th><th>分数</th><th>模型版本</th><th>当前有效复核</th><th>当前通知</th><th>上传时间</th></tr></thead>
        <tbody>
          ${paged.map(r => `<tr>
            <td><button type="button" class="btn link-btn" data-action="photo" data-id="${r.id}">#${r.id} ${esc(r.filename)}</button></td>
            <td>${r.is_demo ? badge('演示', 'demo') : badge('真实')}</td>
            <td>${esc(r.crop_name)} · ${esc(r.pred_display_label)}</td>
            <td>${mlPercent(r.disease_confidence)}</td>
            <td class="mono small">${esc(r.model_version || '—')}</td>
            <td>${r.review_current ? `${esc(reviewLabels[r.review_action])}：${esc(r.effective_review_label || '')}` : (r.review_action ? `<span class="muted">旧/无效（${esc(reviewLabels[r.review_action])}）</span>` : '待复核')}</td>
            <td>${r.current_notification_status ? esc(notificationLabels[r.current_notification_status]) : (r.historical_notification_status ? `<span class="muted">旧预测历史通知</span>` : '—')}</td>
            <td class="small muted">${esc(when(r.created_at))}</td>
          </tr>`).join('')}
        </tbody>
      </table></div>` : empty('当前筛选没有匹配记录', '可调整筛选条件、清除下钻或切换为演示记录查看。', uploadLink())}
    </section>
    <p class="ml-subtle top-space">${esc(d.note)}</p>`;
};

function buildBusinessOption(key) {
  const agg = mlSnapshot?.aggregations || {};
  const base = mlBase();
  const t = mlTheme();

  if (key === 'trend') {
    const tr = agg.trend || { days: [], by_crop: {} };
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: 'axis' },
      xAxis: { type: 'category', boundaryGap: false, data: tr.days, axisLabel: { color: t.muted, formatter: v => v.slice(5) }, axisLine: { lineStyle: { color: t.axisLine } } },
      yAxis: mlAxis('图片数'),
      series: (config.crops || []).filter(c => c.supported).map(c => ({
        name: c.name,
        type: 'line',
        smooth: 0.2,
        stack: 'total',
        areaStyle: { opacity: 0.22 },
        symbolSize: 6,
        data: tr.by_crop?.[c.id] || [],
      })),
    };
  }

  if (key === 'ranking') {
    const list = (agg.disease_ranking?.[mlRankMode] || []).slice(0, 12).reverse();
    return {
      ...base,
      legend: { show: false },
      grid: { left: 126, right: 26, top: 10, bottom: 26 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { type: 'value', axisLabel: { color: t.muted }, splitLine: { lineStyle: { color: t.splitLine } } },
      yAxis: { type: 'category', data: list.map(x => x.display_name), axisLabel: { color: t.textSub, fontSize: 11 } },
      series: [{
        name: { predicted: '模型预测', confirmed: '人工确认', corrected: '人工修正' }[mlRankMode],
        type: 'bar',
        barMaxWidth: 18,
        label: { show: true, position: 'right', color: t.text, fontSize: 11 },
        data: list.map(x => ({
          value: x.count,
          crop: x.crop,
          labelName: x.label,
          itemStyle: {
            color: x.bucket_type === 'healthy' ? '#149a68' : x.bucket_type === 'rejected' ? '#e02f52' : x.bucket_type === 'no_candidate' ? '#8c909c' : '#007aff',
            borderRadius: [0, 6, 6, 0],
          },
        })),
      }],
    };
  }

  if (key === 'prmatrix') {
    const mat = agg.prediction_review_matrix || { rows: [], cols: [], cells: [] };
    const maxV = Math.max(1, ...(mat.cells || []).map(c => c.count));
    return {
      ...base,
      grid: { left: 112, right: 20, top: 14, bottom: 72 },
      tooltip: {
        formatter: p => {
          const c = p.data.meta;
          return `最新预测：${c.pred_label}<br>有效人工复核：${c.review_label}<br>照片数：<strong>${c.count}</strong><br><small>点击下钻对应照片</small>`;
        },
      },
      xAxis: { type: 'category', data: mat.cols.map(c => c.name), axisLabel: { rotate: 30, color: t.textSub, fontSize: 11 } },
      yAxis: { type: 'category', data: mat.rows.map(r => r.name), axisLabel: { color: t.textSub, fontSize: 11 } },
      visualMap: { min: 0, max: maxV, orient: 'horizontal', left: 'center', bottom: 0, inRange: { color: t.heatRange }, textStyle: { color: t.muted } },
      series: [{
        type: 'heatmap',
        data: mat.cells.map(c => ({ value: [c.x, c.y, c.count], meta: c })),
        label: { show: true, color: t.heatLabel, fontSize: 11 },
        itemStyle: { borderWidth: 2, borderColor: t.itemBorder, borderRadius: 4 },
      }],
    };
  }

  if (key === 'scoredist') {
    const groups = agg.score_distribution || [];
    const g = groups[mlScoreGroupIdx] || groups[0];
    if (!g) return base;
    return {
      ...base,
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 44, right: 16, top: 24, bottom: 48 },
      xAxis: { type: 'category', data: g.bins, axisLabel: { color: t.textSub, fontSize: 11 } },
      yAxis: mlAxis('照片数'),
      series: [
        { name: '人工确认', type: 'bar', stack: 's', data: g.confirmed, itemStyle: { color: '#149a68' }, markLine: { silent: true, symbol: 'none', label: { formatter: `参考阈值 ${(g.threshold * 100).toFixed(0)}%`, color: t.textSub, fontSize: 10 }, lineStyle: { type: 'dashed', color: '#e58a18' }, data: [{ xAxis: g.threshold >= 0.7 ? '[0.7,0.8)' : '[0,0.5)' }] } },
        { name: '人工修正', type: 'bar', stack: 's', data: g.corrected, itemStyle: { color: '#e58a18' } },
        { name: '未有效复核', type: 'bar', stack: 's', data: g.unreviewed_current, itemStyle: { color: '#8c909c' } },
      ],
    };
  }

  if (key === 'heat') {
    const fh = agg.field_heat || { fields: [], labels: [], cells: [] };
    const maxV = Math.max(1, ...fh.cells.map(c => c[2]));
    return {
      ...base,
      grid: { left: 110, right: 18, top: 14, bottom: 72 },
      xAxis: { type: 'category', data: fh.labels, axisLabel: { rotate: 30, color: t.textSub, fontSize: 11 } },
      yAxis: { type: 'category', data: fh.fields, axisLabel: { color: t.textSub, fontSize: 11 } },
      visualMap: { min: 0, max: maxV, orient: 'horizontal', left: 'center', bottom: 0, inRange: { color: t.heatRange }, textStyle: { color: t.muted } },
      series: [{ type: 'heatmap', data: fh.cells, label: { show: true, color: t.heatLabel, fontSize: 11 }, itemStyle: { borderWidth: 2, borderColor: t.itemBorder, borderRadius: 4 } }],
    };
  }

  if (key === 'sunburst') {
    const data = (agg.sunburst || []).map((c, i) => ({
      name: c.name,
      itemStyle: { color: mlColors[i % mlColors.length] },
      children: c.children.map(ch => ({ ...ch, itemStyle: { color: ch.name === '健康' ? '#149a68' : undefined } })),
    }));
    return { ...base, series: [{ type: 'sunburst', data, radius: ['14%', '86%'], label: { fontSize: 11, color: t.text }, itemStyle: { borderColor: t.itemBorder, borderWidth: 2 } }] };
  }

  if (key === 'box') {
    const bg = agg.boxplot || [];
    return {
      ...base,
      grid: { left: 50, right: 20, top: 16, bottom: 70 },
      xAxis: { type: 'category', data: bg.map(x => x.label), axisLabel: { rotate: 30, color: t.textSub, fontSize: 11 } },
      yAxis: { ...mlAxis('模型分数 %'), min: 0, max: 100 },
      series: [{ name: '病害分数', type: 'boxplot', data: bg.map(x => x.stats), itemStyle: { color: t.boxFill, borderColor: t.boxBorder } }],
    };
  }

  if (key === 'calendar') {
    const cal = agg.upload_calendar || [];
    const start = cal[0]?.[0] || new Date().toISOString().slice(0, 10);
    const end = cal.at(-1)?.[0] || start;
    const maxV = Math.max(1, ...cal.map(c => c[1]));
    return {
      ...base,
      visualMap: { min: 0, max: maxV, orient: 'horizontal', left: 'center', bottom: 6, inRange: { color: t.heatRange }, textStyle: { color: t.muted } },
      calendar: { range: [start, end], top: 44, left: 44, right: 24, bottom: 54, cellSize: ['auto', 20], yearLabel: { show: false }, monthLabel: { color: t.textSub }, dayLabel: { color: t.muted, nameMap: 'ZH' }, splitLine: { lineStyle: { color: t.calSplit } }, itemStyle: { color: t.calEmpty, borderColor: t.calBorder, borderWidth: 2 } },
      series: [{ type: 'heatmap', coordinateSystem: 'calendar', data: cal }],
    };
  }

  if (key === 'field') {
    const geo = agg.field_geo || [];
    return {
      ...base,
      xAxis: { ...mlAxis('经度'), scale: true },
      yAxis: { ...mlAxis('纬度'), scale: true },
      series: [{ type: 'scatter', data: geo.map(g => ({ name: g.name, value: [g.lon, g.lat, g.count], fieldId: g.field_id })), symbolSize: v => 14 + Math.sqrt(v[2]) * 6, label: { show: true, position: 'top', formatter: '{b}', fontSize: 11, color: t.textSub }, itemStyle: { color: '#2d6b73', opacity: 0.85 } }],
    };
  }

  if (key === 'scatter') {
    const pts = agg.scatter || [];
    return {
      ...base,
      xAxis: { ...mlAxis('推理耗时 ms（对数）'), type: 'log', min: 1 },
      yAxis: { ...mlAxis('病害分数 %'), min: 0, max: 100 },
      series: (config.crops || []).filter(c => c.supported).map(c => ({
        name: c.name,
        type: 'scatter',
        symbolSize: 10,
        data: pts.filter(p => p.crop === c.id).map(p => ({ name: p.filename, value: [p.ms, p.score_pct], photoId: p.photo_id })),
      })),
    };
  }

  if (key === 'sankey') {
    const sk = agg.sankey || {};
    const links = [];
    const add = (a, b, v) => { if (v > 0) links.push({ source: a, target: b, value: v }); };
    add('已保存照片', '已完成预测', sk.predicted || 0);
    add('已保存照片', '待预测 / 异常', sk.unpredicted || 0);
    add('已完成预测', '当前有效复核', sk.reviewed || 0);
    add('已完成预测', '未有效复核', sk.unreviewed || 0);
    add('当前有效复核', '已通知照片', sk.notified || 0);
    add('当前有效复核', '复核归档/未通知', sk.archived_no_notify || 0);
    for (const s of ['pending', 'viewed', 'processing', 'completed']) {
      add('已通知照片', notificationLabels[s] || s, sk.notify_by_status?.[s] || 0);
    }
    const names = [...new Set(links.flatMap(l => [l.source, l.target]))];
    const mobile = innerWidth < 700;
    return {
      ...base,
      series: [{ type: 'sankey', data: names.map(name => ({ name })), links, orient: mobile ? 'vertical' : 'horizontal', label: { color: t.text, fontSize: 11 }, lineStyle: { color: 'gradient', opacity: 0.3 } }],
    };
  }

  if (key === 'review') {
    return {
      ...base,
      series: [{ type: 'pie', radius: ['42%', '68%'], center: ['50%', '46%'], label: { color: t.textSub }, data: [{ name: '确认模型结果', value: mlSnapshot.confirmed || 0 }, { name: '人工修正结果', value: mlSnapshot.corrected || 0 }] }],
    };
  }

  if (key === 'notify') {
    const byS = agg.sankey?.notify_by_status || {};
    const order = ['pending', 'viewed', 'processing', 'completed'];
    const labelsF = ['已生成', '已查看及后续', '处理中及完成', '已完成'];
    const cum = order.map((_, idx) => order.slice(idx).reduce((s, k) => s + (byS[k] || 0), 0));
    return {
      ...base,
      series: [{ type: 'funnel', left: '18%', width: '64%', top: 20, bottom: 26, sort: 'descending', label: { position: 'inside', formatter: '{b}: {c}', color: '#fff' }, data: labelsF.map((name, i) => ({ name, value: cum[i] })) }],
    };
  }
  return base;
}

function mountModelCharts() {
  disposeModelCharts();
  if (!window.echarts || !mlSnapshot) return;
  const agg = mlSnapshot.aggregations || {};
  document.querySelectorAll('.ml-chart').forEach(el => {
    const key = el.id.slice(3);
    if (key === 'field' && !(agg.field_geo || []).length) {
      el.innerHTML = '<div class="ml-load-empty">当前筛选照片均无地理坐标，系统不生成虚构点位。</div>';
      return;
    }
    if (key === 'prmatrix' && !(agg.prediction_review_matrix?.cells || []).length) {
      el.innerHTML = '<div class="ml-load-empty">当前筛选暂无关联最新预测的有效复核记录。</div>';
      return;
    }
    if (key === 'scoredist' && !(agg.score_distribution || []).length) {
      el.innerHTML = '<div class="ml-load-empty">当前筛选暂无预测分数分布记录。</div>';
      return;
    }
    if (!mlSnapshot.total) {
      el.innerHTML = '<div class="ml-load-empty">当前范围暂无记录，可切换至演示记录或调整筛选。</div>';
      return;
    }
    const chart = echarts.init(el, null, { renderer: 'canvas' });
    chart.setOption(buildBusinessOption(key));
    chart.on('click', param => {
      if (param.data?.photoId) { showPhoto(param.data.photoId); return; }
      if (param.data?.fieldId) { mlFilters.field_id = String(param.data.fieldId); mlPage = 1; render(); return; }
      if (key === 'ranking' && param.data?.labelName) {
        mlDrill = { rank_mode: mlRankMode, rank_crop: param.data.crop, rank_label: param.data.labelName };
        mlPage = 1;
        render();
        return;
      }
      if (key === 'prmatrix' && param.data?.meta) {
        const m = param.data.meta;
        mlDrill = { matrix_crop: m.pred_crop, matrix_pred: m.pred_label, matrix_review: m.review_label };
        mlPage = 1;
        render();
        return;
      }
      if (key === 'scoredist') {
        const g = (agg.score_distribution || [])[mlScoreGroupIdx];
        if (g && param.name) {
          const stMap = { '人工确认': 'confirmed', '人工修正': 'corrected', '未有效复核': 'unreviewed_current' };
          mlDrill = { score_bin: param.name, score_crop: g.crop, score_task_type: g.task_type, score_status: stMap[param.seriesName] || '' };
          mlPage = 1;
          render();
        }
        return;
      }
      if (key === 'trend' && param.name) {
        mlDrill = { drill_day: param.name };
        mlPage = 1;
        render();
        return;
      }
      if (key === 'heat' && Array.isArray(param.value)) {
        const fh = agg.field_heat || { fields: [], labels: [] };
        const fn = fh.fields[param.value[1]];
        const lbl = fh.labels[param.value[0]];
        mlDrill = { drill_field_name: fn === '未关联' ? '__unlinked__' : fn, rank_mode: 'predicted', rank_label: lbl };
        mlPage = 1;
        render();
        return;
      }
      if (key === 'sunburst' && param.data?.crop && param.name) {
        mlDrill = { rank_mode: 'predicted', rank_crop: param.data.crop, rank_label: param.name };
        mlPage = 1;
        render();
      }
    });
    mlCharts.push(chart);
  });
}

window.addEventListener('resize', () => {
  clearTimeout(mlResizeTimer);
  mlResizeTimer = setTimeout(() => mlCharts.forEach(c => { try { c.resize(); } catch (_) { /* noop */ } }), 120);
});
window.addEventListener('fg:theme-change', () => {
  if (currentPage === 'analytics' && mlSnapshot) mountModelCharts();
});
window.addEventListener('hashchange', disposeModelCharts);

document.addEventListener('submit', async event => {
  if (event.target.id !== 'ml-filter-form') return;
  event.preventDefault();
  mlFilters = Object.fromEntries(Object.entries(formObject(event.target)).filter(([, v]) => v));
  mlDrill = {};
  mlPage = 1;
  await render();
});

document.addEventListener('change', event => {
  if (event.target.id === 'ml-score-group-select') {
    mlScoreGroupIdx = Number(event.target.value) || 0;
    mountModelCharts();
  }
});

document.addEventListener('click', async event => {
  const b = event.target.closest('[data-ml-view],[data-ml-export],[data-ml-reset],[data-ml-refresh],[data-ml-scope],[data-ml-rank],[data-ml-clear-drill],[data-ml-page],[data-ml-timeline]');
  if (!b) return;
  try {
    if (b.hasAttribute('data-ml-export')) {
      const el = document.getElementById('ml-' + b.dataset.mlExport);
      const c = el && window.echarts && echarts.getInstanceByDom(el);
      if (!c) { toast('当前图表没有可导出的数据'); return; }
      const link = document.createElement('a');
      link.download = `农田卫士-${b.dataset.mlExport}.png`;
      link.href = c.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: mlTheme().exportBg });
      link.click();
      toast('已导出高清 PNG 图表');
      return;
    }
    if (b.dataset.mlScope) {
      scope = b.dataset.mlScope;
      sessionStorage.setItem('farmguard-scope', scope);
      mlDrill = {};
      mlPage = 1;
      await render();
      return;
    }
    if (b.dataset.mlView) { mlView = b.dataset.mlView; await render(); return; }
    if (b.dataset.mlRank) { mlRankMode = b.dataset.mlRank; await render(); return; }
    if (b.hasAttribute('data-ml-clear-drill')) { mlDrill = {}; mlPage = 1; await render(); return; }
    if (b.hasAttribute('data-ml-reset')) { mlFilters = {}; mlDrill = {}; mlPage = 1; await render(); return; }
    if (b.dataset.mlPage) { mlPage = Math.max(1, Number(b.dataset.mlPage)); await render(); return; }
    if (b.hasAttribute('data-ml-timeline')) { await openReinspectionTimeline(mlFilters.field_id || ''); return; }
    if (b.hasAttribute('data-ml-refresh')) { await render(); }
  } catch (error) {
    toast(error.message, true);
  }
});

async function openReinspectionTimeline(selectedFieldId = '') {
  const qs = new URLSearchParams({ scope: scope === 'all' ? 'real' : scope, limit: '40' });
  if (selectedFieldId) qs.set('field_id', String(selectedFieldId));
  const data = await api(`/api/agent/reinspection/timeline?${qs}`);
  const items = data.items || [];
  const fieldOpts = [`<option value="">全部田块</option>`]
    .concat((fields || []).map(f => `<option value="${f.id}" ${String(selectedFieldId) === String(f.id) ? 'selected' : ''}>${esc(f.name)}</option>`))
    .join('');

  const cardsHtml = items.length
    ? `<div class="ml-timeline-strip">${items.map(it => {
        const pred = it.prediction;
        const rev = it.review;
        const isCaptured = it.time_basis === 'captured_at';
        return `<article class="ml-timeline-card">
          <div class="ml-timeline-time">
            <strong>${esc(when(it.display_time))}</strong>
            <span class="badge ${isCaptured ? 'green' : 'yellow'}">${esc(it.time_basis_label)}</span>
          </div>
          <button type="button" class="ml-timeline-thumb" data-action="photo" data-id="${it.photo_id}">
            <img src="${esc(it.photo_url)}" alt="${esc(it.filename)}" loading="lazy">
          </button>
          <div class="ml-timeline-body">
            <div class="small"><strong>${esc(it.parcel_name)}</strong>${it.region ? ` · ${esc(it.region)}` : ''}</div>
            <div class="small muted">#${it.photo_id} ${esc(it.filename)}</div>
            <div class="small">模型：${pred ? `${esc(pred.label || '无候选')} (${mlPercent(pred.confidence)})` : '未预测'}</div>
            <div class="small">复核：${rev ? `${esc(reviewLabels[rev.action] || rev.action)}·${esc(rev.label || '')}${rev.review_current ? '' : '（旧预测）'}` : '待复核'}</div>
          </div>
        </article>`;
      }).join('')}</div>`
    : '<div class="ml-load-empty">当前范围和田块暂无历史影像时间轴记录。</div>';

  openDialog(
    dialogHead(`田块复检时间轴（只读 · 共 ${data.total} 条）`) + `
    <div class="dialog-body">
      <div class="ml-chart-controls bottom-space">
        <label class="small muted">筛选田块：<select id="ml-timeline-field-select" aria-label="按田块筛选复检时间轴">${fieldOpts}</select></label>
      </div>
      <div class="ml-timeline-guard">${esc(data.progression_guard_note || '')}</div>
      ${cardsHtml}
    </div>`
  );
  const sel = document.getElementById('ml-timeline-field-select');
  if (sel) {
    sel.addEventListener('change', async () => {
      try { await openReinspectionTimeline(sel.value); } catch (err) { toast(err.message, true); }
    });
  }
}

// A2 / A-03 Enhanced Single-Photo Detail: Explicit Layer Switcher (Orig / Real BBox / Grad-CAM) + Atlas & Compare Links with Return Context
let mlPhotoTimer;
const mlOriginalShowPhoto = showPhoto;
showPhoto = async function (id) {
  clearTimeout(mlPhotoTimer);
  await mlOriginalShowPhoto(id);
  const photo = await api(`/api/photos/${id}`);
  const latest = photo.predictions?.[0];
  const payload = latest?.payload || {};
  const candidates = Array.isArray(payload.disease_candidates) ? payload.disease_candidates : [];
  const topLabel = candidates[0]?.label || photo.reviews?.[0]?.label || '';
  const cropId = latest?.crop || photo.reviews?.[0]?.crop || photo.registered_crop || '';
  const realBoxes = Array.isArray(payload.detections) && payload.detections.length
    ? payload.detections
    : (photo.severity?.overlay_json?.detections || []);
  const hasRealBbox = realBoxes.length > 0 && (payload.task_type === 'detect' || payload.severity_method === 'yolo_detect_onnx' || payload.severity_method === 'yolo_detect');

  // Inject clear layer switcher bar above photo preview
  const wrap = document.querySelector('#dialog-content .photo-overlay-wrap');
  if (wrap && !document.querySelector('#dialog-content .ml-detail-layer-bar')) {
    const svg = wrap.querySelector('.photo-overlay-svg');
    if (svg && !hasRealBbox) svg.classList.add('is-hidden');
    wrap.insertAdjacentHTML('beforebegin', `
      <div class="ml-detail-layer-bar" role="group" aria-label="影像图层切换">
        <button type="button" class="btn primary" data-ml-layer="orig">原图</button>
        <button type="button" class="btn" data-ml-layer="bbox" ${hasRealBbox ? '' : 'disabled title="当前模型为整图分类或未检出真实病斑框"'}>真实检测框${hasRealBbox ? ` (${realBoxes.length})` : '（无）'}</button>
        <button type="button" class="btn" data-ml-layer="gradcam">Grad-CAM 关注区域</button>
      </div>`);
    // Hide legacy single toggle button to avoid duplicate controls
    document.getElementById('toggle-gradcam-btn')?.classList.add('is-hidden');
  }

  // Inject metrics + atlas/compare jump links preserving return context
  const target = document.querySelector('#dialog-content .prediction');
  if (target) {
    if (payload.inference_ms != null && !target.querySelector('.ml-picture-metrics')) {
      target.insertAdjacentHTML('beforeend', `<div class="ml-picture-metrics"><div><strong>${esc(payload.model_family || '图像模型')}</strong><small>实际推理模型</small></div><div><strong>${Number(payload.inference_ms).toFixed(0)} ms</strong><small>推理耗时</small></div><div><strong>${candidates.length ? mlPercent(candidates[0].confidence) : '—'}</strong><small>最高候选分数（非严重度）</small></div></div>`);
    }
    if (cropId && topLabel && !target.querySelector('.ml-detail-atlas-links')) {
      const did = `${cropId}:${topLabel}`;
      target.insertAdjacentHTML('beforeend', `
        <div class="ml-detail-atlas-links">
          <button type="button" class="btn" data-ml-jump-atlas="${esc(did)}">查看病害图鉴</button>
          <button type="button" class="btn" data-ml-jump-compare="${esc(did)}">进入病害对比</button>
        </div>`);
    }
  }

  if (['queued', 'analyzing'].includes(photo.analysis_status)) {
    mlPhotoTimer = setTimeout(async () => {
      if (!dialog.open || !document.querySelector(`#dialog-content [data-action=analyze][data-id="${id}"]`)) return;
      try { await showPhoto(id); } catch (error) { toast(error.message, true); }
    }, 1800);
  }
};

document.addEventListener('click', event => {
  const layerBtn = event.target.closest('[data-ml-layer]');
  if (layerBtn && !layerBtn.disabled) {
    const mode = layerBtn.dataset.mlLayer;
    const img = document.getElementById('detail-photo-img');
    const svg = document.querySelector('#dialog-content .photo-overlay-svg');
    if (!img) return;
    document.querySelectorAll('#dialog-content [data-ml-layer]').forEach(b => b.classList.toggle('primary', b === layerBtn));
    if (mode === 'orig') {
      img.dataset.mode = 'orig';
      img.src = img.dataset.origSrc;
      if (svg) svg.classList.add('is-hidden');
    } else if (mode === 'bbox') {
      img.dataset.mode = 'bbox';
      img.src = img.dataset.origSrc;
      if (svg) svg.classList.remove('is-hidden');
    } else if (mode === 'gradcam') {
      img.dataset.mode = 'explain';
      img.src = `${img.dataset.explainSrc}?t=${Date.now()}`;
      if (svg) svg.classList.add('is-hidden');
    }
    return;
  }

  const jumpAtlas = event.target.closest('[data-ml-jump-atlas]');
  const jumpCompare = event.target.closest('[data-ml-jump-compare]');
  if (jumpAtlas || jumpCompare) {
    const did = (jumpAtlas || jumpCompare).dataset.mlJumpAtlas || (jumpAtlas || jumpCompare).dataset.mlJumpCompare;
    const saved = {
      page: currentPage,
      sourceLabel: currentPage === 'analytics' ? '识别结果分析 · 单图详情' : '照片详情',
      filters: { ...mlFilters },
      drill: { ...mlDrill },
      scopeVal: scope,
      view: mlView,
      pageNum: mlPage,
      restore() {
        mlFilters = { ...this.filters };
        mlDrill = { ...this.drill };
        scope = this.scopeVal;
        mlView = this.view;
        mlPage = this.pageNum;
      },
    };
    if (dialog.open) dialog.close();
    if (jumpAtlas && window.openDiseaseAtlasDetail) window.openDiseaseAtlasDetail(did, saved);
    else if (jumpCompare && window.openDiseaseAtlasCompare) window.openDiseaseAtlasCompare(did, saved);
  }
});
