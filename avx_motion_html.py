"""
avx_motion_html.py - turns a STORYBOARD (JSON) plus the voice timings into ONE html page whose whole animation is a pure
function of time:  seek(t).  Chrome screenshots it frame by frame (deterministic, no timers, no dropped frames).

v6.1 "full screen" layout: every scene is a flowing column (title, chips, a window that GROWS to fill the free height, fact cards), so the
screen is never half empty. Plus: floating decorations, wipe transitions between scenes, a mock cursor that types/clicks inside the
windows, continuous bobbing of stickers and badges, a progress line and word-synced caption pills.

Canvas: 360 x 640 CSS px (rendered at 2x = 720x1280).
"""
import html
import json
import re

THEMES = {
    "paper": dict(bg="#e8e5de", ink="#111111", muted="#6d695f", card="#ffffff", line="#111111", accent="#e5341d", accent2="#2f64f0", ok="#1f9d55", warn="#ffd23f", grain=".07"),
    "dark": dict(bg="#101216", ink="#f4f4f2", muted="#9b9b95", card="#1b1e25", line="#f4f4f2", accent="#ff5a44", accent2="#5b8cff", ok="#3ddc84", warn="#ffd23f", grain=".05"),
    "mint": dict(bg="#d9f3e8", ink="#0b3a30", muted="#4c7a6d", card="#ffffff", line="#0b3a30", accent="#0e8c6e", accent2="#2f64f0", ok="#0e8c6e", warn="#ffd23f", grain=".05"),
    "sunset": dict(bg="#ffe2d2", ink="#35102c", muted="#8a5a75", card="#fffaf6", line="#35102c", accent="#d6336c", accent2="#6b3fd1", ok="#1f9d55", warn="#ffd23f", grain=".05"),
}

