'use strict';
const $=id=>document.getElementById(id),nf=new Intl.NumberFormat('en-US',{maximumFractionDigits:0}),ff=new Intl.NumberFormat('en-US',{maximumFractionDigits:6});
// The exact-pixel rate follows the requested two-decimal comma notation.
function exactPixels(exact,total){
 if(!Number.isSafeInteger(exact)||!Number.isSafeInteger(total)||exact<0||total<0||exact>total)return '—';
 return fmt(exact)+' / '+fmt(total)+' ('+(total===0?'—':(100*exact/total).toFixed(2).replace('.',',')+'%')+')';
}
const stateNames={queued:'Queued',running:'Running',pausing:'Pause requested',paused:'Paused',done:'Completed',interrupted:'Interrupted',error:'Error'};
let selectedFile=null,id='',current=null,stamp='',serial=0,urls=[],latestCss='',dirty=false,polling=false,serverInfo=null,scaleStamp='',scaleUrls=[];
let throughput=[];
const fmt=v=>v==null?'—':nf.format(v),dec=v=>v==null?'—':ff.format(v),integer=n=>{const x=$(n).valueAsNumber;if(!Number.isSafeInteger(x))throw Error('Exactly representable integer expected');return x};
function message(t,err=false){$('message').textContent=t;$('message').classList.toggle('error',err)}
async function api(path,body){const r=await fetch(path,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json','X-PIC2GTK-Client':'rc4-p3'},body:JSON.stringify(body)});if(!r.ok){let v;try{v=await r.json()}catch{v={error:'HTTP '+r.status}}throw Object.assign(Error(v.error||'HTTP '+r.status),{status:r.status})}return r}
const json=async(path,body)=>(await api(path,body)).json();
function link(node,href){if(href){node.href=href;node.classList.remove('disabled')}else{node.removeAttribute('href');node.classList.add('disabled')}}
function bytes(f){return new Promise((ok,no)=>{const reader=new FileReader();reader.onload=()=>ok(reader.result.split(',')[1]);reader.onerror=no;reader.readAsDataURL(f)})}
const maxImageBytes=4*1024*1024;
let selectionSerial=0,pendingSelection=false;
const isPng=f=>f&&(f.type.toLowerCase()==='image/png'||(!f.type&&/\.png$/i.test(f.name)));
function choose(f){
 selectedFile=f||null;
 if(guided)updatePlan();
 if(typeof scheduleLive==='function'){if($('seedcss').value.trim())scheduleLive('seed');else if(typeof clearLive==='function')clearLive()}
 // A dropped/pasted image must also be visible in the actual file input.
 // The selectedFile variable remains authoritative on browsers without DataTransfer().
 if($('png').files[0]!==selectedFile){
  $('png').value='';
  if(selectedFile)try{const dt=new DataTransfer();dt.items.add(selectedFile);$('png').files=dt.files}catch{}
 }
 $('filename').textContent=f?f.name+' · '+fmt(f.size)+' bytes':'Max. 4 MiB · 65,536 pixels';
}
function selectPng(f,source){
 selectionSerial++;pendingSelection=false;
 if(!f){choose(null);return}
 if(!isPng(f)||!f.size||f.size>maxImageBytes){choose(null);message('Please select a PNG up to 4 MiB.',true);return}
 choose(f);message(source?source+' – ready for reconstruction':'');
}
$('png').onchange=()=>selectPng($('png').files[0]);
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('over')};
$('drop').ondragleave=()=>$('drop').classList.remove('over');
$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('over');selectPng(e.dataTransfer.files[0],'PNG accepted')};
async function pasteImage(event){
 const data=event.clipboardData;
 if(!data)return;
 const files=Array.from(data.files||[]);
 for(const item of Array.from(data.items||[])){
  if(item.kind==='file'){const file=item.getAsFile();if(file)files.push(file)}
 }
 // Prefer the original PNG bytes; never re-encode or resize an existing PNG.
 const png=files.find(isPng);
 const raster=files.find(f=>/^image\/(jpeg|webp|bmp|x-ms-bmp)$/i.test(f.type));
 const file=png||raster;
 if(!file){
  if(files.some(f=>/^image\//i.test(f.type))){event.preventDefault();selectionSerial++;pendingSelection=false;choose(null);message('This clipboard image format is not supported. Please copy it as PNG.',true)}
  return; // Normal Ctrl+V for CSS, text and form fields must not be intercepted.
 }
 event.preventDefault();
 if(png){selectPng(new File([png],'Clipboard.png',{type:'image/png'}),'PNG from clipboard');return}
 // Some clipboard producers offer only a raster format other than PNG.
 // Convert locally at original dimensions, with alpha, without any upload.
 const token=++selectionSerial;pendingSelection=true;choose(null);
 let bitmap;
 try{
  if(!file.size||file.size>maxImageBytes)throw Error('Clipboard image exceeds 4 MiB or is empty');
  bitmap=await createImageBitmap(file);
  const w=bitmap.width,h=bitmap.height;
  if(w<2||h<2||w>512||h>512||w*h>65536)throw Error('Image dimensions must be 2–512 px per axis, with at most 65,536 pixels');
  const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;
  const ctx=canvas.getContext('2d');if(!ctx)throw Error('PNG conversion unavailable');
  ctx.drawImage(bitmap,0,0);
  const blob=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('PNG conversion failed')),'image/png'));
  if(token===selectionSerial)selectPng(new File([blob],'Clipboard.png',{type:'image/png'}),'Clipboard image imported as PNG');
 }catch(e){if(token===selectionSerial){choose(null);message(e.message||'Could not read clipboard image',true)}}
 finally{if(bitmap)bitmap.close();if(token===selectionSerial)pendingSelection=false}
}
document.addEventListener('paste',pasteImage);
const imageSlots=['target','best','diff','background','isolated','mask'];
let standardChecks=null;
function overlayToggle(){
 const on=$('remove_overlay').checked;$('overlay_options').hidden=!on;
 const names=['adaptive_math','reuse','remember'];
 if(on&&standardChecks===null)standardChecks=Object.fromEntries(names.map(n=>[n,$(n).checked]));
 for(const n of names){$(n).disabled=on;if(on)$(n).checked=false;else if(standardChecks!==null)$(n).checked=standardChecks[n]}
 if(!on)standardChecks=null;
}
$('remove_overlay').onchange=overlayToggle;overlayToggle();
async function screenshot(file){
 if(!file||!isPng(file)||!file.size||file.size>maxImageBytes)throw Error('Overlay: valid PNG up to 4 MiB required');
 const im=await createImageBitmap(file);
 try{
  const w=im.width,h=im.height;
  if(w<2||h<2||w>512||h>512||w*h>65536)throw Error('Overlay: 2–512 px per axis, max. 65,536 pixels');
  const c=document.createElement('canvas');c.width=w;c.height=h;
  const ctx=c.getContext('2d',{willReadFrequently:true,colorSpace:'srgb'});if(!ctx)throw Error('Image analysis unavailable');
  ctx.drawImage(im,0,0);return {width:w,height:h,data:ctx.getImageData(0,0,w,h).data};
 }finally{im.close()}
}
const raw64=a=>{let s='';for(let i=0;i<a.length;i+=8192)s+=String.fromCharCode(...a.subarray(i,i+8192));return btoa(s)};
async function overlaySetup(f,ref){
 const core=globalThis.PIC2GTKSpatial,image=await screenshot(f),reference=ref?await screenshot(ref):null;
 if(!core)throw Error('Overlay module missing');
 const a=core.overlayInput(image,reference),r=a.result;
 return {png:raw64(core.png(r)),overlay:{schema:'overlay-objective-v1',source:raw64(core.png(image)),background:raw64(r.backgroundRGB),mask:raw64(a.mask),box:r.box,kind:r.background.kind,seed_css:a.seed}};
}
function zoom(){for(const n of [...imageSlots,'border_variant_img']){const im=$(n);if(im.naturalWidth){const mode=$('zoom').value;const factor=mode==='fit'?Math.min(im.parentElement.clientWidth/im.naturalWidth,im.parentElement.clientHeight/im.naturalHeight):Number(mode);im.style.width=(im.naturalWidth*factor)+'px'}}}$('zoom').onchange=zoom;for(const n of [...imageSlots,'border_variant_img'])$(n).onload=zoom;globalThis.window?.addEventListener?.('resize',zoom);
function release(){for(const u of urls)URL.revokeObjectURL(u);urls=[];for(const n of imageSlots){$(n).hidden=true;$(n).removeAttribute('src')}}
function clearView(){clearLive();seededJob='';$('preview_original').hidden=true;$('border_variant_preview').hidden=true;$('border_variant_img').removeAttribute('src');$('border_mode').value='border';$('border_mode').disabled=true;$('result_mode').value='compact';$('result_info').textContent='';$('border_variant_info').textContent='';serial++;release();$('overlay_views').hidden=true;stamp='';scaleStamp='';latestCss='';dirty=false;$('css').value='';$('cssstate').textContent='No winner yet';for(const n of ['download','canonical','downloadpng'])link($(n),null)}
function path(j,n,g){return '/api/jobs/'+j+'/artifact/'+n+(g?'?generation='+encodeURIComponent(g):'')}
function recommendedResult(j){return j?.status==='done'&&$('result_mode').value==='compact'&&j.best?.recommendation}
function displayResultMetrics(j){
 const b=j?.best,r=recommendedResult(j),m=r?r.metrics:b?.metrics,om=b?.overlay_metrics;
 $('mae').textContent=dec(j?.overlay?om?.rgb_mae:m?.mae);
 $('exact').textContent=j?.overlay?exactPixels(om?.exact_pixels,om?.measured):exactPixels(m?.visible_exact_pixels,m?.visible_total_pixels);
 $('layers').textContent=b?(r?r.layers:b.export_layers??b.layers)+' G · '+(r?r.shadows:b.export_shadows??b.shadows)+' S':'—';
}
async function showWinner(j){const b=j.best,v=b.border_variant,r=recommendedResult(j),available=j.status==='done'&&!!v&&!r;
 $('result_info').textContent=b.recommendation?'Maximum accuracy MAE '+dec(b.metrics.mae)+' · Compact MAE '+dec(b.recommendation.metrics.mae)+' (allowed increase ≤ '+b.recommendation.tolerance+') · '+b.recommendation.checks+' native sizes checked.':j.status==='done'?'No simpler tolerance-qualified alternative; showing the maximum-accuracy result with exact compaction where available.':'Compact alternative is evaluated after completion.';
 displayResultMetrics(j);
 $('border_mode').disabled=!available;if(!available)$('border_mode').value='border';
 const shadow=available&&$('border_mode').value==='shadow',k=j.id+':'+b.generation+':'+(r?'recommended':shadow?'shadow':'border');
 const compact=r?true:shadow?v.compact:b.compact,fullName=r?'recommended-full.css':shadow?'shadow-full.css':'full.css',compactName=r?'recommended-compact.css':shadow?'shadow-compact.css':'compact.css',pngName=r?'recommended.png':shadow?'shadow.png':'best.png';
 $('border_variant_info').textContent=shadow?(v.rendered?'Variant rendered separately in native GTK (neutral widget, original size). '+(j.overlay?'RGB MAE on background '+dec(v.overlay_metrics?.rgb_mae):'Premul-RGBA-MAE '+dec(v.metrics?.mae))+' · Difference from original winner (RGBA MAE) '+dec(v.difference?.mae)+'. The main comparison and size checks still show the original winner.':'Variant cannot be measured natively. CSS is an unvalidated proposal.')+(v.error?' · '+v.error:'')+' No guarantee for Xfdesktop or the theme.':available?'Alternative available after completion; the original winner remains unchanged.':r?'Select Maximum accuracy to access the border alternative.':'Border alternative becomes available when a winner with a border is finalized.';
if(k===stamp)return;
 const s=++serial,newUrls=[],slots=j.overlay?imageSlots:imageSlots.slice(0,3),names=j.overlay?['observed.png','composite.png','diff.png','background.png','best.png','mask.png']:r?['target.png','recommended.png','recommended-diff.png']:['target.png','best.png','diff.png'];
 try{
  const snapshot=await json('/api/jobs/'+j.id+'/preview?generation='+encodeURIComponent(b.generation)+'&shadow='+(shadow?'1':'0')+'&recommended='+(r?'1':'0'));
  if(snapshot.generation!==b.generation)throw Error('winner changed; reload');
  const assets=snapshot.assets,blob=n=>{const a=assets[n];if(!a)throw Error('Preview missing: '+n);return new Blob([Uint8Array.from(atob(a.data),x=>x.charCodeAt(0))],{type:a.mime})};
  const url=n=>{const u=URL.createObjectURL(blob(n));newUrls.push(u);return u};
  const imageUrls=names.map(url),css=await blob(compact?compactName:fullName).text(),fullUrl=url(fullName),compactUrl=compact?url(compactName):null,pngUrl=!shadow||v.rendered?url(pngName):null;
  await Promise.all(imageUrls.map(u=>{const im=new Image();im.src=u;return im.decode()}));
  if(s!==serial||id!==j.id)return;
  release();urls=newUrls.splice(0);$('overlay_views').hidden=!j.overlay;slots.forEach((n,i)=>{$(n).src=imageUrls[i];$(n).hidden=false});
  latestCss=css;if(!dirty)$('css').value=css;
  $('cssstate').textContent=dirty?'Working copy edited · new native winner':r?'Compact reconstruction · native validation at '+r.checks+' sizes':shadow?(v.rendered?'Border variant · natively measured':'Border variant · not validated'):b.compact?'Compact · '+b.compact_checks+' GTK sizes exact':b.replayed?'Full CSS · natively validated':'Natively measured intermediate result';
  link($('download'),compactUrl);link($('downloadpng'),pngUrl);link($('canonical'),fullUrl);$('download').download=compactName;$('canonical').download=fullName;$('downloadpng').download=pngName;
  $('border_variant_preview').hidden=!(shadow&&v.rendered);if(shadow&&v.rendered)$('border_variant_img').src=pngUrl;else $('border_variant_img').removeAttribute('src');
  stamp=k;$('copy').disabled=false;$('restore').disabled=false;zoom()
 }finally{for(const u of newUrls)URL.revokeObjectURL(u)}
}
function timing(j){
 if(j?.status==='done'&&j.updated>j.created){
  const elapsed=j.updated-j.created;
  $('speed').textContent=fmt(j.physical/elapsed)+' renders/s · '+elapsed.toFixed(2)+' s from creation to last update (including pauses)';return
 }
 const obs=j?.runtime_observation;
 if(obs?.average!=null){
  const remaining=Math.max(0,j.budget-j.physical),rate=obs.rate;
  const eta=rate>0&&j.status==='running'?Math.ceil(remaining/rate):null;
  $('speed').textContent=(rate!=null&&j.status==='running'?fmt(rate)+' renders/s (last '+fmt(obs.window)+' s) · ':'')+'Avg. '+fmt(obs.average)+' renders/s · '+fmt(obs.observed_seconds)+' s observed runtime'+(eta!=null?' · Estimated time remaining: '+Math.floor(eta/60)+' min '+eta%60+' s':'');return
 }
 const now=Date.now()/1000;
 if(!j||j.status!=='running'){throughput=[];$('speed').textContent='Throughput and remaining time —';return}
 const last=throughput.at(-1),key=j.id+':'+j.budget+':'+j.chains.length;
 if(!last||last.key!==key||j.physical<last.physical||now-last.t>12)throughput=[];
 throughput.push({key,t:now,physical:j.physical});
 while(throughput.length>2&&now-throughput[0].t>30)throughput.shift();
 const first=throughput[0],dt=now-first.t,rate=dt>0?(j.physical-first.physical)/dt:0;
 if(dt<5||rate<=0){$('speed').textContent='Measuring throughput …';return}
 const remaining=(j.quality_depth?.reserve||j.dynamic_budget?.reserve||0)+j.chains.filter(x=>['queued','running'].includes(x.status)).reduce((a,x)=>a+Math.max(0,x.cap-x.physical),0);
 const seconds=Math.ceil(remaining/rate),hours=Math.floor(seconds/3600),mins=Math.floor(seconds%3600/60),secs=seconds%60;
 $('speed').textContent=fmt(rate)+' renders/s (last '+fmt(dt)+' s) · Time remaining at current throughput: '+(hours?hours+' h ':'')+mins+' min '+secs+' s';
}
function status(j){
 $('preview_original').hidden=!j?.seed_source;
 if(j?.seed_source&&seededJob!==j.id){seededJob=j.id;scheduleLive('original',j)}
 if(guided){
  if(j?.status==='done'&&$('message').textContent.includes('queued'))message('Reconstruction completed.');
  $('workspace').classList.toggle('idle',!j);
  $('management').hidden=!j;
  $('decision').textContent=j?.initial_plan?('At start · '+j.initial_plan.reason+(j.workload?.last?' · Image analysis · '+({balanced:'comparable groups',explore:'independent search leading',exchange:'model-exchanging chains leading'}[j.workload.last.mode])+' · '+fmt(j.workload.decisions)+' budget decisions':'')):'';
  $('active_plan').textContent=j?('Search strategy · '+(j.dynamic_budget?'Dynamic budget allocation':j.quality_depth?'Quality stages':j.cooperation?'Cooperative search':j.async_cooperation?'Asynchronous cooperation':'Independent search')+(j.overlay?' · Overlay':'')):'';
 }
 const changed=current?.id!==j?.id;if(changed){const rec=serverInfo?.performance_profile?.recommendations;const family=j?.overlay?(j.budget>=65536?'overlay-escape':'overlay'):(j?.w*j?.h<=1024?'small':'medium');$('expand_count').value=Math.min(serverInfo?.max_chains||32,Math.max((j?.chains.length||1)+1,rec?.[family]||1));$('expand_extra').value=0}if(changed||current?.worker_limit!==j?.worker_limit)$('active_worker_limit').value=j?.worker_limit||1;current=j;timing(j);const busy=j&&['queued','running','pausing'].includes(j.status),same=j&&serverInfo&&Object.keys(j.runtime).length===Object.keys(serverInfo.runtime).length&&Object.keys(j.runtime).every(k=>j.runtime[k]===serverInfo.runtime[k]),b=j?.best;
 $('jobtitle').textContent=j?j.name+' · '+j.w+' × '+j.h+' px':'No job selected';$('state').textContent=j?stateNames[j.status]||j.status:'Ready';$('physical').textContent=j?fmt(j.physical)+' / '+fmt(j.budget)+' renders':'0 / 0 renders';$('validation').textContent='Additional validation: '+fmt(j?.validation)+(b?.compact_draws?' · Compact validation (winner): '+fmt(b.compact_draws):'')+(b?.border_variant?.draws?' · Border variant: '+fmt(b.border_variant.draws):'')+(b?.recommendation_draws?' · Compact selection: '+fmt(b.recommendation_draws):'');$('progress').max=j?.budget||1;$('progress').value=j?.physical||0;displayResultMetrics(j);$('seconds').textContent=j?dec(j.seconds)+' s':'—';$('quality').textContent=b?'Premultiplied RGBA channels · max channel error '+(recommendedResult(j)?.metrics||b.metrics).max_channel_error+' · pixels painted outside the contour '+(recommendedResult(j)?.metrics||b.metrics).exterior_paint_pixels+(j.runtime.mode==='source-only'?' · SOURCE-ONLY TEST':' · GTK Source-/Canonical-Pair'):'Native preview appears after the first committed search segment.';
 const o=j?.overlay,om=b?.overlay_metrics;
 $('mae_label').textContent=o?'RGB MAE on background':'Premul-RGBA MAE';$('exact_label').textContent=o?'Exact measurement pixels':'Exact visible pixels';
 $('target_label').textContent=o?'Screenshot · overlay region':'Original PNG';$('best_label').textContent=o?'GTK overlay + background':recommendedResult(j)?'Compact GTK render':'Best GTK render';$('diff_label').textContent=o?'RGB difference (blue: excluded)':'Amplified pixel difference';
 if(o){
 $('quality').textContent='Experimental overlay reconstruction · '+({tile:'Tiled background',stripes:'Striped background',reference:'Reference image'}[o.background]||o.background)+' · '+fmt(o.measured)+' measurement pixels · '+fmt(o.excluded)+' excluded (blue). Green: alpha anchor pixels; yellow: RGB measurement only.'+(om?' Search score (4 × RGB error sum + alpha anchor term): '+fmt(om.score)+' · Alpha-MAE '+dec(om.alpha_mae)+' · max RGB channel error '+om.max_channel_error+'.':'')+' No guarantee of unique original alpha.';}
 $('jobmeta').textContent=j?(j.warm_provenance||'Cold start from PNG')+(j.async_cooperation?' · asynchronous cooperation':'')+(Object.keys(j.peer_quarantine||{}).length?' · '+fmt(Object.values(j.peer_quarantine).reduce((a,b)=>a+b,0))+' peer candidates rejected · '+fmt(Object.values(j.peer_quarantine).filter(n=>n>=3).length)+' chains without further cooperation':'')+(j.recovery?' · Historical '+fmt(j.recovery.historical_physical)+' renders (previous job)':'')+(j.tail_donations?' · '+fmt(j.tail_donations)+' remaining-budget transfers':'')+(j.cost_aware?' · cost-aware search':'')+(j.dynamic_budget?' · Dynamic budget · '+fmt(j.dynamic_budget.active)+' active/queued chains · '+fmt(j.dynamic_budget.grants.reduce((a,b)=>a+b,0))+' budget grants · Reserve '+fmt(j.dynamic_budget.reserve)+' renders':'')+(j.quality_depth?' · Quality stage '+fmt(j.quality_depth.stage)+' · Reserve '+fmt(j.quality_depth.reserve)+' renders':'')+(j.adaptive_math&&j.w*j.h<=4096&&Math.max(j.w,j.h)<=256?' · adaptive mathematics':' · structural strategy')+(j.alpha_geometry?.active?` · Alpha region ${j.alpha_geometry.w} × ${j.alpha_geometry.h} at (${j.alpha_geometry.x}, ${j.alpha_geometry.y})`:'')+(j.overlay?' · overlay background matching · no learning memory':'')+(j.cooperation==='pioneer'?' · Cooperative pioneer phase':j.cooperation==='released'?' · Shared seed model released':'')+(same?'':' · different runtime version'):'Jobs are stored locally.';$('pause').disabled=!busy||j.status==='pausing';$('resume').disabled=!j||busy||!same||!j.chains.some(x=>['paused','interrupted','error'].includes(x.status));$('extend').disabled=!j||busy||!same||((j.quality_depth||j.dynamic_budget)&&b?.l1===0)||!j.chains.some(x=>x.l1!==0&&(x.status!=='done'||['budget','portfolio-exhausted'].includes(x.stop)));$('delete').disabled=!j||busy||j.scales.some(x=>['queued','running'].includes(x.status));$('scale').disabled=!b||!same;link($('diagnostic'),j&&!busy&&!j.scales.some(x=>['queued','running'].includes(x.status))?'/api/jobs/'+j.id+'/diagnostic':null);$('runtimeinfo').textContent=j?JSON.stringify(j.runtime,null,2):'';
 $('active_worker_limit').max=Math.min(j?.chains.length||1,serverInfo?.max_workers||1);$('auto_workers').disabled=$('apply_workers').disabled=!same||!j||j.status==='pausing';$('active_workers').textContent=j?fmt(j.running_workers)+' active / '+fmt(j.worker_limit)+' allowed · '+fmt(j.chains.length)+' search chains':'—';
 const canExpand=j&&!j.quality_depth&&!j.dynamic_budget&&j.cooperation!=='pioneer'&&same&&!busy&&j.desired==='pause'&&j.best?.l1>0&&j.chains.length<(serverInfo?.max_chains||32)&&j.chains.some(x=>['paused','interrupted','error'].includes(x.status));
 $('enable_dynamic').disabled=!(j&&same&&!busy&&!j.dynamic_budget&&!j.quality_depth&&!j.cooperation&&b?.l1>0&&!j.scales.some(x=>['queued','running'].includes(x.status)));
 $('actual_workers').textContent=j?fmt(j.running_workers)+' active / '+fmt(j.worker_limit)+' allowed · '+fmt(j.chains.length)+' search chains · '+(j.worker_mode==='auto'?'Automatic':'Manual'):'—';
 const p=j?.pipeline;const recent=j?.runtime_scaling?.at(-1);
 $('pipeline_info').textContent=p?.covered?('Pipeline (cumulative exclusive worker time) · '+fmt(p.covered)+' / '+fmt(j.physical)+' renders recorded · '+fmt(p.seconds)+' s\n'+p.stages.map(x=>({gtk_start:'GTK process startup',gtk_css:'GTK CSS and style',gtk_paint:'GTK painting',gtk_pixels:'Pixel transfer',gtk_transport:'GTK communication and wait time',gtk_draw:'Other GTK overhead',fit_solver:'Solver internals',fit_jacobian:'Derivatives',fit_residual:'Residuals',fit_lookup:'Cache lookup',fit_reuse:'Reused fits',math_fit:'Fit preparation and completion'}[x.stage]||x.stage)+': '+dec(x.percent)+' % · '+fmt(x.seconds)+' s · '+fmt(x.calls)+' calls').join('\n')+(p.events?'\nGTK · New keys '+fmt(p.events.geometry_new)+' · restarts '+fmt(p.events.geometry_return)+' · cold checks '+fmt(p.events.geometry_cold)+' · hits '+fmt(p.events.geometry_hit)+'\nGeometry deferred '+fmt(p.events.geometry_deferred)+' · scalar steps '+fmt(p.events.scalar_steps)+' · derivatives reused '+fmt(p.events.jac_reuse||0)+' · small equation systems '+fmt(p.events.compact_solve||0)+' · residual stops '+fmt(p.events.residual_stop||0)+' · paused fits '+fmt(p.events.fit_pause||0)+'\nGTK · protected resumptions '+fmt(p.events.pool_promotions||0)+' · geometry search limited '+fmt(p.events.geometry_thinned||0)+'\nGradient positions · proposals '+fmt(p.events.axis_proposals||0)+' · natively improved '+fmt(p.events.axis_wins||0):'')+(recent?'\nLast runtime test: '+recent.kind+' · '+(recent.trial??recent.workers??'—')+' workers':'')):'No pipeline measurements for this job yet.';
 $('expand_chains').disabled=!canExpand;$('expand_count').min=(j?.chains.length||1)+1;
 if($('chain_details').open)renderChains(j);
 if(!b){$('copy').disabled=true;$('restore').disabled=true}if(j&&j.chains.some(x=>x.error))message([...new Set(j.chains.filter(x=>x.error).map(x=>x.error))].map(e=>fmt(j.chains.filter(x=>x.error===e).length)+' chain(s): '+e).join(' | '),true)
}
function renderChains(j){
 $('chainrows').replaceChildren(...(j?.chains||[]).map(x=>{const e=document.createElement('div');e.className='chain';e.textContent=`Chain ${x.idx+1} · ${stateNames[x.status]||x.status} · ${fmt(x.physical)} / ${fmt(x.cap)} · ${fmt(x.commits)} Checkpoints · ${fmt(x.seen_count)} Fingerprints${x.stop?' · '+x.stop:''}${j.peer_quarantine?.['c'+x.idx]?' · '+fmt(j.peer_quarantine['c'+x.idx])+' peer rejections':''}${x.error?' · '+x.error:''}`;return e}));
}
$('chain_details').ontoggle=()=>{if($('chain_details').open)renderChains(current)};
async function showScales(j){const k=JSON.stringify(j.scales)+j.best?.generation;if(k===scaleStamp)return;const token=serial;const divs=[];for(const r of j.scales){const el=document.createElement('div');el.className='scale-item';const text=document.createElement('div');text.textContent=r.w+' × '+r.h+' · '+(stateNames[r.status]||r.status)+(r.source_sha!==j.best?.generation?' · previous winner':'')+(r.error?' · '+r.error:'');el.append(text);if(r.status==='done'){const base='/api/jobs/'+j.id+'/scales/'+r.id+'/';const a=await json(base+'result.json');const p=document.createElement('p');p.textContent=a.metrics?'Reference MAE '+dec(a.metrics.mae):'Without independent reference';text.append(p);if(typeof a.compact_matches==='boolean'){const c=document.createElement('p');c.textContent=a.compact_matches?'Compact CSS is also pixel-identical':'Compact CSS differs – use full CSS';text.append(c)}const im=document.createElement('img');im.alt='Native size preview';im.src=base+'preview.png';el.append(im)}divs.push(el)}if(id===j.id&&token===serial){$('scalerows').replaceChildren(...divs);scaleStamp=k}}
async function getInfo(){serverInfo=await json('/api/status');restoreServerPreferences(serverInfo.form);document.documentElement.dataset.theme=preferenceRecord?.values?.theme||serverInfo.theme;$('memory').textContent=fmt(serverInfo.memory_winners)+' qualified winners';$('workers').textContent=serverInfo.workers.filter(w=>w.alive).length+'/'+serverInfo.workers.length+' native workers · '+serverInfo.worker_selection;$('chains').max=serverInfo.max_chains||32;$('expand_count').max=serverInfo.max_chains||32;const p=serverInfo.performance_profile;
 $('performance_profile').textContent=p?.strategies?('Strategy profile · physical cores '+(p.topology.physical??'unknown')+' · '+Object.keys(p.strategies).length+' measured recommendations'+(p.complete?'':' (partial benchmark)')+' · '+Object.entries(p.strategies).filter(([k])=>k.startsWith('overlay')).map(([k,v])=>k.replace('overlay-escape','Long overlay run').replace('overlay','Overlay')+': '+v.workers+' workers / '+v.chains+' chains').join(' · ')):p?'Recommended search chains: small '+p.recommendations.small+' · medium/large '+p.recommendations.medium+' · Overlay '+p.recommendations.overlay+' · Long overlay run '+p.recommendations['overlay-escape']+(p.complete?'':' (partial benchmark)'):'No current automatic search profile (fallback or manual workers).';
 $('chains').disabled=$('auto_chains').checked;}
