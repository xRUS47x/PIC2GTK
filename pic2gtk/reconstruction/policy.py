"""One native ledger, two cooperating structural lanes. No oracle or old engine.
A deterministic render-cost scheduler preserves exploration of both lanes.
"""
from collections import Counter, OrderedDict
import numpy as np
from pic2gtk.core.integrity import sha
from pic2gtk.reconstruction.infer import shortlist,edits,complexity
from pic2gtk.reconstruction.regions import optical_models
from pic2gtk.rendering.forward import render

GROWTH={'add-linear','add-radial','split-layer','optical-stack','region-linear','alpha-add-radial','alpha-optical-stack'}
LANES=('compact','growth')
POLICY='adaptive-v3'


def next_lane(spent, gain, attempts, cost):
    """Fair floor, then smoothed observed native gain per physical rendering.
    Integer cross multiplication keeps the allocation independent of wall time.
    A zero-work dispatch cannot permanently monopolize the scheduler.
    """
    for lane in LANES:
        if attempts[lane]==0:return lane
    total=sum(spent.values())
    under=[lane for lane in LANES if 4*spent[lane]<total and attempts[lane]<=attempts[LANES[1-LANES.index(lane)]]+1]
    if under:return min(under,key=lambda x:(spent[x],attempts[x],LANES.index(x)))
    a,b=LANES
    # one L1 unit of pseudogain, 64-render prior; compare cumulative yield
    # rather than granting repeated slots to a single lucky recent move.
    left=(gain[a]+1)*(spent[b]+64*cost);right=(gain[b]+1)*(spent[a]+64*cost)
    if attempts[a]>attempts[b]+3:return b
    if attempts[b]>attempts[a]+3:return a
    return a if left>right else b if right>left else min(LANES,key=lambda x:(spent[x],attempts[x],LANES.index(x)))


def scale_risk(model,w,h):
    """Image-free analytic self-consistency, NOT true larger-size quality.
    Compare the same CSS at 1x and area-averaged 2x. Bounds are intentional.
    This is only an alternate-parent priority; native MAE determines winners.
    """
    if w*2>512 or h*2>512 or 4*w*h>65536:return None
    a=render(model,w,h);b=render(model,2*w,2*h).reshape(h,2,w,2,4).mean(axis=(1,3))
    return float(np.mean(np.abs(a-b))*255)


