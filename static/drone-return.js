'use strict';
let selectedReturnMission=null,returnRefreshTimer=null,returnBusy=false,returnPollBusy=false,lastReturnView='';

function droneReceiverShell(){
  return `<section class="panel base-receiver"><header class="base-receiver-head"><div class="base-orbit">${icon('drone')}</div><div><div class="header-kicker">BASE STATION / 自动回传</div><h2>拍摄结束，归航即归档</h2><p>一次准备照片，自动完成巡田演示、返航、回传与入库。</p></div><span class="badge demo">本地模拟 · 未连接飞控</span></header>
    <div class="base-receiver-body"><div class="base-setup"><form id="return-create-form"><h3>新建航拍回传任务</h3><div class="form-grid"><label class="form-field full">任务名称<input name="name" maxlength="100" placeholder="例如：区域1小麦返航巡检"></label><label class="form-field">关联监测区域<select name="zone_id">${zoneOptions(zones[0]?.id || '')}</select></label><label class="form-field">登记作物<select name="crop">${cropOptions(zones[0]?.crop || '')}</select></label><label class="form-field full">无人机编号<input name="drone_id" maxlength="100" value="DRONE-SIM-01"></label></div><p class="base-note">此入口创建模拟巡田回传任务，归档后自动触发模拟 Agent 选模与病情分级。</p><button class="btn primary" type="submit">${icon('plus')}创建回传任务</button></form></div><div class="base-workspace"><div id="return-mission-detail" aria-live="polite"><div class="loading">正在读取基地任务…</div></div><div id="return-mission-list"></div></div></div><div class="base-footer"><span class="connection-dot"></span><span>后台监测由本地服务负责 · 可切换页面或关闭网页 · 停止本地服务后暂停接收</span></div></section>`;
}
async function mountDroneReturns(){
  clearInterval(returnRefreshTimer);
  const root=document.getElementById('drone-return-root');if(!root)return;
  lastReturnView='';
  root.innerHTML=droneReceiverShell();
  root.querySelector('#return-create-form [name=zone_id]')?.addEventListener('change',event=>{
    const zone=zones.find(z=>String(z.id)===event.target.value);
    root.querySelector('#return-create-form [name=crop]').value=zone?.crop||'';
  });
  await refreshDroneReturns();
  returnRefreshTimer=setInterval(()=>{
    if(!document.getElementById('drone-return-root')){clearInterval(returnRefreshTimer);return;}
    if(!returnBusy)refreshDroneReturns();
  },1600);
}
async function refreshDroneReturns(){
  if(returnPollBusy)return;
  returnPollBusy=true;
  try{
    const result=await api('/api/drone-returns');
    const detail=document.getElementById('return-mission-detail');if(!detail)return;
    const missions=result.missions;
    if(!selectedReturnMission||!missions.some(m=>m.id===selectedReturnMission))selectedReturnMission=missions[0]?.id||null;
    const m=missions.find(m=>m.id===selectedReturnMission);
    const signature=JSON.stringify({selectedReturnMission,missions});
    if(lastReturnView===signature)return;
    lastReturnView=signature;
    const directoryOpen=detail.querySelector('.base-directory')?.open;
    detail.innerHTML=m?returnMissionDetail(m):`<div class="base-empty">${icon('drone')}<h3>基地已就绪，等待首个回传任务</h3><p>创建任务后选择机载照片，再开始巡田演示。也可直接监测指定接收目录。</p></div>`;
    if(directoryOpen&&detail.querySelector('.base-directory'))detail.querySelector('.base-directory').open=true;
    document.getElementById('return-mission-list').innerHTML=missions.length?`<div class="base-history"><span>最近回传任务</span>${missions.slice(0,5).map(x=>`<button type="button" class="base-history-row ${x.id===selectedReturnMission?'selected':''}" data-return-select="${esc(x.id)}"><span>${esc(x.name)}<small>TASK-${String(x.task_id).padStart(4,'0')} · ${esc(x.drone_id||'未登记设备')}</small></span><span>${esc(x.state_label)}<small>${x.saved} 张已入库${x.failed?' / '+x.failed+' 张待处理':''}</small></span></button>`).join('')}</div>`:'';
  }catch(error){lastReturnView='';const detail=document.getElementById('return-mission-detail');if(detail)detail.innerHTML=`<div class="notice warning">${esc(error.message)}<button class="btn" type="button" data-return-refresh>重新连接</button></div>`;}
  finally{returnPollBusy=false;}
}
function returnMissionDetail(m){
  const stage={preparing:0,flying:1,returning:2,waiting:3,importing:4,completed:5,attention:4,paused:3}[m.state]??0;
  const names=['准备任务','巡田拍摄','自动返航','基地接收','校验入库','回传完成'];
  const total=Math.max(m.expected,m.staged,m.files.length),progress=total?Math.min(100,Math.round(m.saved/total*100)):0;
  const preparable=m.state==='preparing';
  return `<div class="base-mission-title"><div><span class="header-kicker">TASK-${String(m.task_id).padStart(4,'0')} / ${esc(m.drone_id||'未登记设备')}</span><h3>${esc(m.name)}</h3></div>${badge(m.state_label,m.state==='completed'?'green':m.failed?'red':'demo')}</div><ol class="base-steps">${names.map((n,i)=>`<li class="${i<stage?'done':i===stage?'active':''}"><span>${i<stage?'✓':i+1}</span><small>${n}</small></li>`).join('')}</ol>
    <div class="base-transfer"><div class="base-transfer-number"><strong>${m.saved}<small> / ${total||'—'}</small></strong><span>张照片已归档</span></div><div class="base-transfer-track"><div class="base-progress" role="progressbar" aria-label="回传进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><progress max="100" value="${progress}"></progress></div><p>${preparable?`机载暂存区已有 ${m.staged} 张，尚未写入照片库`:m.state==='flying'?'模拟无人机正在田块巡拍，照片仍保存在机载暂存区':m.state==='returning'?'模拟返航中，抵达基地后自动交付照片':m.state==='waiting'?'后台持续检查接收目录，等待文件写入稳定':m.state==='paused'?'已暂停；恢复监测后继续处理未保存文件':m.state==='completed'?'已完成原图校验与归档；后续新照片到达仍会自动接收':'逐张校验图片格式、体积与哈希；无模型时保留等待状态'}</p></div></div>
    ${m.error?`<div class="notice warning">${esc(m.error)}</div>`:''}
    <div class="button-row base-actions">${preparable?`<label class="btn" for="return-stage-files">${icon('image')}准备机载照片</label><input type="file" id="return-stage-files" data-return-files="${esc(m.id)}" accept=".jpg,.jpeg,.png,.webp" multiple hidden><button type="button" class="btn primary" data-return-action="start" data-return-id="${esc(m.id)}" ${!m.staged?'disabled':''}>${icon('drone')}开始巡田与返航演示</button><button type="button" class="btn" data-return-action="watch" data-return-id="${esc(m.id)}">仅监测接收目录</button>`:m.state==='paused'?`<button type="button" class="btn primary" data-return-action="watch" data-return-id="${esc(m.id)}">恢复自动接收</button>`:['flying','returning'].includes(m.state)?'<span class="badge demo">演示自动推进中，无需逐步操作</span>':`<button type="button" class="btn" data-return-action="pause" data-return-id="${esc(m.id)}">暂停接收</button>${m.state==='attention'?`<button type="button" class="btn primary" data-return-action="retry" data-return-id="${esc(m.id)}">重试失败文件</button>`:''}`}<button type="button" class="btn link-btn" data-action="task" data-id="${m.task_id}">查看任务照片</button></div>
    <details class="base-directory"><summary>基地接收目录与使用说明</summary><p>将地面站导出的照片写入此任务目录（只读取当前目录的 JPG / JPEG / PNG / WebP 文件）。每任务最多50张，单张20MB；请先用临时扩展名复制，写完再改回图片扩展名。</p><code>${esc(m.inbox)}</code><button type="button" class="btn" data-return-copy="${esc(m.inbox)}">复制目录路径</button><p>本次是基地回传模拟。真实无人机到电脑之间的无线传输需要地面站或厂商 SDK；系统不会在此控制飞行。原图和机载暂存照片保留在本机。</p></details>
    ${m.files.length?`<div class="base-file-list">${m.files.map(f=>`<div><span>${esc(f.filename)}</span><small class="${f.state==='failed'?'error-text':''}">${esc(f.state==='saved'?'已入库 · 等待分析/复核':f.state==='duplicate'?'重复照片已合并':f.error||'待处理')}</small></div>`).join('')}</div>`:''}`;
}
document.addEventListener('submit',async event=>{
  if(event.target.id!=='return-create-form')return;
  event.preventDefault();if(returnBusy)return;returnBusy=true;
  const form=event.target,button=form.querySelector('button[type=submit]');button.disabled=true;
  try{
    const value=formObject(form);value.zone_id=value.zone_id||null;
    value.name=value.name||`基地返航回传 ${new Date().toLocaleString('zh-CN',{hour12:false})}`;
    value.is_demo=true;value.auto_analyze=true;value.source='drone';value.import_type='drone_import';
    const result=await api('/api/drone-returns',{method:'POST',body:value});selectedReturnMission=result.id;
    toast('回传任务已建立，请准备机载照片或开始目录监测。');await refreshDroneReturns();await loadUploadTasks();
  }catch(error){toast(error.message,true);}finally{returnBusy=false;button.disabled=false;}
});
document.addEventListener('change',async event=>{
  const input=event.target;if(!input.dataset.returnFiles)return;
  if(returnBusy)return;returnBusy=true;
  try{
    const files=[...input.files];if(files.length>50)throw Error('每个任务最多50张，请重新选择');
    for(const [i,file] of files.entries()){
      const data=new FormData();data.append('file',file);
      await api(`/api/drone-returns/${input.dataset.returnFiles}/stage`,{method:'POST',body:data});
      toast(`正在准备机载照片 ${i+1} / ${files.length}`);
    }
    toast('机载照片已准备，点击开始后将自动返航入库。');
  }catch(error){toast(error.message,true);}finally{returnBusy=false;await refreshDroneReturns();}
});
document.addEventListener('click',async event=>{
  const select=event.target.closest('[data-return-select]');if(select&&!returnBusy){selectedReturnMission=select.dataset.returnSelect;await refreshDroneReturns();return;}
  const copy=event.target.closest('[data-return-copy]');if(copy){try{await navigator.clipboard.writeText(copy.dataset.returnCopy);toast('接收目录路径已复制');}catch(_){toast('无法复制，请手动选中目录路径。',true);}return;}
  if(event.target.closest('[data-return-refresh]')){await refreshDroneReturns();return;}
  const action=event.target.closest('[data-return-action]');if(!action||returnBusy)return;
  returnBusy=true;action.disabled=true;
  try{await api(`/api/drone-returns/${action.dataset.returnId}/${action.dataset.returnAction}`,{method:'POST'});await refreshDroneReturns();await loadUploadTasks();}
  catch(error){toast(error.message,true);}finally{returnBusy=false;action.disabled=false;}
});