CSS = """
@font-face{font-family:'AVInter';src:url('fonts/Inter-ExtraBold.otf');font-weight:800}
@font-face{font-family:'AVPoppins';src:url('fonts/Poppins-Bold.ttf');font-weight:700}
@font-face{font-family:'AVLora';src:url('fonts/Lora-Variable.ttf');font-weight:400 700}
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:360px;height:640px;overflow:hidden;background:var(--bg)}
body{position:relative;font-family:'AVInter','Noto Sans Devanagari','Noto Sans Bengali',Inter,'Segoe UI',sans-serif;font-weight:800;color:var(--ink)}
#bg{position:absolute;inset:0;background:var(--bg)}
#grain{position:absolute;inset:0;opacity:var(--grain);mix-blend-mode:multiply;pointer-events:none;z-index:50}
#prog{position:absolute;left:0;top:0;height:3px;width:0;background:var(--accent);z-index:45}
#wipe{position:absolute;top:0;bottom:0;left:0;width:100%;background:var(--accent);z-index:40;transform:translateX(-101%);pointer-events:none}
.scene{position:absolute;inset:0;display:none}
.mono{font-family:'DejaVu Sans Mono','Noto Sans Mono',ui-monospace,monospace;font-weight:700}
.label{position:absolute;top:13px;left:0;right:0;text-align:center;font-size:7.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);z-index:6}
.decor{position:absolute;pointer-events:none;z-index:1;opacity:.2}
.decor.ring{width:46px;height:46px;border:3px solid var(--accent);border-radius:50%}
.decor.ring2{width:30px;height:30px;border:3px solid var(--accent2);border-radius:50%}
.decor.plus{font-size:34px;line-height:1;color:var(--accent2);font-weight:900}
.decor.dots{width:42px;height:28px;background-image:radial-gradient(var(--ink) 2.4px,transparent 2.6px);background-size:11px 11px}
.decor.sq{width:20px;height:20px;border:3px solid var(--warn);transform:rotate(18deg)}
.decor.tri{width:0;height:0;border-left:13px solid transparent;border-right:13px solid transparent;border-bottom:22px solid var(--ok)}
.col{position:absolute;left:18px;right:18px;top:44px;display:flex;flex-direction:column;gap:11px;z-index:3}
.title{text-align:center;line-height:1.02;text-transform:uppercase;letter-spacing:-.01em}
.title .ln{display:block;overflow:hidden}
.title .acc{font-family:'AVLora',Georgia,serif;font-style:italic;font-weight:600;text-transform:none;color:var(--accent);letter-spacing:0}
.sub{font-size:8.2px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.head{display:flex;gap:10px;align-items:flex-start}
.badge{flex:none;width:32px;height:32px;border-radius:50%;background:var(--accent);color:#fff;border:2px solid var(--line);box-shadow:2px 2px 0 var(--line);display:flex;align-items:center;justify-content:center;font-size:16px}
.chips{display:flex;gap:6px;flex-wrap:wrap}
.chips.mid{justify-content:center}
.chipx{border:2px solid var(--line);border-radius:12px;padding:3px 10px;font-size:9px;background:var(--card);box-shadow:2px 2px 0 var(--line);letter-spacing:.02em}
.chipx:nth-child(3n+1){background:var(--accent2);color:#fff}
.chipx:nth-child(3n+2){background:var(--warn);color:#111}
.chipx:nth-child(3n){background:var(--card)}
.winwrap{position:relative;display:flex;flex-direction:column;flex:1;min-height:150px}
.win{position:relative;flex:1;display:flex;flex-direction:column;background:var(--card);border:2px solid var(--line);border-radius:10px;box-shadow:4px 4px 0 var(--line);overflow:hidden}
.bar{flex:none;height:24px;border-bottom:2px solid var(--line);display:flex;align-items:center;gap:4px;padding:0 8px;background:var(--bg)}
.dot{width:6px;height:6px;border-radius:50%;background:var(--line);opacity:.85}
.url{flex:1;margin:0 4px;height:13px;border:1.5px solid var(--line);border-radius:7px;background:var(--card);font-size:6.4px;line-height:11px;padding:0 6px;overflow:hidden;white-space:nowrap;color:var(--muted)}
.tag{font-size:6.2px;letter-spacing:.08em;padding:1px 7px;border:1.5px solid var(--line);border-radius:7px;background:var(--accent2);color:#fff;white-space:nowrap}
.body{flex:1;padding:12px 13px;display:flex;flex-direction:column;justify-content:space-evenly;gap:10px}
.r{display:block;flex:none}
.r-input .lab{font-size:7.4px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin-bottom:4px}
.r-input .row{display:flex;gap:7px;align-items:center}
.field{flex:1;height:30px;border:2px solid var(--line);border-radius:7px;background:var(--card);font-size:10.5px;line-height:26px;padding:0 8px;white-space:nowrap;overflow:hidden}
.field i{display:inline-block;width:1px;height:12px;background:var(--ink);margin-left:1px;vertical-align:middle}
.btn{height:30px;padding:0 11px;border:2px solid var(--line);border-radius:7px;background:var(--accent);color:#fff;font-size:9px;line-height:26px;white-space:nowrap}
.btn.big{height:40px;line-height:36px;font-size:16px;padding:0 24px;border-radius:10px;box-shadow:3px 3px 0 var(--line)}
.r-status{display:flex;align-items:center;gap:8px}
.chip{border:2px solid var(--line);border-radius:7px;padding:4px 9px;font-size:9px;background:var(--ok);color:#fff;white-space:nowrap}
.chip.bad{background:var(--accent)}
.prog{flex:1;height:12px;border:2px solid var(--line);border-radius:6px;background:var(--card);overflow:hidden}
.prog b{display:block;height:100%;width:0;background:var(--accent2)}
.r-code{background:#14161b;color:#d8f5c8;border-radius:7px;padding:10px 11px;font-size:9.6px;line-height:1.6;white-space:pre;overflow:hidden;font-weight:700}
.r-code .c{color:#7a8aa0}
.r-banner{background:var(--accent);color:#fff;border:2px solid var(--line);border-radius:7px;padding:9px 10px;text-align:center;font-size:12px;letter-spacing:.02em;text-transform:uppercase}
.r-banner.warn{background:var(--warn);color:#111}
.r-list{display:flex;flex-direction:column;gap:9px}
.r-list .it{display:flex;align-items:center;gap:9px;font-size:12px;line-height:1.15}
.r-list .bx{flex:none;width:18px;height:18px;border:2px solid var(--line);border-radius:4px;display:flex;align-items:center;justify-content:center;font-size:11px;background:var(--card);color:#fff}
.r-list .bx.on{background:var(--ok)}
.r-list .bx.off{background:var(--accent)}
.r-cards{display:flex;gap:8px;justify-content:center}
.card{flex:1;min-width:0;border:2px solid var(--line);border-radius:8px;background:var(--bg);text-align:center;padding:9px 3px;font-size:9px}
.card .em{font-size:26px;display:block;margin-bottom:4px;font-weight:400}
.r-icons{display:flex;gap:12px;justify-content:center}
.ic{width:50px;height:50px;border:2px solid var(--line);border-radius:12px;background:var(--card);box-shadow:3px 3px 0 var(--line);display:flex;align-items:center;justify-content:center;font-size:26px;font-weight:400}
.r-text{font-size:11.5px;line-height:1.4;font-weight:700}
.r-tree{position:relative;height:128px}
.node{position:absolute;border:2px solid var(--line);border-radius:7px;background:var(--card);font-size:9px;padding:3px 8px;white-space:nowrap;translate:-50% 0;text-align:center}
.node.root{background:var(--accent);color:#fff}
.r-tree svg{position:absolute;inset:0;overflow:visible}
.r-tree path{fill:none;stroke:var(--line);stroke-width:2;vector-effect:non-scaling-stroke}
.mcur{position:absolute;left:0;top:0;width:18px;height:18px;z-index:9;pointer-events:none;opacity:0}
.mcur svg{position:absolute;left:0;top:0}
.mcur .rip{position:absolute;left:-9px;top:-9px;width:36px;height:36px;border:2.5px solid var(--accent);border-radius:50%;opacity:0}
.sticker{position:absolute;padding:5px 11px;border:2px solid var(--line);border-radius:7px;background:var(--warn);color:#111;font-size:11px;letter-spacing:.03em;box-shadow:2px 2px 0 var(--line);white-space:nowrap;text-transform:uppercase;z-index:8}
.sticker.red{background:var(--accent);color:#fff}
.stat{text-align:center;font-size:104px;line-height:1;letter-spacing:-.03em;color:var(--accent);margin-top:6px}
.statcap{text-align:center;font-size:17px;line-height:1.15;text-transform:uppercase;padding:0 14px}
.facts{display:flex;gap:9px;flex:none}
.fact{flex:1;border:2px solid var(--line);border-radius:10px;background:var(--card);box-shadow:3px 3px 0 var(--line);padding:9px 6px;text-align:center}
.fact .big{font-size:24px;color:var(--accent);line-height:1}
.fact .sm{font-size:7.8px;text-transform:uppercase;color:var(--muted);margin-top:5px;letter-spacing:.06em}
.cmp{flex:1;display:flex;gap:10px;min-height:200px}
.cmp .colx{flex:1;display:flex;flex-direction:column;border:2px solid var(--line);border-radius:10px;background:var(--card);box-shadow:3px 3px 0 var(--line);overflow:hidden}
.cmp .hd{padding:9px 4px;text-align:center;font-size:11px;letter-spacing:.06em;color:#fff;background:var(--accent);border-bottom:2px solid var(--line)}
.cmp .colx.good .hd{background:var(--ok)}
.cmp .bd{flex:1;padding:11px 10px;display:flex;flex-direction:column;justify-content:space-evenly;gap:9px;font-size:11px}
.cmp .it{display:flex;gap:6px;align-items:flex-start;line-height:1.2}
.steps{position:absolute;left:0;right:0;top:538px;display:flex;align-items:center;justify-content:center;gap:5px;z-index:4}
.steps .tx{font-size:6px;letter-spacing:.14em;color:var(--muted);margin-right:4px}
.steps .sq{width:16px;height:16px;border:2px solid var(--line);border-radius:4px;background:var(--card);font-size:8px;display:flex;align-items:center;justify-content:center}
.steps .sq.done{background:var(--ink);color:var(--bg)}
.steps .sq.cur{background:var(--accent);color:#fff}
.cap{position:absolute;left:0;right:0;top:572px;display:flex;justify-content:center;z-index:20}
.cap span.p{display:inline-block;max-width:334px;border:2px solid var(--line);border-radius:9px;background:var(--card);box-shadow:3px 3px 0 var(--line);padding:6px 11px;font-size:13.5px;line-height:1.15;white-space:nowrap;letter-spacing:-.005em}
.cap .hl{color:var(--accent)}
.cta{display:flex;justify-content:center;margin-top:4px}
.r-shot{flex:1 1 0;min-height:120px;overflow:hidden;border:2px solid var(--line);border-radius:8px;background:#fff}
.r-shot img{display:block;width:100%;transform-origin:50% 0}
.r-chat{display:flex;flex-direction:column;gap:8px}
.bub{max-width:82%;border:2px solid var(--line);border-radius:12px;padding:8px 11px;font-size:11.5px;line-height:1.3;background:var(--bg)}
.bub.you{align-self:flex-end;background:var(--accent2);color:#fff;border-bottom-right-radius:3px}
.bub.ai{align-self:flex-start;border-bottom-left-radius:3px}
.flow{display:flex;flex-direction:column;align-items:center;gap:3px}
.flow .nd{border:2px solid var(--line);border-radius:9px;background:var(--card);box-shadow:3px 3px 0 var(--line);padding:8px 16px;font-size:12px;min-width:62%;text-align:center}
.flow .ar{font-size:14px;line-height:1;color:var(--accent)}
.r-chart{display:flex;flex-direction:column;gap:9px}
.r-chart .br .lb{display:flex;justify-content:space-between;font-size:10px;margin-bottom:3px}
.r-chart .tr{height:15px;border:2px solid var(--line);border-radius:5px;overflow:hidden}
.r-chart .tr b{display:block;height:100%;width:0;background:var(--accent)}
.r-chart .br:nth-child(2n) .tr b{background:var(--accent2)}
.r-term{background:#14161b;color:#d8f5c8;border-radius:8px;padding:11px;font-size:9.6px;line-height:1.7;font-weight:700;overflow-wrap:break-word}
.r-term .typed{color:#fff}.r-term i{display:inline-block;width:6px;height:11px;background:#d8f5c8;vertical-align:middle}
.lit{background:var(--warn);color:#111;border-radius:6px;box-shadow:0 0 0 4px var(--warn)}
.linkpill{border:2px solid var(--line);border-radius:8px;background:var(--card);font-size:8.5px;padding:6px 10px;display:flex;justify-content:space-between;align-items:center}
.linkpill b{background:var(--ok);color:#fff;border-radius:4px;padding:1px 6px;font-size:7px}
"""

