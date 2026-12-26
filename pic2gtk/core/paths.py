"""Single project-root contract for portable sources and data."""
from pathlib import Path
from pic2gtk.core.integrity import require
ROOT = Path(__file__).resolve().parents[2]

def safe_output(path):
    root=ROOT/'data/runtime';require(root==root.resolve(),'unsafe runtime directory');root.mkdir(parents=True,exist_ok=True)
    p=Path(path).absolute();require(p==p.resolve() and p.is_relative_to(root) and p!=root,'output must be inside data/runtime/ (no symlinks)')
    p.mkdir(parents=True,exist_ok=True);return p
