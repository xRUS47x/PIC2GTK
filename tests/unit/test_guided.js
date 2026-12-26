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
  if(path==='/api/plan')return {ok:true,json:async()=>({budget:8192,chains:8,workers:4,dynamic_budget:true,reason:'Test'})};
  const data=path==='/api/status'?{runtime:{gtk:'test',mode:'source-only'},workers:[],theme:'dark',max_workers:4}:opts.method==='POST'?{id:'created'}:[];
  return {ok:true,json:async()=>data};
 }});
const html=fs.readFileSync('pic2gtk/web/index.html','utf8');
const ids=[...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
assert.equal(ids.length,new Set(ids).size);
const code=fs.readFileSync('pic2gtk/web/app.js','utf8');
for(const m of code.matchAll(/\$\('([^']+)'\)/g))assert(ids.includes(m[1]),m[1]);
assert(html.includes('value="auto" selected'));
for(const name of ['index.html','alpha.html','spatial.html']){
    const page=fs.readFileSync('pic2gtk/web/'+name,'utf8');
    assert.match(page,/<html lang="en"/);
    assert.doesNotMatch(page,/[\u00e4\u00f6\u00fc\u00c4\u00d6\u00dc\u00df]/);
}
for(const name of ['app.js','alpha.js','alpha-fit.js','spatial.js','spatial-core.js']){
    const script=fs.readFileSync('pic2gtk/web/'+name,'utf8');
    assert.doesNotMatch(script,/de-DE|[\u00e4\u00f6\u00fc\u00c4\u00d6\u00dc\u00df]/);
}

assert(html.includes('id="expert" hidden disabled'));
element('profile').value='auto';
for(const id of ['auto_chains','remember','reuse'])element(id).checked=true;
vm.runInContext(code,ctx);
const submit=()=>element('create').onsubmit({preventDefault(){}});
const profile=name=>{element('profile').value=name;return element('profile').onchange()};
(async()=>{
 assert(element('expert').disabled);
 element('board').ondrop({preventDefault(){},dataTransfer:{files:[png]}});
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(element('thumb').hidden,false);
 assert.equal(requests[0][0],'/api/plan');
 assert.deepEqual(requests[0][1],{profile:'auto',w:2,h:2,overlay:false});
 assert.match(element('plan').textContent,/8,192 renders/);
 await submit();
 assert.equal(requests.at(-1)[0],'/api/jobs');
 assert.equal(requests.at(-1)[1].profile,'auto');
 assert.equal(requests.at(-1)[1].reuse,true);
 await profile('custom');
 assert(!element('expert').disabled);
 element('auto_chains').checked=false;element('auto_chains').onchange();
 assert(!element('chains').disabled);
 element('budget').valueAsNumber=512;
 element('chains').valueAsNumber=2;
 element('cooperative').checked=true;
 await submit();
 assert.equal(requests.at(-1)[1].cooperative,true);
 assert.equal(requests.at(-1)[1].chains,2);
 assert(!('profile' in requests.at(-1)[1]));
 element('budget').valueAsNumber=NaN;
 for(const p of ['fast','quality','balanced','auto']){
  await profile(p);await submit();
  const body=requests.at(-1)[1];
  assert.equal(body.profile,p);
  for(const key of ['budget','chains','seed','cooperative','adaptive_math'])assert(!(key in body));
 }
 element('remove_overlay').checked=true;element('remove_overlay').onchange();
 assert(!element('reuse').checked&&element('reuse').disabled);
 element('remove_overlay').checked=false;element('remove_overlay').onchange();
 assert(element('reuse').checked);
 const count=()=>requests.filter(x=>x[0]==='/api/jobs').length;
 const before=count(),pending=submit();element('create').oninput();await pending;
 assert.equal(count(),before);
 const retry=vm.runInContext('refreshWinner',ctx);
 const bump=()=>vm.runInContext('serial++',ctx);
 vm.runInContext("id='probe'",ctx);
 let reads=0,displayed=[];
 const read=async()=>({best:{generation:++reads}});
 const conflict=()=>{bump();throw Object.assign(Error('winner changed'),{status:409})};
 await retry('probe',read,async j=>{if(reads===1)conflict();displayed.push(j.best.generation)},()=>{});
 assert.deepEqual(displayed,[2]);
 await retry('probe',read,conflict,()=>{});
 assert.equal(reads,4);
 await assert.rejects(retry('probe',read,async()=>{throw Error('offline')},()=>{}),/offline/);
 await retry('probe',read,async()=>{vm.runInContext("id='changed'",ctx);conflict()},()=>{});
 assert.equal(reads,6);
 console.log('PASS P9 preview refresh, retry bound, unrelated error, job switch');
 console.log('PASS RC6_P1 guided DOM simulation, input, plan, custom isolation, memory, race');
})().catch(e=>{console.error(e);process.exitCode=1});
