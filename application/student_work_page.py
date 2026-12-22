"""The phone side of R3-7: a "Send code" sheet and the quiz card on the Classroom Share page.

Like the rest of the page it writes with textContent only. The quiz card is redrawn only when
the question changes, never on each second of the timer, so a tap is not lost to a redraw."""
from __future__ import annotations

STUDENT_WORK_JS = r"""
(()=>{
const css=document.createElement('style');css.textContent=`
#sendBtn{width:auto;padding:0 14px;border-radius:22px;font-size:14px;font-weight:600;background:var(--acc);border:0;display:none}
.sending #chip{max-width:calc(100% - 232px)}.sending #pos{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#hand{position:absolute;inset:0;background:#1b1b1b;display:none;flex-direction:column;gap:8px;padding:max(12px,env(safe-area-inset-top)) max(14px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left));overflow:auto;z-index:5}
#hand h2{font-size:17px;margin:0;flex:1}#hand .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
#hand label{font-size:13px;color:var(--mut);flex:1 1 150px}
#hand input[type=text]{display:block;width:100%;margin-top:3px;padding:10px;min-height:44px;border-radius:8px;border:1px solid var(--line);background:#111;color:var(--fg)}
#hand textarea{flex:1 1 auto;min-height:160px;width:100%;resize:none;border-radius:8px;border:1px solid var(--line);background:var(--code-bg);color:var(--txt);font:14px/1.5 Cascadia Mono,Consolas,ui-monospace,Menlo,monospace;padding:10px;white-space:pre;overflow:auto}
#quiz{position:absolute;left:max(10px,env(safe-area-inset-left));bottom:max(10px,env(safe-area-inset-bottom));width:min(420px,calc(100% - 20px));max-height:78%;overflow:auto;background:#1e1e1e;z-index:3;border:1px solid var(--line);border-radius:14px;padding:12px 14px;display:none}
#quiz h2{font-size:12px;text-transform:uppercase;color:var(--mut);margin:0 0 6px}#quiz .right{border-color:#3fb950}`;
document.head.appendChild(css);
const app=$('app'),tools=$('tools');
const keep=(k,v)=>{try{if(v===undefined)return sessionStorage[k]||'';sessionStorage[k]=v;}catch(e){}return '';};

/* ---------- send code ---------- */
let submit=null,edited=false;
const sendBtn=el('button','round','Send code');sendBtn.id='sendBtn';tools.insertBefore(sendBtn,tools.firstChild);
const hand=el('form');hand.id='hand';hand.setAttribute('aria-label','Send code to the lecturer');
const head=el('div','row');head.appendChild(el('h2','','Send your code'));const shut=el('button','btn ghost','Close');shut.type='button';head.appendChild(shut);hand.appendChild(head);
const field=(text,id,value,max)=>{const l=el('label','',text),i=el('input');i.type='text';i.id=id;i.value=value;i.maxLength=max;i.autocomplete='off';i.spellcheck=false;i.autocapitalize='off';l.appendChild(i);return [l,i];};
const [nameL,nameI]=field('Your name','hand-name',keep('pwName'),48);nameI.autocapitalize='words';
const [fileL,fileI]=field('File name','hand-file',keep('pwFile'),64);
const names=el('div','row');names.appendChild(nameL);names.appendChild(fileL);hand.appendChild(names);
const code=el('textarea');code.id='hand-code';code.value=keep('pwCode');code.spellcheck=false;code.setAttribute('autocapitalize','off');code.setAttribute('autocomplete','off');code.setAttribute('aria-label','Your code');code.placeholder='Type or paste your code here';hand.appendChild(code);
const acts=el('div','row');const start=el('button','btn ghost','Start from the lecturer’s code');start.type='button';
const pick=el('button','btn ghost','Choose a file');pick.type='button';const picker=el('input');picker.type='file';picker.accept='.py,.c,.cpp,.h,.hpp,.java,.js,.txt';picker.hidden=true;
const go=el('button','btn','Send');go.type='submit';[start,pick,picker,go].forEach(b=>acts.appendChild(b));hand.appendChild(acts);
const note=el('div','mut','Your name and code are saved on the lecturer’s computer.');note.id='hand-note';note.setAttribute('role','status');hand.appendChild(note);
app.appendChild(hand);
const say=(t,bad)=>{note.textContent=t;note.className=bad?'err':'mut';};
sendBtn.onclick=()=>{hand.style.display='flex';try{screen.orientation.unlock();}catch(e){}
 if(!fileI.value)fileI.value=(S.file||'').split('/').pop()||(submit&&submit.suggest)||'answer.txt';start.hidden=!S.code;};
shut.onclick=()=>{hand.style.display='none';};
code.oninput=()=>{edited=true;keep('pwCode',code.value);};
nameI.oninput=()=>keep('pwName',nameI.value);fileI.oninput=()=>keep('pwFile',fileI.value);
const put=(text,name)=>{if(code.value.trim()&&edited&&!confirm('Replace the code you typed?'))return;
 code.value=text;edited=false;keep('pwCode',text);if(name){fileI.value=name;keep('pwFile',name);}};
start.onclick=()=>put(S.code||'',(S.file||'').split('/').pop());
pick.onclick=()=>picker.click();
picker.onchange=async()=>{const f=picker.files[0];picker.value='';if(!f)return;
 if(f.size>32768){say('That file is bigger than 32 KB.',true);return;}put(await f.text(),f.name);};
hand.onsubmit=async e=>{e.preventDefault();if(!submit)return;
 if(!code.value.trim()){say('Type or paste your code first.',true);return;}
 if(new TextEncoder().encode(code.value).length>32768){say('Your code is bigger than 32 KB.',true);return;}
 go.disabled=true;say('Sending…');
 try{const r=await fetch('/submit/code',{method:'POST',headers:{'Content-Type':'application/json','X-PW-Token':token},
   body:JSON.stringify({session_code:submit.session,student_id:nameI.value.trim()||'anonymous',filename:fileI.value.trim(),code:code.value})});
  const j=await r.json();if(r.ok){edited=false;say('Sent. Your lecturer has it. You can change it and send again.');}else say(j.error||'Could not send.',true);}
 catch(x){say('Could not send. Check that you are still on the class network.',true);}
 go.disabled=false;};

/* ---------- quiz ---------- */
const quiz=el('section');quiz.id='quiz';app.appendChild(quiz);const picked={};let shown='',timer=null;
function drawQuiz(q){const key=q.id+':'+q.index,mine=picked[key];quiz.textContent='';
 quiz.appendChild(el('h2','','Question '+(q.index+1)+' of '+q.total));const t=el('div','',q.question);t.style.fontWeight='600';quiz.appendChild(t);
 const msg=el('p','mut');timer=null;
 if(q.revealed){const top=Math.max(1,...q.counts);q.options.forEach((o,i)=>{const row=el('div'),ok=i===q.correct;
   row.appendChild(el('div','',(ok?'✓ ':'')+o+' — '+q.counts[i]+(mine===i?' (your answer)':'')));const b=el('div','bar');b.style.width=Math.round(100*q.counts[i]/top)+'%';if(ok)b.style.background='#3fb950';row.appendChild(b);quiz.appendChild(row);});
  if(q.correct>=0&&mine!==undefined)msg.textContent=mine===q.correct?'You got it right.':'The answer is '+q.options[q.correct]+'.';if(q.explanation)quiz.appendChild(el('p','',q.explanation));}
 else if(mine!==undefined)msg.textContent='Answer sent: '+q.options[mine]+'. Wait for the lecturer.';
 else if(!q.open)msg.textContent='This question has closed.';
 else{q.options.forEach((o,i)=>{const b=el('button','opt',o);b.onclick=async()=>{quiz.querySelectorAll('button').forEach(x=>{x.disabled=true;});
   try{const r=await fetch('/quiz/vote',{method:'POST',headers:{'Content-Type':'application/json','X-PW-Token':token},body:JSON.stringify({quiz:q.id,question_idx:q.index,answer:i})});
    const j=await r.json();if(r.ok){picked[key]=i;shown='';drawQuiz(q);}else{msg.textContent=j.error||'Could not send.';}}
   catch(e){msg.textContent='Could not send. Try again.';}
   if(picked[key]===undefined)quiz.querySelectorAll('button').forEach(x=>{x.disabled=false;});};quiz.appendChild(b);});
  timer=el('p','mut');quiz.appendChild(timer);}
 quiz.appendChild(msg);}

const before=window.renderExtra;
window.renderExtra=x=>{if(before)before(x);
 submit=x.submit||null;sendBtn.style.display=submit?'flex':'none';app.classList.toggle('sending',!!submit);go.disabled=!submit;
 if(!submit&&hand.style.display==='flex')say('The lecturer has stopped accepting code.',true);
 const q=x.quiz;if(!q||(x.poll&&x.poll.id)){quiz.style.display='none';if(!q)shown='';return;}
 quiz.style.display='block';const now=[q.id,q.index,q.open,q.revealed,q.revealed?q.counts:''].join('|');
 if(now!==shown){shown=now;drawQuiz(q);}
 if(timer)timer.textContent=q.remaining==null?'':q.remaining+' seconds left';};
})();
"""
