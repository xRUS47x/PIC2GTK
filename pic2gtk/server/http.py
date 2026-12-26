"""Local browser/API boundary. GTK is never called from HTTP threads."""
import argparse,base64,binascii,ipaddress,json,signal,socket,threading,traceback
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from pic2gtk.core.integrity import require,load,encode
from pic2gtk.core.limits import MAX_BUDGET
from pic2gtk.server.preferences import validate_form
from pic2gtk.server.live_preview import compare as live_compare
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.server.guided import resolve
from pic2gtk.core.atomic_io import atomic
from pic2gtk.server.http_support import Handler as BaseHandler,bind_settings,authority
from pic2gtk.storage.store import ROOT,Store,png_decode,WinnerChanged
from pic2gtk.server.workers import Pool,exclusive
from pic2gtk.storage.audit import audit,diagnostic
from pic2gtk.server.jobs import runtime_of,import_qualified
from pic2gtk.server.profile import adaptive_profile,load_adaptive,preferred_chains,effective_cpus,choose,save,cpu_count
from pic2gtk.rendering.native import Native
from pic2gtk.server.runtime_scaling import Supervisor
from pic2gtk.server.strategy_profile import calibrate,load_profile,recommendation,conservative,SCHEMA as STRATEGY_SCHEMA

MAX_REQUEST=8*1024*1024
STATIC={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','application/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/alpha':('spatial.html','text/html; charset=utf-8'),'/alpha-manual':('alpha.html','text/html; charset=utf-8'),'/alpha-fit.js':('alpha-fit.js','application/javascript; charset=utf-8'),'/alpha.js':('alpha.js','application/javascript; charset=utf-8'),'/alpha.css':('alpha.css','text/css; charset=utf-8'),'/spatial':('spatial.html','text/html; charset=utf-8'),'/spatial.js':('spatial.js','application/javascript; charset=utf-8'),'/spatial-core.js':('spatial-core.js','application/javascript; charset=utf-8'),'/spatial.css':('spatial.css','text/css; charset=utf-8')}


def data_dir(mode,path=None):
    root=ROOT/'data'/('memory' if mode=='canonical-pair' else 'memory-screen') if path is None else Path(path).absolute()
    require(root==root.resolve() and root.is_relative_to(ROOT) and root!=ROOT,'data directory must be inside project without symlinks');root.mkdir(parents=True,exist_ok=True);return root

def read_settings(root):
    p=root/'settings.json';require(not p.is_symlink(),'unsafe settings file')
    if p.exists():
        x=load(p);require(x.get('schema')=='p3-settings-v1' and x.get('theme') in ('dark','light'),'settings schema');
        if 'form' in x:validate_form(x['form'])
        return x
    return dict(schema='p3-settings-v1',host='localhost',port=8787,workers='auto',theme='dark')

def decode_image(v):
    require(isinstance(v,str) and 0<len(v)<=5600000,'image base64 limit');return base64.b64decode(v,validate=True)


class Handler(BaseHandler):
    def log_message(self,fmt,*args):
        # Poll traffic is intentionally not persisted.
        if len(args)>1 and str(args[1]).startswith(('4','5')):super().log_message(fmt,*args)
    def guard(self,post=False):
        if not self.local(navigation=not post) or self.headers.get('Sec-Fetch-Site')=='cross-site' or (post and (self.headers.get_all('X-PIC2GTK-Client',[])!=['rc4-p3'] or self.headers.get('Origin') not in ('http://'+self.headers.get('Host',''),))):
            self.reply(403,{'error':'Host/origin/client not allowed'});return False
        return True
    def body_json(self):
        require(self.headers.get_all('Transfer-Encoding',[])==[] and len(self.headers.get_all('Content-Length',[]))==1 and self.headers.get('Content-Type','').split(';')[0].strip().lower()=='application/json','JSON request required')
        n=int(self.headers['Content-Length']);require(0<n<=MAX_REQUEST,'request size');raw=self.rfile.read(n);require(len(raw)==n,'truncated request');v=json.loads(raw,parse_constant=lambda k:(_ for _ in ()).throw(ValueError('nonfinite JSON')));require(type(v) is dict,'object required');return v
    def route(self):
        u=urlsplit(self.path);require(not u.scheme and not u.netloc and not u.fragment and '%' not in u.path and '\\' not in u.path,'invalid request path');return u.path,parse_qs(u.query,strict_parsing=True) if u.query else {}
    def handle_error(self,ex):
        if isinstance(ex,WinnerChanged):self.reply(409,{'error':str(ex)});return
        if isinstance(ex,(ValueError,TypeError,KeyError,IndexError,binascii.Error,OSError)):
            self.reply(400,{'error':str(ex)[:500]})
        else:
            traceback.print_exc();self.reply(500,{'error':'Internal error; check server log'})
    def do_GET(self):
        if not self.guard():return
        try:
            path,q=self.route();server=self.server;store=server.store
            if path=='/favicon.ico':self.send_bytes(204,b'','image/x-icon');return
            if path in STATIC:
                require(not q,'unexpected query');name,mime=STATIC[path];self.send_bytes(200,(ROOT/'pic2gtk/web'/name).read_bytes(),mime);return
            if path=='/api/status':self.reply(200,dict(version='1.0 RC6-P11 EN.3',runtime=server.pool.info,workers=server.pool.status(),worker_selection=server.selection,memory_winners=store.memory_count(),theme=server.settings['theme'],max_budget=MAX_BUDGET,form=server.settings.get('form'),max_workers=server.worker_limit,max_chains=32,performance_profile=server.performance));return
            if path=='/api/jobs':
                require(q in ({},{'summary':['1']}),'jobs query');self.reply(200,store.job_index() if q else store.jobs());return
            parts=path.strip('/').split('/')
            require(len(parts)>=3 and parts[:2]==['api','jobs'] and len(parts[2])==32 and all(ch in '0123456789abcdef' for ch in parts[2]),'unknown path');jid=parts[2]
            if len(parts)==3:self.reply(200,server.job(jid));return
            if len(parts)==4 and parts[3]=='preview':
                require({'generation','shadow'}<=set(q)<={'generation','shadow','recommended'} and all(len(v)==1 for v in q.values()) and q['shadow'][0] in ('0','1') and q.get('recommended',['0'])[0] in ('0','1'),'preview query')
                self.reply(200,store.preview(jid,q['generation'][0],q['shadow'][0]=='1',q.get('recommended',['0'])[0]=='1'));return
            if len(parts)==5 and parts[3]=='artifact':
                require(set(q)<={'generation'} and all(len(v)==1 for v in q.values()),'artifact query');data,mime=store.artifact(jid,parts[4],q.get('generation',[None])[0]);self.send_bytes(200,data,mime);return
            if len(parts)==4 and parts[3]=='diagnostic':
                with server.mutations:data=diagnostic(store,jid)
                self.send_bytes(200,data,'application/zip');return
            if len(parts)==6 and parts[3]=='scales':data,mime=store.scale_result(jid,parts[4],parts[5]);self.send_bytes(200,data,mime);return
            self.reply(404,{'error':'Not found'})
        except Exception as ex:self.handle_error(ex)
    def do_POST(self):
        if not self.guard(True):return
        try:
            path,q=self.route();require(not q,'unexpected query');v=self.body_json();server=self.server;store=server.store;runtime=server.pool.info
            if path=='/api/css-preview':
                require(set(v) in ({'job','css'},{'png','css'},{'png','css','overlay'}),'Preview fields')
                if 'job' in v:
                    jid=v['job'];require(isinstance(jid,str) and len(jid)==32 and all(ch in '0123456789abcdef' for ch in jid),'Preview job ID')
                    target=store.preview_target(jid)
                else:
                    target=bind(png_decode(decode_image(v['png'])),v.get('overlay'),png_decode)
                if not server.preview_lock.acquire(blocking=False):
                    self.reply(409,{'error':'Another native CSS preview is in progress'});return
                try:self.reply(200,live_compare(target,v['css']))
                finally:server.preview_lock.release()
                return
            with server.mutations:
                if path=='/api/plan':
                    require(set(v)=={'w','h','overlay','profile'},'plan fields')
                    self.reply(200,resolve(server,**v))
                    return
                if path=='/api/jobs':
                    plan=None
                    if 'profile' in v:
                        require(set(v)<={'profile','png','name','overlay','reuse','remember','seed_css','output_selector'},'Use profile and manual settings separately')
                        raw=decode_image(v['png'])
                        h,w=png_decode(raw).shape[:2]
                        plan=resolve(server,v.pop('profile'),w,h,v.get('overlay') is not None)
                        if server.settings['workers']=='auto' and not v.get('seed_css'):
                            from pic2gtk.server.guided import apply_matrix
                            apply_matrix(plan,runtime,raw,v.get('overlay'),server.worker_limit)
                        v.update(budget=plan['budget'],dynamic_budget=plan['dynamic_budget'],seed=plan['seed'])
                        v.setdefault('reuse',True)
                    require(set(v)<={'png','name','budget','chains','seed','reuse','remember','seed_css','adaptive_math','output_selector','overlay','cooperative','async_cooperation','cost_aware','quality_depth','dynamic_budget'},'job fields')
                    if plan is None:raw=decode_image(v['png']);h,w=png_decode(raw).shape[:2]
                    chains=v.get('chains','auto')
                    cooperative=v.get('cooperative',False);require(type(cooperative) is bool,'Cooperative search')
                    depth=v.get('quality_depth',False);require(type(depth) is bool,'Quality-oriented search')
                    dynamic=v.get('dynamic_budget',False);require(type(dynamic) is bool,'Dynamic budget allocation')
                    options=dict(cooperative=cooperative,quality_depth=depth,dynamic_budget=dynamic,async_cooperation=v.get('async_cooperation',False),cost_aware=v.get('cost_aware',False))
                    auto=chains=='auto'
                    rec=plan or server.execution(w,h,v.get('overlay') is not None,v['budget'],options)
                    if auto:chains=rec['chains']
                    require(type(chains) is int and 1<=chains<=32,'Maximum 32 search chains')
                    # Explicit chain count is not an implicit request to run
                    # every chain simultaneously in automatic worker mode.
                    workers=min(chains,rec['workers'] if server.settings['workers']=='auto' else server.worker_limit)
                    if not auto and server.performance is not None and server.performance.get('schema')!=STRATEGY_SCHEMA:workers=min(chains,server.worker_limit)
                    jid=store.create(raw,v.get('name','PNG'),v['budget'],chains,v.get('seed',127),runtime,initial_plan=plan,reuse=v.get('reuse',False),remember=v.get('remember',True),seed_css=v.get('seed_css',''),adaptive_math=v.get('adaptive_math',False),output_selector=v.get('output_selector',''),overlay=v.get('overlay'),cooperative=cooperative,async_cooperation=v.get("async_cooperation",False),cost_aware=v.get("cost_aware",False),quality_depth=depth,dynamic_budget=dynamic,worker_limit=workers,worker_mode="auto" if server.settings["workers"]=="auto" else "manual")
                    # Existing pool may execute immediately. Additional slots never
                    # invalidate the job if their startup fails.
                    server.ensure_workers(workers)
                    self.reply(201,{'id':jid,'chains':chains,'workers':workers,**({'plan':plan} if plan else {})});return
                if path=='/api/settings':
                    require(bool(v) and set(v)<={'theme','form'},'settings fields')
                    if 'theme' in v:require(v['theme'] in ('dark','light'),'theme setting')
                    form=validate_form(v['form']) if 'form' in v else None
                    updated=dict(server.settings)
                    accepted=form is None or form['updated']>=updated.get('form',{}).get('updated',0)
                    if accepted:
                        if 'theme' in v:updated['theme']=v['theme']
                        if form is not None:updated['form']=form
                    atomic(server.root/'settings.json',updated);server.settings.update(updated)
                    self.reply(200,{'theme':updated['theme'],'form':updated.get('form')});return
                parts=path.strip('/').split('/');require(len(parts)==4 and parts[:2]==['api','jobs'] and len(parts[2])==32 and all(ch in '0123456789abcdef' for ch in parts[2]),'unknown path');jid,action=parts[2:]
                if action=='pause':require(not v,'pause fields');store.pause(jid)
                elif action=='workers':
                    require(set(v)=={'workers'},'Worker fields')
                    j=store.job(jid)
                    workers=server.job_workers(j) if v['workers']=='auto' else v['workers']
                    require(type(workers) is int and 1<=workers<=server.worker_limit,'Worker limit')
                    store.set_worker_limit(jid,runtime,workers,"auto" if v["workers"]=="auto" and server.settings["workers"]=="auto" else "manual");server.ensure_workers(workers)
                elif action=='enable-dynamic':
                    require(not v,"strategy fields");store.enable_dynamic(jid,runtime)
                    j=store.job(jid)
                    if j["worker_mode"]=="auto":
                        workers=server.job_workers(j);store.set_worker_limit(jid,runtime,workers);server.ensure_workers(workers)
                elif action=='resume':
                    require(set(v)<={'extra'},'resume fields');j=store.job(jid)
                    workers=min(j['worker_limit'],server.worker_limit) if j['worker_limit_configured'] else server.job_workers(j)
                    store.set_worker_limit(jid,runtime,workers);server.ensure_workers(workers);store.resume(jid,runtime,v.get('extra',0))
                elif action=='expand-chains':
                    require(set(v)<={'chains','extra'} and 'chains' in v,'Search chain fields');j=store.job(jid)
                    chains=v['chains'];extra=v.get('extra',0)
                    dynamic=v.get('dynamic_budget',False);require(type(dynamic) is bool,'Dynamic budget allocation')
                    if chains=='auto':chains=server.recommend(j['w'],j['h'],bool(j['overlay']),j['budget']-j['physical']+extra)
                    require(type(chains) is int and 1<=chains<=32,'Maximum 32 search chains')
                    store.expand_chains(jid,runtime,chains,extra);workers=min(chains,server.worker_limit) if server.performance and server.performance.get('schema')!=STRATEGY_SCHEMA else min(j['worker_limit'],server.worker_limit);store.set_worker_limit(jid,runtime,workers);server.ensure_workers(workers)
                elif action=='delete':require(not v,'delete fields');store.delete(jid);self.reply(200,{'deleted':jid});return
                elif action=='scale':
                    require(set(v)<={'w','h','reference','generation'},'scale fields');sid=store.scale_create(jid,v['w'],v['h'],decode_image(v['reference']) if v.get('reference') else None,v['generation'],runtime);self.reply(201,{'id':sid});return
                else:raise ValueError('unknown action')
                self.reply(200,server.job(jid))
        except Exception as ex:self.handle_error(ex)


class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,root,store,pool,settings,selection,allow_lan=False,performance=None,worker_limit=None):
        name,bind,family=bind_settings(settings['host'],allow_lan);self.address_family=family;require(type(settings['port']) is int and 0<=settings['port']<=65535,'port range');super().__init__((bind,settings['port']),Handler)
        self.root=root;self.store=store;self.pool=pool;self.settings=settings;self.selection=selection;self.performance=performance;self.worker_limit=worker_limit if worker_limit is not None else getattr(pool,'count',1);self.mutations=threading.RLock();self.preview_lock=threading.Lock();port=self.server_address[1];names={name,bind}
        if bind=='127.0.0.1':names.add('localhost')
        self.allowed_hosts={authority(h,port) for h in names};self.url='http://'+authority(name,port)+'/'
        self.supervisor=Supervisor(self)

    def job(self,jid):
        j=self.store.job(jid);j.update(self.supervisor.detail(jid));return j

    def execution(self,w,h,overlay,budget,flags):
        require(type(budget) is int and budget>=32,'Render budget')
        if self.settings['workers']!='auto':
            n=max(1,min(self.worker_limit,max(1,budget//256)))
            if (flags.get('cooperative') or flags.get('async_cooperation')) and budget>=64 and self.worker_limit>=2:n=max(2,n)
            return dict(chains=n,workers=n)
        if self.performance is not None and self.performance.get('schema')!=STRATEGY_SCHEMA:
            n=preferred_chains(self.performance,w,h,overlay,budget,self.worker_limit)
            return dict(chains=n,workers=n)
        return recommendation(self.performance,w,h,overlay,budget,self.worker_limit,flags)

    def job_workers(self,j):
        flags=dict(dynamic_budget=bool(j['dynamic_budget']),quality_depth=bool(j['quality_depth']),cooperative=j['cooperation'] is not None,async_cooperation=j['async_cooperation'],cost_aware=j['cost_aware'])
        return min(len(j['chains']),self.execution(j['w'],j['h'],bool(j['overlay']),j['budget'],flags)['workers'])

    def recommend(self,w,h,overlay,budget):
        return self.execution(w,h,overlay,budget,{})['chains']

    def ensure_workers(self,count):
        try:
            if hasattr(self.pool,'grow'):self.pool.grow(min(count,self.worker_limit))
        except Exception as exc:
            print('RC510_WORKER_GROW_FAILED',str(exc),flush=True)
            self.selection+=' · additional workers unavailable'

def check_port(settings,allow_lan=False):
    _,bind,family=bind_settings(settings['host'],allow_lan)
    require(type(settings['port']) is int and 0<=settings['port']<=65535,'port range')
    with socket.socket(family,socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:sock.bind((bind,settings['port']))
        except OSError as exc:raise SystemExit(f"Port {settings['port']} unavailable: {exc}. Select another port with bash start.sh --port 8788.") from exc

def serve(root,store,cli,args):
    settings=read_settings(root)
    for key in ('host','port','workers'):
        value=getattr(args,key,None)
        if value is not None:settings[key]=value
    check_port(settings,args.allow_lan)
    with Native(cli) as n:runtime=runtime_of(n)
    path=root/'strategy_profile.json';performance=load_profile(path,runtime);requested=settings['workers']
    if requested=='auto':
        limit=effective_cpus()
        if performance is None:
            print('RC6P11_PROFILE_START: strategy-aware search benchmark (approx. 120 s maximum)',flush=True)
            try:
                performance=calibrate(cli,root);save(path,performance)
            except Exception as exc:
                print('RC510_PROFILE_FALLBACK',str(exc),flush=True)
        count=min(2,limit)  # grow lazily to measured per-job concurrency
        selection=('Automatic strategy profile'+(' (partial benchmark)' if not performance['complete'] else '')) if performance else 'Fallback without complete search profile'
    else:
        count,selection=choose(root/'worker_profile.json',runtime,requested);limit=count;performance=None
    pool=Pool(store,cli,count)
    try:
        pool.start();require(pool.info==runtime,'worker runtime changed');server=Server(root,store,pool,settings,selection,args.allow_lan,performance,limit);atomic(root/'settings.json',settings)
        print('PIC2GTK_RC6_P11_READY',server.url,'mode',store.mode,'workers',count,selection,flush=True)
        if args.allow_lan:print('WARNING: LAN access has no login or TLS. Trusted network only.',flush=True)
        signal.signal(signal.SIGTERM,lambda *_:(_ for _ in ()).throw(KeyboardInterrupt()))
        server.supervisor.start()
        try:server.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:pass
        finally:server.supervisor.close();server.server_close()
    finally:pool.close()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['serve','profile','audit','import-winner']);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true');p.add_argument('--data-dir');p.add_argument('--host');p.add_argument('--port',type=int);p.add_argument('--workers');p.add_argument('--allow-lan',action='store_true');p.add_argument('--max-workers',type=int,default=effective_cpus());p.add_argument('--samples',type=int,default=64);p.add_argument('--strategies',nargs='+',default=['independent','dynamic']);p.add_argument('--families',nargs='+',default=['overlay-escape','overlay','small','medium']);p.add_argument('--counts',nargs='+',type=int);p.add_argument('--repeats',type=int,default=1);p.add_argument('--deadline',type=int,default=120);p.add_argument('--png');p.add_argument('--css');p.add_argument('--job');a=p.parse_args();mode='source-only' if a.source_only else 'canonical-pair';root=data_dir(mode,a.data_dir)
    cli=str(Path(a.cli).resolve()) if a.cli else None
    if cli and a.command!='audit':require(Path(cli).is_file(),'canonical exporter missing')
    with exclusive(root/'instance.lock'):
        store=Store(root/'memory.sqlite3',mode)
        if a.command=='serve':serve(root,store,cli,a)
        elif a.command=='profile':r=calibrate(cli,root,a.max_workers,a.samples,a.deadline,a.strategies,a.repeats,a.counts,a.families);save(root/'strategy_profile.json',r);print('RC6P11_PROFILE_SELECTED',r['strategies'], 'complete',r['complete'],flush=True)
        elif a.command=='audit':print(json.dumps(audit(store,a.job),indent=2,ensure_ascii=False))
        else:
            require(a.png and a.css,'--png and --css required');raw=Path(a.png).read_bytes();css=Path(a.css).read_text(encoding='utf-8')
            with Native(cli) as native:print(json.dumps(import_qualified(store,native,raw,css),indent=2))
if __name__=='__main__':main()
