// Authoring only. Find local bright and dark strokes even when the lettering
// does not sit on an enclosed piece of paper. Keep a rolling window instead
// of allocating two full-page integral images.
import {prepareLettering,typeset} from './visual.mjs';
import {suggestSurface,validSurface,validTiles,letteringOverlap,prepareSurface,typesetSurface} from './surface.mjs';

const MAX_PIXELS=4000000;
const MAX_READS=40;
const DETAILED_READS=64;
const MAX_RETRIES=20;
const clamp=(n,a,b)=>Math.min(b,Math.max(n,a));
const median=values=>values.sort((a,b)=>a-b)[values.length>>1];

function contrast({data,width:w,height:h},fine) {
  const luma=new Uint8Array(w*h),code=new Int8Array(w*h);
  const radius=clamp(Math.round(Math.min(w,h)/(fine?300:180)),4,14);
  const side=radius*2+1,area=side*side;
  const sums=new Uint32Array(w),squares=new Uint32Array(w);
  for(let y=0;y<h;y++) {
    const start=y*w;
    for(let x=0;x<w;x++) {
      const p=start+x,i=4*p;
      const v=(data[i]+2*data[i+1]+data[i+2]+2)>>2;
      const old=y<side ? 0 : luma[p-w*side];
      luma[p]=v;
      sums[x]+=v-old;
      squares[x]+=v*v-old*old;
    }
    if(y<side-1) continue;
    let sum=0,ss=0;
    for(let x=0;x<w;x++) {
      sum+=sums[x];
      ss+=squares[x];
      if(x>=side) {sum-=sums[x-side];ss-=squares[x-side];}
      if(x<side-1) continue;
      const p=start+x-radius*(w+1);
      if(data[p*4+3]!==255) continue;
      const diff=luma[p]*area-sum;
      const deviation=Math.sqrt(ss*area-sum*sum);
      const band=fine ? clamp(deviation*.72,4*area,42*area) : clamp(deviation*.8,5*area,24*area);
      code[p]=diff< -band ? -1 : diff>band ? 1 : 0;
    }
  }
  return {luma,code};
}

function shapes(code,w,h,luma,maxHeight=clamp(Math.round(Math.min(w,h)*.05),25,95)) {
  // Pixels within the window radius of the edge are always zero.
  const size=w*h;
  const letters=[],stack=new Uint32Array(size),steps=[-w-1,-w,-w+1,-1,1,w-1,w,w+1];
  for(let p=0;p<size;p++) {
    const sign=code[p];
    if(!sign) continue;
    code[p]=0;
    let left=w,right=0,top=h,bot=0,total=0,end=1;
    stack[0]=p;
    for(let n=0;n<end;n++){
      const q=stack[n],x=q%w,y=(q/w)|0;
      left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bot=Math.max(bot,y);
      total+=luma[q];
      for(let k=0;k<8;k++) {
        const next=q+steps[k];
        if(code[next]===sign){stack[end++]=next;code[next]=0;}
      }
    }
    const width=right-left+1,height=bot-top+1,ink=total/end;
    if(height<5 || height>maxHeight || width<1 || width>height*5 ||
       end<height*1.05 || end<width*height*.16 || width<height*.095)continue;
    letters.push({left,right,top,bot,height,ink,sign,x:(left+right)/2,y:(top+bot)/2,area:end});
    if(letters.length>36000) return [];
  }
  return letters;
}

