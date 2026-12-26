"""Fixed-total-budget, strategy-specific calibration of production claims.

Logical search islands are independent of simultaneous native processes.
Short calibration is a recommendation, not a production quality gate.
"""
import math,multiprocessing as mp,os,queue,statistics,tempfile,time
from pathlib import Path
from pic2gtk.core.integrity import require,sha,encode,load
from pic2gtk.server.profile import effective_cpus,hardware,cpu_count,workload,_targets,save
from pic2gtk.server.workers import parent_guard
from pic2gtk.server.jobs import run_chain,runtime_of
from pic2gtk.rendering.native import Native
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit

SCHEMA='rc516-strategy-profile-v1'
STRATEGIES=('independent','dynamic','async','cost','dynamic-cost','depth','pioneer')
FAMILIES=('small','medium','overlay','overlay-escape')

def topology():
    affinity=hardware()['affinity'];cores=set()
    for cpu in affinity:
        try:
            root=Path('/sys/devices/system/cpu')/f'cpu{cpu}'/'topology'
            cores.add((int((root/'physical_package_id').read_text()),int((root/'core_id').read_text())))
        except (OSError,ValueError):
            return dict(physical=None,logical=len(affinity),usable=effective_cpus())
    return dict(physical=len(cores),logical=len(affinity),usable=effective_cpus())

def conservative():
    t=topology()
    return max(1,min(t['usable'],t['physical'] or min(4,t['usable'])))

def strategy(flags):
    # Combined modes without an exact matching pilot must fall back, not
    # inherit a misleading measurement of a different algorithm.
    if flags.get('quality_depth'):
        return 'unmeasured' if flags.get('async_cooperation') or flags.get('cost_aware') else 'depth'
    if flags.get('cooperative'):
        return 'unmeasured' if flags.get('cost_aware') else 'pioneer'
    if flags.get('dynamic_budget'):
        return 'dynamic-cost' if flags.get('cost_aware') else 'dynamic'
    if flags.get('async_cooperation'):
        return 'unmeasured' if flags.get('cost_aware') else 'async'
    return 'cost' if flags.get('cost_aware') else 'independent'

def flags_for(s):
    return dict(dynamic_budget=s in ('dynamic','dynamic-cost'),async_cooperation=s=='async',
                cost_aware=s in ('cost','dynamic-cost'),quality_depth=s=='depth',cooperative=s=='pioneer')

def pick(rows):
    """Same fixture, total cap, island count and strategy per group.
    Exclude incomplete caps unless exact. Prefer quality, then wall time;
    use smallest concurrency within 5% of the fastest eligible result.
    """
    groups={}
    for r in rows:
        require(r['family'] in FAMILIES and r['strategy'] in STRATEGIES and
                type(r['workers']) is int and type(r['chains']) is int and
                1<=r['workers']<=r['chains']<=32 and type(r['budget']) is int and
                32*r['chains']<=r['budget'] and type(r['physical']) is int and
                0<r['physical']<=r['budget'] and type(r['l1']) is int and r['l1']>=0 and
                math.isfinite(r['seconds']) and r['seconds']>0 and
                math.isclose(r['rate'],r['physical']/r['seconds'],rel_tol=1e-9),'strategy measurement')
        key=r['family']+'/'+r['strategy']
        groups.setdefault(key,[]).append(r)
    out={}
    for key,rr in groups.items():
        require(len({(r['chains'],r['budget']) for r in rr})==1,'fixed work comparison')
        if all('seed' in r for r in rr):
            require(len({(r['workers'],r['seed']) for r in rr})==len(rr),'duplicate profile replicate')
            seed_sets={tuple(sorted(r['seed'] for r in rr if r['workers']==n)) for n in {r['workers'] for r in rr}}
            require(len(seed_sets)==1,'fixed seed comparison')
        viable=[r for r in rr if (r['physical']==r['budget'] or r['l1']==0) and not r.get('peer_rejected',0)]
        if len({r['workers'] for r in viable})<2:continue
        by={n:[r for r in viable if r['workers']==n] for n in {r['workers'] for r in viable}}
        # Never compare unequal repeat coverage.
        repeats={len(v) for v in by.values()}
        if len(repeats)!=1:continue
        scores=[dict(workers=n,chains=v[0]['chains'],l1=statistics.median(r['l1'] for r in v),
                     seconds=statistics.median(r['seconds'] for r in v)) for n,v in by.items()]
        best=min(r['l1'] for r in scores)
        eligible=[r for r in scores if r['l1']<=best*1.02]
        fastest=min(r['seconds'] for r in eligible)
        chosen=min((r for r in eligible if r['seconds']<=fastest/.95),key=lambda r:r['workers'])
        out[key]=chosen|dict(repeats=next(iter(repeats)))
    return out