async function refreshWinner(selected,read=json,display=showWinner,update=status){
 for(let attempt=0;attempt<2;attempt++){
  const j=selected?await read('/api/jobs/'+selected):null;
  if(id!==selected)return null;
  update(j);
  if(!j?.best)return j;
  const before=serial;
  try{await display(j);return j}
  catch(e){
   if(e.status!==409)throw e;
   if(attempt||id!==selected||serial!==before+1)return null;
  }
 }
}
async function poll(){if(polling)return;polling=true;try{if(!serverInfo)await getInfo();const before=id,rows=await json('/api/jobs?summary=1');if(before!==id)return;if(!id&&rows.length){id=rows[0].id;clearView()}if(id&&!rows.some(x=>x.id===id)){id=rows[0]?.id||'';clearView()}const key=JSON.stringify(rows.map(j=>[j.id,j.name,j.status]));
 if(key!==listKey){$('jobs').replaceChildren(new Option(rows.length?'Select job':'No jobs',''),...rows.map(j=>new Option(j.name+' · '+(stateNames[j.status]||j.status),j.id)));listKey=key}
 $('jobs').value=id;const selected=id;const j=await refreshWinner(selected);if(j&&id===selected)await showScales(j)}catch(e){if(!String(e.message).includes('winner changed'))message(e.message,true)}finally{polling=false}}