// Sweep in reading direction. Keep the last active row at each baseline
// and polarity so a dense page does not need a quadratic all-pairs pass.
function group(letters,w,luma) {
  function samePaper(a,b) {
    if(Math.abs(a.ink-b.ink)>13) return false;
    const y=Math.round((a.y+b.y)/2);
    let min=255,max=0;
    for(let x=b.right+2;x<=a.left-2;x++) {
      const tone=luma[y*w+x];
      min=Math.min(min,tone);max=Math.max(max,tone);
    }
    return max-min<=20;
  }
  const rows=[];
  const columns=[[],[]];
  const sorted=letters.sort((a,b)=>a.left-b.left);
  for(const a of sorted) {
    let best=1.65,prior;
    const axis=columns[a.sign===1?1:0];
    for(let i=Math.max(0,Math.floor(a.y-a.height*.78));i<=a.y+a.height*.78+1;i++) {
      const row=axis[i];
      if(!row)continue;
      const b=row[row.length-1];
      if(a.height<b.height*.52 || a.height>b.height*1.92)continue;
      const size=Math.max(a.height,b.height);
      const gap=(a.left-b.right)/size;
      // Allow word spaces on a uniform background. A vertical divider
      // between two similar buttons is not a word space.
      if(gap>1.46 || gap<-.26) continue;
      if(gap>1.1 && !samePaper(a,b)) continue;
      const diff=Math.abs(b.y-a.y)/size,shade=Math.abs(b.ink-a.ink);
      if(diff>.42 || shade>58)continue;
      const score=gap+.9*diff+shade/200;
      if(score<best){prior=row;best=score;}
    }
    if(!prior) {prior=[];rows.push(prior);}
    else axis[Math.round(prior[prior.length-1].y)]=undefined;
    prior.push(a);
    axis[Math.round(a.y)]=prior;
  }
  return rows;
}
// In small screen labels several letters can touch. A single wide shape
// is only a candidate when it contains multiple strokes on quiet paper.
function joinedLetters(row,w,h,luma) {
  if(row.length>2) return;
  const left=row[0].left,right=row.at(-1).right+1;
  const top=Math.min(...row.map(a=>a.top)),bottom=Math.max(...row.map(a=>a.bot))+1;
  const width=right-left,size=bottom-top,sign=row[0].sign;
  if(size<7 || size>29 || width<2.1*size || width>10*size || top<4 || bottom>h-4) return;
  const density=row.reduce((sum,a)=>sum+a.area,0)/(width*size);
  if(density<.23 || density>.66 || row.some(a=>a.height<size*.66)) return;
  const samples=[];
  for(let i=left;i<right;i++) samples.push(luma[(top-2)*w+i],luma[(bottom+1)*w+i]);
  const paper=median(samples),delta=sign*(median(row.map(a=>a.ink))-paper);
  const noise=samples[Math.floor(samples.length*.9)]-samples[Math.floor(samples.length*.1)];
  if(delta<18 || noise>Math.min(delta*.46,31)) return;
  let strokes=0,rows=0,peak=0;
  for(let y=top;y<bottom;y++) {
    let inside=false,runs=0;
    for(let i=left;i<right;i++) {
      const ink=(luma[y*w+i]-paper)*sign>=delta*.72;
      if(ink && !inside) runs++;
      inside=ink;
    }
    peak=Math.max(peak,runs);
    if(runs>2) rows++;
    strokes+=runs;
  }
  const score=strokes/size/(1+noise*4/delta);
  if(rows<size*.4 || peak<4 || score<2) return;
  const pad=Math.max(3,Math.round(size*.27)),l=left-pad,r=right+pad,t=top-pad,b=bottom+pad;
  if(l<0 || r>w || t<0 || b>h) return;
  const x=Math.floor(l*10000/w),y=Math.floor(t*10000/h),u=Math.ceil(r*10000/w),v=Math.ceil(b*10000/h);
  return {left:l,right:r,ya:t,high:0,low:b-t,box:[x,y,u-x,v-y],quad:[[x,y],[u,y],[u,v],[x,v]],
    size,sign,slope:0,delta,paper,score,joined:true};
}

// Compare only the ink rectangle, independent of button colour and size.
// Keep the small normalised samples private to the current page.
const COLS=32,ROWS=12;
function labelStamp({data,width},row) {
  const pad=(row.low-row.size)/2,left=row.left+pad,top=row.ya+pad;
  const w=row.right-row.left-2*pad;
  const samples=new Float32Array(COLS*ROWS);
  function grey(x,y) {
    const p=(y*width+x)*4;
    return (data[p]+2*data[p+1]+data[p+2])/4;
  }
  for(let j=0;j<ROWS;j++) for(let i=0;i<COLS;i++) {
    const x=left+(i+.5)*w/COLS-.5,y=top+(j+.5)*row.size/ROWS-.5;
    const l=Math.floor(x),t=Math.floor(y),u=x-l,v=y-t;
    const value=((1-u)*grey(l,t)+u*grey(l+1,t))*(1-v)+((1-u)*grey(l,t+1)+u*grey(l+1,t+1))*v;
    samples[j*COLS+i]=clamp((value-row.paper)*row.sign/row.delta,0,1);
  }
  return samples;
}

function sameLabel(a,b) {
  if(a.sign!==b.sign || Math.min(a.size,b.size)<Math.max(a.size,b.size)*.72) return false;
  const ratio=r=>(r.right-r.left-r.low+r.size)/r.size;
  if(Math.abs(Math.log(ratio(a)/ratio(b)))>.18) return false;
  // Also limit the error in each letter-sized window. A shared prefix
  // should not allow one clearly different ending to be copied.
  const columns=new Float32Array(COLS);
  for(let dy=-1;dy<=1;dy++) for(let dx=-1;dx<=1;dx++) {
    let total=0,window=0,peak=0;
    for(let x=0;x<COLS;x++) {
      let error=0;
      for(let y=0;y<ROWS;y++) {
        const i=x+dx,j=y+dy;
        const v=i>=0 && i<COLS && j>=0 && j<ROWS ? b.stamp[j*COLS+i] : 0;
        error+=(v-a.stamp[y*COLS+x])**2;
      }
      columns[x]=error;
      total+=error;
      window+=error-(x>=5?columns[x-5]:0);
      peak=Math.max(peak,window);
    }
    if(total<=.065*COLS*ROWS && peak<=.12*5*ROWS) return true;
  }
  return false;
}

