// Optional local bitmap tools. All geometry below is in source pixels except the public OCR box.
const MAX_AREA = 1024 * 1024;
const median = values => new Float64Array(values).sort()[values.length >> 1];
const channels = [0,1,2];
const neighbours = [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]];

// This query runs for each fringe pixel on up to four passes.
function touchesInk(mask,p,x,width) {
  return mask[p-width]===2 || mask[p+width]===2 ||
    (x>0 && (mask[p-1]===2 || mask[p-1-width]===2 || mask[p-1+width]===2)) ||
    (x+1<width && (mask[p+1]===2 || mask[p+1-width]===2 || mask[p+1+width]===2));
}

function background(data,width,box) {
  const [x,y,w,h]=box, samples=[[],[],[]];
  const step=Math.max(1,Math.floor(Math.sqrt(w*h/1600)));
  for(let j=y;j<y+h;j+=step) for(let i=x;i<x+w;i+=step) {
    const offset=4*(j*width+i);
    for(let c=0;c<3;c++) samples[c].push(data[offset+c]);
  }
  return samples.map(median);
}

// Look for a repeating screen or paper pattern in clean pixels only. A plain
// gradient, or noise without a strong repeat, keeps directional interpolation.
function period(data,mask,width,height) {
  let first, best=Infinity, step=0;
  const stride=Math.max(1,Math.floor(mask.length/1400));
  for(let offset=1;offset<=Math.min(20,Math.floor(Math.min(width,height)/3));offset++) {
    let diff=0,n=0;
    for(let base=0;base<mask.length;base+=stride) {
      // Jitter within each stratum so the sampling grid cannot alias a screen.
      const pos=base+(((base+1)*2654435761>>>0)/4294967296*stride|0);
      if(mask[pos] || pos%width+offset>=width || pos+offset*width>=mask.length ||
         mask[pos+offset] || mask[pos+offset*width]) continue;
      for(let c=0;c<3;c++) {
        const v=data[pos*4+c];
        diff+=Math.abs(v-data[(pos+offset)*4+c])+Math.abs(v-data[(pos+offset*width)*4+c]);
      }
      n++;
    }
    const score=n>=32?diff/(6*n):Infinity;
    if(offset===1) {
      first=score;
      if(!Number.isFinite(first) || first<2) return 0;
    } else if(score<best && score<first*.3 && score<4) {best=score;step=offset;}
  }
  return step;
}

// Sample the interiors of broad strokes, excluding antialiasing. Keep a
// vertical colour ramp only if the sampled bands actually form a gradient.
function inkRamp(data,mask,width,[x,y,w,h]) {
  const bands=Array.from({length:5},()=>[[],[],[]]);
  let first=h,last=0;
  const interior=p=>mask[p]===2 && mask[p-1]===2 && mask[p+1]===2 &&
    mask[p-width]===2 && mask[p+width]===2;
  for(let j=1;j<h-1;j++) for(let i=1;i<w-1;i++) {
    const p=(y+j)*width+x+i;
    if(!interior(p)) continue;
    first=Math.min(first,j);last=Math.max(last,j);
  }
  if(last-first<10) return;
  for(let j=first;j<=last;j++) for(let i=1;i<w-1;i++) {
    const p=(y+j)*width+x+i;
    if(!interior(p)) continue;
    const band=bands[Math.floor(5*(j-first)/(last-first+1))];
    if(band[0].length<512) for(let c=0;c<3;c++) band[c].push(data[4*p+c]);
  }
  if(bands.some(b=>b[0].length<6)) return;
  const colours=bands.map(b=>b.map(median));
  if(!channels.some(c=>Math.abs(colours[0][c]-colours[4][c])>=25)) return;
  if(colours.some((v,i)=>channels.some(c=>
    Math.abs(v[c]-(colours[0][c]*(4-i)+colours[4][c]*i)/4)>15))) return;
  return colours;
}

// Printed ink in lossy scans has both a dark fringe and a bright ring. A
// short bridge through a narrow counter can pick up either. Estimate a local
// colour field from clean neighbouring paper, only on low-variation material.
function paperField(data,width,box,mask,distance,background) {
  const [x,y,w,h]=box,cell=14,cols=Math.ceil(w/cell),rows=Math.ceil(h/cell);
  const grid=Array.from({length:cols*rows},()=>[0,0,0,0]);
  for(let j=0;j<h;j++) for(let i=0;i<w;i++) {
    const p=(y+j)*width+x+i;
    if(mask[p] || distance[p]>15) continue;
    const bucket=grid[Math.floor(j/cell)*cols+Math.floor(i/cell)];
    const weight=distance[p]<6?2:1;
    for(let c=0;c<3;c++) bucket[c]+=data[4*p+c]*weight;
    bucket[3]+=weight;
  }
  const field=grid.map((bucket,k)=>{
    const total=[0,0,0,0];
    for(let v=-1;v<=1;v++) for(let u=-1;u<=1;u++) {
      if(k%cols+u<0 || k%cols+u>=cols) continue;
      const near=grid[k+v*cols+u];
      if(!near) continue;
      for(let c=0;c<4;c++) total[c]+=near[c]*(u===0 && v===0?5:1);
    }
    return total[3]?channels.map(c=>total[c]/total[3]):background;
  });
  return (i,j,patch,out)=>{
    const u=Math.max(0,Math.min(cols-1,(i-x+.5)/cell-.5));
    const v=Math.max(0,Math.min(rows-1,(j-y+.5)/cell-.5));
    const l=Math.floor(u),t=Math.floor(v),a=t*cols+l,b=l===cols-1?a:a+1;
    const dy=t===rows-1?0:cols;
    for(let c=0;c<3;c++) {
      const top=field[a][c]*(1+l-u)+field[b][c]*(u-l);
      const bottom=field[a+dy][c]*(1+l-u)+field[b+dy][c]*(u-l);
      patch[out+c]=top*(1+t-v)+bottom*(v-t);
    }
    patch[out+3]=255;
  };
}

function component(mask,queue,width,p,label) {
  let left=width,top=Infinity,right=0,bottom=0,tail=1;
  queue[0]=p; mask[p]=3;
  for(let k=0;k<tail;k++) {
    const pos=queue[k],i=pos%width,j=Math.floor(pos/width);
    left=Math.min(left,i); right=Math.max(right,i);
    top=Math.min(top,j); bottom=Math.max(bottom,j);
    for(let m=0;m<neighbours.length;m++) {
      const di=neighbours[m][0],dj=neighbours[m][1],q=pos+di+dj*width;
      if(i+di>=0 && i+di<width && mask[q]===label) {mask[q]=3;queue[tail++]=q;}
    }
  }
  return {left,top,right,bottom,tail};
}

