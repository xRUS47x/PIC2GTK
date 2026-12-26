"""Continuous premultiplied sRGB surrogate for the bounded PIC2GTK grammar.

GTK is authoritative. Mask coverage and the blur kernel are approximations;
no surrogate frame is an accepted reconstruction. RGB stops are interpolated
in straight sRGB before premultiplication (locally probed against GTK 3.24).
"""
from pic2gtk.core.timing import stage

from pic2gtk.rendering import numeric
from functools import lru_cache
import numpy as np
from scipy.ndimage import gaussian_filter

@lru_cache(maxsize=32)
def grid(w, h):
    y, x = np.mgrid[:h, :w].astype(float) + .5
    x.flags.writeable = y.flags.writeable = False
    return x, y


def over(top, bottom):
    return top + (1-top[..., 3:4])*bottom


@lru_cache(maxsize=32)
def mask(w, h, rect, radius, samples=4):
    """Subpixel rounded rectangle coverage, with a narrow soft edge.
    Not a claim of Cairo's exact antialiasing filter.
    """
    x, y = grid(w,h)
    l,t,r,b = rect
    if r <= l or b <= t:
        return np.zeros_like(x)
    rx = min(max(radius[0],0), (r-l)/2)
    ry = min(max(radius[1],0), (b-t)/2)
    # GTK 3.24 degenerate corner path: when exactly one radius is zero,
    # the remaining radius clips a strip along the corresponding axis.
    # Observed against native GTK 3.24.49, not generalized to other versions.
    if rx == 0 or ry == 0:
        if rx == 0: t,b=t+ry,b-ry
        if ry == 0: l,r=l+rx,r-rx
        return np.maximum(0,np.minimum(x+.5,r)-np.maximum(x-.5,l))*np.maximum(0,np.minimum(y+.5,b)-np.maximum(y-.5,t))
    if (0<w<=1024 and 0<h<=1024 and min(rx,ry)>1e-8
            and isinstance(samples,int) and 1<=samples<=8):
        lib=numeric.library()
        if lib is not None:
            ans=np.zeros((h,w),dtype=float)
            lib.rounded(w,h,samples,l,t,r,b,rx,ry,ans.ctypes.data)
            return ans/(samples*samples)
    # Same subpixel quadrature, but precompute axis-only terms once.
    # Broadcasting avoids recomputing the repeated x/y geometry 16 times.
    def axis(v,lo,hi,rad):
        rows=[]
        for k in range(samples):
            v1=v+(k+.5)/samples-.5
            d=np.minimum(v1-lo,hi-v1)
            delta=np.maximum(np.maximum(lo+rad-v1,v1-(hi-rad)),0)
            rows.append((d,delta,delta/rad if rad>1e-8 else delta,delta/(rad*rad) if rad>1e-8 else delta))
        return rows
    xs=axis(x[:1,:],l,r,rx);ys=axis(y[:,:1],t,b,ry)
    ans=np.zeros_like(x)
    # The clipped rectangle contribution is separable. The old implementation
    # evaluated hypot/divide over the entire image *twice* per subpixel sample;
    # only active corner pixels can change that result. Keep the same float64
    # operations on those pixels, and the same accumulation order everywhere.
    active=rx>1e-8 and ry>1e-8
    def terms(axis_rows):
        out=[]
        for d,delta,norm,denom in axis_rows:
            v=np.clip(.5+d*samples,0,1)
            ids=np.flatnonzero((delta>0)&(v>0)) if active else np.empty(0,dtype=np.intp)
            out.append((v,ids,norm.ravel()[ids],denom.ravel()[ids]))
        return out
    # For nearly round shapes, indexed writes are more expensive than a
    # contiguous full raster. Retain the previous dense, bit-exact path.
    if active and (min(1.,2*rx/w)*min(1.,2*ry/h)>.35 or w*h<64):
        for dy0,dy,yn,yd in ys:
            for dx0,dx,xn,xd in xs:
                d=np.minimum(dx0,dy0)
                q=np.hypot(xn,yn);den=np.hypot(xd,yd)
                ellipse=(1-q)*np.divide(q,den,out=np.full_like(q,min(rx,ry)),where=den>1e-12)
                d=np.where((dx>0)&(dy>0),np.minimum(d,ellipse),d)
                ans+=np.clip(.5+d*samples,0,1)
        return ans/(samples*samples)
    xterms=terms(xs);yterms=terms(ys)
    for vy,iy,yn,yd in yterms:
        for vx,ix,xn,xd in xterms:
            d=np.minimum(vx,vy)
            if len(ix) and len(iy):
                q=np.hypot(xn[None,:],yn[:,None]);den=np.hypot(xd[None,:],yd[:,None])
                ellipse=(1-q)*np.divide(q,den,out=np.full_like(q,min(rx,ry)),where=den>1e-12)
                sel=np.ix_(iy,ix)
                d[sel]=np.minimum(d[sel],np.clip(.5+ellipse*samples,0,1))
            ans+=d
    return ans/(samples*samples)



