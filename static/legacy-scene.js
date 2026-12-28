function boot(){
'use strict';
const T=THREE;
const $=(s,r=document)=>r.querySelector(s);
const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const lerp=(a,b,t)=>a+(b-a)*t;
const smooth=(a,b,x)=>{const t=clamp((x-a)/(b-a));return t*t*(3-2*t);};
const ease=x=>{x=clamp(x);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;};
const seg=(t,a,b)=>clamp((t-a)/(b-a));
const V3=(x=0,y=0,z=0)=>new T.Vector3(x,y,z);
const pad2=n=>String(n).padStart(2,'0');
function mulberry(a){return function(){a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}
const rnd=mulberry(20261126);

const COL={own:0x10b981,iface:0xf59e0b,ext:0x38bdf8,alert:0xef4444,blind:0x64748b,mist:0xe8f5a8};
const CSS={own:'#10b981',iface:'#f59e0b',ext:'#38bdf8',alert:'#ef4444',scan:'#34d399',text:'#f1f5f3',dim:'#b4c3bc',mute:'#7e9088'};
const OWNER={iface:'人工经验',alert:'粗放/滞后风险',ext:'数据缺失'};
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

/* ---------- 与新版完全同源的 24 区块农田数据 ---------- */
const COLS=6,ROWS=4,ZS=5,FW=30,FD=20,NZ=COLS*ROWS;
// 初始病害分布（与新版 LB 完全一致：9 块发病，15 块健康，D2 为 3 级重病区）
const LB=[0,0,1,1,0,0, 0,1,2,3,1,0, 0,0,2,2,1,0, 0,0,0,1,0,0];
// 延误 48h 问诊买药后，病害向外扩散恶化（18 块发病）
const LS=[0,1,2,2,1,0, 1,2,3,3,2,1, 0,1,3,3,2,1, 0,0,1,2,1,0];
// 盲喷后无复检，漏检/错药区块很快反弹复发（10 块残留反弹）
const LR=[0,0,1,1,0,0, 0,1,2,3,1,0, 0,1,2,2,1,0, 0,0,0,1,0,0];
const zx=z=>-FW/2+ZS/2+ZS*(z%COLS);
const zz=z=>-FD/2+ZS/2+ZS*Math.floor(z/COLS);
const zname=z=>String.fromCharCode(65+z%COLS)+(Math.floor(z/COLS)+1);
const zoneOf=(x,z)=>{const c=clamp(Math.floor((x+FW/2)/ZS),0,COLS-1),r=clamp(Math.floor((z+FD/2)/ZS),0,ROWS-1);return r*COLS+c;};
const HOT=LB.indexOf(3); // D2 (index 9)

// 人工沿田埂抽检仅覆盖外围 8 块（33%），深处重病区全部漏检
const CHECKED=[0,1,2,3,6,12,18,19];
const IS_CHECKED=new Array(NZ).fill(false);
CHECKED.forEach(z=>{IS_CHECKED[z]=true;});
const MISJUDGED=[2,3]; // 抽检到的边缘病害区块被肉眼混淆误判

// 传统全田漫灌用量：每块均按高剂量 1.6L 普喷，24 块合计 38.4L（新版仅 12.6L）
const LEGACY_DOSE_PER_ZONE=1.6;
const LEGACY_TOTAL_DOSE=NZ*LEGACY_DOSE_PER_ZONE; // 38.4 L
const HEALTHY_ZONES=LB.filter(v=>v===0).length; // 15 块健康田白喷

// 严重度 0–3 → 颜色（与新版保持一致）
const LV=[[.25,.9,.6],[1,.84,.25],[1,.52,.2],[1,.22,.28]];
function lvRGB(f,o){f=clamp(f,0,3);const i=Math.min(2,Math.floor(f)),k=f-i,a=LV[i],b=LV[i+1];o[0]=lerp(a[0],b[0],k);o[1]=lerp(a[1],b[1],k);o[2]=lerp(a[2],b[2],k);return o;}
const _rgb=[0,0,0];

/* ============================================================
   Part 1  Three.js 场景搭建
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
const SKYC=new T.Color(0x090c0f);
scene.background=SKYC.clone();
scene.fog=new T.FogExp2(0x090c0f,.0078);
const camera=new T.PerspectiveCamera(42,1,.5,700);

const mkCanvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
const glowTex=(()=>{const c=mkCanvas(128,128),g=c.getContext('2d');const gr=g.createRadialGradient(64,64,0,64,64,64);
  gr.addColorStop(0,'rgba(255,255,255,1)');gr.addColorStop(.25,'rgba(255,255,255,.5)');gr.addColorStop(1,'rgba(255,255,255,0)');
  g.fillStyle=gr;g.fillRect(0,0,128,128);return new T.CanvasTexture(c);})();
function glow(color,size,opacity){
  const m=new T.SpriteMaterial({map:glowTex,color,blending:T.AdditiveBlending,transparent:true,depthWrite:false,opacity:opacity==null?1:opacity});
  const s=new T.Sprite(m);s.scale.set(size,size,1);return s;
}
const lam=(c,o)=>new T.MeshLambertMaterial(Object.assign({color:c},o||{}));
const bas=(c,o)=>new T.MeshBasicMaterial(Object.assign({color:c},o||{}));
function bx(w,h,d,mat,x,y,z,parent){const m=new T.Mesh(new T.BoxGeometry(w,h,d),mat);m.position.set(x,y,z);(parent||scene).add(m);return m;}
function cy(rt,rb,h,mat,x,y,z,parent,sg){const m=new T.Mesh(new T.CylinderGeometry(rt,rb,h,sg||18),mat);m.position.set(x,y,z);(parent||scene).add(m);return m;}
const _v=V3();

/* ---------- 灯光 ---------- */
const hemi=new T.HemisphereLight(0xdbeafe,0x1a1c14,.78);scene.add(hemi);
const sunL=new T.DirectionalLight(0xffdba8,.95);sunL.position.set(-30,40,-20);scene.add(sunL);
const fillL=new T.DirectionalLight(0xf59e0b,.26);fillL.position.set(30,20,30);scene.add(fillL);

/* ---------- 关键点位 ---------- */
const P={
  shed:V3(-6,0,-16.5),
  mixSpot:V3(-2.6,0,-14.4),
  shop:V3(22,0,-3),
  fieldEntry:V3(-15.8,0,-9.5)
};

/* ---------- 地面与网格（Linear 双主题自适应 · 旧版暖琥珀对比色调） ---------- */
const ground=new T.Mesh(new T.PlaneGeometry(500,500),bas(0x0d0c0e));ground.rotation.x=-Math.PI/2;ground.position.y=-.05;scene.add(ground);
const grid=new T.GridHelper(300,150,0xd97706,0x27211a);grid.position.y=-.02;grid.material.transparent=true;grid.material.opacity=.26;scene.add(grid);
const gridLight=new T.GridHelper(300,150,0xb45309,0xc7bcaa);gridLight.position.y=-.02;gridLight.material.transparent=true;gridLight.material.opacity=.30;gridLight.visible=false;scene.add(gridLight);
const pool=new T.Mesh(new T.PlaneGeometry(110,80),bas(0xd97706,{map:glowTex,transparent:true,opacity:.18,blending:T.AdditiveBlending,depthWrite:false}));
pool.rotation.x=-Math.PI/2;pool.position.set(0,-.03,-2);scene.add(pool);

// 田间泥土小路（连接农资棚、田埂和农资店）
const pathMat=lam(0x3a2d24);
bx(2.2,.08,7.2,pathMat,-6,.01,-13.4);
bx(36,.08,1.8,pathMat,3,.01,-11.2);
bx(1.8,.08,22,pathMat,-16.4,.01,0);

/* ---------- 农田与 24 区块（同源） ---------- */
const soilGeo=new T.BoxGeometry(FW+1,.4,FD+1);
const soil=new T.Mesh(soilGeo,lam(0x21170f));soil.position.y=-.2;scene.add(soil);
const soilEdge=new T.LineSegments(new T.EdgesGeometry(soilGeo),new T.LineBasicMaterial({color:0xf59e0b,transparent:true,opacity:.62}));soilEdge.position.y=-.2;scene.add(soilEdge);
function applySceneTheme(mode){
  sceneTheme=mode==='light'?'light':'dark';
  document.documentElement.setAttribute('data-theme',sceneTheme);
  const isLight=sceneTheme==='light';
  ground.material.color.setHex(isLight?0xdcd4c8:0x0d0c0e);
  grid.visible=!isLight;
  gridLight.visible=isLight;
  pool.material.color.setHex(isLight?0xb45309:0xd97706);
  pool.material.opacity=isLight?.08:.18;
  soilEdge.material.color.setHex(isLight?0xb45309:0xf59e0b);
  hemi.color.setHex(isLight?0xfff7ed:0xdbeafe);
  hemi.groundColor.setHex(isLight?0x78716c:0x1a1c14);
  Object.assign(CSS,isLight
    ?{own:'#15803d',iface:'#b45309',ext:'#0284c7',alert:'#dc2626',scan:'#059669',text:'#0f172a',dim:'#334155',mute:'#64748b'}
    :{own:'#10b981',iface:'#f59e0b',ext:'#38bdf8',alert:'#ef4444',scan:'#34d399',text:'#f1f5f3',dim:'#b4c3bc',mute:'#7e9088'});
}
applySceneTheme(readHostTheme());
window.addEventListener('message',ev=>{if(ev.origin===window.location.origin&&ev.data&&ev.data.type==='fg-theme'){applySceneTheme(ev.data.theme);}});
window.addEventListener('storage',ev=>{if(ev.key==='fg_theme'&&ev.newValue){applySceneTheme(ev.newValue);}});
try{if(window.parent&&window.parent!==window){window.parent.addEventListener('fg:theme-change',ev=>{if(ev.detail&&ev.detail.theme)applySceneTheme(ev.detail.theme);});}}catch(_){}
(function zoneGrid(){
  const pts=[];
  for(let c=0;c<=COLS;c++){const x=-FW/2+c*ZS;pts.push(V3(x,.05,-FD/2),V3(x,.05,FD/2));}
  for(let r=0;r<=ROWS;r++){const z=-FD/2+r*ZS;pts.push(V3(-FW/2,.05,z),V3(FW/2,.05,z));}
  scene.add(new T.LineSegments(new T.BufferGeometry().setFromPoints(pts),new T.LineBasicMaterial({color:0xeedec8,transparent:true,opacity:.18})));
})();
function plate(text,x,z,size){
  const c=mkCanvas(128,128),g=c.getContext('2d');g.fillStyle='rgba(240,224,205,.88)';
  g.font='700 80px "Bahnschrift","DIN Alternate",Arial,sans-serif';g.textAlign='center';g.textBaseline='middle';g.fillText(text,64,68);
  const m=new T.Mesh(new T.PlaneGeometry(size,size),bas(0xffffff,{map:new T.CanvasTexture(c),transparent:true,opacity:.6,depthWrite:false}));
  m.rotation.x=-Math.PI/2;m.position.set(x,.07,z);scene.add(m);
}
for(let c=0;c<COLS;c++)plate(String.fromCharCode(65+c),zx(c),11.7,1.8);
for(let r=0;r<ROWS;r++)plate(String(r+1),-16.9,zz(r*COLS),1.8);

// 作物 InstancedMesh（与新版相同风吹摇摆着色器）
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
const windU={value:.7},timeU={value:0};
const cropMat=new T.MeshLambertMaterial({color:0xffffff});
cropMat.onBeforeCompile=sh=>{
  sh.uniforms.uTime=timeU;sh.uniforms.uWind=windU;
  sh.vertexShader=sh.vertexShader
    .replace('#include <common>','#include <common>\nuniform float uTime;\nuniform float uWind;')
    .replace('#include <begin_vertex>',`#include <begin_vertex>
      float ph=instanceMatrix[3].x*.35+instanceMatrix[3].z*.22;
      transformed.x+=sin(uTime*2.3+ph)*.11*uWind*position.y;
      transformed.z+=cos(uTime*1.8+ph*1.3)*.07*uWind*position.y;`);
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
    const lv=lerp(lerp(vals[r0*COLS+c0],vals[r0*COLS+c1],tx),lerp(vals[r1*COLS+c0],vals[r1*COLS+c1],tx),tz);
    const d=clamp(lv/3+(cN[i]-.5)*.18,0,1);
    _col.setRGB(lerp(.14,.76,d)+cH[i]*.05,lerp(.46,.34,d)+cH[i]*.07,lerp(.21,.13,d));
    crop.setColorAt(i,_col);
  }
  crop.instanceColor.needsUpdate=true;
}
const cropVals=new Float32Array(LB);
updateCrops(cropVals);

/* ---------- 太阳、云层与阵风小雨 ---------- */
const sun=new T.Group();
sun.add(new T.Mesh(new T.SphereGeometry(2.8,16,16),bas(0xfff0cc)));
const sunGlow=glow(0xffd28a,28,.8);sun.add(sunGlow);scene.add(sun);
const cloudMat=lam(0xb6b2cc,{transparent:true,opacity:.72});
const clouds=[];
[[-20,18,-24,1.3],[4,21,-28,1.5],[24,17,-18,1.1],[-28,16,6,1.1]].forEach(([x,y,z,s])=>{
  const g=new T.Group();
  [[0,0,0,2.5],[2.1,.4,.3,1.9],[-2,.2,-.2,1.8],[.8,.9,-.4,1.6]].forEach(([cx,cy_,cz,r])=>{
    const m=new T.Mesh(new T.SphereGeometry(r,10,10),cloudMat);m.position.set(cx,cy_,cz);g.add(m);
  });
  g.position.set(x,y,z);g.scale.setScalar(s);g.userData.x0=x;scene.add(g);clouds.push(g);
});

const RN=220,rainPos=new Float32Array(RN*6);
for(let i=0;i<RN;i++){const x=(rnd()-.5)*60,y=rnd()*24,z=(rnd()-.5)*46;rainPos[i*6]=x;rainPos[i*6+1]=y;rainPos[i*6+2]=z;rainPos[i*6+3]=x+.25;rainPos[i*6+4]=y-1.1;rainPos[i*6+5]=z;}
const rainGeo=new T.BufferGeometry();rainGeo.setAttribute('position',new T.BufferAttribute(rainPos,3));
const rainMat=new T.LineBasicMaterial({color:0x9cc4e8,transparent:true,opacity:0});
const rain=new T.LineSegments(rainGeo,rainMat);scene.add(rain);
function stepRain(dt,w){
  const a=rainGeo.attributes.position.array;
  for(let i=0;i<RN;i++){
    a[i*6]+=w*1.6*dt;a[i*6+1]-=22*dt;
    if(a[i*6+1]<0){a[i*6]=(rnd()-.5)*60;a[i*6+1]=24;a[i*6+2]=(rnd()-.5)*46;}
    a[i*6+3]=a[i*6]+w*.18;a[i*6+4]=a[i*6+1]-1.1;a[i*6+5]=a[i*6+2];
  }
  rainGeo.attributes.position.needsUpdate=true;
}

/* ---------- 传统基建 1：农资简易棚（北侧，替代指挥中心） ---------- */
const shed=new T.Group();shed.position.copy(P.shed);
// 地台与木棚主体
bx(8.4,.28,5.6,lam(0x3a322d),0,.14,0,shed);
bx(7.2,3.0,4.4,lam(0x4b3f36),0,1.75,0,shed);
// 斜坡屋顶
const roof=bx(8.2,.24,5.4,lam(0x6b4b38),0,3.55,0,shed);roof.rotation.x=.12;
// 暖黄钨丝灯与门洞
bx(1.6,2.1,.18,bas(0x231a14),-1.4,1.2,2.22,shed);
const shedLamp=glow(0xf5b963,6.5,.45);shedLamp.position.set(-1.4,2.8,2.5);shed.add(shedLamp);
// 棚外简易木桌与手写纸质台账
bx(1.8,.12,1.1,lam(0x7c5c43),1.8,1.0,2.8,shed);
bx(.12,1.0,.12,lam(0x523b29),1.0,.5,2.35,shed);bx(.12,1.0,.12,lam(0x523b29),2.6,.5,2.35,shed);
bx(.12,1.0,.12,lam(0x523b29),1.0,.5,3.25,shed);bx(.12,1.0,.12,lam(0x523b29),2.6,.5,3.25,shed);
bx(.7,.06,.5,bas(0xf3ead8),1.75,1.1,2.8,shed); // 纸质台账本
// 棚前兑药水缸 + 散装农药桶
const vat=cy(.85,.78,1.25,lam(0x2d5e8a),3.5,.7,2.1,shed,16);
const vatWater=cy(.76,.72,.9,bas(0xcbe67a,{transparent:true,opacity:.8}),3.5,.68,2.1,shed,16);
const barrelColors=[0xd97706,0x0284c7,0x65a30d];
barrelColors.forEach((c,i)=>{
  cy(.32,.32,.85,lam(c),4.7+i*.68,.55,1.3+(i%2)*.55,shed,12);
});
const mixGlow=glow(0xe8f5a8,5.5,0);mixGlow.position.set(3.5,1.8,2.1);shed.add(mixGlow);
scene.add(shed);

/* ---------- 传统基建 2：村口农资店（东侧，替代自动配药站） ---------- */
const shop=new T.Group();shop.position.copy(P.shop);
bx(7.2,.3,5.2,lam(0x332d3b),0,.15,0,shop);
bx(6.4,3.4,4.2,lam(0x3f374f),0,1.95,0,shop);
bx(6.8,.55,4.6,lam(0x8c5638),0,3.85,0,shop);
// 农资店门头招牌
const signC=mkCanvas(256,64),sg=signC.getContext('2d');
sg.fillStyle='#7c2d12';sg.fillRect(0,0,256,64);
sg.strokeStyle='#f0c581';sg.lineWidth=4;sg.strokeRect(4,4,248,56);
sg.fillStyle='#fef3c7';sg.font='700 30px "Microsoft YaHei",sans-serif';sg.textAlign='center';sg.textBaseline='middle';sg.fillText('农资经销部',128,34);
const signM=new T.Mesh(new T.PlaneGeometry(4.6,1.1),bas(0xffffff,{map:new T.CanvasTexture(signC)}));
signM.position.set(-3.26,3.1,0);signM.rotation.y=-Math.PI/2;shop.add(signM);
const shopGlow=glow(0xf0c581,8,.35);shopGlow.position.set(-3.8,2.4,0);shop.add(shopGlow);
scene.add(shop);

/* ---------- 农户 / 农技员人物模型（含可切换背负式喷雾器） ---------- */
const farmer=new T.Group();
// 躯干与头部
const torso=bx(.68,.95,.42,lam(0x3b6ea5),0,1.45,0,farmer);
const head=new T.Mesh(new T.SphereGeometry(.28,12,12),lam(0xf0c7a4));head.position.set(0,2.22,0);farmer.add(head);
// 草帽
const hatBrim=cy(.62,.68,.06,lam(0xd9a84e),0,2.44,0,farmer,16);
const hatTop=cy(.24,.34,.22,lam(0xc89238),0,2.56,0,farmer,14);
// 双腿（可摆动）
const legL=bx(.22,.82,.24,lam(0x283344),-.18,.48,0,farmer);
const legR=bx(.22,.82,.24,lam(0x283344),.18,.48,0,farmer);
// 右臂（拿记录本或喷杆）
const armR=new T.Group();armR.position.set(.44,1.72,0);
bx(.18,.68,.18,lam(0x3b6ea5),0,-.28,.12,armR);
farmer.add(armR);
const armL=bx(.18,.66,.18,lam(0x3b6ea5),-.44,1.42,0,farmer);

// 巡检道具：纸质记录本
const clipBoard=bx(.34,.04,.44,bas(0xf3ead8),.04,-.52,.36,armR);
clipBoard.rotation.x=-.45;

// 背负式手动喷雾器（第 07 环节显示）
const backpack=new T.Group();
// 塑料药箱壳体
bx(.64,.88,.36,lam(0xeab308,{transparent:true,opacity:.85}),0,1.5,-.38,backpack);
// 药箱液位柱
const tankFluid=bx(.52,.72,.26,bas(0xd9f99d,{transparent:true,opacity:.9}),0,1.46,-.38,backpack);
// 顶盖与加压杆
cy(.12,.12,.14,lam(0xbe123c),0,1.98,-.38,backpack,12);
cy(.04,.04,.6,lam(0x94a3b8),-.42,1.52,-.2,backpack,8);
// 长金属喷杆 + 喷头（固定在人物前侧）
const wandGroup=new T.Group();wandGroup.position.set(.46,1.28,.18);
const wandRod=cy(.035,.045,2.2,lam(0xdbeafe),0,-.15,1.05,wandGroup,8);
wandRod.rotation.x=Math.PI/2+.18;
const nozzle=cy(.1,.06,.16,lam(0xf472b6),0,-.36,2.12,wandGroup,10);
nozzle.rotation.x=Math.PI/2;
backpack.add(wandGroup);
backpack.visible=false;
farmer.add(backpack);

// 人工巡检脚下狭窄视野光圈
const visionRing=new T.Mesh(new T.RingGeometry(2.2,2.55,32),bas(0xf0c581,{transparent:true,opacity:.65,side:T.DoubleSide,depthWrite:false}));
visionRing.rotation.x=-Math.PI/2;visionRing.position.y=.12;visionRing.visible=false;farmer.add(visionRing);

// 人物脚下阴影
const shF=new T.Mesh(new T.CircleGeometry(1.1,16),bas(0x000000,{transparent:true,opacity:.38,depthWrite:false}));
shF.rotation.x=-Math.PI/2;shF.position.y=.08;scene.add(shF);

farmer.position.copy(P.mixSpot);
scene.add(farmer);

/* ---------- 药雾粒子系统（背负式粗放喷洒 + 随风漂移） ---------- */
const SN=420;
const spPos=new Float32Array(SN*3),spVel=new Float32Array(SN*3),spLife=new Float32Array(SN);
const spGeo=new T.BufferGeometry();spGeo.setAttribute('position',new T.BufferAttribute(spPos,3));
const spMat=new T.PointsMaterial({map:glowTex,color:0xeef7a0,size:2.4,transparent:true,opacity:.78,depthWrite:false,blending:T.AdditiveBlending});
const sprayPts=new T.Points(spGeo,spMat);sprayPts.frustumCulled=false;scene.add(sprayPts);
let spCursor=0;
function emitManualSpray(origin,n,windX){
  for(let k=0;k<n;k++){
    const i=spCursor=(spCursor+1)%SN;
    spPos[i*3]=origin.x+(rnd()-.5)*.45;
    spPos[i*3+1]=origin.y+(rnd()-.5)*.25;
    spPos[i*3+2]=origin.z+(rnd()-.5)*.45;
    // 大范围雾化 + 明显随风向 +X/+Z 漂移
    spVel[i*3]=(rnd()-.5)*1.8+windX*.65;
    spVel[i*3+1]=-.45-rnd()*.55;
    spVel[i*3+2]=(rnd()-.5)*1.8+windX*.25;
    spLife[i]=1;
  }
}
function stepSpray(dt){
  for(let i=0;i<SN;i++){
    if(spLife[i]<=0){spPos[i*3+1]=-50;continue;}
    spLife[i]-=dt*.82;
    spPos[i*3]+=spVel[i*3]*dt;
    spPos[i*3+1]=Math.max(.12,spPos[i*3+1]+spVel[i*3+1]*dt);
    spPos[i*3+2]+=spVel[i*3+2]*dt;
  }
  spGeo.attributes.position.needsUpdate=true;
}

/* ---------- 24 区块叠加层：视野盲区 / 抽检高亮 / 病害热力 / 漫灌湿润层 ---------- */
const tiles=[];
const blindGeo=new T.PlaneGeometry(ZS-.22,ZS-.22);
const boxGeo=new T.EdgesGeometry(new T.BoxGeometry(ZS-.35,1.15,ZS-.35));
for(let z=0;z<NZ;z++){
  const x=zx(z),zp=zz(z);
  const heatM=new T.Mesh(blindGeo,bas(0xffffff,{transparent:true,opacity:0,depthWrite:false}));
  heatM.rotation.x=-Math.PI/2;heatM.position.set(x,.11,zp);scene.add(heatM);

  const blindM=new T.Mesh(blindGeo,bas(COL.blind,{transparent:true,opacity:0,depthWrite:false}));
  blindM.rotation.x=-Math.PI/2;blindM.position.set(x,.13,zp);scene.add(blindM);

  const wetM=new T.Mesh(blindGeo,bas(0xd9f99d,{transparent:true,opacity:0,depthWrite:false}));
  wetM.rotation.x=-Math.PI/2;wetM.position.set(x,.14,zp);scene.add(wetM);

  const border=new T.LineSegments(boxGeo,new T.LineBasicMaterial({color:0xf472b6,transparent:true,opacity:.9}));
  border.position.set(x,.62,zp);border.visible=false;scene.add(border);

  tiles.push({heatM,blindM,wetM,border});
}

// 飘浮微尘
const DN=120,dustPos=new Float32Array(DN*3);
for(let i=0;i<DN;i++){dustPos[i*3]=(rnd()-.5)*70;dustPos[i*3+1]=1+rnd()*10;dustPos[i*3+2]=(rnd()-.5)*55;}
const dustG=new T.BufferGeometry();dustG.setAttribute('position',new T.BufferAttribute(dustPos,3));
scene.add(new T.Points(dustG,new T.PointsMaterial({color:0xf0c581,size:.18,transparent:true,opacity:.32})));

/* ---------- 人工步行轨迹曲线 ---------- */
// 第 03 环节：只沿田埂边缘步行抽检 8 块（北侧 A1-D1 + 西侧 A2-A4 + B4）
const patrolPts=[
  V3(-15.5,0,-10.5),
  V3(zx(0),0,-10.2),V3(zx(1),0,-10.2),V3(zx(2),0,-10.2),V3(zx(3),0,-10.2),
  V3(zx(0),0,-10.2),V3(-15.6,0,zz(6)),V3(-15.6,0,zz(12)),V3(-15.6,0,zz(18)),V3(zx(19),0,10.2)
];
const patrolCurve=new T.CatmullRomCurve3(patrolPts);

// 第 07 环节：背负式喷雾器蛇形走遍全部 24 块田（无差别全覆盖漫灌）
const fullSprayOrder=[];
for(let r=0;r<ROWS;r++){
  for(let c=0;c<COLS;c++){
    const col=r%2===0?c:(COLS-1-c);
    fullSprayOrder.push(r*COLS+col);
  }
}
const fullSprayPts=[P.mixSpot.clone(),V3(-13.5,0,-10.8)];
fullSprayOrder.forEach(z=>fullSprayPts.push(V3(zx(z),0,zz(z))));
fullSprayPts.push(V3(-13.5,0,10.8),P.mixSpot.clone());
const fullSprayCurve=new T.CatmullRomCurve3(fullSprayPts);
const SPRAY_DONE_AT=new Array(NZ).fill(1);
fullSprayOrder.forEach((z,idx)=>{SPRAY_DONE_AT[z]=(idx+1)/NZ;});

/* ============================================================
   Part 2  状态与 8 环节定义（与新版严格逐一对应）
   ============================================================ */
const S={
  sunF:.14,wind:2.5,rain:0,
  farmerPos:P.mixSpot.clone(),farmerYaw:0,farmerWalk:0,
  showBackpack:false,showVision:false,sprayOn:false,tankLoad:1,
  checkedCount:0,blindAlpha:0,
  spreadMix:0,     // 0: 初始 LB → 1: 扩散 LS
  relapseMix:0,    // 0: 喷后暂时缓解 → 1: 复发 LR
  showMisjudge:0,  // 肉眼误判/漏检框
  sprayProgress:0, // 0..1 遍历全部 24 块
  mixGlow:0,shopGlow:.3,
  timeJump:0,jumpTitle:'+48 小时',jumpSub:'问诊与买药延误期间，田间病害持续向外扩散'
};

const SHOT={tx:0,ty:1,tz:0,th:.35,ph:1,r:62};
const shot=(tx,ty,tz,th,ph,r)=>{SHOT.tx=tx;SHOT.ty=ty;SHOT.tz=tz;SHOT.th=th;SHOT.ph=ph;SHOT.r=r;};
const SUNF=[.12,.18,.28,.45,.55,.65,.36,.22];

function baseline(i){
  S.sunF=i<0?.14:SUNF[i];
  S.wind=i===1||i===6?6.8:2.2;
  S.rain=i===1?1.8:0;
  S.farmerPos.copy(P.mixSpot);S.farmerYaw=0;S.farmerWalk=0;
  S.showBackpack=false;S.showVision=false;S.sprayOn=false;S.tankLoad=1;
  S.checkedCount=i>=3?CHECKED.length:0;
  S.blindAlpha=i>=3&&i<=5?1:0;
  S.spreadMix=i>=4&&i<=6?1:0;
  S.relapseMix=0;
  S.showMisjudge=i>=4&&i<=5?1:0;
  S.sprayProgress=i>=7?1:0;
  S.mixGlow=0;S.shopGlow=.3;
  S.timeJump=0;
  shot(0,1,0,.35,1,62);
}

const STAGES=[
  {
    no:1,name:'纸质台账与口头记录',owner:'ext',dur:7,ep:'无电子档案',
    visT:'手写记录',
    desc:'传统模式下缺少田块数字化建档与经纬度坐标，作物轮作、历史发病位置和用药记录全靠农户口头记忆或散乱纸本。',
    inp:'农户口头记忆、纸质笔记本',out:'零散记录（易遗失、无法关联气象）',
    tech:['无电子档案','无坐标定位','历史不可查'],
    points:[
      '对比新版【01 田块与种植季】：新版已将田块、作物与真实经纬度入库管理。',
      '旧版缺少历史病害档案，每次发现异常都只能从零凭记忆判断。',
      '无法按田块位置对接逐小时气象预报与病害风险预警。'
    ],
    update(t){
      S.farmerPos.set(-4.2,0,-13.3);S.farmerYaw=0;
      shot(-6,2.2,-14,.42+.02*t,1.06,28);
    },
    events:[
      {at:.6,cls:'warn',txt:()=>'翻查纸质台账：缺少往年病害位置与用药剂量记录'},
      {at:3.5,cls:'info',txt:()=>'无经纬度建档，无法获取田块级气象预警'}
    ]
  },
  {
    no:2,name:'肉眼看天凭经验下地',owner:'iface',dur:8,ep:'无气象阈值',
    visT:'经验看天',
    desc:'没有气象 API 与风速、降雨量化安全阈值，仅靠抬头看天和体感决定是否巡田或打药，极易撞上阵风或突发降雨。',
    inp:'肉眼观察云层、体感风力',out:'主观决定出行（高风险窗口无拦截）',
    tech:['无风速监测','无降雨阈值','无风险评分'],
    points:[
      '对比新版【02 拍摄条件评估】：新版按真实位置拉取 Open-Meteo 逐小时预报并量化拦截禁飞天气。',
      '旧版无法量化病害温湿高发风险，常错过最佳早期巡检窗口。',
      '忽视阵风与降雨条件，为后续喷药漂移、药液冲刷埋下隐患。'
    ],
    update(t){
      S.wind=4.5+3.2*Math.sin(t*.9);
      S.rain=smooth(1.5,3.5,t)*2.2*(1-smooth(6.2,7.8,t));
      S.farmerPos.set(-6,0,-11.2);S.farmerYaw=.2;
      shot(-8,4.5,-8,.52+.05*Math.sin(t*.4),1.15,44);
    },
    events:[
      {at:.8,cls:'warn',txt:()=>'抬头看天：多云伴阵风（约 6.8 m/s），无量化预警仍安排下地'},
      {at:4.2,cls:'err',txt:()=>'缺乏温湿病害风险评估，未能提前拦截高发期'}
    ]
  },
  {
    no:3,name:'人工沿田埂抽样巡检',owner:'iface',dur:12,ep:'覆盖率仅 33%',
    visT:'田埂抽检',
    desc:'农户只能沿田埂外围步行查看少量边缘植株，耗时耗力；田块中腹区域难以深入，形成大面积视野盲区。',
    inp:'人工步行、肉眼观察边缘叶片',out:'仅 8/24 块边缘印象（16 块盲区）',
    tech:['覆盖率 33%','人工耗时高','腹地视野盲区'],
    points:[
      '对比新版【03 巡田拍摄】：新版无人机高空航线 100% 覆盖全部 24 块田。',
      '旧版人工只走了北侧和西侧田埂 8 块田，位于田块腹地的 D2（3 级重病区）完全未被发现。',
      '大片灰色区域为人工巡田盲区，早期隐蔽病斑极易漏查。'
    ],
    update(t){
      const p=seg(t,.6,11.2);
      patrolCurve.getPointAt(p,S.farmerPos);
      const next=patrolCurve.getPointAt(Math.min(1,p+.01));
      S.farmerYaw=Math.atan2(next.x-S.farmerPos.x,next.z-S.farmerPos.z);
      S.farmerWalk=p>0&&p<1?1:0;
      S.showVision=true;
      S.checkedCount=Math.min(CHECKED.length,Math.floor(p*CHECKED.length)+1);
      S.blindAlpha=smooth(.4,2.0,t);
      shot(S.farmerPos.x*.5,2.2,S.farmerPos.z*.5,.55+.15*Math.sin(t*.25),1.02,38);
    },
    events:[
      {at:.8,cls:'info',txt:()=>'开始沿田埂人工抽检（仅可观察外围地块）'},
      {at:5.5,cls:'warn',txt:()=>'田块中腹作物茂密难以进入，16 块田处于视野盲区'},
      {at:10.0,cls:'err',txt:()=>'漏检告警：腹地 D2（3 级重病区）未被巡查到'}
    ]
  },
  {
    no:4,name:'微信问诊与线下送样',owner:'alert',dur:11,ep:'延误 48 小时',
    visT:'滞后扩散',
    desc:'拍几张模糊照片发群里等回复，或拔几株病叶送去镇上农资店询问。沟通与奔波拖延 2–3 天，田间病害趁机大面积蔓延！',
    inp:'零散手机照、实体病叶样本',out:'延误 48–72 小时、病害扩散至 18 块',
    tech:['无自动回传','滞后 48 小时','病害迅速扩散'],
    points:[
      '对比新版【04 返航自动回传】：新版巡拍返航后自动校验入库并进入推理队列。',
      '旧版缺乏统一归档与实时流转，仅问诊与买药就耽误 48 小时以上。',
      '注意观察 3D 农田：延误期间病害已从最初 9 块迅速蔓延到 18 块！'
    ],
    update(t){
      S.blindAlpha=.65;
      S.timeJump=t>=1.2&&t<4.6?1:0;
      S.jumpTitle='+48 小时';
      S.jumpSub='微信问诊与线下送样延误，病害从 9 块蔓延至 18 块';
      S.spreadMix=smooth(1.5,8.5,t);
      // 人物往返农资店
      const go=seg(t,1.2,5.5),back=seg(t,6.2,10.2);
      if(t<5.8){
        S.farmerPos.lerpVectors(V3(-6,0,-11.2),V3(17.5,0,-3.5),ease(go));
        S.farmerYaw=Math.PI/2;S.farmerWalk=go>0&&go<1?1:0;
      }else{
        S.farmerPos.lerpVectors(V3(17.5,0,-3.5),V3(-6,0,-11.2),ease(back));
        S.farmerYaw=-Math.PI/2;S.farmerWalk=back>0&&back<1?1:0;
      }
      S.shopGlow=.35+.65*smooth(4.5,6.8,t)*(1-smooth(8.5,10,t));
      shot(2,2.5,-2,.32+.06*Math.sin(t*.4),.94,54);
    },
    events:[
      {at:.8,cls:'warn',txt:()=>'拍摄零散照片发微信群问诊，等待人工回复…'},
      {at:3.2,cls:'err',txt:()=>'已延误 +48 小时：田间病害由 9 块扩散至 18 块！'},
      {at:7.2,cls:'warn',txt:()=>'携带病叶往返农资店询问，错过最佳早期防治窗口'}
    ]
  },
  {
    no:5,name:'肉眼经验判病',owner:'alert',dur:10,ep:'易误判/漏检',
    visT:'经验估测',
    desc:'没有 YOLOv8 图像分类模型辅助，全靠个人经验肉眼区分病斑。早期相似病害（如褐斑病与稻瘟病）极易混淆，且腹地重病区完全漏判。',
    inp:'局部抽检叶片与主观经验',out:'模糊病名猜测（误判 + 重病漏检）',
    tech:['无 AI 模型','肉眼易混淆','无置信度量化'],
    points:[
      '对比新版【05 病害分析】：新版已接入作物路由 + 三类作物 YOLOv8n-cls 模型，给出候选病害与分数。',
      '旧版仅对边缘抽检的 2 块给出“疑似病害”经验猜测（且易混淆），腹地 3 级重病区 D2 仍无标记。',
      '缺乏量化分级，无法确定哪些区域需要重点施药、哪些健康区域无需打药。'
    ],
    update(t){
      S.spreadMix=1;S.blindAlpha=.85;S.showMisjudge=smooth(.6,2.2,t);
      S.farmerPos.set(-4.5,0,-12.5);S.farmerYaw=.1;
      shot(0,1.6,0,.35-.14*seg(t,0,10),.92,46);
    },
    events:[
      {at:.8,cls:'warn',txt:()=>'凭经验肉眼判病：边缘 C1/D1 病斑特征相似，疑似误判'},
      {at:4.5,cls:'err',txt:()=>'无全田图像分析：腹地 D2 重病区与扩散区处于漏检状态'}
    ]
  },
  {
    no:6,name:'农资店口头开方',owner:'iface',dur:9,ep:'多药混配无留痕',
    visT:'保守开方',
    desc:'因无法确诊具体病种与轻重分区，农资店常采用“杀菌+杀虫广谱多药混配、宁多勿少”的口头处方，无复核机制与电子留痕。',
    inp:'口头症状描述',out:'广谱多药混配口头建议（无记录）',
    tech:['广谱混配','宁多勿少','无电子留痕'],
    points:[
      '对比新版【06 人工复核与通知】：新版需人工核验模型结果后才建立站内通知，全程留痕可追溯。',
      '旧版“看不准就多配几种药、加大浓度”，不仅增加农资成本，还容易造成药害与抗药性。',
      '没有任何处方单归档，后续发生药效不佳或药害也无据可查。'
    ],
    update(t){
      S.spreadMix=1;S.blindAlpha=.45;S.showMisjudge=1;
      S.farmerPos.set(17.5,0,-3.2);S.farmerYaw=Math.PI/2;
      S.shopGlow=.95;
      shot(16,3.2,-3,.85+.04*Math.sin(t*.5),1.08,28);
    },
    events:[
      {at:.8,cls:'warn',txt:()=>'农资店口头开方：建议 3 种广谱药剂混配，全田普喷一遍'},
      {at:4.2,cls:'err',txt:()=>'无复核与电子留痕，缺乏精准用量指导'}
    ]
  },
  {
    no:7,name:'人工兑药与全田漫灌',owner:'alert',dur:22,ep:'浪费率 ~67%',
    visT:'背负式全田普喷',
    desc:'在田边凭手感估量兑水，背上手动喷雾器逐行步行喷洒。因为不知道哪里有病，只能对全部 24 块田（含 15 块健康田）无差别漫灌，且阵风下药雾大量漂移！',
    inp:'手工估量药液、背负式喷雾器',out:'全田 24 块普喷 38.4 L（健康田白喷 67%）',
    tech:['背负式手动喷雾','全田 24/24 盲喷','药雾随风漂移'],
    points:[
      '对比新版【07 配药与喷洒】：新版按 0–3 级病害变量精准喷洒，仅需 12.6 L；旧版全田漫灌高达 38.4 L（超标 3 倍）。',
      '15 块原本健康的农田也被反复喷药，农药浪费率超过 65%，且增加土壤与环境残留。',
      '人工背负作业劳动强度极大，且在阵风下浓密药雾四处飘散，存在人员接触风险。'
    ],
    update(t){
      S.spreadMix=1;S.wind=7.2;S.showBackpack=true;
      if(t<4.5){
        // 阶段 A：农资棚水缸旁手工兑药
        S.farmerPos.set(-2.5,0,-14.0);S.farmerYaw=-.4;S.farmerWalk=0;
        S.mixGlow=smooth(.4,1.6,t)*(1-smooth(3.8,4.5,t));
        S.tankLoad=lerp(.15,1,seg(t,.6,4.0));
        S.sprayOn=false;S.sprayProgress=0;
        shot(-2.5,2.2,-13.5,.52,1.08,22);
      }else{
        // 阶段 B：背负式喷雾器蛇形走遍全部 24 块田全覆盖盲喷
        const fl=seg(t,4.5,20.8);
        fullSprayCurve.getPointAt(fl,S.farmerPos);
        const nx=fullSprayCurve.getPointAt(Math.min(1,fl+.01));
        S.farmerYaw=Math.atan2(nx.x-S.farmerPos.x,nx.z-S.farmerPos.z);
        S.farmerWalk=fl>0&&fl<1?1:0;
        const inField=Math.abs(S.farmerPos.x)<=FW/2+1&&Math.abs(S.farmerPos.z)<=FD/2+1;
        S.sprayOn=fl>.04&&fl<.95&&inField;
        S.sprayProgress=clamp((fl-.05)/.88);
        S.tankLoad=1-.85*S.sprayProgress;
        shot(S.farmerPos.x*.55,2.0,S.farmerPos.z*.55,.58+.18*Math.sin(t*.3),1.0,32);
      }
    },
    events:[
      {at:.6,cls:'warn',txt:()=>'农资棚水缸旁手工估量兑水，配药浓度全凭经验'},
      {at:4.8,cls:'err',txt:()=>'背负式喷雾器下地：对全部 24 块田无差别漫灌喷洒'},
      {at:11.5,cls:'err',txt:()=>'阵风 7.2 m/s 导致药雾明显漂移，健康田同样被重度喷药'},
      {at:19.0,cls:'err',txt:()=>'累计喷洒 38.4 L（新版精准模式仅 12.6 L），浪费约 67%'}
    ]
  },
  {
    no:8,name:'无复检与局部复发',owner:'ext',dur:14,ep:'无闭环易复发',
    visT:'复发反弹',
    desc:'打完药即认为结束，没有 48 小时复检与前后对照数据。由于前期延误、漏检重病区及对症不准，数天后局部病害迅速反弹，只能再次全田盲喷。',
    inp:'无复检计划、无电子档案',out:'局部复发反弹、陷入“盲喷—复发”循环',
    tech:['无 48h 复检','无药效评估','恶性盲喷循环'],
    points:[
      '对比新版【08 归档与复检】：新版全程原图、复核与处理记录可追溯，并支持 48h 复检量化对比。',
      '旧版因漏检重病区且药不对症，72 小时后田块中腹病害再次反弹变红。',
      '没有历史数据沉淀，下一次发病仍会重复“人工抽检→滞后问诊→全田盲喷”的旧循环。'
    ],
    update(t){
      S.sprayProgress=1;
      S.timeJump=t<3.2?1:0;
      S.jumpTitle='+72 小时';
      S.jumpSub='喷药后缺乏复检与追溯，漏检与错药区域病害反弹复发';
      S.relapseMix=smooth(3.0,10.5,t);
      S.farmerPos.set(-6,0,-13.2);S.farmerYaw=0;
      shot(0,2.2,0,.4+.04*t,.96,54);
    },
    events:[
      {at:.6,cls:'warn',txt:()=>'施药结束即止，无电子档案与 48h 复检安排'},
      {at:4.2,cls:'err',txt:()=>'72 小时后观察：D2、C3 等重病区明显复发，陷入盲喷循环'}
    ]
  }
];

/* ============================================================
   Part 3  状态应用到 3D 场景、相机与 3D 标签
   ============================================================ */
let stageIdx=-1,t=0,playing=false,auto=false,speed=1,tAbs=0,fired=[],hudOn=true;
const user={th:0,ph:0,r:0};
const cam={tx:0,ty:1,tz:0,th:.35,ph:1,r:62};
let sunCur=.14,lastCropHash=-1;

function computeCropVals(){
  for(let z=0;z<NZ;z++){
    if(stageIdx===7){
      // 喷后短暂压制 → 72h 局部反弹复发 LR
      const post=LB[z]*.45;
      cropVals[z]=lerp(post,LR[z],S.relapseMix);
    }else{
      cropVals[z]=lerp(LB[z],LS[z],S.spreadMix);
    }
  }
}

function applyState(dt){
  const wnd=clamp(S.wind/3.2,.2,3.4);
  windU.value=wnd;timeU.value=tAbs;

  // 天空与太阳
  sunCur+=(S.sunF-sunCur)*Math.min(1,dt*.9);
  const b=Math.sin(sunCur*Math.PI),dark=clamp(S.rain/3)*.45+(S.wind>6?.12:0);
  sun.position.set(lerp(-95,95,sunCur),10+58*b,-85);
  if(sceneTheme==='light'){
    SKYC.setRGB(.90+.04*b-dark*.10,.88+.04*b-dark*.10,.84+.04*b-dark*.08);
    hemi.intensity=.92+.24*b-dark*.15;sunL.intensity=.85+.42*b;
  }else{
    SKYC.setRGB(.050+.026*b,.046+.024*b,.050+.022*b);
    hemi.intensity=.55+.38*b-dark*.18;sunL.intensity=.52+.55*b;
  }
  scene.background.copy(SKYC);scene.fog.color.copy(SKYC);
  sunL.position.set(sun.position.x*.4,20+sun.position.y*.6,sun.position.z*.4+10);
  sunGlow.material.opacity=.8*(1-dark*.7);
  clouds.forEach((c,i)=>{c.position.x=c.userData.x0+Math.sin(tAbs*.07+i*2)*6+S.wind*.4;});

  // 降雨
  const ro=clamp(S.rain/3.5)*.65;
  rainMat.opacity=ro;rain.visible=ro>.01;
  if(rain.visible)stepRain(dt,S.wind);

  // 农资棚与农资店发光
  mixGlow.material.opacity=S.mixGlow*.75;
  vatWater.scale.y=Math.max(.2,1-S.sprayProgress*.65);
  shopGlow.material.opacity=S.shopGlow*.65;

  // 人物位置、行走摆动与背负式喷雾器
  farmer.position.copy(S.farmerPos);
  farmer.rotation.y=S.farmerYaw;
  const sw=S.farmerWalk?Math.sin(tAbs*9.5):0;
  legL.rotation.x=sw*.48;legR.rotation.x=-sw*.48;
  armL.rotation.x=-sw*.35;
  farmer.position.y=Math.abs(sw)*.08;
  shF.position.set(farmer.position.x,.08,farmer.position.z);

  backpack.visible=S.showBackpack;
  clipBoard.visible=!S.showBackpack;
  visionRing.visible=S.showVision;
  if(S.showBackpack){
    tankFluid.scale.y=Math.max(.06,S.tankLoad);
    // 喷杆左右轻微扫动
    wandGroup.rotation.y=S.sprayOn?Math.sin(tAbs*6.5)*.38:0;
  }

  // 背负式喷雾器喷出药雾（随风漂移）
  if(S.sprayOn){
    nozzle.getWorldPosition(_v);
    emitManualSpray(_v,Math.max(2,Math.round(210*dt)),S.wind);
  }
  stepSpray(dt);

  // 24 区块叠层（盲区 / 病害热力 / 全田漫灌湿润层 / 误判与漏检框）
  computeCropVals();
  const cropHash=Math.round(S.spreadMix*200)+Math.round(S.relapseMix*200)*1000+stageIdx*100000;
  if(cropHash!==lastCropHash){lastCropHash=cropHash;updateCrops(cropVals);}

  for(let z=0;z<NZ;z++){
    const ti=tiles[z];
    const isChk=IS_CHECKED[z];
    const chkIdx=CHECKED.indexOf(z);
    const checkedNow=isChk&&chkIdx<S.checkedCount;

    // 视野盲区灰罩（未抽检的 16 块）
    ti.blindM.material.opacity=(!isChk&&S.blindAlpha>0)?S.blindAlpha*.34:0;

    // 病害热力显示：第 04 环节扩散、第 05 环节判病、第 08 环节复发清晰呈现
    const val=cropVals[z];
    let heatOp=0;
    if(stageIdx===2&&checkedNow)heatOp=.16;
    else if(stageIdx>=3&&val>0){
      lvRGB(val,_rgb);
      ti.heatM.material.color.setRGB(_rgb[0],_rgb[1],_rgb[2]);
      heatOp=.08+.1*val;
    }else if(stageIdx===2&&checkedNow){
      ti.heatM.material.color.setHex(COL.iface);
    }
    if(stageIdx===2&&checkedNow){ti.heatM.material.color.setHex(COL.iface);}
    ti.heatM.material.opacity=heatOp;

    // 全田漫灌湿润层（第 07 环节走过的每块田，包括健康田，都染上药雾覆盖色）
    const sprayed=S.sprayProgress>=SPRAY_DONE_AT[z];
    if(stageIdx===6&&sprayed){
      // 健康田白喷用粉红警示，病田用黄绿药雾色
      ti.wetM.material.color.setHex(LB[z]===0?0xf472b6:0xd9f99d);
      ti.wetM.material.opacity=LB[z]===0?.24:.18;
    }else{
      ti.wetM.material.opacity=0;
    }

    // 边界框：第 05 环节高亮误判边缘块（琥珀）+ 漏检重病区 D2（粉红闪烁）
    let showBox=false;
    if(S.showMisjudge>.1){
      if(MISJUDGED.includes(z)){
        showBox=true;ti.border.material.color.setHex(COL.iface);
        ti.border.material.opacity=.75*S.showMisjudge;
      }else if(z===HOT){
        showBox=true;ti.border.material.color.setHex(COL.alert);
        ti.border.material.opacity=(.45+.5*Math.abs(Math.sin(tAbs*5)))*S.showMisjudge;
      }
    }else if(stageIdx===7&&S.relapseMix>.35&&LR[z]>=2){
      showBox=true;ti.border.material.color.setHex(COL.alert);
      ti.border.material.opacity=.8*S.relapseMix;
    }
    ti.border.visible=showBox;
  }

  // 飘浮微尘
  const dp=dustG.attributes.position.array;
  for(let i=0;i<DN;i++){
    dp[i*3]+=dt*(.25+S.wind*.18);dp[i*3+1]+=dt*.18;
    if(dp[i*3]>35)dp[i*3]=-35;
    if(dp[i*3+1]>11)dp[i*3+1]=1;
  }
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

/* ---------- 3D 浮动标签 ---------- */
const labelLayer=$('#labels'),LABELS=[];
function addLabel(o){
  const el=document.createElement('div');el.className='tag '+o.owner+(o.strong?' strong':'');
  el.innerHTML=`<span class="tt">${o.text}</span>${o.sub?`<small>${o.sub}</small>`:''}`;
  labelLayer.appendChild(el);o.el=el;o.tt=el.firstChild;o.v=V3();o.shown=false;o.on=false;LABELS.push(o);return o;
}
const above=(obj,dy)=>{const v=V3();return()=>v.set(obj.position.x,obj.position.y+dy,obj.position.z);};
addLabel({text:'农资简易棚',sub:'手写台账 · 手工兑药',owner:'iface',stages:[0,1,6],pos:V3(-6,5.2,-16.5)});
addLabel({text:'村口农资店',sub:'口头开方 · 广谱混配',owner:'iface',stages:[3,5],pos:V3(22,5.6,-3)});
const farmerLbl=addLabel({text:'人工沿田埂抽检',sub:'覆盖率仅 33%',owner:'iface',stages:[2,3,6],pos:above(farmer,3.3),show:()=>stageIdx===2||stageIdx===3||stageIdx===6});
addLabel({text:'D2 重病区（视野盲区漏检）',sub:'3 级重度病害未被发现',owner:'alert',stages:[2,4,7],pos:V3(zx(HOT),2.6,zz(HOT)),show:()=>stageIdx===2||stageIdx===4||(stageIdx===7&&S.relapseMix>.35)});
addLabel({text:'经验误判区（C1/D1）',sub:'肉眼难以区分早期病斑',owner:'iface',stages:[4],pos:V3(zx(2),2.4,zz(2)),show:()=>stageIdx===4&&S.showMisjudge>.3});
addLabel({text:'健康田被无差别盲喷',sub:'15/24 块健康田白喷浪费',owner:'alert',stages:[6],pos:V3(zx(0),2.4,zz(0)),show:()=>stageIdx===6&&S.sprayProgress>.12});

function updateLabels(){
  const Wd=innerWidth,Hd=innerHeight;
  if(stageIdx===6){
    farmerLbl.tt.textContent=S.sprayOn?'背负式喷雾器 · 全田盲喷':'农资棚手工估量兑药';
    farmerLbl.el.querySelector('small').textContent=S.sprayOn?'药雾随风漂移 · 用量超标 3×':'凭经验兑水无配比';
  }else if(stageIdx===3){
    farmerLbl.tt.textContent='携带病叶往返农资店';
    farmerLbl.el.querySelector('small').textContent='沟通与奔波延误 48h';
  }else{
    farmerLbl.tt.textContent='人工沿田埂抽检';
    farmerLbl.el.querySelector('small').textContent='仅检查外围 8/24 块（33%）';
  }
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
   Part 4  HUD、量化指标、日志、时间轴与交互控制
   ============================================================ */
const logBox=$('#log'),clockEl=$('#clockv'),toastEl=$('#toast');
let toastT=0;
function toast(msg,cls,ms){
  toastEl.textContent=msg;toastEl.className='show '+(cls||'');
  clearTimeout(toastT);toastT=setTimeout(()=>{toastEl.className='';},ms||3000);
}

// 模拟时钟（体现旧版跨越多天的滞后特性）
const DAY_START=[
  [1,7,30],[1,8,10],[1,9,0],[1,11,0],[3,10,0],[3,14,30],[4,7,20],[7,9,0]
];
function simStr(){
  if(stageIdx<0)return '第1天 07:30';
  const [d,h,m]=DAY_START[stageIdx];
  let extraMin=Math.floor((t/STAGES[stageIdx].dur)*60);
  if(stageIdx===3)extraMin=Math.floor((t/STAGES[stageIdx].dur)*48*60); // 第 04 环节跨度 48 小时
  const totalMin=h*60+m+extraMin;
  const day=d+Math.floor(totalMin/1440);
  const hh=Math.floor((totalMin%1440)/60);
  const mm=totalMin%60;
  return `第${day}天 ${pad2(hh)}:${pad2(mm)}`;
}
function log(txt,cls){
  const el=document.createElement('div');el.className='ln '+(cls||'info');
  el.innerHTML=`<time>${simStr()}</time><span>${txt}</span>`;
  logBox.appendChild(el);
  while(logBox.children.length>50)logBox.removeChild(logBox.firstChild);
  logBox.scrollTop=logBox.scrollHeight;
}

// 左侧同源量化指标实时更新
const mCov=$('#m-cov'),mLag=$('#m-lag'),mDose=$('#m-dose'),mTrace=$('#m-trace');
function updateMetrics(){
  if(stageIdx<2)mCov.textContent='待下地抽检';
  else mCov.textContent=`${Math.round(S.checkedCount/NZ*100)}% (${S.checkedCount}/${NZ} 块)`;

  if(stageIdx<3)mLag.textContent='第 1 天';
  else if(stageIdx===3)mLag.textContent=`延误 +${Math.round(S.spreadMix*48)} 小时`;
  else if(stageIdx<6)mLag.textContent='已延误 48–72 小时';
  else if(stageIdx===6)mLag.textContent='第 4 天才施药';
  else mLag.textContent='第 7 天局部复发';

  if(stageIdx<6)mDose.textContent='尚未施药';
  else{
    const used=(S.sprayProgress*LEGACY_TOTAL_DOSE).toFixed(1);
    const doneZones=Math.round(S.sprayProgress*NZ);
    mDose.textContent=`${doneZones}/24 块 · ${used} L（新版 12.6 L）`;
  }

  mTrace.textContent=stageIdx===7?'无复检 · 局部反弹':'无电子档案 / 不可追溯';
}

function renderStageCard(){
  const s=STAGES[stageIdx];
  $('#sNo').textContent=pad2(s.no);
  $('#sNo').style.setProperty('--c',CSS[s.owner]);
  const b=$('#sBadge');b.className='badge '+s.owner;b.textContent=OWNER[s.owner];
  $('#sName').textContent=s.name;
  $('#sDesc').textContent=s.desc;
  $('#sIn').textContent=s.inp;
  $('#sOut').textContent=s.out;
  $('#sTech').innerHTML=s.tech.map(x=>`<span>${x}</span>`).join('');
  $('#json').innerHTML=s.points.map(p=>`<p>${p}</p>`).join('');
}

/* ---------- 底部时间线与控制 ---------- */
const chips=[];
STAGES.forEach((s,i)=>{
  const b=document.createElement('button');b.className='chip '+s.owner;
  b.innerHTML=`<span class="n">${pad2(s.no)}</span><span class="t">${s.name}</span><span class="o">${OWNER[s.owner]}</span><span class="bar"></span>`;
  b.addEventListener('click',()=>{goStage(i);playing=true;syncPlay();});
  $('#timeline').appendChild(b);chips.push({b,bar:b.lastChild,on:false,done:false,w:-1});
});
$('#timeline').insertAdjacentHTML('beforeend','<div class="loop"><b>↻</b><span>循环</span></div>');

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
  stageIdx=((i%8)+8)%8;t=0;fired=[];user.th=user.ph=user.r=0;
  renderStageCard();updateChips();
}
function syncPlay(){
  const b=$('#bPlay');b.textContent=!auto?'自动演示':(playing?'暂停':'继续');
  b.classList.toggle('paused',auto&&!playing);
}
function startDemo(isAuto){
  $('#intro').classList.add('gone');auto=isAuto;playing=true;
  log('传统植保模式（旧版对比）已就绪：同源 24 块农田，展示人工抽检与背负式盲喷痛点','warn');
  goStage(0);syncPlay();
}
function togglePlay(){if(stageIdx<0){startDemo(true);return;}if(!auto){auto=true;playing=true;}else playing=!playing;syncPlay();}
function step(d){if(stageIdx<0){startDemo(false);return;}goStage(stageIdx+d);playing=true;syncPlay();}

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
  else if(e.key==='ArrowRight')step(1);
  else if(e.key==='ArrowLeft')step(-1);
  else if(e.key==='h'||e.key==='H')toggleHud();
  else if(e.key==='f'||e.key==='F'){if(document.fullscreenElement)document.exitFullscreen();else if(document.documentElement.requestFullscreen)document.documentElement.requestFullscreen();}
});