// Compression can join a word into one wide component, or make its last
// letter touch a frame. Look for several separate high-contrast stems on
// the same baseline. Never reclaim a solid stroke or the frame itself.
function splitFusedInk(mask,distance,queue,pixels,width,box,size) {
  const [x,y,w,h]=box;
  for(const p of pixels) if(distance[p]>=96) mask[p]=4;
  let strokes=0,l=x+w,r=x,t=y+h,b=y;
  for(const p of pixels) {
    if(mask[p]!==4) continue;
    const {left,top,right,bottom,tail}=component(mask,queue,width,p,4);
    if(left<=x || top<=y || right>=x+w-1 || bottom>=y+h-1) continue;
    const height=bottom-top+1;
    if(height>size*1.8 || right-left>size*5) continue;
    if(tail>=4 && height>=size*.5) strokes++;
    l=Math.min(l,left);r=Math.max(r,right);t=Math.min(t,top);b=Math.max(b,bottom);
    for(let i=0;i<tail;i++) mask[queue[i]]=5;
  }
  const word=strokes>=4 && r-l>=size*2 && b-t<=size*1.85;
  for(const p of pixels) if(mask[p]===5) mask[p]=word?2:3;
  if(!word) return false;
  // Weak links next to the verified cores belong to the antialiasing
  // fringe. Stop at any strong pixel still connected to the artwork.
  for(let pass=0;pass<4;pass++) {
    for(const p of pixels) {
      if(mask[p]!==3 || distance[p]>=96 || !touchesInk(mask,p,p%width,width)) continue;
      const i=p%width,j=Math.floor(p/width);
      if(i>x && j>y && i<x+w-1 && j<y+h-1) mask[p]=5;
    }
    for(const p of pixels) if(mask[p]===5) mask[p]=2;
  }
  return true;
}

// Components crossing the selection belong to the surrounding drawing. Retain
// their silhouettes to constrain the line widths, including at the top of an oval.
export function restoreRegion({data,width,height},box=[0,0,width,height],edits,preserved,erased) {
  const [x,y,w,h]=box, n=width*height;
  if(!(data instanceof Uint8ClampedArray || data instanceof Uint8Array) ||
      ![width,height,x,y,w,h].every(Number.isSafeInteger) || n>MAX_AREA ||
      x<0 || y<0 || w<4 || h<4 || x+w>width || y+h>height || data.length!==4*n ||
      (edits && edits.length!==w*h) || (preserved && preserved.length!==w*h) ||
      (erased && erased.length!==w*h))
    throw new RangeError('Invalid visual region');
  const bg=background(data,width,box);
  const mask=new Uint8Array(n), distance=new Uint8Array(n), queue=new Int32Array(n);
  const inside=(i,j)=>i>=x && i<x+w && j>=y && j<y+h;
  let paper=0,soft=0;
  for(let p=0;p<n;p++) {
    if(data[p*4+3]!==255) return {reason:'transparent'};
    const delta=Math.max(Math.abs(data[4*p]-bg[0]),Math.abs(data[4*p+1]-bg[1]),
      Math.abs(data[4*p+2]-bg[2]));
    // Compression makes a flat paper colour vary by a few intensity levels.
    if(delta<=15 && inside(p%width,Math.floor(p/width))) {
      soft++;
      if(delta<=5) paper++;
    }
    distance[p]=delta;
    if(delta>=62) mask[p]=1;
  }
  // 0 background, 1 unvisited, 2 lettering, 3 protected art.
  const sizes=[], inks=[[],[],[]],clipped=[],fused=[];
  for(let p=0;p<n;p++) {
    if(mask[p]!==1) continue;
    const {left,top,right,bottom,tail}=component(mask,queue,width,p,1);
    if(!inside(left,top) || !inside(right,bottom) || right-left>w*.84 ||
       (bottom-top>h*.88 && right-left>w*.42) || tail>w*h*.36) {
      // An unclassified stroke cutting through the middle may be a drawing
      // touching the letters. Do not publish a partially erased sentence.
      let entering=0;
      for(let k=0;k<tail;k++) {
        const i=queue[k]%width-x,j=Math.floor(queue[k]/width)-y;
        if(i>=1 && j>=1 && i<w-1 && j<h-1) entering++;
      }
      if(soft>w*h*.48 && entering>=24 && right-left>=14 && fused.length<32) {
        const span=right-left+1,rows=bottom-top+1;
        const caption=inside(left,top) && inside(right,bottom) && span>w*.84 &&
          tail>=span*rows*.2 && tail<span*rows*.8;
        fused.push({pixels:queue.slice(0,tail),caption,rows});
      }
      // An arc exiting both edges of the sampled corner is typically the
      // balloon wall. Keep it protected without flagging it as a cut letter.
      const corner=(left===0 || right===width-1) && (top===0 || bottom===height-1);
      if(!corner && entering>=3 && entering>=tail*.18 && entering<tail &&
         (!inside(left,top) || !inside(right,bottom)) && clipped.length<128)
        clipped.push([right-left+1,bottom-top+1]);
      continue;
    }
    if(tail>=3) sizes.push(bottom-top+1);
    for(let k=0;k<tail;k++) {
      const q=queue[k];mask[q]=2;
      if(distance[q]>90 && k%Math.max(1,Math.floor(tail/64))===0)
        for(let c=0;c<3;c++) inks[c].push(data[4*q+c]);
    }
  }
  if(sizes.length>Math.max(100,w*h/60)) return {reason:'texture'};
  let unresolved=false;
  if(fused.length && sizes.length>=3) {
    const size=median(sizes);
    for(const {pixels,caption,rows} of fused) {
      const separated=splitFusedInk(mask,distance,queue,pixels,width,box,size);
      if(!separated && caption && rows>=size*.55 && rows<=size*1.8) unresolved=true;
    }
  }
  if(!edits?.some(value=>value!==0)) {
    for(let j=Math.floor(h*.28)+1;j<h*.72;j++) for(let i=Math.floor(w*.22)+1;i<w*.78;i++) {
      // Painting over one joined glyph does not authorize clearing any
      // other intersection. Protected artwork always wins at a crossing.
      const pos=j*w+i;
      if(mask[(j+y)*width+i+x]===3 && (!erased?.[pos] || preserved?.[pos])) return {reason:'intersection'};
    }
  }
  // Include the soft antialiased fringe. Keep protected components untouched.
  const repeat=period(data,mask,width,height);
  const flat=!repeat && (paper>w*h*.55 || soft>w*h*.48);
  const expanded=mask.slice();
  // Rasterized PDF text often has a two- or three-pixel grey halo.
  // Never sample it as paper when the background is demonstrably flat.
  if(flat) for(let pass=0;pass<3;pass++) {
    const previous=expanded.slice();
    for(let j=y;j<y+h;j++) for(let i=x;i<x+w;i++) {
      const p=j*width+i;
      if(!previous[p] && distance[p]>4 && touchesInk(previous,p,i,width)) expanded[p]=2;
    }
  }
  let covered=0;
  const limits=[];
  for(let j=y;j<y+h;j++) {
    let a=x,b=x+w;
    for(let i=x;i<x+w;i++) {
      const p=j*width+i, local=(j-y)*w+i-x;
      if(mask[p]===0 && distance[p]>2 && touchesInk(mask,p,i,width)) expanded[p]=2;
      if(edits?.[local]===1 || erased?.[local]) expanded[p]=2;
      if(edits?.[local]===-1) expanded[p]=3;
      if(preserved?.[local]) expanded[p]=3;
      if(expanded[p]===2) covered++;
      if(expanded[p]===3) {
        if(i<x+w/2) a=i+1;
        else b=Math.min(b,i);
      }
    }
    limits.push([a-x,b-x]);
  }
  if(!covered || (!edits && (!sizes.length || !inks[0].length))) return {reason:'no-ink'};
  if(covered>w*h*.72) return {reason:'dense'};
  const patch=new Uint8ClampedArray(w*h*4);
  const fill=flat?paperField(data,width,box,expanded,distance,bg):null;
  // Reconstruct each stroke from opposing clean samples. Prefer the shortest
  // bridge across a stroke and never cross a protected outline to find a donor.
  for(let j=y;j<y+h;j++) for(let i=x;i<x+w;i++) {
    const p=j*width+i;
    if(expanded[p]!==2) continue;
    const out=4*((j-y)*w+i-x);
    if(fill) {
      fill(i,j,patch,out);
      continue;
    }
    if(repeat) {
      // Clone a sample at the same phase, keeping the dots aligned.
      for(let radius=repeat;radius<=48 && !patch[out+3];radius+=repeat) {
        for(const [dx,dy] of neighbours) {
          const q=p+radius*(dy*width+dx);
          if(i+radius*dx<0 || i+radius*dx>=width || expanded[q]!==0) continue;
          patch.set(data.subarray(4*q,4*q+4),out);
          break;
        }
      }
      if(patch[out+3]) continue;
    }
    let best=Infinity, first, last, weight;
    for(const [dx,dy] of [[1,0],[0,1],[1,1],[-1,1]]) {
      const step=dy*width+dx;
      let l=1,r=1;
      while(l<=48 && i-dx*l>=0 && i-dx*l<width && expanded[p-step*l]===2) l++;
      while(r<=48 && i+dx*r>=0 && i+dx*r<width && expanded[p+step*r]===2) r++;
      if(l>48 || r>48 || i-dx*l<0 || i-dx*l>=width || i+dx*r<0 || i+dx*r>=width ||
         expanded[p-step*l]!==0 || expanded[p+step*r]!==0) continue;
      const score=(l+r)*(dx && dy?1.414:1);
      if(score<best) {
        best=score;first=4*(p-step*l);last=4*(p+step*r);weight=l/(l+r);
      }
    }
    if(!Number.isFinite(best)) return {reason:'no-background'};
    for(let c=0;c<3;c++) patch[out+c]=data[first+c]*(1-weight)+data[last+c]*weight;
    patch[out+3]=255;
  }
  // Measure ink in the cores, where compression has not blended it into
  // the page. Preserve the sampled channel ratios, including coloured ink.
  const core=inks[0].map((_,i)=>i).sort((a,b)=>{
    let diff=0;
    for(let c=0;c<3;c++) diff+=Math.abs(inks[c][b]-bg[c])-Math.abs(inks[c][a]-bg[c]);
    return diff;
  }).slice(0,Math.ceil(inks[0].length/3));
  const ink=core.length?inks.map(samples=>median(core.map(i=>samples[i]))):bg.map(v=>255-v);
  // The overlay and page are resampled independently. Ease the last weak
  // compression rings into local paper, then copy a rim of original pixels.
  const rim=6;
  const edges=new Uint8Array(w*h);
  let end=0;
  for(let i=0;i<edges.length;i++) if(patch[i*4+3]) {
    edges[i]=1;queue[end++]=i;
  }
  for(let k=0;k<end;k++) {
    const pos=queue[k];
    if(edges[pos]>rim) continue;
    const col=pos%w,row=Math.floor(pos/w);
    for(let m=0;m<neighbours.length;m++) {
      const i=col+neighbours[m][0],j=row+neighbours[m][1],q=j*w+i;
      if(i<0||i>=w||j<0||j>=h||edges[q]) continue;
      const offset=(y+j)*width+x+i;
      if(expanded[offset]===3) continue;
      edges[q]=edges[pos]+1;queue[end++]=q;
      if(fill && edges[pos]<=4 && distance[offset]<=32) {
        fill(i+x,j+y,patch,4*q);
        const amount=(edges[pos]-1)/4;
        for(let c=0;c<3;c++)
          patch[4*q+c]+=amount*(data[4*offset+c]-patch[4*q+c]);
      } else for(let c=0;c<4;c++) patch[4*q+c]=data[4*offset+c];
    }
  }
  // Small type can fragment into many short components after resampling.
  // Measure the rows of actual ink as well as individual connected strokes.
  const runs=[];
  let run=0;
  for(let j=y;j<y+h;j++) {
    let inked=0;
    for(let i=x;i<x+w;i++) if(mask[j*width+i]===2) inked++;
    if(inked) run++;
    else {if(run>=3) runs.push(run);run=0;}
  }
  if(run>=3) runs.push(run);
  const typical=sizes.length?median(sizes):h*.6;
  const lineHeight=runs.length?median(runs):typical;
  // A word may be a single connected stroke with dots above and below.
  // Ignore marks much shorter than the ink band, unless rows have merged.
  const letters=sizes.filter(value=>value>=lineHeight*.44);
  // Leaders and repeated ellipses can outnumber the actual letters, e.g.
  // two handwritten words with connected strokes on separate lines.
  // Require a consistent band and tall components across the selection.
  const leaders=runs.length>0 && runs.length<=3 && typical<lineHeight*.4 &&
    runs.every(value=>value>=lineHeight*.75 && value<=lineHeight*1.25) &&
    letters.filter(value=>value>=lineHeight*.7 && value<=lineHeight*1.25).length>=
      (runs.length===1?3:runs.length);
  const letterHeight=letters.length && (leaders || sizes.length<=6 || lineHeight<=typical*2.15)?
    median(letters):typical;
  const edgeInk=unresolved || clipped.some(([u,v])=>u<=letterHeight*1.5 && v>=letterHeight*.44 && v<=letterHeight*1.45);
  return {patch,width:w,height:h,limits,repeat,ink,ramp:inkRamp(data,mask,width,box),background:bg,coverage:covered/(w*h),
    letterHeight,lineHeight,edgeInk};
}