def coordinate(layer,w,h,rect):
    x,y=grid(w,h); l,t,r,b=rect; ww=r-l; hh=b-t
    if min(ww,hh)<=0:
        return np.zeros_like(x)
    g=layer['geometry']
    if layer['type']=='linear':
        th=np.deg2rad(g[0]); dx,dy=np.sin(th),-np.cos(th)
        return .5+((x-l-ww/2)*dx+(y-t-hh/2)*dy)/(abs(dx)*ww+abs(dy)*hh)
    rx,ry,cx,cy=np.asarray(g)/100
    return np.hypot((x-l-ww*cx)/max(ww*rx,1),(y-t-hh*cy)/max(hh*ry,1))


def stop_weights(t, knots):
    k=np.clip(np.searchsorted(knots,t,side='right')-1,0,len(knots)-2)
    width=knots[k+1]-knots[k]
    u=np.clip(np.divide(t-knots[k],width,out=np.zeros_like(t,dtype=float),where=width>1e-15),0,1)
    # At most two nonzero weights per sample; avoid dense identity gathers
    # and three image-sized temporaries. Same interpolation and PAD semantics.
    n=len(knots)
    result=np.zeros((*t.shape,n))
    flat=result.reshape(-1,n)
    idx=np.arange(t.size)
    kf=k.reshape(-1);uf=u.reshape(-1)
    flat[idx,kf]=1-uf
    flat[idx,kf+1]=uf
    # Cairo PAD: repeated offsets at 1 are a discontinuity, with the last stop
    # outside/at the terminal offset. Preserve the earlier color on approach.
    leading=(t<knots[0]).reshape(-1)
    flat[leading]=0;flat[leading,0]=1
    terminal=(t>=knots[-1]).reshape(-1)
    flat[terminal]=0
    flat[terminal,-1]=1
    # Preserve the old dense arithmetic on nonfinite inputs (if present).
    if np.any(np.isnan(uf)):flat[np.isnan(uf)&~terminal]=np.nan
    return result


def effective_knots(layer,semantics='gtk'):
    """Explicit non-repeating GTK 3.24 radial stops (not browser CSS semantics).
    Source: GTK 3.24.41 gtkcssimageradial.c, draw loop (lines 165–204).
    Derived formula for the restricted ordered percentage grammar, not copied C.
    https://github.com/GNOME/gtk/blob/3.24.41/gtk/gtkcssimageradial.c
    The native pattern receives first offset s0, then s[i-1]+s[i].
    Cairo clamps offsets to [0,1]. 'nominal' is a diagnostic control only.
    """
    s=np.array([v[0] for v in layer['stops']],float)/100
    if semantics=='gtk' and layer['type']=='radial':
        s[1:]=np.minimum(1,s[:-1]+s[1:])
    return s


@lru_cache(maxsize=24)
def _coordinates(w,h,rect,kind,geometry):
    # Stop-position perturbations share the exact same spatial coordinate.
    t=coordinate({'type':kind,'geometry':geometry},w,h,rect)
    t.flags.writeable=False
    return t

@lru_cache(maxsize=24)
def _basis(w,h,rect,kind,geometry,knots):
    weights=stop_weights(_coordinates(w,h,rect,kind,geometry),np.asarray(knots))
    weights.flags.writeable=False
    return weights

def layer_basis(layer,w,h,rect,semantics="gtk"):
    return _basis(w,h,rect,layer['type'],tuple(layer['geometry']),tuple(effective_knots(layer,semantics)))

@lru_cache(maxsize=32)
def _color_raster(w,h,rect,kind,geometry,knots,colors):
    c=_basis(w,h,rect,kind,geometry,knots)@(np.asarray(colors)/255)
    c.flags.writeable=False
    return c

def layer_values(layer,w,h,rect,semantics="gtk",weights=None):
    if w*h<=16384:
        return _color_raster(w,h,rect,layer['type'],tuple(layer['geometry']),
                             tuple(effective_knots(layer,semantics)),tuple(tuple(s[1]) for s in layer['stops']))
    if weights is None:weights=layer_basis(layer,w,h,rect,semantics)
    return weights@(np.asarray([s[1] for s in layer['stops']])/255)

