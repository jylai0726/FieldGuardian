function boot(){
'use strict';
const T=THREE;
const $=(s,r=document)=>r.querySelector(s);
const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const lerp=(a,b,t)=>a+(b-a)*t;
const smooth=(a,b,x)=>{const t=clamp((x-a)/(b-a));return t*t*(3-2*t);};
const sstep=x=>{x=clamp(x);return x*x*(3-2*x);};
const ease=x=>{x=clamp(x);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;};
const seg=(t,a,b)=>clamp((t-a)/(b-a));
const V3=(x=0,y=0,z=0)=>new T.Vector3(x,y,z);
const pad2=n=>String(n).padStart(2,'0');
function mulberry(a){return function(){a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}
const rnd=mulberry(20261126);

const COL={own:0x10b981,iface:0xf59e0b,ext:0x38bdf8,alert:0xef4444,scan:0x34d399};
const CSS={own:'#10b981',iface:'#f59e0b',ext:'#38bdf8',alert:'#ef4444',scan:'#34d399',text:'#f1f5f3',dim:'#b4c3bc',mute:'#7e9088',line:'rgba(255,255,255,.14)'};
const OWNER={own:'系统功能',iface:'模拟环节',ext:'后续预留'};
let sceneTheme='dark';
function readHostTheme(){
  try{
    if(window.parent&&window.parent!==window&&window.parent.document){
      const pt=window.parent.document.documentElement.getAttribute('data-theme');
      if(pt==='light'||pt==='dark')return pt;
    }
  }catch(_){}
  try{
    const saved=localStorage.getItem('fg_theme');
    if(saved==='light'||saved==='dark')return saved;
  }catch(_){}
  return 'dark';
}

/* ---------- 地块与病害数据 ---------- */
const COLS=6,ROWS=4,ZS=5,FW=30,FD=20,NZ=COLS*ROWS;
// 严重度 0–3 级：喷洒前 / 喷洒 48 h 后
const LB=[0,0,1,1,0,0, 0,1,2,3,1,0, 0,0,2,2,1,0, 0,0,0,1,0,0];
const LA=[0,0,0,0,0,0, 0,0,1,1,0,0, 0,0,1,1,0,0, 0,0,0,0,0,0];
const zx=z=>-FW/2+ZS/2+ZS*(z%COLS);
const zz=z=>-FD/2+ZS/2+ZS*Math.floor(z/COLS);
const zname=z=>String.fromCharCode(65+z%COLS)+(Math.floor(z/COLS)+1);
const zoneOf=(x,z)=>{const c=clamp(Math.floor((x+FW/2)/ZS),0,COLS-1),r=clamp(Math.floor((z+FD/2)/ZS),0,ROWS-1);return r*COLS+c;};
const DZ=['','','brown_spot','rice_blast','','',
          '','brown_spot','rice_blast','rice_blast','planthopper','',
          '','','sheath_blight','sheath_blight','planthopper','',
          '','','','sheath_blight','',''];
const DIS={
  rice_blast:{zh:'稻瘟病',prior:.86,conf:.91,color:'#f472b6'},
  sheath_blight:{zh:'纹枯病',prior:.74,conf:.83,color:'#ffb347'},
  planthopper:{zh:'稻飞虱',prior:.67,conf:.77,color:'#d58bff'},
  brown_spot:{zh:'褐斑病',prior:.58,conf:.72,color:'#e6d36a'},
  bacterial_blight:{zh:'白叶枯病',prior:.22,conf:.41,color:'#bcb9d8'}
};
const fuse=d=>d.conf*(0.4+0.6*d.prior);
const DOSE=[0,.8,1.5,2.4];                       // 每个区块的喷液量（L）
const sum=a=>a.reduce((x,y)=>x+y,0);
const cnt=(a,l)=>a.filter(v=>v===l).length;
const totalDose=sum(LB.map(l=>DOSE[l]));
const sumB=sum(LB),sumA=sum(LA),dzB=LB.filter(v=>v>0).length,dzA=LA.filter(v=>v>0).length;
const HOT=LB.indexOf(3);

// 严重度 0–3 → 颜色
const LV=[[.25,.9,.6],[1,.84,.25],[1,.52,.2],[1,.22,.28]];
function lvRGB(f,o){f=clamp(f,0,3);const i=Math.min(2,Math.floor(f)),k=f-i,a=LV[i],b=LV[i+1];o[0]=lerp(a[0],b[0],k);o[1]=lerp(a[1],b[1],k);o[2]=lerp(a[2],b[2],k);return o;}
const _rgb=[0,0,0];
const lvCss=(f,a=1)=>{lvRGB(f,_rgb);return `rgba(${Math.round(_rgb[0]*255)},${Math.round(_rgb[1]*255)},${Math.round(_rgb[2]*255)},${a})`;};

const D0=new Date();
const ymd=`${D0.getFullYear()}${pad2(D0.getMonth()+1)}${pad2(D0.getDate())}`;
const isoDate=`${D0.getFullYear()}-${pad2(D0.getMonth()+1)}-${pad2(D0.getDate())}`;
const TASK=`patrol-${ymd}-001`,MISSION=`m-${ymd}-001`,RX=`rx-${ymd}-001`,RC=`rc-${ymd}-001`;

/* ---------- 气象决策引擎（本组负责的核心规则） ---------- */
const W={temp:26,hum:85,wind:2.1,rain:0,days:2,src:'api'};
const PRESET={
  ok:{temp:26,hum:85,wind:2.1,rain:0,days:2},
  wind:{temp:26,hum:85,wind:11.5,rain:0,days:2},
  rain:{temp:24,hum:93,wind:3.5,rain:4.2,days:2},
  calm:{temp:14,hum:52,wind:1.5,rain:0,days:1}
};
const riskOf=w=>Math.round(100*clamp(smooth(60,90,w.hum)*.6+clamp(1-Math.abs(w.temp-26)/9)*.4));
function decide(w){
  const safe=[
    {ok:w.wind<=8,n:'风速',v:w.wind.toFixed(1)+' m/s',r:'≤ 8'},
    {ok:w.rain<=.5,n:'降雨',v:w.rain.toFixed(1)+' mm/h',r:'≤ 0.5'},
    {ok:w.temp>=5&&w.temp<=38,n:'气温',v:w.temp.toFixed(1)+' °C',r:'5 ~ 38'}];
  const risk=riskOf(w);
  const biz=[
    {ok:risk>=60,n:'病害风险指数',v:String(risk),r:'≥ 60'},
    {ok:w.days>=3,n:'距上次巡检',v:w.days+' 天',r:'≥ 3（兜底）'}];
  const canFly=safe.every(s=>s.ok),shouldFly=biz.some(b=>b.ok);
  const verdict=!canFly?'nofly':(!shouldFly?'skip':'go');
  return {safe,biz,risk,canFly,shouldFly,fly:canFly&&shouldFly,verdict};
}
const VERDICT={
  go:['放行','派出巡检无人机'],
  skip:['无需巡检','天气不在病害高发区间，记录后结束'],
  nofly:['禁飞','不满足飞行安全条件，推迟到下一个窗口']
};

/* ============================================================
   Part 2  three.js 场景
   ============================================================ */
let renderer;
try{
  renderer=new T.WebGLRenderer({canvas:$('#gl'),antialias:true,powerPreference:'high-performance'});
}catch(err){
  $('#failT').textContent='浏览器没有启用 WebGL';
  $('#failM').textContent='请换用最新版 Chrome、Edge 或 Safari，并确认已开启硬件加速。';
  $('#fail').style.display='flex';return;
}
renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));
const scene=new T.Scene();
const SKYC=new T.Color(0x07161d);
scene.background=SKYC.clone();
scene.fog=new T.FogExp2(0x07161d,.0075);
const camera=new T.PerspectiveCamera(42,1,.5,700);

const mkCanvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
const glowTex=(()=>{const c=mkCanvas(128,128),g=c.getContext('2d');const gr=g.createRadialGradient(64,64,0,64,64,64);
  gr.addColorStop(0,'rgba(255,255,255,1)');gr.addColorStop(.22,'rgba(255,255,255,.5)');gr.addColorStop(1,'rgba(255,255,255,0)');
  g.fillStyle=gr;g.fillRect(0,0,128,128);return new T.CanvasTexture(c);})();
function glow(color,size,opacity){
  const m=new T.SpriteMaterial({map:glowTex,color,blending:T.AdditiveBlending,transparent:true,depthWrite:false,opacity:opacity==null?1:opacity});
  const s=new T.Sprite(m);s.scale.set(size,size,1);return s;
}
const lam=(c,o)=>new T.MeshLambertMaterial(Object.assign({color:c},o||{}));
const bas=(c,o)=>new T.MeshBasicMaterial(Object.assign({color:c},o||{}));
function bx(w,h,d,mat,x,y,z,parent){const m=new T.Mesh(new T.BoxGeometry(w,h,d),mat);m.position.set(x,y,z);(parent||scene).add(m);return m;}
function cy(rt,rb,h,mat,x,y,z,parent,sg){const m=new T.Mesh(new T.CylinderGeometry(rt,rb,h,sg||20),mat);m.position.set(x,y,z);(parent||scene).add(m);return m;}
function bez(a,c,b,p,o){const q=1-p;return o.set(q*q*a.x+2*q*p*c.x+p*p*b.x,q*q*a.y+2*q*p*c.y+p*p*b.y,q*q*a.z+2*q*p*c.z+p*p*b.z);}
const _c=V3(),_v=V3();

/* ---------- 灯光 ---------- */
const hemi=new T.HemisphereLight(0x8be8cb,0x0b1610,.82);scene.add(hemi);
const sunL=new T.DirectionalLight(0xffe6ba,.95);sunL.position.set(-30,40,-20);scene.add(sunL);
const fillL=new T.DirectionalLight(0x38bdf8,.30);fillL.position.set(30,20,30);scene.add(fillL);

/* ---------- 关键位置 ---------- */
const P={
  server:V3(-6,4.2,-17),core:V3(-6,7.4,-17),sensor:V3(-19,6.6,-13),cloud:V3(-16,17,-24),
  nestPad:V3(-22,.65,1.5),nestHover:V3(-22,8.5,1.5),nestTop:V3(-22,2.6,1.5),
  dockPad:V3(22,1.3,9.5),dockHover:V3(22,4.4,9.5),
  dosing:V3(23.5,3.4,-3.2)
};

/* ---------- 地面（Linear 暗色 / 浅色双主题自适应） ---------- */
const ground=new T.Mesh(new T.PlaneGeometry(500,500),bas(0x080d11));ground.rotation.x=-Math.PI/2;ground.position.y=-.05;scene.add(ground);
const grid=new T.GridHelper(300,150,0x10b981,0x162520);grid.position.y=-.02;grid.material.transparent=true;grid.material.opacity=.26;scene.add(grid);
const gridLight=new T.GridHelper(300,150,0x15803d,0xb2c5bb);gridLight.position.y=-.02;gridLight.material.transparent=true;gridLight.material.opacity=.32;gridLight.visible=false;scene.add(gridLight);
const pool=new T.Mesh(new T.PlaneGeometry(110,80),bas(0x10b981,{map:glowTex,transparent:true,opacity:.26,blending:T.AdditiveBlending,depthWrite:false}));
pool.rotation.x=-Math.PI/2;pool.position.set(0,-.03,-2);scene.add(pool);

/* ---------- 农田 ---------- */
const soilGeo=new T.BoxGeometry(FW+1,.4,FD+1);
const soil=new T.Mesh(soilGeo,lam(0x21170f));soil.position.y=-.2;scene.add(soil);
const soilEdge=new T.LineSegments(new T.EdgesGeometry(soilGeo),new T.LineBasicMaterial({color:0x10b981,transparent:true,opacity:.68}));soilEdge.position.y=-.2;scene.add(soilEdge);
function applySceneTheme(mode){
  sceneTheme=mode==='light'?'light':'dark';
  document.documentElement.setAttribute('data-theme',sceneTheme);
  const isLight=sceneTheme==='light';
  ground.material.color.setHex(isLight?0xcfdcd5:0x080d11);
  grid.visible=!isLight;
  gridLight.visible=isLight;
  pool.material.color.setHex(isLight?0x15803d:0x10b981);
  pool.material.opacity=isLight?.10:.26;
  soilEdge.material.color.setHex(isLight?0x15803d:0x10b981);
  hemi.color.setHex(isLight?0xffffff:0x8be8cb);
  hemi.groundColor.setHex(isLight?0x5c7268:0x0b1610);
  fillL.color.setHex(isLight?0x0284c7:0x38bdf8);
  Object.assign(CSS,isLight
    ?{own:'#15803d',iface:'#d97706',ext:'#0284c7',alert:'#dc2626',scan:'#059669',text:'#0f172a',dim:'#334155',mute:'#64748b',line:'rgba(21,128,61,.2)'}
    :{own:'#10b981',iface:'#f59e0b',ext:'#38bdf8',alert:'#ef4444',scan:'#34d399',text:'#f1f5f3',dim:'#b4c3bc',mute:'#7e9088',line:'rgba(255,255,255,.14)'});
}
applySceneTheme(readHostTheme());
window.addEventListener('message',ev=>{if(ev.origin===window.location.origin&&ev.data&&ev.data.type==='fg-theme'){applySceneTheme(ev.data.theme);}});
window.addEventListener('storage',ev=>{if(ev.key==='fg_theme'&&ev.newValue){applySceneTheme(ev.newValue);}});
try{if(window.parent&&window.parent!==window){window.parent.addEventListener('fg:theme-change',ev=>{if(ev.detail&&ev.detail.theme)applySceneTheme(ev.detail.theme);});}}catch(_){}
(function zoneGrid(){
  const pts=[];
  for(let c=0;c<=COLS;c++){const x=-FW/2+c*ZS;pts.push(V3(x,.05,-FD/2),V3(x,.05,FD/2));}
  for(let r=0;r<=ROWS;r++){const z=-FD/2+r*ZS;pts.push(V3(-FW/2,.05,z),V3(FW/2,.05,z));}
  scene.add(new T.LineSegments(new T.BufferGeometry().setFromPoints(pts),new T.LineBasicMaterial({color:0xcfeee6,transparent:true,opacity:.16})));
})();
function plate(text,x,z,size){
  const c=mkCanvas(128,128),g=c.getContext('2d');g.fillStyle='rgba(230,240,236,.9)';
  g.font='700 80px "Bahnschrift","DIN Alternate",Arial,sans-serif';g.textAlign='center';g.textBaseline='middle';g.fillText(text,64,68);
  const m=new T.Mesh(new T.PlaneGeometry(size,size),bas(0xffffff,{map:new T.CanvasTexture(c),transparent:true,opacity:.62,depthWrite:false}));
  m.rotation.x=-Math.PI/2;m.position.set(x,.07,z);scene.add(m);
}
for(let c=0;c<COLS;c++)plate(String.fromCharCode(65+c),zx(c),11.7,1.8);
for(let r=0;r<ROWS;r++)plate(String(r+1),-16.9,zz(r*COLS),1.8);

