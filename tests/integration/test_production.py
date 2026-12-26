"""Actual GTK acceptance, deliberately separate from source-only/offline tests."""
import argparse,base64,json,os,signal,subprocess,sys,threading,time,urllib.request,urllib.error,zipfile,io
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import require,encode,sha,digest
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.core.models import emit
from pic2gtk.rendering.native import Native
from pic2gtk.validation.synthetic_corpus import make_cases
from pic2gtk.storage.frame_codec import pack_frame
from pic2gtk.core.paths import safe_output
from pic2gtk.reconstruction.search import search
from pic2gtk.core.model_builders import model,linear,radial
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.server.jobs import run_chain,runtime_of,import_qualified
from pic2gtk.storage.audit import audit,diagnostic
from pic2gtk.server.workers import Pool,exclusive
from pic2gtk.server.http import Server,read_settings
from pic2gtk.server.profile import profile,cpu_count,save

def write(p,x):p.write_bytes(encode(x))
def wait(store,jid,predicate,timeout=120):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        j=store.job(jid)
        require(j['status']!='error',str(j['chains']))
        if predicate(j):return j
        time.sleep(.025)
    raise RuntimeError('wait timeout '+str(store.job(jid)))
def same(a,b):
    return all(a[k]==b[k] for k in ('css_sha256','frame_sha256','l1','physical')) and a['policy_stats']['lane_physical']==b['policy_stats']['lane_physical'] and [(x['physical'],x['l1']) for x in a['history']]==[(x['physical'],x['l1']) for x in b['history']]
