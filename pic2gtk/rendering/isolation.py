"""Conservative process isolation for GTK's order-dependent shadow masks.

A child never sees a different paint geometry. Only complete single-rule
production CSS with explicit resets and numeric RGBA/px shadows can share a
geometry namespace. Unknown presentations use an exact-CSS namespace;
ordinary zero-blur production CSS remains on the direct fast path.
"""
from collections import OrderedDict
from pathlib import Path
import fcntl, hashlib, os, re, select, shutil, struct, subprocess, tempfile, time
from functools import lru_cache
import sys, errno
import numpy as np
from pic2gtk.core.paths import ROOT
from pic2gtk.core.timing import CURRENT,stage,count
from pic2gtk.export.css_tokens import split

POLICY='geometry-isolated-v1'
LIMIT=5
PROTECTED=3
NUM=r'-?(?:\d+(?:\.\d+)?|\.\d+)'
SHADOW=re.compile(rf'(?:(inset) )?({NUM})px ({NUM})px ({NUM})px ({NUM})px rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*({NUM})\s*\)')
REQUIRED={'background-color','background-image','border-color','border-image','border-radius','border-style','border-width','box-shadow','margin','outline','padding'}
OPTIONAL={'border','background-position','background-size','background-repeat','min-height','min-width'}

@lru_cache(maxsize=512)
def geometry(css):
    # Reject multiple rules, missing resets, or unknown shorthand from pooling.
    m=re.fullmatch(r'\s*button\.pic2gtk\s*\{([^{}]*)\}\s*',css,re.S)
    if not m:return ('exact',css)
    decl={}
    for part in m[1].split(';'):
        if not part.strip():continue
        k,sep,v=part.partition(':');k=k.strip()
        if not sep or k in decl:return ('exact',css)
        decl[k]=' '.join(v.split())
    if not REQUIRED<=decl.keys() or not decl.keys()<=REQUIRED|OPTIONAL:return ('exact',css)
    if decl.get('border','0') not in ('0','0px','none') or decl['border-image']!='none' or decl['outline']!='none':return ('exact',css)
    if decl['box-shadow']=='none':return None
    shadows=[]
    for s in split(decl['box-shadow']):
        q=SHADOW.fullmatch(' '.join(s.split()))
        if q is None:return ('exact',css)
        inset,x,y,blur,spread,r,g,b,a=q.groups()
        # Transparent shadows may be skipped by GTK, affecting which mask is
        # first. Keep transparency in the key; RGB and nonzero opacity do not
        # affect mask generation. Numeric strings retain exact CSS precision.
        shadows.append((bool(inset),x,y,blur,spread,float(a)==0))
    if all(float(s[3])==0 for s in shadows):return None
    # Include every non-paint geometry declaration, not just border radius;
    # normalize canonical exporter's redundant initial border reset.
    key=tuple(sorted((k,v) for k,v in decl.items() if k not in
        ('background-color','background-image','border-color','box-shadow','border')))
    return ('geometry',key,tuple(shadows))

def helper_path():
    root=ROOT/'data/runtime/build'
    if root!=root.resolve():raise ValueError('unsafe native build path')
    root.mkdir(parents=True,exist_ok=True)
    source=Path(__file__).with_name('isolated_gtk.c')
    key=hashlib.sha256(source.read_bytes()).hexdigest()[:20]
    path=root/('pic2gtk-shadow-'+key)
    lock=root/'shadow-build.lock'
    if lock.is_symlink():raise ValueError('unsafe helper lock')
    with lock.open('a+b') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        if path.is_symlink():raise ValueError('unsafe helper path')
        if not path.is_file():
            cc=shutil.which('cc')
            if not cc:raise RuntimeError('Native shadow isolation requires the system C compiler (cc)')
            fd,name=tempfile.mkstemp(prefix='shadow-',dir=root);os.close(fd)
            try:
                subprocess.run([cc,'-std=c11','-O2','-Wall','-Wextra','-Werror',str(source),'-o',name,
                    '-Wl,-l:libgtk-3.so.0','-Wl,-l:libgobject-2.0.so.0','-Wl,-l:libglib-2.0.so.0','-Wl,-l:libcairo.so.2'],
                    check=True,timeout=60)
                os.chmod(name,0o700);os.replace(name,path)
            finally:Path(name).unlink(missing_ok=True)
    return path

