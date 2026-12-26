"""RC production model space: optical modules, never a pixel-grid surrogate.
All geometry is dimensionless except intentionally physical inset shadows.
Bounds are independent of input resolution. No raw CSS enters the generator."""
from pic2gtk.core.timing import stage

from pic2gtk.core.types import OpticalModel, Border, Scalar, RGBA
import math, re
from functools import lru_cache
from pic2gtk.core.integrity import require
from pic2gtk.rendering.gtk_context import body
from pic2gtk.export.css_tokens import split
MAX_LAYERS = 10
MAX_STOPS = 5

def layer_limit():
    return MAX_LAYERS

def empty_border() -> Border:
    return dict(width=0, color=[0, 0, 0, 0])

def number(v: Scalar, lo: Scalar, hi: Scalar) -> None:
    require(type(v) in (int, float) and math.isfinite(v) and (lo <= v <= hi), 'model number')

def color(c: RGBA) -> None:
    require(isinstance(c, list) and len(c) == 4 and all((type(v) is int and 0 <= v <= 255 for v in c)), 'RGBA')

def stop_spacing(positions, kind, epsilon=0.00010000001):
    """At most one interior coincident pair in a linear gradient.
    All other intervals retain the resolution-independent eight-point floor.
    Radial offsets have different GTK semantics and remain unchanged.
    """
    gaps=[b-a for a,b in zip(positions,positions[1:])]
    hard=[i for i,gap in enumerate(gaps) if gap==0]
    return (len(hard)<=1 and (not hard or
            kind=='linear' and 0<hard[0]<len(gaps)-1)
            and all(gap==0 or gap>=8-epsilon for gap in gaps))


def validate(m: OpticalModel) -> OpticalModel:
    require(isinstance(m, dict) and set(m) == {'bg', 'radius', 'layers', 'shadows', 'border'}, 'model fields')
    color(m['bg'])
    require(set(m['border']) == {'width', 'color'}, 'border schema')
    number(m['border']['width'], 0, 16)
    color(m['border']['color'])
    require(len(m['radius']) == 2, 'radius')
    [number(v, 0, 50) for v in m['radius']]
    require(len(m['layers']) <= layer_limit() and len(m['shadows']) <= 3, 'module limit')
    for l in m['layers']:
        require(set(l) == {'type', 'geometry', 'stops'} and l['type'] in ('linear', 'radial'), 'layer schema')
        g = l['geometry']
        require(len(g) == (1 if l['type'] == 'linear' else 4), 'geometry length')
        if l['type'] == 'linear':
            number(g[0], 0, 360)
        else:
            [number(v, 8, 150) for v in g[:2]]
            [number(v, 0, 100) for v in g[2:]]
        s = l['stops']
        require(2 <= len(s) <= MAX_STOPS, 'stop count')
        for p, c in s:
            number(p, 0, 100)
            color(c)
        require(stop_spacing([p for p,c in s], l['type']), 'narrow stop interval')
    for s in m['shadows']:
        require(set(s) == {'geometry', 'color', 'inset'} and type(s['inset']) is bool, 'shadow fields')
        g = s['geometry']
        require(len(g) == 4, 'shadow geometry')
        [number(v, -8, 8) for v in g[:2]]
        number(g[2], 0, 12)
        number(g[3], -8, 8)
        color(s['color'])
    return m

@lru_cache(maxsize=8192)
def _fmt(v: Scalar) -> str:
    return f'{v:.4f}'.rstrip('0').rstrip('.') or '0'


def fmt(v: Scalar) -> str:
    # Python treats negative zero as equal to positive zero; CSS identity does not.
    return ('-0' if math.copysign(1, v)<0 else '0') if v == 0 else _fmt(v)


@lru_cache(maxsize=8192)
def _rgba(c: tuple) -> str:
    return f'rgba({c[0]}, {c[1]}, {c[2]}, {fmt(c[3] / 255)})'


def rgba(c: RGBA) -> str:
    return _rgba(tuple(c))

@stage("css")
def emit(m: OpticalModel) -> str:
    return emit_validated(validate(m))

