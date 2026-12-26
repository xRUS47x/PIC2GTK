"""Presentation-only border alternative. Never mutates the search model.
GTK neutral-node measurement is evidence, not proof of target-theme parity."""
from copy import deepcopy
import math
import re
import numpy as np
from pic2gtk.core.models import emit, empty_border, fmt, rgba
from pic2gtk.core.integrity import require, sha
from pic2gtk.export.compact import compact_css, render_compact
from pic2gtk.rendering.native_pixels import valid_frame
from pic2gtk.rendering.pixels import metrics
from pic2gtk.reconstruction.overlay import objective
from pic2gtk.storage.frame_codec import pack_frame, unpack_frame


def alternative_css(model, full=False):
    """Expand inset geometry by the removed physical border width.
    Maintain shadow paint order; append the former border as last ring.
    Blur/diagonal cases are approximations, reported by native comparison.
    The extra presentation ring is not subject to the 3-shadow search limit."""
    b=model['border'];width=b['width']
    require(width>0,'no border to convert')
    m=deepcopy(model);m['border']=empty_border()
    css=emit(m) if full else compact_css(m)
    shadows=[]
    for s in m['shadows']:
        x,y,blur,spread=s['geometry']
        if s['inset']:
            if not blur and not spread and bool(x)!=bool(y):
                if x:x+=math.copysign(width,x)
                if y:y+=math.copysign(width,y)
            else:spread+=width
        g=[x,y,blur,spread]
        # Omit trailing zero spread for directional shadows.
        if not spread:g.pop()
        shadows.append(('inset ' if s['inset'] else '')+' '.join(fmt(v)+'px' if v else '0' for v in g)+' '+rgba(s['color']))
    shadows.append('inset 0 0 0 '+fmt(width)+'px '+rgba(b['color']))
    prop='    box-shadow:\n        '+',\n        '.join(shadows)+';'
    if re.search(r'^    box-shadow:',css,re.M):
        return re.sub(r'^    box-shadow:[^;]*;',lambda _:prop,css,flags=re.M)
    return css[:-2]+prop+'\n}\n'


def build_border_variant(native,winner,target,frame):
    model=winner.get('compact',{}).get('model',winner['member']['model'])
    if not model['border']['width'] or not hasattr(native,'widgets'):return None
    full=alternative_css(model,True);compact=alternative_css(model)
    result=dict(schema='inset-border-export-v1',source_sha256=winner['member']['css_sha256'],full_css=full,compact_css=None,frame=None,metrics=None,overlay_metrics=None,difference=None,draws=0,error=None)
    h,w=frame.shape[:2];draw=native.widgets.direct.render
    try:
        result['draws']+=1
        f=draw(full,w,h);require(valid_frame(f,frame.shape),'invalid variant premul pixels')
        obj=objective(target)
        result.update(frame=pack_frame(f),metrics=metrics(np.asarray(target),f),overlay_metrics=obj.report(f) if obj is not None else None,difference=metrics(frame,f))
        result['draws']+=1
        q=render_compact(draw,compact,w,h)
        if np.array_equal(q,f):result['compact_css']=compact
        else:result['error']='Compact version differs from full variant CSS'
    except (ValueError,RuntimeError) as e:
        result['error']=str(e)
    return result


def check_border_variant(proof,winner,target,frame):
    model=winner.get('compact',{}).get('model',winner['member']['model'])
    require(winner['replayed'] and set(proof)=={'schema','source_sha256','full_css','compact_css','frame','metrics','overlay_metrics','difference','draws','error'} and proof['schema']=='inset-border-export-v1','border variant schema')
    require(proof['source_sha256']==winner['member']['css_sha256'] and proof['full_css']==alternative_css(model,True) and proof['compact_css'] in (None,alternative_css(model)), 'border variant binding')
    require(type(proof['draws']) is int and 1<=proof['draws']<=2,'border variant draws')
    if proof['frame'] is not None:
        f=unpack_frame(proof['frame']);require(valid_frame(f,frame.shape),'border variant frame')
        obj=objective(target)
        require(proof['metrics']==metrics(np.asarray(target),f) and proof['difference']==metrics(frame,f) and proof['overlay_metrics']==(obj.report(f) if obj is not None else None),'border variant metric binding')
        require(proof['compact_css'] is None or proof['draws']==2,'border variant compact proof')
    else:
        require(proof['compact_css'] is None and all(proof[k] is None for k in ('metrics','difference','overlay_metrics')) and isinstance(proof['error'],str),'unmeasured border variant')
    return True


def public_variant(proof):
    if proof is None:return None
    return dict(compact=proof['compact_css'] is not None,rendered=proof['frame'] is not None,metrics=proof['metrics'],overlay_metrics=proof['overlay_metrics'],difference=proof['difference'],draws=proof['draws'],error=proof['error'])
