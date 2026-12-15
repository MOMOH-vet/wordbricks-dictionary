"use strict";
const pages = JSON.parse(document.getElementById("tasks").textContent);
const bank = pages.b000[0];
const exact = (o, keys) => !!o && typeof o === "object" && !Array.isArray(o) &&
  keys.length === Object.keys(o).length && keys.every(k => Object.hasOwn(o, k));
const check = ok => { if (!ok) throw Error("Invalid response"); };
const stable = x => JSON.stringify(x, (_, v) => v && typeof v === "object" && !Array.isArray(v)
  ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
async function digest(value) {
  const bytes = new TextEncoder().encode(stable(value));
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    b => b.toString(16).padStart(2, "0")).join("");
}
function monday(now) {
  const day = 86400000;
  return new Date((Math.floor((now + 5 * 3600000 + 3 * day) / (7 * day)) * 7 - 3) * day)
    .toISOString().slice(0, 10);
}

async function request(url, message, signal) {
  const controller = new AbortController();
  const stop = () => controller.abort();
  signal.throwIfAborted();
  signal.addEventListener("abort", stop, {once:true});
  const timeout = setTimeout(stop, 25000);
  try {
    const options = {credentials:"omit", cache:"no-store", redirect:"error", mode:"cors",
      referrerPolicy:"no-referrer", signal:controller.signal};
    if (message) Object.assign(options, {method:"POST", headers:{"Content-Type":"application/json"}, body:message});
    const r = await fetch(url, options);
    if ([502,503,504].includes(r.status)) throw new TypeError("Region unavailable");
    check(r.ok && r.body && /^application\/json\b/i.test(r.headers.get("Content-Type") || ""));
    const reader = r.body.getReader();
    const decoder = new TextDecoder("utf-8", {fatal:true});
    let total = 0, raw = "";
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      total += value.length;
      check(total <= (message ? 8192 : 262144));
      raw += decoder.decode(value, {stream:true});
    }
    return JSON.parse(raw + decoder.decode());
  } finally {
    stop();
    clearTimeout(timeout);
    signal.removeEventListener("abort", stop);
  }
}

async function cloud(id, message, signal) {
  const device = await digest([id, message.week, "wordbricks-queue-v1"]);
  const body = JSON.stringify({data:{action:"contributeV1", device, stamp:Date.now(), message}});
  for (const region of ["us-central1","europe-west1"]) {
    try {
      const result = await request("https://" + region + "-wordbricks-87497.cloudfunctions.net/dictionaryDiscussion", body, signal);
      check(exact(result, ["result"]));
      return result.result;
    } catch (e) {
      if (signal.aborted || region !== "us-central1" || !(e instanceof TypeError || e.name === "AbortError")) throw e;
    }
  }
}