// 鼠标拖拽旋转、滚轮缩放
const glc=$('#gl');let drag=null;
glc.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY};try{glc.setPointerCapture(e.pointerId);}catch(_){}});
glc.addEventListener('pointermove',e=>{if(!drag)return;user.th-=(e.clientX-drag.x)*.006;user.ph=clamp(user.ph-(e.clientY-drag.y)*.005,-1.2,1.2);drag.x=e.clientX;drag.y=e.clientY;});
const endDrag=()=>{drag=null;};glc.addEventListener('pointerup',endDrag);glc.addEventListener('pointercancel',endDrag);
glc.addEventListener('wheel',e=>{e.preventDefault();user.r=clamp(user.r+e.deltaY*.03,-30,50);},{passive:false});

function resize(){const w=innerWidth,h=innerHeight;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();}
addEventListener('resize',resize);resize();

/* ---------- 主循环 ---------- */
function stepTime(dt){
  if(!playing||stageIdx<0)return;
  t+=dt*speed;const dur=STAGES[stageIdx].dur;
  if(t>=dur){
    t=dur;
    if(auto){
      if(stageIdx===7){toast('传统模式演示结束，可点击右上角「切换新版 ⇄」对比农田卫士方案','err',3600);goStage(0);}
      else goStage(stageIdx+1);
    }
  }
}

let lastTs=0,lastClock='',lastJump=-1;
const tjEl=$('#timejump');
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
      if(!fired[k]&&t>=ev[k].at){fired[k]=true;log(ev[k].txt(),ev[k].cls);}
    }
  }
  applyState(dt);
  updateCamera(dt);
  renderer.render(scene,camera);
  updateLabels();
  if(hudOn){
    const cs=simStr();if(cs!==lastClock){lastClock=cs;clockEl.textContent=cs;}
    updateChips();
    updateMetrics();
  }
  if(S.timeJump!==lastJump){
    lastJump=S.timeJump;
    if(S.timeJump)tjEl.innerHTML=`${S.jumpTitle}<small>${S.jumpSub}</small>`;
    tjEl.classList.toggle('show',!!S.timeJump);
  }
}

startDemo(!matchMedia('(prefers-reduced-motion: reduce)').matches);
requestAnimationFrame(frame);
}

document.addEventListener('DOMContentLoaded',()=>{try{boot();}catch(error){console.error(error);document.getElementById('fail').style.display='flex';}});
