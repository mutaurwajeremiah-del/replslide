"""The student-facing Classroom Share page (P3-24): one static HTML document with inline CSS
and JS, no external resources. It asks for the PIN, then polls ``/state`` and shows the slide
title, code, shared notes, equations (as LaTeX text) and benchmark results. Everything is
written with textContent (never innerHTML), so shared text can't inject markup.
"""
from __future__ import annotations

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Classroom companion</title>
<style>
:root{color-scheme:light dark;--bg:#1e1e1e;--fg:#d4d4d4;--mut:#8b8b8b;--acc:#3794ff;--line:#2b2b2b;--card:#252526}
@media (prefers-color-scheme:light){:root{--bg:#fff;--fg:#1f1f1f;--mut:#6b6b6b;--acc:#005fb8;--line:#e5e5e5;--card:#f8f8f8}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}
header{position:sticky;top:0;background:var(--bg);padding:10px 14px;border-bottom:1px solid var(--line)}
h1{font-size:16px;margin:0}.mut{color:var(--mut);font-size:13px}
main{padding:12px 14px;max-width:1100px;margin:auto}section{background:var(--card);border:1px solid var(--line);border-radius:6px;margin:0 0 12px;padding:10px 12px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut);margin:0 0 6px}
pre{margin:0;overflow:auto;font:13px/1.5 Cascadia Mono,Consolas,monospace;white-space:pre}
.notes{white-space:pre-wrap}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left}
input,button{font:inherit;padding:8px 10px;border-radius:4px;border:1px solid var(--line);background:transparent;color:var(--fg)}
button{background:var(--acc);border-color:var(--acc);color:#fff}.err{color:#d16969}#poll{display:none}
.opt{display:block;width:100%;text-align:left;margin:6px 0;background:transparent;color:var(--fg);border-color:var(--line)}
.opt[aria-pressed=true]{border-color:var(--acc);outline:2px solid var(--acc)}
.bar{height:18px;background:var(--acc);border-radius:3px}
</style></head><body>
<header><h1 id="title">Classroom companion</h1><div class="mut" id="sub">Read-only view of the lecturer's screen</div></header>
<main>
<section id="login"><h2>Enter the PIN shown on the screen</h2>
<form id="f"><input id="pin" inputmode="numeric" autocomplete="off" maxlength="6" pattern="[0-9]{6}" aria-label="6-digit PIN" placeholder="123456">
<button type="submit">Join</button></form><p class="err" id="err" role="alert"></p>
<p class="mut">Nothing about you is stored. Your browser gets a random session key that is forgotten when the lecturer stops sharing.</p></section>
<section id="poll" aria-live="polite"></section>
<div id="live" hidden>
<section id="sec-slide"><h2>Slide</h2><div id="slide"></div></section>
<section id="sec-code"><h2 id="codeh">Code</h2><pre id="code"></pre></section>
<section id="sec-notes"><h2>Notes</h2><div class="notes" id="notes"></div></section>
<section id="sec-eq"><h2>Equations (LaTeX)</h2><pre id="eq"></pre></section>
<section id="sec-bench"><h2>Benchmark results</h2><table><thead><tr><th>Implementation</th><th>n</th><th>Median</th></tr></thead><tbody id="bench"></tbody></table></section>
</div></main>
<script>
let token=null,ver=-1;const $=id=>document.getElementById(id);
function show(id,on){$(id).hidden=!on;}
$('f').onsubmit=async e=>{e.preventDefault();$('err').textContent='';
 try{const r=await fetch('/auth',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin:$('pin').value})});
 const j=await r.json();if(!r.ok){$('err').textContent=j.error||'Could not join.';return;}token=j.token;show('login',false);show('live',true);tick();}
 catch(x){$('err').textContent='The lecturer is not sharing right now.';}};
function render(s){
 $('title').textContent=s.deck?s.deck:'Classroom companion';
 $('slide').textContent=s.slide_count?('Slide '+s.slide_index+' of '+s.slide_count+(s.slide_title?' — '+s.slide_title:'')):'No slides shown';
 show('sec-slide',!!s.slide_count);$('codeh').textContent=s.file?('Code — '+s.file):'Code';$('code').textContent=s.code||'';show('sec-code',!!s.code);
 $('notes').textContent=s.notes||'';show('sec-notes',!!s.notes);$('eq').textContent=(s.equations||[]).join('\n');show('sec-eq',(s.equations||[]).length>0);
 const tb=$('bench');tb.textContent='';(s.benchmarks||[]).forEach(b=>{const tr=document.createElement('tr');b.forEach(c=>{const td=document.createElement('td');td.textContent=c;tr.appendChild(td);});tb.appendChild(tr);});
 show('sec-bench',(s.benchmarks||[]).length>0);if(window.renderExtra)window.renderExtra(s.extra||{});}
async function tick(){if(!token)return;try{const r=await fetch('/state',{headers:{'X-PW-Token':token}});
 if(r.status===401){token=null;show('live',false);show('login',true);$('err').textContent='Sharing restarted. Enter the new PIN.';return;}
 if(!r.ok)throw new Error('HTTP '+r.status);
 const s=await r.json();$('sub').textContent='Live · updated '+new Date().toLocaleTimeString();
 const v=s.version+':'+JSON.stringify(s.extra||{});if(v!==ver){ver=v;render(s);}}
 catch(x){$('sub').textContent='Waiting for the lecturer…';}setTimeout(tick,1500);}
/*EXTRA*/
</script></body></html>
"""


def render_page(extra_js: str = "") -> str:
    """The page; P3-25 injects its poll UI script at the marker."""
    return PAGE.replace("/*EXTRA*/", extra_js)
