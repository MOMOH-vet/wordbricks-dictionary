// Author-side only. The application owns the original, storage and approval.
// Only explicit import and review calls can start an optional OCR worker.
import {contentSettings,dialogueSegments,draft,format,invalidContent,parameterLayout,revision} from './connect.mjs';
import {exactDraft,gameTerms,glossaryDraft,recognizer} from './engine.mjs';
import {expressions} from './expressions.mjs';
import {inscriptionPairs,splitInscription} from './inscriptions.mjs';
import {createPagePreview,readingConflicts,readingGaps,reviewText,sourceMarkers,uncoveredLines,validBox} from './reader.mjs';
import {reviewMeaning,voiceWarnings} from './scenes.mjs';
import {letteringOverlap,splitTileText,validSurface} from './surface.mjs';
export {reviewMeaning};

const nonempty=s=>typeof s==='string' && s.trim().length>0;
const validText=s=>nonempty(s) && s.length<=1200 && !invalidContent(s);
const abort=(signal,error)=>{
  signal?.throwIfAborted();
  if(error?.name==='AbortError') throw error;
};

// Justified type is often split into separate OCR words. Only reconstruct
// very close baselines when they also pass the single-column margin test.
// A repeated break at a fixed x can be a newspaper gutter or a table.
function proseBands(ordered,rows,join,maxCharacters) {
  const lines=[],gaps=[];
  for(const line of ordered) {
    const prev=lines.at(-1);
    const center=line.top+line.height/2;
    if(prev && Math.abs(center-prev.center)<.47*Math.min(line.height,prev.height)) {
      prev.parts.push(line);
      prev.left=Math.min(prev.left,line.left);
      prev.right=Math.max(prev.right,line.right);
      prev.width=prev.right-prev.left;
      prev.bottom=Math.max(prev.bottom,line.bottom);
    } else lines.push({...line,center,parts:[line]});
  }
  for(const line of lines) {
    const {parts,height}=line;
    parts.sort((a,b)=>a.left-b.left);
    for(let i=1;i<parts.length;i++) {
      const gap=parts[i].left-parts[i-1].right;
      if(gap>height*3.1 || gap< -height*.72) return;
      if(gap>height*.75) gaps.push(parts[i].left);
    }
    line.members=parts.map(p=>p.index);
    line.text=line.members.map(i=>rows[i].text).join(join);
    if(line.text.length>maxCharacters) return;
    if((line.bottom>9100 || line.top<600) && line.width<1200 &&
       /^\s*[-–—]?\s*\p{Nd}{1,5}\s*[-–—]?\s*$/u.test(line.text)) line.folio=true;
  }
  gaps.sort((a,b)=>a-b);
  for(let i=2;i<gaps.length;i++) if(gaps[i]-gaps[i-2]<90) return;
  if(lines.slice(1,-1).some(line=>line.folio)) return;
  return lines;
}

// On a prose page many adjacent paragraphs can be only one line long.
// Learn the two repeating margins (body and first-line indent), in reading
// coordinates. Do not infer them on two-column, irregular or sparse pages.
function proseMargins(lines) {
  if(lines.length<6) return;
  const middle=values=>values.sort((a,b)=>a-b)[Math.floor(values.length/2)];
  const height=middle(lines.map(l=>l.height)),width=middle(lines.map(l=>l.width));
  const steps=lines.slice(1).map((l,i)=>l.top-lines[i].top);
  // A new paragraph often has additional space above it. Prefer the
  // smaller, repeating advance between continuation lines.
  const advances=steps.filter((_,i)=>lines[i+1].left-lines[i].left<height).sort((a,b)=>a-b);
  const pitch=middle(advances.slice(0,Math.ceil(steps.length*.7))) || middle([...steps]);
  if(width<height*5 || pitch<height*.75 || pitch>height*2.6 ||
      steps.some(d=>d<height*.45) || steps.filter(d=>Math.abs(d-pitch)<pitch*.4).length<.45*steps.length) return;
  const modes=[];
  for(const {left} of [...lines].sort((a,b)=>a.left-b.left)) {
    const last=modes.at(-1);
    if(!last || left-last[0]>height*.94) modes.push([left]);
    else last.push(left);
  }
  const [a,b]=modes.sort((a,b)=>b.length-a.length).slice(0,2).sort((a,b)=>a[0]-b[0]);
  if(!b || a.length<2 || b.length<2 || a.length+b.length<lines.length*.9) return;
  const body=middle(a),indent=middle(b),distance=indent-body;
  if(distance<height*1.2 || distance>Math.min(width*.32,height*8)) return;
  return {body,indent,pitch,height};
}

// First-pass suggestions for OCR providers or an existing text layer.
// Use normalised boxes, keep the raw line indexes for inspection and never
// correct spelling, discard short strings or automatically accept the order.
// Preserve complete prose paragraphs up to the pack's existing per-string
// limit. A provider with smaller requests may still choose a lower bound.
export function groupReadings(rows,{flow='ltr',prose=false,column,join=' ',maxCharacters=prose?1200:1050}={}) {
  if(!Array.isArray(rows) || rows.length>3000 || !['ltr','rtl','vertical-rl'].includes(flow) ||
     (column!==undefined && (!prose || flow==='vertical-rl' || typeof column!=='string' ||
       !column.trim() || column.length>128)) ||
     !['',' ','\n'].includes(join) || !Number.isInteger(maxCharacters) || maxCharacters<1 || maxCharacters>1200)
    throw new TypeError('Invalid reading options');
  const vertical=flow==='vertical-rl';
  const ordered=rows.map((row,index)=>{
    if(!validBox(row?.box) || !validText(row.text) || row.text.length>maxCharacters ||
       (row.confidence!==undefined && !(Number.isFinite(row.confidence) && row.confidence>=0 && row.confidence<=100)))
      throw new TypeError('Invalid reading at index '+index);
    const [x,y,w,h]=row.box;
    const [left,top,width,height]=vertical?[y,10000-x-w,h,w]:[flow==='rtl'?10000-x-w:x,y,w,h];
    return {index,left,top,width,height,right:left+width,bottom:top+height};
  }).sort((a,b)=>a.top-b.top || a.left-b.left || a.index-b.index);
  const bands=prose && proseBands(ordered,rows,join,maxCharacters);
  const margins=bands && proseMargins(bands.filter(line=>!line.folio));
  const groups=[];
  for(const line of margins?bands:ordered) {
    const row=margins?line:rows[line.index];
    if(margins) {
      const prev=groups.at(-1);
      const {body,height,pitch}=margins;
      if(prev && !prev.last.folio && !line.folio && Math.abs(line.left-body)<height*.8 && line.top-prev.last.top<pitch*1.45 &&
         prev.text.length+join.length+row.text.length<=maxCharacters) {
        prev.text+=join+row.text;
        prev.members.push(...line.members);
        prev.last=line;
      } else groups.push({first:line,last:line,text:row.text,members:[...line.members]});
      continue;
    }
    let best,score=Infinity;
    for(const group of groups.slice(-32)) {
      const last=group.last;
      const small=Math.min(last.height,line.height),large=Math.max(last.height,line.height);
      const gap=line.top-last.bottom;
      const overlap=Math.min(line.right,last.right)-Math.max(line.left,last.left);
      if(large>small*1.85 || group.text.length+join.length+row.text.length>maxCharacters ||
         line.top-last.top<small*.43 || gap<-.55*large || gap>(prose?1.12:.58)*large ||
         overlap<Math.min(last.width,line.width)*.18) continue;
      // Paragraph indentation and a short last line are both useful signals.
      if(prose && (line.left>last.left+small*1.3 ||
         (line.right>last.right+small*2.5 && /[.?!…。！？»”]$/u.test(group.text)))) continue;
      const cost=Math.abs(gap)+Math.abs(line.left+line.right-last.left-last.right)*.06;
      if(cost<score) {score=cost;best=group;}
    }
    if(!best) groups.push({first:line,last:line,text:row.text,members:[line.index]});
    else {
      best.text+=join+row.text;
      best.last=line;
      best.members.push(line.index);
    }
  }
  // Sort co-linear balloons from the leading edge. Use a fixed anchor for
  // each band, so a chain of slightly staggered rows cannot reorder a page.
  const result=[];
  for(let i=0;i<groups.length;) {
    const a=groups[i].first;
    const band=[];
    while(i<groups.length && groups[i].first.top-a.top<=(prose?.25:1.2)*a.height)
      band.push(groups[i++]);
    for(const {text,members,first} of band.sort((a,b)=>a.first.left-b.first.left)) {
      const parts=members.map(index=>rows[index]);
      const x=Math.min(...parts.map(r=>r.box[0])),y=Math.min(...parts.map(r=>r.box[1]));
      const right=Math.max(...parts.map(r=>r.box[0]+r.box[2])),bottom=Math.max(...parts.map(r=>r.box[1]+r.box[3]));
      const item={text,members,box:[x,y,right-x,bottom-y],review:true};
      if(column && margins && !first.folio && groups.length<=128) {
        const dx=Math.ceil(margins.height*.38),dy=Math.ceil(margins.height*.15);
        const l=Math.max(0,x-dx),t=Math.max(0,y-dy);
        item.column=column;
        item.box=[l,t,Math.min(10000,right+dx)-l,Math.min(10000,bottom+dy)-t];
      }
      if(parts.every(p=>p.confidence!==undefined)) item.confidence=Math.min(...parts.map(p=>p.confidence));
      result.push(item);
    }
  }
  return result;
}

