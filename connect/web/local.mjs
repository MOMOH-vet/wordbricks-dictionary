import {expressions, hints} from './expressions.mjs';

// Exact whole lines only. A named sense must match the caller's context.
export function expression(text, from, to, context='') {
  if ([from,to,context].some(v=>typeof v!=='string'||v.includes('|'))) return;
  const key=[from,to,context,text.normalize('NFC').trim().replace(/\s+/gu,' ').toLowerCase()].join('|');
  return expressions[key];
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
