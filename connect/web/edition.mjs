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