@lru_cache(maxsize=16)
def _solid_ones(w,h):
    a=np.ones((h,w,1));a.flags.writeable=False
    return a

@lru_cache(maxsize=16)
def _shadow_coverage(w,h,rect,rad,geometry,inset,samples):
    dx,dy,blur,spread=geometry
    pad=int(np.ceil(max(abs(dx),abs(dy))+abs(spread)+3*blur+3))
    sp=-spread if inset else spread
    a,t,b,c=rect
    shape=(a+pad+dx-sp,t+pad+dy-sp,b+pad+dx+sp,c+pad+dy+sp)
    mm=mask(w+2*pad,h+2*pad,shape,tuple(max(0,v+sp) for v in rad),samples)
    if blur>0:
        mm=gaussian_filter(mm,blur/2,mode='constant',cval=0)
    # Copy the slice so the cache does not retain the padded allocation.
    mm=mm[pad:pad+h,pad:pad+w].copy();mm.flags.writeable=False
    return mm

def components(model,w,h,samples=4,semantics="gtk"):
    """Bottom-to-top tuples (color block, straight RGBA, basis, coverage)."""
    outer=(0.,0.,float(w),float(h))
    rad=(w*model['radius'][0]/100,h*model['radius'][1]/100)
    bw=float(model['border']['width'])
    inner=(bw,bw,w-bw,h-bw); irad=tuple(max(0,v-bw) for v in rad)
    om=mask(w,h,outer,rad,samples) if any(rad) else _solid_ones(w,h)[...,0]
    im=mask(w,h,inner,irad,samples) if bw or any(rad) else om
    unit=_solid_ones(w,h)
    def solid(key,c,m):
        return key,np.broadcast_to(np.asarray(c,dtype=float)/255,(h,w,4)),unit,m
    def shadow(i,s):
        inset=s['inset']
        box=inner if inset else outer; rr=irad if inset else rad
        mm=_shadow_coverage(w,h,box,rr,tuple(s['geometry']),inset,samples)
        # Outer shadows are clipped to outside the box; image canvas can crop them.
        return solid(('shadow',i),s['color'],im*(1-mm) if inset else (1-om)*mm)
    for i in reversed(range(len(model['shadows']))):
        if not model['shadows'][i]['inset']:
            yield shadow(i,model['shadows'][i])
    yield solid(('bg',),model['bg'],om)
    for i in reversed(range(len(model['layers']))):
        l=model['layers'][i]
        weights=layer_basis(l,w,h,inner,semantics)
        yield ('layer',i),layer_values(l,w,h,inner,semantics,weights),weights,im
    for i in reversed(range(len(model['shadows']))):
        if model['shadows'][i]['inset']:
            yield shadow(i,model['shadows'][i])
    if bw:
        yield solid(('border',),model['border']['color'],np.clip(om-im,0,1))


def premul_covered(c,coverage):
    """Same arithmetic order, one RGBA allocation instead of concatenate + multiply."""
    if c.ndim==3 and c.strides[:2]==(0,0):
        v=c[0,0];rgba=np.empty(4,dtype=c.dtype)
        np.multiply(v[:3],v[3],out=rgba[:3]);rgba[3]=v[3]
        return rgba*coverage
    top=np.empty(c.shape,dtype=c.dtype)
    np.multiply(c[...,:3],c[...,3:4],out=top[...,:3])
    top[...,3:4]=c[...,3:4]
    np.multiply(top,coverage,out=top)
    return top


def _over_inplace(top,bottom):
    """Same two IEEE operations, without allocating a second RGBA image."""
    if numeric.stack(top,bottom):return bottom
    np.multiply(1-top[...,3:4],bottom,out=bottom)
    np.add(top,bottom,out=bottom)
    return bottom

