"""Explicit, JSON-only checkpoints at complete P2 scheduler grants.
No executable serialization and no native pointer or solver stack in a checkpoint.
"""
from collections import Counter
from pic2gtk.core.integrity import require,sha,encode
from pic2gtk.core.models import emit,validate
from pic2gtk.storage.frame_codec import pack_frame, unpack_frame
from pic2gtk.optimization.optimize import l1
from pic2gtk.reconstruction.overlay import target_identity

from pic2gtk.core.limits import MAX_BUDGET
SCHEMA='p3-search-state-v1'

class Paused(Exception):
    """The caller has durably saved a full boundary and requested a stop."""

class Trace:
    """Keep the count and last event, not millions of losing probes."""
    def __init__(self,n=0): self.n=n;self.last=None
    def __len__(self):return self.n
    def append(self,x):self.n+=1;self.last=x
    def __getitem__(self,i):
        if i!=-1 or self.last is None:raise IndexError(i)
        return self.last

class Seen(set):
    """Exact CSS fingerprints; persist new keys transactionally with state."""
    def __init__(self,items=()):
        super().__init__(items);self.pending=set();self.xor=0
        for h in self:self.xor^=int(h,16)
    def add(self,h):
        if h not in self:super().add(h);self.pending.add(h);self.xor^=int(h,16)
    def update(self,items):
        for h in items:self.add(h)
    def committed(self):self.pending.clear()


def member_out(p):
    if p is None:return None
    return dict(model=p.model,frame=pack_frame(p.frame),l1=p.l1,css_sha256=sha(p.css.encode()),serial=p.serial)


def member_in(r,target):
    from pic2gtk.reconstruction.search import Member
    validate(r['model']);css=emit(r['model']);f=unpack_frame(r['frame'])
    require(f.shape==target.shape and l1(target,f)==r['l1'] and sha(css.encode())==r['css_sha256'],'checkpoint member integrity')
    require(type(r['serial']) is int and r['serial']>=0,'checkpoint member serial')
    return Member(r['model'],f,r['l1'],css,r['serial'])


class Session:
    """Callback owns durable publication; pause raises only AFTER commit."""
    def __init__(self,target,seen=(),saved=None,commit=None,warm=None,peer=None,cost_aware=False,dynamic_budget=False):
        self.target=target;self.target_sha256=target_identity(target);self.saved=saved;self.commit=commit or (lambda state,seen:None);self.warm=warm;self.peer=peer;self.cost_aware=cost_aware;self.dynamic_budget=dynamic_budget
        self.seen=Seen(seen)
        self.peer_blocked={emit(r['expected']['model']) for r in saved['policy'].get('peer_rejected',[])} if saved else set()
        if saved:
            require(saved['schema']==SCHEMA and saved['target_sha256']==self.target_sha256 and saved['shape']==list(target.shape),'checkpoint target identity')
            require(saved['seen_count']==len(self.seen) and saved['seen_xor']==f'{self.seen.xor:064x}','checkpoint seen count')
        self.events=Trace(saved['search']['event_count'] if saved else 0)
        self.dispatches=Trace(saved['policy']['dispatch_count'] if saved else 0)
        self.last=saved
    def member(self,r):return member_in(r,self.target)
    def boundary(self,search,policy):
        state=dict(schema=SCHEMA,target_sha256=self.target_sha256,shape=list(self.target.shape),seen_count=len(self.seen),seen_xor=f'{self.seen.xor:064x}',search=search,policy=policy)
        self.last=state
        cap=self.commit(state,self.seen)
        self.seen.committed()
        return cap
