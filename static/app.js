'use strict';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const iconPaths = {
  leaf:'<path d="M12 21V8m0 7C4 15 3 8 4 4c6 0 8 6 8 11Zm0 4c7 0 10-6 9-11-6 0-9 6-9 11Z"/>',
  dashboard:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  field:'<path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3V6Zm6-3v15m6-12v15"/>',
  upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 15v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
  image:'<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
  review:'<path d="M9 3H5a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V4a1 1 0 0 0-1-1h-4"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="m8 13 3 3 5-6"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-14 4h2m3 0h2m3 0h1m-11 4h2m3 0h2"/>',
  model:'<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/><rect x="10" y="10" width="4" height="4"/>',
  bell:'<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-12 9h12m-8 4h4"/>',
  search:'<circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/>',
  plus:'<path d="M12 4v16M4 12h16"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
  arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
  retry:'<path d="M20 9a8 8 0 1 0-1 9M20 3v6h-6"/>',
  trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
  close:'<path d="m6 6 12 12M6 18 18 6"/>',
  list:'<path d="M8 5h13M8 12h13M8 19h13M3 5h.1M3 12h.1M3 19h.1"/>',
  menu:'<path d="M3 5h18M3 12h18M3 19h18"/>',
  drone:'<path d="m8 8 8 8m-8 0 8-8"/><circle cx="6" cy="6" r="4"/><circle cx="18" cy="6" r="4"/><circle cx="6" cy="18" r="4"/><circle cx="18" cy="18" r="4"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
  weather:'<path d="M6 19h11a4 4 0 0 0 .9-7.9A5.5 5.5 0 0 0 7.2 9.4 3.8 3.8 0 0 0 6 19Z"/><path d="M12 3v2m5.5 1.5-1.2 1.2M6.5 6.5l1.2 1.2"/>',
  download:'<path d="M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5"/>',
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${iconPaths[name] || iconPaths.leaf}</svg>`;
const analysisLabels = {waiting_model:'等待模型',pending_route_approval:'待路由审核',queued:'排队中',analyzing:'分析中',completed:'分析完成',failed:'分析失败'};
const reviewLabels = {unreviewed:'未复核',confirmed:'已确认',corrected:'人工登记 / 已修正',uncertain:'无法判断',reshoot:'要求补拍'};
const notificationLabels = {pending:'待处理',viewed:'已查看',processing:'处理中',completed:'已完成'};
const sourceLabels = {manual:'人工拍摄',drone:'无人机照片',unknown:'未知来源'};
const nav = [
  {group:'全景态势与决策',id:'dashboard',name:'全域数据大屏',icon:'dashboard',roles:['admin','agronomist','operator','viewer']},
  {id:'cockpit',name:'环境感知与适飞总览',icon:'weather',roles:['admin','agronomist','operator','viewer']},
  {id:'upload',name:'航拍采集与回传',icon:'upload',roles:['admin','agronomist','operator']},
  {id:'routes',name:'智能路由与复核',icon:'review',roles:['admin','agronomist','viewer']},
  {id:'closedloop',name:'分级配药与闭环复检',icon:'bell',roles:['admin','agronomist','operator','viewer']},
  {group:'模型与知识支撑',id:'showcase',name:'系统工作流程 (3D)',icon:'drone',roles:['admin','agronomist','operator','viewer']},
  {id:'registry',name:'模型注册中心',icon:'model',roles:['admin','agronomist']},
  {id:'calendar',name:'病害知识档案',icon:'calendar',roles:['admin','agronomist','operator','viewer']},
  {id:'analytics',name:'数据与闭环分析',icon:'dashboard',roles:['admin','agronomist','viewer']},
  {group:'权限与账号安全',id:'governance',name:'权限与系统治理',icon:'check',roles:['admin','agronomist','operator','viewer'],
    roleNames:{admin:'权限与系统治理',agronomist:'审计与安全设置',operator:'账号与安全设置',viewer:'账号与安全设置'}},
];
function getCurrentRole() {
  return config?.user?.role || document.body?.dataset?.role || 'viewer';
}
function getAllowedNav(role = getCurrentRole()) {
  return nav.filter(n => !n.roles || n.roles.includes(role));
}
function navDisplayName(item, role = getCurrentRole()) {
  return (item?.roleNames && item.roleNames[role]) || item?.name || '';
}
function renderNavigation() {
  const role = getCurrentRole();
  const visible = getAllowedNav(role);
  let lastGroup = '';
  $('#navigation').innerHTML = visible.map(n => {
    const grp = n.group && n.group !== lastGroup ? `<div class="nav-group">${n.group}</div>` : '';
    if (n.group) lastGroup = n.group;
    return `${grp}<a href="#${n.id}">${icon(n.icon)}<span>${esc(navDisplayName(n, role))}</span></a>`;
  }).join('');
  const wsTitle = $('.workspace strong');
  const wsSub = $('.workspace small');
  const roleWs = {
    admin: ['系统管理空间', '全系统治理 · 4 角色权限控制'],
    agronomist: ['植保技术师空间', '病害复核 · 处方签发与闭环'],
    operator: ['飞手运维空间', '适飞调度 · 90FPS 采集与执行'],
    viewer: ['只读观摩空间', '全域数据大屏 · 报告只读导出'],
  }[role];
  if (wsTitle && roleWs) wsTitle.textContent = roleWs[0];
  if (wsSub && roleWs) wsSub.textContent = roleWs[1];
}
window.fgSetUploadType = (nextType) => { uploadType = nextType || 'local'; };
let config, zones = [], fields = [], scope = sessionStorage.getItem('farmguard-scope') || 'all', currentPage = '', epoch = 0, queue = [], uploadTaskId = null, uploading = false;
let uploadType = 'local', photoView = 'grid', selected = new Set(), photoPage = 1, photoFilters = {}, calendarData = [];
let uploadMetadata = {};
const currentMonth = Number(new Intl.DateTimeFormat('en-US',{timeZone:'Asia/Shanghai',month:'numeric'}).format(new Date()));
let toastTimer;
const main = $('#main');
const dialog = $('#dialog');

async function api(path, options = {}) {
  const headers = {'X-CSRF-Token':$('meta[name=csrf-token]').content, ...options.headers};
  if (options.body && !(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, {...options, headers});
  const data = await response.json().catch(() => ({error:'服务没有返回有效数据，请检查本地服务是否仍在运行'}));
  if (response.status === 401) { location.assign('/login?next=' + encodeURIComponent('/' + location.hash)); }
  if (!response.ok) {
    const error = new Error(data.error || `请求失败 (${response.status})`);
    error.data = data;
    throw error;
  }
  return data;
}
function toast(message, error = false) {
  clearTimeout(toastTimer);
  $('#toast').textContent = message;
  $('#toast').className = `show${error ? ' error' : ''}`;
  toastTimer = setTimeout(() => { $('#toast').className = ''; }, 5500);
}
function cropName(id) { return config?.crops.find(c => c.id === id)?.name || id || '未填写'; }
function when(value, dateOnly = false) {
  if (!value) return '未提供';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', {timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',...(dateOnly ? {} : {hour:'2-digit',minute:'2-digit',hour12:false})}).format(date);
}
function badge(label, color = '') { return `<span class="badge ${color}">${esc(label)}</span>`; }
function analysisBadge(p) {
  if (p.upload_status === 'failed') return badge('上传失败','red');
  return badge(analysisLabels[p.analysis_status] || p.analysis_status, p.analysis_status === 'failed' ? 'red' : p.analysis_status === 'completed' ? 'green' : '');
}
function reviewBadge(status) { return badge(reviewLabels[status] || status, status === 'unreviewed' ? 'yellow' : ['confirmed','corrected'].includes(status) ? 'green' : 'yellow'); }
function scopeSelect() { return `<select class="scope-select" data-action="scope" aria-label="业务数据视图"><option value="real" ${scope==='real'?'selected':''}>真实业务</option><option value="demo" ${scope==='demo'?'selected':''}>模拟资料</option><option value="all" ${scope==='all'?'selected':''}>全部记录</option></select>`; }
function scopeNotice() { return scope === 'real' ? '' : `<div class="notice warning scope-notice">${icon('info')}<div class="notice-text"><strong>${scope === 'demo' ? '当前为模拟资料视图' : '当前同时展示真实与模拟记录'}</strong><p>演示情境独立统计；图片识别使用实际模型，补充情境不参与训练与评估。</p></div></div>`; }
function heading(title, description, actions = '', scoped = false) {
  return `<div class="page-heading"><div><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${scoped ? scopeSelect() : ''}${actions}</div></div>${scoped ? scopeNotice() : ''}`;
}
function empty(title, description, action = '', symbol = 'image') {
  return `<div class="empty-state"><div class="empty-icon">${icon(symbol)}</div><h3>${title}</h3><p>${description}</p>${action}</div>`;
}
function uploadLink(label = '上传照片') { return `<a href="#upload" class="btn primary">${icon('plus')}${label}</a>`; }
function cropOptions(value = '', emptyText = '自动识别 / 未填写', supportedOnly = false) {
  return `<option value="">${emptyText}</option>` + config.crops.filter(c => !supportedOnly || c.supported).map(c => `<option value="${esc(c.id)}" ${value===c.id?'selected':''}>${esc(c.name)}${c.supported?'':'（草稿）'}</option>`).join('');
}
function zoneOptions(value = '') { return '<option value="">暂不关联区域</option>' + zones.map(z => `<option value="${esc(z.id)}" ${String(value)===String(z.id)?'selected':''}>${esc(z.name)} (${esc(cropName(z.crop))})</option>`).join(''); }
function fieldOptions(value = '') { return zoneOptions(value); }
function options(values, current, emptyText) { return (emptyText ? `<option value="">${esc(emptyText)}</option>` : '') + Object.entries(values).map(([k,v])=>`<option value="${esc(k)}" ${current===k?'selected':''}>${esc(v)}</option>`).join(''); }
function formObject(form) { return Object.fromEntries(new FormData(form).entries()); }
function setFormError(form, message) {
  let element = $('.form-error', form);
  if (!element) { element = document.createElement('div'); element.className = 'form-error'; element.setAttribute('role','alert'); form.prepend(element); }
  element.textContent = message;
}
function openDialog(content) {
  dialog.classList.remove('is-closing');
  $('#dialog-content').innerHTML = content;
  if (!dialog.open) dialog.showModal();
  window.fgMotion?.bindSmoothDetails(dialog);
}
function closeDialog() {
  if (window.fgMotion?.closeDialogAnimated) window.fgMotion.closeDialogAnimated(dialog);
  else if (dialog.open) dialog.close();
}
function dialogHead(title) { return `<div class="dialog-head"><h2>${esc(title)}</h2><button class="icon-button" data-action="close-dialog" aria-label="关闭详情">${icon('close')}</button></div>`; }

let deleteIds = [], deleteReturnPhoto = null;
async function deletePhotosDirectly(ids, triggerBtn = null) {
  if (!ids.length) return;
  if (triggerBtn) window.fgMotion?.setButtonState(triggerBtn, 'loading', '删除中…');
  try {
    await api('/api/photos/delete', {method:'POST', body:{ids}});
    for (const photoId of ids) selected.delete(photoId);
    queue = queue.filter(q => !ids.includes(q.photoId));
    if (dialog.open) closeDialog();
    toast(`已删除 ${ids.length} 张照片`);
    await render();
  } catch (error) {
    if (triggerBtn) window.fgMotion?.setButtonState(triggerBtn, 'error');
    toast(error.message, true);
  }
}
async function confirmPhotoDeletion(ids) {
  if (!ids.length) return;
  const photos = await Promise.all(ids.map(id=>api(`/api/photos/${id}`)));
  deleteIds = ids;
  deleteReturnPhoto = dialog.open && ids.length===1 ? ids[0] : null;
  openDialog(dialogHead(`删除${ids.length===1?'照片':` ${ids.length} 张照片`}`) + `<div class="dialog-body compact"><p>确定删除${ids.length===1?`照片「${esc(photos[0].filename)}」`:`这 ${ids.length} 张照片`}吗？</p><p class="small muted top-space">删除后将从照片库、任务照片、业务统计和关联通知列表中移除。原图及分析、复核历史保留归档。</p><div class="delete-file-list">${photos.map(p=>`<div>${icon('image')}<span>${esc(p.filename)}</span></div>`).join('')}</div><div class="form-actions"><button class="btn" data-action="cancel-delete" autofocus>取消</button><button class="btn danger solid-danger" data-action="confirm-delete" data-hold-confirm="800" data-hold-hint="请长按 0.8 秒确认删除">${icon('trash')}长按确认删除</button></div></div>`);
  $('[data-action=cancel-delete]').focus();
}

async function render() {
  if (!config) return;
  const ticket = ++epoch;
  const role = getCurrentRole();
  const allowedNav = getAllowedNav(role);
  let id = location.hash.slice(1) || 'dashboard';
  const alias = {home:'dashboard',overview:'dashboard',environment:'cockpit',v2overview:'cockpit',capture:'cockpit',fields:'cockpit',notifications:'closedloop',models:'registry',dataset:'analytics'};
  if (id === 'photos') { window.routesHubTab = 'photos'; id = 'routes'; }
  else if (id === 'review') { window.routesHubTab = 'review'; id = 'routes'; }
  else if (alias[id]) id = alias[id];
  if (nav.some(n => n.id === id) && !allowedNav.some(n => n.id === id)) {
    const blocked = nav.find(n => n.id === id);
    toast(`当前身份「${config.user?.role_label || role}」无权访问「${blocked?.name || id}」，已返回全域数据大屏`, true);
    id = 'dashboard';
    if (location.hash !== '#dashboard') history.replaceState(null, '', '#dashboard');
  }
  currentPage = allowedNav.some(n => n.id === id) ? id : 'dashboard';
  document.body.classList.toggle('dashboard-page-active', currentPage === 'dashboard');
  const item = allowedNav.find(n => n.id === currentPage) || allowedNav[0];
  const displayTitle = navDisplayName(item, role);
  $('#breadcrumb-current').textContent = displayTitle;
  document.title = `${displayTitle} · 农田卫士智慧植保工作台`;
  $$('#navigation a').forEach(a => {a.classList.toggle('active', a.hash === `#${currentPage}`); a.setAttribute('aria-current',a.hash === `#${currentPage}` ? 'page' : 'false');});
  window.fgMotion?.syncAllTabLenses($('#navigation'));
  $('#sidebar').classList.remove('open');
  $('#menu-toggle').setAttribute('aria-expanded','false');
  const hadContent = main.children.length > 0 && !main.querySelector(':scope > .loading');
  if (!hadContent) main.innerHTML = '<div class="loading">正在读取本地记录…</div>';
  window.fgMotion?.startRouteProgress();
  try {
    zones = await api('/api/zones');
    fields = zones;
    let html;
    if (currentPage === 'dashboard' && typeof dashboardPage === 'function') html = await dashboardPage();
    else if (currentPage === 'showcase') html = await workflowPage();
    else if (currentPage === 'cockpit') html = await cockpitPage();
    else if (currentPage === 'upload') html = uploadPage();
    else if (currentPage === 'routes') html = await routesHubPage();
    else if (currentPage === 'closedloop') html = await closedLoopPage();
    else if (currentPage === 'registry') html = await registryPage();
    else if (currentPage === 'calendar') html = await calendarPage();
    else if (currentPage === 'governance') html = await governancePage();
    else html = await analyticsDashboard();
    if (ticket !== epoch) return;
    main.innerHTML = html;
    window.fgMotion?.triggerPageEnter(main);
    if (currentPage === 'dashboard' && typeof mountDashboardPage === 'function') mountDashboardPage();
    if (currentPage === 'cockpit') mountCockpitPage();
    if (currentPage === 'upload') {
      if (uploadType === 'live_camera') {
        if (typeof mountLiveCamera === 'function') mountLiveCamera();
      } else {
        if (typeof stopLiveCameraPolling === 'function') stopLiveCameraPolling();
        bindUpload();
        if (uploadType === 'drone_import') mountDroneReturns();
      }
    } else if (typeof stopLiveCameraPolling === 'function') {
      stopLiveCameraPolling();
    }
    if (currentPage === 'routes') mountRoutesHubPage();
    if (currentPage === 'calendar') drawCalendar();
    if (currentPage === 'governance' && typeof mountGovernancePage === 'function') mountGovernancePage();
    if (currentPage === 'analytics') mountModelCharts();
    requestAnimationFrame(() => {
      if (ticket !== epoch) return;
      window.fgMotion?.syncAllTabLenses(main);
      window.fgMotion?.scanAndRollNumbers(main);
      window.fgMotion?.bindSmoothDetails(main);
    });
  } catch(error) {
    if (ticket === epoch) main.innerHTML = `<div class="panel error-page"><h2>暂时无法读取记录</h2><p>${esc(error.message)}</p><button class="btn top-space" data-action="refresh">${icon('retry')}重新读取</button></div>`;
  } finally {
    if (ticket === epoch) window.fgMotion?.endRouteProgress();
  }
}

