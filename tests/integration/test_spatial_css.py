"""Native GTK smoke test of analytical layer CSS on an independent synthetic scene."""
import json
import subprocess
import numpy as np
from pic2gtk.rendering.gtk_renderer import NativeGtkRenderer

def main():
    raw = subprocess.check_output(['node', 'tests/unit/test_spatial.js', '--native-fixture'], text=True)
    fixtures = [json.loads(line.removeprefix('NATIVE_FIXTURE ')) for line in raw.splitlines() if line.startswith('NATIVE_FIXTURE ')]
    assert len(fixtures) == 4
    renderer = NativeGtkRenderer()
    for data in fixtures:
        actual = renderer.render(data['css'], data['width'], data['height'])
        expected = np.asarray(data['target'], dtype=float).reshape(actual.shape)
        expected[..., :3] *= expected[..., 3:] / 255
        consistent = np.asarray(data['consistent']).reshape(actual.shape[:2])
        error = np.abs(actual - expected)
        mae = float(error[consistent].mean())
        assert consistent.sum() > expected.shape[0]*expected.shape[1]*.8
        assert mae <= 2, f'Synthetic measured regions: MAE {mae}'
        print(f"PASS RC5-FINAL.8 GTK {renderer.gtk_version} analytical shadow CSS ({data['name']}): consistent pixels {consistent.sum()}, premul MAE {mae:.4f}, all-pixel MAE {error.mean():.4f}")

if __name__ == '__main__':
    main()
