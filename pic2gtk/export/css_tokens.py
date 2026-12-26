"""CSS token boundaries and top-level lists."""

import re
from functools import lru_cache

_TOKENS = re.compile(r"[(),]")

def layers(text):
    """Split comma-separated top-level CSS images; reject broken nesting."""
    depth = 0
    start = 0
    out = []
    for match in _TOKENS.finditer(text):
        i, c = match.start(), match[0]
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
        elif c == ',' and depth == 0:
            out.append((start, i))
            start = i + 1
        if depth < 0:
            raise ValueError('unbalanced image list')
    if depth:
        raise ValueError('unbalanced image list')
    return out + [(start, len(text))]

NUM = r'-?(?:\d+(?:\.\d*)?|\.\d+)'

@lru_cache(maxsize=2048)
def _split(text: str) -> tuple[str, ...]:
    return tuple(text[a:b].strip() for a,b in layers(text))


def split(text: str) -> list[str]:
    return list(_split(text)) if len(text)<=8192 else [text[a:b].strip() for a,b in layers(text)]