def verify_profile(path):
    doc=load(path);p=doc['profile']
    require(doc['sha256']==sha(encode(p)) and p['schema']==SCHEMA,'strategy profile digest')
    require(p['strategies']==pick(p['rows']),'strategy profile selection')
    require(set(p['completed'])=={r['family']+'/'+r['strategy'] for r in p['rows']} and len(p['completed'])==len(set(p['completed'])),'strategy group coverage')
    for key in p['completed']:
        rr=[r for r in p['rows'] if r['family']+'/'+r['strategy']==key]
        expected={(n,127+i) for n in p['counts'] for i in range(p['repeats'])}
        require(len(rr)==len(expected) and {(r['workers'],r['seed']) for r in rr}==expected
                and all(r['chains']==p['chains'] and r['budget']==p['budget'] for r in rr),'strategy plan coverage')
    return p

def load_profile(path,runtime):
    try:
        p=verify_profile(path)
        require(p['runtime']==runtime
                and p['hardware']==hardware() and p['topology']==topology(),'strategy profile identity')
        require(p['strategies']==pick(p['rows']),'strategy profile selection')
        require(all(r['workers']<=effective_cpus() for r in p['rows']),'profile CPU bound')
        return p
    except (ValueError,TypeError,KeyError,OSError,OverflowError):return None