// 作物：一整块 InstancedMesh，顶点着色器里加风吹摇摆
function mergeGeos(list){
  const pos=[],nor=[];
  list.forEach(g=>{const ng=g.index?g.toNonIndexed():g;for(const v of ng.attributes.position.array)pos.push(v);for(const v of ng.attributes.normal.array)nor.push(v);});
  const o=new T.BufferGeometry();
  o.setAttribute('position',new T.Float32BufferAttribute(pos,3));o.setAttribute('normal',new T.Float32BufferAttribute(nor,3));return o;
}
function tuftGeo(){
  const parts=[];
  for(let k=0;k<3;k++){
    const g=new T.ConeGeometry(.075,.95,4,1);g.translate(0,.475,0);
    g.rotateX((k-1)*.18);g.rotateZ((k-1)*.3);g.translate((k-1)*.05,0,k===1?.06:-.04);parts.push(g);
  }
  return mergeGeos(parts);
}
const windU={value:.5},timeU={value:0};
const cropMat=new T.MeshLambertMaterial({color:0xffffff});
cropMat.onBeforeCompile=sh=>{
  sh.uniforms.uTime=timeU;sh.uniforms.uWind=windU;
  sh.vertexShader=sh.vertexShader
    .replace('#include <common>','#include <common>\nuniform float uTime;\nuniform float uWind;')
    .replace('#include <begin_vertex>',`#include <begin_vertex>
      float ph=instanceMatrix[3].x*.35+instanceMatrix[3].z*.22;
      transformed.x+=sin(uTime*2.2+ph)*.1*uWind*position.y;
      transformed.z+=cos(uTime*1.7+ph*1.3)*.06*uWind*position.y;`);
};
const PER=12,STEP=ZS/PER,CN=NZ*PER*PER;
const cX=new Float32Array(CN),cZ=new Float32Array(CN),cN=new Float32Array(CN),cH=new Float32Array(CN);
const crop=new T.InstancedMesh(tuftGeo(),cropMat,CN);crop.frustumCulled=false;
(function(){
  const d=new T.Object3D();let i=0;
  for(let z=0;z<NZ;z++)for(let a=0;a<PER;a++)for(let b=0;b<PER;b++){
    const x=zx(z)-ZS/2+(a+.5)*STEP+(rnd()-.5)*.16,zp=zz(z)-ZS/2+(b+.5)*STEP+(rnd()-.5)*.16;
    d.position.set(x,0,zp);d.rotation.y=rnd()*6.28;const s=.8+rnd()*.5;d.scale.set(s,s*(.85+rnd()*.35),s);d.updateMatrix();
    crop.setMatrixAt(i,d.matrix);cX[i]=x;cZ[i]=zp;cN[i]=rnd();cH[i]=rnd();i++;
  }
})();
scene.add(crop);
const _col=new T.Color();
function updateCrops(vals){
  for(let i=0;i<CN;i++){
    const fx=(cX[i]+FW/2)/ZS-.5,fz=(cZ[i]+FD/2)/ZS-.5;
    const c0=clamp(Math.floor(fx),0,COLS-1),r0=clamp(Math.floor(fz),0,ROWS-1),c1=Math.min(c0+1,COLS-1),r1=Math.min(r0+1,ROWS-1);
    const tx=clamp(fx-c0),tz=clamp(fz-r0);
    const s=lerp(lerp(vals[r0*COLS+c0],vals[r0*COLS+c1],tx),lerp(vals[r1*COLS+c0],vals[r1*COLS+c1],tx),tz)/3;
    const a=clamp((s*1.35-cN[i]*.5)/.3),h=cH[i];
    let r=.2+.14*h,g=.62+.2*h,b=.22+.06*h;
    if(a>0){
      if(a<.5){const k=a*2;r=lerp(r,.88,k);g=lerp(g,.76,k);b=lerp(b,.18,k);}
      else{const k=(a-.5)*2;r=lerp(.88,.46,k);g=lerp(.76,.24,k);b=lerp(.18,.1,k);}
    }
    _col.setRGB(r,g,b);crop.setColorAt(i,_col);
  }
  crop.instanceColor.needsUpdate=true;
}
const cropVals=new Float32Array(NZ);for(let z=0;z<NZ;z++)cropVals[z]=LB[z];
updateCrops(cropVals);

// 热力图 + 检测框 + 扫描面
const heat=[];
for(let z=0;z<NZ;z++){
  const m=new T.Mesh(new T.PlaneGeometry(4.7,4.7),bas(0xffffff,{transparent:true,opacity:0,blending:T.AdditiveBlending,depthWrite:false}));
  m.rotation.x=-Math.PI/2;m.position.set(zx(z),1.15,zz(z));scene.add(m);
  const b=new T.LineSegments(new T.EdgesGeometry(new T.BoxGeometry(4.5,1.5,4.5)),new T.LineBasicMaterial({color:0xffffff,transparent:true,opacity:.95}));
  b.position.set(zx(z),.85,zz(z));b.visible=false;scene.add(b);
  heat.push({m,b});
}
const scanG=new T.Group();scanG.visible=false;scene.add(scanG);
scanG.add(new T.Mesh(new T.PlaneGeometry(FD+2,3.6),bas(COL.scan,{transparent:true,opacity:.16,side:T.DoubleSide,blending:T.AdditiveBlending,depthWrite:false})));
scanG.children[0].rotation.y=Math.PI/2;scanG.children[0].position.y=1.8;
(function(){const pts=[V3(0,0,-FD/2-1),V3(0,0,FD/2+1),V3(0,3.6,FD/2+1),V3(0,3.6,-FD/2-1),V3(0,0,-FD/2-1)];
  scanG.add(new T.Line(new T.BufferGeometry().setFromPoints(pts),new T.LineBasicMaterial({color:COL.scan})));})();

/* ---------- 天空：太阳、云、星 ---------- */
const sun=new T.Group();scene.add(sun);
sun.add(new T.Mesh(new T.SphereGeometry(2.6,20,14),bas(0xffe2b0,{fog:false})));
const sunGlow=glow(0xffb866,30,.85);sunGlow.material.fog=false;sun.add(sunGlow);
const cloudMat=lam(0xffffff,{transparent:true,opacity:.92});
const clouds=[];
[[-16,17,-26,1],[10,20,-34,.8],[34,16,-22,.7]].forEach(([x,y,z,s])=>{
  const g=new T.Group();g.position.set(x,y,z);g.userData.x0=x;
  [[0,0,0,3],[3.2,-.4,.4,2.4],[-3.2,-.5,-.3,2.3],[1.4,1.2,0,2.2],[-1.6,.9,.6,1.9]].forEach(([a,b,c,r])=>{
    const m=new T.Mesh(new T.SphereGeometry(r*s,12,10),cloudMat);m.position.set(a*s,b*s,c*s);g.add(m);
  });scene.add(g);clouds.push(g);
});
(function stars(){
  const n=700,p=new Float32Array(n*3);
  for(let i=0;i<n;i++){const u=rnd()*Math.PI*2,v=Math.acos(.15+rnd()*.85);const r=260;p[i*3]=r*Math.sin(v)*Math.cos(u);p[i*3+1]=r*Math.cos(v)+10;p[i*3+2]=r*Math.sin(v)*Math.sin(u);}
  const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(p,3));
  const pts=new T.Points(g,new T.PointsMaterial({color:0xcfe9ff,size:1.4,sizeAttenuation:false,transparent:true,opacity:.55,fog:false}));pts.frustumCulled=false;scene.add(pts);
})();

/* ---------- 无人机 ---------- */
function makeDrone(accent,scale,sprayer){
  const g=new T.Group(),rot=[];
  const dark=lam(0x2a3b45);
  g.add(new T.Mesh(new T.BoxGeometry(.95,.26,.95),lam(0xe3edf0)));
  const cap=new T.Mesh(new T.BoxGeometry(.62,.14,.62),bas(accent));cap.position.y=.2;g.add(cap);
  const bladeM=bas(0xcfe9ee),discM=bas(0xbfe9ff,{transparent:true,opacity:.16,side:T.DoubleSide,depthWrite:false});
  const noz=[];
  for(let i=0;i<4;i++){
    const a=Math.PI/4+i*Math.PI/2,cx=Math.cos(a),sz=Math.sin(a);
    const arm=new T.Mesh(new T.BoxGeometry(1.5,.07,.11),dark);arm.rotation.y=-a;arm.position.set(cx*.72,0,sz*.72);g.add(arm);
    const mo=new T.Mesh(new T.CylinderGeometry(.13,.13,.16,10),dark);mo.position.set(cx*1.42,.06,sz*1.42);g.add(mo);
    const rg=new T.Group();rg.position.set(cx*1.42,.17,sz*1.42);
    const b1=new T.Mesh(new T.BoxGeometry(1.05,.015,.09),bladeM),b2=b1.clone();b2.rotation.y=Math.PI/2;
    const dc=new T.Mesh(new T.CircleGeometry(.58,20),discM);dc.rotation.x=-Math.PI/2;
    rg.add(b1,b2,dc);g.add(rg);rot.push(rg);
    if(sprayer){const n=new T.Mesh(new T.ConeGeometry(.07,.22,8),bas(accent));n.rotation.x=Math.PI;n.position.set(cx*1.42,-.08,sz*1.42);g.add(n);noz.push(V3(cx*1.42,-.2,sz*1.42));}
  }
  const legH=sprayer?.66:.28;
  [-1,1].forEach(s=>{
    bx(.08,.05,1.1,dark,s*.4,-legH,0,g);
    [-1,1].forEach(t=>bx(.05,legH,.05,dark,s*.4,-legH/2,t*.38,g));
  });
  const gim=new T.Mesh(new T.SphereGeometry(.17,10,8),lam(0x15222a));gim.position.set(0,-.22,.26);g.add(gim);
  const led=glow(accent,1.1,.9);led.position.set(0,.34,0);g.add(led);
  let liquid=null;
  if(sprayer){
    const tk=new T.Mesh(new T.CylinderGeometry(.44,.44,.62,16),lam(0xaee8ff,{transparent:true,opacity:.28,depthWrite:false}));tk.position.y=-.46;g.add(tk);
    const lg=new T.CylinderGeometry(.38,.38,.56,14);lg.translate(0,.28,0);
    liquid=new T.Mesh(lg,bas(0x7ffcd0,{transparent:true,opacity:.85}));liquid.position.y=-.75;g.add(liquid);
  }
  g.scale.setScalar(scale);
  g.userData={rot,rest:(legH+.04)*scale,liquid,noz,led,scale};
  scene.add(g);return g;
}
const patrol=makeDrone(COL.scan,1.1,false),sprayer=makeDrone(COL.iface,1.6,true);
sprayer.userData.liquid.scale.y=.01;
P.nestPad.y=.3+patrol.userData.rest;P.dockPad.y=.3+sprayer.userData.rest;
patrol.position.copy(P.nestPad);sprayer.position.copy(P.dockPad);
function makeShadow(){const m=new T.Mesh(new T.CircleGeometry(1,20),bas(0x000000,{transparent:true,opacity:.35,depthWrite:false}));m.rotation.x=-Math.PI/2;m.position.y=.09;scene.add(m);return m;}
const shP=makeShadow(),shS=makeShadow();
// 巡检相机的视野锥
const BEAM_H=8.3;
const beam=new T.Mesh(new T.ConeGeometry(3.4,BEAM_H,32,1,true),bas(COL.scan,{transparent:true,opacity:.1,side:T.DoubleSide,blending:T.AdditiveBlending,depthWrite:false}));scene.add(beam);
const foot=new T.Mesh(new T.CircleGeometry(3.4,32),bas(COL.scan,{transparent:true,opacity:.18,blending:T.AdditiveBlending,depthWrite:false}));foot.rotation.x=-Math.PI/2;scene.add(foot);

