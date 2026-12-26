"""Fixed strategy, fixed target, paired seeds. Never reads the job database."""
import argparse
import base64
import json
from pathlib import Path
import statistics
import subprocess
import time
import zipfile

from pic2gtk.core.atomic_io import atomic
from pic2gtk.core.limits import MAX_BUDGET
from pic2gtk.core.integrity import require,sha
from pic2gtk.core.paths import ROOT,safe_output
from pic2gtk.storage.store import png_decode
from pic2gtk.rendering.native import Native
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.server.strategy_profile import _trial,_targets,runtime_of,effective_cpus,topology


def diagnostic(path):
    with zipfile.ZipFile(path) as z:
        def read(name):
            info=z.getinfo(name)
            require(info.file_size<=8*1024**2 and z.namelist().count(name)==1,'diagnostic entry')
            return z.read(name)
        inventory=json.loads(read('inventory.json'))
        def checked(name):
            raw=read(name)
            require(sha(raw)==inventory[name],'diagnostic hash '+name)
            return raw
        job=json.loads(checked('job.json'))
        source=checked('artifacts/source.png')
        target=checked('artifacts/target.png')
    if not job.get('overlay'):
        require(source==target,'ordinary input must be original target')
        return (source,None),None
    pixels=png_decode(source)
    # Use the release's local analysis, never execute anything from the ZIP.
    js="""const core=require('./pic2gtk/web/spatial-core.js');
    const data=new Uint8ClampedArray(require('fs').readFileSync(0));
    const a=core.overlayInput({width:+process.argv[1],height:+process.argv[2],data},null);
    const r=a.result,b=x=>Buffer.from(x).toString('base64');
    console.log(JSON.stringify({mask:b(a.mask),background:b(r.backgroundRGB),
        seed_css:a.seed,box:r.box,kind:r.background.kind,raw:b(core.png(r))}));"""
    h,w=pixels.shape[:2]
    payload=json.loads(subprocess.check_output(['node','-e',js,str(w),str(h)],
        cwd=ROOT,input=pixels.tobytes(),timeout=60))
    raw=base64.b64decode(payload.pop('raw'),validate=True)
    require((png_decode(raw)==png_decode(target)).all(),'regenerated overlay differs')
    payload.update(schema='overlay-objective-v1',source=base64.b64encode(source).decode())
    obj=bind(png_decode(target),payload,png_decode).overlay
    require(obj.digest==job['overlay']['objective_sha256'],'objective mismatch')
    return (target,payload),obj.digest


def summarize(rows,counts,seeds):
    result=[]
    for n in counts:
        group=[r for r in rows if r['workers']==n]
        require(sorted(r['seed'] for r in group)==sorted(seeds),'unpaired seeds')
        require(all((r['physical']==r['budget'] or r['l1']==0) and
                    r['frontier_complete'] and not r['peer_rejected'] for r in group),'incomplete trial')
        result.append(dict(workers=n,**{k:statistics.median(r[k] for r in group)
            for k in ('seconds','l1','rate','chain_seconds','worker_capacity_seconds')},
            checkpoints=[statistics.median(values) if None not in values else None
                         for values in zip(*(r['frontier_l1'] for r in group))]))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cli',required=True)
    p.add_argument('--diagnostic',type=Path)
    p.add_argument('--workers',nargs='+',type=int,default=sorted({1, max(1,effective_cpus()//2), effective_cpus()}))
    p.add_argument('--chains',type=int,default=effective_cpus())
    p.add_argument('--budget',type=int,default=32768)
    p.add_argument('--seeds',type=int,nargs='+',default=[73,127])
    p.add_argument('--output',default='data/runtime/rc6p11_matrix')
    a=p.parse_args()
    require(len(set(a.workers))==len(a.workers)>=2 and
            2<=min(a.workers)<=max(a.workers)<=min(effective_cpus(),a.chains)<=32
            and 8<=a.chains<=32,'worker or chain range')
    require(32*a.chains<=a.budget<=MAX_BUDGET and a.budget%2==0,'budget')
    require(len(set(a.seeds))==len(a.seeds)<=10 and all(0<=s<2**31 for s in a.seeds),'seeds')
    out=safe_output(a.output)
    path=out/'report.json'
    cli=str(Path(a.cli).resolve())
    with Native(cli) as native:
        runtime=runtime_of(native)
        if a.diagnostic:
            target,obj=diagnostic(a.diagnostic)
        else:
            target=next((raw,o) for f,raw,o in _targets(native) if f=='overlay')
            obj=bind(png_decode(target[0]),target[1],png_decode).overlay.digest
    report=dict(schema='rc6p11-matrix-v1',status='INCOMPLETE',runtime=runtime,topology=topology(),
                input='diagnostic' if a.diagnostic else 'synthetic',target_sha256=sha(target[0]),
                objective_sha256=obj,chains=a.chains,budget=a.budget,workers=a.workers,
                seeds=a.seeds,strategy='dynamic',rows=[],checkpoint_seconds=[2,5,10,20,30])
    atomic(path,report,new=True)
    for i,seed in enumerate(a.seeds):
        for n in (a.workers[::-1] if i%2 else a.workers):
            row=_trial(cli,out,runtime,target,'overlay' if obj else 'medium','dynamic',
                       n,a.chains,a.budget,seed,time.monotonic()+7200)
            report['rows'].append(row)
            atomic(path,report)
            print('RC6P11_MATRIX',seed,n,row['physical'],round(row['seconds'],3),row['l1'],flush=True)
    report.update(medians=summarize(report['rows'],a.workers,a.seeds),status='PASS')
    atomic(path,report)
    print('RC6P11_MATRIX_REPORT PASS',path)


if __name__=='__main__':main()
