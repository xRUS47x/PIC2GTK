"""Native Gtk 3/Cairo renderer. No browser approximation or raster-to-CSS cheating.

All calls must be made from one thread: GTK's style machinery is not thread-safe.
The pixels returned here are Cairo's *premultiplied sRGB* BGRA bytes converted
into RGBA order, not straight-alpha Pillow RGBA pixels."""
from __future__ import annotations
import ctypes as C
from ctypes.util import find_library
import numpy as np
from pic2gtk.core.timing import span
from pic2gtk.rendering.numeric import cairo_rgba
P = C.c_void_p
S = C.c_char_p
I = C.c_int
U = C.c_uint
D = C.c_double
L = C.c_long

class GtkUnavailable(RuntimeError):
    pass

def _bind(lib, name, args, restype):
    fn = getattr(lib, name)
    fn.argtypes = args
    fn.restype = restype
    return fn

class GError(C.Structure):
    _fields_ = [('domain', U), ('code', I), ('message', S)]

class NativeGtkRenderer:
    """Render a GTK CSS button node in the requested pixel dimensions."""

    def __init__(self):
        try:
            self.gtk = C.CDLL(find_library('gtk-3'))
            self.cairo = C.CDLL(find_library('cairo'))
            self.gobj = C.CDLL(find_library('gobject-2.0'))
        except (OSError, TypeError) as exc:
            raise GtkUnavailable('GTK 3, Cairo or GObject unavailable') from exc
        g, c, o = (self.gtk, self.cairo, self.gobj)
        self.gtk_init_check = _bind(g, 'gtk_init_check', [P, P], I)
        if not self.gtk_init_check(None, None):
            raise GtkUnavailable('GTK could not open a display. On Linux, use xvfb-run if necessary.')
        self.gtk_version = '.'.join((str(_bind(g, method, [], U)()) for method in ('gtk_get_major_version', 'gtk_get_minor_version', 'gtk_get_micro_version')))
        self.gtk_button_new = _bind(g, 'gtk_button_new', [], P)
        self.gtk_widget_get_style_context = _bind(g, 'gtk_widget_get_style_context', [P], P)
        self.gtk_style_context_add_class = _bind(g, 'gtk_style_context_add_class', [P, S], None)
        self.gtk_style_context_add_provider = _bind(g, 'gtk_style_context_add_provider', [P, P, U], None)
        self.gtk_style_context_remove_provider = _bind(g, 'gtk_style_context_remove_provider', [P, P], None)
        self.gtk_css_provider_new = _bind(g, 'gtk_css_provider_new', [], P)
        self.gtk_css_provider_load_from_data = _bind(g, 'gtk_css_provider_load_from_data', [P, S, L, P], I)
        self.gtk_render_background = _bind(g, 'gtk_render_background', [P, P, D, D, D, D], None)
        self.gtk_render_frame = _bind(g, 'gtk_render_frame', [P, P, D, D, D, D], None)
        self.cairo_image_surface_create = _bind(c, 'cairo_image_surface_create', [I, I, I], P)
        self.cairo_create = _bind(c, 'cairo_create', [P], P)
        self.cairo_destroy = _bind(c, 'cairo_destroy', [P], None)
        self.cairo_surface_flush = _bind(c, 'cairo_surface_flush', [P], None)
        self.cairo_surface_destroy = _bind(c, 'cairo_surface_destroy', [P], None)
        self.cairo_image_surface_get_data = _bind(c, 'cairo_image_surface_get_data', [P], P)
        self.cairo_image_surface_get_stride = _bind(c, 'cairo_image_surface_get_stride', [P], I)
        self.g_object_unref = _bind(o, 'g_object_unref', [P], None)
        self.g_object_ref_sink = _bind(o, 'g_object_ref_sink', [P], P)
        self.g_signal_connect_data = _bind(o, 'g_signal_connect_data', [P, S, P, P, P, U], C.c_ulong)
        self._parsing_errors = []
        callback_type = C.CFUNCTYPE(None, P, P, C.POINTER(GError), P)

        def parsing_error(_provider, _section, err, _user):
            if err:
                self._parsing_errors.append((int(err.contents.code), (err.contents.message or b'').decode('utf-8', 'replace')))
        self._parser_callback = callback_type(parsing_error)
        self.widget = self.gtk_button_new()
        if not self.widget:
            raise GtkUnavailable('Could not create GtkButton')
        self.g_object_ref_sink(self.widget)
        self.ctx = self.gtk_widget_get_style_context(self.widget)
        self.gtk_style_context_add_class(self.ctx, b'pic2gtk')
        self._provider = None

    def render(self, css: str, width: int, height: int) -> np.ndarray:
        if not (1 <= width <= 512 and 1 <= height <= 512):
            raise ValueError('Image size must be between 1 and 512 pixels per axis')
        with span('gtk_css'):
            data = css.encode('utf-8')
            provider = self.gtk_css_provider_new()
            if not provider:
                raise RuntimeError('Could not create GTK CSS provider')
            try:
                self._parsing_errors.clear()
                self.g_signal_connect_data(provider, b'parsing-error', C.cast(self._parser_callback, P), None, None, 0)
                ok = self.gtk_css_provider_load_from_data(provider, data, len(data), None)
                hard_errors = [msg for code, msg in self._parsing_errors if code != 4]
                if not ok or hard_errors:
                    raise ValueError('GTK CSS Parsing: ' + '; '.join(hard_errors[:4]))
                if self._provider:
                    self.gtk_style_context_remove_provider(self.ctx, self._provider)
                    self.g_object_unref(self._provider)
                    self._provider = None
                self.gtk_style_context_add_provider(self.ctx, provider, 800)
                self._provider = provider
            except Exception:
                self.g_object_unref(provider)
                raise
        surface = self.cairo_image_surface_create(0, width, height)
        if not surface:
            raise RuntimeError('Cairo could not create pixel buffer')
        cr = self.cairo_create(surface)
        if not cr:
            self.cairo_surface_destroy(surface)
            raise RuntimeError('Cairo could not create drawing context')
        try:
            with span('gtk_paint'):
                self.gtk_render_background(self.ctx, cr, 0.0, 0.0, float(width), float(height))
                self.gtk_render_frame(self.ctx, cr, 0.0, 0.0, float(width), float(height))
                self.cairo_surface_flush(surface)
            with span('gtk_pixels'):
                stride = self.cairo_image_surface_get_stride(surface)
                ptr = self.cairo_image_surface_get_data(surface)
                # The view is scoped to the live Cairo surface. Return an owned
                # contiguous RGBA array before destroying it.
                if not ptr or stride < width*4:
                    raise RuntimeError('invalid Cairo image buffer')
                raw = (C.c_ubyte * (stride * height)).from_address(ptr)
                bgra = np.frombuffer(raw, np.uint8).reshape((height, stride))[:, :width * 4]
                bgra = bgra.reshape(height, width, 4)
                return cairo_rgba(bgra)
        finally:
            self.cairo_destroy(cr)
            self.cairo_surface_destroy(surface)

    def close(self):
        if self._provider:
            self.gtk_style_context_remove_provider(self.ctx, self._provider)
            self.g_object_unref(self._provider)
            self._provider = None
        if self.widget:
            self.g_object_unref(self.widget)
            self.widget = None
