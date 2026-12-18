'use strict';
(()=>{
  const panel=document.querySelector('.v5-focus'), url='/api/v5/tasks/'+panel.dataset.id+'/focus';
  const [work,short,long]=panel.querySelectorAll('input'), button=panel.querySelector('button');
  const status=panel.querySelector('p'), ring=panel.querySelector('circle'), clock=panel.querySelector('span');
  const label=button.textContent;
  let audio,timer,deadline,total,active,count=0;
  function draw(seconds){
    clock.textContent=String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');
    ring.style.strokeDashoffset=100*(1-seconds/total);
  }
  function reset(){
    clearInterval(timer); timer=null; active=null;
    button.textContent=label;button.disabled=false;
    total=Number(work.value)*60; draw(total);
    for(const input of [work,short,long])input.disabled=false;
  }
  function play(){
    if(!audio)return;
    const oscillator=audio.createOscillator(), gain=audio.createGain();
    oscillator.connect(gain).connect(audio.destination);
    gain.gain.setValueAtTime(.14,audio.currentTime);
    gain.gain.exponentialRampToValueAtTime(.001,audio.currentTime+1);
    oscillator.start();oscillator.stop(audio.currentTime+1);
  }
  function run(session,field){
    active=session;
    total=60*session.minutes;deadline=Date.now()+1000*session.remaining;
    status.textContent=field.parentElement.textContent.trim();
    button.textContent=button.dataset.stop;button.disabled=false;
    for(const input of [work,short,long])input.disabled=true;
    const tick=async()=>{
      const left=Math.max(0,Math.ceil((deadline-Date.now())/1000));
      draw(left);
      if(left)return;
      clearInterval(timer);button.disabled=true;
      try{
        if(session.token){
          await taskRequest(url,{action:'finish',token:session.token});
          const rest=(++count%4===0)?long:short;
          run({minutes:+rest.value,remaining:+rest.value*60},rest);
        }else {reset();status.textContent=window.TF.strings.Saved}
        play();
      }catch(e){reset();status.textContent=e.message;setTimeout(resume,5000)}
    };
    timer=setInterval(tick,500);tick();
  }
  button.onclick=async()=>{
    if(!panel.querySelector(':invalid') || active){
      button.disabled=true;
      try{
        if(active){
          clearInterval(timer);
          if(active.token)await taskRequest(url,{action:'stop',token:active.token});
          reset();status.textContent='';
        }else{
          if(window.AudioContext){audio??=new AudioContext();await audio.resume()}
          run(await taskRequest(url,{action:'start',minutes:+work.value}),work);
        }
      }catch(e){reset();status.textContent=e.message}
    }else panel.querySelector(':invalid').reportValidity();
  };
  work.onchange=reset;
  async function resume(){
    if(active)return;
    button.disabled=true;
    try{
      const row=await taskRequest(url,{action:'read'});
      if(row.token){panel.open=true;work.value=row.minutes;run(row,work)}
      else reset();
    }catch(e){reset();status.textContent=e.message}
  }
  resume();
})();