JS = r"""
const E=(t,a,b)=>Math.min(1,Math.max(0,(t-a)/Math.max(1e-6,b-a)));
const easeOut=x=>1-Math.pow(1-x,3);
const easeIO=x=>x<.5?2*x*x:1-Math.pow(-2*x+2,2)/2;
const easeBack=x=>{const c=1.70158;return 1+(c+1)*Math.pow(x-1,3)+c*Math.pow(x-1,2)};
const TOTAL=SCENES.length?SCENES[SCENES.length-1].t1:1;
function loc(el,win){const a=el.getBoundingClientRect(),w=win.getBoundingClientRect();const s=w.width/Math.max(1,win.offsetWidth);return [(a.left-w.left+a.width*0.5)/s,(a.top-w.top+a.height*0.55)/s];}
function pointer(win,t,out){
  const cur=win.querySelector('.mcur');if(!cur)return;
  const T=[...win.querySelectorAll('[data-cur]')].map(e=>[+e.dataset.cur,e]).sort((a,b)=>a[0]-b[0]);
  if(!T.length||t<T[0][0]-0.7){cur.style.opacity=0;return;}
  const P=T.map(x=>loc(x[1],win));let j=-1;for(let k=0;k<T.length;k++){if(t>=T[k][0])j=k;}
  let x,y;
  if(j<0){const s=[win.clientWidth*0.7,win.clientHeight*0.25],u=easeIO(E(t,T[0][0]-0.7,T[0][0]));x=s[0]+(P[0][0]-s[0])*u;y=s[1]+(P[0][1]-s[1])*u;}
  else if(j===T.length-1){x=P[j][0];y=P[j][1];}
  else{const tn=T[j+1][0],u=easeIO(E(t,tn-0.55,tn));x=P[j][0]+(P[j+1][0]-P[j][0])*u;y=P[j][1]+(P[j+1][1]-P[j][1])*u;}
  cur.style.opacity=out;cur.style.transform='translate('+x+'px,'+y+'px)';
  const rip=cur.querySelector('.rip');let r=0;
  for(let k=0;k<T.length;k++){const d=t-T[k][0];if(d>=0&&d<0.45&&T[k][1].classList.contains('btn')){r=d/0.45;T[k][1].style.transform='scale('+(1-0.07*Math.sin(Math.PI*r))+')';}else if(T[k][1].classList.contains('btn')&&(d<0||d>=0.45)){T[k][1].style.transform='';}}
  rip.style.opacity=r>0?(1-r)*0.9:0;rip.style.transform='scale('+(0.4+r*1.1)+')';
}
let FITTED=false;
function fit(){                       // enlarge the contents of a window that would otherwise be mostly empty
  FITTED=true;
  for(const sc of document.querySelectorAll('.scene')){
    const was=sc.style.display;sc.style.display='block';
    for(const b of sc.querySelectorAll('.win .body')){
      if(b.querySelector('.r-shot'))continue;
      const rows=[...b.children];if(!rows.length)continue;
      let used=rows.reduce((a,r)=>a+r.offsetHeight,0)+10*(rows.length-1);const room=b.clientHeight-24;
      let k=Math.min(1.75,room*0.82/Math.max(1,used));
      while(k>1.05){rows.forEach(r=>r.style.zoom=k);
        const h=rows.reduce((a,r)=>a+r.getBoundingClientRect().height,0)+10*(rows.length-1);
        if(h<=room&&b.scrollWidth<=b.clientWidth+1&&rows.every(r=>r.scrollWidth<=r.clientWidth+1))break;
        k-=0.08;rows.forEach(r=>r.style.zoom='');}
    }
    sc.style.display=was;
  }
}
function lit(t){for(const sc of document.querySelectorAll('.scene')){if(sc.style.display==='none')continue;
  const its=[...sc.querySelectorAll('.r-list .it,.flow .nd')];let cur=null;for(const e of its){if(t>=+e.dataset.at&&t<+sc.dataset.t1)cur=e;}
  its.forEach(e=>e.classList.toggle('lit',e===cur));}}
function seek(t){
  if(!FITTED)fit();
  for(const sc of SCENES){document.getElementById(sc.id).style.display=(t>=sc.t0&&t<sc.t1)?'block':'none';}
  document.getElementById('prog').style.width=(t/TOTAL*100)+'%';
  let wx=-101;for(let i=1;i<SCENES.length;i++){const p=E(t,SCENES[i].t0-0.2,SCENES[i].t0+0.32);if(p>0&&p<1)wx=(p*2-1)*100;}
  document.getElementById('wipe').style.transform='translateX('+wx+'%)';
  for(const sc of document.querySelectorAll('.scene')){
    if(sc.style.display==='none')continue;
    const t0=+sc.dataset.t0,t1=+sc.dataset.t1;
    sc.style.transform='translateY('+((1-easeOut(E(t,t0,t0+0.4)))*22)+'px)';
    for(const d of sc.querySelectorAll('.decor')){const ph=+d.dataset.ph,r=+d.dataset.r;
      d.style.transform='translate('+(Math.sin(t*0.6+ph)*9)+'px,'+(Math.cos(t*0.45+ph*1.3)*11)+'px) rotate('+(r+Math.sin(t*0.5+ph)*16)+'deg)';
      d.style.opacity=(0.17+0.09*Math.sin(t*0.8+ph))*(1-E(t,t1-0.25,t1));}
    for(const w of sc.querySelectorAll('.win')){pointer(w,t,1-E(t,t1-0.3,t1));}
  }
  for(const el of document.querySelectorAll('[data-at]')){
    const sc=el.closest('.scene'); if(sc.style.display==='none') continue;
    const at=+el.dataset.at, dur=+(el.dataset.dur||0.45), kind=el.dataset.anim||'up', t1=+sc.dataset.t1, t0=+sc.dataset.t0;
    const raw=E(t,at,at+dur), p=easeOut(raw), out=1-E(t,t1-0.22,t1)*(t1-t0>0.5?1:0);
    const rot=el.dataset.rot?+el.dataset.rot:0, bob=el.dataset.bob?Math.sin(t*3.1+(+el.dataset.bob))*2.2:0;
    if(kind==='fade'){el.style.opacity=p*out;}
    else if(kind==='up'){el.style.opacity=p*out;el.style.transform='translateY('+((1-p)*14)+'px)';}
    else if(kind==='pop'){const b=easeBack(raw);el.style.opacity=Math.min(1,raw*3)*out;el.style.transform='translateY('+(raw>=1?bob:0)+'px) rotate('+(rot+(raw>=1?Math.sin(t*2.2+(+el.dataset.bob||0))*1.6:0))+'deg) scale('+(0.5+0.5*b)+')';}
    else if(kind==='reveal'){el.style.opacity=out;el.style.transform='translateY('+((1-p)*100)+'%)';}
    else if(kind==='win'){const b=easeBack(raw);el.style.opacity=Math.min(1,raw*3)*out;el.style.transform='translateY('+((1-p)*26)+'px) scale('+((0.94+0.06*b)*(1+0.018*E(t,at+dur,t1)))+')';}
    else if(kind==='shot'){el.style.opacity=p*out;const im=el.querySelector('img');const room=Math.max(0,im.offsetHeight-el.clientHeight);
      const u=easeIO(E(t,at+0.9,t1-0.4));im.style.transform='translateY('+(-room*u)+'px) scale('+(1+0.03*E(t,at,t1))+')';}
    else if(kind==='grow'){el.style.opacity=out;el.style.width=(easeOut(raw)*(+el.dataset.to||0))+'%';}
    else if(kind==='type'){const s=el.dataset.text||'';const n=Math.floor(p*s.length);el.style.opacity=out;
      const tgt=el.querySelector('.typed');tgt.textContent=s.slice(0,n);const c=el.querySelector('i');if(c)c.style.opacity=(raw<1||Math.floor(t*2)%2===0)?1:0;}
    else if(kind==='bar'){el.style.opacity=p*out;el.style.transform='translateY('+((1-p)*10)+'px)';const b=el.querySelector('.prog b');if(b)b.style.width=(easeOut(E(t,at+0.15,at+dur+0.9))*(+el.dataset.to||100))+'%';}
    else if(kind==='lines'){const L=(el.dataset.lines||'').split('\u2016');const n=Math.ceil(p*L.length);el.style.opacity=p>0?out:0;el.querySelector('.cd').innerHTML=L.slice(0,n).join('\n');}
    else if(kind==='count'){el.style.opacity=Math.min(1,raw*4)*out;el.textContent=(el.dataset.pre||'')+(p*(+el.dataset.to||0)).toFixed(((el.dataset.to||'').split('.')[1]||'').length)+(el.dataset.suf||'');el.style.transform='scale('+(0.9+0.1*easeBack(raw))+')';}
    else if(kind==='draw'){el.style.opacity=out;el.querySelectorAll('path').forEach(pa=>{const l=pa.getTotalLength();pa.style.strokeDasharray=l;pa.style.strokeDashoffset=(1-p)*l;});}
    else if(kind==='check'){const b=easeBack(raw);el.style.opacity=out;el.style.transform='scale('+(0.2+0.8*b)+')';el.style.visibility=raw>0?'visible':'hidden';}
  }
  lit(t);
  const cap=document.getElementById('cap');let page=null;
  for(const c of CAPS){if(t>=c.t0&&t<c.t1){page=c;break;}}
  if(page){let h='';for(let i=0;i<page.w.length;i++){const on=(t>=page.s[i]&&t<page.e[i]);h+=(i?' ':'')+(on?'<span class="hl">'+page.w[i]+'</span>':page.w[i]);}
    cap.innerHTML='<span class="p">'+h+'</span>';cap.style.opacity=1;}else{cap.innerHTML='';}
}
"""

