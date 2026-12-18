'use strict';
(()=>{
  const dialog=document.querySelector('#capture'), get=s=>dialog.querySelector(s);
  const form=get('form'), rows=get('#rows'), status=get('[role=status]'), msg=status.dataset;
  const candidate=get('template').content, select=candidate.querySelector('[name=status]');
  const transcript=get('textarea'), preview=get('#preview'), mic=get('#dictate'), label=mic.textContent;
  let mode, recognition, token, generation=0;
  const column=key=>[...select.options].find(o=>(o.dataset.base||o.value)===key)?.value||select.value;
  dialog.querySelectorAll('[data-color]').forEach(s=>{
    s.replaceChildren(...[...select.options].map(o=>o.cloneNode(true)));s.value=column(s.dataset.status);
  });
  document.querySelectorAll('[data-capture]').forEach(b=>b.onclick=()=>{
    mode=b.dataset.capture;get('#scan').hidden=mode!=='scan';get('#meeting').hidden=mode!=='meeting';
    get('h2').textContent=b.textContent;status.textContent='';form.hidden=true;dialog.showModal();
  });
  get('#dismiss').onclick=()=>dialog.close();
  dialog.onclose=()=>{
    generation++;recognition?.abort();get('canvas').hidden=true;
    rows.replaceChildren();transcript.value='';get('#photo').value=get('#subtitle').value='';
  };
  get('#subtitle').onchange=async e=>{
    const f=e.target.files[0];
    try{
      if(!f || f.size>120000 || !/\.(txt|srt|vtt)$/i.test(f.name))throw Error();
      const text=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
      if(text.includes('\0')||text.length>40000)throw Error();
      transcript.value=text;status.textContent='';
    }catch{transcript.value='';status.textContent=msg.error}
  };
  mic.onclick=async()=>{
    if(recognition){recognition.stop();return}
    const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
    try{
      const language=document.documentElement.lang;
      if(!Speech?.available || !('processLocally' in Speech.prototype) ||
         await Speech.available({langs:[language],processLocally:true})!=='available')throw Error();
      if(!dialog.open)return;
      const r=recognition=new Speech();
      r.lang=language;r.processLocally=true;r.continuous=true;
      r.onresult=e=>{
        for(let i=e.resultIndex;i<e.results.length;i++)if(e.results[i].isFinal)transcript.value+=e.results[i][0].transcript+'\n';
      };
      r.onend=()=>{recognition=null;mic.textContent=label};
      r.onerror=()=>status.textContent=msg.local;
      r.start();mic.textContent=mic.dataset.stop;
    }catch{recognition=null;status.textContent=msg.local}
  };
  preview.onclick=async()=>{
    const seq=++generation;
    form.hidden=true;preview.disabled=true;rows.replaceChildren();status.textContent=msg.busy;
    try{
      const items=mode==='scan'?await scanNotes(dialog):(await taskRequest('/api/v5/meeting',{text:transcript.value})).items;
      if(seq!==generation)return;
      for(const item of items){
        const row=candidate.firstElementChild.cloneNode(true);
        for(const field of row.querySelectorAll('[name]')){
          field.value=field.name==='status'?(mode==='scan'?item.status:column(item.status)):item[field.name]||(field.name==='priority'?'medium':'');
        }
        row.querySelector('button').onclick=()=>{row.remove();form.hidden=!rows.children.length};
        rows.append(row);
      }
      token=crypto.randomUUID();
      form.hidden=!items.length;status.textContent=items.length?'':msg.empty;
    }catch{status.textContent=msg.error}
    finally{preview.disabled=false}
  };
  form.onsubmit=async e=>{
    e.preventDefault();
    const items=[...rows.children].map(row=>{
      const data=Object.fromEntries([...row.querySelectorAll('[name]')].map(f=>[f.name,f.value]));
      if(/^\d+$/.test(data.status)){data.column_id=data.status;delete data.status}
      return data;
    });
    e.submitter.disabled=true;preview.disabled=true;
    try{
      await taskRequest('/api/v5/tasks',{items,token});
      location.assign('/board');
    }catch(err){status.textContent=err.message;preview.disabled=false;e.submitter.disabled=false}
  };
})();
