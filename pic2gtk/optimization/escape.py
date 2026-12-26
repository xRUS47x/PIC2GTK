"""Bounded deterministic basin search with native-qualified, globally unique CSS.
Existing P1/P31 inference is not modified. Every escape proposal passes the
same full-image measure function. Surrogate merit orders probes, never wins.
"""
from pic2gtk.core.timing import stage,count
from pic2gtk.optimization.optimize import expensive_geometry

from copy import deepcopy
from collections import Counter
import warnings
import numpy as np
from pic2gtk.core.integrity import sha
from pic2gtk.core.models import emit
from pic2gtk.optimization.parameters import blocks
from pic2gtk.optimization.fit_cache import fit_cached as fit_block
from pic2gtk.reconstruction.infer import structure,edits,shortlist,positions
from pic2gtk.rendering.forward import render

STALE_TRIGGER=256
MAX_EMPTY=16
# One cycle keeps a local basin alive; other cycles revisit near-best parents.
RADII=(.004,.012,.035,.08,.002,.006,.02,.055)
def alternate(near,incumbent,seed,cycle):
    """Rotate through different near-best structures, never replace the record."""
    origin=structure(incumbent.model)
    groups={}
    for member in near:
        key=structure(member.model)
        if key!=origin:
            groups.setdefault(key,[]).append(member)
    if not groups:
        return near[(seed+cycle)%len(near)] if near else incumbent
    index=(seed+cycle)%len(groups)
    group=list(groups.values())[index]
    return group[(cycle//len(groups)+seed//len(groups))%len(group)]


class Escape:
    def __init__(self,seed,saved=None,session=None):
        self.seed=seed
        self.active=False;self.rounds=0;self.spent=0;self.gain=0
        self.empty=0;self.stale=0;self.anchor=None;self.proposals=0
        self.duplicates=0;self.fit_failures=0;self.moves=Counter()
        self.start_physical=None;self.start_l1=None;self.start_seen=None
        self.radius_index=0;self.radius_spent=[0]*len(RADII);self.radius_gain=[0]*len(RADII);self.radius_visits=[0]*len(RADII)
        if saved:
            for k in ('active','rounds','spent','gain','empty','stale','proposals','duplicates','fit_failures','start_physical','start_l1','start_seen','radius_index','radius_spent','radius_gain','radius_visits'):
                setattr(self,k,saved[k])
            self.moves=Counter(saved['moves'])
            self.anchor=session.member(saved['anchor']) if saved['anchor'] is not None else None
    def snapshot(self):
        from pic2gtk.storage.state import member_out
        return dict(active=self.active,rounds=self.rounds,spent=self.spent,gain=self.gain,empty=self.empty,stale=self.stale,
                    anchor=member_out(self.anchor),proposals=self.proposals,duplicates=self.duplicates,fit_failures=self.fit_failures,
                    moves=dict(self.moves),start_physical=self.start_physical,start_l1=self.start_l1,start_seen=self.start_seen,
                    radius_index=self.radius_index,radius_spent=self.radius_spent,radius_gain=self.radius_gain,radius_visits=self.radius_visits)
    def activate(self,physical,l1,seen_count):
        if not self.active:
            self.active=True;self.start_physical=physical;self.start_l1=l1;self.start_seen=seen_count
    @stage("proposals")
    def dispatch(self,e,geometry,best,beam,archive,seen,ready,used,measure,record,add_analytical,room,mathematical=None,structural_timer=None,peer=None,prepare=None,cost_aware=False):
        """One bounded basin grant. No repeats, no implicit new native budget.
        The local anchor may be worse than the global winner; it is measured.
        Cycles use fine-coordinate, trust, and structural basin changes.
        """
        i=self.rounds;self.rounds+=1;tick=used();old=best().l1
        rng=np.random.default_rng(np.random.SeedSequence([self.seed,i,3201]))
        step=i%8
        if step==0:
            cycle=i//8
            if cycle<len(RADII):self.radius_index=cycle
            elif cycle%3==0:
                # Reserve regular exploration, even where an early radius
                # had a lucky record. Choose least tested physical scale.
                self.radius_index=min(range(len(RADII)),key=lambda k:(self.radius_visits[k],self.radius_spent[k],k))
            elif self.stale>=64:
                # Repeated no-record cycles deliberately broaden the basin.
                self.radius_index=max(range(len(RADII)),key=lambda k:(RADII[k]/(1+self.radius_visits[k]//8),-self.radius_spent[k],-k))
            else:
                self.radius_index=max(range(len(RADII)),key=lambda k:((self.radius_gain[k]+1)/(self.radius_spent[k]+128),-self.radius_visits[k],-k))
        radius=RADII[self.radius_index]
        if mathematical is not None:
            def math_measure(op,css,model,pred,parent,**kw):
                self.proposals+=1
                before=len(seen)
                try:return measure(op,css,model,pred,parent,**kw)
                finally:
                    if len(seen)>before:self.moves['escape-'+op]+=1
                    else:self.duplicates+=1
            mathematical(math_measure)
        def structural_work():
            if peer:
                def peer_measure(op,css,model,pred,parent,**kw):
                    self.proposals+=1
                    q=measure(op,css,model,pred,parent,**kw)
                    self.moves[op]+=1
                    return q
                if peer(peer_measure,'escape-peer-incumbent'):self.anchor=best()
            incumbent=best()
            pool=sorted({m.css:m for m in [incumbent,*beam(),*archive]}.values(),key=lambda m:(m.l1,m.css))
            # Near-best alternatives retain a meaningful quality floor; one
            # alternate visit every cycle, with incumbent always available.
            if self.anchor is None or step==0:self.anchor=incumbent
            elif step==4:
                near=[m for m in pool if m.l1<=incumbent.l1+max(e.target.size//2,incumbent.l1//3)]
                self.anchor=alternate(near,incumbent,self.seed,i//8)
            def probe(parent,proposals,limit):
                fresh=[];local=set();fingerprints={}
                for op,m in proposals:
                    self.proposals+=1
                    css=emit(m)
                    if css in fingerprints:
                        self.duplicates+=1;continue
                    h=fingerprints[css]=sha(css.encode())
                    if h in seen or h in local:self.duplicates+=1;continue
                    local.add(h);fresh.append((op,m,css,h))
                rows,n=shortlist(e,fresh,seen,limit,anchor=(parent.model,parent.frame),prepared=True)
                add_analytical(n)
                measured=[]
                if prepare and ready():prepare(rows,min(len(rows),limit))
                parent_hash=sha(parent.css.encode()) if rows else None
                for _,op,css,m,pred in rows:
                    if not ready():break
                    if fingerprints[css] in seen:continue
                    q=measure(op,css,m,pred,parent_hash)
                    self.moves[op]+=1
                    if q is not None:record(q);measured.append(q)
                return measured
            def perturb(parent,amp):
                # Multi-block perturbations: bounded, seeded and projected.
                # Not a per-pixel search, not unbounded random restarts.
                for j in range(20):
                    m=deepcopy(parent.model);bs=list(blocks(m))
                    for idx in rng.choice(len(bs),size=min(len(bs),2+j%3),replace=False):
                        name=bs[int(idx)].name;b=next((x for x in blocks(m) if x.name==name),None)
                        if b is None:continue
                        x=np.clip(b.vector(m),0,1);k=int(rng.integers(len(x)));x[k]+=amp*(1 if rng.integers(2) else -1)
                        m=b.apply(m,x,True)
                    yield 'escape-shake',m
            # Structural moves can replace a poor layer even at max layer count:
            # remove it, then use a new residual layer in subsequent basin passes.
            if step in (0,4) and ready():
                parent=self.anchor
                if (i//8)%2==0:
                    rows=list(geometry.edit_proposals(parent.model,parent.frame) if geometry else edits(e,parent.model,parent.frame))
                    # sample diverse structures, limit full-image analytical cost
                    if len(rows)>64:rows=[rows[j] for j in sorted(rng.choice(len(rows),64,replace=False))]
                    props=[('escape-structure-'+op,m) for op,m in rows]
                else:props=[]
                props.extend(perturb(parent,max(radius,.025)))
                # Once the first multiscale calibration is over, explicitly
                # replace an optical layer at the ten-layer ceiling. All removal
                # residuals here are analytic hypotheses, not native evidence.
                if i>=64 and parent.model['layers'] and self.stale>=32:
                    m=deepcopy(parent.model);ls=m['layers'];j=int(rng.integers(len(ls)));ls.pop(j)
                    under=render(m,e.w,e.h);residual=e.y-under
                    for kind,g in list(e.geometries(residual))[:4]:
                        for n in (2,3):
                            layer=e.layer(kind,g,positions(kind,n),m['radius'],under=under,border=m['border']['width'])
                            cand=deepcopy(m);cand['layers'].insert(0,layer)
                            props.append(('escape-rebuild',cand))
                    if geometry:
                        # Crop-aware residual hypotheses are lifted by protected
                        # P31 code; keep full native measurement mandatory.
                        approx=render(m,e.w,e.h,quantized=True)
                        for op,cand in geometry.edits(m,approx):
                            if op=='alpha-add-radial':props.append(('escape-rebuild-alpha',cand))
                            if len(props)>=110:break
                candidates=probe(parent,props,8)
                # Explore a bounded worse basin, not just immediate winners.
                if candidates:
                    q=min(candidates,key=lambda m:(m.l1,m.css))
                    if q.l1<=parent.l1+max(e.target.size//2,parent.l1//4):self.anchor=q
            # Fine native block search. Signed moves include one-color-unit
            # perturbations; re-fit radii cycle and stale basins are not blacklisted.
            # A permutation is consumed once per pass at a fixed model.
            # Poll every block before revisiting one when the anchor is unchanged.
            prior=None;order=[]
            for j in range(12):
                if not ready() or not room():break
                parent=self.anchor;bs=list(blocks(parent.model))
                # Systematic cycling through every block, with stable seeded order.
                if prior is not parent or not order:
                    order=list(rng.permutation(len(bs)))
                    prior=parent
                b=bs[int(order.pop())]
                x=np.clip(b.vector(parent.model),0,1)
                amp=radius if step%2==0 else max(.002,radius/2)
                props=[]
                # Bound cost even on large images; poll at most six coordinates.
                inds=rng.permutation(len(x))[:6]
                for k in inds:
                    for direction in (-1,1):
                        y=x.copy()
                        delta=max(amp,1/255) if b.color_key is not None else amp
                        y[k]+=direction*delta
                        props.append(('escape-poll',b.apply(parent.model,y,True)))
                # During persistent stagnation preserve signed native polls
                # and the first trust step. Periodically restore full effort.
                reduce_fit=self.stale>=3 and step not in (0,4)
                if j%3==0 and (not reduce_fit or j in (0,6)):
                    try:
                        with warnings.catch_warnings():
                            warnings.simplefilter('error',RuntimeWarning)
                            m,_,n=fit_block(parent.model,b,e.target,parent.frame,max(.002,amp),max_nfev=4 if reduce_fit else 6 if cost_aware and e.w*e.h>=2048 and len(x)>=8 else 8)
                        add_analytical(n);props.append(('escape-trust',m))
                    except (RuntimeWarning,ValueError,FloatingPointError,np.linalg.LinAlgError):
                        self.fit_failures+=1
                if j==11 and self.anchor.l1>=old:props.extend(perturb(parent,max(.008,amp)))
                # Each candidate may need a fresh shadow process. Explore both
                # signs and trust candidates analytically, then limit native
                # fan-out when no record has improved for several dispatches.
                limit=4
                if self.stale>=2 and step not in (0,4) and expensive_geometry(b,parent.model):
                    limit=1 if self.stale>=5 else 2
                    count('geometry_thinned')
                candidates=probe(parent,props,limit)
                if candidates:
                    q=min(candidates,key=lambda m:(m.l1,m.css))
                    if q.l1<parent.l1:self.anchor=q
        if structural_timer is not None:structural_timer(structural_work,best,used)
        else:structural_work()
        delta=used()-tick;gain=old-best().l1
        self.spent+=delta;self.gain+=gain
        self.radius_spent[self.radius_index]+=delta;self.radius_gain[self.radius_index]+=gain;self.radius_visits[self.radius_index]+=1
        self.empty=self.empty+1 if delta==0 else 0
        self.stale=self.stale+1 if gain==0 else 0
        if gain:self.anchor=best()
        return delta,gain