def emit_validated(m: OpticalModel) -> str:
    """Internal serializer for a just-validated, owned model."""
    ls = []
    for l in m['layers']:
        g = l['geometry']
        head = fmt(g[0]) + 'deg' if l['type'] == 'linear' else f'ellipse {fmt(g[0])}% {fmt(g[1])}% at {fmt(g[2])}% {fmt(g[3])}%'
        ls.append(l['type'] + '-gradient(\n            ' + head + ',\n            ' + ',\n            '.join((rgba(c) + ' ' + fmt(p) + '%' for p, c in l['stops'])) + '\n        )')
    shadows = [('inset ' if s['inset'] else '') + ' '.join((fmt(v) + 'px' for v in s['geometry'])) + ' ' + rgba(s['color']) for s in m['shadows']]
    r = m['radius']
    props = {'background-color': rgba(m['bg']), 'background-image': '\n        ' + ',\n        '.join(ls) if ls else 'none', 'border-color': rgba(m['border']['color']), 'border-style': 'solid' if m['border']['width'] else 'none', 'border-width': fmt(m['border']['width']) + 'px', 'border-image': 'none', 'border-radius': fmt(r[0]) + '% / ' + fmt(r[1]) + '%', 'box-shadow': '\n        ' + ',\n        '.join(shadows) if shadows else 'none', 'margin': '0', 'outline': 'none', 'padding': '0'}
    return 'button.pic2gtk {\n' + ''.join(('    ' + k + ':' + ('' if v.startswith('\n') else ' ') + v + ';\n' for k, v in sorted(props.items()))) + '}\n'

@stage("css")
def qualify(css: str) -> bool:
    # Only successful exact-string qualifications are reused. The policy
    # bounds are part of the key (study arms may change them).
    require(len(css.encode()) <= 8192, 'raster/resource or excessive CSS')
    return _qualify(css, layer_limit(), MAX_STOPS)


@lru_cache(maxsize=512)
def _qualify(css: str, max_layers: int, max_stops: int) -> bool:
    require(len(css.encode()) <= 8192 and (not re.search('calc\\s*\\(|repeating-|url\\s*\\(|image\\s*\\(', css, re.I)), 'raster/resource or excessive CSS')
    d = {}
    for decl in body(css).split(';'):
        if decl.strip():
            k, v = map(str.strip, decl.split(':', 1))
            require(k not in d, 'duplicate CSS')
            d[k] = v
    require(set(d) <= {'background-color', 'background-image', 'background-position', 'background-repeat', 'background-size', 'border', 'border-color', 'border-style', 'border-width', 'border-image', 'border-radius', 'box-shadow', 'margin', 'outline', 'padding', 'min-height', 'min-width'}, 'CSS property')
    for k in ('margin', 'padding', 'min-height', 'min-width'):
        require(k not in d or re.fullmatch('0(?:\\.0+)?(?:px)?(?:\\s+0(?:\\.0+)?(?:px)?)*', d[k]), 'fixed box geometry')
    for k in ('background-position', 'background-size', 'background-repeat'):
        if k in d:
            allowed = {'background-position': {'50% 50%', '0% 0%', 'center', 'center center'}, 'background-size': {'100% 100%', 'auto', 'auto auto'}, 'background-repeat': {'no-repeat', 'repeat'}}[k]
            require(all((' '.join(v.split()) in allowed for v in split(d[k]))), 'patch placement')
    require(d.get('border-image', 'none') == 'none' and d.get('outline', 'none') == 'none', 'border/outline grammar')
    require(d.get('border', '0') in ('0', '0px', 'none'), 'border shorthand not canonical')
    require(d.get('border-style', 'none') in ('none', 'solid'), 'border style')
    require(re.fullmatch('(?:0|(?:\\d+(?:\\.\\d+)?)px)', d.get('border-width', '0')) is not None and float(d.get('border-width', '0').removesuffix('px')) <= 16, 'border width')
    require('px' not in d.get('border-radius', ''), 'fixed radius')
    layers = split(d.get('background-image', 'none'))
    layers = [] if layers == ['none'] else layers
    require(len(layers) <= max_layers, 'layer count')
    for l in layers:
        require(re.match('\\s*(linear|radial)-gradient\\(', l) and 'px' not in l, 'nonrelative gradient')
        parts = split(l[l.index('(') + 1:l.rindex(')')])
        require(3 <= len(parts) <= max_stops + 1, 'gradient stop count')
        positions = []
        for p in parts[1:]:
            match = re.search('\\s(\\d+(?:\\.\\d+)?)%\\s*$', p)
            require(match is not None, 'explicit relative stop')
            positions.append(float(match[1]))
        require(0 <= positions[0] <= positions[-1] <= 100 and stop_spacing(positions, l.strip().split('-',1)[0]), 'raster stop spacing')
    shadows = split(d.get('box-shadow', 'none'))
    shadows = [] if shadows == ['none'] else shadows
    require(len(shadows) <= 3, 'shadow count/type')
    _import_declarations({k: " ".join(v.split()) for k,v in d.items()}, None)
    return True

