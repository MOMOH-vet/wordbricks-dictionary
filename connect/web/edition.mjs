// Optional reader for an existing lettered edition. A trusted host binds each
// approved record to a language, page and resolution. No OCR or network here.
async function sha256(blob) {
  const hash=await crypto.subtle.digest('SHA-256',await blob.arrayBuffer());
  return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
}

async function decode(blob,expected) {
  if(!blob?.size || blob.size>32*1024*1024 || await sha256(blob)!==expected)
    throw new Error('Edition asset mismatch');
  const bitmap=await createImageBitmap(blob);
  if(bitmap.width>8192 || bitmap.height>8192 || bitmap.width*bitmap.height>16*1024*1024) {
    bitmap.close();
    throw new RangeError('Edition image too large');
  }
  return bitmap;
}

export function validateRects(rects,source,layer) {
  if(!Array.isArray(rects) || rects.length>256) return false;
  let remaining=source.width*source.height;
  for(const rect of rects) {
    if(!Array.isArray(rect) || rect.length!==6 || !rect.every(Number.isSafeInteger)) return false;
    const [x,y,w,h,left,top]=rect;
    if(x<0 || y<0 || left<0 || top<0 || w<=0 || h<=0 ||
       x+w>layer.width || y+h>layer.height ||
       left+w>source.width || top+h>source.height) return false;
    remaining-=w*h;
    if(remaining<0) return false;
  }
  return true;
}

// Own one source bitmap per visible page. Call close before recycling its canvas.
export async function openEditionPage(blob,sourceHash,canvas) {
  const ctx=canvas.getContext('2d');
  if(!ctx) throw new Error('Canvas unavailable');
  const source=await decode(blob,sourceHash);
  canvas.width=source.width;
  canvas.height=source.height;
  let generation=0,closed=false;
  const reset=()=>{
    if(closed) return;
    generation++;
    ctx.drawImage(source,0,0);
  };
  reset();
  async function show(record,loadLayer) {
    if(closed) return 'closed';
    reset();
    const ticket=generation;
    if(!record) return 'original';
    if(record.source!==sourceHash || record.width!==source.width || record.height!==source.height ||
       !Array.isArray(record.rects) || record.rects.length>256) return 'invalid';
    if(!record.rects.length) return 'unchanged';
    let bitmap;
    try {
      const layer=await loadLayer();
      if(ticket!==generation) return 'superseded';
      bitmap=await decode(layer,record.layer);
      if(ticket!==generation) return 'superseded';
      if(!validateRects(record.rects,source,bitmap)) return 'invalid';
      for(const rect of record.rects) {
        const [x,y,w,h,left,top]=rect;
        ctx.drawImage(bitmap,x,y,w,h,left,top,w,h);
      }
      return 'translated';
    } catch {
      if(ticket!==generation) return 'superseded';
      reset();
      return 'unavailable';
    } finally {
      bitmap?.close();
    }
  }
  return {show,close(){
    if(!closed) {closed=true;generation++;source.close();}
  }};
}

// Authoring aid only. Decode locally, downsample the entire page to 24×32
// grayscale on white, then pass one Uint8Array per page in reading order.
// Returned page numbers start at 1. A match never authorizes text transfer.
function editionPrint(bytes) {
  if(!(bytes instanceof Uint8Array || bytes instanceof Uint8ClampedArray) || bytes.length!==768)
    throw new TypeError('Expected 24x32 grayscale pixels per page');
  let sum=0;
  for(const x of bytes) sum+=x;
  const mean=sum/768,values=new Float32Array(768),flip=new Float32Array(768);
  let ss=0;
  for(let i=0;i<768;i++) {
    const v=bytes[i]-mean;
    ss+=v*v;
    values[i]=v;
    flip[i+23-2*(i%24)]=v;
  }
  return {values,flip,norm:Math.sqrt(ss)};
}

function matchScore(a,b) {
  // A running header on an otherwise blank page is a poor anchor.
  if(Math.min(a.norm,b.norm)<12*Math.sqrt(768)) return 0;
  let direct=0,reverse=0;
  for(let i=0;i<768;i++) {
    direct+=a.values[i]*b.values[i];
    reverse+=a.values[i]*b.flip[i];
  }
  const norm=a.norm*b.norm;
  // Near-symmetric drawings can favour either orientation after lettering.
  return reverse>direct+.025*norm ? -Math.min(1,Math.max(0,reverse)/norm) : Math.min(1,Math.max(0,direct)/norm);
}

export function matchEditionPages(original,other) {
  if(!Array.isArray(original) || !Array.isArray(other) || !original.length || !other.length ||
      original.length>2048 || other.length>2048 || original.length*other.length>262144)
    throw new RangeError('Supply two nonempty editions, split large works by chapter');
  const a=Array.from(original,editionPrint), b=Array.from(other,editionPrint);
  const n=a.length, m=b.length, columns=m+1;
  const scores=new Float64Array(n*m), best=new Float64Array((n+1)*columns);
  const steps=new Uint8Array(best.length);
  const limit=.58;
  // Maximize total evidence over the threshold without consuming a page
  // twice. Allow inserts, removals and unmatched stretches in either book.
  for(let i=1;i<=n;i++) for(let j=1;j<=m;j++) {
    const k=i*columns+j;
    const score=scores[(i-1)*m+j-1]=matchScore(a[i-1],b[j-1]);
    const pair=best[k-columns-1]+(Math.abs(score)-limit);
    const up=best[k-columns],left=best[k-1];
    const use=pair>Math.max(up,left);
    steps[k]=use?1:up>=left?2:3;
    best[k]=use?pair:Math.max(up,left);
  }
  const pairs=[],unmatched=[],skipped=[];
  const round=x=>Math.round(x*1000)/1000;
  let i=n,j=m;
  while(i || j) {
    const step=steps[i*columns+j];
    if(!j || step===2) unmatched.push(i--);
    else if(!i || step===3) skipped.push(j--);
    else {
      const score=scores[(i-1)*m+j-1],strength=Math.abs(score);
      let competitor=0;
      for(let x=0;x<m;x++) if(x!==j-1) competitor=Math.max(competitor,Math.abs(scores[(i-1)*m+x]));
      for(let y=0;y<n;y++) if(y!==i-1) competitor=Math.max(competitor,Math.abs(scores[y*m+j-1]));
      const gap=strength-competitor;
      pairs.push({page:i,reference:j,mirrored:score<0,similarity:round(strength),
        margin:round(gap),uncertain:strength<.82 || gap<.09});
      i--; j--;
    }
  }
  return {pairs:pairs.reverse(),unmatched:unmatched.reverse(),skipped:skipped.reverse()};
}
