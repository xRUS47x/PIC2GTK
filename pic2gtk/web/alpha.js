'use strict';
(function(){
const $=id=>document.getElementById(id);
const fmt=(n,d=3)=>Number(n).toLocaleString('en-US',{maximumFractionDigits:d});
const groups={fill:[],border:[]}, labels={fill:'Fill',border:'Border'};
const source=document.createElement('canvas'), ctx=source.getContext('2d',{willReadFrequently:true,colorSpace:'srgb'});
const canvas=$('alphaCanvas'), view=canvas.getContext('2d');
let pending=null, serial=0, loaded=false, fits={};
function status(s='',err=false){$('alphaStatus').textContent=s;$('alphaStatus').classList.toggle('error',err);}
function sizeView(){
    if(!loaded)return;
    const z=$('alphaZoom').value;
    canvas.style.width=(z==='fit'?Math.min(source.width,$('alphaImageBox').clientWidth-2):source.width*Number(z))+'px';
    canvas.style.height='auto';
}
function marker(p,color,label){
    const scale=source.width/Math.max(1,canvas.getBoundingClientRect().width);
    const r=6*scale;view.lineWidth=2*scale;view.strokeStyle=color;view.beginPath();view.arc(p.x+.5,p.y+.5,r,0,Math.PI*2);view.stroke();
    view.fillStyle=color;view.font='bold '+(12*scale)+'px sans-serif';view.fillText(label,p.x+r,p.y-r);
}
function repaint(){
    if(loaded){view.clearRect(0,0,canvas.width,canvas.height);view.drawImage(source,0,0);
        for(const [key,rows] of Object.entries(groups))for(let i=0;i<rows.length;i++){
            const p=rows[i],tag=(key==='fill'?'F':'R')+(i+1);
            marker(p.b,'#ffffff',tag+' H');marker(p.o,'#ffb900',tag+' M');
        }
        if(pending)marker(pending,'#ffffff','H');
    }
}
function sample(x,y,r){
    if(x-r<0||y-r<0||x+r>=source.width||y+r>=source.height)throw Error('Measurement point too close to the image edge – select a smaller sample.');
    const data=ctx.getImageData(x-r,y-r,2*r+1,2*r+1).data, channels=[[],[],[]];
    for(let i=0;i<data.length;i+=4){
        if(data[i+3]!==255)throw Error('Sample is not opaque. Please use a screenshot over a visible background.');
        for(let c=0;c<3;c++)channels[c].push(data[i+c]);
    }
    return {x,y,r,rgb:channels.map(a=>a.sort((x,y)=>x-y)[Math.floor(a.length/2)])};
}
function el(tag,txt='',cls=''){const e=document.createElement(tag);e.textContent=txt;if(cls)e.className=cls;return e;}
function swatch(rgb){const s=el('span','','alpha-swatch');s.style.backgroundColor='rgb('+rgb.join(',')+')';s.title='RGB('+rgb.join(', ')+')';return s;}
function fitAll(){
    fits={};$('alphaResults').replaceChildren();$('alphaPairs').replaceChildren();
    for(const [key,rows] of Object.entries(groups)){
        const block=el('div','','alpha-result');block.append(el('h3',labels[key]));
        if(rows.length<2)block.append(el('p',key==='border'&&!rows.length?'Optional – not measured yet.':'At least two matching pairs are required.','hint'));
        else try{
            const fit=PIC2GTKAlpha.fit(rows.map(r=>({background:r.b.rgb,observed:r.o.rgb})));fits[key]=fit;
            block.append(el('div',PIC2GTKAlpha.cssColor(fit),'alpha-value'));
            const patches=el('div','','alpha-swatches');
            for(const b of [[0,0,0],[255,255,255],[255,0,0],[0,255,0],[0,0,255]])patches.append(swatch(b.map((v,c)=>Math.round(fit.alpha*fit.rgb[c]+(1-fit.alpha)*v))));
            block.append(patches,el('div','Opacity: '+fmt(fit.alpha*100,4)+' % (Alpha '+fit.alphaByte+'/255)'),
                el('div','Continuous estimate: '+fmt(fit.continuousAlpha*100,4)+' %','hint'),
                el('div','RGB-MAE: '+fmt(fit.mae)+' · max channel error: '+fit.maxError,'hint'),
                el('div','Equally good 8-bit models: '+fmt(fit.equivalentModels,0),'hint'));
            if(fit.alphaByte===0)block.append(el('p','No opacity detected; intrinsic color cannot be identified.','alpha-warn'));
            if(fit.mae>2||fit.maxError>5)block.append(el('p','Elevated deviation: check pair matching or whether the overlay is constant.','alpha-warn'));
            else if(fit.equivalentModels>1)block.append(el('p','Multiple equally good models. The displayed value is an estimate, not unique.','hint'));
        }catch(e){block.append(el('p',e.message,'alpha-warn'));}
        $('alphaResults').append(block);
        for(let i=0;i<rows.length;i++){
            const p=rows[i],row=el('div','','alpha-row');
            row.append(el('span',labels[key]+' '+(i+1)),swatch(p.b.rgb),el('span',p.b.rgb.join(', ')),el('span','→'),swatch(p.o.rgb),el('span',p.o.rgb.join(', ')));
            if(fits[key])row.append(el('span','Model: '+fits[key].predicted[i].join(', '),'hint'));
            const del=el('button','Remove');del.type='button';del.onclick=()=>{groups[key].splice(i,1);refresh();};row.append(del);$('alphaPairs').append(row);
        }
    }
    updateCss();
}
function updateCss(){
    const selector=$('alphaSelector').value.trim()||'CSS-Node',width=$('alphaBorderWidth').valueAsNumber;
    let css='';
    if(fits.fill&&selector.length<=512&&!/[{};<>]/.test(selector)&&(!groups.border.length||fits.border)&&(!fits.border||Number.isInteger(width)&&width>=1&&width<=16)){
        css=selector+' {\n    background-color: '+PIC2GTKAlpha.cssColor(fits.fill)+';\n';
        if(fits.border)css+='    border: '+width+'px solid '+PIC2GTKAlpha.cssColor(fits.border)+';\n';
        css+='}\n';
    }
    $('alphaCss').value=css;$('alphaCopy').disabled=$('alphaDownload').disabled=!css;
}
function refresh(){
    $('alphaStep').textContent=pending?'Now click the overlaid area with the same background color.':'First click the uncovered background, then the same background color under the overlay.';
    $('alphaUndo').disabled=!pending&&!groups[$('alphaComponent').value].length;
    $('alphaReset').disabled=!pending&&!groups.fill.length&&!groups.border.length;
    repaint();fitAll();
}
async function load(file){
    const token=++serial;
    if(!file||!file.size||file.size>32*1024*1024){status('Please select an image up to 32 MiB.',true);return;}
    let bitmap;
    try{
        bitmap=await createImageBitmap(file);
        if(token!==serial)return;
        if(bitmap.width*bitmap.height>24000000||bitmap.width>8192||bitmap.height>8192)throw Error('Image too large (max. 24 million pixels and 8,192 px per axis).');
        source.width=canvas.width=bitmap.width;source.height=canvas.height=bitmap.height;ctx.drawImage(bitmap,0,0);
        groups.fill.length=groups.border.length=0;pending=null;loaded=true;canvas.hidden=false;$('alphaEmpty').hidden=true;
        $('alphaInfo').textContent=file.name+' · '+bitmap.width+' × '+bitmap.height+' px';
        sizeView();refresh();status('Measurement image ready.');
    }catch(e){if(token===serial)status(e.message||'Could not load image.',true);}
    finally{if(bitmap)bitmap.close();}
}
canvas.addEventListener('click',e=>{
    if(!loaded)return;
    try{
        const rect=canvas.getBoundingClientRect(),x=Math.floor((e.clientX-rect.left)*source.width/rect.width),y=Math.floor((e.clientY-rect.top)*source.height/rect.height);
        const key=$('alphaComponent').value;
        if(!pending){
            if(groups[key].length>=32)throw Error('Maximum 32 pairs per component.');
            pending={...sample(x,y,Number($('alphaPatch').value)),key};
        }else{
            const p=sample(x,y,pending.r);
            groups[key].push({b:pending,o:p});pending=null;
        }
        status();refresh();
    }catch(e){status(e.message,true);}
});
$('alphaComponent').onchange=()=>{pending=null;refresh();};
$('alphaPatch').onchange=()=>{pending=null;refresh();};
$('alphaUndo').onclick=()=>{if(pending)pending=null;else groups[$('alphaComponent').value].pop();refresh();};
$('alphaReset').onclick=()=>{pending=null;groups.fill.length=groups.border.length=0;refresh();};
$('alphaZoom').onchange=()=>{sizeView();repaint();};window.addEventListener('resize',()=>{sizeView();repaint();});
$('alphaFile').onchange=()=>load($('alphaFile').files[0]);
$('alphaDrop').ondragover=e=>{e.preventDefault();$('alphaDrop').classList.add('over');};
$('alphaDrop').ondragleave=()=>$('alphaDrop').classList.remove('over');
$('alphaDrop').ondrop=e=>{e.preventDefault();$('alphaDrop').classList.remove('over');load(e.dataTransfer.files[0]);};
document.addEventListener('paste',e=>{const f=Array.from(e.clipboardData?.files||[]).find(x=>x.type.startsWith('image/'))||Array.from(e.clipboardData?.items||[]).find(x=>x.kind==='file'&&x.type.startsWith('image/'))?.getAsFile();if(f){e.preventDefault();load(f);}});
$('alphaSelector').oninput=$('alphaBorderWidth').oninput=updateCss;
$('alphaCopy').onclick=async()=>{try{await navigator.clipboard.writeText($('alphaCss').value);status('CSS copied.');}catch{$('alphaCss').select();status('CSS selected – please copy manually.');}};
$('alphaDownload').onclick=()=>{const u=URL.createObjectURL(new Blob([$('alphaCss').value],{type:'text/css'})),a=document.createElement('a');a.href=u;a.download='alpha.css';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),1000);};
$('alphaTheme').onclick=()=>{document.documentElement.dataset.theme=document.documentElement.dataset.theme==='dark'?'light':'dark';};
fetch('/api/status',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(r=>{if(r&&['light','dark'].includes(r.theme))document.documentElement.dataset.theme=r.theme;}).catch(()=>{});
refresh();
})();
