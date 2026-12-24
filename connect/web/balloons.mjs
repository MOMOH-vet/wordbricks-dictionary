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
    if(r-l+1>w*.92 || b-t+1>h*.88 || n>w*h*.42) return;
    holes.push({l,r,t,b,n});
    if(holes.length>640) return;
  }
  const fullHeight=v=>v.n>=5 && v.b-v.t>=3 && v.r>v.l;
  const glyphs=holes.filter(fullHeight);
  if(!glyphs.length) return;
  const heights=glyphs.map(v=>v.b-v.t+1).sort((a,b)=>a-b);
  const size=heights[Math.floor(heights.length*.65)];
  if(size<5 || size<Math.min(w,h)*.022) return;
  const chars=holes.filter(v=>v.n>=Math.max(3,size*size*.006)).sort((a,b)=>a.t-b.t);
  if(!chars.length || chars.length>350) return;

  // Distinguish flat paper with contrasting print from holes in the drawing.
  const paper=new Uint32Array(256),dye=new Uint32Array(256);
  let area=0,inkArea=0;
  const shade=(i,j)=>{
    const k=4*((j+y)*width+i+x);
    const value=Math.round((data[k]*3+data[k+1]*6+data[k+2])/10);
    return inverse?255-value:value;
  };
  for(let j=0;j<h;j++) for(let i=0;i<w;i++) {
    const code=mask[(j+1)*padded+i+1];
    if(code===1) {paper[shade(i,j)]++;area++;}
    if(code===3) {dye[shade(i,j)]++;inkArea++;}
  }
  const percentile=(hist,target)=>{
    for(let n=0;n<256;n++) if((target-=hist[n])<0) return n;
    return 255;
  };
  const tone=percentile(paper,area*.5),contrast=tone-percentile(dye,inkArea*.25);
  const noise=percentile(paper,area*.75)-percentile(paper,area*.25);
  const clean=tone>=196 && noise<=16 && contrast>=94;
  if(contrast<54 || noise>30) return;

  // A chain of connected balloons shares a single outline. Cut only across
  // a blank band with a narrow join, never through a character or at a
  // normal line break in a tall paragraph.
  const groups=[];
  let top=0,start=0,end=0;
  for(let k=0;k<chars.length;k++) {
    const gap=chars[k].t-end;
    if(k>0 && gap>=size*1.15) {
      let narrow=w;
      for(let j=end;j<chars[k].t;j++) {
        let span=0;
        for(let i=0;i<w;i++) if(mask[(j+1)*padded+i+1]===1) span++;
        narrow=Math.min(narrow,span);
      }
      if(narrow<w*.5) {
        const cut=end+Math.floor(gap/2);
        groups.push({top,bottom:cut,letters:chars.slice(start,k)});
        if(groups.length>=8) return;
        top=cut;start=k;
      }
    }
    end=Math.max(end,chars[k].b+1);
  }
  groups.push({top,bottom:h,letters:chars.slice(start)});

  function boxOf(u,v,e,f) {
    const x0=Math.floor((x+u)*10000/width),y0=Math.floor((y+v)*10000/height);
    return [x0,y0,Math.ceil((x+e)*10000/width)-x0,Math.ceil((y+f)*10000/height)-y0];
  }
  const regions=[];
  for(const {top,bottom,letters} of groups) {
    const l=Math.min(...letters.map(v=>v.l)),r=Math.max(...letters.map(v=>v.r));
    const t=letters[0].t,b=Math.max(...letters.map(v=>v.b));
    const ink=letters.reduce((sum,v)=>sum+v.n,0);
    const density=ink/((r-l+1)*(b-t+1));
    if(density<.07 || density>.78 || ink<w*(bottom-top)*(clean ? .005 : .018) ||
        (r-l+1)<w*(clean ? .14 : .19) || (b-t+1)<(bottom-top)*.06 ||
        b-t>size*(clean?22:10) || r-l>size*60) continue;
    const full=letters.filter(fullHeight);
    const similar=full.filter(v=>v.b-v.t+1>=size*.48 && v.b-v.t+1<=size*1.85);
    if(!similar.length || similar.length<full.length*.46) continue;
    if(inverse && letters.some(v=>v.b-v.t+1>size*2.55)) continue;
    const aligned=similar.some(a=>similar.some(b=>a!==b && Math.abs(a.b-b.b)<size*.52));
    if(!aligned && !(clean && !inverse && size>=8 && density>=.15 && density<=.65)) continue;
    const padding=clamp(Math.round(size*.17),2,12);
    const a=Math.max(0,l-padding),c=Math.max(top,t-padding);
    const right=Math.min(w,r+padding+1),low=Math.min(bottom,b+padding+1);
    const pixels=new Uint8Array((right-a)*(low-c));
    for(let j=c;j<low;j++) for(let i=a;i<right;i++) {
      if(mask[(j+1)*padded+i+1]===3) pixels[(j-c)*(right-a)+i-a]=255-shade(i,j);
    }
    regions.push({box:boxOf(a,c,right,low),outline:boxOf(0,top,w,bottom),inverse,letterHeight:size,ink,
      width:right-a,height:low-c,pixels,characters:similar.length,clean,
      density,uniformity:similar.length/full.length});
  }
  return regions;
}

