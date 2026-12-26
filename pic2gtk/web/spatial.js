'use strict';
(function(){
const $=id=>document.getElementById(id), core=PIC2GTKSpatial, key='pic2gtk.spatial.v1';
const fmt=n=>n.toLocaleString('en-US'), el=(tag,txt='',cls='')=>{const e=document.createElement(tag);e.textContent=txt;if(cls)e.className=cls;return e;};
let sourceImage=null,referenceImage=null,result=null,revision=0,rows=[];
function status(s='',err=false){$('status').textContent=s;$('status').classList.toggle('error',err);}
function paint(canvas,im){canvas.width=im.width;canvas.height=im.height;const c=canvas.getContext('2d');const pixels=c.createImageData(im.width,im.height);pixels.data.set(im.data);c.putImageData(pixels,0,0);canvas.hidden=false;}
function zoom(){
    for(const id of ['source','result','mask','referenceImage']){
        const c=$(id);if(c.hidden)continue;
        const maxHeight=Math.max(160,(window.innerHeight||800)*.60-12);
        const fit=Math.min(c.width*8,(id==='source'?$('sourceViewport'):id==='referenceImage'?$('referenceViewport'):c.parentElement).clientWidth-2,maxHeight*c.width/c.height);
        c.style.width=($('zoom').value==='fit'?Math.max(1,fit):c.width*Number($('zoom').value))+'px';
    }
}
const sideNames={top:'Top',right:'Right',bottom:'Bottom',left:'Left',fill:'Interior'};
function selectedPoints(){
    if(result?.mode!=='single')return [];
    const density=$('density').value, ps=density==='all'?result.allPoints:density==='bands'?[...result.bands.flatMap(b=>b.points),...result.allPoints.filter(p=>p.region!=='fill')]:result.points,mode=$('markMode').value||'all';
    if(mode==='fill')return ps.filter(p=>p.region==='fill');
    if(mode==='frame')return ps.filter(p=>p.region!=='fill');
    return mode==='all'?ps:[];
}
const palette={outer:'#ff2020',inner:'#ffe100',overlay:'#10ef35',stop:'#005b16',deviation:'#1655ff',measurement:'#ff55ca',reference:'#c15aff'};
function repaint(){
    const overlay=$('markCanvas');overlay.hidden=true;$('referenceMarks').hidden=true;$('referenceView').hidden=!referenceImage;
    if(!sourceImage)return;
    const c=$('source');paint(c,sourceImage);$('empty').hidden=true;if(referenceImage)paint($('referenceImage'),referenceImage);else $('referenceImage').hidden=true;zoom();
    if(result?.mode!=='single')return;
    const mode=$('markMode').value||'all';if(mode==='none')return;
    // The source remains untouched at native resolution. Draw annotation at
    // display resolution (DPR aware), so X marks remain legible at any zoom.
    const display=c.getBoundingClientRect(),width=Math.max(1,display.width),height=display.height||width*c.height/c.width;
    const dpr=window.devicePixelRatio||1;
    overlay.width=Math.max(1,Math.round(width*dpr));overlay.height=Math.max(1,Math.round(height*dpr));
    overlay.style.width=width+'px';overlay.style.height=height+'px';overlay.hidden=false;
    const ctx=overlay.getContext('2d'),sx=width/c.width,sy=height/c.height;
    ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);
    function rect(b,color,alpha=.72){ctx.globalAlpha=alpha;ctx.fillStyle=color;ctx.fillRect(b.x*sx,b.y*sy,b.w*sx,b.h*sy);ctx.globalAlpha=1;}
    function cross(q,color){
        const x=(q.x+.5)*sx,y=(q.y+.5)*sy,arm=3.5;
        ctx.beginPath();ctx.moveTo(x-arm,y-arm);ctx.lineTo(x+arm,y+arm);ctx.moveTo(x+arm,y-arm);ctx.lineTo(x-arm,y+arm);
        ctx.strokeStyle='#161616';ctx.lineWidth=3.2;ctx.stroke();ctx.strokeStyle=color;ctx.lineWidth=1.6;ctx.stroke();
    }
    const b=result.box,f=result.frame,i=result.inner;
    if(mode==='all'||mode==='fill'){
        rect(i,palette.overlay,.62);
        for(const band of result.bands){
            const row=band.row;
            rect(result.axis==='rows'?{x:i.x,y:row,w:i.w,h:1}:{x:row,y:i.y,w:1,h:i.h},palette.stop,.92);
        }
    }
    if(mode==='all'||mode==='frame'){
        // Deeper strips first, outermost strip last. Only detected depths.
        const strip=(side,d)=>({top:{x:b.x,y:b.y+d-1,w:b.w,h:1},bottom:{x:b.x,y:b.y+b.h-d,w:b.w,h:1},left:{x:b.x+d-1,y:b.y,w:1,h:b.h},right:{x:b.x+b.w-d,y:b.y,w:1,h:b.h}}[side]);
        for(let d=Math.max(...Object.values(f).map(s=>s.width));d>=1;d--)for(const side of Object.keys(f))if(f[side].width>=d)rect(strip(side,d),d===1?palette.outer:palette.inner,.88);
    }
    if(mode==='all'||mode==='fill'||mode==='deviations'){
        // Contiguous horizontal pixel runs keep the overlay cheap even at large sizes.
        const runs=result.deviations;for(let j=0;j<runs.length;){
            const n=runs[j],y=Math.floor(n/result.width),x=n%result.width;let count=1;
            while(j+count<runs.length&&runs[j+count]===n+count&&x+count<result.width)count++;
            rect({x:b.x+x,y:b.y+y,w:count,h:1},palette.deviation,.9);j+=count;
        }
    }
    const points=selectedPoints();
    if(mode==='all'||mode==='background'){
        const refs=new Map(result.referencePoints.map(p=>[p.x+','+p.y,p]));
        for(const p of points)if(!p.unresolved&&p.b&&!p.referenceImage)refs.set(p.b.x+','+p.b.y,p.b);
        for(const p of refs.values())cross(p,palette.reference);
    }
    for(const p of points)if(!p.unresolved)cross(p.o,palette.measurement);
    if(referenceImage&&result.background?.kind==='reference'&&(mode==='all'||mode==='background'||mode==='fill'||mode==='frame')){
        const rc=$('referenceImage'),mc=$('referenceMarks'),display=rc.getBoundingClientRect(),rw=Math.max(1,display.width),rh=display.height||rw*rc.height/rc.width;
        mc.width=Math.max(1,Math.round(rw*dpr));mc.height=Math.max(1,Math.round(rh*dpr));mc.style.width=rw+'px';mc.style.height=rh+'px';mc.hidden=false;
        const c2=mc.getContext('2d');c2.setTransform(dpr,0,0,dpr,0,0);c2.clearRect(0,0,rw,rh);
        const ps=mode==='background'?result.points:points;
        for(const p of ps)if(!p.unresolved&&p.referenceImage&&p.b){
            const x=(p.b.x+.5)*rw/rc.width,y=(p.b.y+.5)*rh/rc.height,a=3.5;
            c2.beginPath();c2.moveTo(x-a,y-a);c2.lineTo(x+a,y+a);c2.moveTo(x+a,y-a);c2.lineTo(x-a,y+a);c2.strokeStyle='#161616';c2.lineWidth=3.2;c2.stroke();c2.strokeStyle=palette.reference;c2.lineWidth=1.6;c2.stroke();
        }
    }
}

function controls(){
    const permitted=!!result&&(result.mode==='multi'&&!result.counts.unknown||$('accept').checked);
    $('save').disabled=!permitted;$('maskSave').disabled=$('report').disabled=!result;
    $('handoff').disabled=!permitted||!result.data.some((v,i)=>i%4===3&&v>0)||result.width>512||result.height>512||result.width*result.height>65536||result.width<2||result.height<2;
}
function clear(){result=null;$('result').hidden=$('mask').hidden=true;$('components').hidden=true;$('measureCSS').value='';$('copyCSS').disabled=$('saveCSS').disabled=true;$('summary').replaceChildren();$('points').replaceChildren();$('accept').checked=false;controls();repaint();}
function invalidate(){revision++;clear();status('Inputs changed – please analyze.');}
async function decode(f){
    if(!f||!f.size||f.size>32*1024*1024)throw Error('Please select an image file up to 32 MiB.');
    const bm=await createImageBitmap(f);
    try{
        if(bm.width<2||bm.height<2||bm.width>1024||bm.height>1024||bm.width*bm.height>core.LIMIT)throw Error('Image dimensions exceed the spatial analysis limit.');
        const c=document.createElement('canvas');c.width=bm.width;c.height=bm.height;const ctx=c.getContext('2d',{willReadFrequently:true,colorSpace:'srgb'});ctx.drawImage(bm,0,0);return ctx.getImageData(0,0,c.width,c.height);
    }finally{bm.close();}
}
async function load(f){
    const token=++revision;sourceImage=null;clear();$('source').hidden=true;$('empty').hidden=false;status('Reading image …');
    try{const im=await decode(f);if(token!==revision)return;sourceImage=im;$('info').textContent=f.name+' · '+im.width+' × '+im.height+' px';
        $('rx').value=0;$('ry').value=3;$('rw').value=Math.max(1,im.width-3);$('rh').value=Math.max(1,im.height-6);$('roi').checked=false;$('rectFields').hidden=true;
        repaint();await analyze();
    }catch(e){if(token===revision)status(e.message,true);}
}
function cssRGBA(f){return 'rgba('+f.rgb.join(', ')+', '+(f.a/255).toFixed(6)+')';}
function number(n,d=2){return n.toLocaleString('en-US',{maximumFractionDigits:d});}
function refreshCSS(){
    try{const css=result?.mode==='single'?core.measurementCSS(result,$('selector').value||'CSS-Node',$('borderMode').value):'';$('measureCSS').value=css;$('copyCSS').disabled=$('saveCSS').disabled=!css;}
    catch(e){$('measureCSS').value=e.message;$('copyCSS').disabled=$('saveCSS').disabled=true;}
}
function renderPoints(){
    const node=$('points');node.replaceChildren();
    if(!result)return;
    if(result.mode==='multi'){node.textContent='Multi-image mode: comparison at each matching pixel position; manual measurement pairs are not required.';return;}
    const points=$('markMode').value==='background'&&result.background?.kind==='reference'?result.points:selectedPoints();
    if($('markMode').value==='background'&&result.background?.kind!=='reference'){
        for(const p of result.referencePoints){
            const row=el('div','','alpha-row'),s=el('span','','alpha-swatch');
            s.style.backgroundColor='rgb('+p.rgb.join(',')+')';row.append(el('span','H ('+p.x+', '+p.y+')'),s,el('span',p.rgb.join(', ')));node.append(row);
        }
        return;
    }
    for(const p of points.slice(0,600)){
        const row=el('div','','alpha-row');row.append(el('strong',(sideNames[p.region]||p.region)+(p.unresolved?' · indeterminate':p.estimated?' · estimated':'')));
        for(const [name,q,colors] of [['H',p.b,p.background],['M',p.o,p.observed]]){
            const s=el('span','','alpha-swatch');s.style.backgroundColor='rgb('+colors.join(',')+')';
            row.append(el('span',q?name+(name==='H'&&p.referenceImage?' Ref.':'')+' ('+q.x+', '+q.y+')':name+' (estimated)'),s,el('span',colors.join(', ')));
        }node.append(row);
    }
    if(points.length>600)node.append(el('p','Additional '+fmt(points.length-600)+' measurement pairs in the JSON report.','hint'));
    if(!points.length)node.textContent='No measurement points for this marker selection.';
}
function renderComponents(){
    const r=result,g=r.gradient;$('components').hidden=r.mode!=='single';
    if(r.mode!=='single')return;
    $('gradientSummary').textContent=r.inner.w+' × '+r.inner.h+' px interior · '+g.profileCount+' consistent profiles · '+r.bands.length+' measured color bands/profile segments · '+g.stops.length+' / '+g.maxStops+' CSS anchor stops · max profile deviation '+number(g.maxError,3)+' (Premul-RGBA, 0–255)'+(g.missing?' · '+g.missing+' missing profiles':'');
    $('gradientPreview').style.backgroundImage='linear-gradient(90deg, '+g.stops.map(p=>cssRGBA(p)+' '+p.position+'%').join(', ')+')';
    const makeRow=(target,fields,swatch)=>{
        const tr=el('tr');fields.forEach((v,i)=>{const td=el('td',v);if(i===1&&swatch){const s=el('span','','alpha-swatch');s.style.backgroundColor=swatch;td.append(s);}tr.append(td);});target.append(tr);
    };
    $('stops').replaceChildren();$('frameRows').replaceChildren();
    for(const p of g.stops)makeRow($('stops'),[number(p.position,3)+' % · '+(r.axis==='rows'?'Y':'X')+'='+p.row,p.rgb.join(', '),number(100*p.a/255)+' %',String(p.max)],cssRGBA(p));
    for(const k of ['top','right','bottom','left']){
        const side=r.frame[k];
        if(!side.width)makeRow($('frameRows'),[sideNames[k],'—','—','No distinct edge detected']);
        for(const layer of side.layers){
            const p=layer.fit;makeRow($('frameRows'),[sideNames[k]+' · '+layer.depth+' px',p?p.rgb.join(', '):'Not determined',p?number(100*p.a/255)+' %':'—',
                !p?'Cannot be determined reliably':(layer.provisional?'Estimated':'Model-consistent')+' · RGB max. '+p.max+(layer.support===undefined?'':' · '+number(layer.support*100,1)+' % anchor pixels')],p?cssRGBA(p):null);
        }
    }
    const plan=r.shadowPlan;
    $('layerSummary').textContent=(plan.complete?'Layer model':'Incomplete layer model')+' · '+plan.layers.length+' shadow candidates'+(plan.border?' + shared 1 px border':'')+' · max model deviation '+number(plan.maxError,2)+' (Premul-RGBA) · '+(r.radius.identified?'Estimated corner radius: '+r.radius.value+' px':'No unique corner radius')+(plan.missing.length?' · '+plan.missing.length+' indeterminate edge layers':'')+(plan.estimated.length?' · '+plan.estimated.length+' uncertain edge measurements':'')+(!plan.exportable?' · complexity limit exceeded':'');
    $('bandRows').replaceChildren();
    for(const p of r.bands)makeRow($('bandRows'),[(r.axis==='rows'?'Y':'X')+'='+p.start+(p.start===p.end?'':'–'+p.end),p.fit.rgb.join(', '),number(100*p.fit.a/255)+' %',String(p.end-p.start+1)],cssRGBA(p.fit));
    refreshCSS();
}
function render(){
    const r=result;paint($('result'),r);paint($('mask'),{...r,data:r.mask});repaint();
    const card=(title,value,note)=>{const a=el('div','','alpha-result');a.append(el('h3',title),el('div',value,'alpha-value'),el('p',note,'hint'));return a;};
    $('summary').replaceChildren(card('Output',r.width+' × '+r.height+' px',r.mode==='single'?'Automatically estimated region':'Per-pixel multi-image estimate'),
        card('Model-consistent',fmt(r.counts.consistent),r.mode==='single'?'Agreement within the measurement error limit':'Within RGB tolerance'),
        card('Estimated / Indeterminate',fmt(r.counts.estimated)+' / '+fmt(r.counts.unknown),'Check mask'),
        r.mode==='single'?card('Interior opacity',r.alphaRange.map(a=>(100*a/255).toLocaleString('en-US',{maximumFractionDigits:1})+' %').join(' – '),r.gradient.profileCount+' profiles · '+r.bands.length+' color bands · '+r.gradient.stops.length+' CSS anchor stops'):card('RGB-RMSE',r.rmse===null?'—':r.rmse.toLocaleString('en-US',{maximumFractionDigits:3}),'Consistent pixels only'));
    renderPoints();renderComponents();controls();zoom();
    const b=r.background;const description=b?.kind==='tile'?'Tile '+b.periodX+' × '+b.periodY+' px detected · '+number(b.agreement*100,1)+' % agreement of uncovered phases.':b?.kind==='reference'?'Aligned reference used · '+number(b.outsideAgreement*100,1)+' % uncovered pixels match.':b?.kind==='smooth'?'Smooth background extrapolated – all reconstructed values are estimates.':'Striped background detected.';
    status(r.mode==='single'?description+' Review measurements and mask.':'Multi-image analysis completed. Low background variation or inconsistent pixels remain marked red.');
}
async function analyze(){
    const token=++revision;clear();status('Analyzing …');
    try{
        const tolerance=$('tol').valueAsNumber;if(!Number.isInteger(tolerance)||tolerance<1||tolerance>20)throw Error('Tolerance: integer between 1 and 20.');
        // Let the status paint before the bounded synchronous calculation.
        await new Promise(resolve=>setTimeout(resolve,0));if(token!==revision)return;
        let r;
        if($('mode').value==='single'){
            if(!sourceImage)throw Error('Load a screenshot first.');
            const roi=$('roi').checked?{x:$('rx').valueAsNumber,y:$('ry').valueAsNumber,w:$('rw').valueAsNumber,h:$('rh').valueAsNumber}:null;
            r=core.single(sourceImage,{axis:$('axis').value,roi,reference:referenceImage,tolerance,maxStops:$('maxStops').valueAsNumber,gradientError:$('gradientError').valueAsNumber});
        }else{
            const inputs=rows.map(row=>({observed:row.obs.files[0],background:row.bg.files[0],color:row.color.value}));
            const exposures=[];
            for(const input of inputs){
                const observed=await decode(input.observed),background=input.background?await decode(input.background):input.color.slice(1).match(/../g).map(s=>parseInt(s,16));
                if(token!==revision)return;exposures.push({observed,background});
            }
            sourceImage=exposures[0].observed;r=core.multi(exposures,tolerance);
        }
        if(token!==revision)return;result=r;render();
    }catch(e){if(token===revision)status(e.message||'Analysis failed.',true);}
}
function add(){
    if(rows.length>=8)return;
    const block=el('div','','sp-exposure'),obs=el('input'),bg=el('input'),color=el('input'),remove=el('button','Remove'),head=el('h3','Capture');
    for(const x of [obs,bg]){x.type='file';x.accept='image/png,image/webp,image/jpeg,image/bmp';}
    color.type='color';color.value=rows.length===0?'#000000':'#ffffff';remove.type='button';
    const label=(s,e)=>{const l=el('label',s);l.append(e);return l;};
    const row={block,obs,bg,color,remove,head};
    block.append(head,label('Overlaid screenshot',obs),label('Background color',color),label('Or uncovered background image (takes priority)',bg),remove);$('exposures').append(block);rows.push(row);
    obs.onchange=bg.onchange=color.oninput=invalidate;
    remove.onclick=()=>{if(rows.length<=2)return;rows=rows.filter(x=>x!==row);block.remove();updateRows();invalidate();};
    updateRows();invalidate();
}
function updateRows(){rows.forEach((r,i)=>{r.head.textContent='Capture '+(i+1);r.remove.disabled=rows.length<=2;});$('add').disabled=rows.length>=8;}
function download(blob,name){const u=URL.createObjectURL(blob),a=el('a');a.href=u;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);}
function exportPNG(mask,name){if(result)download(new Blob([core.png(mask?{...result,data:result.mask}:result)],{type:'image/png'}),name);}
$('file').onchange=()=>load($('file').files[0]);$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('over');};$('drop').ondragleave=()=>$('drop').classList.remove('over');$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('over');load(e.dataTransfer.files[0]);};
document.addEventListener('paste',e=>{if($('mode').value!=='single')return;const f=Array.from(e.clipboardData?.files||[]).find(x=>x.type.startsWith('image/'))||Array.from(e.clipboardData?.items||[]).find(x=>x.kind==='file'&&x.type.startsWith('image/'))?.getAsFile();if(f){e.preventDefault();load(f);}});
$('referenceFile').onchange=async()=>{const token=++revision;referenceImage=null;clear();$('removeReference').disabled=true;try{const f=$('referenceFile').files[0];if(!f)return;const im=await decode(f);if(token!==revision)return;referenceImage=im;$('referenceInfo').textContent=f.name+' · '+im.width+' × '+im.height+' px';$('removeReference').disabled=false;if(sourceImage)await analyze();}catch(e){if(token===revision)status(e.message,true);}};
$('removeReference').onclick=()=>{referenceImage=null;$('referenceFile').value='';$('referenceInfo').textContent='Same region without the overlay; identical pixel dimensions.';$('removeReference').disabled=true;invalidate();if(sourceImage)analyze();};
$('mode').onchange=()=>{sourceImage=null;referenceImage=null;$('referenceFile').value='';$('removeReference').disabled=true;$('referenceInfo').textContent='Same region without the overlay; identical pixel dimensions.';$('source').hidden=true;$('empty').hidden=false;$('singleOptions').hidden=$('mode').value!=='single';$('multiOptions').hidden=$('mode').value!=='multi';$('file').value='';$('info').textContent='No image selected';$('tol').value=$('mode').value==='multi'?4:8;invalidate();};
$('roi').onchange=()=>{$('rectFields').hidden=!$('roi').checked;invalidate();};
for(const id of ['axis','rx','ry','rw','rh','tol','maxStops','gradientError'])$(id).onchange=invalidate;
$('markMode').onchange=$('density').onchange=()=>{repaint();renderPoints();};
$('selector').oninput=refreshCSS;$('borderMode').onchange=refreshCSS;
$('saveCSS').onclick=()=>{if(!$('saveCSS').disabled)download(new Blob([$('measureCSS').value],{type:'text/css'}),'spatial-measurement.css');};
$('copyCSS').onclick=async()=>{if($('copyCSS').disabled)return;try{await navigator.clipboard.writeText($('measureCSS').value);status('Analytical measurement CSS copied.');}catch(e){$('measureCSS').focus();$('measureCSS').select();status('Measurement CSS selected. Please copy with Ctrl+C.');}};
$('analyze').onclick=analyze;$('add').onclick=add;$('accept').onchange=controls;$('zoom').onchange=()=>{repaint();zoom();};window.addEventListener('resize',()=>{repaint();zoom();});
$('save').onclick=()=>{if(!$('save').disabled)exportPNG(false,'spatial-rgba.png');};$('maskSave').onclick=()=>{if(result)exportPNG(true,'spatial-mask.png');};
$('report').onclick=()=>{if(!result)return;const {data,mask,...metadata}=result;download(new Blob([JSON.stringify({schema:'pic2gtk-spatial-v4',tolerance:$('tol').valueAsNumber,...metadata},null,2)],{type:'application/json'}),'spatial-report.json');};
$('handoff').onclick=()=>{
    if($('handoff').disabled)return;
    try{const png=core.png(result);let raw='';for(let i=0;i<png.length;i+=16384)raw+=String.fromCharCode(...png.subarray(i,i+16384));sessionStorage.setItem(key,'data:image/png;base64,'+btoa(raw));location.assign('/#spatial');}catch(e){status('Transfer unavailable. Save the RGBA PNG and import it manually.',true);}
};
$('theme').onclick=()=>{document.documentElement.dataset.theme=document.documentElement.dataset.theme==='dark'?'light':'dark';};
fetch('/api/status',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(r=>{if(r&&['light','dark'].includes(r.theme))document.documentElement.dataset.theme=r.theme;}).catch(()=>{});
add();add();status();controls();
})();
