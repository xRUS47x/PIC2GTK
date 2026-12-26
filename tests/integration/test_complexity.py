"""Actual GTK/Cairo native hard-stop and bounded compaction regression."""
import argparse
from copy import deepcopy
import numpy as np
from pic2gtk.core.models import emit,import_css
from pic2gtk.export.compact import build_presentation
from pic2gtk.export.recommendation import build_recommendation,check_recommendation,acceptable
from pic2gtk.rendering.native import Native
from pic2gtk.reconstruction.search import Member
from pic2gtk.storage.state import member_out
from pic2gtk.storage.store import make_winner
from tests.unit.test_complexity import hard

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--cli')
    parser.add_argument('--source-only',action='store_true')
    a=parser.parse_args()
    if not a.cli and not a.source_only:parser.error('canonical exporter or explicit --source-only required')
    with Native(a.cli) as n:
        m=hard();w,h=32,24
        reference=n.replay_frame(m,w,h);canonical=n.last_canonical
        if canonical:
            c=import_css(canonical,None)
            assert c['layers'][0]['stops'][1][0]==c['layers'][0]['stops'][2][0]==42
        assert int(reference[9,15,0])-int(reference[11,15,0])>25,'hard transition lost'
        opaque=deepcopy(m);opaque['bg']=[3,5,9,255]
        opaque['layers'].append(dict(type='linear',geometry=[162],stops=[[0,[14,19,21,255]],[100,[20,30,40,255]]]))
        f=n.replay_frame(opaque,w,h)
        proof,draws=build_presentation(n,opaque,f)
        assert proof and len(proof['model']['layers'])==1 and proof['model']['bg'][3]==0,'occluded paint not removed'
        assert draws>3
        # Find a native nonzero near-equivalent perturbation without assuming
        # a particular platform's Cairo alpha rounding. No external fixtures.
        found=None
        for alpha in (1,2,3):
            for red in (150,180,210,240):
                q=deepcopy(m)
                q['layers'].insert(0,dict(type='linear',geometry=[90],stops=[[0,[red,190,130,alpha]],[100,[red,190,130,alpha]]]))
                target=n.replay_frame(q,w,h)
                if not np.array_equal(target,reference) and acceptable(target,reference,target):
                    found=(q,target,n.last_canonical);break
            if found:break
        assert found,'no near-equivalent native perturbation'
        q,target,canonical=found
        rec=make_winner(target,member_out(Member(q,target,0,emit(q),0)),canonical,n.info['mode'],True)
        p,count=build_recommendation(n,rec,target,target,[m])
        assert p and check_recommendation(p,rec,target,target),'native compact recommendation'
        assert 0<p['metrics']['mae']<=.25 and count>0
        print('PASS native hard edge, opaque-layer removal and separately measured compact recommendation')
        print('Compact target MAE:',p['metrics']['mae'],'native GTK sizes:',len(p['checks']))

if __name__=='__main__':main()
