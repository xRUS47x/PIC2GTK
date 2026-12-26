"""Actual native preview acceptance. Requires GTK 3.24 and a display."""
import numpy as np
from pic2gtk.rendering.css_preview import render_external
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.storage.store import png_decode
from pic2gtk.server.live_preview import compare
from tests.unit.test_live_css import sample_css

def main():
    source=sample_css()
    frame=render_external(source,25,23)
    target=png_decode(png_bytes(frame))
    result=compare(target,source)
    assert result['metrics']['mae']==0, result
    changed=source.replace('#abc','#f00')
    actual=compare(target,changed)
    assert actual['metrics']['mae']>0
    assert np.array_equal(frame,render_external(source,25,23))
    print('PASS native editable CSS preview, hard stops, source replay and changed MAE')

if __name__=='__main__':main()
