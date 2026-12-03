#!/usr/bin/env bash
set -euo pipefail

project_root="${IVIF_REMOTE_ROOT:-}"
allowed_root=/nas/lailihao103/projects/IVIF-Evaluation-System-All
if [[ -z "$project_root" ]]; then
  echo "Set IVIF_REMOTE_ROOT to the authorized NAS project directory" >&2
  exit 2
fi
resolved_root="$(realpath -m -- "$project_root")"
if [[ "$resolved_root" != "$allowed_root" && "$resolved_root" != "$allowed_root"/* ]]; then
  echo "IVIF_REMOTE_ROOT must resolve inside $allowed_root" >&2
  exit 2
fi
if [[ ! -d "$project_root" || ! -w "$project_root" || ! -x "$project_root" ]]; then
  echo "Remote project root is not writable by $(id -un): $project_root" >&2
  exit 3
fi

probe="$(mktemp -d "$project_root/.ivif-write-probe.XXXXXX")"
trap 'rm -rf -- "$probe"' EXIT
printf 'write-ok\n' > "$probe/check"
[[ "$(cat "$probe/check")" == write-ok ]]
rm -f -- "$probe/check"
rmdir -- "$probe"
trap - EXIT

env_root="$project_root/.environment"
mkdir -p "$env_root/tmp" "$env_root/conda-pkgs" "$env_root/envs" "$env_root/cache" \
  "$env_root/torch" "$env_root/matplotlib" "$env_root/yolo"
export TMPDIR="$env_root/tmp" TEMP="$env_root/tmp" TMP="$env_root/tmp"
export CONDA_PKGS_DIRS="$env_root/conda-pkgs" CONDA_ENVS_PATH="$env_root/envs"
export XDG_CACHE_HOME="$env_root/cache" TORCH_HOME="$env_root/torch"
export MPLCONFIGDIR="$env_root/matplotlib" YOLO_CONFIG_DIR="$env_root/yolo"
export PIP_CACHE_DIR="$env_root/pip-cache" PYTHONDONTWRITEBYTECODE=1

if ! command -v conda >/dev/null 2>&1; then
  echo "Conda is not available on PATH. Install or activate Conda first; no system location will be modified." >&2
  exit 4
fi
eval "$(conda shell.bash hook)"
prefix="$env_root/ivif-gpu"
if [[ ! -x "$prefix/bin/python" ]]; then
  conda env create --prefix "$prefix" --file "$project_root/backend/environment-gpu.yml"
  conda run --prefix "$prefix" python -m pip install \
    --index-url https://download.pytorch.org/whl/cu126 \
    'torch==2.7.1' 'torchvision==0.22.1'
  conda run --prefix "$prefix" python -m pip install -r "$project_root/backend/requirements-inference.txt"
  conda run --prefix "$prefix" python -m pip install --no-build-isolation 'mmcv==1.3.0'
fi
conda activate "$prefix"
python -m pip check
python -B - <<'PY'
import json, torch
if not torch.cuda.is_available():
    raise SystemExit("PyTorch cannot access CUDA")
print(json.dumps({"python": __import__("sys").version.split()[0], "torch": torch.__version__,
                  "cuda": torch.version.cuda, "device": torch.cuda.get_device_name(0),
                  "device_count": torch.cuda.device_count()}, sort_keys=True))
PY

if [[ "${1:-check}" == "acceptance" ]]; then
  cd "$project_root/backend"
  export IVIF_RUNNER_MODE=trusted-local
  export IVIF_WORKER_MAX_ATTEMPTS="${IVIF_WORKER_MAX_ATTEMPTS:-2}"
  export IVIF_WORKER_LEASE_SECONDS="${IVIF_WORKER_LEASE_SECONDS:-30}"
  export IVIF_WORKER_RUN_TIMEOUT_SECONDS="${IVIF_WORKER_RUN_TIMEOUT_SECONDS:-7200}"
  python -m evaluation.check_stage3 --device cuda:0
  python -m evaluation.check_stage4 --device cuda:0
  python -m evaluation.check_stage2 --device cuda:0 --adafusion-weight adafusion-checkpoint.pth
fi
