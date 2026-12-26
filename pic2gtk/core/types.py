"""Typed mutable wire records, preserving the RC2.2 JSON representation.

The optimizer edits copies in place. TypedDict deliberately avoids serializing
an additional class hierarchy or changing candidate hashes. Model validation
at the trust boundary remains authoritative.
"""
from typing import Literal, NotRequired, TypedDict, TypeAlias
from numpy.typing import NDArray
import numpy as np

RGBA: TypeAlias = list[int]
Scalar: TypeAlias = int | float
Stop: TypeAlias = list[Scalar | RGBA]
Frame: TypeAlias = NDArray[np.uint8]
Role: TypeAlias = Literal['best', 'exact', 'coverage', 'common', 'scale']
Rank: TypeAlias = tuple[int | float, ...]

class GradientLayer(TypedDict):
    type: Literal['linear', 'radial']
    geometry: list[Scalar]
    stops: list[Stop]

class Border(TypedDict):
    width: Scalar
    color: RGBA

class Shadow(TypedDict):
    geometry: list[Scalar]
    color: RGBA
    inset: bool

class OpticalModel(TypedDict):
    bg: RGBA
    radius: list[Scalar]
    layers: list[GradientLayer]
    shadows: list[Shadow]
    border: Border

class Request(TypedDict):
    budget: int
    memory: bool
    margins: list[int] | None
    trim: bool
    seed_css: NotRequired[str]
    storage: NotRequired[Literal['compact', 'audit']]
    optimizer: NotRequired[Literal['baseline','adaptive-v1','adaptive-v2','adaptive-poll-v2','adaptive-v3','adaptive-v4','adaptive-v5','adaptive-v6']]
    seed_offset: NotRequired[int]
    workers: NotRequired[Literal['auto', 'serial', 'pair']]

class CandidateMetrics(TypedDict):
    l1: int
    mae: float
    exact: int
    alpha_l1: int
    alpha_under: int
    alpha_over: int
    missing: int
    missing_mass: int
    exterior: int
    exterior_mass: int
    coverage: dict
    css_sha256: str
    layers: int
    frame_sha256: str

class Candidate(TypedDict):
    model: OpticalModel
    css: str
    stats: dict[str, CandidateMetrics]
    frames: dict[str, Frame]

class MemoryMatch(TypedDict):
    model: OpticalModel
    exact: bool
    distance: float
    target: str
    role: str

Archive: TypeAlias = dict[str, Candidate]
Beam: TypeAlias = dict[tuple[str | int, ...], Candidate]
