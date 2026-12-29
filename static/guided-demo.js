/* G4 7-Step Read-Only Guided Demo Walkthrough (Zero Business Writes / Zero External Dispatches) */
'use strict';

(function () {
  const STEPS = [
    {
      key: 'capture',
      label: '1. 采集',
      hash: '#upload',
      title: '步骤 1/7 · 多端影像采集与任务回传',
      desc: '支持本地批量上传、手机扫码采集与外接摄像头实时巡检；演示模式下仅浏览界面，不写入新任务或修改图片库。',
      agentOpen: false,
    },
    {
      key: 'routing',
      label: '2. 作物路由',
      hash: '#routes',
      title: '步骤 2/7 · 作物自动路由与置信度校验',
      desc: '先经 YOLOv8n 作物路由器识别小麦 / 玉米 / 大豆，低置信度或异常图片自动进入人工路由复核队列，避免误派病害模型。',
      agentOpen: false,
    },
    {
      key: 'recognition',
      label: '3. 病害识别',
      hash: '#registry',
      title: '步骤 3/7 · 模型注册中心与版本化档案',
      desc: '四张核心模型卡（小麦/玉米/大豆分类 + 小麦弱监督病斑检测）统一离线归档，可核对精确数据划分、训练曲线与评测指标。',
      agentOpen: false,
    },
    {
      key: 'atlas',
      label: '4. 图鉴',
      hash: '#calendar',
      title: '步骤 4/7 · 病害图鉴、并排对比与 1–12 月核实日历',
      desc: '17 类病害 + 3 类健康对照，授权实拍图可按部位放大；全年矩阵严格区分官方预报、田间发现/未发现、本地核验与资料空白。',
      agentOpen: false,
    },
    {
      key: 'review',
      label: '5. 复核',
      hash: '#analytics',
      title: '步骤 5/7 · 识别结果分析、预测复核矩阵与一致导出',
      desc: '首屏直显识别趋势与病害排行，支持预测→人工复核矩阵下钻、全量分页明细、一致 CSV 导出及单图原图/检测框/Grad-CAM 切换。',
      agentOpen: false,
    },
    {
      key: 'agent',
      label: '6. Agent 解读',
      hash: '#analytics',
      title: '步骤 6/7 · 双引擎 Agent 只读溯源问答',
      desc: 'AI 农艺副驾驶支持模型档案、病害知识、全年日历与识别统计只读查询，附可点击页面链接；所有写操作严格经人工审批，演示绝不自动派单。',
      agentOpen: true,
    },
    {
      key: 'archive',
      label: '7. 通知与归档',
      hash: '#closedloop',
      title: '步骤 7/7 · 处方通知闭环与治理审计归档',
      desc: '当前有效复核驱动站内通知与分级配药复检，全部操作留痕审计；演示全程零业务写入、零外发通知，可随时退出返回工作台。',
      agentOpen: false,
    },
  ];

  let active = false;
  let stepIdx = 0;
  let paused = false;
  let timer = null;
  let triggerEl = null;

  function ensureDock() {
    let el = document.getElementById('gd-dock');
    if (el) return el;
    el = document.createElement('aside');
    el.id = 'gd-dock';
    el.className = 'gd-dock is-hidden';
    el.setAttribute('role', 'region');
    el.setAttribute('aria-label', '7步只读分步演示导览');
    document.body.appendChild(el);
    return el;
  }

  function clearTimer() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  function scheduleAuto() {
    clearTimer();
    if (!active || paused) return;
    timer = setInterval(() => {
      if (!active || paused) return;
      if (stepIdx < STEPS.length - 1) {
        goToStep(stepIdx + 1);
      } else {
        paused = true;
        clearTimer();
        renderDock();
      }
    }, 6000);
  }

  function renderDock() {
    const dock = ensureDock();
    if (!active) {
      dock.classList.add('is-hidden');
      return;
    }
    const cur = STEPS[stepIdx];
    dock.classList.remove('is-hidden');
    dock.classList.toggle('is-shifted-left', Boolean(cur.agentOpen));
    dock.innerHTML = `
      <div class="gd-head">
        <span class="gd-badge">分步演示 · ${stepIdx + 1} / ${STEPS.length}</span>
        <span class="gd-readonly-note">只读演示模式 · 不写入业务数据 · 不触发外部通知</span>
      </div>
      <div class="gd-steps" role="tablist" aria-label="演示步骤跳转">
        ${STEPS.map((s, idx) => `<button type="button" class="gd-step-pill ${idx === stepIdx ? 'is-active' : ''}" data-gd-jump="${idx}" aria-selected="${idx === stepIdx}">${s.label}</button>`).join('')}
      </div>
      <div class="gd-body">
        <strong>${cur.title}</strong>
        <p>${cur.desc}</p>
      </div>
      <div class="gd-actions">
        <div class="gd-btn-group">
          <button type="button" class="gd-btn" data-gd-prev ${stepIdx === 0 ? 'disabled' : ''}>上一步</button>
          <button type="button" class="gd-btn" data-gd-toggle-pause>${paused ? '继续播放' : '暂停'}</button>
          <button type="button" class="gd-btn primary" data-gd-next ${stepIdx === STEPS.length - 1 ? 'disabled' : ''}>下一步</button>
        </div>
        <button type="button" class="gd-btn" data-gd-exit>退出展示 (Esc)</button>
      </div>`;
  }

  function goToStep(idx) {
    stepIdx = Math.max(0, Math.min(STEPS.length - 1, Number(idx) || 0));
    const cur = STEPS[stepIdx];
    if (cur.hash && location.hash !== cur.hash) {
      location.hash = cur.hash;
    }
    if (typeof window.fgAgentOpen === 'function') {
      window.fgAgentOpen(Boolean(cur.agentOpen));
    }
    renderDock();
    scheduleAuto();
  }

  function startDemo(initialIdx = 0) {
    triggerEl = document.activeElement;
    active = true;
    paused = false;
    goToStep(initialIdx);
  }

  function exitDemo() {
    if (!active) return;
    active = false;
    paused = false;
    clearTimer();
    if (typeof window.fgAgentOpen === 'function') {
      window.fgAgentOpen(false);
    }
    renderDock();
    if (triggerEl && typeof triggerEl.focus === 'function') {
      try { triggerEl.focus(); } catch (_) { /* noop */ }
    }
  }

  window.fgStartGuidedDemo = startDemo;
  window.fgExitGuidedDemo = exitDemo;

  document.addEventListener('click', (ev) => {
    const toggle = ev.target.closest('#guided-demo-toggle');
    if (toggle) {
      if (active) exitDemo();
      else startDemo(0);
      return;
    }
    if (!active) return;
    const jump = ev.target.closest('[data-gd-jump]');
    if (jump) { goToStep(Number(jump.dataset.gdJump)); return; }
    if (ev.target.closest('[data-gd-prev]')) { goToStep(stepIdx - 1); return; }
    if (ev.target.closest('[data-gd-next]')) { goToStep(stepIdx + 1); return; }
    if (ev.target.closest('[data-gd-toggle-pause]')) {
      paused = !paused;
      renderDock();
      scheduleAuto();
      return;
    }
    if (ev.target.closest('[data-gd-exit]')) { exitDemo(); }
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && active) {
      exitDemo();
    }
  });
})();
