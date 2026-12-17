#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the authorized NAS project directory}"
: "${IVIF_NODE_ID:?Set IVIF_NODE_ID for this server}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
case "$root/" in
  /nas/lailihao103/projects/IVIF-Evaluation-System-Stage6/*) ;;
  *) echo "Runtime must stay under the authorized NAS Stage6 project: $root" >&2; exit 2 ;;
esac
node_id="$IVIF_NODE_ID"
[[ "$node_id" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,39}$ ]] || { echo "Invalid IVIF_NODE_ID" >&2; exit 2; }
default_port=18080
default_label="$node_id"
default_excluded_uuids=""
case "$node_id" in
  10358) default_label="10358 · RTX 3090" ;;
  10343) default_label="10343 · RTX 4090" ;;
  10354)
    default_port=18081
    default_label="10354 · RTX 3090"
    default_excluded_uuids="GPU-7a5327a4-2b2c-b9db-d0d5-075f5f1d6125"
    ;;
esac
port="${IVIF_LISTEN_PORT:-$default_port}"
[[ "$port" =~ ^[0-9]{2,5}$ ]] || { echo "Invalid IVIF_LISTEN_PORT" >&2; exit 2; }

umask 077
runtime="$root/deployment/runtime/nodes/$node_id"
mkdir -p "$runtime/state" "$runtime/tmp" "$runtime/logs" "$runtime/cache"
chmod 700 "$runtime" "$runtime/state" "$runtime/tmp" "$runtime/logs" "$runtime/cache"
supervisor_socket="$runtime/s"
[[ "$(stat -c '%u' "$runtime")" == "$(id -u)" ]] || {
  echo "Node runtime directory is not owned by the service user: $runtime" >&2; exit 2;
}
[[ -d "$root/.environment/portable-py310/bin" ]] || {
  echo "Shared NAS Python environment is missing: $root/.environment/portable-py310" >&2; exit 2;
}
[[ -s "$root/.environment/portable-py310/lib/ivif-runtime/libsqlite3.so.0" ]] || {
  echo "NAS SQLite runtime is missing: $root/.environment/portable-py310/lib/ivif-runtime/libsqlite3.so.0" >&2; exit 2;
}
venv="$root/.environment/portable-py310/bin"
release="$(realpath -e -- "$root/deployment/current")"
config="$runtime/supervisor.ini"
ctl=("$venv/supervisorctl" -c "$config")
unset IVIF_GPU_EXCLUDED_INDICES

case "${1:-status}" in
  start)
    if [[ -S "$supervisor_socket" ]]; then "${ctl[@]}" status; exit; fi
    [[ -f "$release/frontend/dist/index.html" ]]
    source "$root/.stage6_env.sh"
    visual_path=""
    if [[ -f "$release/backend/requirements-visualization.txt" ]]; then
      visual_digest="$(sha256sum "$release/backend/requirements-visualization.txt" | cut -c 1-16)"
      visual_path="$root/deployment/runtime/visual-python/$visual_digest"
      [[ -f "$visual_path/.complete" ]] || {
        echo "Visualization runtime missing. Run: IVIF_REMOTE_ROOT=$root bash $release/backend/scripts/install_visual_runtime.sh" >&2
        exit 3
      }
    fi
    export PYTHONPATH="$release/backend${visual_path:+:$visual_path}${PYTHONPATH:+:$PYTHONPATH}"
    export LD_LIBRARY_PATH="$root/.environment/portable-py310/lib/ivif-runtime${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export CUDA_DEVICE_ORDER=PCI_BUS_ID
    export IVIF_NODE_ID="$node_id" IVIF_NODE_LABEL="${IVIF_NODE_LABEL:-$default_label}"
    export IVIF_PRIMARY_NODE_ID="${IVIF_PRIMARY_NODE_ID:-10358}"
    export IVIF_LISTEN_PORT="$port" IVIF_FLEET_NODES_FILE="$release/backend/deployment/fleet-nodes.json"
    export IVIF_FLEET_TOKEN_SECRET_FILE="$root/deployment/fleet-token.key"
    export IVIF_FLEET_ALLOWED_ORIGINS="http://127.0.0.1:18080,http://localhost:18080"
    export IVIF_AUTH_HASH_FILE="$root/deployment/auth.sha256"
    export IVIF_DEEPSEEK_KEY_FILE="${IVIF_DEEPSEEK_KEY_FILE:-$root/deployment/secrets/deepseek_api_key.txt}"
    export IVIF_ALGORITHM_INBOX="${IVIF_ALGORITHM_INBOX:-$root/assets/algorithms/library}"
    export IVIF_ASSET_ROOT="${IVIF_ASSET_ROOT:-$root/deployment/asset-catalog}"
    export IVIF_ASSET_STAGING_ROOT="${IVIF_ASSET_STAGING_ROOT:-$IVIF_ASSET_ROOT/staging}"
    export IVIF_STATE_ROOT="$runtime/state" IVIF_SQLITE_JOURNAL_MODE=DELETE
    export IVIF_GPU_EXCLUDED_UUIDS="${default_excluded_uuids}${default_excluded_uuids:+,}${IVIF_GPU_EXCLUDED_UUIDS:-}"
    export IVIF_RUNNER_MODE=trusted-local IVIF_AI_SANDBOX=bwrap
    # Optional, pinned read-only runtime for algorithms that import Kornia.
    # Bubblewrap exposes only these explicitly configured directories.
    if [[ -z "${IVIF_AI_RUNTIME_PATHS:-}" && -d "$root/.environment/ai-runtime/kornia-0.6.12/kornia" ]]; then
      export IVIF_AI_RUNTIME_PATHS="$root/.environment/ai-runtime/kornia-0.6.12"
    fi
    export IVIF_IQA_CACHE="$root/.environment/cache/pyiqa"
    export TMPDIR="$runtime/tmp" TEMP="$runtime/tmp" TMP="$runtime/tmp" SQLITE_TMPDIR="$runtime/tmp"
    export XDG_CACHE_HOME="$root/.environment/cache" TORCH_HOME="$root/.environment/cache/torch"
    export HF_HOME="$root/.environment/cache/huggingface" CLIP_CACHE_DIR="$root/.environment/cache/clip"
    export CUDA_CACHE_PATH="$root/.environment/cache/cuda"
    export MPLCONFIGDIR="$root/.environment/matplotlib" YOLO_CONFIG_DIR="$root/.environment/yolo"
    export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONUNBUFFERED=1
    assets="$root/deployment/current-data"
    if [[ -d "$assets" ]]; then
      assets="$(realpath -e -- "$assets")"
      export IVIF_DATA_ROOT="$assets/data" IVIF_CATALOG_ROOT="$assets/catalog"
      export IVIF_AUX_ROOT="$assets/auxiliary" IVIF_DEPLOYED_SAMPLES="$assets/deployment/samples.json"
    else
      export IVIF_DEPLOYED_SAMPLES="$root/deployment/samples.json"
    fi
    mkdir -p "$IVIF_ALGORITHM_INBOX" "$IVIF_ASSET_STAGING_ROOT" "$IVIF_ASSET_ROOT/reports" "$IVIF_IQA_CACHE" \
      "$XDG_CACHE_HOME" "$TORCH_HOME" "$HF_HOME" "$CLIP_CACHE_DIR" "$CUDA_CACHE_PATH" \
      "$MPLCONFIGDIR" "$YOLO_CONFIG_DIR"
    chmod 700 "$IVIF_ALGORITHM_INBOX"
    [[ -s "$IVIF_DEPLOYED_SAMPLES" && -s "$IVIF_AUTH_HASH_FILE" && -s "$IVIF_FLEET_TOKEN_SECRET_FILE" ]]
    [[ -x "$venv/waitress-serve" && -x "$venv/supervisord" && -x "$venv/supervisorctl" ]]
    cat > "$config" <<EOF
[unix_http_server]
file=$supervisor_socket
chmod=0600

[supervisord]
logfile=$runtime/logs/supervisor.log
pidfile=$runtime/supervisor.pid

[rpcinterface:supervisor]
supervisor.rpcinterface_factory=supervisor.rpcinterface:make_main_rpcinterface

[supervisorctl]
serverurl=unix://$supervisor_socket

[program:web]
directory=$release/backend
command=$venv/waitress-serve --listen=127.0.0.1:$port --call evaluation.campus_service:create_service
autorestart=true
redirect_stderr=true
stdout_logfile=$runtime/logs/web.log

[program:worker_cpu]
directory=$release/backend
command=$venv/python -B -u -m evaluation.worker --device cpu
autorestart=true
stopasgroup=true
killasgroup=true
stopwaitsecs=35
redirect_stderr=true
stdout_logfile=$runtime/logs/worker-cpu.log
EOF
    excluded_uuids=",$(printf '%s' "$IVIF_GPU_EXCLUDED_UUIDS" | tr '[:upper:]' '[:lower:]'),"
    gpu_inventory_file="$runtime/tmp/gpu-inventory.txt"
    if ! "$venv/python" -B "$release/backend/scripts/healthy_cuda_inventory.py" \
        >"$gpu_inventory_file" 2>"$runtime/logs/gpu-inventory.log"; then
      : > "$gpu_inventory_file"
    fi
    gpu_uuid_map=""
    while read -r index uuid; do
      [[ "$index" =~ ^[0-9]+$ && "$uuid" =~ ^GPU-[0-9a-fA-F-]+$ ]] || continue
      [[ -z "$gpu_uuid_map" ]] || gpu_uuid_map+=";"
      gpu_uuid_map+="$index=$uuid"
      normalized_uuid="$(printf '%s' "$uuid" | tr '[:upper:]' '[:lower:]')"
      [[ "$excluded_uuids" != *",$normalized_uuid,"* ]] || continue
      cat >> "$config" <<EOF

[program:worker_gpu_$index]
directory=$release/backend
command=$venv/python -B -u -m evaluation.worker --device cuda:$index
autorestart=true
stopasgroup=true
killasgroup=true
stopwaitsecs=35
redirect_stderr=true
stdout_logfile=$runtime/logs/worker-gpu-$index.log
EOF
    done < "$gpu_inventory_file"
    rm -f "$gpu_inventory_file"
    export IVIF_GPU_UUID_MAP="$gpu_uuid_map"
    "$venv/supervisord" -c "$config"
    ;;
  stop) "${ctl[@]}" shutdown ;;
  status) "${ctl[@]}" status ;;
  restart)
    if [[ -S "$supervisor_socket" ]]; then
      "${ctl[@]}" shutdown
      for _ in {1..100}; do [[ ! -S "$supervisor_socket" ]] && break; sleep 0.2; done
      [[ ! -S "$supervisor_socket" ]] || { echo "Supervisor did not stop cleanly." >&2; exit 2; }
    fi
    exec bash "$0" start
    ;;
  restart-worker)
    while read -r program _; do
      [[ "$program" == worker_* ]] && "${ctl[@]}" restart "$program"
    done < <("${ctl[@]}" status)
    ;;
  logs)
    case "${2:-web}" in
      web|worker-cpu|supervisor) tail -n 80 "$runtime/logs/${2:-web}.log" ;;
      worker-gpu-*) tail -n 80 "$runtime/logs/${2}.log" ;;
      *) exit 2 ;;
    esac
    ;;
  *) echo "Usage: $0 {start|stop|status|restart|restart-worker|logs [web|worker-cpu|worker-gpu-N|supervisor]}" >&2; exit 2 ;;
esac
