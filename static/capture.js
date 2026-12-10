'use strict';
let captureWindowEpoch=0;
const captureStatus={eligible:'条件满足',blocked:'暂不派发',unknown:'资料不足'};
function shanghaiInput(value=new Date()){
  const date=value instanceof Date?value:new Date(value);
  return new Date(date.getTime()+8*3600000).toISOString().slice(0,16);
}
function capturePayload(form){
  const data=formObject(form);
  for(const key of ['field_id','duration_minutes','temperature','wind','gust','rain','visibility','is_day']){
    if(data[key]!==undefined)data[key]=data[key]===''?null:Number(data[key]);
  }
  data.manual_confirmed=form.elements.manual_confirmed.checked;
  return data;
}
async function captureDashboard(){
  const [rules,jobs]=await Promise.all([api('/api/capture/rules'),api('/api/capture/dispatches')]);captureRules=rules;
  const next=new Date();next.setTime(Math.ceil((next.getTime()+5*60000)/3600000)*3600000);
  const numeric=[['start_hour','开始拍摄时刻',0,23,'时'],['end_hour','结束拍摄时刻',1,24,'时'],['min_temperature','最低气温',-30,50,'℃'],['max_temperature','最高气温',-30,50,'℃'],['max_wind','最大平均风速',0,20,'m/s'],['max_gust','最大阵风',0,40,'m/s'],['min_visibility','最低能见度',100,50000,'m'],['max_rain','最大小时降水量',0,30,'mm'],['interval_hours','最短拍摄间隔',1,720,'小时']];
  return heading('拍摄计划','按田块位置获取逐小时天气，评估整段拍摄与返航时间。',`<a href="#fields" class="btn">${icon('field')}管理田块位置</a><a href="#upload" class="btn">${icon('drone')}手机执行拍摄</a>`)
  +`<div class="capture-flow"><span>01 选择田块</span>${icon('arrow')}<span>02 获取天气</span>${icon('arrow')}<span>03 逐项评估</span>${icon('arrow')}<span>04 待执行拍摄单</span></div>
  ${!fields.length?'<div class="notice neutral"><div><strong>先登记一个实际田块</strong><p>在“田块与种植季”填写作物及 WGS84 经纬度，再使用自动天气评估。当前尚无田块档案。</p></div><a href="#fields" class="btn">去登记</a></div>':''}
  <div class="capture-grid"><section class="panel"><div class="panel-head"><h2>拍摄条件评估</h2><span class="small muted">北京时间 · 含返航时段</span></div>
  <form id="capture-evaluate" class="panel-body"><div class="form-grid">
  <label class="form-field full">采集田块<select required name="field_id">${fieldOptions()}</select></label>
  <div class="field-location-hint full" id="capture-location">请选择田块以读取位置与作物信息。</div>
  <label class="form-field">计划开始时间<input name="at" type="datetime-local" required value="${shanghaiInput(next)}"></label>
  <label class="form-field">任务总时长（分钟）<input name="duration_minutes" type="number" min="5" max="180" step="1" required value="30"><small>包括拍摄与返航</small></label>
  <label class="form-field full">天气数据来源<select name="weather_source"><option value="open_meteo">自动获取 · Open-Meteo 逐小时预报</option><option value="manual_input">人工填报 · 覆盖整段任务</option></select></label>
  </div><div class="manual-weather form-grid" id="capture-manual" hidden>
  ${[['temperature','最低/最不利气温（℃）',-40,60],['wind','最大平均风速（m/s）',0,60],['gust','最大阵风（m/s）',0,150],['rain','最大小时降水量（mm）',0,200],['visibility','最低能见度（m）',0,1000000]].map(([key,label,min,max])=>`<label class="form-field">${label}<input name="${key}" type="number" step="any" min="${min}" max="${max}" disabled required placeholder="按预报或现场核实填写"></label>`).join('')}
  <label class="form-field">天气<select name="weather" disabled>${['晴','多云','阴','小雨','中雨','大雨','雷雨','雨后','雾'].map(v=>`<option>${v}</option>`).join('')}</select></label>
  <label class="form-field full">整段任务是否日间<select name="is_day" required disabled><option value="">请选择</option><option value="1">已核实：全程为日间</option><option value="0">包含夜间时段</option></select></label>
  <label class="manual-confirm full"><input type="checkbox" name="manual_confirmed" disabled required>已核实以上条件覆盖整段任务；气温在配置范围内，且无遗漏的恶劣天气。</label></div>
  <div class="form-actions"><button class="btn" type="button" data-capture-preview>仅评估</button><button class="btn primary" type="submit">评估并创建拍摄单</button></div>
  <div id="capture-result" aria-live="polite"></div><p class="side-note">每次创建拍摄单都会重新获取天气并核验条件。当前未接入飞控，满足条件仅进入待执行队列。</p></form></section>
  <section class="panel"><div class="panel-head"><h2>设备与采集条件</h2><span class="small muted">当前规则引擎</span></div><form id="capture-rules" class="panel-body"><div class="form-grid">${numeric.map(([key,label,min,max,unit])=>`<label class="form-field">${label}（${unit}）<input name="${key}" type="number" min="${min}" max="${max}" step="${key.includes('hour')||key==='min_visibility'?1:'.1'}" required value="${rules[key]}"></label>`).join('')}${Object.entries(rules.months).map(([crop,months])=>`<label class="form-field full">${esc(cropName(crop))}采集月份<input name="months_${crop}" value="${months.join(',')}" required placeholder="例如：3,4,5,6"></label>`).join('')}</div><div class="form-actions"><button class="btn" type="submit">保存规则</button></div><p class="side-note">默认值为演示配置。请按实际机型手册与本地采集要求调整。10米高度风场预报不能代替实际飞行高度的风况；月份规则不是病害风险概率。</p></form></section></div>
  <section class="panel top-space" id="capture-window-panel"><div class="panel-head"><div><h2>未来 48 小时 · 拍摄窗口</h2><p class="chart-note">比较逐小时天气与任务时长，选择下一次采集时间。</p></div><button class="btn" type="button" data-capture-windows>获取推荐时段</button></div><div class="panel-body" id="capture-windows"><div class="window-empty">选择田块后获取预报；不会使用数据集补充天气代替实际天气查询。</div></div></section>
  <section class="panel top-space"><div class="panel-head"><h2>拍摄派发记录</h2><span class="small muted">同田块同小时避免重复</span></div>${jobs.length?`<div class="table-wrap"><table><thead><tr><th>田块 / 作物</th><th>任务窗口</th><th>天气来源与条件</th><th>状态</th><th>操作</th></tr></thead><tbody>${jobs.map(j=>`<tr><td>${esc(j.field_name)}<small class="table-sub">${esc(cropName(j.payload.crop))}</small></td><td>${esc(when(j.payload.at))}<small class="table-sub">${j.payload.duration_minutes||30}分钟 · 含返航</small></td><td>${j.payload.conditions?`${j.payload.conditions.temperature}℃ · ${esc(j.payload.conditions.weather)} · ${j.payload.conditions.wind}m/s`:'条件未记录'}<small class="table-sub">${j.payload.is_demo?'演示情境 · 非天气实测':j.payload.weather_source==='open_meteo'?'Open-Meteo 预报':'人工填报'}</small></td><td>${badge(j.status==='pending'?'待执行':'已取消',j.status==='pending'?'yellow':'')}</td><td>${j.status==='pending'?`<div class="button-row">${j.payload.weather_source==='open_meteo'?`<button class="btn link-btn" data-capture-recheck="${j.id}">执行前复核</button>`:''}<button class="btn link-btn" data-cancel-dispatch="${j.id}">取消</button></div>`:''}</td></tr>`).join('')}</tbody></table></div>`:empty('还没有拍摄单','评估通过后创建待执行拍摄单。','','drone')}</section>
  <p class="weather-attribution">天气数据 <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo</a> · CC BY 4.0 · 当前使用非商业演示接口。预报不等于田间实测；未接入官方预警、空域和飞控信息。</p>`;
}
function weatherSource(meta){
  return meta?`<div class="forecast-source"><span class="connection-dot"></span>${esc(meta.provider)} · 获取 ${esc(when(meta.fetched_at))}${meta.cached?' · 10分钟内缓存':''}<br><small>${esc(meta.note)} 经纬度 ${meta.latitude}, ${meta.longitude}</small></div>`:'<p class="chart-note">天气来源：人工填报；请自行核实整段任务条件。</p>';
}
function captureResult(result,message){
  const c=result.conditions;
  return `<div class="capture-assessment ${result.status==='eligible'?'eligible':result.status==='unknown'?'unknown':'blocked'}"><div class="assessment-title"><strong>${esc(message||captureStatus[result.status])}</strong>${badge(result.weather_source==='open_meteo'?'自动预报':'人工填报')}</div><p>${esc(when(result.at))} — ${esc(when(result.ends_at))} · ${result.duration_minutes}分钟</p>${result.weather_error?`<p>${esc(result.weather_error)}</p>`:''}</div>
  ${c?`<div class="weather-metrics">${[['气温范围',`${c.temperature_min??c.temperature}–${c.temperature_max??c.temperature}`,'℃'],['最大平均风',c.wind,'m/s'],['最大阵风',c.gust,'m/s'],['最低能见度',c.visibility===null?null:c.visibility/1000,'km']].map(([label,value,unit])=>`<div><small>${label}</small><strong>${value===null?'—':esc(value)}<em>${unit}</em></strong></div>`).join('')}</div>`:''}
  <div class="assessment-checks">${result.checks.map(c=>`<div class="assessment-check ${c.status}"><span class="check-indicator">${c.status==='pass'?'✓':c.status==='fail'?'×':'?'}</span><div><strong>${esc(c.label)}</strong><small>${esc(c.detail)}</small></div><span class="check-status">${c.status==='pass'?'通过':c.status==='fail'?'不满足':'待补充'}</span></div>`).join('')}</div>${weatherSource(result.weather_meta)}<p class="chart-note">登记生育期：${esc(result.priority.growth_stage)}。${esc(result.priority.basis)}</p><p class="side-note">${esc(result.notice)}</p>`;
}
function setCaptureBusy(form,busy){
  if(busy){form.querySelectorAll('input,select,button').forEach(el=>{el.dataset.wasDisabled=String(el.disabled);el.disabled=true;});}
  else form.querySelectorAll('[data-was-disabled]').forEach(el=>{el.disabled=el.dataset.wasDisabled==='true';delete el.dataset.wasDisabled;});
}
async function submitCapture(dispatch){
  const form=$('#capture-evaluate');if(!form||!form.reportValidity())return;
  const data=capturePayload(form),target=$('#capture-result');setCaptureBusy(form,true);
  target.innerHTML='<div class="loading">正在获取天气并评估整段任务…</div>';
  try{
    let result,message;
    if(dispatch){
      try{
        const job=await api('/api/capture/dispatches',{method:'POST',body:data});
        result=job.assessment;
        message=job.duplicate?(job.status==='cancelled'?`相同时段拍摄单 #${job.id} 已取消，请另选时段`:`拍摄单 #${job.id} 已存在，未重复派发`):`已派发拍摄单 #${job.id} · 等待执行`;
      }catch(error){if(error.data?.assessment)result=error.data.assessment;else throw error;}
    }else result=await api('/api/capture/evaluate',{method:'POST',body:data});
    if(!form.isConnected)return;
    target.innerHTML=result?captureResult(result,message):`<div class="capture-assessment eligible"><strong>${esc(message)}</strong><p>重新进入拍摄计划可查看派发记录；执行前仍须复核。</p></div>`;
    if(dispatch&&message){toast(message);const recordLink=document.createElement('button');recordLink.type='button';recordLink.className='btn top-space';recordLink.textContent='刷新派发记录';recordLink.addEventListener('click',()=>render());target.append(recordLink);}
  }catch(error){if(form.isConnected)target.innerHTML=`<div class="capture-assessment unknown"><strong>资料不足</strong><p>${esc(error.message)}</p></div>`;throw error;}
  finally{if(form.isConnected)setCaptureBusy(form,false);}
}
async function captureWindows(button){
  const form=$('#capture-evaluate'),data=capturePayload(form),target=$('#capture-windows');
  if(!data.field_id){toast('请先选择田块',true);form.elements.field_id.focus();return;}
  if(!form.elements.duration_minutes.reportValidity())return;
  const version=++captureWindowEpoch;button.disabled=true;
  target.innerHTML='<div class="loading">正在获取田块未来48小时天气…</div>';
  try{
    const result=await api('/api/capture/windows',{method:'POST',body:{field_id:data.field_id,duration_minutes:data.duration_minutes}});
    if(!target.isConnected||version!==captureWindowEpoch)return;
    if(result.status!=='ok'){target.innerHTML=`<div class="capture-assessment unknown"><strong>资料不足，暂不能推荐</strong><p>${esc(result.error)}</p><a href="#fields" class="btn top-space">完善田块位置</a></div>`;return;}
    target.innerHTML=`${weatherSource(result.weather)}<div class="window-legend"><span class="eligible">● 条件满足</span><span class="blocked">● 不满足</span><span class="unknown">● 资料不足</span><span>单格代表一个开始时刻；时长 ${result.duration_minutes} 分钟</span></div><div class="weather-timeline">${result.slots.map(slot=>`<button type="button" class="weather-hour ${slot.status}" data-capture-window="${esc(slot.at)}" aria-label="${esc(when(slot.at))} ${captureStatus[slot.status]}" title="${esc(slot.reasons.join('；'))}"><small>${esc(when(slot.at).slice(5,10))}</small><strong>${esc(when(slot.at).slice(-5))}</strong><span>${slot.conditions?slot.conditions.temperature+'℃':'—'}</span></button>`).join('')}</div><div class="window-recommendations">${result.recommendations.length?`<h3>优先查看的可拍摄窗口</h3><div class="window-cards">${result.recommendations.slice(0,3).map(slot=>`<button type="button" class="window-card" data-capture-window="${esc(slot.at)}"><small>${esc(when(slot.at))}</small><strong>${slot.conditions.temperature}℃ <span>${esc(slot.conditions.weather)}</span></strong><span>风 ${slot.conditions.wind} m/s · 阵风 ${slot.conditions.gust} m/s</span><em>选用此时段 ${icon('arrow')}</em></button>`).join('')}</div>`:'<p class="chart-note">未来48小时暂无满足全部配置的窗口。可点各小时查看原因，并检查作物月份及设备条件。</p>'}</div>`;
  }catch(error){if(target.isConnected&&version===captureWindowEpoch)target.innerHTML=`<div class="capture-assessment unknown"><strong>未取得预报</strong><p>${esc(error.message)}</p></div>`;}
  finally{if(button.isConnected)button.disabled=false;}
}
document.addEventListener('change',e=>{
  const form=e.target.closest('#capture-evaluate');if(!form)return;
  const result=$('#capture-result');if(result)result.innerHTML='<p class="chart-note">条件已更改，请重新评估。</p>';
  if(e.target.name==='weather_source'){
    const manual=e.target.value==='manual_input',section=$('#capture-manual');section.hidden=!manual;
    section.querySelectorAll('input,select').forEach(el=>el.disabled=!manual);
  }
  if(['field_id','duration_minutes'].includes(e.target.name)){
    captureWindowEpoch++;
    $('#capture-windows').innerHTML='<div class="window-empty">田块或时长已更改，请重新获取推荐时段。</div>';
  }
  if(e.target.name==='field_id'){
    const field=fields.find(f=>f.id===Number(e.target.value)),hint=$('#capture-location');
    hint.innerHTML=field?`${esc(cropName(field.crop))} · ${esc(field.region||'地区未填写')}<br>${field.latitude!==null&&field.longitude!==null?`坐标：${field.latitude}, ${field.longitude}（WGS84）`:'缺少经纬度，请先在田块档案补充实际位置。'}`:'请选择田块以读取位置与作物信息。';
  }
});
document.addEventListener('submit',async e=>{
  if(!['capture-evaluate','capture-rules'].includes(e.target.id))return;e.preventDefault();
  try{
    if(e.target.id==='capture-evaluate')await submitCapture(true);
    else{
      const raw=formObject(e.target),data={months:{}};
      for(const [key,value] of Object.entries(raw)){if(key.startsWith('months_'))data.months[key.slice(7)]=value.split(/[,，、\s]+/).filter(Boolean).map(Number);else data[key]=Number(value);}
      const submit=e.target.querySelector('[type=submit]');submit.disabled=true;
      try{captureRules=await api('/api/capture/rules',{method:'PUT',body:data});captureWindowEpoch++;$('#capture-result').innerHTML='<p class="chart-note">规则已更新，请重新评估。</p>';$('#capture-windows').innerHTML='<div class="window-empty">规则已更新，请重新获取推荐时段。</div>';toast('拍摄规则已保存');}finally{if(submit.isConnected)submit.disabled=false;}
    }
  }catch(error){toast(error.message,true);}
});
document.addEventListener('click',async e=>{
  const button=e.target.closest('[data-capture-preview],[data-capture-windows],[data-capture-window],[data-capture-recheck],[data-cancel-dispatch]');if(!button)return;
  try{
    if(button.hasAttribute('data-capture-preview'))await submitCapture(false);
    else if(button.hasAttribute('data-capture-windows'))await captureWindows(button);
    else if(button.hasAttribute('data-capture-window')){
      const form=$('#capture-evaluate');form.elements.at.value=shanghaiInput(button.dataset.captureWindow);form.elements.weather_source.value='open_meteo';form.elements.weather_source.dispatchEvent(new Event('change',{bubbles:true}));
      await submitCapture(false);$('#capture-result').scrollIntoView({behavior:'smooth',block:'start'});
    }else if(button.hasAttribute('data-capture-recheck')){
      button.disabled=true;try{const result=await api(`/api/capture/dispatches/${button.dataset.captureRecheck}/recheck`,{method:'POST',body:{}});openDialog(dialogHead('执行前天气复核')+`<div class="dialog-body">${captureResult(result)}</div>`);}finally{if(button.isConnected)button.disabled=false;}
    }else{await api(`/api/capture/dispatches/${button.dataset.cancelDispatch}`,{method:'DELETE'});await render();}
  }catch(error){toast(error.message,true);}
});
