"""Persistent process-isolated GTK contexts. Each chain owns a full P2 state.
Parallel chains split one total budget; no unverified shared-candidate injection.
"""
import ctypes,fcntl,multiprocessing as mp,os,signal,threading,time,uuid,traceback,queue
from contextlib import contextmanager
from pathlib import Path
from pic2gtk.core.integrity import require
from pic2gtk.rendering.native import Native
from pic2gtk.storage.store import Store
from pic2gtk.server.jobs import runtime_of,run_chain,run_scale


@contextmanager
def exclusive(path):
    path=Path(path);require(not path.is_symlink(),'unsafe server lock')
    with open(path,'a+b') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Another PIC2GTK process owns this data directory') from None
        try:yield
        finally:fcntl.flock(f,fcntl.LOCK_UN)


def parent_guard(parent):
    # Native GTK runtime is Linux-only. Prevent orphan workers writing after
    # the exclusive server owner has died (also check race before prctl).
    require(ctypes.CDLL(None,use_errno=True).prctl(1,signal.SIGTERM,0,0,0)==0,'parent death guard failed')
    if os.getppid()!=parent:os._exit(3)


def worker_main(path,mode,cli,owner,stop,ready,parent):
    parent_guard(parent);signal.signal(signal.SIGINT,signal.SIG_IGN)
    try:
        store=Store(path,mode)
        with Native(cli) as native:
            runtime=runtime_of(native);ready.send(('ready',runtime));ready.close()
            while not stop.is_set():
                task=store.claim(owner,runtime)
                if task is None:stop.wait(.25);continue
                kind,key,idx=task
                try:
                    if kind=='chain':run_chain(store,native,runtime,key,idx,owner,stop)
                    else:run_scale(store,native,runtime,key,owner)
                except Exception as ex:
                    message=f'{type(ex).__name__}: {ex}'[:1200]
                    if kind=='chain':store.leave(key,idx,owner,'error',message)
                    else:store.scale_finish(key,owner,None,message)
                    print('P3_WORKER_ERROR',owner,key,message,flush=True)
                    # A stream error cannot be repaired by silently falling back.
                    if native.exporter is not None and native.exporter.failed:raise
    except BaseException as ex:
        try:ready.send(('error',f'{type(ex).__name__}: {ex}'))
        except Exception:pass
        raise


class StopFlag:
    """One-way, lock-free byte flag. A killed worker cannot orphan an Event
    condition lock while sleeping. Worker reads are only cancellation polls."""
    def __init__(self,ctx):self.flag=ctx.RawValue('b',0)
    def is_set(self):return bool(self.flag.value)
    def set(self):self.flag.value=1
    def wait(self,seconds):
        if not self.is_set():time.sleep(seconds)
        return self.is_set()


class Pool:
    def __init__(self,store,cli,count):
        require(type(count) is int and 1<=count<=32,'worker count');self.store=store;self.cli=str(cli) if cli else None;self.count=count;self.ctx=mp.get_context('spawn');self.stop=StopFlag(self.ctx);self.slots=[];self.info=None;self.thread=None;self.lock=threading.RLock();self.closing=threading.Event();self.monitor_exit=threading.Event();self.growth=queue.Queue()
    def _spawn(self,i,restarts=0):
        owner=f'w{i}-{uuid.uuid4().hex[:12]}';rx,tx=self.ctx.Pipe(False);p=self.ctx.Process(target=worker_main,args=(str(self.store.path),self.store.mode,self.cli,owner,self.stop,tx,os.getpid()),name=f'pic2gtk-native-{i}');p.start();tx.close()
        return dict(index=i,owner=owner,process=p,rx=rx,restarts=restarts,ready=False,error=None)
    def _await(self,s):
        try:
            require(s['rx'].poll(30),'native worker startup timeout');status,value=s['rx'].recv();require(status=='ready',str(value));require(self.info is None or self.info==value,'native worker runtime mismatch');self.info=value;s['ready']=True
        finally:s['rx'].close()
    def start(self):
        self.store.abandoned()
        try:
            for i in range(self.count):self.slots.append(self._spawn(i))
            for s in self.slots:self._await(s)
            self.store.reconcile_runtime(self.info)
        except BaseException:self.close();raise
        self.thread=threading.Thread(target=self._monitor,name='p3-worker-supervisor',daemon=True);self.thread.start();return self
    def _monitor(self):
        # On Linux PR_SET_PDEATHSIG follows the creating thread. All elastic
        # spawns must therefore originate here, never in transient HTTP threads.
        while not self.monitor_exit.wait(.25):
            if self.closing.is_set():continue
            try:
                request=self.growth.get_nowait()
            except queue.Empty:request=None
            if request:
                count,done,result=request
                try:self._grow(count)
                except BaseException as ex:result['error']=ex
                finally:done.set()
            with self.lock:
                if self.closing.is_set():continue
                for i,s in enumerate(self.slots):
                    if s['process'].is_alive() or not s['ready']:continue
                    s['process'].join();self.store.abandoned(s['owner']);s['ready']=False;s['error']='Worker exited'
                    if s['restarts']>=3:continue
                    try:
                        n=self._spawn(i,s['restarts']+1);self.slots[i]=n;self._await(n)
                    except Exception as ex:
                        n=self.slots[i];n['error']=str(ex);n['ready']=False
                        if n['process'].is_alive():n['process'].terminate();n['process'].join(5)
    def grow(self,count):
        """Schedule additional slots through the long-lived supervisor."""
        require(type(count) is int and 1<=count<=32 and not self.closing.is_set(),'worker count or shutdown')
        if count<=self.count:return
        require(self.thread is not None and self.thread.is_alive(),'worker supervisor unavailable')
        done=threading.Event();result={};self.growth.put((count,done,result))
        require(done.wait(35*count),'worker growth timeout')
        if 'error' in result:raise result['error']

    def _grow(self,count):
        with self.lock:
            pending=[]
            try:
                for i in range(len(self.slots),count):
                    require(not self.closing.is_set(),'worker pool closing')
                    pending.append(self._spawn(i))
                while pending:
                    s=pending[0];self._await(s)
                    self.slots.append(s);self.count=len(self.slots);pending.pop(0)
            except BaseException:
                for s in pending:
                    p=s['process']
                    if p.is_alive():p.terminate();p.join(5)
                    if p.is_alive():p.kill();p.join()
                    self.store.abandoned(s['owner']);s['rx'].close()
                raise
    def status(self):
        with self.lock:return [dict(index=s['index'],pid=s['process'].pid,alive=s['ready'] and s['process'].is_alive(),restarts=s['restarts'],error=s['error']) for s in self.slots]
    def close(self):
        self.closing.set();self.stop.set()
        try:self.store.pause_all()
        except Exception:pass
        # Keep the supervisor alive until its child processes have exited.
        # Synchronize with any in-flight spawn; no new spawns after closing.
        with self.lock:
            deadline=time.monotonic()+30
            for s in self.slots:s['process'].join(max(0,deadline-time.monotonic()))
            for s in self.slots:
                p=s['process']
                if p.is_alive():p.terminate();p.join(5)
                if p.is_alive():p.kill();p.join()
                self.store.abandoned(s['owner'])
                try:s['rx'].close()
                except Exception:pass
        self.monitor_exit.set()
        if self.thread:self.thread.join(5)
        while True:
            try:_,done,result=self.growth.get_nowait()
            except queue.Empty:break
            result['error']=RuntimeError('worker pool closing');done.set()