def import_css(css: str, shape: tuple[int, ...] | None, *, normalize_seed=False, notes=None) -> OpticalModel:
    """Explicit seed migration, never a claim of equal CSS or old checkpoint replay.
    Only full-box analytic layers. One exact source-size background can be
    normalized to 100%; all proposed models are measured afresh. No calc."""
    require(isinstance(css, str) and len(css.encode()) <= 8192, 'Raster-like CSS cannot be imported')
    if normalize_seed:
        css=re.sub(r'/\*.*?\*/',' ',css,flags=re.S)
        require('/*' not in css and '*/' not in css,'Incomplete CSS comment')
    declarations = body(css, ignore_selector=True)
    require(not re.search(r'calc\s*\(|repeating-|url\s*\(', declarations, re.I), 'Raster-like CSS cannot be imported')
    d = {}
    for decl in declarations.split(';'):
        if decl.strip():
            k, v = map(str.strip, decl.split(':', 1))
            require(k not in d, 'duplicate CSS')
            d[k] = ' '.join(v.split())
    return _import_declarations(d, shape, seed_import=True, normalize_seed=normalize_seed, notes=notes)


def _seed_stops(st, notes, kind):
    require(2 <= len(st) <= 64, 'Seed CSS: 2–64 color stops per gradient')
    for p,c in st:
        number(p,0,100);color(c)
    require(all(b[0]>=a[0] for a,b in zip(st,st[1:])), 'Seed CSS: color stops must be in ascending order')
    if len(st)<=MAX_STOPS and stop_spacing([p for p,c in st],kind):
        return st
    # Greedy max-error knot insertion on premultiplied RGBA. Keep endpoints,
    # use a constant extension if their distance is below the model spacing.
    def prem(c):return [v*c[3]/255 for v in c[:3]]+[c[3]]
    src=st
    if st[-1][0]-st[0][0]<8:
        st=[[0,st[0][1]],*st,[100,st[-1][1]]]
    chosen=[0,len(st)-1]
    # Prefer the largest actual interior color discontinuity over a smeared
    # approximation. Small per-row staircase changes are not promoted to a
    # chain of hard edges. Equal-color coincident pairs need no special model.
    if kind=='linear':
        jumps=[(max(abs(a-b) for a,b in zip(prem(st[i][1]),prem(st[i+1][1]))),-i,i)
               for i in range(1,len(st)-2) if st[i][0]==st[i+1][0]
               and st[i][0]-st[0][0]>=8 and st[-1][0]-st[i][0]>=8]
        if jumps and max(jumps)[0]>0:
            i=max(jumps)[2];chosen=[0,i,i+1,len(st)-1]
    while len(chosen)<MAX_STOPS:
        candidates=[]
        for a,b in zip(chosen,chosen[1:]):
            pa,ca=st[a];pb,cb=st[b]
            for i in range(a+1,b):
                pi,ci=st[i]
                if pi-pa<8 or pb-pi<8:continue
                t=(pi-pa)/(pb-pa)
                err=max(abs(v-(u+(w-u)*t)) for u,w,v in zip(prem(ca),prem(cb),prem(ci)))
                candidates.append((err,-i,i))
        if not candidates or max(candidates)[0]<=0:break
        chosen.append(max(candidates)[2]);chosen.sort()
    out=[st[i] for i in chosen]
    notes.append(f'Gradient: {len(src)} → {len(out)} color stops (approximated seed model)')
    return out