$('jobs').onchange=()=>{id=$('jobs').value;clearView();$('scalerows').replaceChildren();message('');poll()};
for(const k of ['dynamic_budget','quality_depth','cooperative','async_cooperation']){
 $(k).onchange=()=>{
   if(!$(k).checked){capturePreferences();return;}
   if(k==='dynamic_budget'){for(const n of ['quality_depth','cooperative','async_cooperation'])$(n).checked=false;}
   else if(k==='quality_depth'||k==='cooperative'||k==='async_cooperation')$('dynamic_budget').checked=false;
   if(k==='cooperative'){ $('quality_depth').checked=false;$('async_cooperation').checked=false; }
   if(k==='quality_depth'||k==='async_cooperation')$('cooperative').checked=false;
   capturePreferences();
 };
}
$('create').onsubmit=async e=>{e.preventDefault();$('start').disabled=true;try{if(pendingSelection)throw Error('Clipboard image is still being read');const f=selectedFile;if(!f||f.size>maxImageBytes)throw Error('Select PNG up to 4 MiB');const on=$('remove_overlay').checked,token=selectionSerial;
 const version=formVersion;
 const common={name:f.name,reuse:!on&&$('reuse').checked,remember:!on&&$('remember').checked,seed_css:$('seedcss').value};
 const options=guided&&$('profile').value!=='custom'
  ? {...common,profile:$('profile').value}
  : {...common,budget:integer('budget'),chains:$('auto_chains').checked?'auto':integer('chains'),seed:integer('seed'),cooperative:$('cooperative').checked,async_cooperation:$('async_cooperation').checked,cost_aware:$('cost_aware').checked,quality_depth:$('quality_depth').checked,dynamic_budget:$('dynamic_budget').checked,adaptive_math:!on&&$('adaptive_math').checked,};
 if(on)message('Analyzing overlay and background automatically …');
 const input=on?await overlaySetup(f,$('overlay_ref').files[0]):{png:await bytes(f)};
 if(version!==formVersion)throw Error('Settings changed. Please start again.');
 if(token!==selectionSerial||f!==selectedFile)throw Error('Image was changed during analysis. Please start again.');
 const j=await json('/api/jobs',{...options,...input});id=j.id;clearView();message((on?'Overlay separated – native background matching queued':'Job queued')+(j.plan?' · '+fmt(j.plan.budget)+' renders · '+(j.plan.dynamic_budget?'dynamic':'independent'):'')+(j.chains?' · '+j.chains+' search chains · '+j.workers+' workers':''));poll()}catch(e){message(e.message,true)}finally{$('start').disabled=false}};
