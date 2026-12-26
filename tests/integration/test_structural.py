"""Actual GTK blind-from-pixels smoke tests, no hidden truth given to search."""
import argparse
import numpy as np
from pic2gtk.core.integrity import require
from pic2gtk.rendering.native import Native
from pic2gtk.validation.synthetic_corpus import model,linear,make_cases
from pic2gtk.validation.structural_study import evaluate,audit_arm
from pic2gtk.reconstruction.search import search,NoEligibleSeed

p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--source-only',action='store_true');g.add_argument('--cli');a=p.parse_args()
with Native(a.cli) as n:
    config=dict(budget=128*n.cost,beam_width=4,epochs=12,runtime=n.info)
    for c in [make_cases()[0],make_cases()[1],make_cases()[10]]:
        t=n.frame(c['truth'],19,18);case=dict(w=19,h=18,seed=127);f=evaluate(n,t,case,config,'fixed');s=evaluate(n,t,case,config,'structural');audit_arm(f,t,case,config,'fixed');audit_arm(s,t,case,config,'structural');require(f['initial_css_sha256']==s['initial_css_sha256'],'cold start drift');require(s['l1']<=s['initial_l1'],'native regression')
        if c['id']=='flat':require(s['l1']==0,'flat cold exact')
        print('PASS P2 native',c['id'],'fixed',f['mae'],'structural',s['mae'],'mode',n.info['mode'],flush=True)
    before=n.physical
    try:search(n,t,128*n.cost,time_limit=0)
    except NoEligibleSeed:require(n.physical==before,'late native work')
    else:raise RuntimeError('deadline failed')
    print('PASS P2 native deadline/physical',n.physical,flush=True)
