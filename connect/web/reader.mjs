// Optional browser reader. The host owns media, release identity, access control
// and URLs. Nothing here loads OCR, translation models or the developer's UI.
import {prepareLettering,reviewLettering,typeset} from './visual.mjs';
import {validSurface,prepareSurface,typesetSurface,letteringOverlap,validTiles,prepareTiles,typesetTiles} from './surface.mjs';

function language(tag) {
  if(typeof tag!=='string') return '';
  try { return new Intl.Locale(tag).baseName; } catch { return ''; }
}

export function chooseLocale(available,preferences,source) {
  const byTag=new Map([source,...available].map(code=>[language(code),code]));
  for(const value of Array.isArray(preferences)?preferences:[preferences]) {
    let tag=language(value);
    while(tag) {
      if(byTag.has(tag)) return byTag.get(tag);
      tag=tag.split('-').slice(0,-1).join('-');
    }
  }
  return source;
}

export function validBox(b) {
  return Array.isArray(b) && b.length===4 && b.every(Number.isInteger) &&
    b[0]>=0 && b[1]>=0 && b[2]>0 && b[3]>0 && b[0]+b[2]<=10000 && b[1]+b[3]<=10000;
}

// Pointer and dimensions share the host's display units. Measure distance
// to the actual projected face so a nearby label can win in a tight grid.
function hitDistance(item,{x,y,width,height}) {
  const [a,b,w,h]=(item.frame||item.outline||item.box)
    .map((v,i)=>v*(i%2?height:width)/10000);
  const cx=a+w/2,cy=b+h/2;
  const center=Math.hypot(x-cx,y-cy);
  if(!item.surface) {
    const theta=(item.angle||0)*Math.PI/180,c=Math.cos(theta),s=Math.sin(theta);
    const u=(x-cx)*c+(y-cy)*s,v=-(x-cx)*s+(y-cy)*c;
    const distance=Math.hypot(Math.max(0,Math.abs(u)-w/2),Math.max(0,Math.abs(v)-h/2));
    return {distance,center};
  }
  const points=item.surface.quad.map(([u,v])=>[u*width/10000,v*height/10000]);
  let outside=false,distance=Infinity;
  for(let i=0;i<4;i++) {
    const [u,v]=points[i],[r,t]=points[(i+1)%4];
    const dx=r-u,dy=t-v;
    if(dx*(y-v)-dy*(x-u)<0) outside=true;
    const f=Math.max(0,Math.min(1,((x-u)*dx+(y-v)*dy)/(dx*dx+dy*dy)));
    distance=Math.min(distance,Math.hypot(x-u-f*dx,y-v-f*dy));
  }
  return {distance:outside?distance:0,center};
}

// A transcript follows the order of first appearance in one edition.
// Keep the original row objects so a hit on any row identifies its group.
export function letteringGroups(rows) {
  const groups=[],pages=new Map();
  for(const row of rows) {
    const {page,group}=row;
    if(typeof group!=='string' || !group.trim()) {
      groups.push([row]);
      continue;
    }
    if(!pages.has(page)) pages.set(page,new Map());
    const entries=pages.get(page);
    if(!entries.has(group)) {
      const lines=[];
      entries.set(group,lines);
      groups.push(lines);
    }
    entries.get(group).push(row);
  }
  return groups;
}

// For hosts that already validate and render their own edition. Only supply
// the visible page, never mix entries from different languages or revisions.
export function nearestLettering(items,{x,y,width,height,radius=12}) {
  if(![x,y,width,height,radius].every(Number.isFinite) || width<=0 || height<=0 ||
     radius<0 || x<0 || y<0 || x>width || y>height) return null;
  let best=radius,tie=Infinity,winner=null;
  for(const item of items) {
    if(!validBox(item?.frame||item?.outline||item?.box) ||
       (item.surface && !validSurface(item.surface))) continue;
    const {distance,center}=hitDistance(item,{x,y,width,height});
    if(distance<best || (distance===best && center<tie)) {
      winner=item;
      best=distance;tie=center;
    }
  }
  return winner;
}