function rowBox(row,w,h,luma,fine) {
  if(row.length<3) return;
  const size=median(row.map(a=>a.height));
  const left=row[0].left,right=row.at(-1).right+1;
  const width=right-left;
  if(width<size*1.55 || width>size*52 || size<(fine?6:7)) return;
  const x=row.reduce((sum,a)=>sum+a.x,0)/row.length;
  const y=row.reduce((sum,a)=>sum+a.y,0)/row.length;
  let sx=0,sxy=0;
  for(const a of row){sx+=(a.x-x)**2;sxy+=(a.x-x)*(a.y-y);}
  const slope=sxy/sx;
  if(!Number.isFinite(slope) || Math.abs(slope)>.46)return;
  const asc=row.map(a=>a.top-y-(a.x-x)*slope);
  const desc=row.map(a=>a.bot+1-y-(a.x-x)*slope);
  const high=Math.min(...asc),low=Math.max(...desc),height=low-high;
  if(height>size*1.73)return;
  const spread=median(row.map(a=>Math.abs(a.y-y-(a.x-x)*slope)))/size;
  if(spread>(fine ? .124 : .098))return;
  const sign=row[0].sign,ink=median(row.map(a=>a.ink));
  const samples=[];

  for(let i=left;i<right;i++){
    const mid=y+(i-x)*slope,top=Math.round(mid+high),bottom=Math.round(mid+low);
    for(const j of [Math.round(top-2),Math.round(bottom+1)]){
      if(j<0||j>=h)return;
      samples.push(luma[j*w+i]);
    }
  }
  const paper=median(samples),delta=(ink-paper)*sign;
  const noise=samples[(samples.length*.87)|0]-samples[(samples.length*.13)|0];
  const density=row.reduce((d,a)=>d+a.area,0)/height/width;
  const uniformity=median(row.map(a=>Math.abs(a.ink-ink)));
  const noiseLimit=fine ? Math.min(delta*.68,45) : Math.min(delta*.54,38);
  if(delta<10 || noise>noiseLimit || density<.18 || density>.57 ||
     uniformity>delta*.29 || (row.length<4 && width<size*2)) return;
  const pad=Math.max(2,Math.round(size*.26));
  const l=Math.max(0,left-pad),r=Math.min(w,right+pad);
  const ya=y+(l-x)*slope,yb=y+(r-x)*slope;
  const top=Math.max(0,Math.floor(Math.min(ya,yb)+high-pad)),bottom=Math.min(h,Math.ceil(Math.max(ya,yb)+low+pad));
  const score=row.length/(1+(noise*5+uniformity*8)/delta+20*spread);
  const x0=Math.floor(l*10000/w),y0=Math.floor(top*10000/h);
  if(score<.86) return;
  const box=[x0,y0,Math.ceil(r*10000/w)-x0,Math.ceil(bottom*10000/h)-y0];
  const quad=[[l,ya+high-pad],[r,yb+high-pad],[r,yb+low+pad],[l,ya+low+pad]]
    .map(([u,v])=>[Math.round(u*10000/w),Math.round(v*10000/h)]);
  if(!validSurface({quad},box)) return;
  return {left:l,right:r,ya,high:high-pad,low:low+pad,box,quad,size,sign,slope,delta,paper,score};
}

// Return only small geometric descriptions. No crops survive the scan.
export function inscriptionRegions(patch,{detailed=false}={}) {
  const {width,height,data}=patch;
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width<16 || height<16 || width*height>MAX_PIXELS ||
      Math.max(width,height)>4096 || data?.length!==4*width*height) return [];
  const extras=[];
  function extract(fine) {
    const {code,luma}=contrast(patch,fine);
    const rows=group(shapes(code,width,height,luma),width,luma);
    if(detailed) for(const row of rows) {
      const label=joinedLetters(row,width,height,luma);
      if(label) extras.push(label);
    }
    return rows.map(row=>rowBox(row,width,height,luma,fine)).filter(Boolean)
      .sort((a,b)=>b.score-a.score).slice(0,160);
  }
  const all=extract(false);
  // Small type on crowded screens can merge into a button or disappear
  // into the texture. Try a narrower contrast window after regular rows.
  if(detailed && all.length>=10 && all.length<160) {
    for(const r of extract(true)) {
      if(r.score<1.16 || all.length>=160) break;
      const duplicate=all.some(q=>Math.abs(q.left-r.left)<q.size*.55 &&
        Math.abs(q.right-r.right)<q.size*.55 && Math.abs(q.ya-r.ya)<q.size*.4 &&
        Math.abs(q.size-r.size)<q.size*.15 && Math.abs(q.slope-r.slope)<.04);
      if(!duplicate) all.push({...r,fine:true});
    }
  }
  for(const label of extras.sort((a,b)=>b.score-a.score)) {
    if(all.length>=160) break;
    if(!covered(label,all)) all.push(label);
  }
  return all;
}

function detectionScale({width,height}) {
  return Math.min(1,4096/Math.max(width,height),Math.sqrt(MAX_PIXELS/(width*height)));
}

