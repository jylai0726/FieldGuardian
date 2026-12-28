'use strict';
let mlSnapshot=null, mlReport=null, mlFilters={}, mlView='overview', mlModel='wheat', mlCharts=[];
const mlColors=['#a68cff','#6fdecf','#f4bd76','#ef91b9','#7fb7f2','#d3dc83','#c596ed','#fa9e83','#83c69d'];
const mlPercent=v=>Number.isFinite(v)?(v*100).toFixed(1)+'%':'—';
const mlCount=(rows,key)=>Object.entries(rows.reduce((a,r)=>{const k=typeof key==='function'?key(r):r[key];if(k!=null)a[k]=(a[k]||0)+1;return a;},{})).map(([name,value])=>({name,value}));
function mlCard(id,title,description,wide=false,summary='可悬停查看数值，支持导出高清图片。'){
  return `<section class="panel ml-chart-card ${wide?'wide':''}"><div class="ml-chart-title"><h2>${title}</h2><button type="button" data-ml-export="${id}" aria-label="导出${title}图片">导出 PNG</button></div><div class="ml-chart-description">${description}</div><div id="ml-${id}" class="ml-chart" role="img" aria-label="${esc(title)}"></div><div class="ml-chart-summary">${summary}</div></section>`;
}
function mlKpis(values){return `<div class="ml-kpis">${values.map(([title,value,note])=>`<div class="ml-kpi"><small>${esc(title)}</small><strong>${esc(value)}</strong><span>${esc(note)}</span></div>`).join('')}</div>`;}
analyticsDashboard=async function(){
  const query=new URLSearchParams({...mlFilters,scope});
  [mlSnapshot,mlReport]=await Promise.all([api('/api/ml/insights?'+query),api('/api/models/report')]);
  const d=mlSnapshot, predicted=d.items.filter(r=>r.prediction_id), labels=[...new Set(config.crops.flatMap(c=>c.labels))];
  const cards={
    overview:[['sunburst','作物与病害谱系','旭日图 · 从作物逐层查看健康与病害构成'],['trend','分析活动趋势','堆叠面积图 · 按上传日期汇总各作物已分析图片'],['heat','田块病害矩阵','热力图 · 图片数量，不能直接解释为田间发病率',true],['sankey','从影像到处理通知','桑基图 · 当前照片处理状态与复核流向',true]],
    distribution:[['sunburst','作物与病害谱系','旭日图 · 点击具体病害筛选'],['box','病害识别分数分布','箱线图 · 展示中位数、四分位数及极值'],['calendar','上传活动日历','日历热力图 · 按上传日期展示采集活动',true],['field','田块位置与分析量','气泡分布图 · 点位来自田块档案；演示田为示例位置']],
    operations:[['scatter','识别分数与推理耗时','散点图 · 观察耗时和低分样本，首次调用含模型加载',true],['sankey','从影像到处理通知','桑基图 · 每张照片只进入一条当前处理路径',true],['review','复核与模型一致情况','环形图 · 仅统计关联当前预测的已确认或修正记录'],['notify','处理通知进度','漏斗图 · 累计到达各处理阶段的通知数量']]
  };
  return heading('识别结果分析','从实际模型结果观察病害构成、分析效率与植保协作。',`<button class="btn" data-ml-refresh>刷新数据</button><a class="btn primary" href="/api/ml/insights/export?${esc(query)}">${icon('download')}导出明细</a>`,true)
   +`<section class="ml-hero"><div><div class="ml-eyebrow">FIELD INTELLIGENCE / YOLOv8</div><h2>识别结果与处理进度</h2><p>按作物、田块和日期筛选，联动查看原图、预测与复核记录。${scope==='demo'?'当前展示演示业务，识别分数来自模型实际推理。':'图表随上传、分析和复核记录更新。'}</p></div><div class="ml-release">${esc(mlReport.release||'等待模型接入')}</div></section>`
   +mlKpis([['已保存照片',d.total,'当前筛选范围'],['已完成预测',d.predicted,'每张照片取最新结果'],['人工确认 / 修正',d.reviewed,'仅关联当前预测'],['处理通知',d.notifications,'可追溯到复核记录']])
   +`<form id="ml-filter-form" class="panel ml-filter"><label>作物<select name="crop">${cropOptions(mlFilters.crop||'','全部作物',true)}</select></label><label>田块<select name="field_id"><option value="">全部田块</option>${fields.map(f=>`<option value="${f.id}" ${String(mlFilters.field_id)===String(f.id)?'selected':''}>${esc(f.name)}</option>`).join('')}</select></label><label>病害<select name="label"><option value="">全部类别</option>${labels.map(l=>`<option ${mlFilters.label===l?'selected':''}>${esc(l)}</option>`).join('')}</select></label><label>上传开始日期<input name="from" type="date" value="${esc(mlFilters.from||'')}"></label><label>上传结束日期<input name="to" type="date" value="${esc(mlFilters.to||'')}"></label><button class="btn" type="submit">应用筛选</button><button class="btn link-btn" type="button" data-ml-reset>重置</button></form>`
   +`<div class="ml-filters-note"><div class="ml-tabs" role="group" aria-label="模型分析视角">${[['overview','监测总览'],['distribution','分布与空间'],['operations','效率与协作']].map(([key,label])=>`<button class="btn ${mlView===key?'active':''}" aria-pressed="${mlView===key}" data-ml-view="${key}">${label}</button>`).join('')}</div><span class="ml-subtle">模型分数不表示病情严重程度</span></div>`
   +`<div class="ml-grid" id="ml-business-charts">${cards[mlView].map(a=>mlCard(...a)).join('')}</div>`
   +`<section class="panel ml-table"><div class="panel-head"><h2>图表对应的照片</h2><span class="small muted">${predicted.length} 张已分析 · 最近 12 条</span></div>${predicted.length?`<div class="table-wrap"><table><thead><tr><th>图片</th><th>作物 / 病害</th><th>病害分数</th><th>田块</th><th>处理情况</th></tr></thead><tbody>${predicted.slice(-12).reverse().map(r=>`<tr><td><button class="btn link-btn" data-action="photo" data-id="${r.id}">${esc(r.filename)}</button></td><td>${esc(cropName(r.crop))} · ${esc(r.label)}</td><td>${mlPercent(r.disease_confidence)}</td><td>${esc(r.field_name||'未关联')}</td><td>${r.notification_status?esc(notificationLabels[r.notification_status]):r.review_action?esc(reviewLabels[r.review_action]):'待复核'}</td></tr>`).join('')}</tbody></table></div>`:empty('当前范围还没有模型结果','可以切换为模拟资料查看已准备的演示记录，或上传照片开始分析。',uploadLink())}</section><p class="ml-subtle">${esc(d.note)}</p>`;
};
async function releasedModelsPage(){
  mlReport=await api('/api/models/report');
  if(!mlReport.available)return modelsPage();
  const report=mlReport, models=report.models, selected=models[mlModel]||models.wheat;
  const old=modelsPage(), draft=old.slice(old.indexOf('<section class="panel draft-list">'));
  return heading('作物与模型','YOLOv8 图像分类模型 · 真实训练权重与独立留出集评估。',`<button class="btn" data-action="add-crop">${icon('plus')}添加作物</button>`)
   +`<section class="ml-hero"><div><div class="ml-eyebrow">MODEL REGISTRY / EXPERIMENT 01</div><h2>三种作物，一条自动识别链路</h2><p>先识别作物，再进入对应病害分类器。保留健康类别、原始病害名称与人工复核；以下成绩来自现有数据集留出测试，尚未验证河南无人机实拍效果。</p></div><span class="ml-model-tag">4 个真实训练模型 · CPU 本地推理</span></section>`
   +(report.pipeline?.samples?mlKpis([['完整链路测试',report.pipeline.samples+' 张','自动路由与病害识别共同评估'],['端到端类别命中率',mlPercent(report.pipeline.top1),'作物与病害均需正确'],['端到端宏平均 F1',report.pipeline.macro_f1.toFixed(3),'独立留出集'],['当前复核阈值',mlPercent(report.review_threshold),'运行时统一使用，低于此值提示复核']]):'')
   +`<div class="ml-report-models">${Object.entries(models).map(([key,m])=>`<section class="panel ml-model-card"><small>${key==='router'?'CROP ROUTER':key.toUpperCase()+' SPECIALIST'}</small><h2>${key==='router'?'作物识别入口':esc(cropName(key))+'病害模型'}</h2><span class="ml-model-tag">已接入 · ${Object.keys(m.names).length} 类</span><div class="ml-model-metrics"><div><strong>${mlPercent(m.test.top1)}</strong><span>留出测试准确率</span></div><div><strong>${m.test.macro_f1.toFixed(3)}</strong><span>宏平均 F1</span></div></div><p>训练 ${m.train_samples} 张 · 验证 ${m.val.samples} 张<br>测试 ${m.test.samples} 张 · ${m.epochs} 轮 · 输入 ${report.image_size}×${report.image_size}<br>单模型验证参考阈值 ${mlPercent(m.operating_threshold)}</p><div class="mono muted">${esc(m.version)}</div></section>`).join('')}</div>`
   +`<div class="ml-tabs" role="group" aria-label="评估模型选择">${Object.keys(models).map(k=>`<button class="btn ${mlModel===k?'active':''}" aria-pressed="${mlModel===k}" data-ml-model="${k}">${k==='router'?'作物识别':cropName(k)}</button>`).join('')}</div><div class="ml-grid" id="ml-evaluation-charts">${mlCard('confusion','独立测试混淆矩阵','行是真实类别，列是预测类别；点击单元格查看数量',true,'评估图片与训练、验证及展示图片分离，近似重复样本先分组。')}${mlCard('learning','训练与验证损失','折线图 · 原始训练日志中的逐轮指标')}${mlCard('accuracy','验证准确率变化','面积曲线 · 用验证集选择权重，测试集只用于最终评估')}${mlCard('metrics','各类别 Precision / Recall / F1','分组点图 · 显示薄弱类别与样本量',true)}</div>`
   +`<section class="panel top-space"><div class="panel-head"><h2>数据划分与使用范围</h2></div><div class="panel-body"><p>原始图片 ${report.dataset_audit.total_original?.toLocaleString()} 张；内容分组 ${report.dataset_audit.groups?.toLocaleString()} 组；发现跨标签近似内容 ${report.dataset_audit.conflicting_groups} 组，保守排除并留待核查。训练输入只有图片与原始类别，补充的时间、地区、气温和天气均未参与学习。</p><p class="ml-subtle">本版为 128 像素输入、冻结骨干的小样本实验。输出是整图类别，不包含病斑框、面积或严重度；模型分数未经概率校准，未知作物也可能被归入已有类别。外部图片仍需人工复核。</p><p class="mono muted">${esc(report.release)} · ${esc(when(report.created_at))}</p></div></section>${draft}`;
}
function mlTheme(){
  const isLight=document.documentElement.getAttribute('data-theme')==='light';
  return isLight
    ? {isLight:true,text:'#11181c',textSub:'#33413c',muted:'#5d6b65',tooltipBg:'#ffffff',tooltipBorder:'#c4cfc9',tooltipText:'#11181c',splitLine:'#dce3df',axisLine:'#b8c5be',itemBorder:'#ffffff',heatRange:['#eef2f0','#99e2b4','#16a34a','#14532d'],heatLabel:'#11181c',calEmpty:'#eef2f0',calBorder:'#ffffff',calSplit:'#cbd5d0',boxFill:'rgba(21,128,61,0.18)',boxBorder:'#15803d',exportBg:'#ffffff'}
    : {isLight:false,text:'#f1f5f3',textSub:'#cbd5d0',muted:'#8b9892',tooltipBg:'#111518',tooltipBorder:'rgba(255,255,255,0.18)',tooltipText:'#f1f5f3',splitLine:'rgba(255,255,255,0.08)',axisLine:'rgba(255,255,255,0.20)',itemBorder:'#111518',heatRange:['#161b20','#166534','#10b981','#6ee7b7'],heatLabel:'#f1f5f3',calEmpty:'#15191d',calBorder:'#0a0c0e',calSplit:'rgba(255,255,255,0.16)',boxFill:'rgba(16,185,129,0.22)',boxBorder:'#10b981',exportBg:'#0a0c0e'};
}
function mlBase(){const t=mlTheme();return {color:mlColors,backgroundColor:'transparent',textStyle:{fontFamily:'Microsoft YaHei, sans-serif',fontSize:13,color:t.text},animationDuration:450,tooltip:{trigger:'item',renderMode:'richText',backgroundColor:t.tooltipBg,borderColor:t.tooltipBorder,textStyle:{color:t.tooltipText}},legend:{textStyle:{color:t.textSub,fontSize:13},bottom:8,type:'scroll'},grid:{left:65,right:30,top:30,bottom:75,containLabel:false}};}
const mlAxis=(name='')=>{const t=mlTheme();return {type:'value',name,nameLocation:'middle',nameGap:35,nameTextStyle:{color:t.textSub,fontSize:12},axisLabel:{color:t.muted,fontSize:12},splitLine:{lineStyle:{color:t.splitLine}},axisLine:{lineStyle:{color:t.axisLine}}};};
function businessOptions(key,rows){
  const pred=rows.filter(r=>r.prediction_id), base=mlBase(), t=mlTheme();
  if(key==='sunburst'){
    const data=config.crops.filter(c=>c.supported).map((c,i)=>({name:c.name,itemStyle:{color:mlColors[i]},children:mlCount(pred.filter(r=>r.crop===c.id),'label').map(l=>({...l,itemStyle:{color:l.name==='健康'?'#10b981':undefined}}))})).filter(c=>c.children.length);
    return {...base,series:[{type:'sunburst',data,radius:['14%','87%'],sort:null,label:{fontSize:11,minAngle:10,color:t.isLight?'#11181c':'#f1f5f3'},itemStyle:{borderColor:t.itemBorder,borderWidth:3},emphasis:{focus:'ancestor'},levels:[{},{r0:'14%',r:'42%',label:{fontSize:14}},{r0:'44%',r:'87%',label:{rotate:'radial'}}]}]};
  }
  if(key==='trend'){
    const days=[...new Set(rows.map(r=>r.created_at.slice(0,10)))].sort();
    return {...base,tooltip:{...base.tooltip,trigger:'axis'},xAxis:{type:'category',boundaryGap:false,data:days,axisLabel:{color:t.muted,formatter:v=>v.slice(5)},axisLine:{lineStyle:{color:t.axisLine}}},yAxis:mlAxis('图片数'),series:config.crops.filter(c=>c.supported).map(c=>({name:c.name,type:'line',smooth:.2,stack:'total',areaStyle:{opacity:.25},symbolSize:6,data:days.map(day=>pred.filter(r=>r.crop===c.id&&r.created_at.startsWith(day)).length)}))};
  }
  if(key==='heat'){
    const fs=[...new Set(pred.map(r=>r.field_name||'未关联'))],ls=[...new Set(pred.map(r=>r.label))];
    return {...base,grid:{left:170,right:28,top:22,bottom:130},xAxis:{type:'category',data:ls,axisLabel:{rotate:40,color:t.textSub,fontSize:12}},yAxis:{type:'category',data:fs,axisLabel:{color:t.textSub,fontSize:12}},visualMap:{min:0,max:Math.max(1,...fs.flatMap(f=>ls.map(l=>pred.filter(r=>(r.field_name||'未关联')===f&&r.label===l).length))),calculable:true,orient:'horizontal',left:'center',bottom:0,inRange:{color:t.heatRange},textStyle:{color:t.muted}},series:[{type:'heatmap',data:fs.flatMap((f,y)=>ls.map((l,x)=>[x,y,pred.filter(r=>(r.field_name||'未关联')===f&&r.label===l).length])),label:{show:true,color:t.heatLabel},itemStyle:{borderWidth:3,borderColor:t.itemBorder,borderRadius:5}}]};
  }
  if(key==='box'){
    const groups=mlCount(pred,'label').map(g=>({name:g.name,values:pred.filter(r=>r.label===g.name).map(r=>r.disease_confidence*100).sort((a,b)=>a-b)}));
    function quantile(a,p){const at=(a.length-1)*p,i=Math.floor(at);return a[i]+(a[Math.min(i+1,a.length-1)]-a[i])*(at-i);}
    return {...base,grid:{left:60,right:30,top:20,bottom:110},xAxis:{type:'category',data:groups.map(g=>g.name),axisLabel:{rotate:40,color:t.textSub,fontSize:12}},yAxis:{...mlAxis('模型分数 %'),min:0,max:100},series:[{name:'病害分数',type:'boxplot',data:groups.map(g=>[0,.25,.5,.75,1].map(p=>quantile(g.values,p))),itemStyle:{color:t.boxFill,borderColor:t.boxBorder},boxWidth:[7,35]}]};
  }
  if(key==='scatter'){
    return {...base,xAxis:{...mlAxis('推理耗时 ms · 对数轴'),type:'log',min:1},yAxis:{...mlAxis('病害分数 %'),min:0,max:100},series:config.crops.filter(c=>c.supported).map(c=>({name:c.name,type:'scatter',symbolSize:12,data:pred.filter(r=>r.crop===c.id&&Number.isFinite(r.inference_ms)&&r.inference_ms>0).map(r=>({name:r.filename,value:[r.inference_ms,+(r.disease_confidence*100).toFixed(1)],photoId:r.id})),itemStyle:{opacity:.75},emphasis:{scale:1.5}}))};
  }
  if(key==='sankey'){
    const links=[];const add=(a,b,n)=>{if(n)links.push({source:a,target:b,value:n});};
    const reviewed=pred.filter(r=>r.review_current&&['confirmed','corrected'].includes(r.review_action)),notified=reviewed.filter(r=>r.notification_status);
    add('已上传','已分析',pred.length);add('已上传','待分析 / 异常',rows.length-pred.length);
    add('已分析','已复核',reviewed.length);add('已分析','等待复核',pred.length-reviewed.length);
    add('已复核','已建处理通知',notified.length);add('已复核','归档 / 待通知',reviewed.length-notified.length);
    for(const s of ['pending','viewed','processing','completed'])add('已建处理通知',notificationLabels[s],notified.filter(r=>r.notification_status===s).length);
    const names=[...new Set(links.flatMap(l=>[l.source,l.target]))];
    const mobile=innerWidth<700;
    return {...base,series:[{type:'sankey',data:names.map(name=>({name,label:!mobile&&!links.some(l=>l.source===name)?{position:'left'}:undefined})),links,orient:mobile?'vertical':'horizontal',left:mobile?24:28,right:mobile?24:36,top:mobile?35:38,bottom:mobile?50:38,nodeWidth:16,nodeGap:mobile?16:24,layoutIterations:32,label:{position:mobile?'inside':'right',color:t.text,fontSize:mobile?11:13,formatter:p=>mobile?p.name.replace(' / ','\n').replace('处理通知','处理\n通知'):p.name},lineStyle:{color:'gradient',opacity:t.isLight?.35:.25},emphasis:{focus:'adjacency'}}]};
  }
  if(key==='calendar'){
    const data=mlCount(rows,r=>r.created_at.slice(0,10)).sort((a,b)=>a.name.localeCompare(b.name));
    const start=data[0]?.name||new Date().toISOString().slice(0,10),end=data.at(-1)?.name||start;
    return {...base,visualMap:{min:0,max:Math.max(1,...data.map(d=>d.value)),orient:'horizontal',left:'center',bottom:15,inRange:{color:t.heatRange},textStyle:{color:t.muted}},calendar:{range:[start,end],top:65,left:50,right:30,bottom:80,cellSize:['auto',24],yearLabel:{show:false},monthLabel:{color:t.textSub},dayLabel:{color:t.muted,nameMap:'ZH'},splitLine:{lineStyle:{color:t.calSplit}},itemStyle:{color:t.calEmpty,borderColor:t.calBorder,borderWidth:3}},series:[{type:'heatmap',coordinateSystem:'calendar',data:data.map(d=>[d.name,d.value])}]};
  }
  if(key==='field'){
    const groups=Object.values(rows.filter(r=>Number.isFinite(r.latitude)&&Number.isFinite(r.longitude)).reduce((a,r)=>{const k=r.field_id;a[k]??={name:r.field_name,value:[r.longitude,r.latitude,0],fieldId:k};a[k].value[2]++;return a;},{}));
    return {...base,xAxis:{...mlAxis('经度'),scale:true},yAxis:{...mlAxis('纬度'),scale:true},series:[{type:'scatter',data:groups,symbolSize:v=>15+Math.sqrt(v[2])*7,label:{show:true,position:'top',formatter:'{b}',fontSize:10,color:t.textSub},itemStyle:{color:'#10b981',opacity:.75}}]};
  }
  if(key==='review'){
    const current=pred.filter(r=>r.review_current&&['confirmed','corrected'].includes(r.review_action));
    return {...base,series:[{type:'pie',radius:['42%','70%'],center:['50%','44%'],avoidLabelOverlap:true,itemStyle:{borderWidth:4,borderColor:t.itemBorder,borderRadius:6},label:{color:t.textSub},data:[{name:'确认模型结果',value:current.filter(r=>r.review_action==='confirmed').length},{name:'人工修正结果',value:current.filter(r=>r.review_action==='corrected').length}]}]};
  }
  if(key==='notify'){
    const statuses=rows.map(r=>r.notification_status).filter(Boolean),order=['pending','viewed','processing','completed'];
    return {...base,series:[{type:'funnel',left:'20%',width:'60%',top:35,bottom:45,gap:5,sort:'descending',label:{position:'inside',formatter:'{b}: {c}',color:'#fff'},itemStyle:{borderColor:t.itemBorder,borderWidth:3},data:order.map((s,i)=>({name:['已生成','已查看及后续','处理中及完成','已完成'][i],value:statuses.filter(v=>order.indexOf(v)>=i).length}))}]};
  }
  return base;
}
function evaluationOptions(key){
  const spec=mlReport.models[mlModel]||mlReport.models.wheat, base=mlBase(), test=spec.test, t=mlTheme();
  if(key==='confusion'){
    const values=test.confusion.flatMap((row,y)=>row.map((value,x)=>[x,y,value]));
    return {...base,grid:{left:150,right:95,top:28,bottom:125},xAxis:{type:'category',data:test.labels,name:'预测类别',nameGap:14,nameTextStyle:{fontSize:12,color:t.textSub},axisLabel:{rotate:35,fontSize:12,color:t.textSub}},yAxis:{type:'category',data:test.labels,name:'真实类别',nameTextStyle:{fontSize:12,color:t.textSub},axisLabel:{color:t.textSub,fontSize:12}},visualMap:{min:0,max:Math.max(1,...values.map(v=>v[2])),calculable:true,orient:'horizontal',left:'center',bottom:0,inRange:{color:t.heatRange},textStyle:{color:t.muted}},series:[{type:'heatmap',data:values,label:{show:true,color:t.heatLabel},itemStyle:{borderColor:t.itemBorder,borderWidth:3,borderRadius:4}}]};
  }
  if(key==='learning'||key==='accuracy'){
    const history=spec.history, keys=Object.keys(history[0]||{}), selected=keys.filter(k=>key==='learning'?(/loss/.test(k)&&!k.includes('lr/')):/accuracy_top1/.test(k));
    return {...base,tooltip:{...base.tooltip,trigger:'axis'},xAxis:{type:'category',data:history.map((h,i)=>i+1),name:'轮次',axisLabel:{color:t.muted},axisLine:{lineStyle:{color:t.axisLine}}},yAxis:mlAxis(key==='learning'?'损失':'准确率'),series:selected.map(k=>({name:({'train/loss':'训练损失','val/loss':'验证损失','metrics/accuracy_top1':'验证准确率'})[k]||k,type:'line',data:history.map(h=>h[k]),smooth:.2,symbol:'none',areaStyle:key==='accuracy'?{opacity:.15}:undefined}))};
  }
  if(key==='metrics')return {...base,grid:{left:175,right:35,top:25,bottom:75},xAxis:{...mlAxis('指标值'),min:0,max:1},yAxis:{type:'category',data:test.per_class.map(r=>`${r.label} (${r.support})`),axisLabel:{color:t.textSub,fontSize:12}},series:['precision','recall','f1'].map((k,i)=>({name:['精确率 Precision','召回率 Recall','F1 分数'][i],type:'scatter',symbolSize:12,data:test.per_class.map((r,j)=>[r[k],j]),symbol:['circle','diamond','rect'][i]}))};
  return base;
}
function disposeModelCharts(){mlCharts.forEach(c=>c.dispose());mlCharts=[];}
function mountModelCharts(){
  disposeModelCharts();
  if(!window.echarts){document.querySelectorAll('.ml-chart').forEach(el=>el.innerHTML='<div class="ml-load-empty">本地图表库暂未加载，请刷新页面。</div>');return;}
  document.querySelectorAll('.ml-chart').forEach(el=>{
    const key=el.id.slice(3),business=!!el.closest('#ml-business-charts');
    if(business&&!mlSnapshot.items.length){el.innerHTML='<div class="ml-load-empty">当前筛选没有记录。<br>可切换模拟资料查看演示，或上传照片开始分析。</div>';return;}
    const chart=echarts.init(el,null,{renderer:'canvas'});
    chart.setOption(business?businessOptions(key,mlSnapshot.items):evaluationOptions(key));
    chart.on('click',param=>{
      if(param.data?.photoId){showPhoto(param.data.photoId);return;}
      if(param.data?.fieldId){mlFilters.field_id=param.data.fieldId;render();return;}
      if(key==='sunburst'&&config.crops.some(c=>c.labels.includes(param.name))){mlFilters.label=param.name;render();}
    });
    mlCharts.push(chart);
  });
}
let mlResize;
window.addEventListener('resize',()=>{clearTimeout(mlResize);mlResize=setTimeout(()=>mlCharts.forEach(c=>c.resize()),100);});
window.addEventListener('fg:theme-change',()=>{if(document.querySelector('.ml-chart')&&(mlSnapshot||mlReport))mountModelCharts();});
window.addEventListener('hashchange',disposeModelCharts);
document.addEventListener('submit',async event=>{
  if(event.target.id!=='ml-filter-form')return;event.preventDefault();
  mlFilters=Object.fromEntries(Object.entries(formObject(event.target)).filter(([,v])=>v));await render();
});
document.addEventListener('click',async event=>{
  const b=event.target.closest('[data-ml-view],[data-ml-model],[data-ml-export],[data-ml-reset],[data-ml-refresh]');if(!b)return;
  try{
    if(b.hasAttribute('data-ml-export')){const el=document.getElementById('ml-'+b.dataset.mlExport),c=el&&echarts.getInstanceByDom(el);if(!c){toast('当前图表没有可导出的数据');return;}const link=document.createElement('a');link.download=`农田卫士-${b.dataset.mlExport}.png`;link.href=c.getDataURL({type:'png',pixelRatio:2,backgroundColor:mlTheme().exportBg});link.click();toast('已导出高清 PNG 图表');return;}
    if(b.dataset.mlView)mlView=b.dataset.mlView;
    if(b.dataset.mlModel)mlModel=b.dataset.mlModel;
    if(b.hasAttribute('data-ml-reset'))mlFilters={};
    await render();
  }catch(error){toast(error.message,true);}
});

