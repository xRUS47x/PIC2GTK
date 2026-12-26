"""GTK 3.24 widget draw adapter; no simulated widget rendering. Main thread only."""
import ctypes as C
import re
from functools import lru_cache
from pic2gtk.rendering.gtk_renderer import NativeGtkRenderer
from pic2gtk.rendering.gtk_renderer import _bind
from pic2gtk.rendering.gtk_renderer import P
from pic2gtk.rendering.gtk_renderer import S
from pic2gtk.rendering.gtk_renderer import I
from pic2gtk.rendering.gtk_renderer import U
from pic2gtk.rendering.gtk_renderer import D
PROPS = set('background-color background-image background-position background-size background-repeat background-clip background-origin background-blend-mode border border-color border-width border-style border-radius border-top border-bottom border-left border-right border-top-width border-right-width border-bottom-width border-left-width border-top-color border-right-color border-bottom-color border-left-color border-top-style border-right-style border-bottom-style border-left-style border-top-left-radius border-top-right-radius border-bottom-left-radius border-bottom-right-radius border-image box-shadow outline outline-color outline-style outline-width outline-offset margin margin-top margin-right margin-bottom margin-left padding padding-top padding-right padding-bottom padding-left min-width min-height'.split())

def body(css, *, ignore_selector=False):
    # Successful exact-string validation only. Keep large external previews
    # outside the cache; no parser errors or mutable values are memoized.
    return _cached_body(css, ignore_selector) if len(css) <= 8192 else _body(css, ignore_selector)


@lru_cache(maxsize=256)
def _cached_body(css, ignore_selector):
    return _body(css, ignore_selector)


def _body(css, ignore_selector):
    if len(css.encode()) > 150000:
        raise ValueError('CSS too large')
    # On seed import the selector is opaque and is never sent to GTK.
    # Still require exactly one rule; no at-rules or extra declaration blocks.
    selector = r'[^{};@]+' if ignore_selector else r'(?:CSS-NODE|button\.pic2gtk)'
    m = re.fullmatch(r'\s*(' + selector + r')\s*\{([^{}]*)\}\s*', css, re.S)
    if not m or not m[1].strip():
        raise ValueError('Exactly one CSS block with an arbitrary selector is required' if ignore_selector
                         else 'one neutral CSS-NODE block required')
    b = m[2]
    if not re.fullmatch('[a-zA-Z0-9\\s.,%#()\\-+:;/]*', b) or re.search('url\\s*\\(|image\\s*\\(|resource|/\\*|\\*/|@', b, re.I):
        raise ValueError('unsupported CSS syntax/resource')
    for d in b.split(';'):
        if not d.strip():
            continue
        k, sep, v = d.partition(':')
        if not sep or k.strip() not in PROPS or (not v.strip()):
            raise ValueError('unsupported declaration: ' + k)
        if k.strip() == 'border-image' and v.strip() != 'none':
            raise ValueError('border-image must be none')
    return b

class Widgets:

    def __init__(self):
        self.direct = NativeGtkRenderer()
        self.gtk_version = self.direct.gtk_version
        if not self.gtk_version.startswith('3.24.'):
            raise RuntimeError('GTK 3.24 required')
        g = self.direct.gtk
        c = self.direct.cairo
        o = self.direct.gobj

        def bind(name, args, result):
            setattr(self, name, _bind(g, name, args, result))
        for name, args, result in [('gtk_events_pending', [], I), ('gtk_main_iteration_do', [I], I), ('gtk_settings_get_default', [], P)]:
            bind(name, args, result)
        self.setprop = o.g_object_set
        self.setprop.argtypes = [P, S]
        self.setprop.restype = None
        self.setprop(self.gtk_settings_get_default(), b'gtk-enable-animations', I(0), P())
        self.getprop = o.g_object_get
        self.getprop.argtypes = [P, S]
        self.getprop.restype = None
        self.free = _bind(C.CDLL('libglib-2.0.so.0'), 'g_free', [P], None)
        self.theme = None

    def set_theme(self, theme):
        if theme not in ('Adwaita', 'HighContrast'):
            raise ValueError('unsupported theme')
        self.setprop(self.gtk_settings_get_default(), b'gtk-theme-name', S(theme.encode()), P())
        self.drain()
        v = P()
        self.getprop(self.gtk_settings_get_default(), b'gtk-theme-name', C.byref(v), P())
        actual = C.string_at(v).decode()
        self.free(v)
        if actual != theme:
            raise RuntimeError('theme mismatch: ' + actual)
        self.theme = actual

    def drain(self):
        for _ in range(500):
            if not self.gtk_events_pending():
                return
            self.gtk_main_iteration_do(0)
        raise RuntimeError('GTK event queue did not settle')

    def close(self):
        self.direct.close()