async function action(n,v={}){if(!id)return;try{await json('/api/jobs/'+id+'/'+n,v);message(n==='pause'?'Pause requested':n==='delete'?'Job deleted':n==='expand-chains'?'Search chains expanded – job remains paused':n==='workers'?'Worker limit saved – change at checkpoint':n==='enable-dynamic'?'Dynamic budget allocation enabled – resume or select additional budget':'Resume requested');if(n==='delete'){id='';clearView()}poll();getInfo().catch(()=>{})}catch(e){message(e.message,true)}}$('auto_chains').onchange=()=>{$('chains').disabled=$('auto_chains').checked};$('expand_chains').onclick=()=>{try{action('expand-chains',{chains:integer('expand_count'),extra:integer('expand_extra')})}catch(e){message(e.message,true)}};$('enable_dynamic').onclick=()=>{if(confirm('Permanently enable dynamic budget allocation for this job? Committed search states are preserved.'))action('enable-dynamic')};$('auto_workers').onclick=()=>action('workers',{workers:'auto'});$('apply_workers').onclick=()=>{try{action('workers',{workers:integer('active_worker_limit')})}catch(e){message(e.message,true)}};$('pause').onclick=()=>action('pause');$('resume').onclick=()=>action('resume',{extra:0});$('extend').onclick=()=>{try{action('resume',{extra:integer('extra')})}catch(e){message(e.message,true)}};$('delete').onclick=()=>{if(confirm('Delete this job including checkpoints? Learning memory is preserved.'))action('delete')};
$('result_mode').onchange=()=>{
 if(dirty&&!confirm('Discard the edited working copy and switch reconstruction result?')){$('result_mode').value=$('result_mode').value==='compact'?'accuracy':'compact';return}
 clearLive();dirty=false;stamp='';serial++;$('border_mode').value='border';for(const n of ['download','canonical','downloadpng'])link($(n),null);$('copy').disabled=$('restore').disabled=true;poll();
};
$('border_mode').onchange=()=>{
 if(dirty&&!confirm('Discard the edited working copy and switch border variant?')){$('border_mode').value=stamp.endsWith(':shadow')?'shadow':'border';return}
 clearLive();dirty=false;stamp='';serial++;for(const n of ['download','canonical','downloadpng'])link($(n),null);$('copy').disabled=$('restore').disabled=true;poll();
};
$('css').oninput=()=>{dirty=$('css').value!==latestCss;$('cssstate').textContent=dirty?'Working copy · live source preview':'Measured CSS version';scheduleLive('edited')};$('restore').onclick=()=>{$('css').value=latestCss;dirty=false;$('cssstate').textContent=$('border_mode').value==='shadow'?'Border variant · saved version':'Measured CSS version';scheduleLive('edited')};$('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('css').value);message('CSS copied')}catch{$('css').select();message('CSS selected – please copy manually')}};
$('scale').onclick=async()=>{try{if(!current?.best)throw Error('No winner');const f=$('sref').files[0];if(f&&f.size>4*1024*1024)throw Error('Reference too large');await json('/api/jobs/'+id+'/scale',{w:integer('sw'),h:integer('sh'),generation:current.best.generation,reference:f?await bytes(f):null});message('Native size check queued');poll()}catch(e){message(e.message,true)}};
$('theme').onclick=async()=>{try{const r=await json('/api/settings',{theme:document.documentElement.dataset.theme==='dark'?'light':'dark'});document.documentElement.dataset.theme=r.theme;if(serverInfo)serverInfo.theme=r.theme;capturePreferences()}catch(e){message(e.message,true)}};
const hints={
 auto:'Adjusts search effort and strategy to image size and local performance profile.',
 fast:'4,096 renders for a first impression. You can extend the search later.',
 balanced:'16,384 renders with independent search chains for a fixed effort.',
 quality:'65,536 renders. Searches longer and exchanges models where possible. A better result is not guaranteed.',
 custom:'Set budget and search strategy yourself. These settings apply only to this profile.'
};
const guided=Boolean($('profile')?.value);
let previewUrl='',planVersion=0,formVersion=0,listKey='';
async function updatePlan(){
 const ticket=++planVersion,profile=$('profile').value,custom=profile==='custom';
 $('profile_hint').textContent=hints[profile];
 $('expert').disabled=$('expert').hidden=!custom;
 $('chains').disabled=$('auto_chains').checked;
 const overlay=$('remove_overlay').checked,f=selectedFile;
 $('plan').textContent='';
 if(previewUrl){URL.revokeObjectURL(previewUrl);previewUrl=''}
 for(const n of ['local_preview','thumb']){$(n).hidden=true;$(n).removeAttribute('src')}
 $('invitation').hidden=false;
 $('preview_title').textContent='From PNG to GTK Style';
 $('preview_info').textContent='Automatic mode is sufficient for a normal PNG. The file stays on your computer.';
 if(!f)return;
 try{
  const header=new DataView(await f.slice(0,24).arrayBuffer());
  if(ticket!==planVersion)return;
  if(header.byteLength<24||header.getUint32(0)!==0x89504e47||header.getUint32(4)!==0x0d0a1a0a||header.getUint32(12)!==0x49484452)throw Error('Invalid PNG header.');
  const w=header.getUint32(16),h=header.getUint32(20);
  if(w<2||h<2||w>512||h>512||w*h>65536)throw Error('Select a PNG with 2 to 512 px per side and at most 65,536 pixels.');
  previewUrl=URL.createObjectURL(f);
  for(const n of ['local_preview','thumb']){$(n).src=previewUrl;$(n).hidden=false}
  $('invitation').hidden=true;
  $('preview_title').textContent=f.name;
  $('local_preview').style.width=Math.min(440,6*w)+'px';
  $('preview_info').textContent=w+' × '+h+' px · '+fmt(f.size)+' bytes · Input preview';
  if(custom)return;
  const p=await json('/api/plan',{profile,w,h,overlay});
  if(ticket!==planVersion)return;
  $('plan').textContent=fmt(p.budget)+' renders · '+(p.dynamic_budget?'Dynamic':'Independent')+'\n'+p.chains+' search chains · '+p.workers+' workers at start\n'+p.reason+(overlay?'\nPreliminary until background separation.':'');
 }catch(e){if(ticket===planVersion)$('plan').textContent='Preview unavailable. '+e.message}
}
if(guided){
 $('profile').onchange=()=>{updatePlan();capturePreferences()};
 $('remove_overlay').onchange=()=>{overlayToggle();updatePlan();capturePreferences();if($('seedcss').value.trim())scheduleLive('seed')};
 $('create').oninput=()=>{formVersion++;capturePreferences()};
 $('board').ondragover=e=>{e.preventDefault();$('board').classList.add('over')};
 $('board').ondragleave=()=>$('board').classList.remove('over');
 $('board').ondrop=e=>{$('board').ondragleave();$('drop').ondrop(e)};
 updatePlan();
}
$('auto_chains').onchange=()=>{$('chains').disabled=$('auto_chains').checked;capturePreferences()};

// Persist preferences independently of the source manifest and active jobs.
const preferenceKey='pic2gtk.preferences.v1';
const preferenceFlags=['auto_chains','cooperative','async_cooperation','cost_aware','dynamic_budget','quality_depth','adaptive_math','remove_overlay','reuse','remember'];
const preferenceRanges={budget:[32,9007199254740990],chains:[1,32],seed:[0,4289967296],extra:[2,9007199254740990],sw:[2,512],sh:[2,512]};
const preferenceNums=Object.keys(preferenceRanges);
const preferenceTexts=['profile','zoom','seedcss'];
let preferenceRecord=null,preferencesHydrated=false,preferenceTimer=null;
function localPreferences(){
 try{const p=JSON.parse(globalThis.localStorage?.getItem(preferenceKey)||'null');return p&&Number.isSafeInteger(p.updated)&&p.values&&typeof p.values==='object'?p:null}catch{return null}
}
function saveLocalPreferences(p){try{globalThis.localStorage?.setItem(preferenceKey,JSON.stringify(p))}catch{}}
function applyPreferences(p){
 if(!p?.values)return;
 const v=p.values;standardChecks=null;
 for(const n of preferenceFlags)if(typeof v[n]==='boolean')$(n).checked=v[n];
 for(const n of preferenceNums)if(Number.isSafeInteger(v[n])&&v[n]>=preferenceRanges[n][0]&&v[n]<=preferenceRanges[n][1])$(n).value=String(v[n]);
 for(const n of preferenceTexts)if(typeof v[n]==='string')$(n).value=v[n];
 if($('seedcss').value.trim())$('seed_details').open=true;
 if(v.theme==='dark'||v.theme==='light')document.documentElement.dataset.theme=v.theme;
 overlayToggle();$('chains').disabled=$('auto_chains').checked;
 if(guided)updatePlan();zoom()
}
function restoreServerPreferences(p){
 if(preferencesHydrated)return;
 preferencesHydrated=true;
 const candidate=p&&(!preferenceRecord||p.updated>preferenceRecord.updated)?p:preferenceRecord;
 if(candidate){preferenceRecord=candidate;saveLocalPreferences(candidate);applyPreferences(candidate)}
 if(candidate&&(!p||candidate.updated>p.updated))flushPreferences();
}
function capturePreferences(){
 const values={};
 for(const n of preferenceFlags)values[n]=standardChecks&&n in standardChecks?standardChecks[n]:Boolean($(n).checked);
 for(const n of preferenceNums){const x=$(n).valueAsNumber;if(Number.isSafeInteger(x)&&x>=preferenceRanges[n][0]&&x<=preferenceRanges[n][1])values[n]=x}
 // Keep the last valid numeric value if an input is temporarily empty.
 for(const n of preferenceNums)if(!(n in values)&&preferenceRecord?.values&&n in preferenceRecord.values)values[n]=preferenceRecord.values[n];
 for(const n of preferenceTexts)if(typeof $(n).value==='string'&&$(n).value)values[n]=$(n).value;else if(n==='seedcss')values[n]='';
 const theme=document.documentElement.dataset.theme;if(theme==='dark'||theme==='light')values.theme=theme;
 preferenceRecord={updated:Math.max(Date.now(),(preferenceRecord?.updated||0)+1),values};
 saveLocalPreferences(preferenceRecord);
 if(typeof setTimeout==='function'){
  clearTimeout(preferenceTimer);preferenceTimer=setTimeout(flushPreferences,500);
 }
}
async function flushPreferences(){
 if(!preferenceRecord)return;
 const snapshot=preferenceRecord;
 try{await json('/api/settings',{form:snapshot,...(snapshot.values.theme?{theme:snapshot.values.theme}:{})})}catch(e){/* browser-local backup is retained */}
}
preferenceRecord=localPreferences();
if(preferenceRecord)applyPreferences(preferenceRecord);
for(const n of ['extra','sw','sh'])$(n).oninput=capturePreferences;
const previousZoom=$('zoom').onchange;$('zoom').onchange=()=>{previousZoom();capturePreferences()};
globalThis.window?.addEventListener?.('pagehide',()=>{
 if(preferenceRecord)try{fetch('/api/settings',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json','X-PIC2GTK-Client':'rc4-p3'},body:JSON.stringify({form:preferenceRecord,...(preferenceRecord.values.theme?{theme:preferenceRecord.values.theme}:{})})}).catch(()=>{})}catch{}
});

// Latest-only, debounced native source preview. No winner, checkpoint or
// search budget is changed. Pending input invalidates older replies.
let liveToken=0,liveTimer=null,liveBusy=false,liveTask=null,seededJob='';
function clearLive(){
 liveToken++;liveTask=null;if(typeof clearTimeout==='function')clearTimeout(liveTimer);
 $('live_preview').hidden=true;$('live_stats').hidden=$('live_images').hidden=true;$('seed_preview_mae').textContent='';
 for(const n of ['target','render','diff']){$('live_'+n).hidden=true;$('live_'+n).removeAttribute('src')}
}
function scheduleLive(kind,job=null){
 // The simulated browser harness does not expose timers.
 if(typeof setTimeout!=='function')return;
 const css=kind==='original'?job?.seed_source:kind==='seed'?$('seedcss').value:$('css').value;
 const file=kind==='seed'?selectedFile:null;
 const targetJob=kind==='original'?job?.id:kind==='edited'?id:(!file?id:null);
 clearLive();
 if(!css?.trim()||!css.includes('{')||(!file&&!targetJob))return;
 const task={ticket:liveToken,kind,css,file,job:targetJob,overlay:kind==='seed'&&!!file&&$('remove_overlay').checked,
             reference:kind==='seed'&&file?$('overlay_ref').files[0]:null};
 liveTask=task;$('live_preview').hidden=false;
 $('live_scope').textContent=kind==='original'?'Original seed':kind==='seed'?'Seed CSS':'Edited result';
 $('live_status').textContent='Waiting for native GTK preview …';
 if(kind==='seed')$('seed_preview_mae').textContent='Waiting for native preview …';
 liveTimer=setTimeout(runLive,450);
}
async function runLive(){
 if(liveBusy||!liveTask)return;
 const task=liveTask;liveTask=null;liveBusy=true;
 try{
  if(task.ticket!==liveToken)return;
  $('live_status').textContent='Rendering CSS natively …';
  const input=task.job?{job:task.job}:task.overlay?await overlaySetup(task.file,task.reference):{png:await bytes(task.file)};
  if(task.ticket!==liveToken)return;
  const r=await json('/api/css-preview',{...input,css:task.css});
  if(task.ticket!==liveToken)return;
  const m=r.metrics,o=r.overlay_metrics;
  $('live_mae_label').textContent=o?'RGB MAE on background':'Premul-RGBA MAE';
  $('live_mae').textContent=dec(o?o.rgb_mae:m.mae);
  $('live_exact').textContent=o?exactPixels(o.exact_pixels,o.measured):exactPixels(m.visible_exact_pixels,m.visible_total_pixels);
  $('live_max').textContent=fmt(o?o.max_channel_error:m.max_channel_error);
  $('live_target_label').textContent=o?'Screenshot · overlay region':'Original PNG';
  $('live_render_label').textContent=o?'Edited GTK overlay + background':'Edited CSS · native GTK';
  for(const n of ['target','render','diff']){const el=$('live_'+n);el.src='data:image/png;base64,'+r.images[n];el.hidden=false}
  $('live_stats').hidden=$('live_images').hidden=false;
  $('live_status').textContent='Native GTK source preview · '+r.width+' × '+r.height+' px. Search result unchanged.';
  const label='Native source preview MAE '+dec(o?o.rgb_mae:m.mae);
  if(task.kind==='seed')$('seed_preview_mae').textContent=label;
  else if(dirty)$('cssstate').textContent=label+' · working copy';
 }catch(e){
  if(task.ticket===liveToken){
   if(e.status===409){liveTask=task;liveTimer=setTimeout(runLive,500)}
   else {$('live_status').textContent='Preview unavailable: '+e.message;if(task.kind==='seed')$('seed_preview_mae').textContent='Preview unavailable: '+e.message;}
  }
 }finally{
  liveBusy=false;
  if(liveTask){clearTimeout(liveTimer);liveTimer=setTimeout(runLive,450)}
 }
}
$('seedcss').oninput=()=>scheduleLive('seed');
$('overlay_ref').onchange=()=>{if($('seedcss').value.trim())scheduleLive('seed')};
$('preview_seed').onclick=()=>scheduleLive('seed');
$('preview_edited').onclick=()=>scheduleLive('edited');
$('preview_original').onclick=()=>{if(current?.seed_source){$('css').value=current.seed_source;dirty=true;$('cssstate').textContent='Original seed · working copy';$('copy').disabled=false;scheduleLive('original',current)}};
$('use_seed').onclick=()=>{
 $('seedcss').value=$('css').value;$('seed_details').open=true;formVersion++;capturePreferences();
 message('Edited CSS copied to seed input. Select the corresponding PNG and start a new reconstruction.');
 scheduleLive('seed');
};
$('live_close').onclick=clearLive;

// One-shot browser-local handoff; stays a normal PNG selection, not a job.
if(typeof location!=='undefined'&&location.hash==='#spatial'){
 try{
  const k='pic2gtk.spatial.v1',data=sessionStorage.getItem(k);sessionStorage.removeItem(k);
  history.replaceState(null,'','/');
  if(!data||!data.startsWith('data:image/png;base64,')||data.length>6*1024*1024)throw Error('No valid spatial PNG transfer.');
  const raw=Uint8Array.from(atob(data.slice(22)),c=>c.charCodeAt(0));
  selectPng(new File([raw],'spatial-rgba.png',{type:'image/png'}),'Spatial PNG imported');
 }catch(e){message(e.message||'Could not import spatial PNG.',true);}
}
poll();setInterval(poll,1800);setInterval(()=>getInfo().catch(()=>{}),10000);