const linear=n=>n<=10 ? n/3294.6 : ((n/255+.055)/1.055)**2.4;
const light=(p,i=0)=>.2126*linear(p[i])+.7152*linear(p[i+1])+.0722*linear(p[i+2])+.05;

// Optional author-side check, independent of rendering and OCR. Sample the
// reconstructed paper, including sign surfaces, before adding replacement
// letters. This estimates contrast for the main ink, without the outline.
export function reviewLettering(region,layout,{scale=1,minSize=10,minContrast=3,ink=region.ink}={}) {
  if(layout.reason || region.reason) return [{reason:layout.reason||region.reason}];
  if(Array.isArray(region.tiles)) {
    // Review the actual occupied faces. A clean empty tile should never
    // influence the contrast reported for a different background.
    const issues=new Map();
    for(const [tile,part] of region.tiles.entries()) if(layout.chunks[tile]) {
      for(const flag of reviewLettering(part,layout,{scale,minSize,minContrast,ink:ink||part.ink})) {
        const current=issues.get(flag.reason);
        if(!current || flag.ratio<current.ratio) issues.set(flag.reason,{...flag,tile});
      }
    }
    return [...issues.values()];
  }
  if(![scale,minSize,minContrast,layout.size].every(n=>Number.isFinite(n) && n>0) ||
     !Array.isArray(ink) || ink.length!==3 || !ink.every(n=>Number.isFinite(n) && n>=0 && n<=255))
    throw new RangeError('Invalid lettering review');
  const issues=[];
  const size=layout.size*scale;
  if(size<minSize) issues.push({reason:'small-type',size});
  const patch=region.caption?[...region.background,255]:region.patch;
  const foreground=light(ink),ratios=[];
  const step=4*Math.max(1,Math.ceil(patch.length/8192));
  for(let i=0;i<patch.length;i+=step) {
    if(patch[i+3]!==255) continue;
    const paper=light(patch,i);
    ratios.push(Math.max(paper/foreground,foreground/paper));
  }
  if(ratios.length) {
    const ratio=median(ratios);
    if(ratio<minContrast) issues.push({reason:'low-contrast',ratio});
  }
  if(region.edgeInk) issues.push({reason:'edge-ink'});
  return issues;
}

