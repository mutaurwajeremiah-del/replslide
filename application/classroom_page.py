"""The student-facing Classroom Share page (P3-24): one static HTML document with inline CSS
and JS, no external resources.

After the PIN it shows what the lecturer is presenting, slides first: a live image of the
Stage (builds and ink included), full screen and landscape where the phone allows. When the
lecturer opens code (or a whiteboard / image) beside the slides, students get a short
invitation to view it; afterwards a corner button switches between side by side, the second
view only, or slides only. Code is coloured on the phone. Everything is written with
textContent (never innerHTML), so shared text can't inject markup.
"""
from __future__ import annotations

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#000000"><title>Classroom companion</title>
<style>
:root{color-scheme:dark;--bg:#000;--fg:#e8e8e8;--mut:#9a9a9a;--acc:#3794ff;--card:rgba(30,30,30,.94);--line:#3a3a3a;
 --code-bg:#1e1e1e;--kw:#569cd6;--ctl:#c586c0;--str:#ce9178;--com:#6a9955;--num:#b5cea8;--type:#4ec9b0;--fn:#dcdcaa;--pp:#c586c0;--cst:#4fc1ff;--txt:#d4d4d4}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,Segoe UI,Roboto,sans-serif;overflow:hidden}
button,input{font:inherit}
.mut{color:var(--mut);font-size:13px}.err{color:#f48771}
#login{position:fixed;inset:0;display:flex;align-items:center;justify-content:center;padding:20px;background:#111}
#login .box{max-width:380px;width:100%;background:#1e1e1e;border:1px solid var(--line);border-radius:14px;padding:22px}
#login h1{font-size:19px;margin:0 0 4px}#login form{display:flex;gap:8px;margin:16px 0 6px}
#pin{flex:1;min-width:0;font-size:24px;letter-spacing:.25em;text-align:center;padding:10px;border-radius:10px;border:1px solid var(--line);background:#111;color:var(--fg)}
.btn{background:var(--acc);color:#fff;border:0;border-radius:10px;padding:10px 16px;min-height:44px;font-weight:600}
.ghost{background:transparent;color:var(--fg);border:1px solid var(--line)}
#app{position:fixed;inset:0;display:none}
#panes{position:absolute;inset:calc(56px + env(safe-area-inset-top)) 0 0 0;display:flex;gap:2px;background:#000}
.pane{position:relative;flex:1 1 0;min-width:0;min-height:0;display:none;overflow:hidden;background:#000}
.pane img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;display:none}
.pane .msg{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;text-align:center;padding:20px;color:var(--mut)}
#panes.m-main #p-main,#panes.m-second #p-second{display:block}
#panes.m-split #p-main,#panes.m-split #p-second{display:block}
#panes.m-split{flex-direction:row}#panes.m-split #p-main{flex:1.35 1 0}
@media (orientation:portrait){#panes.m-split{flex-direction:column}#panes.m-split #p-main{flex:0 0 auto;aspect-ratio:16/9;width:100%}}
.code{position:absolute;inset:0;overflow:auto;background:var(--code-bg);color:var(--txt);font:13px/1.55 Cascadia Mono,Consolas,ui-monospace,Menlo,monospace;padding:8px 0 64px;-webkit-overflow-scrolling:touch}
.code .file{position:sticky;top:-8px;background:#252526;color:var(--mut);font:12px system-ui,sans-serif;padding:6px 12px;margin:-8px 0 6px;border-bottom:1px solid var(--line);z-index:1}
.ln{display:flex;min-height:1.55em}.ln.cur{background:#2a2d2e;box-shadow:inset 3px 0 0 var(--acc)}
.ln .n{flex:0 0 auto;width:3.4em;padding-right:1em;text-align:right;color:#6e7681;user-select:none}.ln .t{flex:1 1 0;min-width:0;margin-right:12px;white-space:pre-wrap;overflow-wrap:anywhere;tab-size:4}
.kw{color:var(--kw)}.ctl{color:var(--ctl)}.str{color:var(--str)}.com{color:var(--com)}.num{color:var(--num)}.type{color:var(--type)}.fn{color:var(--fn)}.pp{color:var(--pp)}.cst{color:var(--cst)}
/* One bar for the title and the buttons: across the top, or down the side of a sideways phone.
   The slide or code gets the rest, so nothing ever lies over it. */
#bar{position:absolute;top:0;left:0;right:0;height:calc(56px + env(safe-area-inset-top));padding:env(safe-area-inset-top) 8px 0 12px;display:flex;align-items:center;gap:8px;background:#111}
#chip{flex:1 1 0;min-width:0;color:#ddd;font-size:14px;display:flex;gap:8px;align-items:center}
#where{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#chip .dot{flex:0 0 auto;width:8px;height:8px;border-radius:50%;background:#3fb950}#chip.off .dot{background:#d29922}
#tools{flex:0 0 auto;display:flex;gap:6px}
#panes.turned #p-main img{inset:auto;left:50%;top:50%;width:calc(100vh - 56px - env(safe-area-inset-top));width:calc(100dvh - 56px - env(safe-area-inset-top));height:100vw;transform:translate(-50%,-50%) rotate(90deg)}
.round{width:44px;height:44px;border-radius:50%;border:1px solid rgba(255,255,255,.18);background:rgba(20,20,20,.72);color:#fff;font-size:18px;display:flex;align-items:center;justify-content:center}
#modeBtn{position:absolute;right:max(12px,env(safe-area-inset-right));bottom:max(12px,env(safe-area-inset-bottom));display:none;width:auto;padding:0 14px;border-radius:22px;gap:6px;font-size:14px;font-weight:600}
#modeMenu{position:absolute;right:max(12px,env(safe-area-inset-right));bottom:calc(max(12px,env(safe-area-inset-bottom)) + 52px);display:none;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:6px;min-width:210px}
#modeMenu button{background:transparent;border:0;color:var(--fg);text-align:left;padding:12px;border-radius:8px;min-height:44px}
#modeMenu button[aria-checked=true]{background:#094771}
#invite{position:absolute;left:50%;bottom:max(16px,env(safe-area-inset-bottom));transform:translate(-50%,140%);transition:transform .28s ease;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;width:min(520px,calc(100% - 24px));box-shadow:0 8px 30px rgba(0,0,0,.5)}
#invite.on{transform:translate(-50%,0)}#invite .row{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}#invite .row .btn{flex:1}
#invite .bar{height:3px;background:var(--acc);border-radius:2px;margin-top:10px;transform-origin:left}
#sheet{position:absolute;left:0;right:0;bottom:0;max-height:70%;overflow:auto;background:#1b1b1b;border-top:1px solid var(--line);border-radius:14px 14px 0 0;padding:14px 16px 24px;display:none}
#sheet h2{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);margin:14px 0 6px}
#sheet pre{margin:0;white-space:pre-wrap;font:13px/1.5 Cascadia Mono,Consolas,monospace}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left}
#poll{position:absolute;left:max(10px,env(safe-area-inset-left));bottom:max(10px,env(safe-area-inset-bottom));width:min(420px,calc(100% - 20px));max-height:70%;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;display:none}
#poll h2{font-size:12px;text-transform:uppercase;color:var(--mut);margin:0 0 6px}
.opt{display:block;width:100%;text-align:left;margin:6px 0;background:transparent;color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:10px;min-height:44px}
#poll input{padding:8px;border-radius:8px;border:1px solid var(--line);background:#111;color:var(--fg)}#poll form{display:flex;gap:6px}#poll form button{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:8px 12px}
.bar{height:18px;background:var(--acc);border-radius:3px}
@media (orientation:landscape){
 #bar{left:auto;bottom:0;width:calc(64px + env(safe-area-inset-right));height:auto;padding:8px env(safe-area-inset-right) 8px 0;flex-direction:column}
 #chip{flex:0 0 auto;max-width:60px;flex-direction:column;gap:4px;font-size:12px;text-align:center}#where{white-space:normal;overflow-wrap:anywhere}#ttl{display:none}
 #tools{flex-direction:column}#panes{inset:0 calc(64px + env(safe-area-inset-right)) 0 env(safe-area-inset-left)}
 #modeBtn,#modeMenu{right:calc(76px + env(safe-area-inset-right))}}
#rotate{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:var(--card);border-radius:12px;padding:10px 14px;font-size:13px;display:none;pointer-events:none}
</style></head><body>
<div id="login"><div class="box">
<h1>Classroom companion</h1><div class="mut">See the lecturer's slides and code on your phone.</div>
<form id="f"><input id="pin" inputmode="numeric" autocomplete="off" maxlength="6" pattern="[0-9]{6}" aria-label="6-digit PIN" placeholder="PIN">
<button class="btn" type="submit">Join</button></form><p class="err" id="err" role="alert"></p>
<p class="mut">Enter the PIN shown on the screen (6 digits). Nothing about you is stored unless you send in code: your browser gets a random session key that is forgotten when the lecturer stops sharing.</p>
</div></div>
<div id="app" aria-live="polite">
 <div id="panes" class="m-main">
  <div class="pane" id="p-main"></div>
  <div class="pane" id="p-second"></div>
 </div>
 <div id="bar"><div id="chip"><span class="dot"></span><span id="where"><span id="pos">Connecting…</span><span id="ttl"></span></span></div>
 <div id="tools"><button class="round" id="moreBtn" aria-label="Notes and results" hidden>i</button><button class="round" id="fsBtn" aria-label="Bigger slide"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M2 6V2h4M12 2h4v4M16 12v4h-4M6 16H2v-4"/></svg></button></div></div>
 <button class="round" id="modeBtn" aria-haspopup="true" aria-expanded="false"></button>
 <div id="modeMenu" role="menu"></div>
 <div id="invite" role="dialog" aria-live="assertive"><div id="inviteText"></div>
  <div class="row"><button class="btn" id="invSplit"></button><button class="btn ghost" id="invOnly"></button><button class="btn ghost" id="invNo">Not now</button></div>
  <div class="bar" id="inviteBar"></div></div>
 <div id="rotate">Turn your phone sideways for a bigger slide</div>
 <section id="poll"></section>
 <div id="sheet"><button class="btn ghost" id="sheetClose" style="float:right">Close</button>
  <div id="sec-notes"><h2>Notes</h2><pre id="notes"></pre></div>
  <div id="sec-eq"><h2>Equations (LaTeX)</h2><pre id="eq"></pre></div>
  <div id="sec-bench"><h2>Benchmark results</h2><table><thead><tr><th>Implementation</th><th>n</th><th>Median</th></tr></thead><tbody id="bench"></tbody></table></div>
 </div>
</div>
<script>
let token=null,ver='',S={},mode='main',chosen={},lastSecond='',inviteTimer=0,pollDelay=700;
const $=id=>document.getElementById(id);
const NAMES={slides:'slides',code:'code',whiteboard:'whiteboard',image:'image'};
const frames={slide:{v:-1,url:'',busy:false},board:{v:-1,url:'',busy:false}};
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}

/* ---------- join, full screen, landscape ---------- */
async function goFull(){const d=document.documentElement;try{if(!document.fullscreenElement&&d.requestFullscreen){await d.requestFullscreen({navigationUI:'hide'});}}catch(e){}
 try{if(screen.orientation&&screen.orientation.lock){await screen.orientation.lock('landscape');return true;}}catch(e){}return false;}
/* A page cannot turn an iPhone's screen, and some phones refuse: then the slide itself turns. */
let turned=false;
function turn(on){on=on&&(!S.second||mode==='main');if(on!==turned){turned=on;layout();}}
$('fsBtn').onclick=async()=>{if(turned||(document.fullscreenElement&&innerWidth>innerHeight)){turn(false);if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});return;}
 /* Some phones say yes and stay upright: look at the screen, not at the answer. */
 if(await goFull())await new Promise(r=>setTimeout(r,350));if(innerHeight>innerWidth)turn(true);};
async function join(){$('err').textContent='';
 try{const r=await fetch('/auth',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin:$('pin').value})});
  const j=await r.json();if(!r.ok){$('err').textContent=j.error||'Could not join.';return;}
  token=j.token;$('login').style.display='none';$('app').style.display='block';tick();}
 catch(x){$('err').textContent='The lecturer is not sharing right now.';}}
$('f').onsubmit=e=>{e.preventDefault();goFull();join();};
/* The QR code puts the PIN after the #, which a phone never sends; clear it, then join. */
function pinFromQr(){const m=location.hash.match(/^#p=(\d{6})$/);if(!m)return;history.replaceState(null,'',location.pathname);$('pin').value=m[1];if(!token)join();}
addEventListener('hashchange',pinFromQr);

/* ---------- code colouring (VS Code Dark+ colours) ---------- */
const W=s=>new Set(s.split(' '));
const LANG={
 c:{ctl:W('if else for while do switch case default break continue return goto try catch throw'),
    kw:W('struct union enum typedef static const extern volatile register inline sizeof class public private protected virtual template typename namespace using new delete this operator friend explicit constexpr nullptr true false auto noexcept override final mutable NULL'),
    type:W('int char float double void long short signed unsigned bool size_t ssize_t int8_t uint8_t int16_t uint16_t int32_t uint32_t int64_t uint64_t FILE std string vector map'),hash:'pp',line:'//'},
 py:{ctl:W('if elif else for while break continue return try except finally raise with yield pass match case'),
    kw:W('def class lambda import from as global nonlocal in is not and or del assert async await None True False self cls'),
    type:W('int float str list dict set tuple bool bytes object range len print type enumerate zip sorted min max sum open super isinstance'),hash:'com',line:''},
 js:{ctl:W('if else for while do switch case default break continue return try catch finally throw yield await'),
    kw:W('function const let var class extends new this super import export from as of in instanceof typeof void delete null undefined true false async static public private protected interface enum package fn func impl struct mut pub use mod match loop nil def val'),
    type:W('int long short byte char float double boolean bool string String Object Integer void number any unknown never i32 i64 u8 u32 u64 f32 f64 usize'),hash:'',line:'//'}};
const LANG_OF={c:'c',h:'c',cpp:'c',cc:'c',cxx:'c',hpp:'c',hh:'c',ino:'c',py:'py',pyw:'py',js:'js',mjs:'js',ts:'js',tsx:'js',jsx:'js',java:'js',cs:'js',go:'js',rs:'js',kt:'js',swift:'js',php:'js'};
const TOK=/(\/\*[\s\S]*?(?:\*\/|$))|("{3}[\s\S]*?(?:"{3}|$)|'{3}[\s\S]*?(?:'{3}|$))|("(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?)|(\/\/[^\n]*)|(#[^\n]*)|(\b(?:0[xX][\da-fA-F_]+|\d[\d_]*\.?\d*(?:[eE][+-]?\d+)?)[uUlLfFjJ]*\b)|([A-Za-z_$][\w$]*)|(\n)|([^\w\s"'`#\/]+|\/|[^\S\n]+)/g;
function highlight(code,lang){
 const L=LANG[LANG_OF[lang]]||{ctl:new Set(),kw:new Set(),type:new Set(),hash:'',line:'//'};
 const lines=[[]];let m,lineStart=true;TOK.lastIndex=0;
 const push=(text,cls)=>{const parts=text.split('\n');parts.forEach((p,i)=>{if(i>0)lines.push([]);if(p)lines[lines.length-1].push([p,cls]);});};
 while((m=TOK.exec(code))!==null){
  if(m[0]==='')break;const t=m[0];let cls='';
  if(m[1])cls=(L.line?'com':'');
  else if(m[2])cls=(LANG_OF[lang]==='py'?'str':'');
  else if(m[3])cls='str';
  else if(m[4])cls=(L.line==='//'?'com':'');
  else if(m[5])cls=(L.hash==='pp'&&lineStart?'pp':(L.hash==='com'?'com':''));
  else if(m[6])cls='num';
  else if(m[7]){if(L.ctl.has(t))cls='ctl';else if(L.kw.has(t))cls='kw';else if(L.type.has(t))cls='type';
   else{const rest=code.slice(TOK.lastIndex).match(/^\s*\(/);if(rest)cls='fn';else if(/^[A-Z][A-Z0-9_]{1,}$/.test(t))cls='cst';else if(/^[A-Z]/.test(t)&&LANG_OF[lang])cls='type';}}
  push(t,cls);
  if(m[8])lineStart=true;else if(!/^[ \t]+$/.test(t))lineStart=false;}
 return lines;}
function renderCode(box,s){
 box.textContent='';const wrap=el('div','code');const file=el('div','file',s.file||'Code');wrap.appendChild(file);
 const lines=highlight(s.code||'',(s.language||'').toLowerCase());const frag=document.createDocumentFragment();
 lines.forEach((parts,i)=>{const row=el('div','ln');if(i+1===s.code_line)row.classList.add('cur');row.appendChild(el('span','n',String(i+1)));
  const t=el('span','t');parts.forEach(([text,cls])=>{t.appendChild(cls?el('span',cls,text):document.createTextNode(text));});
  /* A long line goes on under its own beginning, a little further in. */
  const lead=(t.textContent.match(/^[ \t]*/)[0].replace(/\t/g,'    ').length);const hang=Math.min(lead,12)+2;t.style.paddingLeft=hang+'ch';t.style.textIndent='-'+hang+'ch';
  row.appendChild(t);frag.appendChild(row);});
 wrap.appendChild(frag);box.appendChild(wrap);return wrap;}

/* ---------- surfaces ---------- */
function frameName(surface){return surface==='slides'?'slide':(surface==='whiteboard'||surface==='image')?'board':'';}
async function loadFrame(name){const f=frames[name],want=(S.frames||{})[name];if(want==null||want===f.v||f.busy)return;f.busy=true;
 try{const r=await fetch('/frame/'+name,{headers:{'X-PW-Token':token}});if(r.status===200){const b=await r.blob();const u=URL.createObjectURL(b);
   const old=f.url;f.url=u;f.v=want;document.querySelectorAll('img[data-frame="'+name+'"]').forEach(i=>{i.src=u;i.style.display='block';});if(old)setTimeout(()=>URL.revokeObjectURL(old),2000);}}
 catch(e){}finally{f.busy=false;}
 if((S.frames||{})[name]!==f.v)setTimeout(()=>loadFrame(name),50);}
function fillPane(pane,surface){
 if(surface==='code'){const sig=(S.file||'')+'\u0000'+(S.code||'')+'\u0000'+S.code_line;
  if(pane.dataset.surface==='code'&&pane.dataset.sig===sig)return;const prevScroll=pane.firstChild&&pane.dataset.surface==='code'?pane.firstChild.scrollTop:null;
  pane.dataset.surface='code';pane.dataset.sig=sig;
  if(!S.code){pane.textContent='';pane.appendChild(el('div','msg','No code is shared right now.'));return;}
  const wrap=renderCode(pane,S);const cur=wrap.querySelector('.cur');
  if(cur&&S.code_line!==+pane.dataset.line){pane.dataset.line=S.code_line;cur.scrollIntoView({block:'center'});}else if(prevScroll!=null){wrap.scrollTop=prevScroll;}return;}
 if(pane.dataset.surface===surface)return;pane.dataset.surface=surface;pane.dataset.sig='';pane.textContent='';
 const fn=frameName(surface);
 if(!fn){pane.appendChild(el('div','msg',surface?'':'Waiting for the lecturer…'));return;}
 const img=el('img');img.alt=surface==='slides'?'Current slide':'Lecturer’s '+surface;img.dataset.frame=fn;
 if(frames[fn].url){img.src=frames[fn].url;img.style.display='block';}pane.appendChild(img);
 pane.appendChild(el('div','msg',frames[fn].url?'':'Loading…'));img.onload=()=>{const m=pane.querySelector('.msg');if(m)m.remove();};}

/* ---------- modes: main only / split / second only ---------- */
function labelFor(sec){return NAMES[sec]||sec;}
function setMode(m,remember){mode=m;if(remember&&S.second)chosen[S.second]=m;layout();buildMenu();}
function layout(){const has=!!S.second;const m=has?mode:'main';
 $('panes').className='m-'+m+(turned&&m==='main'?' turned':'');fillPane($('p-main'),S.view||'');if(has)fillPane($('p-second'),S.second);
 $('modeBtn').style.display=has?'flex':'none';
 const sec=labelFor(S.second),mainName=S.view==='slides'?'Slides':labelFor(S.view||'');$('modeBtn').textContent=m==='split'?mainName+' + '+sec:m==='second'?sec[0].toUpperCase()+sec.slice(1)+' only':mainName+' only';
 const portrait=innerHeight>innerWidth;$('rotate').style.display=(portrait&&m==='main'&&S.view==='slides'&&!sessionStorage.rotHint)?'block':'none';
 if(portrait&&m==='main'&&S.view==='slides'&&!sessionStorage.rotHint){sessionStorage.rotHint='1';setTimeout(()=>{$('rotate').style.display='none';},2600);}}
function buildMenu(){const menu=$('modeMenu');menu.textContent='';if(!S.second)return;const sec=labelFor(S.second);
 const main=S.view==='slides'?'Slides':labelFor(S.view);
 [['split',main+' + '+sec+' side by side'],['second',sec[0].toUpperCase()+sec.slice(1)+' only'],['main',main+' only']].forEach(([k,t])=>{
  const b=el('button','',t);b.setAttribute('role','menuitemradio');b.setAttribute('aria-checked',String(mode===k));
  b.onclick=()=>{setMode(k,true);toggleMenu(false);};menu.appendChild(b);});}
function toggleMenu(on){$('modeMenu').style.display=on?'flex':'none';$('modeBtn').setAttribute('aria-expanded',String(on));}
$('modeBtn').onclick=e=>{e.stopPropagation();toggleMenu($('modeMenu').style.display!=='flex');};
document.addEventListener('pointerdown',e=>{if(!$('modeMenu').contains(e.target)&&e.target!==$('modeBtn'))toggleMenu(false);});

/* ---------- invitation: appears when the lecturer opens a second view, gone after 2 s ---------- */
const INVITE_MS=2000;
function hideInvite(){clearTimeout(inviteTimer);inviteTimer=0;$('invite').classList.remove('on');}
function invite(sec){const name=labelFor(sec);const main=S.view==='slides'?'slides':labelFor(S.view);
 $('inviteText').textContent='The lecturer is showing '+(sec==='code'?'code':'the '+name)+' next to the '+main+'.';
 $('invSplit').textContent='Side by side';$('invOnly').textContent=name[0].toUpperCase()+name.slice(1)+' only';
 const bar=$('inviteBar');bar.style.transition='none';bar.style.transform='scaleX(1)';
 $('invite').classList.add('on');void bar.offsetWidth;bar.style.transition='transform '+INVITE_MS+'ms linear';bar.style.transform='scaleX(0)';
 clearTimeout(inviteTimer);inviteTimer=setTimeout(hideInvite,INVITE_MS);}
$('invite').addEventListener('pointerdown',()=>{clearTimeout(inviteTimer);const bar=$('inviteBar');bar.style.transition='none';bar.style.transform='scaleX(0)';});
$('invSplit').onclick=()=>{setMode('split',true);hideInvite();};
$('invOnly').onclick=()=>{setMode('second',true);hideInvite();};
$('invNo').onclick=()=>{setMode('main',true);hideInvite();};

/* ---------- notes / equations / benchmarks sheet ---------- */
$('moreBtn').onclick=()=>{$('sheet').style.display='block';};$('sheetClose').onclick=()=>{$('sheet').style.display='none';};
function renderSheet(s){$('notes').textContent=s.notes||'';$('sec-notes').hidden=!s.notes;$('eq').textContent=(s.equations||[]).join('\n');$('sec-eq').hidden=!(s.equations||[]).length;
 const tb=$('bench');tb.textContent='';(s.benchmarks||[]).forEach(b=>{const tr=el('tr');b.forEach(c=>tr.appendChild(el('td','',c)));tb.appendChild(tr);});
 $('sec-bench').hidden=!(s.benchmarks||[]).length;const any=!!(s.notes||(s.equations||[]).length||(s.benchmarks||[]).length);$('moreBtn').hidden=!any;if(!any)$('sheet').style.display='none';}

/* ---------- state ---------- */
function render(s){const prevSecond=S.second||'';S=s;S.code=s.code||'';
 if(!s.view&&s.slide_count)S.view='slides';
 document.title=s.deck?s.deck+' — Classroom':'Classroom companion';
 $('pos').textContent=s.slide_count?(s.slide_index+'\u00a0/\u00a0'+s.slide_count):'Live';$('ttl').textContent=s.slide_count?(s.slide_title?' · '+s.slide_title:''):(s.deck?' · '+s.deck:'');
 if(S.second!==prevSecond){hideInvite();
  if(S.second){mode=chosen[S.second]||'main';if(!chosen[S.second])invite(S.second);}else{mode='main';toggleMenu(false);}}
 layout();buildMenu();renderSheet(s);
 Object.keys(frames).forEach(loadFrame);
 if(window.renderExtra)window.renderExtra(s.extra||{});}
async function tick(){if(!token)return;
 try{const r=await fetch('/state',{headers:{'X-PW-Token':token}});
  if(r.status===401){token=null;$('app').style.display='none';$('login').style.display='flex';$('err').textContent='Sharing restarted. Enter the new PIN.';return;}
  if(!r.ok)throw new Error('HTTP '+r.status);const s=await r.json();$('chip').classList.remove('off');
  const v=JSON.stringify([s.version,s.frames,s.view,s.second,s.code_line,s.extra||{}]);if(v!==ver){ver=v;render(s);}}
 catch(x){$('chip').classList.add('off');$('pos').textContent='Reconnecting…';$('ttl').textContent='';}
 setTimeout(tick,document.hidden?3000:pollDelay);}
addEventListener('resize',()=>{if(innerWidth>innerHeight)turn(false);if(token)layout();});
/*EXTRA*/
pinFromQr();
</script></body></html>
"""


def render_page(extra_js: str = "") -> str:
    """The page; P3-25 injects its poll UI script at the marker."""
    return PAGE.replace("/*EXTRA*/", extra_js)
