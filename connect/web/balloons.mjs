// Authoring only. A closed, flat area of paper is independent evidence of a
// balloon. Flood its background, then separate enclosed glyphs from the outline
// and the tail. Never paint or commit anything on the basis of this hint alone.
const MAX_PIXELS = 1800000;
const MAX_REGIONS = 48;
const offsets = (stride) => [-1, 1, -stride, stride];
const clamp = (n,lo,hi) => Math.min(hi,Math.max(lo,n));

function inspect(labels, tag, stride, bounds, queue, width, height, inverse, data) {
  const [x,y,w,h]=bounds, padded=w+2;
  // Flood the outside in a padded local bitmap. 1 = paper, 2 = exterior.
  // The remaining holes are the only pixels eligible as lettering.
  const mask=new Uint8Array(padded*(h+2));
  for(let j=0;j<h;j++) {
    let k=(y+j+1)*stride+x+1;
    for(let i=0;i<w;i++,k++) if(labels[k]===tag) mask[(j+1)*padded+i+1]=1;
  }
  const steps=offsets(padded);
  function flood(start,code) {
    let end=1;
    queue[0]=start;
    mask[start]=code;
    for(let n=0;n<end;n++) {
      const p=queue[n];
      for(const step of steps) {
        const q=p+step;
        if(mask[q]!==0) continue;
        mask[q]=code;
        queue[end++]=q;
      }
    }
    return end;
  }
  flood(0,2);
  const holes=[];
  for(let p=padded+1;p<mask.length-padded;p++) {
    if(mask[p]) continue;
    const n=flood(p,3);
    if(n<3) continue;
    let l=w,r=0,t=h,b=0;
    for(let k=0;k<n;k++) {
      const i=queue[k]%padded-1,j=Math.floor(queue[k]/padded)-1;
      l=Math.min(l,i);r=Math.max(r,i);t=Math.min(t,j);b=Math.max(b,j);
    }
    if(r-l+1>w*.92 || b-t+1>h*.88 || n>w*h*.34) return;
    holes.push({l,r,t,b,n});
    if(holes.length>640) return;
  }
  const glyphs=holes.filter(v=>v.n>=5 && v.b-v.t>=3 && v.r>v.l);
  if(glyphs.length<2) return;
  const heights=glyphs.map(v=>v.b-v.t+1).sort((a,b)=>a-b);
  const size=heights[Math.floor(heights.length*.65)];
  if(size<5 || size<Math.min(w,h)*.045) return;
  const chars=holes.filter(v=>v.n>=Math.max(3,size*size*.006));
  if(chars.length<2 || chars.length>350) return;
  const l=Math.min(...chars.map(v=>v.l)),r=Math.max(...chars.map(v=>v.r));
  const t=Math.min(...chars.map(v=>v.t)),b=Math.max(...chars.map(v=>v.b));
  const ink=chars.reduce((sum,v)=>sum+v.n,0);
  const density=ink/((r-l+1)*(b-t+1));
  if(density<.07 || density>.78 || ink<w*h*.018 ||
      (r-l+1)<w*.19 || (b-t+1)<h*.07 || b-t>size*10 || r-l>size*60) return;
  // A page border or a panel around a drawing also encloses holes. Require
  // several similar shapes on the same baseline before offering a text hint.
  const similar=glyphs.filter(v=>v.b-v.t+1>=size*.48 && v.b-v.t+1<=size*1.85);
  if(similar.length<2 || similar.length<glyphs.length*.46 ||
      !similar.some(a=>similar.some(b=>a!==b && Math.abs(a.b-b.b)<size*.52))) return;
  const padding=clamp(Math.round(size*.17),2,12);
  const a=Math.max(0,l-padding),c=Math.max(0,t-padding);
  const right=Math.min(w,r+padding+1),bottom=Math.min(h,b+padding+1);
  const boxOf=(u,v,e,f)=>{
    const x0=Math.floor((x+u)*10000/width),y0=Math.floor((y+v)*10000/height);
    return [x0,y0,Math.ceil((x+e)*10000/width)-x0,Math.ceil((y+f)*10000/height)-y0];
  };
  const rect=boxOf(a,c,right,bottom);
  const pixels=new Uint8Array((right-a)*(bottom-c));
  for(let j=c;j<bottom;j++) for(let i=a;i<right;i++) {
    if(mask[(j+1)*padded+i+1]!==3) continue;
    const k=4*((j+y)*width+i+x);
    const value=Math.round((data[k]*3+data[k+1]*6+data[k+2])/10);
    pixels[(j-c)*(right-a)+i-a]=inverse?value:255-value;
  }
  return {box:rect,outline:boxOf(0,0,w,h),inverse,letterHeight:size,ink,
    width:right-a,height:bottom-c,pixels,characters:similar.length,
    density,uniformity:similar.length/glyphs.length};
}

