"""Canonical serialization, SHA-256 integrity and strict finite JSON loading."""
from pic2gtk.core.timing import stage

import hashlib, json
from pathlib import Path

def require(ok: bool, msg: str) -> None:
    if not ok:
        raise ValueError(msg)

def canonical_json(obj: object) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()

@stage("fingerprints")
def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def digest(path: Path | str) -> str:
    return sha(Path(path).read_bytes())

def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'), parse_constant=lambda x: (_ for _ in ()).throw(ValueError('nonfinite JSON')))

def encode(x: object) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
