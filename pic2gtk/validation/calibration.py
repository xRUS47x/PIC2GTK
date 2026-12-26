"""Native-surrogate fidelity: absolute error, local ranking and missed gains."""
import numpy as np
from scipy.stats import spearmanr
from pic2gtk.rendering.forward import render
from pic2gtk.validation.synthetic_corpus import perturb
from pic2gtk.optimization.optimize import l1,float_mae
from pic2gtk.core.models import emit
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.native import Rejected


def rank_metrics(rows):
    good=[r for r in rows if 'actual' in r]
    if not good:return dict(valid=0,spearman=None,sign_agreement=None,recall_top10=None,native_improving=0,missed_positive=0,native_tie_rate=None)
    x=np.array([r['predicted'] for r in good]);y=np.array([r['actual'] for r in good]); nonzero=y!=0
    positive=y>0; predpositive=x>1e-8
    # Top 10% screening budget; denominator is all truly improving candidates
    # among the best 10% (ties at threshold included by defining stable index ordering).
    k=max(1,int(np.ceil(len(x)*.1)))
    native_order=np.argsort(-y,kind='stable')[:k];pred_order=np.argsort(-x,kind='stable')[:k]
    best={int(i) for i in native_order if y[i]>0}
    corr=float(spearmanr(x,y).statistic) if len(np.unique(x))>1 and len(np.unique(y))>1 else None
    if corr is not None and not np.isfinite(corr):corr=None
    return dict(valid=len(x),spearman=corr,sign_agreement=float(np.mean(np.sign(x[nonzero])==np.sign(y[nonzero]))) if nonzero.any() else None,
                recall_top10=len(best.intersection(map(int,pred_order)))/len(best) if best else None,
                native_improving=int(positive.sum()),missed_positive=int((positive&~predpositive).sum()),native_tie_rate=float((~nonzero).mean()),
                delta_mae=float(np.mean(np.abs(x-y))),best_native_gain=float(y.max()),best_selected_gain=float(y[pred_order].max()))


def calibrate(native,target,model,seed,trials):
    h,w=target.shape[:2];before=native.physical
    anchor=native.frame(model,w,h);base=render(model,w,h);delta=anchor/255-base
    anchor_loss=l1(target,anchor)/target.size;uncorrected=float_mae(target,base)
    nominal_base=render(model,w,h,semantics="nominal");nominal_delta=anchor/255-nominal_base
    native_error=float_mae(anchor,base);rounded_error=float_mae(anchor,render(model,w,h,quantized=True)/255)
    seen={emit(model)};rows=[];duplicates=0
    for i in range(trials):
        candidate=perturb(model,seed*100003+i,.04 if i%2 else .015)
        css=emit(candidate)
        if css in seen:duplicates+=1;continue
        seen.add(css);s=render(candidate,w,h)
        row=dict(index=i,css_sha256=sha(css.encode()),predicted=anchor_loss-float_mae(target,np.clip(s+delta,0,1)),
                 uncorrected=uncorrected-float_mae(target,s),
                 nominal=anchor_loss-float_mae(target,np.clip(render(candidate,w,h,semantics="nominal")+nominal_delta,0,1)))
        try:frame=native.frame(candidate,w,h)
        except Rejected as ex:row['rejected']=str(ex)
        else:row.update(actual=(l1(target,anchor)-l1(target,frame))/target.size,forward_mae=float_mae(frame,s),frame_sha256=sha(frame.tobytes()))
        rows.append(row)
    return dict(native_anchor_mae=anchor_loss,forward_mae=native_error,quantized_forward_mae=rounded_error,
                forward_max_error=float(np.max(np.abs(anchor.astype(float)-255*base))),
                nominal_forward_mae=float_mae(anchor,nominal_base),nominal_quantized_mae=float_mae(anchor,render(model,w,h,quantized=True,semantics="nominal")/255),
                physical=native.physical-before,requested=trials,duplicates=duplicates,rejected=sum('rejected' in r for r in rows),
                corrected=rank_metrics(rows),uncorrected=rank_metrics([r|{'predicted':r['uncorrected']} for r in rows]),nominal_corrected=rank_metrics([r|{'predicted':r['nominal']} for r in rows]),rows=rows)
