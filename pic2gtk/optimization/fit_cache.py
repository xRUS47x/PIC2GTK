"""Small thread-local memo for repeated escape fits. No acceptance or GTK caching."""
from collections import OrderedDict
from copy import deepcopy
from threading import local
from hashlib import sha256
import pickle
from pic2gtk.core.timing import span
from pic2gtk.optimization.optimize import fit_block
from pic2gtk.reconstruction.overlay import target_identity

_local = local()
LIMIT = 128


def fit_cached(model, block, target, anchor, radius, max_nfev):
    cache = getattr(_local, 'entries', None)
    if cache is None:
        cache = _local.entries = OrderedDict()
    with span('fit_lookup'):
        # Internal serialization only. Never deserialize outside data or round CSS.
        key = (target.shape, target.dtype.str, target_identity(target),
               anchor.shape, anchor.dtype.str, sha256(anchor.tobytes()).digest(),
               pickle.dumps((model, block, radius, max_nfev), protocol=5))
    if key in cache:
        with span('fit_reuse'):
            cache.move_to_end(key)
            # Preserve the logical evaluation count used by the search policy.
            return deepcopy(cache[key])
    value = fit_block(model, block, target, anchor, radius, max_nfev=max_nfev)
    if len(cache) >= LIMIT:
        cache.popitem(last=False)
    cache[key] = deepcopy(value)
    return value
