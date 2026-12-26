"""Real HTTP submission of browser-produced overlay objective and native replay."""
import argparse, base64, json, subprocess, threading, urllib.request, urllib.error
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import require,encode
from pic2gtk.core.paths import safe_output
from pic2gtk.rendering.native import Native
from pic2gtk.server.http import Server,read_settings
from pic2gtk.server.jobs import run_chain,runtime_of
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.storage.audit import audit,diagnostic

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true');a=p.parse_args()
    out=safe_output(a.output);require(not any(out.iterdir()),'new empty output directory')
    raw=subprocess.check_output(['node','tests/unit/test_spatial.js','--overlay-fixture'],text=True)
    data=json.loads(next(l.removeprefix('OVERLAY_FIXTURE ') for l in raw.splitlines() if l.startswith('OVERLAY_FIXTURE ')))
    with Native(a.cli) as n:
        rt=runtime_of(n);store=Store(out/'memory.sqlite3',rt['mode'])
        class PoolInfo:
            info=rt
            def status(self):return []
        settings=read_settings(out);settings['port']=0
        server=Server(out,store,PoolInfo(),settings,'overlay-acceptance')
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def api(path,body=None):
            h={};raw=None
            if body is not None:h={'Content-Type':'application/json','Origin':server.url.rstrip('/'),'X-PIC2GTK-Client':'rc4-p3'};raw=encode(body)
            try:
                with urllib.request.urlopen(urllib.request.Request(server.url.rstrip('/')+path,data=raw,headers=h),timeout=30) as r:return r.status,r.read()
            except urllib.error.HTTPError as ex:return ex.code,ex.read()
        try:
            assert b'Extract overlay from screenshot' in api('/')[1]
            body=data|dict(name='Synthetic overlay',budget=128*n.cost,chains=1,seed=127,remember=True,reuse=True,adaptive_math=True,output_selector='.test-overlay')
            bad=body|{'overlay':data['overlay']|{'mask':'AA=='}}
            assert api('/api/jobs',bad)[0]==400 and not store.jobs()
            code,raw=api('/api/jobs',body);assert code==201,raw; jid=json.loads(raw)['id']
            j=store.job(jid);assert j['overlay']['background']=='tile' and j['overlay']['excluded']>0 and not j['remember'] and not j['adaptive_math']
            assert store.claim('overlay',rt)==('chain',jid,0)
            assert api('/api/jobs/'+jid+'/pause',{})[0]==200
            assert run_chain(store,n,rt,jid,0,'overlay') is None
            before=store.job(jid);assert before['status']=='paused'
            assert api('/api/jobs/'+jid+'/resume',{'extra':0})[0]==200
            assert store.claim('overlay',rt)==('chain',jid,0)
            run_chain(store,n,rt,jid,0,'overlay')
            j=store.job(jid);assert j['status']=='done' and j['best']['replayed'] and j['physical']<=j['budget']
            assert j['best']['l1']<=before['best']['l1'] and store.memory_count()==0
            assert j['best']['overlay_metrics']['rgb_mae']<3
            def artifact(name):
                code,raw=api('/api/jobs/'+jid+'/artifact/'+name);assert code==200,raw;return raw
            crop=png_decode(artifact('observed.png'));composite=png_decode(artifact('composite.png'));overlay=png_decode(artifact('best.png'))
            assert np.all(crop[...,3]==255) and np.all(composite[...,3]==255) and np.any(overlay[...,3]<255)
            assert artifact('full.css').startswith(b'.test-overlay')
            mask=np.frombuffer(base64.b64decode(data['overlay']['mask']),np.uint8).reshape(crop.shape[:2])>0
            mae=float(np.abs(composite[mask,:3].astype(int)-crop[mask,:3].astype(int)).mean())
            assert mae==j['best']['overlay_metrics']['rgb_mae']
            report=audit(store,jid);assert report['status']=='PASS'
            (out/'report.json').write_bytes(encode(dict(status='PASS',before=before['best']['overlay_metrics'],after=j['best']['overlay_metrics'],runtime=rt,physical=j['physical'])))
            (out/'overlay_DIAGNOSTIC.zip').write_bytes(diagnostic(store,jid))
            print('PASS RC5_FINAL_8_OVERLAY_HTTP_NATIVE',j['physical'],before['best']['overlay_metrics']['rgb_mae'],mae,flush=True)
        finally:server.shutdown();server.server_close();thread.join(5)

if __name__=='__main__':main()