CURSOR_SVG = ('<div class="mcur"><svg viewBox="0 0 16 16" width="18" height="18"><path d="M2 1 L2 13 L5.4 10 L7.6 15 L9.6 14.1 L7.5 9.2 L12 9 Z" '
              'fill="#111" stroke="#fff" stroke-width="1.2" stroke-linejoin="round"/></svg><i class="rip"></i></div>')


def esc(s):
    return html.escape(str(s), quote=True)


def _title_html(title, at):
    """title: list of lines; a word wrapped in *stars* becomes the italic accent word."""
    lines = title if isinstance(title, list) else [str(title)]
    out = []
    for k, ln in enumerate(lines):
        t = esc(ln)
        t = re.sub(r"\*(.+?)\*", r'<span class="acc">\1</span>', t)
        out.append(f'<span class="ln"><span class="rv" data-anim="reveal" data-at="{at + 0.12 * k:.2f}" data-dur="0.5" style="display:inline-block">{t}</span></span>')
    return "".join(out)


def _cue_time(word, words, default):
    """Absolute time of the first narration word that matches `word` (case/punct-insensitive), else default."""
    w = re.sub(r"[^\w]", "", str(word or "").lower())
    if not w:
        return default
    for tx, s, e in words:
        if re.sub(r"[^\w]", "", tx.lower()).startswith(w[:5]):
            return s
    return default


