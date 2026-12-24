// A reviewed line on a flat or curved surface. Coordinates are clockwise from the
// top left, in the same 0..10000 page space as the host's OCR rectangles.
import {letteringFont,typeset} from './visual.mjs';

// A curved strip can have substantial empty corners. Bound the input
// separately from the number of samples and the fitted glyph bitmap.
const maxPixels=262144;
const cropLimit=curve=>curve ? 2*maxPixels : maxPixels;
const clamp=(n,a,b)=>Math.min(b,Math.max(n,a));
const size=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const quantile=(values,q)=>values[Math.floor(q*(values.length-1))];
const sort=values=>values.sort((a,b)=>a-b);

function polygon(points,min,max) {
  if(!Array.isArray(points) || points.length<3 || points.length>24 ||
    !points.every(p=>Array.isArray(p) && p.length===2 &&
      p.every(v=>Number.isInteger(v) && v>=min && v<=max))) return false;
  let area=0;
  for(let i=0,j=points.length-1;i<points.length;j=i++)
    area+=points[j][0]*points[i][1]-points[i][0]*points[j][1];
  return area!==0;
}

function inside(points,x,y) {
  let hit=false;
  for(let i=0,j=points.length-1;i<points.length;j=i++) {
    const [u,v]=points[i],[a,b]=points[j];
    if((v>y)!==(b>y) && x<(a-u)*(y-v)/(b-v)+u) hit=!hit;
  }
  return hit;
}

export function validSurface(surface,box=[0,0,10000,10000]) {
  if(!surface) return false;
  const {quad,polarity='dark',fringe=0,inkLimit,inkColour,protect}=surface;
  if(surface.finish!==undefined && !['engraved','outlined'].includes(surface.finish)) return false;
  if(surface.flow!==undefined && !['stacked','paragraph'].includes(surface.flow)) return false;
  if(surface.flow==='paragraph' && (surface.protect!==undefined || surface.finish==='engraved')) return false;
  if(surface.grain!==undefined && !['vertical','horizontal'].includes(surface.grain)) return false;
  const {curve}=surface;
  if(curve!==undefined && (surface.flow || !Array.isArray(curve) || curve.length<3 || curve.length>17 ||
    !curve.every(v=>Number.isInteger(v) && v>=0 && v<=60) || Math.min(...curve)!==0 || !Math.max(...curve)))
    return false;
  if(protect!==undefined && !polygon(protect,0,10000)) return false;
  if(inkLimit!==undefined && (!Number.isInteger(inkLimit) || inkLimit<0 || inkLimit>255)) return false;
  if(inkColour!==undefined && (inkLimit!==undefined || surface.finish==='engraved' ||
    !Array.isArray(inkColour) || inkColour.length!==3 ||
    !inkColour.every(n=>Number.isInteger(n) && n>=0 && n<=255) ||
    !(Math.max(...inkColour)-Math.min(...inkColour)>=80))) return false;
  if(!Number.isFinite(fringe) || fringe<0 || fringe>.2) return false;
  if(!['dark','light'].includes(polarity) || !Array.isArray(quad) || quad.length!==4) return false;
  const [x,y,w,h]=box;
  if(!quad.every(p=>Array.isArray(p) && p.length===2 && p.every(Number.isInteger) &&
    p[0]>=x && p[1]>=y && p[0]<=x+w && p[1]<=y+h)) return false;
  for(let i=0;i<4;i++) {
    const a=quad[i],b=quad[(i+1)%4],c=quad[(i+2)%4];
    if((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])<=0) return false;
  }
  return true;
}

// The bounding rectangles of two tilted rows often overlap even when the
// writing does not. Clip the first convex face by the edges of the second.
// Hosts can use the smaller area for collisions or the first for coverage.
export function letteringOverlap(first,second,smaller=false) {
  const [x,y,w,h]=first.box,[a,b,c,d]=second.box;
  const dx=Math.min(x+w,a+c)-Math.max(x,a),dy=Math.min(y+h,b+d)-Math.max(y,b);
  if(dx<=0 || dy<=0 || !(w*h>0 && c*d>0)) return 0;
  if(!first.surface && !second.surface) return dx*dy/(smaller?Math.min(w*h,c*d):w*h);
  function face({box,surface}) {
    if(validSurface(surface,box)) return surface.quad;
    const [l,t,u,v]=box;
    return [[l,t],[l+u,t],[l+u,t+v],[l,t+v]];
  }
  function area(poly) {
    let twice=0;
    for(let i=0,j=poly.length-1;i<poly.length;j=i++)
      twice+=poly[j][0]*poly[i][1]-poly[j][1]*poly[i][0];
    return Math.abs(twice)/2;
  }
  let poly=face(first);
  const clip=face(second),base=smaller?Math.min(area(poly),area(clip)):area(poly);
  for(let edge=0;edge<4 && poly.length;edge++) {
    const [l,t]=clip[edge],[r,u]=clip[(edge+1)%4];
    const side=([x,y])=>(r-l)*(y-t)-(u-t)*(x-l);
    const out=[];
    let prev=poly.at(-1),p=side(prev);
    for(const point of poly) {
      const q=side(point);
      if((p<0)!==(q<0)) {
        const k=p/(p-q);
        out.push([prev[0]+k*(point[0]-prev[0]),prev[1]+k*(point[1]-prev[1])]);
      }
      if(q>=0) out.push(point);
      prev=point;p=q;
    }
    poly=out;
  }
  return base>0 && poly.length>=3 ? Math.min(1,area(poly)/base) : 0;
}

// Homography from a unit square to the selected face. Use a
// single sampling map for both the erase mask and the replacement lettering.
function homography([a,b,c,d],forward=false) {
  const dx=b[0]-c[0],dy=b[1]-c[1],ex=d[0]-c[0],ey=d[1]-c[1];
  const sx=a[0]-b[0]+c[0]-d[0],sy=a[1]-b[1]+c[1]-d[1],det=dx*ey-ex*dy;
  const g=(sx*ey-ex*sy)/det,h=(dx*sy-sx*dy)/det;
  const A=b[0]-a[0]+g*b[0],B=d[0]-a[0]+h*d[0],C=a[0];
  const D=b[1]-a[1]+g*b[1],E=d[1]-a[1]+h*d[1],F=a[1];
  if(forward) return (u,v)=>{
    const w=g*u+h*v+1;
    return [(A*u+B*v+C)/w,(D*u+E*v+F)/w];
  };
  return (x,y)=>{
    const den=(D*h-E*g)*x+(B*g-A*h)*y+A*E-B*D;
    return [((E-F*h)*x+(C*h-B)*y+B*F-C*E)/den,
      ((F*g-D)*x+(A-C*g)*y+C*D-A*F)/den];
  };
}