// Source boxes are private to the host. A separate author-reviewed frame can
// allow longer translations without erasing other artwork on the same sign.
function place(region,entry,text,style) {
  if(region.reason) return region;
  if(!entry.frame && !entry.angle) {
    return {...typeset(region,text,style),x:region.x,y:region.y};
  }
  const [x,y,width,height]=(entry.frame||entry.box).map((v,i)=>
    Math.round(v*(i%2?region.sourceHeight:region.sourceWidth)/10000));
  if(width<4 || height<4 || width*height>1048576 || Math.max(width,height)>8192)
    return {reason:'size'};
  const angle=(entry.angle||0)*Math.PI/180;
  const cx=x+width/2,cy=y+height/2;
  const c=Math.abs(Math.cos(angle)),s=Math.abs(Math.sin(angle));
  const hw=(width*c+height*s)/2,hh=(width*s+height*c)/2;
  if(cx<hw || cy<hh || cx+hw>region.sourceWidth || cy+hh>region.sourceHeight)
    return {reason:'bounds'};
  const layout=typeset({width,height,letterHeight:region.letterHeight,lineHeight:region.lineHeight,ink:region.ink,
    ramp:region.ramp,patch:new Uint8ClampedArray(width*height*4),
    limits:Array(height).fill([0,width])},text,style);
  return {...layout,cx,cy,angle};
}

export function createPageReader(manifest) {
  return pageReader(manifest,false);
}

// Preview is an explicit author operation. Neither a flag in the manifest
// nor a value from an untrusted language file can relax the reader policy.
export function createPagePreview(manifest) {
  return pageReader(manifest,true);
}

// A canvas may be reused for a different page, edition or reader while
// a previous render is yielding to the browser.
const activeRenders=new WeakMap();

