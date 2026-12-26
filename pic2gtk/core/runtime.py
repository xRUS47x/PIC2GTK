"""Runtime identity shared by production, diagnostics and QA."""
import platform
import numpy as np
import scipy
from pic2gtk.core.integrity import digest
from pic2gtk.core.paths import ROOT

def version():
    return dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__,manifest=digest(ROOT/'SHA256SUMS.txt'),machine=platform.machine())