// Monotone cubic interpolation keeps every point inside the specified strip,
// even next to a sharp reversal. Use the same profile for the mask and text.
function curveProfile(samples) {
  const end=samples.length-1;
  const slopes=samples.slice(1).map((y,i)=>y-samples[i]);
  const edge=(a,b)=>a===0 ? 0 : a*clamp((3-b/a)/2,0,3);
  const tangent=samples.map((_,i)=>{
    if(i===0) return edge(slopes[0],slopes[1]);
    if(i===end) return edge(slopes[end-1],slopes[end-2]);
    const a=slopes[i-1],b=slopes[i];
    return a*b>0 ? 2*a*b/(a+b) : 0;
  });
  const span=(100-Math.max(...samples))/100;
  function offset(u) {
    const x=u*end,i=Math.min(end-1,Math.floor(x)),t=x-i,r=1-t;
    return ((1+2*t)*r*r*samples[i]+(1+2*r)*t*t*samples[i+1]+
      t*r*(r*tangent[i]-t*tangent[i+1]))/100;
  }
  // Shear the glyph coordinates along the local normal. Bound the change
  // between neighbours so tight bends cannot fold the glyph texture over.
  const steps=Math.max(64,end*8);
  function lean(width,height) {
    const shifts=new Float32Array(steps+1),limit=width/steps*.45;
    for(let i=1;i<steps;i++) {
      const slope=(offset((i+1)/steps)-offset((i-1)/steps))*height*steps/(2*width*span);
      const shift=height*.5*slope/(1+slope*slope),tail=(steps-i)*limit;
      shifts[i]=clamp(shift,Math.max(-tail,shifts[i-1]-limit),Math.min(tail,shifts[i-1]+limit));
    }
    return shifts;
  }
  return {span,offset,steps,lean};
}

// Top and bottom edges in the coordinate system of the selected quadrilateral.
// Use this for editor guides, including when the face is in perspective.
export function surfaceBand(surface) {
  if(!validSurface(surface)) return [];
  const project=homography(surface.quad,true);
  const curve=surface.curve && curveProfile(surface.curve);
  const steps=curve?.steps??1;
  return Array.from({length:steps+1},(_,i)=>{
    const u=i/steps,start=curve?curve.offset(u):0;
    return [project(u,start),project(u,start+(curve?.span??1))];
  });
}

// Lossy images can have a faint, opposite-polarity halo beyond the usual
// antialiasing rim. Only extend a requested shadow mask if these deviations
// cluster along the ink much more often than on the rest of the surface.
function cleanHalo(points,w,mask,queue,tail,delta,peak,noise) {
  if(peak<55 || noise>Math.min(10,peak*.1)) return;
  const limit=Math.min(32,peak*.22),floor=Math.max(3,noise*.4);
  let near=0,ring=0,far=0,rough=0;
  for(const p of points) if(mask[p]===1) {
    const inverse=delta[p]<-floor && delta[p]>=-limit;
    const x=p%w;
    if((x>0 && mask[p-1]===2) || (x<w-1 && mask[p+1]===2) || mask[p+w]===2 || mask[p-w]===2) {
      near++;
      if(inverse) ring++;
    } else {
      far++;
      if(inverse) rough++;
    }
  }
  if(far<24 || ring<Math.max(6,near*.06) || ring*far<=1.5*rough*near) return;
  // Never use protected pixels, cross a strong opposite stroke or exhaust
  // the clean donors. Roll back both rings together if there is too little paper.
  const max=points.length-Math.max(12,Math.ceil(points.length*.07)),seed=tail;
  let head=0;
  for(let pass=0;pass<2;pass++) {
    const end=tail;
    while(head<end) {
      const p=queue[head++],x=p%w;
      for(let dy=-w;dy<=w;dy+=w) for(let dx=-1;dx<=1;dx++) {
        const q=p+dy+dx;
        if(x+dx<0 || x+dx>=w || mask[q]!==1 || delta[q]<-limit || Math.abs(delta[q])<floor) continue;
        if(tail+1>=max) {
          while(tail>seed) mask[queue[--tail]]=1;
          return;
        }
        mask[q]=2;
        queue[tail++]=q;
      }
    }
  }
}

// A relief can have a bright crest and a dark recess (or vice versa).
// Estimate the unpainted material from the remaining samples, then follow
// outliers only if they touch the original mask. Keep enough clean donors.
function cleanRelief(points,w,mask,queue,tail,tone,peak,fringe,extra) {
  const limit=points.length-Math.max(12,Math.ceil(points.length*.07));
  if(tail>=limit) return;
  const values=new Float32Array(points.length-tail);
  let i=0;
  for(const p of points) if(mask[p]===1) values[i++]=tone[p];
  const mid=quantile(values.sort(),.5);
  for(let k=0;k<values.length;k++) values[k]=Math.abs(values[k]-mid);
  const spread=quantile(values.sort(),.5);
  if(spread>13) return;
  const threshold=Math.max(6,spread*1.65,peak*(.4-fringe));
  const start=tail,rings=Math.min(6,Math.round(extra*1.5));
  let head=0;
  for(let pass=0;pass<rings && head<tail;pass++) {
    const end=tail;
    while(head<end) {
      const p=queue[head++],x=p%w;
      for(let dy=-w;dy<=w;dy+=w) for(let dx=-1;dx<=1;dx++) {
        const q=p+dy+dx;
        if(x+dx<0 || x+dx>=w || mask[q]!==1 || Math.abs(tone[q]-mid)<threshold) continue;
        if(tail+1>=limit) {
          while(tail>start) mask[queue[--tail]]=1;
          return;
        }
        mask[q]=2;
        queue[tail++]=q;
      }
    }
  }
}

// Estimate fine ridges across a reviewed grain direction in rectified
// coordinates. Splitting votes between adjacent bins follows a tilted seam.
// Keep slowly varying colour and lighting in the normal reconstruction.
function grainProfile(data,mask,points,axis,length) {
  const sample=new Float32Array(length*4);
  for(const p of points) if(mask[p]===1) {
    const x=clamp(axis[p]*length-.5,0,length-1),k=Math.floor(x);
    for(let i=k;i<=Math.min(k+1,length-1);i++) {
      const weight=1-Math.abs(x-i);
      for(let c=0;c<3;c++) sample[4*i+c]+=weight*data[4*p+c];
      sample[4*i+3]+=weight;
    }
  }
  for(let i=0;i<length;i++) if(sample[4*i+3]) {
    for(let c=0;c<3;c++) sample[4*i+c]/=sample[4*i+3];
  }
  const profile=new Float32Array(length*3);
  const radius=clamp(Math.round(length/24),3,9);
  for(let i=0;i<length;i++) {
    const support=sample[4*i+3];
    if(!support) continue;
    for(let c=0;c<3;c++) {
      let total=0,count=0;
      for(let j=Math.max(0,i-radius);j<=Math.min(length-1,i+radius);j++) {
        if(sample[4*j+3]){total+=sample[4*j+c];count++;}
      }
      profile[3*i+c]=clamp(sample[4*i+c]-total/count,-45,45)*Math.min(1,support/4);
    }
  }
  return (p,c)=>{
    const x=clamp(axis[p]*length-.5,0,length-1),i=Math.floor(x),j=Math.min(length-1,i+1);
    return profile[i*3+c]*(i+1-x)+profile[j*3+c]*(x-i);
  };
}

