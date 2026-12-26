"""Cross-process native replay matrix and production dynamic-search soak.

Optional diagnostic input is read-only. Report contains hashes and aggregate
statistics, not the user's pixels or CSS. No production DB is opened.
"""
import argparse,copy,json,multiprocessing as mp,os,queue,time,zipfile
from pathlib import Path
import numpy as np
from pic2gtk.core.limits import MAX_BUDGET
from pic2gtk.core.integrity import require,sha,encode
from pic2gtk.core.atomic_io import atomic
from pic2gtk.core.models import emit
from pic2gtk.core.paths import safe_output
from pic2gtk.rendering.native import Native
from pic2gtk.server.jobs import runtime_of
from pic2gtk.server.strategy_profile import _trial
from pic2gtk.server.profile import _targets,effective_cpus
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.validation.synthetic_corpus import model,linear,radial

def cases(diagnostic=None):
    base=model([75,100,35,180],[linear(45,[[0,[200,230,150,150]],[100,[80,115,40,180]]])],(12,9),dict(width=1,color=[85,130,50,210]))
    rows=[]
    for i in range(8):
        m=copy.deepcopy(base)
        m['shadows']=[dict(inset=True,geometry=[0.,.12+i*.01,0.,1.],color=[180,220,140,85]),
                      dict(inset=False,geometry=[-1.1+i*.1,-1.5,2.+i*.1,-2.],color=[0,0,0,8+i])]
        if i%2:m['layers'].insert(0,radial([60,55,50,45],[[0,[251,250,255,8+i]],[100,[5,10,15,0]]]))
        rows.append(dict(name='synthetic-'+str(i),model=m,w=31,h=27,expected=None))
    if diagnostic:
        with zipfile.ZipFile(diagnostic) as z:
            require(len(z.infolist())<=512 and sum(i.file_size for i in z.infolist())<=64*1024*1024,'diagnostic bounds')
            require(len(z.namelist())==len(set(z.namelist())),'duplicate diagnostic paths')
            inv=json.loads(z.read('inventory.json'))
            require(set(inv)==set(z.namelist())-{'inventory.json'} and all(sha(z.read(k))==v for k,v in inv.items()),'diagnostic inventory')
            winner=json.loads(z.read('artifacts/winner.json'))
            r=winner['member'];f=unpack_frame(r['frame'])
            require(sha(emit(r['model']).encode())==r['css_sha256'],'diagnostic winner CSS identity')
            rows.append(dict(name='diagnostic-winner',model=r['model'],w=f.shape[1],h=f.shape[0],expected=r['frame']['sha256']))
            audit=json.loads(z.read('audit.json'))
            for j in audit['jobs']:
                for chain in j['chains']:
                    for i,q in enumerate(chain.get('peer_rejected',[])):
                        require(len(rows)<110,'diagnostic peer case bound')
                        r=q['expected'];f=unpack_frame(r['frame'])
                        require(sha(emit(r['model']).encode())==r['css_sha256'],'diagnostic peer CSS identity')
                        rows.append(dict(name='peer-'+str(chain['idx'])+'-'+str(i),model=r['model'],w=f.shape[1],h=f.shape[0],expected=r['frame']['sha256']))
    return rows

def measure(native,c):
    frame=native.frame(c['model'],c['w'],c['h'])
    return dict(frame_sha256=sha(frame.tobytes()),canonical_sha256=sha(native.last_canonical.encode()) if native.last_canonical else None)

def _process(cli,rows,baseline,worker,cycles):
    with Native(cli) as n:
        rt=runtime_of(n);rng=np.random.default_rng(1337+worker);bad=[];observed=0
        for _ in range(cycles):
            for i in rng.permutation(len(rows)):
                result=measure(n,rows[i]);observed+=1
                if result!=baseline[i]:
                    bad.append(dict(case=rows[i]['name'],expected=baseline[i],actual=result))
        return dict(worker=worker,pid=os.getpid(),runtime=rt,measurements=observed,physical=n.physical,drift=bad)

def _child(cli,rows,baseline,worker,cycles,results,start):
    try:
        require(start.wait(120),'replay start timeout')
        results.put(_process(cli,rows,baseline,worker,cycles))
    except BaseException as e:results.put(dict(worker=worker,error=str(e)))