/* ---------- 机库（巡检机场 / 喷洒平台） ---------- */
function hangar(x,z,w,d,roofY,accent){
  const g=new T.Group();g.position.set(x,0,z);scene.add(g);
  bx(w,.3,d,lam(0x15262e),0,.15,0,g);
  const ring=new T.Mesh(new T.RingGeometry(w*.19,w*.19+.2,48),bas(accent,{side:T.DoubleSide}));ring.rotation.x=-Math.PI/2;ring.position.y=.32;g.add(ring);
  const wl=lam(0x1b3039),eg=bas(accent);
  bx(w,.8,.22,wl,0,.7,-d/2+.11,g);bx(w,.8,.22,wl,0,.7,d/2-.11,g);bx(.22,.8,d,wl,-w/2+.11,.7,0,g);bx(.22,.8,d,wl,w/2-.11,.7,0,g);
  bx(w,.05,.07,eg,0,1.12,-d/2+.11,g);bx(w,.05,.07,eg,0,1.12,d/2-.11,g);bx(.07,.05,d,eg,-w/2+.11,1.12,0,g);bx(.07,.05,d,eg,w/2-.11,1.12,0,g);
  [[-1,-1],[1,-1],[-1,1],[1,1]].forEach(([a,b])=>bx(.2,roofY,.2,lam(0x2a4651),a*(w/2-.1),roofY/2,b*(d/2-.1),g));
  const rm=lam(0x24404b);
  const L=bx(w/2,.14,d,rm,-w/4,roofY,0,g),R=bx(w/2,.14,d,rm,w/4,roofY,0,g);
  const lamp=glow(accent,5,.5);lamp.position.set(0,1,0);g.add(lamp);
  return {g,L,R,w};
}
const nest=hangar(-22,1.5,7,7,1.5,COL.iface);
bx(2.2,2.4,4,lam(0x16303a),-26.6,1.2,1.5);                 // 充电 / 控制柜
bx(.05,1.2,2.4,bas(COL.iface),-25.48,1.4,1.5);
const dock=hangar(22,9.5,9,8,2.7,COL.ext);
let roofs={nest:0,dock:0};
function setRoof(h,open){const k=h.w/4+h.w/2*open;h.L.position.x=-k;h.R.position.x=k;}

/* ---------- 指挥中心（本地服务器）+ AI 核心 ---------- */
const server=new T.Group();server.position.set(-6,0,-17);scene.add(server);
bx(9,3,5,lam(0x13252e),0,1.5,0,server);
bx(9.5,.18,5.5,lam(0x1c3641),0,3.08,0,server);
const winGlow=[];
for(let i=0;i<5;i++){
  bx(1.2,1.5,.05,bas(0x1a7f95),-3.4+i*1.7,1.5,2.52,server);
  const w=glow(COL.scan,3,.3);w.position.set(-3.4+i*1.7,1.5,2.8);server.add(w);winGlow.push(w);
}
cy(.07,.07,1.4,lam(0x9fb3bd),3,3.9,0,server,8);
const dish=new T.Mesh(new T.SphereGeometry(1,24,12,0,Math.PI*2,Math.PI/2,Math.PI/2),lam(0xcfe3ea,{side:T.DoubleSide}));
dish.scale.set(1,.5,1);dish.position.set(3,4.7,0);dish.rotation.set(-.5,.6,0);server.add(dish);
cy(.06,.06,4.2,lam(0x9fb3bd),-3.6,5.1,-1,server,8);
const beacon=glow(0xff6f61,1.2,.9);beacon.position.set(-3.6,7.3,-1);server.add(beacon);
const core=new T.Group();core.position.copy(P.core);scene.add(core);
const ico=new T.Mesh(new T.IcosahedronGeometry(1.15,1),bas(COL.scan,{wireframe:true,transparent:true,opacity:.9}));core.add(ico);
core.add(new T.Mesh(new T.IcosahedronGeometry(.5,0),bas(0xffffff)));
const ringA=new T.Mesh(new T.TorusGeometry(1.9,.035,8,64),bas(COL.own)),ringB=new T.Mesh(new T.TorusGeometry(1.55,.03,8,64),bas(COL.scan));
ringB.rotation.x=Math.PI/2;core.add(ringA,ringB);
const coreGlow=glow(COL.scan,8,.6);core.add(coreGlow);
const coreBeam=cy(.03,.03,3.4,bas(COL.scan,{transparent:true,opacity:.4,blending:T.AdditiveBlending,depthWrite:false}),-6,5.4,-17,scene,6);
const gring=new T.Mesh(new T.RingGeometry(1,1.1,64),bas(COL.own,{transparent:true,opacity:0,side:T.DoubleSide,blending:T.AdditiveBlending,depthWrite:false}));
gring.rotation.x=-Math.PI/2;gring.position.set(-6,.12,-17);scene.add(gring);

/* ---------- 环境传感器塔 ---------- */
const tower=new T.Group();tower.position.set(-19,0,-13);scene.add(tower);
bx(1.2,.3,1.2,lam(0x15262e),0,.15,0,tower);
cy(.12,.16,6.2,lam(0x9fb3bd),0,3.2,0,tower,10);
for(let i=0;i<5;i++)cy(.46,.46,.06,lam(0xe8f1f2),0,4.7+i*.16,0,tower,16);
const panel=bx(1.3,.05,.85,lam(0x2d5fa8),.55,3.6,0,tower);panel.rotation.z=.5;
const anem=new T.Group();anem.position.set(0,6.4,0);tower.add(anem);
for(let i=0;i<3;i++){
  const a=i*Math.PI*2/3,arm=bx(.9,.04,.04,lam(0x9fb3bd),0,0,0,anem);arm.rotation.y=-a;arm.position.set(Math.cos(a)*.45,0,Math.sin(a)*.45);
  const cup=new T.Mesh(new T.SphereGeometry(.17,10,8,0,Math.PI*2,0,Math.PI/2),lam(0xe8f1f2,{side:T.DoubleSide}));cup.position.set(Math.cos(a)*.9,0,Math.sin(a)*.9);cup.rotation.x=Math.PI/2;anem.add(cup);
}
const towerGlow=glow(COL.own,3.2,0);towerGlow.position.set(0,6.4,0);tower.add(towerGlow);

/* ---------- 配药站 ---------- */
const TANKC=[0x4aa8ff,0xffb43b,0x7affd0],TANKX=[20.8,23.5,26.2];
bx(9,.5,2.8,lam(0x14262e),23.5,.25,-3.2);
const tankGlass=lam(0xaee8ff,{transparent:true,opacity:.16,depthWrite:false});
const tankLiq=[];
TANKX.forEach((x,i)=>{
  const g=cy(.9,.9,3.4,tankGlass,x,2.2,-3.2);
  const ed=new T.LineSegments(new T.EdgesGeometry(g.geometry),new T.LineBasicMaterial({color:0x9fe6ff,transparent:true,opacity:.4}));ed.position.copy(g.position);scene.add(ed);
  const lg=new T.CylinderGeometry(.8,.8,3.2,20);lg.translate(0,1.6,0);
  const lq=new T.Mesh(lg,bas(TANKC[i],{transparent:true,opacity:.8}));lq.position.set(x,.55,-3.2);scene.add(lq);tankLiq.push(lq);
  cy(.95,.95,.12,lam(0x23353d),x,3.95,-3.2);
});
const mixGlass=cy(1.25,1.25,2.4,tankGlass,23.5,1.3,2);
const mixEdge=new T.LineSegments(new T.EdgesGeometry(mixGlass.geometry),new T.LineBasicMaterial({color:0x9fe6ff,transparent:true,opacity:.4}));
mixEdge.position.copy(mixGlass.position);scene.add(mixEdge);
const mixG=new T.CylinderGeometry(1.15,1.15,2.2,24);mixG.translate(0,1.1,0);
const mixLiq=new T.Mesh(mixG,bas(0x8cf0c0,{transparent:true,opacity:.82}));mixLiq.position.set(23.5,.15,2);scene.add(mixLiq);
const kiosk=bx(1.4,1.6,1,lam(0x16303a),27.8,.8,1.6);bx(1,.7,.04,bas(0x2fb6d6),27.8,1.1,1.12);
const pipes=TANKX.map(x=>{
  const a=V3(x,.9,-1.8),b=V3(23.5,2.6,2),c=V3((x+23.5)/2,.35,-.2);
  scene.add(new T.Mesh(new T.TubeGeometry(new T.QuadraticBezierCurve3(a,c,b),24,.07,6,false),lam(0x6f8c98)));
  return {a,b,c};
});
const hose={a:V3(23.5,.8,3.25),c:V3(23.1,.12,4.9),b:V3(22,.8,6.1)};
scene.add(new T.Mesh(new T.TubeGeometry(new T.QuadraticBezierCurve3(hose.a,hose.c,hose.b),24,.1,6,false),lam(0xf3b94d)));
const dosingGlow=glow(COL.ext,9,0);dosingGlow.position.set(23.5,3,-1);scene.add(dosingGlow);

/* ---------- 数据链路与数据包 ---------- */
const LINKS={};
function mkLink(id,a,b,lift,color){
  const pts=[];for(let i=0;i<=40;i++)pts.push(bez(a,_c.set((a.x+b.x)/2,(a.y+b.y)/2+lift,(a.z+b.z)/2),b,i/40,V3()));
  const l=new T.Line(new T.BufferGeometry().setFromPoints(pts),new T.LineBasicMaterial({color,transparent:true,opacity:.1,depthWrite:false}));scene.add(l);LINKS[id]=l;
}
mkLink('sensor',P.sensor,P.server,3,COL.own);mkLink('cloud',P.cloud,P.server,2,COL.own);
mkLink('task',P.server,P.nestTop,7,COL.iface);mkLink('dosing',P.server,P.dosing,10,COL.iface);
const PK=[];
for(let i=0;i<150;i++){
  const s=new T.Sprite(new T.SpriteMaterial({map:glowTex,color:0xffffff,blending:T.AdditiveBlending,transparent:true,depthWrite:false,depthTest:false}));
  s.visible=false;s.renderOrder=20;scene.add(s);PK.push(s);
}

/* ---------- 粒子：喷雾 / 降雨 / 尘 ---------- */
const SP_N=2600,spPos=new Float32Array(SP_N*3),spVel=new Float32Array(SP_N*3),spAge=new Float32Array(SP_N).fill(9),spCol=new Float32Array(SP_N*3);
const spG=new T.BufferGeometry();spG.setAttribute('position',new T.BufferAttribute(spPos,3));spG.setAttribute('color',new T.BufferAttribute(spCol,3));
const spray=new T.Points(spG,new T.PointsMaterial({size:.95,map:glowTex,vertexColors:true,transparent:true,blending:T.AdditiveBlending,depthWrite:false}));spray.frustumCulled=false;scene.add(spray);
let spHead=0;const SP_LIFE=1.1;
function emitSpray(o,n){
  for(let k=0;k<n;k++){
    const i=spHead;spHead=(spHead+1)%SP_N;
    spPos[i*3]=o.x+(Math.random()-.5)*.3;spPos[i*3+1]=o.y;spPos[i*3+2]=o.z+(Math.random()-.5)*.3;
    spVel[i*3]=(Math.random()-.5)*1.6;spVel[i*3+1]=-3.5-Math.random()*2;spVel[i*3+2]=(Math.random()-.5)*1.6;spAge[i]=0;
  }
}
function stepSpray(dt){
  for(let i=0;i<SP_N;i++){
    const a=spAge[i];
    if(a>=SP_LIFE){spPos[i*3+1]=-50;spCol[i*3]=spCol[i*3+1]=spCol[i*3+2]=0;continue;}
    spAge[i]=a+dt;
    spVel[i*3+1]-=2.5*dt;
    spPos[i*3]+=spVel[i*3]*dt;spPos[i*3+1]+=spVel[i*3+1]*dt;spPos[i*3+2]+=spVel[i*3+2]*dt;
    if(spPos[i*3+1]<1.05){spPos[i*3+1]=1.05;spVel[i*3]*=.2;spVel[i*3+1]=0;spVel[i*3+2]*=.2;}
    const f=1-a/SP_LIFE;spCol[i*3]=.35*f;spCol[i*3+1]=.9*f;spCol[i*3+2]=1*f;
  }
  spG.attributes.position.needsUpdate=true;spG.attributes.color.needsUpdate=true;
}
const RN=1400,rainPos=new Float32Array(RN*6),rainTop=new Float32Array(RN*3);
for(let i=0;i<RN;i++){rainTop[i*3]=(Math.random()-.5)*80;rainTop[i*3+1]=Math.random()*26;rainTop[i*3+2]=(Math.random()-.5)*60;}
const rainG=new T.BufferGeometry();rainG.setAttribute('position',new T.BufferAttribute(rainPos,3));
const rainMat=new T.LineBasicMaterial({color:0x8fd1ff,transparent:true,opacity:0});
const rain=new T.LineSegments(rainG,rainMat);rain.frustumCulled=false;scene.add(rain);
function stepRain(dt,wind){
  for(let i=0;i<RN;i++){
    rainTop[i*3+1]-=24*dt;rainTop[i*3]-=wind*.35*dt;
    if(rainTop[i*3+1]<0){rainTop[i*3+1]=26;rainTop[i*3]=(Math.random()-.5)*80;}
    const x=rainTop[i*3],y=rainTop[i*3+1],z=rainTop[i*3+2];
    rainPos[i*6]=x;rainPos[i*6+1]=y;rainPos[i*6+2]=z;rainPos[i*6+3]=x+wind*.04;rainPos[i*6+4]=y-1;rainPos[i*6+5]=z;
  }
  rainG.attributes.position.needsUpdate=true;
}
const DN=260,dust=new Float32Array(DN*3);
for(let i=0;i<DN;i++){dust[i*3]=(Math.random()-.5)*70;dust[i*3+1]=1+Math.random()*9;dust[i*3+2]=(Math.random()-.5)*50;}
const dustG=new T.BufferGeometry();dustG.setAttribute('position',new T.BufferAttribute(dust,3));
const dustP=new T.Points(dustG,new T.PointsMaterial({color:0xcfffe8,size:.18,map:glowTex,transparent:true,opacity:.5,depthWrite:false,blending:T.AdditiveBlending}));dustP.frustumCulled=false;scene.add(dustP);