function pageReader({documentId,source,revision,regions,locales,load},preview) {
  const ready=preview?'draft':'ready';
  if(typeof documentId!=='string' || !documentId || typeof revision!=='string' || !revision ||
     !language(source) || !Array.isArray(regions) ||
     !Array.isArray(locales) || !locales.every(language) ||
     new Set([source,...locales].map(language)).size!==locales.length+1 || typeof load!=='function')
    throw new TypeError('Invalid page manifest');
  // The host may reuse manifest and pack objects as editable caches.
  locales=[...locales];
  regions=structuredClone(regions);
  const byPage=new Map(), ids=new Set();
  for(const r of regions) {
    if(!r?.id || typeof r.id!=='string' || ids.has(r.id) || typeof r.revision!=='string' || !r.revision ||
       !Number.isSafeInteger(r.page) || r.page<1 || !validBox(r.box) ||
       (r.transcriptOnly!==undefined && typeof r.transcriptOnly!=='boolean') ||
       (r.tiles!==undefined && (!r.transcriptOnly || r.group!==undefined || !validTiles(r.tiles,r.box))) ||
       (r.transcriptOnly && (r.outline!==undefined || r.surface!==undefined ||
         r.frame!==undefined || r.angle!==undefined)) ||
       (r.outline!==undefined && (r.frame!==undefined || r.angle!==undefined || r.surface!==undefined ||
        !validBox(r.outline) || [0,1].some(i=>r.outline[i]>r.box[i] ||
          r.outline[i]+r.outline[i+2]<r.box[i]+r.box[i+2]))) ||
       (r.surface!==undefined && (!r.surface || r.frame!==undefined || r.angle!==undefined ||
         !validSurface(r.surface,r.box))) ||
       (r.group!==undefined && (typeof r.group!=='string' || !r.group.trim())) ||
       (r.frame!==undefined && !validBox(r.frame)) ||
       (r.angle!==undefined && (!Number.isFinite(r.angle) || Math.abs(r.angle)>180)))
      throw new TypeError('Invalid page region');
    ids.add(r.id);
    if(!byPage.has(r.page)) byPage.set(r.page,[]);
    byPage.get(r.page).push(r);
  }
  let current,selected=source,approved=new Map();
  let cache=new WeakMap();
  async function select(preferences=globalThis.navigator?.languages) {
    const code=chooseLocale(locales,preferences,source);
    if(code===selected && code!==source) return {locale:code,status:ready};
    current?.abort();
    const request=current=new AbortController();
    selected=source;
    approved=new Map();
    if(code===source) return {locale:source,status:'original'};
    let bundle;
    try {bundle=await load(code,request.signal);}
    catch {return request.signal.aborted?{status:'superseded'}:{locale:source,status:'unavailable'};}
    if(request.signal.aborted) return {status:'superseded'};
    const pack=bundle?.pack;
    const invalid={locale:source,status:'invalid'};
    if(bundle?.revision!==revision || !pack || pack.documentId!==documentId ||
       pack.format!=='wordbricks.content.v1' || pack.locale!==code || pack.source!==source ||
       !Array.isArray(pack.entries) || pack.entries.length>ids.size) return invalid;
    const next=new Map();
    for(const row of pack.entries) {
      if(!ids.has(row?.id) || next.has(row.id) || (row.approved!==true && !(preview && row.approved===false)) ||
         typeof row.text!=='string' || !row.text.trim() || row.text.length>1200) return invalid;
      next.set(row.id,{text:row.text,revision:row.revision});
    }
    approved=next;
    selected=code;
    return {locale:code,status:ready};
  }

  // Return a transcript even for complex artwork. Never mix an old asset
  // with a new translation, or stale and current lines on the same page.
  function lines(page) {
    if(selected===source) return [];
    const items=byPage.get(page)||[];
    if(items.some(r=>approved.get(r.id)?.revision!==r.revision)) return [];
    return items.map(r=>({id:r.id,text:approved.get(r.id).text,
      ...(r.transcriptOnly && !r.tiles ? {transcriptOnly:true} : {})}));
  }

  function pick(page,point) {
    const transcript=lines(page);
    if(!transcript.length) return null;
    const items=byPage.get(page);
    const winner=items.indexOf(nearestLettering(items,point));
    if(winner<0) return null;
    // Reading order belongs to the author. Paper masks and the per-line
    // transcript remain separate even for several lines on one plaque.
    const {group,frame,box}=items[winner];
    if(group) {
      const rows=items.flatMap((item,i)=>item.group===group?
        [{page,box:item.frame||item.box,text:transcript[i].text}]:[]);
      if(rows.length>1) {
        const joined=mergeLines(rows,'\n');
        return {...transcript[winner],text:joined.text,box:joined.box};
      }
    }
    return {...transcript[winner],box:[...(frame||box)]};
  }
  function* pageSteps({page,image,overlay,assetRevision,style={},signal,review}) {
    if(overlay===image) throw new Error('Use a separate overlay canvas');
    const cancelled={locale:source,lines:[],status:'superseded'};
    if(signal?.aborted) return cancelled;
    activeRenders.delete(overlay);
    overlay.width=0;
    const width=image.naturalWidth??image.width, height=image.naturalHeight??image.height;
    const original={locale:source,lines:[],status:'original'};
    if(assetRevision!==revision || !width || !height || width*height>16*1024*1024) return original;
    const subtitles=lines(page);
    if(!subtitles.length) return original;
    const items=byPage.get(page),src=image.currentSrc;
    const key=[page,src,width,height].join(':');
    let memo=cache.get(image);
    if(memo?.key!==key) {memo={key,patches:new Map()};cache.set(image,memo);}
    const result={locale:selected,lines:subtitles,status:preview?'draft':'translated'};
    const job={},request=current,prepared=[];
    activeRenders.set(overlay,job);
    const stale=()=>signal?.aborted || current!==request || activeRenders.get(overlay)!==job ||
      overlay.width!==0 ||
      cache.get(image)!==memo || image.currentSrc!==src ||
      (image.naturalWidth??image.width)!==width || (image.naturalHeight??image.height)!==height;
    const area=([,,w,h])=>(Math.ceil(w*width/10000)+16)*(Math.ceil(h*height/10000)+16);
    let remaining=2*1024*1024;
    try {
      for(const [i,item] of items.entries()) {
        if(i) yield;
        if(stale()) return cancelled;
        // A tiled word is encoded as a note for old readers. Only reviewed
        // individual faces can be painted. Never erase the whole target.
        if(item.transcriptOnly && !item.tiles) continue;
        remaining-=Math.max(area(item.outline||item.box),item.frame?area(item.frame):0);
        if(remaining<0) {subtitles[i].reason='size';result.status='review';continue;}
        const region=memo.patches.get(item.id)||(item.tiles?prepareTiles(image,item.tiles):item.surface?
          prepareSurface(image,item.surface):prepareLettering(image,item.box,{outline:item.outline}));
        if(!region.reason) memo.patches.set(item.id,region);
        const options=typeof style==='function'?style(structuredClone(item),selected):style;
        const copy=item.tiles?typesetTiles(region,subtitles[i].text,options):
          item.surface?typesetSurface(region,subtitles[i].text,options):
          place(region,item,subtitles[i].text,options);
        if(copy.reason) {subtitles[i].reason=copy.reason;result.status='review';continue;}
        prepared.push({region,copy});
        if(preview && review) {
          const warnings=reviewLettering(region,copy,review);
          if(warnings.length) subtitles[i].warnings=warnings;
        }
      }
      // Commit once. Only small crops are retained between slices. Never
      // expose half of a page or allocate a second page-sized canvas.
      if(stale()) return cancelled;
      overlay.height=height;
      overlay.width=width;
      const ctx=overlay.getContext('2d');
      for(const {region,copy} of prepared) {
        if(copy.angle===undefined) ctx.drawImage(copy.canvas,copy.x,copy.y);
        else {
          const patch=document.createElement('canvas');
          patch.width=region.patchWidth;patch.height=region.patchHeight;
          patch.getContext('2d').putImageData(new ImageData(region.patch,patch.width,patch.height),0,0);
          ctx.drawImage(patch,region.x,region.y);
          patch.width=0;
          ctx.save();
          ctx.translate(copy.cx,copy.cy);ctx.rotate(copy.angle);
          ctx.drawImage(copy.canvas,-copy.canvas.width/2,-copy.canvas.height/2);
          ctx.restore();
        }
      }
      return result;
    } catch(error) {
      if(activeRenders.get(overlay)===job) overlay.width=0;
      throw error;
    } finally {
      for(const {copy} of prepared) copy.canvas.width=0;
      if(activeRenders.get(overlay)===job) activeRenders.delete(overlay);
    }
  }

  function render(options) {
    const work=pageSteps(options);
    let step=work.next();
    while(!step.done) step=work.next();
    return step.value;
  }

  async function renderAsync(options) {
    const {sliceMs=12}=options;
    if(!Number.isFinite(sliceMs) || sliceMs<0) throw new RangeError('Invalid slice duration');
    const work=pageSteps(options);
    let start=performance.now();
    try {
      for(;;) {
        const step=work.next();
        if(step.done) return step.value;
        if(performance.now()-start<sliceMs) continue;
        if(globalThis.scheduler?.yield) await globalThis.scheduler.yield();
        else await new Promise(resolve=>setTimeout(resolve,0));
        start=performance.now();
      }
    } finally { work.return(); }
  }
  return {select,lines,pick,render,renderAsync,invalidate:image=>cache.delete(image),close(){
    current?.abort();
    cache=new WeakMap();
    selected=source;
    approved=new Map();
  }};
}