// Merge private OCR proposals from two readers of the SAME page. Work on
// copies, never on the authored transcript. Only join neighbouring vertical
// columns in one identified crop. Return both sides of disputed readings.
export function mixedReadings(horizontal,vertical) {
  const valid=row=>validBox(row?.box) && validText(row.text) &&
    (row.confidence===undefined || (Number.isFinite(row.confidence) && row.confidence>=0 && row.confidence<=100));
  const overlap=([l,t,w,h],[x,y,a,b])=>Math.max(0,Math.min(l+w,x+a)-Math.max(l,x))*
    Math.max(0,Math.min(t+h,y+b)-Math.max(t,y));
  const area=b=>b[2]*b[3];
  if(!Array.isArray(horizontal) || !Array.isArray(vertical) || horizontal.length+vertical.length>3000 ||
     !horizontal.every(valid) || !vertical.every(r=>valid(r) && r.writingMode==='vertical-rl' &&
       (r.crop===undefined || (validBox(r.crop) && overlap(r.box,r.crop)===area(r.box)))))
    throw new TypeError('Invalid mixed writing proposals');
  const groups=new Map(),columns=[],alternatives=[];
  const suggestion=({box,text,confidence})=>({box:[...box],text,confidence,review:true});
  for(const [i,row] of vertical.entries()) {
    const key=row.crop?.join(',')??i;
    if(!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(row);
  }
  for(const group of groups.values()) {
    let current;
    for(const row of group.sort((a,b)=>b.box[0]-a.box[0] || a.box[1]-b.box[1])) {
      const [x,y,w,h]=row.box;
      if(current && current.text.length+row.text.length<=1200) {
        const [l,t,a,b]=current.box;
        if(x+w<=l+Math.min(w,a)*.12 && l-x-w<=Math.min(w,a)*2.2 &&
           Math.min(t+b,y+h)-Math.max(t,y)>=.5*Math.min(b,h)) {
          current.box=[x,Math.min(y,t),l+a-x,Math.max(t+b,y+h)-Math.min(t,y)];
          current.text+=row.text;
          current.confidence=Math.min(current.confidence??0,row.confidence??0);
          continue;
        }
      }
      current={...suggestion(row),writingMode:'vertical-rl'};
      columns.push(current);
    }
  }
  const lines=horizontal.map(suggestion);
  for(const col of columns) {
    const rivals=lines.filter(row=>overlap(col.box,row.box)>=.65*Math.min(area(row.box),area(col.box)));
    if(rivals.length) {
      const prefer=col.text.length>=8 && col.confidence>=70 && rivals.every(row=>
        row.writingMode!=='vertical-rl' && overlap(col.box,row.box)>=.65*area(row.box) && row.text.length<col.text.length);
      alternatives.push({vertical:col,horizontal:rivals,selected:prefer?'vertical':'existing'});
      if(!prefer) continue;
      for(const row of rivals) lines.splice(lines.indexOf(row),1);
    }
    lines.push(col);
  }
  // Preserve the host's horizontal order. Insert a group of neighbouring
  // columns from the right, anchored by its first upper edge.
  const added=lines.filter(l=>l.writingMode).sort((a,b)=>a.box[1]-b.box[1]);
  const readings=lines.filter(l=>!l.writingMode);
  for(let i=0;i<added.length;) {
    const first=added[i].box,band=[];
    while(i<added.length && added[i].box[1]-first[1]<first[3]*.35) band.push(added[i++]);
    const next=readings.findIndex(row=>row.box[1]>first[1]);
    readings.splice(next<0?readings.length:next,0,...band.sort((a,b)=>b.box[0]-a.box[0]));
  }
  return {readings,alternatives};
}

// A mixed-mode Japanese scan may deliver one paragraph as several
// horizontal OCR rows. Recover a lower-confidence continuation only next
// to a strong, similarly sized line. Do not propagate weak matches.
export function japaneseProposals({lines,candidates}) {
  if(!Array.isArray(lines) || !Array.isArray(candidates) || lines.length+candidates.length>3000 ||
     [...lines,...candidates].some(r=>!validBox(r?.box) || !validText(r.text)))
    throw new TypeError('Expected a single page OCR review');
  const columns=candidates.filter(row=>row.writingMode==='vertical-rl');
  const nearby=candidates.filter(row=>{
    if(row.writingMode || row.reason!=='confidence' || !(row.confidence>=55) ||
       !/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]{4}/u.test(row.text)) return false;
    const [x,y,w,h]=row.box;
    let neighbor=false;
    for(const {box:[a,b,c,d]} of lines) {
      const dx=Math.min(x+w,a+c)-Math.max(x,a),dy=Math.abs(y-b);
      if(dx<=0) continue;
      if(dy<Math.min(h,d)*.6) return false;
      if(dy<Math.max(h,d)*1.36 && Math.max(h,d)<Math.min(h,d)*1.3 && dx>.52*Math.max(w,c))
        neighbor=true;
    }
    return neighbor;
  });
  // Join fragments on the same baseline only across a tiny gap. Do not
  // give one fragment to two balloons, or cross a larger panel gutter.
  const rows=[];
  for(const r of [...lines,...nearby].sort((a,b)=>a.box[0]-b.box[0])) {
    const [x,y,w,h]=r.box;
    const matches=rows.filter(({box:[l,t,a,b],text})=>
      x>l && x+w>l+a && Math.min(h,b)>.7*Math.max(h,b) && Math.abs(t+b/2-y-h/2)<.22*h &&
      Math.abs(x-l-a)<.34*h && text.length+r.text.length<=1200);
    if(matches.length===1) {
      const left=matches[0],[l,t,,b]=left.box;
      left.box=[l,Math.min(t,y),x+w-l,Math.max(y+h,t+b)-Math.min(t,y)];
      left.text+=r.text;
      left.confidence=Math.min(left.confidence??0,r.confidence??0);
    } else rows.push({...r});
  }
  const horizontal=groupReadings(rows,{join:'',maxCharacters:1200});
  return {...mixedReadings(horizontal,columns),nearby};
}