def _rows_html(rows, t_rows):
    out = []
    for k, r in enumerate(rows):
        at = f"{t_rows[k]:.2f}"
        kind = r.get("kind", "text")
        if kind == "input":
            btn = f'<div class="btn" data-cur="{t_rows[k] + 1.5:.2f}">{esc(r["button"])}</div>' if r.get("button") else ""
            out.append(f'<div class="r r-input" data-anim="type" data-at="{at}" data-dur="1.1" data-text="{esc(r.get("text", ""))}">'
                       f'<div class="lab mono">{esc(r.get("label", ""))}</div><div class="row"><div class="field mono" data-cur="{t_rows[k] + 0.25:.2f}"><span class="typed"></span><i></i></div>{btn}</div></div>')
        elif kind == "status":
            bar = r.get("bar")
            inner = (f'<div class="prog"><b></b></div>' if bar else "") + f'<div class="chip{"" if r.get("ok", True) else " bad"} mono" data-cur="{t_rows[k] + 0.5:.2f}">{esc(r.get("text", ""))}</div>'
            out.append(f'<div class="r r-status" data-anim="bar" data-at="{at}" data-dur="0.5" data-to="{int(bar or 0)}">{inner}</div>')
        elif kind == "code":
            lines = [re.sub(r"^(#.*)$", r'<span class="c">\1</span>', esc(x)) for x in (r.get("lines") or [])[:7]]
            out.append(f'<div class="r r-code mono" data-anim="lines" data-at="{at}" data-dur="{0.35 * max(1, len(lines)):.2f}" data-lines="{"\u2016".join(lines).replace(chr(34), "&quot;")}"><div class="cd"></div></div>')
        elif kind == "banner":
            out.append(f'<div class="r r-banner{" warn" if r.get("warn") else ""}" data-anim="win" data-at="{at}" data-dur="0.5">{esc(r.get("text", ""))}</div>')
        elif kind == "list":
            items = (r.get("items") or [])[:5]
            mode = r.get("mode", "check")
            its = "".join(f'<div class="it" data-anim="up" data-at="{t_rows[k] + 0.3 * j:.2f}" data-dur="0.35" data-cur="{t_rows[k] + 0.3 * j + 0.15:.2f}"><span class="bx {"on" if mode == "check" else "off"}">{"✓" if mode == "check" else "✗"}</span><span>{esc(x)}</span></div>' for j, x in enumerate(items))
            out.append(f'<div class="r r-list">{its}</div>')
        elif kind == "cards":
            cs = "".join(f'<div class="card" data-anim="pop" data-at="{t_rows[k] + 0.18 * j:.2f}" data-dur="0.45" data-bob="{j * 1.7:.1f}"><span class="em">{esc(c.get("emoji", "⭐"))}</span>{esc(c.get("text", ""))}</div>' for j, c in enumerate((r.get("cards") or [])[:4]))
            out.append(f'<div class="r r-cards">{cs}</div>')
        elif kind == "icons":
            cs = "".join(f'<div style="text-align:center"><div class="ic" data-anim="pop" data-at="{t_rows[k] + 0.2 * j:.2f}" data-dur="0.45" data-bob="{j * 1.3:.1f}">{esc(c.get("emoji", "✦"))}</div></div>' for j, c in enumerate((r.get("icons") or [])[:4]))
            out.append(f'<div class="r r-icons">{cs}</div>')
        elif kind == "tree":
            kids = (r.get("children") or [])[:4]
            root = esc(r.get("root", "HOME"))
            n = max(1, len(kids))
            parts = [f'<div class="node root" style="left:50%;top:2px" data-anim="pop" data-at="{at}" data-dur="0.4">{root}</div>']
            paths = []
            for j, kid in enumerate(kids):
                x = (j + 0.5) / n * 100
                parts.append(f'<div class="node" style="left:{x:.1f}%;top:92px" data-anim="pop" data-at="{t_rows[k] + 0.3 + 0.2 * j:.2f}" data-dur="0.4">{esc(kid)}</div>')
                paths.append(f'<path d="M 50 26 L 50 60 L {x:.1f} 60 L {x:.1f} 90" />')
            svg = (f'<svg viewBox="0 0 100 128" preserveAspectRatio="none" width="100%" height="128" data-anim="draw" data-at="{t_rows[k] + 0.2:.2f}" data-dur="0.8">' + "".join(paths) + "</svg>")
            out.append(f'<div class="r r-tree">{svg}{"".join(parts)}</div>')
        elif kind == "shot":
            out.append(f'<div class="r r-shot" data-anim="shot" data-at="{at}" data-dur="0.5"><img src="{esc(r.get("file", ""))}"></div>')
        elif kind == "chat":
            bs = "".join(f'<div class="bub {m["from"]}" data-anim="up" data-at="{t_rows[k] + 0.8 * j:.2f}" data-dur="0.4">{esc(m["text"])}</div>' for j, m in enumerate(r.get("messages") or []))
            out.append(f'<div class="r r-chat">{bs}</div>')
        elif kind == "flow":
            ns = []
            for j, x in enumerate(r.get("steps") or []):
                if j:
                    ns.append(f'<div class="ar" data-anim="fade" data-at="{t_rows[k] + 0.6 * j - 0.2:.2f}" data-dur="0.3">▼</div>')
                ns.append(f'<div class="nd" data-anim="pop" data-at="{t_rows[k] + 0.6 * j:.2f}" data-dur="0.45">{esc(x)}</div>')
            out.append(f'<div class="r flow">{"".join(ns)}</div>')
        elif kind == "chart":
            bars = r.get("bars") or []
            top = max([b["value"] for b in bars] or [1]) or 1
            bs = "".join(f'<div class="br"><div class="lb"><span>{esc(b["label"])}</span><span>{b["value"]:g} {esc(r.get("unit", ""))}</span></div><div class="tr">'
                         f'<b data-anim="grow" data-at="{t_rows[k] + 0.25 * j:.2f}" data-dur="0.9" data-to="{max(3, b["value"] / top * 100):.0f}"></b></div></div>' for j, b in enumerate(bars))
            out.append(f'<div class="r r-chart mono">{bs}</div>')
        elif kind == "terminal":
            outp = "".join(f'<div data-anim="fade" data-at="{t_rows[k] + 1.6 + 0.35 * j:.2f}" data-dur="0.25">{esc(x)}</div>' for j, x in enumerate(r.get("output") or []))
            out.append(f'<div class="r r-term mono"><div data-anim="type" data-at="{at}" data-dur="1.3" data-text="{esc(r.get("command", ""))}">$ <span class="typed"></span><i></i></div>{outp}</div>')
        else:
            out.append(f'<div class="r r-text" data-anim="up" data-at="{at}" data-dur="0.45">{esc(r.get("text", ""))}</div>')
    return "".join(out)


