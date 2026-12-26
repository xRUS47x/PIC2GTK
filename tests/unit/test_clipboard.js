/* Exercise the shipped app.js paste handler and submit flow without a browser.
 * DOM, clipboard and backend transport are explicitly simulated. This does
 * not replace the real Firefox/OS clipboard acceptance test.
 */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const elements=new Map(), listeners=new Map(), requests=[];
function element(id){
 if(!elements.has(id)){
  const el={value:'',files:[],valueAsNumber:127,checked:false,textContent:'',disabled:false,style:{},
   classList:{toggle(){},add(){},remove(){}},replaceChildren(){},removeAttribute(){},append(){},select(){}};
  Object.defineProperty(el,'value',{get(){return this._value||''},set(v){this._value=v;if(id==='png'&&v==='')this.files=[]}});
  elements.set(id,el);
 }
 return elements.get(id);
}
class Transfer{
 constructor(){this.files=[];this.items={add:f=>this.files.push(f)}}
}
class Reader{
 async readAsDataURL(f){this.result='data:'+f.type+';base64,'+Buffer.from(await f.arrayBuffer()).toString('base64');this.onload()}
}
const raw=Buffer.from(require('../../pic2gtk/web/spatial-core.js').png({width:2,height:2,data:Uint8ClampedArray.of(40,150,90,255,90,30,160,255,200,120,40,128,20,50,70,0)}));
const png=new File([raw],'source.png',{type:'image/png'});
const jpeg=new File(['fake-jpeg'],'source.jpg',{type:'image/jpeg'});
const document={getElementById:element,documentElement:{dataset:{}},addEventListener:(type,fn)=>listeners.set(type,fn),
 createElement:()=>({getContext:()=>({drawImage(){}}),toBlob:fn=>fn(new Blob([raw],{type:'image/png'}))})};
const ctx=vm.createContext({document,File,DataTransfer:Transfer,FileReader:Reader,Intl,URL,
 Option:class{constructor(text,value){this.text=text;this.value=value}},setInterval(){},
 createImageBitmap:async()=>({width:2,height:2,close(){}}),
 fetch:async(path,opts)=>{
  if(opts.method==='POST')requests.push([path,JSON.parse(opts.body)]);
  const data=path==='/api/status'?{runtime:{gtk:'test',mode:'source-only'},workers:[],theme:'dark',max_workers:4}:opts.method==='POST'?{id:'created'}:[];
  return {ok:true,json:async()=>data};
 }});
