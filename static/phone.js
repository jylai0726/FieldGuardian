'use strict';
const token=document.body.dataset.token, endpoint=`/api/phone/${encodeURIComponent(token)}`;
const $=s=>document.querySelector(s), list=$('#phone-list'), status=$('#phone-status');
let files=[],busy=false,active=true,stream=null;
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function message(text,error=false){status.textContent=text;status.className=`status ${error?'error':'ok'}`;}
function draw(){
  list.innerHTML=files.map((f,i)=>`<div class="file"><img src="${f.url}" alt="待上传照片"><div><b>${esc(f.file.name)}</b><small>${(f.file.size/1048576).toFixed(1)} MB · ${esc(f.state)}</small></div><button class="btn" data-remove="${i}" ${busy?'disabled':''} aria-label="移除 ${esc(f.file.name)}">移除</button></div>`).join('');
  $('#phone-upload').disabled=busy||!active||!files.length;
  $('#phone-clear').disabled=busy||!files.length;
  $('#phone-upload').textContent=busy?'正在上传…':'上传照片';
}
function addFiles(input){
  if(busy||!active)return;
  const problems=[];
  for(const file of input){
    if(files.length>=50){problems.push('队列最多50张');break;}
    if(!/\.(jpe?g|png|webp)$/i.test(file.name)||!['image/jpeg','image/png','image/webp'].includes(file.type)){problems.push(`${file.name}：请使用JPG、PNG或WebP`);continue;}
    if(file.size>20*1048576){problems.push(`${file.name}：超过20MB`);continue;}
    files.push({file,url:URL.createObjectURL(file),state:'待上传'});
  }
  draw();message(problems.length?problems.join('\n'):`已选择 ${files.length} 张照片`,!!problems.length);
}
for(const id of ['#camera-picker','#phone-files'])$(id).addEventListener('change',e=>{addFiles(e.target.files);e.target.value='';});
list.addEventListener('click',e=>{const i=e.target.dataset.remove;if(i!=null&&!busy){URL.revokeObjectURL(files[i].url);files.splice(Number(i),1);draw();}});
$('#phone-clear').addEventListener('click',()=>{if(busy)return;files.forEach(f=>URL.revokeObjectURL(f.url));files=[];draw();message('已清空待上传队列');});
async function heartbeat(){
  try{const r=await fetch(`${endpoint}/status`,{cache:'no-store'});const data=await r.json();if(!r.ok){if([404,410].includes(r.status)){active=false;stopCamera();}throw Error(data.error||'连接不可用');}$('#connection-state').textContent=`连接正常 · 已保存 ${data.uploaded} 张`;}
  catch(e){$('#connection-state').textContent=e.message;}
  const mins=Math.ceil((Date.parse(document.body.dataset.expires)-Date.now())/60000);
  $('#expires').textContent=mins>0?`剩余 ${mins} 分钟`:'连接已到期';
  if(mins<=0){active=false;stopCamera();}draw();
}
function uploadOne(item){return new Promise((resolve,reject)=>{
  const data=new FormData();data.append('file',item.file);
  const xhr=new XMLHttpRequest();xhr.open('POST',`${endpoint}/photos`);xhr.timeout=120000;
  xhr.upload.onprogress=e=>{item.state=e.lengthComputable?`上传中 ${Math.round(e.loaded/e.total*100)}%`:'上传中';draw();};
  xhr.onload=()=>{let data;try{data=JSON.parse(xhr.responseText);}catch{reject(Error('服务响应异常'));return;}if(xhr.status<200||xhr.status>=300){if([404,410].includes(xhr.status))active=false;reject(Error(data.error||'上传失败'));}else resolve(data);};
  xhr.onerror=()=>reject(Error('网络中断，请重试'));xhr.ontimeout=()=>reject(Error('上传超时，请重试'));xhr.send(data);
});}
$('#phone-upload').addEventListener('click',async()=>{
  if(busy||!active)return;busy=true;draw();let count=0;const failed=[],completed=[];
  for(const item of files){
    if(!active){item.state='连接失效';failed.push(item);continue;}
    try{await uploadOne(item);count++;item.state='已保存';completed.push(item);}
    catch(e){item.state=e.message;failed.push(item);}
  }
  files=failed;busy=false;draw();setTimeout(()=>completed.forEach(item=>URL.revokeObjectURL(item.url)),500);message(`已保存 ${count} 张${failed.length?`，${failed.length} 张待重试`:'，电脑端可查看任务与分析状态'}`,!!failed.length);await heartbeat();
});
function stopCamera(){if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('#viewfinder').srcObject=null;$('#camera-panel').hidden=true;}
$('#live-camera').addEventListener('click',async()=>{
  if(!active)return;
  if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){message('当前浏览器不支持实时取景，请使用“相机拍摄”按钮。',true);return;}
  try{stopCamera();message('正在申请相机权限…');stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1920}},audio:false});$('#viewfinder').srcObject=stream;$('#camera-panel').hidden=false;await $('#viewfinder').play();message('取景已开启，点击拍摄加入队列。');}
  catch(e){stopCamera();message('未能开启实时取景，请允许相机权限，或使用“相机拍摄”按钮。',true);}
});
$('#stop-camera').addEventListener('click',stopCamera);
$('#snapshot').addEventListener('click',()=>{
  const video=$('#viewfinder');if(!video.videoWidth||busy)return;
  const canvas=document.createElement('canvas');canvas.width=video.videoWidth;canvas.height=video.videoHeight;canvas.getContext('2d').drawImage(video,0,0);
  canvas.toBlob(blob=>{if(blob)addFiles([new File([blob],`field-${Date.now()}.jpg`,{type:'image/jpeg'})]);},'image/jpeg',.92);
});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopCamera();});
window.addEventListener('beforeunload',e=>{stopCamera();if(busy){e.preventDefault();e.returnValue='';}});
heartbeat();setInterval(heartbeat,15000);