async function overview() {
  const [stats,tasks] = await Promise.all([api(`/api/summary?scope=${scope}`),api(`/api/tasks?scope=${scope}`)]);
  const cards = [
    ['已保存照片', stats.saved, '张', 'image', `${stats.waiting} 张等待分析`],
    ['分析完成', stats.completed, '张', 'model', config.model_connected ? '保留原始输出和模型版本' : '模型未接入，尚无预测结果'],
    ['待人工复核', stats.pending_review, '张', 'review', '支持人工登记、修正与补拍'],
    ['待处理通知', stats.notifications, '项', 'bell', '站内处理任务 · 人工确认后创建'],
  ];
  const trend = [...stats.trend].reverse();
  const max = Math.max(1,...trend.map(x=>x.count));
  return heading('监测总览','从一张照片开始，留存每一次巡田与复核。',`<button class="btn" data-action="refresh">${icon('retry')}刷新记录</button>${uploadLink()}`,true)
  + `<div class="notice model-connection">${icon('info')}<div class="notice-text"><strong>${config.model_connected?'模型已接入 · 上传后自动排队分析':'系统基础已就绪，识别模型等待接入'}</strong><p>${config.model_connected?'人工确认病害后，可创建处理通知。':'现在可以上传、归档并人工复核照片。模型发布前，分析任务保持“等待模型”，不会生成病害结论或置信度。'}</p></div><a href="#models" class="btn">查看模型 ${icon('arrow')}</a></div>`
  + `<div class="stats">${cards.map(c=>`<div class="stat"><div class="stat-top"><span>${c[0]}</span>${icon(c[3])}</div><div class="stat-value">${c[1]}<span>${c[2]}</span></div><div class="stat-foot">${icon('info')}${c[4]}</div></div>`).join('')}</div>`
  + `<div class="overview-grid"><div class="stack"><section class="panel"><div class="panel-head"><h2>最近上传任务</h2><a href="#upload">新建上传任务 ${icon('arrow')}</a></div>${tasks.length ? tasksTable(tasks.slice(0,6)) : empty('还没有上传任务','选择电脑中的田间照片，建立第一条监测记录。<br>田块、作物和拍摄时间都可以稍后补充。',uploadLink('创建首个任务'),'upload')}</section>
  <section class="panel"><div class="panel-head"><h2>照片入库记录</h2><span class="small muted">按实际上传日期 · 最近14个有记录日</span></div>${trend.length ? `<div class="panel-body"><div class="trend-caption">保存数量（张）</div><div class="trend">${trend.map(x=>`<div class="trend-item"><span>${x.count}</span><svg viewBox="0 0 30 100" width="30" height="100" aria-label="${esc(x.day)}：${x.count}张"><rect x="3" y="${100-Math.round(x.count/max*90)}" width="24" height="${Math.round(x.count/max*90)}" rx="3" fill="#22d3ee" stroke="none"/></svg><span>${esc(x.day.slice(5))}</span></div>`).join('')}</div></div>` : empty('等待第一张照片入库','上传后这里将展示实际记录，不使用模拟趋势。','','calendar')}</section></div>
  <div class="stack"><section class="panel"><div class="panel-head"><h2>作物与模型</h2><a href="#models">管理</a></div><div class="panel-body">${config.crops.filter(c=>c.supported).map(c=>`<div class="crop-row"><div class="crop-symbol ${c.id}">${icon('leaf')}</div><div><div class="crop-name">${esc(c.name)}</div><small>${c.labels.length} 个原始类别</small></div>${badge(config.model_connected?'YOLOv8 已接入':'未接入')}</div>`).join('')}<p class="side-note">作物识别 → 对应作物病害模型<br>${config.model_connected?'小规模实验版 · 查看模型页了解评估结果':'模型评估完成后接入真实预测服务。'}</p></div></section>
  <section class="panel"><div class="panel-head"><h2>本地工作流程</h2></div><div class="panel-body">${[['上传与归档','保存原图，关联田块或航拍批次'],['分析与人工复核',config.model_connected?'后台识别作物与病害，保留人工复核':'模型待接入，可先人工登记'],['创建处理通知','确认病害后生成站内任务']].map((x,i)=>`<div class="workflow"><span class="step-circle">${i+1}</span><div><strong>${x[0]}</strong><small>${x[1]}</small></div></div>`).join('')}<p class="side-note">支持本地照片导入与基地自动回传模拟。<br>设备未接入，药物与配比由人工确认。</p></div></section></div></div>`;
}
function tasksTable(tasks) {
  return `<div class="table-wrap"><table><thead><tr><th>任务 / 来源</th><th>照片保存</th><th>分析状态</th><th>上传时间</th><th></th></tr></thead><tbody>${tasks.map(t=>`<tr><td><button class="btn link-btn table-name" data-action="task" data-id="${t.id}">${esc(t.name)}</button><div class="table-sub"><span class="mono">TASK-${String(t.id).padStart(4,'0')}</span> · ${sourceLabels[t.source]} ${t.is_demo ? badge('模拟','demo'):''}</div></td><td>${t.saved} / ${t.total} 张${t.upload_failed ? `<div class="table-sub">${t.upload_failed} 张上传失败</div>`:''}</td><td>${t.analysis_failed ? badge(`${t.analysis_failed} 张分析失败`,'red') : t.total===0 ? badge('待上传') : t.waiting ? badge(`${t.waiting} 张等待模型`) : t.completed ? badge(`${t.completed} 张完成`,'green') : badge('待处理')}</td><td class="muted small">${esc(when(t.created_at))}</td><td><button class="btn link-btn" data-action="task" data-id="${t.id}">详情</button></td></tr>`).join('')}</tbody></table></div>`;
}
function fieldsPage() {
  return heading('田块与种植季','田块资料可按需完善；照片也可以在未登记田块时上传。',`<button class="btn primary" data-action="new-field">${icon('plus')}新建田块</button>`)
  + `<section class="panel"><div class="panel-head"><h2>田块档案</h2><span class="small muted">共 ${fields.length} 个田块</span></div>${fields.length ? `<div class="table-wrap"><table><thead><tr><th>田块名称</th><th>地区</th><th>登记作物</th><th>种植季</th><th>生育期</th><th>播种日期</th><th></th></tr></thead><tbody>${fields.map(f=>`<tr><td><strong>${esc(f.name)}</strong></td><td>${esc(f.region||'未填写')}<small class="table-sub">${f.latitude!==null&&f.longitude!==null?`${f.latitude}, ${f.longitude} · WGS84`:'天气定位待补充'}</small></td><td>${esc(cropName(f.crop))}</td><td>${esc(f.season||'未填写')}</td><td>${esc(f.growth_stage||'未填写')}</td><td>${esc(f.sown_at||'未填写')}</td><td><button class="btn link-btn" data-action="edit-field" data-id="${f.id}">编辑资料</button></td></tr>`).join('')}</tbody></table></div>` : empty('建立你的田块档案','先填写田块名称即可，地区、作物和种植季允许留空。','<button class="btn primary" data-action="new-field">'+icon('plus')+'新建田块</button>','field')}</section>`;
}
function editField(id) {
  const f = fields.find(x=>x.id===Number(id)) || {};
  openDialog(dialogHead(f.id?'编辑田块资料':'新建田块') + `<div class="dialog-body compact"><form id="field-form" data-id="${f.id||''}"><div class="form-grid">
  <label class="form-field full">田块名称<input name="name" required maxlength="100" placeholder="例如：东侧试验田" value="${esc(f.name)}"></label>
  <label class="form-field">所在地区<span class="optional">可选</span><input name="region" maxlength="100" placeholder="例如：河南省郑州市中牟县" value="${esc(f.region)}"></label>
  <label class="form-field">登记作物<span class="optional">可选</span><select name="crop">${cropOptions(f.crop,'暂不填写')}</select></label>
  <label class="form-field">种植季<span class="optional">可选</span><input name="season" maxlength="100" placeholder="例如：2026—2027 冬小麦" value="${esc(f.season)}"></label>
  <label class="form-field">生育期<span class="optional">可选</span><input name="growth_stage" maxlength="100" value="${esc(f.growth_stage)}" placeholder="按田间实际情况填写"></label>
  <label class="form-field">播种日期<span class="optional">可选</span><input name="sown_at" type="date" value="${esc(f.sown_at)}"></label>
  <label class="form-field">纬度（WGS84）<input name="latitude" type="number" step="any" min="-90" max="90" placeholder="例如：34.75" value="${esc(f.latitude)}"><small>天气定位使用实际田块坐标</small></label>
  <label class="form-field">经度（WGS84）<input name="longitude" type="number" step="any" min="-180" max="180" placeholder="例如：113.63" value="${esc(f.longitude)}"><small>请勿直接填入有偏移的地图坐标</small></label>
  <label class="form-field full">备注<span class="optional">可选</span><textarea name="note" rows="3" maxlength="500">${esc(f.note)}</textarea></label></div><p class="muted small top-space">修改田块资料不会覆盖已建任务中留存的登记作物。</p><div class="form-actions"><button type="button" class="btn" data-action="close-dialog">取消</button><button class="btn primary" type="submit">保存田块</button></div></form></div>`);
}

