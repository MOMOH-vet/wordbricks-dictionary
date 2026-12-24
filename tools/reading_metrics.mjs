// Offline evaluation only. Bound input and avoid copying raw text to reports.
// Match by geometry before looking at the spelling. Two equal utterances
// must not be allowed to cover for each other, or one detection to count twice.
import {validBox} from '../connect/web/reader.mjs';

function iou([x,y,w,h],[u,v,a,b]) {
  const area=Math.max(0,Math.min(x+w,u+a)-Math.max(x,u))*
    Math.max(0,Math.min(y+h,v+b)-Math.max(y,v));
  return area/(w*h+a*b-area);
}

function characters(row) {
  if(!validBox(row?.box) || typeof row.text!=='string' || row.text.length>1200 || !row.text.trim())
    throw new TypeError('Expected a reading with a normalised box and nonempty text');
  return [...row.text.normalize('NFC').trim().replace(/\s+/gu,' ')];
}

function distance(a,b) {
  if(a.length===b.length && a.every((c,i)=>b[i]===c)) return 0;
  const values=Array.from({length:b.length+1},(_,i)=>i);
  for(let i=1;i<=a.length;i++) {
    let previous=values[0];
    values[0]=i;
    for(let j=1;j<=b.length;j++) {
      const prior=values[j];
      values[j]=Math.min(values[j-1]+1,prior+1,previous+(a[i-1]===b[j-1]?0:1));
      previous=prior;
    }
  }
  return values[b.length];
}

// Single page in reading order. Find a maximum-cardinality one-to-one
// assignment with an IoU threshold. Prefer larger overlaps locally. Leave
// duplicate proposals in the denominator. No implicit credit for blank pages.
export function measureReadings(reference,proposed,{threshold=.5}={}) {
  if(!Array.isArray(reference) || reference.length>512 || !Array.isArray(proposed) ||
     proposed.length>3000 || !(Number.isFinite(threshold) && threshold>0 && threshold<=1))
    throw new TypeError('Expected bounded page readings and an IoU threshold in (0,1]');
  const expected=Array.from(reference,characters),actual=Array.from(proposed,characters);
  const candidates=reference.map(row=>proposed.map((r,index)=>({index,iou:iou(row.box,r.box)}))
    .filter(edge=>edge.iou>=threshold).sort((a,b)=>b.iou-a.iou || a.index-b.index));
  const assigned=new Int32Array(actual.length).fill(-1);
  const selected=new Int32Array(expected.length).fill(-1);
  const seen=new Int32Array(actual.length).fill(-1);
  function match(i,pass) {
    for(const {index} of candidates[i]) {
      if(seen[index]===pass) continue;
      seen[index]=pass;
      if(assigned[index]!==-1 && !match(assigned[index],pass)) continue;
      selected[i]=index;
      assigned[index]=i;
      return true;
    }
    return false;
  }
  // A later row with a weaker overlap should try vacant choices before
  // displacing a better match. Reassignment can still rescue missed rows.
  const order=candidates.map((_,i)=>i).sort((i,j)=>
    (candidates[j][0]?.iou??0)-(candidates[i][0]?.iou??0));
  for(const i of order) {
    const free=candidates[i].find(edge=>assigned[edge.index]<0);
    if(free) {assigned[free.index]=i;selected[i]=free.index;}
    else match(i,i);
  }
  const missing=[],extra=[],pairs=[];
  const counts={reference:expected.length,proposed:actual.length,matched:0,exact:0,
    lowerExact:0,lowerCharacters:0,lowerEdits:0,
    characters:0,edits:0,neighbors:Math.max(0,expected.length-1),paired:0,ordered:0,adjacent:0};
  for(const [i,j] of selected.entries()) {
    if(j<0) {missing.push(i);continue;}
    const edits=distance(expected[i],actual[j]);
    // Some work is lettered in capitals and transcribed in sentence
    // case. Keep the original metric alongside this separate diagnostic.
    const lower=[...expected[i].join('').toLowerCase()];
    const lowerEdits=edits?distance(lower,[...actual[j].join('').toLowerCase()]):0;
    pairs.push({reference:i,proposed:j,iou:iou(reference[i].box,proposed[j].box),edits,lowerEdits});
    counts.matched++;
    if(!edits) counts.exact++;
    if(!lowerEdits) counts.lowerExact++;
    counts.lowerCharacters+=lower.length;
    counts.lowerEdits+=lowerEdits;
    counts.characters+=expected[i].length;
    counts.edits+=edits;
    if(i && selected[i-1]>=0) {
      counts.paired++;
      if(j>selected[i-1]) counts.ordered++;
      if(j===selected[i-1]+1) counts.adjacent++;
    }
  }
  for(const [index,i] of assigned.entries()) if(i<0) extra.push(index);
  return {threshold,counts,missing,extra,pairs};
}