export function balloonRegions({data,width,height}) {
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width<12 || height<12 || width*height>MAX_PIXELS || data?.length!==width*height*4)
    return [];
  const stride=width+2, area=stride*(height+2), low=Math.max(100,Math.ceil(width*height*.00025));
  const labels=new Int32Array(area),queue=new Int32Array(area);
  const steps=offsets(stride),found=[];
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const i=(y*width+x)*4;
    if(data[i+3]<220) continue;
    const luminance=(data[i]*3+data[i+1]*6+data[i+2])/10;
    labels[(y+1)*stride+x+1]=luminance>=210?-1:luminance<=44?-2:0;
  }
  let tag=0,budget=width*height*4;
  for(let i=stride+1;i<area-stride;i++) {
    const code=labels[i];
    if(code>=0) continue;
    labels[i]=++tag;
    let end=1,l=width,r=0,t=height,b=0;
    queue[0]=i;
    for(let k=0;k<end;k++) {
      const p=queue[k],x=p%stride-1,y=Math.floor(p/stride)-1;
      l=Math.min(l,x);r=Math.max(r,x);t=Math.min(t,y);b=Math.max(b,y);
      for(const step of steps) if(labels[p+step]===code) {
        labels[p+step]=tag;queue[end++]=p+step;
      }
    }
    const w=r-l+1,h=b-t+1;
    if(end<low || w<15 || h<12 || w*h>width*height*.5 || end<w*h*.28 ||
        end>w*h*.97 || w*h>budget) continue;
    budget-=w*h;
    const region=inspect(labels,tag,stride,[l,t,w,h],queue,width,height,code===-2,data);
    if(region) {
      found.push(region);
      if(found.length>=MAX_REGIONS) break;
    }
  }
  return found;
}

export function detectBalloons(canvas) {
  const scale=Math.min(1,4096/Math.max(canvas.width,canvas.height),Math.sqrt(MAX_PIXELS/(canvas.width*canvas.height)));
  if(!Number.isFinite(scale) || !canvas.ownerDocument) return [];
  const surface=canvas.ownerDocument.createElement('canvas');
  surface.width=Math.floor(canvas.width*scale);
  surface.height=Math.floor(canvas.height*scale);
  try {
    if(surface.width<12 || surface.height<12) return [];
    const ctx=surface.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(canvas,0,0,surface.width,surface.height);
    return balloonRegions(ctx.getImageData(0,0,surface.width,surface.height));
  } finally {surface.width=surface.height=0;}
}

// Give the recognizer only the inside of one balloon. Closed counters in
// letters (A, O, B) retain their real luminance. The art never leaves the host.
function isolated(canvas,region,desired) {
  const {width,height,pixels,letterHeight}=region;
  const page=canvas.ownerDocument.createElement('canvas');
  page.width=width;
  page.height=height;
  const ctx=page.getContext('2d',{willReadFrequently:true});
  const data=ctx.createImageData(page.width,page.height);
  data.data.fill(255);
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const k=4*(y*width+x);
    data.data[k]=data.data[k+1]=data.data[k+2]=255-pixels[y*width+x];
  }
  ctx.putImageData(data,0,0);
  // Very large brush lettering and tiny print both benefit from a pass
  // near the typical x-height of the recognition model.
  const dest=canvas.ownerDocument.createElement('canvas');
  const scale=Math.min(2,desired/letterHeight,Math.sqrt(900000/(width*height)));
  const margin=desired*.5;
  dest.width=Math.round(width*scale+2*margin);
  dest.height=Math.round(height*scale+2*margin);
  const view=dest.getContext('2d');
  view.imageSmoothingQuality='high';
  view.fillStyle='white';
  view.fillRect(0,0,dest.width,dest.height);
  view.drawImage(page,margin,margin,width*scale,height*scale);
  page.width=page.height=0;
  return dest;
}
function overlap([x,y,w,h],[a,b,c,d]) {
  return Math.max(0,Math.min(x+w,a+c)-Math.max(x,a))*
    Math.max(0,Math.min(y+h,b+d)-Math.max(y,b));
}
function byPosition(a,b) {
  const [x,y,,h]=a.box,[u,v,,d]=b.box;
  return Math.abs(y-v)<.4*Math.min(h,d)?x-u:y-v;
}
const normalize=s=>s.trim().replace(/\s+/gu,' ');

