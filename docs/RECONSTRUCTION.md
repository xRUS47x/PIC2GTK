# Reconstruction and optimization

The goal is to represent a small RGBA input with clean, editable GTK CSS, not
to encode the input pixels in a stylesheet.

## Representation and objective

The internal model is constrained to solid color, supported linear and radial
gradients, rounded geometry, borders and shadows. Production output is limited
to ten gradients, five stops per gradient (with minimum stop separation), and
three shadows. Raster fallbacks and per-pixel encodings are excluded.

The normal image objective measures premultiplied RGBA differences. Transparent
pixels therefore do not contribute invisible RGB values. Native GTK/Cairo
output is the measurement reference. Overlay reconstruction instead compares
observations composited on the estimated or supplied background while respecting
the mask of known and unknown observations.

## Search

- Feature extraction estimates support, geometry, color and spatial structure.
- Structural proposals change model components and their ordering, geometry and
  stops under the model grammar.
- Analytical rendering and local fitting help rank promising candidates.
- Native measurements determine accepted improvements. Physical work is
  accounted for independently of analytical proposals.
- The portfolio and scheduling system distribute work across competing models.
  Adaptive options include constrained fitting, residual-driven proposals,
  dynamic budget sharing and convergence-related controls.
- Local storage can reuse validated winners from previous jobs when enabled.
  No trained model or saved winner is preloaded.

A lower error at one size is not proof of correct internal geometry or
resolution-independent behavior. Additional scale validation is necessary.

## Transparency

The dedicated spatial transparency tool can analyze repeating backgrounds,
aligned uncovered references and multiple observations with known backgrounds.
Its results are analytical estimates; uncertainty and unsupported observations
must be considered when using the exported RGBA or CSS. Overlay-mode native
search has its own restrictions on memory reuse and adaptive fitting.

The mathematical implementation is in the source; the documentation makes no
claim of globally optimal reconstruction or general convergence.