def _seed_shadows(sh,b,notes):
    require(len(sh)<=16,'Seed CSS: maximum 16 shadows')
    for item in sh:
        validate(dict(bg=[0,0,0,0],radius=[0,0],layers=[],shadows=[item],border=empty_border()))
    if len(sh)<=3:return sh,b
    original=len(sh)
    def directional(s):
        x,y,blur,spread=s['geometry']
        return s['inset'] and not blur and not spread and bool(x)!=bool(y)
    # A border represented as the last inset ring is a common analytical
    # export. Translate it back to the bounded search representation.
    last=sh[-1];x,y,blur,ring=last['geometry']
    if not b['width'] and last['inset'] and x==y==blur==0 and 0<ring<=8 and all(directional(s) and max(abs(s['geometry'][0]),abs(s['geometry'][1]))>ring for s in sh[:-1]):
        b=dict(width=ring,color=last['color']);sh=sh[:-1]
        for s in sh:
            s['geometry']=[v-math.copysign(ring,v) if v and i<2 else v for i,v in enumerate(s['geometry'])]
        notes.append('Inset ring approximated as a border seed model')
    # Four distinct directional highlights at the same depth become a ring.
    groups={}
    for i,s in enumerate(sh):
        if directional(s):
            x,y=s['geometry'][:2];depth=max(abs(x),abs(y));groups.setdefault(depth,[]).append((i,s))
    for depth,entries in groups.items():
        dirs={(math.copysign(1,s['geometry'][0]) if s['geometry'][0] else 0,math.copysign(1,s['geometry'][1]) if s['geometry'][1] else 0) for _,s in entries}
        if len(entries)==4 and len(dirs)==4:
            ids={i for i,_ in entries}
            colors=[s['color'] for _,s in entries]
            alpha=sum(c[3] for c in colors);c=[round(sum(c[j]*c[3] for c in colors)/alpha) if alpha else 0 for j in range(3)]+[round(alpha/4)]
            sh=[dict(geometry=[0,0,0,depth],color=c,inset=True) if i==min(ids) else s for i,s in enumerate(sh) if i==min(ids) or i not in ids]
            break
    if len(sh)>3:
        # Keep the most substantial shadows, maintaining original paint order.
        ids=sorted(sorted(range(len(sh)),key=lambda i:(-sh[i]['color'][3]*sum(abs(v) for v in sh[i]['geometry']),i))[:3])
        sh=[sh[i] for i in ids]
    notes.append(f'Shadows: {original} → {len(sh)} (approximated seed model)')
    return sh,b


