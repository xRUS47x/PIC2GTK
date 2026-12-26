"""Separate source-only experiments from strict native source/canonical pairs."""
from pic2gtk.core.timing import span,stage
import ctypes as C
from pathlib import Path
import time
import numpy as np
from pic2gtk.rendering.gtk_context import Widgets,body
from pic2gtk.rendering.gtk_renderer import _bind
from pic2gtk.export.exporter import Export
from pic2gtk.core.models import emit,qualify
from pic2gtk.rendering.numeric import exact_pair
from pic2gtk.rendering.native_pixels import valid_frame,pair_rejection
from pic2gtk.core.integrity import digest,sha
from pic2gtk.rendering.isolation import IsolatedDraws, StartupError

class Rejected(ValueError):
    pass

class Native:
    def __init__(self,cli=None,*,isolate=True):
        self.widgets=Widgets();self.widgets.set_theme('Adwaita')
        self.exporter=Export(Path(cli).resolve()) if cli else None
        self.cost=2 if cli else 1
        self.physical=0;self.rejections=0;self.seconds=0.;self.last_canonical=None
        self.info={'gtk':self.widgets.gtk_version,'cairo':_bind(self.widgets.direct.cairo,'cairo_version_string',[],C.c_char_p)().decode(),
                   'theme':'Adwaita','mode':'canonical-pair' if cli else 'source-only',
                   'exporter_sha256':digest(cli) if cli else None}
        self.isolation=IsolatedDraws(self.widgets.direct.render,self.info['gtk'],self.info['cairo']) if isolate else None
        if self.isolation:self.widgets.direct.render=self.isolation.draw
    def __enter__(self):return self
    def __exit__(self,*_):
        if self.isolation:self.isolation.close()
        if self.exporter:self.exporter.close()
        self.widgets.close()
    def frame(self,model,w,h):
        return self.css_frame(emit(model),w,h)
    def replay_frame(self,model,w,h):
        # Both source and canonical are drawn in separately pristine processes.
        return self.css_frame(emit(model),w,h,cold=True)
    @stage("exporter")
    def prefetch(self,css_candidates):
        if self.exporter is not None:
            t=time.perf_counter()
            try:
                self.exporter.prefetch(css_candidates)
            finally:self.seconds+=time.perf_counter()-t
    def anticipate(self, candidates):
        if self.isolation:
            self.isolation.anticipate(['button.pic2gtk { '+body(c)+' }' for c in candidates[:32]])

    def css_frame(self,css,w,h,*,cold=False):
        qualify(css);t=time.perf_counter();self.last_canonical=None
        try:
            canonical=None
            if self.exporter:
                with span("exporter"):canonical,error=self.exporter(css)
                if error:raise Rejected(error)
                qualify(canonical)
            def draw(c,*,source=False):
                self.physical+=1
                with span('gtk_draw'):
                    rule='button.pic2gtk { '+body(c)+' }'
                    if source and self.isolation and not cold:
                        self.isolation.consume(rule)
                    try:
                        return self.isolation.draw(rule,w,h,cold=True) if cold and self.isolation else self.widgets.direct.render(rule,w,h)
                    except StartupError:
                        # Failure before dispatch. Preserve a completed source draw if canonical startup failed.
                        self.physical-=1
                        raise
            x=draw(css,source=True)
            if canonical is not None:
                y=draw(canonical)
                with span('native_check'):
                    if not exact_pair(x,y,h,w):
                        err=pair_rejection([(x,None),(y,None)],(h,w,4))
                        if err:raise Rejected(err)
                        if not np.array_equal(x,y):
                            if self.isolation:self.isolation.quarantine()
                            raise RuntimeError('Source/Canonical native frame drift')
            else:
                with span('native_check'):
                    if not valid_frame(x,(h,w,4)):raise Rejected('invalid source-only premul frame')
            self.last_canonical=canonical
            return x
        except Rejected:
            self.rejections+=1;raise
        finally:self.seconds+=time.perf_counter()-t
