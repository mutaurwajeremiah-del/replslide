"""Poll service (P3-25): runs one poll at a time over Classroom Share (P3-24). Qt-free.

Votes arrive on server threads; the poll object is thread-safe and the UI is told through
``gui_dispatch``. Only aggregate results are ever saved (optional, ``.pw/poll_results.jsonl``).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from core.atomicio import atomic_write_text
from domain.polls import Poll, PollError, PollResults, public_view, results_record

_log = logging.getLogger(__name__)
VOTE_ROUTE = "/poll/vote"

POLL_JS = r"""
let pollVoted={},pollDraft={};
window.renderExtra=function(x){const p=x.poll,box=document.getElementById('poll');
 const ae=document.activeElement,hadFocus=!!(ae&&ae.id==='poll-ans');box.textContent='';
 if(!p||!p.id){box.style.display='none';return;}box.style.display='block';
 const h=document.createElement('h2');h.textContent=p.kind;box.appendChild(h);
 const q=document.createElement('div');q.textContent=p.question;q.style.fontWeight='600';box.appendChild(q);
 const msg=document.createElement('p');msg.className='mut';box.appendChild(msg);
 if(p.revealed&&p.counts){const t=Math.max(1,p.total);p.counts.forEach(c=>{const row=document.createElement('div');
   const lab=document.createElement('div');lab.textContent=c[0]+' — '+c[1];row.appendChild(lab);
   const bar=document.createElement('div');bar.className='bar';bar.style.width=Math.round(100*c[1]/t)+'%';row.appendChild(bar);box.appendChild(row);});
   msg.textContent=p.total+' answers';return;}
 if(!p.open){msg.textContent='Voting has closed.';return;}
 if(pollVoted[p.id]){msg.textContent='Answer sent. Results appear when the lecturer shows them.';return;}
 async function send(ans){try{const r=await fetch('/poll/vote',{method:'POST',headers:{'Content-Type':'application/json','X-PW-Token':token},
   body:JSON.stringify({poll:p.id,answer:ans})});const j=await r.json();if(r.ok||r.status===409){pollVoted[p.id]=true;}
   msg.textContent=r.ok?'Answer sent. Results appear when the lecturer shows them.':(j.error||'Could not send.');}catch(e){msg.textContent='Could not send.';}}
 if(p.options.length){p.options.forEach((o,i)=>{const b=document.createElement('button');b.className='opt';b.textContent=o;b.onclick=()=>send(i);box.appendChild(b);});}
 else{const f=document.createElement('form');const inp=document.createElement('input');inp.id='poll-ans';inp.maxLength=80;inp.setAttribute('aria-label','Your answer');
   inp.value=pollDraft[p.id]||'';inp.oninput=()=>{pollDraft[p.id]=inp.value;};
   const b=document.createElement('button');b.textContent='Send';f.appendChild(inp);f.appendChild(b);f.onsubmit=e=>{e.preventDefault();send(inp.value);};box.appendChild(f);
   if(hadFocus){inp.focus();inp.setSelectionRange(inp.value.length,inp.value.length);}}
 msg.textContent='Anonymous: only the totals are shown.';};
"""


@dataclass(frozen=True)
class PollViewState:
    results: Optional[PollResults] = None
    saved_to: str = ""


class PollService:
    def __init__(self, share, publish: Callable[[object], None], gui_dispatch: Callable[[Callable[[], None]], None],
                 results_path: Callable[[], Optional[Path]], now_iso: Callable[[], str] = lambda: datetime.now().astimezone().isoformat(timespec="minutes")) -> None:
        self._share = share
        self._publish = publish
        self._dispatch = gui_dispatch
        self._path = results_path
        self._now = now_iso
        self.poll: Optional[Poll] = None
        share.extra_snapshot = lambda: {"poll": public_view(self.poll)}
        share.post_hook = self._post
        share.extra_post_routes = frozenset({VOTE_ROUTE})

    # ------------------------------------------------------------------ lecturer
    def start(self, question: str, kind: str = "predict", options: Sequence[str] = ()) -> Poll:
        if not self._share.active:
            raise PollError(409, "Start Classroom Share first, so students can answer.")
        self.end()
        self.poll = Poll(question, kind, tuple(options))
        self._announce()
        return self.poll

    def close(self) -> None:
        if self.poll is not None:
            self.poll.close()
            self._announce()

    def reveal(self, on: bool = True) -> None:
        if self.poll is not None:
            self.poll.reveal(on)
            self._announce()

    def end(self) -> None:
        if self.poll is not None:
            self.poll.close()
            self.poll.forget_devices()
            self.poll = None
            self._announce()

    def save_results(self) -> Optional[Path]:
        """Optional: append the aggregate (no identities) to .pw/poll_results.jsonl."""
        if self.poll is None:
            return None
        path = self._path()
        if path is None:
            return None
        rec = json.dumps(results_record(self.poll.results(), self._now()), ensure_ascii=False)
        old = path.read_text(encoding="utf-8") if path.is_file() else ""
        if old and not old.endswith("\n"):
            old += "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, old + rec + "\n")
        self._publish(PollViewState(self.poll.results(), str(path)))
        return path

    def view_state(self) -> PollViewState:
        return PollViewState(self.poll.results() if self.poll else None)

    def _announce(self) -> None:
        self._publish(self.view_state())
        try:
            self._share.refresh()
        except Exception:
            _log.debug("share refresh after poll change failed", exc_info=True)

    # ------------------------------------------------------------------ students (server threads)
    def _post(self, path: str, body: dict, token: str):
        if path != VOTE_ROUTE:
            return 404, {"error": "Not found"}
        poll = self.poll
        if poll is None or str(body.get("poll", "")) != poll.id:
            return 409, {"error": "This poll has ended."}
        try:
            poll.vote(token, body.get("answer"))
        except PollError as exc:
            return exc.code, {"error": str(exc)}
        self._dispatch(lambda: self._publish(self.view_state()))
        return 200, {"ok": True}
