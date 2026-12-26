"""Strict native pair admission. An identical one-LSB premul violation is
an observed renderer rejection, never a repaired or accepted candidate."""
import numpy as np
from pic2gtk.core.integrity import require

PREMUL_REJECTION = 'Native premul rounding violation (identical pair, 1 LSB)'


def valid_frame(frame, shape):
    require(isinstance(frame, np.ndarray) and frame.shape == shape and frame.dtype == np.uint8,
            'invalid native pixels: shape or dtype')
    return bool(np.all(frame[:, :, :3] <= frame[:, :, 3:4]))


def pair_rejection(rows, shape):
    require(len(rows) == 2, 'invalid native pair length')
    invalid = [not valid_frame(x, shape) for x, error in rows if error is None]
    if not any(invalid):
        return None
    (a, ea), (b, eb) = rows
    require(ea is None and eb is None and np.array_equal(a, b),
            'invalid native pixels: inconsistent invalid pair')
    excess = a[:, :, :3].astype(np.int16) - a[:, :, 3:4].astype(np.int16)
    require(int(excess.max()) == 1, 'invalid native pixels: excess above one LSB')
    return PREMUL_REJECTION