// On outlined type two neighbouring strokes often share the same shadow.
// Extend clean samples from a coarse grid down to individual pixels. This
// avoids long directional streaks where there is no narrow bridge of paper.
function fillShadow(data,mask,w,h,points,patch,profile) {
  const levels=[];
  let values=new Float32Array(4*w*h),clean=0,covered=0;
  for(const p of points) {
    if(mask[p]===2) {covered++;continue;}
    clean++;
    for(let c=0;c<3;c++) values[4*p+c]=data[4*p+c]-(profile?profile(p,c):0);
    values[4*p+3]=1;
  }
  if(clean<Math.max(12,points.length*.045)) return false;
  while(w>1 || h>1) {
    levels.push({values,w,h});
    const nw=Math.ceil(w/2),nh=Math.ceil(h/2),smaller=new Float32Array(nw*nh*4);
    for(let y=0;y<h;y++) for(let x=0;x<w;x++) {
      const a=(y*w+x)*4,b=((y>>1)*nw+(x>>1))*4;
      if(!values[a+3]) continue;
      for(let c=0;c<4;c++) smaller[b+c]+=values[a+c];
    }
    values=smaller;w=nw;h=nh;
  }
  for(let c=0;c<3;c++) values[c]/=values[3];
  while(levels.length) {
    const next=levels.pop();
    for(let y=0;y<next.h;y++) for(let x=0;x<next.w;x++) {
      const p=4*(y*next.w+x),count=next.values[p+3];
      if(count) {
        for(let c=0;c<3;c++) next.values[p+c]/=count;
        continue;
      }
      const u=clamp(x*.5-.25,0,w-1),v=clamp(y*.5-.25,0,h-1);
      const l=Math.floor(u),t=Math.floor(v),a=(t*w+l)*4,b=l===w-1?a:a+4;
      const step=t===h-1?0:w*4;
      for(let c=0;c<3;c++) {
        const top=values[a+c]*(1+l-u)+values[b+c]*(u-l);
        const bottom=values[a+step+c]*(1+l-u)+values[b+step+c]*(u-l);
        next.values[p+c]=top*(1+t-v)+bottom*(v-t);
      }
    }
    values=next.values;w=next.w;h=next.h;
    // Relax unknown samples only. Clean image pixels stay bit-for-bit intact.
    for(let pass=0;pass<(profile?10:4);pass++) for(let y=0;y<h;y++) for(let x=0;x<w;x++) {
      const p=(y*w+x)*4;
      if(values[p+3]) continue;
      const left=x?p-4:p,right=x<w-1?p+4:p,up=y?p-4*w:p,down=y<h-1?p+4*w:p;
      for(let c=0;c<3;c++) values[p+c]=
        (values[left+c]+values[right+c]+values[up+c]+values[down+c])*.25;
    }
  }
  for(const p of points) if(mask[p]===2) {
    for(let c=0;c<3;c++) patch[p*4+c]=values[4*p+c]+(profile?profile(p,c):0);
    patch[p*4+3]=255;
  }
  return covered;
}

// Estimate edge spread at the strongest side of each printed stroke. A
// sharp edge or a tiny projected line needs no further filtering. Compensate
// for antialiasing already present in the rasterised font and projection.
function inkSoftness(points,delta,mask,w,peak,side) {
  if(side<12) return 0;
  const slopes=[];
  for(const p of points) {
    if(mask[p]!==2) continue;
    let slope=0;
    for(const q of [p-1,p+1,p-w,p+w]) {
      if(mask[q]!==1 || Math.abs(q%w-p%w)>1) continue;
      slope=Math.max(slope,delta[p]-delta[q]);
    }
    if(slope>0) slopes.push(slope/peak);
  }
  if(slopes.length<12) return 0;
  const edge=.39/quantile(sort(slopes),.83);
  return edge<.58?0:Math.min(1.4,Math.sqrt(edge*edge-.13),side*.047);
}

// Compare stroke area with perimeter and the width of repeated stems.
// Ignore very small text and sparse shapes, where a single pixel dominates.
function inkMetrics(points,mask,w,vs,width,height,core) {
  if(height<16 || width<height || core<96) return {};
  const rows=new Uint32Array(height),runs=new Uint32Array(w+1);
  let count=0,edges=0;
  for(const p of points) if(mask[p]===2) {
    const x=p%w;
    rows[Math.min(height-1,Math.floor(vs[p]*height))]++;
    if(!x || mask[p-1]!==2) {
      let q=p+1;
      while(q<p+w-x && mask[q]===2) q++;
      runs[q-p]++;count++;edges+=2;
    }
    if(mask[p-w]!==2) edges++;
    if(mask[p+w]!==2) edges++;
  }
  let first=0,last=height-1,n=0;
  while(first<last && (n+=rows[first])<=core*.01) first++;
  n=0;
  while(last>first && (n+=rows[last])<=core*.01) last--;
  const capHeight=last-first+1;
  if(capHeight<12 || count<capHeight*2 || capHeight<height*.25) return {};
  let stroke=0;
  n=0;
  while(stroke<w && (n+=runs[stroke])<count*.45) stroke++;
  const ratio=2*core/(edges*capHeight),stem=stroke/capHeight;
  return {capHeight,weight:ratio>=.15 && stem>=.17 || ratio>=.12 && stem>=.22 ? 700 : 400};
}

// Estimate a line in the rectified space before growing the halo. Stems
// and connected shadows on adjacent lines otherwise become one tall glyph.
function paragraphHeight(points,mask,vs,width,height) {
  const rows=new Uint32Array(height),runs=[];
  for(const p of points) if(mask[p]===2) rows[Math.min(height-1,Math.floor(vs[p]*height))]++;
  const threshold=Math.max(2,width*.012);
  let run=0,area=0;
  for(let j=0;j<=height;j++) {
    if(rows[j]>=threshold) {run++;area+=rows[j];}
    else {
      if(run>=3) runs.push({run,area});
      run=area=0;
    }
  }
  // Detached diacritics and dots can outnumber the full lines. Weight the
  // estimate by printed area instead of counting every short run as a line.
  let target=runs.reduce((sum,r)=>sum+r.area,0)*.6;
  for(const line of runs.sort((a,b)=>a.run-b.run)) if((target-=line.area)<=0) return line.run;
  return height*.68;
}

// A selected coloured ink over nearly neutral art. Project away the grey
// component so dark outlines, highlights and paper grain don't become ink.
// The strength falls off towards other hues and desaturated details.
function chromaSignal([red,green,blue]) {
  const mean=(red+green+blue)/3;
  const r=red-mean,g=green-mean,b=blue-mean;
  const length=Math.hypot(r,g,b);
  return (x,y,z)=>{
    const u=(x+y+z)/3;
    x-=u;y-=u;z-=u;
    const value=(x*r+y*g+z*b)/length;
    const deviation=Math.sqrt(Math.max(0,x*x+y*y+z*z-value*value));
    return Math.max(0,value-deviation*1.5-length*.10);
  };
}

// Keep a thin border of the original paper on the overlay. When a page and
// its transparent layer are scaled separately, sampling at an alpha boundary
// can otherwise bring back colour from the hidden stroke underneath.
function chromaRim(data,patch,w,mask,queue,tail) {
  let head=0;
  for(let round=1;round<=5 && head<tail;round++) {
    const end=tail;
    while(head<end) {
      const p=queue[head++],x=p%w;
      for(let dy=-w;dy<=w;dy+=w) for(let dx=-1;dx<=1;dx++) {
        const q=p+dy+dx;
        if(x+dx<0 || x+dx>=w || mask[q]!==1) continue;
        mask[q]=3;
        queue[tail++]=q;
        for(let k=0;k<4;k++) patch[4*q+k]=data[4*q+k];
      }
    }
  }
}

