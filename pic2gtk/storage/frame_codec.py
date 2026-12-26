"""Bounded, integrity-checked serialization of native premultiplied RGBA frames."""
from pic2gtk.core.timing import stage

import base64, zlib
from functools import lru_cache
import numpy as np
from pic2gtk.core.integrity import sha, require
from pic2gtk.rendering.native_pixels import valid_frame

@lru_cache(maxsize=24)
def _payload(raw):
    return sha(raw),base64.b64encode(zlib.compress(raw,6)).decode('ascii')

@stage("serialize")
def pack_frame(frame):
    key,blob=_payload(frame.tobytes())
    return dict(shape=list(frame.shape),sha256=key,zlib_b64=blob)


@stage("serialize")
def unpack_frame(record):
    h,w,c=record['shape'];require(1<=h<=512 and 1<=w<=512 and c==4,'frame dimensions')
    obj=zlib.decompressobj();raw=obj.decompress(base64.b64decode(record['zlib_b64'],validate=True),h*w*4+1)
    require(len(raw)==h*w*4 and obj.eof and not obj.unused_data and not obj.unconsumed_tail and sha(raw)==record['sha256'],'frame integrity')
    frame=np.frombuffer(raw,np.uint8).reshape(h,w,4);require(valid_frame(frame,frame.shape),'premul frame invariant');return frame
