'use strict';
const assert=require('node:assert/strict'),zlib=require('node:zlib'),fs=require('node:fs'),vm=require('node:vm');
const {single,multi,fit,png,overlayInput,measurementCSS,gradient,inverseLayer,cornerRadius,measuredBands}=require('../../pic2gtk/web/spatial-core.js');
const blend=(b,f,a)=>b.map((v,c)=>Math.round((a*f[c]+(255-a)*v)/255));
function image(w,h,fun){return {width:w,height:h,data:Uint8ClampedArray.from(Array.from({length:w*h},(_,i)=>[...fun(i%w,Math.floor(i/w)),255]).flat())};}
const W=96,H=72,rect={x:5,y:8,w:76,h:56};
function background(x,y){const n=x<25?0:x<50?128:x<75?255:0;return Array(3).fill(y>=48?255-n:n);}
const foreground=(x,y)=>[210-Math.floor(y/3),225,250],opacity=(x,y)=>y===8||y===63?170:105;
const screenshot=image(W,H,(x,y)=>{
    const b=background(x,y);
    if(x<rect.x||x>=rect.x+rect.w||y<rect.y||y>=rect.y+rect.h)return b;
    if(x>=13&&x<21&&y>=31&&y<40)return [15,30,220]; // icon occlusion, not a training reference
    return blend(b,foreground(x,y),opacity(x,y));
});
const s=single(screenshot);
assert.deepEqual(s.box,rect);assert.equal(s.counts.unknown,0);assert.ok(s.counts.estimated>=72);
assert.ok(s.counts.consistent>s.width*s.height*.8);assert.ok(s.points.length>=12);
assert.ok(s.profiles.filter(Boolean).every(p=>Math.abs(p.a-opacity(0,p.row))<=1));
assert.ok(s.profiles.filter(Boolean).every(p=>p.points.every(q=>q.o.x<13||q.o.x>=21||q.o.y<31||q.o.y>=40)));
const transposed=image(H,W,(x,y)=>Array.from(screenshot.data.subarray(4*(x*W+y),4*(x*W+y)+3)));
const t=single(transposed,{axis:'columns'});assert.deepEqual(t.box,{x:rect.y,y:rect.x,w:rect.h,h:rect.w});
assert.deepEqual(t.counts,s.counts);
assert.deepEqual(single(screenshot,{roi:rect}).box,rect);
assert.throws(()=>single(image(50,50,()=>[100,100,100])),/overlay/i);
// Two distinct physical edge layers, including edges hidden on white until
// the background switches. Interior is a vertical gradient; icon is an outlier.
const framed=image(W,H,(x,y)=>{
    const b=background(x,y);
    if(x<rect.x||x>=rect.x+rect.w||y<rect.y||y>=rect.y+rect.h)return b;
    const dx=Math.min(x-rect.x,rect.x+rect.w-1-x),dy=Math.min(y-rect.y,rect.y+rect.h-1-y);
    if(Math.min(dx,dy)===0)return blend(b,[150,180,210],175);
    if(Math.min(dx,dy)===1)return blend(b,[235,245,255],168);
    if(x>=13&&x<21&&y>=31&&y<40)return [15,30,220];
    return blend(b,[244-Math.round(35*(y-10)/51),249-Math.round(20*(y-10)/51),255],104);
});
const f=single(framed,{maxStops:20,gradientError:1});
assert.deepEqual(f.inner,{x:7,y:10,w:72,h:52});
for(const k of ['top','right','bottom','left']){
    assert.equal(f.frame[k].width,2,k);
    assert.ok(f.frame[k].layers.every(p=>p.fit&&!p.provisional),k);
    assert.ok(Math.abs(f.frame[k].layers[0].fit.a-175)<=2,k);
    assert.ok(Math.abs(f.frame[k].layers[1].fit.a-168)<=2,k);
    assert.ok(f.frame[k].layers[0].points.every(p=>p.region===k),k);
}
assert.equal(f.gradient.profileCount,52);
assert.ok(f.gradient.stops.length>=2&&f.gradient.stops.length<=20);
assert.ok(f.points.some(p=>p.region==='fill')&&f.points.some(p=>p.region==='left'));
assert.ok(f.allPoints.length>f.points.length&&f.referencePoints.length>=3);
for(const p of f.allPoints){
    assert.ok(p.b.y<rect.y||p.b.y>=rect.y+rect.h,'reference outside overlay');
    assert.ok(p.o.x>=rect.x&&p.o.x<rect.x+rect.w&&p.o.y>=rect.y&&p.o.y<rect.y+rect.h,'measurement inside overlay');
    if(p.region==='fill')assert.ok(p.o.y>=f.inner.y&&p.o.y<f.inner.y+f.inner.h);
}
assert.match(measurementCSS(f,'.custom'),/\.custom \{/);
assert.match(measurementCSS(f),/box-shadow:/);
assert.ok(f.shadowPlan.border&&f.shadowPlan.layers.length>0);
assert.ok(f.deviations.includes((31-rect.y)*rect.w+13-rect.x));
assert.ok(f.shadowPlan.maxError<=8);
assert.match(measurementCSS(f,'A,\nB'),/A,\nB \{/);
const src={a:96,rgb:[130,210,240]},base=[[27,36,44,55],[80,96,110,120]];
const targets=base.map(b=>({base:b,target:[...src.rgb.map(v=>v*src.a/255),src.a].map((v,c)=>v+b[c]*(1-src.a/255))}));
const inv=inverseLayer(targets);assert.equal(inv.a,src.a);assert.deepEqual(inv.rgb,src.rgb);assert.ok(inv.max<1e-8);
const steps=Array.from({length:42},(_,row)=>({row,a:102,rgb:[200+Math.floor(row/2)*2,220,255],points:[]}));
assert.equal(measuredBands(steps).length,21);
assert.deepEqual(measuredBands(steps).map(b=>b.end-b.start),Array(21).fill(1));
assert.ok(gradient(steps,0,42,6,2).stops.length<=6);
assert.equal(cornerRadius({width:76,height:70},[]).identified,false);
const cornerObs=[];
for(let y=0;y<8;y++)for(let x=0;x<8;x++){
    let sum=0;for(let j=0;j<8;j++)for(let i=0;i<8;i++){
        const dx=Math.max(0,3-x-(i+.5)/8),dy=Math.max(0,3-y-(j+.5)/8);if(dx*dx+dy*dy<=9)sum++;
    }cornerObs.push({x,y,coverage:sum/64});
}
assert.equal(cornerRadius({width:76,height:70},cornerObs).value,3);
assert.throws(()=>measurementCSS(f,'x{}'),/selector/);
assert.throws(()=>single(framed,{maxStops:65}),/gradient parameters/);
const veryFew=single(framed,{maxStops:2,gradientError:0});
assert.equal(veryFew.gradient.stops.length,2);
assert.ok(veryFew.gradient.maxError>=f.gradient.maxError);
// Distinct measured inner sides must not be collapsed into a common ring.
const directional=image(W,H,(x,y)=>{
    const b=background(x,y);
    if(x<rect.x||x>=rect.x+rect.w||y<rect.y||y>=rect.y+rect.h)return b;
    const dx=Math.min(x-rect.x,rect.x+rect.w-1-x),dy=Math.min(y-rect.y,rect.y+rect.h-1-y);
    if(Math.min(dx,dy)===0)return blend(b,[150,180,210],175);
    if(Math.min(dx,dy)===1){
        const edge=y===rect.y+1?'top':y===rect.y+rect.h-2?'bottom':x===rect.x+1?'left':'right';
        const [a,color]={top:[165,[240,250,255]],bottom:[160,[225,250,195]],left:[170,[200,235,255]],right:[180,[255,205,225]]}[edge];
        return blend(b,color,a);
    }
    return blend(b,[210-Math.floor(y/3),225,250],104);
});
const d=single(directional,{maxStops:20});
assert.equal(d.shadowPlan.commonOuterLayers,1);
assert.deepEqual(d.shadowPlan.layers.map(x=>x.side),['top','right','bottom','left']);
assert.ok(d.shadowPlan.layers.every(x=>x.cssDepth===1));
assert.match(measurementCSS(d),/border: 1px solid/);
assert.match(measurementCSS(d),/inset -1px 0 0/);
const alt=measurementCSS(d,'A,\nB','shadow');
assert.match(alt,/A,\nB \{/);assert.doesNotMatch(alt,/^    border:/m);
assert.match(alt,/inset -2px 0 0/);assert.match(alt,/inset 0 0 0 1px rgba/);
assert.deepEqual(alt.match(/rgba\([^)]*\) [\d.]+%/g),measurementCSS(d).match(/rgba\([^)]*\) [\d.]+%/g));
const transposeFrame=image(H,W,(x,y)=>Array.from(framed.data.subarray(4*(x*W+y),4*(x*W+y)+3)));
const ft=single(transposeFrame,{axis:'columns'});
assert.equal(ft.frame.top.width,f.frame.left.width);
assert.equal(ft.frame.left.width,f.frame.top.width);
assert.match(measurementCSS(ft),/linear-gradient\(90deg/);
// A side that never crosses distinct backgrounds must not acquire an invented alpha.
const flatBG=(x,y)=>Array(3).fill(x<25?0:x<50?128:x<75?255:0);
const noSwap=image(W,H,(x,y)=>{
    const b=flatBG(x,y);
    if(x<rect.x||x>=rect.x+rect.w||y<rect.y||y>=rect.y+rect.h)return b;
    const edge=Math.min(x-rect.x,rect.x+rect.w-1-x,y-rect.y,rect.y+rect.h-1-y)===0;
    return blend(b,edge?[150,180,210]:[230,242,255],edge?175:104);
});
const unmeasured=single(noSwap,{axis:'rows'});
assert.equal(unmeasured.frame.left.width,1);assert.equal(unmeasured.frame.left.layers[0].fit,null);
assert.equal(unmeasured.frame.right.layers[0].fit,null);
assert.ok(unmeasured.counts.unknown>0);
// Two-dimensional periodic phases are inferred, never prescribed by a preset.
const TW=85,TH=83,box={x:0,y:6,w:76,h:70};
const inBox=(x,y,b=box)=>x>=b.x&&x<b.x+b.w&&y>=b.y&&y<b.y+b.h;
const texture=(x,y)=>{const n=(x*1237+y*5831+x*y*871)&65535;return [n%256,(n>>3)%256,(n>>7)%256];};
const scene=(b,x,y)=>{
    if(!inBox(x,y))return b;
    const edge=Math.min(x-box.x,box.x+box.w-1-x,y-box.y,box.y+box.h-1-y);
    if(edge===0)return blend(b,[150,193,248],173);
    if(edge===1)return blend(b,[240,245,255],158);
    if(x>=15&&x<26&&y>=35&&y<48)return [10,70,165];
    return blend(b,[248-Math.round((y-8)*.55),250-Math.round((y-8)*.3),255],102);
};
function tiled(pw,ph,dx,dy){return image(TW,TH,(x,y)=>scene(texture((x+dx)%pw,(y+dy)%ph),x,y));}
const tileScene=tiled(11,10,7,3),tileResult=single(tileScene);
for(const [pw,ph,r] of [[11,10,tileResult],[7,5,single(tiled(7,5,4,2))]]){
    assert.equal(r.background.kind,'tile');assert.equal(r.background.periodX,pw);assert.equal(r.background.periodY,ph);
    assert.deepEqual(r.box,box);assert.equal(r.background.agreement,1);
    assert.ok(r.counts.consistent>r.width*r.height*.9);
    assert.ok(r.alphaRange.every(a=>Math.abs(a-102)<=1));
    assert.ok(r.shadowPlan.border);assert.ok(r.shadowPlan.layers.length>0);
    for(const p of r.allPoints){assert.ok(!inBox(p.b.x,p.b.y),'tile witness outside asset');assert.equal(p.b.x%pw,p.o.x%pw);assert.equal(p.b.y%ph,p.o.y%ph);}
    assert.ok(r.deviations.includes((35-box.y)*box.w+15));
}
const transposeTile=image(TH,TW,(x,y)=>Array.from(tileScene.data.subarray(4*(x*TW+y),4*(x*TW+y)+3)));
const rotated=single(transposeTile);assert.equal(rotated.background.periodX,10);assert.equal(rotated.background.periodY,11);assert.deepEqual(rotated.box,{x:6,y:0,w:70,h:76});
const cleanReference=image(TW,TH,texture),refScene=image(TW,TH,(x,y)=>scene(texture(x,y),x,y));
const refResult=single(refScene,{reference:cleanReference});
assert.equal(refResult.background.kind,'reference');assert.deepEqual(refResult.box,box);assert.ok(refResult.counts.consistent>5000);
assert.ok(refResult.allPoints.every(p=>p.referenceImage&&p.b.x===p.o.x&&p.b.y===p.o.y));
assert.ok(refResult.alphaRange.every(a=>Math.abs(a-102)<=1));
assert.throws(()=>single(refScene,{reference:image(TW,TH,(x,y)=>texture(x+1,y))}),/reference/i);
assert.throws(()=>single(refScene,{reference:image(TW-1,TH,texture)}),/pixel dimensions/);
assert.throws(()=>single(cleanReference),/background/i);
assert.throws(()=>single(image(TW,TH,(x,y)=>texture(x%11,y%10))),/background/i);
const plane=(x,y)=>[Math.round(20+1.9*x+.2*y),Math.round(10+1.7*x+.7*y),Math.round(35+1.2*x+.4*y)];
const planeScene=image(96,84,(x,y)=>inBox(x,y,{x:9,y:8,w:76,h:66})?blend(plane(x,y),[235-Math.round(y*.3),245-Math.round(y*.2),255],102):plane(x,y));
const guessed=single(planeScene);assert.equal(guessed.background.kind,'smooth');assert.equal(guessed.counts.consistent,0);
assert.deepEqual(guessed.box,{x:9,y:8,w:76,h:66});
assert.ok(guessed.background.validationAgreement>.95&&guessed.background.modelConsistent>4000);
assert.ok(guessed.allPoints.every(p=>p.estimatedBackground&&p.b===null));
assert.match(measurementCSS(guessed),/Background extrapolated/);
const integrated=overlayInput(tileScene);
assert.deepEqual(integrated.result.box,box);
assert.equal(integrated.result.background.kind,'tile');
assert.ok(integrated.result.gradient.stops.length<=5);
assert.ok(integrated.valid>5000);
for(let y=0;y<box.h;y++)for(let x=0;x<box.w;x++){
 const i=y*box.w+x;
 assert.deepEqual(Array.from(integrated.result.backgroundRGB.slice(i*3,i*3+3)),texture((x+box.x+7)%11,(y+box.y+3)%10));
 if(x+box.x>=15&&x+box.x<26&&y+box.y>=35&&y+box.y<48)assert.equal(integrated.mask[i],0);
}
assert.equal(overlayInput(refScene,cleanReference).result.background.kind,'reference');
assert.throws(()=>overlayInput(planeScene),/background/i);
assert.throws(()=>overlayInput(cleanReference),/background/i);
if(process.argv.includes('--overlay-fixture')){
 const a=integrated,r=a.result,b64=v=>Buffer.from(v).toString('base64');
 console.log('OVERLAY_FIXTURE '+JSON.stringify({png:b64(png(r)),overlay:{schema:'overlay-objective-v1',source:b64(png(tileScene)),background:b64(r.backgroundRGB),mask:b64(a.mask),box:r.box,kind:r.background.kind,seed_css:a.seed}}));
}
console.log('PASS integrated overlay: background exact, excluded occluder, reliable reference, reject unknown background');
console.log('PASS universal backgrounds: 11x10 and 7x5 phase inference, transpose, original contrast, reference alignment, occlusion, smooth estimates, negative controls');
console.log('PASS RC5-FINAL.8: separated interior and 2-layer edges, measured reference coordinates, stop budget, transposed frame, insufficient side contrast');
const white=image(12,12,()=>[255,255,255]),black=image(12,12,()=>[0,0,0]);
const trueColor=(x,y)=>[x*20,y*20,(x+y)*10],trueAlpha=(x,y)=>(x*17+y*9)%256;
const exposures=[[0,0,0],[255,255,255],[0,255,0]].map(b=>({background:b,observed:image(12,12,(x,y)=>blend(b,trueColor(x,y),trueAlpha(x,y)))}));
const m=multi(exposures,2);assert.equal(m.counts.unknown,0);assert.equal(m.counts.consistent,144);
for(let y=0;y<12;y++)for(let x=0;x<12;x++){
    const i=4*(y*12+x),a=m.data[i+3];assert.ok(Math.abs(a-trueAlpha(x,y))<=1);
    for(const b of [[0,0,0],[255,255,255],[0,255,0]])assert.ok(blend(b,Array.from(m.data.subarray(i,i+3)),a).every((v,c)=>Math.abs(v-blend(b,trueColor(x,y),trueAlpha(x,y))[c])<=2));
}
const m2=multi([{...exposures[0],background:black},{...exposures[1],background:white}],2);assert.equal(m2.counts.unknown,0);
const unknown=multi([{background:[0,0,0],observed:black},{background:[0,0,0],observed:black}]);
assert.equal(unknown.counts.unknown,144);assert.ok(unknown.data.every(n=>n===0));
const wrong=multi([exposures[0],exposures[1],{background:[255,0,0],observed:white}],2);
assert.ok(wrong.counts.unknown>100);
assert.throws(()=>multi([{background:black,observed:white},{background:black,observed:image(13,12,()=>[0,0,0])}]),/dimensions/);
assert.throws(()=>multi([{background:black,observed:white}]),/2–8/);
const transparent={...white,data:white.data.slice()};transparent.data[3]=0;assert.throws(()=>multi([{background:black,observed:transparent},exposures[0]]),/Opaque/);
assert.equal(fit([{b:[100,100,100],o:[120,120,120]},{b:[110,110,110],o:[124,124,124]}]),null);
function decodePNG(bytes){
    const b=Buffer.from(bytes);assert.equal(b.readUInt32BE(0),0x89504e47);
    let at=8,parts=[],w,h;
    while(at<b.length){const n=b.readUInt32BE(at),type=b.toString('ascii',at+4,at+8),p=b.subarray(at+8,at+8+n);
        if(type==='IHDR'){w=p.readUInt32BE(0);h=p.readUInt32BE(4);assert.deepEqual([...p.subarray(8)],[8,6,0,0,0]);}
        if(type==='IDAT')parts.push(p);at+=12+n;}
    const raw=zlib.inflateSync(Buffer.concat(parts)),result=[];
    for(let y=0;y<h;y++){assert.equal(raw[y*(4*w+1)],0);result.push(raw.subarray(y*(4*w+1)+1,(y+1)*(4*w+1)));}
    return Buffer.concat(result);
}
assert.deepEqual(decodePNG(png(m)),Buffer.from(m.data));
const large=image(256,128,(x,y)=>[x,y,1]);large.data[3]=1;assert.deepEqual(decodePNG(png(large)),Buffer.from(large.data));
console.log('PASS RC5-FINAL.8 spatial: striped overlay, automatic points, occlusion, checker inversion, transpose, ROI, per-pixel multi-background, uncertainty, exact PNG');
// Execute the actual browser controller in a simulated DOM. Browser/OS testing
// remains separate. This covers automatic analysis on paste and file load,
// explicit consent, mask/report availability, stale output and one-shot handoff.
async function ui(){
    const nodes=new Map(), listeners=new Map(), storage=new Map();
    let decodeImage=screenshot;
    const drawn=new Set(),context={createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),putImageData(){},strokeRect(){},fillRect(){drawn.add(this.fillStyle);},clearRect(){},setTransform(){},moveTo(){},lineTo(){},beginPath(){},arc(){},stroke(){drawn.add(this.strokeStyle);},drawImage(){},getImageData(){return decodeImage;}};
    function make(tag='div'){
        return {tag,value:'',checked:false,hidden:false,disabled:false,files:[],style:{},children:[],
            classList:{toggle(){},add(){},remove(){}},clientWidth:1024,parentElement:{clientWidth:1024},append(...a){this.children.push(...a);},
            replaceChildren(...a){this.children=a;},remove(){},click(){},getContext(){return context;},getBoundingClientRect(){return {width:this.width*4||100};}};
    }
    function element(id){if(!nodes.has(id))nodes.set(id,make());return nodes.get(id);}
    for(const [id,value] of [['mode','single'],['axis','auto'],['zoom','4'],['tol','8']])element(id).value=value;
    element('tol').valueAsNumber=8;element('maxStops').valueAsNumber=20;element('gradientError').valueAsNumber=1;element('selector').value='CSS-Node';element('markMode').value='all';element('density').value='bands';
    const document={getElementById:element,createElement:make,body:make(),documentElement:{dataset:{}},addEventListener:(k,v)=>listeners.set(k,v)};
    const scope={document,window:{addEventListener(){}},PIC2GTKSpatial:{single,multi,png,measurementCSS,LIMIT:262144},
        Uint8ClampedArray,URL,Blob,File,Math,setTimeout,btoa,fetch:async()=>({ok:true,json:async()=>({theme:'dark'})}),
        createImageBitmap:async()=>({width:W,height:H,close(){}}),
        sessionStorage:{setItem:(k,v)=>storage.set(k,v)},location:{assign:path=>{scope.destination=path;}}};
    vm.runInNewContext(fs.readFileSync('pic2gtk/web/spatial.js','utf8'),scope);
    element('file').files=[new File(['test'],'screenshot.png',{type:'image/png'})];
    await element('file').onchange();
    assert.equal(element('result').width,rect.w);assert.equal(element('mask').height,rect.h);
    assert.equal(element('save').disabled,true);assert.equal(element('maskSave').disabled,false);
    assert.ok(element('points').children.length>=12);
    assert.equal(element('components').hidden,false);assert.ok(element('stops').children.length>=2);
    assert.equal(element('frameRows').children.length>=4,true);
    assert.match(element('measureCSS').value,/CSS-Node/);
    element('markMode').value='background';element('markMode').onchange();assert.ok(element('points').children.length>=3);
    element('markMode').value='fill';element('density').value='all';element('density').onchange();
    assert.ok(element('points').children.length>20);
    element('markMode').value='all';element('density').value='stops';element('markMode').onchange();
    element('accept').checked=true;element('accept').onchange();assert.equal(element('handoff').disabled,false);
    element('handoff').onclick();assert.equal(scope.destination,'/#spatial');
    const data=storage.get('pic2gtk.spatial.v1');
    assert.deepEqual(decodePNG(Buffer.from(data.split(',')[1],'base64')),Buffer.from(s.data));
    element('tol').onchange();assert.equal(element('save').disabled,true);assert.equal(element('result').hidden,true);
    let prevented=false;
    const event={clipboardData:{files:element('file').files},preventDefault(){prevented=true;}};
    listeners.get('paste')(event);assert.ok(prevented);
    await new Promise(resolve=>setTimeout(resolve,30));assert.equal(element('result').hidden,false);
    decodeImage=framed;
    element('density').value='bands';
    await element('file').onchange();
    assert.equal(element('markCanvas').hidden,false);
    for(const color of ['#ff2020','#ffe100','#10ef35','#005b16','#1655ff','#ff55ca','#c15aff'])assert.ok(drawn.has(color),'semantic marker '+color);
    element('markMode').value='none';element('markMode').onchange();assert.equal(element('markCanvas').hidden,true);
    element('markMode').value='all';element('markMode').onchange();assert.equal(element('markCanvas').hidden,false);
    // Actual optional reference input, with separate marker canvas.
    const referenceFile=new File(['ref'],'reference.png',{type:'image/png'});
    decodeImage=refScene;await element('file').onchange();
    decodeImage=cleanReference;element('referenceFile').files=[referenceFile];
    await element('referenceFile').onchange();
    assert.equal(element('result').width,box.w);assert.equal(element('referenceView').hidden,false);
    assert.equal(element('referenceMarks').hidden,false);
    assert.match(element('status').textContent,/reference used/);
    element('markMode').value='background';element('markMode').onchange();
    assert.ok(element('points').children.length>0);
    element('markMode').value='all';
    // Multi-upload UI: actual file input handlers, per-image backgrounds, no manual points.
    element('mode').value='multi';element('mode').onchange();
    const exp=element('exposures').children;
    assert.equal(exp.length,2);
    const uploads=exp.map(block=>block.children[1].children[0]);
    const blackSrc=new File(['black'],'black.png',{type:'image/png'}),whiteSrc=new File(['white'],'white.png',{type:'image/png'});
    uploads[0].files=[blackSrc];uploads[1].files=[whiteSrc];
    scope.createImageBitmap=async file=>{decodeImage=file===blackSrc?exposures[0].observed:exposures[1].observed;return {width:12,height:12,close(){}};};
    element('tol').valueAsNumber=4;
    await element('analyze').onclick();
    assert.equal(element('result').width,12);assert.equal(element('save').disabled,false);
    assert.match(element('points').textContent,/Multi-image mode/);
    // Switch to the reconstruction app and exercise the real receiver.
    const appNodes=new Map();
    function ael(id){if(!appNodes.has(id)){const e=make();e.removeAttribute=()=>{};appNodes.set(id,e);}return appNodes.get(id);}
    const appDoc={getElementById:ael,documentElement:{dataset:{}},addEventListener(){},createElement:make};
    let removed=false,hashRemoved=false;
    const env={document:appDoc,File,Intl,URL,atob,Uint8Array,DataTransfer:class{constructor(){this.files=[];this.items={add:f=>this.files.push(f)};}},
        Option:class{},setInterval(){},location:{hash:'#spatial'},history:{replaceState(){hashRemoved=true;}},
        sessionStorage:{getItem:k=>storage.get(k),removeItem:k=>{removed=true;storage.delete(k);}},
        fetch:async(path)=>({ok:true,json:async()=>path==='/api/status'?{runtime:{gtk:'test'},workers:[],theme:'dark',max_workers:4}:[]})};
    vm.runInNewContext(fs.readFileSync('pic2gtk/web/app.js','utf8'),env);
    assert.ok(removed&&hashRemoved);assert.equal(ael('png').files[0].name,'spatial-rgba.png');
    assert.deepEqual(Buffer.from(await ael('png').files[0].arrayBuffer()),Buffer.from(data.split(',')[1],'base64'));
    console.log('PASS simulated spatial UI: auto analysis, paste, consent, invalidation, exact PNG and one-shot transfer to real app.js');
}
if(process.argv.includes('--native-fixture')){
    for(const [name,r] of [['ring',f],['directional',d],['tile',tileResult],['reference',refResult]]){
        const candidate=measurementCSS(r,'button.pic2gtk');
        // Neutral native test context: no inherited theme decorations.
        process.stdout.write('NATIVE_FIXTURE '+JSON.stringify({name,css:'button.pic2gtk { margin: 0; padding: 0; border: 0; border-radius: 0; box-shadow: none; border-image: none; outline: none; }\n'+candidate,width:r.width,height:r.height,target:Array.from(r.data),inner:r.inner,box:r.box,consistent:Array.from(r.mask).filter((_,i)=>i%4===0).map(v=>v===45)})+'\n');
    }
}else ui().catch(e=>{console.error(e);process.exitCode=1;});
