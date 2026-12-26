"""Deadline-bounded binary pipes; no silent retry or process fallback."""
from __future__ import annotations

import os
import select
import subprocess
import struct
import time
from typing import Sequence


class PipeProcess:
    def __init__(self, argv: Sequence[str], *, cwd=None, env=None) -> None:
        self.process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, bufsize=0)
        try:
            self.infd = self.process.stdin.fileno()
            self.outfd = self.process.stdout.fileno()
            os.set_blocking(self.infd, False)
            os.set_blocking(self.outfd, False)
        except BaseException:
            self.close()
            raise

    def read(self, n: int, deadline: float) -> bytes:
        result = bytearray()
        while len(result) < n:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.outfd], [], [], left)[0]:
                raise TimeoutError('native pipe read timeout')
            try:
                part = os.read(self.outfd, n - len(result))
            except BlockingIOError:
                continue
            if not part:
                raise RuntimeError('native process closed output')
            result.extend(part)
        return bytes(result)

    def write(self, data: bytes, deadline: float) -> None:
        msg = memoryview(data)
        while msg:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([], [self.infd], [], left)[1]:
                raise TimeoutError('native pipe write timeout')
            try:
                n = os.write(self.infd, msg)
            except BlockingIOError:
                continue
            if n <= 0:
                raise RuntimeError('native process closed input')
            msg = msg[n:]

    def exchange_frames(self, raw_requests, deadline, max_output):
        """Bounded duplex pipeline using the existing sequential P2GX1 frames.
        Drain stdout while sending stdin to prevent pipe-buffer deadlock.
        """
        if not 1<=len(raw_requests)<=8:
            raise ValueError('batch size')
        data=memoryview(b''.join(struct.pack('<I',len(raw))+raw for raw in raw_requests))
        pending=bytearray();out=[]
        while data or len(out)<len(raw_requests):
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError('native batch timeout')
            r,w,_=select.select([self.outfd],[self.infd] if data else [],[],left)
            if not r and not w:raise TimeoutError('native batch timeout')
            if w:
                try:n=os.write(self.infd,data)
                except BlockingIOError:n=None
                if n==0:raise RuntimeError('native process closed input')
                if n:data=data[n:]
            if r:
                try:chunk=os.read(self.outfd,65536)
                except BlockingIOError:chunk=None
                if chunk==b'':raise RuntimeError('native process closed output')
                if chunk:pending.extend(chunk)
                while len(pending)>=5:
                    status,n=struct.unpack_from('<BI',pending)
                    if status not in (0,1) or not 1<=n<=max_output:raise RuntimeError('invalid native batch response')
                    if len(pending)<5+n:break
                    out.append((status,bytes(pending[5:5+n])))
                    del pending[:5+n]
                    if len(out)>len(raw_requests):raise RuntimeError('extra native batch response')
        if pending:raise RuntimeError('trailing native batch bytes')
        return out

    def close(self) -> None:
        p = self.process
        if p.stdin and not p.stdin.closed:
            p.stdin.close()
        try:
            p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        finally:
            if p.stdout and not p.stdout.closed:
                p.stdout.close()
