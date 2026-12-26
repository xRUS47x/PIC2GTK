"""Guided plans are stateless. Resolve again from the decoded target on creation."""
from statistics import median
from pic2gtk.core.integrity import require
from pic2gtk.storage.store import dimensions

BUDGET = {'fast': 4096, 'balanced': 16384, 'quality': 65536}


def compare_pilots(server, independent, dynamic):
    """Match complete local pilots by seed, cap and chain count, never by row order."""
    family = independent.get('family')
    if not family or family != dynamic.get('family'):
        return None
    rows = (server.performance or {}).get('rows', [])
    def collect(rec):
        group = [r for r in rows if r['family']==family and r['strategy']==rec['strategy']
                 and r['workers']==rec['workers']]
        if any(r.get('peer_rejected') or not r.get('frontier_complete') or
               (r['physical']!=r['budget'] and r['l1']!=0) or 'seed' not in r for r in group):
            return {}
        pairs = {(r['seed'],r['budget'],r['chains']):r for r in group}
        return pairs if len(pairs)==len(group) else {}
    left,right = collect(independent),collect(dynamic)
    if not left or left.keys()!=right.keys():
        return None
    # Compare the first shared time checkpoint at/after the faster pilot.
    # A completed run retains its final score. Do not invent missing observations.
    def at(row, cutoff):
        if row['seconds']<=cutoff:
            return row['l1']
        return dict(zip(row.get('frontier_seconds',[]),row.get('frontier_l1',[]))).get(cutoff)
    gains,finals,times,points = [],[],[],[]
    for key,a in left.items():
        b = right[key]
        cutoff = next((t for t in (2,5,10,20) if t>=min(a['seconds'],b['seconds'])),20)
        x,y = at(a,cutoff),at(b,cutoff)
        if any(type(v) is not int or v<0 for v in (x,y)):
            return None
        points.append(dict(seed=key[0],budget=key[1],chains=key[2],cutoff=cutoff,
                           independent_l1=x,dynamic_l1=y,independent_end=a['l1'],dynamic_end=b['l1'],
                           independent_seconds=a['seconds'],dynamic_seconds=b['seconds']))
        gains.append((x-y)/max(1,x))
        finals.append((a['l1']-b['l1'])/max(1,a['l1']))
        times.append(b['seconds']/a['seconds'])
    return dict(points=points,pairs=len(left),gain=median(gains),final_gain=median(finals),
                time_ratio=median(times),independent_workers=independent['workers'],
                dynamic_workers=dynamic['workers'])


def choose_dynamic(server, independent, candidate):
    """Compare every available dynamic concurrency against one fixed reference."""
    family=candidate.get('family')
    counts={r['workers'] for r in (server.performance or {}).get('rows',[])
            if r['family']==family and r['strategy']=='dynamic'}
    choices=[]
    for n in sorted(counts):
        if not 2<=n<=min(server.worker_limit,candidate['chains']):
            continue
        row=compare_pilots(server,independent,dict(candidate,workers=n))
        if row is None:
            continue
        row['margin']=.05 if row['pairs']==1 else .02
        # Treat slowdown as a continuous cost, measured at equal total budget.
        # The comparison still needs an improvement at the common time cutoff.
        row['time_penalty']=.30*max(0.,row['time_ratio']-1.25)
        row['net_gain']=row['gain']-row['time_penalty']
        row['capacity_ratio']=row['time_ratio']*n/independent['workers']
        row['rejected']=[code for code,fail in (
            ('time',row['gain']>=row['margin'] and row['net_gain']<row['margin']),
            ('final',row['final_gain']<0),
            ('gain',row['gain']<row['margin'])) if fail]
        choices.append(row)
    if not choices:
        return None,choices
    chosen=max(choices,key=lambda r:(not r['rejected'],r['gain'],r['final_gain'],
                                     -r['time_ratio'],-r['dynamic_workers']))
    viable=[r for r in choices if not r['rejected']]
    if viable:
        # Keep both the time-matched and final errors within two percentage
        # points of the quality leader, relative to the common reference.
        near=[r for r in viable if r['gain']>=chosen['gain']-.02
              and r['final_gain']>=chosen['final_gain']-.02]
        fast=min(r['time_ratio'] for r in near)
        cores=(server.performance.get('topology') or {}).get('physical')
        pool=[r for r in near if r['time_ratio']<=fast*1.05]
        if cores:
            pool.extend(r for r in near if r['dynamic_workers']<=cores and r['time_ratio']<=fast*1.08)
        # A single pilot is weak evidence for using SMT. Favor a measured
        # physical-core option when both quality and wall time remain close.
        if cores and chosen['pairs']==1:
            pool.extend(r for r in near if r['dynamic_workers']<=cores
                        and r['time_ratio']<=fast*(1.16 if abs(r['gain']-chosen['gain'])<=.005
                                                    and abs(r['final_gain']-chosen['final_gain'])<=.005 else 1.12)
                        and r['time_ratio']*r['dynamic_workers']<=.75*fast*chosen['dynamic_workers'])
        leader=chosen
        chosen=min(pool,key=lambda r:r['dynamic_workers'])
        if chosen is not leader:
            chosen['efficiency']=dict(leader=leader['dynamic_workers'],cores=cores,
                                     time_ratio=chosen['time_ratio']/leader['time_ratio'])
    return chosen,choices