export function balloonRegions({data,width,height}) {
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
      width<12 || height<12 || width*height>MAX_PIXELS || data?.length!==width*height*4)
    return [];
  const stride=width+2, area=stride*(height+2), low=Math.max(100,Math.ceil(width*height*.00025));
  const labels=new Int32Array(area),queue=new Int32Array(area);
  const steps=offsets(stride),found=[];
  // Keep antialiasing on pure white stock. On shaded, aged or textured
  // paper the same threshold would break the outlines before the flood.
  let bright=0,white=0;
  for(let i=0;i<data.length;i+=4*17) {
    if(data[i+3]<220) continue;
    const value=(data[i]+2*data[i+1]+data[i+2])/4;
    if(value>=174) bright++;
    if(value>=245) white++;
  }
  const threshold=white>bright*.5 ? 210 : 174;
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) {
    const i=(y*width+x)*4;
    if(data[i+3]<220) continue;
    const luminance=(data[i]*3+data[i+1]*6+data[i+2])/10;
    labels[(y+1)*stride+x+1]=luminance>=threshold?-1:luminance<=44?-2:0;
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
    if(end<low || w<15 || h<12 || w*h>width*height*.5 || end<w*h*.2 ||
        end>w*h*.996 || w*h>budget) continue;
    budget-=w*h;
    const regions=inspect(labels,tag,stride,[l,t,w,h],queue,width,height,code===-2,data);
    if(regions?.length) {
      found.push(...regions.slice(0,MAX_REGIONS-found.length));
      if(found.length>=MAX_REGIONS) break;
    }
  }
  // A dark illustration around a light balloon can itself form a large
  // enclosing hole. Keep the inner lettering and do not scan across it.
  return found.filter(r=>!found.some(o=>o!==r && o.inverse!==r.inverse &&
    o.clean && o.characters>=2 && o.box[2]*o.box[3]<r.box[2]*r.box[3]*.65 &&
    overlap(r.box,o.box)>=o.box[2]*o.box[3]*.8));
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
function isolated(canvas,region,desired,native) {
  const {width,height,pixels,letterHeight}=region;
  const page=canvas.ownerDocument.createElement('canvas');
  const [x,y,w,h]=region.box;
  // Re-read fine print at the source resolution through the glyph mask.
  // Using only the downscaled component loses serifs and punctuation.
  const fine=native && letterHeight<21 && canvas.width*w/10000>width*1.15;
  const factor=fine?Math.min(4,canvas.width*w/10000/width,Math.sqrt(900000/(width*height))):1;
  page.width=Math.round(width*factor);
  page.height=Math.round(height*factor);
  const ctx=page.getContext('2d',{willReadFrequently:true});
  if(fine) ctx.drawImage(canvas,x*canvas.width/10000,y*canvas.height/10000,
    w*canvas.width/10000,h*canvas.height/10000,0,0,page.width,page.height);
  const data=fine?ctx.getImageData(0,0,page.width,page.height):ctx.createImageData(width,height);
  for(let j=0;j<page.height;j++) for(let i=0;i<page.width;i++) {
    const k=4*(j*page.width+i),u=Math.floor(i*width/page.width),v=Math.floor(j*height/page.height);
    const p=v*width+u;
    let value=255-pixels[p];
    if(fine) {
      const ink=pixels[p] || (u && pixels[p-1]) || (u<width-1 && pixels[p+1]) ||
        pixels[p-width] || pixels[p+width];
      if(ink) {
        value=Math.round((data.data[k]*3+data.data[k+1]*6+data.data[k+2])/10);
        if(region.inverse) value=255-value;
      }
    }
    data.data[k]=data.data[k+1]=data.data[k+2]=value;
    data.data[k+3]=255;
  }
  ctx.putImageData(data,0,0);
  // Very large brush lettering and tiny print both benefit from a pass
  // near the typical x-height of the recognition model.
  const dest=canvas.ownerDocument.createElement('canvas');
  const scale=Math.min(4,desired/letterHeight,Math.sqrt(900000/(width*height)));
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

// A single isolated consonant at the end of a Russian sentence, or a
// word beginning with a hard/soft sign, can be a side effect of masking.
// Spend the two unused retries on the unmasked source at different scales.
// Require the complete reading to agree, except for the split itself.
async function readJoinedWord(worker,canvas,region,first) {
  const raw=first.text;
  const gap=/[а-яё]{3} (?:[ъьы](?=[а-яё])|[гдлмнпрстфхцчшщ](?=[.!?…](?: |$)))/u.exec(raw);
  if(!gap || raw.length>600) return;
  const split=gap.index+3;
  const [x,y,w,h]=region.box.map((v,i)=>Math.round(v*(i%2?canvas.height:canvas.width)/10000));
  if(w<=0 || h<=0) return;
  let text,confidence=first.confidence;
  for(const em of [28,40]) {
    const scale=em*region.width/(region.letterHeight*w);
    const width=Math.round(w*scale),height=Math.round(h*scale);
    if(width*height>900000 || Math.max(width,height)>4096 || Math.min(width,height)<8) return;
    const crop=canvas.ownerDocument.createElement('canvas');
    try {
      crop.width=width+24;crop.height=height+24;
      const ctx=crop.getContext('2d',{willReadFrequently:true});
      ctx.fillStyle='white';ctx.fillRect(0,0,crop.width,crop.height);
      ctx.imageSmoothingQuality='high';
      ctx.drawImage(canvas,x,y,w,h,12,12,width,height);
      const pixels=ctx.getImageData(12,12,width,height);
      for(let i=0;i<pixels.data.length;i+=4) {
        const grey=(3*pixels.data[i]+6*pixels.data[i+1]+pixels.data[i+2])/10;
        const ink=region.inverse?255-grey:grey;
        pixels.data[i]=pixels.data[i+1]=pixels.data[i+2]=(ink-100)*2.5;
      }
      ctx.putImageData(pixels,12,12);
      const {data}=await worker.recognize(crop,{tessedit_pageseg_mode:'6'},{text:true,blocks:true});
      const value=normalize(data.text||'');
      if(value.length!==raw.length-1 || value.slice(0,split)!==raw.slice(0,split) ||
         !/[а-яё]/u.test(value[split]) || value.slice(split+1)!==raw.slice(split+2) ||
         (text && value!==text) || !(data.confidence>=80)) return;
      const words=(data.blocks||[]).flatMap(b=>(b.paragraphs||[]).flatMap(p=>(p.lines||[]).flatMap(l=>l.words||[])));
      const index=raw.slice(0,split).split(' ').length-1,word=words[index];
      if(word?.text!==value.split(' ')[index] || !(word?.confidence>=80)) return;
      text=value;
      confidence=Math.min(confidence,data.confidence,word.confidence);
    } finally {crop.width=crop.height=0;}
  }
  return {text,confidence,conflict:true,splitReading:raw};
}

async function readRegion(worker,canvas,region,language) {
  const size=region.letterHeight;
  const first=size>72 ? 50 : Math.max(23,size);
  const samples=[];
  for(const height of [first,size>72?36:first===32?28:32,size>72?28:24]) {
    const page=isolated(canvas,region,height,samples.length===0);
    try {
      const {data}=await worker.recognize(page,{tessedit_pageseg_mode:'6'},{text:true});
      samples.push({text:normalize(data.text||''),confidence:data.confidence || 0});
    } finally {page.width=page.height=0;}
    if(samples[0].confidence>=78 || (samples.length===2 && samples[0].text===samples[1].text)) break;
  }
  if(language==='ru' && samples.length===1) {
    const joined=await readJoinedWord(worker,canvas,region,samples[0]);
    if(joined) return joined;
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

// A caption may have no outline. Give sentence endings and accents a little
// space only if the rim, gap and both rows share a plain, opaque background.
function captionBox(canvas,first,last,all) {
  const [x,y,w,h]=first.box,[u,v,a,b]=last.box;
  const dy=Math.ceil(Math.min(h,b)*.2),dx=Math.ceil(dy*canvas.height/canvas.width);
  const l=Math.min(x,u)-dx,t=y-dy,r=Math.max(x+w,u+a)+dx,d=v+b+dy;
  if(l<0 || t<0 || r>10000 || d>10000) return;
  const box=[l,t,r-l,d-t];
  if(all.some(item=>item!==first && item!==last && overlap(box,item.box)>0)) return;
  const horizontal=i=>Math.round(i*canvas.width/10000);
  const vertical=i=>Math.round(i*canvas.height/10000);
  const left=horizontal(l),top=vertical(t);
  const width=horizontal(r)-left,height=vertical(d)-top;
  if(width*height>240000 || width<8 || height<8) return;
  const ctx=canvas.getContext('2d');
  if(!ctx) return;
  const {data}=ctx.getImageData(left,top,width,height);
  const paper=(data[0]+data[1]+data[2])/3;
  if(paper>32 && paper<223) return;
  const bounds=(i,j,k,m)=>[horizontal(i)-left,vertical(j)-top,
    horizontal(i+k)-left,vertical(j+m)-top];
  const one=bounds(x,y,w,h),two=bounds(u,v,a,b);
  const inside=(box,i,j)=>i>=box[0] && j>=box[1] && i<box[2] && j<box[3];
  const em=two[3]-two[1];
  let clear=0,marks=0,connected=false;
  for(let j=0;j<height;j++) for(let i=0;i<width;i++) {
    const p=(j*width+i)*4;
    if(data[p+3]!==255) return;
    if(Math.abs(data[p]-data[0])<32 && Math.abs(data[p+1]-data[1])<32 &&
       Math.abs(data[p+2]-data[2])<32) clear++;
    else if(i===two[2]-1 && j>=two[1]+em*.55 && j<two[3]) connected=true;
    else if(!inside(one,i,j) && !inside(two,i,j)) {
      // A period may protrude past the OCR rectangle. Only admit a tiny
      // mark on the baseline that stays clear of the new outside edge.
      if(!last.text.endsWith('.') || i<two[2] || i>=width-1 || j>=two[3] ||
          j<two[1]+em*.55 || ++marks>em*em*.035) return;
    }
  }
  if((!marks || connected) && clear>=width*height*.6) return box;
}

// A sparse OCR rectangle can stop in the middle of its last letter or
// just before punctuation. Stop at blank columns before any panel edge.
function captionEnd(canvas,line,all) {
  if(line.balloon || line.surface || !(line.confidence>=80) || !line.text.includes(' ') ||
     !/^\p{L}.{4,100}\p{Ll}$/u.test(line.text)) return;
  const [x,y,w,h]=line.box;
  const top=Math.round(y*canvas.height/10000),bottom=Math.round((y+h)*canvas.height/10000);
  const em=bottom-top,right=Math.round((x+w)*canvas.width/10000);
  const margin=Math.ceil(em*.22),width=Math.ceil(em*1.1);
  if(em<12 || em>100 || top<margin || bottom+margin>canvas.height || right+width>canvas.width) return;
  const ctx=canvas.getContext('2d');
  if(!ctx) return;
  const {data}=ctx.getImageData(right,top-margin,width,em+2*margin);
  const paper=data[0];
  if(paper>32 && paper<223) return;
  let end=-1;
  for(let i=0;i<width;i++) {
    if(i-end>margin) break;
    let ink=false;
    for(let j=0;j<em+2*margin;j++) {
      const p=(j*width+i)*4;
      if(data[p+3]!==255) return;
      if(Math.abs(data[p]-paper)<50) continue;
      if(j<margin*.55 || j>=em+margin) return;
      ink=true;
    }
    if(ink) end=i;
  }
  if(end<0 || end>=width-margin) return;
  const dy=Math.ceil(h*.09),extra=Math.ceil((end+1)*10000/canvas.width);
  const trial={...line,box:[x,y-dy,w+extra,h+dy]};
  const box=captionBox(canvas,trial,trial,all.filter(r=>r!==line));
  if(box) return {trial,box,inverse:paper<128};
}

async function recoverCaptions(worker,canvas,lines,others,budget) {
  if(!canvas.getContext || !canvas.ownerDocument || lines.length>200) return;
  for(let index=0;index<lines.length && budget>0;index++) {
    const line=lines[index],info=captionEnd(canvas,line,lines.concat(others));
    if(!info) continue;
    budget--;
    const {trial,box,inverse}=info;
    const [x,y,w,h]=box.map((p,i)=>Math.round(p*(i%2?canvas.height:canvas.width)/10000));
    const crop=canvas.ownerDocument.createElement('canvas');
    try {
      const scale=Math.min(3,42/h,1800/w),pad=12;
      crop.width=Math.round(w*scale)+2*pad;
      crop.height=Math.round(h*scale)+2*pad;
      const ctx=crop.getContext('2d',{willReadFrequently:true});
      ctx.fillStyle='white';
      ctx.fillRect(0,0,crop.width,crop.height);
      ctx.drawImage(canvas,x,y,w,h,pad,pad,crop.width-2*pad,crop.height-2*pad);
      if(inverse) {
        const pixels=ctx.getImageData(pad,pad,crop.width-2*pad,crop.height-2*pad);
        for(let i=0;i<pixels.data.length;i+=4) {
          for(let j=i;j<i+3;j++) pixels.data[j]=255-pixels.data[j];
        }
        ctx.putImageData(pixels,pad,pad);
      }
      const {data}=await worker.recognize(crop,{tessedit_pageseg_mode:'7'},{text:true});
      const text=normalize(data.text||'');
      if(data.confidence>=80 && text.startsWith(line.text) &&
          /^\p{Ll}?[.!?…]$/u.test(text.slice(line.text.length))) {
        lines[index]={...trial,text,rawText:line.text,recoveredEnding:true,
          confidence:Math.min(data.confidence,line.confidence),review:true};
      }
    } finally {crop.width=crop.height=0;}
  }
}

// Only link a leading clause and its unique lower-case continuation. Leave
// headings, sign planes, separate sentences and other ambiguous rows alone.
export function groupCaptions(canvas,lines,others=[],{hints=false}={}) {
  if(!canvas.getContext || lines.length>200) return lines;
  const free=lines.filter(l=>{
    if(l.balloon || !(l.confidence>=80)) return false;
    if(!l.surface) return true;
    if(!hints || l.surface.flow || l.surface.protect) return false;
    const [a,b,c,d]=l.surface.quad;
    return Math.max(Math.abs(a[1]-b[1]),Math.abs(c[1]-d[1]))<l.box[3]*.12;
  });
  if(!free.length) return lines;
  const all=lines.concat(others),replacements=new Map(),joined=new Set();
  for(const first of free) {
    if(!/^\p{Lu}.*\p{Ll}$/u.test(first.text) || !first.text.includes(' ')) continue;
    const [x,y,w,h]=first.box;
    const matches=free.filter(line=>{
      if(joined.has(line) || !/^\p{Ll}.*\p{Ll}[.!?…]$/u.test(line.text)) return false;
      const [u,v,a,b]=line.box,em=h*canvas.height/canvas.width;
      const gap=v-y-h;
      return gap>=0 && gap<h*.55 && Math.min(h,b)>=Math.max(h,b)*.78 &&
        Math.min(w,a)>=Math.max(w,a)*.5 &&
        Math.min(Math.abs(x-u),Math.abs(x+w/2-u-a/2))<em*.4;
    });
    if(matches.length!==1) continue;
    const last=matches[0],box=captionBox(canvas,first,last,all);
    if(!box) continue;
    const recovered=last.recoveredEnding?{rawText:first.text+' '+last.rawText,recoveredEnding:true}:{};
    replacements.set(first,{text:first.text+' '+last.text,box,review:true,...recovered,...(hints?{reason:'caption'}:{}),
      confidence:Math.min(first.confidence,last.confidence)});
    joined.add(last);
  }
  if(!hints) for(const line of free) {
    if(!/^\p{Lu}.*\p{Ll}[.!?…]$/u.test(line.text) || !line.text.includes(' ')) continue;
    const box=captionBox(canvas,line,line,all);
    if(box) replacements.set(line,{...line,box});
  }
  return lines.filter(line=>!joined.has(line)).map(line=>replacements.get(line)||line);
}

// Mixing scripts in a page-wide OCR pass can change common Cyrillic words
// to Latin lookalikes. Recheck only suspect words inside an existing group.
// The original string remains available to the author and no box moves.
export function termCheck(terms) {
  return {terms:new Set(terms),remaining:8,
    lengths:new Set(terms.flatMap(t=>[t.length-1,t.length,t.length+1]))};
}
export async function checkLatinTerms(line,latin,read) {
  if(latin.remaining<=0 || line.text.length>600) return line;
  const single=line.reason==='confidence';
  if(single && !/^\S{2,41}[.!?…]$/u.test(line.text)) return line;
  const tokens=line.text.split(' ');
  const parts=word=>word.match(/^([«“"'(]*)(.+?)([.,!?:;…»”"']*)$/u);
  const suspects=[];
  for(const [i,token] of tokens.entries()) {
    const match=parts(token);
    if(!match || !/[А-ЯЁ].*[А-ЯЁ]|^\d\)$/u.test(match[2])) continue;
    if(latin.lengths.has(match[2].length)) suspects.push([i,match]);
  }
  if(!suspects.length) return line;
  if(latin.unavailable) return {...line,review:true,termCheck:'unavailable'};
  latin.remaining--;
  let words;
  try {words=await read();}
  catch {
    latin.unavailable=true;
    return {...line,review:true,termCheck:'unavailable'};
  }
  if(!Array.isArray(words) || words.length!==tokens.length) return line;
  let score=line.confidence;
  const matchedTerms=[];
  for(const [i,match] of suspects) {
    const word=words[i];
    if(typeof word?.text!=='string') continue;
    const term=parts(word.text)?.[2];
    // Before moving a weak hint to the draft, require confirmation of the
    // whole token, including the punctuation. Never infer other words.
    if(single && (word.confidence<85 || word.text!==match[1]+term+match[3])) continue;
    if(!latin.terms.has(term) || !Number.isFinite(word.confidence) ||
      word.confidence<(term.length<=2?75:70) || Math.abs(term.length-match[2].length)>1) continue;
    tokens[i]=match[1]+term+match[3];
    matchedTerms.push(term);
    score=Math.min(score,word.confidence);
  }
  const text=tokens.join(' ');
  return text===line.text ? line : {...line,rawText:line.text,text,matchedTerms,confidence:score,review:true};
}

// A logo can be read confidently in the wrong script. Use only the
// remaining second-alphabet budget, after dialogue. Require the complete
// name, its original case and every word. The author makes the final call.
export async function checkLabelNames(canvas,scan,latin,names) {
  const lines=[],candidates=[];
  async function inspect(line) {
    const original=line.text;
    if(names.includes(original)) return {text:original};
    if(latin.remaining<=0 || latin.unavailable || !canvas.ownerDocument ||
       original.length>44 || !/[А-Яа-яЁё]/u.test(original) || /[?!….,:;«»]/u.test(original)) return;
    const words=original.replace(/^\|\s*|\s*\|$/gu,'').split(' ');
    if(!names.some(name=>{
      const parts=name.split(' ');
      return words.length===parts.length && words.every((word,i)=>Math.abs(word.length-parts[i].length)<=1);
    })) return;
    const [x,y,w,h]=line.box.map((v,i)=>Math.round(v*(i%2?canvas.height:canvas.width)/10000));
    if(h<6 || w<1.25*h || w>28*h || x<0 || y<0 || x+w>canvas.width || y+h>canvas.height) return;
    const crop=canvas.ownerDocument.createElement('canvas');
    latin.remaining--;
    try {
      const scale=Math.min(3,40/h);
      crop.width=Math.round(w*scale);
      crop.height=Math.round(h*scale);
      crop.getContext('2d').drawImage(canvas,x,y,w,h,0,0,crop.width,crop.height);
      const read=await latin.read(crop,'7');
      if(!Array.isArray(read) || read.length!==words.length ||
         read.some(w=>typeof w?.text!=='string' || !Number.isFinite(w.confidence) || w.confidence<80)) return;
      const text=read.map(w=>w.text).join(' ').replace(/^\||\|$/gu,'');
      if(names.includes(text)) return {text,rawText:original,matchedTerms:[text],
        confidence:Math.min(...read.map(w=>w.confidence))};
    } catch {
      latin.unavailable=true;
      return {termCheck:'unavailable'};
    } finally {crop.width=crop.height=0;}
  }
  // Spend the budget on automatic rows first. A browser may return
  // identical geometry as a low-confidence hint, especially on small logos.
  for(const [rows,keep] of [[scan.lines,lines],[scan.candidates,candidates]]) {
    for(const line of rows) {
      const match=await inspect(line);
      if(match?.text) candidates.push({...line,...match,reason:'preserve',review:true});
      else keep.push(match?{...line,...match,review:true}:line);
    }
  }
  return {lines,candidates:candidates.sort(byPosition)};
}

export async function scanBalloons(worker,canvas,sparse,language,dialogue,latin) {
  if(!canvas.ownerDocument) return sparse;
  const regions=detectBalloons(canvas);
  const lines=[],candidates=[],claimed=new Set(),uncertain=[];
  const all=[...sparse.lines,...sparse.candidates];
  const alphabet=language==='ru'?/[а-яё]/giu:/\p{Script=Latin}/gu;
  let scans=0;
  for(const region of regions) {
    const {box,characters,letterHeight,density,uniformity}=region;
    const parts=all.filter(line=>!claimed.has(line) &&
      overlap(line.box,box)>=line.box[2]*line.box[3]*.60).sort(byPosition);
    const confident=parts.filter(line=>!line.reason);
    // A small heading above a much larger icon is not a speech balloon.
    if(region.inverse && confident.length &&
       !confident.some(p=>overlap(p.box,box)>=box[2]*box[3]*.34)) continue;
    const flat=region.clean && !region.inverse && density>=.09 &&
      region.width>=letterHeight*1.05 && region.height<=letterHeight*22;
    const evidence=flat ||
      characters>=2 && density>(letterHeight<14 ? .18 : .12) && uniformity>=.6 &&
      region.width>=letterHeight*1.6 && region.height<=letterHeight*7;
    if(!confident.length && !evidence) continue;
    if(confident.length && !evidence && !confident.some(p=>overlap(p.box,box)>=box[2]*box[3]*.45))
      continue;
    if(++scans>20) break;
    const {text,confidence,conflict,splitReading}=await readRegion(worker,canvas,region,language);
    const count=text.match(alphabet)?.length||0;
    const short=region.clean && count===1 && confidence>=72 &&
      /^\p{L}[.!?…]{1,3}$/u.test(text) && characters<=3;
    const reliable=short || dialogue(text,confidence,language);
    if(!confident.length && !reliable && count<=2 && count && confidence<55) continue;
    if(!confident.length && !reliable && (count<2 || confidence<20)) {
      const unreadable=characters>=4 && letterHeight>=14 && density>.16;
      const fragment=region.clean && count===1 && characters<=3 && /[.!?…]$/.test(text);
      if(evidence && (unreadable && (!text || count || /^[!?….]+$/u.test(text)) || fragment))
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
    if(!preferSparse && splitReading) line.splitReading=splitReading;
    if(short || conflict || letterHeight>72 || /[а-яё][А-ЯЁ]|\d\)[.!?]|\p{L}[!|]\s+\p{Ll}/u.test(best)) line.review=true;
    const verify=async()=>{
      const height=letterHeight>72?50:Math.max(23,letterHeight);
      const page=isolated(canvas,region,height,true);
      try {return await latin.read(page);}
      finally {page.width=page.height=0;}
    };
    if((short && best===text) || dialogue(best,score,language)) {
      lines.push(latin?await checkLatinTerms(line,latin,verify):line);
    } else if(latin) uncertain.push({line,verify});
    else candidates.push({...line,reason:'confidence'});
  }
  // Give the regular dialogue pass priority over isolated names.
  for(const {line,verify} of uncertain) {
    const result=await checkLatinTerms({...line,reason:'confidence'},latin,verify);
    if(result.matchedTerms) {
      const {reason,...confirmed}=result;
      lines.push(confirmed);
    } else candidates.push(result);
  }
  for(const line of all) {
    if(claimed.has(line)) continue;
    const letters=line.text.toLowerCase().replace(/[^\p{L}]/gu,'');
    if(letters && lines.some(r=>r.balloon &&
      overlap(r.box,line.box)>=Math.min(line.box[2]*line.box[3],r.box[2]*r.box[3])*.36 &&
      r.text.toLowerCase().replace(/[^\p{L}]/gu,'').includes(letters))) continue;
    const count=line.text.match(alphabet)?.length || 0;
    if(!line.reason && (line.confidence>=65 || !claimed.size)) lines.push(line);
    else if((line.confidence>=(count<3 ? 78 : 55) ||
      (line.reason==='punctuation' && line.confidence>=55)) && quietPaper(canvas,line.box))
      candidates.push({...line,reason:line.reason||'confidence'});
  }
  await recoverCaptions(worker,canvas,lines,candidates,Math.min(4,20-scans));
  return {lines:groupCaptions(canvas,lines,candidates).sort(byPosition),candidates:candidates.sort(byPosition)};
}

// Suggest runs of long printed vertical columns on light paper. Geometry
// alone can also match a drawing. Use these only as regions for a second
// OCR pass, never as accepted text, evidence of a blank page or an eraser.
export function verticalTextRegions({width,height,data}) {
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width<48 || height<64 ||
     width>8192 || height>8192 || width*height>16*1024*1024 || data?.length!==width*height*4) return [];
  const top=Math.floor(height*.01),bottom=height-top;
  const dark=new Uint16Array(width),paper=new Uint16Array(width),colour=new Uint16Array(width);
  const tone=i=>(data[i]+2*data[i+1]+data[i+2])*.25;
  for(let y=top;y<bottom;y++) for(let x=0,i=4*y*width;x<width;x++,i+=4) {
    if(data[i+3]<250) continue;
    const v=tone(i);
    if(v<172) dark[x]++;
    if(v>=224) paper[x]++;
    if(Math.max(data[i],data[i+1],data[i+2])-Math.min(data[i],data[i+1],data[i+2])>12) colour[x]++;
  }
  const columns=[];
  const present=x=>dark[x]>Math.max(2,height*.0018) && paper[x]>height*.47 && colour[x]<height*.04;
  for(let x=0;x<width;) {
    if(!present(x)) {x++;continue;}
    const left=x;
    while(x<width && present(x)) x++;
    const w=x-left;
    if(w<6 || w>Math.min(180,width*.1,height*.14)) continue;
    // Keep a short section label alongside longer columns. Ignore isolated
    // specks at a page edge and reject uninterrupted rules or large fills.
    let first=height,last=-1,previous=-1,start=0,count=0,best=0,strokes=0;
    for(let y=top;y<bottom;y++) {
      let ink=0;
      for(let i=4*(y*width+left);i<4*(y*width+x);i+=4)
        if(data[i+3]>=250 && tone(i)<178) ink++;
      if(ink<Math.max(1,w*.04)) continue;
      if(previous===-1 || y-previous>2*w) {start=y;count=0;strokes=0;}
      if(ink<w*.85) strokes++;
      previous=y;
      count++;
      if(count>best && strokes>count*.5) {best=count;first=start;last=y;}
    }
    if(last-first+1>=w && best>=w*.32)
      columns.push({left,right:x,w,top:first,bottom:last+1,tall:last-first>=w*6 && best>=w*3});
  }
  const groups=[];
  for(const col of columns) {
    const group=groups.at(-1),other=group?.at(-1);
    if(!other || Math.max(other.w,col.w)>2.1*Math.min(other.w,col.w) ||
        col.left-other.right>1.9*Math.max(col.w,other.w) ||
        Math.min(other.bottom,col.bottom)<Math.max(other.top,col.top)) groups.push([col]);
    else group.push(col);
  }
  const output=[];
  for(const group of groups) {
    const tall=group.filter(c=>c.tall);
    if(tall.length<2) continue;
    const margin=Math.ceil(Math.max(...tall.map(c=>c.w))*.3);
    const box=[Math.max(0,group[0].left-margin), Math.max(0,Math.min(...group.map(c=>c.top))-margin),
      Math.min(width,group.at(-1).right+margin), Math.min(height,Math.max(...group.map(c=>c.bottom))+margin)];
    const [l,t,r,b]=box;
    if((r-l)*(b-t)>4*1024*1024) continue;
    const bounds=[l,t,r-l,b-t];
    if(lightPaper({data,width},bounds)) output.push({box:bounds,columns:group.length});
    if(output.length>=12) break;
  }
  return addColumns({width,height,data},output.reverse());
}

function localColumns({data,width,height}) {
  // Accumulate per-column ink counts for a sliding horizontal band. Never
  // require the entire page column to be free of art.
  if(width<128 || height<128) return [];
  const step=Math.ceil(Math.max(8,Math.min(width,height)/56));
  // One byte per pixel. 0 paper, 1 dark strokes, 2 colour or transparency.
  const ink=new Uint8Array(width*height),dark=new Uint16Array(width),bad=new Uint16Array(width);
  const runs=[];
  for(let i=0,p=0;i<data.length;i+=4,p++) {
    const v=(data[i]+2*data[i+1]+data[i+2])*.25;
    const chroma=Math.max(data[i],data[i+1],data[i+2])-Math.min(data[i],data[i+1],data[i+2]);
    ink[p]=data[i+3]<250||chroma>16?2:v<145?1:0;
  }
  const bands=(y,inc)=>{
    for(let i=y*width,x=0;x<width;x++,i++) {
      if(ink[i]===1)dark[x]+=inc;
      if(ink[i]===2)bad[x]+=inc;
    }
  };
  const size=step*5;
  for(let y=0;y<size;y++)bands(y,1);
  for(let top=0;top+size<=height;top+=step) {
    if(top) for(let y=top-step;y<top;y++) {bands(y,-1);bands(y+size,1);}
    const visible=x=>dark[x]>Math.max(1,size*.008)&&bad[x]<size*.06;
    for(let l=0;l<width;) {
      if(!visible(l)) {l++;continue;}
      let r=l+1;
      while(r<width && visible(r))r++;
      const w=r-l,x=l;
      l=r;
      if(w<6||w>size*.36) continue;
      let t=-1,b=-1,count=0,dense=0,marked=0;
      for(let y=top;y<top+size;y++) {
        let n=0;
        for(let i=y*width+x;i<y*width+r;i++) if(ink[i]===1)n++;
        if(n>w*.8)dense++;
        if(n<Math.max(1,w*.05)) continue;
        if(t<0)t=y;
        b=y; count+=n;marked++;
      }
      if(b-t<w*1.8||marked<w*1.15 || dense>marked*.22||count<.077*(b-t+1)*w||count>.44*(b-t+1)*w) continue;
      // Extend a run only when consecutive bands see the same column.
      let best;
      for(let j=runs.length-1;j>=0&&j>=runs.length-256;j--) {
        const run=runs[j],overlap=Math.min(r,run.r)-Math.max(x,run.l);
        if(run.b>=t && run.t<b && overlap>.66*Math.max(w,run.r-run.l)) {best=run;break;}
      }
      if(best) {
        best.t=Math.min(t,best.t);best.b=Math.max(b,best.b);
        best.l=Math.min(x,best.l);best.r=Math.max(r,best.r);best.n++;
      } else if(runs.length<4096) runs.push({l:x,r,t,b,n:1});
      else return [];
    }
  }
  // Keep long runs with quiet margins and recurring spaces. Avoid
  // mistaking a balloon outline for the end of a line of characters.
  const found=[],short=[];
  for(const {l,r,t,b,n} of runs) {
    const w=r-l;
    if(n<2||w<Math.max(6,step*.56)||b-t<w*1.8) continue;
    const border=Math.ceil(w*.11);
    if(l<border||r+border>=width) continue;
    let first=-1,last=-1,marks=0,clean=0,noise=0,gaps=0,solid=0,span;
    const spans=[];
    for(let y=t;y<=b;y++) {
      let edge=0,cover=0;
      for(let x=l-border,p=y*width+x;x<r+border;x++,p++) {
        if(x<l||x>=r) { if(ink[p]!==0)edge++;continue; }
        if(ink[p]===1)cover++;
        if(ink[p]===2)noise++;
      }
      if(!edge)clean++;
      if(cover<Math.max(1,w*.07)) continue;
      if(last<0 || y-last>w*.5) {
        span={y,end:y,rows:0};
        spans.push(span);
      }
      span.end=y;
      span.rows++;
      if(cover>=w*.78)solid++;
      if(last>=0 && y-last>1)gaps++;
      if(first<0)first=y;
      last=y;
      marks++;
    }
    if(!marks) continue;
    const h=last-first+1;
    for(const {y,end,rows} of spans) {
      const len=end-y+1;
      if(short.length<2048 && len>=w*1.8 && len<w*4.7 && rows>len*.53) short.push([l,y,w,len]);
    }
    if(clean<h*.93||marks<h*.45||noise>h*w*.015||gaps<h/w*.48||solid>h*.09) continue;
    const text=spans.filter(s=>s.rows>=w*.5);
    if(!text.length) continue;
    first=text[0].y;
    last=text.at(-1).end;
    if(last-first>=w*4.7) found.push([l,first,w,last-first+1]);
    if(found.length>256) return [];
  }
  // A two-character reply needs stronger support. Require other print
  // of the same size and an isolated island of paper in all directions.
  if(found.length>=4) {
    const size=found.map(b=>b[2]).sort((a,b)=>a-b)[Math.floor(found.length/2)];
    for(const box of short) {
      if(found.length>=256) break;
      const [l,t,w,h]=box;
      if(w>size*1.28 || w<size*.8) continue;
      const k=Math.floor(w*.28);
      if(l<k||l+w+k>width||t<k||t+h+k>height) continue;
      let count=0,inner=0;
      for(let y=t-k;y<t+h+k;y++)for(let x=l-k;x<l+w+k;x++) {
        const code=ink[y*width+x];
        if(x<l || x>=l+w || y<t || y>=t+h) {if(code)count++;}
        else if(code===1)inner++;
      }
      if(count<k*(w+h)*.03 && inner>=w*h*.075 && inner<w*h*.38 &&
         !found.some(other=>overlap(box,other))) found.push(box);
    }
  }
  return found;
}

function addColumns(image,all) {
  const {width,height}=image;
  if(all.length>=12) return all;
  const separate=localColumns(image).filter(box=>!all.some(r=>overlap(box,r.box)>.48*box[2]*box[3]));
  const groups=[];
  for(const box of separate.sort((a,b)=>a[0]-b[0])) {
    const [x,y,w,h]=box;
    let best;
    for(let i=groups.length-1;i>=0;i--) {
      const [l,t,c,d]=groups[i].at(-1);
      if(x-l-c>2.2*Math.max(w,c) || x-l<Math.min(w,c)*.8 || Math.max(w,c)>1.4*Math.min(w,c)) continue;
      if(Math.min(t+d,y+h)-Math.max(t,y)<.5*Math.min(d,h)) continue;
      best=groups[i];break;
    }
    if(best)best.push(box);else groups.push([box]);
  }
  const regions=[];
  for(const group of groups) {
    if(regions.length+all.length>=12) break;
    const em=Math.max(...group.map(b=>b[2]));
    if(group.length===1 && group[0][3]<em*9 && group[0][3]>=em*4.7) continue;
    const margin=Math.ceil(em*.18);
    const r=Math.min(width,group.at(-1)[0]+group.at(-1)[2]+margin);
    const t=Math.max(0,Math.min(...group.map(b=>b[1]))-margin),b=Math.min(height,Math.max(...group.map(b=>b[1]+b[3]))+margin);
    // Some columns end with a shorter annotation on their left. Keep
    // that strip only when it has enough marks for a separate glyph.
    let mark;
    const marks=[];
    const x=group[0][0],side=Math.max(0,x-Math.ceil(em*1.63));
    for(let y=t;group[0][3]>=em*5 && y<b;y++) {
      let n=0;
      for(let i=4*(y*width+side);i<4*(y*width+x-margin);i+=4) {
        const p=image.data;
        if(p[i+3]>=250 && p[i+1]<145 && Math.max(p[i],p[i+1],p[i+2])-Math.min(p[i],p[i+1],p[i+2])<=16)n++;
      }
      if(n<em*.08) continue;
      if(!mark || y-mark.end>em*.5) {
        mark={y,end:y,rows:0};
        marks.push(mark);
      }
      mark.end=y;
      mark.rows++;
    }
    const strips=group.map(([x,y,w,h])=>[x-2,y-2,w+4,h+4]);
    for(const mark of marks) if(mark.rows>=em) strips.push([side,mark.y-2,x-side-2,mark.end-mark.y+5]);
    const l=strips.length>group.length?side:Math.max(0,x-margin);
    const box=[l,t,r-l,b-t];
    if((r-l)*(b-t)>4*1024*1024 || all.some(reg=>overlap(reg.box,box))) continue;
    if(lightPaper(image,box) && !regions.some(reg=>overlap(reg.box,box)))
      regions.push({box,columns:strips.length,strips});
  }
  return all.concat(regions.sort((a,b)=>b.box[0]-a.box[0]));
}

// Textures on grey panels can form convincing vertical runs. This opt-in
// pass only handles dark print on light paper, not white-on-black art.
function lightPaper({data,width},[x,y,w,h]) {
  let paper=0,ink=0;
  for(let j=y;j<y+h;j++) for(let i=4*(j*width+x);i<4*(j*width+x+w);i+=4) {
    if(data[i+3]<250) continue;
    const tone=(data[i]+2*data[i+1]+data[i+2])*.25;
    if(tone>=224) paper++;
    else if(tone<92) ink++;
  }
  return paper>=w*h*.6 && ink>=w*h*.01;
}
