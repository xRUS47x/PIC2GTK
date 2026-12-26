"""Durable atomic JSON publication and regular-file inventory."""
import os, tempfile, hashlib
from pathlib import Path
from pic2gtk.core.integrity import require
from pic2gtk.core.integrity import canonical_json

def atomic(path, obj, *, new=False):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + p.name + '.', dir=p.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(canonical_json(obj))
            f.flush()
            os.fsync(f.fileno())
        if new:
            os.link(tmp, p)
            os.unlink(tmp)
        else:
            os.replace(tmp, p)
        d = os.open(p.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def inventory(folder):
    """Hash every regular file, including diagnostic logs/diffs not ranked by F6.1."""
    out = {}
    folder = Path(folder)
    for p in sorted(folder.rglob('*')):
        require(not p.is_symlink() and p.resolve().is_relative_to(folder.resolve()), 'unsafe artifact path')
        if p.is_dir():
            continue
        require(p.is_file(), 'nonregular artifact')
        h = hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda: f.read(1024 * 1024), b''):
                h.update(block)
        out[p.relative_to(folder).as_posix()] = h.hexdigest()
    require(out, 'empty job inventory')
    return out
