# Validation and development

Run from the project root on GNU/Linux.

| Command | Scope |
| --- | --- |
| `bash run.sh source-check` | Current source-only checksum inventory |
| `bash run.sh check` | Python unit tests, including synthetic search and storage tests |
| `bash run.sh browser-check` | Node.js browser-controller and analysis tests |
| `bash run.sh build` | Offline Rust compilation and Rust tests |
| `bash run.sh native-check` | Native primitive and structural reconstruction probes |
| `bash run.sh live-native-check` | Native editable CSS hard-stop preview and MAE |
| `bash run.sh spatial-native-check` | Native CSS comparison of generated transparency cases |
| `bash run.sh production-check --output data/runtime/production-test` | Native local-server, persistence and recovery integration |
| `bash run.sh input-check --output data/runtime/input-test` | Native seed input tests |
| `bash run.sh complexity-check` | Native hard-edge, exact ablation and compact selection regression |
| `bash run.sh compact-check --output data/runtime/compact-test` | Native compact CSS tests |
| `bash run.sh overlay-check --output data/runtime/overlay-test` | Native overlay tests |
| `bash run.sh geometry-check --output data/runtime/geometry-test` | Native padded geometry and persistence tests |

For tests that write reports or databases, choose a new output directory for each
run. The `-screen` variants use native GTK rendering without the independent Rust
canonical pair, by explicit request. They are not equivalent to production tests.

The bundled tests use programmatically generated cases; they do not contain a
previous training dataset or previously rendered reference image. Native checks
require a compatible GTK/Cairo environment, Cargo and display access. For wider
quality validation, supply a separately selected and properly authorized local
image cohort. The cohort tool writes data only under `data/runtime/`.

## Making changes

After reviewing source changes, run `bash run.sh refresh-manifest` to update the
current source inventory. Then run the applicable checks again. The checksum
inventory detects accidental changes; it is not a signature or access-control
mechanism. The old installation should remain separate if its running jobs or
checkpoints need to be retained.

Optional local performance tools:
`profile-workers`, `worker-matrix` and `replay-study` (see each command's
`--help`). Results are dependent on the machine and input and should not be
presented as universal performance claims.