def _window(win, t0, t_rows, sticker=""):
    url = esc((win or {}).get("url", ""))
    tg = f'<span class="tag mono">{esc((win or {}).get("tag"))}</span>' if (win or {}).get("tag") else ""
    rows = _rows_html((win or {}).get("rows", []), t_rows)
    gap = ' style="margin-top:14px"' if "top:-15px" in sticker else ""
    return (f'<div class="winwrap"{gap}><div class="win" data-anim="win" data-at="{t0:.2f}" data-dur="0.55">'
            f'<div class="bar"><span class="dot"></span><span class="dot"></span><span class="dot"></span><span class="url mono">{url}</span>{tg}</div>'
            f'<div class="body">{rows}</div>{CURSOR_SVG}</div>{sticker}</div>')


def _steps_bar(n_total, cur, at):
    sq = "".join(f'<div class="sq mono {"done" if i + 1 < cur else ("cur" if i + 1 == cur else "")}" data-anim="pop" data-at="{at + 0.05 * i:.2f}" data-dur="0.3">{"✓" if i + 1 < cur else i + 1}</div>' for i in range(n_total))
    return f'<div class="steps"><span class="tx mono">CHECKLIST</span>{sq}</div>'


def _decor(i, t0):
    """Six soft floating shapes around the edges (deterministic per scene)."""
    kinds = ["ring", "plus", "dots", "ring2", "sq", "tri"]
    spots = [(8, 70), (322, 120), (14, 470), (318, 505), (330, 30), (4, 250), (300, 300), (20, 560)]
    out = []
    for k in range(6):
        x, y = spots[(i * 3 + k * 2) % len(spots)]
        kd = kinds[(i + k) % len(kinds)]
        out.append(f'<div class="decor {kd}" data-ph="{(i * 1.9 + k * 1.3):.2f}" data-r="{(k * 31 + i * 17) % 60 - 30}" style="left:{x}px;top:{y}px">{"+" if kd == "plus" else ""}</div>')
    return "".join(out)