// Look for a dominant edge on both sides of a coloured stroke. Carry the
// drawing along that edge only when the two ends agree. Else keep the
// smooth repair. Summed gradients keep the work bounded on dense pages.
function followEdges(data,patch,w,h,mask,points,radius) {
  const stride=w+1,n=stride*(h+1);
  const xx=new Float64Array(n),xy=new Float64Array(n),yy=new Float64Array(n);
  for(let y=0;y<h;y++) {
    let a=0,b=0,c=0;
    for(let x=0;x<w;x++) {
      const p=y*w+x,j=(y+1)*stride+x+1;
      if(x && x<w-1 && mask[p]===1 && mask[p-1]===1 && mask[p+1]===1 &&
         mask[p-w]===1 && mask[p+w]===1) {
        const dx=data[4*p+4]-data[4*p-4],dy=data[4*(p+w)]-data[4*(p-w)];
        a+=dx*dx;b+=dx*dy;c+=dy*dy;
      }
      xx[j]=xx[j-stride]+a;xy[j]=xy[j-stride]+b;yy[j]=yy[j-stride]+c;
    }
  }
  for(const p of points) if(mask[p]===2) {
    const x=p%w,y=p/w|0;
    const l=Math.max(0,x-radius),r=Math.min(w,x+radius+1);
    const t=Math.max(0,y-radius)*stride,d=Math.min(h,y+radius+1)*stride;
    const sum=field=>field[d+r]+field[t+l]-field[d+l]-field[t+r];
    const a=sum(xx),b=sum(xy),c=sum(yy);
    if(a+c<4000 || Math.hypot(a-c,2*b)<.42*(a+c)) continue;
    const angle=.5*Math.atan2(2*b,a-c);
    const dx=-Math.sin(angle),dy=Math.cos(angle);
    let i=0,j=0,first,last;
    for(let k=1;k<=2*radius && (!i || !j);k++) {
      const u=Math.round(dx*k),v=Math.round(dy*k),step=v*w+u;
      if(!i) {
        if(x-u<0 || x-u>=w || !mask[p-step]) break;
        if(mask[p-step]===1) {first=4*(p-step);i=k;}
      }
      if(!j) {
        if(x+u<0 || x+u>=w || !mask[p+step]) break;
        if(mask[p+step]===1) {last=4*(p+step);j=k;}
      }
    }
    if(!i || !j) continue;
    const weight=.9*clamp(1-Math.abs(data[first]-data[last])/85,0,1);
    for(let k=0;k<3;k++) {
      const bridged=(data[first+k]*j+data[last+k]*i)/(i+j);
      patch[4*p+k]+=weight*(bridged-patch[4*p+k]);
    }
  }
}

