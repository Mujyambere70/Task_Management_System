'use strict';
async function taskRequest(path, body) {
  const options = body ? {
    method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':window.TF.csrf},
    body:JSON.stringify({...body,workspace_id:Number(document.querySelector('meta[name=workspace]').content)})
  } : {};
  const result=await fetch(path,options);
  const data=await result.json().catch(()=>null);
  if (!result.ok || !data) throw Error(data?.error || window.TF.strings['Network problem. Please try again.']);
  return data;
}
document.addEventListener('change',e=>{if(e.target.matches('[data-submit]')) e.target.form.submit()});
document.querySelectorAll('[data-print]').forEach(b=>b.onclick=()=>window.print());
document.querySelectorAll('[data-reload]').forEach(b=>b.onclick=()=>location.reload());
(()=>{
  const pool=document.querySelector('#rotation'), repeat=document.querySelector('select[name=repeat]');
  if(pool){
    const show=()=>pool.hidden=!repeat.value;
    show(); repeat.addEventListener('change',show);
    pool.addEventListener('change',e=>{
      const selected=pool.querySelectorAll('input:checked');
      if(e.target.checked){
        const prev=[...selected].filter(x=>x!==e.target).at(-1);
        (prev?.parentElement||pool.querySelector('legend')).after(e.target.parentElement);
      }else pool.append(e.target.parentElement);
      e.target.focus();
    });
  }
  const button=document.querySelector('#summarize');
  if(button)button.onclick=async()=>{
    const list=document.querySelector('#highlights');
    try{
      const data=await taskRequest('/api/v5/tasks/'+button.dataset.id+'/summary');
      list.replaceChildren(...data.items.map(text=>Object.assign(document.createElement('li'),{textContent:text})));
    }catch(error){list.textContent=error.message}
  };
  const box=document.querySelector('.v5-match');
  if(!box)return;
  const input=document.querySelector('input[name=title][maxlength="120"]');
  let generation=0;
  function refresh(){
    const seq=++generation, q=(input?.value??document.querySelector('h1').textContent).trim();
    box.hidden=true;
    if(q.length<3)return;
    setTimeout(async()=>{
      if(seq!==generation)return;
      try{
        const data=await taskRequest('/api/v5/tasks/similar?'+new URLSearchParams({q,exclude:box.dataset.id}));
        if(seq!==generation)return;
        box.replaceChildren(...data.items.map(item=>{
          const a=document.createElement('a');
          a.href='/tasks/'+item.id;
          a.textContent=box.dataset.prefix+' #'+item.id+' ('+item.score+'%) '+item.title;
          a.translate=false;
          return a;
        }));
        box.hidden=!data.items.length;
      }catch{box.hidden=true}
    },350);
  }
  input?.addEventListener('input',refresh);refresh();
})();
