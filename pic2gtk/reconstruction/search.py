"""Native-qualified beam search with bounded structural proposals.
All winners are measured. P1 remains the immutable local optimizer.
"""
from dataclasses import dataclass
from collections import Counter
import time
import numpy as np
from pic2gtk.core.integrity import require,sha
from pic2gtk.core.limits import MAX_BUDGET
from pic2gtk.core.models import emit,validate
from pic2gtk.rendering.native_pixels import valid_frame
from pic2gtk.rendering.native import Rejected
from pic2gtk.optimization.optimize import optimize,l1
from pic2gtk.reconstruction.infer import ImageEvidence,seed_models,shortlist,complexity,structure
from pic2gtk.reconstruction.policy import structural_search,POLICY

class NoEligibleSeed(TimeoutError):
    pass

@dataclass
class Member:
    model: dict
    frame: np.ndarray
    l1: int
    css: str
    serial: int


def search(native,target,budget,seed=127,method='structural',*,beam_width=4,epochs=12,time_limit=None,session=None,alpha_aware=False,continuous=False,escape_start=False,adaptive_math=False):
    require(method in ('fixed','structural') and type(budget) is int and native.cost<=budget<=(MAX_BUDGET if session is not None else 16384) and 1<=beam_width<=8 and 1<=epochs<=32,'search settings')
    require(not escape_start or continuous,'escape start requires continuous mode')
    require(type(adaptive_math) is bool and (not adaptive_math or continuous and method=='structural'),'mathematical portfolio requires continuous structural search')
    h,w=target.shape[:2];require(valid_frame(target,(h,w,4)) and target[...,3].any() and 2<=h<=512 and 2<=w<=512 and h*w<=65536,'PNG size/visible premul limit (65536 pixels)')
    # Production persistence is optional; the ordinary research path is unchanged.
    if session is not None:
        from pic2gtk.storage.state import member_out
        require(method=='structural' and time_limit is None,'persistent search uses grant-boundary pause, not wall deadlines')
    saved=session.saved['search'] if session is not None and session.saved else None
    start=time.perf_counter();before=native.physical;seen=session.seen if session is not None else set();events=session.events if session is not None else [];history=[];beam=[];best=None;counts=Counter();rejected=0;analytical=0;local_duplicates=0
    base_physical=0;base_seconds=0.;fit_work=0
    if saved:
        require(saved['seed']==seed and saved['beam_width']==beam_width and saved['epochs']==epochs and saved['cost']==native.cost and saved['physical']<=budget and saved['budget']<=budget,'checkpoint search identity')
        base_physical=saved['physical'];base_seconds=saved['seconds'];history=list(saved['history']);beam=[session.member(p) for p in saved['beam']];best=session.member(saved['best']);counts=Counter(saved['counts']);rejected=saved['rejected'];analytical=saved['analytical'];local_duplicates=saved['local_duplicates']
        require(best.l1==history[-1]['l1'] and best.serial==history[-1]['event'] and best.serial<len(events),'checkpoint incumbent history')
    def elapsed():return base_seconds+time.perf_counter()-start
    def used():return base_physical+native.physical-before
    def room():return budget-used()>=native.cost and (time_limit is None or elapsed()<time_limit)
    def key(member):return (member.l1/target.size+complexity(member.model),member.l1,member.css)
    def keep(member):
        nonlocal best,beam
        if best is None or member.l1<best.l1:
            best=member;history.append(dict(physical=used(),seconds=events[-1]['seconds'],l1=member.l1,event=len(events)-1))
        # One representative per topology, except the absolute native incumbent
        # is always available as a parent even if complexity ranks it lower.
        pool=sorted(beam+[member,best],key=key);new=[];sigs=set()
        # Reserve a measured simplicity champion near the native record.
        # The absolute winner remains independent and always available.
        near=[p for p in pool if p.l1<=best.l1+target.size//4]
        preferred=min(near,key=lambda p:(complexity(p.model),p.l1,p.css))
        pool=[preferred]+pool
        for p in pool:
            s=structure(p.model)
            if s in sigs:continue
            new.append(p);sigs.add(s)
            if len(new)>=beam_width:break
        beam=new
    def measure(op,css,model,pred,parent,*,accept=None):
        nonlocal rejected
        if not room():return
        fingerprint=sha(css.encode())
        if fingerprint in seen:return
        seen.add(fingerprint);tick=used();counts[op]+=1;record=dict(kind='measure',operation=op,parent=parent,css_sha256=fingerprint,predicted_mae=pred)
        try:frame=native.frame(model,w,h)
        except Rejected as ex:
            rejected+=1;record.update(error=str(ex),physical=used(),delta=used()-tick,seconds=elapsed());events.append(record);return
        score=l1(target,frame);measured=elapsed();late=time_limit is not None and measured>time_limit
        record.update(l1=score,frame_sha256=sha(frame.tobytes()),physical=used(),delta=used()-tick,seconds=measured,late=late)
        events.append(record)
        # The very first seed cannot be an eligible deadline result if late.
        if not late:
            member=Member(model,frame,score,css,len(events)-1)
            eligible=accept is None or accept(member)
            if accept is not None:record['mathematical_eligible']=eligible
            if eligible:keep(member)
            return member
    def prepare(rows,maximum):
        # Prepared canonical CSS only: preserve the native measurement order,
        # exact-stop and budget checks; strict wall-deadline paths stay scalar.
        if time_limit is not None or not hasattr(native,'prefetch') or getattr(native,'exporter',None) is None:return
        fresh=list(dict.fromkeys(r[2] for r in rows if sha(r[2].encode()) not in seen))
        if hasattr(native,'anticipate'):native.anticipate(fresh[:maximum])
        for i in range(0,min(maximum,len(fresh)),8):
            native.prefetch(fresh[i:min(i+8,maximum)])
    def refine(parent,cap,round_seed,role="fixed"):
        nonlocal rejected,local_duplicates,fit_work
        cap=min(cap,budget-used());cap-=cap%native.cost
        if cap<native.cost or not room():return parent
        tick=used();t0=elapsed();remaining=None if time_limit is None else max(0,time_limit-t0)
        result,frame=optimize(native,target,parent.model,cap,'trust',round_seed,max_rounds=96,time_limit=remaining,cost_aware=bool(session and session.cost_aware),blocked_css=session.peer_blocked if session is not None else ())
        fit_work+=result['analytical_evaluations']
        t1=elapsed();offset=max(t0,t1-result['seconds']);eligible=time_limit is None or offset+result['history'][-1]['seconds']<=time_limit
        require(result['initial_l1']==parent.l1 and result['history'][0]['l1']==parent.l1,'P1 anchor replay drift')
        css=emit(result['model']);duplicates=sum(p['css_sha256'] in seen for p in result['probes']);local_duplicates+=duplicates;seen.add(result['css_sha256']);seen.update(p['css_sha256'] for p in result['probes']);rejected+=result['native_rejections'];counts['local-fit']+=1
        events.append(dict(kind='local',operation='local-fit',fit_role=role,cross_fit_duplicate_probes=duplicates,parent=sha(parent.css.encode()),css_sha256=result['css_sha256'],frame_sha256=result['frame_sha256'],l1=result['final_l1'],physical=used(),delta=used()-tick,seconds=t1,cap=cap,offset_physical=tick,offset_seconds=offset,local_seconds=result['seconds'],local_time_limit=remaining,eligible=eligible,history=result['history'],probes=result['probes'],profile=result['profile'],analytical=result['analytical_evaluations'],native_rejections=result['native_rejections'],stop=result['stop']))
        # P1 checks late candidate acceptance internally. Its final incumbent is
        # a measured earlier candidate even if the last attempted fit overran.
        if eligible and result['final_l1']<parent.l1:
            member=Member(result['model'],frame,result['final_l1'],css,len(events)-1)
            old=best.l1 if best is not None else None
            keep(member)
            # Preserve the actual first hit time/physical boundary for every
            # global improvement inside P1, not the end of the local batch.
            if old is not None and member.l1<old:
                history.pop();bound=old
                for row in result['history'][1:]:
                    if row['l1']<bound:
                        history.append(dict(physical=tick+row['physical'],seconds=offset+row['seconds'],l1=row['l1'],event=len(events)-1));bound=row['l1']
            return member
        return parent
    evidence=ImageEvidence(target)
    geometry=None
    if alpha_aware:
        from pic2gtk.reconstruction.geometry import AlphaGeometry
        candidate=AlphaGeometry(evidence)
        if candidate.box.active:geometry=candidate
    if saved:
        require(saved.get('alpha_geometry')==(geometry.box.descriptor() if geometry else None),'checkpoint alpha geometry identity')
    if saved:
        initial=saved['initial_l1'];initial_physical=saved['initial_physical'];initial_seconds=saved['initial_seconds'];initial_css=saved['initial_css_sha256']
    else:
        explicit_seed=bool(session is not None and session.warm is not None and session.warm.get('user_seed'))
        if session is not None and session.warm is not None:
            m=session.warm['model'];p=measure('memory-seed',emit(m),m,None,None)
            require(p is not None or (not explicit_seed and session.warm.get('optional',False)),
                    'Explicit seed model failed native validation; no automatic replacement' if explicit_seed else 'warm model native qualification failed')
            expected=session.warm.get('frame_sha256')
            require(expected is None or p is not None and sha(p.frame.tobytes())==expected,'warm model native replay drift')
        # An explicit seed is an improvement request. Begin from that exact
        # bounded model; do not silently substitute independent cold seeds.
        if not explicit_seed:
            seed_count=min(18,max(1,budget//(native.cost*5)))
            proposals,n=geometry.seed_shortlist(seen,seed_count) if geometry else shortlist(evidence,seed_models(evidence),seen,seed_count);analytical+=n
            prepare(proposals,max(0,(budget-used())//native.cost))
            for _,op,css,m,pred in proposals:
                if best is not None and best.l1==0:break
                measure(op,css,m,pred,None)
        if best is None:
            if time_limit is not None and elapsed()>=time_limit:raise NoEligibleSeed('no eligible native seed before deadline')
            raise ValueError('no eligible native seed (budget or grammar rejection)')
        initial=best.l1;initial_physical=used();initial_seconds=elapsed();initial_css=sha(best.css.encode())
    stop='epoch-limit'
    def boundary(policy):
        nonlocal budget
        if session is None:return
        cap=session.boundary(dict(seed=seed,beam_width=beam_width,epochs=epochs,cost=native.cost,budget=budget,physical=used(),seconds=elapsed(),history=history,event_count=len(events),best=member_out(best),beam=[member_out(p) for p in beam],counts=dict(counts),rejected=rejected,analytical=analytical,local_duplicates=local_duplicates,initial_l1=initial,initial_physical=initial_physical,initial_seconds=initial_seconds,initial_css_sha256=initial_css,alpha_geometry=geometry.box.descriptor() if geometry else None),policy)
        if session.dynamic_budget:
            require(type(cap) is int and used()<=cap<=MAX_BUDGET and cap%native.cost==0,'dynamic cap')
            budget=cap
    if method=='fixed':
        if best.l1 and room():refine(best,budget-used(),seed)
        stop='fixed-complete'
    else:
        def add_analytical(n):
            nonlocal analytical
            analytical+=n
        policy=structural_search(evidence=evidence,seed=seed,budget=budget,cost=native.cost,patience=epochs,beam_width=beam_width,room=room,used=used,best=lambda:best,beam=lambda:beam,measure=measure,refine=refine,seen=seen,add_analytical=add_analytical,initial=best,event_count=lambda:len(events),session=session,boundary=boundary,geometry=geometry,continuous=continuous,escape_start=escape_start,adaptive_math=adaptive_math,prepare=prepare,work=lambda:analytical+fit_work,budget_now=lambda:budget)
        stop='portfolio-exhausted'
    if best.l1==0:stop='exact'
    elif budget-used()<native.cost:stop='budget'
    elif time_limit is not None and elapsed()>=time_limit:stop='time'
    require(used()<=budget and best.l1==l1(target,best.frame),'native budget/winner invariant')
    return dict(wall_search_start=start,policy=POLICY if method=='structural' else 'fixed-v1',policy_stats=policy if method=='structural' else {},cross_fit_duplicate_probes=local_duplicates,method=method,budget=budget,seed=seed,beam_width=beam_width,epochs=epochs,time_limit=time_limit,initial_l1=initial,initial_physical=initial_physical,initial_seconds=initial_seconds,initial_css_sha256=initial_css,physical=used(),seconds=elapsed(),l1=best.l1,mae=best.l1/target.size,model=best.model,css_sha256=sha(best.css.encode()),frame_sha256=sha(best.frame.tobytes()),winning_event=best.serial,features=evidence.features(),alpha_geometry=geometry.box.descriptor() if geometry else None,history=history,events=events if session is None else [],counts=dict(counts),analytical_proposals=analytical,native_rejections=rejected,stop=stop,finalists=[dict(css_sha256=sha(p.css.encode()),l1=p.l1,complexity=complexity(p.model),structure=repr(structure(p.model))) for p in beam]),best.frame
