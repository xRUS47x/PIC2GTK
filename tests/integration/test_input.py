"""Native GTK and HTTP acceptance of selector-independent, bordered CSS seeds."""
import argparse
import base64
import json
import threading
import urllib.request
import urllib.error
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import require, encode
from pic2gtk.core.atomic_io import atomic
from pic2gtk.core.models import import_css, emit
from pic2gtk.core.paths import safe_output
from pic2gtk.rendering.native import Native
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.server.http import Server, read_settings
from pic2gtk.server.jobs import run_chain, runtime_of
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--cli')
    g.add_argument('--source-only', action='store_true')
    a = p.parse_args()
    out = safe_output(a.output)
    require(not any(out.iterdir()), 'new empty output directory')
    mode = 'source-only' if a.source_only else 'canonical-pair'
    with Native(a.cli) as n:
        rt = runtime_of(n)
        w,h = 8,7
        css = 'ABC { border: 1px solid #3399ff; }'
        model = import_css(css, (h,w,4))
        frame = n.frame(model,w,h)
        # Independent simple exact-pixel oracle: the interior is transparent.
        expected = np.zeros((h,w,4), np.uint8)
        expected[0,:,:] = expected[-1,:,:] = expected[:,0,:] = expected[:,-1,:] = [51,153,255,255]
        require(np.array_equal(frame,expected),'native blue border pixels')
        for seed in ('button:hover { border: solid #39f 1px; }',
                     'css { border-color:#3399ff; border-style:solid; border-width:1px; }'):
            require(np.array_equal(n.frame(import_css(seed,(h,w,4)),w,h),frame),'selector / border form parity')
        # Submit the real browser API shape, then process the queued job with
        # the same production worker function and a genuine native renderer.
        store = Store(out/'memory.sqlite3',mode)
        class PoolInfo:
            info=rt
            def status(self): return []
        settings=read_settings(out);settings['port']=0
        server=Server(out,store,PoolInfo(),settings,'input-acceptance')
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def create(seed):
            body=encode(dict(png=base64.b64encode(png_bytes(expected)).decode(), name='sample.png',
                             budget=32,chains=1,seed=127,remember=False,seed_css=seed))
            headers={'Content-Type':'application/json','Origin':server.url.rstrip('/'),'X-PIC2GTK-Client':'rc4-p3'}
            req=urllib.request.Request(server.url+'api/jobs',data=body,headers=headers)
            try:
                with urllib.request.urlopen(req,timeout=30) as r: return r.status,json.loads(r.read())
            except urllib.error.HTTPError as ex: return ex.code,json.loads(ex.read())
        try:
            code,job=create(css);require(code==201,str(job));jid=job['id']
            code,bad=create('ABC { border: 1px dashed #39f; }')
            require(code==400 and len(store.jobs())==1,'unsupported border rejected')
        finally:
            server.shutdown();server.server_close();thread.join(5)
        require(store.claim('input-test',rt)==('chain',jid,0),'job claim')
        result=run_chain(store,n,rt,jid,0,'input-test')
        state=store.job(jid)
        require(state['status']=='done' and state['best']['replayed'] and result['l1']==0,'native seed job did not reconstruct exactly')
        record=audit(store);require(record['status']=='PASS','database audit')
        atomic(out/'report.json',dict(status='PASS',mode=mode,runtime=rt,seed=css,normalized_css=emit(model),
                                      physical=result['physical'],mae=state['best']['metrics']['mae'],
                                      exact_visible=state['best']['metrics']['visible_exact_pixels']))
        atomic(out/'audit.json',record)
        print('PASS RC5_FINAL_1_INPUT_NATIVE',mode,'MAE',state['best']['metrics']['mae'],flush=True)
if __name__=='__main__':main()