/* ---------- 飞行航线 ---------- */
const FL_SCAN=.88;
const patrolPts=[P.nestHover.clone()];
for(let r=0;r<ROWS;r++){const d=r%2===0?1:-1,z=-FD/2+ZS/2+ZS*r;patrolPts.push(V3(-12.5*d,8.5,z),V3(12.5*d,8.5,z));}
patrolPts.push(V3(-17,8.5,5),P.nestHover.clone());
const patrolCurve=new T.CatmullRomCurve3(patrolPts,false,'centripetal');
const sprayPts=[P.dockHover.clone()];
for(let k=0;k<ROWS;k++){const r=ROWS-1-k,d=k%2===0?-1:1,z=-FD/2+ZS/2+ZS*r;sprayPts.push(V3(-12.5*d,4.4,z),V3(12.5*d,4.4,z));}
sprayPts.push(V3(17.5,4.4,-3),P.dockHover.clone());
const sprayCurve=new T.CatmullRomCurve3(sprayPts,false,'centripetal');

// 变量施药：在病害区块上方放慢，区块之间飞得快（把时间 → 航线参数 u 做一次加权）
const SW_N=600,SW=new Float32Array(SW_N+1);
for(let i=0;i<SW_N;i++){const q=sprayCurve.getPointAt((i+.5)/SW_N);const on=Math.abs(q.x)<=FW/2&&Math.abs(q.z)<=FD/2&&LB[zoneOf(q.x,q.z)]>0;SW[i+1]=SW[i]+(on?3:1);}
function sprayUAt(f){
  const target=sstep(f)*SW[SW_N];let lo=0,hi=SW_N;
  while(hi-lo>1){const m=(lo+hi)>>1;if(SW[m]<target)lo=m;else hi=m;}
  const a=SW[lo],b=SW[hi];return (lo+(b>a?(target-a)/(b-a):0))/SW_N;
}
function zoneUs(curve){
  const NS=700,sm=[];for(let i=0;i<=NS;i++)sm.push(curve.getPointAt(i/NS));
  const out=[];
  for(let z=0;z<NZ;z++){let best=1e9,bu=0;for(let i=0;i<=NS;i++){const d=Math.hypot(sm[i].x-zx(z),sm[i].z-zz(z));if(d<best){best=d;bu=i/NS;}}out.push({u:bu,z});}
  return out;
}
const IMG=zoneUs(patrolCurve).sort((a,b)=>a.u-b.u);
const invS=y=>{let lo=0,hi=1;for(let i=0;i<30;i++){const m=(lo+hi)/2;if(sstep(m)<y)lo=m;else hi=m;}return(lo+hi)/2;};
const IMG_X=IMG.map(o=>FL_SCAN*invS(o.u)),IMG_Z=IMG.map(o=>o.z),IMG_A=IMG.map(o=>patrolCurve.getPointAt(o.u));
const IMG_IDX=[];IMG_Z.forEach((z,k)=>{IMG_IDX[z]=k;});
const SPRAY_U=[];zoneUs(sprayCurve).forEach(o=>{SPRAY_U[o.z]=o.u;});

/* ============================================================
   Part 3  状态机与 8 个环节
   ============================================================ */
const S={
  sunF:.12,nestOpen:0,dockOpen:0,
  patrol:{pos:V3(),spin:0,beam:0,shut:0},
  spray:{pos:V3(),spin:0,on:false,load:0},
  reveal:0,scan:-1,cropRec:0,sprayU:-1,rePass:new Float32Array(NZ),reN:0,
  tank:[.85,.8,.9],mix:0,core:.25,ring:0,ringCol:COL.own,
  serverGlow:.3,sensorGlow:0,dosingGlow:0,verdict:0,confirm:0,timeJump:0,
  links:{sensor:0,cloud:0,task:0,dosing:0},packets:[],images:0
};
const SHOT={tx:0,ty:1,tz:0,th:.35,ph:1,r:62};
const shot=(tx,ty,tz,th,ph,r)=>{SHOT.tx=tx;SHOT.ty=ty;SHOT.tz=tz;SHOT.th=th;SHOT.ph=ph;SHOT.r=r;};
const SUNF=[.1,.12,.2,.26,.33,.4,.5,.1];

function baseline(i){
  S.sunF=i<0?.14:SUNF[i];
  S.nestOpen=0;S.dockOpen=0;
  S.patrol.pos.copy(P.nestPad);S.patrol.spin=0;S.patrol.beam=0;S.patrol.shut=0;
  S.spray.pos.copy(P.dockPad);S.spray.spin=0;S.spray.on=false;S.spray.load=0;
  S.reveal=i>=5?1:0;S.scan=-1;S.cropRec=0;S.sprayU=i>=7?2:-1;S.rePass.fill(0);S.reN=0;
  if(i>=7){S.tank[0]=.5;S.tank[1]=.6;S.tank[2]=.62;}else{S.tank[0]=.85;S.tank[1]=.8;S.tank[2]=.9;}
  S.mix=0;S.core=i>=4?.45:.25;S.ring=0;S.ringCol=COL.own;
  S.serverGlow=.3;S.sensorGlow=0;S.dosingGlow=i>=5?.3:0;S.verdict=0;S.confirm=i>=6?1:0;S.timeJump=0;
  S.links.sensor=S.links.cloud=S.links.task=S.links.dosing=0;
  S.packets.length=0;S.images=i>=4?24:0;
  shot(0,1,0,.35,1,62);
}
function pushPacket(a,b,p,color,size,lift,c){if(p<=0||p>=1)return;S.packets.push({a,b,p,color,size,lift:lift||0,c});}

// 巡检飞行：沿航线扫描，再下降回机场
function flightPos(x,out){
  if(x<FL_SCAN)patrolCurve.getPointAt(sstep(x/FL_SCAN),out);
  else out.lerpVectors(P.nestHover,P.nestPad,ease(seg(x,FL_SCAN,1)));
  return out;
}
// 每到一个地块拍一张，图片以数据包的形式飞回服务器
function imagePackets(t,t0,FT,mark){
  let n=0;
  for(let k=0;k<IMG_X.length;k++){
    const s=t0+IMG_X[k]*FT,d=t-s,p=d/1.7;
    if(p>=1)n++;else if(p>0)pushPacket(IMG_A[k],P.server,p,COL.scan,.95,5);
    if(d>0&&d<.5)S.patrol.shut=Math.max(S.patrol.shut,Math.exp(-d*6));
    if(mark){S.rePass[IMG_Z[k]]=smooth(s+1.7,s+2.5,t);}
  }
  if(mark){let m=0;for(let z=0;z<NZ;z++)if(S.rePass[z]>.99)m++;S.reN=m;}
  return n;
}
const follow=(t,r,ph)=>{const p=S.patrol.pos;shot(p.x*.55,2,p.z*.55,.55+.22*Math.sin(t*.28),ph||1.02,r||36);};

/* ---------- JSON 文案 ---------- */
const iso8=(h,m)=>`${isoDate}T${pad2(h)}:${pad2(m)}:00+08:00`;
const detJson=()=>`    { "zone": "${zname(HOT)}", "disease": "rice_blast", "confidence": 0.91,
      "affected_area_ratio": 0.33, "density_per_m2": 12.4, "severity_level": 3 },
    { "zone": "${zname(14)}", "disease": "sheath_blight", "confidence": 0.83,
      "affected_area_ratio": 0.17, "density_per_m2": 6.5, "severity_level": 2 }`;
function jsonFor(i){const s=STAGES[i];return JSON.stringify({环节:s.name,接入状态:s.ep,说明:s.desc,输入:s.inp,输出:s.out},null,2);}