// Author-side hint for a single sign or caption. Only the tight original box
// is erased. Review and store frame and angle separately from that box.
export function suggestPlacement(image,box) {
  const region=prepareLettering(image,box);
  if(region.reason) return {reason:region.reason};
  const {sourceWidth:w,sourceHeight:h,width,height,letterHeight,background}=region;
  const cx=region.x+region.dx+width/2,cy=region.y+region.dy+height/2;
  const surface=document.createElement('canvas');
  surface.width=width;surface.height=height;
  const ctx=surface.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(image,-cx+width/2,-cy+height/2);
  const data=ctx.getImageData(0,0,width,height).data;
  const points=[];
  const contrast=(pixels,i)=>Math.max(...background.map((v,c)=>Math.abs(pixels[i+c]-v)));
  const stride=Math.max(1,Math.floor(Math.sqrt(width*height/12000)));
  for(let y=0;y<height;y+=stride) for(let x=0;x<width;x+=stride) {
    if(contrast(data,4*(y*width+x))>90) points.push([x-width/2,y-height/2]);
  }
  if(points.length<12 || width<letterHeight*1.8) return {reason:'uncertain'};
  // Choose the rotation that makes the original ink band narrowest.
  function bounds(angle) {
    const rad=angle*Math.PI/180,c=Math.cos(rad),s=Math.sin(rad);
    let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
    for(const [x,y] of points) {
      const u=c*x+s*y,v=c*y-s*x;
      left=Math.min(left,u);right=Math.max(right,u);
      top=Math.min(top,v);bottom=Math.max(bottom,v);
    }
    return {angle,halfW:Math.ceil(Math.max(-left,right))+2,
      halfH:Math.ceil(Math.max(-top,bottom))+2,span:bottom-top};
  }
  const base=bounds(0);
  let best=base;
  for(let i=-25;i<=25;i++) {
    const candidate=bounds(i);
    if(candidate.span<best.span) best=candidate;
  }
  if(best.span>base.span*.90 || Math.abs(best.angle)<3) best=base;
  if(best.span>letterHeight*1.7 || Math.abs(best.angle)===25) return {reason:'uncertain'};
  const mx=Math.min(1024,Math.ceil(best.halfW*2.8)),my=Math.min(384,Math.ceil(best.halfH*2.6));
  let a=best.halfW,b=best.halfH;
  if(a>=mx || b>=my) return {reason:'size'};
  surface.width=mx*2;surface.height=my*2;
  ctx.translate(mx,my);ctx.rotate(-best.angle*Math.PI/180);ctx.drawImage(image,-cx,-cy);
  const pixels=ctx.getImageData(0,0,mx*2,my*2).data;
  const clear=(x,y)=>{
    const offset=4*((my+y)*2*mx+mx+x);
    return pixels[offset+3]===255 && contrast(pixels,offset)<50;
  };
  // Grow symmetrically, stopping at a change of material, line art or page edge.
  while(a<mx-1 || b<my-1) {
    let horizontal=a<mx-1, vertical=b<my-1;
    for(let y=-b;horizontal && y<=b;y++) horizontal=clear(-a-1,y)&&clear(a+1,y);
    if(horizontal) a++;
    for(let x=-a;vertical && x<=a;x++) vertical=clear(x,-b-1)&&clear(x,b+1);
    if(vertical) b++;
    if(!horizontal && !vertical) break;
  }
  a=Math.max(best.halfW,a-3);b=Math.max(best.halfH,b-3);
  const frame=[cx-a,cy-b,2*a,2*b].map((v,i)=>Math.round(10000*v/(i%2?h:w)));
  return validBox(frame)?{frame,angle:best.angle}:{reason:'bounds'};
}

