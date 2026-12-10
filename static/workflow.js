'use strict';

async function workflowPage() {
  const stats=await api('/api/summary?scope=real');
  const steps=['田块建档','拍摄条件','巡田拍摄','返航回传','病害分析','人工复核','配药协作','归档复检'];
  return `<div class="workflow-heading"><div><div class="header-kicker">FIELD GUARDIAN / 河南智慧农田</div><h1>从田间采集，到植保协作</h1><p>让照片有归属，让判断有依据，让每一次处理可追溯。</p></div><div class="heading-actions"><button class="btn" type="button" data-workflow-expand>${icon('field')}沉浸展示</button><a class="btn primary" href="#upload">${icon('upload')}开始采集</a></div></div>
    <section class="workflow-stage" id="workflow-stage" aria-label="三维工作流程"><iframe title="农田卫士三维交互流程" src="/workflow-scene" allow="fullscreen" loading="eager"></iframe><a class="workflow-exit" href="#cockpit">进入环境感知与总览 ${icon('arrow')}</a><button class="workflow-close" type="button" data-workflow-close aria-label="退出沉浸展示">${icon('close')}</button></section>
    <div class="workflow-status"><span><i></i>本机业务记录</span><strong>${Number(stats.saved||0).toLocaleString()} <small>张已归档原图</small></strong><strong>${Number(stats.waiting||0).toLocaleString()} <small>张等待分析</small></strong><strong>${Number(stats.pending_review||0).toLocaleString()} <small>张待复核</small></strong><a href="#cockpit">查看实时态势 ${icon('arrow')}</a></div>
    <details class="workflow-accessible panel"><summary>查看文字流程与当前接入范围</summary><ol>${steps.map((s,i)=>`<li><b>${s}</b><span>${['田块、作物、种植季与实际坐标','按逐小时预报提供拍摄参考，资料不足不放行','本地与手机模拟采集；飞控尚未接入','基地目录后台监测，稳定文件自动校验归档',config.model_connected?'YOLOv8 先识别作物，再路由至三类作物病害模型；低分转复核':'三类作物模型待训练接入，当前保留等待状态','人工确认病害后创建站内处理通知','外部配药与喷洒设备预留，不下发真实指令','已有档案可追溯；复检对比后续扩展'][i]}</span></li>`).join('')}</ol></details>`;
}
document.addEventListener('click',async event=>{
  if(event.target.closest('[data-workflow-expand]')){
    const stage=document.getElementById('workflow-stage');
    try{await stage.requestFullscreen();}catch(_){stage.classList.add('immersive');toast('已切换沉浸展示；可点右上角退出。');}
  }
  if(event.target.closest('[data-workflow-close]')){
    document.getElementById('workflow-stage')?.classList.remove('immersive');
    if(document.fullscreenElement)await document.exitFullscreen();
  }
});
document.addEventListener('keydown',event=>{if(event.key==='Escape')document.getElementById('workflow-stage')?.classList.remove('immersive');});
