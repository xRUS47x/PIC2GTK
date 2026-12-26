'use strict';
/* Local inverse source-over in encoded 8-bit sRGB. No GTK or CSS qualification. */
(function(root){
const LIMIT=262144, clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const rgb=(data,i)=>[data[i],data[i+1],data[i+2]];
const delta=(a,b)=>Math.max(...a.map((v,c)=>Math.abs(v-b[c])));
const med=a=>{const s=a.slice().sort((x,y)=>x-y);return s[Math.floor(s.length/2)];};
const medianRGB=a=>[0,1,2].map(c=>med(a.map(v=>v[c])));
function validate(im,opaque=true){
    if(!im||!Number.isInteger(im.width)||!Number.isInteger(im.height)||im.width<2||im.height<2||
       im.width*im.height>LIMIT||im.width>1024||im.height>1024||im.data?.length!==4*im.width*im.height)
        throw Error('Spatial analysis: 2–1,024 px per axis, max. 262,144 pixels.');
    if(opaque)for(let i=3;i<im.data.length;i+=4)if(im.data[i]!==255)throw Error('Opaque screenshots/background images are required.');
}
function fit(pairs){
    const n=pairs.length, mb=[0,0,0], mo=[0,0,0];
    for(const p of pairs)for(let c=0;c<3;c++){mb[c]+=p.b[c]/n;mo[c]+=p.o[c]/n;}
    let v=0,k=0;
    for(const p of pairs)for(let c=0;c<3;c++){v+=(p.b[c]-mb[c])**2;k+=(p.b[c]-mb[c])*(p.o[c]-mo[c]);}
    const spread=Math.sqrt(v/(3*n));
    if(n<2||spread<24)return null;
    const af=clamp(1-k/v,0,1), a0=Math.round(af*255);
    let best=null;
    // Local quantization refinement of continuous regression, not exhaustive
    // discrete global optimization (manual constant solver remains exact).
    for(let a=Math.max(0,a0-2);a<=Math.min(255,a0+2);a++){
        const color=mb.map((b,c)=>a?clamp(Math.round((255*mo[c]-(255-a)*b)/a),0,255):0);
        let sse=0,max=0;
        for(const p of pairs)for(let c=0;c<3;c++){
            const d=Math.abs(Math.round((a*color[c]+(255-a)*p.b[c])/255)-p.o[c]);sse+=d*d;max=Math.max(max,d);
        }
        if(!best||sse<best.sse||sse===best.sse&&Math.abs(a-af*255)<Math.abs(best.a-af*255))
            best={a,rgb:color,sse,max,spread,rmse:Math.sqrt(sse/(3*n))};
    }
    return best;
}
// A clipped eigen-colour can move the optimum outside the local slope
// neighbourhood. For a small number of grouped screenshot samples, enumerate
// all 256 alpha values and refine each channel near its least-squares solution.
function constrainedProfileFit(pairs,tolerance){
    const first=fit(pairs);
    if(!first||first.max<=tolerance)return first;
    const n=pairs.length,mb=[0,0,0],mo=[0,0,0];
    for(const p of pairs)for(let c=0;c<3;c++){mb[c]+=p.b[c]/n;mo[c]+=p.o[c]/n;}
    let best=first;
    for(let a=0;a<=255;a++){
        let sse=0,max=0;const rgb=[];
        for(let c=0;c<3;c++){
            const mid=a?clamp(Math.round((255*mo[c]-(255-a)*mb[c])/a),0,255):0;
            let chosen=null;
            for(let f=Math.max(0,mid-2);f<=Math.min(255,mid+2);f++){
                let e=0,m=0;for(const p of pairs){const d=Math.abs(Math.round((a*f+(255-a)*p.b[c])/255)-p.o[c]);e+=d*d;m=Math.max(m,d);}
                if(!chosen||e<chosen.e||e===chosen.e&&m<chosen.m)chosen={f,e,m};
            }
            rgb.push(chosen.f);sse+=chosen.e;max=Math.max(max,chosen.m);
        }
        if(sse<best.sse||sse===best.sse&&max<best.max)best={a,rgb,max,sse,spread:first.spread,rmse:Math.sqrt(sse/(3*n))};
    }
    return best;
}
const predict=(f,b)=>b.map((v,c)=>Math.round((f.a*f.rgb[c]+(255-f.a)*v)/255));
function output(w,h){return {width:w,height:h,data:new Uint8ClampedArray(4*w*h),mask:new Uint8ClampedArray(4*w*h),counts:{consistent:0,estimated:0,unknown:0}};}
function put(out,i,f,state){
    if(f)out.data.set([...f.rgb,f.a],i);
    out.mask.set(state==='consistent'?[45,188,115,255]:state==='estimated'?[255,185,40,255]:[227,65,75,255],i);
    out.counts[state]++;
}
function multi(exposures,tolerance=4){
    if(!Array.isArray(exposures)||exposures.length<2||exposures.length>8)throw Error('2–8 aligned captures with known backgrounds are required.');
    const {width:w,height:h}=exposures[0].observed;for(const e of exposures){
        validate(e.observed);if(e.observed.width!==w||e.observed.height!==h)throw Error('Captures must have identical dimensions.');
        if(Array.isArray(e.background)){if(e.background.length!==3||e.background.some(v=>!Number.isInteger(v)||v<0||v>255))throw Error('Invalid background color.');}
        else {validate(e.background);if(e.background.width!==w||e.background.height!==h)throw Error('Background capture must have identical dimensions.');}
    }
    const out=output(w,h);let sse=0,channels=0;
    for(let i=0;i<out.data.length;i+=4){
        const pairs=exposures.map(e=>({b:Array.isArray(e.background)?e.background:rgb(e.background.data,i),o:rgb(e.observed.data,i)}));
        const f=fit(pairs);
        if(!f){put(out,i,null,'unknown');continue;}
        if(f.max>tolerance){put(out,i,null,'unknown');continue;}
        put(out,i,f,'consistent');sse+=f.sse;channels+=3*pairs.length;
    }
    out.rmse=channels?Math.sqrt(sse/channels):null;out.mode='multi';return out;
}
function longest(hits){
    let best=null,s=-1;
    for(let i=0;i<=hits.length;i++){
        if(i<hits.length&&hits[i]){if(s<0)s=i;}
        else if(s>=0){if(!best||i-s>best[1]-best[0])best=[s,i];s=-1;}
    }
    return best;
}
// A sample is an observed pixel linked to an actually exposed reference pixel.
// Medians are reported separately from the marker coordinates.
function grouped(samples,minCount=4){
    const groups=[];
    for(const s of samples){
        let g=groups.find(g=>delta(g.seed,s.b)<=12);
        if(!g){g={seed:s.b,samples:[]};groups.push(g);}
        g.samples.push(s);
    }
    const eligible=groups.filter(g=>g.samples.length>=minCount);
    // Bound the fit workload for busy reference images while keeping colour extremes.
    const chosen=new Set();
    if(eligible.length>32){
        for(let c=0;c<3;c++){
            chosen.add(eligible.reduce((a,g)=>g.seed[c]<a.seed[c]?g:a));
            chosen.add(eligible.reduce((a,g)=>g.seed[c]>a.seed[c]?g:a));
        }
        for(const g of eligible.slice().sort((a,b)=>b.samples.length-a.samples.length)){if(chosen.size>=32)break;chosen.add(g);}
    }else for(const g of eligible)chosen.add(g);
    return [...chosen].map(g=>{
        const b=medianRGB(g.samples.map(s=>s.b)),o=medianRGB(g.samples.map(s=>s.o));
        const mx=med(g.samples.map(s=>s.oCoord.x)),my=med(g.samples.map(s=>s.oCoord.y));
        // Prefer a real representative within the homogeneous region, rather than a border.
        const cost=s=>4*delta(s.o,o)+2*delta(s.b,b)+.025*(Math.abs(s.oCoord.x-mx)+Math.abs(s.oCoord.y-my));
        const s=g.samples.reduce((a,s)=>cost(s)<cost(a)?s:a);
        return {b,o,s,group:g.samples};
    });
}
function markers(pairs,region){
    return pairs.map(p=>({b:p.s.bCoord,o:p.s.oCoord,background:p.b,observed:p.o,
        sampleBackground:p.s.bActual,sampleObserved:p.s.o,referenceImage:!!p.s.referenceImage,estimatedBackground:!!p.s.estimatedBackground,region,count:p.group.length}));
}
const prem=f=>[...f.rgb.map(c=>c*f.a/255),f.a];
const modelError=(a,b)=>Math.max(...prem(a).map((v,k)=>Math.abs(v-prem(b)[k])));
function interpolate(a,b,t){
    const p=prem(a),q=prem(b),v=p.map((n,k)=>n+(q[k]-n)*t);
    return {a:v[3],rgb:v.slice(0,3).map(n=>v[3]?clamp(255*n/v[3],0,255):0)};
}
function gradient(profiles,start,end,maxStops=20,error=1){
    const pts=profiles.filter(p=>p&&p.row>=start&&p.row<end&&!p.provisional);
    if(!pts.length)return null;
    const indexes=new Set([0,pts.length-1]);
    let worst=0;
    for(;;){
        const sorted=[...indexes].sort((a,b)=>a-b);
        worst=0;let pick=-1;
        for(let j=1;j<sorted.length;j++){
            const l=sorted[j-1],r=sorted[j];
            for(let k=l+1;k<r;k++){
                const v=interpolate(pts[l],pts[r],(pts[k].row-pts[l].row)/(pts[r].row-pts[l].row));
                const e=modelError(v,pts[k]);if(e>worst){worst=e;pick=k;}
            }
        }
        if(pick<0||worst<=error||indexes.size>=maxStops)break;
        indexes.add(pick);
    }
    const stops=[...indexes].sort((a,b)=>a-b).map(k=>({...pts[k],position:100*(pts[k].row-start+.5)/(end-start)}));
    return {stops,profileCount:pts.length,maxError:worst,maxStops,requestedError:error,
        missing:end-start-pts.length,approximate:true,start,end};
}
function cssColor(f){return 'rgba('+f.rgb.map(Math.round).join(', ')+', '+(f.a/255).toFixed(6).replace(/0+$/,'').replace(/\.$/,'')+')';}
// Effective RGBA of a measured strip is not the RGBA of the shadow
// painted on top of the fill. Solve source-over in premultiplied space.
const over=(f,b)=>prem(f).map((v,c)=>v+b[c]*(1-f.a/255));
function inverseLayer(samples){
    if(!samples.length)return null;
    let best=null;
    for(let a=0;a<=255;a++){
        const rgb=[0,1,2].map(c=>a?clamp(Math.round(samples.reduce((sum,p)=>sum+p.target[c]-(1-a/255)*p.base[c],0)*255/(a*samples.length)),0,255):0);
        const f={a,rgb};let sse=0,max=0;
        for(const p of samples){const v=over(f,p.base);for(let c=0;c<4;c++){const e=Math.abs(v[c]-p.target[c]);sse+=e*e;max=Math.max(max,e);}}
        if(!best||sse<best.sse-1e-8)best={...f,sse,max,rmse:Math.sqrt(sse/(4*samples.length)),samples:samples.length};
    }
    return best;
}
const edges=['top','right','bottom','left'];
function fillAt(r,x,y){
    const row=r.axis==='rows'?y+r.box.y:x+r.box.x, stops=r.gradient.stops;
    if(row<=stops[0].row)return prem(stops[0]);
    for(let i=1;i<stops.length;i++)if(row<=stops[i].row)return prem(interpolate(stops[i-1],stops[i],(row-stops[i-1].row)/(stops[i].row-stops[i-1].row)));
    return prem(stops.at(-1));
}
function distances(r,x,y){return {top:y,right:r.width-1-x,bottom:r.height-1-y,left:x};}
function covers(r,s,x,y){const d=distances(r,x,y);return s.side==='ring'?Math.min(...Object.values(d))<s.depth:d[s.side]<s.depth;}
function shadowPlan(r){
    const layers=[],missing=[],estimated=[],sides=r.frame;
    const valid=(side,d)=>sides[side].layers[d-1]?.fit||null;
    function base(x,y){let v=fillAt(r,x,y);for(const l of layers)if(covers(r,l,x,y))v=over(l,v);return v;}
    function samples(side,d){
        const f=valid(side,d);if(!f)return [];
        const horizontal=side==='top'||side==='bottom', n=horizontal?r.width:r.height;
        const lo=horizontal?Math.max(sides.left.width,2):Math.max(sides.top.width,2);
        const hi=n-(horizontal?Math.max(sides.right.width,2):Math.max(sides.bottom.width,2));
        if(hi<=lo)return [];
        const out=[];
        for(let i=0;i<Math.min(32,hi-lo);i++){
            const along=lo+Math.floor(i*(hi-lo)/Math.min(32,hi-lo)), cross=side==='top'||side==='left'?d-1:(horizontal?r.height:r.width)-d;
            const x=horizontal?along:cross,y=horizontal?cross:along;
            out.push({base:base(x,y),target:prem(f)});
        }return out;
    }
    let ring=0;
    const maxDepth=Math.max(...edges.map(k=>sides[k].width));
    for(let d=1;d<=maxDepth;d++){
        const fs=edges.map(k=>valid(k,d));
        if(fs.some(f=>!f)||fs.some(f=>fs.some(g=>modelError(f,g)>(d===1?12:1))))break;
        ring=d;
    }
    // Prefer a physical 1 px border for the shared outer contour. This
    // separates its alpha from the inset shadows and avoids painting a
    // darker, less opaque ring over an already more opaque inner layer.
    const border=ring>0&&edges.every(k=>!sides[k].layers[0].provisional||sides[k].layers[0].inferredShared)?
        inverseLayer(edges.map(k=>({base:[0,0,0,0],target:prem(valid(k,1))}))):null;
    const inset=border?1:0;
    for(const k of edges)for(const l of sides[k].layers)if(l.fit&&l.provisional)estimated.push(k+':'+l.depth);
    function add(side,d,ps){
        if(!ps.length){missing.push(side+':'+d);return;}
        const f=inverseLayer(ps);if(f.a)layers.push({side,depth:d,cssDepth:d-inset,...f});
    }
    for(let d=maxDepth;d>ring;d--)for(const k of edges)if(sides[k].width>=d)add(k,d,samples(k,d));
    for(let d=ring;d>inset;d--)add('ring',d,edges.flatMap(k=>samples(k,d)));
    // Keep an explicit complexity bound rather than silently dropping measured layers.
    return {layers,missing,estimated,border,commonOuterLayers:ring,maxError:Math.max(border?.max||0,...layers.map(l=>l.max)),complete:missing.length===0&&estimated.length===0&&layers.length<=16,exportable:layers.length<=16};
}
function measuredBands(profiles){
    const bands=[];
    for(const p of profiles){
        const b=bands.at(-1);
        if(b&&p.row===b.end+1&&modelError(b.fit,p)<1e-8){b.end=p.row;b.profiles.push(p);}
        else bands.push({start:p.row,end:p.row,fit:{rgb:p.rgb,a:p.a},profiles:[p]});
    }
    return bands.map(({profiles,...b})=>({...b,row:profiles[Math.floor(profiles.length/2)].row,points:profiles[Math.floor(profiles.length/2)].points}));
}
// Estimate rounded outer coverage only from corner pixels with measurable
// contrast. This is a geometric hypothesis, not proof of an authored radius.
function cornerRadius(r,observations){
    const maxRadius=Math.min(12,Math.floor(Math.min(r.width,r.height)/4));
    if(maxRadius<2||observations.length<8)return {value:0,support:0,identified:false};
    const coverage=(x,y,radius)=>{
        if(!radius)return 1;
        let n=0;for(let j=0;j<8;j++)for(let i=0;i<8;i++){
            const xx=x+(i+.5)/8,yy=y+(j+.5)/8;
            const dx=Math.max(0,radius-xx,xx-(r.width-radius)),dy=Math.max(0,radius-yy,yy-(r.height-radius));
            if(dx*dx+dy*dy<=radius*radius)n++;
        }return n/64;
    };
    const score=radius=>observations.reduce((s,p)=>s+(coverage(p.x,p.y,radius)-p.coverage)**2,0)/observations.length;
    const baseline=score(0);let value=0,error=baseline;
    for(let d=1;d<=maxRadius;d++){const e=score(d);if(e<error){value=d;error=e;}}
    const identified=value>0&&baseline-error>=.008&&error<baseline*.65;
    return {value:identified?value:0,support:observations.length,identified,error,baseline};
}
function measurementCSS(result,selector='CSS-Node',borderMode='border'){
    if(result?.mode!=='single'||!result.gradient)return '';
    if(!selector.trim()||selector.length>128||/[{};]/.test(selector)||/\/\*|\*\//.test(selector))throw Error('Invalid CSS selector.');
    const g=result.gradient,stops=g.stops;
    const same=stops.every(p=>modelError(p,stops[0])<.001);
    const lines=['/* Analytical estimate, not validated by GTK. */',...(result.background?.estimated?['/* Background extrapolated; color and alpha are model estimates. */']:[]),selector.trim()+' {'];
    const sides=edges.map(k=>result.frame[k]);
    const usable=sides.every(s=>s.width>0&&s.layers.length===s.width&&s.layers.every(p=>p.fit&&!p.provisional&&modelError(p.fit,s.layers[0].fit)<=1));
    const plan=result.shadowPlan||shadowPlan(result);
    const uniform=usable&&sides.every(s=>s.width===sides[0].width&&modelError(s.layers[0].fit,sides[0].layers[0].fit)<.001);
    const convert=borderMode==='shadow'&&(uniform||(!usable&&!!plan.border));
    const borderWidth=uniform?sides[0].width:1;
    const borderPaint=uniform?sides[0].layers[0].fit:plan.border;
    if(borderMode==='shadow'&&!convert&&(usable||plan.border))throw Error('A non-uniform border cannot be exported as a single inset ring.');
    const start=usable?g.start:(result.axis==='rows'?result.box.y:result.box.x)+(plan.border?1:0);
    const length=usable?g.end-g.start:(result.axis==='rows'?result.box.h:result.box.w)-(plan.border?2:0);
    if(!convert&&(usable||plan.border))lines.push('    background-clip: padding-box;');
    if(same)lines.push('    background-color: '+cssColor(stops[0])+';','    background-image: none;');
    else lines.push('    background-color: transparent;','    background-image: linear-gradient('+ (result.axis==='rows'?'180':'90') +'deg,',
        ...stops.map((p,i)=>'        '+cssColor(p)+' '+(100*(p.row-start+.5)/length).toFixed(3).replace(/0+$/,'').replace(/\.$/,'')+'%'+(i===stops.length-1?'':',')),
        '    );');
    if(!convert&&(usable||plan.border))lines.push('    background-origin: padding-box;');
    if(!convert&&!usable&&plan.border)lines.push('    border: 1px solid '+cssColor(plan.border)+';');
    if(!convert&&usable)lines.push('    border-color: '+sides.map(s=>cssColor(s.layers[0].fit)).join(' ')+';');
    if(result.radius?.identified)lines.push('    border-radius: '+result.radius.value+'px;');
    if(!convert&&usable)lines.push('    border-style: solid;','    border-width: '+sides.map(s=>s.width+'px').join(' ')+';');
    else if(convert||(plan.exportable&&plan.layers.length)){
        const shadow=l=>{const d=(l.cssDepth+(convert?borderWidth:0))+'px';return 'inset '+({top:'0 '+d+' 0',right:'-'+d+' 0 0',bottom:'0 -'+d+' 0',left:d+' 0 0',ring:'0 0 0 '+d}[l.side])+' '+cssColor(l);};
        const items=!usable&&plan.exportable?plan.layers.slice().reverse().map(shadow):[];
        if(convert)items.push('inset 0 0 0 '+borderWidth+'px '+cssColor(borderPaint));
        if(items.length)lines.push('    box-shadow:',...items.map((l,i)=>'        '+l+(i+1===items.length?';':',')));
    }
    if(!usable&&(!plan.complete||plan.maxError>8))lines.push('    /* Border can only be partially or approximately inferred from measurements. */');
    lines.push('}');return lines.join('\n');
}

// Background models supply the same coordinate system to the spatial solver.
// All inferred tile phases must have actual, exposed witnesses after crop detection.
const inside=(b,x,y)=>x>=b.x&&x<b.x+b.w&&y>=b.y&&y<b.y+b.h;
const pixel=(im,x,y)=>rgb(im.data,4*(y*im.width+x));
function checkRoi(im,b){
    if(!b||![b.x,b.y,b.w,b.h].every(Number.isInteger)||b.x<0||b.y<0||b.w<6||b.h<6||b.x+b.w>im.width||b.y+b.h>im.height)throw Error('Region is outside the image or smaller than 6 × 6 pixels.');
    return b;
}
function locate(im,at,tolerance,roi=null,partial=false){
    const W=im.width,H=im.height,threshold=Math.max(9,tolerance+3),xs=new Uint32Array(W),ys=new Uint32Array(H),xKnown=new Uint32Array(W),yKnown=new Uint32Array(H),hit=new Uint8Array(W*H);
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
        const b=at(x,y);if(b){xKnown[x]++;yKnown[y]++;if(delta(pixel(im,x,y),b)>threshold){xs[x]++;ys[y]++;hit[y*W+x]=1;}}
    }
    const extent=(counts,known,n)=>{
        const h=Array.from(counts,(v,i)=>v>=Math.max(2,(partial?known[i]:n)*.075));
        if(!partial)return longest(h);
        const first=h.indexOf(true),last=h.lastIndexOf(true);
        return first<0?null:[first,last+1];
    };
    const xr=extent(xs,xKnown,H),yr=extent(ys,yKnown,W);
    if(!roi&&(!xr||!yr))return null;
    const box=roi||{x:xr[0],y:yr[0],w:xr[1]-xr[0],h:yr[1]-yr[0]};
    if(box.w<6||box.h<6)return null;
    let known=0,outside=0,outHits=0,inHits=0,inKnown=0;
    for(let y=0;y<H;y++)for(let x=0;x<W;x++){
        const b=at(x,y),isIn=inside(box,x,y);if(isIn){if(b){inKnown++;inHits+=hit[y*W+x];}}else{outside++;if(b){known++;outHits+=hit[y*W+x];}}
    }
    const area=box.w*box.h;
    if(outside<Math.max(12,W*H*.035)||known<outside*(partial?.45:.94)||inKnown<area*(partial?.45:.98)||outHits>known*.08||inHits<inKnown*.22)return null;
    return {box,outside,known,outsideAgreement:1-outHits/known,insideChanged:inHits/area,score:1-outHits/known+.22*inHits/area};
}
// Autocorrelation of exposed edge lines. Test all candidate lags, not a
// preselected palette or tile size. Require actual contrast and repeats.
function periods(im,horizontal,tol,roi){
    const n=horizontal?im.width:im.height,m=horizontal?im.height:im.width,limit=Math.min(64,Math.floor(n/3)),lines=[];
    const extent=Math.max(2,Math.min(6,Math.floor(m/9)));
    for(let j=0;j<m;j++)if(j<extent||j>=m-extent){
        const values=Array.from({length:n},(_,i)=>horizontal?pixel(im,i,j):pixel(im,j,i));
        const allowed=i=>!roi||!(horizontal?inside(roi,i,j):inside(roi,j,i));
        const avail=values.filter((_,i)=>allowed(i));if(avail.length<n*.35)continue;
        if(!avail.some(v=>delta(v,avail[0])>32))continue;
        lines.push({values,allowed});
    }
    const result=[];
    for(let lag=2;lag<=limit;lag++){
        let best=0,support=0;
        for(const {values,allowed} of lines){
            let count=0,same=0;for(let i=0;i<n-lag;i++)if(allowed(i)&&allowed(i+lag)){count++;if(delta(values[i],values[i+lag])<=Math.max(5,Math.min(14,tol+3)))same++;}
            if(count>=Math.max(12,2*lag)&&same/count>=.92){support++;best=Math.max(best,same/count);}
        }
        if(support&&best>=.94){
            // A harmonic of an already accepted smaller lag is redundant.
            if(!result.some(p=>lag%p.value===0))result.push({value:lag,support,best});
            if(result.length>=3)break;
        }
    }
    return result;
}
function phaseTable(im,pw,ph,include,tol,partial=false){
    const sets=Array.from({length:pw*ph},()=>[]);
    for(let y=0;y<im.height;y++)for(let x=0;x<im.width;x++)if(include(x,y))sets[(y%ph)*pw+x%pw].push({x,y,v:pixel(im,x,y)});
    const entries=[];let total=0,agree=0;
    for(const samples of sets){
        if(!samples.length){if(!partial)return null;entries.push(null);continue;}
        // Bound clustering cost, retain actual sample coordinates.
        const clusters=[];const step=Math.max(1,Math.floor(samples.length/192));
        for(let i=0;i<samples.length;i+=step){const q=samples[i];let c=clusters.find(g=>delta(g.seed,q.v)<=Math.max(6,tol+2));if(!c){c={seed:q.v,items:[]};clusters.push(c);}c.items.push(q);}
        clusters.sort((a,b)=>b.items.length-a.items.length);
        const chosen=clusters[0],v=medianRGB(chosen.items.map(q=>q.v));
        const ref=chosen.items.reduce((a,b)=>delta(b.v,v)<delta(a.v,v)?b:a);
        entries.push({rgb:v,x:ref.x,y:ref.y,actual:ref.v,count:chosen.items.length});
        for(const q of samples){total++;if(delta(q.v,v)<=Math.max(6,tol+2))agree++;}
    }
    return {entries,agreement:agree/total};
}
function tiledField(im,tol,roi){
    const xp=periods(im,true,tol,roi),yp=periods(im,false,tol,roi),W=im.width,H=im.height;
    if(!xp.length||!yp.length)return null;
    let best=null;
    for(const xPeriod of xp)for(const yPeriod of yp){
        const pw=xPeriod.value,ph=yPeriod.value;
        if(pw*ph>4096)continue;
        const idx=(x,y)=>(y%ph)*pw+x%pw;
        const candidates=roi?[{include:(x,y)=>!inside(roi,x,y)}]:[3,5,6,7,8,10,12].filter(d=>d<Math.min(W,H)/3).flatMap(d=>[15,7,11,13,14,5,10].map(mask=>({include:(x,y)=>(!!(mask&1)&&y<d)||(!!(mask&2)&&x>=W-d)||(!!(mask&4)&&y>=H-d)||(!!(mask&8)&&x<d)})));
        for(const c of candidates){
            const tab=phaseTable(im,pw,ph,c.include,tol,true);if(!tab)continue;
            let loc=locate(im,(x,y)=>tab.entries[idx(x,y)]?.rgb,tol,roi,true);if(!loc)continue;
            // Relearn from uncovered pixels, re-detect the actual crop, then
            // recheck a complete tile against the final outside region.
            let final=null,checked=null;
            for(let attempt=0;attempt<3;attempt++){
                final=phaseTable(im,pw,ph,(x,y)=>!inside(loc.box,x,y),tol,true);
                if(!final||final.agreement<.94)break;
                checked=locate(im,(x,y)=>final.entries[idx(x,y)]?.rgb,tol,roi,true);
                if(!checked)break;
                if(JSON.stringify(checked.box)===JSON.stringify(loc.box))break;
                loc=checked;checked=null;
            }
            if(!checked)continue;
            final=phaseTable(im,pw,ph,(x,y)=>!inside(checked.box,x,y),tol);
            if(!final||final.agreement<.94)continue;
            checked=locate(im,(x,y)=>final.entries[idx(x,y)].rgb,tol,checked.box);
            if(!checked)continue;
            const score=checked.score+final.agreement*.1-(pw*ph)*1e-6;
            if(!best||score>best.score){
                const at=(x,y)=>final.entries[idx(x,y)];
                best={score,box:checked.box,at:(x,y)=>at(x,y).rgb,ref:(x,y)=>{const a=at(x,y);return {bCoord:{x:a.x,y:a.y},bActual:a.actual};},
                    metadata:{kind:'tile',periodX:pw,periodY:ph,phaseCount:pw*ph,agreement:final.agreement,outsideAgreement:checked.outsideAgreement,insideChanged:checked.insideChanged},referencePoints:final.entries.map(a=>({x:a.x,y:a.y,rgb:a.actual}))};
            }
            if(best?.metadata.agreement>.998&&best.metadata.outsideAgreement>.998&&best.metadata.insideChanged>.985)return best;
        }
        // Good phase coverage and a strong outside match make harmonics unnecessary.
        if(best?.metadata.agreement>.995&&best.metadata.outsideAgreement>.995)return best;
    }
    return best;
}
function referenceField(im,reference,tol,roi){
    validate(reference);
    if(im.width!==reference.width||im.height!==reference.height)throw Error('Reference image must have exactly the same pixel dimensions.');
    const at=(x,y)=>pixel(reference,x,y),loc=locate(im,at,tol,roi);
    if(!loc)throw Error('No sufficiently aligned reference or separate rectangular overlay detected.');
    return {box:loc.box,at,ref:(x,y)=>({bCoord:{x,y},bActual:at(x,y),referenceImage:true}),referencePoints:[],
        metadata:{kind:'reference',outsideAgreement:loc.outsideAgreement,insideChanged:loc.insideChanged}};
}
// A smooth affine colour plane is a conservative fallback, not general image
// inpainting. Estimate from exposed samples and reject textured boundaries.
function affine(samples,W,H){
    if(samples.length<6)return null;
    const a=Array.from({length:3},()=>Array(6).fill(0));
    for(const p of samples){
        const v=[1,p.x/(W-1),p.y/(H-1)];
        for(let j=0;j<3;j++){for(let k=0;k<3;k++)a[j][k]+=v[j]*v[k];for(let c=0;c<3;c++)a[j][3+c]+=v[j]*p.v[c];}
    }
    for(let i=0;i<3;i++){
        let k=i;for(let j=i+1;j<3;j++)if(Math.abs(a[j][i])>Math.abs(a[k][i]))k=j;
        if(Math.abs(a[k][i])<1e-6)return null;[a[i],a[k]]=[a[k],a[i]];
        const d=a[i][i];a[i]=a[i].map(v=>v/d);
        for(let j=0;j<3;j++)if(j!==i){const d=a[j][i];a[j]=a[j].map((v,k)=>v-d*a[i][k]);}
    }
    return (x,y)=>[0,1,2].map(c=>clamp(Math.round(a[0][3+c]+a[1][3+c]*x/(W-1)+a[2][3+c]*y/(H-1)),0,255));
}
function smoothField(im,tol,roi){
    const W=im.width,H=im.height,border=[],d=3,step=Math.max(1,Math.floor(Math.sqrt(W*H/4096)));
    for(let y=0;y<H;y+=step)for(let x=0;x<W;x+=step)if((roi&&!inside(roi,x,y))||(!roi&&(x<d||x>=W-d||y<d||y>=H-d)))border.push({x,y,v:pixel(im,x,y)});
    if(border.length<24)return null;
    const candidates=[border,...[1,2,4,8].map(mask=>border.filter(p=>!(mask===1&&p.y<d)&&!(mask===2&&p.x>=W-d)&&!(mask===4&&p.y>=H-d)&&!(mask===8&&p.x<d)))];
    let best=null;
    for(const points of candidates){
        const at=affine(points,W,H);if(!at)continue;
        const loc=locate(im,at,tol,roi);if(!loc)continue;
        const outside=[];for(let y=0;y<H;y+=step)for(let x=0;x<W;x+=step)if(!inside(loc.box,x,y))outside.push({x,y,v:pixel(im,x,y)});
        // Fit and validate on disjoint interleaved spatial samples.
        const train=outside.filter((p,i)=>i%3!==0),test=outside.filter((p,i)=>i%3===0),model=affine(train,W,H);
        if(!model||test.length<12)continue;
        const errors=test.map(p=>delta(model(p.x,p.y),p.v)),agreement=errors.filter(e=>e<=Math.max(4,tol)).length/errors.length;
        if(agreement<.95||med(errors)>3)continue;
        const checked=locate(im,model,tol,loc.box);if(!checked)continue;
        if(!best||checked.score>best.score)best={score:checked.score,box:loc.box,at:model,ref:()=>({bCoord:null,bActual:null,estimatedBackground:true}),referencePoints:[],
            metadata:{kind:'smooth',estimated:true,outsideAgreement:checked.outsideAgreement,validationAgreement:agreement,validationMedian:med(errors),insideChanged:checked.insideChanged}};
    }
    return best;
}
// Deterministic robust regression on individual pixels, including backgrounds
// whose colours never repeat. Select inliers before fitting; exclude icons/text
// as model residuals, not as semantically recognized objects.
function robustProfile(samples,tolerance){
    if(samples.length<6)return null;
    const work=samples.length>256?samples.filter((_,i)=>i%Math.ceil(samples.length/256)===0):samples;
    let best=null;
    function score(f){
        if(!f)return;
        const inliers=work.filter(p=>delta(predict(f,p.b),p.o)<=tolerance);
        const e=inliers.reduce((a,p)=>a+delta(predict(f,p.b),p.o),0);
        if(!best||inliers.length>best.inliers.length||inliers.length===best.inliers.length&&e<best.e)best={f,inliers,e};
    }
    score(fit(work));let state=0x75ab1;
    const rand=()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state%work.length;};
    for(let k=0;k<36;k++)score(fit([work[rand()],work[rand()],work[rand()]]));
    if(!best||best.inliers.length<work.length*.58)return null;
    const first=fit(best.inliers);if(first)score(first);
    const inliers=samples.filter(p=>delta(predict(best.f,p.b),p.o)<=tolerance);
    if(inliers.length<samples.length*.58)return null;
    const f=fit(inliers)||best.f;
    const accepted=samples.filter(p=>delta(predict(f,p.b),p.o)<=tolerance);
    if(accepted.length<samples.length*.58||f.spread<24)return null;
    // Show spatially distributed actual measurement pairs; no fake coordinates
    // for an extrapolated background.
    const chosen=new Set();
    for(let c=0;c<3;c++){chosen.add(accepted.reduce((a,b)=>a.b[c]<b.b[c]?a:b));chosen.add(accepted.reduce((a,b)=>a.b[c]>b.b[c]?a:b));}
    for(let i=0;i<Math.min(8,accepted.length);i++)chosen.add(accepted[Math.floor(i*accepted.length/Math.min(8,accepted.length))]);
    const pairs=[...chosen].map(s=>({b:s.b,o:s.o,s,group:[s]}));
    return {f:{...f,max:Math.max(...accepted.map(p=>delta(predict(f,p.b),p.o)))},pairs,support:accepted.length/samples.length};
}

function single(image,options={}){
    validate(image);
    const {reference=null,roi=null,tolerance=8}=options;
    if(roi)checkRoi(image,roi);
    if(reference)return spatialSingle(image,{...options,field:referenceField(image,reference,tolerance,roi)});
    const errors=[];
    // The old specialist remains a fallback, not the general background model.
    let tile=null;
    try{tile=tiledField(image,tolerance,roi);}catch(e){errors.push(e.message);}
    if(tile)try{return spatialSingle(image,{...options,field:tile});}catch(e){errors.push('Tile: '+e.message);}
    const smooth=options.objectiveOnly?null:smoothField(image,tolerance,roi);
    if(smooth)try{
        const r=spatialSingle(image,{...options,field:smooth});
        r.background.modelConsistent=r.counts.consistent;
        for(let i=0;i<r.mask.length;i+=4)if(r.mask[i]===45)r.mask.set([255,185,40,255],i);
        r.counts.estimated+=r.counts.consistent;r.counts.consistent=0;return r;
    }catch(e){errors.push('Smooth background: '+e.message);}
    try{return spatialSingle(image,options);}catch(e){errors.push('Strips: '+e.message);}
    throw Error('Background cannot be determined reliably. Use an uncovered reference or multi-image mode. '+errors.join(' / '));
}
function spatialSingle(image,{axis='auto',roi=null,tolerance=8,maxStops=32,gradientError=1,field=null,objectiveOnly=false}={}){
    validate(image);
    if(!Number.isInteger(maxStops)||maxStops<2||maxStops>64||!Number.isFinite(gradientError)||gradientError<0||gradientError>20)throw Error('Invalid gradient parameters.');
    if(axis==='auto'){
        const candidates=[],errors=[];
        for(const candidate of ['rows','columns'])try{candidates.push(spatialSingle(image,{axis:candidate,roi,tolerance,maxStops,gradientError,field,objectiveOnly}));}catch(e){errors.push(e.message);}
        if(!candidates.length)throw Error('No unambiguous strip analysis: '+errors.join(' / '));
        // Compare supported proportions (rather than absolute crop size).
        candidates.sort((a,b)=>b.counts.consistent/(b.width*b.height)-a.counts.consistent/(a.width*a.height));
        if(candidates.length>1){
            const [a,b]=candidates;
            const score=r=>r.counts.consistent/(r.width*r.height);
            if(Math.abs(score(a)-score(b))<.05){if(!field)throw Error('Both profile directions are similarly plausible. Please select the profile direction explicitly.'); candidates.sort((a,b)=>b.counts.consistent/(b.width*b.height)-a.counts.consistent/(a.width*a.height)||a.gradient.maxError-b.gradient.maxError);}
        }
        return candidates[0];
    }
    const W=image.width,H=image.height;
    if(!['rows','columns'].includes(axis))throw Error('Invalid profile axis.');
    const transpose=axis==='columns', w=transpose?H:W,h=transpose?W:H;
    const coord=(x,y)=>transpose?{x:y,y:x}:{x,y};
    const pix=(x,y)=>{const p=coord(x,y);return rgb(image.data,4*(p.y*W+p.x));};
    if(w<12||h<12)throw Error('At least 12 × 12 pixels required for automatic strip analysis.');
    const resolved=field?.box||roi;
    let box=resolved?(transpose?{x:resolved.y,y:resolved.x,w:resolved.h,h:resolved.w}:resolved):null;
    if(!field&&box&&(![box.x,box.y,box.w,box.h].every(Number.isInteger)||box.x<0||box.y<3||box.w<6||box.h<3||box.x+box.w>w||box.y+box.h>h-3))
        throw Error('Region requires at least 3 uncovered pixel rows before and after the overlay (along the profile direction).');
    let band,y0,y1,templates,reference,side,edge,threshold;const rows=[];
    if(field){
        side=Math.max(3,Math.floor(w*.08));threshold=Math.max(15,tolerance+5);
        for(let y=0;y<h;y++)rows.push({t:0,valid:true,diffs:Array.from({length:w},(_,x)=>{const q=coord(x,y);return delta(pix(x,y),field.at(q.x,q.y));})});
    }else{
    band=Math.min(5,Math.floor(h/10),box?Math.min(box.y,h-box.y-box.h):5);
    y0=box?box.y-band:0,y1=box?box.y+box.h:h-band;
    templates=[y0,y1].map(y=>Array.from({length:w},(_,x)=>medianRGB(Array.from({length:band},(_,j)=>pix(x,y+j)))));
    reference=[y0+Math.floor(band/2),y1+Math.floor(band/2)];
    // Reject unstable reference bands: compression noise tolerated, busy imagery not.
    for(let t=0;t<2;t++){
        let stable=0;
        for(let x=0;x<w;x++)if(Array.from({length:band},(_,j)=>delta(pix(x,(t?y1:y0)+j),templates[t][x])).every(d=>d<=12))stable++;
        if(stable<w*.8)throw Error('Uncovered edge strips are not stable. Specify a region or use multi-image mode.');
    }
    side=Math.max(3,Math.floor(w*.08)), edge=[Array.from({length:side},(_,i)=>i),Array.from({length:side},(_,i)=>w-side+i)];
    threshold=Math.max(15,tolerance+5);
    for(let y=0;y<h;y++){
        const s=templates.map(t=>Math.min(...edge.map(xs=>med(xs.map(x=>delta(pix(x,y),t[x]))))));
        // Distinct backgrounds require an exposed witness strip. Ties are
        // permitted only when templates agree across the actual measurement domain.
        let t=s[0]<=s[1]?0:1;
        if(Math.abs(s[0]-s[1])<3&&s[t]<=12){
            const scores=templates.map(a=>Array.from({length:w},(_,x)=>delta(pix(x,y),a[x])).filter(d=>d<=12).length);
            if(scores[1]>scores[0])t=1;
        }
        const ambiguous=Math.abs(s[0]-s[1])<3&&templates[0].some((v,x)=>delta(v,templates[1][x])>12);
        // If both templates could explain the witness, no spatial inference.
        rows.push({t,valid:s[t]<=12&&!ambiguous,diffs:templates[t].map((v,x)=>delta(pix(x,y),v))});
    }
    }
    if(!box){
        const yr=longest(rows.map((r,y)=>y>=band&&y<h-band&&r.valid&&r.diffs.filter(d=>d>=threshold).length>=Math.max(4,w*.08)));
        if(!yr)throw Error('No unambiguous overlay found. Use uncovered contrast strips or multi-image mode.');
        const counts=Array(w).fill(0);
        for(let y=yr[0];y<yr[1];y++)for(let x=0;x<w;x++)if(rows[y].diffs[x]>=threshold)counts[x]++;
        const xs=counts.map((n,x)=>n>=Math.max(2,(yr[1]-yr[0])*.12)?x:-1).filter(x=>x>=0);
        if(!xs.length)throw Error('Overlay width cannot be determined.');
        box={x:xs[0],y:yr[0],w:xs.at(-1)-xs[0]+1,h:yr[1]-yr[0]};
    }
    if(box.w<6||box.h<3||!field&&box.w>=w-side/2)throw Error('Overlay is not sufficiently separated from uncovered background.');
    const out=output(transpose?box.h:box.w,transpose?box.w:box.h), profiles=[], points=[];
    const bAt=(x,y)=>{if(field){const q=coord(x,y);return field.at(q.x,q.y);}return templates[rows[y].t][x];};
    if(objectiveOnly){
        // A good broad-tolerance rectangular segmentation is not sufficient
        // evidence for using the estimated background as a fixed RGB target.
        let free=0,agree=0;
        for(let y=0;y<h;y++)for(let x=0;x<w;x++)if(!inside(box,x,y)){
            free++;if(rows[y].valid&&delta(pix(x,y),bAt(x,y))<=3)agree++;
        }
        if(free<12||agree/free<.97)throw Error('Uncovered background does not match the model closely enough. An uncovered reference is recommended.');
    }
    function refPoint(x,y){
        if(field){const q=coord(x,y);return field.ref(q.x,q.y);}
        const t=rows[y].t, base=t?y1:y0, b=templates[t][x];
        let by=reference[t];
        for(let j=base;j<base+band;j++)if(delta(pix(x,j),b)<delta(pix(x,by),b))by=j;
        return {bCoord:coord(x,by),bActual:pix(x,by)};
    }
    function sample(x,y){return {b:bAt(x,y),o:pix(x,y),oCoord:coord(x,y),...refPoint(x,y)};}
    const stableX=(x,y)=>field||x>=2&&x<w-2&&[-2,-1,1,2].every(d=>delta(bAt(x,y),bAt(x+d,y))<=12);
    function profile(y,left=2,right=2){
        if(!rows[y].valid)return null;
        const samples=[];
        for(let x=box.x+left;x<box.x+box.w-right;x++)if(stableX(x,y))samples.push(sample(x,y));
        const robust=field?robustProfile(samples,tolerance):null;
        const pairs=field?(robust?.pairs||[]):grouped(samples), f=field?robust?.f:constrainedProfileFit(pairs,tolerance);
        if(!f||f.max>tolerance+4||f.a===0&&rows[y].diffs.filter(d=>d>=threshold).length>4)return null;
        return {row:y,a:f.a,rgb:f.rgb,max:f.max,spread:f.spread,provisional:f.max>tolerance,points:markers(pairs,'fill')};
    }
    for(let y=box.y;y<box.y+box.h;y++)profiles.push(profile(y));
    const valid=profiles.filter(p=>p&&!p.provisional);
    if(valid.length<Math.max(2,box.h*.5))throw Error('Too few consistent profiles. Overlay cannot be determined as a simple strip composition.');
    // Find contiguous edge layers by the discontinuity towards the interior.
    // Corners and the first/last rows do not take part in the side measurement.
    const depthLimit=Math.max(1,Math.min(8,Math.floor(box.h*.18)));
    function endWidth(reverse){
        const p=reverse?profiles.slice().reverse():profiles, limit=Math.min(depthLimit,p.length-2);
        let width=0,best=0;
        for(let d=1;d<=limit;d++){
            const a=p[d-1],b=p[d];
            if(!a||!b)continue;
            const score=modelError(a,b);
            if(score>Math.max(10,tolerance+3)&&(field||score>best)){best=score;width=d;}
        }
        // A rejected boundary row can still be a distinct candidate, but cannot certify its RGBA.
        return width;
    }
    let top=endWidth(false),bottom=endWidth(true);
    if(top+bottom>=box.h-2){top=0;bottom=0;}
    const start=box.y+top,end=box.y+box.h-bottom;
    function sideWidth(right){
        const limit=Math.max(1,Math.min(8,Math.floor(box.w*.15)));let width=0;
        for(let d=0;d<limit;d++){
            const x=right?box.x+box.w-1-d:box.x+d, errors=[];
            for(let y=start+1;y<end-1;y++){
                const f=profiles[y-box.y];if(f&&!f.provisional&&rows[y].valid){
                    const b=bAt(x,y);errors.push({b,e:delta(predict(f,b),pix(x,y))});
                }
            }
            // Saturated white can hide a border that is obvious over black.
            // Test the robust residual separately for each background class,
            // including the less frequent class after a checker transition.
            const classes=[];
            for(const e of errors){let g=classes.find(g=>delta(g.b,e.b)<=12);if(!g){g={b:e.b,values:[]};classes.push(g);}g.values.push(e.e);}
            const scores=classes.filter(g=>g.values.length>=Math.max(4,errors.length*.06)).map(g=>med(g.values));
            if(field){if(!errors.length||med(errors.map(e=>e.e))<=Math.max(5,tolerance)&&(!scores.length||Math.max(...scores)<=Math.max(5,tolerance)))break;}else if(!scores.length||Math.max(...scores)<=Math.max(5,tolerance))break;
            width=d+1;
        }
        return width;
    }
    const left=sideWidth(false),right=sideWidth(true);
    // Refit interior without measured side layers. A 2 px guard protects JPEG/WebP
    // transitions and rounded corners even if no contrasting side was detected.
    for(let y=start;y<end;y++)profiles[y-box.y]=profile(y,Math.max(2,left),Math.max(2,right));
    const frame={};
    function edgeRows(side,depth){
        const layers=[];
        for(let d=0;d<depth;d++){
            const y=side==='top'?box.y+d:box.y+box.h-1-d,p=profiles[y-box.y];
            layers.push({depth:d+1,fit:p?{a:p.a,rgb:p.rgb,max:p.max,spread:p.spread}:null,
                provisional:!p||p.provisional,points:(p?.points||[]).map(q=>({...q,region:side,estimated:!!p?.provisional}))});
        }
        return {width:depth,layers};
    }
    function edgeCols(side,depth){
        const layers=[];
        for(let d=0;d<depth;d++){
            const x=side==='left'?box.x+d:box.x+box.w-1-d, samples=[];
            // Pool only along this single physical side and depth. Distinct B values
            // must actually occur on that side; no borrowing from an opposite edge.
            for(let y=start+2;y<end-2;y++){
                if(rows[y].valid&&rows[y-1].t===rows[y].t&&rows[y+1].t===rows[y].t)samples.push(sample(x,y));
            }
            const robust=field?robustProfile(samples,tolerance):null;
            const pairs=field?(robust?.pairs||[]):grouped(samples,3),f=field?robust?.f:constrainedProfileFit(pairs,tolerance);
            const support=f&&samples.length?samples.filter(s=>delta(predict(f,s.b),s.o)<=tolerance).length/samples.length:0;
            const accepted=f&&f.max<=tolerance+4&&support>=.5&&pairs.length>=2;
            layers.push({depth:d+1,fit:accepted?f:null,provisional:!accepted||f.max>tolerance||support<.9,
                support,candidateMax:f?.max??null,backgroundGroups:pairs.length,points:markers(pairs,side).map(p=>({...p,unresolved:!accepted,estimated:!!accepted&&(f.max>tolerance||support<.9)})),reason:accepted?'Shared constant edge profile':'Insufficient consistent contrast along this edge'});
        }
        return {width:depth,layers};
    }
    const oriented={top:edgeRows('top',top),bottom:edgeRows('bottom',bottom),left:edgeCols('left',left),right:edgeCols('right',right)};
    const names=transpose?{top:'left',bottom:'right',left:'top',right:'bottom'}:{top:'top',bottom:'bottom',left:'left',right:'right'};
    for(const [k,v] of Object.entries(oriented)){
        frame[names[k]]=v;
        for(const layer of v.layers)for(const p of layer.points)p.region=names[k];
    }
    if(field){
        // A phase can expose insufficient contrast along one fixed side
        // (e.g. the same green pixel in both halves of a tile). Three agreeing
        // sides plus compatible observations support a shared-border hypothesis,
        // never an independently measured fourth side.
        for(let d=0;d<Math.min(...Object.values(oriented).map(k=>k.width));d++){
            const valid=Object.values(oriented).map(k=>k.layers[d]).filter(l=>l.fit&&!l.provisional);
            if(valid.length!==3||valid.some(l=>valid.some(q=>modelError(l.fit,q.fit)>3)))continue;
            const candidate=valid[0].fit;
            for(const [side,v] of Object.entries(oriented)){
                const layer=v.layers[d];if(layer.fit)continue;
                const horizontal=side==='top'||side==='bottom',fits=[];
                for(let z=horizontal?box.x+left+1:start+1;z<(horizontal?box.x+box.w-right-1:end-1);z++){
                    const x=horizontal?z:side==='left'?box.x+d:box.x+box.w-1-d;
                    const y=horizontal?(side==='top'?box.y+d:box.y+box.h-1-d):z;
                    fits.push(delta(predict(candidate,bAt(x,y)),pix(x,y)));
                }
                if(fits.length>=6&&fits.filter(e=>e<=tolerance).length/fits.length>=.95){
                    layer.fit={...candidate};layer.inferredShared=true;layer.provisional=true;layer.support=fits.filter(e=>e<=tolerance).length/fits.length;
                    layer.reason='Shared edge layer estimated from three sides and checked on this side; not an independent alpha measurement.';
                }
            }
        }
    }
    const innerProfiles=profiles.filter(p=>p&&p.row>=start&&p.row<end&&!p.provisional);
    if(innerProfiles.length<2)throw Error('Interior cannot be determined reliably.');
    const g=gradient(profiles,start,end,maxStops,gradientError);
    // Every measured interior profile is retained. The displayed sample rows are
    // a uniform coverage of the interior plus each adaptive gradient stop.
    const shown=new Set(g.stops.map(p=>p.row));
    while(shown.size<Math.min(maxStops,innerProfiles.length)){
        const distance=p=>Math.min(...[...shown].map(y=>Math.abs(p.row-y)));
        const pick=innerProfiles.filter(p=>!shown.has(p.row)).reduce((a,p)=>distance(p)>distance(a)?p:a);
        shown.add(pick.row);
    }
    for(const p of innerProfiles)if(shown.has(p.row))points.push(...p.points);
    for(const side of Object.values(frame))for(const layer of side.layers)points.push(...layer.points);
    const allPoints=[...profiles.filter(p=>p&&p.row>=start&&p.row<end).flatMap(p=>p.points.map(q=>({...q,estimated:!!p.provisional}))),...Object.values(frame).flatMap(s=>s.layers.flatMap(l=>l.points))];
    const deviations=[],cornerSamples=[];
    const backgroundRGB=objectiveOnly?new Uint8Array(3*out.width*out.height):null;
    for(let y=box.y;y<box.y+box.h;y++)for(let x=box.x;x<box.x+box.w;x++){
        const ox=transpose?y-box.y:x-box.x,oy=transpose?x-box.x:y-box.y,i=4*(oy*out.width+ox);
        const row=profiles[y-box.y], l=x-box.x,r=box.x+box.w-1-x;
        const horizontal=y<start||y>=end,vertical=l<left||r<right;
        let f=row,uncertain=!!row?.provisional;
        if(vertical&&!horizontal){
            const layer=l<left?oriented.left.layers[l]:oriented.right.layers[r];
            f=layer?.fit;uncertain=!!layer?.provisional;
        }
        // At intersecting edges the layer order and antialias coverage cannot be
        // independently inferred. Preserve the row model only as an estimate.
        if(horizontal&&vertical)uncertain=true;
        if(backgroundRGB)backgroundRGB.set(bAt(x,y),3*(oy*out.width+ox));
        const state=!f||!rows[y].valid?'unknown':uncertain||(!horizontal&&!vertical&&(l<2||r<2))||delta(predict(f,bAt(x,y)),pix(x,y))>tolerance?'estimated':'consistent';
        put(out,i,state==='unknown'?null:f,state);
        if(!horizontal&&!vertical&&(!f||!rows[y].valid||delta(predict(f,bAt(x,y)),pix(x,y))>tolerance))deviations.push(oy*out.width+ox);
        const cornerLimit=Math.min(12,Math.floor(Math.min(out.width,out.height)/4));
        if(f&&rows[y].valid&&Math.min(ox,out.width-1-ox)<cornerLimit&&Math.min(oy,out.height-1-oy)<cornerLimit){
            const b=bAt(x,y),o=pix(x,y),full=predict(f,b),v=full.map((n,c)=>n-b[c]);
            const den=v.reduce((s,n)=>s+n*n,0);
            if(den>900)cornerSamples.push({x:ox,y:oy,coverage:clamp(v.reduce((s,n,c)=>s+n*(o[c]-b[c]),0)/den,0,1)});
        }
    }
    // Draw the actual free reference regions (only stable, exposed pixels in the two bands).
    const regions=[];
    if(!field)for(let t=0;t<2;t++){
        const yy=t?y1:y0;let x=0;
        while(x<w){
            const b=templates[t][x];let z=x+1;while(z<w&&delta(b,templates[t][z])<=12)z++;
            if(z-x>=5){
                const p=coord(x,yy);regions.push({x:p.x,y:p.y,w:transpose?band:z-x,h:transpose?z-x:band,rgb:b});
            }
            x=z;
        }
    }
    out.mode='single';out.axis=axis;out.box=transpose?{x:box.y,y:box.x,w:box.h,h:box.w}:box;
    const inner={x:box.x+left,y:start,w:box.w-left-right,h:end-start};
    out.inner=transpose?{x:inner.y,y:inner.x,w:inner.h,h:inner.w}:inner;
    out.frame=frame;out.gradient=g;out.regions=regions;out.profiles=profiles;out.points=points;out.allPoints=allPoints;
    out.background=field?.metadata||{kind:'stripes'};
    out.referencePoints=field?field.referencePoints:regions.flatMap(r=>{
        const contained=allPoints.filter(p=>p.b.x>=r.x&&p.b.x<r.x+r.w&&p.b.y>=r.y&&p.b.y<r.y+r.h);
        if(!contained.length)return [];
        const cost=p=>Math.abs(p.b.x-(r.x+r.w/2))+Math.abs(p.b.y-(r.y+r.h/2));
        const p=contained.reduce((a,p)=>cost(p)<cost(a)?p:a);
        return [{...p.b,rgb:p.sampleBackground}];
    });
    out.alphaRange=[Math.min(...innerProfiles.map(p=>p.a)),Math.max(...innerProfiles.map(p=>p.a))];
    out.bands=measuredBands(innerProfiles);
    out.deviations=deviations.sort((a,b)=>a-b);
    if(backgroundRGB)out.backgroundRGB=backgroundRGB;
    out.shadowPlan=shadowPlan(out);
    out.radius=cornerRadius(out,cornerSamples);
    if(!roi&&out.counts.consistent<.5*out.width*out.height)throw Error('Insufficient spatial model coverage. Specify a region or use multi-image mode.');
    out.rmse=null;return out;
}

// Build the fixed observation objective for the normal PNG/CSS workflow.
function overlayInput(image,reference=null){
    const r=single(image,{reference,objectiveOnly:true,maxStops:5,gradientError:1,tolerance:8});
    if(!r.backgroundRGB||!['tile','stripes','reference'].includes(r.background.kind))throw Error('No reliable background. Select an uncovered reference of the same region.');
    const excluded=new Set(r.deviations),mask=new Uint8Array(r.width*r.height);
    for(let i=0;i<mask.length;i++)mask[i]=excluded.has(i)||r.mask[4*i]===227?0:r.mask[4*i]===45?2:1;
    const valid=mask.filter(x=>x>0).length, anchored=mask.filter(x=>x===2).length;
    if(valid<Math.max(12,Math.ceil(mask.length/2))||anchored<Math.max(8,Math.ceil(mask.length/2)))throw Error('Too few reliable overlay measurement pixels. An uncovered reference or better region is required.');
    // Approximate the analytical model within existing production limits:
    // 5 stops, >=8% spacing, 3 shadows. Merge a four-sided same-depth ring
    // as a starting hypothesis, never as an assertion of authored CSS.
    const plan=r.shadowPlan, g=r.gradient, stops=g.stops;
    const origin=(r.axis==='rows'?r.box.y:r.box.x)+(plan.border?1:0);
    const length=(r.axis==='rows'?r.height:r.width)-(plan.border?2:0);
    const pts=stops.map(p=>({p:clamp(100*(p.row-origin+.5)/length,0,100),f:p}));
    const selected=[pts[0]];
    for(let i=1;i<pts.length-1;i++)if(pts[i].p-selected.at(-1).p>=8&&pts.at(-1).p-pts[i].p>=8)selected.push(pts[i]);
    if(pts.at(-1).p-selected.at(-1).p>=8)selected.push(pts.at(-1));
    const same=selected.length<2||selected.every(p=>modelError(p.f,selected[0].f)<.001);
    const lines=['CSS-Node {'];
    if(same)lines.push('    background-color: '+cssColor(selected[0].f)+';');
    else lines.push('    background-color: transparent;','    background-image: linear-gradient('+ (r.axis==='rows'?'180':'90')+'deg, '+selected.map(p=>cssColor(p.f)+' '+p.p.toFixed(5)+'%').join(', ')+');');
    if(plan.border)lines.push('    border: 1px solid '+cssColor(plan.border)+';');
    if(r.radius?.identified)lines.push('    border-radius: '+(100*r.radius.value/r.width).toFixed(6)+'% / '+(100*r.radius.value/r.height).toFixed(6)+'%;');
    let layers=plan.layers.filter(l=>l.cssDepth>0&&l.cssDepth<=8);
    if(layers.length>3){
        const groups=new Map();
        for(const l of layers){const list=groups.get(l.cssDepth)||[];list.push(l);groups.set(l.cssDepth,list);}
        layers=[...groups].flatMap(([depth,ls])=>ls.length===4&&edges.every(e=>ls.some(l=>l.side===e))?
          [{side:'ring',cssDepth:depth,a:med(ls.map(l=>l.a)),rgb:medianRGB(ls.map(l=>l.rgb))}]:ls).slice(0,3);
    }
    const shadow=l=>{const d=l.cssDepth+'px';return 'inset '+({top:'0 '+d+' 0',right:'-'+d+' 0 0',bottom:'0 -'+d+' 0',left:d+' 0 0',ring:'0 0 0 '+d}[l.side])+' '+cssColor(l);};
    if(layers.length)lines.push('    box-shadow: '+layers.slice().reverse().map(shadow).join(', ')+';');
    const seed=lines.concat('}').join('\n');
    return {result:r,mask,seed,valid,anchored};
}

// Exact straight RGBA export (PNG filter 0, zlib stored blocks).
// Avoid canvas premultiplication changing low-alpha RGB during PNG export.
function png(im){
    validate(im,false);
    const raw=new Uint8Array((im.width*4+1)*im.height);
    for(let y=0;y<im.height;y++)raw.set(im.data.subarray(y*im.width*4,(y+1)*im.width*4),y*(im.width*4+1)+1);
    const u32=n=>Uint8Array.of(n>>>24,n>>>16&255,n>>>8&255,n&255);
    const cat=parts=>{const out=new Uint8Array(parts.reduce((s,p)=>s+p.length,0));let at=0;for(const p of parts){out.set(p,at);at+=p.length;}return out;};
    const table=Uint32Array.from({length:256},(_,i)=>{let n=i;for(let j=0;j<8;j++)n=n&1?0xedb88320^(n>>>1):n>>>1;return n>>>0;});
    const chunk=(type,data)=>{const bytes=cat([Uint8Array.from(type,c=>c.charCodeAt(0)),data]);let crc=0xffffffff;for(const b of bytes)crc=(crc>>>8)^table[(crc^b)&255];return cat([u32(data.length),bytes,u32((crc^0xffffffff)>>>0)]);};
    let aa=1,bb=0;for(const x of raw){aa=(aa+x)%65521;bb=(bb+aa)%65521;}
    const blocks=[Uint8Array.of(0x78,0x01)];
    for(let p=0;p<raw.length;p+=65535){const len=Math.min(65535,raw.length-p);blocks.push(Uint8Array.of(p+len===raw.length?1:0,len&255,len>>>8,~len&255,(~len>>>8)&255),raw.subarray(p,p+len));}
    blocks.push(u32((bb<<16)|aa));
    return cat([Uint8Array.of(137,80,78,71,13,10,26,10),chunk('IHDR',cat([u32(im.width),u32(im.height),Uint8Array.of(8,6,0,0,0)])),chunk('IDAT',cat(blocks)),chunk('IEND',new Uint8Array())]);
}
const api={single,multi,fit,png,overlayInput,gradient,measurementCSS,inverseLayer,cornerRadius,measuredBands,shadowPlan,tiledField,referenceField,smoothField,LIMIT};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.PIC2GTKSpatial=api;
})(typeof globalThis!=='undefined'?globalThis:this);