// A horizontal projection is independent of the recognizer. On plain
// single-column pages it can find short lines (including dividers) that
// were never transcribed, even above or below all OCR boxes. No guessed
// spelling is returned. The author decides what the marks mean.
export function proseInkRows({width,height,data},readings) {
  if(!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width<1 || height<1 ||
     width>8192 || height>8192 || width*height>16*1024*1024 ||
     !(data instanceof Uint8Array || data instanceof Uint8ClampedArray) || data.length!==width*height*4 ||
     !Array.isArray(readings) || readings.length>3000 || readings.some(r=>!validBox(r?.box)))
    throw new TypeError('Expected a bounded RGBA page and reading boxes');
  const bands=[];
  let white=0;
  const gap=Math.max(1,Math.round(height*.003));
  for(let y=0;y<height;y++) {
    let left=width,right=-1;
    for(let x=0,k=y*width*4;x<width;x++,k+=4) {
      const a=data[k],b=data[k+1],c=data[k+2],low=Math.min(a,b,c);
      if(data[k+3]!==255 || Math.max(a,b,c)-low>27) return [];
      if(low>=249) white++;
      if(low<190) {if(left===width) left=x;right=x;}
    }
    if(right<left) continue;
    const prev=bands.at(-1);
    if(!prev || y-prev.bottom>gap) bands.push({left,right,top:y,bottom:y});
    else {
      prev.left=Math.min(prev.left,left);prev.right=Math.max(prev.right,right);prev.bottom=y;
    }
  }
  if(white<width*height*.58 || bands.length>512) return [];
  return bands.flatMap(({left,top,right,bottom})=>{
    if(right-left<1 || bottom-top<1) return [];
    const coords=[left,top,right+1,bottom+1].map((v,i)=>Math.round(v*10000/(i%2?height:width)));
    const [x,y,r,b]=coords;
    if(readings.some(({box:[u,v,w,h]})=>v<=(y+b)/2 && (y+b)/2<=v+h && u<r && u+w>x)) return [];
    const dx=Math.max(1,Math.round((b-y)*.4)),dy=Math.max(1,Math.round((b-y)*.22));
    const a=Math.max(0,x-dx),t=Math.max(0,y-dy);
    return [{box:[a,t,Math.min(10000,r+dx)-a,Math.min(10000,b+dy)-t],review:true,reason:'unread-ink'}];
  });
}

// Keep OCR proposals private. A stable box-based ID for a newly scanned
// line survives reordering. Once accepted it travels with the edited line.
function sourcePage(value,page) {
  if(!Array.isArray(value?.lines) || !Array.isArray(value.candidates??[]))
    throw new TypeError('Expected page lines and optional candidates');
  const {lines,candidates=[],blank=false,scanFailed=false}=structuredClone(value);
  const accepted=[];
  for(const line of lines) {
    if(line.review) {candidates.push(line);continue;}
    if(!nonempty(line.text) || invalidContent(line.text) || !Array.isArray(line.box) ||
       (line.context!==undefined && typeof line.context!=='string'))
      throw new TypeError('Invalid source line');
    line.id??='p'+page+':'+line.box.join('-');
    accepted.push(line);
  }
  if(blank && (accepted.length || candidates.length || scanFailed))
    throw new TypeError('A blank page cannot have pending readings');
  return {lines:accepted,candidates,blank:blank===true,scanFailed:scanFailed===true};
}

async function collect(book,cached,options) {
  const {scanPage,loadPage,ocr}=options;
  if(loadPage===undefined) return readPages(book,cached,options);
  if(scanPage!==undefined || typeof loadPage!=='function')
    throw new TypeError('Choose a canvas loader or a page scanner');
  const reader=recognizer(book.source);
  async function scan(page,signal) {
    const view=await loadPage(page,signal);
    try {
      abort(signal);
      if(view.assetRevision!==book.revision || !view.canvas) throw new Error('Unexpected page');
      return await reader.read(view.canvas,{balloons:true,inscriptions:'detailed',...ocr,review:true});
    } finally {await view?.release?.();}
  }
  try {return await readPages(book,cached,{...options,scanPage:scan});}
  finally {await reader.close();}
}

async function readPages(book,cached,{scanPage,signal,onProgress}) {
  const supplied=Array.isArray(book.pages);
  const count=supplied?book.pages.length:book.pages;
  if(!Number.isSafeInteger(count) || count<1 || count>10000)
    throw new RangeError('Expected 1 to 10000 pages per chapter');
  const reuse=!supplied && cached?.revision===book.revision && cached.pages.length===count;
  const pages=[];
  for(let i=0;i<count;i++) {
    abort(signal);
    let value=supplied?book.pages[i]:reuse?cached.pages[i]:null;
    if(!value || value.scanFailed) {
      if(typeof scanPage!=='function') throw new TypeError('Provide a page scanner or source lines');
      try {value=await scanPage(i+1,signal);}
      catch(error) {
        abort(signal,error);
        value={lines:[],scanFailed:true};
      }
    }
    abort(signal);
    pages.push(sourcePage(value,i+1));
    onProgress?.({phase:'pages',done:i+1,total:count});
  }
  return pages;
}

// Explicit projection, including the nested surface. Never spread an OCR
// result or an author entry into a reader manifest.
function face({quad,polarity,fringe,inkLimit,protect,flow,grain,curve,finish,inkColour}) {
  return {quad,polarity,fringe,inkLimit,protect,flow,grain,curve,finish,inkColour};
}
function geometry(line,page) {
  const {id,box,frame,angle,outline,group,transcriptOnly,captionBox,surface,tiles,kind,align,maxSize,preserve,erase}=line;
  if((align!==undefined && !['left','center','right'].includes(align)) ||
     (maxSize!==undefined && (!Number.isFinite(maxSize) || maxSize<=0)))
    throw new TypeError('Invalid lettering style');
  return {id,page,box,frame,angle,outline,group,transcriptOnly,captionBox,align,maxSize,
    ...(line.column!==undefined?{column:line.column}:{}),
    ...(line.italic!==undefined?{italic:line.italic}:{}),
    ...(line.effect!==undefined?{effect:line.effect}:{}),
    kind:['title','sign','caption','dialogue'].includes(kind)?kind:undefined,
    surface:surface===undefined?undefined:face(surface),
    tiles,preserve,erase};
}

function pairedSigns(segments,pages) {
  const pairs=new Map();
  let offset=0;
  for(const {lines} of pages) {
    const rows=segments.slice(offset,offset+lines.length);
    offset+=lines.length;
    if(!rows.some(s=>s.group && s.kind==='sign')) continue;
    // Require both the author's grouping and an unambiguous pair of faces.
    for(const pair of inscriptionPairs(rows)) {
      const [a,b]=pair.rows;
      if(!a.group || a.group!==b.group || pair.rows.some(s=>s.kind!=='sign' || s.context)) continue;
      for(const row of pair.rows) pairs.set(row.id,pair);
    }
  }
  return pairs;
}

// Only project text into a scene. OCR metadata, images, editorial notes and
// other languages must never reach the translation callback.
async function sceneIndex(segments,source,signal) {
  const groups=[],byId=new Map();
  for(const {id,page,text,context,scene:key,speaker,kind,implicitPage} of segments) {
    const scene=implicitPage?page:key;
    if((typeof scene!=='string' && !Number.isSafeInteger(scene)) ||
       (speaker!==undefined && typeof speaker!=='string'))
      throw new TypeError('Expected a scene ID and optional speaker label');
    if(!groups.length || groups.at(-1).scene!==scene || groups.at(-1).implicitPage!==implicitPage)
      groups.push({scene,implicitPage,lines:[]});
    const line={id,page,text,context};
    if(speaker!==undefined) line.speaker=speaker;
    if(['title','sign','caption','dialogue'].includes(kind)) line.kind=kind;
    groups.at(-1).lines.push(line);
  }
  for(const group of groups) {
    abort(signal);
    const digest=await revision(source,JSON.stringify(group));
    for(const {id} of group.lines) byId.set(id,digest);
  }
  return {groups,byId};
}

async function indexBook(book,settings,signal) {
  const {documentId,source,revision:media,pages}=book;
  if(!nonempty(documentId) || !nonempty(media) || source!==settings.source || !pages.length)
    throw new TypeError('Expected a document and media revision for this source');
  const segments=dialogueSegments(pages.flatMap(({lines},i)=>{
    // Keep an implicit page distinct from an explicit scene of the same number.
    const fallback=book.sceneContext?Symbol():i+1;
    return lines.map(line=>({
      ...line,original:line.text,page:i+1,scene:line.scene??fallback,implicitPage:line.scene==null
    }));
  }),source);
  const scenes=book.sceneContext?await sceneIndex(segments,source,signal):null;
  const regions=[],placements=new Map(),pairs=pairedSigns(segments,pages);
  for(const line of segments) {
    abort(signal);
    const region=geometry(line,line.page);
    region.revision=await revision(source,line.text,line.context);
    // A new image or move needs another visual check even for identical text.
    const pair=pairs.get(line.id)?.rows.map(r=>[r.id,r.text,r.surface]);
    const placement=[documentId,media,region,pair];
    if(scenes) placement.push(scenes.byId.get(line.id));
    placements.set(line.id,await revision(source,JSON.stringify(placement)));
    regions.push(region);
  }
  const manifest={documentId,source,revision:media,regions,locales:[]};
  // Use exactly the reader's validation for IDs, inclined surfaces and tiles.
  createPagePreview({...manifest,load:()=>null}).close();
  return {manifest,segments,placements,pairs,scenes};
}

