"""Persistent canonical CSS export, with an explicit old-binary path for resume.

Cache is bounded, in-memory and scoped to one exporter instance (one job).
Native frame validation remains mandatory even on an export cache hit.
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import struct
import subprocess
import time
from pic2gtk.export.process_io import PipeProcess

MAX_INPUT = 150_000
MAX_OUTPUT = 262_144
TIMEOUT = 30.0


class Export:
    def __init__(self, cli: Path, adapter=None, *, legacy: bool = False,
                 cache_entries: int = 256, cache_bytes: int = 2 * 1024 * 1024) -> None:
        self.cli = cli
        self.adapter = adapter
        self.legacy = legacy
        self.cache_entries = cache_entries
        self.cache_bytes = cache_bytes
        self.cache = OrderedDict()
        self.bytes = 0
        self.pipe = None
        self.failed = False
        self.seconds = 0.0
        self.requests = self.hits = self.calls = self.starts = 0
        if cache_entries < 0 or cache_bytes < 0:
            raise ValueError('negative export cache bound')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self) -> None:
        if self.pipe is not None:
            self.pipe.close()
            self.pipe = None
        self.cache.clear()
        self.bytes = 0

    def info(self) -> dict:
        return dict(mode='adapter' if self.adapter is not None else 'legacy_cli' if self.legacy else 'persistent',
                    requests=self.requests, cache_hits=self.hits, export_calls=self.calls,
                    process_starts=self.starts, cache_entries=len(self.cache), cache_bytes=self.bytes)

    def _invoke(self, css: str, raw: bytes) -> tuple[str | None, str | None]:
        self.calls += 1
        if self.adapter is not None:
            return self.adapter(css)
        if self.legacy:
            self.starts += 1
            q = subprocess.run([str(self.cli), 'export', '-', '10'], input=raw,
                               capture_output=True, timeout=TIMEOUT)
            return (q.stdout.decode('utf-8'), None) if q.returncode == 0 else (None, 'export: ' + q.stderr.decode(errors='replace')[:1000])
        try:
            if self.pipe is None:
                self.pipe = PipeProcess([str(self.cli), 'serve-export'])
                self.starts += 1
                if self.pipe.read(5, time.monotonic() + TIMEOUT) != b'P2GX1':
                    raise RuntimeError('invalid Rust export handshake')
            deadline = time.monotonic() + TIMEOUT
            self.pipe.write(struct.pack('<I', len(raw)) + raw, deadline)
            status, n = struct.unpack('<BI', self.pipe.read(5, deadline))
            if status not in (0, 1) or not 1 <= n <= MAX_OUTPUT:
                raise RuntimeError('invalid Rust export response')
            payload = self.pipe.read(n, deadline).decode('utf-8', 'strict')
            return (payload, None) if status == 0 else (None, 'export: ' + payload[:1000])
        except BaseException:
            self.failed = True
            self.close()
            raise

    def prefetch(self, candidates):
        """Pipeline canonical exports only. GTK frames are still measured in
        original proposal order and counted individually. No error is cached."""
        if self.failed:raise RuntimeError('export stream failed')
        if self.adapter is not None or self.legacy or self.cache_entries<8:return
        raw=list(dict.fromkeys(css.encode('utf-8') for css in candidates))
        if len(raw)>8 or any(not 1<=len(r)<=MAX_INPUT for r in raw):raise ValueError('export batch bounds')
        raw=[r for r in raw if r not in self.cache]
        if not raw:return
        tick=time.monotonic()
        try:
            if self.pipe is None:
                self.pipe=PipeProcess([str(self.cli),'serve-export']);self.starts+=1
                if self.pipe.read(5,time.monotonic()+TIMEOUT)!=b'P2GX1':raise RuntimeError('invalid Rust export handshake')
            self.requests+=len(raw);self.calls+=len(raw)
            for request,(status,payload) in zip(raw,self.pipe.exchange_frames(raw,time.monotonic()+TIMEOUT,MAX_OUTPUT)):
                value=payload.decode('utf-8','strict')
                if status==0:self._cache(request,(value,None))
        except BaseException:
            self.failed=True;self.close();raise
        finally:self.seconds+=time.monotonic()-tick

    def _cache(self,raw,result):
        size=len(raw)+len(result[0].encode('utf-8'))
        if self.cache_entries and size<=self.cache_bytes:
            if raw in self.cache:self.bytes-=self.cache.pop(raw)[1]
            self.cache[raw]=(result,size);self.bytes+=size
            while len(self.cache)>self.cache_entries or self.bytes>self.cache_bytes:
                _,(_,old_size)=self.cache.popitem(last=False);self.bytes-=old_size

    def __call__(self, css: str) -> tuple[str | None, str | None]:
        if self.failed:
            raise RuntimeError('export stream failed; resume from committed phase')
        raw = css.encode('utf-8')
        if not 1 <= len(raw) <= MAX_INPUT:
            raise ValueError('export request size')
        self.requests += 1
        if raw in self.cache:
            self.hits += 1
            value, _ = self.cache[raw]
            self.cache.move_to_end(raw)
            return value
        tick = time.monotonic()
        try:
            result = self._invoke(css, raw)
        finally:
            self.seconds += time.monotonic() - tick
        # Do not cache failures or adapter responses. No hidden native retries.
        if result[1] is None and self.adapter is None:
            self._cache(raw,result)
        return result
