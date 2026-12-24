"""The Presenter Remote page for the lecturer's phone: one static document, inline CSS/JS, no
external resources, every shared string written with textContent (never innerHTML).

Pairs with the one-time key from the laptop's presenter QR (or the short code), waits for the
lecturer to approve on the laptop, then shows live state, previous / next previews, big
Prev / Next buttons and a slide navigator. Every tap is a request; the laptop's answer is the
truth the page reconciles to.
"""
from __future__ import annotations

REMOTE_PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#16181d"><title>ReplSlide remote</title>
<style>
:root{color-scheme:dark;--bg:#16181d;--card:#20232b;--card2:#272b35;--fg:#eef0f4;--mut:#9aa3b2;--acc:#4c8dff;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--line:#323744}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,Segoe UI,Roboto,sans-serif}
body{padding:max(10px,env(safe-area-inset-top)) max(12px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(12px,env(safe-area-inset-left));min-height:100vh}
button,input{font:inherit}.mut{color:var(--mut);font-size:13px}.err{color:var(--bad);min-height:1.4em}
.screen{display:none;max-width:720px;margin:0 auto}.screen.on{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px}
h1{font-size:18px;margin:0}h2{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--mut);margin:0 0 8px}
.mark{display:inline-flex;width:28px;height:28px;border-radius:8px;background:#eae3d2;color:#1c1c1c;font-weight:800;align-items:center;justify-content:center;margin-right:8px}
.warnbox{border:1px solid var(--warn);color:#f0c76a;border-radius:10px;padding:8px 10px;font-size:13px;margin:12px 0}
#code{width:100%;font-size:26px;letter-spacing:.3em;text-transform:uppercase;text-align:center;padding:12px;border-radius:12px;border:1px solid var(--line);background:#0f1115;color:var(--fg);margin:12px 0 8px}
.btn{border:0;border-radius:12px;min-height:48px;padding:10px 16px;background:var(--acc);color:#fff;font-weight:600;width:100%}
.btn.ghost{background:transparent;border:1px solid var(--line);color:var(--fg)}
header{display:flex;align-items:center;gap:8px;margin-bottom:10px}
header .deck{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}
.pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;background:var(--card2);font-size:12px}
.pill i{width:8px;height:8px;border-radius:50%;background:var(--ok)}.pill.re i{background:var(--warn)}.pill.end i{background:var(--bad)}
#pos{font-variant-numeric:tabular-nums;font-weight:700;white-space:nowrap}
.live{position:relative;padding:0;overflow:hidden}
.live .tag{background:#c42b1c;color:#fff;font-size:11px;font-weight:800;letter-spacing:.08em;padding:3px 8px;border-radius:6px}.live .now{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}
.thumb{position:relative;width:100%;aspect-ratio:16/9;background:#000;display:flex;align-items:center;justify-content:center;overflow:hidden}
.thumb img{width:100%;height:100%;object-fit:contain;display:none}.thumb .ph{color:var(--mut);font-size:13px;padding:10px;text-align:center}
.live .meta{padding:10px 14px 12px}.live .title{font-weight:700;font-size:17px}
#build{margin-top:4px}
.dots{display:flex;gap:5px;margin-top:6px}.dots span{width:9px;height:9px;border-radius:50%;border:1.5px solid var(--mut)}.dots span.on{background:var(--acc);border-color:var(--acc)}
.nav{display:grid;grid-template-columns:1fr 1.6fr;gap:10px;margin:12px 0}
.nav button{min-height:64px;border-radius:16px;border:0;font-size:18px;font-weight:700;display:flex;align-items:center;justify-content:center;gap:8px}
#prev{background:var(--card2);color:var(--fg)}#next{background:var(--acc);color:#fff}
.nav button:disabled{opacity:.45}.nav button.busy{filter:brightness(.8)}
.peeks{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.peek{padding:0;overflow:hidden}.peek .meta{padding:8px 10px}.peek .lab{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut)}
.peek .t{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row{display:flex;gap:10px;margin-top:12px}
#toast{position:fixed;left:50%;bottom:max(16px,env(safe-area-inset-bottom));transform:translateX(-50%);background:#30353f;border:1px solid var(--line);border-radius:10px;padding:10px 14px;font-size:14px;display:none;max-width:90%;z-index:5}
details{margin-top:12px}summary{cursor:pointer;color:var(--mut)}#notes{white-space:pre-wrap;font-size:14px;margin-top:8px}
#grid{position:fixed;inset:0;background:var(--bg);z-index:4;display:none;flex-direction:column}
#grid.on{display:flex}#grid header{padding:max(10px,env(safe-area-inset-top)) 12px 8px;margin:0}
#tiles{flex:1;overflow:auto;padding:0 12px 24px;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;align-content:start}
.tile{background:var(--card);border:2px solid transparent;border-radius:12px;overflow:hidden;color:var(--fg);padding:0;text-align:left}
.tile.cur{border-color:var(--acc)}.tile .meta{padding:6px 8px;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile .n{font-weight:800;margin-right:6px}.tile.hidden-slide{opacity:.55}
@media (orientation:landscape) and (min-width:640px){#home .layout{display:grid;grid-template-columns:1.3fr 1fr;gap:12px;align-items:start}}
</style></head><body>
<section class="screen on" id="pair">
 <header><span class="mark">R</span><h1>ReplSlide presenter remote</h1></header>
 <div class="card">
  <div id="pairMsg">Enter the code shown on the laptop under <b>Connect Presenter Phone</b>.</div>
  <form id="pairForm"><input id="code" maxlength="7" autocomplete="off" autocapitalize="characters" spellcheck="false" aria-label="Pairing code" placeholder="CODE">
  <button class="btn" type="submit">Pair</button></form>
  <p class="err" id="pairErr" role="alert"></p>
  <div class="warnbox">Presenter control. This page drives the slides: do not share its QR code or link with the audience.</div>
  <p class="mut">Same Wi-Fi as the laptop. If the classroom network blocks phones from reaching it, connect the phone to the laptop's own hotspot instead.</p>
 </div>
</section>
<section class="screen" id="wait"><header><span class="mark">R</span><h1>Waiting for approval</h1></header>
 <div class="card"><p>Approve this phone on the laptop.</p><p class="mut" id="waitMsg">The request expires in about a minute and a half.</p></div></section>
<section class="screen" id="ended"><header><span class="mark">R</span><h1>Session ended</h1></header>
 <div class="card"><p id="endMsg">This phone is no longer connected to the presentation.</p>
 <button class="btn" id="again">Pair again</button></div></section>
<section class="screen" id="home">
 <header><span class="mark">R</span><span class="deck" id="deck">Presentation</span><span class="pill" id="conn"><i></i><span id="connTxt">Connected</span></span></header>
 <div class="layout"><div>
  <div class="card live" id="liveCard">
   <div class="thumb" id="curThumb"><span class="ph">Loading preview…</span><img alt="Current slide preview"></div>
   <div class="meta"><div class="now"><span class="tag">LIVE NOW</span><span id="pos">0 / 0</span></div><div class="title" id="curTitle">—</div>
   <div class="mut" id="build"></div><div class="dots" id="dots"></div></div></div>
  <div class="nav"><button id="prev" aria-label="Previous step">&#9664; Prev</button><button id="next" aria-label="Next step">Next &#9654;</button></div>
 </div><div>
  <div class="peeks">
   <div class="card peek"><div class="thumb" id="prevThumb"><span class="ph">—</span><img alt="Previous slide preview"></div><div class="meta"><div class="lab" id="prevLab">Previous slide</div><div class="t" id="prevTitle"></div></div></div>
   <div class="card peek"><div class="thumb" id="nextThumb"><span class="ph">—</span><img alt="Next slide preview"></div><div class="meta"><div class="lab" id="nextLab">Next</div><div class="t" id="nextTitle"></div></div></div>
  </div>
  <div class="row"><button class="btn ghost" id="openGrid">All slides</button><button class="btn ghost" id="bye">Disconnect</button></div>
  <details id="notesBox"><summary>Speaker notes</summary><div id="notes"></div></details>
  <p class="mut">Previews are still images of each slide; animations and video play only on the laptop.</p>
 </div></div>
</section>
<div id="grid" role="dialog" aria-label="All slides"><header><b style="flex:1">All slides</b><button class="btn ghost" style="width:auto" id="closeGrid">Close</button></header><div id="tiles"></div></div>
<div id="toast" role="status"></div>
<script>
const $=id=>document.getElementById(id);let token=sessionStorage.getItem('rs_remote')||'',S=null,pairId='',busy=false,tickTimer=0,lastOk=Date.now();
const thumbs={},thumbWait={};
function el(t,c,x){const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e;}
function screen(id){document.querySelectorAll('.screen').forEach(s=>s.classList.toggle('on',s.id===id));}
function toast(msg){const t=$('toast');t.textContent=msg;t.style.display='block';clearTimeout(toast.h);toast.h=setTimeout(()=>{t.style.display='none';},2600);}
function rid(){const a=new Uint8Array(12);crypto.getRandomValues(a);return Array.from(a,b=>b.toString(16).padStart(2,'0')).join('');}
async function api(method,path,body){const h={'Content-Type':'application/json'};if(token)h['X-PW-Remote']=token;
 const r=await fetch(path,{method,headers:h,body:body?JSON.stringify(body):undefined,cache:'no-store'});let j={};try{j=await r.json();}catch(e){}return [r.status,j];}

/* ---------- pairing ---------- */
async function pair(payload){$('pairErr').textContent='';
 try{const [st,j]=await api('POST','/remote/pair',payload);
  if(st===202&&j.pair_id){pairId=j.pair_id;screen('wait');waitApproval();return;}
  $('pairErr').textContent=j.error||'Pairing failed.';}catch(e){$('pairErr').textContent='Cannot reach the laptop. Check the Wi-Fi.';}}
async function waitApproval(){if(!pairId)return;
 try{const [st,j]=await api('POST','/remote/pair/status',{pair_id:pairId});
  if(j.status==='approved'&&j.token){token=j.token;sessionStorage.setItem('rs_remote',token);pairId='';screen('home');tick();return;}
  if(j.status==='rejected'){pairId='';screen('pair');$('pairErr').textContent='The laptop declined this phone.';return;}
  if(j.status!=='waiting'){pairId='';screen('pair');$('pairErr').textContent='The request expired. Start again on the laptop.';return;}}
 catch(e){}setTimeout(waitApproval,1000);}
$('pairForm').onsubmit=e=>{e.preventDefault();pair({code:$('code').value});};
$('again').onclick=()=>{token='';sessionStorage.removeItem('rs_remote');screen('pair');};
(function(){const m=location.hash.match(/k=([A-Za-z0-9_-]{10,64})/);if(m){history.replaceState(null,'',location.pathname);if(!token)pair({key:m[1]});}
 if(token){screen('home');tick();}})();

/* ---------- previews ---------- */
function showThumb(box,n){const img=box.querySelector('img'),ph=box.querySelector('.ph');
 if(!n){img.style.display='none';ph.style.display='';return;}box.dataset.n=n;
 if(thumbs[n]){img.src=thumbs[n];img.style.display='block';ph.style.display='none';return;}
 img.style.display='none';ph.style.display='';ph.textContent='Loading preview…';loadThumb(n);}
async function loadThumb(n,tries){tries=tries||0;if(thumbs[n]||thumbWait[n]&&!tries)return;thumbWait[n]=true;
 try{const r=await fetch('/remote/thumb?n='+n,{headers:{'X-PW-Remote':token},cache:'no-store'});
  if(r.status===200){thumbs[n]=URL.createObjectURL(await r.blob());thumbWait[n]=false;
   document.querySelectorAll('[data-n="'+n+'"]').forEach(b=>{const img=b.querySelector('img'),ph=b.querySelector('.ph');img.src=thumbs[n];img.style.display='block';if(ph)ph.style.display='none';});return;}
  if(r.status===202&&tries<12){setTimeout(()=>loadThumb(n,tries+1),500+tries*250);return;}}
 catch(e){}thumbWait[n]=false;document.querySelectorAll('[data-n="'+n+'"] .ph').forEach(p=>{p.textContent='No preview';});}

/* ---------- render ---------- */
function render(s){S=s;$('deck').textContent=s.deck_title||'No presentation open';
 if(!s.has_deck){$('pos').textContent='';$('curTitle').textContent='Open a presentation on the laptop';$('build').textContent='';$('dots').textContent='';
  ['curThumb','prevThumb','nextThumb'].forEach(id=>showThumb($(id),0));$('prev').disabled=$('next').disabled=true;return;}
 $('prev').disabled=$('next').disabled=false;
 $('pos').textContent=s.current_slide+' / '+s.slide_count;$('curTitle').textContent=s.current_title||('Slide '+s.current_slide);
 const known=s.click_count!=null&&s.click_count>0;
 $('build').textContent=s.end_of_show?'End of slide show — Next closes it':!s.running&&s.live?'Slide show not started: Prev / Next browse slides':known?('Build '+s.click_index+' of '+s.click_count):'';
 const dots=$('dots');dots.textContent='';if(known&&s.click_count<=20){for(let i=1;i<=s.click_count;i++){const d=el('span');if(i<=s.click_index)d.className='on';dots.appendChild(d);}}
 showThumb($('curThumb'),s.current_slide);
 showThumb($('prevThumb'),s.previous_slide);$('prevTitle').textContent=s.previous_slide?(s.previous_slide+'. '+s.previous_title):'First slide';
 $('prevLab').textContent=(s.click_index>0)?'Prev undoes a build first':'Previous slide';
 const k=s.next_action_kind;
 if(k==='build'){showThumb($('nextThumb'),s.current_slide);$('nextLab').textContent='Next: build on this slide';$('nextTitle').textContent='Build '+(s.click_index+1)+' of '+s.click_count;}
 else if(k==='end'||k==='boundary'){showThumb($('nextThumb'),0);$('nextLab').textContent='Next';$('nextTitle').textContent=k==='end'?'End of slide show':'Last slide';}
 else{showThumb($('nextThumb'),s.next_slide);$('nextLab').textContent=k==='unknown'?'Next (may be a build first)':'Next slide';$('nextTitle').textContent=s.next_slide?(s.next_slide+'. '+s.next_title):'';}
 $('notes').textContent=s.notes||'No speaker notes on this slide.';
 if($('grid').classList.contains('on'))markCurrent();}
function setConn(kind){const p=$('conn');p.className='pill'+(kind==='ok'?'':kind==='re'?' re':' end');$('connTxt').textContent=kind==='ok'?'Connected':kind==='re'?'Reconnecting…':'Ended';}
async function tick(){clearTimeout(tickTimer);if(!token)return;
 try{const [st,j]=await api('GET','/remote/state');
  if(st===401){ended('The laptop disconnected this phone, or sharing stopped.');return;}
  if(st===200){lastOk=Date.now();setConn('ok');if(!S||j.revision!==S.revision||j.notes!==S.notes)render(j);}
  else if(st===429){}else{setConn('re');}}
 catch(e){setConn('re');}
 tickTimer=setTimeout(tick,document.hidden?2500:350);}
function ended(msg){token='';sessionStorage.removeItem('rs_remote');setConn('end');$('endMsg').textContent=msg;screen('ended');}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&token)tick();});

/* ---------- commands: one id per tap, never replayed automatically ---------- */
const MSG={stale_revision:'The slide changed on the laptop. Tap again.',command_busy:'Still moving — tap again.',command_timeout:'The laptop is slow to answer; check it before tapping again.',
 presentation_unavailable:'No presentation is running on the laptop.',invalid_slide:'That slide does not exist.',session_ended:'Session ended.'};
async function send(action,slide){if(busy||!S)return;busy=true;const btn=action==='next'?$('next'):action==='previous'?$('prev'):null;if(btn)btn.classList.add('busy');
 if(navigator.vibrate)navigator.vibrate(12);
 const body={command_id:rid(),action:action,expected_revision:S.revision};if(action==='goto')body.slide=slide;
 try{const [st,j]=await api('POST','/remote/command',body);
  if(st===401){ended('The laptop disconnected this phone.');return;}
  if(j.state&&j.state.revision!=null){j.state.notes=j.state.notes||'';render(j.state);}
  if(j.status&&j.status!=='accepted'&&MSG[j.status])toast(MSG[j.status]);}
 catch(e){setConn('re');toast('Not sent: the laptop is out of reach.');}
 finally{busy=false;if(btn)btn.classList.remove('busy');}}
$('next').onclick=()=>send('next');$('prev').onclick=()=>send('previous');
let sx=0;$('liveCard').addEventListener('touchstart',e=>{sx=e.touches[0].clientX;},{passive:true});
$('liveCard').addEventListener('touchend',e=>{const dx=e.changedTouches[0].clientX-sx;if(Math.abs(dx)>60)send(dx<0?'next':'previous');},{passive:true});
$('bye').onclick=async()=>{try{await api('POST','/remote/bye',{});}catch(e){}ended('You disconnected this phone. The laptop can pair it again.');};

/* ---------- slide navigator (thumbnails load as they scroll into view) ---------- */
let io=null,tilesFor='';
async function openGrid(){$('grid').classList.add('on');
 const [st,j]=await api('GET','/remote/slides');if(st!==200)return;const key=(S&&S.deck_title)+':'+j.slides.length;
 if(key!==tilesFor){tilesFor=key;const box=$('tiles');box.textContent='';if(io)io.disconnect();
  io=new IntersectionObserver(es=>es.forEach(en=>{if(en.isIntersecting){const n=+en.target.dataset.n;io.unobserve(en.target);showThumb(en.target.querySelector('.thumb'),n);}}),{root:box,rootMargin:'200px'});
  j.slides.forEach(s=>{const b=el('button','tile'+(s.hidden?' hidden-slide':''));b.dataset.n=s.n;const th=el('div','thumb');th.appendChild(el('span','ph',String(s.n)));const im=el('img');im.alt='Slide '+s.n;th.appendChild(im);b.appendChild(th);
   const m=el('div','meta');m.appendChild(el('span','n',String(s.n)));m.appendChild(document.createTextNode((s.title||'')+(s.hidden?' (hidden)':'')));b.appendChild(m);
   b.onclick=()=>{$('grid').classList.remove('on');send('goto',s.n);};box.appendChild(b);io.observe(b);});}
 markCurrent();}
function markCurrent(){document.querySelectorAll('.tile').forEach(t=>t.classList.toggle('cur',S&&+t.dataset.n===S.current_slide));
 const cur=document.querySelector('.tile.cur');if(cur)cur.scrollIntoView({block:'center'});}
$('openGrid').onclick=openGrid;$('closeGrid').onclick=()=>$('grid').classList.remove('on');
</script></body></html>
"""


def render_remote_page() -> str:
    return REMOTE_PAGE
