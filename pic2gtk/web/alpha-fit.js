'use strict';
/* A constant RGBA layer over known opaque sRGB backgrounds.
 * B and O are corresponding observed 8-bit RGB pixels (or patch medians).
 * Never claim GTK qualification: this is inverse screenshot composition. */
(function(root){
function fit(pairs) {
    if (!Array.isArray(pairs) || pairs.length < 2 || pairs.length > 32)
        throw Error('At least two and at most 32 color pairs are required.');
    for (const p of pairs) for (const k of ['background','observed'])
        if (!Array.isArray(p[k]) || p[k].length !== 3 || p[k].some(x => !Number.isInteger(x) || x < 0 || x > 255))
            throw Error('Invalid RGB sample.');
    const n=pairs.length, mean=(key,c)=>pairs.reduce((s,p)=>s+p[key][c],0)/n;
    const mb=[0,1,2].map(c=>mean('background',c));
    const mo=[0,1,2].map(c=>mean('observed',c));
    let variance=0,covariance=0;
    for(const p of pairs) for(let c=0;c<3;c++){
        const d=p.background[c]-mb[c];
        variance+=d*d;
        covariance+=d*(p.observed[c]-mo[c]);
    }
    const spread=Math.sqrt(variance/(3*n));
    if(spread<12)throw Error('Insufficient background contrast. Select clearly different background colors.');
    const aFloat=Math.max(0,Math.min(1,1-covariance/variance));
    const colorFloat=mb.map((b,c)=>aFloat>1e-10?Math.max(0,Math.min(255,(mo[c]-(1-aFloat)*b)/aFloat)):0);
    // Exact integer-grid minimum of the explicit round-to-nearest model:
    // for a fixed alpha each channel is independently separable.
    let best=null, tiedModels=0, tiedAlphas=0;
    for(let a=0;a<=255;a++){
        let sse=0, ways=1;
        const rgb=[];
        for(let c=0;c<3;c++){
            let min=Infinity, value=0, count=0;
            const ideal=a?Math.max(0,Math.min(255,(255*mo[c]-(255-a)*mb[c])/a)):0;
            for(let f=0;f<=255;f++){
                let e=0;
                for(const p of pairs){
                    const pred=Math.floor((a*f+(255-a)*p.background[c]+127)/255);
                    const d=pred-p.observed[c];e+=d*d;
                }
                if(e<min){min=e;value=f;count=1;}
                else if(e===min){count++;if(Math.abs(f-ideal)<Math.abs(value-ideal))value=f;}
            }
            sse+=min;ways*=count;rgb.push(value);
        }
        if(!best||sse<best.sse){best={a,rgb,sse};tiedModels=ways;tiedAlphas=1;}
        else if(sse===best.sse){
            tiedModels+=ways;tiedAlphas++;
            if(Math.abs(a/255-aFloat)<Math.abs(best.a/255-aFloat))best={a,rgb,sse};
        }
    }
    const predicted=pairs.map(p=>best.rgb.map((f,c)=>Math.floor((best.a*f+(255-best.a)*p.background[c]+127)/255)));
    const deviations=predicted.flatMap((p,i)=>p.map((v,c)=>Math.abs(v-pairs[i].observed[c])));
    return {alphaByte:best.a,alpha:best.a/255,rgb:best.rgb,continuousAlpha:aFloat,continuousRGB:colorFloat,
        spread,mae:deviations.reduce((s,v)=>s+v,0)/deviations.length,rmse:Math.sqrt(best.sse/deviations.length),
        maxError:Math.max(...deviations),equivalentModels:tiedModels,equivalentAlphas:tiedAlphas,predicted};
}
function cssColor(result){
    if(result.alphaByte===0)return 'transparent';
    if(result.alphaByte===255)return '#'+result.rgb.map(x=>x.toString(16).padStart(2,'0')).join('');
    return 'rgba('+result.rgb.join(', ')+', '+result.alpha.toFixed(10).replace(/0+$/,'').replace(/\.$/,'')+')';
}
const api={fit,cssColor};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
else root.PIC2GTKAlpha=api;
})(typeof globalThis!=='undefined'?globalThis:this);