def _import_declarations(d, shape, *, seed_import=False, normalize_seed=False, notes=None):
    # The caller has already checked the complete source string and duplicate
    # declarations. Preserve the seed parser's value grammar and normalization.
    allowed = {'background-color', 'background-image', 'background-position', 'background-repeat', 'background-size', 'border', 'border-color', 'border-style', 'border-width', 'border-image', 'border-radius', 'box-shadow', 'margin', 'outline', 'padding', 'min-height', 'min-width'}
    notes=[] if notes is None else notes
    if normalize_seed:
        for key in ('background-clip','background-origin'):
            if key in d:
                require(d[key] in ('padding-box','border-box'), 'Seed CSS: background box')
                notes.append(key+' '+d.pop(key)+' → Engine default (seed model)')
    require(set(d) <= allowed, 'unsupported import property')
    require(d.get('outline', 'none') == 'none' and d.get('border-image', 'none') == 'none', 'border-image/outline import')
    require(d.get('border-style', 'none') in ('none', 'solid'), 'border style')
    h, w = shape[:2] if shape is not None else (None, None)
    for k in ('margin', 'padding', 'min-height', 'min-width'):
        require(k not in d or re.fullmatch('0(?:\\.0+)?(?:px)?(?:\\s+0(?:\\.0+)?(?:px)?)*', d[k]), 'fixed widget geometry')
    for v in split(d.get('background-size', '100% 100%')):
        if v in ('100% 100%', 'auto', 'auto auto'):
            continue
        mm = re.fullmatch('(\\d+(?:\\.\\d+)?)px (\\d+(?:\\.\\d+)?)px', v)
        require(mm is not None and float(mm[1]) == w and (float(mm[2]) == h), 'partial/fixed background not supported')
    require(all((v in ('50% 50%', '0% 0%', '0 0', 'center', 'center center') for v in split(d.get('background-position', '50% 50%')))), 'background position')
    require(all((v in ('repeat', 'no-repeat') for v in split(d.get('background-repeat', 'no-repeat')))), 'background repeat')
    num = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)'

    def col(v, *, solid_background=False):
        if v == 'transparent':
            return [0, 0, 0, 0]
        if seed_import and re.fullmatch(r'#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})', v):
            digits = v[1:]
            if len(digits) in (3, 4):
                digits = ''.join(c * 2 for c in digits)
            return [int(digits[i:i + 2], 16) for i in range(0, len(digits), 2)] + ([255] if len(digits) == 6 else [])
        if solid_background and re.fullmatch('#[0-9a-fA-F]{6}', v):
            return [int(v[i:i + 2], 16) for i in (1, 3, 5)] + [255]
        if seed_import and re.fullmatch(r'[A-Za-z]+', v):
            from PIL import ImageColor
            return list(ImageColor.getcolor(v, 'RGBA'))
        x = re.fullmatch('rgba\\(\\s*(' + num + ')\\s*,\\s*(' + num + ')\\s*,\\s*(' + num + ')\\s*,\\s*(' + num + ')\\s*\\)', v)
        if x:
            vals = list(map(float, x.groups()))
            require(all((0 <= a <= 255 for a in vals[:3])) and 0 <= vals[3] <= 1, 'color range')
            return [round(a) for a in vals[:3]] + [round(vals[3] * 255)]
        x = re.fullmatch('rgb\\(\\s*(' + num + ')\\s*,\\s*(' + num + ')\\s*,\\s*(' + num + ')\\s*\\)', v)
        require(x is not None, 'color syntax')
        vals=list(map(float,x.groups()))
        if normalize_seed:require(all(0<=a<=255 for a in vals),'color range')
        return [round(a) for a in vals] + [255]
    rad = d.get('border-radius', '0')
    rr = re.fullmatch('(' + num + ')%(?: / (' + num + ')%)?', rad)
    if rr:
        v = [float(rr[1]), float(rr[2] or rr[1])]
        factor = max(1, max(v) / 50)
        r = [x / factor for x in v]
    else:
        px=re.fullmatch('('+num+')px(?: / ('+num+')px)?',rad) if normalize_seed else None
        if px and w and h:
            a,b=float(px[1]),float(px[2] or px[1])
            require(a>=0 and b>=0,'Seed CSS: negative radius')
            v=[100*a/w,100*b/h];factor=max(1,max(v)/50);r=[x/factor for x in v]
            if a or b:notes.append('Pixel radius → relative radius at target dimensions')
        else:
            require(rad in ('0', '0px'), 'only relative radius')
            r = [0, 0]
    ls = []
    for text in [] if d.get('background-image', 'none') == 'none' else split(d['background-image']):
        head, _, tail = text.partition('(')
        require(head in ('linear-gradient', 'radial-gradient') and tail.endswith(')'), 'gradient syntax')
        parts = split(tail[:-1])
        kind = head.split('-')[0]
        # On seed import accept the CSS default linear direction and
        # omitted stop positions, including constant two-colour gradients.
        # The canonical production parser below is not broadened.
        if seed_import and kind == 'linear':
            angle = re.fullmatch('(' + num + ')deg', parts[0])
            directions = {'to top':0, 'to right':90, 'to bottom':180, 'to left':270,
                          'to top right':45, 'to right top':45, 'to bottom right':135,
                          'to right bottom':135, 'to bottom left':225, 'to left bottom':225,
                          'to top left':315, 'to left top':315}
            direction = directions.get(parts[0].lower())
            g = [float(angle[1]) % 360] if angle else [direction if direction is not None else 180]
            values = parts[1:] if angle or direction is not None else parts
            if direction is not None and direction % 90:
                notes.append('Diagonal keyword → initial angle; native search may refine it')
            st = []
            for entry in values:
                z = re.fullmatch('(.+?) (' + num + ')%', entry)
                double = re.fullmatch('(.+?) (' + num + ')% (' + num + ')%', entry) if normalize_seed else None
                if double:
                    st.extend([[float(double[2]), col(double[1])], [float(double[3]), col(double[1])]])
                else:
                    st.append([float(z[2]) if z else None, col(z[1] if z else entry)])
            require(2 <= len(st) <= (64 if normalize_seed else MAX_STOPS), 'stop count')
            if st[0][0] is None:st[0][0]=0
            if st[-1][0] is None:st[-1][0]=100
            i=0
            while i<len(st)-1:
                j=i+1
                while st[j][0] is None:j+=1
                for k in range(i+1,j):st[k][0]=st[i][0]+(st[j][0]-st[i][0])*(k-i)/(j-i)
                i=j
        else:
            x = re.fullmatch('(' + num + ')deg', parts[0]) if kind == 'linear' else re.fullmatch('ellipse (' + num + ')% (' + num + ')% at (' + num + ')% (' + num + ')%', parts[0])
            require(x is not None, 'relative optical geometry')
            g = list(map(float, x.groups()))
            g = [g[0] % 360] if kind == 'linear' else g
            st = []
            for a in parts[1:]:
                z = re.fullmatch('(.+?) (' + num + ')%', a)
                require(z is not None, 'relative gradient stops')
                st.append([float(z[2]), col(z[1])])
        if normalize_seed:st=_seed_stops(st,notes,kind)
        ls.append(dict(type=kind, geometry=g, stops=st))
    sh = []
    for text in [] if d.get('box-shadow', 'none') == 'none' else split(d['box-shadow']):
        m = re.fullmatch('(inset )?((?:' + num + '(?:px)?\\s+){2,4})(.+)', text)
        require(m is not None, 'shadow syntax')
        g = [float(a.removesuffix('px')) for a in m[2].split()]
        g += [0] * (4 - len(g))
        sh.append(dict(geometry=g, color=col(m[3]), inset=bool(m[1])))
    if seed_import:
        b = _import_seed_border(d)
    else:
        # Keep the canonical winner grammar and hot qualification path
        # unchanged; only the explicitly normalized seed parser is widened.
        bw = d.get('border-width', '0')
        require(re.fullmatch('(?:0|' + num + 'px)', bw) is not None, 'border width syntax')
        b = dict(width=float(bw.removesuffix('px')), color=col(d.get('border-color', 'transparent')))
        if d.get('border-style', 'none') == 'none':
            b = empty_border()
    if normalize_seed:sh,b=_seed_shadows(sh,b,notes)
    return validate(dict(bg=col(d.get('background-color', 'transparent'), solid_background=True), radius=r, layers=ls, shadows=sh, border=b))


