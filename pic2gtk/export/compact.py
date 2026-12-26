"""Presentation-only CSS, verified by real GTK against the immutable winner.

The compact rule describes the optical properties of a neutral CSS node.
A separate complete rule retains the explicit resets for non-neutral themes.
Neither variant is fed to the search, canonical exporter or objective.
"""
from copy import deepcopy
import re
import numpy as np
from pic2gtk.core.models import emit, fmt, rgba, validate, empty_border
from pic2gtk.core.integrity import require, sha
from pic2gtk.rendering.gtk_context import body

DEFAULT_SELECTOR = 'CSS-Node'
INTERNAL_SELECTOR = 'button.pic2gtk'
MAX_ATTEMPTS = 32
EMPTY = dict(bg=[0,0,0,0],radius=[0,0],layers=[],shadows=[],border=empty_border())
NEUTRAL = emit(EMPTY)


def selector_name(value):
    """Opaque presentation label; never evaluated by GTK. One rule only."""
    require(isinstance(value,str),'CSS selector must be text')
    value=value.strip()
    require(len(value.encode())<=8192 and not re.search(r'[{};@\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|/\*|\*/',value),'Invalid CSS selector boundaries')
    return value or DEFAULT_SELECTOR


def seed_and_selector(seed, explicit=''):
    require(isinstance(seed,str) and isinstance(explicit,str),'CSS input')
    seed=seed.strip();explicit=explicit.strip()
    # Analytic export includes explanatory comments. Treat them as whitespace,
    # never as a selector and never submit them to the production renderer.
    if '{' in seed or '}' in seed:
        seed=re.sub(r'/\*.*?\*/',' ',seed,flags=re.S).strip()
        require('/*' not in seed and '*/' not in seed,'Incomplete CSS comment')
    if not seed:
        return '', selector_name(explicit)
    if '{' not in seed and '}' not in seed:
        # A name alone is not a seed. A declaration without a rule is not a name.
        require(not re.search(r':\s|;',seed),'Seed CSS requires a CSS block')
        return '',selector_name(explicit or seed)
    body(seed,ignore_selector=True)
    label=selector_name(explicit or seed.split('{',1)[0].strip())
    # Empty block is another way of specifying only a name.
    return (seed if body(seed,ignore_selector=True).strip() else ''),label


def with_selector(css, selector):
    require(css.startswith(INTERNAL_SELECTOR+' {'),'internal CSS header')
    return selector_name(selector)+css[len(INTERNAL_SELECTOR):]


def paint(c):
    if c[3]==255:
        return '#'+''.join(f'{v:02x}' for v in c[:3])
    return rgba(c)


def compact_css(m):
    """Serialise only the non-neutral optical declarations, alphabetically."""
    validate(m)
    props={}
    if m['bg'][3]:
        props['background-color']=paint(m['bg'])
    if m['layers']:
        images=[]
        for layer in m['layers']:
            kind,g,stops=layer['type'],layer['geometry'],layer['stops']
            # No geometry is meaningful for a constant image.
            if kind=='linear' and len(stops)==2 and stops[0][1]==stops[1][1]:
                args=[rgba(c) for _,c in stops]
            else:
                head=fmt(g[0])+'deg' if kind=='linear' else f'ellipse {fmt(g[0])}% {fmt(g[1])}% at {fmt(g[2])}% {fmt(g[3])}%'
                args=[head]+[rgba(c)+' '+fmt(p)+'%' for p,c in stops]
            images.append(kind+'-gradient(\n            '+',\n            '.join(args)+'\n        )')
        props['background-image']='\n        '+',\n        '.join(images)
    b=m['border']
    if b['width']:
        props['border']=fmt(b['width'])+'px solid '+paint(b['color'])
    if any(m['radius']):
        a,b=m['radius']
        props['border-radius']=fmt(a)+'%' + (' / '+fmt(b)+'%' if a!=b else '')
    if m['shadows']:
        props['box-shadow']='\n        '+',\n        '.join(('inset ' if s['inset'] else '')+' '.join(fmt(v)+'px' for v in s['geometry'])+' '+rgba(s['color']) for s in m['shadows'])
    return INTERNAL_SELECTOR+' {\n'+''.join('    '+k+':'+('' if v.startswith('\n') else ' ')+v+';\n' for k,v in sorted(props.items()))+'}\n'