function uploadPage() {
  return heading('上传与航拍导入','保存田间原图，或接入外接摄像头实时模拟无人机图传与 AI 识别。',`<button class="btn blue" data-action="open-phone-pairing">${icon('drone')}手机模拟连接</button><a href="#routes" class="btn">${icon('image')}查看路由与照片</a>`)
  + `<div class="panel-tabs" role="tablist" aria-label="导入方式"><button role="tab" aria-selected="${uploadType==='local'}" data-action="upload-tab" data-type="local" class="${uploadType==='local'?'active':''}">${icon('upload')} 本地图片上传</button><button role="tab" aria-selected="${uploadType==='drone_import'}" data-action="upload-tab" data-type="drone_import" class="${uploadType==='drone_import'?'active':''}">${icon('drone')} 无人机航拍导入</button><button role="tab" aria-selected="${uploadType==='live_camera'}" data-action="upload-tab" data-type="live_camera" class="${uploadType==='live_camera'?'active':''}">${icon('image')} 实时无人机图传 (外接摄像头)</button></div>`
  + (uploadType==='live_camera' ? (typeof liveCameraShell === 'function' ? liveCameraShell() : '') : (
    (uploadType==='drone_import' ? '<div id="drone-return-root"></div>' : '')
  + `<div class="upload-layout"><div class="stack"><section class="panel"><div class="panel-head"><h2>选择${uploadType==='drone_import'?'航拍':''}照片</h2><span class="small muted">最多50张 / 单张20MB</span></div><div class="fg-upload-hint-bar ${uploadType==='drone_import'?'is-warn':''}">${icon(uploadType==='drone_import'?'drone':'info')}<span>${uploadType==='drone_import'?'手动航拍导入 · 实际无人机尚未接入，设备编号与批次可留空':'原图存储在本机，支持离线归档与自动触发 Agent 选模'}</span></div><input id="file-picker" type="file" accept=".jpg,.jpeg,.png,.webp" multiple hidden><div class="dropzone" id="dropzone" role="button" tabindex="0" aria-label="拖拽或选择照片">${icon('upload')}<h3>将照片拖到这里，或点击选择</h3><p>支持 JPG、JPEG、PNG、WebP 格式</p><span class="btn">${icon('plus')}选择${uploadType==='drone_import'?'航拍':''}照片</span><small>单张图片失败不影响其他照片保存</small></div><div id="upload-queue"></div><div class="upload-footer"><span id="queue-summary">尚未选择照片</span><div class="button-row"><button class="btn" data-action="reset-upload">新建一批</button><button class="btn primary" id="start-upload" data-action="start-upload">${icon('upload')}保存并建立任务</button></div></div></section>
  <section class="panel"><div class="panel-head"><h2>上传任务记录</h2><button class="btn link-btn" data-action="refresh-upload-tasks">刷新</button></div><div id="upload-tasks"><div class="loading">正在读取任务…</div></div></section></div>
  <div class="stack"><section class="panel"><div class="panel-head"><h2>本次照片信息</h2><span class="small muted">按需填写</span></div><div class="panel-body"><form id="upload-metadata"><div class="form-grid">
  <label class="form-field full"><span class="fg-label-row">任务名称<span class="optional">可选</span></span><input name="name" maxlength="100" placeholder="留空将按上传时间命名"></label>
  <label class="form-field full"><span class="fg-label-row">关联监测区域</span><select name="zone_id">${zoneOptions(zones[0]?.id || '')}</select></label>
  <label class="form-field"><span class="fg-label-row">登记作物<span class="optional">可选</span></span><select name="crop">${cropOptions(zones[0]?.crop || '')}</select></label>
  <label class="form-field"><span class="fg-label-row">照片来源</span><select name="source">${options(sourceLabels,uploadType==='drone_import'?'drone':'unknown')}</select></label>
  <label class="form-field full"><span class="fg-label-row">照片拍摄时间<span class="optional">可选 · 北京时间</span></span><input type="datetime-local" name="captured_at"></label>
  ${uploadType==='drone_import'?'<label class="form-field"><span class="fg-label-row">无人机编号<span class="optional">可选</span></span><input name="drone_id" maxlength="100" placeholder="可留空"></label><label class="form-field"><span class="fg-label-row">航拍批次<span class="optional">可选</span></span><input name="batch" maxlength="100" placeholder="可留空"></label>':''}
  <label class="check-label full"><input type="checkbox" name="auto_analyze" checked><span>保存后提交分析（自动识别作物与病害）</span></label>
  <label class="check-label full"><input type="checkbox" name="is_demo"><span>标记为模拟资料（从真实业务统计中排除）</span></label></div></form></div></section><section class="panel"><div class="panel-head"><h2>保存后的流程</h2></div><div class="panel-body"><ol class="help-list"><li>原图与上传记录保存至本机并关联任务。</li><li>自动识别作物并路由对应病害模型。</li><li>照片详情支持人工复核与确认处方通知。</li></ol></div></section></div></div>`
  ));
}
function phonePairingDialog() {
  const metadata = uploadMetadata || {};
  const addresses=config.phone_addresses||[];
  openDialog(dialogHead('手机模拟连接无人机') + `<div class="dialog-body compact"><div class="notice neutral">生成30分钟有效的手机拍摄入口。临时公网模式支持手机流量和任意 Wi-Fi；照片自动进入本系统的航拍任务。</div><form id="phone-pairing-form"><div class="form-grid"><label class="form-field full">连接方式<select name="connection_mode"><option value="${config.phone_public_origin?'public':'lan'}">${config.phone_public_origin?'临时公网 · 手机流量 / 任意 Wi-Fi':'局域网 · 同一 Wi-Fi'}</option>${config.phone_public_origin?'<option value="lan">局域网 · 同一 Wi-Fi</option>':''}</select><small>${config.phone_public_origin?'公网入口已就绪。':'跨网络演示请先运行 start-public-phone.ps1，再刷新本页面。'}</small></label><label class="form-field full">手机航拍任务名称<input name="name" maxlength="100" placeholder="例如：东侧麦田手机补拍"></label><label class="form-field">电脑局域网地址<select name="host_ip" ${addresses.length?'':'disabled'}>${addresses.length?addresses.map((ip,i)=>`<option value="${esc(ip)}" ${i===0?'selected':''}>${esc(ip)}${ip.startsWith('192.168.')?' · 常见 Wi-Fi 地址':''}</option>`).join(''):'<option value="">没有检测到局域网地址</option>'}</select><small>选择手机能访问的 Wi‑Fi IPv4 地址。</small></label><label class="form-field">关联监测区域<select name="zone_id">${zoneOptions(metadata.zone_id || zones[0]?.id || '')}</select></label><label class="form-field">登记作物<select name="crop">${cropOptions(metadata.crop || zones[0]?.crop || '','自动使用区域作物')}</select></label><label class="form-field">无人机 / 手机编号<input name="drone_id" maxlength="100" value="PHONE-SIM" placeholder="PHONE-SIM"></label><label class="form-field">航拍批次<input name="batch" maxlength="100" placeholder="例如：PHONE-20261124"></label><label class="check-label full"><input type="checkbox" name="is_demo" ${metadata.is_demo?'checked':''}><span>标记为模拟资料<br><small>模拟数据不计入真实业务统计。</small></span></label></div><div class="form-actions"><button type="button" class="btn" data-action="close-dialog">取消</button><button class="btn primary" type="submit" ${addresses.length||config.phone_public_origin?'':'disabled'}>${icon('drone')}生成手机连接</button></div></form></div>`);
}
let phonePairingTimer;
function phonePairingResult(data) {
  clearInterval(phonePairingTimer);
  openDialog(dialogHead('手机扫码连接') + `<div class="dialog-body compact"><div class="notice">${icon('check')}<div class="notice-text"><strong>用手机相机扫描二维码</strong><p>${data.connection_mode==='public'?'支持手机流量或任意 Wi-Fi，无需同一局域网。':'手机和电脑需连接同一 Wi-Fi。'}连接约30分钟后过期。</p></div></div><div id="phone-pairing-live" class="phone-pairing-status">等待手机上传 · 0 张已保存</div><div class="phone-qr-wrap"><img class="phone-qr" src="${esc(data.qr_url)}" alt="手机上传连接二维码"><span class="small muted">扫码打开手机航拍照片上传页</span></div><label class="form-field">手机上传地址<input id="phone-pairing-url" readonly value="${esc(data.url)}"></label><div class="button-row top-space"><button class="btn" data-action="copy-phone-url">复制地址</button><button class="btn danger" data-action="revoke-phone-pairing" data-id="${data.id}" data-hold-confirm="800" data-hold-hint="高危操作：请长按 0.8 秒断开手机连接">断开连接<span class="fg-hold-badge">长按</span></button><button class="btn" data-action="close-dialog">关闭</button></div><p class="small muted top-space">任务 #${data.task_id} 已建立。上传数量自动更新，可在“上传任务记录”查看照片。</p></div>`);
  phonePairingTimer=setInterval(async()=>{
    const element=$('#phone-pairing-live');if(!dialog.open||!element){clearInterval(phonePairingTimer);return;}
    try{const value=await api(`/api/phone-pairings/${data.id}`);element.textContent=value.active?`连接有效 · ${value.uploaded} 张已保存${value.failed?' · '+value.failed+' 张失败':''}`:'连接已到期或撤销';if(!value.active)clearInterval(phonePairingTimer);}catch(error){element.textContent=error.message;}
  },2500);

}
function syncQueueIndices() {
  const list = $('#upload-queue-list');
  if (!list) return;
  [...list.querySelectorAll(':scope > .queue-item')].forEach((row, idx) => {
    row.dataset.queueIdx = String(idx);
    const badgeEl = row.querySelector('.fg-queue-order');
    if (badgeEl) badgeEl.textContent = String(idx + 1);
    const img = row.querySelector('img[data-preview]');
    if (img) img.dataset.preview = String(idx);
    const rmBtn = row.querySelector('[data-action="remove-file"]');
    if (rmBtn) rmBtn.dataset.index = String(idx);
  });
}
function drawQueue() {
  const element = $('#upload-queue');
  if (!element) return;
  const gripSvg = window.fgDrag?.GRIP_SVG || '';
  const sortHint = queue.length > 1 && !uploading ? '<span class="fg-sort-hint">可拖拽手柄或按 ↑↓ 调整识别顺序</span>' : '';
  element.innerHTML = queue.length
    ? `<div class="queue-heading"><span>本次队列 · ${queue.length} 张</span>${sortHint}<span>${uploadTaskId ? '任务 #' + uploadTaskId : '尚未入库'}</span></div><div id="upload-queue-list" class="fg-sortable-list">` +
      queue.map((q, i) => `<div class="queue-item fg-sortable-item" data-queue-idx="${i}" data-saved="${q.saved ? '1' : '0'}">${!q.saved && !uploading ? `<button type="button" class="fg-drag-handle" aria-label="拖动或按上下键调整 ${esc(q.file.name)} 顺序" title="拖动或按 ↑↓ 调整顺序">${gripSvg}</button>` : ''}<span class="fg-queue-order">${i + 1}</span>${q.url ? `<img src="${q.url}" alt="所选照片预览" data-preview="${i}">` : `<span class="queue-placeholder">${icon('image')}</span>`}<div class="queue-info"><strong>${esc(q.file.name)}</strong><small>${(q.file.size / 1024 / 1024).toFixed(2)} MB · ${esc(q.status || '待上传')}</small>${q.error ? `<small class="error-text">${esc(q.error)}</small>` : ''}</div>${q.photoId ? `<button class="btn link-btn" data-action="photo" data-id="${q.photoId}">详情</button>` : ''}${!q.saved && !uploading ? `<button class="icon-button" aria-label="移除 ${esc(q.file.name)}" data-action="remove-file" data-index="${i}">${icon('close')}</button>` : ''}</div>`).join('') +
      '</div>'
    : '';
  const listEl = $('#upload-queue-list');
  if (listEl && window.fgDrag?.makeSortable) {
    window.fgDrag.makeSortable(listEl, {
      itemSelector: '.queue-item',
      handleSelector: '.fg-drag-handle',
      canDrag: el => !uploading && el.dataset.saved !== '1',
      onReorder: (from, to) => {
        if (from === to || from < 0 || to < 0 || from >= queue.length || to >= queue.length) return;
        const [moved] = queue.splice(from, 1);
        queue.splice(to, 0, moved);
        syncQueueIndices();
      },
    });
  }
  const sumEl = $('#queue-summary');
  const nextSummary = queue.length ? `${queue.filter(q=>q.saved).length} / ${queue.length} 张已保存` : '尚未选择照片';
  if (sumEl) {
    if (window.fgMotion?.rollNumber && queue.length) window.fgMotion.rollNumber(sumEl, nextSummary, { key: 'upload-queue-summary' });
    else sumEl.textContent = nextSummary;
  }
  $('#start-upload').disabled = uploading || !queue.some(q=>!q.saved && !q.invalid);
  $('#start-upload').innerHTML = uploading ? `${icon('clock')}正在保存…` : `${icon('upload')}${uploadTaskId ? '重试未保存项' : '保存并建立任务'}`;
  $$('#upload-metadata input, #upload-metadata select').forEach(x=>{x.disabled=!!uploadTaskId || uploading;});
}
function addFiles(files) {
  if (uploading) return;
  const prevLen = queue.length;
  for (const file of files) {
    if (queue.length >= 50) { toast('每批最多选择50张照片',true); break; }
    if (queue.some(q=>q.file.name===file.name && q.file.size===file.size && q.file.lastModified===file.lastModified)) continue;
    const invalid = file.size > 20*1024*1024 || !/\.(jpg|jpeg|png|webp)$/i.test(file.name);
    queue.push({file,url:invalid?null:URL.createObjectURL(file),invalid,error:invalid?'格式不支持或大小超过20MB，请移除后重新选择':null});
  }
  drawQueue();
  if (queue.length > prevLen && window.fgMotion?.staggerEnter) {
    const added = $$('#upload-queue-list > .queue-item').slice(prevLen);
    window.fgMotion.staggerEnter(added, 6, 28);
  }
}
function resetUpload() {
  queue.forEach(q=>{if(q.url)URL.revokeObjectURL(q.url);});
  queue=[];uploadTaskId=null;uploadMetadata={};
}
function bindUpload() {
  const dropzone = $('#dropzone');
  $('#file-picker').addEventListener('change',event=>{addFiles(event.target.files);event.target.value='';});
  dropzone.addEventListener('click',()=>$('#file-picker').click());
  dropzone.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('#file-picker').click();}});
  if (window.fgDrag?.enhanceDropzone) {
    window.fgDrag.enhanceDropzone(dropzone, { onDropFiles: addFiles });
  } else {
    dropzone.addEventListener('dragover',event=>{event.preventDefault();dropzone.classList.add('dragging');});
    dropzone.addEventListener('dragleave',()=>dropzone.classList.remove('dragging'));
    dropzone.addEventListener('drop',event=>{event.preventDefault();dropzone.classList.remove('dragging');addFiles(event.dataTransfer.files);});
  }
  $('#upload-metadata [name=zone_id]')?.addEventListener('change',event=>{
    const zone=zones.find(z=>String(z.id)===event.target.value);
    $('#upload-metadata [name=crop]').value=zone?.crop || '';
  });
  for (const [key,value] of Object.entries(uploadMetadata)) {
    const input=$(`#upload-metadata [name="${key}"]`);
    if(input){if(input.type==='checkbox')input.checked=value;else input.value=value;}
  }
  const rememberMetadata=()=>{
    $$('#upload-metadata input, #upload-metadata select').forEach(input=>{
      uploadMetadata[input.name]=input.type==='checkbox'?input.checked:input.value;
    });
  };
  $('#upload-metadata').addEventListener('input',rememberMetadata);
  $('#upload-metadata').addEventListener('change',rememberMetadata);
  drawQueue();
  loadUploadTasks();
}
async function loadUploadTasks() {
  try {
    const tasks = await api('/api/tasks?scope=all');
    if ($('#upload-tasks')) $('#upload-tasks').innerHTML = tasks.length ? tasksTable(tasks.slice(0,12)) : empty('还没有导入记录','保存照片后，这里会显示任务与状态。','','upload');
  } catch(error) { toast(error.message,true); }
}
async function startUpload() {
  if (uploading || !queue.some(q=>!q.saved && !q.invalid)) return;
  const form = $('#upload-metadata');
  if (!form.reportValidity()) return;
  const metadata = formObject(form);
  metadata.is_demo = form.elements.is_demo.checked;
  metadata.auto_analyze = form.elements.auto_analyze.checked;
  metadata.zone_id = metadata.zone_id || null;
  metadata.import_type=uploadType;
  uploading=true;
  drawQueue();
  try {
    if (!uploadTaskId) uploadTaskId = (await api('/api/tasks',{method:'POST',body:metadata})).id;
    for (const q of queue.filter(x=>!x.saved && !x.invalid)) {
      q.status='上传中';q.error=null;drawQueue();
      const data = new FormData();data.append('file',q.file);
      if(q.photoId)data.append('retry_id',q.photoId);
      try {
        const result=await api(`/api/tasks/${uploadTaskId}/photos`,{method:'POST',body:data});
        q.saved=true;q.photoId=result.id;q.status=result.duplicate?'重复文件已合并':'上传成功 · 已入库';
      } catch(error) { q.status='上传失败';q.error=error.message;q.photoId=error.data?.id || q.photoId; }
      drawQueue();
    }
    const saved=queue.filter(q=>q.saved).length;
    toast(`任务 #${uploadTaskId}：${saved} / ${queue.length} 张已保存。${saved<queue.length?'未保存项可重试或重选文件。':'可以进入照片详情人工复核。'}`);
    await loadUploadTasks();
  } catch(error) { toast(error.message,true); }
  finally { uploading=false;drawQueue(); }
}

