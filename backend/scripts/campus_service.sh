#!/usr/bin/env bash
set -euo pipefail

: "${IVIF_REMOTE_ROOT:?Set IVIF_REMOTE_ROOT to the deployed project directory}"
: "${IVIF_CAMPUS_RUNTIME:?Set IVIF_CAMPUS_RUNTIME to the approved node-local directory}"
root="$(realpath -e -- "$IVIF_REMOTE_ROOT")"
runtime="$(realpath -e -- "$IVIF_CAMPUS_RUNTIME")"
for path in "$root" "$runtime"; do
  [[ $(stat -c '%u:%a' "$path") == "$(id -u):700" ]] ||
    { echo "Expected a private directory owned by this account: $path" >&2; exit 2; }
done
case "$(findmnt -T "$runtime" -no FSTYPE)" in
  ext4|xfs|btrfs) ;;
  *) echo "The runtime directory must be on a local filesystem." >&2; exit 2 ;;
esac

umask 077
venv="$root/.environment/venv/bin"
release="$root/deployment/current"
config="$runtime/supervisor.ini"
ctl=("$venv/supervisorctl" -c "$config")

case "${1:-status}" in
  start)
    if [[ -S "$runtime/supervisor.sock" ]]; then
      "${ctl[@]}" status
      exit
    fi
    [[ -f "$release/frontend/dist/index.html" ]]
    [[ -f "$runtime/state/runs.sqlite3" ]]
    source "$root/.stage6_env.sh"
    export IVIF_STATE_ROOT="$runtime/state" IVIF_SQLITE_JOURNAL_MODE=WAL
    assets="$root/deployment/current-data"
    if [[ -d "$assets" ]]; then
      assets="$(realpath -e -- "$assets")"
      export IVIF_DATA_ROOT="$assets/data" IVIF_CATALOG_ROOT="$assets/catalog"
      export IVIF_AUX_ROOT="$assets/auxiliary" IVIF_DEPLOYED_SAMPLES="$assets/deployment/samples.json"
    else
      export IVIF_DEPLOYED_SAMPLES="$root/deployment/samples.json"
    fi
    export IVIF_AUTH_HASH_FILE="$root/deployment/auth.sha256"
    export IVIF_RUNNER_MODE=trusted-local IVIF_DESCRIBE_TIMEOUT_SECONDS=900
    export PYTHONDONTWRITEBYTECODE=1 TMPDIR="$runtime/tmp"
    export XDG_CACHE_HOME="$root/.environment/cache" MPLCONFIGDIR="$root/.environment/matplotlib"
    export YOLO_CONFIG_DIR="$root/.environment/yolo"
    mkdir -p "$TMPDIR" "$runtime/logs"
    [[ -s "$IVIF_DEPLOYED_SAMPLES" && -s "$IVIF_AUTH_HASH_FILE" ]]
    cat > "$config" <<EOF
[unix_http_server]
file=$runtime/supervisor.sock
chmod=0600

[supervisord]
logfile=$runtime/logs/supervisor.log
pidfile=$runtime/supervisor.pid

[rpcinterface:supervisor]
supervisor.rpcinterface_factory=supervisor.rpcinterface:make_main_rpcinterface

[supervisorctl]
serverurl=unix://$runtime/supervisor.sock

[program:web]
directory=$release/backend
command=$venv/waitress-serve --listen=127.0.0.1:18080 --call evaluation.campus_service:create_service
autorestart=true
redirect_stderr=true
stdout_logfile=$runtime/logs/web.log

[program:worker]
directory=$release/backend
command=$venv/python -B -u -m evaluation.worker
autorestart=true
stopasgroup=true
killasgroup=true
stopwaitsecs=35
redirect_stderr=true
stdout_logfile=$runtime/logs/worker.log
EOF
    "$venv/supervisord" -c "$config"
    ;;
  stop) "${ctl[@]}" shutdown ;;
  status) "${ctl[@]}" status ;;
  restart)
    if [[ -S "$runtime/supervisor.sock" ]]; then
      "${ctl[@]}" shutdown
      for _ in {1..100}; do
        [[ ! -S "$runtime/supervisor.sock" ]] && break
        sleep 0.2
      done
      [[ ! -S "$runtime/supervisor.sock" ]] || { echo "Supervisor did not stop cleanly." >&2; exit 2; }
    fi
    exec bash "$0" start
    ;;
  restart-worker) "${ctl[@]}" restart worker ;;
  logs)
    case "${2:-web}" in
      web|worker|supervisor) tail -n 80 "$runtime/logs/${2:-web}.log" ;;
      *) exit 2 ;;
    esac
    ;;
  *) echo "Usage: $0 {start|stop|status|restart|restart-worker|logs [web|worker|supervisor]}" >&2; exit 2 ;;
esac
