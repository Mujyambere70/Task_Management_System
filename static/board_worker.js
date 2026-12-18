'use strict';
importScripts('/static/vendor/opencv.js');
self.onmessage=async({data})=>{
  const cv=self.cv, mats=[];
  try {
    if(!cv.Mat)await new Promise(resolve=>{cv.onRuntimeInitialized=()=>resolve()});
    const keep=mat=>{mats.push(mat);return mat};
    const rgba=keep(cv.matFromImageData(data)), rgb=keep(new cv.Mat()), hsv=keep(new cv.Mat());
    cv.cvtColor(rgba,rgb,cv.COLOR_RGBA2RGB);
    cv.cvtColor(rgb,hsv,cv.COLOR_RGB2HSV);
    const mask=keep(new cv.Mat()), contours=keep(new cv.MatVector()), tree=keep(new cv.Mat());
    const low=keep(new cv.Mat(hsv.rows,hsv.cols,hsv.type(),[0,48,70,0]));
    const high=keep(new cv.Mat(hsv.rows,hsv.cols,hsv.type(),[180,255,255,0]));
    cv.inRange(hsv,low,high,mask);
    cv.findContours(mask,contours,tree,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE);
    const notes=[];
    for(let i=0;i<contours.size();i++){
      const c=contours.get(i), poly=new cv.Mat();
      try{
        const r=cv.boundingRect(c), area=r.width*r.height;
        if(r.width<50 || r.height<32 || area<data.width*data.height*.003 || cv.contourArea(c)<.6*area)continue;
        cv.approxPolyDP(c,poly,.035*cv.arcLength(c,true),true);
        if(poly.rows!==4)continue;
        const bins={Yellow:0,Green:0,Blue:0,Pink:0};
        for(let y=r.y;y<r.y+r.height;y+=3)for(let x=r.x;x<r.x+r.width;x+=3){
          const j=y*data.width+x;
          if(!mask.data[j])continue;
          const h=hsv.data[j*3];
          bins[h<10||h>=135?'Pink':h<39?'Yellow':h<88?'Green':'Blue']++;
        }
        const color=Object.keys(bins).sort((a,b)=>bins[b]-bins[a])[0];
        notes.push({x:r.x,y:r.y,width:r.width,height:r.height,color});
      }finally{poly.delete();c.delete()}
    }
    self.postMessage(notes.sort((a,b)=>a.y-b.y||a.x-b.x).slice(0,30));
  }catch(e){self.postMessage(null)}
  finally{for(const m of mats.reverse())m.delete()}
};
