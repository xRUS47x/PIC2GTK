"""Bounded final selection, distinct from the immutable minimum-L1 record.

Native target-size error must be within an explicit additive MAE allowance.
At additional sizes compare against the original native winner, not against
a fabricated scaled target. No approximate overlay recommendations.
"""
from copy import deepcopy
import re
import numpy as np
from pic2gtk.core.models import emit, qualify
from pic2gtk.core.integrity import require, sha
from pic2gtk.export.compact import ablation_proposals, compact_css, render_compact, sizes
from pic2gtk.reconstruction.infer import complexity, ImageEvidence, hard_models
from pic2gtk.reconstruction.overlay import objective
from pic2gtk.rendering.native_pixels import valid_frame
from pic2gtk.rendering.pixels import metrics
from pic2gtk.storage.frame_codec import pack_frame, unpack_frame

# In byte-channel MAE units. Fixed, documented and deterministic.
TARGET_TOLERANCE = .25
SCALE_TOLERANCE = .50
MAX_TRIALS = 24
MAX_DIRECT_DRAWS = 2 + 3*MAX_TRIALS + 3
SCHEMA = 'complexity-recommendation-v1'


def score(m):
    return round(complexity(m),6)


def error(a,b):
    return int(np.abs(a.astype(np.int16)-b.astype(np.int16)).sum())


def acceptable(target,frame,best):
    return error(target,frame) <= error(target,best)+target.size//4


def alternatives(model, evidence):
    # Prefer measurable simplifications; a new one-layer hard fill is also a
    # candidate when the image itself supplies coherent edge evidence.
    yield from hard_models(evidence,model)
    yield from ablation_proposals(model)


def build_recommendation(native,winner,target,frame,models=()):
    if not hasattr(native,'widgets') or objective(target) is not None:
        return None,0
    model=winner['member']['model']
    base=winner.get('compact',{}).get('model',model)
    h,w=frame.shape[:2];dims=sizes(w,h);refs=[frame];draws=0
    def draw(css,ww,hh):
        nonlocal draws
        draws+=1
        f=native.widgets.direct.render(css,ww,hh)
        require(valid_frame(f,(hh,ww,4)),'recommendation invalid pixels')
        return f
    try:
        for ww,hh in dims[1:]:refs.append(draw(emit(model),ww,hh))
    except (ValueError,RuntimeError):return None,draws
    current=base;current_score=score(base);selected=None
    seen={emit(base)};evidence=ImageEvidence(target);trials=0
    pending=sorted(models,key=score)+list(alternatives(base,evidence))
    # Preserve the measured beam first, then explore ablations/hard-stop
    # replacements. Restart a bounded local deletion pass after improvement.
    while pending and trials<MAX_TRIALS:
        m=pending.pop(0)
        try:
            css=emit(m)
            if css in seen or score(m)>=current_score:continue
            qualify(css)
        except ValueError:continue
        seen.add(css);trials+=1
        try:
            f=draw(css,w,h)
            if not acceptable(target,f,frame):continue
            frames=[f]
            for (ww,hh),ref in zip(dims[1:],refs[1:]):
                q=draw(css,ww,hh)
                if error(ref,q)>ref.size//2:break
                frames.append(q)
            if len(frames)!=len(dims):continue
        except (ValueError,RuntimeError):continue
        selected=(deepcopy(m),css,frames)
        current=m;current_score=score(current)
        # Revisit shorter candidates from this model, without losing the
        # remaining shortlist or granting a fresh search budget.
        pending=list(alternatives(current,evidence))+pending
    if selected is None:return None,draws
    m,css,frames=selected
    # Independent source/canonical replay at every size and exact parity of
    # the exported compact declarations. Never publish an unvalidated variant.
    compact=compact_css(m);canonical=None
    try:
        for (ww,hh),f in zip(dims,frames):
            q=native.replay_frame(m,ww,hh)
            if not np.array_equal(q,f):return None,draws
            if canonical is None:canonical=native.last_canonical
            if native.last_canonical!=canonical:return None,draws
            if not np.array_equal(render_compact(draw,compact,ww,hh),f):return None,draws
    except (ValueError,RuntimeError):return None,draws
    proof=dict(schema=SCHEMA,source_sha256=winner['member']['css_sha256'],model=m,
               full_css=css,compact_css=compact,canonical_css=canonical,frame=pack_frame(frames[0]),
               metrics=metrics(np.asarray(target),frames[0]),complexity=score(m),
               checks=[dict(w=ww,h=hh,reference_sha256=sha(ref.tobytes()),frame_sha256=sha(f.tobytes()),
                            absolute_difference=error(ref,f))
                       for (ww,hh),ref,f in zip(dims,refs,frames)])
    return proof,draws


def check_recommendation(proof,winner,target,frame):
    require(winner['replayed'] and objective(target) is None and proof['schema']==SCHEMA,'recommendation scope')
    m=proof['model'];css=emit(m);qualify(css)
    require(proof['source_sha256']==winner['member']['css_sha256'] and proof['full_css']==css
            and proof['compact_css']==compact_css(m),'recommendation CSS binding')
    base=winner.get('compact',{}).get('model',winner['member']['model'])
    require(proof['complexity']==score(m)<score(base),'recommendation complexity')
    f=unpack_frame(proof['frame']);require(valid_frame(f,frame.shape),'recommendation frame')
    require(acceptable(target,f,frame) and proof['metrics']==metrics(np.asarray(target),f),'recommendation target tolerance')
    if winner['mode']=='canonical-pair':require(isinstance(proof['canonical_css'],str) and qualify(proof['canonical_css']),'recommendation canonical')
    else:require(proof['canonical_css'] is None,'recommendation source-only')
    h,w=frame.shape[:2];checks=proof['checks']
    require([(r['w'],r['h']) for r in checks]==sizes(w,h),'recommendation checks')
    for i,r in enumerate(checks):
        require(all(re.fullmatch('[0-9a-f]{64}',r[k]) for k in ('reference_sha256','frame_sha256'))
                and type(r['absolute_difference']) is int and r['absolute_difference']>=0,'recommendation proof hashes')
        if i:require(r['absolute_difference']<=r['w']*r['h']*2,'recommendation scale tolerance')
        else:require(r['reference_sha256']==sha(frame.tobytes()) and r['frame_sha256']==sha(f.tobytes())
                     and r['absolute_difference']==error(frame,f),'recommendation original binding')
    return True


def public_recommendation(winner):
    p=winner.get('recommendation')
    if p is None:return None
    m=p['model']
    return dict(metrics=p['metrics'],layers=len(m['layers']),shadows=len(m['shadows']),
                complexity=p['complexity'],checks=len(p['checks']),tolerance=TARGET_TOLERANCE,
                scale_tolerance=SCALE_TOLERANCE,draws=winner.get('recommendation_draws',0))
