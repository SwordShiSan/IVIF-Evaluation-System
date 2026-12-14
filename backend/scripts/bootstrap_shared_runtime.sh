#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the authorized NAS project directory}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
case "$root/" in
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/*) ;;
  *) echo "Runtime must stay under the authorized NAS Stage6 project: $root" >&2; exit 2 ;;
esac

release="$(realpath -e -- "$root/deployment/current")"
backend="$(realpath -e -- "${IVIF_BACKEND_SOURCE:-$release/backend}")"
case "$backend/" in
  "$root/deployment/"*) ;;
  *) echo "Backend source must remain under the NAS deployment directory: $backend" >&2; exit 2 ;;
esac

environment="$root/.environment"
runtime="$environment/portable-py310"
sqlite_runtime="$runtime/lib/ivif-runtime"
export TMPDIR="$environment/tmp" TEMP="$environment/tmp" TMP="$environment/tmp" SQLITE_TMPDIR="$environment/tmp"
export LD_LIBRARY_PATH="$sqlite_runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export XDG_CACHE_HOME="$environment/cache" TORCH_HOME="$environment/cache/torch"
export HF_HOME="$environment/cache/huggingface" CLIP_CACHE_DIR="$environment/cache/clip"
export CUDA_CACHE_PATH="$environment/cache/cuda"
export MPLCONFIGDIR="$environment/matplotlib" YOLO_CONFIG_DIR="$environment/yolo"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONUNBUFFERED=1
export PYTHONPATH="$backend${PYTHONPATH:+:$PYTHONPATH}"
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$TORCH_HOME" "$HF_HOME" "$CLIP_CACHE_DIR" \
  "$CUDA_CACHE_PATH" "$MPLCONFIGDIR" "$YOLO_CONFIG_DIR"

if [[ ! -x "$runtime/bin/python3.10" ]]; then
  IVIF_REMOTE_ROOT="$root" bash "$backend/scripts/build_shared_python.sh"
fi
python="$runtime/bin/python3.10"
[[ -s "$sqlite_runtime/libsqlite3.so.0" ]] || {
  echo "NAS SQLite runtime is missing: $sqlite_runtime/libsqlite3.so.0" >&2; exit 3;
}
[[ -x "$python" && -x "$runtime/bin/waitress-serve" && -x "$runtime/bin/supervisord" && -x "$runtime/bin/supervisorctl" ]] || {
  echo "Shared NAS Python runtime or service entry points are incomplete: $runtime" >&2; exit 3;
}

cd "$backend"
"$python" -B -m pip check
"$python" -B - <<'PY'
import importlib.metadata as metadata
import json
import platform
import sqlite3
import sys
import torch
from evaluation.gpu_inventory import cuda_device_inventory

assert sys.version_info[:3] == (3, 10, 22), sys.version
assert torch.__version__.startswith("2.7.1+cu126"), torch.__version__
assert sqlite3.sqlite_version == "3.55.0", sqlite3.sqlite_version
inventory = cuda_device_inventory()
devices, failed = inventory["healthy"], inventory["failed"]
packages = {}
for name, module in (("pyiqa", "pyiqa"), ("ultralytics", "ultralytics"), ("mmcv", "mmcv"),
                     ("waitress", "waitress"), ("supervisor", "supervisor"), ("openai-clip", "clip")):
    packages[name] = metadata.version(name)
    __import__(module)
import evaluation.api
import evaluation.worker
print(json.dumps({"python": platform.python_version(), "torch": torch.__version__,
                  "torch_cuda": torch.version.cuda, "sqlite": sqlite3.sqlite_version,
                  "devices": devices, "gpu_failures": failed,
                  "packages": packages}, sort_keys=True))
PY