START_PHASES = {3:"owner",5:"hello_write",20:"gtk_init_check",21:"gtk_version",
                22:"widget",23:"context_settings",24:"event_drain",25:"theme",26:"clock"}

class StartupError(RuntimeError):
    """No CSS request was sent. Only known transient start failures may retry."""
    def __init__(self,phase,rc,pid,detail,retryable=False):
        self.phase,self.rc,self.retryable=phase,rc,retryable
        super().__init__(f"isolated GTK startup phase={phase} pid={pid} exit={rc} detail={detail}")

class Child:
    def __init__(self,path,identity):
        try:
            self.p=subprocess.Popen([str(path),str(os.getpid())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        except OSError as exc:
            raise StartupError("spawn",None,None,str(exc),exc.errno==errno.EAGAIN) from exc
        try:
            hello=self.read_response(128)
            if hello!=identity.encode():
                raise RuntimeError(f"runtime differs expected={identity} got={hello!r}")
        except BaseException as exc:
            self.close()
            if not isinstance(exc,Exception):raise
            rc=self.p.returncode
            eof=isinstance(exc,EOFError)
            phase=START_PHASES.get(rc,"signal" if rc is not None and rc<0 else "handshake") if eof else "handshake"
            raise StartupError(phase,rc,self.p.pid,str(exc),eof and rc in (20,24)) from exc
    def read_exact(self,n):
        data=bytearray(n);view=memoryview(data);offset=0;deadline=time.monotonic()+15
        while offset<n:
            left=deadline-time.monotonic()
            if left<=0 or not select.select([self.p.stdout],[],[],left)[0]:raise RuntimeError('isolated GTK timeout')
            x=os.readv(self.p.stdout.fileno(),[view[offset:]])
            if not x:raise EOFError(f'isolated GTK child exited pid={self.p.pid} read={offset}/{n}')
            offset+=x
        return data
    def read_response(self,maximum):
        status,n=struct.unpack('<BI',self.read_exact(5))
        if status not in (0,1) or n>max(512,maximum):raise RuntimeError('isolated GTK protocol bounds')
        raw=self.read_exact(n)
        if status:raise ValueError('GTK CSS Parsing: '+raw.decode('utf-8','replace'))
        if n>maximum:raise RuntimeError('isolated GTK output length')
        return raw
    @stage('gtk_transport')
    def render(self,css,w,h):
        data=css.encode('utf-8')
        if not 0<len(data)<=150000 or not 1<=w<=512 or not 1<=h<=512:raise ValueError('isolated GTK request bounds')
        # Bound both write and read, including a stalled native child.
        buf=memoryview(struct.pack('<III',len(data),w,h)+data)
        deadline=time.monotonic()+15
        while buf:
            left=deadline-time.monotonic()
            if left<=0 or not select.select([], [self.p.stdin], [], left)[1]:raise RuntimeError('isolated GTK write timeout')
            written=os.write(self.p.stdin.fileno(),buf[:4096])
            if not written:raise RuntimeError('isolated GTK write failed')
            buf=buf[written:]
        size=w*h*4
        raw=self.read_response(size+24)
        if len(raw)!=size+24:raise RuntimeError('isolated GTK frame size')
        pipe=CURRENT.get()
        if pipe is not None:pipe.split_child(struct.unpack_from('<QQQ',raw,size))
        return np.frombuffer(raw,np.uint8,count=size).reshape(h,w,4)
    def close(self):
        try:
            self.p.stdin.close()
            try:self.p.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                self.p.terminate()
                try:self.p.wait(timeout=.5)
                except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
        finally:self.p.stdout.close()

class IsolatedDraws:
    def __init__(self,draw,gtk,cairo):
        self.direct=draw;self.identity=gtk+'|'+cairo;self.children=OrderedDict();self.path=None
        self.hits=self.starts=self.direct_draws=0
        self.start_failures=self.retries=0
        self.hot=OrderedDict()
        self.previous=None
        self.strict=False
        self.evicted=OrderedDict()
        self.upcoming=[]
        self.bursts={}
        self.epoch=0

    def anticipate(self, rules):
        # A hint only. The caller still submits every source/canonical pair
        # in original order. Never measure speculative frames.
        self.upcoming=[geometry(rule) for rule in rules][:32]

    def consume(self, rule):
        if self.upcoming:
            if self.upcoming[0]==geometry(rule):self.upcoming.pop(0)
            else:self.upcoming.clear()

    def quarantine(self):
        # Never retry a failed pair as if it were the same physical draw.
        self.strict=True
        self.close()

    def _evict(self):
        # Two probation slots keep a scan of unique geometries from flushing
        # recurrent ones. Canonical and source in one burst count as one visit.
        def priority(k):
            try:distance=self.upcoming.index(k[2])
            except ValueError:distance=64
            return (distance!=64,-distance,k in self.hot,self.bursts.get(k,0))
        victim=min(self.children,key=priority)
        self.hot.pop(victim,None);self.bursts.pop(victim,None)
        self.evicted[hashlib.sha256(repr(victim).encode()).digest()]=True
        if len(self.evicted)>4096:self.evicted.popitem(last=False)
        self.children.pop(victim).close()

    @stage('gtk_start')
    def _new(self):
        if self.path is None:self.path=helper_path()
        for attempt in range(1,4):
            self.starts+=1
            try:
                return Child(self.path,self.identity)
            except StartupError as exc:
                self.start_failures+=1
                retry=exc.retryable and attempt<3
                print(f"PIC2GTK_GTK_START worker={os.getpid()} attempt={attempt} retry={int(retry)} {exc}",
                      file=sys.stderr,flush=True)
                if not retry:raise
                count('geometry_retry')
                self.retries+=1
                time.sleep(0.05*attempt + (os.getpid()%23)/1000)
    def draw(self,css,w,h,*,cold=False):
        key=geometry(css)
        if key is None and not cold:
            self.direct_draws+=1;return self.direct(css,w,h)
        if cold or self.strict:
            count('geometry_cold' if cold else 'geometry_strict')
            child=self._new()
            try:return child.render(css,w,h)
            finally:child.close()
        key=(w,h,key)
        child=self.children.pop(key,None)
        if child is None:
            token=hashlib.sha256(repr(key).encode()).digest()
            returning=self.evicted.pop(token,None)
            count('geometry_return' if returning else 'geometry_new')
            if len(self.children)>=LIMIT:self._evict()
            child=self._new()
            if returning:
                # A return after eviction is already a second independent visit.
                self.hot[key]=True
                if len(self.hot)>PROTECTED:self.hot.popitem(last=False)
                count('pool_promotions')
        else:
            count('geometry_hit')
            self.hits+=1
            if key!=self.previous:
                self.hot[key]=True
                self.hot.move_to_end(key)
                if len(self.hot)>PROTECTED:self.hot.popitem(last=False)
        if key!=self.previous:
            self.epoch+=1
            if self.epoch%16==0:
                self.bursts={k:v//2 for k,v in self.bursts.items()}
            self.bursts[key]=min(8,self.bursts.get(key,0)+1)
        self.previous=key
        try:
            frame=child.render(css,w,h)
        except BaseException:
            self.hot.pop(key,None);self.bursts.pop(key,None)
            child.close();raise
        self.children[key]=child
        return frame
    def close(self):
        for child in self.children.values():child.close()
        self.upcoming.clear();self.evicted.clear();self.bursts.clear();self.epoch=0
        self.children.clear();self.hot.clear();self.previous=None
