"""Session replay export (P3-22): one self-contained offline HTML file (inline JS/CSS, no CDN).

``plan_export`` lists what will be included so the lecturer can preview it first. Only code
files and chapter markers are exported. Speaker/private notes are never recorded, and the
lecturer can untick any file in the preview.
"""
from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from domain.session_timeline import CHAPTER_KINDS, Delta, Marker, Session, Snap, fmt_t


@dataclass(frozen=True)
class ExportPlan:
    title: str
    session_id: str
    started: str
    duration_s: float
    files: tuple  # (name, n_edits, final_chars)
    chapters: tuple  # (t, kind, label)
    excluded: tuple = ()
    notes: str = "Private and speaker notes are never recorded, so they cannot be exported."

    def summary(self) -> list[str]:
        out = [f"Session {self.started or self.session_id} · {fmt_t(self.duration_s)}",
               f"{len(self.files)} file(s), {len(self.chapters)} chapter(s)"]
        out += [f"  • {n}: {e} edit(s), {c} characters at the end" for n, e, c in self.files]
        if self.excluded:
            out.append("Left out: " + ", ".join(self.excluded))
        out.append(self.notes)
        return out


def plan_export(session: Session, *, title: str = "Lecture replay", exclude: Iterable[str] = ()) -> ExportPlan:
    ex = set(exclude)
    files = []
    for f in session.files():
        if f in ex:
            continue
        edits = sum(1 for e in session.events if isinstance(e, Delta) and e.file == f)
        final = session.final_text(f) or ""
        files.append((f, edits, len(final)))
    chapters = tuple((c.t, c.kind, c.label) for c in session.chapters())
    return ExportPlan(title, session.id, session.started, session.duration, tuple(files), chapters, tuple(sorted(ex)))


def _payload(session: Session, plan: ExportPlan) -> dict:
    keep = {f for f, _e, _c in plan.files}
    events = []
    for e in session.events:
        if isinstance(e, Snap) and e.file in keep:
            events.append(["s", round(e.t, 3), e.file, e.text])
        elif isinstance(e, Delta) and e.file in keep:
            events.append(["d", round(e.t, 3), e.file, e.pos, e.removed, e.inserted])
        elif isinstance(e, Marker) and e.kind in CHAPTER_KINDS:
            events.append(["m", round(e.t, 3), e.kind, e.label])
    return {"title": plan.title, "started": plan.started, "duration": plan.duration_s,
            "files": [f for f, _e, _c in plan.files], "events": events}


