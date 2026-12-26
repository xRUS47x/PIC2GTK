"""Fail-closed, bounded peer replay quarantine; never changes the objective.

Only cross-chain proposals are recoverable here. Ownership, checkpoint,
exporter-stream, incumbent and final replay errors remain fatal.
"""
from pic2gtk.core.integrity import require,sha
from pic2gtk.storage.frame_codec import pack_frame,unpack_frame
from pic2gtk.storage.state import member_out,member_in
from pic2gtk.optimization.optimize import l1

LIMIT=3

def mismatch(candidate,expected,measured,delta,physical,error=None):
    """Retain enough evidence to reproduce even a discarded candidate."""
    return dict(source_idx=candidate['source_idx'],
                source_physical=candidate['source_physical'],
                source_checkpoint_sha256=candidate['source_checkpoint_sha256'],
                expected=member_out(expected),
                actual_frame=pack_frame(measured.frame) if measured is not None else None,
                actual_l1=measured.l1 if measured is not None else None,
                error=error,
                physical=delta,local_physical=physical)

def validate(rows,target,seen,search,policy,cost):
    require(type(rows) is list and 0<len(rows)<=LIMIT,'peer quarantine bound')
    keys=set();physical=0
    for r in rows:
        require(set(r)=={'source_idx','source_physical','source_checkpoint_sha256','expected','actual_frame','actual_l1','error','physical','local_physical'},'peer quarantine fields')
        require(all(type(r[k]) is int and r[k]>=0 for k in ('source_idx','source_physical','physical','local_physical')),'peer quarantine counters')
        h=r['source_checkpoint_sha256']
        require(type(h) is str and len(h)==64 and all(c in '0123456789abcdef' for c in h),'peer quarantine source hash')
        p=member_in(r['expected'],target);key=sha(p.css.encode())
        require(key in seen and key not in keys and r['source_physical']>0 and
                0<=r['physical']<=cost and search['initial_physical']<=(r['local_physical']-r['physical'])<=r['local_physical']<=search['physical'],'peer quarantine ancestry')
        keys.add(key);physical+=r['physical']
        if r['actual_frame'] is None:
            require(r['actual_l1'] is None and type(r['error']) is str and 0<len(r['error'])<=1200,'peer native rejection')
        else:
            f=unpack_frame(r['actual_frame'])
            require(r['physical']==cost and r['error'] is None and f.shape==target.shape and l1(target,f)==r['actual_l1'],'peer quarantine local measurement')
            require(r['actual_l1']!=p.l1 or r['actual_frame']['sha256']!=r['expected']['frame']['sha256'],'identical peer cannot be quarantined')
    require(physical+policy['peer_exchange']['physical']<=sum(policy['spent'].values()),'peer quarantine physical accounting')
    require(len(rows)+policy['peer_exchange']['received']<=policy['dispatch_count'],'peer quarantine dispatch accounting')
    require(search['best']['css_sha256'] not in keys,'quarantined peer is incumbent')
    return physical
