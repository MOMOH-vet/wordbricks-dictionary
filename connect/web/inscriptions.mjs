// Authoring only. Find local bright and dark strokes even when the lettering
// does not sit on an enclosed piece of paper. Keep a rolling window instead
// of allocating two full-page integral images.
import {suggestSurface,validSurface,letteringOverlap} from './surface.mjs';

const MAX_PIXELS=4000000;
const MAX_READS=40;
const clamp=(n,a,b)=>Math.min(b,Math.max(n,a));
const median=values=>values.sort((a,b)=>a-b)[values.length>>1];

function contrast({data,width:w,height:h}) {
  const luma=new Uint8Array(w*h),code=new Int8Array(w*h);
  const radius=clamp(Math.round(Math.min(w,h)/180),4,14);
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
      const band=clamp(deviation*.8,5*area,24*area);
      code[p]=diff< -band ? -1 : diff>band ? 1 : 0;
    }
  }
  return {luma,code};
}

function shapes(code,w,h,luma) {
  // Pixels within the window radius of the edge are always zero.
  const size=w*h;
  const letters=[],stack=new Uint32Array(size),steps=[-w-1,-w,-w+1,-1,1,w-1,w,w+1];
  const maxHeight=clamp(Math.round(Math.min(w,h)*.05),25,95);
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
function rowBox(row,w,h,luma) {
  if(row.length<3) return;
  const size=median(row.map(a=>a.height));
  const left=row[0].left,right=row.at(-1).right+1;
  const width=right-left;
  if(width<size*1.55 || width>size*52 || size<7) return;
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
  if(spread>.098)return;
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
  if(delta<10 || noise>Math.min(delta*.54,38) || density<.18 || density>.57 ||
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
export function inscriptionRegions(patch) {
  const {width,height,data}=patch;
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width<16 || height<16 || width*height>MAX_PIXELS ||
      Math.max(width,height)>4096 || data?.length!==4*width*height) return [];
  const {code,luma}=contrast(patch);
  const rows=group(shapes(code,width,height,luma),width,luma);
  return rows.map(row=>rowBox(row,width,height,luma)).filter(Boolean)
    .sort((a,b)=>b.score-a.score).slice(0,160);
}

function detect(canvas) {
  const ratio=Math.min(1,4096/Math.max(canvas.width,canvas.height),
    Math.sqrt(MAX_PIXELS/(canvas.width*canvas.height)));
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
    return inscriptionRegions(ctx.getImageData(0,0,scaled.width,scaled.height))
      .map(row=>({...row,scaleX:scaled.width/canvas.width,scaleY:scaled.height/canvas.height}));
  } finally {
    if(scaled!==canvas) scaled.width=scaled.height=0;
  }
}

function straight(canvas,region) {
  const {left,right,ya,scaleX,scaleY,high,low,slope,sign,paper,delta,size}=region;
  const strip=canvas.ownerDocument.createElement('canvas');
  const ratio=Math.min(4,26/size,1600/(right-left));
  const w=Math.round(ratio*(right-left)),h=Math.round(ratio*(low-high));
  const pad=12;
  strip.width=w+pad*2;strip.height=h+pad*2;
  const ctx=strip.getContext('2d',{willReadFrequently:true});
  ctx.fillStyle='white';ctx.fillRect(0,0,strip.width,strip.height);
  ctx.setTransform(scaleX*ratio,-slope*scaleX*ratio,0,scaleY*ratio,
    pad-left*ratio,pad+(-ya-high+slope*left)*ratio);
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
export async function inscriptionHints(worker,canvas,{lines,candidates},language) {
  const alphabet=language==='ru' ? /[а-яё]/giu : /\p{Script=Latin}/gu;
  const hints=[];
  let scans=0;
  for(const row of detect(canvas)) {
    if(scans>=MAX_READS) break;
    const seed={box:row.box,surface:{quad:row.quad}};
    if(covered(seed,lines) || covered(seed,candidates) || covered(seed,hints)) continue;
    scans++;
    const strip=straight(canvas,row);
    try {
      const {data}=await worker.recognize(strip,{tessedit_pageseg_mode:'7'},{text:true});
      const text=(data.text||'').trim().replace(/\s+/gu,' ');
      const count=text.match(alphabet)?.length||0;
      const confidence=data.confidence;
      if(!Number.isFinite(confidence) || count<2 || count<text.replace(/\s/gu,'').length*.6 ||
          confidence<(count<=3?84:65)) continue;
      const hint=suggestSurface(canvas,row.box,{quad:row.quad,polarity:row.sign>0?'light':'dark'});
      const placement=hint.reason ? {box:row.box} : hint;
      if(!covered(placement,lines) && !covered(placement,candidates) && !covered(placement,hints))
        hints.push({text,confidence,...placement,reason:'inscription'});
    } finally {strip.width=strip.height=0;}
  }
  return hints.sort((a,b)=>a.box[1]-b.box[1] || a.box[0]-b.box[0]);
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