def explain(c):
    def number(x):
        return f'{x:.1f}'
    if 'time' in c['rejected']:
        return f"Dynamic search took {number(c['time_ratio'])}× as long as independent search in the short test. The quality gain does not justify the time cost."
    if 'final' in c['rejected']:
        return "Dynamic search had a higher final error in the short test."
    if 'gain' in c['rejected']:
        return f"In the short test, error reduction was below {number(100*c['margin'])}%."
    cuts=sorted({p['cutoff'] for p in c['points']})
    at=f"after {cuts[0]} s" if len(cuts)==1 else "at equal measurement times"
    efficiency=c.get('efficiency')
    note=(f" Similar quality to {efficiency['leader']} workers using fewer concurrent processes."
          if efficiency else "")
    if c.get('time_penalty') and not efficiency:
        note=f" Time penalty of {number(c['time_penalty']*100)} percentage points accounted for."
    return (f"Short test with {c['dynamic_workers']} workers · {number(100*c['gain'])} % "
            f"less error {at} compared with independent search using {c['independent_workers']} workers."+note)


def resolve(server, profile, w, h, overlay):
    dimensions(w, h)
    require(type(overlay) is bool, 'Overlay mode')
    require(isinstance(profile, str) and profile in (*BUDGET, 'auto'), 'Search profile')
    area = w * h
    auto_budget = 32768 if overlay or area > 4096 else 8192 if area <= 1024 else 16384
    budget = BUDGET.get(profile, auto_budget)
    independent = server.execution(w, h, overlay, budget, dict(dynamic_budget=False))
    dynamic = False
    comparison = None
    trials = []
    if profile == 'fast':
        reason = 'Short search with fixed budget per chain.'
    elif profile == 'balanced':
        reason = 'Evenly distributed budget for independent search chains.'
    elif area > 4096 and not overlay and profile == 'auto':
        reason = 'The benefit of dynamic search is unclear for large images.'
    else:
        candidate = server.execution(w, h, overlay, budget, dict(dynamic_budget=True))
        if min(candidate['workers'], candidate['chains']) < 2:
            reason = 'Insufficient parallel capacity for model exchange.'
        elif profile == 'quality':
            dynamic = True
            reason = 'Longer search with model exchange and dynamic allocation of the remaining budget.'
        elif not (candidate.get('measured') and independent.get('measured')):
            reason = 'Local comparison measurements are missing for this image type.'
        else:
            comparison,trials = choose_dynamic(server, independent, candidate)
            if comparison is not None:
                dynamic = not comparison['rejected']
                if dynamic:
                    candidate = dict(candidate,workers=comparison['dynamic_workers'])
                reason = explain(comparison)
            elif (server.performance or {}).get('rows'):
                reason = 'No comparable complete short tests for this image type.'
            elif candidate['workers'] < (12 if overlay else 4):
                reason = f"Dynamic profile with {candidate['workers']} workers is below the threshold for this image type."
            else:
                dynamic = True
                reason = 'Estimate based on image type and local worker count.'
    rec = candidate if dynamic else independent
    return dict(trials=trials,comparison=comparison,profile=profile, budget=budget, seed=127, dynamic_budget=dynamic,
                workers=rec['workers'], chains=rec['chains'], reason=reason,
                measured=bool(rec.get('measured')), overlay=overlay)