def premul(c):
    return tuple((v*c[3]+127)//255 for v in c[:3])+(c[3],)


def proposals(m):
    """Bounded, generic candidates, never accepted on algebra alone."""
    for i,layer in enumerate(m['layers']):
        s=layer['stops'];colors=[c for _,c in s]
        if all(c[3]==0 for c in colors):
            n=deepcopy(m);del n['layers'][i];yield n
        elif all(premul(c)==premul(colors[0]) for c in colors):
            # A uniform bottom image can be expressed as a flat paint if the
            # old background is transparent. Native parity decides rounding.
            if i==len(m['layers'])-1 and m['bg'][3]==0:
                n=deepcopy(m);n['bg']=list(colors[0]);del n['layers'][i];yield n
            n=deepcopy(m);n['layers'][i]=dict(type='linear',geometry=[180],stops=[[0,list(colors[0])],[100,list(colors[0])]]);yield n
        # Exact channel-wise collinear interior stops are redundant in a
        # linear model, but still need GTK validation (including Cairo rounding).
        for k in range(1,len(s)-1):
            p,c=s[k];pa,ca=s[k-1];pb,cb=s[k+1]
            if all(abs((b-a)*(p-pa)-(v-a)*(pb-pa))<1e-8 for a,b,v in zip(ca,cb,c)):
                n=deepcopy(m);del n['layers'][i]['stops'][k];yield n
    for i,shadow in enumerate(m['shadows']):
        if shadow['color'][3]==0:
            n=deepcopy(m);del n['shadows'][i];yield n


def ablation_proposals(m):
    """Test paint removal even where opacity alone cannot prove invisibility."""
    if m['bg'][3]:
        n=deepcopy(m);n['bg']=[0,0,0,0];yield n
    for i,layer in enumerate(m['layers']):
        if i+1<len(m['layers']) and all(c[3]==255 for _,c in layer['stops']):
            n=deepcopy(m);n['layers']=n['layers'][:i+1];n['bg']=[0,0,0,0];yield n
        n=deepcopy(m);del n['layers'][i];yield n
        for k in range(1,len(layer['stops'])-1):
            n=deepcopy(m);del n['layers'][i]['stops'][k];yield n
    for i in range(len(m['shadows'])):
        n=deepcopy(m);del n['shadows'][i];yield n
    if m['border']['width']:
        n=deepcopy(m);n['border']=empty_border();yield n
    yield from proposals(m)


def sizes(w,h):
    # Test the original, a larger size and a changed aspect ratio (bounded).
    out=[]
    for size in ((w,h),(min(512,2*w),min(512,2*h)),
                 (min(512,max(2,w//2+3)),min(512,max(2,h+7))),
                 (max(2,w//2),max(2,h//2))):
        if size not in out:out.append(size)
        if len(out)==3:break
    return out


def render_compact(draw, css, w, h):
    # Both rules target the same internal node. The first is a fully neutral
    # reset, so omission never relies on the default Adwaita button theme.
    body(css)
    return draw(NEUTRAL+css,w,h)


def build_presentation(native, model, frame):
    """Native-only bounded finalisation; counter separate from search/replay.

    Return (proof, draws); if no safe compact presentation, return (None, draws).
    The canonical source and checkpoint are not modified.
    """
    if not hasattr(native,'widgets'):
        return None,0  # fake/offline test adapters never claim native parity
    h,w=frame.shape[:2];draws=0
    def draw(css,ww,hh):
        nonlocal draws
        draws+=1
        return native.widgets.direct.render(css,ww,hh)
    dims=sizes(w,h);source=emit(model);refs=[frame]
    try:
        # Independently re-render at non-training dimensions.
        for ww,hh in dims[1:]:refs.append(draw(source,ww,hh))
    except (ValueError,RuntimeError):
        return None,draws
    def exact(css):
        try:
            return all(np.array_equal(render_compact(draw,css,ww,hh),ref)
                       for (ww,hh),ref in zip(dims,refs))
        except (ValueError,RuntimeError):
            return False
    current=deepcopy(model);css=compact_css(current)
    if not exact(css):
        return None,draws
    attempted={css};tries=0
    while tries<MAX_ATTEMPTS:
        options=[]
        for n in ablation_proposals(current):
            try:options.append((compact_css(n),n))
            except ValueError:continue
        options.sort(key=lambda x:len(x[0].encode()))
        changed=False
        for candidate,n in options:
            if tries>=MAX_ATTEMPTS:break
            if candidate in attempted or len(candidate.encode())>=len(css.encode()):continue
            attempted.add(candidate);tries+=1
            if exact(candidate):
                current=n;css=candidate;changed=True;break
        if not changed:break
    proof=dict(schema='neutral-gtk-compact-v1',css=css,model=current,
               css_sha256=sha(css.encode()),source_sha256=sha(source.encode()),
               checks=[dict(w=ww,h=hh,frame_sha256=sha(ref.tobytes())) for (ww,hh),ref in zip(dims,refs)])
    return proof,draws


def check_presentation(proof, model, frame):
    require(set(proof)=={'schema','css','model','css_sha256','source_sha256','checks'} and proof['schema']=='neutral-gtk-compact-v1','compact proof schema')
    css=compact_css(proof['model'])
    require(proof['css']==css and sha(css.encode())==proof['css_sha256'] and sha(emit(model).encode())==proof['source_sha256'],'compact CSS binding')
    h,w=frame.shape[:2];checks=proof['checks']
    require([(r['w'],r['h']) for r in checks]==sizes(w,h) and checks[0]['frame_sha256']==sha(frame.tobytes()),'compact size/frame binding')
    require(all(set(r)=={'w','h','frame_sha256'} and re.fullmatch('[0-9a-f]{64}',r['frame_sha256']) for r in checks),'compact frame hashes')
    return True