function detect(canvas,detailed) {
  const ratio=detectionScale(canvas);
  if(!Number.isFinite(ratio) || !canvas.ownerDocument) return [];
  const scaled=ratio<1 ? canvas.ownerDocument.createElement('canvas') : canvas;
  try {
    if(scaled!==canvas) {
      scaled.width=Math.floor(canvas.width*ratio);
      scaled.height=Math.floor(canvas.height*ratio);
    }
    if(scaled.width<16 || scaled.height<16) return [];
    const ctx=scaled.getContext('2d',{willReadFrequently:true});
    if(scaled!==canvas) ctx.drawImage(canvas,0,0,scaled.width,scaled.height);
    const patch=ctx.getImageData(0,0,scaled.width,scaled.height);
    return inscriptionRegions(patch,{detailed}).map(row=>({
      ...row,scaleX:scaled.width/canvas.width,scaleY:scaled.height/canvas.height,
      ...(row.joined?{stamp:labelStamp(patch,row)}:{}),
    }));
  } finally {
    if(scaled!==canvas) scaled.width=scaled.height=0;
  }
}

// Levelling the baseline leaves the letters leaning on a rotated or
// perspective surface. Find the shear that concentrates ink into vertical
// stems. Distribute each pixel over two columns to avoid favouring zero.
function stemShear(strip,slope) {
  const {width:w,height:h}=strip;
  const {data}=strip.getContext('2d').getImageData(0,0,w,h);
  const xs=[],ys=[];
  for(let y=0;y<h;y++) for(let x=0;x<w;x++) {
    if(data[4*(y*w+x)]<172){xs.push(x);ys.push(y-h*.5);}
  }
  const bins=new Float32Array(w+2*h+2);
  const rotation=slope/(1+slope*slope);
  let best=0,high=0;
  for(let i=-12;i<=12;i++) {
    const shear=i/24;
    bins.fill(0);
    for(let j=0;j<xs.length;j++) {
      const x=xs[j]+shear*ys[j]+h,k=Math.floor(x);
      bins[k]+=1-(x-k);
      bins[k+1]+=x-k;
    }
    let score=0;
    for(let j=0;j<bins.length-1;j++) score+=bins[j]*(bins[j]+bins[j+1]);
    score/=1+.2*(shear-rotation)**2;
    if(score>high){best=shear;high=score;}
  }
  return best;
}

function straight(canvas,region,shear=0,factor=1) {
  const {left,right,ya,scaleX,scaleY,high,low,slope,sign,paper,delta,size}=region;
  const strip=canvas.ownerDocument.createElement('canvas');
  const ratio=Math.min(4,26/size,1600/(right-left));
  const horizontal=ratio*factor;
  const w=Math.round(horizontal*(right-left)),h=Math.round(ratio*(low-high));
  const pad=12;
  strip.width=w+pad*2;strip.height=h+pad*2;
  const ctx=strip.getContext('2d',{willReadFrequently:true});
  ctx.fillStyle='white';ctx.fillRect(0,0,strip.width,strip.height);
  const axis=1-slope*shear;
  ctx.setTransform(axis*scaleX*horizontal,-slope*scaleX*ratio,shear*scaleY*horizontal,scaleY*ratio,
    pad-(axis*left+shear*(ya+(high+low)/2))*horizontal,pad+(-ya-high+slope*left)*ratio);
  ctx.drawImage(canvas,0,0);
  const image=ctx.getImageData(0,0,strip.width,strip.height),{data}=image;
  for(let j=0;j<h+pad*2;j++) for(let i=0;i<w+pad*2;i++){
    const p=(j*strip.width+i)*4;
    const bright=(data[p]+data[p+1]*2+data[p+2])/4;
    const ink=sign*(bright-paper)/delta;
    const level=(i<pad||j<pad||i>=pad+w||j>=pad+h)?255:255-255*(ink-.22)/1.1;
    data[p]=data[p+1]=data[p+2]=level;
  }
  ctx.putImageData(image,0,0);
  return strip;
}

function covered(item,list) {
  return list.some(entry=>letteringOverlap(item,entry,true)>=.54);
}

// Keep all new inscriptions in the review panel. A host can inspect the
// proposed surface and accept, adjust or dismiss each item independently.
export async function inscriptionHints(worker,canvas,page,language,{detailed=false,multiscale=false}={}) {
  const first=await readSigns(worker,canvas,page,language,detailed || multiscale);
  if(!multiscale || !canvas.ownerDocument) return first;
  // Smaller strokes can separate from the surrounding drawing at a different
  // scale. Read that same filtered image, then fit the face on the original.
  const ratio=detectionScale(canvas)*.6;
  if(!Number.isFinite(ratio) || Math.min(canvas.width,canvas.height)*ratio<512) return first;
  const small=canvas.ownerDocument.createElement('canvas');
  try {
    small.width=Math.floor(canvas.width*ratio);
    small.height=Math.floor(canvas.height*ratio);
    const ctx=small.getContext('2d',{willReadFrequently:true});
    ctx.imageSmoothingQuality='high';
    ctx.drawImage(canvas,0,0,small.width,small.height);
    const known={lines:page.lines,candidates:page.candidates.concat(first)};
    const extra=await readSigns(worker,small,known,language,true,canvas);
    return first.concat(extra).sort((a,b)=>a.box[1]-b.box[1] || a.box[0]-b.box[0]);
  } finally {small.width=small.height=0;}
}

