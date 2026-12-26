"""Image-only, bounded optical model proposals for GTK 3.24.
No fixture identity, oracle structure, per-pixel CSS or external engine.
Surrogate scores are proposal priorities only, never winner measurements.
"""
from pic2gtk.core.timing import stage

from copy import deepcopy
from dataclasses import dataclass
import numpy as np
from pic2gtk.core.models import emit, validate, empty_border, MAX_LAYERS
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.forward import grid, mask, coordinate, effective_knots, stop_weights, render, layer_basis


def rgba(c):
    return np.clip(np.floor(np.asarray(c)*255+.5),0,255).astype(int).tolist()


def base(color, radius=(0,0)):
    return dict(bg=rgba(color),radius=list(radius),layers=[],border=empty_border(),shadows=[])


def structure(m):
    return (tuple((l['type'],len(l['stops']),any(a[0]==b[0] for a,b in zip(l['stops'],l['stops'][1:]))) for l in m['layers']),bool(m['border']['width']),tuple(s['inset'] for s in m['shadows']),bool(any(m['radius'])))


def complexity(m):
    # Fixed small selection preference in MAE units; never changes the reported native MAE.
    return (.08*len(m['layers'])+.025*sum(l['type']=='radial' for l in m['layers'])
            +.008*sum(len(l['stops']) for l in m['layers'])+.04*len(m['shadows'])
            +.025*bool(m['border']['width'])+.01*bool(m['bg'][3]))


def fit_linear_system(basis,y,weight):
    a=basis.reshape(-1,basis.shape[-1]);b=y.reshape(-1,y.shape[-1]);w=np.sqrt(np.clip(weight.reshape(-1),0,1))
    # Ridge anchors weakly observed color stops; avoid huge ill-conditioned extrapolations.
    aw=a*w[:,None];bw=b*w[:,None];ridge=.002*np.eye(a.shape[1]);mean=np.average(b,axis=0,weights=np.maximum(w*w,1e-8))
    return np.linalg.lstsq(np.vstack((aw,ridge)),np.vstack((bw,ridge@np.broadcast_to(mean,(a.shape[1],b.shape[1])))),rcond=1e-7)[0]


