'use strict';
let datasetFilters={},datasetPage=1,datasetSnapshot=null,insightSnapshot=null,captureRules=null,datasetView='overview',treeCrop='';
const palette=['#a78bfa','#22d3ee','#f472b6','#f59e0b','#818cf8','#67e8f9'];
const number=n=>Number(n||0).toLocaleString('zh-CN');
function queryString(){return new URLSearchParams(Object.entries(datasetFilters).filter(([,v])=>v)).toString();}
function chartCard(title,caption,chart,classes=''){return `<section class="panel chart-card ${classes}"><div class="panel-head"><h2>${title}</h2><span class="small muted">${caption}</span></div><div class="chart-body">${chart}</div></section>`;}
function ringChart(rows,center,subtitle){
  const total=rows.reduce((s,r)=>s+r.count,0), radius=66,circumference=2*Math.PI*radius;let offset=0;
  const arcs=rows.map((r,i)=>{const length=total?r.count/total*circumference:0;const piece=`<circle cx="110" cy="104" r="${radius}" fill="none" stroke="${palette[i%palette.length]}" stroke-width="18" stroke-dasharray="${Math.max(0,length-3)} ${circumference}" stroke-dashoffset="${-offset}" transform="rotate(-90 110 104)"><title>${esc(r.name)}：${number(r.count)}</title></circle>`;offset+=length;return piece;}).join('');
  return `<div class="ring-layout"><svg class="viz ring" viewBox="0 0 220 210" role="img" aria-label="${esc(subtitle)}"><circle cx="110" cy="104" r="66" fill="none" stroke="#454168" stroke-width="18"/>${arcs}<text x="110" y="103" text-anchor="middle" class="ring-value">${esc(center)}</text><text x="110" y="125" text-anchor="middle" class="axis-text">${esc(subtitle)}</text></svg><div class="chart-legend">${rows.map((r,i)=>`<div><svg viewBox="0 0 10 10" class="legend-dot" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="${palette[i%palette.length]}"/></svg><span>${esc(r.name)}</span><strong>${number(r.count)}</strong></div>`).join('')}</div></div>`;
}
function lineChart(points,{caption='数量',months=false}={}){
  if(!points.length||!points.some(p=>p.count))return `<div class="chart-empty">还没有${esc(caption)}记录</div>`;
  const width=680,height=220,left=42,top=16,bottom=177,plotWidth=608,max=Math.max(...points.map(p=>p.count),1);
  const coords=points.map((p,i)=>[left+(points.length===1?plotWidth/2:i*plotWidth/(points.length-1)),bottom-p.count/max*145]);
  const d=coords.map((p,i)=>`${i?'L':'M'}${p.join(',')}`).join(' '),area=`${d} L${coords.at(-1)[0]},${bottom} L${coords[0][0]},${bottom} Z`;
  return `<svg class="viz area-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(caption)}趋势"><defs><linearGradient id="area-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#a78bfa" stop-opacity=".48"/><stop offset="100%" stop-color="#a78bfa" stop-opacity=".01"/></linearGradient></defs>${[0,.25,.5,.75,1].map(v=>`<path d="M${left},${bottom-v*145}H650" stroke="#4b4772" stroke-dasharray="3 6" fill="none"/><text x="32" y="${bottom-v*145+4}" text-anchor="end" class="axis-text">${Math.round(v*max)}</text>`).join('')}<path d="${area}" fill="url(#area-fill)"/><path d="${d}" fill="none" stroke="#a78bfa" stroke-width="2.5"/>${coords.map((p,i)=>`<circle cx="${p[0]}" cy="${p[1]}" r="4" fill="#c4b5fd"><title>${esc(points[i].name)}：${number(points[i].count)}</title></circle>${points.length<=12||i%Math.ceil(points.length/10)===0?`<text x="${p[0]}" y="202" text-anchor="middle" class="axis-text">${esc(points[i].name)}</text>`:''}`).join('')}</svg>`;
}
function heatmap(data){
  const max=Math.max(1,...data.months.map(r=>r.count));
  return `<div class="heatmap-scroll"><svg class="viz heatmap" viewBox="0 0 680 194" role="img" aria-label="三类作物逐月样本热力分布">${Array.from({length:12},(_,i)=>`<text x="${91+i*47}" y="24" text-anchor="middle" class="axis-text">${i+1}月</text>`).join('')}${data.crops.map((c,j)=>`<text x="16" y="${67+j*48}" class="axis-text">${esc(c.name)}</text>${Array.from({length:12},(_,i)=>{const n=data.months.find(r=>r.crop===c.id&&r.month===i+1)?.count||0;return `<rect x="${70+i*47}" y="${40+j*48}" width="41" height="38" rx="5" fill="#a78bfa" fill-opacity="${n?.18+.82*n/max:.045}"><title>${esc(c.name)} ${i+1}月：${n}张</title></rect><text x="${91+i*47}" y="${64+j*48}" text-anchor="middle" class="cell-text">${n||'·'}</text>`;}).join('')}`).join('')}</svg></div>`;
}
function scatterChart(data){
  const max=Math.max(1,...data.temperatures.map(r=>r.count));
  return `<svg class="viz scatter" viewBox="0 0 680 230" role="img" aria-label="拍摄月份与气温分布散点图">${[0,10,20,30,40].map(t=>`<path d="M42,${190-t*4}H650" stroke="#4b4772" stroke-dasharray="3 6"/><text x="33" y="${194-t*4}" text-anchor="end" class="axis-text">${t}°</text>`).join('')}${Array.from({length:12},(_,i)=>`<text x="${65+i*51}" y="214" text-anchor="middle" class="axis-text">${i+1}月</text>`).join('')}${data.temperatures.map(r=>{const i=data.crops.findIndex(c=>c.id===r.crop);return `<circle cx="${65+(r.month-1)*51+(i-1)*6}" cy="${190-r.temperature*4}" r="${2+Math.sqrt(r.count/max)*9}" fill="${palette[i]}" fill-opacity=".6"><title>${esc(cropName(r.crop))} · ${r.month}月 · ${r.temperature}℃：${r.count}张</title></circle>`;}).join('')}</svg>`;
}
function regionChart(rows){
  if(!rows.length)return '<div class="chart-empty">当前筛选没有地区记录</div>';
  const max=Math.max(...rows.map(r=>r.count),1);
  return `<svg class="viz region-chart" viewBox="0 0 360 ${Math.max(210,rows.length*32+12)}" role="img" aria-label="河南地区样本分布">${rows.map((r,i)=>`<text x="0" y="${i*32+24}" class="axis-text">${esc(r.region)}</text><path d="M55 ${i*32+20}H${70+r.count/max*220}" stroke="${palette[i%3]}" stroke-width="2"/><circle cx="${70+r.count/max*220}" cy="${i*32+20}" r="4.5" fill="${palette[i%3]}"/><text x="350" y="${i*32+24}" class="axis-text" text-anchor="end">${number(r.count)}</text>`).join('')}</svg>`;
}
function hourHeatmap(rows){
  if(!rows.some(r=>r.count))return '<div class="chart-empty">当前筛选没有拍摄时刻记录</div>';
  const max=Math.max(1,...rows.map(r=>r.count));
  const lookup=new Map(rows.map(r=>[`${r.month}-${r.hour}`,r.count]));
  return `<div class="heatmap-scroll"><svg class="viz hourmap" viewBox="0 0 720 280" role="img" aria-label="月份与拍摄时刻热力图">${Array.from({length:24},(_,h)=>`<text x="${47+h*27}" y="20" text-anchor="middle" class="axis-text">${h}</text>`).join('')}${Array.from({length:12},(_,m)=>`<text x="2" y="${45+m*18}" class="axis-text">${m+1}月</text>${Array.from({length:24},(_,h)=>{const n=lookup.get(`${m+1}-${h}`)||0;return `<rect x="${35+h*27}" y="${32+m*18}" width="24" height="15" rx="3" fill="#22d3ee" fill-opacity="${n?.18+.82*n/max:.05}"><title>${m+1}月 ${h}时：${n}张</title></rect>`}).join('')}`).join('')}<text x="35" y="272" class="axis-text">横轴为小时（0—23时）；颜色越亮，样本越多</text></svg></div>`;
}
function treemapChart(rows){
  if(!rows.length)return '<div class="chart-empty">当前筛选没有类别样本</div>';
  const allGroups=rows.reduce((a,r)=>{(a[r.crop]??=[]).push(r);return a},{});
  if(treeCrop&&!allGroups[treeCrop])treeCrop='';
  const shown=treeCrop?rows.filter(r=>r.crop===treeCrop):rows,grouped=shown.reduce((a,r)=>{(a[r.crop]??=[]).push(r);return a},{}),total=shown.reduce((s,r)=>s+r.count,0)||1;
  let x=0, html='';
  Object.entries(grouped).forEach(([crop,items])=>{const cropCount=items.reduce((s,r)=>s+r.count,0),width=650*cropCount/total;let y=25;html+=`<text x="${x+5}" y="16" class="axis-text">${width>30?esc(cropName(crop)):''}</text>`;items.forEach((r,i)=>{const h=220*r.count/cropCount,fill=palette[['wheat','corn','soybean'].indexOf(crop)]||palette[0],text=`${r.label} ${number(r.count)}`,limit=Math.max(0,Math.floor((width-12)/10)),label=limit>=text.length?text:limit>2?text.slice(0,limit-1)+'…':'';html+=`<rect x="${x}" y="${y}" width="${width}" height="${h}" fill="${fill}" fill-opacity="${.32+.13*(i%4)}" stroke="#242047" stroke-width="1"><title>${esc(cropName(crop))} · ${esc(r.label)}：${number(r.count)}张，占当前树图 ${(r.count/total*100).toFixed(1)}%</title></rect>${h>17&&label?`<text x="${x+6}" y="${y+h/2+4}" class="cell-text">${esc(label)}</text>`:''}`;y+=h});x+=width});
  return `<div class="tree-controls" role="group" aria-label="展开作物树图"><span>展开查看</span><button class="btn ${!treeCrop?'active':''}" type="button" data-tree-crop="" aria-pressed="${!treeCrop}">全部</button>${Object.entries(allGroups).map(([crop,items])=>`<button class="btn ${treeCrop===crop?'active':''}" type="button" data-tree-crop="${esc(crop)}" aria-pressed="${treeCrop===crop}">${esc(cropName(crop))} ${number(items.reduce((s,r)=>s+r.count,0))}</button>`).join('')}</div><svg class="viz treemap" viewBox="0 0 650 255" role="img" aria-label="作物与病害类别矩形树图">${html}</svg><div class="chart-legend treemap-legend">${Object.entries(grouped).map(([crop,items])=>items.map(r=>`<div><button type="button" data-dataset-crop="${esc(crop)}" data-dataset-class="${esc(r.label)}" aria-label="筛选${esc(cropName(crop))}${esc(r.label)}"><svg viewBox="0 0 10 10" class="legend-dot" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="${palette[['wheat','corn','soybean'].indexOf(crop)]||palette[0]}"/></svg><span>${esc(cropName(crop))} · ${esc(r.label)}</span><strong>${number(r.count)}</strong></button></div>`).join('')).join('')}</div><p class="chart-note">面积保持样本比例；完整类别与数量始终列出。点作物展开，点明细筛选；导出包含完整明细。</p>`;
}
function boxplotChart(rows){
  if(!rows.length)return '<div class="chart-empty">暂无温度分布</div>';
  const lower=Math.floor(Math.min(0,...rows.map(r=>r.min))/10)*10,upper=Math.ceil(Math.max(30,...rows.map(r=>r.max))/10)*10;
  const tx=v=>48+(v-lower)/(upper-lower)*282,ticks=Array.from({length:(upper-lower)/10+1},(_,i)=>lower+i*10);
  return `<svg class="viz boxplot" viewBox="0 0 360 210" role="img" aria-label="各作物温度箱线图">${ticks.map(v=>`<path d="M${tx(v)},18V164" stroke="#4b4772"/><text x="${tx(v)}" y="181" text-anchor="middle" class="axis-text">${v}℃</text>`).join('')}${rows.map((r,i)=>{const y=40+i*42,c=palette[['wheat','corn','soybean'].indexOf(r.crop)]||palette[0];return `<g><title>${esc(cropName(r.crop))} ${number(r.count)}张：最低${r.min}℃，下四分位${r.q1}℃，中位数${r.median}℃，上四分位${r.q3}℃，最高${r.max}℃</title><text x="0" y="${y+4}" class="axis-text">${esc(cropName(r.crop))}</text><path d="M${tx(r.min)},${y}H${tx(r.max)}M${tx(r.min)},${y-7}V${y+7}M${tx(r.max)},${y-7}V${y+7}" stroke="${c}" stroke-width="2"/><rect x="${tx(r.q1)}" y="${y-11}" width="${Math.max(1,tx(r.q3)-tx(r.q1))}" height="22" rx="3" fill="${c}" fill-opacity=".24" stroke="${c}"/><path d="M${tx(r.median)},${y-11}V${y+11}" stroke="#f8fafc" stroke-width="2"/></g>`}).join('')}</svg><p class="chart-note">箱体为中间50%样本，白线为中位数，须为最小/最大值。</p>`;
}
function weatherStack(rows){
  if(!rows.length)return '<div class="chart-empty">当前筛选没有天气记录</div>';
  const groups={};rows.forEach(r=>(groups[r.crop]??=[]).push(r));
  const weather=['晴','多云','阴','小雨','雨后'].filter(w=>rows.some(r=>r.weather===w));
  rows.forEach(r=>{if(!weather.includes(r.weather))weather.push(r.weather)});
  const rowsSvg=Object.entries(groups).map(([crop,items],i)=>{
    const total=items.reduce((s,r)=>s+r.count,0)||1;let x=45;
    const bars=items.map(r=>{const w=290*r.count/total,fill=palette[weather.indexOf(r.weather)%palette.length];const out=`<rect x="${x}" y="${25+i*43}" width="${w}" height="20" fill="${fill}" fill-opacity=".8"><title>${esc(r.weather)}：${number(r.count)}张（${(r.count/total*100).toFixed(1)}%）</title></rect>`;x+=w;return out}).join('');
    return `<text x="0" y="${38+i*43}" class="axis-text">${esc(cropName(crop))}</text>${bars}`;
  }).join('');
  return `<svg class="viz weather-stack" viewBox="0 0 360 220" role="img" aria-label="作物天气构成">${rowsSvg}${weather.map((w,i)=>`<rect x="${(i%3)*115}" y="${166+Math.floor(i/3)*25}" width="9" height="9" fill="${palette[i%palette.length]}"/><text x="${(i%3)*115+15}" y="${175+Math.floor(i/3)*25}" class="axis-text">${esc(w)}</text>`).join('')}</svg>`;
}
function qualityCards(q){
  if(!q?.available)return `<div class="chart-empty">尚未建立图片属性索引<br><small>运行 scripts/audit_dataset.py 后可查看尺寸、比例和文件大小分布</small></div>`;
  return `<div class="quality-summary">${[['可读取',q.readable],['不可读取',q.unreadable],['短边 < 224px',q.small_short_edge],['未扫描',q.unscanned]].map(([label,value])=>`<div><strong>${number(value)}</strong><small>${esc(label)}</small></div>`).join('')}</div><p class="chart-note">已扫描 ${number(q.audited)} / ${number(q.selected_total)} 张。224px 仅为检查参考，不是训练合格线；未评估清晰度、重复图或诊断准确性。</p>`;
}
function dimensionChart(q){
  if(!q?.available||!q.dimensions.length)return '<div class="chart-empty">暂无可读取图片的尺寸记录</div>';
  const max=Math.max(256,...q.dimensions.flatMap(r=>[r.width,r.height])),ceiling=Math.ceil(max/256)*256,m=Math.max(...q.dimensions.map(r=>r.count)),x=v=>52+v/ceiling*562,y=v=>222-v/ceiling*195;
  return `<svg class="viz dimensions" viewBox="0 0 650 270" role="img" aria-label="图片宽高分布气泡图">${[0,.25,.5,.75,1].map(f=>`<path d="M52,${y(f*ceiling)}H620M${x(f*ceiling)},27V222" stroke="#4b4772"/><text x="42" y="${y(f*ceiling)+4}" class="axis-text" text-anchor="end">${Math.round(f*ceiling)}</text><text x="${x(f*ceiling)}" y="243" class="axis-text" text-anchor="middle">${Math.round(f*ceiling)}</text>`).join('')}${[...q.dimensions].sort((a,b)=>b.count-a.count).map(r=>`<circle cx="${x(r.width)}" cy="${y(r.height)}" r="${3+Math.sqrt(r.count/m)*17}" fill="#22d3ee" fill-opacity=".65" stroke="#a5f3fc"><title>${r.width}×${r.height}px：${number(r.count)}张，平均${(r.mean_bytes/1024).toFixed(1)}KB</title></circle>`).join('')}<text x="52" y="14" class="axis-text">高度 / px</text><text x="540" y="265" class="axis-text">宽度 / px</text></svg><p class="chart-note">圆越大，样本越多；宽高按 EXIF 方向校正，不修改原图。</p>`;
}
function fileSizeChart(q){
  if(!q?.available||!q.file_sizes.length)return '<div class="chart-empty">暂无文件大小记录</div>';
  const order=['<100KB','100–500KB','500KB–1MB','1–5MB','≥5MB'],counts=new Map(q.file_sizes.map(r=>[r.name,r.count])),max=Math.max(1,...counts.values());
  return `<svg class="viz size-histogram" viewBox="0 0 650 260" role="img" aria-label="图片文件大小分组频数图">${[0,.25,.5,.75,1].map(f=>`<path d="M50,${205-f*170}H625" stroke="#4b4772"/><text x="40" y="${209-f*170}" text-anchor="end" class="axis-text">${number(Math.round(max*f))}</text>`).join('')}${order.map((name,i)=>{const count=counts.get(name)||0,h=count/max*170;return `<rect x="${65+i*112}" y="${205-h}" width="70" height="${h}" rx="4" fill="#a78bfa"><title>${esc(name)}：${number(count)}张</title></rect><text x="${100+i*112}" y="${195-h}" text-anchor="middle" class="cell-text">${number(count)}</text><text x="${100+i*112}" y="229" text-anchor="middle" class="axis-text">${esc(name)}</text>`}).join('')}<text x="50" y="16" class="axis-text">图片数 / 张（按文件大小区间分组）</text></svg>`;
}
function datasetCharts(data,crops,months){
  if(datasetView==='structure')return chartCard('作物与病害层级','面积对应原标签样本数',treemapChart(data.classes),'chart-wide')+chartCard('河南地区分布','地区上下文样本数',regionChart(data.regions))+chartCard('各类别完整数量','点击类别联动筛选',`<div class="class-list">${data.classes.map((r,i)=>`<button type="button" class="class-filter" data-dataset-crop="${esc(r.crop)}" data-dataset-class="${esc(r.label)}"><span class="class-rank">${String(i+1).padStart(2,'0')}</span><span>${esc(cropName(r.crop))} · ${esc(r.label)}</span><strong>${number(r.count)}</strong></button>`).join('')||'<div class="chart-empty">当前筛选没有样本</div>'}</div>`,'chart-wide')+chartCard('作物构成','原始类别统计',ringChart(crops,number(data.total),'图像样本'));
  if(datasetView==='environment')return chartCard('月份与拍摄时刻','24小时 × 12个月',hourHeatmap(data.hours),'chart-wide')+chartCard('作物温度分布','最小值、四分位与最大值',boxplotChart(data.temperature_summary))+chartCard('季节采集矩阵','月份 × 作物',heatmap(data),'chart-wide')+chartCard('天气构成','各作物内占比',weatherStack(data.weather))+chartCard('气温与采集月份','圆点大小表示样本量',scatterChart(data),'chart-wide')+chartCard('河南地区分布','地区上下文样本数',regionChart(data.regions));
  if(datasetView==='quality')return chartCard('图片宽高分布','像素尺寸 × 样本量',dimensionChart(data.quality),'chart-wide')+chartCard('图片属性扫描','原图只读检查',qualityCards(data.quality))+chartCard('文件大小分布','数量 / 大小区间',fileSizeChart(data.quality),'chart-wide')+chartCard('图片比例构成','宽高比 0.9—1.1 计为近方形',data.quality?.available&&data.quality.aspect_ratios.length?ringChart(data.quality.aspect_ratios,number(data.quality.readable),'可读取图片'):'<div class="chart-empty">暂无图片比例记录</div>');
  return chartCard('采集月份分布','张 / 月',lineChart(months,{caption:'样本月份'}),'chart-wide')+chartCard('作物构成','原始类别统计',ringChart(crops,number(data.total),'图像样本'))+chartCard('作物与病害层级','面积对应原标签样本数',treemapChart(data.classes),'chart-wide')+chartCard('作物温度分布','最小值、四分位与最大值',boxplotChart(data.temperature_summary));
}
async function datasetDashboard(){
  const [data,samples]=await Promise.all([api(`/api/dataset?${queryString()}`),api(`/api/dataset/samples?${queryString()}&page=${datasetPage}`)]);
  datasetSnapshot=data;
  const crops=data.crops.map(c=>({name:c.name,count:data.classes.filter(r=>r.crop===c.id).reduce((s,r)=>s+r.count,0)}));
  const months=Array.from({length:12},(_,i)=>({name:`${i+1}月`,count:data.months.filter(r=>r.month===i+1).reduce((s,r)=>s+r.count,0)}));
  const classCount=data.classes.filter(r=>r.label!=='健康').length,healthy=data.classes.filter(r=>r.label==='健康').reduce((s,r)=>s+r.count,0);
  const crop=data.crops.find(c=>c.id===datasetFilters.crop);
  return heading('数据集概览','查看原始类别、样本分布与图片质量；补充时间和环境仅供情境展示。',`<a href="#analytics" class="btn">识别结果分析 ${icon('arrow')}</a><select id="chart-export-format" class="scope-select" aria-label="图表导出格式"><option value="png">PNG 图片</option><option value="svg">SVG 矢量图</option></select><button class="btn primary" data-viz-export="dataset">${icon('download')}导出图表</button>`)
  +`<div class="data-view-label"><span class="dot-gold"></span>数据集视图<span>图像与类别来自原始数据 · 共 ${number(data.total)} 张</span></div>
  <form id="dataset-filters" class="panel toolbar viz-filters"><label>作物<select name="crop"><option value="">全部作物</option>${data.crops.map(c=>`<option value="${c.id}" ${datasetFilters.crop===c.id?'selected':''}>${c.name}</option>`).join('')}</select></label><label>类别<select name="label"><option value="">全部类别</option>${(crop?crop.labels:[...new Set(data.crops.flatMap(c=>c.labels))]).map(l=>`<option value="${esc(l)}" ${datasetFilters.label===l?'selected':''}>${esc(l)}</option>`).join('')}</select></label><label>月份<select name="month"><option value="">全年</option>${Array.from({length:12},(_,i)=>`<option value="${i+1}" ${String(datasetFilters.month)===String(i+1)?'selected':''}>${i+1}月</option>`).join('')}</select></label><label>地区<select name="region"><option value="">河南全省</option>${data.all_regions.map(r=>`<option ${datasetFilters.region===r?'selected':''}>${esc(r)}</option>`).join('')}</select></label><button class="btn" type="submit">筛选</button><button class="btn link-btn" type="button" data-dataset-reset>重置</button><a href="/api/dataset/export?${esc(queryString())}" class="btn export-csv">导出CSV</a></form>
  <div class="stats dataset-stats">${[['图像样本',number(data.total),'张'],['病害类别',classCount,'类'],['健康样本',number(healthy),'张'],['采集地区',data.regions.length,'个']].map((r,i)=>`<div class="stat"><span class="stat-index">0${i+1}</span><div class="stat-top">${r[0]}</div><div class="stat-value">${r[1]}<span>${r[2]}</span></div><div class="stat-foot">${['保留原始图像与标签','原标签独立保留','包含三类作物健康图像','河南地区上下文'][i]}</div></div>`).join('')}</div>
  <div class="viz-perspectives" role="group" aria-label="数据分析视角">${[['overview','总览'],['structure','样本结构'],['environment','时间环境'],['quality','图片质量']].map(([key,label])=>`<button type="button" class="btn ${datasetView===key?'active':''}" aria-pressed="${datasetView===key}" data-dataset-view="${key}">${label}</button>`).join('')}<span class="chart-note">切换视角查看详细分析</span></div>
  <div id="dataset-charts" class="visual-grid">${datasetCharts(data,crops,months)}</div>
  <section class="panel sample-section"><div class="panel-head"><h2>样本图像与采集信息</h2><span class="small muted">${number(samples.total)} 张 · 第 ${samples.page} / ${samples.pages} 页</span></div><div class="sample-grid">${samples.items.map(r=>`<article class="sample-card"><img loading="lazy" src="/api/dataset/samples/${r.id}/thumbnail" alt="${esc(cropName(r.crop))} ${esc(r.label)} 数据集图像"><div><strong>${esc(cropName(r.crop))} · ${esc(r.label)}</strong><p>${esc(r.region)} · ${r.temperature}℃ · ${esc(r.weather)}</p><small>${esc(when(r.captured_at))}</small></div></article>`).join('')||'<div class="chart-empty">没有匹配的样本</div>'}</div><div class="pagination"><button class="btn" data-dataset-page="${samples.page-1}" ${samples.page<=1?'disabled':''}>上一页</button><span>${samples.page} / ${samples.pages}</span><button class="btn" data-dataset-page="${samples.page+1}" ${samples.page>=samples.pages?'disabled':''}>下一页</button></div></section>
  <details class="panel provenance"><summary>数据来源与训练使用说明</summary><p>${esc(data.provenance.description)}</p><p>补充规则：${esc(data.provenance.version)}。原始采集信息未知时保留为空；图片及 EXIF 均未改动。训练仅使用图像和原标签；CSV 保留 context_source 与 original_* 字段。</p></details>`;
}
async function analyticsDashboard(){
  const data=await api(`/api/insights?scope=${scope}`);insightSnapshot=data;
  const statuses=data.statuses.map(r=>({name:analysisLabels[r.status]||r.status,count:r.count})),total=statuses.reduce((s,r)=>s+r.count,0);
  const predictions=Object.values(data.predictions.reduce((acc,r)=>{const k=r.crop+' '+r.label;acc[k]??={name:`${cropName(r.crop)} · ${r.label}`,count:0};acc[k].count++;return acc;},{}));
  return heading('识别结果分析','根据已保存照片、实际模型输出和人工复核记录生成。',`<a href="#dataset" class="btn">数据集视图</a><select id="chart-export-format" class="scope-select" aria-label="图表导出格式"><option value="png">PNG 图片</option><option value="svg">SVG 矢量图</option></select><button class="btn primary" data-viz-export="analytics">${icon('download')}导出图表</button>`,true)+`<div id="analytics-charts" class="visual-grid">${chartCard('照片入库趋势','实际入库日期',lineChart(data.trend.map(r=>({name:r.day.slice(5),count:r.count})),{caption:'照片入库'}),'chart-wide')}${chartCard('分析任务状态','当前筛选范围',ringChart(statuses,number(total),'已保存照片'))}${chartCard('模型病害分布','每张照片最新模型输出',predictions.length?ringChart(predictions,number(data.predictions.length),'模型结果'):'<div class="chart-empty">模型尚未产生预测结果<br><small>接入已训练模型后自动生成分布图</small></div>','chart-wide')}${chartCard('人工复核构成','独立于模型预测',data.reviews.length?ringChart(data.reviews.map(r=>({name:`${cropName(r.crop)} · ${r.label}`,count:r.count})),number(data.reviews.reduce((s,r)=>s+r.count,0)),'复核记录'):'<div class="chart-empty">尚无已确认的人工复核记录</div>')}</div>`;
}
async function exportCharts(id){
  const container=document.getElementById(`${id}-charts`);if(!container)return;
  const charts=[...container.querySelectorAll('svg.viz')];if(!charts.length){toast('当前没有可导出的图表');return;}
  const width=1440,columns=2,cellWidth=660;
  const rowHeights=Array.from({length:Math.ceil(charts.length/columns)},(_,row)=>Math.max(...charts.slice(row*columns,row*columns+columns).map(c=>385+Math.ceil(c.closest('.chart-card').querySelectorAll('.chart-legend>div').length/3)*23)));
  const height=150+rowHeights.reduce((s,h)=>s+h,0);
  const viewNames={overview:'总览',structure:'样本结构',environment:'时间环境',quality:'图片质量'};
  let body=`<rect width="${width}" height="${height}" fill="#1e1b4b"/><text x="40" y="46" fill="#f8fafc" font-size="26">农田卫士 · ${id==='dataset'?viewNames[datasetView]:'业务分析图表'}</text><text x="40" y="79" fill="#b8b8d5" font-size="14">${id==='dataset'?'图像和标签为原始资料；时间、地区及天气为补充上下文。图片属性来自只读扫描。':'来自实际上传、模型预测与人工复核记录'} · ${esc(new Date().toLocaleDateString())}</text>`;
  charts.forEach((chart,i)=>{
    const x=40+(i%columns)*700,y=145+rowHeights.slice(0,Math.floor(i/columns)).reduce((s,h)=>s+h,0),cloned=chart.cloneNode(true),card=chart.closest('.chart-card');
    cloned.setAttribute('x',String(x));cloned.setAttribute('y',String(y));cloned.setAttribute('width',String(cellWidth));cloned.setAttribute('height','290');
    // Each exported chart owns its gradient IDs, so future repeated chart types remain self contained.
    cloned.querySelectorAll('[id]').forEach(el=>{const old=el.id,next=`export-${i}-${old}`;el.id=next;cloned.querySelectorAll('[fill],[stroke]').forEach(node=>{for(const key of ['fill','stroke'])if(node.getAttribute(key)===`url(#${old})`)node.setAttribute(key,`url(#${next})`);});});
    body+=`<text x="${x}" y="${y-16}" fill="#f8fafc" font-size="17">${esc(card.querySelector('h2').textContent)}</text>`+cloned.outerHTML;
    const legend=[...card.querySelectorAll('.chart-legend>div')];
    legend.forEach((row,j)=>{const col=j%3,line=Math.floor(j/3),label=[...row.querySelectorAll('span,strong')].map(n=>n.textContent.trim()).join(' '),fill=row.querySelector('circle')?.getAttribute('fill')||'#a78bfa';body+=`<circle cx="${x+8+col*215}" cy="${y+321+line*23}" r="4" fill="${fill}"/><text x="${x+20+col*215}" y="${y+325+line*23}" fill="#c9c7df" font-size="12">${esc(label)}</text>`;});
  });
  if(id==='dataset'&&datasetView==='quality'&&datasetSnapshot.quality?.available){const q=datasetSnapshot.quality;body+=`<text x="40" y="${height-17}" fill="#b8b8d5" font-size="13">可读取 ${q.readable} 张；不可读取 ${q.unreadable} 张；短边低于224px ${q.small_short_edge} 张；未扫描 ${q.unscanned} 张。属性检查不等于训练质量认证。</text>`;}
  const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><style>text{font-family:Microsoft YaHei,sans-serif}.viz{fill:none;stroke:none}.axis-text{fill:#b8b8d5;font-size:11px}.cell-text{fill:#f8fafc;font-size:11px}.ring-value{fill:#f8fafc;font-size:24px}</style>${body}</svg>`;
  let blob=new Blob([svg],{type:'image/svg+xml;charset=utf-8'}),format=document.getElementById('chart-export-format')?.value||'png';
  if(format==='png'){
    const source=URL.createObjectURL(blob),image=new Image();
    try{await new Promise((resolve,reject)=>{image.onload=resolve;image.onerror=()=>reject(new Error('图表转图片失败，请选择 SVG 格式重试'));image.src=source;});const canvas=document.createElement('canvas');canvas.width=width*2;canvas.height=height*2;const context=canvas.getContext('2d');context.scale(2,2);context.drawImage(image,0,0,width,height);blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw new Error('无法生成PNG图片');}finally{URL.revokeObjectURL(source);}
  }
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=`farmguard-${id}-${id==='dataset'?datasetView+'-':''}${Date.now()}.${format}`;link.click();setTimeout(()=>URL.revokeObjectURL(url),5000);toast(format==='png'?'已导出高清 PNG 图表':'已导出可编辑的 SVG 图表');
}
document.addEventListener('submit',async e=>{
  if(e.target.id!=='dataset-filters')return;
  e.preventDefault();
  try{
    if(e.target.id==='dataset-filters'){const next=formObject(e.target);if(next.crop!==datasetFilters.crop)next.label='';datasetFilters=next;datasetPage=1;await render();}

  }catch(error){toast(error.message,true);}
});
document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-dataset-page],[data-dataset-reset],[data-viz-export],[data-dataset-view],[data-dataset-class],[data-tree-crop]');if(!b)return;
  try{
    if(b.hasAttribute('data-tree-crop')){treeCrop=b.dataset.treeCrop;const card=b.closest('.chart-card');card.querySelector('.chart-body').innerHTML=treemapChart(datasetSnapshot.classes);card.querySelector(`[data-tree-crop="${treeCrop}"]`)?.focus();}
    else if(b.hasAttribute('data-dataset-view')){datasetView=b.dataset.datasetView;await render();}
    else if(b.hasAttribute('data-dataset-class')){datasetFilters={...datasetFilters,crop:b.dataset.datasetCrop,label:b.dataset.datasetClass};datasetPage=1;await render();}
    else if(b.hasAttribute('data-dataset-page')){datasetPage=Number(b.dataset.datasetPage);await render();}
    else if(b.hasAttribute('data-dataset-reset')){datasetFilters={};datasetPage=1;await render();}
    else if(b.dataset.vizExport)await exportCharts(b.dataset.vizExport);

  }catch(error){toast(error.message,true);}
});