async function photosPage(reviewOnly, embedded = false) {
  const filters = {...photoFilters,scope,page:photoPage};
  if (reviewOnly) filters.review_status='unreviewed';
  const params=new URLSearchParams(Object.entries(filters).filter(([,v])=>v!==''&&v!=null));
  const result=await api(`/api/photos?${params}`);
  selected = new Set([...selected].filter(id=>result.items.some(p=>p.id===id)));
  const regions=[...new Set(fields.map(f=>f.region).filter(Boolean))];
  const labels=[...new Set(config.crops.filter(c=>!photoFilters.crop||c.id===photoFilters.crop).flatMap(c=>c.labels))];
  return (embedded ? scopeNotice() : heading(reviewOnly?'人工复核':'照片库',reviewOnly?'查看模型候选并确认或修正；判断不清时要求补拍。':'查看原图、上传来源和分析状态，每一次复核都保留记录。',uploadLink(),true))
  + `<form id="photo-filters" class="toolbar"><input name="q" type="search" placeholder="搜索文件名、任务名或照片编号" aria-label="搜索照片" value="${esc(photoFilters.q)}"><select name="crop" aria-label="筛选作物">${cropOptions(photoFilters.crop,'全部作物')}</select><select name="source" aria-label="筛选来源">${options(sourceLabels,photoFilters.source,'全部来源')}</select><select name="analysis_status" aria-label="筛选分析状态">${options(analysisLabels,photoFilters.analysis_status,'全部分析状态')}</select>${reviewOnly?'':`<select name="review_status" aria-label="筛选复核状态">${options(reviewLabels,photoFilters.review_status,'全部复核状态')}</select>`}<select name="region" aria-label="筛选地区">${options(Object.fromEntries(regions.map(x=>[x,x])),photoFilters.region,'全部地区')}</select><select name="label" aria-label="筛选人工病害结论">${options(Object.fromEntries(labels.map(x=>[x,x])),photoFilters.label,'全部人工结论')}</select><label>拍摄起始<input name="captured_from" type="date" value="${esc(photoFilters.captured_from)}"></label><label>拍摄截至<input name="captured_to" type="date" value="${esc(photoFilters.captured_to)}"></label><label>上传起始<input name="uploaded_from" type="date" value="${esc(photoFilters.uploaded_from)}"></label><label>上传截至<input name="uploaded_to" type="date" value="${esc(photoFilters.uploaded_to)}"></label><button class="btn" type="submit">${icon('search')}筛选</button><button class="btn link-btn" type="button" data-action="clear-filters">重置</button></form>
  <div class="library-controls"><div class="inline-gap"><label class="check-label"><input type="checkbox" data-action="select-all" aria-label="选择本页全部照片" ${result.items.length&&result.items.every(p=>selected.has(p.id))?'checked':''}>共 ${result.total} 张</label><span id="selected-count">已选 ${selected.size} 张</span><button class="btn" data-action="batch-analyze" ${selected.size?'':'disabled'}>${icon('model')}提交分析</button><button class="btn danger" data-action="batch-delete" data-hold-confirm="800" data-hold-hint="高危删除：请长按 0.8 秒直接删除所选照片" ${selected.size?'':'disabled'}>${icon('trash')}删除所选<span class="fg-hold-badge">长按</span></button></div><div class="segmented"><button aria-label="缩略图视图" class="${photoView==='grid'?'active':''}" data-action="view-grid">${icon('dashboard')}</button><button aria-label="列表视图" class="${photoView==='list'?'active':''}" data-action="view-list">${icon('list')}</button></div></div>
  ${result.items.length ? photoView==='grid' ? `<div class="photo-grid">${result.items.map(p=>`<article class="photo-card"><input type="checkbox" class="photo-select" aria-label="选择 ${esc(p.filename)}" data-photo-select="${p.id}" ${selected.has(p.id)?'checked':''}><button class="photo-open" data-action="photo" data-id="${p.id}">${p.upload_status==='success'?`<img class="photo-image" src="/api/photos/${p.id}/image" alt="${esc(p.filename)}" loading="lazy">`:`<div class="photo-image empty-state">${icon('image')}<p>上传失败 · 可重选文件</p></div>`}<div class="photo-content"><strong>${esc(p.filename)}</strong><small>${esc(cropName(p.registered_crop))} · ${esc(p.field_name||'未关联区域')}</small><div class="photo-badges">${analysisBadge(p)}${p.is_demo?badge('模拟','demo'):reviewBadge(p.review_status)}</div></div></button><div class="photo-card-actions"><button class="btn link-btn danger" data-action="delete-photo" data-id="${p.id}" data-hold-confirm="800" data-hold-hint="高危删除：请长按 0.8 秒删除该照片">${icon('trash')}删除照片<span class="fg-hold-badge">长按</span></button></div></article>`).join('')}</div>` : `<section class="panel"><div class="table-wrap"><table><thead><tr><th></th><th>照片</th><th>作物 / 田块</th><th>来源</th><th>分析</th><th>复核</th><th>拍摄时间</th><th>上传时间</th><th>操作</th></tr></thead><tbody>${result.items.map(p=>`<tr><td><input type="checkbox" aria-label="选择 ${esc(p.filename)}" data-photo-select="${p.id}" ${selected.has(p.id)?'checked':''}></td><td><button class="btn link-btn" data-action="photo" data-id="${p.id}">${esc(p.filename)}</button>${p.is_demo?badge('模拟','demo'):''}<div class="table-sub">PHOTO-${p.id} · ${esc(p.task_name)}</div></td><td>${esc(cropName(p.registered_crop))}<div class="table-sub">${esc(p.field_name||'未关联区域')}</div></td><td>${sourceLabels[p.source]}</td><td>${analysisBadge(p)}</td><td>${reviewBadge(p.review_status)}</td><td class="small muted">${esc(when(p.captured_at))}</td><td class="small muted">${esc(when(p.created_at))}</td><td><button class="btn link-btn danger" data-action="delete-photo" data-id="${p.id}" data-hold-confirm="800" data-hold-hint="高危删除：请长按 0.8 秒删除该照片">长按删除</button></td></tr>`).join('')}</tbody></table></div></section>` : `<section class="panel">${empty(reviewOnly?'没有符合条件的待复核照片':'还没有符合条件的照片','可以调整筛选条件，或上传一批新的田间照片。',uploadLink())}</section>`}
  <div class="pagination"><button class="btn" data-action="photo-prev" ${result.page<=1?'disabled':''}>上一页</button><span>第 ${result.page} / ${result.pages} 页</span><button class="btn" data-action="photo-next" ${result.page>=result.pages?'disabled':''}>下一页</button></div>`;
}
function updateSelectedCount() {
  const el = $('#selected-count');
  const txt = `已选 ${selected.size} 张`;
  if (el) {
    if (window.fgMotion?.rollNumber) window.fgMotion.rollNumber(el, txt, { key: 'photo-selected-count' });
    else el.textContent = txt;
  }
  $('[data-action=batch-analyze]').disabled=!selected.size;
  $('[data-action=batch-delete]').disabled=!selected.size;
}