def _script_json(obj) -> str:
    # Safe inside <script>: no "</script>", no U+2028/2029 surprises.
    return (json.dumps(obj, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


_CSS = """
:root{color-scheme:light dark;--bg:#1e1e1e;--fg:#d4d4d4;--mut:#8b8b8b;--acc:#3794ff;--line:#2b2b2b}
@media (prefers-color-scheme:light){:root{--bg:#ffffff;--fg:#1f1f1f;--mut:#6b6b6b;--acc:#005fb8;--line:#e5e5e5}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}
header{padding:12px 16px;border-bottom:1px solid var(--line)}h1{font-size:16px;margin:0}
.sub{color:var(--mut);font-size:12px}.wrap{display:flex;height:calc(100vh - 118px)}
aside{width:260px;border-right:1px solid var(--line);overflow:auto;padding:8px}
aside input{width:100%;padding:6px;margin-bottom:6px;background:transparent;color:var(--fg);border:1px solid var(--line);border-radius:4px}
.ch{padding:4px 6px;border-radius:4px;cursor:pointer}.ch:hover,.ch:focus{background:var(--line);outline:none}
.ch .t{color:var(--mut);font-variant-numeric:tabular-nums;margin-right:6px}.ch .k{color:var(--acc);font-size:11px;margin-right:4px}
main{flex:1;display:flex;flex-direction:column;min-width:0}
.bar{display:flex;gap:8px;align-items:center;padding:8px 16px;border-bottom:1px solid var(--line)}
.bar input[type=range]{flex:1}button,select{background:transparent;color:var(--fg);border:1px solid var(--line);border-radius:4px;padding:4px 10px}
button.primary{background:var(--acc);border-color:var(--acc);color:#fff}
pre{margin:0;flex:1;overflow:auto;padding:12px 16px;font:13px/1.5 Cascadia Mono,Consolas,monospace;white-space:pre}
.ln{color:var(--mut);user-select:none;display:inline-block;width:3.5em;text-align:right;margin-right:1em}
footer{padding:6px 16px;color:var(--mut);font-size:12px;border-top:1px solid var(--line)}
"""

_JS = r"""
const D = JSON.parse(document.getElementById('data').textContent);
const ev = D.events, times = [...new Set(ev.map(e=>e[1]))].sort((a,b)=>a-b);
const fileSel = document.getElementById('file'), slider = document.getElementById('t');
const code = document.getElementById('code'), clock = document.getElementById('clock');
const list = document.getElementById('chapters'), q = document.getElementById('q');
D.files.forEach(f=>{const o=document.createElement('option');o.textContent=f;fileSel.appendChild(o);});
slider.max = Math.max(0, times.length-1);
const fmt = s=>{s=Math.max(0,Math.floor(s));const m=Math.floor(s/60),x=s%60;return String(m).padStart(2,'0')+':'+String(x).padStart(2,'0');};
function textAt(file, t){let x=null;for(const e of ev){if(e[1]>t)break;if(e[2]!==file)continue;
  if(e[0]==='s')x=Array.from(String(e[3]));else if(e[0]==='d'&&x!==null){const p=e[3],r=e[4];
  if(!Number.isInteger(p)||!Number.isInteger(r)||p<0||r<0||p+r>x.length)break;
  x=x.slice(0,p).concat(Array.from(String(e[5])),x.slice(p+r));}}return x===null?null:x.join('');}
function render(){const t=times[+slider.value]||0;const x=textAt(fileSel.value,t);clock.textContent=fmt(t)+' / '+fmt(D.duration);
  code.innerHTML='';(x===null?['(not opened yet)']:x.split('\n')).forEach((l,i)=>{const s=document.createElement('span');s.className='ln';s.textContent=i+1;
  code.appendChild(s);code.appendChild(document.createTextNode(l+'\n'));});}
function seek(t){let i=times.findIndex(v=>v>=t);slider.value=i<0?times.length-1:i;render();}
function chapters(){list.innerHTML='';const f=q.value.toLowerCase();ev.filter(e=>e[0]==='m'&&(!f||e[3].toLowerCase().includes(f)||e[2].includes(f))).forEach(e=>{
  const d=document.createElement('div');d.className='ch';d.tabIndex=0;d.innerHTML='<span class="t"></span><span class="k"></span><span class="l"></span>';
  d.querySelector('.t').textContent=fmt(e[1]);d.querySelector('.k').textContent=e[2];d.querySelector('.l').textContent=e[3];
  d.onclick=()=>seek(e[1]);d.onkeydown=k=>{if(k.key==='Enter')seek(e[1]);};list.appendChild(d);});}
let timer=null;document.getElementById('play').onclick=function(){if(timer){clearInterval(timer);timer=null;this.textContent='Play';return;}
  this.textContent='Pause';timer=setInterval(()=>{if(+slider.value>=+slider.max){clearInterval(timer);timer=null;document.getElementById('play').textContent='Play';return;}slider.value=+slider.value+1;render();},120);};
slider.oninput=render;fileSel.onchange=render;q.oninput=chapters;slider.value=slider.max;chapters();render();
"""


def render_html(session: Session, plan: ExportPlan) -> str:
    title = html.escape(plan.title)
    sub = html.escape(f"Recorded {plan.started} · {fmt_t(plan.duration_s)}" if plan.started else fmt_t(plan.duration_s))
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{title}</title><style>{_CSS}</style></head><body>"
        f"<header><h1>{title}</h1><div class=\"sub\">{sub}</div></header>"
        "<div class=\"wrap\"><aside><input id=\"q\" placeholder=\"Search chapters\" aria-label=\"Search chapters\">"
        "<div id=\"chapters\" role=\"list\"></div></aside><main>"
        "<div class=\"bar\"><select id=\"file\" aria-label=\"File\"></select>"
        "<button id=\"play\" class=\"primary\">Play</button>"
        "<input id=\"t\" type=\"range\" min=\"0\" value=\"0\" aria-label=\"Time\"><span id=\"clock\"></span></div>"
        "<pre id=\"code\" aria-label=\"Code at the chosen time\"></pre></main></div>"
        "<footer>Offline replay exported from ReplSlide. Read-only.</footer>"
        f"<script id=\"data\" type=\"application/json\">{_script_json(_payload(session, plan))}</script>"
        f"<script>{_JS}</script></body></html>\n"
    )


def default_file_name(session: Session) -> str:
    stamp = (session.started or session.id)[:16].replace(":", "").replace("T", "_").replace("-", "")
    return f"lecture_replay_{stamp or 'session'}.html"