async function readSigns(worker,canvas,{lines,candidates},language,detailed,original) {
  const secondScale=!!original;
  const alphabet=language==='ru' ? /[а-яё]/giu : /\p{Script=Latin}/gu;
  const hints=[];
  const budget=secondScale?24:detailed?DETAILED_READS:MAX_READS;
  const retryLimit=secondScale?8:MAX_RETRIES;
  let scans=0,retries=0;
  const pending=[],joined=[];
  const words=language==='ru' ? /^[а-яё .!«»,?()…’'–—-]+$/iu : /^[\p{Script=Latin} .!«»,?()…’'–—-]+$/u;
  async function read(strip,extra,samples) {
    const {data}=await worker.recognize(strip,{tessedit_pageseg_mode:'7'},{text:true});
    const text=(data.text||'').trim().replace(/\s+/gu,' ');
    const count=text.match(alphabet)?.length||0;
    const confidence=data.confidence;
    if(samples && count>=4 && words.test(text) && Number.isFinite(confidence) &&
        !/\p{Lu}{2}\p{Ll}/u.test(text) && text.includes('(')===text.includes(')') &&
        confidence>=20 && count>=text.replace(/\s/gu,'').length*.75) {
      const key=text.toLowerCase();
      samples.push({text,confidence,key,count});
    }
    const minimum=count<=3 ? 84 : extra ? 72 : 65;
    if(!Number.isFinite(confidence) || count<2 || count<text.replace(/\s/gu,'').length*.6 ||
       confidence<minimum) return;
    return {text,confidence};
  }
  function add(row,result) {
    const hint=suggestSurface(original??canvas,row.box,{quad:row.quad,polarity:row.sign>0?'light':'dark'});
    const placement=hint.reason ? {box:row.box} : hint;
    if(covered(placement,lines) || covered(placement,candidates) || covered(placement,hints)) return false;
    hints.push({...result,...placement,reason:'inscription',...(secondScale?{review:true,secondScale:true}:{})});
    return true;
  }
  for(const row of detect(canvas,detailed)) {
    if(scans>=budget) break;
    if(row.joined) {joined.push(row);continue;}
    // On very dense pages reserve eight reads for the fine pass.
    if(detailed && !row.fine && scans>=budget-8) continue;
    const short=row.right-row.left<=row.size*18;
    if(row.fine && !short) continue;
    const seed={box:row.box,surface:{quad:row.quad}};
    if(covered(seed,lines) || covered(seed,candidates) || covered(seed,hints)) continue;
    scans++;
    let strip=straight(canvas,row);
    try {
      const samples=detailed && row.size<=22 && row.delta>=22 && row.score>=1 &&
        row.right-row.left<=row.size*14 ? [] : undefined;
      let result=row.fine ? undefined : await read(strip,false,samples);
      let shear=0;
      const retry=detailed && short && retries<retryLimit && row.score>=1.05 &&
        (Math.abs(row.slope)>=.025 || row.score>=1.7);
      if(!result && (row.fine || retry)) {
        shear=stemShear(strip,row.slope);
        if(shear) {
          strip.width=strip.height=0;
          strip=straight(canvas,row,shear);
        }
        if(row.fine || shear) {
          if(!row.fine) retries++;
          result=await read(strip,true,samples);
        }
      }
      if(result) add(row,result);
      else if(samples) {
        const score=Math.max(0,...samples.map(s=>s.confidence))+Math.min(5,row.score)*3;
        pending.push({row,shear,samples,score});
      }
    } finally {strip.width=strip.height=0;}
  }
  // Use any remaining retries on small lettering squeezed by perspective.
  // A second reading can support a weak sample. Never let a speculative
  // hint displace a regular one, even on pages that exhaust the budget.
  for(const {row,shear,samples} of pending.sort((a,b)=>b.score-a.score)) {
    if(retries>=retryLimit) break;
    const seed={box:row.box,surface:{quad:row.quad}};
    if(covered(seed,hints)) continue;
    for(const factor of [.82,1.21]) {
      if(retries>=retryLimit) break;
      const strip=straight(canvas,row,shear,factor);
      const before=samples.length;
      retries++;
      try {await read(strip,true,samples);}
      finally {strip.width=strip.height=0;}
      if(samples.length===before) continue;
      const candidate=samples[samples.length-1];
      const matches=samples.filter(s=>s.key===candidate.key);
      const best=matches.reduce((a,b)=>a.confidence>b.confidence?a:b);
      const minimum=best.count===4 ? 80 : matches.length>1 ? 54 : best.count<7 ? 68 : 65;
      if(best.confidence<minimum) continue;
      add(row,{text:best.text,confidence:best.confidence,review:true});
      break;
    }
  }
  // Joined strokes get only unused reads. Require an independent review
  // even for a confident reading. A suggested repeat needs two distinct,
  // directly read examples. Guesses can never endorse further guesses.
  const known=[],unknown=[];
  let labels=0;
  for(const row of joined) {
    if(scans>=budget || labels>=12) break;
    if(covered(row,lines) || covered(row,candidates) || covered(row,hints)) continue;
    labels++;
    const samples=[];
    for(const factor of [1,1.2]) {
      if(scans>=budget) break;
      const strip=straight(canvas,row,0,factor);
      scans++;
      try {await read(strip,true,samples);}
      finally {strip.width=strip.height=0;}
      if(samples[0]?.confidence>=84) break;
    }
    const direct=samples[0]?.confidence>=84;
    const best=samples.sort((a,b)=>b.confidence-a.confidence)[0];
    if(direct || (samples.length===2 && best.confidence>=68 &&
        samples[1].key===best.key && samples[1].confidence>=50)) {
      if(add(row,{text:best.text,confidence:best.confidence,review:true})) known.push({row,...best});
    } else if(!best || best.confidence<42) unknown.push(row);
  }
  if(known.length>=2) for(const row of unknown) {
    const matches=known.filter(k=>k.count>=5 && sameLabel(k.row,row));
    if(matches.length>=2 && matches.every(m=>m.key===matches[0].key)) {
      add(row,{text:matches[0].text,confidence:0,review:true,similar:true});
    }
  }
  return hints.sort((a,b)=>a.box[1]-b.box[1] || a.box[0]-b.box[0]);
}