async function readRegion(worker,canvas,region) {
  const size=region.letterHeight;
  const first=size>72 ? 50 : Math.max(16,size);
  const samples=[];
  for(const height of [first,size>72?36:first===32?28:32,size>72?28:24]) {
    const page=isolated(canvas,region,height);
    try {
      const {data}=await worker.recognize(page,{tessedit_pageseg_mode:'6'},{text:true});
      samples.push({text:normalize(data.text||''),confidence:data.confidence || 0});
    } finally {page.width=page.height=0;}
    if(samples[0].confidence>=78 || (samples.length===2 && samples[0].text===samples[1].text)) break;
  }
  const votes=value=>samples.filter(v=>v.text===value.text && v.text).length;
  const best=samples.slice().sort((a,b)=>votes(b)-votes(a) || b.confidence-a.confidence)[0];
  const conflict=samples.some(s=>s.text!==best.text && s.confidence>=45);
  return {...best,conflict};
}

// Short low-confidence fragments in halftones are a very common false alarm.
// Keep the original sparse scan available to hosts that need every candidate.
function quietPaper(canvas,[x,y,w,h]) {
  const sample=canvas.ownerDocument.createElement('canvas');
  sample.width=24;sample.height=18;
  const ctx=sample.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(canvas,(x-w*.12)*canvas.width/10000,(y-h*.25)*canvas.height/10000,
    w*1.24*canvas.width/10000,h*1.5*canvas.height/10000,0,0,24,18);
  const {data}=ctx.getImageData(0,0,24,18);
  let black=0,white=0;
  for(let k=0;k<data.length;k+=4) {
    const v=(data[k]+data[k+1]+data[k+2])/3;
    if(v<32) black++;
    if(v>223) white++;
  }
  sample.width=sample.height=0;
  return Math.max(black,white)>24*18*.5;
}
export async function scanBalloons(worker,canvas,sparse,language,dialogue) {
  if(!canvas.ownerDocument) return sparse;
  const regions=detectBalloons(canvas);
  const lines=[],candidates=[],claimed=new Set();
  const all=[...sparse.lines,...sparse.candidates];
  const alphabet=language==='ru'?/[а-яё]/giu:/\p{Script=Latin}/gu;
  let scans=0;
  for(const region of regions) {
    const {box,characters,letterHeight,density,uniformity}=region;
    const parts=all.filter(line=>!claimed.has(line) &&
      overlap(line.box,box)>=line.box[2]*line.box[3]*.60).sort(byPosition);
    const confident=parts.filter(line=>!line.reason);
    const evidence=characters>=2 && density>(letterHeight<14 ? .18 : .12) && uniformity>=.6 &&
      region.width>=letterHeight*1.6 && region.height<=letterHeight*7;
    if(!confident.length && !evidence) continue;
    if(confident.length && !evidence && !confident.some(p=>overlap(p.box,box)>=box[2]*box[3]*.45))
      continue;
    if(++scans>20) break;
    const {text,confidence,conflict}=await readRegion(worker,canvas,region);
    const count=text.match(alphabet)?.length||0;
    const reliable=dialogue(text,confidence,language);
    if(!confident.length && !reliable && (!evidence || count<2 || confidence<20)) {
      if(evidence && characters>=4 && letterHeight>=14 && density>.16)
        candidates.push({text,confidence,box,balloon:true,reason:'unreadable'});
      continue;
    }
    const known=confident.map(p=>p.text).join(' ');
    const knownLetters=known.match(alphabet)?.length||0;
    const preferSparse=known && (count<knownLetters*.85 || (!reliable && count<=knownLetters));
    const best=preferSparse?known:text;
    const score=preferSparse?Math.min(...confident.map(p=>p.confidence)):confidence;
    for(const item of parts) claimed.add(item);
    const line={text:best,confidence:score,box,balloon:true};
    if(conflict || letterHeight>72 || /[а-яё][А-ЯЁ]/u.test(best)) line.review=true;
    if(dialogue(best,score,language)) lines.push(line);
    else candidates.push({...line,reason:'confidence'});
  }
  for(const line of all) {
    if(claimed.has(line)) continue;
    const count=line.text.match(alphabet)?.length || 0;
    if(!line.reason && (line.confidence>=65 || !claimed.size)) lines.push(line);
    else if((line.confidence>=(count<3 ? 78 : 55) ||
      (line.reason==='punctuation' && line.confidence>=55)) && quietPaper(canvas,line.box))
      candidates.push({...line,reason:line.reason||'confidence'});
  }
  return {lines:lines.sort(byPosition),candidates:candidates.sort(byPosition)};
}
