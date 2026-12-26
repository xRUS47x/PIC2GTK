"""Native source preview results, separate from persisted search evidence."""
import base64
from pic2gtk.rendering.css_preview import render_external
from pic2gtk.rendering.pixels import metrics, png_bytes, diff_png
from pic2gtk.reconstruction.overlay import objective


def compare(target, css, draw=None):
    h,w=target.shape[:2]
    frame=(draw or render_external)(css,w,h)
    obj=objective(target)
    result={'metrics':metrics(target,frame), 'mode':'native-source-preview',
            'width':w,'height':h,'overlay_metrics':None}
    if obj is None:
        images={'target':png_bytes(target),'render':png_bytes(frame),'diff':diff_png(target,frame)}
    else:
        result['overlay_metrics']=obj.report(frame)
        images={'target':png_bytes(obj.observed),'render':png_bytes(obj.composite(frame)),
                'diff':png_bytes(obj.diff_frame(frame)),
                'isolated':png_bytes(frame),'background':png_bytes(obj.background_frame()),
                'mask':png_bytes(obj.mask_frame())}
    result['images']={k:base64.b64encode(v).decode('ascii') for k,v in images.items()}
    return result
