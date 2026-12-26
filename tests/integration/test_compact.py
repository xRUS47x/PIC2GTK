"""Native visual parity of compact output and end-to-end job selector contract."""
import argparse,base64,json,threading,urllib.request,urllib.error
from copy import deepcopy
import numpy as np
from pic2gtk.core.integrity import require,encode,sha
from pic2gtk.core.atomic_io import atomic
from pic2gtk.core.paths import safe_output
from pic2gtk.core.models import import_css,emit
from pic2gtk.export.compact import (build_presentation,render_compact,check_presentation,
                                    with_selector,DEFAULT_SELECTOR)
from pic2gtk.rendering.native import Native
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.server.http import Server,read_settings
from pic2gtk.server.jobs import runtime_of,run_chain,run_scale
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit,diagnostic
from tests.unit.test_compact import RUBBER

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true');a=p.parse_args()
    out=safe_output(a.output);require(not any(out.iterdir()),'new empty output directory')
    mode='source-only' if a.source_only else 'canonical-pair'
    with Native(a.cli) as n:
        rt=runtime_of(n);store=Store(out/'memory.sqlite3',mode)
        m=import_css(RUBBER,None);w,h=32,24;frame=n.frame(m,w,h);raw=png_bytes(frame)
        class PoolInfo:
            info=rt
            def status(self):return []
        settings=read_settings(out);settings['port']=0
        server=Server(out,store,PoolInfo(),settings,'compact-acceptance')
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def api(path,body=None):
            data=encode(body) if body is not None else None
            headers={'Content-Type':'application/json','Origin':server.url.rstrip('/'),'X-PIC2GTK-Client':'rc4-p3'} if body is not None else {}
            try:
                with urllib.request.urlopen(urllib.request.Request(server.url+path,data=data,headers=headers),timeout=30) as r:return r.status,r.read()
            except urllib.error.HTTPError as ex:return ex.code,ex.read()
        def create(seed,selector=''):
            code,b=api('api/jobs',dict(png=base64.b64encode(raw).decode(),name='uniform-alpha-border',budget=32,chains=1,seed=127,remember=False,seed_css=seed,output_selector=selector))
            require(code==201,b.decode());return json.loads(b)['id']
        try:
            jid=create(RUBBER,'.rubberband')
            require(store.claim('native',rt)==('chain',jid,0),'queue')
            res=run_chain(store,n,rt,jid,0,'native');state=store.job(jid)
            require(res['l1']==0 and res['physical']==n.cost and state['best']['compact'] and state['best']['compact_checks']==3,'exact source/compact job')
            gen=state['best']['generation'];base='api/jobs/'+jid+'/artifact/'
            expected='.rubberband {\n    background-color: rgba(80, 140, 60, 0.4);\n    border: 1px solid #749251;\n}\n'
            code,compact=api(base+'compact.css?generation='+gen);require(code==200 and compact.decode()==expected,'two-property compact result')
            code,full=api(base+'full.css');require(code==200 and full.decode()==with_selector(emit(m),'.rubberband'),'full selected result')
            code,internal=api(base+'best.css');require(code==200 and internal.decode()==emit(m),'unchanged internal source')
            code,blob=api(base+'winner.json');winner=json.loads(blob);proof=winner['compact']
            require(check_presentation(proof,m,frame),'proof binding')
            variant=state['best']['border_variant'];require(variant and variant['rendered'] and variant['draws']==2,'border alternate rendered')
            code,alt=api(base+'shadow-full.css?generation='+gen)
            require(code==200 and alt.decode().startswith('.rubberband {') and 'inset 0 0 0 1px' in alt.decode() and 'border-width: 0px' in alt.decode(),'variant CSS')
            code,png=api(base+'shadow.png?generation='+gen);require(code==200 and png.startswith(b'\x89PNG'),'variant PNG')
            require(api(base+'best.css')[1]==internal,'original source immutable')
            if variant['compact']:require(api(base+'shadow-compact.css')[0]==200,'variant compact download')
            from pic2gtk.export.border_shadow import check_border_variant
            require(check_border_variant(winner['border_variant'],winner,frame,frame),'variant evidence binding')
            bad_variant=deepcopy(winner['border_variant']);bad_variant['full_css']+=' '
            try:check_border_variant(bad_variant,winner,frame,frame)
            except ValueError:pass
            else:raise ValueError('tampered variant accepted')
            for check in proof['checks']:
                f=render_compact(n.widgets.direct.render,proof['css'],check['w'],check['h'])
                require(sha(f.tobytes())==check['frame_sha256'],'native replay of compact evidence')
            bad=deepcopy(proof);bad['css']+=' '
            try:check_presentation(bad,m,frame)
            except ValueError:pass
            else:raise ValueError('tampered compact proof accepted')
            # Extra independent size comparison through the production preview path.
            sid=store.scale_create(jid,71,35,None,gen,rt);require(store.claim('native',rt)==('scale',sid,None),'scale queue')
            scale=run_scale(store,n,rt,sid,'native');require(scale['compact_matches'] and scale['compact_physical']==1,'additional size parity')
            # Preserve selectors and fallback without forcing a warm seed.
            bare=create('.rubberband');default=create('');from_seed=create(RUBBER)
            require(store.job(bare)['output_selector']=='.rubberband' and store.job(default)['output_selector']==DEFAULT_SELECTOR and store.job(from_seed)['output_selector']=='ABC','selector precedence')
            for key in (bare,default,from_seed):store.pause(key);store.delete(key)
            # A contrasting gradient must survive compact export.
            strong=import_css('x {background-image:linear-gradient(90deg,rgba(10,20,30,1) 0%,rgba(220,180,160,1) 100%);border-radius:20%;}',None)
            f=n.frame(strong,w,h);p2,draws=build_presentation(n,strong,f)
            require(p2 and len(p2['model']['layers'])==1 and check_presentation(p2,strong,f),'nonconstant gradient preserved')
            # Real long start-CSS via HTTP, including a fixed pixel radius,
            # 16 color stops and four direction shadows or converted inset ring.
            from tests.unit.test_border_shadow import long_css,HEADER
            long_results=[]
            for shadow in (False,True):
                seed=long_css(shadow);model=import_css(seed,(70,76,4),normalize_seed=True)
                target=n.frame(model,76,70)
                code,b=api('api/jobs',dict(png=base64.b64encode(png_bytes(target)).decode(),name='long start CSS',budget=32,chains=1,seed=127,remember=False,seed_css=seed))
                require(code==201,b.decode());key=json.loads(b)['id']
                require(store.claim('native',rt)==('chain',key,0),'long seed claim')
                run_chain(store,n,rt,key,0,'native');state2=store.job(key)
                require(state2['status']=='done' and state2['output_selector']==HEADER and '16 →' in state2['warm_provenance'],'long seed job')
                require(state2['best']['border_variant']['rendered'],'long CSS shadow variant')
                long_results.append(dict(input_shadow=shadow,metrics=state2['best']['metrics'],variant=state2['best']['border_variant'],provenance=state2['warm_provenance']))
            record=audit(store);require(record['status']=='PASS','database audit')
            atomic(out/'report.json',dict(status='PASS',mode=mode,runtime=rt,original_css=internal.decode(),compact_css=compact.decode(),mae=state['best']['metrics']['mae'],
                   border_variant=variant,long_seed_cases=long_results,source_renderings=res['physical'],compact_renderings=state['best']['compact_draws'],checks=proof['checks'],extra_size_matches=scale['compact_matches'],full_bytes=len(full),compact_bytes=len(compact)))
            atomic(out/'audit.json',record);(out/'job_DIAGNOSTIC.zip').write_bytes(diagnostic(store,jid))
        finally:
            server.shutdown();server.server_close();thread.join(5)
    print('PASS RC5_FINAL_2_COMPACT',mode,'MAE',state['best']['metrics']['mae'],'bytes',len(full),'->',len(compact),flush=True)
if __name__=='__main__':main()