@stage("surrogate")
def render(model,w,h,*,samples=4,quantized=False,jacobian=None,semantics="gtk",_parts=None):
    """Float RGBA in [0,1], or rounded byte prediction. Optional exact color
    Jacobian for the continuous surrogate, wrt normalized straight RGBA stops.
    Geometry/stop positions use numerical derivatives in the optimizer.
    """
    if semantics not in ("gtk","nominal"):raise ValueError("unknown semantics")
    if not (1<=w<=512 and 1<=h<=512 and 1<=samples<=8):
        raise ValueError('invalid forward dimensions/samples')
    out=np.zeros((h,w,4)); jac=None
    for key,c,basis,m in (components(model,w,h,samples,semantics) if _parts is None else _parts):
        if jacobian is None and numeric.composite(c,m,out):continue
        a=c[...,3:4]; m=m[...,None]
        top=premul_covered(c,m)
        if jac is not None:
            jac=jac*(1-top[...,3:4,None])
        if key==jacobian:
            n=basis.shape[-1]
            # d over / d a = mask * ([straight RGB,1] - accumulated premul RGBA)
            jac=np.zeros((h,w,4,n,4))
            for k in range(n):
                q=m*basis[...,k:k+1]
                for channel in range(3):
                    jac[...,channel,k,channel]=(q*a)[...,0]
                jac[...,k,3]=q*(np.concatenate((c[...,:3],np.ones_like(a)),axis=-1)-out)
            jac=jac.reshape(h,w,4,n*4)
        _over_inplace(top,out)
    np.clip(out,0,1,out=out)
    if jacobian is not None:
        if jac is None: raise ValueError('color block not present')
        if quantized: raise ValueError('quantized output has no continuous Jacobian')
        return out,jac
    return np.floor(out*255+.5).astype(np.uint8) if quantized else out


def prepare_color(model,w,h,key,samples=4,*,_parts=None):
    """Factor a fixed-geometry source-over stack around a color block.
    Only the requested component is recomputed during the inner solver.
    Its exact Jacobian includes all coverage/transmittance terms.
    """
    below=np.zeros((h,w,4));above=np.zeros_like(below);basis=coverage=None
    for k,c,weights,m in (components(model,w,h,samples) if _parts is None else _parts):
        if k==key:
            basis,coverage=weights,m[...,None];continue
        if numeric.composite(c,m,below if basis is None else above):continue
        a=c[...,3:4];top=premul_covered(c,m[...,None])
        if basis is None:below=over(top,below)
        else:above=over(top,above)
    if basis is None:raise ValueError('color component missing')
    trans=1-above[...,3:4]
    n=basis.shape[-1]
    # q is independent of every optimized color parameter. Preserve operation
    # order, reuse the exact same weights across all solver points.
    qlist=[coverage*basis[...,k:k+1]*trans for k in range(n)]
    packed=np.stack([q[...,0] for q in qlist]) if w*h>=128 and numeric.library() is not None else None
    if packed is not None:qlist=[q[...,None] for q in packed]
    last_key=None;last_c=None;last_result=None
    def evaluate(x,need_jac=True):
        nonlocal last_key,last_c,last_result
        k=np.asarray(x).tobytes()
        if k!=last_key:
            colors=np.asarray(x).reshape(n,4)
            c=np.broadcast_to(colors[0],(h,w,4)) if n==1 else basis@colors
            last_result=below.copy()
            if numeric.composite(c,coverage,last_result):
                _over_inplace(above,last_result)
            else:
                last_result=over(above,over(premul_covered(c,coverage),below))
            last_c=c;last_key=k
        result=last_result;c=last_c;a=c[...,3:4]
        if not need_jac:return result,None
        j=np.zeros((h,w,4,n,4))
        if packed is not None and numeric.color_jac(packed,c,below,j):
            return result,j.reshape(h,w,4,n*4)
        delta=np.concatenate((c[...,:3],np.ones_like(a)),axis=-1)-below
        for k,q in enumerate(qlist):
            qa=(q*a)[...,0]
            for channel in range(3):j[...,channel,k,channel]=qa
            j[...,k,3]=q*delta
        return result,j.reshape(h,w,4,n*4)
    # Support is independent of the trial colors, including alpha.
    evaluate.support=lambda: (coverage[...,0]!=0) & (trans[...,0]!=0)
    return evaluate


def prepare_layer(model,w,h,index,samples=4,*,_parts=None):
    """Freeze every component except one layer's geometry/stops.
    Prefix/suffix retain the original arithmetic order; no approximation beyond
    the existing surrogate. Only used when radius, border and shadows are fixed.
    """
    bw=float(model['border']['width']);rect=(bw,bw,w-bw,h-bw)
    below=np.zeros((h,w,4));suffix=[];coverage=None
    for k,c,_,m in (components(model,w,h,samples) if _parts is None else _parts):
        if k==('layer',index):
            coverage=m[...,None];continue
        if coverage is None and numeric.composite(c,m,below):continue
        a=c[...,3:4];top=premul_covered(c,m[...,None])
        if coverage is None:below=over(top,below)
        else:suffix.append(top)
    if coverage is None:raise ValueError('missing layer')
    def evaluate(layer):
        c=layer_values(layer,w,h,rect)
        out=below.copy()
        if not numeric.composite(c,coverage,out):out=over(premul_covered(c,coverage),below)
        for top in suffix:_over_inplace(top,out)
        return np.clip(out,0,1,out=out)
    return evaluate
