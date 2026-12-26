# PIC2GTK

PIC2GTK is an experimental, local tool for reconstructing PNG graphics as modular,
scalable GTK 3.24 CSS. It combines analytical image analysis and optimization
with native GTK/Cairo rendering and an independent Rust CSS exporter. It does
not embed raster images in generated production CSS and does not require an
external AI or network service for reconstruction.

## Project status

Experimental release candidate. This project is provided as a technical
foundation for further development. It is not a stable release and no regular
maintenance or support is promised.

This source distribution contains no bundled image datasets, learned memory,
job databases, machine profiles or historical development records. Local data
starts empty.

## AI-Assisted Development

PIC2GTK was developed entirely through AI-assisted coding
(commonly referred to as "vibe coding"), under human direction.

The project concept, functional requirements, architectural decisions,
testing, evaluation and iterative improvements were guided by the
project maintainer.

Although the application has undergone extensive testing and validation,
the code may contain errors, limitations or unrecognized issues.
Independent review, further development and improvements are encouraged.

The use of AI during development does not imply the use of AI during
reconstruction. PIC2GTK operates locally using mathematical optimization
and native GTK/Cairo rendering, without requiring external AI services.

## Getting started

Extract the archive into a **new project directory**. Do not overwrite an
existing installation or its data. The runtime identity includes the source manifest, so active checkpoints made
with another source inventory are not directly resumable here. Keep the
original installation for those jobs; use the original PNG and seed CSS to
start a new reconstruction.

Requirements on GNU/Linux:

- Python 3.11+, NumPy 1.26+, SciPy 1.11+, Pillow
- GTK 3.24 and Cairo, with an X11 display or `xvfb-run` (validated target: GTK 3.24.41 / Cairo 1.18.0)
- Rust/Cargo (offline build) and a C compiler (`cc`)
- Node.js for the optional simulated browser tests

Run the source integrity and unit checks before starting:

```bash
bash run.sh source-check
bash run.sh check
bash run.sh build
bash run.sh native-check
bash run.sh complexity-check
bash start.sh --workers auto
```

Open <http://localhost:8787/> in the browser. The first automatic worker
selection may run a local strategy benchmark. The native canonical-pair
validation path is the production path. Commands ending in `-screen` use the
explicit source-only test mode rather than independent Rust canonical validation.

## Reconstruction

- Select, drop or paste a PNG (Ctrl+V). The input must be a single-frame,
  non-fully-transparent PNG, 2–512 px per axis, up to 65,536 pixels and 4 MiB.
  Supported non-PNG clipboard images are converted locally without resizing.
- Select an automatic, fast, balanced, maximum-quality or custom search profile.
  Custom mode exposes the render budget, search chains, seed and experimental
  optimization options.
- Optionally enter a CSS rule or a selector name in **Optional seed CSS**.
  The output selector is taken from that input (default: CSS-Node) and is
  independent of native rendering. Only supported declarations are imported
  into the internal model.
- Compare the original with the best measured native GTK render and the
  amplified error image. Monitor the render budget, cumulative search time,
  throughput, estimated remaining time and pixel metrics. Exact pixels are
  shown as a count and a two-decimal percentage of the eligible pixels.
- Pause, resume or extend a job at committed search boundaries. Save a
  diagnostic archive when needed.
- Download full or compact CSS and the native PNG. Compact CSS is available only
  after native pixel-equivalence checks at the original and two additional
  sizes; it assumes a visually neutral target node. An existing theme may
  require full CSS including resets. A border can optionally be exported as a
  separately measured inset-shadow variant after completion.
- Choose **Compact reconstruction (recommended)** or **Maximum accuracy**.
  The latter retains the minimum native L1 winner. A simpler candidate may be
  recommended after the search only if its target MAE increases by at most
  0.25 byte-channel units and its native drift from that chain's winner at
  each additional size is at most 0.50 MAE. Full/compact CSS and the
  source/canonical pair must agree exactly at the checked sizes.
  The alternate has its own measured PNG, difference image and metrics.
  When no simpler candidate qualifies, show the accuracy winner with
  exact compaction where possible. Overlay reconstruction keeps the
  original objective and exact compaction only.

The production model supports up to 10 gradients, 5 stops per gradient with
at least 8 percentage points between distinct positions (one interior
coincident pair per linear gradient is allowed for a genuine hard stop),
up to 3 shadows, rounded geometry and supported solid
borders. No raster resources, repeating gradients or per-pixel CSS encoding
are used as a fallback. Pixel similarity at one size is not a guarantee of
identical appearance at every size or in every GTK theme.

## Live CSS preview and preferences

Enter a CSS rule in **Optional seed CSS** or edit the result in **GTK-CSS**.
With a PNG selected (or an existing job selected), the separate **Live CSS
Comparison** panel renders the actual declarations at the reference size using
a disposable native GTK process. It displays MAE, exact-pixel count, original,
edited render and difference image. It uses the neutral widget baseline, not
the current desktop theme. The preview does not use Rust canonicalization,
change saved winners, create a job, or consume search budget.