// These checks are prompts for the author, never a reason to rewrite a line.
function mentions(text,term) {
  if(!/[\p{Script=Latin}\p{Script=Cyrillic}]/u.test(term)) return text.includes(term);
  // Japanese particles and surrounding ideographs need no spaces. Still
  // reject a prefix of a Latin/Cyrillic word, product code or identifier.
  const part=/[\p{Script=Latin}\p{Script=Cyrillic}\p{M}\p{N}_]/u;
  for(let i=text.indexOf(term);i>=0;i=text.indexOf(term,i+1)) {
    if(!part.test(text[i-1] || '') && !part.test(text[i+term.length] || '')) return true;
  }
  return false;
}

function automaticChecks(from,to,source,locale) {
  const issues=[];
  const tokens=value=>value.toLowerCase().match(/[\p{L}\p{N}]+/gu)||[];
  const numbers=value=>(value.match(/\p{N}+/gu)||[]).sort().join(',');
  if(numbers(from)!==numbers(to)) issues.push({reason:'numbers'});
  if(/(?:…|\.{2,})$/u.test(from)) issues.push({reason:'fragment'});
  if(/\p{Lu}/u.test(from[0]) && /^\p{Ll}/u.test(to)) issues.push({reason:'capitalization'});
  if(source==='ru' && locale==='en') {
    const words=tokens(from),output=tokens(to);
    const first=['мне','мой','моего','мою','мои','моё','моя','мое','мной'];
    const second=['тебе','тебя','твой','твоего','твою','твои','твоя','вас','ваш','вашего','вашу','ваши','ваша'];
    const mine=words.some(w=>first.includes(w)),yours=words.some(w=>second.includes(w));
    if((mine && !yours && output.includes('your')) || (!mine && yours && output.includes('my')))
      issues.push({reason:'possessive'});
  }
  return issues;
}