def _import_seed_border(d):
    # Border accepts explicit common color and length forms independently
    # of the older gradient grammar.
    border_num = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)'

    def border_color(value):
        value = value.lower()
        if re.fullmatch(r'#(?:[0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})', value):
            digits = value[1:]
            if len(digits) in (3, 4):
                digits = ''.join(c * 2 for c in digits)
            return [int(digits[i:i + 2], 16) for i in range(0, len(digits), 2)] + ([255] if len(digits) == 6 else [])
        if value != 'transparent' and re.fullmatch(r'[a-z]+', value):
            from PIL import ImageColor
            return list(ImageColor.getcolor(value, 'RGBA'))
        if value == 'transparent':
            return [0, 0, 0, 0]
        x = re.fullmatch(r'(rgb|rgba)\(\s*(' + border_num + r')\s*,\s*(' + border_num + r')\s*,\s*(' + border_num + r')(?:\s*,\s*(' + border_num + r'))?\s*\)', value)
        require(x is not None and (x[1] == 'rgba') == (x[5] is not None), 'border color syntax')
        vals = [float(x[i]) for i in (2, 3, 4)]
        alpha = float(x[5]) if x[5] is not None else 1
        require(all(0 <= v <= 255 for v in vals) and 0 <= alpha <= 1, 'border color range')
        return [round(v) for v in vals] + [round(alpha * 255)]

    def border_width(value):
        require(re.fullmatch(r'(?:0(?:\.0+)?|' + border_num + r'px)', value) is not None, 'border width syntax')
        width = float(value.removesuffix('px'))
        number(width, 0, 16)
        return width

    # Expand the uniform shorthand in declaration order. Do not silently
    # substitute another style or discard an active border. The optical model
    # deliberately supports a single solid border, not four separate edges.
    width, style, paint = None, 'none', None
    for key, value in d.items():
        if key == 'border':
            width, style, paint = None, 'none', None
            # Only split whitespace outside RGB(A) function arguments.
            tokens = re.findall(r'[a-zA-Z]+\([^()]*\)|[^\s]+', value)
            slots = set()
            for token in tokens:
                if token in ('none', 'solid'):
                    slot = 'style'
                    style = token
                elif re.fullmatch(r'(?:0(?:\.0+)?|' + border_num + r'px)', token):
                    slot = 'width'
                    width = border_width(token)
                else:
                    slot = 'color'
                    paint = border_color(token)
                require(slot not in slots, 'duplicate border shorthand component')
                slots.add(slot)
            require(bool(tokens), 'empty border shorthand')
        elif key == 'border-width':
            width = border_width(value)
        elif key == 'border-style':
            style = value
        elif key == 'border-color':
            paint = border_color(value)
    if style == 'none' or width == 0:
        return empty_border()
    else:
        require(width is not None and paint is not None, 'solid border requires explicit width and color')
        return dict(width=width, color=paint)
