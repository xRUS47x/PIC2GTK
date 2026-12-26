"""Portable, transactional job and winner store. No pickle or legacy execution.
SQLite is authoritative. A sealed dispatch and its new fingerprint rows commit together.
"""
from contextlib import contextmanager, closing
from pathlib import Path
import base64, io, json, re, sqlite3, stat, time, uuid, zlib
import numpy as np
from PIL import Image
from pic2gtk.core.integrity import require,sha,encode
from pic2gtk.core.timing import CURRENT,stage,span,valid as valid_pipeline,summary as pipeline_summary
from pic2gtk.core.models import emit,validate,qualify,import_css
from pic2gtk.export.compact import DEFAULT_SELECTOR, seed_and_selector, with_selector, check_presentation, selector_name, MAX_ATTEMPTS
from pic2gtk.export.border_shadow import check_border_variant, public_variant
from pic2gtk.export.recommendation import check_recommendation, public_recommendation, MAX_DIRECT_DRAWS
from pic2gtk.rendering.pixels import premultiply,png_bytes,diff_png,metrics
from pic2gtk.storage.frame_codec import pack_frame, unpack_frame
from pic2gtk.optimization.optimize import l1
from pic2gtk.reconstruction.overlay import bind, objective
from pic2gtk.storage.state import Session,Seen,member_in,MAX_BUDGET

from pic2gtk.core.paths import ROOT
VERSION=1
ACTIVE=('queued','running')
MAX_PNG=4*1024*1024
MAX_STATE=256*1024*1024
SCHEMA='''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS targets(hash TEXT PRIMARY KEY, target_key TEXT NOT NULL, w INTEGER NOT NULL,h INTEGER NOT NULL,png BLOB NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,name TEXT NOT NULL,target TEXT NOT NULL REFERENCES targets(hash),runtime TEXT NOT NULL,config TEXT NOT NULL,budget INTEGER NOT NULL,desired TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS chains(job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,idx INTEGER NOT NULL,seed INTEGER NOT NULL,cap INTEGER NOT NULL,status TEXT NOT NULL,owner TEXT,physical INTEGER NOT NULL DEFAULT 0,validation INTEGER NOT NULL DEFAULT 0,seconds REAL NOT NULL DEFAULT 0,l1 INTEGER,winner BLOB,winner_sha TEXT,checkpoint BLOB,checkpoint_sha TEXT,stop TEXT,error TEXT,commits INTEGER NOT NULL DEFAULT 0,seen_count INTEGER NOT NULL DEFAULT 0,updated REAL NOT NULL,PRIMARY KEY(job,idx)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS chain_queue ON chains(status,updated,job,idx);
CREATE TABLE IF NOT EXISTS seen(job TEXT NOT NULL,idx INTEGER NOT NULL,hash BLOB NOT NULL,PRIMARY KEY(job,idx,hash),FOREIGN KEY(job,idx) REFERENCES chains(job,idx) ON DELETE CASCADE) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS memory(target_key TEXT NOT NULL,runtime_key TEXT NOT NULL,target TEXT NOT NULL REFERENCES targets(hash),runtime TEXT NOT NULL,l1 INTEGER NOT NULL,winner BLOB NOT NULL,winner_sha TEXT NOT NULL,provenance TEXT NOT NULL,updated REAL NOT NULL,PRIMARY KEY(target_key,runtime_key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS scales(id TEXT PRIMARY KEY,job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,source BLOB NOT NULL,source_sha TEXT NOT NULL,w INTEGER NOT NULL,h INTEGER NOT NULL,reference TEXT REFERENCES targets(hash),status TEXT NOT NULL,owner TEXT,result BLOB,result_sha TEXT,error TEXT,created REAL NOT NULL,updated REAL NOT NULL) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS scale_queue ON scales(status,created);
CREATE TABLE IF NOT EXISTS pipeline_stats(job TEXT NOT NULL,idx INTEGER NOT NULL,profile TEXT NOT NULL,PRIMARY KEY(job,idx),FOREIGN KEY(job,idx) REFERENCES chains(job,idx) ON DELETE CASCADE) WITHOUT ROWID;
'''


def text(x):return encode(x).decode()
def now():return time.time()
@stage('serialize')
def sealed(x):
    raw=encode(x);require(len(raw)<=MAX_STATE,'checkpoint exceeds supported storage bound');return zlib.compress(raw,3),sha(raw)
@stage('serialize')
def unseal(blob,key):
    require(isinstance(blob,bytes) and isinstance(key,str),'missing sealed object');z=zlib.decompressobj();raw=z.decompress(blob,MAX_STATE+1)
    require(len(raw)<=MAX_STATE and z.eof and not z.unused_data and not z.unconsumed_tail and sha(raw)==key,'sealed object integrity')
    return json.loads(raw,parse_constant=lambda v:(_ for _ in ()).throw(ValueError('nonfinite JSON')))
def png_decode(raw):
    require(isinstance(raw,bytes) and 8<len(raw)<=MAX_PNG,'PNG: 4 MiB maximum')
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format=='PNG' and getattr(im,'n_frames',1)==1 and 2<=im.width<=512 and 2<=im.height<=512 and im.width*im.height<=65536,'PNG: single frame, 2..512 px, area <=65536')
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:frame=premultiply(im.convert('RGBA'))
    require(frame[...,3].any(),'PNG is fully transparent');return frame

def target_key(frame):return sha(encode(list(frame.shape))+frame.tobytes())
def dimensions(w,h):
    require(type(w) is int and type(h) is int and 2<=w<=512 and 2<=h<=512 and w*h<=65536,'size limit');return w,h