// Keep the original OCR text intact in the draft. A host may opt into
// normalizing accidental mid-word capitals for the local translation model.
// Acronyms, mixed scripts and terms the author defined stay verbatim.
/** @param {ReadonlyArray<{term:string}>} [glossary] */
export function modelInput(text,source,glossary=[]) {
  if(source!=='ru' || typeof text!=='string') return text;
  return text.replace(/[\p{L}\p{N}_]+/gu,word=>{
    if(!/^[а-яё]+$/iu.test(word) || !/[а-яё][А-ЯЁ]/u.test(word) ||
       /[А-ЯЁ]{2}/u.test(word) ||
       glossary.some(e=>e.term.toLowerCase().includes(word.toLowerCase()))) return word;
    return word[0]+word.slice(1).toLowerCase();
  });
}

// Optional author checks. The host supplies a glossary scoped to this work
// and target locale. Alternatives are explicit (including grammatical forms).
/**
 * @param {{original:string, translation:string, confidence?:number,
 *   glossary?:ReadonlyArray<{term:string, allowed:ReadonlyArray<string>, ignoreCase?:boolean}>,
 *   layout?:{reason?:string}, automatic?:boolean, source?:string, locale?:string}} options
 */
export function reviewText({original,translation,confidence,glossary=[],layout,automatic=false,source,locale}) {
  const issues=[];
  const clean=value=>typeof value==='string'?value.normalize('NFC').trim().replace(/\s+/gu,' '):'';
  const from=clean(original),to=clean(translation);
  if(!from) issues.push({reason:'missing-source'});
  if(!to) issues.push({reason:'missing-translation'});
  if(confidence!==undefined && (!Number.isFinite(confidence) || confidence<.5))
    issues.push({reason:'ocr'});
  if(layout?.reason && layout.reason!=='text') issues.push({reason:layout.reason});
  if(automatic && from && to) issues.push(...automaticChecks(from,to,source,locale));
  for(const {term,allowed,ignoreCase} of glossary) {
    if(!clean(term) || !Array.isArray(allowed) || !allowed.length || !allowed.every(clean))
      throw new TypeError('Invalid glossary entry');
    const target=value=>ignoreCase===true?value.toLowerCase():value;
    const key=clean(term).toLowerCase(),line=from.toLowerCase();
    // A punctuated whole-line entry supplies the complete automatic
    // wording. A prefix match would hide doubled punctuation in old drafts.
    const exact=automatic && line===key && /[.!?…]$/u.test(key);
    if(mentions(line,key) && to &&
       !allowed.some(name=>exact ? target(to)===target(clean(name)) : mentions(target(to),target(clean(name)))))
      issues.push({reason:'term',term});
  }
  return issues;
}

