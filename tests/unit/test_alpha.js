'use strict';
const assert=require('node:assert/strict');
const {fit,cssColor}=require('../../pic2gtk/web/alpha-fit.js');
const palette=[[0,0,0],[255,255,255],[255,0,0],[0,255,0],[0,0,255],[45,87,164],[128,128,128],[34,235,77],[151,10,76]];
const blend=(rgb,a,b)=>b.map((v,c)=>Math.floor((a*rgb[c]+(255-a)*v+127)/255));
const pairs=(rgb,a)=>palette.map(background=>({background,observed:blend(rgb,a,background)}));
for(const a of [1,32,70,128,230,254,255]){
    const r=fit(pairs([0,102,204],a));
    assert.equal(r.mae,0);assert.equal(r.alphaByte,a);
    assert.deepEqual(r.predicted,pairs([0,102,204],a).map(p=>p.observed));
    assert.ok(r.equivalentModels>=1);
}
const alpha=fit(pairs([0,102,204],70));
assert.match(cssColor(alpha),/^rgba\(.+, 0\.2745098039\)$/);
assert.ok(alpha.rgb.every((v,c)=>Math.abs(v-[0,102,204][c])<=2));
const clear=fit(pairs([70,200,30],0));assert.equal(clear.alphaByte,0);assert.equal(cssColor(clear),'transparent');assert.ok(clear.equivalentModels>1);
const opaque=fit(pairs([51,153,255],255));assert.equal(cssColor(opaque),'#3399ff');
assert.throws(()=>fit([]),/At least/);assert.throws(()=>fit([pairs([0,0,0],100)[0],pairs([0,0,0],100)[0]]),/contrast/i);
assert.throws(()=>fit([{background:[0,0,255],observed:[1,2,3]},{background:[0,999,0],observed:[2,3,4]}]),/Invalid/);
const wrong=pairs([0,102,204],70);wrong[0].observed=[255,255,255];assert.ok(fit(wrong).maxError>5);
const noisy=pairs([0,102,204],70).map((p,i)=>({...p,observed:p.observed.map((v,c)=>Math.max(0,Math.min(255,v+((i+c)%3-1))))}));
assert.ok(Math.abs(fit(noisy).alphaByte-70)<=2);assert.ok(fit(noisy).mae<=1);
console.log('PASS RC5-FINAL.3 alpha analysis: exact modeled blends, alpha boundaries, ambiguity, contrast, noise and bad pairs');

// Simulated DOM/canvas: exercise shipped local image import and pair-click workflow.
// This is not a real browser/GTK test.
(async()=>{
    const fs=require('node:fs'),vm=require('node:vm');
    const elements=new Map(), listeners=new Map();
    const make=()=>({value:'',valueAsNumber:1,files:[],hidden:false,disabled:false,style:{},children:[],
        classList:{toggle(){},add(){},remove(){}},
        append(...children){this.children.push(...children);},
        replaceChildren(...children){this.children=children;},
        addEventListener(name,fn){this[name]=fn;},select(){},remove(){},
        getBoundingClientRect(){return {left:0,top:0,width:500,height:200};},
        getContext(){return context;}});
    const context={clearRect(){},drawImage(){},beginPath(){},arc(){},stroke(){},fillText(){},
        getImageData(x,y,w,h){const bg=palette[Math.floor(x/100)],rgb=y<100?bg:y<101?[51,153,255]:blend([0,102,204],70,bg);return {data:Uint8Array.from(Array(w*h).fill([...rgb,255]).flat())};}};
    function element(id){if(!elements.has(id))elements.set(id,make());return elements.get(id);}
    element('alphaComponent').value='fill';element('alphaPatch').value='0';element('alphaZoom').value='fit';
    element('alphaImageBox').clientWidth=1000;element('alphaSelector').value='.overlay,\nselection';
    element('alphaFile').files=[{name:'synthetic.png',size:100}];
    const document={getElementById:element,createElement:make,documentElement:{dataset:{}},addEventListener:(name,fn)=>listeners.set(name,fn),body:make()};
    const sandbox=vm.createContext({document,window:{addEventListener(){}},PIC2GTKAlpha:{fit,cssColor},createImageBitmap:async()=>({width:500,height:200,close(){}}),fetch:async()=>({ok:true,json:async()=>({theme:'dark'})}),navigator:{clipboard:{writeText:async()=>{}}},URL,setTimeout,Blob});
    vm.runInContext(fs.readFileSync('pic2gtk/web/alpha.js','utf8'),sandbox);
    await element('alphaFile').onchange();
    const click=(x,y)=>element('alphaCanvas').click({clientX:x+.5,clientY:y+.5});
    for(let i=0;i<5;i++){click(i*100+50,50);click(i*100+50,150);}
    assert.match(element('alphaCss').value,/0\.2745098039/);
    element('alphaComponent').value='border';element('alphaComponent').onchange();
    for(let i=0;i<5;i++){click(i*100+50,50);click(i*100+50,100);}
    assert.match(element('alphaCss').value,/border: 1px solid #3399ff/);
    assert.match(element('alphaCss').value,/\.overlay,\nselection/);
    await element('alphaCopy').onclick();
    element('alphaReset').onclick();assert.equal(element('alphaCss').value,'');
    assert.equal(element('alphaDownload').disabled,true);
    console.log('PASS simulated DOM: image import, fill and border selection, CSS and reset');
})().catch(e=>{console.error(e);process.exitCode=1;});