def allocation(total,count,cost):
    require(type(total) is int and type(count) is int and 1<=count<=32 and cost in (1,2) and total%cost==0 and total>=count*cost,'budget allocation')
    q,r=divmod(total//cost,count);return [(q+(i<r))*cost for i in range(count)]

def make_winner(target,member,canonical,mode,replayed=False):
    p=member_in(member,target);qualify(p.css)
    if mode=='canonical-pair':require(isinstance(canonical,str) and qualify(canonical),'missing canonical CSS')
    else:require(canonical is None and mode=='source-only','validation mode')
    v=dict(member=member,source_css=p.css,canonical_css=canonical,canonical_sha256=sha(canonical.encode()) if canonical else None,mode=mode,replayed=bool(replayed),metrics=metrics(np.asarray(target),p.frame))
    obj=objective(target)
    if obj is not None:v['overlay_metrics']=obj.report(p.frame)
    return v

def check_winner(winner,target,runtime):
    p=member_in(winner['member'],target);require(winner['source_css']==p.css and winner['mode']==runtime['mode'] and winner['metrics']==metrics(np.asarray(target),p.frame),'winner binding')
    obj=objective(target);require(winner.get('overlay_metrics')==(obj.report(p.frame) if obj is not None else None),'overlay winner binding')
    qualify(p.css);canonical=winner['canonical_css']
    if runtime['mode']=='canonical-pair':require(isinstance(canonical,str) and qualify(canonical) and winner['canonical_sha256']==sha(canonical.encode()),'canonical CSS integrity')
    else:require(canonical is None and winner['canonical_sha256'] is None,'source-only winner')
    require(type(winner['replayed']) is bool,'replay flag')
    if 'compact_draws' in winner:
        require(winner['replayed'] and type(winner['compact_draws']) is int and 0<=winner['compact_draws']<=2+3*(1+MAX_ATTEMPTS),'compact draw accounting')
    if winner.get('compact') is not None:
        require(winner.get('compact_draws',0)>=3 and check_presentation(winner['compact'],p.model,p.frame),'compact native proof binding')
    if winner.get('border_variant') is not None:check_border_variant(winner['border_variant'],winner,target,p.frame)
    if 'recommendation_draws' in winner:
        require(winner['replayed'] and type(winner['recommendation_draws']) is int
                and 0<=winner['recommendation_draws']<=MAX_DIRECT_DRAWS,'recommendation draw bounds')
    if 'recommendation_pair_draws' in winner:
        d=winner['recommendation_pair_draws']
        require(type(d) is int and 0<=d<=3*(2 if runtime['mode']=='canonical-pair' else 1),'recommendation replay count')
    if winner.get('recommendation') is not None:
        require(winner.get('recommendation_pair_draws')==len(winner['recommendation']['checks'])*(2 if runtime['mode']=='canonical-pair' else 1),'recommendation replay binding')
        require(winner.get('recommendation_draws',0)>=3 and check_recommendation(winner['recommendation'],winner,target,p.frame),'recommendation proof')
    return p


def check_database_path(path):
    """One lstat per entry: WAL/SHM may vanish concurrently. No symlinks,
    directories, devices or FIFOs; unlike exists()+is_file() this is not
    a check of two different directory states. Private project directory
    is still required; this is not a guard against hostile local renames.
    """
    for suffix in ('','-wal','-shm','-journal'):
        p=Path(str(path)+suffix)
        try:mode=p.lstat().st_mode
        except FileNotFoundError:continue
        require(stat.S_ISREG(mode),'unsafe database file: '+str(p))


class WinnerChanged(ValueError):
    pass

class Store:
    def __init__(self,path,mode='canonical-pair'):
        self.path=Path(path).absolute();self.mode=mode
        require(mode in ('canonical-pair','source-only'),'storage validation mode')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        require(self.path==self.path.resolve() and self.path.parent==self.path.parent.resolve(),'unsafe data path')
        check_database_path(self.path)
        with closing(self.connect()) as c:
            # Existing databases are already WAL. Avoid unnecessary mode
            # transitions while another worker is connecting or checkpointing.
            deadline=time.monotonic()+15
            while True:
                try:
                    if c.execute('PRAGMA journal_mode').fetchone()[0]!='wal':
                        require(c.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal','WAL mode required')
                    break
                except sqlite3.OperationalError as ex:
                    if getattr(ex,'sqlite_errorcode',0)&255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) or time.monotonic()>=deadline:raise
                    time.sleep(.025)
            v=c.execute('PRAGMA user_version').fetchone()[0];require(v in (0,VERSION),'unsupported database version')
            if v==0:
                c.execute('BEGIN IMMEDIATE')
                try:
                    # Recheck after the write lock; a peer may have just
                    # initialized the schema. No executescript implicit commit.
                    v=c.execute('PRAGMA user_version').fetchone()[0]
                    require(v in (0,VERSION),'unsupported database version')
                    if v==0:
                        require(not c.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone(),'refuse unrelated database')
                        for stmt in SCHEMA.split(';'):
                            if stmt.strip():c.execute(stmt)
                        c.execute("INSERT INTO meta VALUES('mode',?)",(mode,))
                        c.execute(f'PRAGMA user_version={VERSION}')
                    c.commit()
                except BaseException:c.rollback();raise
            require(c.execute("SELECT v FROM meta WHERE k='mode'").fetchone()[0]==mode,'cannot mix source-only and canonical data')
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pipeline_stats'").fetchone():
                c.execute("CREATE TABLE IF NOT EXISTS pipeline_stats(job TEXT NOT NULL,idx INTEGER NOT NULL,profile TEXT NOT NULL,PRIMARY KEY(job,idx),FOREIGN KEY(job,idx) REFERENCES chains(job,idx) ON DELETE CASCADE) WITHOUT ROWID")

    @stage('db_open')
    def connect(self):
        c=sqlite3.connect(self.path,timeout=30,isolation_level=None);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA busy_timeout=30000');return c
    @contextmanager
    def tx(self,write=False):
        with closing(self.connect()) as c:
            with span('db_lock' if write else 'db_open'):c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                with span('db_work'):yield c
                with span('db_commit'):c.commit()
            except BaseException:c.rollback();raise
    def _job(self,c,jid):
        r=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone();require(r is not None,'unknown job');return r
    def _chain(self,c,jid,idx):
        r=c.execute('SELECT * FROM chains WHERE job=? AND idx=?',(jid,idx)).fetchone();require(r is not None,'unknown chain');return r
    def _target(self,c,key):
        r=c.execute('SELECT * FROM targets WHERE hash=?',(key,)).fetchone();require(r is not None,'missing target');raw=bytes(r['png']);f=png_decode(raw)
        require(sha(raw)==key and target_key(f)==r['target_key'] and f.shape==(r['h'],r['w'],4),'target integrity');return raw,f
    def _job_target(self,c,j):
        raw,f=self._target(c,j['target']);return raw,bind(f,json.loads(j['config']).get('overlay'),png_decode)
    def _put_target(self,c,raw,f):
        key=sha(raw);h,w=f.shape[:2];c.execute('INSERT OR IGNORE INTO targets VALUES(?,?,?,?,?)',(key,target_key(f),w,h,raw));return key
    def create(self,raw,name,budget,chains,seed,runtime,*,reuse=False,remember=True,seed_css='',adaptive_math=False,output_selector='',overlay=None,cooperative=False,async_cooperation=False,cost_aware=False,quality_depth=False,dynamic_budget=False,worker_limit=None,worker_mode="manual",_recovery=None,initial_plan=None):
        f=png_decode(raw);require(runtime['mode']==self.mode,'runtime/store mismatch');cost=2 if self.mode=='canonical-pair' else 1
        require(type(budget) is int and 32<=budget<=MAX_BUDGET and type(chains) is int and 1<=chains<=32 and budget>=32*chains and type(seed) is int and 0<=seed<=2**32-5_000_000,'job settings')
        require(type(reuse) is bool and type(remember) is bool and type(adaptive_math) is bool and isinstance(name,str) and isinstance(seed_css,str) and len(seed_css.encode())<=8192,'job input')
        if overlay is not None:
            f=bind(f,overlay,png_decode);reuse=remember=adaptive_math=False
        require(type(cooperative) is bool and (not cooperative or chains>=2),'Cooperative search requires at least two search chains')
        require(type(async_cooperation) is bool and type(cost_aware) is bool and not (cooperative and async_cooperation) and (not async_cooperation or chains>=2),'Asynchronous cooperation requires at least two chains; cannot be combined with the pioneer phase')
        require(type(quality_depth) is bool and not (quality_depth and cooperative),'Do not combine quality-oriented search with the cooperative pioneer phase')
        require(type(dynamic_budget) is bool and not (dynamic_budget and (quality_depth or cooperative)),'Do not combine dynamic budget with a staged plan or pioneer chain')
        if dynamic_budget:
            from pic2gtk.optimization.dynamic_budget import initial
            caps,dynamic=initial(budget,chains,cost)
            async_cooperation=chains>=2
        elif quality_depth:
            from pic2gtk.optimization.depth import initial
            caps,depth=initial(budget,chains,cost)
        elif cooperative:
            pioneer=min(budget-32*(chains-1),max(32,(budget//4)//cost*cost))
            caps=[pioneer]+allocation(budget-pioneer,chains-1,cost)
        else:caps=allocation(budget,chains,cost)
        jid=uuid.uuid4().hex;warm=None;provenance=None
        seed_source=seed_css
        seed_css,output_selector=seed_and_selector(seed_css,output_selector)
        if seed_css.strip():
            notes=[];m=import_css(seed_css,f.shape,normalize_seed=True,notes=notes);qualify(emit(m));warm=dict(model=m,user_seed=True);provenance='explicit CSS seed model, measured afresh; original source preserved'
            if notes:provenance+=' · '+' · '.join(notes)
        if overlay is not None and warm is None and overlay['seed_css']:
            try:
                m=import_css(overlay['seed_css'],f.shape);qualify(emit(m));warm=dict(model=m,optional=True);provenance='analytical overlay seed model, remeasured natively'
            except (ValueError,TypeError):provenance='overlay seed model could not be imported; automatic RGBA seed models'
        if _recovery is not None:
            require(not reuse and not seed_css and validate(_recovery['model']), 'recovery seed')
            warm=dict(model=_recovery['model'],frame_sha256=_recovery['frame_sha256'])
            provenance='Recovery branch · natively revalidated winner · new search history'
        with self.tx(True) as c:
            key=self._put_target(c,raw,f)
            if reuse and warm is None:
                r=c.execute('SELECT * FROM memory WHERE target_key=? AND runtime_key=?',(target_key(f),sha(encode(runtime)))).fetchone()
                if r:
                    w=unseal(r['winner'],r['winner_sha']);p=check_winner(w,f,runtime);require(w['replayed'] and p.l1==r['l1'],'memory not replay qualified');warm=dict(model=p.model,frame_sha256=sha(p.frame.tobytes()));provenance='exact-image, same-runtime native winner'
            from pic2gtk.reconstruction.geometry import Box
            cfg=dict(chains=chains,seed=seed,remember=remember,reuse=reuse,warm=warm,warm_provenance=provenance,beam_width=4,patience=12,adaptive_math=adaptive_math,alpha_geometry=Box.of(f).descriptor(),output_selector=output_selector)
            require(worker_mode in ('auto','manual'),'worker mode')
            cfg['worker_mode']=worker_mode
            if seed_css:cfg['seed_source']=seed_source
            if initial_plan is not None:
                require(initial_plan['chains']==chains and initial_plan['budget']==budget
                        and initial_plan['dynamic_budget']==dynamic_budget and initial_plan['workers']==worker_limit,
                        'initial plan mismatch')
                cfg['initial_plan']=initial_plan
            if _recovery is not None:cfg['recovery']=_recovery['record']
            if worker_limit is not None:
                require(type(worker_limit) is int and 1<=worker_limit<=chains,'active worker limit')
                cfg['worker_limit']=worker_limit
            if quality_depth:cfg['quality_depth']=depth
            if dynamic_budget:
                from pic2gtk.optimization.tail import settings
                cfg['dynamic_budget']=dynamic;cfg['tail_donation']=settings()
                if initial_plan and initial_plan.get('profile')=='auto' and chains>=8:
                    cfg['workload']=dict(decisions=0,by_mode=dict(explore=0,exchange=0,balanced=0))
            if async_cooperation:
                cfg['async_cooperation']=True
                if chains>=4:
                    from pic2gtk.optimization.diversity import settings
                    cfg['peer_diversity']=settings(cost)
            if cost_aware:cfg['cost_aware']=True
            if cooperative:cfg['cooperation']=dict(schema='pioneer-v1',phase='pioneer',initial_chains=chains,pioneer_budget=caps[0])
            if overlay is not None:cfg['overlay']=overlay;cfg['overlay_info']=objective(f).info
            t=now();c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)',(jid,name[:160] or 'PNG',key,text(runtime),text(cfg),budget,'pause' if _recovery else 'run',t,t))
            c.executemany('INSERT INTO chains(job,idx,seed,cap,status,updated) VALUES(?,?,?,?,?,?)',[(jid,i,seed+i*104729,cap,'paused' if _recovery else 'queued',t) for i,cap in enumerate(caps)])
        return jid
    def claim(self,owner,runtime):
        rt=text(runtime)
        with self.tx() as c:
            pending=c.execute("SELECT 1 FROM scales s JOIN jobs j ON s.job=j.id WHERE s.status='queued' AND j.runtime=? LIMIT 1",(rt,)).fetchone() or c.execute("SELECT 1 FROM chains c JOIN jobs j ON c.job=j.id WHERE c.status='queued' AND j.desired='run' AND (c.idx=0 OR COALESCE(json_extract(j.config,'$.cooperation.phase'),'released')='released') AND (SELECT count(*) FROM chains a WHERE a.job=c.job AND a.status='running')<COALESCE(json_extract(j.config,'$.worker_limit'),32) AND j.runtime=? LIMIT 1",(rt,)).fetchone()
        if not pending:return None
        with self.tx(True) as c:
            # Preview tasks are small and should not wait behind all queued jobs.
            q=c.execute("SELECT s.id FROM scales s JOIN jobs j ON s.job=j.id WHERE s.status='queued' AND j.runtime=? ORDER BY s.created LIMIT 1",(text(runtime),)).fetchone()
            if q:
                c.execute("UPDATE scales SET status='running',owner=?,updated=? WHERE id=?",(owner,now(),q['id']));return ('scale',q['id'],None)
            q=c.execute("SELECT c.job,c.idx FROM chains c JOIN jobs j ON c.job=j.id WHERE c.status='queued' AND j.desired='run' AND (c.idx=0 OR COALESCE(json_extract(j.config,'$.cooperation.phase'),'released')='released') AND (SELECT count(*) FROM chains a WHERE a.job=c.job AND a.status='running')<COALESCE(json_extract(j.config,'$.worker_limit'),32) AND j.runtime=? ORDER BY j.created,CASE WHEN c.commits=0 THEN 0 ELSE 1 END,CASE WHEN c.commits=0 THEN 0 WHEN json_extract(j.config,'$.dynamic_budget') IS NOT NULL THEN c.physical ELSE -(c.cap-c.physical) END,c.idx LIMIT 1",(text(runtime),)).fetchone()
            if q:
                c.execute("UPDATE chains SET status='running',owner=?,updated=? WHERE job=? AND idx=?",(owner,now(),q['job'],q['idx']));return ('chain',q['job'],q['idx'])
        return None
    def set_worker_limit(self,jid,runtime,limit,mode=None,*,expected=None):
        with self.tx(True) as c:
            j=self._job(c,jid);cfg=json.loads(j['config'])
            require(json.loads(j['runtime'])==runtime and type(limit) is int and 1<=limit<=cfg['chains'],'active worker limit/runtime')
            require(mode in (None,'auto','manual'),'worker mode')
            if expected is not None and (j['desired']!='run' or cfg.get('worker_mode')!='auto' or cfg.get('worker_limit')!=expected):return False
            cfg['worker_limit']=limit
            if mode is not None:cfg['worker_mode']=mode
            c.execute('UPDATE jobs SET config=?,updated=? WHERE id=?',(text(cfg),now(),jid))
            return True

    @stage('peer')
    def peer_candidate(self,jid,idx,owner,target,runtime,current_l1,seen):
        """Read only committed native incumbents of this exact job.
        No waiting for another chain, no borrowed physical counters."""
        with self.tx() as c:
            j=c.execute("SELECT runtime,json_extract(config,'$.async_cooperation') AS peer,json_extract(config,'$.peer_diversity') AS diversity,json_extract(config,'$.workload') IS NOT NULL AS adaptive,(SELECT count(*) FROM chains WHERE job=jobs.id) AS population FROM jobs WHERE id=?",(jid,)).fetchone()
            r=c.execute('SELECT status,owner FROM chains WHERE job=? AND idx=?',(jid,idx)).fetchone()
            require(j is not None and r is not None and r['status']=='running' and r['owner']==owner and json.loads(j['runtime'])==runtime and j['peer']==1,'peer ownership/runtime')
            from pic2gtk.optimization.diversity import explorer,upper,select
            diversity=json.loads(j['diversity']) if j['diversity'] else None
            if diversity and explorer(idx):return None
            rows=c.execute("SELECT idx,l1,winner,winner_sha,checkpoint_sha,physical FROM chains WHERE job=? AND idx!=? AND l1<? AND winner IS NOT NULL AND status NOT IN ('error','interrupted') ORDER BY l1,idx",(jid,idx,current_l1)).fetchall()
            population_size=j['population'] if j['adaptive'] else 0
        eligible=[];bound=None
        for row in rows:
            if bound is not None and row['l1']>bound:break
            w=unseal(row['winner'],row['winner_sha'])
            member=w['member']
            if member['css_sha256'] in seen:continue
            p=check_winner(w,target,runtime)
            require(p.l1==row['l1'] and row['physical']>0 and row['checkpoint_sha'],'peer checkpoint binding')
            candidate=dict(source_idx=row['idx'],source_physical=row['physical'],source_checkpoint_sha256=row['checkpoint_sha'],member=member)
            if not diversity:return candidate
            if bound is None:bound=upper(diversity,p.l1)
            candidate['breakthrough']=p.l1*100<current_l1*97
            eligible.append(candidate)
        chosen=select(eligible,population=population_size)
        if chosen:chosen.pop('breakthrough',None)
        return chosen

    @stage('load_resume')
    def load_chain(self,jid,idx,owner,runtime):
        with self.tx() as c:
            j=self._job(c,jid);r=self._chain(c,jid,idx);require(r['status']=='running' and r['owner']==owner and json.loads(j['runtime'])==runtime,'chain ownership/runtime')
            _,f=self._job_target(c,j);saved=unseal(r['checkpoint'],r['checkpoint_sha']) if r['checkpoint'] else None
            keys=[bytes(x[0]).hex() for x in c.execute('SELECT hash FROM seen WHERE job=? AND idx=?',(jid,idx))]
            require(len(keys)==r['seen_count'] and (saved is None)==(r['commits']==0),'checkpoint/seen presence')
            if saved:require(saved['search']['physical']==r['physical'] and saved['search']['best']['l1']==r['l1'],'checkpoint columns')
            return dict(j),dict(r),f,saved,keys
    def pipeline_chain(self,jid,idx):
        with self.tx() as c:
            r=c.execute('SELECT profile FROM pipeline_stats WHERE job=? AND idx=?',(jid,idx)).fetchone()
            return json.loads(r[0]) if r else None

    def _record_pipeline(self,c,jid,idx,physical,force=False):
        p=CURRENT.get()
        if p is None:return
        data=p.snapshot(jid,idx,physical,force)
        if data is not None:
            valid_pipeline(data,physical)
            c.execute('INSERT INTO pipeline_stats VALUES(?,?,?) ON CONFLICT(job,idx) DO UPDATE SET profile=excluded.profile',(jid,idx,text(data)))

    def _pipeline(self,c,jid,physical):
        rows=[(json.loads(r['profile']),r['physical']) for r in c.execute('SELECT p.profile,c.physical FROM pipeline_stats p JOIN chains c ON p.job=c.job AND p.idx=c.idx WHERE p.job=?',(jid,))]
        return pipeline_summary(rows,physical)

    def pipeline(self,jid):
        with self.tx() as c:
            self._job(c,jid)
            physical=c.execute('SELECT sum(physical) FROM chains WHERE job=?',(jid,)).fetchone()[0]
            return self._pipeline(c,jid,physical)

    @stage('checkpoint')
    def commit(self,jid,idx,owner,state,seen,winner,*,dynamic=False,prepared_winner=None):
        blob,digest=sealed(state);wblob,whash=prepared_winner if prepared_winner is not None else sealed(winner);s=state['search'];p=state['policy'];t=now()
        require(s['physical']<=s['budget'] and sum(p['spent'].values())+s['initial_physical']==s['physical'] and sum(p['attempts'].values())==p['dispatch_count'],'checkpoint accounting')
        require(winner['member']==s['best'] and not winner['replayed'],'checkpoint winner binding')
        with self.tx(True) as c:
            # The checkpoint and winner blobs already exist in memory. Do not
            # fetch their previous copies, or the large overlay payload, at
            # every durable dispatch. Keep the same transaction/invariants.
            j=c.execute("SELECT desired,json_extract(config,'$.worker_limit') AS worker_limit,json_type(config,'$.workload') AS adaptive FROM jobs WHERE id=?",(jid,)).fetchone()
            r=c.execute('SELECT status,owner,physical,cap,seed,l1,seen_count,winner_sha FROM chains WHERE job=? AND idx=?',(jid,idx)).fetchone()
            require(j is not None and r is not None and r['status']=='running' and r['owner']==owner and s['physical']>=r['physical'] and s['budget']==r['cap'] and s['seed']==r['seed'],'checkpoint ownership/cap')
            require(r['l1'] is None or s['best']['l1']<=r['l1'],'incumbent regression')
            require(state['seen_count']==r['seen_count']+len(seen.pending),'seen delta accounting')
            c.executemany('INSERT INTO seen VALUES(?,?,?)',((jid,idx,bytes.fromhex(k)) for k in sorted(seen.pending)))
            if r['winner_sha']==whash:
                c.execute('UPDATE chains SET physical=?,seconds=?,l1=?,checkpoint=?,checkpoint_sha=?,commits=commits+1,seen_count=?,updated=? WHERE job=? AND idx=?',(s['physical'],s['seconds'],s['best']['l1'],blob,digest,state['seen_count'],t,jid,idx))
            else:
                c.execute('UPDATE chains SET physical=?,seconds=?,l1=?,winner=?,winner_sha=?,checkpoint=?,checkpoint_sha=?,commits=commits+1,seen_count=?,updated=? WHERE job=? AND idx=?',(s['physical'],s['seconds'],s['best']['l1'],wblob,whash,blob,digest,state['seen_count'],t,jid,idx))
            c.execute('UPDATE jobs SET updated=? WHERE id=?',(t,jid))
            if dynamic and j['adaptive'] and r['winner_sha']!=whash:
                from pic2gtk.reconstruction.infer import structure
                member=winner['member']
                signature=[member['css_sha256'],sha(encode(structure(member['model'])))]
                c.execute('UPDATE jobs SET config=json_set(config,?,json(?)) WHERE id=?',
                          (f'$.workload.signatures."{idx}"',text(signature),jid))
            if p.get('peer_rejected'):
                # Sparse durable UI index, updated only when a new rejection
                # is committed. Full evidence remains in the checkpoint.
                key='$.peer_quarantine.c'+str(idx);n=len(p['peer_rejected'])
                c.execute('UPDATE jobs SET config=json_set(config,?,?) WHERE id=? AND COALESCE(json_extract(config,?),0)<?',(key,n,jid,key,n))
            pause=j['desired']=='pause'
            # Release only at a committed search boundary. The owner has
            # published all fingerprints and its incumbent; no cap or seed
            # changes. Serialize the count/check/requeue with the claim lock.
            if not pause and j['worker_limit'] is not None and c.execute(
                "SELECT count(*) FROM chains WHERE job=? AND status='running'",(jid,)).fetchone()[0]>j['worker_limit']:
                c.execute("UPDATE chains SET status='queued',owner=NULL,updated=? WHERE job=? AND idx=?",(t,jid,idx))
                self._record_pipeline(c,jid,idx,s['physical'],True)
                return ('yield',r['cap']) if dynamic else 'yield'
            if not dynamic:
                self._record_pipeline(c,jid,idx,s['physical'],pause)
                return pause
            cap=r['cap'];cost=s['cost']
            if not pause and s['best']['l1'] and p['exit_reason']=='budget-or-deadline' and cap-s['physical']<=112*cost:
                # A smaller active pool must not let its first islands consume
                # all adaptive reserve before queued islands get a first pilot.
                # Yield rather than finish/replay/compact at this boundary.
                if j['worker_limit'] is not None and c.execute(
                    "SELECT 1 FROM chains WHERE job=? AND status='queued' AND commits=0 LIMIT 1",(jid,)).fetchone():
                    c.execute("UPDATE chains SET status='queued',owner=NULL,updated=? WHERE job=? AND idx=?",(t,jid,idx))
                    self._record_pipeline(c,jid,idx,s['physical'],True)
                    return 'yield',cap
                cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0]);require('dynamic_budget' in cfg,'dynamic checkpoint mode')
                cap+=self._grant_dynamic(c,jid,cfg,idx,cost)
                # Requeue only after a funded lease. The next owner resumes
                # from the committed state, including full cold validation.
                if cap>r['cap'] and cfg.get('workload') is not None:
                    from pic2gtk.optimization.dynamic_budget import rotate
                    waiting=c.execute("SELECT min(physical) FROM chains WHERE job=? AND status='queued' AND physical<cap",(jid,)).fetchone()[0]
                    if rotate(cfg['dynamic_budget'],s['physical'],waiting,cost):
                        c.execute("UPDATE chains SET status='queued',owner=NULL,updated=? WHERE job=? AND idx=?",(t,jid,idx))
                        self._record_pipeline(c,jid,idx,s['physical'],True)
                        return 'yield',cap
            if not pause and s['best']['l1'] and p['exit_reason']=='budget-or-deadline' and cap-s['physical']>=1024*cost:
                # The donor alone may shrink its cap. All transfers and
                # checkpoint budget changes publish in this transaction.
                cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0])
                if 'tail_donation' in cfg:
                    cap=self._donate_tail(c,jid,cfg,idx,cost,state)
            self._record_pipeline(c,jid,idx,s['physical'],pause)
            return pause,cap

    def _donate_tail(self,c,jid,cfg,idx,cost,checkpoint):
        from pic2gtk.optimization.tail import plan
        rows=self._dynamic_rows(c,jid);z=cfg['dynamic_budget'];tail=cfg['tail_donation']
        ev=plan(tail,rows,idx,cost,cfg.get('worker_limit',len(rows)),z['quantum'],z['reserve'])
        if ev is None:return rows[idx]['cap']
        old,new=ev['old_cap'],ev['new_cap'];t=now()
        # A previous grant can have increased cap above the persisted budget.
        # The reduced cap must still support every already measured candidate.
        checkpoint['search']['budget']=min(checkpoint['search']['budget'],new)
        cb,ck=sealed(checkpoint)
        c.execute('UPDATE chains SET cap=?,checkpoint=?,checkpoint_sha=?,updated=? WHERE job=? AND idx=?',(new,cb,ck,t,jid,idx))
        z['returned'][idx]+=old-new
        for j,amount,physical in ev['grants']:
            r=rows[j]
            require(r['physical']==physical and r['status']=='done' and r['stop']=='budget','tail recipient race')
            z['granted'][j]+=amount;z['grants'][j]+=1
            z['samples'][j]=dict(physical=physical,l1=r['l1'],seconds=r['seconds'])
            c.execute("UPDATE chains SET cap=cap+?,status='queued',stop=NULL,error=NULL,updated=? WHERE job=? AND idx=?",(amount,t,jid,j))
        tail['events'].append(ev)
        from pic2gtk.optimization.dynamic_budget import verify
        from pic2gtk.optimization.tail import verify as verify_tail
        updated=self._dynamic_rows(c,jid);total=c.execute('SELECT budget FROM jobs WHERE id=?',(jid,)).fetchone()[0]
        verify(z,updated,total,cost);verify_tail(tail,updated,z,cost)
        c.execute('UPDATE jobs SET config=?,updated=? WHERE id=?',(text(cfg),t,jid))
        return new
    def _dynamic_rows(self,c,jid):
        return c.execute('SELECT idx,cap,status,physical,l1,seconds,stop FROM chains WHERE job=? ORDER BY idx',(jid,)).fetchall()

    def _grant_dynamic(self,c,jid,cfg,idx,cost,*,requeue=False,manual=False):
        from pic2gtk.optimization.dynamic_budget import grant
        rows=self._dynamic_rows(c,jid)
        feedback=cfg.get('workload')
        if feedback is not None:
            # Include committed pilots that yielded to unstarted chains.
            pilot=feedback.setdefault('pilot',[None]*len(rows))
            for r in rows:
                i=r['idx']
                if pilot[i] is None and r['l1'] is not None and r['physical']>0 and r['status']!='error':
                    pilot[i]=dict(l1=r['l1'],physical=r['physical'],seconds=r['seconds'])
        add=grant(cfg['dynamic_budget'],rows,idx,cost,manual=manual,feedback=feedback)
        if add:
            c.execute('UPDATE chains SET cap=cap+?,updated=? WHERE job=? AND idx=?',(add,now(),jid,idx))
            if requeue:
                c.execute("UPDATE chains SET status='queued',stop=NULL,error=NULL WHERE job=? AND idx=?",(jid,idx))
            c.execute('UPDATE jobs SET config=?,updated=? WHERE id=?',(text(cfg),now(),jid))
        return add

    def _refill_dynamic(self,c,jid,cfg,*,manual=False):
        # Only needed when a previous finisher returns an unused lease, or
        # after an explicit extension. Never reopen genuinely exhausted work
        # automatically. Never write another running owner's cap.
        rows=self._dynamic_rows(c,jid);cost=2 if self.mode=='canonical-pair' else 1
        if cfg['dynamic_budget']['reserve']<cost or any(r['l1']==0 for r in rows):return False
        candidates=sorted((r for r in rows if r['status']=='done' and (r['stop']=='budget' or manual and r['stop']=='portfolio-exhausted')),key=lambda r:(r['l1'],r['idx']))
        changed=False
        for r in candidates:
            changed=bool(self._grant_dynamic(c,jid,cfg,r['idx'],cost,requeue=True,manual=manual)) or changed
        return changed

    def _save_memory(self,c,j,winner,blob,key):
        if not json.loads(j['config'])['remember']:return
        require(winner['replayed'],'only replayed winners enter memory');r=c.execute('SELECT target_key FROM targets WHERE hash=?',(j['target'],)).fetchone()
        c.execute('''INSERT INTO memory VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(target_key,runtime_key) DO UPDATE SET target=excluded.target,l1=excluded.l1,winner=excluded.winner,winner_sha=excluded.winner_sha,provenance=excluded.provenance,updated=excluded.updated WHERE excluded.l1<memory.l1''',(r['target_key'],sha(j['runtime'].encode()),j['target'],j['runtime'],winner['member']['l1'],blob,key,'job:'+j['id'],now()))
    @stage('checkpoint')
    def finish(self,jid,idx,owner,winner,physical,seconds,stop,replay):
        blob,key=sealed(winner);t=now();require(winner['replayed'],'final replay required')
        with self.tx(True) as c:
            j=self._job(c,jid);r=self._chain(c,jid,idx);require(r['status']=='running' and r['owner']==owner and r['physical']==physical and r['l1']==winner['member']['l1'] and unseal(r['winner'],r['winner_sha'])['member']==winner['member'],'final checkpoint drift')
            require(replay==(2 if self.mode=='canonical-pair' else 1),'final replay count')
            c.execute("UPDATE chains SET status='done',owner=NULL,winner=?,winner_sha=?,validation=validation+?,seconds=?,stop=?,error=NULL,updated=? WHERE job=? AND idx=?",(blob,key,replay,seconds,stop,t,jid,idx));c.execute('UPDATE jobs SET updated=? WHERE id=?',(t,jid));self._save_memory(c,j,winner,blob,key)
            cfg=json.loads(j['config']);co=cfg.get('cooperation')
            if idx==0 and co and co['phase']=='pioneer':
                member=winner['member']
                # Freeze this independently replayed winner in the same
                # transaction that completes the pioneer. No timing-dependent
                # exchanges between active chains and no imported fingerprints.
                co.update(phase='released',source_member=member,source_physical=physical,source_checkpoint_sha256=r['checkpoint_sha'])
                cfg['chain_warm']={str(i):dict(model=member['model'],frame_sha256=member['frame']['sha256']) for i in range(1,cfg['chains'])}
                c.execute('UPDATE jobs SET config=? WHERE id=?',(text(cfg),jid))

            if cfg.get('quality_depth'):
                self._advance_depth(c,jid,cfg,j['desired'])
            if cfg.get('dynamic_budget'):
                # Keep the committed checkpoint and its entire measured history;
                # only lower its planned cap, like paused chain redistribution.
                unused=r['cap']-physical
                if unused:
                    state=unseal(r['checkpoint'],r['checkpoint_sha'])
                    state['search']['budget']=min(state['search']['budget'],physical)
                    cb,ck=sealed(state)
                    cfg['dynamic_budget']['returned'][idx]+=unused
                    cfg['dynamic_budget']['reserve']+=unused
                    c.execute('UPDATE chains SET cap=?,checkpoint=?,checkpoint_sha=? WHERE job=? AND idx=?',(physical,cb,ck,jid,idx))
                    c.execute('UPDATE jobs SET config=? WHERE id=?',(text(cfg),jid))
                if j['desired']=='run':self._refill_dynamic(c,jid,cfg)
            self._record_pipeline(c,jid,idx,physical,True)


    def _advance_depth(self,c,jid,cfg,desired,manual=False):
        from pic2gtk.optimization.depth import plan
        rows=c.execute('SELECT * FROM chains WHERE job=? ORDER BY idx',(jid,)).fetchall()
        if any(r['status']!='done' for r in rows):return False
        state=cfg['quality_depth'];cost=2 if self.mode=='canonical-pair' else 1
        event=plan(state,rows,cost,manual=manual)
        if event is None:return False
        state['events'].append(event);state['reserve']-=sum(event['grants']);state['stage']+=1
        for r,add in zip(rows,event['grants']):
            if add:
                c.execute("UPDATE chains SET cap=cap+?,status=?,stop=NULL,error=NULL,updated=? WHERE job=? AND idx=?",
                          (add,'queued' if desired=='run' else 'paused',now(),jid,r['idx']))
        c.execute('UPDATE jobs SET config=?,updated=? WHERE id=?',(text(cfg),now(),jid))
        return True

    def leave(self,jid,idx,owner,status,error=None):
        require(status in ('paused','error','interrupted'),'leave status')
        with self.tx(True) as c:
            c.execute('UPDATE chains SET status=?,owner=NULL,error=?,updated=? WHERE job=? AND idx=? AND status=\'running\' AND owner=?',(status,error,now(),jid,idx,owner));c.execute('UPDATE jobs SET updated=? WHERE id=?',(now(),jid))
            if idx==0:self._pause_blocked(c,jid)
    def _pause_blocked(self,c,jid):
        j=self._job(c,jid)
        if json.loads(j['config']).get('cooperation',{}).get('phase')=='pioneer':
            r=self._chain(c,jid,0)
            if r['status'] in ('paused','error','interrupted'):
                c.execute("UPDATE jobs SET desired='pause',updated=? WHERE id=?",(now(),jid))
                c.execute("UPDATE chains SET status='paused',updated=? WHERE job=? AND status='queued'",(now(),jid))
    def abandoned(self,owner=None):
        # Only the exclusive server owner may recover orphaned claims.
        clause=' AND owner=?' if owner else '';args=(owner,) if owner else ()
        with self.tx(True) as c:
            c.execute("UPDATE chains SET status='interrupted',owner=NULL,error='Worker interrupted; resume from last committed grant. Uncommitted work may repeat.',updated=? WHERE status='running'"+clause,(now(),*args));c.execute("UPDATE scales SET status='error',owner=NULL,error='Worker interrupted',updated=? WHERE status='running'"+clause,(now(),*args))
            for j in c.execute("SELECT j.id FROM jobs j JOIN chains r ON r.job=j.id AND r.idx=0 WHERE json_extract(j.config,'$.cooperation.phase')='pioneer' AND r.status IN ('paused','error','interrupted')").fetchall():
                self._pause_blocked(c,j['id'])
    def pause(self,jid):
        with self.tx(True) as c:
            self._job(c,jid);c.execute("UPDATE jobs SET desired='pause',updated=? WHERE id=?",(now(),jid));c.execute("UPDATE chains SET status='paused',updated=? WHERE job=? AND status='queued'",(now(),jid))
    def pause_all(self):
        with self.tx(True) as c:
            c.execute("UPDATE jobs SET desired='pause',updated=? WHERE id IN (SELECT job FROM chains WHERE status IN ('queued','running'))",(now(),));c.execute("UPDATE chains SET status='paused',updated=? WHERE status='queued'",(now(),))
    def resume(self,jid,runtime,extra=0):
        cost=2 if self.mode=='canonical-pair' else 1
        require(type(extra) is int and 0<=extra<=MAX_BUDGET and extra%cost==0,'additional physical budget')
        with self.tx(True) as c:
            j=self._job(c,jid);require(json.loads(j['runtime'])==runtime,'runtime changed; old state cannot resume')
            rows=c.execute('SELECT * FROM chains WHERE job=? ORDER BY idx',(jid,)).fetchall();require(not any(r['status']=='running' for r in rows),'pause must finish before resume')
            cfg=json.loads(j['config'])
            if cfg.get('dynamic_budget'):
                if extra:
                    require(j['budget']+extra<=MAX_BUDGET and not any(r['l1']==0 for r in rows),'dynamic additional budget')
                    cfg['dynamic_budget']['reserve']+=extra;cfg['dynamic_budget']['extra']+=extra
                    c.execute('UPDATE jobs SET budget=budget+?,config=? WHERE id=?',(extra,text(cfg),jid))
                pending=any(r['status'] in ('paused','interrupted','error') for r in rows)
                # Resume an existing paused owner only after its claim ended.
                c.execute("UPDATE chains SET status='queued',error=NULL,updated=? WHERE job=? AND status IN ('paused','interrupted','error')",(now(),jid))
                for r in rows:
                    if r['status'] in ('paused','interrupted','error') and r['l1'] is not None and r['cap']-r['physical']<=112*cost:
                        self._grant_dynamic(c,jid,cfg,r['idx'],cost)
                changed=self._refill_dynamic(c,jid,cfg,manual=bool(extra))
                require(pending or changed,'no extendable dynamic chain')
            elif extra and cfg.get('quality_depth'):
                state=cfg['quality_depth']
                require(not any(r['l1']==0 for r in rows) and j['budget']+extra<=MAX_BUDGET and len(state['events'])<2046,'no extendable depth job or budget limit')
                state['reserve']+=extra;state['events'].append(dict(kind='extension',extra=extra))
                c.execute('UPDATE jobs SET budget=budget+?,config=? WHERE id=?',(extra,text(cfg),jid))
                if all(r['status']=='done' for r in rows):
                    require(self._advance_depth(c,jid,cfg,'run',manual=True),'no extendable depth chain')
                else:
                    c.execute("UPDATE chains SET status='queued',error=NULL,updated=? WHERE job=? AND status IN ('paused','interrupted','error')",(now(),jid))
            elif extra:
                eligible=[r for r in rows if r['l1']!=0 and (r['status']!='done' or r['stop'] in ('budget','portfolio-exhausted'))]
                require(eligible and j['budget']+extra<=MAX_BUDGET and extra>=cost*len(eligible),'no extendable chain or total budget limit')
                for r,add in zip(eligible,allocation(extra,len(eligible),cost)):
                    c.execute("UPDATE chains SET cap=cap+?,status='queued',stop=NULL,error=NULL,updated=? WHERE job=? AND idx=?",(add,now(),jid,r['idx']))
                c.execute('UPDATE jobs SET budget=budget+? WHERE id=?',(extra,jid))
            else:
                require(any(r['status'] in ('paused','interrupted','error') for r in rows),'no paused/interrupted chain')
                c.execute("UPDATE chains SET status='queued',error=NULL,updated=? WHERE job=? AND status IN ('paused','interrupted','error')",(now(),jid))
            c.execute("UPDATE jobs SET desired='run',updated=? WHERE id=?",(now(),jid))
    def enable_dynamic(self,jid,runtime):
        """One-way, quiescent strategy conversion: do not rewrite search state."""
        from pic2gtk.optimization.dynamic_budget import convert
        cost=2 if self.mode=='canonical-pair' else 1
        with self.tx(True) as c:
            j=self._job(c,jid);cfg=json.loads(j['config'])
            require(json.loads(j['runtime'])==runtime,'Different runtime; use the original installation for this job')
            rows=c.execute('SELECT idx,cap,physical,status,l1,seconds,stop FROM chains WHERE job=? ORDER BY idx',(jid,)).fetchall()
            require(not any(r['status'] in ACTIVE for r in rows),'Fully pause the job first')
            require(not any(cfg.get(k) for k in ('cooperation','quality_depth','dynamic_budget')),'Strategy cannot be changed')
            require(not any(r['l1']==0 for r in rows) and any(r['l1'] is not None for r in rows),'A committed non-exact winner is required')
            require(not c.execute("SELECT 1 FROM scales WHERE job=? AND status IN ('queued','running')",(jid,)).fetchone(),'Finish the size check first')
            cfg['dynamic_budget']=convert(rows,j['budget'],cost,bool(cfg.get('async_cooperation')))
            from pic2gtk.optimization.tail import settings
            cfg['tail_donation']=settings()
            c.execute("UPDATE jobs SET desired='pause',config=?,updated=? WHERE id=?",(text(cfg),now(),jid))

    def expand_chains(self,jid,runtime,count,extra=0):
        """Atomic redistribution of only unused budget at a quiescent boundary.
        New chains independently remeasure the incumbent, not its search history.
        """
        cost=2 if self.mode=='canonical-pair' else 1
        require(type(count) is int and 1<=count<=32 and type(extra) is int and 0<=extra<=MAX_BUDGET and extra%cost==0,'Search chain/budget limit')
        with self.tx(True) as c:
            j=self._job(c,jid);cfg=json.loads(j['config'])
            require(json.loads(j['runtime'])==runtime,'Different runtime; use the original installation for this job')
            rows=c.execute('SELECT * FROM chains WHERE job=? ORDER BY idx',(jid,)).fetchall()
            require(j['desired']=='pause' and not any(r['status'] in ACTIVE for r in rows),'Fully pause the job first')
            require(not c.execute("SELECT 1 FROM scales WHERE job=? AND status IN ('queued','running')",(jid,)).fetchone(),'Finish the size check first')
            require(not cfg.get('quality_depth') and not cfg.get('dynamic_budget'),'For quality-oriented search or dynamic budget, the plan manages the chains; add budget via Resume')
            require(cfg.get('cooperation',{}).get('phase')!='pioneer','Complete the cooperative pioneer phase first')
            require(len(rows)<count and j['budget']+extra<=MAX_BUDGET,'Only additional search chains within the budget limit')
            _,winner=self._best(c,jid)
            require(winner is not None and winner['member']['l1']>0,'A committed, non-exact winner is required')
            donors=[r for r in rows if r['status'] in ('paused','interrupted','error') and r['l1']!=0]
            require(donors,'No resumable paused chains')
            remaining=sum(r['cap']-r['physical'] for r in donors)+extra
            n=len(donors)+count-len(rows)
            require(remaining>=32*n,'Insufficient remaining budget (at least 32 renders per resumable/new chain); specify additional budget')
            caps=allocation(remaining,n,cost);t=now()
            for r,add in zip(donors,caps):
                cap=r['physical']+add
                blob,key=r['checkpoint'],r['checkpoint_sha']
                if blob:
                    state=unseal(blob,key)
                    # Only the planned cap changes; all committed measurements remain.
                    state['search']['budget']=min(state['search']['budget'],cap)
                    blob,key=sealed(state)
                c.execute("UPDATE chains SET cap=?,checkpoint=?,checkpoint_sha=?,status='paused',error=NULL,updated=? WHERE job=? AND idx=?",(cap,blob,key,t,jid,r['idx']))
            warm=dict(model=winner['member']['model'],frame_sha256=winner['member']['frame']['sha256'])
            override=cfg.setdefault('chain_warm',{})
            for idx,cap in zip(range(len(rows),count),caps[len(donors):]):
                override[str(idx)]=warm
                c.execute("INSERT INTO chains(job,idx,seed,cap,status,updated) VALUES(?,?,?,?,?,?)",(jid,idx,cfg['seed']+idx*104729,cap,'paused',t))
            cfg['chains']=count
            c.execute('UPDATE jobs SET config=?,budget=budget+?,updated=? WHERE id=?',(text(cfg),extra,t,jid))
            require(c.execute('SELECT sum(cap) FROM chains WHERE job=?',(jid,)).fetchone()[0]==j['budget']+extra,'budget redistribution')
    def _best(self,c,jid):
        r=c.execute('SELECT idx,winner,winner_sha FROM chains WHERE job=? AND winner IS NOT NULL ORDER BY l1,idx LIMIT 1',(jid,)).fetchone()
        return (r,unseal(r['winner'],r['winner_sha'])) if r else (None,None)
    def _public(self,c,j):
        rows=c.execute('SELECT idx,seed,cap,status,physical,validation,seconds,l1,stop,error,commits,seen_count,updated FROM chains WHERE job=? ORDER BY idx',(j['id'],)).fetchall();states={r['status'] for r in rows};r,w=self._best(c,j['id'])
        status=('pausing' if j['desired']=='pause' else 'running') if 'running' in states else 'queued' if 'queued' in states else 'error' if 'error' in states else 'interrupted' if 'interrupted' in states else 'paused' if 'paused' in states else 'done'
        cfg=json.loads(j['config']);t=c.execute('SELECT w,h FROM targets WHERE hash=?',(j['target'],)).fetchone()
        best=None if w is None else dict(chain=r['idx'],l1=w['member']['l1'],css_sha256=w['member']['css_sha256'],frame_sha256=w['member']['frame']['sha256'],metrics=w['metrics'],layers=len(w['member']['model']['layers']),shadows=len(w['member']['model']['shadows']),replayed=w['replayed'],generation=r['winner_sha'],compact=bool(w.get('compact')),compact_draws=w.get('compact_draws',0),compact_checks=len(w['compact']['checks']) if w.get('compact') else 0)
        if best is not None:
            pm=w.get('compact',{}).get('model',w['member']['model'])
            best['visible_layers']=sum(any(c[3] for _,c in l['stops']) for l in pm['layers'])
            best['visible_shadows']=sum(bool(sh['color'][3]) for sh in pm['shadows'])
            best['border_variant']=public_variant(w.get('border_variant'))
            best['recommendation']=public_recommendation(w)
            best['recommendation_draws']=w.get('recommendation_draws',0)+w.get('recommendation_pair_draws',0)
            best['export_layers']=len(pm['layers']);best['export_shadows']=len(pm['shadows'])
        if best is not None and 'overlay_metrics' in w:best['overlay_metrics']=w['overlay_metrics']
        scales=[dict(x) for x in c.execute('SELECT id,w,h,status,error,result_sha,source_sha,reference FROM scales WHERE job=? ORDER BY created DESC LIMIT 50',(j['id'],))]
        return dict(workload=cfg.get('workload'),initial_plan=cfg.get('initial_plan'),recovery=cfg.get('recovery'),tail_donations=len(cfg.get('tail_donation',{}).get('events',[])),peer_quarantine=cfg.get('peer_quarantine',{}),worker_mode=cfg.get('worker_mode','manual'),pipeline=self._pipeline(c,j['id'],sum(x['physical'] for x in rows)),worker_limit=cfg.get('worker_limit',len(rows)),worker_limit_configured='worker_limit' in cfg,running_workers=sum(x['status']=='running' for x in rows),dynamic_budget=({**{k:cfg['dynamic_budget'][k] for k in ('reserve','granted','returned','grants')},'active':sum(x['status'] in ACTIVE for x in rows)} if 'dynamic_budget' in cfg else None),quality_depth=({k:cfg['quality_depth'][k] for k in ('stage','reserve')} if 'quality_depth' in cfg else None),async_cooperation=cfg.get('async_cooperation',False),cost_aware=cfg.get('cost_aware',False),cooperation=cfg.get('cooperation',{}).get('phase'),id=j['id'],name=j['name'],status=status,desired=j['desired'],budget=j['budget'],physical=sum(x['physical'] for x in rows),validation=sum(x['validation'] for x in rows),seconds=sum(x['seconds'] for x in rows),created=j['created'],updated=j['updated'],runtime=json.loads(j['runtime']),w=t['w'],h=t['h'],chains=[dict(x) for x in rows],best=best,warm_provenance=cfg['warm_provenance'],seed_source=cfg.get('seed_source',''),remember=cfg['remember'],adaptive_math=cfg.get('adaptive_math',False),alpha_geometry=cfg.get('alpha_geometry'),output_selector=cfg.get('output_selector',DEFAULT_SELECTOR),overlay=cfg.get('overlay_info'),scales=scales)
    def preview_target(self,jid):
        with self.tx() as c:return self._job_target(c,self._job(c,jid))[1]
    def job(self,jid):
        with self.tx() as c:return self._public(c,self._job(c,jid))
    def jobs(self):
        with self.tx() as c:
            return [self._public(c,j) for j in c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 200').fetchall()]
    def job_index(self):
        with self.tx() as c:
            jobs=c.execute("SELECT id,name,desired FROM jobs ORDER BY created DESC LIMIT 200").fetchall()
            out=[]
            for j in jobs:
                states={r[0] for r in c.execute('SELECT status FROM chains WHERE job=?',(j['id'],))}
                status=('pausing' if j['desired']=='pause' else 'running') if 'running' in states else 'queued' if 'queued' in states else 'error' if 'error' in states else 'interrupted' if 'interrupted' in states else 'paused' if 'paused' in states else 'done'
                out.append(dict(id=j['id'],name=j['name'],status=status))
            return out

    def execution_rows(self,runtime):
        # No sealed member or PNG is needed for runtime worker control.
        with self.tx() as c:
            scales=bool(c.execute("SELECT 1 FROM scales WHERE status IN ('queued','running') LIMIT 1").fetchone())
            rows=c.execute("""SELECT j.id,j.budget,j.desired,
            coalesce(json_extract(j.config,'$.worker_mode'),'manual') AS mode,
            coalesce(json_extract(j.config,'$.worker_limit'),json_extract(j.config,'$.chains')) AS worker_limit,
            json_extract(j.config,'$.cooperation.phase') AS cooperative,
            json_extract(j.config,'$.quality_depth.stage') AS depth,
            count(*) AS chains,sum(c.physical) AS physical,min(c.l1) AS l1,
            sum(c.status='running') AS running,sum(c.status='queued') AS queued
            FROM jobs j JOIN chains c ON j.id=c.job WHERE j.runtime=? GROUP BY j.id
            HAVING sum(c.status IN ('queued','running'))>0""",(text(runtime),)).fetchall()
            return [dict(r) for r in rows],scales

    def _artifact(self,name,j,raw,target,obj,w,p):
        if obj is not None:
            if name=='source.png':return obj.source_bytes,'image/png'
            if name=='observed.png':return png_bytes(obj.observed),'image/png'
            if name=='background.png':return png_bytes(obj.background_frame()),'image/png'
            if name=='mask.png':return png_bytes(obj.mask_frame()),'image/png'
        if name=='target.png':return raw,'image/png'
        require(w is not None,'no committed winner')
        if name in ('recommended-full.css','recommended-compact.css','recommended.png','recommended-diff.png'):
            v=w.get('recommendation');require(v is not None and obj is None,'no compact recommendation')
            if name=='recommended.png':return png_bytes(unpack_frame(v['frame'])),'image/png'
            if name=='recommended-diff.png':return diff_png(target,unpack_frame(v['frame'])),'image/png'
            css=v['compact_css'] if name=='recommended-compact.css' else v['full_css']
            return with_selector(css,json.loads(j['config']).get('output_selector',DEFAULT_SELECTOR)).encode(),'text/css; charset=utf-8'
        if name in ('shadow-full.css','shadow-compact.css','shadow.png'):
            v=w.get('border_variant');require(v is not None,'no border variant')
            if name=='shadow.png':
                require(v['frame'] is not None,'variant not measured');return png_bytes(unpack_frame(v['frame'])),'image/png'
            css=v['compact_css'] if name=='shadow-compact.css' else v['full_css']
            require(css is not None,'variant compact unavailable')
            label=selector_name(json.loads(j['config']).get('output_selector',DEFAULT_SELECTOR))
            return with_selector(css,label).encode(),'text/css; charset=utf-8'
        if name=='best.png':return png_bytes(p.frame),'image/png'
        if name=='composite.png' and obj is not None:return png_bytes(obj.composite(p.frame)),'image/png'
        if name=='diff.png':return (png_bytes(obj.diff_frame(p.frame)) if obj is not None else diff_png(target,p.frame)),'image/png'
        if name=='best.css':return w['source_css'].encode(),'text/css; charset=utf-8'
        if name in ('compact.css','full.css'):
            label=selector_name(json.loads(j['config']).get('output_selector',DEFAULT_SELECTOR))
            css=w['compact']['css'] if name=='compact.css' and w.get('compact') else w['source_css']
            return with_selector(css,label).encode(),'text/css; charset=utf-8'
        if name=='canonical.css':require(w['canonical_css'] is not None,'no canonical CSS in source-only mode');return w['canonical_css'].encode(),'text/css; charset=utf-8'
        if name=='winner.json':return encode(w),'application/json'
        raise ValueError('unknown artifact')

    def artifact(self,jid,name,generation=None):
        with self.tx() as c:
            j=self._job(c,jid);raw,target=self._job_target(c,j);obj=objective(target)
            if name=='target.png' or obj is not None and name in ('source.png','observed.png','background.png','mask.png'):
                return self._artifact(name,j,raw,target,obj,None,None)
            r,w=self._best(c,jid);require(w is not None,'no committed winner')
            if generation is not None and generation!=r['winner_sha']:raise WinnerChanged('winner changed; reload')
        p=check_winner(w,target,json.loads(j['runtime']))
        return self._artifact(name,j,raw,target,obj,w,p)

    def preview(self,jid,generation,shadow=False,recommended=False):
        # One SQLite snapshot and a single winner/target validation. Encode
        # outside the transaction so slow PNG compression cannot pin the WAL.
        with self.tx() as c:
            j=self._job(c,jid);raw,target=self._job_target(c,j);obj=objective(target)
            r,w=self._best(c,jid);require(w is not None,'no committed winner')
            if generation!=r['winner_sha']:raise WinnerChanged('winner changed; reload')
        p=check_winner(w,target,json.loads(j['runtime']))
        names=['observed.png','composite.png','diff.png','background.png','best.png','mask.png'] if obj is not None else ['target.png','best.png','diff.png']
        require(not recommended or not shadow and obj is None and w.get('recommendation') is not None,'recommendation unavailable')
        if recommended:
            names=['target.png','recommended.png','recommended-diff.png','recommended-full.css','recommended-compact.css']
        prefix='shadow-' if shadow else ''
        variant=w.get('border_variant') if shadow else None
        require(not shadow or variant is not None,'no border variant')
        full=prefix+'full.css';compact=prefix+'compact.css'
        if not recommended:names.append(full)
        if not recommended and (variant.get('compact_css') if shadow else w.get('compact')):names.append(compact)
        if shadow and variant.get('frame') is not None:names.append('shadow.png')
        assets={}
        for name in names:
            data,mime=self._artifact(name,j,raw,target,obj,w,p)
            assets[name]=dict(mime=mime,data=base64.b64encode(data).decode('ascii'))
        return dict(generation=generation,assets=assets)

    def memory_count(self):
        with self.tx() as c:return c.execute('SELECT count(*) FROM memory').fetchone()[0]
    def import_memory(self,raw,target,winner,runtime,provenance):
        p=check_winner(winner,target,runtime);require(winner['replayed'] and np.array_equal(png_decode(raw),target) and runtime['mode']==self.mode,'import winner binding')
        blob,key=sealed(winner)
        with self.tx(True) as c:
            k=self._put_target(c,raw,target)
            c.execute('''INSERT INTO memory VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(target_key,runtime_key) DO UPDATE SET target=excluded.target,l1=excluded.l1,winner=excluded.winner,winner_sha=excluded.winner_sha,provenance=excluded.provenance,updated=excluded.updated WHERE excluded.l1<memory.l1''',(target_key(target),sha(encode(runtime)),k,text(runtime),p.l1,blob,key,provenance,now()))
    def scale_create(self,jid,w,h,raw,generation,runtime):
        dimensions(w,h);f=png_decode(raw) if raw is not None else None
        if f is not None:require(f.shape==(h,w,4),'scale reference dimensions')
        sid=uuid.uuid4().hex;t=now()
        with self.tx(True) as c:
            j=self._job(c,jid);require(json.loads(j['runtime'])==runtime,'runtime changed');r,v=self._best(c,jid);require(v is not None,'no committed winner');
            if r['winner_sha']!=generation:raise WinnerChanged('winner changed; reload')
            ref=self._put_target(c,raw,f) if f is not None else None
            c.execute('INSERT INTO scales(id,job,source,source_sha,w,h,reference,status,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?)',(sid,jid,r['winner'],r['winner_sha'],w,h,ref,'queued',t,t))
        return sid
    def scale_load(self,sid,owner,runtime):
        with self.tx() as c:
            r=c.execute('SELECT * FROM scales WHERE id=?',(sid,)).fetchone();require(r is not None and r['status']=='running' and r['owner']==owner,'scale claim');j=self._job(c,r['job']);require(json.loads(j['runtime'])==runtime,'scale runtime');_,target=self._job_target(c,j);v=unseal(r['source'],r['source_sha']);check_winner(v,target,runtime);ref=self._target(c,r['reference'])[1] if r['reference'] else None;return dict(r),v,ref
    def scale_finish(self,sid,owner,result,error=None):
        blob,key=sealed(result) if result is not None else (None,None)
        with self.tx(True) as c:c.execute('UPDATE scales SET status=?,owner=NULL,result=?,result_sha=?,error=?,updated=? WHERE id=? AND owner=? AND status=\'running\'',('error' if error else 'done',blob,key,error,now(),sid,owner))
    def scale_result(self,jid,sid,name):
        with self.tx() as c:
            r=c.execute('SELECT * FROM scales WHERE id=? AND job=?',(sid,jid)).fetchone();require(r is not None and r['status']=='done','scale not ready');x=unseal(r['result'],r['result_sha']);frame=unpack_frame(x['frame'])
            if name=='preview.png':return png_bytes(frame),'image/png'
            if name=='result.json':return encode({k:v for k,v in x.items() if k!='frame'}),'application/json'
            if name=='diff.png' and r['reference']:return diff_png(self._target(c,r['reference'])[1],frame),'image/png'
            raise ValueError('no such scale artifact')
    def delete(self,jid):
        with self.tx(True) as c:
            self._job(c,jid);require(not c.execute("SELECT 1 FROM chains WHERE job=? AND status IN ('queued','running')",(jid,)).fetchone() and not c.execute("SELECT 1 FROM scales WHERE job=? AND status IN ('queued','running')",(jid,)).fetchone(),'pause or finish active tasks before deletion');c.execute('DELETE FROM jobs WHERE id=?',(jid,));c.execute('DELETE FROM targets WHERE hash NOT IN (SELECT target FROM jobs UNION SELECT target FROM memory UNION SELECT reference FROM scales WHERE reference IS NOT NULL)')
    def validation(self,jid,idx,owner,physical):
        require(type(physical) is int and 0<=physical<=(2 if self.mode=='canonical-pair' else 1),'resume replay count')
        with self.tx(True) as c:
            r=self._chain(c,jid,idx);require(r['status']=='running' and r['owner']==owner,'validation claim');c.execute('UPDATE chains SET validation=validation+? WHERE job=? AND idx=?',(physical,jid,idx))
    def reconcile_runtime(self,runtime):
        with self.tx(True) as c:
            c.execute("UPDATE chains SET status='interrupted',error='Native runtime or source changed; cannot resume this checkpoint.',updated=? WHERE status='queued' AND job IN (SELECT id FROM jobs WHERE runtime<>?)",(now(),text(runtime)))
            c.execute("UPDATE scales SET status='error',error='Native runtime changed',updated=? WHERE status='queued' AND job IN (SELECT id FROM jobs WHERE runtime<>?)",(now(),text(runtime)))