function entries(pack,book,locale) {
  if(pack?.format!==format || pack.documentId!==book.documentId ||
     pack.source!==book.source || pack.locale!==locale || !Array.isArray(pack.entries))
    throw new TypeError('Unexpected chapter language pack');
  const rows=new Map();
  for(const entry of pack.entries) {
    if(!nonempty(entry?.id) || rows.has(entry.id)) throw new TypeError('Duplicate or missing entry ID');
    rows.set(entry.id,entry);
  }
  return rows;
}

// Optional rows from the host's already verified dictionary. Restrict the
// index to this project and these labels. A dictionary may have only one
// row for a word with several known meanings in the dialogue catalogue.
function signIndex(words,segments,{source,languages}) {
  if(!words) return;
  const single=(s,locale)=>typeof s==='string' && (/^\p{L}[\p{L}\p{M}'’‘ʻʼ-]{1,63}$/u.test(s) ||
    (locale==='ja' && /^\p{Script=Han}$/u.test(s)));
  const key=s=>s.normalize('NFC').toLowerCase();
  const labels=new Set(segments.filter(s=>s.kind==='sign' && !s.group && !s.context && single(s.text,source))
    .map(s=>key(s.text)));
  for(const name of Object.keys(expressions)) {
    const [from,,sense,word]=name.split('|');
    if(from===source && sense) labels.delete(word);
  }
  const choices=new Map();
  for(const {sourceLanguage,targetLanguage,word,translation,conceptId} of words) {
    if(sourceLanguage!==source || !languages.includes(targetLanguage) || !single(word,source) ||
       !labels.has(key(word))) continue;
    const id=targetLanguage+'|'+key(word);
    const prior=choices.get(id);
    if(!nonempty(conceptId) || !single(translation,targetLanguage) ||
       (choices.has(id) && (prior?.conceptId!==conceptId || prior?.translation!==translation)))
      choices.set(id,null);
    else choices.set(id,{translation,conceptId});
  }
  return (line,locale,glossary)=>{
    if(line.kind!=='sign' || line.group || line.context) return;
    const spelling=key(line.text),word=choices.get(locale+'|'+spelling)?.translation;
    if(!word || glossary?.some(row=>key(row.term.trim())===spelling)) return;
    return line.text===line.text.toUpperCase() && line.text!==spelling?word.toUpperCase():word;
  };
}

// Private editorial state. This records which wording was accepted, not who
// authorised it. The host still controls access to the private work object.
function edition(pack,entry) {
  return JSON.stringify([pack.documentId,pack.source,pack.locale,entry.id,entry.revision,
    entry.placement,entry.text]);
}

function isApproved(pack,entry) {
  return entry.approved===true && entry.approval===edition(pack,entry);
}

// Preserve the legacy in-memory setter. On JSON reload the corresponding
// record must match too. A lone imported boolean never grants approval.
function editable(pack,entry) {
  if(!isApproved(pack,entry)) delete entry.approval;
  let text=entry.text;
  Object.defineProperty(entry,'text',{
    enumerable:true,configurable:true,
    get(){return text;},
    set(value){
      if(value!==text) delete entry.approval;
      text=value;
    }
  });
  Object.defineProperty(entry,'approved',{
    enumerable:true,configurable:true,
    get(){return entry.approval!==undefined && entry.approval===edition(pack,entry);},
    set(value){
      if(value===true && validText(entry.text)) entry.approval=edition(pack,entry);
      else delete entry.approval;
    }
  });
}

function translationRow(work,locale,id) {
  if(!work.settings.languages.includes(locale)) throw new TypeError('Inactive language');
  const pack=work.drafts[locale];
  const entry=entries(pack,work.book,locale).get(id);
  if(!entry) throw new TypeError('Unknown translation');
  return {pack,entry};
}

export function editTranslation(work,locale,id,text) {
  if(invalidContent(text) || text.length>1200) throw new TypeError('Invalid translation');
  const {entry}=translationRow(work,locale,id);
  return replaceText(entry,text);
}

function replaceText(entry,text) {
  delete entry.approval;
  delete entry.unavailable;
  entry.approved=false;
  entry.text=text;
  entry.authored=true;
  return entry;
}

export function approveTranslation(work,locale,id) {
  const {pack,entry}=translationRow(work,locale,id);
  if(!validText(entry.text) || !nonempty(entry.revision) || !nonempty(entry.placement))
    throw new TypeError('Cannot approve an empty or unplaced translation');
  entry.approval=edition(pack,entry);
  entry.approved=true;
  return entry;
}

// A private hand-off for one language. No model or image access, no other
// translations and no authority to approve. Recompute placements so a
// caller cannot accidentally edit an obsolete chapter or renamed speaker.
async function currentRows(work,locale,signal) {
  const settings=contentSettings(work.settings);
  if(!settings.languages.includes(locale)) throw new TypeError('Unexpected language');
  const book=work.book;
  const index=Array.isArray(book.segments)?await currentSceneIndex(book,settings,signal):
    await indexBook({...book,pages:book.pages.map((p,i)=>sourcePage(p,i+1))},settings,signal);
  const pack=work.drafts[locale],rows=entries(pack,book,locale);
  return index.segments.map((line,i)=>{
    const entry=rows.get(line.id);
    if(!entry || entry.revision!==(index.manifest.regions??index.manifest.segments)[i].revision ||
        entry.placement!==index.placements.get(line.id)) throw new TypeError('Stale chapter');
    const {id,page,text,kind,speaker,context}=line;
    const scene=line.implicitPage?undefined:line.scene;
    return {line:{id,page,original:text,kind,speaker,context,scene},entry,approved:isApproved(pack,entry)};
  });
}

const sheetFormat='wordbricks.review.v1';
export async function exportReviewSheet(work,locale,{signal}={}) {
  work=structuredClone(work);
  const {source,documentId,revision:media}=work.book;
  const rows=[];
  for(const {line,entry,approved} of await currentRows(work,locale,signal)) {
    abort(signal);
    const base=await revision(source,JSON.stringify([line,edition(work.drafts[locale],entry),approved]));
    rows.push({...line,base,draft:entry.text,text:entry.text});
  }
  return {format:sheetFormat,documentId,source,locale,revision:media,rows};
}

// Validate all requested edits before applying any of them. A reviewer can
// send just the changed rows. Concurrent changes elsewhere stay intact.
export async function importReviewSheet(work,sheet,{signal}={}) {
  work=structuredClone(work);
  sheet=structuredClone(sheet);
  const {documentId,source,revision:media}=work.book;
  if(sheet?.format!==sheetFormat || sheet.documentId!==documentId || sheet.source!==source ||
      sheet.revision!==media || !Array.isArray(sheet.rows))
    throw new TypeError('Unexpected review sheet');
  const {locale}=sheet;
  const current=await exportReviewSheet(work,locale,{signal});
  const rows=new Map(current.rows.map(row=>[row.id,row]));
  const seen=new Set(),changes=[];
  for(const row of sheet.rows) {
    const {id,text}=row;
    if(!nonempty(id) || seen.has(id)) throw new TypeError('Invalid review ID');
    seen.add(id);
    if(text===row.draft) continue;
    const expected=rows.get(id);
    if(!expected || Object.keys(expected).some(k=>k!=='text' && row[k]!==expected[k]))
      throw new TypeError('Stale review row');
    const layout=work.book.segments?parameterLayout:placeholders;
    if(!validText(text) || layout(text)!==layout(expected.original))
      throw new TypeError('Invalid review text or placeholders');
    changes.push({id,text});
  }
  abort(signal);
  const pack=work.drafts[locale];
  const targets=entries(pack,work.book,locale);
  for(const {id,text} of changes) {
    const entry=targets.get(id);
    replaceText(entry,text);
    editable(pack,entry);
  }
  return {work,changed:changes.map(row=>row.id)};
}

// Build only from matching, current approvals. The host may deliberately
// scope several books to the same project. Default to this document alone.
export async function reviewedMemory(work,locale,{project=work.book.documentId,signal}={}) {
  work=structuredClone(work);
  if(!nonempty(project)) throw new TypeError('Expected a project');
  const {source}=work.book;
  const result=[],layout=work.book.segments?parameterLayout:placeholders;
  for(const {line,entry,approved} of await currentRows(work,locale,signal)) {
    if(!approved || !validText(entry.text) || layout(entry.text)!==layout(line.original)) continue;
    const {original,kind,speaker,context}=line;
    result.push({project,source,locale,original,kind,speaker,context,text:entry.text,approved:true});
  }
  return result;
}

// A local provider may identify its model, parameters and relevant terminology.
// This is independent of content and layout approval. Never evict a manual edit
// or an approved translation just because a model has changed.
async function profiles(translateScene,scenes,source,locale,signal) {
  const hashes=new Map();
  if(typeof translateScene?.fingerprint!=='function') return hashes;
  for(const {scene,lines} of scenes.groups) {
    abort(signal);
    const hash=await translateScene.fingerprint({source,locale,scene,lines:structuredClone(lines)});
    if(!nonempty(hash) || hash.length>256) throw new TypeError('Invalid translation profile');
    for(const {id} of lines) hashes.set(id,hash);
  }
  return hashes;
}

// Stage a complete response before applying it. A provider cannot use
// position, duplicated IDs or extra keys to shift translations between lines.
async function fillScenes(pack,scenes,methods,failed,{translateScene,signal}) {
  const rows=new Map(pack.entries.map(row=>[row.id,row]));
  const {source,locale}=pack;
  let stopped=false;
  for(const {scene,lines} of scenes.groups) {
    const ids=lines.map(line=>line.id).filter(id=>methods.get(id)==='missing');
    if(!ids.length) continue;
    abort(signal);
    if(!stopped) {
      try {
        const response=await translateScene({scene,source,locale,lines:structuredClone(lines),ids:[...ids],signal});
        abort(signal);
        const pending=new Set(ids),result=new Map();
        if(!Array.isArray(response) || response.length!==ids.length) throw new TypeError();
        for(const {id,text} of response) {
          if(!pending.delete(id) || !validText(text)) throw new TypeError();
          result.set(id,text);
        }
        for(const {id,text} of lines) {
          if(!result.has(id)) continue;
          const value=result.get(id);
          rows.get(id).text=value;
          methods.set(id,sameText(value,text)?'original':'provider');
        }
        continue;
      } catch(error) {
        abort(signal,error);
        stopped=true;
      }
    }
    for(const id of ids) failed.add(id);
  }
}

function sameText(a,b) {
  const clean=s=>s.trim().replace(/\s+/gu,' ').toLowerCase();
  return clean(a)===clean(b);
}

// Text-only dialogue, subtitles and prose. Keep timing, branch targets,
// stage directions and application state on the host. Only a stable id
// associates these fields with a line in the portable content pack.
async function indexScenes({documentId,source,segments},signal) {
  abort(signal);
  if(!nonempty(documentId) || invalidContent(documentId) || !nonempty(source) ||
     !Array.isArray(segments)) throw new TypeError('Expected a document with scenes');
  const seen=new Set();
  const original=segments.map(({id,text,context,speaker,kind,scene})=>{
    if(!nonempty(id) || invalidContent(id) || seen.has(id)) throw new TypeError('Duplicate or missing segment ID');
    if(!validText(text) || (context!==undefined && invalidContent(context)) ||
       (speaker!==undefined && invalidContent(speaker)) ||
       (kind!==undefined && invalidContent(kind)) ||
       (scene!=null && !Number.isSafeInteger(scene) && invalidContent(scene)))
      throw new TypeError('Invalid dialogue segment');
    seen.add(id);
    return {id,text,context,speaker,kind,scene:scene??0};
  });
  const lines=dialogueSegments(original,source);
  const scenes=await sceneIndex(lines,source,signal);
  const input=[],rows=[];
  for(const {id,text} of lines) {
    abort(signal);
    const context=scenes.byId.get(id);
    input.push({id,text,context});
    rows.push({id,text,revision:await revision(source,text,context)});
  }
  const version=await revision(source,JSON.stringify([documentId,rows]));
  const book={documentId,source,revision:version,segments:original};
  const manifest={documentId,source,revision:version,segments:rows,locales:[]};
  return {book,manifest,segments:lines,input,scenes,placements:scenes.byId,pairs:new Map()};
}

function lineChecks(provider,source,locale,line) {
  const {id,text,speaker,context,kind}=line;
  const terms=provider?.termsFor?.({source,locale,line:{id,text,speaker,context,kind}})??[];
  const avoid=provider?.avoidFor?.({source,locale,speaker})??[];
  if(!Array.isArray(terms)) throw new TypeError('Expected line terms');
  if(!Array.isArray(avoid) || avoid.some(s=>!validText(s))) throw new TypeError('Invalid speaker review terms');
  return {terms:structuredClone(terms),avoid:[...avoid]};
}

function rememberChecks(row,provider,source,locale,line) {
  if(!provider) return;
  for(const [name,terms] of Object.entries(lineChecks(provider,source,locale,line))) {
    if(terms.length) row[name]=terms;
    else delete row[name];
  }
}

function checksFor({guide,translateScene}) {
  if(guide===undefined) return translateScene;
  if(typeof guide?.termsFor!=='function' || typeof guide?.avoidFor!=='function')
    throw new TypeError('Invalid scene guide');
  return guide;
}

async function sceneRows(index,locale,translateScene,previous,signal) {
  const {book,manifest,input,scenes,segments}=index;
  const {documentId,source}=book;
  const pending=new Map(),failed=new Set();
  const hashes=await profiles(translateScene,scenes,source,locale,signal);
  const prior=previous?entries(previous,book,locale):new Map();
  const cached={format,documentId,source,locale,entries:[]};
  for(const {id,revision:rev} of manifest.segments) {
    const row=prior.get(id);
    if(!row) continue;
    if(row.authored || row.approved) {
      if(invalidContent(row.text) || row.text.length>1200) throw new TypeError('Invalid saved translation');
      // Acceptance of a suggestion is also a human decision. Preserve the
      // wording when a neighbouring line changes but withdraw its approval.
      cached.entries.push(row.revision===rev?row:{...row,authored:true,approved:false});
    } else if(validText(row.text) && (!translateScene || row.providerHash===hashes.get(id)))
      cached.entries.push(row);
  }
  const pack=await draft({documentId,source,segments:input},locale,()=>'',cached);
  for(const row of pack.entries) if(!row.authored && !row.text) pending.set(row.id,'missing');
  if(translateScene) await fillScenes(pack,scenes,pending,failed,{translateScene,signal});
  abort(signal);
  for(const [i,row] of pack.entries.entries()) {
    const {id}=row;
    if(hashes.has(id) && pending.has(id)) row.providerHash=hashes.get(id);
    if(parameterLayout(segments[i].text)!==parameterLayout(row.text)) {
      row.approved=false;
      delete row.approval;
    }
  }
  return {pack,unavailable:[...failed]};
}

export async function draftScenes(document,locale,translateScene,{previous,signal,script,glossary=[]}={}) {
  const {documentId,source}=document;
  if(!nonempty(locale) || locale===source || typeof translateScene!=='function')
    throw new TypeError('Expected dialogue and a scene translator');
  const index=await indexScenes(document,signal);
  const cached=previous?.format===format && previous.documentId===documentId &&
    previous.source===source && previous.locale===locale?previous:undefined;
  const result=await sceneRows(index,locale,translateScene,cached,signal);
  const issues=[];
  for(const [i,{id,text,authored}] of result.pack.entries.entries()) {
    const line=index.segments[i],original=line.text;
    if(parameterLayout(original)!==parameterLayout(text)) issues.push({id,reason:'placeholders'});
    const {terms,avoid}=lineChecks(translateScene,source,locale,line);
    for(const flag of voiceWarnings(avoid,text,locale)) issues.push({id,...flag});
    for(const flag of reviewMeaning({original,translation:text,source,locale})) issues.push({id,...flag});
    for(const flag of reviewText({original,translation:text,source,locale,script,
      glossary:[...glossary,...terms],automatic:!authored}))
      issues.push({id,...flag});
  }
  return {...result,issues};
}

// Save removed translations outside active packs. Reappearing IDs must be
// inspected again even if their entire original scene also came back.
function recoverRows(pack,unmatched,locale,index) {
  if(!pack) return;
  const restored=unmatched[locale]??[];
  const keep=pack.entries.filter(e=>e.authored || e.approved);
  pack.entries=pack.entries.concat(restored);
  unmatched[locale]=keep.concat(restored).filter(e=>!index.placements.has(e.id))
    .map(e=>{
      const row={...e,authored:true,approved:false};
      delete row.approval;
      return row;
    });
}

// One private, serializable work object for text-only publications. Uses
// the same edit, approval and translation-sheet operations as a chapter.
export async function prepareScenes(document,config,options={}) {
  const settings=contentSettings(config);
  const checks=checksFor(options);
  const {previous,translateScene,signal,onProgress}=options;
  if(document.source!==settings.source || (translateScene!==undefined && typeof translateScene!=='function') ||
     (previous && (!Array.isArray(previous.book?.segments) || !previous.drafts ||
      previous.book.documentId!==document.documentId || previous.book.source!==document.source)))
    throw new TypeError('Invalid scene project or provider');
  const index=await indexScenes(document,signal);
  const {book}=index;
  const drafts=structuredClone(previous?.drafts??{}),unmatched=structuredClone(previous?.unmatched??{});
  const glossary=structuredClone(options.glossary??previous?.glossary??{});
  const scripts=structuredClone(options.scripts??previous?.scripts);
  const work={settings,book,drafts,unmatched,glossary,scripts};
  for(const [i,locale] of settings.languages.entries()) {
    abort(signal);
    const prior=drafts[locale];
    if(prior) {
      for(const row of entries(prior,book,locale).values()) row.approved=isApproved(prior,row);
      recoverRows(prior,unmatched,locale,index);
    }
    const {pack,unavailable}=await sceneRows(index,locale,translateScene,prior,signal);
    const missing=new Set(unavailable);
    for(const [j,row] of pack.entries.entries()) {
      row.placement=index.placements.get(row.id);
      if(missing.has(row.id)) row.unavailable=true;
      else delete row.unavailable;
      rememberChecks(row,checks,book.source,locale,index.segments[j]);
      editable(pack,row);
    }
    drafts[locale]=pack;
    onProgress?.({phase:'drafts',locale,done:i+1,total:settings.languages.length});
  }
  abort(signal);
  return {work,...await evaluate(work,index,{signal})};
}

// No provider, transcription or layout code runs during a text-only review.
export async function reviewScenes(work,{signal}={}) {
  work=structuredClone(work);
  const settings=contentSettings(work.settings);
  const index=await currentSceneIndex(work.book,settings,signal);
  return evaluate({...work,settings},index,{signal});
}

async function currentSceneIndex(book,settings,signal) {
  const index=await indexScenes(book,signal);
  if(index.book.source!==settings.source || index.book.revision!==book.revision)
    throw new TypeError('Stale scenes. Reimport the original first');
  return index;
}

async function prepareLanguage(book,locale,previous,index,options) {
  const {source,documentId}=book;
  const {segments,placements,pairs}=index;
  const {signal,translate,translateScene,engine,domain,glossary}=options;
  const old=previous?entries(previous,book,locale):new Map();
  const hashes=await profiles(translateScene,index.scenes,source,locale,signal);
  const preferred=new Map();
  const terms=glossary[locale]??[];
  const locked=e=>e?.authored || e?.approved;
  if(terms.length) {
    for(const pair of new Set(pairs.values())) {
      if(pair.rows.some(r=>locked(old.get(r.id)))) continue;
      const phrase=glossaryDraft(pair.original,terms);
      const chunks=splitInscription(pair,phrase?.text);
      if(chunks) pair.rows.forEach((row,i)=>preferred.set(row.id,
        {text:chunks[i],adjustments:['glossary','inscription']}));
    }
    for(const {id,text} of segments) {
      if(locked(old.get(id)) || preferred.has(id)) continue;
      const name=glossaryDraft(text,terms);
      if(name) preferred.set(id,name);
    }
  }
  // Missing machine output can be retried. Never retry a completed or
  // hand-edited entry just because another language was added.
  if(previous) {
    previous={...previous,entries:[...old.values()].filter(e=>{
      if(e.authored) return true;
      if(translateScene && !e.approved && (e.sceneHash!==index.scenes.byId.get(e.id) ||
          e.providerHash!==hashes.get(e.id))) return false;
      if(e.adjustments?.includes('inscription') && e.placement!==placements.get(e.id)) return false;
      return validText(e.text) && !preferred.has(e.id);
    })};
  }
  const byContext=new Map(segments.map(s=>[s.adjacent,s]));
  const failed=new Set(),changes=new Map();
  // This pass only, never persisted in a book or a reader's publication.
  const methods=new Map();
  let unavailable=false;
  async function infer(text,from,to,context,adjacent) {
    abort(signal);
    const line=byContext.get(adjacent);
    methods.set(line.id,'missing');
    const hints={context,adjacent,domain,glossary:terms,ocr:true,
      ...(options.retrySentences===true?{retrySentences:true,signal}:{}),
      signWord:options.lookupSign?.(line,locale,terms),
      inscription:line.kind==='sign'};
    try {
      let result=preferred.get(line.id), method=result?'glossary':'library';
      // draft() decides which IDs have changed. Defer just those IDs to
      // the scene provider, retaining exact glossary matches.
      if(!result && translateScene) return '';
      if(!result && unavailable) {
        if(!translate) result=(engine?.exactLine??exactDraft)(text,from,to,hints);
        if(!result) {failed.add(line.id);return '';}
      } else if(!result && translate) {
        method='provider';
        result=await translate(text,from,to,context,adjacent,line.id);
      } else if(!result && engine) {
        result=engine.exactLine?.(text,from,to,hints);
        if(!result) {
          method=engine.isLocalModel===true?'model':'provider';
          result=await engine.draftLine(text,from,to,hints);
        }
      } else if(!result) result=exactDraft(text,from,to,hints);
      abort(signal);
      if(Array.isArray(result?.adjustments)) changes.set(line.id,[...result.adjustments]);
      const value=typeof result==='string'?result:typeof result?.text==='string'?result.text:'';
      if(validText(value)) {
        methods.set(line.id,sameText(value,text)?'original':method);
      }
      return value;
    } catch(error) {
      abort(signal,error);
      // Stop this provider for this language. The next explicit import can
      // resume the empty rows. Do not log a provider's private error text.
      unavailable=true;
      failed.add(line.id);
      return '';
    }
  }
  const pack=await draft({documentId,source,segments},locale,infer,previous);
  if(translateScene) await fillScenes(pack,index.scenes,methods,failed,options);
  const coverage={total:pack.entries.length,attempted:methods.size,authored:0,reused:0,
    library:0,glossary:0,model:0,provider:0,original:0,missing:0};
  for(const [i,entry] of pack.entries.entries()) {
    rememberChecks(entry,options.checks,source,locale,segments[i]);
    const method=methods.get(entry.id)??(entry.authored || entry.approved?'authored':'reused');
    coverage[method]++;
    const placement=placements.get(entry.id);
    if(entry.placement!==placement) entry.approved=false;
    entry.placement=placement;
    if(translateScene) entry.sceneHash=index.scenes.byId.get(entry.id);
    if(hashes.has(entry.id) && methods.has(entry.id)) entry.providerHash=hashes.get(entry.id);
    editable(pack,entry);
    if(failed.has(entry.id)) entry.unavailable=true;
    if(changes.has(entry.id)) entry.adjustments=changes.get(entry.id);
  }
  const translated=coverage.attempted-coverage.original-coverage.missing;
  coverage.fraction=coverage.attempted?translated/coverage.attempted:null;
  return {pack,coverage};
}

// Invoke on the author's import or when the developer changes the project
// languages. The returned work object can round-trip through private JSON.
export async function prepareChapter(input,config,options={}) {
  const settings=contentSettings(config);
  const checks=checksFor(options);
  const {previous,translate,translateScene,engine,signal,onProgress}=options;
  const {documentId,source,revision:media}=input;
  if(!nonempty(documentId) || !nonempty(media) || source!==settings.source ||
     (translate!==undefined && typeof translate!=='function') ||
     (translateScene!==undefined && typeof translateScene!=='function') ||
     (engine!==undefined && typeof engine?.draftLine!=='function') ||
     [translate,translateScene,engine].filter(Boolean).length>1)
    throw new TypeError('Invalid chapter or translation provider');
  if(previous && (!previous.book || !previous.drafts || options.packs))
    throw new TypeError('Provide previous chapter work or language packs, not both');
  const prior=previous?.book?.documentId===documentId && previous.book.source===source?previous:null;
  const drafts=structuredClone(prior?.drafts??options.packs??{});
  const unmatched=structuredClone(prior?.unmatched??{});
  if(options.packs) {
    for(const [locale,pack] of Object.entries(drafts)) {
      for(const entry of entries(pack,input,locale).values()) {
        // Older pack approvals cover wording, not its placement on this asset.
        delete entry.placement;
        delete entry.approval;
        entry.approved=false;
      }
    }
  }
  const book={documentId,source,revision:media,pages:await collect(input,prior?.book,options)};
  if(translateScene || options.sceneContext===true || prior?.book.sceneContext) book.sceneContext=true;
  const index=await indexBook(book,settings,signal);
  const glossary=structuredClone(options.glossary??prior?.glossary??{});
  const scripts=structuredClone(options.scripts??prior?.scripts);
  if(scripts!==undefined && (!scripts || typeof scripts!=='object' || Array.isArray(scripts) ||
      Object.values(scripts).some(value=>!['Latn','Cyrl'].includes(value))))
    throw new TypeError('Invalid review scripts');
  const domain=options.domain??prior?.domain;
  const lookupSign=signIndex(options.signWords,index.segments,settings);
  const coverage={};
  for(const [i,locale] of settings.languages.entries()) {
    abort(signal);
    // Keep removed or temporarily unreadable edits outside active packs.
    // Only a stable ID can bring one back, and it must be reviewed again.
    recoverRows(drafts[locale],unmatched,locale,index);
    const prepared=await prepareLanguage(book,locale,drafts[locale],index,{...options,domain,glossary,lookupSign,checks});
    drafts[locale]=prepared.pack;
    coverage[locale]=prepared.coverage;
    onProgress?.({phase:'drafts',locale,done:i+1,total:settings.languages.length});
  }
  const strict=options.strict===true || prior?.strict===true;
  const work={book,settings,drafts,glossary,domain,unmatched,strict};
  if(scripts) work.scripts=scripts;
  return {work,coverage,...await evaluate(work,index,options)};
}

// Recompute source revisions from the original. An approval alone cannot
// restore a stale or partial translation. An optional independent scan can
// reveal gaps on any page. It never replaces the source or calls a translator.
export async function reviewChapter(work,options={}) {
  // Opt-in survives saving, reopening and accidentally omitted callbacks.
  if(options.strict===true && !work.strict) work.strict=true;
  work=structuredClone(work);
  const settings=contentSettings(work.settings);
  const book={...work.book,pages:work.book.pages.map((p,i)=>sourcePage(p,i+1))};
  const index=await indexBook(book,settings,options.signal);
  const checks=options.scanPage || options.loadPage
    ? await collect({...book,pages:book.pages.length},null,options) : undefined;
  return evaluate({...work,book,settings},index,options,checks);
}

function pageReview({lines,candidates,blank,scanFailed},page,issues,check) {
  const uncovered=readingGaps(candidates,lines);
  const additional=check ? uncoveredLines([...check.lines,...check.candidates],[...lines,...candidates]) : [];
  if(scanFailed || check?.scanFailed)
    issues.push({page,reason:'scan-failed',blocking:true});
  else if(!blank && !lines.length && !candidates.length)
    issues.push({page,reason:'empty-page',blocking:true});
  for(const {index,...hint} of uncovered)
    issues.push({page,reason:'uncovered',candidate:index,box:candidates[index].box,hint,blocking:true});
  for(const {index,...hint} of readingGaps(additional,lines))
    issues.push({page,reason:'uncovered',additional:index,box:additional[index].box,hint,blocking:true});
  for(const hint of sourceMarkers(lines))
    issues.push({page,id:hint.id,reason:hint.reason,box:lines[hint.region].box,hint,blocking:false});
  if(check) {
    const readings=[...check.lines,...check.candidates];
    for(const hint of readingConflicts(readings,lines))
      issues.push({page,id:hint.id,reason:hint.reason,box:readings[hint.index].box,hint,blocking:false});
  }
  for(const [i,line] of lines.entries()) {
    // Flag mixed alphabets inside a word once per source, even if OCR
    // produced a confident result. Never silently transliterate a name.
    if(/\p{Script=Cyrillic}\p{Script=Latin}|\p{Script=Latin}\p{Script=Cyrillic}/u.test(line.text))
      issues.push({page,id:line.id,reason:'mixed-script',blocking:false});
    if(line.transcriptOnly) continue;
    for(let j=0;j<i;j++) {
      const peer=lines[j];
      if(!peer.transcriptOnly && letteringOverlap(line,peer,true)>.65)
        issues.push({page,id:line.id,other:peer.id,reason:'overlap',blocking:false});
    }
  }
  return {page,regions:lines.length,uncovered:uncovered.length+additional.length,additional,blank,checked:[]};
}

function placeholders(text) {
  // Printed captions historically take %% literally. Script packs and
  // model responses use the strict format-string rule instead.
  return parameterLayout(text,{ignoreLiteralPercent:true});
}

function languageReview(work,index,locale,issues) {
  const {book,drafts,domain}=work;
  const {manifest,segments,placements}=index;
  const {documentId,source}=book;
  const rows=entries(drafts[locale],book,locale);
  const glossary=work.glossary[locale]??[];
  const layout=manifest.segments?parameterLayout:placeholders;
  const pack={format,documentId,source,locale,entries:[]};
  for(const entry of work.unmatched?.[locale]??[])
    issues.push({id:entry.id,locale,reason:'unmatched',blocking:false});
  let approved=0;
  for(const [i,line] of segments.entries()) {
    const {id,page,text:original,tiles}=line;
    const region=(manifest.regions??manifest.segments)[i],entry=rows.get(id);
    const current=entry?.revision===region.revision && entry.placement===placements.get(id);
    const text=current?entry.text:'';
    const issue=(reason,blocking=true)=>issues.push({page,id,locale,reason,blocking});
    if(entry && !current) issue('stale');
    if(entry?.unavailable && !text) issue('unavailable');
    if(!entry?.approved && !entry?.authored && entry?.adjustments?.includes('dictionary'))
      issue('dictionary',false);
    const terms=domain==='games' && source==='ru' && locale==='en'
      ? [...glossary,...gameTerms(original,glossary,text)] : glossary;
    // The Web recognizer returns confidence on a 0 to 100 scale.
    const flags=reviewText({original,translation:text,source,locale,glossary:[...terms,...(entry?.terms??[])],
      script:work.scripts?.[locale],
      automatic:!entry?.authored,confidence:line.confidence===undefined?undefined:line.confidence/100});
    flags.push(...voiceWarnings(entry?.avoid,text,locale));
    flags.push(...reviewMeaning({original,translation:text,source,locale}));
    for(const flag of flags)
      issues.push({page,id,locale,...flag,blocking:['missing-source','missing-translation'].includes(flag.reason)});
    if(!validText(text)) {
      if(nonempty(text)) issue(invalidContent(text)?'invalid-text':'length');
      continue;
    }
    if(tiles && !splitTileText(text,tiles.length)) issue('overflow');
    if(layout(original)!==layout(text)) issue('placeholders');
    const accepted=isApproved(drafts[locale],entry);
    if(accepted) approved++;
    else issue('unapproved');
    pack.entries.push({id,revision:region.revision,text,approved:accepted,authored:entry.authored===true});
  }
  for(const pair of new Set(index.pairs.values())) {
    const terms=glossary.filter(t=>t.term.trim().toLowerCase()===pair.original.toLowerCase());
    if(!terms.length) continue;
    const {page,id}=pair.rows[0];
    const translation=pair.rows.map(s=>rows.get(s.id)?.text).join(' ');
    for(const flag of reviewText({original:pair.original,translation,glossary:terms}))
      if(flag.reason==='term') issues.push({page,id,locale,...flag,blocking:false});
  }
  return {pack,counts:{total:segments.length,translated:pack.entries.length,approved}};
}

// Decode one original at a time and share its prepared regions between
// languages. No preview pixels, review notes or source text enter the pack.
async function inspect(manifest,candidates,pages,issues,{inspectPage,signal,onProgress}) {
  const locales=Object.keys(candidates);
  const preview=createPagePreview({...manifest,locales,load:locale=>candidates[locale]});
  try {
    for(const row of pages) {
      abort(signal);
      const {page}=row;
      const progress=()=>onProgress?.({phase:'layout',done:page,total:pages.length});
      if(!row.regions) {progress();continue;}
      const view=await inspectPage(page,signal);
      const {image,overlay,assetRevision,style,readerWidth}=view;
      try {
        abort(signal);
        if(assetRevision!==manifest.revision) {
          issues.push({page,reason:'stale-image',blocking:true});
          progress();
          continue;
        }
        if(!image || !overlay || image===overlay || !Number.isFinite(readerWidth) || readerWidth<=0)
          throw new TypeError('Expected a source image, separate overlay and reader width');
        for(const locale of locales) {
          abort(signal);
          const selected=await preview.select(locale);
          if(selected.status!=='draft') throw new TypeError('Invalid preview pack');
          // Never partially erase a page if a single line is missing.
          if(!preview.lines(page).length) continue;
          const review={...view.review,scale:readerWidth/(image.naturalWidth??image.width)};
          const result=await preview.renderAsync({page,image,overlay,assetRevision,style,signal,review});
          abort(signal);
          if(result.status!=='draft' && result.status!=='review') {
            issues.push({page,locale,reason:'image-unavailable',blocking:true});
            continue;
          }
          row.checked.push(locale);
          for(const line of result.lines) {
            const where={page,locale,id:line.id};
            if(line.reason) issues.push({...where,reason:line.reason,blocking:true});
            for(const warning of line.warnings||[]) issues.push({...where,...warning,blocking:false});
          }
        }
      } finally {
        preview.invalidate(image);
        if(overlay && overlay!==image) overlay.width=0;
        await view.release?.();
      }
      progress();
    }
  } finally {preview.close();}
}

async function evaluate(work,index,options,checks) {
  abort(options.signal);
  const {book,settings}=work;
  const manifest=structuredClone(index.manifest);
  const issues=[],languages={},bundles={};
  const pages=book.pages?.map((p,i)=>pageReview(p,i+1,issues,checks?.[i]));
  const candidates={};
  for(const locale of settings.languages) {
    const {pack,counts}=languageReview(work,index,locale,issues);
    languages[locale]=counts;
    candidates[locale]={revision:book.revision,pack};
  }
  if(options.inspectPage) await inspect(manifest,candidates,pages,issues,options);
  abort(options.signal);
  const coverage=!!checks && checks.length===pages.length && checks.every((p,i)=>
    !p.scanFailed && (p.lines.length || p.candidates.length || (p.blank && pages[i].blank)));
  if(work.strict && !coverage) issues.push({reason:'coverage-required',blocking:true});
  for(const locale of settings.languages) {
    const layout=!!options.inspectPage && pages.every(p=>!p.regions || p.checked.includes(locale));
    if(pages) languages[locale].layout=layout;
    if(work.strict && !layout) issues.push({locale,reason:'layout-required',blocking:true});
    const ready=languages[locale].total>0 && !issues.some(i=>i.blocking && (!i.locale || i.locale===locale));
    languages[locale].ready=ready;
    if(ready) {
      manifest.locales.push(locale);
      bundles[locale]=candidates[locale];
    }
  }
  const summary={blockers:{},warnings:{}};
  for(const {blocking,reason} of issues) {
    const counts=blocking?summary.blockers:summary.warnings;
    counts[reason]=(counts[reason]??0)+1;
  }
  // The host persists work privately and may deliver the publication alone.
  if(!pages) return {review:{languages,issues,summary},publication:{manifest,bundles}};
  const layout=Object.values(languages).every(language=>language.layout);
  return {review:{pages,languages,issues,summary,checks:{strict:work.strict===true,coverage,layout}},
    publication:{manifest,bundles}};
}

// Outline the source positions only. The host can pass the returned marks
// to nearestLettering(), including an individual face on a tiled word.
export function drawReview(work,review,{image,assetRevision,overlay,page,locale}) {
  if(!overlay || !image || image===overlay) throw new TypeError('Use a separate review canvas');
  overlay.width=0;
  const width=image.naturalWidth??image.width,height=image.naturalHeight??image.height;
  const source=work.book.pages[page-1],report=review.pages[page-1];
  if(assetRevision!==work.book.revision || !work.settings.languages.includes(locale) ||
     !Number.isSafeInteger(page) || !source || report?.page!==page ||
     !Number.isSafeInteger(width) || !Number.isSafeInteger(height) ||
     width<1 || height<1 || width*height>16*1024*1024)
    throw new TypeError('Unexpected page or language');
  const flags=review.issues.filter(i=>i.page===page && (!i.locale || i.locale===locale));
  const marks=[];
  function add(row,details,surface=row.surface) {
    const box=row.box;
    if(!validBox(box)) return;
    marks.push({...details,box,surface:validSurface(surface,box)?surface:undefined});
  }
  for(const row of source.lines) {
    const id=row.id;
    const issues=flags.filter(i=>i.id===id || i.other===id);
    const state=issues.some(i=>i.blocking && i.reason!=='unapproved')?'blocked':
      issues.some(i=>!i.blocking)?'warning':issues.length?'draft':'ready';
    if(row.tiles) row.tiles.forEach((face,tile)=>add(row,{id,tile,state,issues},face));
    else add(row,{id,state,issues});
  }
  for(const item of flags) if(item.reason==='uncovered') {
    const {candidate,additional}=item;
    const row=candidate===undefined?report.additional[additional]:source.candidates[candidate];
    add(row,{candidate,additional,state:'uncovered',issues:[item]});
  }
  overlay.height=height;
  overlay.width=width;
  const ctx=overlay.getContext('2d');
  const colors={ready:'#0d926a',draft:'#2771c9',warning:'#ce7700',blocked:'#b42433',uncovered:'#c32273'};
  for(const {box:[x,y,w,h],surface,state} of marks) {
    const unit=Math.max(.8,Math.min(width/920,h*height/240000,w*width/240000));
    ctx.beginPath();
    if(surface) {
      surface.quad.forEach(([u,v],i)=>{
        if(i) ctx.lineTo(u*width/10000,v*height/10000);
        else ctx.moveTo(u*width/10000,v*height/10000);
      });
      ctx.closePath();
    } else ctx.rect(x*width/10000,y*height/10000,w*width/10000,h*height/10000);
    ctx.setLineDash(state==='uncovered'?[6*unit,3*unit]:[]);
    ctx.lineWidth=unit*2.8;
    ctx.strokeStyle='rgba(255,255,255,.85)';
    ctx.stroke();
    ctx.lineWidth=unit*1.6;
    ctx.strokeStyle=colors[state];
    ctx.stroke();
  }
  return marks;
}
