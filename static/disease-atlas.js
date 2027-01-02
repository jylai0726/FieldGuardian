/* D1-D4 Disease Atlas, Side-by-Side Compare & 12-Month Matrix Calendar */
'use strict';

(() => {
  let daTab = 'atlas'; // 'atlas' | 'matrix' | 'compare'
  let daAtlas = null;
  let daMatrix = null;
  let daFilters = { crop: '', q: '' };
  let daMatrixFilters = {
    year: 2026,
    region: 'all',
    crop: '',
    evidence_types: ['official_forecast', 'official_survey', 'local_verified_case'],
    include_demo: false,
  };
  let daSelectedCell = { disease_id: 'wheat:条锈病', month: 4 };
  let daComparePair = ['wheat:条锈病', 'wheat:叶锈病'];
  let daActiveDetail = null;
  let daDetailPart = '全部';
  let daDetailImgIdx = 0;

  const e = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  function renderReturnBar() {
    const ctx = window.fgReturnContext;
    if (!ctx) return '';
    return `<div class="da-return-bar">
      <span>来自 <strong>${e(ctx.sourceLabel || '单图分析详情')}</strong>（已保留原筛选条件与业务范围）</span>
      <button type="button" class="btn primary" data-da="return-prev">← 返回并恢复筛选</button>
    </div>`;
  }

  function renderDiseaseCard(d) {
    const img = (d.images || [])[0];
    const mediaHtml = img
      ? `<img src="${e(img.thumb_url || img.image_url)}" alt="${e(img.alt_text || d.canonical_name)}" loading="lazy"><span class="da-photo-badge">${d.reference_image_count ? "鉴别参考 · 标签待核实" : "实拍图 " + d.verified_image_count + " 张"} · ${e(img.license)}</span>`
      : `<div class="da-missing-photo"><strong>待补实拍图</strong><small>暂无已核验授权图片（不以占位图充数）</small></div>`;
    return `
      <article class="da-card">
        <div class="da-card-media">${mediaHtml}</div>
        <div class="da-card-body">
          <div class="mr-chip-row">
            <span class="mr-chip">${e(d.crop_name)}</span>
            <span class="mr-chip ${d.is_healthy ? 'ok' : (d.has_verified_time_evidence ? 'ok' : 'warn')}">${e(d.is_healthy ? '健康对照' : d.data_status)}</span>
          </div>
          <h3>${e(d.raw_label)} <span class="small muted">(${e(d.canonical_name)})</span></h3>
          <p class="da-card-sub"><strong>病原：</strong>${e(d.pathogen_type)} · <strong>受害部位：</strong>${e(d.affected_parts)}</p>
          <p class="da-card-summary">${e(d.symptom_summary)}</p>
        </div>
        <div class="da-card-foot">
          <button type="button" class="btn" data-da="open-detail" data-did="${e(d.disease_id)}">查看档案</button>
          <button type="button" class="btn" data-da="add-compare" data-did="${e(d.disease_id)}">病害对比</button>
        </div>
      </article>`;
  }

  function renderAtlasTab() {
    const a = daAtlas;
    const diseases = a.diseases || [];
    const healthy = a.healthy_controls || [];
    const gaps = a.image_gaps || [];
    return `
      <div class="da-compact-stats" aria-label="病害档案概览">
        <span>病害档案 <strong>${a.total_diseases}</strong> 类</span>
        <span class="da-stat-dot" aria-hidden="true">·</span>
        <span>健康对照 <strong>${a.total_healthy}</strong> 类</span>
        <span class="da-stat-dot" aria-hidden="true">·</span>
        <span>授权实拍 <strong>${a.total_verified_images}</strong> 张（鉴别参考 ${a.total_reference_images} 张）</span>
        ${gaps.length ? `<span class="da-stat-dot" aria-hidden="true">·</span><span class="muted">待补齐实拍 ${gaps.length} 类</span>` : ''}
      </div>

      <form class="da-filter-bar" id="da-atlas-form">
        <label class="da-filter-crop">作物筛选
          <select name="crop">
            <option value="">全部作物（小麦 / 玉米 / 大豆）</option>
            <option value="wheat" ${daFilters.crop === 'wheat' ? 'selected' : ''}>小麦（8 病害 + 健康）</option>
            <option value="corn" ${daFilters.crop === 'corn' ? 'selected' : ''}>玉米（3 病害 + 健康）</option>
            <option value="soybean" ${daFilters.crop === 'soybean' ? 'selected' : ''}>大豆（6 病害 + 健康）</option>
          </select>
        </label>
        <label class="da-filter-search">关键词检索
          <input name="q" type="search" value="${e(daFilters.q)}" placeholder="输入病名或症状，如：条锈病 / 灰斑病 / 孢子堆">
        </label>
        <button type="submit" class="btn primary">检索</button>
        <button type="button" class="btn link-btn" data-da="reset-atlas">重置</button>
      </form>

      <section>
        <div class="panel-head"><h2>病害图鉴（${diseases.length} 类）</h2><span class="small muted">保留原始训练标签，未确认病原与映射明示待核实</span></div>
        ${diseases.length ? `<div class="da-grid top-space">${diseases.map(renderDiseaseCard).join('')}</div>` : empty('未找到匹配病害', '请调整作物或检索关键词重试。')}
      </section>

      ${healthy.length ? `
      <section class="top-space">
        <div class="panel-head"><h2>健康对照（${healthy.length} 类）</h2><span class="small muted">用于与病斑对照排查，健康类别不建日历风险规则</span></div>
        <div class="da-grid top-space">${healthy.map(renderDiseaseCard).join('')}</div>
      </section>` : ''}

      <details class="mr-pipeline-box top-space">
        <summary>
          <span>实拍图覆盖清单与缺口登记（${gaps.length} 类低于 3 张目标）</span>
          <span class="mr-chip warn">严禁使用生成图或未核实网络图填充</span>
        </summary>
        <div class="mr-table-wrap top-space">
          <table class="mr-table">
            <thead><tr><th>类别</th><th>已核验可分发图片</th><th>距 3 张目标缺口</th><th>缺口说明</th></tr></thead>
            <tbody>
              ${gaps.map(g => `<tr><td>${e(cropName(g.crop))} / ${e(g.label)}</td><td>${g.verified_images} 张</td><td>${g.missing} 张</td><td>${e(g.reason)}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
      </details>`;
  }

  function renderCellContent(cell) {
    if (!cell || cell.count === 0) return '<span>—</span>';
    const parts = [];
    if (cell.has_forecast) parts.push('<span class="da-pill da-pill-forecast">预报</span>');
    if (cell.has_survey_detected) parts.push('<span class="da-pill da-pill-detected">调查发现</span>');
    if (cell.has_survey_not_detected) parts.push('<span class="da-pill da-pill-not-detected">未发现</span>');
    if (cell.has_local_case) parts.push('<span class="da-pill da-pill-local">本地核验</span>');
    if (cell.has_demo) parts.push('<span class="da-pill da-pill-demo">演示</span>');
    return parts.join('');
  }

  function renderSelectedCellDetail() {
    const m = daMatrix;
    if (!m) return '';
    const row = (m.rows || []).find(r => r.disease_id === daSelectedCell.disease_id) || (m.rows || [])[0];
    if (!row) return '';
    const month = daSelectedCell.month || 4;
    const cell = row.cells[String(month)] || { count: 0, events: [] };
    const audit = (m.monthly_audit_log || []).find(a => a.month === month);
    const regionText = m.region === 'all' ? '河南 · 全部已核实资料' : m.region;

    return `
      <section class="da-cell-detail" id="da-cell-detail" aria-live="polite">
        <div class="panel-head">
          <div>
            <h3>${e(row.crop_name)} / ${e(row.raw_label)} · ${m.year} 年 ${month} 月（${e(regionText)}）</h3>
            <p class="small muted">${cell.count ? `本单元格共 ${cell.count} 条并存记录（预报与调查互不覆盖）` : m.empty_cell_message}</p>
          </div>
          <button type="button" class="btn" data-da="open-detail" data-did="${e(row.disease_id)}">查看该病害档案</button>
        </div>

        ${cell.count ? cell.events.map(ev => {
          const isFc = ev.event_type === 'official_forecast';
          const pill = isFc
            ? '<span class="da-pill da-pill-forecast">官方历史预报</span>'
            : ev.event_type === 'official_survey'
              ? (ev.survey_result === 'not_detected'
                ? '<span class="da-pill da-pill-not-detected">官方田间调查 · 未发现</span>'
                : '<span class="da-pill da-pill-detected">官方田间调查 · 发现</span>')
              : ev.is_demo
                ? '<span class="da-pill da-pill-demo">演示视图记录</span>'
                : '<span class="da-pill da-pill-local">本地人工核验案例</span>';
          return `<article class="da-event-card ${isFc ? 'is-forecast' : ''}">
            <div class="mr-chip-row">${pill}<span class="mr-chip">地区范围：${e(ev.region_scope)}</span><span class="mr-chip">时间表述：${e(ev.original_time_expr)}</span></div>
            <p>${e(ev.summary)}</p>
            <div class="small muted">
              事件编号：<code>${e(ev.event_id)}</code> · 发生/窗口：${e(ev.start_date || '—')}${ev.end_date && ev.end_date !== ev.start_date ? ` 至 ${e(ev.end_date)}` : ''} · 发布日期：${e(ev.published_at || '—')} · 入库时间：${e(when(ev.ingested_at))}
            </div>
            <div class="small muted">
              出处：${ev.ref_url ? `<a href="${e(ev.ref_url)}" target="_blank" rel="noopener noreferrer">${e(ev.ref_title || ev.ref_url)} ↗</a>` : e(ev.ref_title || '本地复核记录')}（${e(ev.ref_publisher || '—')} · 核对状态：${e(ev.ref_review_status || '已核对原文')}${ev.ref_agronomist_reviewed ? ' · 已人工复核' : ' · 尚未经植保专家审定为生产处方'}）
            </div>
            ${ev.photo_id ? `<div><button type="button" class="btn link-btn" data-action="photo" data-id="${ev.photo_id}">查看关联本地照片 #${ev.photo_id}</button></div>` : ''}
          </article>`;
        }).join('') : `
          <div class="mr-warn-box">
            <strong>${e(m.empty_cell_message)}</strong>
            <p>该地区（${e(regionText)}）、${m.year} 年 ${month} 月暂无匹配此病害的已核实事件。空白格绝不代表“零风险”，请结合田间巡查与人工复核判断。</p>
            ${audit ? `<p class="small muted">${month} 月查证记录：${e(audit.agencies_checked)} — ${e(audit.note)}</p>` : ''}
          </div>`}

        ${(row.related_images || []).length ? `
          <div>
            <p class="small muted">相关已核验参考实拍图（点击可在病害档案中放大）：</p>
            <div class="da-gallery-thumbs">
              ${row.related_images.map(im => `<button type="button" class="da-thumb-btn" data-da="open-detail" data-did="${e(row.disease_id)}" title="${e(im.caption)}"><img src="${e(im.thumb_url)}" alt="${e(im.caption)}" loading="lazy"></button>`).join('')}
            </div>
          </div>` : ''}
      </section>`;
  }

  function renderMatrixTab() {
    const m = daMatrix;
    const months = Array.from({ length: 12 }, (_, i) => i + 1);
    const hasType = t => daMatrixFilters.evidence_types.includes(t);
    return `
      ${daMatrixFilters.include_demo ? '<div class="mr-warn-box"><strong>演示视图已开启：</strong>当前日历叠加了演示记录（标有「演示」徽章），正式业务决策请关闭演示视图。</div>' : ''}
      <form class="da-filter-bar" id="da-matrix-form">
        <label>地区
          <select name="region">
            ${(m.region_options || ['all', '郑州']).map(r => `<option value="${e(r)}" ${daMatrixFilters.region === r ? 'selected' : ''}>${r === 'all' ? '河南 · 全部资料' : e(r)}</option>`).join('')}
          </select>
        </label>
        <label>资料年份
          <select name="year">
            ${[2026, 2025, 2027].map(y => `<option value="${y}" ${Number(daMatrixFilters.year) === y ? 'selected' : ''}>${y} 年</option>`).join('')}
          </select>
        </label>
        <label>作物
          <select name="crop">
            <option value="">全部作物</option>
            <option value="wheat" ${daMatrixFilters.crop === 'wheat' ? 'selected' : ''}>小麦</option>
            <option value="corn" ${daMatrixFilters.crop === 'corn' ? 'selected' : ''}>玉米</option>
            <option value="soybean" ${daMatrixFilters.crop === 'soybean' ? 'selected' : ''}>大豆</option>
          </select>
        </label>
        <div class="da-check-group" role="group" aria-label="证据类型筛选">
          <label class="da-check-label"><input type="checkbox" name="ev_type" value="official_forecast" ${hasType('official_forecast') ? 'checked' : ''}> 官方历史预报</label>
          <label class="da-check-label"><input type="checkbox" name="ev_type" value="official_survey" ${hasType('official_survey') ? 'checked' : ''}> 官方田间调查</label>
          <label class="da-check-label"><input type="checkbox" name="ev_type" value="local_verified_case" ${hasType('local_verified_case') ? 'checked' : ''}> 本地人工核验</label>
          <label class="da-check-label"><input type="checkbox" name="include_demo" value="1" ${daMatrixFilters.include_demo ? 'checked' : ''}> 叠加演示视图</label>
        </div>
        <button type="submit" class="btn primary">更新矩阵</button>
      </form>

      <div class="da-legend">
        <strong>图例：</strong>
        <span class="da-pill da-pill-forecast">预报（虚线 · 覆盖时段，发布日单列）</span>
        <span class="da-pill da-pill-detected">调查发现</span>
        <span class="da-pill da-pill-not-detected">未发现（调查点暂未见，非零风险）</span>
        <span class="da-pill da-pill-local">本地人工核验</span>
        <span>空白格 <code>—</code> = 暂无已核实资料</span>
        <span class="mr-chip info">年度唯一事件数（按事件 ID 去重）：${m.annual_unique_event_count}</span>
      </div>

      <div class="da-matrix-scroll" role="region" aria-label="1至12月病害监测日历矩阵">
        <table class="da-matrix">
          <thead>
            <tr>
              <th class="da-sticky-col">作物 / 病害（年度唯一事件）</th>
              ${months.map(mo => `<th>${mo}月</th>`).join('')}
            </tr>
          </thead>
          <tbody>
            ${(m.rows || []).map(r => `
              <tr>
                <th class="da-sticky-col" scope="row">
                  <div><strong>${e(r.raw_label)}</strong> <span class="small muted">(${r.annual_unique_event_count})</span></div>
                  <div class="small muted">${e(r.crop_name)}</div>
                </th>
                ${months.map(mo => {
                  const cell = r.cells[String(mo)];
                  const sel = daSelectedCell.disease_id === r.disease_id && daSelectedCell.month === mo;
                  return `<td><button type="button" class="da-cell-btn ${sel ? 'selected' : ''}" data-da="select-cell" data-did="${e(r.disease_id)}" data-month="${mo}" aria-label="${e(r.crop_name)} ${e(r.raw_label)} ${mo}月，${cell?.count || 0}条记录">${renderCellContent(cell)}</button></td>`;
                }).join('')}
              </tr>`).join('')}
          </tbody>
        </table>
      </div>

      ${renderSelectedCellDetail()}

      <details class="mr-pipeline-box">
        <summary>
          <span>当前筛选下的月度证据与资料库原文 ${m.official_references.length} 篇（点击展开）</span>
          <span class="mr-chip ok">逐条核对原文 · 玉米南方锈病与防控指导单列不混入</span>
        </summary>
        <div class="mr-table-wrap top-space">
          <table class="mr-table">
            <thead><tr><th>月份</th><th>检索机构/原文</th><th>已核实事件</th><th>状态</th><th>核查结论与缺口说明</th></tr></thead>
            <tbody>
              ${(m.monthly_audit_log || []).map(a => `<tr><td>${a.month}月</td><td>${e(a.agencies_checked)}</td><td>${a.verified_events}</td><td><span class="mr-chip ${a.verified_events ? 'ok' : 'warn'}">${e(a.status)}</span></td><td>${e(a.note)}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
        <div class="mr-table-wrap top-space">
          <table class="mr-table">
            <thead><tr><th>原文标题与链接</th><th>发布日期</th><th>核对状态</th><th>审校说明</th></tr></thead>
            <tbody>
              ${(m.official_references || []).map(r => `<tr><td><a href="${e(r.url)}" target="_blank" rel="noopener noreferrer">${e(r.title)} ↗</a><br><span class="small muted">${e(r.publisher)}</span></td><td>${e(r.published_at || '—')}</td><td>${e(r.review_status)}</td><td>${e(r.reviewer_note)}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
      </details>`;
  }

  async function renderCompareTab() {
    const allItems = [...(daAtlas.diseases || []), ...(daAtlas.healthy_controls || [])];
    const [aId, bId] = daComparePair;
    let cmp = null;
    try {
      cmp = await api(`/api/diseases/compare?a=${encodeURIComponent(aId)}&b=${encodeURIComponent(bId)}`);
    } catch (_) {
      cmp = null;
    }
    const opts = sel => allItems.map(x => `<option value="${e(x.disease_id)}" ${x.disease_id === sel ? 'selected' : ''}>${e(x.crop_name)} / ${e(x.raw_label)} (${e(x.canonical_name)})</option>`).join('');
    const gripSvg = window.fgDrag?.GRIP_SVG || '';
    const renderPhotoBlock = (side, slotSide) => {
      const imgs = side.images || [];
      return `<section class="mr-section da-compare-slot" data-compare-slot="${slotSide}" data-compare-disease="${e(side.disease_id)}" data-compare-label="${e(side.crop_name)} / ${e(side.raw_label)}">
        <div class="da-compare-slot-head">
          <span class="da-compare-slot-tag">${slotSide === 'left' ? '左侧槽位 A' : '右侧槽位 B'}</span>
          <button type="button" class="fg-drag-handle" data-compare-handle aria-label="拖动${slotSide === 'left' ? '左侧' : '右侧'}卡片到另一侧互换" title="拖到另一侧卡片即可互换">${gripSvg}</button>
        </div>
        <h3>${e(side.crop_name)} / ${e(side.raw_label)}</h3>
        <p class="small muted">${e(side.canonical_name)} · ${e(side.pathogen_type)}</p>
        ${imgs.length
          ? `<div class="da-card-media top-space"><img src="${e(imgs[0].image_url)}" alt="${e(imgs[0].alt_text)}"><span class="da-photo-badge">${imgs[0].pathology_review_status === "candidate_reference_only" ? "仅供鉴别 · " : ""}${e(imgs[0].body_part)} · ${e(imgs[0].license)}</span></div><p class="small muted top-space">出处：${e(imgs[0].source_title)} · 作者：${e(imgs[0].author_or_org)}</p>`
          : `<div class="da-card-media top-space"><div class="da-missing-photo"><strong>待补实拍图</strong><small>暂无合规实拍图</small></div></div>`}
      </section>`;
    };

    const quickTrayItems = allItems.slice(0, 12);

    return `
      <div id="da-compare-workspace">
      <form class="da-filter-bar" id="da-compare-form">
        <label>左侧病害<select name="a">${opts(aId)}</select></label>
        <label>右侧病害<select name="b">${opts(bId)}</select></label>
        <button type="submit" class="btn primary">刷新对比</button>
        <button type="button" class="btn" data-da="swap-compare">左右互换</button>
      </form>
      ${quickTrayItems.length ? `
      <div class="da-drag-tray top-space" aria-label="快速拖拽病害到对比槽位">
        <span class="da-drag-tray-label">拖入左/右槽位对比：</span>
        <div class="da-drag-chips">
          ${quickTrayItems.map(x => `<button type="button" class="da-drag-chip ${x.disease_id === aId || x.disease_id === bId ? 'is-active' : ''}" data-drag-disease="${e(x.disease_id)}" data-drag-label="${e(x.crop_name)} · ${e(x.raw_label)}" title="拖拽此标签到下方左侧或右侧卡片即可替换">${e(x.crop_name)} · ${e(x.raw_label)}</button>`).join('')}
        </div>
      </div>` : ''}
      ${cmp ? `
      <div class="da-compare-grid top-space">
        ${renderPhotoBlock(cmp.left, 'left')}
        ${renderPhotoBlock(cmp.right, 'right')}
      </div>
      <section class="mr-section top-space">
        <h3>病斑形态、部位与鉴别要点逐项对照</h3>
        <div class="mr-table-wrap">
          <table class="mr-table">
            <thead><tr><th>对照维度</th><th>${e(cmp.left.crop_name)} / ${e(cmp.left.raw_label)}</th><th>${e(cmp.right.crop_name)} / ${e(cmp.right.raw_label)}</th></tr></thead>
            <tbody>
              ${(cmp.comparison_fields || []).map(f => `<tr><th>${e(f.label)}</th><td>${e(f.left)}</td><td>${e(f.right)}</td></tr>`).join('')}
            </tbody>
          </table>
        </div>
      </section>` : '<div class="mr-warn-box">请选择两种病害进行并排对比。</div>'}
      </div>`;
  }

  async function openDiseaseDetail(diseaseId) {
    const d = await api(`/api/diseases/${encodeURIComponent(diseaseId)}`);
    daActiveDetail = d;
    daDetailPart = '全部';
    daDetailImgIdx = 0;
    renderDiseaseDetailDialog();
  }

  function renderDiseaseDetailDialog() {
    const d = daActiveDetail;
    if (!d) return;
    const allImgs = d.images || [];
    const parts = ['全部', ...new Set(allImgs.map(im => im.body_part))];
    const filtered = daDetailPart === '全部' ? allImgs : allImgs.filter(im => im.body_part === daDetailPart);
    const curImg = filtered[Math.min(daDetailImgIdx, Math.max(0, filtered.length - 1))] || null;

    openDialog(dialogHead(`${d.crop_name} / ${d.raw_label} · ${d.canonical_name}`) + `
      <div class="dialog-body">
        <div class="mr-chip-row bottom-space">
          <span class="mr-chip">${e(d.pathogen_type)}</span>
          <span class="mr-chip ${d.pathogen_status.includes('待核实') ? 'warn' : 'ok'}">病原状态：${e(d.pathogen_status)}</span>
          <span class="mr-chip">${e(d.mapping_status)}</span>
          <span class="mr-chip info">模型支持：${e((d.supported_models || []).join(' / ') || '无')}</span>
          <button type="button" class="btn" data-da="detail-to-compare" data-did="${e(d.disease_id)}">以此病害对比</button>
        </div>

        <div class="da-compare-grid">
          <section class="mr-section">
            <h3>实拍图与部位切换（${allImgs.length} 张已核验可分发）</h3>
            ${allImgs.length ? `
              <div class="mr-chip-row bottom-space">
                ${parts.map(pt => `<button type="button" class="btn ${daDetailPart === pt ? 'primary' : ''}" data-da="detail-part" data-part="${e(pt)}">${e(pt)}</button>`).join('')}
              </div>
              ${curImg ? `
              <div class="da-gallery-main" data-da="open-lightbox" title="点击放大查看大图">
                <img src="${e(curImg.image_url)}" alt="${e(curImg.alt_text || curImg.caption)}">
              </div>
              <p class="small top-space"><strong>图注（${e(curImg.body_part)}）：</strong>${e(curImg.caption)}</p>
              <p class="small muted">作者/机构：${e(curImg.author_or_org)} · 授权：${curImg.license_url ? `<a href="${e(curImg.license_url)}" target="_blank" rel="noopener noreferrer">${e(curImg.license)} ↗</a>` : e(curImg.license)}（授权核验：已核验可分发 / 植保复核：${curImg.pathology_review_status === "candidate_reference_only" ? "仅作鉴别参考，原标签待确认" : "待植保专家复核"}）</p>
              <p class="small muted">出处：<a href="${e(curImg.source_url)}" target="_blank" rel="noopener noreferrer">${e(curImg.source_title)} ↗</a></p>` : ''}
              <div class="da-gallery-thumbs">
                ${filtered.map((im, idx) => `<button type="button" class="da-thumb-btn ${idx === daDetailImgIdx ? 'active' : ''}" data-da="detail-img" data-idx="${idx}" aria-label="切换至第 ${idx + 1} 张图"><img src="${e(im.thumb_url)}" alt="${e(im.caption)}"></button>`).join('')}
              </div>` : `<div class="da-missing-photo"><strong>待补实拍图</strong><small>当前类别尚无合规可分发图片，已登记入缺口清单。</small></div>`}
          </section>

          <section class="mr-section">
            <h3>症状、发生条件与鉴别要点</h3>
            <p class="small"><strong>受害部位：</strong>${e(d.affected_parts)}</p>
            <ul class="top-space">${(d.symptoms || []).map(s => `<li class="small">${e(s)}</li>`).join('')}</ul>
            <p class="small top-space"><strong>发生条件：</strong>${e(d.occurrence_conditions)}</p>
            <p class="small top-space"><strong>易混淆点：</strong>${e(d.lookalikes)}</p>
            <p class="small top-space"><strong>补拍建议：</strong>${e(d.capture_tip)}</p>
            <p class="small top-space"><strong>权威防控参考：</strong>${e(d.authority_control_ref)}</p>
            <p class="small muted top-space"><strong>标签映射说明：</strong>${e(d.mapping_note)}</p>
          </section>
        </div>

        <section class="mr-section top-space">
          <h3>地区时间证据（与一般症状/用户线索严格分离）</h3>
          ${(d.time_events || []).length ? (d.time_events || []).map(ev => `
            <div class="da-event-card ${ev.event_type === 'official_forecast' ? 'is-forecast' : ''} top-space">
              <strong>${e(ev.region_scope)} · ${ev.year}年 · ${e(ev.original_time_expr)}</strong>
              <p>${e(ev.summary)}</p>
              <span class="small muted">出处：${ev.ref_url ? `<a href="${e(ev.ref_url)}" target="_blank" rel="noopener noreferrer">${e(ev.ref_title)} ↗</a>` : e(ev.ref_title || '—')} · 发布 ${e(ev.published_at || '—')}</span>
            </div>`).join('') : `<p class="small muted">暂无已核实原文的河南地区时间记录（${e(d.henan_time_summary || '待补充资料')}）。</p>`}
          ${(d.symptom_sources || []).length ? `<p class="small muted top-space"><strong>一般症状参考来源（不外推河南月份）：</strong>${d.symptom_sources.map(s => `<a href="${e(s.url)}" target="_blank" rel="noopener noreferrer">${e(s.title)} (${e(s.publisher)}) ↗</a>`).join(' · ')}</p>` : ''}
        </section>
      </div>`);
  }

  function openLightbox(img) {
    if (!img) return;
    const old = document.getElementById('da-lightbox');
    if (old) old.remove();
    const box = document.createElement('div');
    box.id = 'da-lightbox';
    box.className = 'da-lightbox';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML = `
      <img src="${e(img.image_url)}" alt="${e(img.alt_text || img.caption)}">
      <div class="da-lightbox-meta">
        <div><strong>${e(img.caption)}</strong>（${e(img.body_part)}）</div>
        <div>作者/机构：${e(img.author_or_org)} · 授权：${e(img.license)} · 出处：${e(img.source_title)}</div>
      </div>
      <button type="button" class="btn primary" id="da-lightbox-close">关闭放大图 (Esc)</button>`;
    document.body.appendChild(box);
  }

  window.calendarPage = async () => {
    const qsAtlas = new URLSearchParams({ crop: daFilters.crop || '', q: daFilters.q || '', include_healthy: '1' });
    const qsMatrix = new URLSearchParams({
      year: String(daMatrixFilters.year),
      region: daMatrixFilters.region,
      crop: daMatrixFilters.crop || '',
      evidence_types: daMatrixFilters.evidence_types.join(','),
      include_demo: daMatrixFilters.include_demo ? '1' : '0',
    });
    [daAtlas, daMatrix] = await Promise.all([
      api('/api/diseases/atlas?' + qsAtlas),
      api('/api/diseases/calendar/matrix?' + qsMatrix),
    ]);
    let tabBody = '';
    if (daTab === 'atlas') tabBody = renderAtlasTab();
    else if (daTab === 'matrix') tabBody = renderMatrixTab();
    else tabBody = await renderCompareTab();

    // Auto-open deep-linked disease detail if navigated from Analytics or Agent
    setTimeout(() => {
      if (window._fgPendingDiseaseDetail) {
        const did = window._fgPendingDiseaseDetail;
        window._fgPendingDiseaseDetail = null;
        openDiseaseDetail(did).catch(err => toast(err.message, true));
      }
    }, 60);

    return heading(
      '作物病害图鉴与全年监测日历',
      '17 类病害 + 3 类健康对照实拍档案、双病害并排对比与 1—12 月可追溯历史监测矩阵。'
    ) + `
    <div class="da-page">
      ${renderReturnBar()}
      <div class="da-tabs" role="tablist" aria-label="病害档案视图切换">
        <button type="button" role="tab" class="da-tab ${daTab === 'atlas' ? 'active' : ''}" aria-selected="${daTab === 'atlas'}" data-da="tab" data-tab="atlas">病害图鉴</button>
        <button type="button" role="tab" class="da-tab ${daTab === 'matrix' ? 'active' : ''}" aria-selected="${daTab === 'matrix'}" data-da="tab" data-tab="matrix">全年日历（1–12月矩阵）</button>
        <button type="button" role="tab" class="da-tab ${daTab === 'compare' ? 'active' : ''}" aria-selected="${daTab === 'compare'}" data-da="tab" data-tab="compare">病害对比</button>
      </div>
      ${tabBody}
    </div>`;
  };

  // Bind Phase 2 drag-to-swap & quick-pick compare chips right after calendarPage mounts
  window.drawCalendar = () => {
    const compareWs = document.getElementById('da-compare-workspace');
    if (compareWs && window.fgDrag?.bindCompareSlots) {
      window.fgDrag.bindCompareSlots(compareWs, {
        onSwap: async () => {
          daComparePair = [daComparePair[1], daComparePair[0]];
          await render();
        },
        onAssign: async (side, diseaseId) => {
          if (side === 'left') {
            daComparePair = [diseaseId, daComparePair[1] === diseaseId ? daComparePair[0] : daComparePair[1]];
          } else {
            daComparePair = [daComparePair[0] === diseaseId ? daComparePair[1] : daComparePair[0], diseaseId];
          }
          await render();
        },
      });
    }
  };

  document.addEventListener('submit', async ev => {
    if (ev.target.id === 'da-atlas-form') {
      ev.preventDefault();
      const fd = formObject(ev.target);
      daFilters = { crop: fd.crop || '', q: fd.q || '' };
      await render();
    } else if (ev.target.id === 'da-matrix-form') {
      ev.preventDefault();
      const form = ev.target;
      const types = [...form.querySelectorAll('input[name="ev_type"]:checked')].map(i => i.value);
      daMatrixFilters = {
        year: Number(form.elements.year.value || 2026),
        region: form.elements.region.value || 'all',
        crop: form.elements.crop.value || '',
        evidence_types: types.length ? types : ['official_forecast', 'official_survey', 'local_verified_case'],
        include_demo: !!form.elements.include_demo?.checked,
      };
      await render();
    } else if (ev.target.id === 'da-compare-form') {
      ev.preventDefault();
      daComparePair = [ev.target.elements.a.value, ev.target.elements.b.value];
      await render();
    }
  });

  document.addEventListener('click', async ev => {
    if (ev.target.id === 'da-lightbox-close' || ev.target.id === 'da-lightbox') {
      document.getElementById('da-lightbox')?.remove();
      return;
    }
    const btn = ev.target.closest('[data-da]');
    if (!btn) return;
    const act = btn.dataset.da;
    try {
      if (act === 'tab') {
        daTab = btn.dataset.tab;
        await render();
      } else if (act === 'reset-atlas') {
        daFilters = { crop: '', q: '' };
        await render();
      } else if (act === 'open-detail') {
        await openDiseaseDetail(btn.dataset.did);
      } else if (act === 'add-compare' || act === 'detail-to-compare') {
        const did = btn.dataset.did;
        if (dialog.open) dialog.close();
        daComparePair = [did, daComparePair[0] === did ? daComparePair[1] : daComparePair[0]];
        daTab = 'compare';
        await render();
      } else if (act === 'swap-compare') {
        daComparePair = [daComparePair[1], daComparePair[0]];
        await render();
      } else if (act === 'select-cell') {
        daSelectedCell = { disease_id: btn.dataset.did, month: Number(btn.dataset.month) };
        document.querySelectorAll('.da-cell-btn.selected').forEach(x => x.classList.remove('selected'));
        btn.classList.add('selected');
        const detailBox = document.getElementById('da-cell-detail');
        if (detailBox) detailBox.outerHTML = renderSelectedCellDetail();
      } else if (act === 'detail-part') {
        daDetailPart = btn.dataset.part;
        daDetailImgIdx = 0;
        renderDiseaseDetailDialog();
      } else if (act === 'detail-img') {
        daDetailImgIdx = Number(btn.dataset.idx);
        renderDiseaseDetailDialog();
      } else if (act === 'open-lightbox' && daActiveDetail) {
        const imgs = daDetailPart === '全部'
          ? (daActiveDetail.images || [])
          : (daActiveDetail.images || []).filter(i => i.body_part === daDetailPart);
        openLightbox(imgs[daDetailImgIdx] || imgs[0]);
      } else if (act === 'return-prev') {
        const ctx = window.fgReturnContext;
        window.fgReturnContext = null;
        if (ctx?.restore) ctx.restore();
        location.hash = ctx?.page || 'analytics';
        await render();
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && document.getElementById('da-lightbox')) {
      ev.preventDefault();
      document.getElementById('da-lightbox')?.remove();
    }
  });

  window.openDiseaseAtlasDetail = (diseaseId, returnContext = null) => {
    if (returnContext) window.fgReturnContext = returnContext;
    window._fgPendingDiseaseDetail = diseaseId;
    daTab = 'atlas';
    if (location.hash === '#calendar') render();
    else location.hash = 'calendar';
  };

  window.openDiseaseAtlasCompare = (diseaseId, returnContext = null) => {
    if (returnContext) window.fgReturnContext = returnContext;
    daComparePair = [diseaseId, diseaseId === 'wheat:条锈病' ? 'wheat:叶锈病' : 'wheat:条锈病'];
    daTab = 'compare';
    if (location.hash === '#calendar') render();
    else location.hash = 'calendar';
  };
})();