def parallel(cli,rows,baseline,count,cycles,timeout):
    ctx=mp.get_context('spawn');results=ctx.Queue();start=ctx.Event();ps=[];group=[]
    try:
        for i in range(count):
            proc=ctx.Process(target=_child,args=(cli,rows,baseline,i,cycles,results,start));proc.start();ps.append(proc)
        deadline=time.monotonic()+timeout;start.set()
        for _ in ps:
            while True:
                left=deadline-time.monotonic()
                if left<=0:
                    group.append(dict(error='native replay timeout'));return group
                try:group.append(results.get(timeout=min(.2,left)));break
                except queue.Empty:
                    if any(p.exitcode not in (0,None) for p in ps):
                        group.append(dict(error='native replay worker exited'));return group
        return group
    finally:
        for p in ps:p.join(.1)
        for p in ps:
            if p.is_alive():p.terminate()
        for p in ps:
            p.join(2)
            if p.is_alive():p.kill();p.join()
        results.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true')
    p.add_argument('--workers',nargs='+',type=int,default=sorted({1, max(1,effective_cpus()//2), effective_cpus()}));p.add_argument('--chains',type=int,default=effective_cpus())
    p.add_argument('--cycles',type=int,default=8);p.add_argument('--budget',type=int,default=8192);p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--timeout',type=int,default=600);p.add_argument('--diagnostic',type=Path);p.add_argument('--output',default='data/runtime/rc518_replay')
    a=p.parse_args()
    require(len(set(a.workers))==len(a.workers) and 1<=min(a.workers)<=max(a.workers)<=min(a.chains,32,effective_cpus()) and 2<=a.chains<=32 and 1<=a.cycles<=128 and 1<=a.repeats<=5 and 32*a.chains<=a.budget<=MAX_BUDGET and a.budget%2==0 and 1<=a.timeout<=7200,'replay study settings')
    out=safe_output(a.output);require(not (out/'report.json').exists(),'use a new report directory')
    rows=cases(a.diagnostic)
    with Native(a.cli) as n:
        rt=runtime_of(n);baseline=[measure(n,c) for c in rows]
        targets={f:(raw,overlay) for f,raw,overlay in _targets(n)}
    stored=[dict(case=c['name'],expected=c['expected'],actual=b['frame_sha256'],match=c['expected']==b['frame_sha256']) for c,b in zip(rows,baseline) if c['expected']]
    replay=[];runs=[]
    for count in a.workers:
        start=time.perf_counter()
        group=parallel(a.cli,rows,baseline,count,a.cycles,a.timeout)
        success=len(group)==count and len({x.get('pid') for x in group})==count and all(x.get('runtime')==rt and not x.get('drift') and 'error' not in x for x in group)
        replay.append(dict(workers=count,status='PASS' if success else 'FAIL',seconds=time.perf_counter()-start,workers_results=group))
        print('RC518_REPLAY',count,'PASS' if success else 'FAIL',sum(x.get('measurements',0) for x in group),flush=True)
        for family in ('overlay','overlay-escape'):
            for r in range(a.repeats):
                try:
                    row=_trial(a.cli,out,rt,targets[family],family,'dynamic',count,a.chains,a.budget,127+r,time.monotonic()+a.timeout)
                    row['status']='PASS' if (row['physical']==a.budget or row['l1']==0) else 'FAIL'
                except Exception as e:row=dict(status='FAIL',family=family,workers=count,seed=127+r,error=str(e))
                runs.append(row);print('RC518_DYNAMIC',family,count,r,row['status'],row.get('physical'),row.get('peer_rejected'),round(row.get('rate',0),2),flush=True)
    ok=all(r['status']=='PASS' for r in replay+runs)
    clean=ok and all(not r.get('peer_rejected') for r in runs) and all(r['match'] for r in stored)
    payload=dict(schema='rc518-replay-study-v1',runtime=rt,settings=dict(workers=a.workers,chains=a.chains,budget=a.budget,cycles=a.cycles,repeats=a.repeats),status='PASS' if ok else 'FAIL',native_reproducibility='PASS' if clean else 'FAIL',production_gate='INCOMPLETE',scope='bounded native replay and synthetic dynamic-search tests; not a long-run release gate',cases=[dict(name=c['name'],css_sha256=sha(emit(c['model']).encode()),**b) for c,b in zip(rows,baseline)],stored=stored,replay=replay,runs=runs)
    atomic(out/'report.json',dict(report=payload,sha256=sha(encode(payload))),new=True)
    print('RC518_REPLAY_REPORT',payload['status'],payload['native_reproducibility'],out/'report.json',flush=True)
    if not ok or not clean:raise SystemExit(1)

if __name__=='__main__':main()