def matrix_choice(report, plan, runtime, topology, target, objective, limit):
    """Use paired terminal observations only for the measured auto workload."""
    import math
    if (report.get('schema')!='rc6p11-matrix-v1' or report.get('status')!='PASS'
        or report.get('input')!='diagnostic' or report.get('strategy')!='dynamic'
        or report.get('runtime')!=runtime or report.get('topology')!=topology
        or report.get('target_sha256')!=target or report.get('objective_sha256')!=objective
        or report.get('budget')!=plan['budget'] or report.get('chains')!=plan['chains']):
        return None
    counts,seeds=report['workers'],report['seeds']
    if not (2<=len(set(seeds))==len(seeds)<=10 and plan['seed'] in seeds
            and 2<=len(set(counts))==len(counts)<=32 and plan['workers'] in counts
            and all(type(n) is int and 2<=n<=plan['chains'] for n in counts)
            and all(type(s) is int and 0<=s<2**31 for s in seeds)):
        return None
    paired={(n,s) for n in counts for s in seeds}
    data={n:[] for n in counts}
    for r in report['rows']:
        key=r['workers'],r['seed']
        if (key not in paired or r['strategy']!='dynamic' or r['chains']!=plan['chains']
            or r['budget']!=plan['budget'] or r['physical']!=r['budget']
            or r['peer_rejected']!=0 or r['frontier_complete'] is not True
            or type(r['l1']) is not int or r['l1']<0
            or not math.isfinite(r['seconds']) or r['seconds']<=0):
            return None
        paired.remove(key)
        data[key[0]].append(r)
    if paired:return None
    rows=[dict(workers=n,seconds=median(r['seconds'] for r in group),
               score=median(r['l1'] for r in group)) for n,group in data.items() if n<=limit]
    if len(rows)<2:return None
    # Avoid a fast configuration that hides a bad seed behind its median.
    # Require fully comparable pairs and never broaden to other targets.
    by_seed={s:min(x['l1'] for r in rows for x in data[r['workers']] if x['seed']==s)
             for s in seeds}
    robust=[r for r in rows if all(x['l1']<=1.02*by_seed[x['seed']] for x in data[r['workers']])]
    if not robust:return None
    rows=robust
    best=min(r['score'] for r in rows)
    near=[r for r in rows if r['score']<=best*1.01]
    fast=min(r['seconds'] for r in near)
    return min((r for r in near if r['seconds']<=fast*1.10),
               key=lambda r:(r['seconds']*r['workers'],r['score'],r['workers']))


def apply_matrix(plan, runtime, raw, overlay, limit):
    from pic2gtk.core.paths import ROOT
    from pic2gtk.core.integrity import load,sha
    from pic2gtk.server.strategy_profile import topology
    from pic2gtk.storage.store import png_decode
    from pic2gtk.reconstruction.overlay import bind
    path=ROOT/'data/runtime/rc6p11_matrix/report.json'
    if plan['profile']!='auto' or not plan['dynamic_budget'] or overlay is None:return
    try:
        if not path.is_file() or path.resolve()!=path or path.stat().st_size>8*1024**2:return
        report=load(path)
        if report['target_sha256']!=sha(raw):return
        obj=bind(png_decode(raw),overlay,png_decode).overlay.digest
        picked=matrix_choice(report,plan,runtime,topology(),sha(raw),obj,limit)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError):
        return
    if picked:
        plan.update(workers=picked['workers'],matrix=picked,
                    reason=f"Local comparison series for this overlay · {picked['workers']} workers at start.")