def structural_search(*,evidence,seed,budget,cost,patience,beam_width,room,used,best,beam,measure,refine,seen,add_analytical,initial,event_count,session=None,boundary=None,geometry=None,continuous=False,escape_start=False,adaptive_math=False,prepare=None,work=None,budget_now=None):
    archive={};attempted=set();visits=Counter();calls=Counter();queues=OrderedDict();expanded=set();generated=0
    spent=Counter({k:0 for k in LANES});gain=Counter({k:0 for k in LANES});attempts=Counter({k:0 for k in LANES})
    dispatches=session.dispatches if session is not None else [];risk_cache={};risk_calls=0;idle=stale=0;reason='budget-or-deadline';limit=used();optical_done=False
    saved=session.saved['policy'] if session is not None and session.saved else None
    cost_mode=bool(session and session.cost_aware);peer_mode=bool(session and session.peer)
    cost_counts=Counter({k:0 for k in LANES})
    peer_stats=dict(received=0,physical=0,gain=0,last=None)
    from pic2gtk.optimization.peer_replay import LIMIT as PEER_LIMIT,mismatch
    peer_rejected=[]
    if saved:
        if cost_mode:cost_counts=Counter(saved['cost_policy']['analytical'])
        if peer_mode:
            peer_stats=dict(saved['peer_exchange']);peer_rejected=list(saved.get('peer_rejected',[]))
    if session is not None:
        from pic2gtk.storage.state import member_out
    if saved:
        archive={tuple(k):session.member(v) for k,v in saved['archive']};attempted=set(saved['attempted']);visits=Counter(dict(saved['visits']));calls=Counter(saved['calls']);queues=OrderedDict((k,[tuple(r) for r in v]) for k,v in saved['queues']);expanded=set(saved['expanded']);generated=saved['generated']
        spent=Counter(saved['spent']);gain=Counter(saved['gain']);attempts=Counter(saved['attempts']);risk_cache=dict(saved['risk_cache']);risk_calls=saved['risk_calls'];idle=saved['idle'];stale=saved['stale'];optical_done=saved['optical_done']
    from pic2gtk.optimization.escape import Escape,STALE_TRIGGER,MAX_EMPTY
    escape=Escape(seed,saved.get('escape') if saved else None,session)
    if escape.active: assert continuous
    from pic2gtk.optimization.portfolio import Portfolio,eligible,choose
    portfolio=Portfolio(evidence.target,seed,saved.get("mathematical") if saved else None) if adaptive_math and eligible(evidence.target) else None
    if saved:
        from pic2gtk.core.integrity import require
        require((saved.get("mathematical") is not None)==(portfolio is not None),"checkpoint mathematical policy mismatch")
    def save():
        if session is None:return
        boundary(dict(archive=[[list(k),member_out(v)] for k,v in archive.items()],attempted=sorted(attempted),visits=list(visits.items()),calls=dict(calls),queues=list(queues.items()),expanded=sorted(expanded),generated=generated,spent=dict(spent),gain=dict(gain),attempts=dict(attempts),risk_cache=list(risk_cache.items()),risk_calls=risk_calls,idle=idle,stale=stale,optical_done=optical_done,dispatch_count=len(dispatches),exit_reason=reason,**({'escape':escape.snapshot()} if continuous else {}),**({'mathematical':portfolio.snapshot()} if portfolio else {}),**({'cost_policy':dict(analytical=dict(cost_counts))} if cost_mode else {}),**({'peer_exchange':peer_stats} if peer_mode else {}),**({'peer_rejected':peer_rejected} if peer_rejected else {})))
    def signature(p):
        m=p.model;ls=m['layers'];return (len(ls),sum(l['type']=='radial' for l in ls),bool(m['border']['width']),bool(m['shadows']))
    def record(p):
        if p is None:return
        k=signature(p);old=archive.get(k)
        if old is None or (p.l1,p.css)<(old.l1,old.css):archive[k]=p
        if len(archive)>max(12,beam_width*5):
            ordered=sorted(archive.items(),key=lambda z:(z[1].l1,z[1].css));keep={}
            for k,member in ordered:
                if not any(j[0]==k[0] for j in keep):keep[k]=member
            for k,member in ordered:
                if len(keep)>=max(12,beam_width*5):break
                keep[k]=member
            archive.clear();archive.update(keep)
    capacity=budget_now or (lambda:budget)
    def rem():return min(capacity(),limit)-used()
    def ready():return rem()>=cost and room() and best().l1!=0
    def fit(p,cap,role,round_seed):
        if p is None or p.l1==0 or not ready() or rem()<2*cost:return p
        h=sha(p.css.encode())
        if h in attempted:return p
        tick=used();q=refine(p,min(cap,rem()),round_seed,role)
        if used()>tick:attempted.add(h);calls[role]+=1
        record(q);return q
    def ranked(proposals,parent,quota,growth_quota=0):
        nonlocal generated
        rows,n=shortlist(evidence,proposals,seen,quota,anchor=(parent.model,parent.frame),growth_quota=growth_quota);add_analytical(n);generated+=1;return rows
    def evaluate(rows,parent):
        measured=[]
        if prepare and ready():prepare(rows,max(0,rem()//cost))
        for _,op,css,m,pred in rows:
            if not ready():break
            q=measure(op,css,m,pred,sha(parent.css.encode()))
            if q is not None:measured.append((op,q));record(q)
        return measured
    def proposals_for(parent,quota):
        h=sha(parent.css.encode())
        if h not in queues:
            if h in expanded:return []
            queues[h]=ranked((geometry.edit_proposals(parent.model,parent.frame) if geometry else edits(evidence,parent.model,parent.frame)),parent,30,4);expanded.add(h)
            if len(queues)>12:queues.popitem(last=False)
        queue=queues[h];queue[:]=[r for r in queue if sha(r[2].encode()) not in seen]
        grow=next((r for r in queue if r[1] in GROWTH),None);chosen=[grow] if grow is not None else []
        for r in queue:
            if len(chosen)>=quota:break
            if r is not grow:chosen.append(r)
        keys={r[2] for r in chosen};queue[:]=[r for r in queue if r[2] not in keys];queues.move_to_end(h)
        return chosen
    def alternate():
        nonlocal risk_calls
        incumbent=best();candidates={p.css:p for p in [incumbent,*beam(),*archive.values()]}
        bound=incumbent.l1+max(evidence.target.size//4,incumbent.l1//10)
        pool=sorted((p for p in candidates.values() if p.l1<=bound),key=lambda p:(p.l1,p.css))[:4]
        if len(pool)<2:return incumbent
        for p in pool:
            if p.css not in risk_cache:
                risk_cache[p.css]=scale_risk(p.model,evidence.w,evidence.h);risk_calls+=int(risk_cache[p.css] is not None)*2
        if len(risk_cache)>64:
            for k in list(risk_cache)[:-32]:risk_cache.pop(k)
        return min(pool,key=lambda p:(p.l1/evidence.target.size+.15*(risk_cache.get(p.css) or 0)+complexity(p.model),p.l1,p.css))
    def compact_step():
        # Original compact idea: fit first, then edit the improved residual.
        i=attempts['compact'];parent=alternate() if i%3==0 else best()
        if i%3==1:
            near=[p for p in beam() if p.l1<=best().l1+evidence.target.size//4]
            if near:parent=min(near,key=lambda p:(complexity(p.model),p.l1,p.css))
        fit(parent,min(64*cost,max(cost,rem()*4//5)), 'compact-fit',seed+(i-1)*101)
        if ready():
            parent=alternate() if i%3==0 else best()
            evaluate(ranked((geometry.edit_proposals(parent.model,parent.frame) if geometry else edits(evidence,parent.model,parent.frame)),parent,min(12,max(1,rem()//cost))),parent)
    def visit_key(p):return sha(p.css.encode()) if session is not None else p.css
    def growth_step():
        nonlocal optical_done
        i=attempts['growth'];rs=seed+100003+i*101
        if not optical_done:
            optical_done=True;parent=best();rows=ranked((geometry.optical_proposals() if geometry else optical_models(evidence)),parent,min(6,max(1,rem()//(3*cost))))
            measured=evaluate(rows,parent);kinds=set()
            for op,p in sorted(measured,key=lambda z:(z[1].l1,z[1].css)):
                if op in kinds or not ready():continue
                kinds.add(op);fit(p,min(48*cost,max(2*cost,rem()//2)),'optical-qualification',rs+len(kinds))
        if not ready():return
        record(best());candidates={p.css:p for p in [best(),*beam(),*archive.values()]}
        eligible=[p for p in candidates.values() if sha(p.css.encode()) not in expanded or queues.get(sha(p.css.encode()))]
        if not eligible:
            fit(best(),rem(),'incumbent-fit',rs+7);return
        if i%3==1 and any(p.css==best().css for p in eligible):parent=best()
        else:parent=min(eligible,key=lambda p:(visits[visit_key(p)],p.l1/evidence.target.size+.05*len(p.model['layers']),p.css))
        visits[visit_key(parent)]+=1
        measured=evaluate(proposals_for(parent,min(10,max(1,rem()//(cost*8)))),parent)
        order=[]
        for predicate in (lambda op:op in GROWTH,lambda op:op not in GROWTH):
            pool=[(op,p) for op,p in measured if predicate(op)]
            if pool:order.append(min(pool,key=lambda z:(z[1].l1,z[1].css)))
        for j,(op,p) in enumerate(order):
            # Grow even when the child starts worse than the global incumbent.
            cap=min((40+8*len(p.model['layers']))*cost,max(2*cost,rem()//(len(order)-j)))
            fit(p,cap,'growth-qualification' if op in GROWTH else 'edit-qualification',rs+11+j)
        if ready():fit(best(),min(96*cost,rem()),'incumbent-fit',rs+13)
    def exchange(measure_fn=measure,op='peer-incumbent'):
        if not peer_mode or len(peer_rejected)>=PEER_LIMIT or not ready():return False
        candidate=session.peer(best().l1,seen)
        if candidate is None:return False
        entry=candidate['member'];p=session.member(entry)
        h=entry['css_sha256']
        if h in seen or p.l1>=best().l1:return False
        from pic2gtk.core.integrity import require
        old=best().l1;tick=used()
        matched=False
        def verify(measured):
            nonlocal matched
            matched=measured.l1==p.l1 and sha(measured.frame.tobytes())==entry['frame']['sha256']
            return matched
        before_event=event_count()
        q=measure_fn(op,p.css,p.model,None,None,accept=verify)
        require(h in seen and event_count()==before_event+1,'peer measurement accounting')
        if q is None or not matched:
            # A previously committed peer is merely a proposal. Reject its
            # local measurement, account for it, and continue independently.
            # Do NOT catch exporter, checkpoint or native-pair exceptions.
            require(best().l1==old,'rejected peer changed incumbent')
            err=None if q is not None else str(session.events[-1].get('error',''))[:1200]
            require(q is not None or bool(err),'missing peer rejection evidence')
            peer_rejected.append(mismatch(candidate,p,q,used()-tick,used(),err))
            session.peer_blocked.add(p.css)
            return False
        require(best().l1==p.l1 and used()-tick==cost,'peer measurement failed')
        record(q)
        peer_stats.update(received=peer_stats['received']+1,physical=peer_stats['physical']+cost,gain=peer_stats['gain']+old-p.l1,
                         last=dict(source_idx=candidate['source_idx'],source_physical=candidate['source_physical'],source_checkpoint_sha256=candidate['source_checkpoint_sha256'],css_sha256=h,frame_sha256=entry['frame']['sha256'],l1=p.l1,local_physical=used()))
        return True
    if not saved:
        for p in [initial,*beam()]:record(p)
        save()
    # All operations share the native cache/ledger and absolute incumbent.
    # A grant is a maximum, never a reservation or a second full budget.
    if saved and saved['exit_reason'] in ('idle-limit','proposal-safety-limit'):reason=saved['exit_reason']
    # Legacy exhausted checkpoint can enter a new phase without dropping a
    # single previously measured CSS fingerprint. No silent budget extension.
    if continuous and (escape_start or reason=='idle-limit' or stale>=STALE_TRIGGER):
        escape.activate(used(),best().l1,len(seen))
        if reason=='idle-limit' and escape.empty<MAX_EMPTY:reason='budget-or-deadline'
    # Explicit extension after genuine escape exhaustion is allowed. Persisted
    # cycle number changes the next proposals; seen history is never reset.
    if continuous and escape.active and saved and saved['exit_reason']=='idle-limit' and escape.empty>=MAX_EMPTY:
        if capacity()>session.saved['search']['budget']:
            escape.empty=0;idle=0;reason='budget-or-deadline'
    if continuous and reason=='proposal-safety-limit' and saved and capacity()>session.saved['search']['budget'] and len(dispatches)<max(16,capacity()//cost*2):reason='budget-or-deadline'
    while room() and best().l1 and reason=='budget-or-deadline':
        from pic2gtk.optimization.cost import next_cost_lane
        lane=(next_cost_lane(spent,gain,attempts,cost_counts,cost,evidence.w*evidence.h) if cost_mode else next_lane(spent,gain,attempts,cost)) if not escape.active else ('growth' if escape.rounds%8 in (0,4) else 'compact')
        attempts[lane]+=1
        tick=used();old=best().l1;first=event_count();grant=min((80 if lane=='compact' else 112)*cost,capacity()-tick);grant-=grant%cost;limit=tick+grant
        escaping=escape.active;work_start=work() if cost_mode else 0
        def math_step(measure_fn=measure):
            if portfolio is None:return
            arm=choose(portfolio.stats,len(dispatches))
            if arm=='structural' or grant<16*cost:return
            # At least half the grant remains available to the P3.2 strategy.
            cap=(grant//(2*cost))*cost
            portfolio.run(arm,best,measure_fn,seen,ready,used,cap,cost,add_analytical,scale_risk)
            record(best())
        if escaping:
            def escape_step():
                escape.dispatch(evidence,geometry,best,beam,list(archive.values()),seen,ready,used,measure,record,add_analytical,room,mathematical=math_step if portfolio else None,structural_timer=portfolio.structural if portfolio else None,peer=exchange if peer_mode else None,prepare=(lambda rows,maximum:prepare(rows,min(maximum,rem()//cost))) if prepare else None,cost_aware=cost_mode)
            escape_step()
        else:
            math_step()
            def fn():
                exchange()
                (compact_step if lane=='compact' else growth_step)()
            if portfolio:portfolio.structural(fn,best,used)
            else:fn()
        if cost_mode:cost_counts[lane]+=work()-work_start
        delta=used()-tick;improvement=old-best().l1;spent[lane]+=delta;gain[lane]+=improvement
        dispatches.append(dict(lane=lane,grant=grant,start_physical=tick,end_physical=used(),start_event=first,end_event=event_count(),start_l1=old,end_l1=best().l1,**({'phase':'escape'} if escaping else {})))
        idle=idle+1 if delta==0 else 0;stale=stale+1 if improvement==0 else 0
        if len(dispatches)>=max(16,capacity()//cost*2):reason='proposal-safety-limit'
        elif escaping:
            if escape.empty>=MAX_EMPTY:reason='idle-limit'
        elif idle>=max(2,patience) or continuous and stale>=STALE_TRIGGER:
            if continuous:escape.activate(used(),best().l1,len(seen))
            else:reason='idle-limit'
        save()
    return dict(epochs_executed=len(dispatches),stale_epochs=stale,idle_epochs=idle,fit_roles=dict(calls),archive_size=len(archive),archive_depths=sorted({k[0] for k in archive}),qualified_fit_anchors=len(attempted),proposal_batches=generated,expanded_parents=len(expanded),exit_reason=reason,dispatches=dispatches if session is None else [],lane_physical=dict(spent),lane_gain_l1=dict(gain),lane_attempts=dict(attempts),scale_proxy_evaluations=risk_calls,**({'escape':{k:v for k,v in escape.snapshot().items() if k!='anchor'}} if continuous else {}),**({'mathematical':portfolio.snapshot()} if portfolio else {}))