// With a user-supplied count, look for one separated high-contrast glyph
// per object. This is an editable proposal. Never infer words from shapes.
export function suggestTileFaces(canvas,box,count,{vertical=false,polarity='auto'}={}) {
  const iw=canvas?.width,ih=canvas?.height;
  if(!canvas?.getContext || ![iw,ih].every(v=>Number.isSafeInteger(v) && v>0 && v<=8192) ||
     !Array.isArray(box) || box.length!==4 || !box.every(v=>Number.isInteger(v) && v>=0) ||
     !Number.isInteger(count) || count<2 || count>24 ||
     !['auto','light','dark'].includes(polarity)) return;
  const [x,y,u,v]=box;
  if(x+u>10000 || y+v>10000) return;
  const left=Math.round(x*iw/10000),top=Math.round(y*ih/10000);
  const w=Math.round((x+u)*iw/10000)-left,h=Math.round((y+v)*ih/10000)-top;
  if(w*h>262144 || Math.max(w,h)>4096 || Math.min(w,h)<12) return;
  let data;
  try {
    data=canvas.getContext('2d',{willReadFrequently:true}).getImageData(left,top,w,h).data;
  } catch(error) {
    if(error.name==='SecurityError') return;
    throw error;
  }
  const luma=new Uint8Array(w*h);
  for(let i=0;i<luma.length;i++) {
    if(data[4*i+3]!==255) return;
    luma[i]=(data[4*i]+2*data[4*i+1]+data[4*i+2])/4;
  }
  const values=luma.slice().sort(),mid=values[values.length>>1];
  const light=values[Math.floor(values.length*.96)]-mid;
  const dark=mid-values[Math.floor(values.length*.04)];
  const sign=polarity==='auto'?(light>=dark?1:-1):polarity==='light'?1:-1;
  const range=sign===1?light:dark;
  if(range<14) return;
  const typical=Math.sqrt(w*h/count);
  const code=new Int8Array(w*h);
  for(const level of [.45,.36,.56]) {
    for(let j=1;j<h-1;j++) for(let i=j*w+1;i<(j+1)*w-1;i++)
      code[i]=(luma[i]-mid)*sign>=range*level?sign:0;
    const letters=shapes(code,w,h,luma,h).filter(r=>r.height>=Math.max(7,typical*.31) &&
      r.height<=typical*1.4 && r.right-r.left<r.height*1.38 &&
      r.left>1 && r.top>1 && r.bot<h-2 && r.right<w-2);
    if(letters.length!==count) continue;
    const cap=median(letters.map(r=>r.height));
    if(letters.some(r=>r.height<cap*.56 || r.height>cap*1.58)) continue;
    const across=vertical?'y':'x',down=vertical?'x':'y';
    const rows=[];
    for(const letter of letters.sort((a,b)=>a[down]-b[down])) {
      const last=rows.at(-1);
      if(!last || letter[down]-last[0][down]>cap*.78) rows.push([letter]);
      else last.push(letter);
    }
    const ordered=[];
    for(const row of rows) {
      row.sort((a,b)=>a[across]-b[across]);
      const slopes=[];
      for(let j=1;j<row.length;j++) for(let i=0;i<j;i++) {
        const dx=row[j].x-row[i].x,dy=row[j].y-row[i].y;
        if(Math.abs(dx)>cap*.64 && Math.abs(dy)<=Math.abs(dx)*.35) slopes.push(dy/dx);
      }
      const slope=slopes.length?median(slopes):0;
      for(const a of row) ordered.push({...a,slope});
    }
    const tiles=[];
    for(const letter of ordered) {
      let next;
      for(const pad of [.32,.25,.19,.14]) {
        const {x:cx,y:cy,height,slope}=letter;
        const fw=Math.max(height*.88,letter.right-letter.left+1+2*pad*height);
        const fh=height*(1+pad*1.5);
        const l=Math.max(0,Math.round(cx+.5-fw/2)),r=Math.min(w,Math.round(cx+.5+fw/2));
        const a=cy+.5+slope*(l-.5-cx),b=cy+.5+slope*(r-.5-cx);
        const point=(i,j)=>[clamp(Math.round((left+i)*10000/iw),x,x+u),
          clamp(Math.round((top+j)*10000/ih),y,y+v)];
        const quad=[point(l,a-fh/2),point(r,b-fh/2),point(r,b+fh/2),point(l,a+fh/2)];
        const tile={quad,polarity:sign===1?'light':'dark',fringe:.08};
        if(tiles.length && !validTiles([...tiles,tile],box)) continue;
        if(prepareSurface(canvas,tile).reason) continue;
        next=tile;
        break;
      }
      if(!next) break;
      tiles.push(next);
    }
    if(tiles.length===count && validTiles(tiles,box)) return tiles;
  }
}