function proposals(rows, source) {
  check(source.success === 1 && source.entities && Object.keys(source.entities).length <= rows.length);
  const term = s => typeof s === "string" && [...s].length <= 64 && s.trim() === s && /^\p{L}[\p{L}'’ʻʼ -]*$/u.test(s);
  const key = s => s.toLowerCase().normalize("NFC").trim().replace(/[‘’ʻʼ]/g, "'");
  return rows.map(([en,ru,lang]) => {
    const hits = [];
    for (const [qid,entry] of Object.entries(source.entities)) {
      if (!/^Q[1-9][0-9]{0,11}$/.test(qid) || entry?.id !== qid) continue;
      const label = k => {
        const item = entry.labels?.[k];
        return item?.language === k && term(item.value) ? item.value : "";
      };
      const revision = entry.lastrevid, value = label(lang);
      if (key(label("en")) === key(en) && (!ru || key(label("ru")) === key(ru)) &&
          value && Number.isSafeInteger(revision) && revision > 0 && revision < 1e14)
        hits.push({qid,revision,value});
    }
    return hits.length === 1 ? hits[0] : null;
  });
}

async function collect(rows, signal) {
  check(rows.length > 0 && rows.length <= 4 && rows.every(([en,,lang]) =>
    /^[a-z]{3,28}$/.test(en) && ["de","fr","ru"].includes(lang)));
  const titles = [...new Set(rows.map(([en]) => en[0].toUpperCase() + en.slice(1)))].sort().join("|");
  const languages = [...new Set(["en","ru",...rows.map(row => row[2])])].join("|");
  const args = new URLSearchParams({action:"wbgetentities", sites:"enwiki", titles,
    props:"labels|info", languages, format:"json", origin:"*"});
  return proposals(rows, await request("https://www.wikidata.org/w/api.php?" + args, null, signal));
}

const idle = reply => exact(reply, ["idle"]) && reply.idle === true;
async function cycle(id, signal, status) {
  const week = monday(Date.now());
  const send = message => cloud(id, message, signal);
  status("Запрашиваем задание…");
  const route = await send({op:"route", week, plan:bank, review:false, skip:""});
  if (idle(route)) return null;
  const page = route?.page;
  check(exact(route, ["page"]) && typeof page === "string" && Object.hasOwn(pages,page) &&
    (page.startsWith("b") || page <= week));
  const [plan,stream,packets] = pages[page];
  const offer = await send({op:"claim", week:page, plan, stream, turbo:false});
  if (idle(offer)) return null;
  check(exact(offer, ["packet","assignment","lease"]));
  const {packet,assignment,lease} = offer;
  check(typeof packet === "string" && Object.hasOwn(packets,packet) && assignment === packets[packet][0] &&
    typeof lease === "string" && /^[a-f0-9]{32}$/.test(lease));
  status("Сверяем слова с Wikidata…");
  const jobs = packets[packet][1];
  const rows = page.startsWith("b") ? jobs.map(word => [word,"","ru"]) : jobs;
  const items = await collect(rows,signal);
  const report = {op:"send",week:page,plan,packet,lease,report:{assignment,items}};
  const reply = await send(report);
  check(exact(reply, ["receipt"]) && reply.receipt === await digest(report));
  return items.length;
}

function main() {
  const element = name => document.getElementById(name);
  const start = element("start"), test = element("test");
  let session, timer, requested = false, count = 0;
  const show = message => { element("status").textContent = message; };
  function stop() {
    requested = false;
    clearTimeout(timer);
    session?.abort();
    session = null;
    start.textContent = "Начать";
    test.disabled = false;
    show("Помощь выключена");
  }
  async function tick(id, signal) {
    let result;
    try {
      const amount = await cycle(id,signal,t => { if (!signal.aborted) show(t); });
      if (signal.aborted) return;
      if (amount) count += amount;
      element("count").textContent = String(count);
      result = amount ? "Сервер подтвердил приём" : "Свободных заданий пока нет";
    } catch { result = "Нет подтверждения"; }
    if (!signal.aborted) {
      show(result + " · повтор через 15 минут");
      timer = setTimeout(() => tick(id,signal),900000);
    }
  }
  if (!isSecureContext || !crypto.subtle || window.parent === window || window.top !== window.parent) {
    show("Откройте исходный файл в современном браузере");
    return;
  }
  start.disabled = test.disabled = false;
  window.addEventListener("message", e => {
    if (e.source !== window.parent || !requested || !exact(e.data,["id"])) return;
    requested = false;
    clearTimeout(timer);
    if (typeof e.data.id !== "string" || !/^[0-9a-f]{64}$/.test(e.data.id)) {
      stop();
      show("Хранилище браузера недоступно");
      return;
    }
    tick(e.data.id, session.signal);
  });
  start.onclick = event => {
    if (!event.isTrusted) return;
    if (session) return stop();
    session = new AbortController();
    requested = true;
    start.textContent = "Остановить";
    test.disabled = true;
    timer = setTimeout(() => { stop(); show("Хранилище браузера недоступно"); },5000);
    window.parent.postMessage("start:wordbricks", "*");
  };
  test.onclick = async event => {
    if (!event.isTrusted || session) return;
    session = new AbortController();
    const signal = session.signal;
    test.disabled = true;
    start.textContent = "Остановить";
    show("Проверяем связь без получения заданий…");
    let text;
    try {
      const reply = await cloud(crypto.randomUUID(), {op:"capabilities",week:"b000",plan:bank,stream:pages.b000[1]},signal);
      check(reply.schema === 3 && reply.bank === bank);
      await collect([["boat","лодка","de"]],signal);
      text = "Очередь и Wikidata доступны";
    } catch { text = "Нет связи с очередью или Wikidata"; }
    if (!signal.aborted) { stop(); show(text); }
  };
  window.addEventListener("pagehide",stop);
}
main();