export function restoreSurface({data,width:w,height:h},quad,polarity='dark',fringe=0,inkLimit,protect,grain,curve,finish,flow,inkColour) {
  if(!(data instanceof Uint8ClampedArray || data instanceof Uint8Array) ||
    !Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w<4 || h<4 ||
    w*h>cropLimit(curve) || data.length!==4*w*h ||
    !validSurface({quad,polarity,fringe,inkLimit,grain,curve,finish,flow,inkColour},[0,0,w,h]) ||
    (flow==='paragraph' && protect!==undefined)) throw new RangeError('Invalid surface');
  const [a,b,c,d]=quad;
  if(protect!==undefined && !polygon(protect,-1048576,1048576)) return {reason:'box'};
  const width=Math.round((size(a,b)+size(d,c))/2);
  const faceHeight=Math.round((size(a,d)+size(b,c))/2);
  const band=curve && curveProfile(curve);
  const height=band ? Math.round(faceHeight*band.span) : faceHeight;
  if(width<8 || height<6 || width*height>maxPixels || Math.max(width,faceHeight)>4096 ||
     Math.min(size(a,b),size(c,d))<width*.45 || Math.min(size(a,d),size(b,c))<faceHeight*.45)
    return {reason:'size'};
  const project=homography(quad),n=w*h,us=new Float32Array(n),vs=new Float32Array(n);
  const sign=polarity==='light'?-1:1;
  const signal=inkColour && chromaSignal(inkColour);
  const tone=new Float32Array(n),delta=new Float32Array(n),mask=new Uint8Array(n);
  // Local percentiles follow slow changes in illumination. Only samples from
  // this side of the sign are allowed, including when a rule runs just below.
  const count=clamp(Math.round(width/Math.max(12,height)),1,32);
  const bands=Array.from({length:count},()=>[[],[]]);
  const points=[];
  let excluded=0;
  for(let p=0;p<n;p++) {
    const [u,t]=project(p%w+.5,Math.floor(p/w)+.5);
    if(!(u>=0 && t>=0 && u<1 && t<1)) continue;
    const v=band ? (t-band.offset(u))/band.span : t;
    if(band && (v<0 || v>=1)) continue;
    // A foreground object blocks both cleanup and new type. Only
    // these sample positions are visited by the final typesetter.
    if(protect && inside(protect,p%w+.5,Math.floor(p/w)+.5)) {excluded++;continue;}
    if(points.length>=maxPixels) return {reason:'size'};
    if(data[4*p+3]!==255) return {reason:'transparent'};
    us[p]=u;vs[p]=v;
    tone[p]=signal ? -signal(data[4*p],data[4*p+1],data[4*p+2])
      : sign*(data[4*p]+2*data[4*p+1]+data[4*p+2])/4;
    bands[Math.min(count-1,Math.floor(u*count))][v<.5?0:1].push(tone[p]);
    points.push(p);
  }
  if(excluded>points.length*.6) return {reason:'occluded'};
  if(excluded) for(const rows of bands) {
    for(const i of [0,1]) if(rows[i].length<6) rows[i]=rows[1-i];
  }
  if(points.length<48 || bands.some(rows=>rows.some(row=>row.length<6))) return {reason:'size'};
  // Tone and delta are already float32. Native numeric sorting avoids a JS
  // comparator call per comparison on large, softly shaded signs.
  const levels=bands.map(rows=>rows.map(row=>quantile(new Float32Array(row).sort(),.72)));
  const residual=new Float32Array(points.length);
  let sample=0;
  for(const p of points) {
    const u=clamp(us[p]*count-.5,0,count-1),i=Math.floor(u),j=Math.min(i+1,count-1);
    const v=clamp(vs[p]*2-.5,0,1);
    const bg=k=>levels[k][0]*(1-v)+levels[k][1]*v;
    delta[p]=bg(i)*(1-u+i)+bg(j)*(u-i)-tone[p];
    residual[sample++]=delta[p];
  }
  residual.sort();
  const peak=quantile(residual,.975),noise=Math.max(1,-quantile(residual,.06));
  if(peak<(signal?18:6) || peak<noise*2.6) return {reason:'uncertain'};
  const strong=Math.max(peak*.43,noise*1.9);
  // On uniform material even a faint antialiased edge contaminates the
  // nearest donor. Extend only the connected rim, never an isolated mark.
  const smooth=peak>=55 && noise<=2 && inkLimit===undefined;
  const weak=smooth ? Math.max(1,noise*1.25) : Math.max(peak*.105,noise*.88,1.5);
  const inks=[[],[],[]];
  let core=0,edge=0;
  for(const p of points) {
    mask[p]=1;
    // A second light source (or a dark object behind dark lettering) can
    // share the same contrast sign. Constrain only the seed, before dilation.
    if(inkLimit!==undefined && tone[p]>sign*inkLimit) {delta[p]=0;continue;}
    if(delta[p]>=strong) {
      mask[p]=2;core++;
      if(Math.min(us[p]*width,(1-us[p])*width,vs[p]*height,(1-vs[p])*height)<.9) edge++;
    }
    if(delta[p]>=peak) for(let c=0;c<3;c++) inks[c].push(data[4*p+c]);
  }
  if(!inks[0].length || core<4 || core<points.length*.018) return {reason:'no-ink'};
  if(edge>Math.max(2,core*.02)) return {reason:'intersection'};
  if(core>points.length*.52) return {reason:'dense'};
  const dx=[1,0,1,-1],steps=[1,w,w+1,w-1];
  // Outlined letters can have a second, opposite-colour stroke and a drop
  // shadow. Grow only within the reviewed face, never into the next line.
  const shortSide=Math.min(width,height);
  const softness=inkSoftness(points,delta,mask,w,peak,shortSide);
  const paragraph=flow==='paragraph';
  const metrics=paragraph?{}:inkMetrics(points,mask,w,vs,width,height,core);
  const letterHeight=paragraph?paragraphHeight(points,mask,vs,width,height):height*.68;
  // Chroma subsampling can leave a small coloured rim outside the core.
  const extra=clamp(Math.round(shortSide*fringe),signal?2:1,16);
  // Grow one ring at a time. A pixel rejected after the unconditional
  // fringe cannot qualify on a later ring. Visit each accepted pixel once.
  const queue=new Int32Array(points.length);
  let head=0,tail=0;
  for(const p of points) if(mask[p]===2) queue[tail++]=p;
  const rounds=extra+clamp(Math.round(shortSide/9),1,4)-1;
  for(let round=0;round<rounds && head<tail;round++) {
    const end=tail;
    while(head<end) {
      const p=queue[head++],x=p%w;
      for(let k=0;k<4;k++) for(let dir=-1;dir<=1;dir+=2) {
        const col=x+dir*dx[k],q=p+dir*steps[k];
        if(col<0 || col>=w || mask[q]!==1 || (round>=extra && delta[q]<weak)) continue;
        mask[q]=2;
        queue[tail++]=q;
      }
    }
  }
  if(fringe && finish==='engraved') cleanRelief(points,w,mask,queue,tail,tone,peak,fringe,extra);
  else if(!signal && fringe && extra<=3 && inkLimit===undefined) cleanHalo(points,w,mask,queue,tail,delta,peak,noise);
  const patch=new Uint8ClampedArray(4*n);
  const profile=grain==='vertical' ? grainProfile(data,mask,points,us,width)
    : grain==='horizontal' ? grainProfile(data,mask,points,vs,height) : null;
  let covered=fringe || profile ? fillShadow(data,mask,w,h,points,patch,profile) : 0;
  if(covered===false) return {reason:'texture'};
  if(!fringe && !profile) for(const p of points) {
    if(mask[p]!==2) continue;
    const x=p%w;
    let best=Infinity,left,right,alpha;
    for(let k=0;k<4;k++) {
      const step=steps[k];
      let l=1,r=1;
      const valid=dist=>x+dx[k]*dist>=0 && x+dx[k]*dist<w && Math.abs(dist)<=48;
      while(valid(-l) && mask[p-step*l]===2) l++;
      while(valid(r) && mask[p+step*r]===2) r++;
      if(!valid(-l) || !valid(r) || mask[p-l*step]!==1 || mask[p+r*step]!==1) continue;
      const score=(l+r)*(k>=2?Math.SQRT2:1);
      if(score<best) {best=score;left=p-step*l;right=p+step*r;alpha=l/(l+r);}
    }
    if(!Number.isFinite(best)) {
      // A feather at the selection boundary can have a donor on one side only.
      for(let dist=1;dist<=Math.min(24,height);dist++) {
        for(let k=0;k<4;k++) for(const s of [-1,1]) {
          const q=p+s*dist*steps[k],u=x+s*dist*dx[k];
          if(u>=0 && u<w && mask[q]===1) {left=right=q;alpha=0;}
        }
        if(left!==undefined) break;
      }
      if(left===undefined) return {reason:'texture'};
    }
    for(let c=0;c<3;c++) patch[4*p+c]=data[4*left+c]*(1-alpha)+data[4*right+c]*alpha;
    patch[4*p+3]=255;covered++;
  }
  if(signal) {
    followEdges(data,patch,w,h,mask,points,clamp(Math.round(letterHeight*.65),8,24));
    chromaRim(data,patch,w,mask,queue,tail);
  }
  return {width,height,patchWidth:w,patchHeight:h,patch,us,vs,points,softness,...metrics,
    ...(finish || inkColour ? {rim:sign<0?'rgba(0,0,0,.68)':'rgba(255,255,255,.68)'}:{}),
    ...(band?{lean:band.lean(width,height)}:{}),coverage:covered/points.length,
    ...(flow?{flow}:{}),letterHeight,ink:inkColour?.slice()??inks.map(values=>quantile(sort(values),.5))};
}

export function prepareSurface(image,surface) {
  if(!surface || !validSurface(surface)) return {reason:'box'};
  const iw=image.naturalWidth||image.width,ih=image.naturalHeight||image.height;
  const quad=surface.quad.map(([u,v])=>[Math.round(u*iw/10000),Math.round(v*ih/10000)]);
  const left=Math.min(...quad.map(p=>p[0])),top=Math.min(...quad.map(p=>p[1]));
  const w=Math.max(...quad.map(p=>p[0]))-left,h=Math.max(...quad.map(p=>p[1]))-top;
  const local=quad.map(([x,y])=>[x-left,y-top]);
  const protect=surface.protect?.map(([u,v])=>
    [Math.round(u*iw/10000)-left,Math.round(v*ih/10000)-top]);
  if(!iw || !ih || w<4 || h<4 || w*h>cropLimit(surface.curve) || !validSurface({quad:local},[0,0,w,h]))
    return {reason:'size'};
  const canvas=document.createElement('canvas');
  canvas.width=w;canvas.height=h;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  try {
    ctx.drawImage(image,-left,-top);
    return {...restoreSurface(ctx.getImageData(0,0,w,h),local,surface.polarity,
      surface.fringe,surface.inkLimit,protect,surface.grain,surface.curve,surface.finish,surface.flow,surface.inkColour),x:left,y:top};
  } catch(error) {
    if(error.name==='SecurityError') return {reason:'unreadable'};
    throw error;
  } finally {canvas.width=canvas.height=0;}
}

