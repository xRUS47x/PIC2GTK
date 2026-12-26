'use strict';
// Simulated browser transport, preference recovery and latest-only preview.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const storage=new Map(),code=fs.readFileSync('pic2gtk/web/app.js','utf8');
const png=Buffer.from(require('../../pic2gtk/web/spatial-core.js').png({
 width:2,height:2,data:Uint8ClampedArray.of(20,40,60,255,90,120,40,255,20,60,140,128,100,20,50,255)
}));
function harness(form){
 const elements=new Map(),requests=[],defers=[],previewRequests=[];
 const initial={profile:'auto',budget:'16384',chains:'1',seed:'127',extra:'16384',sw:'64',sh:'32',zoom:'fit',expand_count:'2',expand_extra:'0',active_worker_limit:'1'};
 function element(id){
  if(!elements.has(id)){
   const el={value:initial[id]||'',files:[],checked:['auto_chains','reuse','remember'].includes(id),hidden:false,textContent:'',disabled:false,style:{},classList:{toggle(){},add(){},remove(){}},replaceChildren(){},removeAttribute(){},append(){},select(){}};
   Object.defineProperty(el,'valueAsNumber',{get(){return el.value===''?NaN:Number(el.value)}});
   elements.set(id,el)
  }
  return elements.get(id)
 }
 class Reader{async readAsDataURL(f){this.result='data:image/png;base64,'+Buffer.from(await f.arrayBuffer()).toString('base64');this.onload()}}
 const response=data=>({ok:true,json:async()=>data});
 const document={getElementById:element,documentElement:{dataset:{theme:'dark'}},addEventListener(){}};
 const ctx=vm.createContext({document,File,Blob,FileReader:Reader,DataTransfer:class{constructor(){this.files=[];this.items={add:f=>this.files.push(f)}}},Intl,URL,atob,Image:class{async decode(){}},
  localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},setTimeout:()=>1,clearTimeout(){},setInterval(){},
  Option:class{constructor(text,value){this.text=text;this.value=value}},
  fetch:async(path,opts)=>{
   const body=opts?.body?JSON.parse(opts.body):null;
   if(body)requests.push([path,body]);
   if(path==='/api/status')return response({theme:'dark',form,runtime:{gtk:'test',mode:'source-only'},workers:[],max_chains:32,max_workers:4});
   if(path==='/api/jobs?summary=1')return response([]);
   if(path==='/api/settings')return response(body);
   if(path.startsWith('/api/jobs/synthetic/preview?')){
    previewRequests.push(path);
    const rec=path.includes('recommended=1'),names=rec?['target.png','recommended.png','recommended-diff.png','recommended-full.css','recommended-compact.css']:['target.png','best.png','diff.png','full.css','compact.css'];
    const assets=Object.fromEntries(names.map(name=>[name,{mime:name.endsWith('.css')?'text/css':'image/png',data:Buffer.from(name.endsWith('.css')?(rec?'recommended rule':'accuracy rule'):'image').toString('base64')}]));
    return response({generation:'proof',assets});
   }
   if(path==='/api/css-preview'){
    return new Promise(resolve=>defers.push({body,resolve:(mae)=>resolve(response({metrics:{mae,visible_exact_pixels:2,visible_total_pixels:4,max_channel_error:3},images:{target:'AA==',render:'AA==',diff:'AA=='},width:2,height:2}))}))
   }
   return response({});
  }});
 vm.runInContext(code,ctx);
 return {ctx,element,requests,defers,previewRequests,run:s=>vm.runInContext(s,ctx)};
}
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 const css1='button { background-color: #123456; }',css2='button { background-color: #842143; }';
 const a=harness({updated:123,values:{profile:'custom',budget:16777216,seed:456,remember:false,seedcss:css1,selector:'.legacy'}});
 await tick();await tick();
 assert.equal(a.element('profile').value,'custom');
 assert.equal(a.element('budget').value,'16777216');
 assert.equal(a.element('remember').checked,false);
 assert.equal(a.element('seed_details').open,true);
 a.element('budget').value='4294967296';a.element('seedcss').value=css2;
 a.element('create').oninput();await a.run('flushPreferences()');
 assert(a.requests.some(([path,b])=>path==='/api/settings'&&b.form.values.budget===4294967296&&b.form.values.seedcss===css2&&!Object.hasOwn(b.form.values,'selector')));
 const b=harness(null);await tick();await tick();
 assert.equal(b.element('profile').value,'custom');
 assert.equal(b.element('budget').value,'4294967296');
 assert.equal(b.element('seedcss').value,css2);
 b.ctx.pngBytes=png;b.run("selectPng(new File([pngBytes],'sample.png',{type:'image/png'}))");
 b.element('seedcss').value=css1;b.element('seedcss').oninput();
 const first=b.run('runLive()');await tick();await tick();assert.equal(b.defers.length,1);
 b.element('seedcss').value=css2;b.element('seedcss').oninput();
 b.defers[0].resolve(99);await first;
 assert(b.element('live_stats').hidden,'stale response must not be shown');
 const second=b.run('runLive()');await tick();await tick();assert.equal(b.defers.length,2);
 assert.equal(b.defers[1].body.css,css2);b.defers[1].resolve(0.125);await second;
 assert.equal(b.element('live_mae').textContent,'0.125');
 assert.equal(b.element('live_exact').textContent,'2 / 4 (50,00%)');
 assert.equal(b.element('live_stats').hidden,false);
 assert.equal(b.requests.filter(([p])=>p==='/api/jobs').length,0);
 b.element('live_close').onclick();assert(b.element('live_preview').hidden);
 b.ctx.caseJob={id:'synthetic',status:'done',best:{generation:'proof',compact:true,compact_checks:3,replayed:true,layers:7,shadows:2,export_layers:5,export_shadows:2,
  metrics:{mae:.1,visible_exact_pixels:1675,visible_total_pixels:1675},recommendation:{metrics:{mae:.22,visible_exact_pixels:1507,visible_total_pixels:1675},layers:1,shadows:1,tolerance:.25,checks:3}}};
 b.run("id='synthetic'; $('result_mode').value='compact'");
 await b.run('showWinner(caseJob)');
 assert(b.previewRequests.at(-1).endsWith('recommended=1'));
 assert.equal(b.element('css').value,'recommended rule');assert.equal(b.element('mae').textContent,'0.22');
 assert.equal(b.element('exact').textContent,'1,507 / 1,675 (89,97%)');
 assert.equal(b.element('layers').textContent,'1 G · 1 S');assert.equal(b.element('downloadpng').download,'recommended.png');
 assert.equal(b.element('canonical').download,'recommended-full.css');
 b.element('result_mode').value='accuracy';await b.run('showWinner(caseJob)');
 assert(b.previewRequests.at(-1).endsWith('recommended=0'));
 assert.equal(b.element('css').value,'accuracy rule');assert.equal(b.element('mae').textContent,'0.1');
 assert.equal(b.element('exact').textContent,'1,675 / 1,675 (100,00%)');
 assert.equal(b.element('layers').textContent,'5 G · 2 S');assert.equal(b.element('downloadpng').download,'best.png');
 b.run("caseJob.overlay={};caseJob.best.overlay_metrics={rgb_mae:.3,exact_pixels:9,measured:10};displayResultMetrics(caseJob)");
 assert.equal(b.element('exact').textContent,'9 / 10 (90,00%)');assert.equal(b.element('mae').textContent,'0.3');
 assert.equal(b.run('exactPixels(0,0)'),'0 / 0 (—)');assert.equal(b.run('exactPixels(undefined,undefined)'),'—');
 assert.equal(b.run('exactPixels(0,10)'),'0 / 10 (0,00%)');
 const html=fs.readFileSync('pic2gtk/web/index.html','utf8');
 for(const removed of ['brandmark','id="selector"','id="runtime"','<footer>','CSS selector and seed CSS'])assert(!html.includes(removed),removed);
 assert.match(html,/<h1>PIC2GTK<\/h1>/);assert.match(html,/id="seed_details"/);
 console.log('PASS persisted settings, live preview race protection, matching compact/accuracy CSS, PNG and percentage metrics, minimal UI');
})().catch(e=>{console.error(e);process.exitCode=1});
