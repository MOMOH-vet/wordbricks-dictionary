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

export async function recognize(canvas, language) {
  const {default:Tesseract} = await import('./engine/tesseract.esm.min.js');
  const worker = await Tesseract.createWorker({ru:'rus',en:'eng',fr:'fra'}[language], 1, {
    workerPath:file('worker.min.js'), workerBlobURL:false,
    corePath:file('tesseract-core-lstm.wasm.js'), langPath:file('').slice(0,-1),
  });
  try {
    await worker.setParameters({tessedit_pageseg_mode:'11'});
    const {data} = await worker.recognize(canvas, {}, {blocks:true});
    const lines = [];
    for (const block of data.blocks || []) {
      for (const p of block.paragraphs) {
        const text = p.text.trim().replace(/\s+/g,' ');
        if (!likelyDialogue(text,p.confidence,language)) continue;
        const {x0,y0,x1,y1} = p.bbox;
        const x = Math.max(0,x0-4), y = Math.max(0,y0-4);
        const a = Math.min(canvas.width,x1+4), b = Math.min(canvas.height,y1+4);
        lines.push({text,box:[x,y,a-x,b-y].map((v,i)=>Math.floor(10000*v/(i%2?canvas.height:canvas.width)))});
      }
    }
    return lines;
  } finally {
    await worker.terminate();
  }
}

export function translator(catalog={}) {
  let model;
  const engine = localTranslator({
    lookup:(text,from,to,context)=>from==='ru' && !context ? catalog[to]?.[text] : undefined,
    async fallback(text,from,to) {
      if (!model) {
        const {BatchTranslator} = await import('./engine/translator.js');
        model = new BatchTranslator({registryUrl:file('models.json'),workers:1,downloadTimeout:90000});
      }
      const result = await model.translate({text,from,to,html:false});
      return result.target.text;
    },
  });
  return {translate:engine.translate,close(){engine.close();return model?.delete();}};
}
