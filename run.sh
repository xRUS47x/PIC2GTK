#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 GDK_SCALE=1 GDK_DPI_SCALE=1
unset GTK_THEME PIC2GTK_LEGACY_CLI
mode="${1:-check}"
if (($#)); then shift; fi
if [[ "$mode" == refresh-manifest ]]; then
    exec python3 tools/source_manifest.py --write
fi
python3 tools/source_manifest.py
case "$mode" in
    source-check) exit 0;;
    check) exec python3 -m unittest discover -s tests/unit -t . -v "$@";;
    guided-check) exec node tests/unit/test_guided.js "$@";;
    clipboard-check) exec node tests/unit/test_clipboard.js "$@";;
    alpha-check) exec node tests/unit/test_alpha.js "$@";;
    spatial-check) exec node tests/unit/test_spatial.js "$@";;
    browser-check)
        for test in guided clipboard alpha spatial live; do node "tests/unit/test_$test.js"; done
        exit 0;;
    freeze-cohort) exec python3 -m pic2gtk.validation.holdout "$@";;
    help|-h|--help)
        echo 'Usage: bash run.sh {serve|check|browser-check|build|native-check|production-check|input-check|compact-check|complexity-check|overlay-check|geometry-check|spatial-native-check|live-native-check|profile-workers|worker-matrix|replay-study|audit-data|import-winner|freeze-cohort|source-check|refresh-manifest}'
        echo 'Use serve-screen or the corresponding -screen variant for explicit source-only renderer checks.'
        exit 0;;
esac
# Never unpack over an older installation. Keep all runtime data in this directory.
for old in p2 p3 p31 p32 p4 rc4 rc5 rust web fixtures runtime evidence; do
    if [[ -e "$old" || -L "$old" ]]; then echo "Legacy root $old: unpack into a new directory; original data left untouched" >&2; exit 2; fi
done
for d in data data/runtime data/runtime/tmp data/runtime/cache data/runtime/cargo data/runtime/build; do
    if [[ -L "$d" ]]; then echo "Unsafe path: $d" >&2; exit 2; fi
    mkdir -p "$d"
done
export TMPDIR="$PWD/data/runtime/tmp" XDG_CACHE_HOME="$PWD/data/runtime/cache" CARGO_HOME="$PWD/data/runtime/cargo" CARGO_TARGET_DIR="$PWD/data/runtime/build"
cli="$CARGO_TARGET_DIR/release/pic2gtk-cli"
case "$mode" in
    audit-data) exec python3 -m pic2gtk.server.http audit --cli "$cli" "$@";;
    audit-screen) exec python3 -m pic2gtk.server.http audit --source-only "$@";;
    spatial-native-check|live-native-check) native=();;
    serve-screen|profile-workers-screen|import-winner-screen|native-screen|production-screen|input-screen|compact-screen|complexity-screen|overlay-screen|geometry-screen|replay-screen) native=(--source-only);;
    build|serve|profile-workers|import-winner|native-check|production-check|input-check|compact-check|complexity-check|overlay-check|geometry-check|worker-matrix|replay-study)
        command -v cargo >/dev/null || { echo 'Cargo required for canonical validation; no automatic fallback' >&2; exit 2; }
        cargo build --offline --release --manifest-path pic2gtk/export/rust/Cargo.toml
        if [[ "$mode" == build ]]; then
            exec cargo test --offline --workspace --manifest-path pic2gtk/export/rust/Cargo.toml
        fi
        native=(--cli "$cli");;
    *) echo "Unknown command: $mode. Run bash run.sh help." >&2; exit 2;;
esac
if command -v xvfb-run >/dev/null; then
    runner=(env TMPDIR=/tmp GDK_BACKEND=x11 xvfb-run -a env "TMPDIR=$TMPDIR")
elif [[ -n "${DISPLAY:-}" ]]; then runner=()
else echo 'GTK needs DISPLAY or xvfb-run' >&2; exit 2
fi
case "$mode" in
    serve|serve-screen) exec "${runner[@]}" python3 -m pic2gtk.server.http serve "${native[@]}" "$@";;
    profile-workers|profile-workers-screen) exec "${runner[@]}" python3 -m pic2gtk.server.http profile "${native[@]}" "$@";;
    import-winner|import-winner-screen) exec "${runner[@]}" python3 -m pic2gtk.server.http import-winner "${native[@]}" "$@";;
    native-check|native-screen)
        "${runner[@]}" python3 -m tests.integration.test_foundation "${native[@]}" "$@"
        exec "${runner[@]}" python3 -m tests.integration.test_structural "${native[@]}" "$@";;
    production-check|production-screen) exec "${runner[@]}" python3 -m tests.integration.test_production "${native[@]}" "$@";;
    input-check|input-screen) exec "${runner[@]}" python3 -m tests.integration.test_input "${native[@]}" "$@";;
    complexity-check|complexity-screen) exec "${runner[@]}" python3 -m tests.integration.test_complexity "${native[@]}" "$@";;
    compact-check|compact-screen) exec "${runner[@]}" python3 -m tests.integration.test_compact "${native[@]}" "$@";;
    overlay-check|overlay-screen) exec "${runner[@]}" python3 -m tests.integration.test_overlay "${native[@]}" "$@";;
    geometry-check|geometry-screen) exec "${runner[@]}" python3 -m tests.integration.test_geometry "${native[@]}" "$@";;
    spatial-native-check) exec "${runner[@]}" python3 -m tests.integration.test_spatial_css "$@";;
    live-native-check) exec "${runner[@]}" python3 -m tests.integration.test_live_css "$@";;
    replay-study|replay-screen) exec "${runner[@]}" python3 -m pic2gtk.validation.replay_study "${native[@]}" "$@";;
    worker-matrix) exec "${runner[@]}" python3 -m pic2gtk.validation.worker_matrix "${native[@]}" "$@";;
esac
