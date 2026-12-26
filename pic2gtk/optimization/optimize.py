"""Fixed-structure P1 optimization. Native strictly decides all incumbents.
No automatic structure inference, no claim of global optimality."""
from pic2gtk.core.timing import stage,span,count

from copy import deepcopy
import time
from collections import Counter
import numpy as np
from scipy.optimize import least_squares
import warnings, pickle, threading
from pic2gtk.reconstruction.overlay import target_identity
from pic2gtk.core.models import emit
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.numeric import column_writer
from pic2gtk.rendering.forward import render,prepare_color,prepare_layer,components
from pic2gtk.optimization.parameters import blocks
from pic2gtk.rendering.native import Rejected
from pic2gtk.reconstruction.overlay import objective


@stage("objective")
def l1(target,frame):
    obj=objective(target)
    if obj is not None:return obj.loss(frame)
    return int(np.abs(target.astype(np.int16)-frame.astype(np.int16)).sum())


def float_mae(target,frame):
    obj=objective(target)
    if obj is not None:return 255*float(np.abs(obj.residual(frame)).mean())
    return float(np.mean(np.abs(target.astype(float)-255*frame)))


_workspace=threading.local()

def fit_workspace(model,target,anchor):
    """Reuse only unmodified, block-independent inputs at an identical native anchor."""
    h,w=target.shape[:2]
    # Avoid retaining large component stacks in each process.
    cacheable=h*w<=8192 and len(model['layers'])+len(model['shadows'])<=12
    if cacheable:
        key=(target.shape,target.dtype.str,target_identity(target),anchor.shape,
             anchor.dtype.str,sha(anchor.tobytes()),pickle.dumps(model,protocol=5))
        previous=getattr(_workspace,'last',None)
        if previous is not None and previous[0]==key:
            return previous[1]
    _workspace.last=None
    parts=list(components(model,w,h)) if cacheable else None
    base=render(model,w,h,_parts=parts)
    reference=anchor.astype(float)/255
    y=None if objective(target) is not None else np.asarray(target,dtype=float)/255
    data=(parts,base,reference-base,y,float_mae(target,reference))
    if cacheable:
        _workspace.last=(key,data)
    return data


def active_rows(mask,obj):
    """Match the exact residual layout, including independent alpha anchors."""
    if obj is None:
        return np.repeat(mask.ravel(),4)
    return np.concatenate((np.repeat(mask[obj.valid],3),mask[obj.anchor]))


def constant_soft_l1(values,scale=1/255):
    """One zero-derivative residual with the same aggregate soft-L1 cost."""
    z=np.square(values/scale)
    total=np.sum(z/(np.sqrt(1+z)+1))
    return scale*np.sqrt(total*(total+2))