// A small menu caption can have a tilted baseline, light ink or a blurred
// rim even on a nearly solid background. Stay inside the OCR selection.
// Only propose a face when we can measure its type and fit the full label.
export function suggestLabelSurface(canvas,box,text,{avoid=[],style}={}) {
  const {width:w,height:h}=canvas;
  if(!canvas.getContext || ![w,h].every(Number.isSafeInteger) || Math.min(w,h)<16 ||
     Math.max(w,h)>8192 || !Array.isArray(box) || box.length!==4 ||
     !box.every(v=>Number.isInteger(v) && v>=0) || !Array.isArray(avoid) ||
     typeof text!=='string' || !text.trim() || text.length>80) return;
  const [x,y,u,v]=box,right=x+u,bottom=y+v;
  const width=u*w/10000,height=v*h/10000;
  if(right>10000 || bottom>10000 || height<20 || height>80 ||
     width<2*height || width>16*height || width*height>65536) return;
  for(const b of avoid) {
    if(!Array.isArray(b) || b.length!==4 || !b.every(Number.isInteger) ||
       x<b[0]+b[2] && y<b[1]+b[3] && b[0]<right && b[1]<bottom) return;
  }
  const hint=suggestSurface(canvas,box);
  if(!hint.surface) return;
  // Allow for half-pixel conversion and at most one extra pixel of padding.
  // Discard larger changes and estimates that only fit part of the word.
  const quad=[];
  for(const [a,b] of hint.surface.quad) {
    const l=clamp(a,x,right),t=clamp(b,y,bottom);
    if(Math.abs(l-a)*w>15000 || Math.abs(t-b)*h>15000) return;
    quad.push([l,t]);
  }
  const xs=quad.map(p=>p[0]),ys=quad.map(p=>p[1]);
  const l=Math.min(...xs),t=Math.min(...ys),du=Math.max(...xs)-l,dv=Math.max(...ys)-t;
  if(du<u*.9 || dv<v*.75) return;
  const surface={quad,polarity:hint.surface.polarity,fringe:.08};
  const region=prepareSurface(canvas,surface);
  if(region.reason || !region.capHeight || region.coverage>.9) return;
  const fit=typesetSurface(region,text,style);
  if(!fit.canvas) return;
  fit.canvas.width=fit.canvas.height=0;
  return {surface,box:[l,t,du,dv]};
}