let mlPhotoTimer;
const mlOriginalShowPhoto=showPhoto;
showPhoto=async function(id){
  clearTimeout(mlPhotoTimer);
  await mlOriginalShowPhoto(id);
  const photo=await api(`/api/photos/${id}`),latest=photo.predictions?.[0],payload=latest?.payload;
  if(payload?.inference_ms!=null){
    const target=document.querySelector('#dialog-content .prediction');
    if(target&&!target.querySelector('.ml-picture-metrics'))target.insertAdjacentHTML('beforeend',`<div class="ml-picture-metrics"><div><strong>${esc(payload.model_family||'图像分类')}</strong><small>实际推理模型</small></div><div><strong>${Number(payload.inference_ms).toFixed(0)} ms</strong><small>本次调用耗时</small></div><div><strong>${mlPercent(payload.disease_confidence)}</strong><small>最高类别分数</small></div></div>`);
  }
  if(['queued','analyzing'].includes(photo.analysis_status)){
    mlPhotoTimer=setTimeout(async()=>{
      if(!dialog.open||!document.querySelector(`#dialog-content [data-action=analyze][data-id="${id}"]`))return;
      try{await showPhoto(id);}catch(error){toast(error.message,true);}
    },1800);
  }
};

let mlAutoRefreshBusy=false;
setInterval(async()=>{
  if(currentPage!=='analytics'||document.hidden||dialog.open||mlAutoRefreshBusy||document.activeElement?.closest('#ml-filter-form'))return;
  mlAutoRefreshBusy=true;
  try{
    const next=await api('/api/ml/insights?'+new URLSearchParams({...mlFilters,scope}));
    if(JSON.stringify(next)!==JSON.stringify(mlSnapshot))await render();
  }catch(_){/* Manual refresh preserves the existing charts on transient errors. */}
  finally{mlAutoRefreshBusy=false;}
},8000);