@dataclass
class ImageEvidence:
    target: np.ndarray
    def __post_init__(self):
        self.h,self.w=self.target.shape[:2];self.y=self.target.astype(float)/255
        self.alpha=self.y[...,3];self.rgb=np.divide(self.y[...,:3],self.alpha[...,None],out=np.zeros_like(self.y[...,:3]),where=self.alpha[...,None]>0)
        self.rect=(0.,0.,float(self.w),float(self.h));self.x,self.yy=grid(self.w,self.h)
        self.radii=self._radii();self.color=self._color(np.ones_like(self.alpha,dtype=bool));self.edge=self._edge_color(1)
    def _color(self,region):
        good=region & (self.alpha>0)
        if not good.any():return np.zeros(4)
        return np.r_[np.median(self.rgb[good],axis=0),np.median(self.alpha[good])]
    def _edge_color(self,width):
        edge=np.minimum(np.minimum(self.x,self.w-self.x),np.minimum(self.yy,self.h-self.yy))<=width
        return self._color(edge)
    def coverage(self,radius):
        if not any(radius):return np.ones_like(self.alpha)
        return mask(self.w,self.h,self.rect,(self.w*radius[0]/100,self.h*radius[1]/100))
    def _radii(self):
        # Alpha contour has a nuisance opacity; fit opacity separately rather than assume opaque target.
        results=[]
        for rx,ry in [(0,0)]+[(x,y) for x in (8,20,35,50) for y in (8,20,35,50)]+[(0,8),(0,20),(8,0),(20,0)]:
            c=self.coverage((rx,ry));opacity=np.clip(np.sum(c*self.alpha)/max(np.sum(c*c),1e-8),0,1)
            error=np.mean(np.abs(c*opacity-self.alpha))
            results.append((float(error),[rx,ry]))
        results.sort(key=lambda x:(x[0],sum(x[1]),x[1]));return [r for _,r in results[:3]]
    def features(self):
        w=np.maximum(self.alpha,1e-8);l=self.rgb@np.array([.2126,.7152,.0722]);total=w.sum()
        mx=float((self.x*w).sum()/total/self.w);my=float((self.yy*w).sum()/total/self.h)
        return dict(alpha_mean=float(self.alpha.mean()),alpha_nonzero=int(np.count_nonzero(self.alpha)),alpha_centroid=[mx,my],luminance_std=float(np.sqrt(np.sum(w*(l-np.sum(w*l)/total)**2)/total)),radius_hypotheses=self.radii)
    def geometries(self,residual=None,wide=False):
        # PCA/linear-regression directions from luminance, alpha and strongest residual.
        lum=self.rgb@np.array([.2126,.7152,.0722]);signal=lum if residual is None else residual[...,:3]@np.array([.2126,.7152,.0722])
        weight=np.maximum(self.alpha,.04);x=(self.x-self.w/2);y=(self.yy-self.h/2)
        A=np.stack((x,y,np.ones_like(x)),axis=-1)
        gx,gy,_=fit_linear_system(A,signal[...,None],weight).ravel()
        angle=float(np.degrees(np.arctan2(gx,-gy))%360)
        # A second direction comes from the strongest multichannel affine trend,
        # so equal-luminance chromatic and transparency transitions are not lost.
        values=np.concatenate((self.rgb,self.alpha[...,None]),axis=-1) if residual is None else residual
        slopes=fit_linear_system(A,values,weight)[:2]
        u,sv,_=np.linalg.svd(slopes,full_matrices=False)
        axis=float(np.degrees(np.arctan2(u[0,0],-u[1,0]))%360) if sv[0]>1e-10 else angle
        angles=[angle,axis,(angle+90)%360,0,45,90,135,180,270] if wide else [angle,axis,0,90,45,135]
        seen=set()
        for a in angles:
            a=round(a,4)
            if a not in seen:seen.add(a);yield 'linear',[a]
        # Centroids of bright/dark and alpha regions are general image features, not style templates.
        centers=[(50,50)]
        signals=(signal,-signal,self.alpha) if residual is None else (signal,-signal,np.max(np.abs(residual),axis=-1),residual[...,3])
        for s in signals:
            z=np.maximum(s-np.quantile(s,.65),0)*weight
            if z.sum()>1e-9:centers.append((float(np.sum(self.x*z)/z.sum()/self.w*100),float(np.sum(self.yy*z)/z.sum()/self.h*100)))
        if wide:centers.extend(((50,18),(50,82),(20,50),(80,50)))
        else:centers=centers[:4]
        seen=set()
        for cx,cy in centers:
            for rx,ry in ((55,55),(85,30),(30,85)) if wide else ((55,55),(70,28)):
                g=[rx,ry,round(float(np.clip(cx,0,100)),4),round(float(np.clip(cy,0,100)),4)];key=tuple(g)
                if key not in seen:seen.add(key);yield 'radial',g
    def layer(self,kind,geometry,positions,radius,*,under=None,opacity=None,border=0):
        l=dict(type=kind,geometry=list(geometry),stops=[[p,[0,0,0,0]] for p in positions]);rect=(border,border,self.w-border,self.h-border)
        basis=layer_basis(l,self.w,self.h,rect)
        coverage=self.coverage(radius)
        # Interior only when a separate border is modeled; fit color on visible pixels.
        if border:coverage=coverage*mask(self.w,self.h,rect,(max(0,self.w*radius[0]/100-border),max(0,self.h*radius[1]/100-border)))
        weight=np.clip(coverage,0,1)
        if under is None:
            a=np.clip(np.divide(self.alpha,coverage,out=np.zeros_like(coverage),where=coverage>.04),0,1)
            al=fit_linear_system(basis,a[...,None],weight)[:,0]
            rgb=fit_linear_system(basis,self.rgb,weight*self.alpha)
        else:
            # With fixed stop opacities, straight RGB is a linear least-squares problem.
            # The design includes the underlying premultiplied pixel and source-over coverage.
            if opacity is None:
                delta=self.alpha-under[...,3]
                denom=coverage*(1-under[...,3]);observable=denom>.04
                desired_alpha=np.divide(delta,denom,out=np.zeros_like(delta),where=observable)
                # For opaque pixels alpha is underdetermined: use the minimum
                # opacity that can explain the signed premultiplied RGB residual.
                dr=self.y[...,:3]-under[...,:3];ub=under[...,:3]
                minimum=np.max(np.where(dr>=0,dr/np.maximum(1-ub,1e-5),-dr/np.maximum(ub,1e-5)),axis=-1)
                minimum=np.divide(minimum,coverage,out=np.zeros_like(minimum),where=coverage>.04)
                desired_alpha=np.where(observable,.8*desired_alpha+.2*minimum,np.clip(1.35*minimum+.025,0,1))
                al=np.clip(fit_linear_system(basis,np.clip(desired_alpha,0,1)[...,None],weight)[:,0],0,1)
            else:al=np.asarray(opacity,float)
            a=(basis@al)*coverage
            design=basis*a[...,None]
            desired=self.y[...,:3]-(1-a[...,None])*under[...,:3]
            rgb=fit_linear_system(design,desired,weight)
        l['stops']=[[p,rgba(np.r_[c,a])] for p,c,a in zip(positions,rgb,al)]
        return l


