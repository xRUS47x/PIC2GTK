# Architecture and data flow

PIC2GTK is a local inverse-graphics system for GTK 3.24. The source is shared
between a browser front end, a Python application and an independent Rust CSS
parser/exporter. The reconstruction engine does not require web services.

## Components

| Component | Responsibility |
| --- | --- |
| `pic2gtk/web` | Input, controls, transparency tools, live job display and artifact downloads |
| `pic2gtk/server` | HTTP API, worker processes, scheduling and local performance profiling |
| `pic2gtk/storage` | SQLite-backed jobs, memory, transactional checkpoints, validation and diagnostics |
| `pic2gtk/reconstruction` | Evidence extraction, geometry, overlay objectives, structural proposal generation and search |
| `pic2gtk/optimization` | Parameter fitting, search budgets, portfolio management and adaptive optimization |
| `pic2gtk/rendering` | Analytical forward model, GTK/Cairo native bridge and numeric helpers |
| `pic2gtk/export` | CSS tokenization, supported model export, presentation and Rust canonicalization |
| `pic2gtk/core` | Model grammar, shared types, timing and integrity |
| `pic2gtk/validation` | Synthetic QA helpers, local replay and benchmark tools |

## Execution

1. Input PNG and optional seed CSS are checked at the job boundary. A user
   selector is stored separately from the native test widget selector.
2. Image evidence and candidate CSS models are prepared. Analytical estimates
   narrow the search and help choose structures and continuous parameters.
3. Native GTK rendering measures qualified candidates. In canonical-pair mode an
   independent Rust parser/exporter canonicalizes the CSS and both forms are
   validated through native rendering.
4. Measured candidates, incumbents and consumed physical render budgets are
   recorded. Persistent worker processes operate independent or cooperative
   chains according to the active configuration.
5. The final CSS and preview are replay-checked. Additional scale previews and
   conservative compact or border-as-shadow variants have separate validation
   requirements.

Analytical predictions or simulated tests cannot replace native measurements.
The production CSS grammar deliberately restricts model complexity.

## Storage

Runtime paths, build products and scratch data are under `data/`. Current
source identity is derived from `SHA256SUMS.txt`; a change of source inventory
may invalidate existing local profiles and checkpoints. Independent Rust
validation and source-only mode use separate local data roots. Source-only mode
is explicit and is not a fallback for a failed production build.

See `pic2gtk/storage/store.py`, `state.py` and `audit.py` for the persistent
schema, checkpoint invariants and integrity checks.


## Complexity-aware reconstruction

A linear gradient may contain one interior pair of identical positions with
independent RGBA stops. Distinct positions retain the eight-percentage-point
minimum distance and the existing five-stop cap. A paired spatial position is
treated as a single optimization coordinate. The generic axis hypotheses use
central-strip premultiplied channel medians and cross-strip coherence, not
asset names or a fixed target style.

The absolute native minimum-L1 record continues to drive checkpoint, resume,
memory and budget accounting. The beam reserves the simplest measured
near-best member within 0.25 MAE; topology distinguishes hard from smooth
stops. Final exact presentation ablation tests lower layers, flat background,
individual shadows and redundant stops against the winner at three GTK sizes.
A separate recommendation considers eligible measured beam/archive members,
hard-stop replacements and bounded ablations of the current model, up to 24
direct trials. It must reduce optical complexity, satisfy the target MAE
allowance of 0.25, and stay within 0.50 MAE of the winner at both additional
sizes. These size comparisons are against the winner, not external references.
The chosen candidate receives independent source/canonical validation
and compact/full parity at all checked sizes. If no candidate qualifies,
the accuracy winner remains the presentation. This is a bounded local
selection, not a proof of globally minimal CSS. Approximate recommendations
are not enabled for background-dependent overlay jobs. Direct presentation
draws and paired recommendation replay counts remain distinct from search
render budgets and incumbent replay counts.
