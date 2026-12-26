"""Real GTK projection and production pause/reopen/extend on padded input."""
import argparse,json,io,tempfile
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import require,digest,sha
from pic2gtk.core.atomic_io import atomic
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.rendering.native import Native
from pic2gtk.validation.synthetic_corpus import model,radial
from pic2gtk.core.paths import safe_output
from pic2gtk.storage.frame_codec import pack_frame
from pic2gtk.reconstruction.geometry import Box
from pic2gtk.validation.padding_study import aligned
from pic2gtk.server.jobs import runtime_of,run_chain
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.storage.audit import audit,diagnostic
from pic2gtk.reconstruction.search import search

def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--cli');g.add_argument('--source-only',action='store_true');p.add_argument('--output',default='data/runtime/p31_native');a=p.parse_args();out=safe_output(a.output);require(not (out/'native.sqlite3').exists(),'new output folder required');mode='canonical-pair' if a.cli else 'source-only'
    with Native(a.cli) as n:
        runtime=runtime_of(n);c=n.cost
        m=model([0,0,0,0],[radial([43,38,47,51],[[0,[210,80,40,255]],[31,[120,60,220,130]],[69,[0,0,0,0]]])]);b=Box(3,2,19,18,24,22);q=b.lift(m);require(q is not None,'projection domain');base=n.frame(m,b.w,b.h);full=n.frame(q,b.W,b.H);t=np.pad(base,((b.y,b.H-b.y-b.h),(b.x,b.W-b.x-b.w),(0,0)));err=aligned(t,full,[b.x,b.y,b.w,b.h]);require(err['aligned_mae']<=.15 and err['padding_l1']==0,'native radial projection tolerance');print('PASS P31_NATIVE_PROJECTION',err,flush=True)
        raw=png_bytes(t);t=png_decode(raw);cap=512*c;baseline,f=search(n,t,cap,127,alpha_aware=True);s=Store(out/'native.sqlite3',mode);j=s.create(raw,'padded synthetic sample',cap,1,127,runtime,remember=True);owner='native';require(s.claim(owner,runtime)==('chain',j,0),'initial claim')
        commit=s.commit;calls=[0]
        def pause(*args):
            x=commit(*args);calls[0]+=1
            if calls[0]==2:s.pause(j);return True
            return x
        s.commit=pause;v=run_chain(s,n,runtime,j,0,owner);require(v is None,'expected pause');paused=s.job(j)['physical'];require(0<paused<cap,'pause accounting');s=Store(out/'native.sqlite3',mode);s.resume(j,runtime);require(s.claim(owner,runtime)==('chain',j,0),'resume claim');r=run_chain(s,n,runtime,j,0,owner)
        require(all(r[k]==baseline[k] for k in ('css_sha256','frame_sha256','physical','l1')) and [(x['physical'],x['l1']) for x in r['history']]==[(x['physical'],x['l1']) for x in baseline['history']],'padded native resume parity');print('PASS P31_NATIVE_RESUME',paused,r['physical'],r['mae'],flush=True)
        extension=None
        if s.job(j)['chains'][0]['stop']=='budget':
            s.resume(j,runtime,128*c);require(s.claim(owner,runtime)==('chain',j,0),'extension claim');v=run_chain(s,n,runtime,j,0,owner);require(v['l1']<=r['l1'] and v['physical']<=cap+128*c,'extension monotonicity');extension=dict(physical=v['physical'],l1=v['l1'],mae=v['mae']);print('PASS P31_NATIVE_EXTENSION',extension,flush=True)
        state=audit(s);atomic(out/'audit.json',state);(out/'job_DIAGNOSTIC.zip').write_bytes(diagnostic(s,j));rep=dict(schema='p31-native-check-v1',status='PASS',runtime=runtime,projection=dict(box=b.descriptor(),base=pack_frame(base),full=pack_frame(full),metrics=err,physical=2*c),pause_physical=paused,search_physical=r['physical'],css_sha256=r['css_sha256'],frame_sha256=r['frame_sha256'],l1=r['l1'],extension=extension,scope='native projection and durable full-frame search; no general invariance claim');atomic(out/'report.json',rep);print('PASS P31_NATIVE_ACCEPTANCE',digest(out/'report.json'),flush=True)
if __name__=='__main__':main()
