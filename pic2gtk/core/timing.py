"""Low-overhead exclusive wall-time instrumentation for one search owner.

No timing enters checkpoint policy or native acceptance. Nested categories are
exclusive (not additive inclusive spans). SQLite snapshots are discretionary
telemetry, never a source of physical-budget truth.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
from time import perf_counter_ns

CURRENT=ContextVar('pic2gtk_pipeline',default=None)
STAGES=('other','load_resume','proposals','css','fingerprints','math_fit',
        'surrogate','exporter','gtk_draw','native_check','objective','checkpoint',
        'serialize','db_open','db_lock','db_work','db_commit','peer','presentation',
        'native_replay')
LEGACY_STAGES=STAGES
STAGES+=('fit_lookup','fit_reuse','fit_residual','fit_jacobian','fit_solver')
P6_STAGES=STAGES
STAGES+=('gtk_start','gtk_css','gtk_paint','gtk_pixels','gtk_transport')
P8_STAGES=STAGES
COUNTERS=('geometry_new','geometry_return','geometry_cold','geometry_strict','geometry_hit','geometry_retry','geometry_deferred','scalar_steps')
P9_STAGES=STAGES+COUNTERS
COUNTERS+=('jac_reuse','compact_solve','residual_stop','fit_pause')
P10_STAGES=STAGES+COUNTERS
COUNTERS+=('pool_promotions','geometry_thinned','axis_proposals','axis_wins')
STAGES+=COUNTERS

def count(event):
    p=CURRENT.get()
    if p is not None:p.calls[event]=p.calls.get(event,0)+1

SCHEMA='rc517-pipeline-v1'

class Pipeline:
    def __init__(self):
        self.stages={};self.calls={};self.stack=['other'];self.tick=perf_counter_ns()
        self.base={};self.start_physical=0;self.last=0;self.identity=None
    def _time(self):
        t=perf_counter_ns();k=self.stack[-1]
        self.stages[k]=self.stages.get(k,0)+t-self.tick;self.tick=t
    def split_child(self,durations):
        # Reassign only time inside this wait. Never add child time twice.
        if self.stack[-1]!='gtk_transport':return
        elapsed=perf_counter_ns()-self.tick
        if sum(durations)>elapsed:return
        self.tick+=sum(durations)
        for key,ns in zip(('gtk_css','gtk_paint','gtk_pixels'),durations):
            self.stages[key]=self.stages.get(key,0)+ns
            self.calls[key]=self.calls.get(key,0)+1
    def enter(self,k):
        self._time();self.stack.append(k);self.calls[k]=self.calls.get(k,0)+1
    def exit(self):
        self._time();self.stack.pop()
    def bind(self,jid,idx,physical,base):
        self.identity=(jid,idx);self.start_physical=physical;self.base=valid(base,physical) if base is not None else {}
    def snapshot(self,jid,idx,physical,force=False):
        if self.identity!=(jid,idx):return None
        if not force and perf_counter_ns()-self.last<2_000_000_000:return None
        self._time();self.last=self.tick
        stages={k:self.base.get('ns',{}).get(k,0)+self.stages.get(k,0) for k in STAGES}
        calls={k:self.base.get('calls',{}).get(k,0)+self.calls.get(k,0) for k in STAGES}
        return dict(schema=SCHEMA,physical=physical,covered=self.base.get('covered',0)+physical-self.start_physical,
                    ns=stages,calls=calls,total_ns=sum(stages.values()))

@contextmanager
def collect(enabled=True):
    p=Pipeline() if enabled else None;token=CURRENT.set(p)
    try:yield p
    finally:CURRENT.reset(token)

@contextmanager
def span(k):
    p=CURRENT.get()
    if p is None:yield;return
    p.enter(k)
    try:yield
    finally:p.exit()

def stage(k):
    def decorate(fn):
        @wraps(fn)
        def timed(*args,**kw):
            p=CURRENT.get()
            if p is None:return fn(*args,**kw)
            p.enter(k)
            try:return fn(*args,**kw)
            finally:p.exit()
        return timed
    return decorate

def valid(data,physical):
    from pic2gtk.core.integrity import require
    require(set(data)=={'schema','physical','covered','ns','calls','total_ns'} and data['schema']==SCHEMA,'pipeline schema')
    require(type(data['physical']) is int and type(data['covered']) is int and 0<=data['covered']<=data['physical']<=physical,'pipeline coverage')
    if any(all(set(data[k])==set(old) for k in ('ns','calls')) for old in (LEGACY_STAGES,P6_STAGES,P8_STAGES,P9_STAGES,P10_STAGES)):
        data={**data,**{k:{s:data[k].get(s,0) for s in STAGES} for k in ('ns','calls')}}
    for k in ('ns','calls'):
        require(set(data[k])==set(STAGES) and all(type(v) is int and 0<=v<=10**20 for v in data[k].values()),'pipeline counters')
    require(type(data['total_ns']) is int and data['total_ns']==sum(data['ns'].values()),'pipeline wall-time accounting')
    return data

def summary(rows,physical):
    agg={k:0 for k in STAGES};calls=agg.copy();covered=0;reported=0
    for data,cap in rows:
        data=valid(data,cap);covered+=data['covered'];reported+=data['physical']
        for k in STAGES:agg[k]+=data['ns'][k];calls[k]+=data['calls'][k]
    total=sum(agg.values())
    return dict(schema=SCHEMA,covered=covered,physical=physical,reported_physical=reported,
                seconds=total/1e9,events={k:calls[k] for k in COUNTERS},stages=[dict(stage=k,seconds=agg[k]/1e9,calls=calls[k],
                percent=100*agg[k]/total if total else 0) for k in sorted(STAGES,key=lambda k:-agg[k]) if agg[k]])
