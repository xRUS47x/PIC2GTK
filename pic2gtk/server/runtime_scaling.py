"""Conservative online A/B worker control; no search-state or budget mutation."""
import time,threading
from collections import deque

class Controller:
    def __init__(self,limit,physical=None):
        self.limit=limit;self.physical=physical or limit
        self.job=None;self.cap=None;self.samples=deque();self.trial=None
        self.cooldown=0;self.direction=-1;self.events=deque(maxlen=32)

    def event(self,kind,now,**kw):
        self.events.append(dict(kind=kind,at=round(now,2),**kw))

    def reset(self):
        self.job=None;self.cap=None;self.samples.clear();self.trial=None;self.cooldown=0

    def step(self,now,rows,scale=False):
        # A probe is invalidated on competition, a manual command, pause or tail.
        r=rows[0] if len(rows)==1 and not scale else None
        eligible=r and r['mode']=='auto' and r['desired']=='run' and r['depth'] is None and r['cooperative']!='pioneer' and r['budget']-r['physical']>=max(32768,4096*r['worker_limit'])
        if not eligible or r['id']!=self.job or r['worker_limit']!=self.cap:
            rollback=None
            if self.trial:
                match=next((x for x in rows if x['id']==self.job and x['mode']=='auto' and x['desired']=='run' and x['worker_limit']==self.cap),None)
                if match:
                    rollback=(self.job,self.cap,self.trial['base']);self.event('aborted',now,job=self.job,workers=self.trial['base'])
            self.reset()
            if rollback:return rollback
            if not eligible:return
            self.job=r['id'];self.cap=r['worker_limit'];self.cooldown=now+5
            self.direction=-1 if self.cap>=self.physical else 1
        if self.trial and now>=self.trial['expires']:
            old=self.cap;self.cap=self.trial['base'];self.trial=None
            self.samples.clear();self.cooldown=now+60;self.direction*=-1
            self.event('timeout',now,job=self.job,workers=self.cap)
            return self.job,old,self.cap
        if r['running']!=self.cap:
            self.samples.clear();return
        if self.samples and (now-self.samples[-1][0]>8 or r['physical']<self.samples[-1][1]):
            self.samples.clear()
        if now<self.cooldown:return
        self.samples.append((now,r['physical'],r['l1']))
        if now-self.samples[0][0]<20:return
        start=self.samples[0];dt=now-start[0];work=r['physical']-start[1]
        self.samples.clear()
        if work<2048:return
        rate=work/dt
        gain=max(0,start[2]-r['l1'])/dt if start[2] is not None and r['l1'] is not None else 0
        if self.trial:
            t=self.trial;self.trial=None
            good=rate>=1.08*t['rate'] and (t['gain']==0 or gain>=.75*t['gain'])
            self.event('accepted' if good else 'rejected',now,job=self.job,base=t['base'],trial=self.cap,base_rate=round(t['rate'],2),trial_rate=round(rate,2),base_gain=t['gain'],trial_gain=gain)
            self.cooldown=now+60;self.direction*=-1
            if not good:
                old=self.cap;self.cap=t['base'];return self.job,old,self.cap
            return
        maxcap=min(self.limit,r['running']+r['queued'],r['chains'])
        candidate=max(1,min(maxcap,self.cap+self.direction*max(1,self.cap//4)))
        if candidate==self.cap:
            self.direction*=-1
            candidate=max(1,min(maxcap,self.cap+self.direction*max(1,self.cap//4)))
        if candidate==self.cap:return
        old=self.cap;self.cap=candidate;self.trial=dict(base=old,rate=rate,gain=gain,expires=now+90)
        self.cooldown=now+5
        self.event('probe',now,job=self.job,base=old,trial=candidate,base_rate=round(rate,2),base_gain=gain)
        return self.job,old,candidate

class Observation:
    def __init__(self):
        self.last={};self.stats={};self.history={};self.lock=threading.Lock()
    def update(self,now,rows):
        with self.lock:
            for r in rows:
                jid=r['id'];p=r['physical'];active=r['running']>0
                prev=self.last.get(jid);stats=self.stats.setdefault(jid,[0,0.])
                h=self.history.setdefault(jid,deque())
                if prev and active and prev[2] and 0<now-prev[0]<=8 and p>=prev[1]:
                    stats[0]+=p-prev[1];stats[1]+=now-prev[0]
                    if prev[3]!=r['running']:h.clear()
                    h.append((now,p))
                    while len(h)>2 and now-h[0][0]>30:h.popleft()
                else:h.clear()
                self.last[jid]=(now,p,active,r['running'])
            ids={r['id'] for r in rows}
            for jid in list(self.last):
                if jid not in ids:self.last.pop(jid);self.history[jid].clear()
            while len(self.stats)>200:
                jid=next(iter(self.stats));self.stats.pop(jid);self.history.pop(jid,None);self.last.pop(jid,None)
    def get(self,jid):
        with self.lock:
            total,sec=self.stats.get(jid,(0,0.));h=self.history.get(jid,[])
            dt=h[-1][0]-h[0][0] if len(h)>1 else 0
            return dict(observed_physical=total,observed_seconds=sec,average=total/sec if sec else None,rate=(h[-1][1]-h[0][1])/dt if dt>=5 else None,window=dt)

class Supervisor:
    def __init__(self,server):
        self.server=server;self.observation=Observation();self.stop=threading.Event()
        p=server.performance or {};self.control=Controller(server.worker_limit,p.get('topology',{}).get('physical'))
        self.thread=None;self.control_lock=threading.Lock()
    def start(self):
        self.thread=threading.Thread(target=self.loop,name='rc519-runtime-scaling',daemon=True);self.thread.start()
    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(5)
    def loop(self):
        s=self.server
        while not self.stop.wait(2):
            try:
                rows,scales=s.store.execution_rows(s.pool.info);now=time.monotonic()
                self.observation.update(now,rows)
                if s.settings['workers']!='auto':continue
                with self.control_lock:action=self.control.step(now,rows,scales)
                if action:
                    jid,old,new=action
                    with s.mutations:
                        changed=s.store.set_worker_limit(jid,s.pool.info,new,expected=old)
                    if changed:
                        print('RC519_RUNTIME_SCALE',jid,old,new,flush=True)
                        s.ensure_workers(new)
                    else:
                        with self.control_lock:self.control.reset()
            except Exception as exc:
                with self.control_lock:self.control.reset()
                print('RC519_RUNTIME_SCALE_ERROR',str(exc),flush=True)
    def detail(self,jid):
        with self.control_lock:events=[e for e in self.control.events if e['job']==jid]
        return dict(runtime_observation=self.observation.get(jid),runtime_scaling=events)
