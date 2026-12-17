import {expressions} from './expressions.mjs';

// Exact whole lines only. A named sense must match the caller's context.
export function expression(text, from, to, context='') {
  if ([from,to,context].some(v=>typeof v!=='string'||v.includes('|'))) return;
  const key=[from,to,context,text.normalize('NFC').trim().replace(/\s+/gu,' ').toLowerCase()].join('|');
  return expressions[key];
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
  return {
    async translate(text, from, to, context) {
      if (from === to || !text.trim()) return text;
      const exact = lookup?.(text, from, to, context) ?? expression(text,from,to,context);
      if (exact != null) return exact;
      const key = from + ':' + to;
      try {
        if (!active.has(key)) active.set(key, open(from,to));
        const engine = await active.get(key);
        if (engine) return await engine.translate(text);
      } catch (error) {
        if (error.name === 'AbortError') throw error;
      }
      if (!fallback) throw new Error('Local model unavailable');
      return fallback(text, from, to, context);
    },
    close() {
      for (const task of active.values()) task.then(engine => engine?.destroy(), () => {});
      active.clear();
    }
  };
}