def recommendation(profile,w,h,overlay,budget,available,flags):
    f=workload(w,h,overlay,budget);s=strategy(flags)
    row=(profile or {}).get('strategies',{}).get(f+'/'+s)
    # Tiny synthetic pilots are not trustworthy for large parallel jobs.
    # Preserve search diversity but avoid unnecessary simultaneous SMT work.
    n=min(available,row['chains'] if row else conservative())
    floor=(16384 if overlay else 8192) if s=='depth' else 1024 if budget>=65536 else 512
    chains=max(1,min(n,max(1,budget//floor)))
    if s in ('async','pioneer') and available>=2 and budget>=64:chains=max(2,chains)
    workers=max(1,min(chains,available,row['workers'] if row else conservative()))
    return dict(chains=chains,workers=workers,family=f,strategy=s,measured=row is not None)

def _child(cli,db,mode,runtime,jid,family,start,ready,results,parent,idx):
    parent_guard(parent)
    try:
        store=Store(db,mode)
        with Native(cli) as native:
            require(runtime_of(native)==runtime,'profile runtime')
            ready.put(idx);require(start.wait(120),'profile start timeout')
            begin=time.perf_counter();history=[];yielded=0;native0=native.seconds;ex0=native.exporter.seconds if native.exporter else 0
            while True:
                task=store.claim('strategy-'+str(idx),runtime)
                if task:
                    require(task[:2]==('chain',jid),'profile claim')
                    def observe(state):
                        history.append((time.perf_counter(),state['best']['l1']))
                    result=run_chain(store,native,runtime,jid,task[2],'strategy-'+str(idx),
                                     benchmark_escape=family=='overlay-escape',observer=observe)
                    if result is None:yielded+=1
                else:
                    with store.tx() as c:
                        statuses={x[0] for x in c.execute('SELECT status FROM chains WHERE job=?',(jid,))}
                    if statuses=={'done'}:break
                    require(statuses<= {'queued','running','done'},'profile job failed')
                    time.sleep(.025)
            results.put(dict(start=begin,end=time.perf_counter(),history=history,yielded=yielded,native_seconds=native.seconds-native0,
                             exporter_seconds=(native.exporter.seconds-ex0) if native.exporter else 0))
    except BaseException as ex:
        results.put(dict(error=str(ex)));raise

def _trial(cli,root,runtime,target,family,s,n,chains,budget,seed,deadline):
    ctx=mp.get_context('spawn')
    with tempfile.TemporaryDirectory(prefix='strategy-',dir=root) as tmp:
        store=Store(Path(tmp)/'benchmark.sqlite3',runtime['mode'])
        raw,overlay=target
        plan=(dict(profile='auto',budget=budget,chains=chains,workers=n,dynamic_budget=True,
                   reason='Synthetic measurement with fixed worker count') if s=='dynamic' else None)
        jid=store.create(raw,'synthetic '+family,budget,chains,seed,runtime,remember=False,overlay=overlay,worker_limit=n,initial_plan=plan,**flags_for(s))
        start=ctx.Event();ready=ctx.Queue();results=ctx.Queue();ps=[]
        def get(channel):
            while True:
                left=deadline-time.monotonic()
                if left<=0:raise TimeoutError('strategy benchmark deadline')
                try:r=channel.get(timeout=min(.1,left))
                except queue.Empty:
                    require(not any(p.exitcode not in (0,None) for p in ps),'strategy worker failed')
                    continue
                if isinstance(r,dict):require('error' not in r,r.get('error','worker failed'))
                return r
        try:
            for i in range(n):
                p=ctx.Process(target=_child,args=(cli,str(store.path),store.mode,runtime,jid,family,start,ready,results,os.getpid(),i));p.start();ps.append(p)
            require(sorted(get(ready) for _ in ps)==list(range(n)),'strategy readiness')
            tick=time.perf_counter();start.set();rr=[get(results) for _ in ps]
            seconds=max(r['end'] for r in rr)-tick
            j=store.job(jid);require(j['status']=='done' and j['best']['replayed'],'strategy winner')
            report=audit(store,jid);require(report['status']=='PASS','strategy audit')
            require(j['physical']>0,'profile empty')
            history=sorted((max(0,t-tick),loss) for r in rr for t,loss in r['history'])
            frontier=[min((loss for t,loss in history if t<=cutoff),default=None) for cutoff in (2,5,10,20,30)]
            first=history[0][1] if history else None
            workload=j.get('workload') or {}
            signatures=list(workload.get('signatures',{}).values())
            winners=report['jobs'][0]['chains']
            return dict(chain_renderings=[c['physical'] for c in j['chains']],winner_css_unique=len({c['css_sha256'] for c in winners if c.get('css_sha256')}),
                        allocation_counts=workload.get('allocation_counts',{}),
                        worker_capacity_seconds=n*seconds,chain_seconds=j['seconds'],
                        signature_count=len(signatures),structure_count=len({s[1] for s in signatures}) if signatures else None,
                        granted_chains=sum(v>0 for v in (j.get('dynamic_budget') or {}).get('grants',[])),
                        workload_decisions=(j.get("workload") or {}).get("decisions",0),frontier_seconds=[2,5,10,20,30],frontier_l1=frontier,frontier_complete=True,yielded=sum(r['yielded'] for r in rr),first_l1=first,
                        improvement_per_second=max(0,first-j['best']['l1'])/seconds if first is not None else None,
                        family=family,strategy=s,workers=n,chains=chains,budget=budget,seed=seed,
                        overlay_metrics=j['best'].get('overlay_metrics'),seconds=seconds,physical=j['physical'],rate=j['physical']/seconds,l1=j['best']['l1'],
                        peer_rejected=report['totals'].get('peer_rejected',0),peer_rejected_physical=report['totals'].get('peer_rejected_physical',0),validation=j['validation'],commits=sum(x['commits'] for x in j['chains']),
                        pipeline=j['pipeline'],native_seconds=sum(r['native_seconds'] for r in rr),exporter_seconds=sum(r['exporter_seconds'] for r in rr))
        finally:
            for p in ps:p.join(.1)
            for p in ps:
                if p.is_alive():p.terminate()
            for p in ps:
                p.join(2)
                if p.is_alive():p.kill();p.join()
            ready.close();results.close()

def calibrate(cli,root,max_workers=None,samples=64,deadline_seconds=120,strategies=('independent','dynamic'),repeats=1,counts=None,families=FAMILIES):
    limit=min(max_workers or effective_cpus(),effective_cpus())
    require(1<=limit<=32 and 32<=samples<=4096 and 1<=repeats<=5 and 1<=deadline_seconds<=7200,'strategy bounds')
    require(strategies and set(strategies)<=set(STRATEGIES) and families and set(families)<=set(FAMILIES),'strategy selection')
    center=min(limit,conservative())
    counts=list(dict.fromkeys(counts or (center,max(1,center//2),limit)))
    require(all(type(n) is int and 1<=n<=limit for n in counts),'worker candidates')
    chains=max(counts);budget=max(2048,chains*samples);budget+=budget%2
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    with Native(cli) as native:runtime=runtime_of(native);targets={f:(raw,overlay) for f,raw,overlay in _targets(native)}
    rows=[];failures=[];deadline=time.monotonic()+deadline_seconds
    # Prioritize the problematic long overlay, then fill other families.
    ordered=sorted(families,key=lambda f:('overlay-escape','overlay','small','medium').index(f))
    plan=[(f,s) for f in ordered for s in strategies if (s not in ('async','pioneer') or chains>=2)]
    completed=[];stop=False
    for family,s in plan:
        group=[]
        for repeat in range(repeats):
            for n in counts[repeat%len(counts):]+counts[:repeat%len(counts)]:
                try:
                    row=_trial(cli,root,runtime,targets[family],family,s,n,chains,budget,127+repeat,deadline)
                    group.append(row);print('RC6P11_PROFILE',family,s,n,chains,row['physical'],round(row['seconds'],3),row['l1'],flush=True)
                except (TimeoutError,ValueError,OSError) as exc:
                    failures.append(dict(family=family,strategy=s,workers=n,error=str(exc)));stop=True;break
            if stop:break
        # Only complete comparisons may drive automatic recommendations.
        if stop:break
        rows+=group;completed.append(family+'/'+s)
    rec=pick(rows)
    return dict(schema=SCHEMA,hardware=hardware(),topology=topology(),runtime=runtime,rows=rows,
                strategies=rec,complete=len(completed)==len(plan),completed=completed,failures=failures,
                counts=counts,chains=chains,budget=budget,repeats=repeats,
                scope='fixed total cap and logical chains; synthetic pilot, native final replay; no production gate',
                recommendations={f:rec.get(f+'/independent',{}).get('workers',center) for f in FAMILIES})

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Verify stored strategy-profile evidence; not a replay of timings')
    parser.add_argument('--profile',default='data/memory/strategy_profile.json')
    args=parser.parse_args()
    from pic2gtk.core.paths import ROOT
    path=Path(args.profile).resolve()
    require(path.is_relative_to(ROOT),'profile must be within project')
    p=verify_profile(path);print('PASS RC520_STRATEGY_VERIFY',len(p['rows']),'measurements, complete',p['complete'],'not timing replay')