// One display column on a shop sign. Upright glyphs share a size, with
// a half-cell pause at spaces. The transcript keeps the original words.
function stacked({width,height,ink},text,{font='Arial, sans-serif',faces,weight=700,colour,stroke,minSize=5,maxSize=512}) {
  if(!Number.isFinite(minSize) || !Number.isFinite(maxSize)) return {reason:'size'};
  if(typeof text!=='string' || !text.trim() || text.length>1200) return {reason:'text'};
  const value=text.replace(/[\u00ad\u200b]/gu,'').trim().normalize('NFC').replace(/\s+/gu,' ');
  if(!value) return {reason:'text'};
  if(faces!==undefined) {
    const resolved=letteringFont(value,faces);
    if(resolved.reason) return resolved;
    font=resolved.font;
  }
  if(typeof Intl.Segmenter!=='function') return {reason:'unsupported'};
  const segments=[];
  for(const {segment} of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(value)) {
    // Treat the modifier of Uzbek Oʻ and Gʻ as part of its base letter.
    if(/^[ʻ‘’'ʼ]$/u.test(segment) && /^[oOgG]$/.test(segments.at(-1)||'')) {
      segments[segments.length-1]+=segment;
    } else segments.push(segment);
  }
  if(segments.length>64) return {reason:'overflow'};
  const cell=height/segments.reduce((n,s)=>n+(s===' ' ? .55 : 1),0);
  const canvas=document.createElement('canvas');
  canvas.width=width;canvas.height=height;
  const ctx=canvas.getContext('2d');
  ctx.textBaseline='alphabetic';
  for(let size=Math.floor(Math.min(cell*1.06,width*1.2,512,maxSize));size>=Math.max(1,minSize);size--) {
    ctx.font=weight+' '+size+'px '+font;
    const rim=stroke?Math.ceil(size*.115):0,lines=[];
    let top=0,fit=true;
    for(const s of segments) {
      if(s===' ') {top+=cell*.55;continue;}
      const m=ctx.measureText(s),a=m.actualBoundingBoxAscent,d=m.actualBoundingBoxDescent;
      const l=m.actualBoundingBoxLeft,r=m.actualBoundingBoxRight;
      if(l+r+rim>width-2 || a+d+rim>cell-2) {fit=false;break;}
      lines.push({value:s,x:(width+l-r)/2,y:top+(cell+a-d)/2});
      top+=cell;
    }
    if(!fit) continue;
    ctx.fillStyle=colour||'rgb('+ink.join(',')+')';
    if(stroke) {ctx.strokeStyle=stroke;ctx.lineWidth=rim;ctx.lineJoin='round';}
    for(const {value,x,y} of lines) {
      if(stroke) ctx.strokeText(value,x,y);
      ctx.fillText(value,x,y);
    }
    return {canvas,lines,size,font:ctx.font};
  }
  return {reason:'overflow'};
}

// Filter the replacement ink only. Keeping this independent of Canvas
// filter support gives the same result in WebKit and Chromium.
function softenInk(pixels,w,h,ink,sigma) {
  if(sigma<.4) return;
  const radius=Math.ceil(2*sigma),kernel=[],tmp=new Float32Array(w*h);
  let sum=0;
  for(let d=-radius;d<=radius;d++) {
    const weight=Math.exp(-.5*(d/sigma)**2);
    kernel.push(weight);sum+=weight;
  }
  for(let p=0;p<w*h;p++) {
    const x=p%w;
    for(let d=-radius;d<=radius;d++) if(x+d>=0 && x+d<w)
      tmp[p]+=kernel[radius+d]*pixels[4*(p+d)+3]/sum;
  }
  for(let p=0;p<w*h;p++) {
    let alpha=0;
    for(let d=-radius;d<=radius;d++) {
      const q=p+w*d;
      if(q>=0 && q<tmp.length) alpha+=kernel[radius+d]*tmp[q]/sum;
    }
    if(alpha>0) for(let c=0;c<3;c++) pixels[4*p+c]=ink[c];
    pixels[4*p+3]=alpha;
  }
}

export function typesetSurface(region,text,style={}) {
  if(region.reason) return region;
  const {width,height,patchWidth:w,patchHeight:h,ink,us,vs,points,lean}=region;
  const column=region.flow==='stacked',paragraph=region.flow==='paragraph';
  const auto=style.matchInk!==false;
  const autoRim=auto && region.rim && style.stroke===undefined && !style.colour;
  // Allow one pixel for the inferred outline on a small sign. An explicit
  // host size or stroke is binding, an optional rim may be omitted.
  if(autoRim) {
    style={...style,stroke:region.rim};
    if(!column && style.minSize===undefined)
      style.minSize=Math.max(5,Math.round((region.letterHeight||0)*.58)-1);
  }
  const weight=auto && region.weight || 400;
  // Keep the adaptive range for an explicitly styled host. A custom font
  // can have a very different cap height from the type on the source image.
  const maxSize=auto && region.capHeight && style.weight===undefined
    ? Math.ceil(Math.max(region.capHeight*1.48,region.letterHeight*.58,style.minSize??5)) : height;
  const copy=column?stacked(region,text,style):typeset({width,height,letterHeight:region.letterHeight,ink,
    limits:Array(height).fill([0,width]),patch:new Uint8ClampedArray(4*width*height)},text,
    {...style,weight:style.weight??weight,maxSize:style.maxSize??maxSize,lineLimit:paragraph?style.lineLimit:1});
  if(autoRim && copy.reason==='overflow') return typesetSurface(region,text,{...style,stroke:null});
  if(copy.reason) return copy;
  if(!column && !paragraph && copy.lines.length!==1) return {reason:'overflow'};
  const ctx=copy.canvas.getContext('2d');
  const letters=ctx.getImageData(0,0,width,height).data;
  if(region.softness && !style.stroke && !style.colour && style.matchInk!==false && copy.size>=12)
    softenInk(letters,width,height,ink,Math.min(region.softness,copy.size*.048));
  const pixels=region.patch.slice();
  // Bilinear filtering in premultiplied alpha keeps the edge colour of
  // small letters even where the surrounding paper remains transparent.
  for(const p of points) {
    let tx=us[p]*width-.5;
    if(lean) {
      const at=us[p]*(lean.length-1),k=Math.min(lean.length-2,Math.floor(at));
      tx+=(2*vs[p]-1)*(lean[k]+(at-k)*(lean[k+1]-lean[k]));
    }
    const x=clamp(tx,0,width-1),y=clamp(vs[p]*height-.5,0,height-1);
    const i=Math.floor(x),j=Math.floor(y),u=x-i,v=y-j;
    const a=j*width+i,b=Math.min(a+1,j*width+width-1),dy=j===height-1?0:width;
    const ia=4*a,ib=4*b,ic=4*(a+dy),id=4*(b+dy);
    const fa=letters[ia+3]*((1-u)*(1-v))/255,fb=letters[ib+3]*(u*(1-v))/255;
    const fc=letters[ic+3]*((1-u)*v)/255,fd=letters[id+3]*(u*v)/255;
    const alpha=fa+fb+fc+fd;
    if(!alpha) continue;
    const offset=p*4,under=(1-alpha)*pixels[offset+3]/255,total=under+alpha;
    for(let k=0;k<3;k++) {
      const colour=letters[ia+k]*fa+letters[ib+k]*fb+letters[ic+k]*fc+letters[id+k]*fd;
      pixels[offset+k]=(colour+pixels[offset+k]*under)/total;
    }
    pixels[offset+3]=255*total;
  }
  copy.canvas.width=w;copy.canvas.height=h;
  ctx.putImageData(new ImageData(pixels,w,h),0,0);
  return {...copy,x:region.x,y:region.y};
}

// Authoring hint for one line. Work in the approximate direction provided
// by the OCR corners. Fit the upper and lower edges separately to retain
// perspective. No pixels or user selections are modified by this estimate.
export function measureSurface({data,width:w,height:h},seed,polarity='auto') {
  if(!(data instanceof Uint8ClampedArray || data instanceof Uint8Array) ||
     !Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w<4 || h<4 ||
     w*h>262144 || data.length!==4*w*h) return {reason:'size'};
  if(!['auto','light','dark'].includes(polarity) ||
    !validSurface({quad:seed},[0,0,w,h])) return {reason:'box'};
  const [a,b,c,d]=seed,project=homography(seed);
  const dx=b[0]-a[0]+c[0]-d[0],dy=b[1]-a[1]+c[1]-d[1];
  const length=Math.hypot(dx,dy)/2,ux=dx/(2*length),uy=dy/(2*length);
  const depth=(size(a,d)+size(b,c))/2;
  if(length<12 || depth<6 || depth>length*1.1) return {reason:'size'};
  const luma=new Float32Array(w*h),values=[],points=[];
  for(let p=0;p<w*h;p++) {
    const [u,v]=project(p%w+.5,Math.floor(p/w)+.5);
    if(!(u>=0 && u<1 && v>=0 && v<1)) continue;
    if(data[4*p+3]!==255) return {reason:'transparent'};
    luma[p]=(data[4*p]+2*data[4*p+1]+data[4*p+2])/4;
    values.push(luma[p]);
    points.push(p);
  }
  if(points.length<66) return {reason:'size'};
  sort(values);
  const mid=quantile(values,.5);
  const light=quantile(values,.975)-mid,dark=mid-quantile(values,.025);
  if(polarity==='auto') polarity=light>dark?'light':'dark';
  const sign=polarity==='light'?1:-1,peak=sign===1?light:dark;
  if(peak<6 || peak<.95*(sign===1?dark:light)) return {reason:'uncertain'};
  const bins=Array.from({length:clamp(Math.round(length*1.8/depth),6,32)},()=>[]);
  const xs=[],ys=[];
  for(const p of points) {
    if((luma[p]-mid)*sign<peak*.47) continue;
    const x=p%w+.5-a[0],y=Math.floor(p/w)+.5-a[1];
    const u=x*ux+y*uy,v=y*ux-x*uy;
    bins[clamp(Math.floor(u/length*bins.length),0,bins.length-1)].push(v);
    xs.push(u);ys.push(v);
  }
  if(xs.length<12 || xs.length>points.length*.48) return {reason:'uncertain'};
  // Median of pair slopes tolerates spaces, short glyphs and descenders.
  function slope(q) {
    const edges=bins.map(row=>row.length<3?null:quantile(sort(row),q));
    const slopes=[];
    for(let i=0;i<edges.length;i++) for(let j=i+2;j<edges.length;j++) {
      if(edges[i]!==null && edges[j]!==null)
        slopes.push((edges[j]-edges[i])*bins.length/((j-i)*length));
    }
    return slopes.length?quantile(sort(slopes),.5):0;
  }
  let upper=slope(.05),lower=slope(.95);
  if(Math.max(Math.abs(upper),Math.abs(lower))>.72) return {reason:'uncertain'};
  if(Math.abs(upper-lower)*length>depth*.14) upper=lower=(upper+lower)/2;
  if(Math.max(Math.abs(upper),Math.abs(lower))*length<depth*.15) upper=lower=0;
  const edge=(m,q)=>quantile(sort(ys.map((v,i)=>v-xs[i]*m)),q);
  const top=edge(upper,.002),bottom=edge(lower,.998);
  const lineH=bottom-top+(lower-upper)*length/2;
  if(lineH<4 || lineH>depth*1.25) return {reason:'uncertain'};
  const pad=Math.max(3,lineH*.23);
  sort(xs);
  const l=xs[0]-pad-1,r=xs[xs.length-1]+pad+1;
  const point=(u,v)=>[Math.round(a[0]+ux*u-uy*v),Math.round(a[1]+uy*u+ux*v)];
  const quad=[point(l,top+upper*l-pad),point(r,top+upper*r-pad),
    point(r,bottom+lower*r+pad),point(l,bottom+lower*l+pad)];
  if(!validSurface({quad},[0,0,w,h])) return {reason:'bounds'};
  return {quad,polarity};
}

// Rules, screws and a second row often enter the corners of a horizontal
// OCR box. Estimate the tilt from the interior, then check the *full* span
// so an omitted first or last glyph cannot silently shrink the selection.
export function detectSurface(patch,seed,polarity='auto') {
  function check(hint) {
    if(hint.reason) return hint;
    const result=restoreSurface(patch,hint.quad,hint.polarity);
    return result.reason?{reason:result.reason}:hint;
  }
  const first=check(measureSurface(patch,seed,polarity));
  if(!['bounds','intersection'].includes(first.reason)) return first;
  const [[x,y],[right,y1],[x2,bottom],[x3,y3]]=seed;
  const w=right-x,h=bottom-y;
  if(y1!==y || x2!==right || x3!==x || y3!==bottom || h<12 || w<h*1.6) return first;
  for(const [dx,dy] of [[.2,.1],[.05,.1]]) {
    const l=x+Math.round(w*dx),r=right-Math.round(w*dx);
    const t=y+Math.round(h*dy),b=bottom-Math.round(h*dy);
    const fit=measureSurface(patch,[[l,t],[r,t],[r,b],[l,b]],polarity);
    if(fit.reason) continue;
    const [a,c,d,e]=fit.quad;
    const rise=Math.round((c[1]-a[1]+d[1]-e[1])*w/(2*(c[0]-a[0])));
    const thickness=Math.round((e[1]-a[1]+d[1]-c[1])/2);
    if(h-Math.abs(rise)<Math.max(6,thickness*.72) || thickness<h*.38) continue;
    const top=Math.round((y+bottom-Math.min(thickness,h-Math.abs(rise))-rise)/2);
    const end=y+bottom-top-rise;
    const quad=[[x,top],[right,top+rise],[right,end+rise],[x,end]];
    const next=check({quad,polarity:fit.polarity});
    if(!next.reason) return next;
  }
  return first;
}

export function suggestSurface(image,box,{quad,polarity='auto'}={}) {
  if(!Array.isArray(box) || box.length!==4 || !box.every(Number.isInteger)) return {reason:'box'};
  const [x,y,w,h]=box;
  const seed=quad===undefined?[[x,y],[x+w,y],[x+w,y+h],[x,y+h]]:quad;
  if(x<0 || y<0 || w<=0 || h<=0 || x+w>10000 || y+h>10000 ||
    !validSurface({quad:seed},box)) return {reason:'box'};
  const iw=image.naturalWidth||image.width,ih=image.naturalHeight||image.height;
  if(!Number.isSafeInteger(iw) || !Number.isSafeInteger(ih) || iw<4 || ih<4) return {reason:'size'};
  const pad=Math.min(48,Math.ceil(Math.min(w*iw,h*ih)/30000));
  const left=Math.max(0,Math.floor(x*iw/10000)-pad),top=Math.max(0,Math.floor(y*ih/10000)-pad);
  const width=Math.min(iw,Math.ceil((x+w)*iw/10000)+pad)-left;
  const height=Math.min(ih,Math.ceil((y+h)*ih/10000)+pad)-top;
  if(width<4 || height<4 || width*height>262144 || Math.max(width,height)>4096)
    return {reason:'size'};
  const local=seed.map(([u,v])=>[Math.round(u*iw/10000)-left,Math.round(v*ih/10000)-top]);
  const canvas=document.createElement('canvas');
  canvas.width=width;canvas.height=height;
  try {
    const ctx=canvas.getContext('2d',{willReadFrequently:true});
    ctx.drawImage(image,-left,-top);
    const patch=ctx.getImageData(0,0,width,height);
    const hint=detectSurface(patch,local,polarity);
    if(hint.reason) return hint;
    const corners=hint.quad.map(([u,v])=>[Math.round((u+left)*10000/iw),Math.round((v+top)*10000/ih)]);
    const surface={quad:corners,polarity:hint.polarity};
    if(!validSurface(surface)) return {reason:'bounds'};
    const xs=corners.map(p=>p[0]),ys=corners.map(p=>p[1]);
    const l=Math.min(...xs),t=Math.min(...ys);
    return {box:[l,t,Math.max(...xs)-l,Math.max(...ys)-t],surface};
  } catch(error) {
    if(error.name==='SecurityError') return {reason:'unreadable'};
    throw error;
  } finally {canvas.width=canvas.height=0;}
}

// A word on separate pieces is one translation, one reading target and
// several independent patches. Never paint the spaces between the pieces.
// A modifier apostrophe stays attached to the preceding letter (e.g. Oʻ).
export function splitTileText(text,count) {
  if(typeof text!=='string' || text.length>128 || !Number.isInteger(count) || count<2 || count>24) return;
  const value=text.trim().normalize('NFC');
  if(!value || !globalThis.Intl?.Segmenter) return;
  const letters=[];
  const apostrophe=/^['‘’ʻʼ]$/u;
  for(const {segment} of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(value)) {
    if(apostrophe.test(segment)) {
      if(!letters.length || apostrophe.test(letters.at(-1).slice(-1))) return;
      letters[letters.length-1]+=segment;
    } else if(/^[\p{L}\p{N}][\p{L}\p{M}\p{N}]*$/u.test(segment)) letters.push(segment);
    else return;
  }
  if(!letters.length || letters.length>2*count) return;
  const chunks=Array(count).fill('');
  let offset=0;
  for(let i=Math.max(0,Math.ceil((count-letters.length)/2));offset<letters.length;i++) {
    const n=letters.length-offset>count-i?2:1;
    chunks[i]=letters.slice(offset,offset+n).join('');
    offset+=n;
  }
  return chunks;
}

const tileFields=new Set(['quad','polarity','inkLimit','fringe','finish']);
export function validTiles(tiles,box=[0,0,10000,10000]) {
  if(!Array.isArray(tiles) || tiles.length<2 || tiles.length>24 || !Array.isArray(box) ||
     box.length!==4 || !box.every(v=>Number.isInteger(v) && v>=0) ||
     box[0]+box[2]>10000 || box[1]+box[3]>10000) return false;
  const bounds=[];
  for(const tile of tiles) {
    if(!validSurface(tile,box) || !tile.polarity || Object.keys(tile).some(key=>!tileFields.has(key))) return false;
    const xs=tile.quad.map(point=>point[0]),ys=tile.quad.map(point=>point[1]);
    const x=Math.min(...xs),y=Math.min(...ys),r=Math.max(...xs),b=Math.max(...ys);
    if(r-x<10 || b-y<10 || tile.quad.some((point,i)=>size(point,tile.quad[(i+1)%4])<10) ||
       bounds.some(([u,v,a,c])=>x<a && r>u && y<c && b>v)) return false;
    bounds.push([x,y,r,b]);
  }
  return true;
}

export function prepareTiles(image,tiles) {
  if(!validTiles(tiles)) return {reason:'box'};
  const iw=image.naturalWidth||image.width,ih=image.naturalHeight||image.height;
  const pts=tiles.flatMap(t=>t.quad);
  const xs=pts.map(p=>Math.round(p[0]*iw/10000)),ys=pts.map(p=>Math.round(p[1]*ih/10000));
  const x=Math.min(...xs),y=Math.min(...ys),width=Math.max(...xs)-x,height=Math.max(...ys)-y;
  if(![iw,ih].every(Number.isSafeInteger) || Math.min(width,height)<6 ||
     Math.max(width,height)>4096 || width*height>maxPixels) return {reason:'size'};
  const parts=[];
  let bytes=0;
  for(const tile of tiles) {
    const part=prepareSurface(image,tile);
    if(part.reason) return {reason:part.reason};
    bytes+=part.patch.byteLength+part.us.byteLength+part.vs.byteLength+part.points.length*8;
    parts.push(part);
  }
  return {tiles:parts,x,y,width,height,bytes};
}

// Fit the entire word before exposing a single patch. Keep all letters
// the same size. An unused cell gets just the restored surface.
export function typesetTiles(group,text,style={}) {
  if(group.reason) return {reason:group.reason};
  const {tiles,x,y,width,height}=group;
  const chunks=splitTileText(text,tiles.length);
  if(!chunks) return {reason:'overflow'};
  const fitted=[];
  const options={minSize:5,...style,align:'center'};
  let size=Infinity,canvas;
  try {
    for(const [i,part] of tiles.entries()) {
      if(!chunks[i]) continue;
      const item=typesetSurface(part,chunks[i],options);
      if(item.reason) return {reason:item.reason,missing:item.missing};
      fitted[i]=item;
      size=Math.min(size,item.size);
    }
    canvas=document.createElement('canvas');
    canvas.width=width;canvas.height=height;
    const ctx=canvas.getContext('2d');
    for(const [i,part] of tiles.entries()) {
      const left=part.x-x,top=part.y-y;
      if(!chunks[i]) {
        ctx.putImageData(new ImageData(part.patch.slice(),part.patchWidth,part.patchHeight),left,top);
        continue;
      }
      let item=fitted[i];
      if(item.size!==size) {
        item.canvas.width=item.canvas.height=0;
        item=fitted[i]=typesetSurface(part,chunks[i],{...options,minSize:size,maxSize:size});
        if(item.reason) return {reason:item.reason,missing:item.missing};
      }
      ctx.drawImage(item.canvas,left,top);
    }
    const result={canvas,x,y,size,chunks};
    canvas=null;
    return result;
  } finally {
    for(const item of fitted) if(item?.canvas) item.canvas.width=item.canvas.height=0;
    if(canvas) canvas.width=canvas.height=0;
  }
}
