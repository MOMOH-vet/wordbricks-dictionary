import {localTranslator} from './local.mjs';

const file = name => new URL('./engine/'+name, import.meta.url).href;

// Sparse OCR often reads cross-hatching as isolated punctuation or letters.
// Keep short interjections only with strong evidence. Drawn regions can always
// be entered by hand, including lettering and sound effects in another script.
export function likelyDialogue(text, confidence, language) {
  const letters = text.match(language==='ru' ? /[а-яё]/giu : /\p{Script=Latin}/gu) || [];
  const symbols = text.replace(/\s/g,'').length;
  if (!Number.isFinite(confidence) || letters.length<2 || letters.length*2<symbols) return false;
  if (letters.length<=3) return confidence>=78;
  return confidence>=45;
}

async function createReader(language) {
  const {default:Tesseract} = await import('./engine/tesseract.esm.min.js');
  const worker = await Tesseract.createWorker({ru:'rus',en:'eng',fr:'fra'}[language], 1, {
    workerPath:file('worker.min.js'), workerBlobURL:false,
    corePath:file('tesseract-core-lstm.wasm.js'), langPath:file('').slice(0,-1),
  });
  try {
    await worker.setParameters({tessedit_pageseg_mode:'11'});
    return worker;
  } catch(error) {
    await worker.terminate();
    throw error;
  }
}

// Each lane is owned by one sequential caller for one source language.
// Workers are created lazily, including when the whole document is cached.
export function recognizer(language, create=createReader) {
  let worker, busy=false, closed=false;
  return {
    async read(canvas) {
      if (closed || busy) throw new Error('Inactive or busy recognizer');
      busy=true;
      try {
        worker ??= await create(language);
        return await scan(worker,canvas,language);
      } finally {busy=false;}
    },
    async close() {
      if (busy) throw new Error('Wait for the current page before closing');
      if (!closed) {
        closed=true;
        await worker?.terminate();
      }
    },
  };
}

export async function recognize(canvas, language) {
  const reader=recognizer(language);
  try {return await reader.read(canvas);}
  finally {await reader.close();}
}

async function scan(worker,canvas,language) {
  const {data} = await worker.recognize(canvas, {}, {blocks:true});
  const lines = [];
  for (const block of data.blocks || []) {
    for (const p of block.paragraphs) {
      const text = p.text.trim().replace(/\s+/g,' ');
      if (!likelyDialogue(text,p.confidence,language)) continue;
      const {x0,y0,x1,y1} = p.bbox;
      const x = Math.max(0,x0-4), y = Math.max(0,y0-4);
      const a = Math.min(canvas.width,x1+4), b = Math.min(canvas.height,y1+4);
      lines.push({text,confidence:p.confidence,box:[x,y,a-x,b-y].map((v,i)=>Math.floor(10000*v/(i%2?canvas.height:canvas.width)))});
    }
  }
  return lines;
}

// Only public, checksum-pinned model weights belong here. No page or user data.
export async function modelBytes(url, checksum, download) {
  if (!/^[a-f0-9]{64}$/.test(checksum) || !globalThis.crypto?.subtle) return download();
  let cache;
  try {cache=await globalThis.caches?.open('wordbricks-models-v1');} catch { /* private mode */ }
  const valid=async bytes=>{
    const hash=await crypto.subtle.digest('SHA-256',bytes);
    return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')===checksum;
  };
  try {
    const stored=await cache?.match(url);
    if(stored) {
      const bytes=await stored.arrayBuffer();
      if(await valid(bytes)) return bytes;
      await cache.delete(url);
    }
  } catch { /* storage is optional */ }
  const bytes=await download();
  if(!await valid(bytes)) throw new Error('Model checksum mismatch');
  try {await cache?.put(url,new Response(bytes));} catch { /* quota */ }
  return bytes;
}

export function translator(catalog={}) {
  let model;
  const engine = localTranslator({
    lookup:(text,from,to,context)=>from==='ru' && !context && Object.hasOwn(catalog[to] || {},text) ? catalog[to][text] : undefined,
    async fallback(text,from,to) {
      if (!model) {
        const {BatchTranslator,TranslatorBacking} = await import('./engine/translator.js');
        class CachedModels extends TranslatorBacking {
          fetch(url,checksum,options) {
            return modelBytes(url,checksum,()=>super.fetch(url,checksum,options));
          }
        }
        const options={registryUrl:file('models.json'),workers:1,downloadTimeout:90000};
        model ??= new BatchTranslator(options,new CachedModels(options));
      }
      const result = await model.translate({text,from,to,html:false});
      return result.target.text;
    },
  });
  return {translate:engine.translate,close(){engine.close();return model?.delete();}};
}