Hex colors, direction keywords such as `to bottom`, and repeated stop
positions are accepted on seed import. The seed and live preview CSS size limit
is 8,192 bytes. Seed normalization accepts up to 64 stops per gradient and
16 shadows before approximating the
production model. The source text is kept with the job;
**Edit original seed** brings it back into the editor. If a complex seed has
more than five stops, the search starts from a measured compact approximation
that preserves the strongest eligible coincident color jump. The paired
position is optimized jointly while both colors remain independent.
An explicit user seed is the starting model, not an optional cold-start hint;
if it fails native validation, the job reports an error instead of silently
replacing it with an unrelated initial model. The original native preview and
the canonical search winner remain separate: a compact result is not necessarily
more accurate than the unbounded seed. Choose **Use edited CSS as seed** to copy
the working CSS to the seed input for a new search.

The persistent search path has no ten-million render cap. Custom render
budgets can reach 9,007,199,254,740,990, the largest even integer in the
JavaScript safe-integer range; canonical-pair mode requires an even physical
render budget. Actual runtimes and SQLite growth remain practical limitations. Search may terminate early at an exact result or a
portfolio stopping condition. There is no promise of enumerating all possible
CSS models.

Search profile, custom budget, chains, flags, seed CSS, theme and
selected display preferences are saved in local settings and backed up in
the browser at the same origin. On updates, preserve the relevant
`settings.json` in the same project-local data location (or copy it into the
new installation's corresponding memory directory). Do not copy old
source-bound checkpoints into a changed runtime. Previously unsaved form
choices cannot be recovered.

## Transparency analysis

The **Transparency Analysis** page provides automatic spatial inverse alpha
compositing from screenshots. It supports repeating backgrounds, aligned
uncovered references and aligned multi-image captures with known backgrounds.
Its separate manual measurement page fits constant RGBA colors to selected
background/overlay pairs.

The main reconstruction page also offers experimental overlay extraction and
native background matching. For non-repeating or ambiguous backgrounds,
provide an uncovered reference of the same region. Overlay mode disables
learning memory and the additional adaptive mathematical search.

Analytical CSS, RGBA PNG, masks and JSON reports are available where applicable.
Analytical estimates are **not native GTK validation**. Unknown pixels and
model deviations are reported rather than silently treated as known.

## Project structure

| Directory | Purpose |
| --- | --- |
| `pic2gtk/core/` | Shared types, models, integrity, runtime identity |
| `pic2gtk/rendering/` | Native GTK/Cairo and analytical rendering |
| `pic2gtk/reconstruction/` | Structural search and inverse reconstruction |
| `pic2gtk/optimization/` | Mathematical optimization and budget scheduling |
| `pic2gtk/export/` | CSS export and independent Rust validation |
| `pic2gtk/storage/` | SQLite storage, checkpoints, diagnostics and local persistence |
| `pic2gtk/server/` | Local HTTP server and worker management |
| `pic2gtk/web/` | Browser interface and local transparency analysis |
| `pic2gtk/validation/` | Synthetic validation and optional local benchmarks |
| `tests/` | Unit and integration tests with generated inputs |
| `docs/` | Technical documentation |
| `data/` | Local runtime data; created at runtime, not included in source control |

Persistent data, build products, caches and temporary application data remain
inside the project directory. The regular database is
`data/memory/memory.sqlite3`; source-only mode uses `data/memory-screen/`.
Study outputs are stored under `data/runtime/`.

## Documentation

- [Architecture and data flow](docs/ARCHITECTURE.md)
- [Reconstruction and optimization](docs/RECONSTRUCTION.md)
- [Validation and development](docs/VALIDATION.md)
- [Local data and privacy](docs/PRIVACY.md)

## Local checks

```bash
bash run.sh check
bash run.sh browser-check
bash run.sh build
bash run.sh native-check
bash run.sh complexity-check
```

The Python and JavaScript tests use generated input and simulated rendering where
applicable. Native checks require GTK, Cairo and a display. They are separate
from unit tests and are not a general visual-quality or scalability guarantee.

This is a fresh source baseline. Do not copy previous-version databases or
checkpoints into it. Runtime identities depend on the source inventory.
Existing jobs should remain with the installation that created them.

The application is intended to run locally. See [local data and privacy](docs/PRIVACY.md)
before sharing diagnostics or publishing a repository.

## License

PIC2GTK's own source code and documentation are licensed under the
[MIT License](LICENSE) (SPDX: `MIT`). Third-party dependencies retain their
respective licenses; see [third-party dependencies](docs/THIRD_PARTY.md).
The application license does not grant rights to third-party input images,
assets or other material used to generate CSS.