def _chips(chips, at, mid=False):
    if not chips:
        return ""
    cs = "".join(f'<span class="chipx mono" data-anim="pop" data-at="{at + 0.16 * j:.2f}" data-dur="0.4" data-bob="{j * 1.1:.1f}">{esc(c)}</span>' for j, c in enumerate(chips[:4]))
    return f'<div class="chips{" mid" if mid else ""}">{cs}</div>'


def _facts(facts, at):
    if not facts:
        return ""
    cs = "".join(f'<div class="fact" data-anim="pop" data-at="{at + 0.2 * j:.2f}" data-dur="0.45" data-bob="{j * 1.4:.1f}"><div class="big">{esc(f["big"])}</div><div class="sm mono">{esc(f.get("small", ""))}</div></div>' for j, f in enumerate(facts[:3]))
    return f'<div class="facts">{cs}</div>'


def scene_html(i, sc, t0, t1, v0, words, n_steps):
    """words: [(text, abs_start, abs_end)] of the narration of this scene (absolute video time)."""
    typ = sc.get("type", "step")
    D = t1 - v0
    parts = [_decor(i, t0)]
    parts.append(f'<div class="label mono" data-anim="fade" data-at="{t0 + 0.05:.2f}" data-dur="0.4">{esc(sc.get("label", ""))}</div>')
    rows = (sc.get("window") or {}).get("rows", [])
    base0 = t0 + 0.95
    span = max(0.6, (v0 + D * 0.80) - base0)
    t_rows = []
    for k, r in enumerate(rows):
        default = base0 + span * (k / max(1, len(rows)))
        t_rows.append(max(base0 - 0.3, _cue_time(r.get("cue"), words, default)) if r.get("cue") else default)
    sticker = ""
    if sc.get("sticker"):
        ts = _cue_time(sc.get("sticker_cue"), words, t0 + 1.8)
        sticker = (f'<div class="sticker mono{" red" if sc.get("sticker_red") else ""}" style="right:8px;top:-15px" data-anim="pop" data-rot="{sc.get("rot", 5)}" '
                   f'data-bob="0.5" data-at="{ts:.2f}" data-dur="0.5">{esc(sc["sticker"])}</div>')
    if sc.get("callout"):
        sticker += (f'<div class="sticker mono red" style="left:8px;bottom:-12px" data-anim="pop" data-rot="-4" data-bob="2.1" data-at="{t0 + 2.6:.2f}" data-dur="0.5">↖ {esc(sc["callout"])}</div>')
    chips = _chips(sc.get("chips"), t0 + 0.75, mid=typ in ("hook", "stat"))
    facts = _facts(sc.get("facts"), t0 + 1.5 + 0.15 * len(rows))
    bottom = 112 if (typ == "step" and sc.get("num") is not None and n_steps) else 84
    col = ""
    if typ == "hook":
        col = (f'<div class="title" style="font-size:{sc.get("size", 42)}px;margin-top:34px">{_title_html(sc.get("title", ["HELLO"]), t0 + 0.15)}</div>{chips}'
               f'{_window(sc.get("window"), t0 + 0.8, t_rows or [t0 + 1.2], sticker)}{facts}')
    elif typ == "stat":
        import avx_motion
        num, found = avx_motion.parse_number(sc.get("number", "90"))
        num = num or "0"
        suf = str(sc.get("suffix", "")) or found
        pre = str(sc.get("prefix", ""))
        col = (f'<div class="stat" data-anim="count" data-at="{t0 + 0.3:.2f}" data-dur="1.0" data-to="{num}" data-pre="{esc(pre)}" data-suf="{esc(suf)}">0</div>'
               f'<div class="statcap" data-anim="up" data-at="{t0 + 0.9:.2f}" data-dur="0.5">{esc(sc.get("caption", ""))}</div>{chips}')
        col += _window(sc.get("window"), t0 + 1.3, t_rows, sticker) if rows else (facts or "")
        if rows:
            col += facts
    elif typ == "compare":
        L, R = sc.get("left", {}), sc.get("right", {})

        def colx(c, good):
            its = "".join(f'<div class="it" data-anim="up" data-at="{t0 + 1.0 + 0.45 * j + (0.25 if good else 0):.2f}" data-dur="0.4"><span>{"✓" if good else "✗"}</span><span>{esc(x)}</span></div>' for j, x in enumerate((c.get("items") or [])[:4]))
            return f'<div class="colx{" good" if good else ""}" data-anim="win" data-at="{t0 + (0.55 if good else 0.35):.2f}" data-dur="0.5"><div class="hd mono">{esc(c.get("title", "GOOD" if good else "BAD"))}</div><div class="bd">{its}</div></div>'
        col = (f'<div class="title" style="font-size:24px;margin-top:14px">{_title_html(sc.get("title", [""]), t0 + 0.1)}</div>{chips}'
               f'<div class="cmp">{colx(L, False)}{colx(R, True)}</div>{facts}')
    elif typ == "recap":
        items = (sc.get("items") or [])[:6]
        its = "".join(f'<div class="it" data-anim="up" data-at="{t0 + 0.9 + 0.42 * j:.2f}" data-dur="0.35" data-cur="{t0 + 1.0 + 0.42 * j:.2f}"><span class="bx on">✓</span><span>{esc(x)}</span></div>' for j, x in enumerate(items))
        win = (f'<div class="winwrap"><div class="win" data-anim="win" data-at="{t0 + 0.5:.2f}" data-dur="0.5"><div class="bar"><span class="dot"></span><span class="dot"></span><span class="dot"></span><span class="url mono">checklist</span></div>'
               f'<div class="body"><div class="r r-list" style="gap:13px">{its}</div></div>{CURSOR_SVG}</div></div>')
        cta = f'<div class="cta" data-anim="pop" data-at="{t0 + 1.2 + 0.42 * len(items):.2f}" data-dur="0.5" data-bob="0.8"><div class="btn big mono">{esc(sc.get("cta", "FOLLOW FOR MORE"))}</div></div>'
        link = (f'<div class="linkpill mono" data-anim="up" data-at="{t0 + 1.6 + 0.42 * len(items):.2f}" data-dur="0.4"><span>🔗 {esc(sc["link"])}</span><b>OPEN ↗</b></div>') if sc.get("link") else ""
        col = f'<div class="title" style="font-size:24px;margin-top:14px">{_title_html(sc.get("title", ["POORI *CHECKLIST*"]), t0 + 0.1)}</div>{win}{cta}{link}'
    else:                                                          # "step" (default)
        num = sc.get("num")
        has_badge = num is not None
        al = "left" if has_badge else "center"
        badge = f'<div class="badge mono" data-anim="pop" data-at="{t0 + 0.12:.2f}" data-dur="0.4" data-bob="0.3">{esc(num)}</div>' if has_badge else ""
        sub = f'<div class="sub mono" style="text-align:{al};margin-top:6px" data-anim="fade" data-at="{t0 + 0.55:.2f}" data-dur="0.4">{esc(sc["sub"])}</div>' if sc.get("sub") else ""
        head = (f'<div class="head" style="margin-top:14px">{badge}<div style="flex:1;min-width:0"><div class="title" style="text-align:{al};font-size:{sc.get("size", 24)}px">'
                f'{_title_html(sc.get("title", [""]), t0 + 0.2)}</div>{sub}</div></div>')
        col = f'{head}{chips}{_window(sc.get("window"), t0 + 0.75, t_rows or [t0 + 1.2], sticker)}{facts}'
        if has_badge and n_steps:
            try:
                parts.append(_steps_bar(n_steps, int(num), t0 + 0.6))
            except ValueError:
                pass
    mid = ";justify-content:center;gap:22px" if (typ == "stat" and not rows) else ""
    parts.append(f'<div class="col" style="bottom:{bottom}px{mid}">{col}</div>')
    return f'<div class="scene" id="s{i}" data-t0="{t0:.3f}" data-t1="{t1:.3f}">{"".join(parts)}</div>'


