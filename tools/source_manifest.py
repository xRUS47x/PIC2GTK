"""Generate or verify the source-only SHA-256 inventory.

Runtime data is never read, hashed, copied, or changed.
"""
import argparse
import hashlib
from pathlib import Path
import tempfile
import os

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'SHA256SUMS.txt'
ROOT_FILES = {'.gitignore', 'README.md', 'CONTRIBUTING.md', 'LICENSE', 'LICENSE.md',
              'NOTICE', 'SECURITY.md', 'pyproject.toml', 'run.sh', 'start.sh'}
SOURCE_DIRS = ('pic2gtk', 'tests', 'docs', 'tools')
EXTENSIONS = {'.py', '.js', '.css', '.html', '.rs', '.c', '.h', '.toml', '.md', '.sh'}
GENERATED = {'__pycache__', 'target', '.pytest_cache', '.mypy_cache'}
def inventory(root=ROOT):
    root = Path(root)
    result = {}
    paths = [root / name for name in ROOT_FILES if (root / name).exists() or (root / name).is_symlink()]
    for folder in SOURCE_DIRS:
        base = root / folder
        if not base.is_dir() or base.is_symlink():
            raise ValueError(f'Missing or unsafe source directory: {folder}')
        for path in base.rglob('*'):
            rel = path.relative_to(root)
            if set(rel.parts) & GENERATED or path.name == 'Cargo.lock' or path.suffix in ('.pyc', '.pyo'):
                continue
            if path.is_symlink():
                raise ValueError(f'Symbolic link in source tree: {rel}')
            if path.is_dir():
                continue
            if path.suffix not in EXTENSIONS:
                raise ValueError(f'Unexpected non-source file: {rel}')
            paths.append(path)
    for path in sorted(paths):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or not path.is_file() or '\n' in name or '\r' in name or '\\' in name:
            raise ValueError(f'Unsafe source path: {name}')
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result

def manifest_bytes(root=ROOT):
    return ''.join(f'{digest}  {name}\n' for name, digest in sorted(inventory(root).items())).encode('utf-8')

def verify(root=ROOT):
    expected = manifest_bytes(root)
    path = Path(root) / MANIFEST
    if path.is_symlink() or path.read_bytes() != expected:
        raise ValueError('Source inventory mismatch. Review changes and run bash run.sh refresh-manifest.')
    return len(expected.splitlines())

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Accept reviewed source changes')
    args = parser.parse_args()
    if args.write:
        content = manifest_bytes()
        with tempfile.NamedTemporaryFile(dir=ROOT, prefix='.manifest-', delete=False) as handle:
            handle.write(content)
            temp = Path(handle.name)
        temp.chmod(0o644)
        os.replace(temp, ROOT / MANIFEST)
    print(f'PASS source inventory: {verify()} files')
if __name__ == '__main__':
    main()
