// Exercise the exact inline script against synthetic responses. No browser account or live lease.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {webcrypto, createHash} from "node:crypto";
import vm from "node:vm";
import {spawnSync} from "node:child_process";

const source = name => readFileSync("web/volunteer."+name,"utf8");
const catalog = spawnSync(process.env.WB_PYTHON || "python3", ["-c",
  "from tools.volunteer import tasks,encode;print(encode(tasks()).decode())"], {maxBuffer:10*1024*1024});
assert.equal(catalog.status,0,catalog.stderr.toString());
const pages = JSON.parse(catalog.stdout);
const requests = [];
const json = body => Response.json(body);
const stable = x => JSON.stringify(x, (_,v) => !v || typeof v !== "object" || Array.isArray(v)
  ? v : Object.fromEntries(Object.keys(v).sort().map(k => [k,v[k]])));
let page = "b000", bad = "", cursor;
const label = (language,value) => ({language,value});
const entity = {id:"Q1",lastrevid:888,labels:{en:label("en","Boat"),ru:label("ru","лодка"),de:label("de","Boot")}};
const network = async (url,options) => {
  assert.equal(options.credentials,"omit");
  assert.equal(options.referrerPolicy,"no-referrer");
  assert.equal(options.redirect,"error");
  if (url.startsWith("https://www.wikidata.org/w/api.php?")) {
    requests.push("wikidata");
    assert.ok(!options.body);
    if (bad === "oversize") return json({data:"x".repeat(300000)});
    return json({success:1,entities:{}});
  }
  assert.equal(url,"https://us-central1-wordbricks-87497.cloudfunctions.net/dictionaryDiscussion");
  const {data} = JSON.parse(options.body);
  assert.deepEqual(Object.keys(data).sort(),["action","device","message","stamp"]);
  assert.match(data.device,/^[0-9a-f]{64}$/);
  assert.equal(data.action,"contributeV1");
  const m = data.message;
  requests.push(m.op);
  if (m.op === "route") {
    assert.equal(m.review,false);
    if (bad === "extra") return json({result:{page,unexpected:true}});
    if (bad === "idle") return json({result:{idle:true}});
    return json({result:{page:bad === "invalid" ? "../bad" : page}});
  }
  const [plan,stream,packets] = pages[page];
  assert.equal(m.plan,plan);
  if (m.op === "claim") {
    assert.equal(m.turbo,false);
    assert.equal(m.stream,stream);
    cursor = Object.keys(packets)[0];
    return json({result:{packet:cursor,assignment:bad==="assignment" ? "0".repeat(64) : packets[cursor][0],lease:"f".repeat(32)}});
  }
  assert.equal(m.op,"send");
  assert.equal(m.packet,cursor);
  assert.equal(m.report.assignment,packets[cursor][0]);
  assert.deepEqual(m.report.items,packets[cursor][1].map(() => null));
  return json({result:{receipt: bad==="receipt" ? "no" : createHash("sha256").update(stable(m)).digest("hex")}});
};
const context = vm.createContext({crypto:webcrypto,TextEncoder,TextDecoder,AbortController,URLSearchParams,
  setTimeout,clearTimeout,fetch:network,document:{getElementById:()=>({textContent:catalog.stdout.toString()})}});
const api = vm.runInContext(source("js").replace(/main\(\);\s*$/, "({cycle,proposals,monday})"),context);
assert.deepEqual(requests,[]);
const rows = [["boat","лодка","de"]];
assert.equal(api.proposals(rows,{success:1,entities:{Q1:entity}})[0].value,"Boot");
assert.equal(api.proposals([["boat","замок","de"]],{success:1,entities:{Q1:entity}})[0],null);
assert.equal(api.proposals([...rows,...rows],{success:1,entities:{Q1:entity,Q2:{...entity,id:"Q2"}}})[0],null);
assert.equal(api.monday(Date.parse("2026-12-13T19:00:00Z")), "2026-12-14");
const cycle = (signal=new AbortController().signal) => api.cycle("test",signal,()=>{});
for (page of ["b000","b399",Object.keys(pages).sort()[0]]) {
  requests.length=0;
  assert.ok(await cycle() > 0);
  assert.deepEqual(requests,["route","claim","wikidata","send"]);
}
for (bad of ["invalid","extra","assignment","oversize","receipt"]) {
  requests.length = 0;
  await assert.rejects(cycle());
  assert.equal(requests.includes("send"),bad==="receipt");
}
bad="idle";
assert.equal(await cycle(),null);
requests.length=0;
await assert.rejects(cycle(AbortSignal.abort()));
assert.deepEqual(requests,[]);
console.log("PASS browser contributor",Object.keys(pages).length,"catalog pages");