/* ---------- 8 个环节 ---------- */
const STAGES=[
{ no:1,name:"多区域环境传感",owner:"own",dur:7,ep:"已实现",visT:"区域1/2与天气API",desc:"实时同步 Open-Meteo 多地区准确天气 API 与田间 8 项传感器（温、湿、风、阵风、光照、土壤、叶面露水、降雨），支持动态新增任意监测城市。",inp:"多地区坐标 + 8项传感器",out:"融合环境快照",tech:["Open-Meteo API", "8维传感库", "多区域微气候"],
  update(t){
    S.core=.3+.5*smooth(.3,1.6,t);
    S.serverGlow=.5+.5*smooth(.2,1,t)*(.75+.25*Math.sin(t*7));
    S.ring=seg(t,.8,3.4);S.ringCol=COL.own;
    shot(0,2,-1,.62+.012*t,1.00,68);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】田块与种植季：已实现"}]},
{ no:2,name:"ML 适飞分级评估",owner:"own",dur:9,ep:"已实现",visT:"硬安全护栏+ML评分",desc:"先执行降雨、风速、阵风、光照与危险天气硬护栏熔断，再由 HGB+MLP v3.0 软投票集成模型（94.19% 准确率）融合土壤因子输出 0–100 适飞评分与 A/B/C/D 四级直观评级。",inp:"14维气象+土壤特征",out:"适飞评分、A/B/C/D等级",tech:["HGB+MLP v3.0", "四级适飞评分", "可解释扣分"],
  update(t){
    const d=decide(W);
    S.sensorGlow=smooth(.4,1,t)*(.6+.4*Math.sin(t*9))*(1-smooth(5,6,t));
    const lk=smooth(.3,.9,t)*(1-smooth(6.5,8,t))*.8;S.links.sensor=lk;S.links.cloud=lk;
    for(let k=0;k<3;k++){
      pushPacket(P.sensor,P.server,seg(t,.9+k*1.15,2.4+k*1.15),COL.scan,1,3);
      pushPacket(P.cloud,P.server,seg(t,1.3+k*1.15,2.9+k*1.15),0xffffff,1.1,2);
    }
    S.core=.35+.2*smooth(3.5,5,t);
    S.verdict=smooth(5.2,5.8,t);
    S.ring=seg(t,5.2,7.6);S.ringCol=d.verdict==='go'?COL.own:d.verdict==='skip'?COL.iface:COL.alert;
    shot(-13,5.5,-14,.5+.04*Math.sin(t*.4),1.2,38);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】拍摄条件评估：已实现"}]},
{ no:3,name:"自动/人工巡田派发",owner:"own",dur:9,ep:"调度已实现",visT:"间隔检索与派发",desc:"A/B 级适飞自动检索上次飞行间隔（常规 48h / 24h 复检优先豁免）并自动派发巡检任务；C 级支持人工确认派发，保留手机扫码与基地回传。",inp:"适飞等级 + 历史间隔",out:"巡田派发单与图像批次",tech:["自动间隔派发", "人工确认", "手机扫码/基地回传"],
  update(t){
    S.links.task=smooth(.2,.8,t)*.9;
    pushPacket(P.server,P.nestTop,seg(t,.6,2.2),COL.iface,1.4,6);
    S.nestOpen=smooth(2.2,3.6,t);S.patrol.spin=smooth(3.4,4.4,t);
    const ly=ease(seg(t,4.2,7.4));S.patrol.pos.lerpVectors(P.nestPad,P.nestHover,ly);
    S.patrol.beam=smooth(6.8,7.8,t);S.core=.3;
    shot(-19,2.5+4*ly,2.5,.95,1.12,24+8*ly);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】巡田拍摄：飞控未接入"}]},
{ no:4,name:"返航自动回传",owner:"iface",dur:16,ep:"本地模拟",visT:"基地接收与归档",desc:"准备机载照片后启动演示，自动巡拍、返航并将照片交付基地接收目录。后台校验与去重后入库，切换页面也能继续。",inp:"返航事件或接收目录照片",out:"原图、航拍任务和回传记录",tech:["后台目录监测", "稳定文件检测", "失败重试"],
  update(t){
    const FT=14,x=clamp(t/FT);
    flightPos(x,S.patrol.pos);
    S.patrol.spin=1-smooth(.96,1,x);
    S.patrol.beam=x<FL_SCAN?1:1-smooth(FL_SCAN,FL_SCAN+.04,x);
    S.nestOpen=1-smooth(14.2,15.6,t);
    S.images=imagePackets(t,0,FT,false);
    S.core=.3+.2*(S.images/24);
    follow(t);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】返航自动回传：本地模拟"}]},
{ no:5,name:"注册表与Agent路由",owner:"own",dur:12,ep:"已实现",visT:"插拔注册+5步选模",desc:"采用插件式模型注册表（内置小麦/玉米核心模型，支持热注册任意作物与虫害模型）；本地模拟 Agent 融合气候、季节、作物与视觉完成 5 步选模并支持人工审核改选。",inp:"航拍批次 + 气候/作物先验",out:"选定模型 + 病斑框与0-4级严重度",tech:["模型注册表", "5步Agent路由", "病斑分割分级"],
  update(t){
    S.core=.28+.15*Math.sin(t*2);
    S.reveal=seg(t,1.8,9.2);S.scan=(S.reveal>0&&S.reveal<1)?S.reveal:-1;
    S.ring=seg(t,.6,2.4);S.ringCol=COL.scan;
    shot(0,1,0,.3-.14*seg(t,0,14),.9,44);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】病害分析：模型待接入"}]},
{ no:6,name:"病情指数与智能配药",owner:"own",dur:10,ep:"已实现",visT:"DI分级+历史药效配比",desc:"聚合区域综合病情指数 (DI)，结合过往 30 天施药抗药性轮换（FRAC/IRAC）与历史闭环防效权重，自动计算精准母液与兑水配比，经人工签发后生成标准配药指令。",inp:"区域 DI 分级 + 历史防效台账",out:"签发处方与配药 JSON",tech:["病情指数 DI", "抗药性轮换", "历史药效加权"],
  update(t){
    S.confirm=t>=3.2?1:0;
    S.links.dosing=smooth(3.4,4,t)*.9;
    for(let k=0;k<3;k++)pushPacket(P.server,P.dosing,seg(t,3.6+k*.45,5.6+k*.45),COL.iface,1.7,10);
    S.dosingGlow=smooth(5.4,6.6,t)*.8;S.core=.3;
    shot(8,3.5,-9,.2,1.12,46);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】人工复核与通知：已实现"}]},
{ no:7,name:"自动配药与无人喷洒",owner:"iface",dur:20,ep:"状态机模拟+协议预留",visT:"具身配药与适喷作业",desc:"自动配药适配器（预留具身机器人/配药站协议）完成抽液混匀；起飞前执行严格二次适喷气象校验（低风/防漂移/无雨），随后自动值守无人机完成按亩定量喷洒。",inp:"签发处方 + 二次适喷校验",out:"喷洒作业回执",tech:["具身配药协议", "二次适喷校验", "自动值守喷洒"],
  update(t){
    const pa=seg(t,.8,5.6);
    S.tank[0]=lerp(.85,.5,pa);S.tank[1]=lerp(.8,.6,pa);S.tank[2]=lerp(.9,.62,pa);
    S.dosingGlow=.8;
    for(let i=0;i<3;i++)for(let j=0;j<4;j++){const s=.8+i*.3+j;pushPacket(pipes[i].a,pipes[i].b,seg(t,s,s+1.3),TANKC[i],.7,0,pipes[i].c);}
    const tr=seg(t,5.8,7.2);
    for(let j=0;j<3;j++){const s=5.8+j*.45;pushPacket(hose.a,hose.b,seg(t,s,s+1),0x8cf0c0,.8,0,hose.c);}
    S.mix=pa*(1-tr*.9);
    S.dockOpen=smooth(7,8.2,t)*(1-smooth(22.2,23.4,t));
    S.spray.spin=smooth(7.8,8.6,t)*(1-smooth(22,22.6,t));
    const fl=seg(t,9.8,20.8);
    S.spray.load=tr*(1-.7*fl);
    if(t<9.8)S.spray.pos.lerpVectors(P.dockPad,P.dockHover,ease(seg(t,8.4,9.8)));
    else if(t<20.8){sprayCurve.getPointAt(sprayUAt(fl),S.spray.pos);}
    else S.spray.pos.lerpVectors(P.dockHover,P.dockPad,ease(seg(t,20.8,22.4)));
    S.sprayU=t<9.8?-1:(t<20.8?sprayUAt(fl):1);
    const p=S.spray.pos;
    S.spray.on=t>=9.8&&t<20.8&&Math.abs(p.x)<=FW/2&&Math.abs(p.z)<=FD/2&&LB[zoneOf(p.x,p.z)]>0;
    if(t<7.4)shot(23.5,2.2,1,.95,1.1,26);
    else if(t<9.8)shot(22,3,8,.9,1.08,22);
    else if(t<20.8)shot(p.x*.6,1.5,p.z*.6,.62+.15*Math.sin(t*.3),.98,32);
    else shot(22,2,6,.8,1.1,26);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】配药与喷洒：后续预留"}]},
{ no:8,name:"24h复检与数据闭环",owner:"own",dur:16,ep:"已实现",visT:"防效对比与反哺",desc:"喷洒完成自动建 T+24h 复检计划，到期高优回归适飞调度复飞；同模型对比施药前后 DI 计算病情减退率，自动回写药剂历史防效权重并在防效不佳时推荐轮换复喷。",inp:"施药前/后同口径 DI",out:"防效评级与历史台账反哺",tech:["24h自动复检", "DI减退率评估", "历史药效反哺"],
  update(t){
    S.timeJump=t<3.4?1:0;
    S.cropRec=smooth(.8,3.4,t);S.sprayU=2;S.core=.3;
    const t0=6.2,FT=9,x=clamp((t-t0)/FT);
    S.nestOpen=smooth(3.6,4.6,t)*(1-smooth(15.4,16.6,t));
    S.patrol.spin=smooth(4.4,5.2,t)*(1-smooth(15,15.6,t));
    if(t<t0){S.patrol.pos.lerpVectors(P.nestPad,P.nestHover,ease(seg(t,4.8,6.2)));S.patrol.beam=smooth(5.8,6.2,t);}
    else{flightPos(x,S.patrol.pos);S.patrol.beam=x<FL_SCAN?1:1-smooth(FL_SCAN,FL_SCAN+.04,x);}
    imagePackets(t,t0,FT,true);
    S.ring=seg(t,16,18);S.ringCol=COL.own;
    if(t<3.6)shot(0,1.5,0,.45,.95,54);else follow(t,38);
  },
  events:[{at:.5,cls:"info",txt:()=>"【流程示意】归档与复检：归档已实现 / 复检预留"}]}
];

/* ============================================================
   Part 4  把状态写进场景、相机、3D 标签
   ============================================================ */
let stageIdx=-1,t=0,playing=false,auto=false,speed=1,tAbs=0,fired=[],pendingRestart=-1,hudOn=true;
const user={th:0,ph:0,r:0};
const cam={tx:0,ty:1,tz:0,th:.35,ph:1,r:62};
let sunCur=.14,lastRec=-1;
const prevP=V3(),prevS=V3();

function applyState(dt){
  const wnd=clamp(W.wind/3.5,.15,3.2);
  windU.value=wnd;timeU.value=tAbs;
  // 太阳与天空
  sunCur+=(S.sunF-sunCur)*Math.min(1,dt*.8);
  const b=Math.sin(sunCur*Math.PI),dark=clamp(W.rain/3)*.55+(W.wind>8?.15:0);
  sun.position.set(lerp(-95,95,sunCur),8+62*b,-85);
  if(sceneTheme==='light'){
    SKYC.setRGB(.84+.06*b-dark*.12,.90+.05*b-dark*.10,.88+.05*b-dark*.08);
    hemi.intensity=.95+.25*b-dark*.15;sunL.intensity=.85+.45*b;
  }else{
    SKYC.setRGB(.024+.022*b,.042+.038*b,.052+.040*b);
    hemi.intensity=.55+.4*b-dark*.2;sunL.intensity=.5+.6*b;
  }
  scene.background.copy(SKYC);scene.fog.color.copy(SKYC);
  sunL.position.set(sun.position.x*.4,20+sun.position.y*.6,sun.position.z*.4+10);
  sunL.color.setRGB(1,.82+.15*b,.62+.3*b);
  sunGlow.material.opacity=.85*(1-dark*.8);
  const ck=clamp(W.rain/3+(W.hum>90?.2:0));
  cloudMat.color.setRGB(1-.55*ck,1-.52*ck,1-.45*ck);
  clouds.forEach((c,i)=>{c.position.x=c.userData.x0+Math.sin(tAbs*.05+i*2)*6;});
  // 降雨
  const ro=clamp(W.rain/4)*.65;rainMat.opacity=ro;rain.visible=ro>.01;if(rain.visible)stepRain(dt,W.wind);
  anem.rotation.y+=dt*(1+W.wind*2.2);
  // 机库舱盖
  setRoof(nest,S.nestOpen);setRoof(dock,S.dockOpen);
  // 巡检无人机
  {
    const p=S.patrol.pos,sp=S.patrol.spin;
    patrol.position.copy(p);
    patrol.position.y+=Math.sin(tAbs*3)*.06*sp;
    const vx_=(p.x-prevP.x)/Math.max(dt,.001),vz_=(p.z-prevP.z)/Math.max(dt,.001);prevP.copy(p);
    patrol.rotation.z+=(clamp(-vx_*.012,-.22,.22)-patrol.rotation.z)*Math.min(1,dt*4);
    patrol.rotation.x+=(clamp(vz_*.012,-.22,.22)-patrol.rotation.x)*Math.min(1,dt*4);
    patrol.userData.rot.forEach((r,i)=>{r.rotation.y+=dt*sp*(i%2?-62:62);});
    patrol.userData.led.material.opacity=.45+.5*Math.sin(tAbs*8);
    const sc=clamp(p.y/BEAM_H,.01,2);
    const bm=S.patrol.beam,sh=S.patrol.shut;
    beam.visible=foot.visible=bm>.01&&p.y>1.5;
    beam.scale.setScalar(sc);beam.position.set(p.x,p.y-BEAM_H/2*sc,p.z);beam.material.opacity=.09*bm+sh*.3;
    foot.scale.setScalar(sc);foot.position.set(p.x,.2,p.z);foot.material.opacity=.16*bm+sh*.45;
    shP.position.set(p.x,.09,p.z);shP.scale.setScalar(1.3+p.y*.06);shP.material.opacity=.4/(1+p.y*.25);
  }
  // 喷洒无人机
  {
    const p=S.spray.pos,sp=S.spray.spin;
    sprayer.position.copy(p);sprayer.position.y+=Math.sin(tAbs*3)*.06*sp;
    const vx_=(p.x-prevS.x)/Math.max(dt,.001),vz_=(p.z-prevS.z)/Math.max(dt,.001);prevS.copy(p);
    sprayer.rotation.z+=(clamp(-vx_*.008,-.2,.2)-sprayer.rotation.z)*Math.min(1,dt*4);
    sprayer.rotation.x+=(clamp(vz_*.008,-.2,.2)-sprayer.rotation.x)*Math.min(1,dt*4);
    sprayer.userData.rot.forEach((r,i)=>{r.rotation.y+=dt*sp*(i%2?-56:56);});
    sprayer.userData.led.material.opacity=.45+.5*Math.sin(tAbs*8+1);
    sprayer.userData.liquid.scale.y=Math.max(.01,S.spray.load);
    shS.position.set(p.x,.09,p.z);shS.scale.setScalar(1.9+p.y*.08);shS.material.opacity=.4/(1+p.y*.25);
    if(S.spray.on){
      const n=Math.max(1,Math.round(170*dt));
      sprayer.userData.noz.forEach(o=>{_v.set(p.x+o.x*1.6,p.y+o.y*1.6,p.z+o.z*1.6);emitSpray(_v,n);});
    }
    stepSpray(dt);
  }
  // 配药站
  for(let i=0;i<3;i++)tankLiq[i].scale.y=Math.max(.01,S.tank[i]);
  mixLiq.scale.y=Math.max(.01,S.mix);
  dosingGlow.material.opacity=S.dosingGlow*.5;
  // AI 核心 / 服务器 / 传感器
  ico.rotation.y+=dt*(.5+S.core*3);ico.rotation.x+=dt*.3;
  ringA.rotation.x+=dt*(.6+S.core*2);ringB.rotation.y+=dt*(.9+S.core*2.5);
  coreGlow.material.opacity=.25+.65*S.core;coreGlow.scale.set(5+6*S.core,5+6*S.core,1);
  coreBeam.material.opacity=.15+.45*S.core;
  winGlow.forEach((w,i)=>{w.material.opacity=.12+.55*S.serverGlow*(.7+.3*Math.sin(tAbs*3+i));});
  beacon.material.opacity=.4+.6*(Math.sin(tAbs*4)>.3?1:0);
  towerGlow.material.opacity=S.sensorGlow*.8;
  if(S.ring>0&&S.ring<1){
    gring.visible=true;const sc=1+S.ring*10;gring.scale.set(sc,sc,1);gring.material.opacity=(1-S.ring)*.85;gring.material.color.setHex(S.ringCol);
  }else gring.visible=false;
  for(const k in LINKS)LINKS[k].material.opacity=.1+.7*S.links[k];
  // 数据包
  let slot=0;
  for(const pk of S.packets){
    if(slot+3>PK.length)break;
    const ctrl=pk.c||_c.set((pk.a.x+pk.b.x)/2,(pk.a.y+pk.b.y)/2+pk.lift,(pk.a.z+pk.b.z)/2);
    for(let j=0;j<3;j++){
      const sp=PK[slot++],pp=Math.max(0,pk.p-j*.035),sc=pk.size*(j===0?1:j===1?.7:.45)*(.7+.5*Math.sin(pk.p*Math.PI));
      bez(pk.a,ctrl,pk.b,pp,sp.position);sp.scale.set(sc,sc,1);sp.material.color.setHex(pk.color);
      sp.material.opacity=j===0?1:j===1?.6:.3;sp.visible=true;
    }
  }
  for(;slot<PK.length;slot++)PK[slot].visible=false;
  // 热力图、检测框
  for(let z=0;z<NZ;z++){
    const h=heat[z],zxn=(zx(z)+FW/2)/FW;
    const shown=clamp((S.reveal*1.12-zxn)/.1),val=lerp(LB[z],LA[z],S.rePass[z]);
    const treated=(S.sprayU>=0&&S.sprayU>=SPRAY_U[z]&&LB[z]>0)?1-S.rePass[z]:0;
    lvRGB(val,_rgb);
    h.m.material.color.setRGB(_rgb[0],_rgb[1],_rgb[2]);
    h.m.material.opacity=shown*(.07+.085*val)*(1-treated*.4);
    const vis_=LB[z]>0&&shown>.02&&val>.5;
    h.b.visible=vis_;
    if(vis_){
      h.b.scale.set(.6+.4*shown,.3+.7*shown,.6+.4*shown);
      h.b.material.color.setRGB(lerp(_rgb[0],.37,treated),lerp(_rgb[1],.84,treated),lerp(_rgb[2],1,treated));
    }
  }
  if(S.scan>=0){scanG.visible=true;scanG.position.x=lerp(-FW/2-.5,FW/2+.5,S.scan);}else scanG.visible=false;
  // 作物颜色（真实状态：喷洒后一段时间好转）
  if(Math.abs(S.cropRec-lastRec)>.004||lastRec<0){
    lastRec=S.cropRec;for(let z=0;z<NZ;z++)cropVals[z]=lerp(LB[z],LA[z],S.cropRec);updateCrops(cropVals);
  }
  const dp=dustG.attributes.position.array;
  for(let i=0;i<DN;i++){dp[i*3+1]+=dt*.25;dp[i*3]+=Math.sin(tAbs*.3+i)*dt*.2;if(dp[i*3+1]>11)dp[i*3+1]=1;}
  dustG.attributes.position.needsUpdate=true;
}

function updateCamera(dt){
  const k=1-Math.exp(-dt*2.3);
  let th=SHOT.th+Math.sin(tAbs*.25)*.015+user.th,ph=clamp(SHOT.ph+user.ph,.28,1.48),r=clamp(SHOT.r+user.r,10,110);
  if(stageIdx<0)th+=tAbs*.045;
  cam.tx+=(SHOT.tx-cam.tx)*k;cam.ty+=(SHOT.ty-cam.ty)*k;cam.tz+=(SHOT.tz-cam.tz)*k;
  cam.th+=(th-cam.th)*k;cam.ph+=(ph-cam.ph)*k;cam.r+=(r-cam.r)*k;
  const sp=Math.sin(cam.ph);
  camera.position.set(cam.tx+cam.r*sp*Math.sin(cam.th),cam.ty+cam.r*Math.cos(cam.ph),cam.tz+cam.r*sp*Math.cos(cam.th));
  camera.lookAt(cam.tx,cam.ty,cam.tz);
}

/* ---------- 3D 标签 ---------- */
let releasedModelConnected=false;
const labelLayer=$('#labels'),LABELS=[];
function addLabel(o){
  const el=document.createElement('div');el.className='tag '+o.owner+(o.strong?' strong':'');
  el.innerHTML=`<span class="tt">${o.text}</span>${o.sub?`<small>${o.sub}</small>`:''}`;
  labelLayer.appendChild(el);o.el=el;o.tt=el.firstChild;o.v=V3();o.shown=false;o.on=false;LABELS.push(o);return o;
}
const above=(obj,dy)=>{const v=V3();return()=>v.set(obj.position.x,obj.position.y+dy,obj.position.z);};
addLabel({text:'指挥中心',sub:'Flask · SQLite · 模型待接入',owner:'own',stages:[0,1,3,4,5],pos:V3(-6,10.6,-17)});
addLabel({text:'环境传感器',sub:'传感器接口预留',owner:'ext',stages:[1],pos:V3(-19,8.2,-13)});
addLabel({text:'气象 API',sub:'Open-Meteo',owner:'own',stages:[1],pos:V3(-16,21,-26)});
addLabel({text:'无人机机场',sub:'本地基地回传模拟',owner:'iface',stages:[2,3,7],pos:V3(-22,3.4,1.5)});
addLabel({text:'巡检无人机',sub:'航拍、回传',owner:'iface',stages:[2,3,7],pos:above(patrol,2.6),show:()=>patrol.position.y>2});
addLabel({text:'配药系统',sub:'设备接口待接入',owner:'ext',stages:[5,6],pos:V3(23.5,6.2,-3.2)});
addLabel({text:'喷洒无人机',sub:'设备接口待接入',owner:'ext',stages:[6],pos:above(sprayer,3.6),show:()=>sprayer.position.y>2});
const hotL=addLabel({text:'',owner:'ext',stages:[4,5,6,7],pos:V3(zx(HOT),2.8,zz(HOT)),show:()=>S.reveal>.75,strong:false});
const verL=addLabel({text:'',owner:'own',stages:[1],pos:V3(-6,14.2,-17),show:()=>false,strong:true});
function updateLabels(){
  const Wd=innerWidth,Hd=innerHeight;
  // 动态文案
  const hotTxt=releasedModelConnected?'图像分类流程 · YOLOv8 已接入':'图像分析流程示意 · 模型待接入';
  if(hotL.tt.textContent!==hotTxt)hotL.tt.textContent=hotTxt;
  const dv=decide(W).verdict,vc={go:'own',skip:'iface',nofly:'alert'}[dv],vt=VERDICT[dv][0];
  if(verL.tt.textContent!==vt)verL.tt.textContent=vt;
  const vcls='tag '+vc+' strong'+(verL.on?' on':'');if(verL.el.className!==vcls)verL.el.className=vcls;
  for(const L of LABELS){
    const p=typeof L.pos==='function'?L.pos():L.pos;
    L.v.copy(p).project(camera);
    const vis=hudOn&&L.v.z<1&&Math.abs(L.v.x)<1.1&&Math.abs(L.v.y)<1.1&&(L.show?L.show():true);
    if(!vis){if(L.shown){L.el.style.display='none';L.shown=false;}continue;}
    if(!L.shown){L.el.style.display='block';L.shown=true;}
    L.el.style.transform=`translate(${((L.v.x*.5+.5)*Wd).toFixed(1)}px,${((-L.v.y*.5+.5)*Hd).toFixed(1)}px) translate(-50%,calc(-100% - 14px))`;
    const on=L.stages.includes(stageIdx);
    if(on!==L.on){L.on=on;L.el.classList.toggle('on',on);}
  }
}

/* ============================================================
   Part 5  HUD：气象面板、日志、右侧画面、时间线、主循环
   ============================================================ */
const logEl=$('#log'),jsonEl=$('#json'),clockEl=$('#clockv');
const SIMA=[0,1,3,4,20,26,30,2880],SIMB=[1,3,4,20,26,30,75,2910];   // 每个环节的模拟起止时间（分钟，自 07:30 起）
function simMin(){if(stageIdx<0)return 0;return lerp(SIMA[stageIdx],SIMB[stageIdx],clamp(t/STAGES[stageIdx].dur));}
function simStr(){
  const tot=450+simMin(),d=Math.floor(tot/1440),m=tot%1440;
  return (d?`第${d+1}天 `:'')+`${pad2(Math.floor(m/60))}:${pad2(Math.floor(m%60))}:${pad2(Math.floor((m*60)%60))}`;
}
function log(txt,cls){
  const d=document.createElement('div');d.className='ln '+(cls||'info');
  const ti=document.createElement('time'),sp=document.createElement('span');
  ti.textContent=simStr().replace(/^第\d+天 /,'');sp.textContent=txt;d.append(ti,sp);logEl.appendChild(d);
  while(logEl.children.length>70)logEl.removeChild(logEl.firstChild);
  logEl.scrollTop=logEl.scrollHeight;
}
let toastTm=0;
function toast(msg,cls,ms){const e=$('#toast');e.textContent=msg;e.className='show '+(cls||'');clearTimeout(toastTm);toastTm=setTimeout(()=>{e.className='';},ms||3600);}

/* ---------- 气象决策面板 ---------- */
const SLD=[
  {k:'temp',n:'温度',u:'°C',min:-5,max:45,step:.5,d:1},
  {k:'hum',n:'湿度',u:'%',min:20,max:100,step:1,d:0},
  {k:'wind',n:'风速',u:'m/s',min:0,max:15,step:.1,d:1},
  {k:'rain',n:'降雨',u:'mm/h',min:0,max:10,step:.1,d:1},
  {k:'days',n:'距上次巡检',u:'天',min:0,max:7,step:1,d:0}
];
SLD.forEach(s=>{
  const row=document.createElement('label');row.className='sl';
  row.innerHTML=`<span>${s.n}</span><output></output><input type="range" min="${s.min}" max="${s.max}" step="${s.step}">`;
  $('#sliders').appendChild(row);s.in=row.querySelector('input');s.out=row.querySelector('output');
  s.in.addEventListener('input',()=>{W[s.k]=parseFloat(s.in.value);renderWeather();});
});
function renderWeather(){
  SLD.forEach(s=>{if(document.activeElement!==s.in)s.in.value=W[s.k];s.out.textContent=W[s.k].toFixed(s.d)+' '+s.u;});
  const d=decide(W),li=r=>`<li class="${r.ok?'ok':'no'}"><i></i><span>${r.n}</span><em>${r.v}</em><u>${r.r}</u></li>`;
  $('#rSafe').innerHTML=d.safe.map(li).join('');$('#rBiz').innerHTML=d.biz.map(li).join('');
  const v=VERDICT[d.verdict],vd=$('#verdict');vd.className='verdict '+d.verdict;vd.innerHTML=`<b>${v[0]}</b><span>${v[1]}</span>`;
}
$('#presets').addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  Object.assign(W,PRESET[b.dataset.p]);renderWeather();
  if(stageIdx>=0){goStage(1);playing=true;syncPlay();}
  const vd=$('#verdict');vd.classList.remove('flash');void vd.offsetWidth;vd.classList.add('flash');
});
$('#src').addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;W.src=b.dataset.s;
  [...$('#src').children].forEach(x=>x.classList.toggle('on',x===b));
  if(stageIdx===1)jsonFull=jsonFor(1);jsonShown=-1;
});

/* ---------- 右侧：环节卡片 / JSON / 画面 ---------- */
const hl=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/("(?:[^"\\]|\\.)*")(\s*:)?|\b(true|false|null)\b|(-?\d+\.?\d*)/g,
  (m,a,b,c,d)=>a?(b?`<span class="k">${a}</span>${b}`:`<span class="s">${a}</span>`):c?`<span class="b">${c}</span>`:`<span class="n">${d}</span>`);
let jsonFull='',jsonShown=-1;
function updateJson(){
  if(jsonShown===stageIdx)return;jsonShown=stageIdx;
  const notes=[
    ['登记河南农田、小麦 / 玉米 / 大豆种植信息','填写真实经纬度，为天气评估建立位置依据','打开「田块与种植季」维护档案'],
    ['获取未来48小时可拍摄时段参考','查看不适宜条件及预报资料缺项','执行前结合现场与设备条件复核'],
    ['使用本地照片或手机扫码模拟采集','按航拍任务管理照片和田块信息','真实无人机飞控暂未接入'],
    ['准备照片后，一键演示巡田与返航','后台监测基地目录，自动保存稳定文件','查看进度、重复项与失败原因'],
    releasedModelConnected?['照片入库后进入后台分析队列','作物识别后调用对应的病害分类器','保存真实输出、模型版本与人工复核记录']:['图片先进入等待模型状态','训练完成后接入三类作物模型','当前不会产生虚构诊断或置信度'],
    ['查看原图，人工确认或修正病害','结合病害档案补拍或保留不确定结论','确认后建立站内处理通知'],
    ['为后续配药平台保留协作入口','目前由工作人员确认处置方案','本系统暂不控制真实喷洒设备'],
    ['按任务、田块与作物查看照片记录','利用可视化了解已有数据分布','后续扩展复拍对比与效果跟踪']
  ];
  jsonEl.replaceChildren(...notes[stageIdx].map(text=>{const p=document.createElement('p');p.textContent=text;return p;}));
}
function renderStageCard(){
  const s=STAGES[stageIdx],c=`var(--${s.owner})`;
  $('#sNo').textContent=pad2(s.no);$('#sNo').style.setProperty('--c',c);$('#sNo').style.color=c;
  const bd=$('#sBadge');bd.className='badge '+s.owner;bd.textContent=OWNER[s.owner];
  $('#sName').textContent=s.name;$('#sDesc').textContent=s.desc;$('#sIn').textContent=s.inp;$('#sOut').textContent=s.out;
  $('#sTech').innerHTML=s.tech.map(x=>`<span>${x}</span>`).join('');
  $('#visT').textContent=s.visT;$('#jsonTag').textContent=s.ep;
  jsonFull='';jsonShown=-1;
  $('#confirm').hidden=true;
}
$('#cfBtn').addEventListener('click',()=>{if(stageIdx===5&&t<3.25)t=3.25;});

/* ---------- 右侧画面（Canvas 2D，逻辑尺寸 320×190） ---------- */
const visC=$('#vis'),vx=visC.getContext('2d');
function resizeVis(){const w=visC.clientWidth||320,dpr=Math.min(window.devicePixelRatio||1,2);visC.width=Math.round(w*dpr);visC.height=Math.round(w*190/320*dpr);}
const FONT={sans:'"HarmonyOS Sans SC","PingFang SC","Microsoft YaHei",sans-serif',mono:'ui-monospace,"SF Mono",Consolas,monospace',display:'"Bahnschrift","DIN Alternate","Arial Narrow",sans-serif'};
function tx(s,x,y,sz,col,o){o=o||{};vx.font=`${o.w||400} ${sz}px ${FONT[o.f||'sans']}`;vx.fillStyle=col||CSS.text;vx.textAlign=o.a||'left';vx.textBaseline=o.b||'alphabetic';vx.fillText(s,x,y);}
function rr(x,y,w,h,r){vx.beginPath();vx.moveTo(x+r,y);vx.arcTo(x+w,y,x+w,y+h,r);vx.arcTo(x+w,y+h,x,y+h,r);vx.arcTo(x,y+h,x,y,r);vx.arcTo(x,y,x+w,y,r);vx.closePath();}
function ln(x1,y1,x2,y2,col,w){vx.strokeStyle=col;vx.lineWidth=w||1;vx.beginPath();vx.moveTo(x1,y1);vx.lineTo(x2,y2);vx.stroke();}

// 预先画好的图像：航拍缩略图、YOLO 检测画面
const tiles=[];
function buildTiles(){
  const r=mulberry(77);
  for(let z=0;z<NZ;z++){
    const c=mkCanvas(96,72),g=c.getContext('2d'),l=LB[z];
    const gr=g.createLinearGradient(0,0,0,72);gr.addColorStop(0,'#1d4a2a');gr.addColorStop(1,'#2a6b36');g.fillStyle=gr;g.fillRect(0,0,96,72);
    g.strokeStyle='rgba(120,210,120,.2)';for(let k=0;k<12;k++){g.beginPath();g.moveTo(0,k*6+3);g.lineTo(96,k*6+3);g.stroke();}
    const n=l?l*4+2:1;
    for(let i=0;i<n;i++){const x=r()*90+3,y=r()*66+3,rad=3+r()*(2+l*2.5);g.fillStyle=l?(r()<.6?'rgba(214,190,60,.78)':'rgba(130,70,30,.78)'):'rgba(190,200,80,.4)';g.beginPath();g.arc(x,y,rad,0,7);g.fill();}
    tiles.push(c);
  }
}
const DETS=[
  {x:26,y:20,w:58,h:46,d:'rice_blast'},{x:112,y:44,w:50,h:38,d:'sheath_blight'},
  {x:196,y:12,w:46,h:34,d:'planthopper'},{x:236,y:56,w:52,h:36,d:'brown_spot'},{x:150,y:8,w:34,h:26,d:'bacterial_blight'}
];
let frameC=null;
function buildFrame(){
  const r=mulberry(5),c=mkCanvas(304,100),g=c.getContext('2d');
  const gr=g.createLinearGradient(0,0,0,100);gr.addColorStop(0,'#1a4328');gr.addColorStop(1,'#2b6a37');g.fillStyle=gr;g.fillRect(0,0,304,100);
  for(let k=0;k<50;k++){g.strokeStyle=`rgba(${100+r()*60|0},${190+r()*40|0},110,.16)`;g.beginPath();g.moveTo(0,k*2+1);g.lineTo(304,k*2+1+r()*2);g.stroke();}
  DETS.forEach(o=>{const col=DIS[o.d].color;for(let i=0;i<16;i++){g.fillStyle=r()<.55?'rgba(214,188,60,.75)':'rgba(124,66,28,.78)';g.beginPath();g.arc(o.x+o.w*(.15+r()*.7),o.y+o.h*(.15+r()*.7),2+r()*4,0,7);g.fill();}});
  frameC=c;
}
const GX0=16,GY0=26,GCW=34,GCH=26;
function drawGrid(x0,y0,cw,ch,valFn,alpha,mark){
  for(let z=0;z<NZ;z++){
    const c=z%COLS,r=Math.floor(z/COLS),x=x0+c*cw,y=y0+r*ch,v=valFn(z);
    vx.fillStyle=v==null?'rgba(255,255,255,.04)':lvCss(v,alpha);vx.fillRect(x+1,y+1,cw-2,ch-2);
    if(mark)mark(z,x,y,cw,ch,v);
  }
}

function vis1(){
  const cx=82,cy=98,r=58;
  vx.lineWidth=1;vx.strokeStyle='rgba(170,230,215,.22)';vx.beginPath();vx.arc(cx,cy,r,0,Math.PI*2);vx.stroke();
  for(let h=0;h<24;h++){const a=h/24*Math.PI*2-Math.PI/2,l=h%6===0?9:4;ln(cx+Math.cos(a)*(r-l),cy+Math.sin(a)*(r-l),cx+Math.cos(a)*r,cy+Math.sin(a)*r,h%6===0?CSS.dim:'rgba(170,230,215,.3)');}
  ['0','6','12','18'].forEach((s,k)=>{const a=k/4*Math.PI*2-Math.PI/2;tx(s,cx+Math.cos(a)*(r-20),cy+Math.sin(a)*(r-20),10,CSS.dim,{a:'center',b:'middle',f:'display'});});
  const a1=-Math.PI/2+ease(seg(t,.3,2.4))*(7.5/24)*Math.PI*2;
  vx.strokeStyle=CSS.own;vx.lineWidth=4;vx.beginPath();vx.arc(cx,cy,r-12,-Math.PI/2,a1);vx.stroke();
  ln(cx,cy,cx+Math.cos(a1)*(r-8),cy+Math.sin(a1)*(r-8),CSS.own,2);
  vx.fillStyle=CSS.own;vx.beginPath();vx.arc(cx+Math.cos(a1)*(r-8),cy+Math.sin(a1)*(r-8),4,0,7);vx.fill();
  tx('07:30',cx,cy+30,16,CSS.text,{a:'center',f:'display',w:600});
  tx('每日定时',176,44,12,CSS.dim);tx('30 7 * * *',176,66,16,CSS.own,{f:'mono',w:600});
  ln(176,80,308,80,'rgba(170,230,215,.2)');
  tx('或者手动触发',176,100,12,CSS.dim);
  vx.strokeStyle=CSS.iface;vx.lineWidth=1.2;rr(176,108,132,26,6);vx.stroke();
  tx('POST /tasks',242,125,11.5,CSS.iface,{a:'center',f:'mono'});
  if(t>2){tx('task_id',176,156,11,CSS.dim);tx(TASK,176,172,11,CSS.text,{f:'mono'});}
}
function vis2(){
  const X0=28,X1=312,Y0=24,Y1=136,hx=h=>X0+(X1-X0)*h/24,ty=v=>Y1-(Y1-Y0)*clamp((v-5)/35),hy=v=>Y1-(Y1-Y0)*clamp((v-40)/60);
  for(let k=0;k<=4;k++)ln(X0,Y0+(Y1-Y0)*k/4,X1,Y0+(Y1-Y0)*k/4,'rgba(170,230,215,.1)');
  [0,6,12,18,24].forEach(h=>tx(String(h),hx(h),Y1+13,10,CSS.mute,{a:'center',f:'display'}));
  const fT=h=>5*Math.cos((h-14)*Math.PI/12),fH=h=>9*Math.cos((h-5)*Math.PI/12);
  const tf=h=>W.temp+fT(h)-fT(7.5),hf=h=>clamp(W.hum+fH(h)-fH(7.5),20,100);
  const hmax=24*seg(t,.2,2.8);
  for(let h=0;h<hmax;h+=.25)if(hf(h)>=80&&tf(h)>=20&&tf(h)<=32){vx.fillStyle='rgba(98,230,180,.15)';vx.fillRect(hx(h),Y0,hx(h+.25)-hx(h)+.6,Y1-Y0);}
  const line=(fn,yf,col)=>{vx.strokeStyle=col;vx.lineWidth=1.8;vx.beginPath();for(let h=0;h<=hmax;h+=.25){const x=hx(h),y=yf(fn(h));if(h===0)vx.moveTo(x,y);else vx.lineTo(x,y);}vx.stroke();};
  line(tf,ty,CSS.scan);line(hf,hy,'#f0d78a');
  if(hmax>7.5){
    vx.setLineDash([3,3]);ln(hx(7.5),Y0,hx(7.5),Y1,'rgba(255,255,255,.5)');vx.setLineDash([]);
    vx.fillStyle=CSS.scan;vx.beginPath();vx.arc(hx(7.5),ty(W.temp),3.4,0,7);vx.fill();
    vx.fillStyle='#f0d78a';vx.beginPath();vx.arc(hx(7.5),hy(W.hum),3.4,0,7);vx.fill();
    tx('现在',hx(7.5)+5,Y0+10,10,CSS.text);
  }
  const d=decide(W);tx('风险指数',X0,14,11,CSS.dim);tx(String(d.risk),X0+50,15,15,d.risk>=60?CSS.own:CSS.dim,{f:'display',w:700});
  vx.fillStyle=CSS.scan;vx.fillRect(14,160,10,3);tx('温度',28,165,11,CSS.dim);
  vx.fillStyle='#f0d78a';vx.fillRect(64,160,10,3);tx('湿度',78,165,11,CSS.dim);
  vx.fillStyle='rgba(98,230,180,.4)';vx.fillRect(114,157,10,10);tx('病害高发区间：湿度 ≥ 80%，20 到 32 °C',128,165,11,CSS.dim);
  tx('时间轴为当天小时数，曲线为按当前读数推演的示意',14,184,10,CSS.mute);
}
const mapX=x=>50+(clamp(x,-19,15)+15)*7.33,mapZ=z=>24+(z+10)*7.4;
function vis3(){
  for(let c=0;c<=COLS;c++)ln(mapX(-15+c*5),mapZ(-10),mapX(-15+c*5),mapZ(10),'rgba(170,230,215,.22)');
  for(let r=0;r<=ROWS;r++)ln(mapX(-15),mapZ(-10+r*5),mapX(15),mapZ(-10+r*5),'rgba(170,230,215,.22)');
  vx.fillStyle=CSS.iface;rr(14,mapZ(1.5)-9,18,18,3);vx.fill();tx('机场',23,mapZ(1.5)+22,10,CSS.iface,{a:'center'});
  const N=160,p=seg(t,.8,6.2),m=Math.floor(N*p);
  vx.strokeStyle=CSS.scan;vx.lineWidth=1.8;vx.beginPath();
  for(let i=0;i<=m;i++){const q=patrolCurve.getPointAt(i/N);if(i===0)vx.moveTo(mapX(q.x),mapZ(q.z));else vx.lineTo(mapX(q.x),mapZ(q.z));}
  vx.stroke();
  if(p>0){const q=patrolCurve.getPointAt(Math.min(1,p));vx.fillStyle='#fff';vx.beginPath();vx.arc(mapX(q.x),mapZ(q.z),3.5,0,7);vx.fill();}
  tx('航线 4 条，高度 30 m，重叠率 70%',14,172,11,CSS.dim);tx('每个地块一个拍摄点，共 24 个',14,187,10,CSS.mute);
}
function vis4(){
  if(!tiles.length)buildTiles();
  const x0=12,y0=22,cw=47,ch=35,gap=3.2;
  for(let k=0;k<24;k++){
    const c=k%6,r=Math.floor(k/6),x=x0+c*(cw+gap),y=y0+r*(ch+gap);
    if(k<S.images){
      vx.drawImage(tiles[IMG_Z[k]],x,y,cw,ch);
      if(k===S.images-1){vx.strokeStyle=CSS.scan;vx.lineWidth=1.5;vx.strokeRect(x,y,cw,ch);}
      tx(zname(IMG_Z[k]),x+3,y+11,9.5,'rgba(255,255,255,.9)',{f:'display',w:600});
    }else{vx.strokeStyle='rgba(170,230,215,.2)';vx.setLineDash([2,3]);vx.strokeRect(x+.5,y+.5,cw-1,ch-1);vx.setLineDash([]);}
  }
  vx.fillStyle='rgba(170,230,215,.15)';vx.fillRect(12,176,296,4);vx.fillStyle=CSS.own;vx.fillRect(12,176,296*S.images/24,4);
  tx(`已接收 ${S.images} / 24`,12,170,11,CSS.text);tx('按到达顺序，标签为地块编号',308,170,10,CSS.mute,{a:'right'});
}
function vis5(){
  if(!frameC)/* inference preview intentionally omitted: models not connected */
  vx.drawImage(frameC,8,20);
  DETS.forEach((o,k)=>{
    const a=seg(t,2.2+k*.9,2.8+k*.9);if(a<=0)return;
    const d=DIS[o.d],flag=o.d==='bacterial_blight',x=8+o.x,y=20+o.y,w=o.w*a,h=o.h*a;
    vx.strokeStyle=flag?'#d8c27a':d.color;vx.lineWidth=1.6;if(flag)vx.setLineDash([4,3]);vx.strokeRect(x,y,w,h);vx.setLineDash([]);
    if(a>.95){
      const lab=`${d.zh} ${d.conf.toFixed(2)}${flag?' 待复核':''}`;vx.font=`500 9.5px ${FONT.sans}`;const tw=vx.measureText(lab).width+8;
      vx.fillStyle=flag?'#d8c27a':d.color;vx.fillRect(x,y-13,tw,13);tx(lab,x+4,y-3,9.5,'#101a14',{w:600});
    }
  });
  const sx=8+304*seg(t,1,3.8);if(sx>8&&sx<312){const g=vx.createLinearGradient(sx-26,0,sx,0);g.addColorStop(0,'rgba(95,214,255,0)');g.addColorStop(1,'rgba(95,214,255,.5)');vx.fillStyle=g;vx.fillRect(sx-26,20,26,100);ln(sx,20,sx,120,CSS.scan,1.5);}
  tx('机载画面，检测框与置信度',8,14,10.5,CSS.dim);
  tx('先验',100,134,10,CSS.ext,{a:'center'});tx('YOLO',176,134,10,CSS.scan,{a:'center'});tx('融合得分',250,134,10,CSS.own,{a:'center'});
  ['rice_blast','sheath_blight','planthopper','brown_spot','bacterial_blight'].forEach((id,k)=>{
    const d=DIS[id],y=146+k*11.4,a=seg(t,4.6+k*.5,5.6+k*.5),f=fuse(d),flag=f<.35;
    tx(d.zh,8,y,10,flag?'#d8c27a':CSS.text);
    [[66,68,d.prior,CSS.ext],[142,68,d.conf,CSS.scan],[218,58,f,flag?'#d8c27a':CSS.own]].forEach(([bx_,bw,v,col])=>{
      vx.fillStyle='rgba(170,230,215,.12)';vx.fillRect(bx_,y-7,bw,6);vx.fillStyle=col;vx.fillRect(bx_,y-7,bw*v*a,6);
    });
    if(a>.9)tx(f.toFixed(2),312,y,10,flag?'#d8c27a':CSS.own,{a:'right',f:'display',w:600});
  });
}
function vis6(){
  const items=['字段齐全：task_id、field_id、detections','severity_level 取值在 0 到 3 之间','置信度低于 0.35 的目标不上报，转人工复核'];
  items.forEach((s,k)=>{const a=seg(t,.3+k*.5,.7+k*.5);if(a>0){vx.globalAlpha=a;tx('✓',14,34+k*20,13,CSS.own,{w:700});tx(s,34,34+k*20,12,CSS.text);vx.globalAlpha=1;}});
  const a=seg(t,1.8,2.2),conf=t>=3.2;
  if(a>0){
    vx.globalAlpha=a;
    if(conf){tx('✓',14,94,13,CSS.own,{w:700});tx('严重度 3 级，已在线上确认',34,94,12,CSS.own,{w:600});}
    else{vx.strokeStyle=CSS.iface;vx.lineWidth=2;vx.beginPath();vx.arc(19,89,5,t*5,t*5+4.2);vx.stroke();tx('严重度 3 级，等待线上确认',34,94,12,CSS.iface,{w:600});}
    vx.globalAlpha=1;
  }
  vx.strokeStyle=CSS.own;vx.lineWidth=1.2;rr(12,118,108,50,7);vx.stroke();tx('本组 检测服务',66,138,12,CSS.text,{a:'center',w:600});tx('输出标准 JSON',66,155,10.5,CSS.dim,{a:'center'});
  vx.strokeStyle=CSS.ext;rr(200,118,108,50,7);vx.stroke();tx('配药系统',254,138,12,CSS.text,{a:'center',w:600});tx('他组负责，接收 JSON',254,155,10.5,CSS.dim,{a:'center'});
  vx.setLineDash([4,4]);ln(122,143,198,143,'rgba(170,230,215,.35)');vx.setLineDash([]);
  const p=seg(t,3.6,5.6);if(p>0&&p<1){const x=122+76*p;vx.fillStyle=CSS.iface;vx.beginPath();vx.arc(x,143,4.5,0,7);vx.fill();}
  if(t>5.6)tx('200 OK',160,136,10.5,CSS.own,{a:'center',f:'mono'});
}
function vis7(){
  const mark=(z,x,y,cw,ch,v)=>{
    const l=LB[z];if(!l)return;
    tx(DOSE[l].toFixed(1),x+cw/2,y+ch/2+4,10.5,'#101a14',{a:'center',f:'display',w:700});
    if(S.sprayU>=0&&S.sprayU>=SPRAY_U[z]){vx.strokeStyle=CSS.scan;vx.lineWidth=1.6;vx.strokeRect(x+1.5,y+1.5,cw-3,ch-3);}
  };
  drawGrid(GX0,GY0,GCW,GCH,z=>LB[z]>0?LB[z]:null,.8,mark);
  if(S.sprayU>=0&&S.sprayU<=1){const q=sprayCurve.getPointAt(clamp(S.sprayU));vx.fillStyle='#fff';vx.beginPath();vx.arc(GX0+(clamp(q.x,-15,15)+15)/30*GCW*COLS,GY0+(clamp(q.z,-10,10)+10)/20*GCH*ROWS,4,0,7);vx.fill();}
  tx('每块 L',236,40,11,CSS.dim);
  [3,2,1].forEach((l,k)=>{vx.fillStyle=lvCss(l,.9);vx.fillRect(236,50+k*22,12,12);tx(`${l} 级`,254,60+k*22,12,CSS.text);tx(`${DOSE[l].toFixed(1)} L`,308,60+k*22,12,CSS.text,{a:'right',f:'display',w:600});});
  tx(`合计 ${totalDose.toFixed(1)} L`,236,128,13,CSS.own,{f:'display',w:700});
  const pr=S.sprayU<0?0:clamp(S.sprayU);
  vx.fillStyle='rgba(170,230,215,.15)';vx.fillRect(16,150,292,5);vx.fillStyle=CSS.iface;vx.fillRect(16,150,292*pr,5);
  tx(`喷洒进度 ${Math.round(pr*100)}%`,16,172,11,CSS.text);tx('青色框为已喷洒的地块',308,172,10,CSS.mute,{a:'right'});
}
function vis8(){
  tx('首次巡检',14,20,11.5,CSS.dim);tx('48 小时后复检',172,20,11.5,CSS.dim);
  drawGrid(14,28,23,17,z=>LB[z],.85);
  drawGrid(172,28,23,17,z=>S.rePass[z]>.02?lerp(LB[z],LA[z],S.rePass[z]):null,.85);
  vx.fillStyle=CSS.dim;vx.beginPath();vx.moveTo(158,66);vx.lineTo(150,60);vx.lineTo(150,72);vx.fill();
  const rp=S.reN/24,sA=Math.round(lerp(sumB,sumA,rp)),dA=Math.round(lerp(dzB,dzA,rp));
  tx('严重度总和',14,126,11,CSS.dim);tx(String(sumB),14,152,28,CSS.text,{f:'display',w:700});
  tx('→',58,150,16,CSS.dim,{f:'display'});tx(String(sA),82,152,28,rp>.99?CSS.own:CSS.text,{f:'display',w:700});
  tx('病害区块',172,126,11,CSS.dim);tx(String(dzB),172,152,28,CSS.text,{f:'display',w:700});
  tx('→',216,150,16,CSS.dim,{f:'display'});tx(String(dA),240,152,28,rp>.99?CSS.own:CSS.text,{f:'display',w:700});
  tx(`已复检 ${S.reN} / 24 块`,14,176,11,CSS.text);
  vx.fillStyle='rgba(170,230,215,.15)';vx.fillRect(14,181,292,4);vx.fillStyle=CSS.own;vx.fillRect(14,181,292*rp,4);
}
fetch('/api/config').then(r=>r.json()).then(config=>{
  const modelStatus=document.getElementById('scene-model-status');
  if(modelStatus)modelStatus.textContent=config.model_connected?'YOLOv8 已接入':'等待模型';
  if(!config.model_connected)return;
  releasedModelConnected=true;
  const modelChip=chips[4]?.b;
  if(modelChip){modelChip.classList.remove('ext');modelChip.classList.add('own');modelChip.querySelector('.o').textContent=OWNER.own;}
  const label=LABELS.find(l=>l.text==='指挥中心');
  if(label?.el.querySelector('small'))label.el.querySelector('small').textContent='Flask · SQLite · YOLOv8';
  Object.assign(STAGES[4],{owner:'own',ep:'实验模型已接入',visT:'YOLOv8 图像分类',desc:'已接入作物识别与小麦、玉米、大豆病害分类模型。照片入库后后台推理，保存候选、分数与版本；低分或作物冲突转人工复核。',out:'病害候选、模型分数和待复核记录',tech:['YOLOv8n-cls','三类作物专用模型','后台自动分析']});
  STAGES[4].events=[{at:.5,cls:'info',txt:()=> '【流程示意】病害分析：YOLOv8 图像分类已接入'}];
  jsonShown=-1;
  if(stageIdx===4)renderStageCard();
}).catch(()=>{const status=document.getElementById('scene-model-status');if(status)status.textContent='状态暂不可用';});
const VIS=[vis1,vis2,vis3,vis4,vis5,vis6,vis7,vis8];
function drawVis(){
  vx.setTransform(visC.width/320,0,0,visC.height/190,0,0);vx.clearRect(0,0,320,190);
  if(stageIdx>=0)VIS[stageIdx]();
}

/* ---------- 时间线与控制 ---------- */
const chips=[];
STAGES.forEach((s,i)=>{
  const b=document.createElement('button');b.className='chip '+s.owner;
  b.innerHTML=`<span class="n">${pad2(s.no)}</span><span class="t">${s.name}</span><span class="o">${OWNER[s.owner]}</span><span class="bar"></span>`;
  b.addEventListener('click',()=>{goStage(i);playing=true;syncPlay();});
  $('#timeline').appendChild(b);chips.push({b,bar:b.lastChild,on:false,done:false,w:-1});
});
$('#timeline').insertAdjacentHTML('beforeend','<div class="loop"><b>↻</b><span>闭环</span></div>');
function updateChips(){
  chips.forEach((c,i)=>{
    const on=i===stageIdx,done=stageIdx>=0&&i<stageIdx;
    if(on!==c.on){c.on=on;c.b.classList.toggle('on',on);}
    if(done!==c.done){c.done=done;c.b.classList.toggle('done',done);}
    const w=on?Math.round(clamp(t/STAGES[i].dur)*1000)/10:done?100:0;
    if(w!==c.w){c.w=w;c.bar.style.width=w+'%';c.bar.style.opacity=done?.35:1;}
  });
}
function goStage(i){
  stageIdx=((i%8)+8)%8;t=0;fired=[];pendingRestart=-1;user.th=user.ph=user.r=0;
  renderStageCard();updateChips();
}
function syncPlay(){const b=$('#bPlay');b.textContent=!auto?'自动演示':(playing?'暂停':'继续');b.classList.toggle('paused',auto&&!playing);}
function startDemo(isAuto){
  $('#intro').classList.add('gone');auto=isAuto;playing=true;
  log('三维流程已就绪；巡田与回传为模拟，飞控及喷洒设备未接入','info');goStage(0);syncPlay();
}
function togglePlay(){if(stageIdx<0){startDemo(true);return;}if(!auto){auto=true;playing=true;}else playing=!playing;syncPlay();}
function step(d){if(stageIdx<0){startDemo(false);return;}goStage(stageIdx+d);playing=true;syncPlay();}
$('#goAuto').addEventListener('click',()=>startDemo(true));
$('#goFree').addEventListener('click',()=>startDemo(false));
$('#bPlay').addEventListener('click',togglePlay);
$('#bPrev').addEventListener('click',()=>step(-1));
$('#bNext').addEventListener('click',()=>step(1));
$('#bSpeed').addEventListener('click',()=>{const sp=[1,1.5,2,.5];speed=sp[(sp.indexOf(speed)+1)%sp.length];$('#bSpeed').textContent=speed+'×';});
const back=document.createElement('button');back.className='btn';back.textContent='显示界面（H）';
back.style.cssText='position:fixed;left:14px;bottom:14px;z-index:9;display:none';document.body.appendChild(back);
function toggleHud(){hudOn=!hudOn;$('#hud').classList.toggle('off',!hudOn);back.style.display=hudOn?'none':'block';}
$('#bHud').addEventListener('click',toggleHud);back.addEventListener('click',toggleHud);
addEventListener('keydown',e=>{
  if(e.target.tagName==='INPUT'&&e.key!==' ')return;
  if(e.code==='Space'){e.preventDefault();togglePlay();}
  else if(e.key==='ArrowRight')step(1);else if(e.key==='ArrowLeft')step(-1);
  else if(e.key==='h'||e.key==='H')toggleHud();
  else if(e.key==='f'||e.key==='F'){if(document.fullscreenElement)document.exitFullscreen();else if(document.documentElement.requestFullscreen)document.documentElement.requestFullscreen();}
});
// 拖动旋转、滚轮缩放
const glc=$('#gl');let drag=null;
glc.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY};try{glc.setPointerCapture(e.pointerId);}catch(_){}});
glc.addEventListener('pointermove',e=>{if(!drag)return;user.th-=(e.clientX-drag.x)*.006;user.ph=clamp(user.ph-(e.clientY-drag.y)*.005,-1.2,1.2);drag.x=e.clientX;drag.y=e.clientY;});
const endDrag=()=>{drag=null;};glc.addEventListener('pointerup',endDrag);glc.addEventListener('pointercancel',endDrag);
glc.addEventListener('wheel',e=>{e.preventDefault();user.r=clamp(user.r+e.deltaY*.03,-30,50);},{passive:false});

function resize(){const w=innerWidth,h=innerHeight;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();resizeVis();}
addEventListener('resize',resize);resize();

/* ---------- 时间推进与主循环 ---------- */
function cancelCycle(){
  const d=decide(W),v=VERDICT[d.verdict];
  toast(`本次不放飞：${v[0]}。${v[1]}，等待下一次触发`,d.verdict==='nofly'?'err':'',3400);
  log(`本次不放飞（${v[0]}），写入日志，等待下一次触发`,d.verdict==='nofly'?'err':'warn');
  pendingRestart=3.6;
}
function stepTime(dt){
  if(pendingRestart>=0){pendingRestart-=dt;if(pendingRestart<0)goStage(0);return;}
  if(!playing||stageIdx<0)return;
  t+=dt*speed;const dur=STAGES[stageIdx].dur;
  if(t>=dur){
    t=dur;
    if(auto){
      if(false)cancelCycle();
      else if(stageIdx===7){toast('流程示意播放完成，可进入上传与航拍导入体验自动回传','ok',3200);goStage(0);}
      else goStage(stageIdx+1);
    }
  }
}
let lastTs=0,lastClock='',lastCf=-1,lastJump=-1;
function frame(ts){
  requestAnimationFrame(frame);
  if(document.hidden)return;
  const dt=lastTs?Math.min(.05,(ts-lastTs)/1000):.016;lastTs=ts;tAbs+=dt;
  stepTime(dt);
  baseline(stageIdx);
  if(stageIdx>=0){
    STAGES[stageIdx].update(t,S);
    const ev=STAGES[stageIdx].events;
    for(let k=0;k<ev.length;k++){
      if(!fired[k]&&(ev[k].cond?ev[k].cond(S,t):t>=ev[k].at)){fired[k]=true;log(ev[k].txt(),typeof ev[k].cls==='function'?ev[k].cls():ev[k].cls);}
    }
  }
  applyState(dt);updateCamera(dt);renderer.render(scene,camera);
  updateLabels();
  if(hudOn){
    const cs=simStr();if(cs!==lastClock){lastClock=cs;clockEl.textContent=cs;}
    updateChips();
    if(stageIdx>=0){updateJson();}
    if(stageIdx===5&&S.confirm!==lastCf){lastCf=S.confirm;const c=$('#confirm');c.classList.toggle('done',!!S.confirm);$('#cfTxt').textContent='此处为流程示意，实际复核在工作台进行';}
  }
  if(S.timeJump!==lastJump){lastJump=S.timeJump;$('#timejump').classList.toggle('show',!!S.timeJump);}
}
renderWeather();
{const g=$('#goAuto');g.disabled=false;g.textContent='开始演示';}
startDemo(!matchMedia('(prefers-reduced-motion: reduce)').matches);
requestAnimationFrame(frame);
}


document.addEventListener('DOMContentLoaded',()=>{try{boot();}catch(error){console.error(error);document.getElementById('fail').style.display='flex';}});