// Run an independent scan, even on pages with existing translations. Use
// coverage of each candidate line rather than presence of a line on the page.
export function uncoveredLines(candidates,regions) {
  const boxes=regions.filter(r=>validBox(r.box));
  return candidates.filter(item=>{
    const {box}=item;
    if(!validBox(box)) return true;
    const [x,y,w,h]=box;
    const across=[],down=[];
    const covered=boxes.some(region=>{
      if(item.surface || region.surface) return letteringOverlap(item,region)>=.65;
      const [a,b,u,v]=region.box;
      const dx=Math.max(0,Math.min(x+w,a+u)-Math.max(x,a));
      const dy=Math.max(0,Math.min(y+h,b+v)-Math.max(y,b));
      if(dy===h && dx) across.push([a,a+u]);
      if(dx===w && dy) down.push([b,b+v]);
      return dx*dy>=.65*w*h;
    });
    // A split OCR line may be tiled by two or more adjacent boxes. Demand
    // continuous coverage on both axes. Never add overlapping areas twice.
    function spans(parts,start,end) {
      if(parts.length<2) return false;
      for(const [left,right] of parts.sort((a,b)=>a[0]-b[0])) {
        if(left>start) return false;
        start=Math.max(start,right);
      }
      return start>=end;
    }
    return !covered && !spans(across,x,x+w) && !spans(down,y,y+h);
  });
}

// Combine only an author's explicit selection from one balloon, in reading
// order. Return a new draft. The host keeps the original lines for undo.
export function mergeLines(lines,separator=' ') {
  if(!Array.isArray(lines) || lines.length<2 || !Number.isSafeInteger(lines[0]?.page) ||
     lines[0].page<1 || !lines.every(r=>r?.page===lines[0].page && validBox(r.box) &&
       typeof r.text==='string' && r.text.trim()) || typeof separator!=='string')
    throw new TypeError('Select lines from a single page');
  const x=Math.min(...lines.map(r=>r.box[0])),y=Math.min(...lines.map(r=>r.box[1]));
  const right=Math.max(...lines.map(r=>r.box[0]+r.box[2]));
  const bottom=Math.max(...lines.map(r=>r.box[1]+r.box[3]));
  return {page:lines[0].page,box:[x,y,right-x,bottom-y],
    text:lines.map(r=>r.text.trim()).join(separator),approved:false};
}

// Split a rectangular draft without guessing where the translation changes
// speaker. Geometry is in page units. The string offsets match selectionStart.
export function splitLine(line,{axis,at,reverse=false,originalAt,textAt}={}) {
  const i=['x','y'].indexOf(axis);
  if(i<0 || typeof reverse!=='boolean' || !Number.isInteger(at) ||
     !Number.isSafeInteger(line?.page) || line.page<1 || !validBox(line.box) ||
     line.surface || line.frame || line.outline || line.angle ||
     at<=line.box[i] || at>=line.box[i]+line.box[i+2]) throw new TypeError('Invalid cut');
  const segmenter=new Intl.Segmenter(undefined,{granularity:'grapheme'});
  function cut(value,offset) {
    if(typeof value!=='string' || !Number.isInteger(offset) || offset<0 || offset>value.length ||
       (offset!==value.length && segmenter.segment(value).containing(offset)?.index!==offset))
      throw new TypeError('Choose a break between characters');
    return [value.slice(0,offset).trimEnd(),value.slice(offset).trimStart()];
  }
  const original=cut(line.original??'',originalAt),text=cut(line.text,textAt);
  const first=[...line.box],last=[...line.box];
  first[i+2]=at-first[i];
  last[i]=at;
  last[i+2]-=first[i+2];
  return (reverse?[last,first]:[first,last]).map((box,n)=>
    ({page:line.page,box,original:original[n],text:text[n],approved:false}));
}