def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true');p.add_argument('--output',default='data/runtime/production_acceptance');p.add_argument('--profile',action='store_true');a=p.parse_args();out=safe_output(a.output);require(not (out/'direct.sqlite3').exists(),'acceptance output must be new');cli=str(Path(a.cli).resolve()) if a.cli else None;mode='canonical-pair' if cli else 'source-only';cost=2 if cli else 1
    store=Store(out/'direct.sqlite3',mode);rows=[];targets={}
    with Native(cli) as n:
        rt=runtime_of(n)
        complex_model=model([70,45,95,160],[radial([38,60,60,40],[[0,[160,40,120,200]],[100,[80,90,10,0]]]),linear(30,[[0,[90,30,130,100]],[100,[10,20,40,90]]])],(21,27))
        raw_complex=png_bytes(n.frame(complex_model,25,21))
        for name in ('flat','four-layer','complex'):
            raw=raw_complex if name=='complex' else png_bytes(n.frame(next(x['truth'] for x in make_cases() if x['id']==name),19,18));target=png_decode(raw);targets[name]=raw;cap=512*cost;baseline,_=search(n,target,cap,127);jid=store.create(raw,name,cap,1,127,rt,remember=False);owner='acceptance';require(store.claim(owner,rt)==('chain',jid,0),'claim')
            original=store.commit;calls=[0]
            def checkpoint(*args):
                pause=original(*args);calls[0]+=1
                if name!='flat' and calls[0]==2:store.pause(jid);return True
                return pause
            store.commit=checkpoint
            result=run_chain(store,n,rt,jid,0,owner);del store.commit;paused=store.job(jid)['physical'] if result is None else None
            if result is None:
                store=Store(out/'direct.sqlite3',mode);store.resume(jid,rt);require(store.claim(owner,rt)==('chain',jid,0),'resume claim');result=run_chain(store,n,rt,jid,0,owner)
            require(same(result,baseline),'current search parity '+name);rows.append(dict(name=name,pause_physical=paused,physical=result['physical'],l1=result['l1'],css_sha256=result['css_sha256'],frame_sha256=result['frame_sha256'],history_equal=True));print('PASS P3_NATIVE_RESUME_PARITY',rows[-1],flush=True)
        imported=import_qualified(store,n,raw_complex,emit(complex_model));require(imported['mae']==0,'synthetic qualified import');print('PASS qualified import',flush=True)
    write(out/'direct_audit.json',audit(store));store=Store(out/'http.sqlite3',mode);pool=Pool(store,cli,min(2,cpu_count())).start();server=None;http_thread=None
    def api(path,body=None,headers=None):
        h=dict(headers or {});data=None
        if body is not None:h.update({'Content-Type':'application/json','Origin':server.url.rstrip('/'),'X-PIC2GTK-Client':'rc4-p3'});data=encode(body)
        req=urllib.request.Request(server.url.rstrip('/')+path,data=data,headers=h)
        try:
            with urllib.request.urlopen(req,timeout=30) as r:return r.status,r.read()
        except urllib.error.HTTPError as ex:return ex.code,ex.read()
    def create(name,raw,budget,chains=1,reuse=False):
        code,b=api('/api/jobs',dict(name=name,png=base64.b64encode(raw).decode(),budget=budget,chains=chains,seed=127,reuse=reuse));require(code==201,b.decode());return json.loads(b)['id']
    try:
        settings=read_settings(out);settings['port']=0;server=Server(out,store,pool,settings,'acceptance');http_thread=threading.Thread(target=server.serve_forever,daemon=True);http_thread.start();pids=[s['pid'] for s in pool.status()]
        require(api('/')[0]==200 and api('/app.js')[0]==200 and api('/style.css')[0]==200,'static files');require(api('/api/status',headers={'Host':'evil.invalid'})[0]==403,'host guard');require(api('/api/status',headers={'Origin':'http://evil.invalid'})[0]==403,'origin guard')
        require(api('/api/jobs',dict(png='!',budget=64))[0]==400,'invalid PNG')
        jid=create('flat',targets['flat'],128*cost);j=wait(store,jid,lambda x:x['status']=='done');require(j['best']['l1']==0 and j['best']['replayed'],'flat exact');warm=create('warm',targets['flat'],128*cost,reuse=True);q=wait(store,warm,lambda x:x['status']=='done');require(q['warm_provenance'] and q['physical']==cost,'qualified memory reuse')
        code,b=api('/api/jobs/'+jid+'/scale',dict(w=64,h=32,generation=j['best']['generation']));require(code==201,b.decode());sid=json.loads(b)['id'];wait(store,jid,lambda x:any(s['id']==sid and s['status']=='done' for s in x['scales']));require(api('/api/jobs/'+jid+'/scales/'+sid+'/preview.png')[0]==200,'native scale preview');require([s['pid'] for s in pool.status()]==pids,'persistent worker identity')
        parallel=create('parallel',raw_complex,1024*cost,min(2,cpu_count()));wait(store,parallel,lambda x:x['physical']>0 and x['status']=='running');require(api('/api/jobs/'+parallel+'/pause',{})[0]==200,'API pause');q=wait(store,parallel,lambda x:x['status']=='paused');require(q['physical']<q['budget'],'pause before cap');print('PASS P3_HTTP_WORKERS_PAUSE',q['physical'],flush=True)
    finally:
        if server:server.shutdown();server.server_close();http_thread.join(5)
        pool.close()
    store=Store(out/'http.sqlite3',mode);pool=Pool(store,cli,min(2,cpu_count())).start()
    try:
        store.resume(parallel,pool.info);j=wait(store,parallel,lambda x:x['status']=='done');store.resume(parallel,pool.info,128*cost);q=wait(store,parallel,lambda x:x['status']=='done');require(q['budget']==j['budget']+128*cost and q['best']['l1']<=j['best']['l1'],'budget extension');parallel_report=dict(before=j['physical'],extended=q['physical'],budget=q['budget']);print('PASS P3_REOPEN_EXTENSION',j['physical'],q['physical'],flush=True)
        crash=store.create(raw_complex,'crash',512*cost,1,127,pool.info,remember=False);j=wait(store,crash,lambda x:x['physical']>0 and x['status']=='running');
        with store.tx() as c:owner=c.execute('SELECT owner FROM chains WHERE job=?',(crash,)).fetchone()[0]
        with pool.lock:slot=next(s for s in pool.slots if s['owner']==owner);os.kill(slot['process'].pid,signal.SIGKILL)
        j=wait(store,crash,lambda x:x['status']=='interrupted');require(j['physical']>0,'crash committed state');store.resume(crash,pool.info);j=wait(store,crash,lambda x:x['status']=='done');base=rows[-1];require(j['best']['css_sha256']==base['css_sha256'] and j['best']['frame_sha256']==base['frame_sha256'] and j['physical']==base['physical'],'crash resume parity');print('PASS P3_PROCESS_KILL_RESUME',j['physical'],flush=True)
    finally:pool.close()
    report=audit(store);write(out/'http_audit.json',report);z=diagnostic(store,crash);require(zipfile.ZipFile(io.BytesIO(z)).testzip() is None,'diagnostic CRC');(out/'crash_job_DIAGNOSTIC.zip').write_bytes(z)
    result=dict(schema='p3-production-acceptance-v1',status='PASS',runtime=rt,parity=rows,qualified_import=imported,parallel=parallel_report,http_audit=report['totals'],scope='native source-only screening' if not cli else 'native canonical-pair acceptance; not full production/scale-quality approval')
    if a.profile:
        pr=profile(cli,min(2,cpu_count()),64);save(out/'worker_profile.json',pr);result['profile']=pr
    write(out/'report.json',result);print('PASS P3_PRODUCTION_ACCEPTANCE',digest(out/'report.json'),flush=True)
if __name__=='__main__':main()