// The source mask stays tight. A second, wider outline permits longer text
// to use free paper without erasing the tail, border or a neighbouring line.
// Keep the original centre even when a tail makes the outline asymmetric.
function extendPaper(image,region,outline) {
  const {x,y,dx,dy,width:w,height:h,sourceWidth:iw,sourceHeight:ih,background}=region;
  if(!Array.isArray(outline) || outline.length!==4 ||
     !outline.every(n=>Number.isInteger(n) && n>=0) || outline[0]+outline[2]>10000 ||
     outline[1]+outline[3]>10000) return {reason:'box'};
  const [a,b,u,v]=outline.map((n,i)=>Math.round(n*(i%2?ih:iw)/10000));
  const padX=Math.min(x+dx-a,a+u-x-dx-w,Math.ceil(w*.8));
  const padY=Math.min(y+dy-b,b+v-y-dy-h,Math.ceil(h*.8));
  if(padX< -1 || padY< -1) return {reason:'box'};
  const left=Math.max(0,padX),top=Math.max(0,padY);
  if(!left && !top) return region;
  const width=w+left*2,height=h+top*2;
  const px=x+dx-left,py=y+dy-top;
  const ox=Math.min(px,x),oy=Math.min(py,y);
  const sw=Math.max(x+region.patchWidth,px+width)-ox,sh=Math.max(y+region.patchHeight,py+height)-oy;
  if(sw*sh>MAX_AREA || Math.max(sw,sh)>8192) return {reason:'size'};
  const canvas=document.createElement('canvas');
  canvas.width=sw;canvas.height=sh;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(image,-ox,-oy);
  const data=ctx.getImageData(0,0,sw,sh).data,patch=new Uint8ClampedArray(data.length);
  canvas.width=canvas.height=0;
  for(let j=0;j<region.patchHeight;j++) {
    const stride=4*region.patchWidth;
    patch.set(region.patch.subarray(j*stride,(j+1)*stride),4*((y-oy+j)*sw+x-ox));
  }
  const limits=[],middle=Math.floor(width/2);
  const margin=Math.max(2,Math.ceil(region.letterHeight*.27));
  for(let j=0;j<height;j++) {
    const offset=4*((py-oy+j)*sw+px-ox);
    const clear=i=>{
      const p=offset+i*4,s=patch[p+3]?patch:data;
      return s[p+3]===255 && Math.max(Math.abs(s[p]-background[0]),
        Math.abs(s[p+1]-background[1]),Math.abs(s[p+2]-background[2]))<32;
    };
    let l=middle,r=middle;
    while(l>0 && clear(l-1)) l--;
    while(r<width && clear(r)) r++;
    limits.push([l+margin,r-margin]);
  }
  return {...region,x:ox,y:oy,dx:px-ox,dy:py-oy,width,height,patch,patchWidth:sw,patchHeight:sh,limits};
}

// An author may place a caption beside lettering that is part of a drawing.
// Sample only the nominated blank area. The overlay is transparent except
// for the new glyphs. Reject lines, texture, translucent or ambiguous paper.
export function prepareCaption(image,box) {
  const sourceWidth=image.naturalWidth||image.width,sourceHeight=image.naturalHeight||image.height;
  if(!Number.isSafeInteger(sourceWidth) || !Number.isSafeInteger(sourceHeight) ||
     !Array.isArray(box) || box.length!==4 || !box.every(v=>Number.isInteger(v) && v>=0) ||
     box[0]+box[2]>10000 || box[1]+box[3]>10000) return {reason:'box'};
  const [x,y,width,height]=box.map((v,i)=>Math.round(v*(i%2?sourceHeight:sourceWidth)/10000));
  if(width<4 || height<4 || Math.max(width,height)>8192 || (width+16)*(height+16)>MAX_AREA)
    return {reason:'size'};
  const crop=document.createElement('canvas');
  crop.width=width;crop.height=height;
  try {
    const ctx=crop.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(image,-x,-y);
    const {data}=ctx.getImageData(0,0,width,height);
    const background=Array.from(data.slice(0,3));
    const lowest=[...background],highest=[...background];
    for(let i=0;i<data.length;i+=4) {
      if(data[i+3]!==255) return {reason:'transparent'};
      for(let c=0;c<3;c++) {
        lowest[c]=Math.min(lowest[c],data[i+c]);
        highest[c]=Math.max(highest[c],data[i+c]);
        if(highest[c]-lowest[c]>16) return {reason:'occupied'};
      }
    }
    // Bound contrast against every sampled pixel, including the darkest
    // and brightest possible combination of channels on coloured paper.
    const dark=[15,15,15],white=[255,255,255];
    const ink=light(lowest)/light(dark)>=7 ? dark : light(white)/light(highest)>=7 ? white : null;
    if(!ink) return {reason:'no-background'};
    return {x,y,width,height,background,ink,patch:new Uint8ClampedArray(width*height*4),
      letterHeight:height*.6,limits:Array(height).fill([0,width]),caption:true};
  } catch(error) {
    if(error.name==='SecurityError') return {reason:'unreadable'};
    throw error;
  } finally {crop.width=crop.height=0;}
}

// Author-drawn strokes keep the actual source pixels where narrow lines
// intersect a glyph. Each stroke is [radius, x1, y1, x2, y2, ...] in page
// units (radius measured along the width). No executable mask or image data.
export function validPreserve(strokes,[x,y,w,h]) {
  if(!Array.isArray(strokes) || !strokes.length || strokes.length>32) return false;
  let count=0;
  for(const path of strokes) {
    if(!Array.isArray(path) || path.length<5 || path.length>513 || !(path.length%2) ||
       !Number.isInteger(path[0]) || path[0]<1 || path[0]>120) return false;
    count+=(path.length-1)/2;
    if(count>1024) return false;
    for(let i=1;i<path.length;i+=2) {
      if(!Number.isInteger(path[i]) || !Number.isInteger(path[i+1]) || path[i]<x || path[i]>x+w ||
         path[i+1]<y || path[i+1]>y+h) return false;
    }
  }
  return true;
}

export function preservedPixels(strokes,box,width,height) {
  if(!validPreserve(strokes,box)) return {reason:'box'};
  const [x,y,w,h]=box.map((v,i)=>Math.round(v*(i%2?height:width)/10000));
  if(![width,height,w,h].every(v=>Number.isSafeInteger(v) && v>0) || w*h>MAX_AREA)
    return {reason:'size'};
  const pixels=new Uint8Array(w*h);
  let budget=6*MAX_AREA;
  for(const path of strokes) {
    const r=Math.max(.75,path[0]*width/10000);
    let a=path[1]*width/10000-x,b=path[2]*height/10000-y;
    for(let k=3;k<path.length;k+=2) {
      const u=path[k]*width/10000-x,v=path[k+1]*height/10000-y;
      const l=Math.max(0,Math.floor(Math.min(a,u)-r)),t=Math.max(0,Math.floor(Math.min(b,v)-r));
      const right=Math.min(w,Math.ceil(Math.max(a,u)+r)),bottom=Math.min(h,Math.ceil(Math.max(b,v)+r));
      budget-=(right-l)*(bottom-t);
      if(budget<0) return {reason:'size'};
      const dx=u-a,dy=v-b,d=dx*dx+dy*dy || 1;
      for(let j=t;j<bottom;j++) for(let i=l;i<right;i++) {
        const f=Math.max(0,Math.min(1,((i+.5-a)*dx+(j+.5-b)*dy)/d));
        if((i+.5-a-dx*f)**2+(j+.5-b-dy*f)**2<=r*r) pixels[j*w+i]=1;
      }
      a=u;b=v;
    }
  }
  return pixels.some(Boolean)?{pixels}:{reason:'box'};
}

