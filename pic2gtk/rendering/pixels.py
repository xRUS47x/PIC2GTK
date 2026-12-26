"""Premultiplied RGBA conversion, exact error metrics and visual differences."""
import io
import numpy as np
from PIL import Image

def png_bytes(prem):
    x = prem.astype(np.uint32)
    a = x[:, :, 3:4]
    rgb = np.minimum(255, (x[:, :, :3] * 255 + a // 2) // np.maximum(a, 1))
    rgb = np.where(a > 0, rgb, 0)
    image = Image.fromarray(np.concatenate([rgb, a], axis=2).astype(np.uint8), 'RGBA')
    out = io.BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()

def premultiply(image):
    x = np.asarray(image, dtype=np.uint16)
    a = x[:, :, 3:4]
    return np.concatenate([(x[:, :, :3] * a + 127) // 255, a], axis=2).astype(np.uint8)

def metrics(target, pixels):
    a = np.abs(target.astype(np.int16) - pixels.astype(np.int16))
    visible = target[:, :, 3] > 0
    outside = ~visible
    maximum = a.max(axis=2)
    total = int(a.sum())
    ext = int(a[outside].sum())
    return dict(mae=total / a.size, absolute_error=total, rmse=float(np.sqrt(np.mean(a.astype(np.float64) ** 2))), visible_exact_pixels=int(((maximum == 0) & visible).sum()), visible_total_pixels=int(visible.sum()), exterior_paint_pixels=int((outside & (pixels[:, :, 3] > 0)).sum()), exterior_abs_error=ext, exterior_error_share=ext / total if total else 0, visible_mae=float(a[visible].mean()), visible_within_one_pixels=int(((maximum <= 1) & visible).sum()), max_channel_error=int(maximum.max()))

def diff_png(target, pixels):
    red = np.minimum(255, np.abs(target.astype(np.int16) - pixels.astype(np.int16)).max(axis=2) * 5).astype(np.uint8)
    z = np.zeros_like(red)
    out = io.BytesIO()
    Image.fromarray(np.stack([red, z, z, np.full_like(red, 255)], axis=2), 'RGBA').save(out, format='PNG')
    return out.getvalue()
