"""One disposable native GTK process for an editable, unqualified CSS rule.
It never uses the production exporter, job database, or native search counters.
"""
import json
import sys
import subprocess
from pic2gtk.core.integrity import require
from pic2gtk.core.limits import MAX_SEED_CSS_BYTES
from pic2gtk.core.paths import ROOT
from pic2gtk.export.compact import NEUTRAL, seed_and_selector
from pic2gtk.rendering.gtk_context import Widgets, body
from pic2gtk.rendering.native_pixels import valid_frame
import numpy as np


def neutral_rule(css):
    require(isinstance(css, str) and len(css.encode()) <= MAX_SEED_CSS_BYTES,
            'Preview CSS must be at most 8192 bytes')
    rule, _ = seed_and_selector(css)
    require(bool(rule), 'Enter one nonempty CSS block to preview')
    # Preserve the declarations and hard stops. Only select the neutral widget;
    # reset Adwaita defaults first, as in compact rendering.
    return NEUTRAL + 'button.pic2gtk {' + body(rule, ignore_selector=True) + '}'


def render_external(css, w, h):
    require(type(w) is int and type(h) is int and 2 <= w <= 512 and
            2 <= h <= 512 and w*h <= 65536, 'Preview image dimensions')
    rule = neutral_rule(css)
    try:
        p = subprocess.run([sys.executable, '-m', 'pic2gtk.rendering.css_preview'],
                           input=json.dumps({'rule':rule, 'w':w, 'h':h}).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           cwd=ROOT, timeout=15, check=False)
    except subprocess.TimeoutExpired as e:
        raise ValueError('Native CSS preview timed out') from e
    if p.returncode:
        # Only the bounded final exception line is delivered to the UI.
        lines = p.stderr.decode('utf-8', 'replace').strip().splitlines()
        raise ValueError((lines[-1] if lines else 'Native GTK preview failed')[:500])
    require(len(p.stdout)==w*h*4, 'Invalid native preview response')
    frame=np.frombuffer(p.stdout,np.uint8).reshape(h,w,4).copy()
    require(valid_frame(frame,(h,w,4)), 'Invalid native premultiplied preview')
    return frame


def main():
    widgets=None
    try:
        q=json.loads(sys.stdin.buffer.read(20000))
        widgets=Widgets()
        widgets.set_theme('Adwaita')
        frame=widgets.direct.render(q['rule'],q['w'],q['h'])
        require(valid_frame(frame,(q['h'],q['w'],4)), 'Invalid native preview pixels')
        sys.stdout.buffer.write(frame.tobytes())
    except Exception as e:
        print(str(e),file=sys.stderr)
        return 2
    finally:
        if widgets:widgets.close()
    return 0


if __name__=='__main__':
    sys.exit(main())