vm.runInContext(fs.readFileSync('pic2gtk/web/app.js','utf8'),ctx);
function event(files=[],items=[]){return {clipboardData:{files,items},prevented:false,preventDefault(){this.prevented=true}}}
async function paste(e){await listeners.get('paste')(e);return e}
async function submit(){
 element('budget').valueAsNumber=32;element('chains').valueAsNumber=1;
 element('seedcss').value='.rubberband { border: 1px solid #3399ff; }';
 await element('create').onsubmit({preventDefault(){}});
}
(async()=>{
 // Text in CSS fields must reach the browser's normal paste handling.
 const text=event([],[{kind:'string',type:'text/plain'}]);assert.equal((await paste(text)).prevented,false);
 // Firefox/Chromium clipboard shapes: files alone, items alone, or both.
 const filesOnly=await paste(event([png]));assert.equal(filesOnly.prevented,true);
 assert.equal(element('png').files[0].name,'Clipboard.png');
 assert.match(element('filename').textContent,/Clipboard\.png/);
 await submit();assert.equal(requests.at(-1)[0],'/api/jobs');
 assert.equal(requests.at(-1)[1].png,raw.toString('base64'));
 assert.equal(requests.at(-1)[1].seed_css,'.rubberband { border: 1px solid #3399ff; }');
 assert.equal(Object.hasOwn(requests.at(-1)[1],'output_selector'),false); // infer from seed on server
 assert.equal(requests.at(-1)[1].dynamic_budget,false);
 element('quality_depth').checked=true;element('quality_depth').onchange();
 element('dynamic_budget').checked=true;element('dynamic_budget').onchange();
 assert.equal(element('quality_depth').checked,false);
 await submit();assert.equal(requests.at(-1)[1].dynamic_budget,true);
 element('dynamic_budget').checked=false;element('dynamic_budget').onchange();

 const item={kind:'file',type:'image/png',getAsFile:()=>png};
 assert.equal((await paste(event([],[item]))).prevented,true);
 assert.equal((await paste(event([jpeg,png],[item]))).prevented,true);
 await submit();assert.equal(requests.at(-1)[1].png,raw.toString('base64'));
 // A plain text paste must not clear the selected picture.
 await paste(text);await submit();assert.equal(requests.at(-1)[1].png,raw.toString('base64'));
 // A clipboard JPEG is converted locally to PNG, then uses the same upload.
 await paste(event([jpeg]));await submit();assert.equal(requests.at(-1)[1].png,raw.toString('base64'));
 // Existing file input and drag/drop paths still use the same selectedFile.
 element('png').files=[png];element('png').onchange();await submit();assert.equal(requests.at(-1)[1].name,'source.png');
 element('drop').ondrop({preventDefault(){},dataTransfer:{files:[png]}});await submit();assert.equal(requests.at(-1)[1].name,'source.png');
 // Unsupported/oversized clipboard data must not start a job using a stale file.
 let count=requests.length;
 await paste(event([new File(['<svg/>'],'unsafe.svg',{type:'image/svg+xml'})]));await submit();assert.equal(requests.length,count);
 await paste(event([new File([new Uint8Array(4*1024*1024+1)],'big.png',{type:'image/png'})]));await submit();assert.equal(requests.length,count);
 // An older asynchronous conversion must not replace a more recent selection.
 let finish;ctx.createImageBitmap=()=>new Promise(resolve=>{finish=resolve});
 const pending=paste(event([jpeg]));await paste(event([png]));finish({width:2,height:2,close(){}});
 await pending;await submit();assert.equal(requests.at(-1)[1].png,raw.toString('base64'));
 assert.equal(requests.length,count+1);
 // The actual normal-page controller runs automatic analysis and submits
 // a fixed observation objective only when the new checkbox is checked.
 const core=require('../../pic2gtk/web/spatial-core.js'),w=96,h=72,rect={x:5,y:8,w:76,h:56};
 const bg=(x,y)=>{const a=x<25?0:x<50?128:x<75?255:0;return y>=48?255-a:a};
 const pixels=new Uint8ClampedArray(w*h*4);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
   const b=bg(x,y),inBox=x>=rect.x&&x<rect.x+rect.w&&y>=rect.y&&y<rect.y+rect.h;
   pixels.set([...(inBox?[220,230,250].map(c=>Math.round((102*c+153*b)/255)):Array(3).fill(b)),255],4*(y*w+x));
 }
 ctx.PIC2GTKSpatial=core;ctx.btoa=x=>Buffer.from(x,'binary').toString('base64');
 ctx.createImageBitmap=async()=>({width:w,height:h,close(){}});
 document.createElement=()=>({getContext:()=>({drawImage(){},getImageData(){return {data:pixels}}})});
 element('remember').checked=true;element('adaptive_math').checked=true;element('reuse').checked=true;
 element('remove_overlay').checked=true;element('remove_overlay').onchange();
 assert.equal(element('overlay_options').hidden,false);assert.equal(element('remember').disabled,true);
 for(const name of ['remember','reuse','adaptive_math'])assert.equal(element(name).checked,false);
 element('remove_overlay').onchange();
 await submit();assert.equal(requests.at(-1)[1].overlay.schema,'overlay-objective-v1');
 assert.equal(requests.at(-1)[1].remember,false);assert.equal(requests.at(-1)[1].adaptive_math,false);
 assert.equal(Object.hasOwn(requests.at(-1)[1],'output_selector'),false); // infer from seed on server
 assert.equal(requests.at(-1)[1].dynamic_budget,false);
 element('quality_depth').checked=true;element('quality_depth').onchange();
 element('dynamic_budget').checked=true;element('dynamic_budget').onchange();
 assert.equal(element('quality_depth').checked,false);
 await submit();assert.equal(requests.at(-1)[1].dynamic_budget,true);
 element('dynamic_budget').checked=false;element('dynamic_budget').onchange();

 const post=requests.length;pixels.fill(255);await submit();assert.equal(requests.length,post);
 element('remove_overlay').checked=false;element('remove_overlay').onchange();assert.equal(element('remember').disabled,false);
 for(const name of ['remember','reuse','adaptive_math'])assert.equal(element(name).checked,true);
 await submit();assert.equal(requests.at(-1)[1].overlay,undefined);
 console.log('PASS RC5_FINAL_8_OVERLAY_UI simulated checkbox, actual inverse analysis, request and failure, ordinary submit');
 console.log('PASS RC5_FINAL_2_CLIPBOARD simulated paste, submit, text, file/drop, conversion, limits, race');
})().catch(e=>{console.error(e);process.exitCode=1});