@stage("math_fit")
def fit_block(model,block,target,anchor,radius,max_nfev=12,*,profile=None,reduce_rows=True,_anchor_cache=None,_scalar=False,_compact=False,_columns=None):
    """Native-anchored local fit. Cache one solver point and recompute only
    the changing layer during geometry/stop finite differences. All accepted
    models are still fully projected, qualified and natively measured.
    """
    h,w=target.shape[:2];x0=block.vector(model)
    lower=np.maximum(0,x0-radius);upper=np.minimum(1,x0+radius)
    tick=time.perf_counter()
    layer_index=block.paths[0][1] if block.color_key is None and not block.linked and block.paths[0][0]=='layers' else None
    # Local to one optimize call. No shared cache between targets or workers.
    fresh=not _anchor_cache
    if fresh:
        workspace=fit_workspace(model,target,anchor)
        if _anchor_cache is not None:_anchor_cache.append(workspace)
    else:
        workspace=_anchor_cache[0]
        if profile is not None:profile['workspace_hits']+=1
    parts,base,correction,y,reference_loss=workspace
    obj=objective(target);cache={};evals=int(fresh);full=int(fresh);partial=0;jac_calls=0
    color_eval=prepare_color(model,w,h,block.color_key,_parts=parts) if block.color_key is not None else None
    layer_eval=prepare_layer(model,w,h,layer_index,_parts=parts) if layer_index is not None else None
    active=None
    if reduce_rows and color_eval is not None and w*h>=1024:
        support=color_eval.support()
        if np.count_nonzero(support)<=support.size//2:
            mask=active_rows(support,obj)
            if mask.size and mask.sum()<=mask.size//2:
                active=np.flatnonzero(mask)
    constant=None
    del parts
    preparation=time.perf_counter()-tick
    def evaluate(x):
        nonlocal evals,full,partial
        evals+=1
        if layer_eval is not None:
            # Only these scalar paths in this layer can change. Copy the layer,
            # not the whole model; other components are frozen by the evaluator.
            layer=deepcopy(model['layers'][layer_index])
            for path,(lo,hi),value in zip(block.paths,block.limits,np.clip(x,0,1)):
                v=layer
                for key in path[2:-1]:v=v[key]
                v[path[-1]]=float(lo+value*(hi-lo))
            partial+=1;return layer_eval(layer)
        full+=1;return render(block.apply(model,x),w,h)
    def compute(x,need_jac=False):
        nonlocal evals,partial,jac_calls,constant
        key=np.asarray(x).tobytes();entry=cache.get(key)
        if entry is not None and (not need_jac or entry[1] is not None):return entry
        # SciPy may scale both arrays in place. Never hand out a saved buffer.
        reuse=(_columns is not None and need_jac and np.array_equal(x,x0)
               and np.min(upper-lower)>=.004)
        if reuse:
            tag=(block,x0.tobytes(),np.maximum(lower,x0-.002).tobytes(),
                 np.minimum(upper,x0+.002).tobytes())
            if tag in _columns:
                count('jac_reuse')
                return compute(x,False)[0],_columns[tag].copy()
        if color_eval is not None:
            pred,jac=color_eval(x,need_jac=need_jac)
            if entry is None:
                evals+=1;partial+=1
                residual=obj.residual(pred+correction) if obj is not None else (pred+correction-y).ravel()
                if active is not None:
                    if constant is None:
                        constant=constant_soft_l1(residual[~mask])
                    small=np.empty(len(active)+1)
                    small[:-1]=residual[active]
                    small[-1]=constant
                    residual=small
            else:residual=entry[0]
            if need_jac:
                jac_calls+=1
                jac=obj.jacobian(jac.reshape(h,w,4,len(x))) if obj is not None else jac.reshape(-1,len(x))
                if active is not None:
                    small=np.empty((len(active)+1,len(x)))
                    small[:-1]=jac[active]
                    small[-1]=0
                    jac=small
        else:
            # SciPy calls fun and jac at the same x; keep the already evaluated
            # residual. The finite-difference points remain exactly as in P1.
            pred=(base if np.array_equal(x,x0) else evaluate(x))+correction if entry is None else None
            residual=entry[0] if entry is not None else (obj.residual(pred) if obj is not None else (pred-y).ravel())
            jac=None
            if need_jac:
                jac_calls+=1
                fused=column_writer(obj,len(x))
                jac=fused[0] if fused else np.empty((target.size,len(x)),dtype=float)
                for i in range(len(x)):
                    a=x.copy();b=x.copy();a[i]=max(lower[i],x[i]-.002);b[i]=min(upper[i],x[i]+.002)
                    right=evaluate(b)
                    left=evaluate(a)
                    if fused:
                        fused[1](i,right,left,b[i]-a[i])
                    else:
                        jac[:,i]=(right-left).ravel()/(b[i]-a[i])
                if obj is not None and not fused:jac=obj.jacobian(jac.reshape(h,w,4,len(x)))
        if reuse and jac.nbytes<=1048576 and sum(v.nbytes for v in _columns.values())+jac.nbytes<=4194304:
            _columns[tag]=jac.copy()
        cache.clear();cache[key]=(residual,jac)
        return residual,jac
    def timed_compute(x, need_jac=False):
        with span('fit_jacobian' if need_jac else 'fit_residual'):
            return compute(x,need_jac)[int(need_jac)]
    failed=False
    try:
        with warnings.catch_warnings(),span('fit_solver'):
            warnings.simplefilter('error',RuntimeWarning)
            if _compact and 1<len(x0)<=4:
                count('compact_solve')
                residual=timed_compute(x0)
                columns=timed_compute(x0,True)
                solution_x=np.clip(x0+robust_step(residual,columns),lower,upper)
            elif _scalar and len(x0)==1:
                count('scalar_steps')
                residual=timed_compute(x0)
                column=timed_compute(x0,True)[:,0]
                step=scalar_step(residual,column,lower[0]-x0[0],upper[0]-x0[0])
                solution_x=np.clip(x0+step,lower,upper)
            else:
                solution_x=least_squares(timed_compute,x0,jac=lambda x:timed_compute(x,True),bounds=(lower,upper),
                                   loss='soft_l1',f_scale=1/255,max_nfev=max_nfev,ftol=1e-5,xtol=1e-5,gtol=1e-5).x
        failed=not np.isfinite(solution_x).all()
    except (RuntimeWarning,FloatingPointError,np.linalg.LinAlgError):
        failed=True
    candidate=deepcopy(model) if failed else block.apply(model,solution_x,True)
    if candidate==model:
        # A quantized solver step sometimes returns the exact starting model.
        # Its continuous prediction has already been evaluated above.
        pred=base
    else:
        pred=render(candidate,w,h);evals+=1;full+=1
    gain=reference_loss-float_mae(target,np.clip(pred+correction,0,1))
    if failed:gain=0.
    if profile is not None:
        if active is not None:
            profile['reduced_fits']+=1
            profile['rows_saved']+=mask.size-len(active)-1
        if failed:profile['numerical_fit_failures']+=1
        kind='color' if color_eval is not None else 'layer' if layer_eval is not None else 'shape-shadow'
        profile['fit_calls']+=1;profile['full_predictions']+=full;profile['partial_predictions']+=partial
        profile['jacobian_calls']+=jac_calls;profile['preparation_seconds']+=preparation
        profile[kind+'_calls']+=1;profile[kind+'_seconds']+=time.perf_counter()-tick
    return candidate,gain,evals


