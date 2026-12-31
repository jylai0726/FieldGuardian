'use strict';
/* Enterprise Governance Center: Self-service password, RBAC Users, Immutable Audit Trail, DB Migrations & Backups, Desktop Settings */
(() => {
  const e = v => esc(v ?? '');

  function fmtBytes(n) {
    const val = Number(n || 0);
    if (val >= 1024 * 1024) return `${(val / 1024 / 1024).toFixed(2)} MB`;
    if (val >= 1024) return `${(val / 1024).toFixed(1)} KB`;
    return `${val} B`;
  }

  window.governancePage = async () => {
    const [me, mig, mlRuntime, alStats] = await Promise.all([
      api('/api/auth/me'),
      api('/api/system/migrations'),
      api('/api/ml/runtime/status').catch(() => null),
      api('/api/ml/active-learning/stats').catch(() => null),
    ]);
    const isAdmin = me.role === 'admin';
    const canAudit = me.role === 'admin' || me.role === 'agronomist';

    let usersData = null;
    let backupsData = null;
    let auditData = null;
    if (isAdmin) {
      [usersData, backupsData] = await Promise.all([
        api('/api/users').catch(() => null),
        api('/api/system/backups').catch(() => null),
      ]);
    }
    if (canAudit) {
      auditData = await api('/api/audit-logs?limit=60').catch(() => null);
    }

    const desktopApi = window.pywebview && window.pywebview.api;
    let deskCfg = null;
    if (desktopApi && typeof desktopApi.get_desktop_settings === 'function') {
      try { deskCfg = await desktopApi.get_desktop_settings(); } catch (_) { deskCfg = null; }
    }

    const pageTitle = isAdmin ? '企业治理与权限中心' : (canAudit ? '审计留痕与账号安全' : '当前身份与账号安全');
    const pageDesc = isAdmin
      ? '统一管理 RBAC 四角色权限体系、不可篡改操作审计留痕、数据库版本化迁移与 SQLite 在线热备份。'
      : (canAudit
        ? '查看当前植保技术师权限、修改个人密码、导出增量复核样本与审计记录。'
        : '查看当前岗位权限清单并管理个人登录密码。');

    return heading(
      pageTitle,
      pageDesc,
      isAdmin ? `<a class="btn" href="/api/docs" target="_blank">打开 OpenAPI 接口文档</a>` : ''
    ) + `
    <div class="v2-page">
      <div class="v2-grid">
        <section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">IDENTITY &amp; RBAC PROFILE</div><h3>当前身份与安全设置</h3></div>
            <span class="v2-grade-pill excellent">${e(me.role_label)} (${e(me.role)})</span>
          </div>
          <p class="v2-muted">当前账号：<strong>${e(me.display_name)}</strong>（<code>${e(me.username)}</code>）</p>
          <div class="v2-badges-wrap">
            ${(me.permissions || []).map(p => `<span class="badge">${e(p)}</span>`).join('')}
          </div>
          <form id="gov-password-form" class="v2-form v2-mt-md">
            <label>当前密码<input name="current_password" type="password" required autocomplete="current-password"></label>
            <label>新密码（至少 6 位）<input name="new_password" type="password" required minlength="6" autocomplete="new-password"></label>
            <button type="submit" class="btn primary v2-full">更新密码并刷新会话</button>
          </form>
        </section>

        ${isAdmin ? `<section class="v2-card">
          <div class="v2-card-head">
            <div><div class="v2-kicker">SCHEMA MIGRATIONS &amp; HOT BACKUP</div><h3>数据库版本迁移与在线热备份</h3></div>
            <span class="v2-grade-pill good">Schema V${e(mig.current_version)} · ${fmtBytes(mig.database_size_bytes)}</span>
          </div>
          <div class="v2-scroll-x">
            <table class="v2-table gov-mig-table">
              <thead><tr><th>版本</th><th>迁移名称</th><th>校验摘要</th><th>执行时间</th></tr></thead>
              <tbody>
                ${(mig.migrations || []).map(m => `<tr>
                  <td><strong>V${m.version}</strong></td>
                  <td><code>${e(m.name)}</code></td>
                  <td class="v2-muted"><code title="${e(m.checksum)}">${e(String(m.checksum || '').slice(0, 8))}</code></td>
                  <td class="v2-muted">${e(when(m.applied_at))}</td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
          <div class="v2-actions">
            <button type="button" class="btn primary" id="gov-create-backup">立即创建 SQLite 在线热备份</button>
            <span class="v2-muted">当前已归档 ${(backupsData?.backups || []).length} 份快照（自动保留最新 10 份）</span>
          </div>
          ${(backupsData?.backups || []).length ? `<div class="v2-scroll-x v2-mt-md">
            <table class="v2-table">
              <thead><tr><th>快照文件</th><th>大小</th><th>创建时间</th><th>操作</th></tr></thead>
              <tbody>
                ${backupsData.backups.slice(0, 6).map(b => `<tr>
                  <td><code>${e(b.filename)}</code></td>
                  <td>${fmtBytes(b.size_bytes)}</td>
                  <td class="v2-muted">${e(when(b.created_at))}</td>
                  <td>${b.exists ? `<a class="btn link-btn" href="/api/system/backups/${encodeURIComponent(b.filename)}/download">下载快照</a>` : '<span class="v2-muted">已清理</span>'}</td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>` : ''}
        </section>` : ''}
      </div>

      ${isAdmin && usersData ? `<section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">RBAC USER DIRECTORY</div><h3>多角色用户与权限管理</h3></div>
          <span class="v2-muted">共 ${(usersData.users || []).length} 个账号 · 支持 4 类岗位角色</span>
        </div>
        <div class="v2-grid">
          <div class="v2-scroll-x">
            <table class="v2-table">
              <thead><tr><th>账号 / 姓名</th><th>岗位角色</th><th>状态</th><th>管理操作</th></tr></thead>
              <tbody>
                ${(usersData.users || []).map(u => `<tr>
                  <td><strong>${e(u.username)}</strong><div class="v2-muted">${e(u.display_name)}</div></td>
                  <td>
                    <select class="gov-role-select v2-route-select" data-user="${e(u.username)}" aria-label="修改角色">
                      ${(usersData.roles || []).map(r => `<option value="${e(r.id)}" ${r.id === u.role ? 'selected' : ''}>${e(r.label)}</option>`).join('')}
                    </select>
                  </td>
                  <td><span class="v2-grade-pill ${u.enabled ? 'excellent' : 'stop'}">${u.enabled ? '启用' : '已停用'}</span></td>
                  <td>
                    <button type="button" class="btn" data-gov="save-role" data-user="${e(u.username)}">保存角色</button>
                    <button type="button" class="btn" data-gov="reset-pw" data-user="${e(u.username)}">重置密码</button>
                    <button type="button" class="btn ${u.enabled ? 'danger' : 'primary'}" data-gov="toggle-user" data-user="${e(u.username)}" data-enabled="${!u.enabled}">${u.enabled ? '停用' : '启用'}</button>
                  </td>
                </tr>`).join('')}
              </tbody>
            </table>
          </div>
          <form id="gov-create-user-form" class="v2-form">
            <label>新账号用户名<input name="username" required placeholder="例如：expert_li"></label>
            <label>显示姓名<input name="display_name" placeholder="例如：李农艺师"></label>
            <label>岗位角色
              <select name="role">
                ${(usersData.roles || []).map(r => `<option value="${e(r.id)}">${e(r.label)} (${e(r.id)})</option>`).join('')}
              </select>
            </label>
            <label>初始密码（≥6位）<input name="password" type="password" required minlength="6" placeholder="至少 6 位"></label>
            <button type="submit" class="btn primary v2-full">+ 创建 RBAC 账号</button>
          </form>
        </div>
        <div class="v2-scroll-x v2-mt-md">
          <table class="v2-table">
            <thead><tr><th>岗位角色</th><th>职责范围与界面权限</th><th>核心权限标识</th></tr></thead>
            <tbody>
              ${(usersData.roles || []).map(r => `<tr>
                <td><strong>${e(r.label)}</strong> <code class="v2-muted">(${e(r.id)})</code></td>
                <td class="v2-muted">${e(r.description)}</td>
                <td><div class="v2-badges-wrap">${(r.permissions || []).map(p => `<span class="badge">${e(p)}</span>`).join('')}</div></td>
              </tr>`).join('')}
            </tbody>
          </table>
        </div>
      </section>` : ''}

      ${mlRuntime || alStats ? `<section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">AI RUNTIME &amp; ACTIVE LEARNING FLYWHEEL</div><h3>AI 推理运行时状态与人机复核数据飞轮</h3></div>
          <span class="v2-grade-pill ${mlRuntime?.adapter?.active_backend === 'onnx_runtime' ? 'excellent' : 'good'}">${e(mlRuntime?.adapter?.active_backend === 'onnx_runtime' ? 'ONNX Runtime 加速' : (mlRuntime?.adapter?.active_backend || '待加载'))}</span>
        </div>
        <div class="v2-badges-wrap">
          <span class="badge">温度校准 T=${e(mlRuntime?.adapter?.temperature ?? 1.0)}</span>
          <span class="badge">ONNX 模型数：${(mlRuntime?.onnx_models || []).length}</span>
          <span class="badge">预热状态：${mlRuntime?.warmup?.done ? `已就绪 (${mlRuntime.warmup.elapsed_ms} ms)` : '按需懒加载'}</span>
          <span class="badge">已复核可导出样本：${alStats?.exportable_samples ?? 0}</span>
          <span class="badge">人工纠偏难例：${alStats?.human_corrections ?? 0}</span>
          <span class="badge">待复核队列：${alStats?.pending_review_queue ?? 0}</span>
        </div>
        ${canAudit ? `<div class="v2-actions v2-mt-md">
          <button type="button" class="btn primary" id="gov-al-export-all">导出全部已复核增量训练集 (.zip)</button>
          <button type="button" class="btn" id="gov-al-export-corr">仅导出人工纠偏难例 (.zip)</button>
        </div>` : '<p class="v2-muted v2-mt-md">增量训练集导出需植保专家或管理员权限。</p>'}
        ${(alStats?.recent_exports || []).length ? `<div class="v2-scroll-x v2-mt-md">
          <table class="v2-table">
            <thead><tr><th>已导出增量数据包</th><th>大小</th><th>操作</th></tr></thead>
            <tbody>
              ${alStats.recent_exports.slice(0, 5).map(x => `<tr>
                <td><code>${e(x.filename)}</code></td>
                <td>${fmtBytes(x.size_bytes)}</td>
                <td><a class="btn link-btn" href="${e(x.download_url)}">下载数据集包</a></td>
              </tr>`).join('')}
            </tbody>
          </table>
        </div>` : ''}
      </section>` : ''}

      ${deskCfg ? `<section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">DESKTOP CLIENT SETTINGS &amp; DIAGNOSTICS</div><h3>桌面客户端运行配置与诊断中心</h3></div>
          <button type="button" class="btn" id="gov-export-diag">一键导出诊断日志包 (.zip)</button>
        </div>
        <form id="gov-desktop-cfg-form" class="v2-form">
          <label>首选本地端口（0 为自动分配）<input name="preferred_port" type="number" min="0" max="65535" value="${e(deskCfg.preferred_port ?? 0)}"></label>
          <label>默认采集后端
            <select name="camera_default_backend">
              <option value="dshow" ${deskCfg.camera_default_backend === 'dshow' ? 'selected' : ''}>dshow (兼容推荐)</option>
              <option value="msmf" ${deskCfg.camera_default_backend === 'msmf' ? 'selected' : ''}>msmf (高帧率)</option>
              <option value="auto" ${deskCfg.camera_default_backend === 'auto' ? 'selected' : ''}>auto</option>
            </select>
          </label>
          <label class="v2-check-row"><input name="minimize_to_tray" type="checkbox" ${deskCfg.minimize_to_tray ? 'checked' : ''}> 关闭主窗口时最小化到系统托盘后台驻留</label>
          <label class="v2-check-row"><input name="enable_phone_gateway" type="checkbox" ${deskCfg.enable_phone_gateway !== false ? 'checked' : ''}> 启动时伴随开启局域网手机扫码网关 (5001)</label>
          <label class="v2-check-row"><input name="start_maximized" type="checkbox" ${deskCfg.start_maximized ? 'checked' : ''}> 下次启动时自动最大化窗口</label>
          <label class="v2-check-row"><input name="notify_on_alerts" type="checkbox" ${deskCfg.notify_on_alerts !== false ? 'checked' : ''}> 高危病害自动抓拍与后台驻留时发送系统桌面通知</label>
          <button type="submit" class="btn primary v2-full">保存桌面客户端配置</button>
        </form>
      </section>` : ''}

      ${canAudit ? `<section class="v2-card">
        <div class="v2-card-head">
          <div><div class="v2-kicker">IMMUTABLE AUDIT TRAIL</div><h3>系统安全与关键业务审计日志</h3></div>
          <div class="v2-row-tight">
            <a class="btn" href="/api/audit-logs/export" target="_blank">导出审计日志 CSV</a>
          </div>
        </div>
        <div class="v2-scroll-x">
          <table class="v2-table">
            <thead><tr><th>时间</th><th>操作人 / 角色</th><th>动作</th><th>资源</th><th>状态</th><th>请求追踪 ID</th></tr></thead>
            <tbody>
              ${(auditData?.logs || []).length ? auditData.logs.map(l => `<tr>
                <td class="v2-muted">${e(when(l.created_at))}</td>
                <td><strong>${e(l.actor)}</strong> <span class="v2-muted">(${e(l.actor_role)})</span></td>
                <td><code>${e(l.action)}</code></td>
                <td>${e(l.resource_type)}${l.resource_id ? ` #${e(l.resource_id)}` : ''}</td>
                <td><span class="v2-grade-pill ${l.status === 'ok' ? 'excellent' : 'stop'}">${e(l.status)}</span></td>
                <td class="v2-muted"><code>${e(l.request_id || '-')}</code></td>
              </tr>`).join('') : '<tr><td colspan="6" class="v2-muted">暂无审计记录。</td></tr>'}
            </tbody>
          </table>
        </div>
      </section>` : ''}
    </div>`;
  };

  window.mountGovernancePage = () => {
    $('#gov-password-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      try {
        const res = await api('/api/auth/password', { method: 'POST', body: formObject(ev.target) });
        toast(res.message || '密码已更新');
        ev.target.reset();
      } catch (err) { toast(err.message, true); }
    });

    $('#gov-create-backup')?.addEventListener('click', async () => {
      try {
        const rec = await api('/api/system/backups', { method: 'POST' });
        toast(`在线热备份成功：${rec.filename}`);
        await render();
      } catch (err) { toast(err.message, true); }
    });

    $('#gov-create-user-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      try {
        const u = await api('/api/users', { method: 'POST', body: formObject(ev.target) });
        toast(`已创建 ${u.role_label} 账号：${u.username}`);
        await render();
      } catch (err) { toast(err.message, true); }
    });

    $$('[data-gov="save-role"]').forEach(btn => btn.addEventListener('click', async () => {
      const uname = btn.dataset.user;
      const sel = document.querySelector(`.gov-role-select[data-user="${CSS.escape(uname)}"]`);
      if (!sel) return;
      try {
        await api(`/api/users/${encodeURIComponent(uname)}`, { method: 'PATCH', body: { role: sel.value } });
        toast(`账号 ${uname} 角色已更新`);
        await render();
      } catch (err) { toast(err.message, true); }
    }));

    $$('[data-gov="toggle-user"]').forEach(btn => btn.addEventListener('click', async () => {
      const uname = btn.dataset.user;
      const enabled = btn.dataset.enabled === 'true';
      try {
        await api(`/api/users/${encodeURIComponent(uname)}`, { method: 'PATCH', body: { enabled } });
        toast(`账号 ${uname} 已${enabled ? '启用' : '停用'}`);
        await render();
      } catch (err) { toast(err.message, true); }
    }));

    $$('[data-gov="reset-pw"]').forEach(btn => btn.addEventListener('click', () => {
      const uname = btn.dataset.user;
      openDialog(dialogHead(`重置账号密码 · ${uname}`) + `
        <form id="gov-reset-pw-form" class="dialog-body compact v2-form" data-user="${e(uname)}">
          <p class="small muted">为账号 <strong>${e(uname)}</strong> 设置新的登录密码（至少 6 位）。</p>
          <label>新密码<input name="password" type="password" required minlength="6" maxlength="128" placeholder="请输入至少 6 位新密码" autofocus></label>
          <div class="form-actions">
            <button type="button" class="btn" data-action="close-dialog">取消</button>
            <button type="submit" class="btn primary">确认重置密码</button>
          </div>
        </form>
      `);
      $('#gov-reset-pw-form')?.addEventListener('submit', async ev => {
        ev.preventDefault();
        const pw = String(ev.target.elements.password?.value || '');
        try {
          await api(`/api/users/${encodeURIComponent(uname)}`, { method: 'PATCH', body: { password: pw } });
          dialog.close();
          toast(`账号 ${uname} 密码已重置`);
        } catch (err) {
          setFormError(ev.target, err.message);
        }
      });
    }));

    const triggerAlExport = async (onlyCorrections) => {
      try {
        const res = await api('/api/ml/active-learning/export', { method: 'POST', body: { only_corrections: onlyCorrections } });
        toast(`已导出 ${res.sample_count} 条已复核样本：${res.filename}`);
        await render();
      } catch (err) { toast(err.message, true); }
    };
    $('#gov-al-export-all')?.addEventListener('click', () => triggerAlExport(false));
    $('#gov-al-export-corr')?.addEventListener('click', () => triggerAlExport(true));

    const deskApi = window.pywebview && window.pywebview.api;
    $('#gov-desktop-cfg-form')?.addEventListener('submit', async ev => {
      ev.preventDefault();
      if (!deskApi || typeof deskApi.save_desktop_settings !== 'function') return;
      const f = ev.target;
      const payload = {
        preferred_port: Number(f.elements.preferred_port.value || 0),
        camera_default_backend: f.elements.camera_default_backend.value,
        minimize_to_tray: f.elements.minimize_to_tray.checked,
        enable_phone_gateway: f.elements.enable_phone_gateway.checked,
        start_maximized: f.elements.start_maximized.checked,
        notify_on_alerts: f.elements.notify_on_alerts ? f.elements.notify_on_alerts.checked : true,
      };
      const res = await deskApi.save_desktop_settings(payload);
      toast(res && res.ok ? '桌面端配置已保存（端口与最大化设置将于下次启动生效）' : (res?.error || '保存失败'), !(res && res.ok));
    });

    $('#gov-export-diag')?.addEventListener('click', async () => {
      if (!deskApi || typeof deskApi.export_diagnostic_bundle !== 'function') return;
      const res = await deskApi.export_diagnostic_bundle();
      toast(res && res.ok ? `诊断包已导出：${res.filename}` : (res?.error || '导出失败'), !(res && res.ok));
    });
  };
})();
