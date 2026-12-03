#!/usr/bin/env bash
set -euo pipefail

project_root="${IVIF_REMOTE_ROOT:-}"
allowed_roots=(
  /nas/lailihao103/projects/IVIF-Evaluation-System-All
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6
)
if [[ -z "$project_root" ]]; then
  echo "Set IVIF_REMOTE_ROOT to the authorized NAS project directory" >&2
  exit 2
fi
resolved_root="$(realpath -m -- "$project_root")"
authorized=false
for allowed_root in "${allowed_roots[@]}"; do
  if [[ "$resolved_root" == "$allowed_root" || "$resolved_root" == "$allowed_root"/* ]]; then
    authorized=true
    break
  fi
done
if [[ "$authorized" != true ]]; then
  echo "IVIF_REMOTE_ROOT must resolve inside one of the authorized project roots" >&2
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
# The host's inherited proxy and pip mirror are unavailable from this node;
# use the directly verified public indexes for this isolated setup process.
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
unset PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_TRUSTED_HOST
export PIP_CONFIG_FILE=/dev/null

if command -v conda >/dev/null 2>&1; then
  eval "$(conda shell.bash hook)"
  prefix="$env_root/ivif-gpu"
  if [[ ! -x "$prefix/bin/python" ]]; then
    conda env create --prefix "$prefix" --file "$project_root/backend/environment-gpu.yml"
    conda run --prefix "$prefix" python -m pip install \
      --index-url https://download.pytorch.org/whl/cu126 \
      'torch==2.7.1' 'torchvision==0.22.1'
    conda run --prefix "$prefix" python -m pip install -r "$project_root/backend/requirements-inference.txt" \
      'openai-clip==1.0.1' 'ultralytics==8.3.40'
    conda run --prefix "$prefix" python -m pip install 'wheel==0.45.1'
    conda run --prefix "$prefix" python -m pip install --no-build-isolation 'mmcv==1.3.0'
  fi
  conda activate "$prefix"
else
  python_bin="${IVIF_PYTHON:-python3}"
  if ! command -v "$python_bin" >/dev/null 2>&1; then
    echo "Neither Conda nor $python_bin is available; no system location will be modified." >&2
    exit 4
  fi
  prefix="$env_root/venv"
  if [[ ! -x "$prefix/bin/python" ]]; then
    "$python_bin" -m venv "$prefix"
  fi
  source "$prefix/bin/activate"
  if [[ ! -f "$env_root/venv-ready" ]]; then
    python -m pip install --upgrade pip
    python -m pip install --index-url https://download.pytorch.org/whl/cu126 \
      'torch==2.7.1' 'torchvision==0.22.1'
    python -m pip install -r "$project_root/backend/requirements-inference.txt" \
      'openai-clip==1.0.1' 'ultralytics==8.3.40'
    python -m pip install 'wheel==0.45.1'
    python -m pip install --no-build-isolation 'mmcv==1.3.0'
    touch "$env_root/venv-ready"
  fi
fi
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
  device="${IVIF_ACCEPTANCE_DEVICE:-cuda:0}"
  # The user's authorized acceptance root is on NFS. DELETE mode avoids WAL
  # sidecar semantics there; the frozen checks run as one sequential worker.
  export IVIF_SQLITE_JOURNAL_MODE=DELETE
  export IVIF_RUNNER_MODE=trusted-local
  export IVIF_DESCRIBE_TIMEOUT_SECONDS="${IVIF_DESCRIBE_TIMEOUT_SECONDS:-900}"
  export IVIF_WORKER_MAX_ATTEMPTS="${IVIF_WORKER_MAX_ATTEMPTS:-2}"
  export IVIF_WORKER_LEASE_SECONDS="${IVIF_WORKER_LEASE_SECONDS:-30}"
  export IVIF_WORKER_RUN_TIMEOUT_SECONDS="${IVIF_WORKER_RUN_TIMEOUT_SECONDS:-7200}"
  if [[ -n "${IVIF_REFERENCES:-}" ]]; then
    python -m evaluation.model_stage_downstream --references "$IVIF_REFERENCES" \
      --dataset m3fd --dataset fmb --dataset msrs
  fi
  python -m evaluation.check_stage3 --device "$device" \
    --package "${IVIF_MTFUSION_PACKAGE:-mtfusion-sam-directory}" \
    --weight "${IVIF_MTFUSION_WEIGHT:-fdsc_TA_TR_epoch-46.pth}"
  python -m evaluation.check_stage4 --device "$device"
  python -m evaluation.check_stage2 --device "$device" --adafusion-weight adafusion-checkpoint.pth
fi