// Short printed labels often have only one pixel of clear paper around
// them. Test a small symmetric margin on a new OCR draft. A successful
// fit is a suggestion only. Leave authored boxes and sign planes alone.
export function suggestLetteringBox(canvas,box,text,{avoid=[],style}={}) {
  const {width:w,height:h}=canvas;
  if(!canvas.getContext || ![w,h].every(Number.isSafeInteger) || Math.min(w,h)<16 ||
     Math.max(w,h)>8192 || !Array.isArray(box) || box.length!==4 ||
     !box.every(v=>Number.isInteger(v) && v>=0) || box[0]+box[2]>10000 ||
     box[1]+box[3]>10000 || !Array.isArray(avoid) ||
     avoid.some(b=>!Array.isArray(b) || b.length!==4 || !b.every(Number.isInteger))) return;
  const [x,y,width,height]=box.map((v,i)=>Math.round(v*(i%2?h:w)/10000));
  if(width<10 || height<8 || height>96 || width*height>65536) return;
  const result=patch=>{
    const fit=typeset(patch,text,style);
    if(fit.canvas) fit.canvas.width=fit.canvas.height=0;
    return fit.reason;
  };
  const reason=result(prepareLettering(canvas,box));
  if(reason!=='dense' && reason!=='overflow') return;
  const limit=Math.min(4,Math.floor(height/5),x,y,w-x-width,h-y-height);
  if(limit<1) return;
  const pixels=canvas.getContext('2d').getImageData(x-limit,y-limit,width+2*limit,height+2*limit);
  for(const pad of [2,3,4,1]) {
    if(pad>limit) continue;
    const candidate=[x-pad,y-pad,width+2*pad,height+2*pad]
      .map((v,i)=>Math.round(v*10000/(i%2?h:w)));
    const [l,t,u,v]=candidate;
    if(l+u>10000 || t+v>10000 ||
       avoid.some(([a,b,c,d])=>l<a+c && t<b+d && a<l+u && b<t+v)) continue;
    const patch=prepareLettering(canvas,candidate);
    if(patch.reason || patch.repeat || patch.edgeInk ||
       patch.limits.some(([a,b])=>a>0 || b<patch.width)) continue;
    // Inspect the original pixels, before any cleaning. The entire new
    // band must match the background, even where no OCR neighbour exists.
    let clear=true;
    for(let j=-pad;clear && j<height+pad;j++) for(let i=-pad;i<width+pad;i++) {
      if(i>=0 && i<width && j>=0 && j<height) continue;
      const p=4*((j+limit)*pixels.width+i+limit);
      if(pixels.data[p+3]!==255 ||
         patch.background.some((tone,k)=>Math.abs(tone-pixels.data[p+k])>24)) {
        clear=false;break;
      }
    }
    if(clear && !result(patch)) return candidate;
  }
}

// A draft phrase changes the words alone. Keep both masks, placements and
// source strings so translated word order need not match the source rows.
function heading(row) {
  const s=row?.surface;
  const source=row?.original ?? row?.text;
  if(typeof source!=='string' || source.length>40 || s?.flow || s?.protect || s?.align ||
      !validSurface(s)) return;
  const text=source.trim();
  if(!/^(?:[A-ZÀ-ÖØ-Þ]{4,}|[А-ЯЁ]{4,})$/u.test(text)) return;
  const [a,b,c,d]=s.quad;
  const width=(b[0]+c[0]-a[0]-d[0])/2;
  const height=(c[1]+d[1]-a[1]-b[1])/2;
  if(width<2*height || height<10 || b[0]<=a[0] || c[0]<=d[0]) return;
  const slope=(b[1]+c[1]-a[1]-d[1])/(2*width);
  if(Math.abs(slope)>.35) return;
  return {row,text,width,height,slope,ink:s.polarity||'dark',
    x:(a[0]+b[0]+c[0]+d[0])/4,y:(a[1]+b[1]+c[1]+d[1])/4};
}

function follows(a,b) {
  const height=(a.height+b.height)/2;
  const gap=b.y-a.y-(a.slope+b.slope)*(b.x-a.x)/2-height;
  return a.row.page===b.row.page && a.ink===b.ink &&
    Math.abs(a.slope-b.slope)<.06 && Math.abs(a.height-b.height)<.23*height &&
    Math.min(a.width,b.width)>.52*Math.max(a.width,b.width) &&
    Math.abs(a.x-b.x)<.16*Math.min(a.width,b.width) &&
    gap>-.12*height && gap<.4*height;
}

// Pass all rows of the page, including protected drafts. Filter pairs for
// editing only after excluding ambiguous blocks of three or more rows.
export function inscriptionPairs(rows) {
  const headings=rows.map(heading).filter(Boolean).sort((a,b)=>a.y-b.y);
  const edges=[],degree=new Map();
  for(const [i,a] of headings.entries()) {
    for(let j=i+1;j<headings.length;j++) {
      const b=headings[j];
      if(!follows(a,b)) continue;
      edges.push([a,b]);
      for(const r of [a,b]) degree.set(r,(degree.get(r)||0)+1);
    }
  }
  return edges.filter(([a,b])=>degree.get(a)===1 && degree.get(b)===1)
    .map(([a,b])=>({rows:[a.row,b.row],original:a.text+' '+b.text,widths:[a.width,b.width]}));
}

// Break only at word spaces. A one-word name or an unspaced script needs
// manual typesetting. This estimate never replaces actual glyph fitting.
export function splitInscription({widths:[left,right]},text) {
  if(typeof text!=='string' || text.length>600 || !(left>0 && right>0)) return null;
  const words=text.trim().split(/ +/u);
  if(words.length<2 || words.length>16 || words.some(s=>!/[\p{L}\p{N}]/u.test(s) || /\s/u.test(s))) return null;
  let best=null,cost=Infinity;
  for(let i=1;i<words.length;i++) {
    const a=words.slice(0,i).join(' '),b=words.slice(i).join(' ');
    const score=Math.max([...a].length/left,[...b].length/right);
    if(score<cost) {cost=score;best=[a,b];}
  }
  return best;
}
