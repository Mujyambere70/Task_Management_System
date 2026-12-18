'use strict';
async function scanNotes(dialog){
  const file=dialog.querySelector('#photo').files[0];
  if(!file || file.size>12000000 || !/^image\/(png|jpeg|webp)$/.test(file.type))throw Error();
  const bitmap=await createImageBitmap(file);
  const canvas=dialog.querySelector('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true});
  const scale=Math.min(1,1800/Math.max(bitmap.width,bitmap.height));
  canvas.width=bitmap.width*scale;canvas.height=bitmap.height*scale;
  ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();canvas.hidden=false;
  const worker=new Worker('/static/board_worker.js');
  let ocr;
  try{
    let boxes=await new Promise((resolve,reject)=>{
      worker.onmessage=e=>e.data?resolve(e.data):reject(Error());
      worker.onerror=reject;
      worker.postMessage(ctx.getImageData(0,0,canvas.width,canvas.height));
    });
    if(!boxes.length)boxes=[{x:0,y:0,width:canvas.width,height:canvas.height,color:'Yellow'}];
    if(!window.Tesseract)await new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.onload=resolve;script.onerror=reject;
      script.src='/static/vendor/tess/tesseract.min.js';document.head.append(script);
    });
    const path='/static/vendor/tess/';
    ocr=await Tesseract.createWorker(dialog.querySelector('#ocr').value,1,{
      workerPath:path+'worker.min.js',corePath:path+'core',langPath:path+'lang',
      workerBlobURL:false,gzip:true,cacheMethod:'none'
    });
    await ocr.setParameters({tessedit_pageseg_mode:'6'});
    const rows=[];
    for(const box of boxes){
      const {x,y,width,height,color}=box;
      const crop=document.createElement('canvas');
      crop.width=width;crop.height=height;
      const c=crop.getContext('2d');
      c.filter='grayscale(1) contrast(180%)';c.drawImage(canvas,x,y,width,height,0,0,width,height);
      const {data}=await ocr.recognize(crop);
      const status=dialog.querySelector('[data-color="'+color+'"]').value;
      rows.push({title:data.text.trim().replace(/\s+/g,' ').slice(0,120),status});
      ctx.strokeStyle='#252059';ctx.lineWidth=3;ctx.strokeRect(x,y,width,height);
    }
    return rows;
  }finally{worker.terminate();if(ocr)await ocr.terminate()}
}
