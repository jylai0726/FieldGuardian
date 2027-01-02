/* M1/M2/G2 Model Registry Center: 2x2 Cards, 5-Tab Archive Drawer & Version Compare */
'use strict';

(() => {
  let mrModels = [];
  let mrPipeline = {};
  let mrDrawerDetail = null;
  let mrActiveTab = 'overview';
  let mrCharts = [];
  let mrLastFocus = null;
  let mrSavedScrollY = 0;

  const e = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  const pct = v => (v != null && Number.isFinite(Number(v))) ? `${(Number(v) * 100).toFixed(2)}%` : '—';
  const num = v => (v != null && Number.isFinite(Number(v))) ? Number(v).toLocaleString() : '待核实';
  const taskLabel = t => ({ classify: '图像分类', detect: '目标检测', segment: '实例分割' }[t] || t || '未知');
  const targetLabel = t => ({ disease: '病害监测', pest: '虫害监测', weed: '杂草监测' }[t] || t || '监测');

  function disposeMrCharts() {
    mrCharts.forEach(c => { try { c.dispose(); } catch (_) { /* noop */ } });
    mrCharts = [];
  }

  function chartPalette() {
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    return isLight
      ? { text: '#11181c', sub: '#475569', grid: '#dce5df', axis: '#94a3b8', bg: '#ffffff', heat: ['#f1f5f9', '#bbf7d0', '#16a34a', '#14532d'] }
      : { text: '#f1f5f3', sub: '#9aa5b1', grid: 'rgba(255,255,255,0.08)', axis: 'rgba(255,255,255,0.2)', bg: '#11161b', heat: ['#141a20', '#166534', '#10b981', '#6ee7b7'] };
  }

  function renderCardHtml(m) {
    const arc = m.archive_summary || {};
    const crops = Array.isArray(m.applicable_crops) ? m.applicable_crops : [];
    const labels = m.labels_json && typeof m.labels_json === 'object' ? Object.values(m.labels_json) : [];
    const isDetect = m.task_type === 'detect';
    const accentClass = `mr-accent-${m.accent_theme || 'plugin-neutral'}`;
    const sizeText = m.image_size ? `${m.image_size}×${m.image_size}` : '待核实';
    const classCount = labels.length || 0;

    let keyMetricsHtml = '';
    if (isDetect) {
      const ep = arc.epochs_logged != null ? `${arc.epochs_logged} 轮` : '待核实';
      keyMetricsHtml = `
        <div class="mr-metric-box">
          <strong>${e(sizeText)} · ${e(ep)}</strong>
          <span>输入尺寸与训练轮次</span>
        </div>
        <div class="mr-metric-box">
          <strong>${e(arc.independent_eval_status || '暂无独立评测')}</strong>
          <span>独立人工框评测状态</span>
        </div>`;
    } else {
      keyMetricsHtml = `
        <div class="mr-metric-box">
          <strong>${arc.test_top1 != null ? pct(arc.test_top1) : '待核实'}</strong>
          <span>独立测试 Top-1${arc.test_macro_f1 != null ? ` · Macro F1 ${pct(arc.test_macro_f1)}` : ''}</span>
        </div>
        <div class="mr-metric-box">
          <strong>${arc.train_images != null ? `${num(arc.train_images)} 张` : '待核实'}</strong>
          <span>训练集规模${arc.test_images != null ? ` · 独立测试 ${num(arc.test_images)} 张` : ''}</span>
        </div>`;
    }

    const displayVersion = arc.archive_version || m.version;
    const provenanceItems = [
      ['数据类型', arc.data_type || '待核实'],
      ['采集时间', arc.data_captured_at || arc.data_captured_status || '暂无记录'],
      ['采集地点', arc.data_location || arc.data_location_status || '暂无记录'],
      ['样本规模', arc.dataset_total_count != null ? `${num(arc.dataset_total_count)} 张` : '待核实'],
    ];
    const shortLinkLabel = arc.linked ? 'ONNX 权重已核验' : '资料待关联';
    return `
      <article class="v2-card mr-card ${accentClass}" data-mr-card="${e(m.model_id)}" tabindex="0" aria-label="${e(m.name)}，点击查看模型档案">
        <div class="mr-card-top">
          <div class="mr-card-head">
            <div>
              <div class="mr-card-kicker">
                <span>${e(taskLabel(m.task_type))} · ${e(crops.map(cropName).join('、') || '通用作物')}</span>
                <code class="mr-kicker-ver">${e(displayVersion)}</code>
              </div>
              <h3 class="mr-card-title">${e(m.name)}</h3>
            </div>
            <span class="mr-status-tag ${m.enabled ? 'mr-status-on' : 'mr-status-off'}">${m.enabled ? '已启用' : '已停用'}</span>
          </div>

          <div class="mr-chip-row top-space">
            <span class="mr-chip">${e(sizeText)} · ${classCount} 类</span>
            ${arc.is_weakly_supervised ? '<span class="mr-chip warn">弱监督原型</span>' : `<span class="mr-chip">${e(targetLabel(m.target_type))}</span>`}
            <span class="mr-chip ${arc.linked ? 'ok' : 'warn'}" title="${e(arc.link_label || '版本资料待关联')}">${e(shortLinkLabel)}</span>
          </div>
        </div>

        <div class="mr-metrics-pair">${keyMetricsHtml}</div>

        <div class="mr-provenance-strip" aria-label="训练数据溯源摘要">
          ${provenanceItems.map(([label, value]) => `<div class="mr-provenance-item"><span>${e(label)}</span><strong title="${e(value)}">${e(value)}</strong></div>`).join('')}
        </div>

        <div>
          <p class="mr-card-meta">运行时：<code>${e(m.runtime)}</code> · 标签：${e(labels.slice(0, 6).join('、'))}${labels.length > 6 ? ` 等 ${labels.length} 类` : ''}</p>
          <div class="mr-card-actions" data-mr-stop>
            <button type="button" class="btn" data-mr="open-drawer" data-model="${e(m.model_id)}">查看档案</button>
            <button type="button" class="btn" data-v2="toggle-model" data-model="${e(m.model_id)}" data-enabled="${!m.enabled}">${m.enabled ? '停用模型' : '启用模型'}</button>
            ${m.enabled ? `<button type="button" class="btn" data-v2="test-model" data-model="${e(m.model_id)}" data-name="${e(m.name)}">传图试跑</button>` : ''}
            ${!m.is_builtin ? `<button type="button" class="btn danger" data-v2="delete-model" data-model="${e(m.model_id)}" data-hold-confirm="800" data-hold-hint="高危操作：请长按 0.8 秒卸载模型插件">卸载插件<span class="fg-hold-badge">长按</span></button>` : ''}
          </div>
        </div>
      </article>`;
  }

  window.registryPage = async () => {
    const [models, pipeline] = await Promise.all([
      api('/api/registry/models'),
      api('/api/registry/pipeline').catch(() => ({})),
    ]);
    mrModels = Array.isArray(models) ? models : [];
    mrPipeline = pipeline || {};
    const classifyCount = mrModels.filter(m => m.task_type === 'classify').length;
    const detectCount = mrModels.filter(m => m.task_type === 'detect').length;
    const segCount = mrModels.filter(m => m.task_type === 'segment').length;
    const enabledCount = mrModels.filter(m => m.enabled).length;

    const router = mrPipeline.router || {};
    const cascade = mrPipeline.cascade || {};
    const totals = mrPipeline.classifier_dataset_totals || {};

    const html = heading(
      '模型注册中心',
      `查看已接入模型的数据来源、划分规模与评测边界，支持热插拔与版本对比 · <span class="mr-batch-chip">发布批次 <code>${e(mrPipeline.release_batch || 'v2')}</code></span>`,
      `<button type="button" class="btn" data-mr="open-compare">版本对比</button><button type="button" class="btn" data-v2="scan-registry">扫描插件目录</button><button type="button" class="btn primary" data-v2="open-register-model">+ 上传/注册插件</button>`
    ) + `
    <div class="mr-page">
      <div class="mr-summary-bar is-three-col" aria-label="模型注册统计">
        <div class="mr-stat-pill"><small>已注册模型总数</small><strong>${mrModels.length}</strong></div>
        <div class="mr-stat-pill"><small>当前启用模型</small><strong>${enabledCount} / ${mrModels.length}</strong></div>
        <div class="mr-stat-pill"><small>任务类型分布</small><strong>分类 ${classifyCount} · 检测 ${detectCount}${segCount ? ` · 分割 ${segCount}` : ''}</strong></div>
      </div>

      <div class="mr-grid" id="mr-cards-grid">
        ${mrModels.map(renderCardHtml).join('')}
      </div>

      <details class="mr-pipeline-box">
        <summary>
          <span>推理流程、作物路由器与数据集口径说明（点击展开）</span>
          <span class="mr-chip info">级联 Top-1 ${cascade.top1 ? pct(cascade.top1) : '—'} · 不计入单模型卡</span>
        </summary>
        <div class="mr-pipeline-grid">
          <div class="mr-pipeline-item">
            <h4>1. 作物路由器（入口路由）</h4>
            <p>版本 <code>${e(router.version || 'router-yolov8n-cls-v2-img224')}</code>，输入 ${router.image_size || 224}×${router.image_size || 224}，独立测试 Top-1 <strong>${router.test_top1 ? pct(router.test_top1) : '—'}</strong>（${num(router.test_samples)} 张）。${e(router.note || '')}</p>
          </div>
          <div class="mr-pipeline-item">
            <h4>2. 完整级联链路评估</h4>
            <p>自动路由 → 作物病害分类器，独立测试 ${num(cascade.samples)} 张，端到端 Top-1 <strong>${cascade.top1 ? pct(cascade.top1) : '—'}</strong>，Macro F1 <strong>${cascade.macro_f1 ? pct(cascade.macro_f1) : '—'}</strong>。来源：<code>${e(cascade.source_ref || 'models/release/pipeline.json')}</code>。</p>
          </div>
          <div class="mr-pipeline-item">
            <h4>3. 数据集总量与去重边界</h4>
            <p>三分类器合计训练 <strong>${num(totals.train)}</strong> / 验证 <strong>${num(totals.val)}</strong> / 独立测试 <strong>${num(totals.test)}</strong> / 演示 <strong>${num(totals.demo)}</strong>（共 <strong>${num(totals.total)}</strong> 张）。去重前原始文件 ${num(totals.raw_before_dedup)} 张；精简包预览索引 ${num(totals.delivered_preview_index)} 张不可作训练总量。</p>
          </div>
        </div>
      </details>
    </div>`;

    // Check URL query/hash for deep-linked model drawer (e.g. from Agent G1)
    setTimeout(() => {
      const targetModel = window._fgPendingModelDrawer;
      if (targetModel && mrModels.some(m => m.model_id === targetModel)) {
        window._fgPendingModelDrawer = null;
        openModelDrawer(targetModel);
      }
    }, 60);

    return html;
  };

  function closeDrawer() {
    disposeMrCharts();
    const bd = document.getElementById('mr-drawer-backdrop');
    document.body.classList.remove('mr-drawer-open');
    const restoreFocus = () => {
      window.scrollTo(0, mrSavedScrollY);
      if (mrLastFocus && typeof mrLastFocus.focus === 'function') {
        try { mrLastFocus.focus(); } catch (_) { /* noop */ }
      }
      mrLastFocus = null;
    };
    if (bd) {
      if (window.fgMotion && !window.fgMotion.prefersReducedMotion()) {
        bd.classList.remove('is-open');
        bd.classList.add('is-closing');
        setTimeout(() => {
          if (bd.isConnected) bd.remove();
          restoreFocus();
        }, 185);
        return;
      }
      bd.remove();
    }
    restoreFocus();
  }

  async function openModelDrawer(modelId, version = '', triggerEl = null) {
    if (!document.getElementById('mr-drawer-backdrop')) {
      mrLastFocus = triggerEl || document.activeElement;
      mrSavedScrollY = window.scrollY || 0;
    }
    const qs = version ? `?version=${encodeURIComponent(version)}` : '';
    const detail = await api(`/api/registry/models/${encodeURIComponent(modelId)}/archive${qs}`);
    mrDrawerDetail = detail;
    mrActiveTab = 'overview';
    renderDrawerDom();
  }

  function renderDrawerDom() {
    disposeMrCharts();
    let bd = document.getElementById('mr-drawer-backdrop');
    const isFresh = !bd;
    if (!bd) {
      bd = document.createElement('div');
      bd.id = 'mr-drawer-backdrop';
      bd.className = 'mr-drawer-backdrop';
      document.body.appendChild(bd);
    }
    bd.classList.remove('is-closing');
    document.body.classList.add('mr-drawer-open');
    const d = mrDrawerDetail;
    const ov = d.overview || {};
    const versions = d.available_versions || [];
    const tabs = [
      ['overview', '模型概览'],
      ['data', '训练数据'],
      ['training', '训练过程'],
      ['evaluation', '性能评估'],
      ['examples', '推理示例'],
    ];

    bd.innerHTML = `
      <aside class="mr-drawer" role="dialog" aria-modal="true" aria-labelledby="mr-drawer-title" tabindex="-1">
        <div class="mr-drawer-head">
          <div>
            <h2 id="mr-drawer-title">${e(ov.display_name || d.model_id)}</h2>
            <div class="mr-drawer-sub">
              <span>ID：<code>${e(d.model_id)}</code></span>
              <span class="mr-chip ${d.linked ? 'ok' : 'warn'}">${e(d.link_label)}</span>
              ${ov.is_weakly_supervised ? '<span class="mr-chip warn">弱监督原型</span>' : ''}
              ${versions.length > 1 ? `<label>版本 <select id="mr-version-select">${versions.map(v => `<option value="${e(v.version)}" ${v.version === ov.version ? 'selected' : ''}>${e(v.version)}${v.is_current ? '（当前）' : '（历史）'}</option>`).join('')}</select></label>` : `<span>版本：<code>${e(ov.version)}</code></span>`}
            </div>
          </div>
          <button type="button" class="btn" id="mr-drawer-close" aria-label="关闭模型档案抽屉">关闭 (Esc)</button>
        </div>

        <div class="mr-drawer-tabs" role="tablist" aria-label="模型档案页签">
          ${tabs.map(([id, lbl]) => `<button type="button" role="tab" class="mr-tab-btn ${mrActiveTab === id ? 'active' : ''}" aria-selected="${mrActiveTab === id}" data-mr-tab="${id}">${lbl}</button>`).join('')}
        </div>

        <div class="mr-drawer-body" id="mr-drawer-body">${renderDrawerTabContent(d, mrActiveTab)}</div>
      </aside>`;

    const drawer = bd.querySelector('.mr-drawer');
    if (drawer) drawer.focus();
    requestAnimationFrame(() => {
      if (isFresh) bd.classList.add('is-open');
      else bd.classList.add('is-open');
      window.fgMotion?.syncAllTabLenses(bd);
    });
    mountDrawerCharts();
  }

  function renderDrawerTabContent(d, tab) {
    const ov = d.overview || {};
    if (tab === 'overview') {
      const conv = ov.onnx_conversion;
      return `
        <section class="mr-section">
          <h3>基础规格与推理流程</h3>
          <dl class="mr-kv-grid">
            <div class="mr-kv"><dt>模型版本 / 发布批次</dt><dd><code>${e(ov.version)}</code> · ${e(ov.release_batch || '—')}</dd></div>
            <div class="mr-kv"><dt>架构与运行时</dt><dd>${e(ov.architecture || '—')} · <code>${e(ov.runtime || '—')}</code></dd></div>
            <div class="mr-kv"><dt>适用作物与任务</dt><dd>${e((ov.crops || []).map(cropName).join('、') || '—')} · ${e(taskLabel(ov.task_type))}</dd></div>
            <div class="mr-kv"><dt>输入尺寸与类别数</dt><dd>${ov.image_size ? `${ov.image_size}×${ov.image_size}` : '待核实'} · ${ov.class_count || 0} 类</dd></div>
            <div class="mr-kv"><dt>权重格式与摘要 (ONNX/现行)</dt><dd><code>${e(ov.weights_format || '—')}</code><br><code>${e((ov.weights_sha256 || '未记录').slice(0, 32))}${ov.weights_sha256 ? '…' : ''}</code></dd></div>
            <div class="mr-kv"><dt>训练源权重摘要转换对应</dt><dd>${conv ? `<code>${e(conv.source_file)}</code> → <code>${e(conv.onnx_file)}</code><br>最大概率差 ${conv.max_prob_diff} · 提速 ${conv.speedup}×` : (ov.source_weights_sha256 ? `<code>${e(ov.source_weights_sha256.slice(0, 32))}…</code>` : '无需转换或暂无记录')}</dd></div>
          </dl>
          <p class="mr-card-meta top-space"><strong>推理流程说明：</strong>${e(ov.pipeline_note || '暂无说明')}</p>
        </section>
        <section class="mr-section">
          <h3>关键时间节点（严格区分发布、训练与数据采集）</h3>
          <dl class="mr-kv-grid">
            <div class="mr-kv"><dt>模型发布时间</dt><dd>${e(ov.released_at ? when(ov.released_at) : '暂无记录')}</dd></div>
            <div class="mr-kv"><dt>权重训练 / 导出时间</dt><dd>${e(ov.trained_at ? when(ov.trained_at) : '暂无记录')}${ov.training_seconds ? `（训练耗时 ${Number(ov.training_seconds).toFixed(1)} 秒）` : ''}</dd></div>
            <div class="mr-kv"><dt>原始数据采集时间</dt><dd><span class="mr-chip warn">${e(ov.data_captured_status || '暂无记录')}</span> ${e(ov.data_captured_at || '原始数据集未附带可核实拍摄日期')}</dd></div>
            <div class="mr-kv"><dt>原始数据采集地点</dt><dd><span class="mr-chip warn">${e(ov.data_location_status || '暂无记录')}</span> ${e(ov.data_location || '未核实实采地点；批次名称或演示情境不可替代实采依据')}</dd></div>
          </dl>
        </section>`;
    }

    if (tab === 'data') {
      const td = d.training_data;
      if (!td || !td.dataset) {
        return `<div class="mr-warn-box">暂无关联的训练数据档案（${e(d.link_label)}）。请导入对应版本档案后查看。</div>`;
      }
      const ds = td.dataset;
      const st = td.split_totals || {};
      const cls = td.class_breakdown || [];
      return `
        <section class="mr-section">
          <h3>数据集档案与核实状态</h3>
          <dl class="mr-kv-grid">
            <div class="mr-kv"><dt>数据集版本</dt><dd>${e(ds.name)} (<code>${e(ds.id)}</code>)</dd></div>
            <div class="mr-kv"><dt>整体核实状态</dt><dd><span class="mr-chip warn">${e(ds.verification_status)}</span></dd></div>
            <div class="mr-kv"><dt>图像类型</dt><dd>${e(ds.data_type)}</dd></div>
            <div class="mr-kv"><dt>标注类型</dt><dd>${e(ds.annotation_method)}</dd></div>
            <div class="mr-kv"><dt>采集时间范围与核实状态</dt><dd><span class="mr-chip warn">${e(ds.capture_time_status)}</span> ${e(ds.capture_start ? `${ds.capture_start} 至 ${ds.capture_end || ''}` : '无原始拍摄时间记录')}</dd></div>
            <div class="mr-kv"><dt>采集地点与核实状态</dt><dd><span class="mr-chip warn">${e(ds.location_status)}</span> ${e(ds.location_text || '无原始采集地点记录')}</dd></div>
          </dl>
          <p class="mr-card-meta top-space">${e(ds.evidence_note)}</p>
        </section>

        <section class="mr-section">
          <h3>数据来源与覆盖量明细</h3>
          <div class="mr-table-wrap">
            <table class="mr-table">
              <thead><tr><th>来源</th><th>类型</th><th>已知覆盖量</th><th>未知覆盖量</th><th>采集时间/地点</th><th>核实状态</th></tr></thead>
              <tbody>
                ${(ds.sources || []).map(s => `<tr><td>${e(s.source_name)}<br><span class="small muted">${e(s.license)}</span></td><td>${e(s.source_type)}</td><td>${num(s.known_coverage_count)}</td><td>${num(s.unknown_coverage_count)}</td><td>时间：${e(s.capture_time_status)}<br>地点：${e(s.location_status)}</td><td><span class="mr-chip warn">${e(s.verification_status)}</span></td></tr>`).join('')}
              </tbody>
            </table>
          </div>
        </section>

        <section class="mr-section">
          <h3>各划分样本量（合计与类别明细不重复累加）</h3>
          <div class="mr-summary-bar">
            <div class="mr-stat-pill"><small>训练集 (train)</small><strong>${num(st.train?.image_count)}</strong></div>
            <div class="mr-stat-pill"><small>验证集 (val)</small><strong>${num(st.val?.image_count)}</strong></div>
            <div class="mr-stat-pill"><small>独立测试 (test)</small><strong>${num(st.test?.image_count)}</strong></div>
            <div class="mr-stat-pill"><small>演示留存 (demo)</small><strong>${st.demo ? num(st.demo.image_count) : '—'}</strong></div>
          </div>
          ${cls.length ? `<div id="mr-chart-splits" class="mr-chart-box top-space" role="img" aria-label="各类别划分样本数条形图"></div><div id="mr-class-focus" class="mr-class-focus">提示：点击上方条形图中任意类别，查看该类别的训练/验证/测试/演示细分数量与可用样本说明。</div>` : '<p class="mr-card-meta top-space">当前模型暂无分明确类别计数记录（弱监督原型切分目录未随仓库分发，保持待核实）。</p>'}
        </section>`;
    }

    if (tab === 'training') {
      const hist = d.training_history || [];
      if (!hist.length) {
        return `<div class="mr-warn-box">暂无逐轮训练日志记录。本页面不插值补造缺失轮次。</div>`;
      }
      const last = hist[hist.length - 1];
      const isDet = ov.task_type === 'detect';
      return `
        <section class="mr-section">
          <h3>训练日志摘要（按实际记录绘制，不插值补造）</h3>
          <dl class="mr-kv-grid">
            <div class="mr-kv"><dt>实际记录轮次</dt><dd>${hist.length} 轮（Stage: <code>${e(last.stage)}</code>）</dd></div>
            <div class="mr-kv"><dt>累计耗时</dt><dd>${last.elapsed_seconds != null ? `${Number(last.elapsed_seconds).toFixed(1)} 秒` : '未记录'}</dd></div>
            <div class="mr-kv"><dt>两阶段微调配置</dt><dd>${ov.two_stage ? `Stage 1: ${ov.two_stage.stage1_epochs} 轮（冻结 ${ov.two_stage.stage1_freeze} 层）→ Stage 2: 最多 ${ov.two_stage.stage2_epochs} 轮（全量微调）` : '单阶段训练（12 轮弱监督原型）'}</dd></div>
            <div class="mr-kv"><dt>日志来源</dt><dd><code>${e(last.log_source || '—')}</code></dd></div>
          </dl>
        </section>
        <section class="mr-section">
          <h3>训练与验证损失曲线</h3>
          <div id="mr-chart-loss" class="mr-chart-box" role="img" aria-label="训练与验证损失曲线"></div>
        </section>
        <section class="mr-section">
          <h3>${isDet ? '伪标签验证集 Precision / Recall / mAP 与学习率' : '验证集 Top-1 准确率与学习率'}</h3>
          <div id="mr-chart-metric" class="mr-chart-box" role="img" aria-label="验证指标与学习率曲线"></div>
        </section>`;
    }

    if (tab === 'evaluation') {
      const evals = d.evaluations || [];
      const isDet = ov.task_type === 'detect';
      if (isDet) {
        const pseudo = evals.find(x => x.split_name === 'pseudo_val');
        const humanTest = evals.find(x => x.is_independent_human_test);
        return `
          <section class="mr-section">
            <h3>独立人工标注框测试集</h3>
            ${humanTest ? `<p>样本数：${num(humanTest.sample_count)} · mAP50 ${pct(humanTest.map50)}</p>` : `<div class="mr-warn-box"><strong>暂无独立评测</strong>：当前 <code>${e(d.model_id)}</code> 为弱监督伪标签原型，缺少人工标注边界框的独立测试集；分类准确率（Top-1 / Macro F1）不适用于目标检测模型。</div>`}
          </section>
          ${pseudo ? `
          <section class="mr-section">
            <h3>伪标签验证集指标（单列，不可当成人工独立测试）</h3>
            <p class="mr-card-meta">版本：<code>${e(ov.version)}</code> · 划分：<code>${e(pseudo.split_name)}</code> · 标注性质：<strong>${e(pseudo.annotation_nature)}</strong> · 来源：<code>${e(pseudo.source_ref)}</code></p>
            <div class="mr-summary-bar top-space">
              <div class="mr-stat-pill"><small>Precision (伪标签)</small><strong>${pct(pseudo.precision_score)}</strong></div>
              <div class="mr-stat-pill"><small>Recall (伪标签)</small><strong>${pct(pseudo.recall_score)}</strong></div>
              <div class="mr-stat-pill"><small>mAP50 (伪标签)</small><strong>${pct(pseudo.map50)}</strong></div>
              <div class="mr-stat-pill"><small>mAP50-95 (伪标签)</small><strong>${pct(pseudo.map50_95)}</strong></div>
            </div>
            <ul class="top-space">${(pseudo.limitations || []).map(l => `<li class="mr-card-meta">${e(l)}</li>`).join('')}</ul>
          </section>` : ''}`;
      }

      const testEv = evals.find(x => x.split_name === 'test') || evals[0];
      if (!testEv) {
        return `<div class="mr-warn-box">暂无性能评估记录（${e(d.link_label)}）。</div>`;
      }
      const valEv = evals.find(x => x.split_name === 'val');
      const cal = valEv?.calibration || testEv.calibration || {};
      return `
        <section class="mr-section">
          <h3>独立留出测试集成绩</h3>
          <p class="mr-card-meta">版本：<code>${e(ov.version)}</code> · 划分：<code>${e(testEv.split_name)}</code> · 标注性质：${e(testEv.annotation_nature)} · 来源：<code>${e(testEv.source_ref)}</code></p>
          <div class="mr-summary-bar top-space">
            <div class="mr-stat-pill"><small>独立测试规模</small><strong>${num(testEv.sample_count)} 张</strong></div>
            <div class="mr-stat-pill"><small>测试 Top-1</small><strong>${pct(testEv.top1)}</strong></div>
            <div class="mr-stat-pill"><small>测试 Macro F1</small><strong>${pct(testEv.macro_f1)}</strong></div>
            <div class="mr-stat-pill"><small>单图均耗 / 参考阈值</small><strong>${testEv.mean_inference_ms != null ? `${Number(testEv.mean_inference_ms).toFixed(1)} ms` : '—'} / ${testEv.operating_threshold != null ? pct(testEv.operating_threshold) : '—'}</strong></div>
          </div>
          ${cal.temperature ? `<p class="mr-card-meta top-space">验证集温度校准（T=${cal.temperature}）：ECE ${cal.ece_before} → ${cal.ece_after}，Brier ${cal.brier_before} → ${cal.brier_after}。</p>` : ''}
          <ul class="top-space">${(testEv.limitations || []).map(l => `<li class="mr-card-meta">${e(l)}</li>`).join('')}</ul>
        </section>

        <section class="mr-section">
          <h3>分类别精确率 / 召回率 / F1</h3>
          <div class="mr-table-wrap">
            <table class="mr-table">
              <thead><tr><th>类别</th><th>测试样本数</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
              <tbody>
                ${(testEv.per_class || []).map(r => `<tr><td>${e(r.label)}</td><td>${num(r.support)}</td><td>${pct(r.precision)}</td><td>${pct(r.recall)}</td><td><strong>${pct(r.f1)}</strong></td></tr>`).join('')}
              </tbody>
            </table>
          </div>
        </section>

        <section class="mr-section">
          <h3>独立测试混淆矩阵</h3>
          <div id="mr-chart-confusion" class="mr-chart-box tall" role="img" aria-label="独立测试混淆矩阵"></div>
        </section>`;
    }

    // examples tab
    const exs = d.inference_examples || [];
    if (!exs.length) {
      return `<div class="mr-warn-box">暂无已核验授权的推理示例样本。系统严禁使用未核实授权的训练图填充展示。</div>`;
    }
    return `
      <section class="mr-section">
        <h3>已核验开放授权样本 · 本地实际推理示例（共 ${exs.length} 例）</h3>
        <p class="mr-card-meta">所有示例图片均来自已核验授权（CC BY / CC BY-SA / Public Domain）的本地离线图鉴资源，经当前 ONNX 模型实际推理生成；仅展示当前模型实际支持的输出图层。</p>
        <div class="mr-examples-grid top-space">
          ${exs.map(ex => {
            const dets = ex.supports_bbox && Array.isArray(ex.detections) ? ex.detections : [];
            const svgOverlay = dets.length ? `<svg class="mr-example-svg" viewBox="0 0 1000 1000" preserveAspectRatio="none">${dets.map(b => {
              const [x1, y1, x2, y2] = b.bbox || [0, 0, 0, 0];
              return `<rect class="mr-example-rect" x="${(x1 * 1000).toFixed(1)}" y="${(y1 * 1000).toFixed(1)}" width="${Math.max(12, (x2 - x1) * 1000).toFixed(1)}" height="${Math.max(12, (y2 - y1) * 1000).toFixed(1)}" rx="6"/>`;
            }).join('')}</svg>` : '';
            return `<article class="mr-example-card">
              <div class="mr-example-media">
                <img src="${e(ex.thumb_url || ex.image_url)}" alt="${e(ex.truth_label)}" loading="lazy">
                ${svgOverlay}
              </div>
              <div class="mr-example-body">
                <div><strong>参考类别：${e(ex.truth_label)}</strong> → 模型输出：<strong>${e(ex.predicted_label)}</strong> ${ex.confidence != null ? `(${pct(ex.confidence)})` : ''}</div>
                ${(ex.candidates || []).length > 1 ? `<div class="small muted">候选：${ex.candidates.map(c => `${e(c.label)} ${pct(c.confidence)}`).join(' / ')}</div>` : ''}
                <div class="small muted">来源：${e(ex.source_label)} · 作者：${e(ex.author_or_org)}</div>
                <div class="small muted">${e(ex.note)}</div>
              </div>
            </article>`;
          }).join('')}
        </div>
      </section>`;
  }

  function mountDrawerCharts() {
    disposeMrCharts();
    if (!window.echarts || !mrDrawerDetail) return;
    const d = mrDrawerDetail;
    const pal = chartPalette();

    if (mrActiveTab === 'data') {
      const el = document.getElementById('mr-chart-splits');
      const cls = d.training_data?.class_breakdown || [];
      if (el && cls.length) {
        const ch = echarts.init(el, null, { renderer: 'canvas' });
        ch.setOption({
          backgroundColor: 'transparent',
          tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
          legend: { bottom: 0, textStyle: { color: pal.sub, fontSize: 12 } },
          grid: { left: 105, right: 20, top: 12, bottom: 38 },
          xAxis: { type: 'value', axisLabel: { color: pal.sub }, splitLine: { lineStyle: { color: pal.grid } } },
          yAxis: { type: 'category', data: cls.map(c => c.class_label), axisLabel: { color: pal.text, fontSize: 12 } },
          series: [
            { name: '训练', type: 'bar', stack: 's', data: cls.map(c => c.train), itemStyle: { color: '#10b981' } },
            { name: '验证', type: 'bar', stack: 's', data: cls.map(c => c.val), itemStyle: { color: '#38bdf8' } },
            { name: '独立测试', type: 'bar', stack: 's', data: cls.map(c => c.test), itemStyle: { color: '#f59e0b' } },
            { name: '演示', type: 'bar', stack: 's', data: cls.map(c => c.demo), itemStyle: { color: '#a78bfa' } },
          ],
        });
        ch.on('click', param => {
          const item = cls[param.dataIndex];
          const box = document.getElementById('mr-class-focus');
          if (item && box) {
            const exCount = (d.inference_examples || []).filter(ex => ex.truth_label === item.class_label).length;
            box.innerHTML = `<strong>${e(item.class_label)}</strong>（键 <code>${e(item.class_key)}</code>）：训练 <strong>${item.train}</strong> 张 · 验证 <strong>${item.val}</strong> 张 · 独立测试 <strong>${item.test}</strong> 张 · 演示 <strong>${item.demo}</strong> 张 · 合计 <strong>${item.total}</strong> 张；当前档案含 <strong>${exCount}</strong> 张开放授权推理示例。`;
          }
        });
        mrCharts.push(ch);
      }
    }

    if (mrActiveTab === 'training') {
      const hist = d.training_history || [];
      const epochs = hist.map(h => `E${h.epoch}`);
      const lossEl = document.getElementById('mr-chart-loss');
      if (lossEl && hist.length) {
        const ch = echarts.init(lossEl, null, { renderer: 'canvas' });
        ch.setOption({
          backgroundColor: 'transparent',
          tooltip: { trigger: 'axis' },
          legend: { bottom: 0, textStyle: { color: pal.sub } },
          grid: { left: 52, right: 20, top: 18, bottom: 38 },
          xAxis: { type: 'category', data: epochs, axisLabel: { color: pal.sub } },
          yAxis: { type: 'value', axisLabel: { color: pal.sub }, splitLine: { lineStyle: { color: pal.grid } } },
          series: [
            { name: '训练损失', type: 'line', data: hist.map(h => h.train_loss), itemStyle: { color: '#10b981' } },
            { name: '验证损失', type: 'line', data: hist.map(h => h.val_loss), itemStyle: { color: '#f59e0b' } },
          ],
        });
        mrCharts.push(ch);
      }
      const metEl = document.getElementById('mr-chart-metric');
      if (metEl && hist.length) {
        const isDet = d.overview?.task_type === 'detect';
        const ch2 = echarts.init(metEl, null, { renderer: 'canvas' });
        const series = isDet
          ? [
              { name: 'mAP50 (伪标签)', type: 'line', data: hist.map(h => h.map50), itemStyle: { color: '#38bdf8' } },
              { name: 'mAP50-95 (伪标签)', type: 'line', data: hist.map(h => h.map50_95), itemStyle: { color: '#a78bfa' } },
              { name: 'Precision', type: 'line', data: hist.map(h => h.precision), itemStyle: { color: '#10b981' } },
              { name: 'Recall', type: 'line', data: hist.map(h => h.recall), itemStyle: { color: '#f59e0b' } },
            ]
          : [
              { name: '验证 Top-1', type: 'line', data: hist.map(h => h.val_top1), itemStyle: { color: '#10b981' } },
              { name: '学习率 LR (右轴)', type: 'line', yAxisIndex: 1, data: hist.map(h => h.lr), itemStyle: { color: '#38bdf8' } },
            ];
        ch2.setOption({
          backgroundColor: 'transparent',
          tooltip: { trigger: 'axis' },
          legend: { bottom: 0, textStyle: { color: pal.sub } },
          grid: { left: 52, right: isDet ? 20 : 66, top: 18, bottom: 38 },
          xAxis: { type: 'category', data: epochs, axisLabel: { color: pal.sub } },
          yAxis: isDet
            ? { type: 'value', min: 0, max: 1, axisLabel: { color: pal.sub }, splitLine: { lineStyle: { color: pal.grid } } }
            : [
                { type: 'value', min: 0, max: 1, axisLabel: { color: pal.sub }, splitLine: { lineStyle: { color: pal.grid } } },
                { type: 'value', axisLabel: { color: pal.sub, formatter: v => Number(v).toExponential(1) }, splitLine: { show: false } },
              ],
          series,
        });
        mrCharts.push(ch2);
      }
    }

    if (mrActiveTab === 'evaluation') {
      const el = document.getElementById('mr-chart-confusion');
      const testEv = (d.evaluations || []).find(x => x.split_name === 'test') || (d.evaluations || [])[0];
      const conf = testEv?.confusion;
      if (el && conf && Array.isArray(conf.labels) && conf.labels.length && Array.isArray(conf.matrix)) {
        const vals = conf.matrix.flatMap((row, y) => row.map((v, x) => [x, y, v]));
        const maxV = Math.max(1, ...vals.map(v => v[2]));
        const ch = echarts.init(el, null, { renderer: 'canvas' });
        ch.setOption({
          backgroundColor: 'transparent',
          tooltip: { formatter: p => `真实：${conf.labels[p.value[1]]}<br>预测：${conf.labels[p.value[0]]}<br>样本数：${p.value[2]}` },
          grid: { left: 105, right: 20, top: 16, bottom: 86 },
          xAxis: { type: 'category', data: conf.labels, axisLabel: { rotate: 35, color: pal.sub, fontSize: 11 } },
          yAxis: { type: 'category', data: conf.labels, axisLabel: { color: pal.sub, fontSize: 11 } },
          visualMap: { min: 0, max: maxV, orient: 'horizontal', left: 'center', bottom: 4, inRange: { color: pal.heat }, textStyle: { color: pal.sub } },
          series: [{ type: 'heatmap', data: vals, label: { show: true, color: pal.text, fontSize: 11 } }],
        });
        mrCharts.push(ch);
      }
    }
  }

  async function openCompareDialog() {
    const versions = await api('/api/registry/versions');
    if (!Array.isArray(versions) || versions.length < 2) {
      toast('当前少于 2 个可对比的模型版本');
      return;
    }
    const opts = (selectedId) => versions.map(v => `<option value="${e(v.id)}" ${v.id === selectedId ? 'selected' : ''}>${e(v.display_name)} (${e(v.version)})</option>`).join('');
    openDialog(dialogHead('模型版本对比（G2 · 含评测范围可比性校验）') + `
      <div class="dialog-body">
        <form id="mr-compare-form" class="v2-form">
          <label>左侧版本<select name="v1">${opts(versions[0].id)}</select></label>
          <label>右侧版本<select name="v2">${opts(versions[1].id)}</select></label>
          <div class="v2-full"><button type="submit" class="btn primary">执行对比</button></div>
        </form>
        <div id="mr-compare-out" class="top-space"></div>
      </div>`);

    async function runCompare(v1, v2) {
      const out = document.getElementById('mr-compare-out');
      if (!out) return;
      out.innerHTML = '<div class="loading">正在校验版本与评测范围…</div>';
      try {
        const res = await api(`/api/registry/compare?v1=${encodeURIComponent(v1)}&v2=${encodeURIComponent(v2)}`);
        const renderSide = s => {
          const ev = s.primary_eval || {};
          return `<section class="mr-section">
            <h3>${e(s.display_name)}</h3>
            <p class="small muted">版本 <code>${e(s.version)}</code> · 任务 ${e(taskLabel(s.task_type))} · 输入 ${s.image_size || '—'}px</p>
            <p class="small muted">数据集版本：<code>${e(s.dataset_version_id || '待核实')}</code></p>
            <p class="small">划分：训练 ${num(s.splits?.train)} / 验证 ${num(s.splits?.val)} / 测试 ${num(s.splits?.test)}</p>
            <p class="small">评测范围：${e(ev.eval_scope || '暂无评测')}</p>
            ${s.task_type === 'detect'
              ? `<p class="small">伪标签 mAP50：${pct(ev.map50)} · Precision：${pct(ev.precision_score)} · Recall：${pct(ev.recall_score)}</p>`
              : `<p class="small">测试 Top-1：<strong>${pct(ev.top1)}</strong> · Macro F1：<strong>${pct(ev.macro_f1)}</strong> · 样本 ${num(ev.sample_count)}</p>`}
          </section>`;
        };
        out.innerHTML = `
          <div class="${res.directly_comparable ? 'mr-class-focus' : 'mr-warn-box'}">
            <strong>${e(res.comparability_label)}</strong>
            ${res.non_comparable_reasons?.length ? `<ul>${res.non_comparable_reasons.map(r => `<li>${e(r)}</li>`).join('')}</ul>` : '<p>两个版本在同一作物、数据集与测试集范围内，指标可直接对比。</p>'}
          </div>
          <div class="mr-compare-grid">${renderSide(res.left)}${renderSide(res.right)}</div>`;
      } catch (err) {
        out.innerHTML = `<div class="form-error">${e(err.message)}</div>`;
      }
    }

    const form = document.getElementById('mr-compare-form');
    if (form) {
      form.addEventListener('submit', ev => {
        ev.preventDefault();
        runCompare(form.elements.v1.value, form.elements.v2.value);
      });
      runCompare(versions[0].id, versions[1].id);
    }
  }

  // Event delegation for M1 cards, M2 drawer & G2 compare
  document.addEventListener('click', async ev => {
    if (ev.target.id === 'mr-drawer-close' || ev.target.id === 'mr-drawer-backdrop') {
      closeDrawer();
      return;
    }
    const tabBtn = ev.target.closest('[data-mr-tab]');
    if (tabBtn && mrDrawerDetail) {
      mrActiveTab = tabBtn.dataset.mrTab;
      const body = document.getElementById('mr-drawer-body');
      document.querySelectorAll('[data-mr-tab]').forEach(b => {
        const active = b.dataset.mrTab === mrActiveTab;
        b.classList.toggle('active', active);
        b.setAttribute('aria-selected', String(active));
      });
      if (body) {
        body.innerHTML = renderDrawerTabContent(mrDrawerDetail, mrActiveTab);
        window.fgMotion?.triggerPageEnter(body);
      }
      const bd = document.getElementById('mr-drawer-backdrop');
      if (bd) window.fgMotion?.syncAllTabLenses(bd);
      mountDrawerCharts();
      return;
    }
    const mrBtn = ev.target.closest('[data-mr]');
    if (mrBtn) {
      ev.stopPropagation();
      if (mrBtn.dataset.mr === 'open-drawer') {
        try { await openModelDrawer(mrBtn.dataset.model, '', mrBtn); } catch (err) { toast(err.message, true); }
      } else if (mrBtn.dataset.mr === 'open-compare') {
        try { await openCompareDialog(); } catch (err) { toast(err.message, true); }
      }
      return;
    }
    // Never open drawer when clicking management buttons inside card actions
    if (ev.target.closest('[data-mr-stop]') || ev.target.closest('[data-v2]')) return;
    const card = ev.target.closest('[data-mr-card]');
    if (card) {
      try { await openModelDrawer(card.dataset.mrCard, '', card); } catch (err) { toast(err.message, true); }
    }
  });

  document.addEventListener('keydown', async ev => {
    if (ev.key === 'Escape' && document.getElementById('mr-drawer-backdrop')) {
      ev.preventDefault();
      closeDrawer();
      return;
    }
    if ((ev.key === 'Enter' || ev.key === ' ') && ev.target?.matches?.('[data-mr-card]')) {
      ev.preventDefault();
      try { await openModelDrawer(ev.target.dataset.mrCard, '', ev.target); } catch (err) { toast(err.message, true); }
      return;
    }
    if (ev.target?.matches?.('[data-mr-tab]') && (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft')) {
      const tabs = [...document.querySelectorAll('[data-mr-tab]')];
      const idx = tabs.indexOf(ev.target);
      if (idx >= 0) {
        const next = tabs[(idx + (ev.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
        next.focus();
        next.click();
      }
    }
  });

  document.addEventListener('change', async ev => {
    if (ev.target.id === 'mr-version-select' && mrDrawerDetail) {
      try { await openModelDrawer(mrDrawerDetail.model_id, ev.target.value); } catch (err) { toast(err.message, true); }
    }
  });

  window.addEventListener('hashchange', closeDrawer);
  window.addEventListener('fg:theme-change', () => {
    if (document.getElementById('mr-drawer-backdrop')) mountDrawerCharts();
  });
  let mrResize;
  window.addEventListener('resize', () => {
    clearTimeout(mrResize);
    mrResize = setTimeout(() => mrCharts.forEach(c => { try { c.resize(); } catch (_) { /* noop */ } }), 120);
  });

  window.openModelArchiveDrawer = openModelDrawer;
})();
