#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the authorized NAS project directory}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
case "$root/" in
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/*) ;;
  *) echo "Runtime must stay under the authorized NAS Stage6 project: $root" >&2; exit 2 ;;
esac
release="$(realpath -e -- "${IVIF_RELEASE:-$root/deployment/current}")"
case "$release/" in
  "$root/deployment/"*) ;;
  *) echo "Release must be under the NAS deployment directory: $release" >&2; exit 2 ;;
esac
requirements="$release/backend/requirements-visualization.txt"
python="$root/.environment/portable-py310/bin/python3.10"
[[ -f "$requirements" && -x "$python" ]]
digest="$(sha256sum "$requirements" | cut -c 1-16)"
base="$root/deployment/runtime/visual-python"
target="$base/$digest"
umask 077
mkdir -p "$base" "$base/tmp"
export TMPDIR="$base/tmp" TEMP="$base/tmp" TMP="$base/tmp" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export LD_LIBRARY_PATH="$root/.environment/portable-py310/lib/ivif-runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

validate() {
  PYTHONPATH="$1" "$python" -B - <<'PY'
from importlib.metadata import version
import charset_normalizer, fontTools, reportlab, vl_convert
from fontTools import subset
from reportlab.pdfbase.ttfonts import TTFont
assert version('vl-convert-python') == '1.9.0.post1'
assert version('reportlab') == '4.4.4'
assert version('fonttools') == '4.60.1'
assert version('charset-normalizer') == '3.4.7'
assert '6.4' in vl_convert.get_vegalite_versions()
assert '<svg' in vl_convert.vegalite_to_svg({'mark': 'point', 'data': {'values': [{'x': 1}]}}, vl_version='6.4')
PY
}

if [[ -f "$target/.complete" ]]; then validate "$target"; echo "$target"; exit 0; fi
[[ ! -e "$target" ]] || { echo "Incomplete runtime exists: $target" >&2; exit 3; }
lock="$base/.install-$digest.lock"
mkdir "$lock" || { echo "Another installation is in progress: $lock" >&2; exit 3; }
candidate=""
cleanup() {
  if [[ -n "${candidate:-}" && "$candidate" == "$base/.install-$digest-"* && -d "$candidate" ]]; then
    rm -rf -- "$candidate"
  fi
  rmdir -- "$lock"
}
trap cleanup EXIT
candidate="$(mktemp -d "$base/.install-$digest-XXXXXXXX")"
"$python" -B -m pip install --no-cache-dir --no-compile --no-deps --only-binary=:all: \
  --target "$candidate" -r "$requirements"
validate "$candidate"
touch "$candidate/.complete"
mv -- "$candidate" "$target"
candidate=""
echo "$target"
