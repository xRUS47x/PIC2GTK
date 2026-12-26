"""Measure concurrent native renderer throughput, not whole-solver speed.
Select smallest worker count within 95% of the measured peak.
"""
import multiprocessing as mp,os,time,queue,copy
from pathlib import Path
from pic2gtk.core.integrity import require,sha,encode,load,digest
from pic2gtk.core.atomic_io import atomic
from pic2gtk.rendering.native import Native
from pic2gtk.core.model_builders import model,linear,radial
from pic2gtk.server.jobs import runtime_of
from pic2gtk.server.workers import parent_guard


def cpu_count():return min(32,len(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else os.cpu_count() or 1)

def task(cli,n,start,ready,results,parent):
    parent_guard(parent)
    try:
        with Native(cli) as native:
            base=model([90,110,140,255],[linear(180,[[0,[240,230,200,190]],[100,[10,20,50,5]]]),radial([60,45,24,71],[[0,[20,200,240,180]],[100,[120,0,20,0]]])],(20,30))
            native.frame(base,19,18);ready.put(runtime_of(native));require(start.wait(60),'profile start timeout');begin=native.physical;clock=time.perf_counter()
            for i in range(n):
                m=copy.deepcopy(base);m['bg'][0]=(i*31)%256;m['layers'][0]['geometry'][0]=(i*7)%360;w,h=(19,18) if i%2==0 else (64,32);native.frame(m,w,h)
            results.put(dict(physical=native.physical-begin,seconds=time.perf_counter()-clock))
    except BaseException as ex:results.put(dict(error=str(ex)));raise

def profile(cli,max_workers=8,samples=128):
    require(type(max_workers) is int and 1<=max_workers<=cpu_count() and 32<=samples<=4096,'profile bounds');ctx=mp.get_context('spawn');counts=sorted({1,max_workers,*[k for k in (2,4,8,16,32) if k<=max_workers]});rows=[];runtime=None
    for count in counts:
        start=ctx.Event();ready=ctx.Queue();results=ctx.Queue();ps=[]
        try:
            for _ in range(count):
                p=ctx.Process(target=task,args=(str(cli) if cli else None,samples,start,ready,results,os.getpid()));p.start();ps.append(p)
            for _ in ps:
                info=ready.get(timeout=60);require(runtime is None or runtime==info,'profile runtime mismatch');runtime=info
            tick=time.perf_counter();start.set();rr=[results.get(timeout=120) for _ in ps];seconds=time.perf_counter()-tick
            require(all('physical' in r and r['physical']==samples*(2 if cli else 1) for r in rr),'profile failed');physical=sum(r['physical'] for r in rr);rows.append(dict(workers=count,physical=physical,seconds=seconds,rate=physical/seconds));print('P3_PROFILE',count,physical,round(seconds,4),round(physical/seconds,2),flush=True)
        finally:
            start.set()
            for p in ps:p.join(5)
            for p in ps:
                if p.is_alive():p.terminate();p.join(5)
                if p.is_alive():p.kill();p.join()
            ready.close();results.close()
    peak=max(r['rate'] for r in rows);selected=min(r['workers'] for r in rows if r['rate']>=.95*peak)
    return dict(schema='p3-native-profile-v1',runtime=runtime,cpu_count=cpu_count(),samples=samples,rows=rows,selected=selected,scope='native renderer plus canonical export where enabled; not end-to-end optimizer throughput')

def choose(path,runtime,requested='auto'):
    if requested!='auto':
        n=int(requested);require(1<=n<=cpu_count(),'worker count exceeds available CPUs (max 32)');return n,'manual'
    p=Path(path)
    if p.is_file():
        try:
            doc=load(p);r=doc['profile'];require(doc['sha256']==sha(encode(r)) and r['schema']=='p3-native-profile-v1' and r['runtime']==runtime and r['cpu_count']==cpu_count(),'profile identity')
            rows=r['rows'];require(rows and all(1<=x['workers']<=cpu_count() and x['physical']>0 and x['seconds']>0 and abs(x['rate']-x['physical']/x['seconds'])<1e-8 for x in rows),'profile accounting');selected=min(x['workers'] for x in rows if x['rate']>=.95*max(y['rate'] for y in rows));require(selected==r['selected'],'profile selection');return selected,'measured native profile'
        except (ValueError,TypeError,KeyError,OSError):pass
    return min(2,cpu_count()),'conservative default (no matching profile)'

def save(path,report):atomic(path,dict(profile=report,sha256=sha(encode(report))))

# The original renderer microbenchmark remains callable for historical QA.
# Production uses an isolated, bounded full-search benchmark instead.
FAMILIES=('small','medium','overlay','overlay-escape')
ADAPTIVE_SCHEMA='rc510-performance-profile-v1'

def hardware():
    import platform
    from pathlib import Path
    def read(path):
        try:return Path(path).read_text().strip()
        except OSError:return ''
    cpu=next((x.split(':',1)[1].strip() for x in read('/proc/cpuinfo').splitlines() if x.startswith('model name') and ':' in x),platform.processor())
    affinity=sorted(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else list(range(os.cpu_count() or 1))
    quota=read('/sys/fs/cgroup/cpu.max')
    mem=next((x.split(':',1)[1].strip() for x in read('/proc/meminfo').splitlines() if x.startswith('MemTotal:')),'')
    return dict(cpu=cpu,affinity=affinity,quota=quota,memory=mem,memory_limit=read('/sys/fs/cgroup/memory.max'),machine=platform.machine())

def effective_cpus():
    import math
    hw=hardware();n=cpu_count()
    try:
        q,p=hw['quota'].split()
        if q!='max':n=min(n,max(1,math.ceil(int(q)/int(p))))
    except (ValueError,ZeroDivisionError):pass
    # Leave memory for the OS and renderer; never infer GPU suitability from RAM.
    try:
        total=int(hw['memory'].split()[0])*1024
        if hw['memory_limit'] not in ('','max'):total=min(total,int(hw['memory_limit']))
        n=min(n,max(1,total//(768*1024**2)))
    except (ValueError,IndexError):pass
    return n

def workload(w,h,overlay=False,budget=0):
    return ('overlay-escape' if budget>=65536 else 'overlay') if overlay else 'small' if w*h<=1024 else 'medium'

def preferred_chains(report,w,h,overlay,budget,available):
    require(type(budget) is int and budget>=32,'Render budget')
    n=report['recommendations'][workload(w,h,overlay,budget)] if report else min(2,available)
    # The hardware pilot used fixed per-chain budgets, not fixed total
    # quality. Do not divide very small total budgets into tiny searches.
    # Larger jobs may use the full measured recommendation.
    floor=512 if budget<65536 else 1024
    return max(1,min(n,available,max(1,budget//floor)))

def _targets(native):
    import base64
    import numpy as np
    from pic2gtk.rendering.pixels import png_bytes
    colors=[[0,[247,250,255,162]],[33,[237,243,255,177]],[72,[202,226,250,168]],[100,[187,215,249,150]]]
    small=model([90,110,140,255],[linear(180,colors),radial([60,45,24,71],[[0,[20,200,240,180]],[100,[120,0,20,0]]])],(20,30))
    medium=model([0,0,0,0],[linear(180,colors),radial([75,60,45,30],[[0,[255,255,255,62]],[100,[50,70,100,0]]])],(4,4),dict(width=1,color=[112,156,217,220]))
    out=[]
    for family,m,w,h in [('small',small,19,18),('medium',medium,64,32),('overlay',medium,76,70)]:
        frame=native.frame(m,w,h);payload=None
        if family=='overlay':
            y,x=np.indices((h,w));bg=np.array([[0,0,0],[127,127,127],[255,255,255],[200,0,70],[0,200,130]],np.uint8)[(x//5+y//7)%5]
            c=frame[...,:3].astype(np.int32)+(255-frame[...,3:4].astype(np.int32))*bg.astype(np.int32)//255
            screenshot=np.concatenate([np.clip(c,0,255).astype(np.uint8),np.full((h,w,1),255,np.uint8)],axis=2)
            mask=np.full((h,w),2,np.uint8);mask[20:32,20:32]=0
            b64=lambda raw:base64.b64encode(raw).decode('ascii')
            payload=dict(schema='overlay-objective-v1',source=b64(png_bytes(screenshot)),background=b64(bg.tobytes()),mask=b64(mask.tobytes()),box=dict(x=0,y=0,w=w,h=h),kind='reference',seed_css='')
        out.append((family,png_bytes(frame),payload))
    out.append(('overlay-escape',out[-1][1],out[-1][2]))
    return out

def _full_task(cli,path,mode,barrier,results,parent,idx,ids):
    from pic2gtk.storage.store import Store
    from pic2gtk.server.jobs import run_chain
    parent_guard(parent)
    try:
        store=Store(path,mode)
        with Native(cli) as native:
            runtime=runtime_of(native)
            for family,jid in ids:
                barrier.wait(timeout=45);start=time.monotonic()
                # Family jobs are queued one at a time by the parent; claim
                # directly by family inside isolated benchmark data.
                owner='profile-'+str(idx)
                with store.tx(True) as c:
                    row=store._chain(c,jid,idx)
                    require(row['status']=='queued','benchmark chain state')
                    c.execute("UPDATE chains SET status='running',owner=? WHERE job=? AND idx=?",(owner,jid,idx))
                r=run_chain(store,native,runtime,jid,idx,owner,benchmark_escape=(family=='overlay-escape'))
                results.put(dict(family=family,physical=r['physical'],l1=r['l1'],start=start,end=time.monotonic()))
    except BaseException as ex:
        results.put(dict(error=str(ex)));raise

def adaptive_profile(cli,root,max_workers=None,samples=64,deadline_seconds=120):
    """Benchmark real production search, durable SQLite and native validation.
    Fixed per-chain budgets measure throughput, not equal-total-budget quality.
    Never reads or learns from user images. A bounded deadline permits fallback.
    """
    import tempfile
    from pic2gtk.storage.store import Store
    limit=effective_cpus() if max_workers is None else min(max_workers,effective_cpus())
    require(type(samples) is int and 32<=samples<=4096 and samples%2==0 and 1<=limit<=32,'benchmark bounds')
    counts=sorted({1,limit,*[k for k in (2,4,8,12,16,24,32) if k<=limit]})
    mode='canonical-pair' if cli else 'source-only';ctx=mp.get_context('spawn')
    with Native(cli) as native:runtime=runtime_of(native);targets=_targets(native)
    rows=[];issue=None;deadline=time.monotonic()+deadline_seconds
    for count in counts:
        if time.monotonic()>=deadline:issue='Zeitgrenze';break
        with tempfile.TemporaryDirectory(prefix='profile-',dir=root) as tmp:
            store=Store(Path(tmp)/'benchmark.sqlite3',mode)
            ids=[(family,store.create(raw,'synthetic '+family,samples*count,count,127,runtime,remember=False,overlay=overlay)) for family,raw,overlay in targets]
            barrier=ctx.Barrier(count);results=ctx.Queue();ps=[];rr=[]
            try:
                for idx in range(count):
                    p=ctx.Process(target=_full_task,args=(str(cli) if cli else None,str(store.path),mode,barrier,results,os.getpid(),idx,ids));p.start();ps.append(p)
                for _ in range(count*len(FAMILIES)):
                    left=deadline-time.monotonic()
                    if left<=0:raise TimeoutError('Benchmark-Zeitgrenze')
                    r=results.get(timeout=left);require('error' not in r,r.get('error','benchmark failed'));rr.append(r)
                for family in FAMILIES:
                    group=[r for r in rr if r['family']==family];physical=sum(r['physical'] for r in group);seconds=max(r['end'] for r in group)-min(r['start'] for r in group)
                    require(len(group)==count and 0<physical<=samples*count and seconds>0,'benchmark accounting')
                    rows.append(dict(family=family,workers=count,physical=physical,seconds=seconds,rate=physical/seconds,best_l1=min(r['l1'] for r in group)))
                    print('RC510_PROFILE',family,count,physical,round(seconds,3),round(physical/seconds,2),flush=True)
            except (TimeoutError,queue.Empty,ValueError,OSError) as exc:
                issue=str(exc) or 'Benchmark-Zeitgrenze'
            finally:
                for p in ps:
                    if p.is_alive():p.terminate()
                for p in ps:
                    p.join(3)
                    if p.is_alive():p.kill();p.join()
                results.close()
        if issue:break
    require(all(any(r['family']==f for r in rows) for f in FAMILIES),'Incomplete benchmark: '+str(issue))
    recommendations=select_rows(rows)
    return dict(schema=ADAPTIVE_SCHEMA,runtime=runtime,hardware=hardware(),cpu_count=cpu_count(),samples=samples,rows=rows,recommendations=recommendations,selected=max(recommendations.values()),requested_counts=counts,complete=issue is None,note=issue,scope='production search + durable SQLite + native validation; fixed per-chain pilot, not quality at equal total budget')

def select_rows(rows):
    out={}
    for f in FAMILIES:
        candidates=[r for r in rows if r['family']==f]
        require(candidates and len({r['workers'] for r in candidates})==len(candidates),'profile rows')
        require(all(type(r['workers']) is int and 1<=r['workers']<=effective_cpus() and 0<r['physical'] and 0<r['seconds'] and abs(r['rate']-r['physical']/r['seconds'])<1e-8 for r in candidates),'profile accounting')
        out[f]=min(r['workers'] for r in candidates if r['rate']>=.95*max(x['rate'] for x in candidates))
    return out

def load_adaptive(path,runtime):
    try:
        doc=load(path);r=doc['profile']
        require(doc['sha256']==sha(encode(r)) and r['schema']==ADAPTIVE_SCHEMA and r['runtime']==runtime and r['hardware']==hardware() and r['cpu_count']==cpu_count(),'profile identity')
        require(r['recommendations']==select_rows(r['rows']) and r['selected']==max(r['recommendations'].values()),'profile selection')
        return r
    except (ValueError,TypeError,KeyError,OSError):return None