def caption_pages(show_words, times, max_chars=24, per=4):
    """show_words: list of display words; times: list of (start, end) absolute per word. -> pages of <= per words / max_chars."""
    pages, cur, cur_len = [], [], 0
    for w, (s, e) in zip(show_words, times):
        add = len(w) + (1 if cur else 0)
        if cur and (len(cur) >= per or cur_len + add > max_chars):
            pages.append(cur)
            cur, cur_len = [], 0
            add = len(w)
        cur.append((w, s, e))
        cur_len += add
        if re.search(r"[.!?,;:।]$", w):
            pages.append(cur)
            cur, cur_len = [], 0
    if cur:
        pages.append(cur)
    out = []
    for k, pg in enumerate(pages):
        t1 = pg[-1][2] + 0.15
        if k + 1 < len(pages):
            t1 = min(t1, pages[k + 1][0][1])
        out.append({"t0": pg[0][1] - 0.03, "t1": max(t1, pg[-1][2]), "w": [esc(x[0]) for x in pg], "s": [x[1] for x in pg], "e": [x[2] for x in pg]})
    return out


def build_html(sb, scenes_timing, theme="paper"):
    """scenes_timing: list of dicts {t0,t1,v0,words:[(text,start,end)] abs, show:[(word,start,end)] abs}"""
    th = THEMES.get(theme, THEMES["paper"])
    n_steps = max([int(s.get("num")) for s in sb["scenes"] if str(s.get("num", "")).isdigit()] or [0])
    scenes_html, caps = [], []
    for i, (sc, tm) in enumerate(zip(sb["scenes"], scenes_timing)):
        scenes_html.append(scene_html(i, sc, tm["t0"], tm["t1"], tm["v0"], tm["words"], n_steps))
        caps += caption_pages([w[0] for w in tm["show"]], [(w[1], w[2]) for w in tm["show"]])
    caps.sort(key=lambda c: c["t0"])
    scenes_js = json.dumps([{"id": f"s{i}", "t0": tm["t0"], "t1": tm["t1"]} for i, tm in enumerate(scenes_timing)])
    vars_css = ":root{" + ";".join(f"--{k}:{v}" for k, v in th.items()) + "}"
    doc = (f"<!doctype html><html><head><meta charset='utf-8'><style>{vars_css}{CSS}</style></head><body>"
           f"<div id='bg'></div><div id='grain' style=\"background:url(&quot;data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='f'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2'/></filter><rect width='200' height='200' filter='url(%23f)'/></svg>&quot;)\"></div>"
           f"<div id='prog'></div>{''.join(scenes_html)}<div id='wipe'></div><div id='cap' class='cap'></div>"
           f"<script>const SCENES={scenes_js};const CAPS={json.dumps(caps)};{JS}</script></body></html>")
    return doc, scenes_html