// A host may cache the returned background independently of the destination text.
export function prepareLettering(image,box,{edits,outline,preserve,erase,avoid=[]}={}) {
  const width=image.naturalWidth||image.width, height=image.naturalHeight||image.height;
  if(!width || !height || !Array.isArray(box) || box.length!==4 || !box.every(v=>Number.isInteger(v)&&v>=0) ||
      box[0]+box[2]>10000 || box[1]+box[3]>10000) return {reason:'box'};
  const [x,y,w,h]=box.map((v,i)=>Math.round(v*(i%2?height:width)/10000));
  if(w<4 || h<4 || Math.max(w,h)>8192 || (w+16)*(h+16)>MAX_AREA) return {reason:'size'};
  const a=Math.max(0,x-8), b=Math.max(0,y-8);
  const surface=document.createElement('canvas');
  surface.width=Math.min(x+w+8,width)-a; surface.height=Math.min(y+h+8,height)-b;
  const ctx=surface.getContext('2d',{willReadFrequently:true});
  try {
    ctx.drawImage(image,-a,-b);
    const pixels=ctx.getImageData(0,0,surface.width,surface.height);
    const kept=preserve===undefined?null:preservedPixels(preserve,box,width,height);
    if(kept?.reason) return kept;
    const removed=erase===undefined?null:preservedPixels(erase,box,width,height);
    if(removed?.reason) return removed;
    const result=restoreRegion(pixels,[x-a,y-b,w,h],edits,kept?.pixels,removed?.pixels);
    if(result.reason) return result;
    // Extend only the antialiasing rim outside the OCR rectangle. Keep the
    // actual text layout and all erase operations inside the selection.
    const dx=x-a,dy=y-b,sw=surface.width,sh=surface.height;
    for(let j=0;j<sh;j++) for(let i=0;i<sw;i++) {
      const u=Math.min(w-1,Math.max(0,i-dx)),v=Math.min(h-1,Math.max(0,j-dy));
      const pos=4*(j*sw+i),original=4*(v*w+u);
      if(i===u+dx && j===v+dy) {
        for(let c=0;c<4;c++) pixels.data[pos+c]=result.patch[original+c];
      } else if(!result.patch[original+3]) pixels.data[pos+3]=0;
    }
    // The rim carries unchanged pixels for downsampling. A neighbouring line
    // may have already replaced them. Never put the source back on its ink.
    // Bound work on unusually dense pages by omitting the optional rim.
    const mask=(l,t,r,bottom)=>{
      for(let j=Math.max(0,t);j<Math.min(bottom,sh);j++) {
        const end=Math.min(r,sw),start=Math.max(0,l);
        if(j<dy || j>=dy+h) {
          for(let i=start;i<end;i++) pixels.data[4*(j*sw+i)+3]=0;
        } else {
          for(let i=start;i<Math.min(end,dx);i++) pixels.data[4*(j*sw+i)+3]=0;
          for(let i=Math.max(start,dx+w);i<end;i++) pixels.data[4*(j*sw+i)+3]=0;
        }
      }
    };
    if(avoid.length>512) mask(0,0,sw,sh);
    else for(const peer of avoid) {
      if(peer===box || peer===outline) continue;
      const [l,t,u,v]=peer.map((n,i)=>Math.round(n*(i%2?height:width)/10000));
      const right=l+u-a,bottom=t+v-b;
      if(right<=0 || bottom<=0 || l-a>=sw || t-b>=sh) continue;
      mask(l-a,t-b,right,bottom);
    }
    const region={...result,patch:pixels.data,patchWidth:sw,patchHeight:sh,dx,dy,x:a,y:b,
      sourceWidth:width,sourceHeight:height};
    return outline?extendPaper(image,region,outline):region;
  } catch(error) {
    if(error.name==='SecurityError') return {reason:'unreadable'};
    throw error;
  } finally {surface.width=surface.height=0;}
}

