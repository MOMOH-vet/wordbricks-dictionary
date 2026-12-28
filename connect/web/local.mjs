import {expressionValue, hints, quantityKeys, quantityForms, quantityWords, numberWords, cardinalRules, punctuation, quantityMarks} from './expressions.mjs';

// Match a complete game objective. In particular, "keys" here means keys to
// unlock something. The speaker's name and contacts never occupy this slot.
export function quantity(term,from,to) {
  if(term.includes('#') || term.includes('|')) return;
  const pos=term.length?quantityMarks.indexOf(term.at(-1)):-1;
  const suffix=pos<0?'':term.at(-1);
  const base=term.slice(0,term.length-suffix.length);
  const token=base.match(/[0-9]+/u) ?? (Object.hasOwn(numberWords,from) && [...base.matchAll(/\p{L}+/gu)].find(m=>Object.hasOwn(quantityWords,m[0])));
  if(!token) return;
  const digits=quantityWords[token[0]]??token[0];
  if(!/^(0|[1-9][0-9]{0,8})$/u.test(digits)) return;
  const id=quantityKeys[from+'|'+base.replace(token[0],'#')];
  if(!id) return;
  const forms=quantityForms[id+'|'+to]?.split('|');
  if(!forms) return;
  const n=Number(digits), last=n%10, teens=n%100>=11 && n%100<=14;
  const index=cardinalRules[to]==='oneFewMany' ? (teens?2:last===1?0:last>=2 && last<=4?1:2)
    : n===1 || (cardinalRules[to]==='zeroOne' && n===0)?0:1;
  const end=pos<0?'':punctuation[to][pos%4];
  return (forms[index]??forms[0]).replace('#',digits)+end;
}

// Case-insensitive lookups must keep the host's exact variable spelling.
// Restore slots by name, including languages with a different slot order.
export function templateValue(input,value) {
  if(!value?.includes('{')) return value;
  const pattern=/\{[a-zA-Z0-9_]+\}/gu;
  const slots=new Map((input.match(pattern)??[]).map(s=>[s.toLowerCase(),s]));
  if(value.match(pattern)?.every(s=>slots.has(s))) return value.replace(pattern,s=>slots.get(s));
}

// Exact whole lines only. A named sense must match the caller's context.
export function expression(text, from, to, context='') {
  if ([from,to,context].some(v=>typeof v!=='string'||v.includes('|'))) return;
  const term=text.normalize('NFC').trim().replace(/\s+/gu,' ').toLowerCase();
  return templateValue(text,expressionValue(from,to,context,term))??(context===''?quantity(term,from,to):undefined);
}

// Only adjacent lines in the same scene, in host-supplied reading order.
// A tie is not a translation. Keep explicit author context authoritative.
export function dialogueSense(text, from, {before='', after=''}={}) {
  const word = text.trim().toLowerCase();
  if (from === 'ja') {
    if (!/^[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+$/u.test(word)) return '';
    const senses=new Set();
    for(const [key,meaning] of Object.entries(hints)) {
      const [term,cue]=key.split('|');
      if(term===word && (before.includes(cue) || after.includes(cue))) senses.add(meaning);
    }
    return senses.size===1 ? senses.values().next().value : '';
  }
  if (from !== 'ru') return '';
  if (!/^[а-яё]+$/u.test(word)) return '';
  const matches = new Set();
  for (const line of [before, after]) {
    const tokens = line.toLowerCase().match(/[а-яё]+/gu) || [];
    for (let i=0; i<tokens.length; i++) {
      for (const cue of [tokens[i], tokens.slice(i,i+2).join(' ')]) {
        const hint = hints[word+'|'+cue];
        if (hint) matches.add(hint);
      }
    }
  }
  return matches.size===1 ? matches.values().next().value : '';
}

export function dialogueSegments(segments, source) {
  return segments.map((s,i) => {
    const neighbour = item => item && item.scene===s.scene ? item.text : '';
    const adjacent = {before:neighbour(segments[i-1]),after:neighbour(segments[i+1])};
    const context = s.context || dialogueSense(s.text,source,adjacent);
    return {...s, context, adjacent};
  });
}

// All providers run on the user's device. The host supplies any optional models.
export function localTranslator({lookup, fallback, platform = globalThis.Translator} = {}) {
  const active = new Map();
  async function open(from, to) {
    const pair = {sourceLanguage:from, targetLanguage:to};
    if (platform && await platform.availability(pair) !== 'unavailable')
      return platform.create(pair);
    return null;
  }
  // Keep the provider local to this call. A different language pair may
  // simultaneously be using a different model.
  async function infer(text, from, to, context='', adjacent) {
    if (from === to || !text.trim()) return {text,provider:'source'};
    const sense = context || dialogueSense(text, from, adjacent);
    const exact = lookup?.(text, from, to, context, adjacent) ?? expression(text,from,to,sense);
    if (exact != null) return {text:await exact,provider:'lookup'};
    const key = from + ':' + to;
    try {
      if (!active.has(key)) active.set(key, open(from,to));
      const engine = await active.get(key);
      if (engine) {
        const retry=value=>engine.translate(value);
        return {text:await retry(text),provider:'device',retry};
      }
    } catch (error) {
      if (error.name === 'AbortError') throw error;
    }
    if (!fallback) throw new Error('Local model unavailable');
    const retry=value=>fallback(value,from,to,sense,adjacent);
    return {text:await retry(text),provider:'fallback',retry};
  }
  return {
    infer,
    async translate(text, from, to, context='', adjacent) {
      return (await infer(text,from,to,context,adjacent)).text;
    },
    close() {
      for (const task of active.values()) task.then(engine => engine?.destroy(), () => {});
      active.clear();
    }
  };
}
