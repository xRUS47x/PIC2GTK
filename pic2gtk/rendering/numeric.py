"""Optional local float64 loops for the analytical model only."""
import ctypes as ct
from functools import lru_cache
import os
import fcntl
import hashlib
import platform
from pathlib import Path
import subprocess
import tempfile
import numpy as np
from pic2gtk.core.paths import ROOT, safe_output


@lru_cache(maxsize=1)
def library():
    if os.environ.get('PIC2GTK_NUMPY_ONLY') == '1':
        return None
    try:
        root = safe_output(ROOT/'data/runtime/build')
        source = Path(__file__).with_suffix('.c')
        flags = ['-std=c11','-O3','-fPIC','-shared','-fno-fast-math','-ffp-contract=off']
        key = hashlib.sha256(source.read_bytes()+repr((flags,platform.machine())).encode()).hexdigest()
        so = root/('numeric-'+key+'.so')
        lock = root/'numeric.lock'
        if lock.is_symlink():
            return None
        with lock.open('a+b') as handle:
            fcntl.flock(handle,fcntl.LOCK_EX)
            if so.is_symlink():
                return None
            if not so.is_file():
                with tempfile.TemporaryDirectory(dir=root) as folder:
                    temp = Path(folder)/'numeric.so'
                    subprocess.run(['cc',*flags,str(source),'-lm','-o',str(temp)],
                                   env=dict(os.environ,TMPDIR=folder),
                                   check=True,timeout=20,capture_output=True)
                    os.replace(temp,so)
            lib = ct.CDLL(str(so))
        ptr = ct.c_void_p
        lib.project_overlay.argtypes = [ct.c_size_t]*4+[ptr]*6
        lib.project_overlay.restype = ct.c_int
        lib.overlay_column.argtypes = [ct.c_size_t]*5+[ct.c_double]+[ptr]*5
        lib.overlay_column.restype = ct.c_int
        lib.exact_pair.argtypes = [ct.c_size_t,ptr,ptr]
        lib.exact_pair.restype = ct.c_int
        lib.rgba_copy.argtypes = [ct.c_size_t,ptr,ptr]
        lib.rgba_copy.restype = None
        lib.color_derivative.argtypes = [ct.c_size_t]*2+[ptr]*4+[ct.c_int]
        lib.color_derivative.restype = None
        lib.composite.argtypes = [ct.c_size_t,ptr,ptr,ptr,ct.c_int]
        lib.stack.argtypes = [ct.c_size_t,ptr,ptr]
        lib.rounded.argtypes = [ct.c_int]*3+[ct.c_double]*6+[ptr]
        lib.composite.restype = lib.stack.restype = lib.rounded.restype = None
        return lib
    except (OSError,subprocess.SubprocessError,AttributeError):
        return None


def raster(a):
    return a.dtype == np.float64 and a.flags.c_contiguous and a.flags.aligned


def composite(c,m,out):
    if (out.size<512 or c.shape!=out.shape or out.shape[-1]!=4 or m.size*4!=out.size
            or not out.flags.writeable or not raster(out) or not raster(m)):
        return False
    solid=c.ndim==3 and c.strides[:2]==(0,0) and raster(c[0,0])
    if not solid and not raster(c):
        return False
    lib=library()
    if lib is None:
        return False
    lib.composite(m.size,c.ctypes.data,m.ctypes.data,out.ctypes.data,solid)
    return True


def stack(top,out):
    if (out.size>=512 and top.shape==out.shape and out.shape[-1]==4
            and out.flags.writeable and raster(top) and raster(out)):
        lib=library()
        if lib is not None:
            lib.stack(out.size//4,top.ctypes.data,out.ctypes.data)
            return True
    return False


def project(obj, data, derivative):
    if data.size < 512 or not raster(data):
        return None
    mask, bg = obj.mask, obj.valid_bg
    n, a = len(bg), len(obj.anchor_alpha)
    cols = data.shape[-1] if derivative else 1
    shape = mask.shape + ((4,cols) if derivative else (4,))
    if (mask.dtype != np.uint8 or not mask.flags.c_contiguous or data.shape != shape
            or cols < 1 or bg.shape != (n,3) or not raster(bg)):
        return None
    lib = library()
    if lib is None:
        return None
    obs = alpha = None
    if not derivative:
        if (obj.valid_observed.shape != (n,3) or obj.anchor_alpha.shape != (a,)
                or not raster(obj.valid_observed) or not raster(obj.anchor_alpha)):
            return None
        obs, alpha = obj.valid_observed.ctypes.data, obj.anchor_alpha.ctypes.data
    out = np.empty((3*n+a,cols) if derivative else (3*n+a,))
    if lib.project_overlay(mask.size,cols,n,a,mask.ctypes.data,data.ctypes.data,
                           bg.ctypes.data,obs,alpha,out.ctypes.data):
        return out
    return None


def color_jac(q, c, below, jac):
    if c.ndim!=3 or c.shape[-1]!=4 or c.size<512 or below.shape!=c.shape or q.ndim!=3:
        return False
    h,w,_=c.shape
    n=q.shape[0]
    solid=c.strides[:2]==(0,0) and raster(c[0,0])
    if (q.shape!=(n,h,w) or jac.shape!=(h,w,4,n,4) or not jac.flags.writeable
            or not (solid or raster(c)) or not all(map(raster,(below,q,jac)))):
        return False
    lib=library()
    if lib is None:
        return False
    lib.color_derivative(h*w,n,q.ctypes.data,c.ctypes.data,below.ctypes.data,jac.ctypes.data,solid)
    return True


def column_writer(obj, columns):
    if obj is None or columns<1 or obj.mask.size<512:
        return None
    mask,bg=obj.mask,obj.valid_bg
    n,a=len(bg),len(obj.anchor_alpha)
    if (mask.dtype!=np.uint8 or not mask.flags.c_contiguous or mask.ndim!=2
            or bg.shape!=(n,3) or not raster(bg)):
        return None
    lib=library()
    if lib is None:
        return None
    out=np.empty((3*n+a,columns))
    shape=mask.shape+(4,)
    def write(i,right,left,step):
        if not (right.shape==left.shape==shape and raster(right) and raster(left)
                and 0<=i<columns and step>0):
            raise ValueError('invalid overlay difference inputs')
        if not lib.overlay_column(mask.size,columns,i,n,a,step,mask.ctypes.data,
                                  bg.ctypes.data,right.ctypes.data,left.ctypes.data,out.ctypes.data):
            raise ValueError('overlay mask count mismatch')
    return out,write


def exact_pair(a,b,h,w):
    if not all(type(v) is np.ndarray and v.dtype==np.uint8 and v.shape==(h,w,4)
               and v.flags.c_contiguous for v in (a,b)):
        return False
    lib=library()
    return bool(lib and lib.exact_pair(a.size//4,a.ctypes.data,b.ctypes.data))


def cairo_rgba(src):
    """Return an owned copy, including when source rows have padding."""
    if src.ndim!=3 or src.shape[2]!=4 or src.dtype!=np.uint8:
        raise ValueError('Cairo ARGB32 dimensions')
    lib=library() if src.size>=1024 and src.flags.c_contiguous else None
    if lib is not None:
        out=np.empty(src.shape,np.uint8)
        lib.rgba_copy(src.size//4,src.ctypes.data,out.ctypes.data)
        return out
    if not np.little_endian:
        return np.ascontiguousarray(src[...,[1,2,3,0]])
    out=np.empty(src.shape,np.uint8)
    out[...,:3]=src[...,2::-1]
    out[...,3]=src[...,3]
    return out