def positions(kind,n):
    # Explicit radial stop offsets obey the measured GTK semantics; avoid
    # terminal saturation of intermediate knots. All CSS stops >=8pp apart.
    return {2:[0,100],3:[0,35,65],4:[0,20,40,65],5:[0,13,27,42,65]}[n] if kind=='radial' else np.linspace(0,100,n).tolist()


def axis_breaks(e,border=0):
    """Image-only candidates for a coherent horizontal/vertical discontinuity.
    Central-strip medians suppress frames, rounded corners and local highlights.
    RGB and alpha are evaluated together in premultiplied space.
    """
    for angle,im in ((180,e.y),(90,e.y.transpose(1,0,2))):
        n,k=im.shape[:2];lo=max(0,int(np.ceil(border)));hi=n-lo
        if hi-lo<6:continue
        side=min((k-1)//2,max(int(np.ceil(border)),k//4))
        strip=im[lo:hi,side:k-side]
        profile=np.median(strip,axis=1)
        dif=np.max(np.abs(np.diff(profile,axis=0)),axis=1)
        if not len(dif):continue
        baseline=float(np.median(dif));order=np.argsort(-dif,kind='stable')
        for j in order[:2]:
            pos=round(float(100*(lo+j+1-border)/(n-2*border)),4)
            if not 8<=pos<=92 or dif[j]<max(3/255,2.5*baseline):continue
            # A local highlight cannot masquerade as a full-width hard edge.
            step=strip[j+1]-strip[j];direction=profile[j+1]-profile[j]
            ch=int(np.argmax(np.abs(direction)))
            if np.mean(step[:,ch]*np.sign(direction[ch])>=.5*dif[j])<.65:continue
            yield [angle],pos


def hard_models(e,m):
    """Replace the fill, not the frame geometry. Each is a small optical model."""
    for g,p in axis_breaks(e,m['border']['width']):
        x=deepcopy(m);x['bg']=[0,0,0,0]
        x['layers']=[e.layer('linear',g,[0,p,p,100],m['radius'],border=m['border']['width'])]
        yield x


def seed_models(e):
    for r in dict.fromkeys(tuple(x) for x in ([0,0],*e.radii)):
        m=base(e.color,r);yield 'flat',m
        for x in hard_models(e,m):yield 'seed-hard-stop',x
        for kind,g in e.geometries(wide=True):
            for n in (2,3,5):
                x=base([0,0,0,0],r);x['layers']=[e.layer(kind,g,positions(kind,n),r)]
                yield 'seed-'+kind,x
        if min(e.w,e.h)>=4:
            for bw in (1,2):
                if 2*bw>=min(e.w,e.h):continue
                x=deepcopy(m);x['border']=dict(width=bw,color=rgba(e._edge_color(bw)));yield 'seed-border',x
                for z in hard_models(e,x):yield 'seed-border-hard-stop',z
                for kind,g in list(e.geometries())[:5]:
                    x=base([0,0,0,0],r);x['border']=dict(width=bw,color=rgba(e._edge_color(bw)));x['layers']=[e.layer(kind,g,positions(kind,3),r,border=bw)];yield 'seed-border-gradient',x


def residual_stop(layer,t,delta,valid):
    """Fit one triangular RGB correction to a measured premultiplied residual."""
    best=None
    stops=layer['stops']
    if len(stops)>=5:return None
    for j,((a,c),(b,d)) in enumerate(zip(stops,stops[1:])):
        if b-a<16:continue
        pos=round((a+b)/2,4)
        weight=np.maximum(0,np.minimum((t-a)/(pos-a),(b-t)/(b-pos)))*valid
        mid=(np.asarray(c)+d)*.5
        alpha=mid[3]/255
        if alpha<.1:continue
        basis=weight.ravel()*alpha
        norm=float(basis@basis)
        if norm<1:continue
        corr=basis@delta.reshape(-1,3)
        color=np.clip(np.rint(mid[:3]+np.clip(corr/norm,-12,12)),0,255)
        change=color-mid[:3]
        gain=float(2*corr@change-norm*(change@change))
        if gain>0 and (best is None or gain>best[0]):
            best=gain,j+1,[pos,color.astype(int).tolist()+[round(mid[3])]]
    return best


def edits(e,m,native_frame):
    layers=m['layers'];w,h=e.w,e.h;under=render(m,w,h);residual=e.y-native_frame.astype(float)/255;geometries=list(e.geometries(residual))
    for x in hard_models(e,m):yield 'hard-stop-fill',x
    if layers and len(layers[0]['stops'])<5:
        from pic2gtk.reconstruction.overlay import objective
        from pic2gtk.core.timing import count
        obj=objective(e.target)
        bw=m['border']['width']
        t=100*coordinate(layers[0],w,h,(bw,bw,w-bw,h-bw))
        delta=(obj.observed_rgb-obj.composite(native_frame)[...,:3] if obj is not None
               else e.y[...,:3]*255-native_frame[...,:3])
        proposal=residual_stop(layers[0],t,delta,obj.valid if obj is not None else True)
        if proposal:
            _,index,stop=proposal
            x=deepcopy(m)
            x['layers'][0]['stops'].insert(index,stop)
            count('residual_stop')
            yield 'residual-stop',x
    for r in e.radii+[[0,0],[25,25],[50,50]]:
        x=deepcopy(m);x['radius']=list(r);yield 'radius',x
    # Optical edge modules: no glyph/pixel-grid construction.
    if m['border']['width']:
        x=deepcopy(m);x['border']=empty_border();yield 'remove-border',x
    for bw in (1,2,3):
        if 2*bw>=min(w,h):continue
        x=deepcopy(m);x['border']=dict(width=bw,color=rgba(e._edge_color(bw)));yield 'border',x
    if len(m['shadows'])<3:
        for inset in (True,False):
            for dx,dy,blur,spread in ((0,1,1,0),(0,0,2,1),(0,-1,2,0),(1,0,2,0)):
                for color in ([0,0,0,70],[255,255,255,80]):
                    x=deepcopy(m);x['shadows'].append(dict(geometry=[dx,dy,blur,spread],color=color,inset=inset));yield 'add-shadow',x
    for i in range(len(m['shadows'])):
        x=deepcopy(m);x['shadows'].pop(i);yield 'remove-shadow',x
    if len(layers)<MAX_LAYERS:
        for kind,g in geometries:
            for n in (2,3):
                for opacity in (np.full(n,.35),np.linspace(.8,.04,n),None):
                    l=e.layer(kind,g,positions(kind,n),m['radius'],under=under,opacity=opacity,border=m['border']['width']);x=deepcopy(m);x['layers'].insert(0,l);yield 'add-'+kind,x
    if layers:
        x=deepcopy(m);l=x['layers'].pop(0);below=render(x,w,h)
        for opacity in (None,np.asarray([c[3]/255 for _,c in l['stops']])):
            y=deepcopy(x);y['layers'].insert(0,e.layer(l['type'],l['geometry'],[p for p,_ in l['stops']],m['radius'],under=below,opacity=opacity,border=m['border']['width']));yield 'refit-top',y
    for i,l in enumerate(layers):
        x=deepcopy(m);x['layers'].pop(i);yield 'remove-layer',x
        if len(l['stops'])<5:
            gaps=np.diff([p for p,c in l['stops']]);j=int(np.argmax(gaps))
            if gaps[j]>=16:
                x=deepcopy(m);a,b=l['stops'][j:j+2];x['layers'][i]['stops'].insert(j+1,[round((a[0]+b[0])/2,4),[round((p+q)/2) for p,q in zip(a[1],b[1])]]);yield 'insert-stop',x
        if len(l['stops'])>2:
            for j in range(1,len(l['stops'])-1):
                x=deepcopy(m);x['layers'][i]['stops'].pop(j);yield 'remove-stop',x
        other='radial' if l['type']=='linear' else 'linear'
        for kind,g in geometries:
            if kind==other:
                x=deepcopy(m);x['layers'][i]=e.layer(kind,g,positions(kind,3),m['radius'],border=m['border']['width']);yield 'replace-'+kind,x;break
        if len(layers)<MAX_LAYERS:
            x=deepcopy(m);a=deepcopy(l)
            for _,c in a['stops']:c[3]=round(255*(1-np.sqrt(1-c[3]/255)))
            b=deepcopy(a)
            if a['type']=='linear':b['geometry'][0]=(b['geometry'][0]+12)%360
            else:b['geometry'][2]=min(100,b['geometry'][2]+8)
            x['layers'][i:i+1]=[a,b];yield 'split-layer',x
        if i+1<len(layers):
            x=deepcopy(m);x['layers'][i],x['layers'][i+1]=x['layers'][i+1],x['layers'][i];yield 'swap-layer',x
            if l['type']==layers[i+1]['type']:
                x=deepcopy(m);x['layers'][i:i+2]=[e.layer(l['type'],l['geometry'],positions(l['type'],min(5,max(len(l['stops']),len(layers[i+1]['stops'])))),m['radius'],border=m['border']['width'])];yield 'merge-layer',x


@stage("proposals")
def shortlist(e,proposals,seen,limit,anchor=None,*,growth_quota=0,prepared=False):
    """Diversity-aware surrogate shortlist; native search may disagree.
    Keep one first representative per topology, then fill by predicted merit.
    Use half native residual correction for edits (diagnostic heuristic).
    """
    result=[];unique=set();correction=0
    if anchor is not None:correction=.5*(anchor[1].astype(float)/255-render(anchor[0],e.w,e.h))
    for row in proposals:
        if prepared:op,m,css,h=row  # already emitted/validated by Escape.probe
        else:
            op,m=row;css=emit(m);h=sha(css.encode())
        if h in seen or css in unique:continue
        unique.add(css);pred=render(m,e.w,e.h);error=float(np.mean(np.abs(e.y-np.clip(pred+correction,0,1)))*255)
        result.append((error+complexity(m),op,css,m,error))
    result.sort(key=lambda x:(x[0],x[2]));selected=[];topologies=set();chosen=set()
    for r in result:
        sig=structure(r[3])
        if sig not in topologies:
            selected.append(r);topologies.add(sig);chosen.add(r[2])
            if len(selected)>=max(1,limit//2):break
    if anchor is not None:
        # Reserve a few measurements for distinct operator hypotheses, even
        # where the approximate renderer ranks several color variants first.
        operators={r[1] for r in selected}
        for r in result:
            if len(selected)>=max(1,(limit*3)//4):break
            if r[1] not in operators and r[2] not in chosen:
                selected.append(r);chosen.add(r[2]);operators.add(r[1])
    if growth_quota:
        growth={'add-linear','add-radial','split-layer','optical-stack','region-linear'}
        gcount=sum(r[1] in growth for r in selected)
        for r in result:
            if gcount>=growth_quota or len(selected)>=limit:break
            if r[1] in growth and r[2] not in chosen:selected.append(r);chosen.add(r[2]);gcount+=1
    for r in result:
        if len(selected)>=limit:break
        if r[2] not in chosen:selected.append(r);chosen.add(r[2])
    return selected,len(result)