def fit_limit(misses,base):
    """Use only the current local solve history, never elapsed time or CPU load."""
    if misses<2:return base
    if misses>=3 and misses%2:return 0
    return max(4,base//2)


def expensive_geometry(block,model):
    """Only blur-bearing shadows cause a new isolated geometry process."""
    if block.color_key is not None:return False
    if block.paths[0][0]=='layers':return False
    return any(s['geometry'][2]>0 for s in model['shadows'])


def robust_step(residual,jac):
    """IRLS on a small damped normal system, in normalized coordinates."""
    weights=1/np.hypot(1.,255.*residual)
    weighted=jac.T*weights
    gram=weighted@jac
    damping=max(1e-10,float(np.trace(gram))*1e-5)
    gram.flat[::len(gram)+1]+=damping
    return np.linalg.solve(gram,-(weighted@residual))


def scalar_step(residual,column,lo,hi):
    """One bounded IRLS step for a single normalized stop position."""
    weight=1/np.hypot(1.,255.*residual)
    weighted=column*weight
    curvature=float(weighted@column)
    if not np.isfinite(curvature) or curvature<=1e-18:return 0.
    step=-float(weighted@residual)/curvature
    return max(lo,min(hi,step)) if np.isfinite(step) else 0.


def axis_data(model,target,frame):
    """Signed errors over scanlines of a uniform-opacity linear top layer."""
    if not model['layers']:return None
    layer=model['layers'][0]
    if layer['type']!='linear':return None
    angle=layer['geometry'][0]%360
    stops=layer['stops']
    if angle not in (0,90,180,270) or len({c[3] for _,c in stops})!=1:return None
    h,w=target.shape[:2]
    vertical=angle in (0,180)
    n=h if vertical else w
    bw=model['border']['width']
    if n<12 or n>512 or n-2*bw<8:return None
    obj=objective(target)
    if obj is None:
        delta=np.asarray(target[...,:3],dtype=np.int16)-frame[...,:3]
    else:
        delta=obj.observed_rgb-obj.composite(frame)[...,:3]
        delta[~obj.valid]=0
    # Error change for a one-byte increase or decrease, excluding masked pixels.
    valid=True if obj is None else obj.valid[...,None]
    axis=1 if vertical else 0
    pos=np.sum((delta>0)&valid,axis=axis)
    neg=np.sum((delta<0)&valid,axis=axis)
    total=(w if vertical else h) if obj is None else valid.sum(axis=axis)
    t=(np.arange(n)+.5-bw)/(n-2*bw)
    if angle in (0,270):t=1-t
    knots=np.array([p for p,c in stops],float)
    colors=np.array([c[:3] for p,c in stops],float)*(stops[0][1][3]/255)
    return 100*t,knots,colors,2*pos-total,2*neg-total,stops,np.broadcast_to(total,pos.shape)


def axis_move(data,block,radius):
    """Predict quantized color threshold crossings. Only GTK can accept."""
    if data is None or block.linked:return None
    t,knots,colors,up,down,stops,support=data
    j=block.paths[0][3]
    if np.any(np.diff(knots)==0):return None
    lo,hi=block.limits[0]
    width=min(radius*(hi-lo),3.)
    probes=knots[j]+width*np.array([0.,-.125,.125,-.25,.25,-.5,.5,-.75,.75,-1.,1.])
    probes=np.clip(probes,lo,hi)
    # Piecewise linear weights for the selected stop, with endpoint padding.
    a=max(0,j-1);b=min(len(knots)-1,j+1)
    active=(t>=knots[a] if a!=j else True)&(t<=knots[b] if b!=j else True)
    if not np.any(active):return None
    u=t[active][None,:]
    left=np.maximum(0,(probes[:,None]-u)/(probes[:,None]-knots[a])) if a!=j else np.zeros((len(probes),u.size))
    right=np.maximum(0,(u-probes[:,None])/(knots[b]-probes[:,None])) if b!=j else np.zeros_like(left)
    center=1-left-right
    values=left[:,:,None]*colors[a]+right[:,:,None]*colors[b]+center[:,:,None]*colors[j]
    # Choose the channels independently at each position. The score for
    # a one-unit crossing is exact for an additive perturbation. For larger
    # changes charge extra crossings conservatively, then verify natively.
    original=np.asarray(stops[j][1][:3])
    options=np.clip(original+np.array([0,-1,1,-2,2])[:,None],0,255)
    rounded=np.floor(values[0]+.5)
    shifts=(options-original)*(stops[j][1][3]/255.)
    predicted=values[:,None,:,:]+center[:,None,:,None]*shifts[None,:,None,:]
    change=np.floor(predicted+.5)-rounded
    gains=np.where(change>0,up[active],np.where(change<0,down[active],0))
    penalty=np.maximum(0,np.abs(change)-1)
    score=(gains-penalty*support[active]).sum(axis=2)
    k=int(score.max(axis=1).sum(axis=1).argmax())
    channels=score[k].argmax(axis=0)
    if score[k].max(axis=0).sum()<=0:return None
    return np.array([(probes[k]-lo)/(hi-lo)]), options[channels,np.arange(3)].astype(int).tolist()


def optimize(native,target,start,budget,method,seed,*,max_rounds=24,time_limit=None,stop_mae=0.0,cost_aware=False,blocked_css=()):
    """Fixed structure; native budget includes start frame and rejected pairs.
    Both arms share the same starting model, seed, block order and cap.
    A time limit is checked at candidate boundaries (one iteration may overrun).
    """
    if method not in ('poll','trust') or budget<native.cost:raise ValueError('optimization parameters')
    h,w=target.shape[:2];begin=native.physical;clock=time.perf_counter();model=deepcopy(start)
    if emit(model) in blocked_css:raise ValueError('quarantined local anchor')
    frame=native.frame(model,w,h);best=l1(target,frame);size=target.size
    initial=best;seen={emit(model),*blocked_css};history=[dict(physical=native.physical-begin,seconds=time.perf_counter()-clock,l1=best)]
    probes=[];radii={};profile=Counter();analytical=0;duplicates=0;fallback=0;rejections=0;attempts=0;rounds=0
    rng=np.random.default_rng(seed);stale=0;stop='round-limit'
    def remaining():return native.physical-begin+native.cost<=budget
    def elapsed():return time.perf_counter()-clock
    misses=Counter();anchor_cache=[];columns={};scan=[]
    for sweep in range(max_rounds):
        rounds=sweep+1
        if best/size<=stop_mae:stop='target';break
        if not remaining():stop='budget';break
        if time_limit is not None and elapsed()>=time_limit:stop='time';break
        by_name={b.name:b for b in blocks(model)}
        names=list(by_name);order=rng.permutation(len(names));round_best=best;failed_shape=False
        for index in order:
            if not remaining() or (time_limit is not None and elapsed()>=time_limit) or best/size<=stop_mae:break
            # Stop-position bounds depend on current neighboring stops.
            b=by_name.get(names[index])
            if b is None:continue
            radius=radii.get(b.name,.10);x=b.vector(model)
            # Once a native shape trial has failed, spend the rest of the
            # sweep on paint. Every fourth sweep is exempt. Success restores
            # eligibility immediately, and shuffled order rotates first pick.
            if method=='trust' and failed_shape and (seed+sweep)%4 and expensive_geometry(b,model):
                count('geometry_thinned')
                continue
            candidate=None;predicted=None;guided=False
            if method=='trust' and b.name.startswith('layer0-stop') and (seed+sweep)%4!=0 and (len(model['layers'][0]['stops'])==5 or stale>=2):
                if not scan:scan.append(axis_data(model,target,frame))
                move=axis_move(scan[0],b,radius)
                if move is not None:
                    position,rgb=move
                    proposal=b.apply(model,position,True)
                    stop=proposal['layers'][0]['stops'][b.paths[0][3]]
                    stop[1]=rgb+[stop[1][3]]
                    if emit(proposal) not in seen:
                        candidate=proposal;guided=True
                        count('axis_proposals')
            if method=='trust' and not guided:
                base_limit=8 if cost_aware and h*w>=2048 and len(x)>=8 else 12
                nfev=fit_limit(misses[b.name],base_limit)
                misses[b.name]+=1
                # Keep regular full visits and unfiltered coordinate exploration.
                slow=expensive_geometry(b,model)
                if slow and stale>=1 and (seed+sweep)%3 and nfev:
                    nfev=0
                    count('fit_pause')
                if nfev:
                    if nfev<base_limit:profile['short_fits']+=1
                    cand,predicted,ne=fit_block(model,b,target,frame,radius,max_nfev=nfev,profile=profile,_anchor_cache=anchor_cache,
                        _columns=columns,
                        _compact=(stale>0 and misses[b.name]%3==2),
                        _scalar=(len(x)==1 and misses[b.name]%3==2))
                    analytical+=ne
                    if predicted>1e-8 and emit(cand) not in seen:
                        candidate=cand
                else:
                    profile['poll_only']+=1
            if candidate is None:
                if method=='trust' and expensive_geometry(b,model) and (sweep+seed)%3:
                    # No useful projected fit. Keep periodic unscreened probes
                    # to recover if the analytical prediction is misleading.
                    count('geometry_deferred')
                    radii[b.name]=max(.002,radius*.7)
                    continue
                if method=='trust':fallback+=1
                # Deterministic random ordering of all signed coordinate moves;
                # one new proposal per block visit, so both policies get the same native cap.
                for direction in rng.permutation(2*len(x)):
                    y=x.copy();j=direction//2;y[j]=np.clip(y[j]+radius*(1 if direction%2 else -1),0,1)
                    cand=b.apply(model,y,True)
                    if emit(cand) not in seen:
                        candidate=cand;predicted=None;break
                    duplicates+=1
            if candidate is None:
                radii[b.name]=max(.002,radius/2);continue
            css=emit(candidate);seen.add(css);attempts+=1
            try: new_frame=native.frame(candidate,w,h)
            except Rejected as ex:
                rejections+=1;radii[b.name]=max(.002,radius/2)
                probes.append(dict(block=b.name,physical=native.physical-begin,seconds=elapsed(),rejected=str(ex),css_sha256=sha(css.encode())))
                continue
            score=l1(target,new_frame);actual=(best-score)/size
            measured_at=elapsed();late=time_limit is not None and measured_at>time_limit
            accept=score<best and not late
            rho=actual/predicted if predicted is not None and predicted>1e-8 else None
            probes.append(dict(block=b.name,physical=native.physical-begin,seconds=measured_at,l1=score,predicted_gain=predicted,late=late,
                               actual_gain=actual,rho=rho,accepted=accept,css_sha256=sha(css.encode())))
            if method=='trust' and expensive_geometry(b,model):
                failed_shape=not accept
            if accept:
                failed_shape=False
                # A changed native anchor invalidates all stale-block evidence.
                if guided:count('axis_wins')
                misses.clear();anchor_cache.clear();columns.clear();scan.clear()
                if predicted is not None:profile['fit_improvements']+=1
                model,frame,best=candidate,new_frame,score
                if "-stop" in b.name:by_name={item.name:item for item in blocks(model)}
                history.append(dict(physical=native.physical-begin,seconds=measured_at,l1=best))
            if late:break
            # Native rejection always shrinks trust radius. Accepted inaccurate predictions also shrink.
            if method=='trust' and rho is not None:
                radii[b.name]=max(.002,radius/2) if rho<.25 else min(.25,radius*1.5) if rho>.75 else radius
            elif accept:radii[b.name]=min(.25,radius*1.15)
            else:radii[b.name]=max(.002,radius*.7)
        stale=stale+1 if best==round_best else 0
        if stale>=5 and all(v<=.004 for v in radii.values()):stop='stagnation';break
    if best/size<=stop_mae:stop='target'
    elif not remaining():stop='budget'
    elif time_limit is not None and elapsed()>=time_limit:stop='time'
    return dict(method=method,initial_l1=initial,final_l1=best,initial_mae=initial/size,mae=best/size,
                physical=native.physical-begin,seconds=elapsed(),analytical_evaluations=analytical,
                duplicate_skips=duplicates,native_rejections=rejections,proposals=attempts,fallbacks=fallback,rounds=rounds,
                stop=stop,history=history,probes=probes,profile=dict(profile),model=model,css_sha256=sha(emit(model).encode()),frame_sha256=sha(frame.tobytes())),frame