async function showTask(id) {
  const task=await api(`/api/tasks/${id}`);
  openDialog(dialogHead(`上传任务 #${id} · ${task.name}`) + `<div class="dialog-body"><div class="inline-gap bottom-space">${badge('本地上传渠道','blue')}${task.import_type==='drone_import'?badge('航拍导入 · 设备未接入'):''}${task.is_demo?badge('模拟资料','demo'):badge('真实业务')}<span class="small muted">${sourceLabels[task.source]} · ${esc(when(task.created_at))}</span></div><dl class="detail-meta"><dt>监测区域</dt><dd>${esc(zones.find(z=>z.id===task.zone_id)?.name || fields.find(f=>f.id===task.field_id)?.name || '未关联')}</dd><dt>登记作物</dt><dd>${esc(cropName(task.crop))}</dd><dt>拍摄时间</dt><dd>${esc(when(task.captured_at))}</dd>${task.import_type==='drone_import'?`<dt>无人机编号</dt><dd>${esc(task.drone_id||'未提供')}</dd><dt>航拍批次</dt><dd>${esc(task.batch||'未提供')}</dd>`:''}</dl><div class="button-row bottom-space"><button class="btn" data-action="retry-task" data-id="${id}">${icon('retry')}重试未完成分析</button><span class="small muted">上传失败的照片需在详情中重选文件。</span></div><section class="panel">${task.photos.length?`<div class="table-wrap"><table><thead><tr><th>照片</th><th>上传状态</th><th>分析状态</th><th>复核</th><th></th></tr></thead><tbody>${task.photos.map(p=>`<tr><td>${esc(p.filename)}</td><td>${badge(p.upload_status==='success'?'保存成功':'上传失败',p.upload_status==='success'?'green':'red')}</td><td>${analysisBadge(p)}</td><td>${reviewBadge(p.review_status)}</td><td><button class="btn link-btn" data-action="photo" data-id="${p.id}">打开详情</button></td></tr>`).join('')}</tbody></table></div>`:empty('任务已建立，尚无照片','在上传页面继续保存照片。','','upload')}</section><details class="top-space"><summary class="small muted">任务追溯记录（${task.events.length}）</summary>${timeline(task.events)}</details></div>`);
}
function timeline(events) { return `<div class="timeline">${events.map(e=>`<div class="timeline-item"><small>${esc(when(e.created_at))} · ${esc(e.kind)}</small><p>${esc(e.detail)}</p></div>`).join('')}</div>`; }
function labelsFor(crop, current = '') {
  return '<option value="">选择人工判断类别</option>' + (config.crops.find(c=>c.id===crop)?.labels||[]).map(label=>`<option value="${esc(label)}" ${label===current?'selected':''}>${esc(label)}</option>`).join('');
}
async function showPhoto(id) {
  const p = await api(`/api/photos/${id}`);
  const last=p.predictions[0], review=p.reviews[0];
  const initialCrop=review?.crop || last?.crop || p.registered_crop || '';
  const candidates=last?.payload?.disease_candidates || [];
  const sorted=[...candidates].sort((a,b)=>b.confidence-a.confidence);
  const initialLabel=review?.label || sorted[0]?.label || '';
  const sev = p.severity;
  const boxes = sev?.overlay_json?.detections || last?.payload?.detections || [];
  const overlayHtml = boxes.length ? `<svg class="photo-overlay-svg" viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-label="病斑检测框叠加">${boxes.map(b => {
    let [x1,y1,x2,y2] = b.bbox || [0,0,0,0];
    if (Math.max(x1, y1, x2, y2) > 1.01) {
      const iw = Number(p.width) || 1000, ih = Number(p.height) || 1000;
      x1 /= iw; x2 /= iw; y1 /= ih; y2 /= ih;
    }
    const rx = (x1 * 1000).toFixed(1), ry = (y1 * 1000).toFixed(1);
    const rw = Math.max(20, (x2 - x1) * 1000).toFixed(1), rh = Math.max(20, (y2 - y1) * 1000).toFixed(1);
    const tagY = Math.max(30, y1 * 1000);
    const text = `${esc(b.label)} ${(Number(b.confidence||0)*100).toFixed(0)}%`;
    return `<g><rect class="photo-overlay-rect" x="${rx}" y="${ry}" width="${rw}" height="${rh}" rx="6"/><rect class="photo-overlay-label-bg" x="${rx}" y="${(tagY - 30).toFixed(1)}" width="${Math.min(360, Math.max(120, text.length * 18))}" height="30" rx="4"/><text class="photo-overlay-label-txt" x="${(Number(rx) + 8).toFixed(1)}" y="${(tagY - 8).toFixed(1)}">${text}</text></g>`;
  }).join('')}</svg>` : '';
  openDialog(dialogHead(`照片 #${id} · ${p.filename}`) + `<div class="dialog-body"><div class="inline-gap bottom-space">${analysisBadge(p)}${reviewBadge(p.review_status)}${sev ? badge(`严重度 ${sev.severity_level}级 · ${sev.grade_label}`, sev.severity_level>=3?'red':sev.severity_level>=1?'yellow':'green') : ''}${p.is_demo?badge('模拟资料','demo'):badge('真实业务')}<button class="btn danger delete-detail" data-action="delete-photo" data-id="${id}" data-hold-confirm="800" data-hold-hint="高危删除：请长按 0.8 秒删除该照片">${icon('trash')}删除照片<span class="fg-hold-badge">长按</span></button></div><div class="detail-grid"><div>${p.upload_status==='success'?`<div class="photo-overlay-wrap"><img id="detail-photo-img" class="detail-photo" data-orig-src="/api/photos/${id}/image" data-explain-src="/api/photos/${id}/explain.jpg" data-mode="orig" src="/api/photos/${id}/image" alt="${esc(p.filename)}">${overlayHtml}</div><dl class="detail-meta"><dt>原始文件</dt><dd>${esc(p.filename)}</dd><dt>像素 / 大小</dt><dd>${p.width} × ${p.height} / ${(p.size/1024/1024).toFixed(2)} MB</dd><dt>关联任务</dt><dd><button class="btn link-btn" data-action="task" data-id="${p.task_id}">#${p.task_id} ${esc(p.task_name)}</button></dd><dt>监测区域 / 地区</dt><dd>${esc(p.field_name||'未关联')} / ${esc(p.region||'未提供')}</dd><dt>登记作物</dt><dd>${esc(cropName(p.registered_crop))}</dd>${sev?`<dt>病斑面积占比</dt><dd>${(Number(sev.lesion_area_ratio||0)*100).toFixed(1)}% · 检出 ${sev.detection_count||0} 处</dd>`:''}<dt>拍摄来源</dt><dd>${sourceLabels[p.source]} · 本地上传渠道</dd><dt>上传时间</dt><dd>${esc(when(p.created_at))}</dd></dl><div class="v2-row"><a href="/api/photos/${id}/image?download=1" class="btn">${icon('download')}下载原图</a><button type="button" class="btn" id="toggle-gradcam-btn" data-action="toggle-gradcam">查看 Grad-CAM 热力图</button></div>`:`<div class="panel">${empty('照片尚未保存',esc(p.error||'上传失败'),'','image')}<div class="panel-body"><form id="retry-upload-form" data-id="${id}" data-task="${p.task_id}"><label class="form-field">重新选择图片<input type="file" name="file" required accept=".jpg,.jpeg,.png,.webp"></label><button class="btn primary top-space" type="submit">重试上传到原任务</button></form></div></div>`}<details class="top-space"><summary class="small muted">照片追溯记录（${p.events.length}）</summary>${timeline(p.events)}</details></div><div>
  <section class="detail-section"><h3>模型分析 ${last?`<span class="mono">${esc(last.model_version)}</span>`:''}</h3><div class="inner">${p.error?`<div class="form-error">${esc(p.error)}</div>`:''}${last ? `<div class="prediction"><strong>作物：${esc(cropName(last.crop))}</strong><div class="candidate"><span>作物置信度</span><span>${(last.confidence*100).toFixed(1)}%</span></div><div class="mono">${esc(when(last.created_at))} · 版本 ${esc(last.model_version)}</div>${sorted.map(c=>`<div class="candidate"><span>${esc(c.label)}</span><span>${(c.confidence*100).toFixed(1)}%</span></div>`).join('')}<p class="muted small top-space">${esc(p.review_reason||'模型输出需人工确认')}。置信度不表示病情严重程度。</p></div>`:`<div class="notice neutral">${icon('model')}<div class="notice-text"><strong>${p.upload_status==='failed'?'请先保存照片':'等待模型'}</strong><p>尚无模型预测。未生成作物识别、病害结论或置信度。</p></div></div>`}${p.upload_status==='success'?`<button class="btn top-space" data-action="analyze" data-id="${id}">${icon('retry')}提交 / 重试分析</button>`:''}${p.predictions.length>1?`<details class="top-space"><summary class="small">历次模型输出（${p.predictions.length}）</summary>${p.predictions.map(pr=>`<div class="review-history"><span class="mono">${esc(pr.model_version)}</span> · ${esc(when(pr.created_at))}<p>${esc(cropName(pr.crop))} · ${esc(pr.payload.disease_candidates.map(c=>`${c.label} ${(c.confidence*100).toFixed(1)}%`).join(' / '))}</p></div>`).join('')}</details>`:''}</div></section>
  ${p.upload_status==='success'?`<section class="detail-section"><h3>人工复核与登记</h3><div class="inner"><form id="review-form" data-id="${id}"><div class="form-grid"><label class="form-field full">复核操作<select name="action"><option value="corrected">人工登记 / 修正类别</option>${last?'<option value="confirmed">确认模型首选结果</option>':''}<option value="uncertain">无法判断</option><option value="reshoot">要求补拍</option></select></label><label class="form-field">作物<select name="crop">${cropOptions(initialCrop,'请选择',true)}</select></label><label class="form-field">人工判断类别<select name="label">${labelsFor(initialCrop,initialLabel)}</select></label><label class="form-field full">复核人员<input name="reviewer" required maxlength="80" placeholder="请输入姓名"></label><label class="form-field full">备注<span class="optional">可选</span><textarea name="note" rows="2" maxlength="2000" placeholder="记录观察依据、需补充的信息或补拍要求"></textarea></label></div><p class="small muted top-space">人工记录独立保存，不覆盖模型原始输出。</p><div class="form-actions"><button class="btn primary" type="submit">${icon('check')}保存人工复核</button></div></form></div></section>`:''}
  ${review?`<section class="detail-section"><h3>复核记录（${p.reviews.length}）</h3><div class="inner">${p.reviews.map(r=>`<div class="review-history"><strong>${esc(r.reviewer)} · ${esc(reviewLabels[r.action])}</strong><p>${r.crop?esc(cropName(r.crop))+' / '+esc(r.label):'未给出病害结论'}</p><p>${esc(r.note||'未填写备注')}</p><small>${esc(when(r.created_at))} · ${r.prediction_id?'关联预测 #'+r.prediction_id:'独立人工登记，无模型预测'}</small></div>`).join('')}</div></section><button class="btn blue" data-action="notify" data-id="${id}" ${['confirmed','corrected'].includes(review.action)&&review.label&&review.label!=='健康'?'':'disabled'}>${icon('bell')}按最新复核生成站内处理通知</button><p class="small muted top-space">药物品种和配比待人工确认。通知只保存在站内。</p>`:''}
  </div></div></div>`);
}

async function notificationsPage() {
  const data=await api(`/api/notifications?scope=${scope}`);
  return heading('配药通知','根据人工确认的病害建立站内任务，跟踪处理进度。',`<a href="#review" class="btn">${icon('review')}前往人工复核</a>`,true)
  + `<div class="notice neutral">${icon('bell')}<div class="notice-text"><strong>当前通知方式：站内处理任务</strong><p>仅在人工复核确认病害后创建。药物和配比由人员填写备注；配药平台、邮件和短信尚未接入。</p></div></div>`
  + (data.length?`<div class="notification-list">${data.map(n=>`<section class="panel notification-card"><div class="notification-top"><div><h2><span class="mono muted">NOTICE-${n.id}</span> ${esc(cropName(n.crop))} · ${esc(n.label)} ${n.is_demo?badge('模拟','demo'):''}</h2><small>${esc(n.field_name||'未关联区域')} · 复核人 ${esc(n.reviewer)} · ${esc(when(n.created_at))}</small></div><button class="btn" data-action="photo" data-id="${n.photo_id}">${icon('image')}关联照片</button></div><p class="small muted top-space">复核备注：${esc(n.review_note||'未填写')}</p>${!n.review_current?`<div class="notice warning">${icon('info')}<div class="notice-text"><strong>照片已有新的分析或复核记录</strong><p>这条通知保留原复核快照。继续处理前请打开照片详情核对最新记录。</p></div></div>`:''}<form class="notification-form notification-bottom" data-id="${n.id}"><label class="form-field status-field">处理状态<select name="status">${options(notificationLabels,n.status)}</select></label><label class="form-field">处理人员<input name="assignee" maxlength="80" placeholder="待分配" value="${esc(n.assignee)}"></label><label class="form-field">处理备注 / 人工配药记录<input name="note" maxlength="2000" placeholder="药物与配比待人工确认" value="${esc(n.note)}"></label><button class="btn primary" type="submit">保存进度</button></form><p class="small muted top-space">更新于 ${esc(when(n.updated_at))} · 关联复核 #${n.review_id}</p></section>`).join('')}</div>`:`<section class="panel">${empty('暂无站内处理任务','先在照片详情完成人工复核，再为确认的病害生成通知。<br>健康、无法判断和要求补拍的记录不会生成配药任务。','<a class="btn" href="#review">'+icon('review')+'前往人工复核</a>','bell')}</section>`);
}

function modelsPage() {
  const crops=config.crops.filter(c=>c.supported), drafts=config.crops.filter(c=>!c.supported);
  return heading('作物与模型','保留数据原始标签，模型训练和评估完成后再发布接入。',`<button class="btn" data-action="add-crop">${icon('plus')}添加作物</button>`)
  + `<div class="notice">${icon('model')}<div class="notice-text"><strong>${config.model_connected?'已配置模型适配器':'当前未配置真实预测服务'}</strong><p>未发布权重时不执行推理、不生成模型成绩。作物识别作为入口，随后路由至小麦、玉米或大豆专用模型。</p></div></div><div class="models-grid">${crops.map(c=>`<section class="panel model-card"><div class="crop-symbol ${c.id}">${icon('leaf')}</div><div class="model-title"><h2>${esc(c.name)}</h2>${badge(config.model_connected?'YOLOv8 已接入':'未接入')}</div><p>图像级分类 · ${c.labels.length} 个原始类别<br>病斑面积与严重度尚不在本期能力范围内。</p><dl><dt>发布版本</dt><dd>待配置</dd><dt>评估记录</dt><dd>待提交</dd><dt>分析状态</dt><dd>${config.model_connected?'以实际分析为准':'等待模型'}</dd></dl><div class="label-list">${c.labels.map(l=>`<span class="label-chip">${esc(l)}</span>`).join('')}</div></section>`).join('')}</div><section class="panel draft-list"><div class="panel-head"><h2>作物草稿</h2><button class="btn link-btn" data-action="add-crop">${icon('plus')}添加作物</button></div>${drafts.length?`<div class="table-wrap"><table><thead><tr><th>作物名称</th><th>病害字典</th><th>模型 / 评估</th><th>状态</th></tr></thead><tbody>${drafts.map(c=>`<tr><td>${esc(c.name)}</td><td>待配置</td><td>待配置</td><td>${badge('草稿 · 仅可归档')}</td></tr>`).join('')}</tbody></table></div>`:empty('为后续作物预留空入口','仅创建名称草稿；未配置类别与模型前，可以归档照片，不能执行分析。','<button class="btn" data-action="add-crop">'+icon('plus')+'添加作物草稿</button>','leaf')}</section><section class="panel top-space"><div class="panel-head"><h2>预测接口约定</h2></div><div class="panel-body"><div class="form-grid"><div><h3>输入</h3><p class="small muted">原图文件 + 可选登记作物。保留照片来源、田块和真实时间，模拟字段不参与推理。</p></div><div><h3>输出</h3><p class="small muted">作物类别、病害候选及置信度、模型版本、分析状态。未知类别、低置信度及登记冲突转人工复核。</p></div></div><p class="side-note">完整字段、校验和接入方式见项目中的 docs/model-contract.md。低置信度阈值须由实际评估确定。</p></div></section>`;
}
async function calendarPage() {
  calendarData=await api('/api/calendar',{cache:'no-store'});
  if(!Array.isArray(calendarData))throw new Error('日历接口返回格式不正确，请重启本地服务后重试。');
  // 旧进程仍可读取磁盘上的静态资料；恢复完整档案，不把未知数量伪装成0张。
  if(calendarData.some(r=>!r.profile?.henan_time)){
    const snapshot=await api('/static/disease-catalog.json?v=20261124.2',{cache:'no-store'});
    if(snapshot.schema_version!==2||!Array.isArray(snapshot.records))throw new Error('本地病害资料格式不完整，请重新启动系统。');
    const profiles=new Map(snapshot.records.map(r=>[`${r.crop}/${r.label}`,r.profile]));
    calendarData=calendarData.map(r=>({...r,profile:profiles.get(`${r.crop}/${r.label}`)||r.profile}));
  }
  if(calendarData.some(r=>!r.profile?.henan_time||!Number.isInteger(r.profile.sample_count)))throw new Error('病害资料尚未同步完整，请重新启动系统后重试。');
  return heading('病害档案与日历','收录数据集全部病害标签，查看典型症状、补拍要点与有来源的时间参考。')
  + `<div class="disease-overview">${[{id:'wheat',healthy:1000},{id:'corn',healthy:1036},{id:'soybean',healthy:315}].map(c=>{const records=calendarData.filter(r=>r.crop===c.id);const count=records.reduce((sum,r)=>sum+r.profile.sample_count,0);return `<section class="panel disease-summary"><h2>${esc(cropName(c.id))}<span>${records.length} 类病害</span></h2><p>${records.map(r=>esc(r.label)).join(' · ')}</p><small>病害 ${count.toLocaleString()} 张 · 健康 ${c.healthy.toLocaleString()} 张</small></section>`;}).join('')}</div>
  <div class="notice">${icon('info')}<div class="notice-text"><strong>17 类病害档案 · 观察、鉴别与拍摄指南</strong><p>已补充观察部位、症状档案、易混淆情况、补拍要点、参考来源和河南时间核查说明。共14,971张图片、20个类别（含3个健康类别），无独立虫害类别；数量未经去重，不等于合格训练样本数。病名别名仅供检索，原始训练标签不变。</p></div></div>
  <p class="disease-calendar-note">日历仅检索有来源的时间记录。目前有郑州2026年3项历史预报；一般观察阶段、用户提供的月份线索均单独保存在病害详情中，不作本年风险预测。</p>
  <form class="toolbar" id="calendar-filters"><label>资料年份<select name="year"><option>2026</option><option>2027</option><option>2025</option></select></label><label>地区<select name="region"><option value="all">河南 · 全部资料</option><option value="郑州">郑州</option><option value="周口">周口</option><option value="驻马店">驻马店</option><option value="商丘">商丘</option><option value="新乡">新乡</option><option value="许昌">许昌</option></select></label><label>作物<select name="crop">${cropOptions('','全部作物',true)}</select></label><label>生育期<input name="growth_stage" placeholder="可选；当前无经核实的阶段规则"></label><span class="small muted">地区、年份和月份仅筛选时间资料</span></form><section class="panel"><div class="panel-head"><h2 id="calendar-heading">2026 年资料日历</h2><span class="small muted">历史资料 · 按月查看</span></div><div class="calendar-strip">${Array.from({length:12},(_,i)=>`<button class="month ${i+1===currentMonth?'active':''}" data-action="month" data-month="${i+1}">${i+1}月<small>—</small></button>`).join('')}</div><div id="calendar-results" class="calendar-results"></div></section><section class="panel top-space"><div class="panel-head disease-heading"><div><h2>病害资料档案 <span id="disease-count" class="small muted"></span></h2><p class="subtext">按作物与关键词浏览，地区和年份不会隐藏病害档案；健康类别不列为病害。</p></div><label class="disease-search">搜索病害<input id="disease-search" type="search" placeholder="病名 / 参考名 / 症状" autocomplete="off"></label></div><div id="disease-records"></div></section>`;
}
function drawCalendar() {
  const form=$('#calendar-filters');if(!form)return;
  const filters=formObject(form),month=Number($('.month.active')?.dataset.month||currentMonth),year=Number(filters.year);
  $('#calendar-heading').textContent=`${year} 年资料日历 · ${month}月`;
  const list=calendarData.filter(r=>(!filters.crop||r.crop===filters.crop)&&(filters.region==='all'||!r.region||r.region===filters.region));
  const matches=list.filter(r=>r.source&&r.valid_year===year&&month>=Number(r.start.slice(5,7))&&month<=Number(r.end.slice(5,7)));
  $$('.month').forEach(b=>{$('small',b).textContent=list.some(r=>r.source&&r.valid_year===year&&Number(b.dataset.month)>=Number(r.start.slice(5,7))&&Number(b.dataset.month)<=Number(r.end.slice(5,7)))?'历史窗口':'—';});
  $('#calendar-results').innerHTML=matches.length?`<div class="notice warning">${icon('calendar')}<div class="notice-text"><strong>历史窗口：郑州 ${year} 年 ${matches.map(r=>esc(r.label)).join('、')}</strong><p>资料所述发生盛期为4月下旬至5月中旬。此处仅按月检索，不能解释为整月均有风险。${filters.growth_stage?'当前未收录经核实的生育期规则，不按输入阶段推断。':''}</p></div></div>`:`<div class="notice neutral">${icon('info')}<div class="notice-text"><strong>暂无足够资料判断</strong><p>所选地区、年份和月份没有适用的已核对窗口。${filters.growth_stage?'当前也没有经核实的生育期规则。':''}这不表示没有病害风险，请结合实际巡田与人工复核。</p></div></div>`;
  const query=($('#disease-search')?.value||'').trim().toLocaleLowerCase();
  const catalog=calendarData.filter(r=>(!filters.crop||r.crop===filters.crop)&&[r.label,r.profile.reference_name,r.profile.parts,r.profile.observation_stage,...r.profile.symptoms].join(' ').toLocaleLowerCase().includes(query));
  $('#disease-count').textContent=`${catalog.length} / ${calendarData.length} 类`;
  $('#disease-records').innerHTML=catalog.length?catalog.map(diseaseRecord).join(''):empty('未找到匹配的病害','调整作物或搜索病名、参考名、症状后重试。');
}

function diseaseRecord(r) {
  const p=r.profile;
  const time=p.henan_time;
  return `<article class="source-row disease-record"><div><h3>${esc(cropName(r.crop))} / ${esc(r.label)}</h3><p class="disease-reference">${esc(p.reference_name)}</p><div class="inline-gap">${badge('原始训练标签')}${badge(`${p.sample_count.toLocaleString()} 张图片`)}</div><p class="disease-mapping">${esc(p.mapping_note)}</p></div><div class="disease-body"><p><b>观察部位</b> ${esc(p.parts)}</p><h4 class="disease-section-title">症状档案</h4><ul class="disease-symptoms">${p.symptoms.map(s=>`<li>${esc(s)}</li>`).join('')}</ul><details><summary>查看易混淆情况、补拍要点与资料来源</summary><div class="disease-detail"><p><b>易混淆情况</b> ${esc(p.lookalikes)}</p><p><b>补拍要点</b> ${esc(p.capture_tip)}</p><p><b>观察阶段</b> ${esc(p.observation_stage)}</p><p class="side-note">${esc(p.scope)}</p><h4>症状参考来源</h4>${p.sources.map(s=>`<p><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)} ↗</a><br>${esc(s.publisher)} · 整理 ${esc(s.compiled_at)}<br>${esc(s.verification)}</p>`).join('')}<h4>河南时间资料</h4><p>${esc(time.summary)}</p>${r.source?`<div class="disease-history"><p class="source-window">已核实历史记录：${esc(r.region)} · ${r.valid_year}年 · ${esc(r.window_type)}：${esc(r.window)}</p><a href="${esc(r.source.url)}" target="_blank" rel="noopener noreferrer">${esc(r.source.title)} ↗</a><p>${esc(r.source.publisher)} · 发布 ${esc(r.source.published_at)} · 核对 ${esc(r.source.checked_at)}</p><p>${esc(r.note)}</p></div>`:'<p class="muted">本地月份、生育期和天气阈值未建立经核实的日历规则。</p>'}<details class="disease-submission"><summary>用户提供的资料线索 · 待核实</summary><div><p>${esc(p.submission.status)}</p><p><b>参考标题</b> ${p.submission.source_titles.map(esc).join('；')}</p><p><b>原时间线索</b> ${esc(time.submitted_claim)}</p><p>尚未取得对应原文的年份、区域或病名依据，未纳入日历。</p></div></details></div></details><p class="disease-time-note">${r.source?`时间资料：仅郑州 ${r.valid_year} 年历史参考`:'时间资料：河南适用窗口待补充'} · 用户线索单独标记</p></div></article>`;
}

document.addEventListener('error',event=>{
  if(event.target.matches?.('img[data-preview]')){
    const item=queue[Number(event.target.dataset.preview)];
    if(item?.url){URL.revokeObjectURL(item.url);item.url=null;drawQueue();}
  }
},true);

document.addEventListener('click',async event=>{
  const button=event.target.closest('[data-action]');
  if(!button||button.disabled)return;
  const action=button.dataset.action,id=Number(button.dataset.id);
  if(action==='scope'||action==='select-all')return;
  if(uploading&&!['close-dialog'].includes(action)){toast('正在保存照片，请等待本批完成');return;}
  try {
    if(action==='close-dialog')closeDialog();
    else if(action==='refresh'){window.fgMotion?.setButtonState(button,'loading','刷新中…');await render();}
    else if(action==='logout'){window.fgMotion?.setButtonState(button,'loading','退出中…');await api('/api/auth/logout',{method:'POST'});location.assign('/login');}
    else if(action==='delete-photo')await deletePhotosDirectly([id], button);
    else if(action==='batch-delete')await deletePhotosDirectly([...selected], button);
    else if(action==='cancel-delete'){if(deleteReturnPhoto)await showPhoto(deleteReturnPhoto);else closeDialog();}
    else if(action==='confirm-delete'){window.fgMotion?.setButtonState(button,'loading','删除中…');await api('/api/photos/delete',{method:'POST',body:{ids:deleteIds}});const count=deleteIds.length;for(const photoId of deleteIds){selected.delete(photoId);}queue=queue.filter(q=>!deleteIds.includes(q.photoId));closeDialog();deleteIds=[];deleteReturnPhoto=null;toast(`已删除 ${count} 张照片`);await render();}
    else if(action==='new-field')editField();
    else if(action==='edit-field')editField(id);
    else if(action==='photo')await showPhoto(id);
    else if(action==='task')await showTask(id);
    else if(action==='start-upload')await startUpload();
    else if(action==='remove-file'){const [q]=queue.splice(Number(button.dataset.index),1);if(q.url)URL.revokeObjectURL(q.url);drawQueue();}
    else if(action==='reset-upload'){resetUpload();await render();}
    else if(action==='upload-tab'){uploadType=button.dataset.type;resetUpload();await render();}
    else if(action==='refresh-upload-tasks'){window.fgMotion?.setButtonState(button,'loading','刷新中…');await loadUploadTasks();window.fgMotion?.setButtonState(button,'success','已刷新');}
    else if(action==='retry-task'){window.fgMotion?.setButtonState(button,'loading','重试中…');const r=await api(`/api/tasks/${id}/retry`,{method:'POST'});toast(r.message);await showTask(id);if(currentPage==='upload')await loadUploadTasks();}
    else if(action==='analyze'){window.fgMotion?.setButtonState(button,'loading','分析中…');const p=await api(`/api/photos/${id}/analyze`,{method:'POST'});toast(p.analysis_status==='waiting_model'?'模型尚未接入，照片继续等待；未生成预测':analysisLabels[p.analysis_status],p.analysis_status==='failed');await showPhoto(id);}
    else if(action==='notify'){window.fgMotion?.setButtonState(button,'loading','生成中…');const result=await api(`/api/photos/${id}/notifications`,{method:'POST'});toast(result.duplicate?'这条复核记录已有站内任务':'已生成站内处理任务 #'+result.id);closeDialog();location.hash='notifications';if(currentPage==='notifications')await render();}
    else if(action==='view-grid'||action==='view-list'){photoView=action==='view-grid'?'grid':'list';await render();}
    else if(action==='clear-filters'){photoFilters={};photoPage=1;selected.clear();await render();}
    else if(action==='photo-prev'||action==='photo-next'){photoPage+=action==='photo-prev'?-1:1;selected.clear();await render();}
    else if(action==='batch-analyze'){window.fgMotion?.setButtonState(button,'loading','提交中…');let failed=0;for(const photoId of selected){try{await api(`/api/photos/${photoId}/analyze`,{method:'POST'});}catch{failed++;}}toast(`${selected.size} 张已提交。${failed?failed+' 张提交失败，请检查照片状态。':config.model_connected?'请核对实际分析状态。':'缺少模型的照片继续等待。'}`,!!failed);await render();}
    else if(action==='month'){$$('.month').forEach(b=>b.classList.toggle('active',b===button));drawCalendar();}
    else if(action==='add-crop')openDialog(dialogHead('添加作物草稿')+'<div class="dialog-body compact"><form id="crop-form"><label class="form-field">作物名称<input name="name" required maxlength="40" placeholder="只创建名称，类别和模型保持待配置"></label><p class="small muted top-space">草稿作物可归档照片，尚不能执行分析。</p><div class="form-actions"><button type="button" class="btn" data-action="close-dialog">取消</button><button class="btn primary" type="submit">保存草稿</button></div></form></div>');
    else if(action==='open-phone-pairing')phonePairingDialog();
    else if(action==='copy-phone-url'){const input=$('#phone-pairing-url');input.select();if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(input.value);else document.execCommand('copy');window.fgMotion?.setButtonState(button,'success','已复制');toast('手机连接地址已复制');}
    else if(action==='revoke-phone-pairing'){window.fgMotion?.setButtonState(button,'loading','断开中…');await api(`/api/phone-pairings/${id}`,{method:'DELETE'});closeDialog();toast('手机连接已断开');}
  }catch(error){toast(error.message,true);window.fgMotion?.setButtonState(button,'error');}
});

document.addEventListener('input',event=>{
  if(event.target.id==='disease-search')drawCalendar();
});

document.addEventListener('change',async event=>{
  const input=event.target;
  if(input.dataset.action==='scope'){scope=input.value;sessionStorage.setItem('farmguard-scope',scope);photoPage=1;selected.clear();await render();}
  else if(input.dataset.photoSelect){const id=Number(input.dataset.photoSelect);if(input.checked)selected.add(id);else selected.delete(id);updateSelectedCount();}
  else if(input.dataset.action==='select-all'){$$('[data-photo-select]').forEach(x=>{x.checked=input.checked;const id=Number(x.dataset.photoSelect);if(input.checked)selected.add(id);else selected.delete(id);});updateSelectedCount();}
  else if(input.closest('#review-form')&&input.name==='crop')$('#review-form [name=label]').innerHTML=labelsFor(input.value);
  else if(input.closest('#review-form')&&input.name==='action'){
    const inactive=['uncertain','reshoot'].includes(input.value);
    $('#review-form [name=crop]').disabled=inactive;$('#review-form [name=label]').disabled=inactive;
  }
  else if(input.closest('#calendar-filters'))drawCalendar();
});

document.addEventListener('submit',async event=>{
  const form=event.target;
  if(!['field-form','photo-filters','review-form','retry-upload-form','crop-form','calendar-filters','phone-pairing-form'].includes(form.id)&&!form.classList.contains('notification-form'))return;
  event.preventDefault();
  const submit=$('button[type=submit]',form);if(submit)submit.disabled=true;
  try{
    if(form.id==='field-form'){
      await api(form.dataset.id?`/api/fields/${form.dataset.id}`:'/api/fields',{method:form.dataset.id?'PATCH':'POST',body:formObject(form)});
      closeDialog();toast('田块资料已保存');await render();
    }else if(form.id==='photo-filters'){
      photoFilters=formObject(form);photoPage=1;selected.clear();await render();
    }else if(form.id==='review-form'){
      await api(`/api/photos/${form.dataset.id}/reviews`,{method:'POST',body:formObject(form)});
      toast('人工复核已保存，原始模型记录保持可追溯');await showPhoto(form.dataset.id);
      if(['review','photos','overview'].includes(currentPage))await render();
    }else if(form.id==='retry-upload-form'){
      const data=new FormData(form);data.append('retry_id',form.dataset.id);
      const result=await api(`/api/tasks/${form.dataset.task}/photos`,{method:'POST',body:data});
      toast('照片已保存到原任务');await showPhoto(result.id);await render();
    }else if(form.id==='crop-form'){
      await api('/api/crops',{method:'POST',body:formObject(form)});config=await api('/api/config');closeDialog();toast('作物草稿已保存');await render();
    }else if(form.id==='phone-pairing-form'){
      const data=formObject(form);data.zone_id=data.zone_id||null;data.is_demo=form.elements.is_demo.checked;
      const pairing=await api('/api/phone-pairings',{method:'POST',body:data});phonePairingResult(pairing);
    }else if(form.classList.contains('notification-form')){
      await api(`/api/notifications/${form.dataset.id}`,{method:'PATCH',body:formObject(form)});toast('处理进度已保存');await render();
    }else if(form.id==='calendar-filters')drawCalendar();
  }catch(error){setFormError(form,error.message);}
  finally{if(submit)submit.disabled=false;}
});

$('#menu-toggle').innerHTML=icon('menu');
$('#brand-icon').innerHTML=icon('leaf');
$('#search-icon').innerHTML=icon('search');
$('#header-notifications').innerHTML=icon('bell');
$('#menu-toggle').addEventListener('click',()=>{const open=$('#sidebar').classList.toggle('open');$('#menu-toggle').setAttribute('aria-expanded',String(open));});
$('#header-notifications').addEventListener('click',()=>{if(!uploading)location.hash='closedloop';});
$('.skip-link').addEventListener('click',event=>{event.preventDefault();main.focus();});
$('#global-search').addEventListener('submit',event=>{event.preventDefault();if(uploading)return;photoFilters={q:$('input',event.target).value};photoPage=1;window.routesHubTab='photos';location.hash='routes';if(currentPage==='routes')render();});
$('#system-date').textContent=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'long',day:'numeric',weekday:'short'}).format(new Date());
renderNavigation();
document.addEventListener('click',event=>{
  const camBtn = event.target.closest('[data-action="toggle-gradcam"]');
  if (camBtn) {
    const img = $('#detail-photo-img');
    const svg = $('.photo-overlay-svg', dialog);
    if (!img) return;
    const toExplain = img.dataset.mode !== 'explain';
    img.dataset.mode = toExplain ? 'explain' : 'orig';
    img.src = toExplain ? `${img.dataset.explainSrc}?t=${Date.now()}` : img.dataset.origSrc;
    if (svg) svg.classList.toggle('is-hidden', toExplain);
    camBtn.textContent = toExplain ? '切回原图与病斑框' : '查看 Grad-CAM 热力图';
    return;
  }
  if(uploading&&event.target.closest('a[href^="#"]')){event.preventDefault();toast('照片正在保存，请稍候再切换页面');}
});
window.addEventListener('beforeunload',event=>{if(uploading){event.preventDefault();event.returnValue='';}});
window.addEventListener('hashchange',()=>{selected.clear();photoPage=1;if(!uploading)render();});
dialog.addEventListener('click',event=>{if(event.target===dialog){const box=dialog.getBoundingClientRect();if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)closeDialog();}});
function initializeWorkbench(){
  api('/api/config').then(value=>{
    config=value;
    if (config.user?.role) document.body.dataset.role = config.user.role;
    window.fgUser = config.user || null;
    renderNavigation();
    $('.footer > span:last-child').innerHTML='多区天气 API · ML适飞评分 · 插件路由 · 智能配药与 24h 闭环 · <a href="/api/docs" target="_blank">OpenAPI 接口文档</a>';
    return render();
  }).catch(error=>{main.innerHTML=`<div class="error-page">${esc(error.message)}，请刷新页面重试。</div>`;});
}
if(document.readyState==='complete')initializeWorkbench();
else document.addEventListener('DOMContentLoaded',initializeWorkbench,{once:true});