// Developer-supplied spellings may add optional breaks only. Keep the
// unmodified transcript and glossary text outside the layout pass.
function markBreaks(text,hyphenation) {
  if(!Array.isArray(hyphenation) || !hyphenation.length) return text;
  const words=new Map();
  for(const hint of hyphenation.slice(0,256)) {
    if(typeof hint!=='string' || hint.length>128 || !/[\u00ad\u200b]/u.test(hint)) continue;
    const word=hint.replace(/[\u00ad\u200b]/gu,'');
    if(word) words.set(word,hint);
  }
  const marked=text.replace(/[\p{L}\p{N}\p{M}‘’'ʻʼ]+/gu,word=>words.get(word)||word);
  return marked.length<=1200 ? marked : text;
}

// A whitespace-only splitter treats an entire Japanese sentence as one word.
// Preserve graphemes, Latin names, numbers and the original inter-word spaces.
// Keep opening brackets with the next token and punctuation with its base.
function layoutTokens(text) {
  const out=[];
  const east=/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u;
  const closing=/^[、。，．！？：；・ー〜…」』）］｝〉》】〕〗々ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ!?.,:;%)]/u;
  const opening=/[「『（［｛〈《【〔〖(]$/u;
  let segmenter,space=false;
  for(const word of text.trim().replace(/\n+/g,'\n').split(/(\n|[^\S\n\u00a0\u202f]+)/u)) {
    if(!word) continue;
    if(word==='\n') {out.push({text:word,gap:false});space=false;continue;}
    if(!word.trim()) {space=true;continue;}
    if(!east.test(word)) {
      // Keep normal words intact. A host or translator can mark safe breaks
      // in a compound with a soft hyphen or a zero-width space.
      if(!/[\u00ad\u200b]/u.test(word)) {out.push({text:word,gap:space});space=false;continue;}
      let start=0;
      for(const br of word.matchAll(/[\p{L}\p{N}\p{M}]([\u00ad\u200b])(?=[\p{L}\p{N}])/gu)) {
        const end=br.index+br[0].length;
        out.push({text:word.slice(start,end-1).replace(/[\u00ad\u200b]/gu,''),gap:space,hyphen:br[1]==='\u00ad'});
        start=end;space=false;
      }
      const rest=word.slice(start).replace(/[\u00ad\u200b]/gu,'');
      if(rest) {out.push({text:rest,gap:space});space=false;}
      continue;
    }
    if(globalThis.Intl?.Segmenter) segmenter??=new Intl.Segmenter(undefined,{granularity:'grapheme'});
    const parts=segmenter?Array.from(segmenter.segment(word),x=>x.segment):Array.from(word);
    let previous,wasEast=false;
    for(const piece of parts) {
      const isEast=east.test(piece);
      if(previous && ((!isEast && !wasEast && !opening.test(piece)) ||
          opening.test(previous.text) || closing.test(piece) || /^\p{M}/u.test(piece))) {
        previous.text+=piece;
      } else {
        previous={text:piece,gap:space};
        out.push(previous);
      }
      wasEast=isEast || closing.test(piece);
      space=false;
    }
  }
  return out;
}

// Prefer a break before a katakana name rather than in the middle. Long
// words may still span lines when the available paper requires it.
function splitsKana(left,right) {
  return /[\p{Script=Katakana}ー]$/u.test(left) && /^\p{Script=Katakana}/u.test(right);
}

// Optimize the break positions of a block that already fits at this size.
// A shorter first or last line can follow a balloon's curve.
function balancedBreaks(words,measured,space,widths) {
  const n=words.length,count=widths.length;
  const total=measured.reduce((s,v,i)=>s+v+(words[i].gap?space:0),0);
  const target=total/count;
  // Let the end of a sentence or a clause win a near tie.
  const pause=words.map(({text},i)=>target*target*
    (i+1<n && !words[i+1].gap && splitsKana(text,words[i+1].text) ? -.75 :
      /[.!?…。！？]$/u.test(text) ? .045 : /[,，、;:]$/u.test(text) ? .012 : 0));
  let cost=new Float64Array(n+1).fill(Infinity);
  cost[0]=0;
  const starts=[];
  for(let line=0;line<count;line++) {
    const next=new Float64Array(n+1).fill(Infinity),from=new Uint16Array(n+1);
    for(let start=line;start<n;start++) {
      if(!Number.isFinite(cost[start])) continue;
      let length=0;
      for(let end=start;end<n-(count-line-1);end++) {
        length+=measured[end]+(end>start && words[end].gap?space:0);
        if(length>widths[line]) break;
        const score=cost[start]+(length-target)**2-pause[end];
        if(score<next[end+1]) {next[end+1]=score;from[end+1]=start;}
      }
    }
    cost=next;starts.push(from);
  }
  if(!Number.isFinite(cost[n])) return;
  const ends=[];
  for(let line=count-1,k=n;line>=0;line--) {ends[line]=k;k=starts[line][k];}
  return ends;
}

// Coverage belongs to the host's loaded font files. A browser can silently
// substitute another face even if document.fonts.check() returns true.
export function letteringFont(text,faces) {
  if(typeof text!=='string' || !text.trim() || text.length>1200) return {reason:'text'};
  if(!Array.isArray(faces) || !faces.length || faces.length>16 ||
    faces.some(face=>!face || typeof face.family!=='string' || !face.family.trim() ||
      face.family.length>128 || /["\\\u0000-\u001f]/u.test(face.family) ||
      typeof face.hasGlyph!=='function')) return {reason:'font'};
  if(!globalThis.Intl?.Segmenter) return {reason:'unsupported'};
  const glyphs=new Set();
  const visible=text.replace(/[\u00ad\u200b]/gu,'');
  for(const {segment} of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(visible)) {
    if(segment.trim()) glyphs.add(segment);
  }
  if(text.includes('\u00ad')) glyphs.add('-');
  const missing=new Set(glyphs),fonts=[];
  for(const face of faces) {
    const family='"'+face.family+'"';
    let matched=0,added=false;
    for(const glyph of glyphs) if(face.hasGlyph(glyph)===true) {
      matched++;
      if(missing.delete(glyph)) added=true;
    }
    if(matched===glyphs.size) return {font:family};
    if(added) fonts.push(family);
  }
  return missing.size?{reason:'glyphs',missing:[...missing]}:{font:fonts.join(', ')};
}

// Find the largest block with a safe interval for every line. Respect
// explicit line breaks. Refuse illegible output instead of clipping the text.
export function typeset(region,text,{effect,font='Arial, sans-serif',faces,hyphenation,weight=effect==='impact'?900:600,colour,lineLimit=24,stroke,
  align='center',balance=align==='center',maxSize=region.height,
  minSize=Math.max(5,Math.round((region.letterHeight||0)*(effect==='impact' ? .25 : .58)))}={}) {
  if(region.reason) return {reason:region.reason};
  const {width:w,height:h,ink,limits}=region;
  const impact=effect==='impact';
  if(effect!==undefined && (!impact || !region.background)) return {reason:'effect'};
  if(!Number.isFinite(maxSize) || !Number.isFinite(minSize)) return {reason:'size'};
  if(!['left','center','right'].includes(align)) return {reason:'alignment'};
  if(typeof text!=='string' || !text.trim() || text.length>1200) return {reason:'text'};
  const marked=markBreaks(text,hyphenation);
  if(faces!==undefined) {
    const resolved=letteringFont(marked,faces);
    if(resolved.reason) return resolved;
    font=resolved.font;
  }
  const canvas=document.createElement('canvas');
  canvas.width=region.patchWidth||w; canvas.height=region.patchHeight||h;
  const ctx=canvas.getContext('2d');
  ctx.textBaseline='alphabetic';
  const words=layoutTokens(marked);
  if(!words.length) return {reason:'text'};
  const optional=words.some(word=>word.hyphen);
  function arrange(size,fixedCount) {
    ctx.font=weight+' '+size+'px '+font;
    // Outlined display lettering can have an offset block shadow. Reserve
    // that space in every line before fitting, including in rotated frames.
    const shadow=impact?Math.ceil(size*.067):0;
    const rim=impact?Math.ceil(size*.066):stroke?Math.ceil(size*.115):0;
    const leading=Math.ceil(size*1.1)+shadow;
    const measured=words.map(s=>ctx.measureText(s.text).width);
    const space=ctx.measureText(' ').width;
    const dash=optional?ctx.measureText('-').width:0;
    const maxLines=Math.min(24,lineLimit,Math.floor(h/leading),words.length);
    for(let count=fixedCount||1;count<=(fixedCount||maxLines);count++) {
      const lines=[];
      let next=0;
      const bounds=line=>{
        const y=Math.floor((h-count*leading)/2)+line*leading;
        let a=0,b=w;
        for(let row=y;row<y+leading;row++) {
          a=Math.max(a,limits[row][0]);b=Math.min(b,limits[row][1]);
        }
        return [a+rim/2,b-rim/2-shadow,y];
      };
      const ends=fixedCount?balancedBreaks(words,measured,space,Array.from({length:count},(_,i)=>{
        const [a,b]=bounds(i);return b-a-2;
      })):null;
      if(fixedCount && !ends) return;
      for(let line=0;line<count && next<words.length;line++) {
        const [a,b,y]=bounds(line);
        const first=next;
        let length=0;
        for(let k=first;k<(ends?.[line]??words.length) && words[k].text!=='\n';k++) {
          const longer=length+(k===first || !words[k].gap?0:space)+measured[k];
          if(longer>b-a-2) break;
          length=longer;
          if(!words[k].hyphen || length+dash<=b-a-2) next=k+1;
        }
        if(next===first) break;
        const value=words.slice(first,next).map((w,i)=>(i && w.gap?' ':'')+w.text).join('')+
          (words[next-1].hyphen?'-':'');
        const m=ctx.measureText(value);
        const ascent=m.actualBoundingBoxAscent, descent=m.actualBoundingBoxDescent;
        if(ascent+descent+rim+shadow>leading || m.actualBoundingBoxLeft+m.actualBoundingBoxRight>b-a-2) break;
        // Use the painted bounds, including italic overhang. Preserve the
        // same single pixel inset as the width check above on either side.
        const x=align==='left'?a+1+m.actualBoundingBoxLeft:
          align==='right'?b-1-m.actualBoundingBoxRight:
          (a+b+m.actualBoundingBoxLeft-m.actualBoundingBoxRight)/2;
        lines.push({value,x,y:y+(leading-shadow+ascent-descent)/2});
        if(words[next]?.text==='\n') next++;
      }
      if(next===words.length && lines.length===count) return lines;
    }
  }
  // The median component in sentence case is often a short lowercase
  // letter. Use the full ink band when it is consistent with one row.
  // A fused pair of lines must not make the replacement twice as tall.
  const {letterHeight,lineHeight}=region;
  const band=lineHeight>0 && lineHeight<=2.15*letterHeight ? Math.min(lineHeight,1.7*letterHeight) : 0;
  const ceiling=Math.min(h,Math.floor(maxSize),Math.ceil(Math.max(letterHeight*1.54,band*1.34)));
  let lo=Math.max(1,Math.ceil(minSize)),hi=ceiling,fit;
  // Fit is not monotonic on an oval. Different line counts move a line
  // past a narrow row, and browser font hinting can change a glyph by 1 px.
  // Check nearby larger sizes directly, bounding the work for poster text.
  while(hi-lo>24) {
    const size=Math.floor((lo+hi)/2), lines=arrange(size);
    if(lines) {fit={size,lines,font:ctx.font};lo=size+1;}
    else hi=size-1;
  }
  for(let size=Math.min(ceiling,hi+3);size>=lo;size--) {
    const lines=arrange(size);
    if(lines) {fit={size,lines,font:ctx.font};break;}
  }
  if(!fit) return {reason:'overflow'};
  if(balance && fit.lines.length>1 && words.length<=128 && !text.includes('\n')) {
    const full=fit.size;
    ctx.font=fit.font;
    function score(size,lines) {
      const widths=lines.map(row=>ctx.measureText(row.value).width);
      const ratio=Math.min(...widths)/Math.max(...widths);
      const breaks=lines.filter((row,i)=>i && splitsKana(lines[i-1].value,row.value)).length;
      const penalty=Math.max(0,(optional ? .48 : .4)-ratio)+breaks*.24;
      return {size,lines,font:ctx.font,ratio,breaks,penalty:penalty+.7*(1-size/full)};
    }
    function compare(size,lines) {
      const a=score(size,lines);
      // The greedy fit alone accounts for a discretionary dash on the line end.
      if(optional || lines.length===1) return a;
      const revised=arrange(size,lines.length);
      if(!revised) return a;
      const b=score(size,revised);
      return b.penalty<a.penalty || b.penalty===a.penalty && b.ratio>a.ratio ? b : a;
    }
    let best=compare(full,fit.lines);
    // Use the extra height from the full ink band to avoid short lines.
    // Keep short names together, and avoid stranding one small word on a
    // line. Limit any reduction below the ordinary size to one eighth.
    const normal=Math.min(full,Math.ceil(letterHeight*1.54));
    const floor=Math.ceil(Math.max(minSize,normal*(best.breaks || best.ratio<.26 ? .875 : 1)));
    const steps=Math.min(8,full-floor);
    for(let i=1;i<=steps && (best.ratio<(optional ? .45 : .36) || best.breaks);i++) {
      const size=full-Math.round(i*(full-floor)/steps);
      const lines=arrange(size);
      if(!lines) continue;
      const candidate=compare(size,lines);
      if(candidate.penalty<best.penalty) best=candidate;
    }
    fit={size:best.size,lines:best.lines,font:best.font};
  }
  ctx.putImageData(new ImageData(region.patch,canvas.width,canvas.height),0,0);
  ctx.translate(region.dx||0,region.dy||0);
  ctx.font=fit.font;
  ctx.fillStyle=colour || 'rgb('+(impact?region.background:ink).join(',')+')';
  for(const line of fit.lines) {
    if(region.ramp && !colour && !impact) {
      const m=ctx.measureText(line.value);
      const gradient=ctx.createLinearGradient(0,line.y-m.actualBoundingBoxAscent,0,line.y+m.actualBoundingBoxDescent);
      region.ramp.forEach((rgb,i)=>gradient.addColorStop(i/(region.ramp.length-1),'rgb('+rgb.join(',')+')'));
      ctx.fillStyle=gradient;
    }
    if(impact) {
      ctx.lineJoin='round';
      ctx.lineWidth=Math.ceil(fit.size*.066);
      ctx.strokeStyle=stroke || 'rgb('+ink.join(',')+')';
      const offset=Math.ceil(fit.size*.067);
      const front=ctx.fillStyle;
      ctx.fillStyle=ctx.strokeStyle;
      ctx.strokeText(line.value,line.x+offset,line.y+offset);
      ctx.fillText(line.value,line.x+offset,line.y+offset);
      ctx.fillStyle=front;
      ctx.strokeText(line.value,line.x,line.y);
    } else if(stroke) {
      ctx.lineJoin='round';
      ctx.lineWidth=Math.ceil(fit.size*.115);
      ctx.strokeStyle=stroke;
      ctx.strokeText(line.value,line.x,line.y);
    }
    ctx.fillText(line.value,line.x,line.y);
  }
  return {...fit,canvas};
}

// Reflow is opt-in for a reviewed column of black type on plain white paper.
// Scan small strips. Reject ink outside the individual author boxes and on
// the outer edge, colour, big solids, transparency and decoration. A failed
// check leaves the entire column on the source image, never half a paragraph.
export function* prepareColumn(image,boxes) {
  const sw=image.naturalWidth||image.width,sh=image.naturalHeight||image.height;
  if(!Number.isSafeInteger(sw) || !Number.isSafeInteger(sh) || sw<1 || sh<1 ||
     !Array.isArray(boxes) || !boxes.length || boxes.length>128 ||
     boxes.some(b=>!Array.isArray(b)||b.length!==4||b.some(v=>!Number.isInteger(v)||v<0)||
       !b[2]||!b[3]||b[0]+b[2]>10000||b[1]+b[3]>10000)) return {reason:'box'};
  const spans=boxes.map(([x,y,w,h])=>[x,y,x+w,y+h].map((v,i)=>Math.round(v*(i%2?sh:sw)/10000)));
  const x=Math.min(...spans.map(r=>r[0])),y=Math.min(...spans.map(r=>r[1]));
  const width=Math.max(...spans.map(r=>r[2]))-x,height=Math.max(...spans.map(r=>r[3]))-y;
  if(width<8 || height<8 || Math.max(width,height)>8192 || width*height>4*MAX_AREA) return {reason:'size'};
  const canvas=document.createElement('canvas');
  const strip=Math.min(128,height);
  canvas.width=width;canvas.height=strip;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  const visible=new Uint8Array(spans.length);
  let dark=0,white=0;
  try {
    for(let j=0;j<height;j+=strip) {
      if(j) yield;
      const n=Math.min(strip,height-j);
      ctx.clearRect(0,0,width,strip);
      ctx.drawImage(image,-x,-y-j);
      const {data}=ctx.getImageData(0,0,width,n);
      for(let k=0;k<n;k++) {
        const v=y+j+k;
        const active=[];
        for(let i=0;i<spans.length;i++) if(spans[i][1]<=v && v<spans[i][3]) active.push(i);
        let run=0;
        for(let u=0,p=k*width*4;u<width;u++,p+=4) {
          if(data[p+3]!==255) return {reason:'transparent'};
          const a=data[p],b=data[p+1],c=data[p+2],low=Math.min(a,b,c);
          if(Math.max(a,b,c)-low>27) return {reason:'colour'};
          if(low>=249) white++;
          if(low>=215) {run=0;continue;}
          if(u<1 || u>=width-1 || j+k<1 || j+k>=height-1) return {reason:'edge-ink'};
          if(++run>Math.max(64,width*.3)) return {reason:'artwork'};
          let covered=false;
          for(const i of active) if(spans[i][0]<=x+u && x+u<spans[i][2]) {
            covered=true;
            if(low<140) visible[i]=1;
          }
          if(!covered) return {reason:'uncovered'};
          dark++;
        }
      }
    }
    if(white<width*height*.58 || dark>width*height*.32) return {reason:'paper'};
    if(visible.includes(0)) return {reason:'empty'};
    return {x,y,width,height,sourceWidth:sw,sourceHeight:sh,caption:true,background:[255,255,255],ink:[20,20,20]};
  } catch(error) {
    if(error.name==='SecurityError') return {reason:'unreadable'};
    throw error;
  } finally {canvas.width=canvas.height=0;}
}

// All paragraphs share a type size. Each keeps its own face, role, ID and
// explicit breaks. The layout owns no bitmap; commit draws it once. Report
// actual paragraph bounds for touch selection after a change of language.
export function typesetColumn(region,rows) {
  if(region.reason) return {reason:region.reason};
  const {x,y,width,height,sourceWidth,sourceHeight}=region;
  if(!Array.isArray(rows)||!rows.length||rows.length>128||
     rows.some(r=>typeof r?.text!=='string'||!r.text.trim()||r.text.length>1200)||
     rows.reduce((n,r)=>n+r.text.length,0)>16384) return {reason:'text'};
  const copy=[];
  let min=5,max=Math.min(256,Math.floor(height/rows.length));
  for(const {text,italic=false,style={}} of rows) {
    const {align='left',faces,hyphenation,weight=400,indent=0,minSize=5,maxSize=Math.max(12,width/38)}=style;
    if(typeof italic!=='boolean'||!['left','right','center'].includes(align)||![minSize,maxSize,indent].every(Number.isFinite)||
       minSize<=0||maxSize<=0||indent<0||indent>6) return {reason:'style'};
    min=Math.max(min,Math.ceil(minSize));max=Math.min(max,Math.floor(maxSize));
    const marked=markBreaks(text,hyphenation);
    const face=faces===undefined?{font:style.font||'Georgia, serif'}:letteringFont(marked,faces);
    if(face.reason) return face;
    copy.push({words:layoutTokens(marked),font:face.font,weight,italic,align,indent});
  }
  const canvas=document.createElement('canvas');
  canvas.width=canvas.height=1;
  const ctx=canvas.getContext('2d');
  ctx.textBaseline='alphabetic';
  function arrange(size) {
    const paragraphs=[];
    let count=0;
    // Paragraph gaps are smaller than the baseline interval. Indentation
    // applies to first lines only, including after intentional hard breaks.
    const gap=Math.round(size*.31),leading=Math.ceil(size*1.24);
    for(const {words,font,weight,italic,align,indent} of copy) {
      ctx.font=(italic?'italic ':'')+weight+' '+size+'px '+font;
      const space=ctx.measureText(' ').width,dash=ctx.measureText('-').width;
      const lines=[];
      let i=0,first=true;
      while(i<words.length) {
        if(++count*leading+(copy.length-1)*gap>height) return;
        const inset=first && align!=='center'?Math.round(indent*size):0;
        const limit=width-4-inset;
        let end=i,w=0;
        for(let k=i;k<words.length && words[k].text!=='\n';k++) {
          const word=words[k];
          w+=ctx.measureText(word.text).width+(k>i&&word.gap?space:0);
          if(w>limit) break;
          if(!word.hyphen || w+dash<=limit) end=k+1;
        }
        // A lone word or a couple of ideographs at a paragraph end look
        // like a new speaker. Pull a few tokens over, only when the last
        // two lines still fit. Keep embedded line breaks and names intact.
        if(end>i+1 && end<words.length && words[end].text!=='\n') {
          let tail=0,k=end;
          const goal=Math.min(width*.27,size*9);
          while(k<words.length && words[k].text!=='\n' && tail<goal) {
            tail+=ctx.measureText(words[k].text).width+(k>end&&words[k].gap?space:0);
            k++;
          }
          if((k===words.length || words[k].text==='\n') && tail<goal) {
            const cap=end;
            while(end>i+1 && end>cap-14 && !words[end-1].hyphen &&
                (tail<goal || splitsKana(words[end-1].text,words[end].text))) {
              const length=ctx.measureText(words[end-1].text).width+(words[end].gap?space:0);
              if(tail+length>width*.62 || w-length<limit*.52) break;
              tail+=length;w-=length;end--;
            }
          } else if(splitsKana(words[end-1].text,words[end].text)) {
            let start=end;
            while(start>i && splitsKana(words[start-1].text,words[start].text)) start--;
            if(start>i && end-start<=6 && end-start<(end-i)/3) end=start;
          }
        }
        let accepted;
        while(end>i) {
          const value=words.slice(i,end).map((s,j)=>(j&&s.gap?' ':'')+s.text).join('')+
            (words[end-1].hyphen?'-':'');
          const m=ctx.measureText(value);
          const a=m.actualBoundingBoxLeft,b=m.actualBoundingBoxRight;
          const up=m.actualBoundingBoxAscent,down=m.actualBoundingBoxDescent;
          if(![a,b,up,down].every(Number.isFinite)||up+down>leading) return;
          if(a+b<=limit) {
            const left=align==='right'?width-2-inset-b:align==='left'?2+inset+a:(width+a-b)/2;
            accepted={value,left,up,down};
            break;
          }
          end--;
        }
        if(!accepted) return;
        lines.push(accepted);
        i=end;
        first=words[i]?.text==='\n';
        if(first) i++;
      }
      if(!lines.length) return;
      paragraphs.push({lines,font:ctx.font});
    }
    const pitch=Math.min(size*1.64,(height-gap*(copy.length-1))/count);
    let pos=y+Math.min(size*.6,(height-pitch*count-gap*(copy.length-1))/2);
    const boxes=[];
    for(const p of paragraphs) {
      const top=pos;
      for(const l of p.lines) {
        l.x=x+l.left;
        l.y=pos+Math.max(l.up,Math.min(pitch-l.down,pitch/2+size*.34));
        pos+=pitch;
      }
      const b=[x,top,x+width,pos].map((v,i)=>Math.round(v*10000/(i%2?sourceHeight:sourceWidth)));
      boxes.push([b[0],b[1],b[2]-b[0],b[3]-b[1]]);
      pos+=gap;
    }
    return {size,boxes,paint(target) {
      target.save();
      target.fillStyle='#fff';
      target.fillRect(x,y,width,height);
      target.fillStyle='#141414';
      target.textBaseline='alphabetic';
      for(const p of paragraphs) {
        target.font=p.font;
        for(const l of p.lines) target.fillText(l.value,l.x,l.y);
      }
      target.restore();
    }};
  }
  try {
    let fit;
    while(min<=max) {
      const size=Math.floor((min+max)/2),result=arrange(size);
      if(result) {fit=result;min=size+1;} else max=size-1;
    }
    return fit||{reason:'overflow'};
  } finally {canvas.width=canvas.height=0;}
}
