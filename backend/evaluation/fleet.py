"""Small browser-mediated fleet configuration and catalog replication helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, jsonify, request
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from .datasets import _digest
from .run_inputs import RunInputError
from .run_store import algorithm_catalog, dataset_catalog, models, now


DEFAULT_NODES = [
    {"id": "10358", "label": "10358 · RTX 3090", "api_base": "http://127.0.0.1:18080"},
    {"id": "10343", "label": "10343 · RTX 4090", "api_base": "http://127.0.0.1:18081"},
    {"id": "10354", "label": "10354 · RTX 3090", "api_base": "http://127.0.0.1:18082"},
]
NODE_ID = os.getenv("IVIF_NODE_ID", "local")
NODE_LABEL = os.getenv("IVIF_NODE_LABEL", NODE_ID)
PRIMARY_NODE_ID = os.getenv("IVIF_PRIMARY_NODE_ID") or (NODE_ID if NODE_ID == "local" else "10358")
TOKEN_TTL_SECONDS = max(60, min(1800, int(os.getenv("IVIF_FLEET_TOKEN_TTL_SECONDS", "600"))))
DEFAULT_ORIGINS = ("http://127.0.0.1:18080", "http://localhost:18080")


def allowed_origins() -> set[str]:
    configured = os.getenv("IVIF_FLEET_ALLOWED_ORIGINS", "")
    return {item.strip().rstrip("/") for item in configured.split(",") if item.strip()} or set(DEFAULT_ORIGINS)


def node_config() -> list[dict[str, str]]:
    path = os.getenv("IVIF_FLEET_NODES_FILE")
    if path:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(value, list):
            raise RuntimeError("IVIF_FLEET_NODES_FILE must contain a JSON list")
        nodes = value
    elif NODE_ID == "local":
        nodes = [{"id": NODE_ID, "label": NODE_LABEL, "api_base": ""}]
    else:
        nodes = DEFAULT_NODES if NODE_ID == PRIMARY_NODE_ID else [
            {"id": NODE_ID, "label": NODE_LABEL, "api_base": ""}
        ]
    seen = set()
    clean = []
    for item in nodes:
        if not isinstance(item, dict):
            raise RuntimeError("Fleet node entries must be objects")
        identifier = item.get("id")
        label = item.get("label")
        base = item.get("api_base")
        if (not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}", identifier)
                or identifier in seen or not isinstance(label, str) or not label
                or not isinstance(base, str) or (base and not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{2,5}", base))):
            raise RuntimeError("Invalid fleet node configuration")
        seen.add(identifier)
        clean.append({"id": identifier, "label": label, "api_base": base})
    return clean


def node_identity() -> dict[str, str]:
    return {"id": NODE_ID, "label": NODE_LABEL}


def normalize_gpu_uuid(value: object) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if candidate[:4].casefold() == "gpu-":
        candidate = candidate[4:]
    if re.fullmatch(r"[0-9a-fA-F-]{32,36}", candidate) is None:
        return None
    return "GPU-" + candidate.lower()


@lru_cache(maxsize=1)
def _cuda_uuid_map() -> dict[str, str]:
    configured = {}
    for entry in os.getenv("IVIF_GPU_UUID_MAP", "").split(";"):
        index, separator, value = entry.partition("=")
        uuid = normalize_gpu_uuid(value) if separator and index.isdigit() else None
        if uuid:
            configured[f"cuda:{int(index)}"] = uuid
    if configured:
        return configured
    try:
        from .gpu_inventory import cuda_device_inventory
        inventory = cuda_device_inventory()
        result = {}
        for item in inventory["healthy"] + inventory["failed"]:
            uuid = normalize_gpu_uuid(item.get("gpu_uuid"))
            if uuid and isinstance(item.get("device"), str):
                result[item["device"]] = uuid
        return result
    except (ImportError, RuntimeError, OSError):
        return {}


def gpu_uuid(device: str) -> str | None:
    match = re.fullmatch(r"cuda:(0|[1-9][0-9]*)", device)
    if not match:
        return None
    return _cuda_uuid_map().get(device)


def _secret() -> bytes | None:
    path = os.getenv("IVIF_FLEET_TOKEN_SECRET_FILE")
    if not path:
        return None
    file = Path(path)
    metadata = file.stat()
    if (not stat.S_ISREG(metadata.st_mode) or
            (hasattr(os, "getuid") and (metadata.st_uid != os.getuid() or metadata.st_mode & 0o077))):
        raise RuntimeError("Fleet token secret must be a private file owned by the service user")
    data = file.read_bytes().strip()
    if len(data) < 32:
        raise RuntimeError("Fleet token secret must contain at least 32 bytes")
    return data


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def issue_node_token(node_id: str, origin: str, *, secret: bytes | None = None, now_seconds: int | None = None) -> str | None:
    secret = secret if secret is not None else _secret()
    if secret is None:
        return None
    claims = {"aud": node_id, "origin": origin.rstrip("/"),
              "exp": (int(time.time()) if now_seconds is None else now_seconds) + TOKEN_TTL_SECONDS}
    payload = _b64(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest()
    return payload + "." + _b64(signature)


def verify_node_token(token: str, node_id: str, origin: str | None, *, secret: bytes | None = None,
                      now_seconds: int | None = None) -> bool:
    secret = secret if secret is not None else _secret()
    if secret is None or not isinstance(token, str) or token.count(".") != 1 or not origin:
        return False
    payload, signature = token.split(".", 1)
    expected = hmac.new(secret, payload.encode("ascii", errors="ignore"), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(expected, _unb64(signature)):
            return False
        claims = json.loads(_unb64(payload))
    except (ValueError, TypeError, json.JSONDecodeError):
        return False
    current = int(time.time()) if now_seconds is None else now_seconds
    return (isinstance(claims, dict) and claims.get("aud") == node_id
            and claims.get("origin") == origin.rstrip("/")
            and isinstance(claims.get("exp"), int) and current < claims["exp"] <= current + 1800)


def gpu_has_memory(device: str) -> bool:
    match = re.fullmatch(r"cuda:(0|[1-9][0-9]*)", device)
    if not match:
        return True
    uuid = gpu_uuid(device)
    if uuid is None:
        return False
    excluded = {normalize_gpu_uuid(value) for value in os.getenv("IVIF_GPU_EXCLUDED_UUIDS", "").split(",")}
    if uuid in excluded:
        return False
    minimum_mb = max(1024, int(os.getenv("IVIF_GPU_MIN_FREE_MB", "8192")))
    try:
        result = subprocess.run(
            ["nvidia-smi", "-i", uuid, "--query-gpu=memory.free",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4, check=True,
        )
        free = int(result.stdout.strip().splitlines()[-1].split()[0])
        return free >= minimum_mb
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        try:
            check = "import sys, torch; print(torch.cuda.mem_get_info(int(sys.argv[1]))[0] // (1024 * 1024))"
            try:
                fallback_timeout = int(os.getenv("IVIF_GPU_MEMORY_PROBE_TIMEOUT_SECONDS", "45"))
            except ValueError:
                fallback_timeout = 45
            fallback_timeout = min(120, max(4, fallback_timeout))
            result = subprocess.run([sys.executable, "-B", "-c", check, match.group(1)],
                                    capture_output=True, text=True, timeout=fallback_timeout, check=True)
            free = int(result.stdout.strip().splitlines()[-1])
            return free >= minimum_mb
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return False


def catalog_snapshot(store) -> dict:
    with store.engine.connect() as connection:
        model_rows = connection.execute(select(models)).mappings().all()
        algorithm_rows = connection.execute(select(algorithm_catalog)).mappings().all()
        dataset_rows = connection.execute(select(dataset_catalog)).mappings().all()
    value = {
        "models": [{"id": row["id"], "package": row["package"]}
                   for row in sorted(model_rows, key=lambda item: item["id"])],
        "algorithms": [dict(row) for row in sorted(algorithm_rows, key=lambda item: item["model_id"])],
        "datasets": [dict(row) for row in sorted(dataset_rows, key=lambda item: item["release_id"])],
    }
    value["digest"] = _digest(value)
    return value


def _sync_catalog_snapshot(store, snapshot: dict) -> str:
    if not isinstance(snapshot, dict) or set(snapshot) != {"models", "algorithms", "datasets", "digest"}:
        raise RunInputError("目录同步载荷结构无效")
    body = {key: snapshot[key] for key in ("models", "algorithms", "datasets")}
    if snapshot["digest"] != _digest(body) or any(not isinstance(body[key], list) for key in body):
        raise RunInputError("目录摘要校验失败")
    model_ids = set()
    for item in body["models"]:
        if (not isinstance(item, dict) or set(item) != {"id", "package"}
                or not isinstance(item["id"], str) or not isinstance(item["package"], dict)
                or item["id"] in model_ids):
            raise RunInputError("模型目录条目无效")
        model_ids.add(item["id"])
    if any(not isinstance(row, dict) or row.get("model_id") not in model_ids for row in body["algorithms"]):
        raise RunInputError("算法目录条目无效")
    if any(not isinstance(row, dict) or not isinstance(row.get("release_id"), str)
           for row in body["datasets"]):
        raise RunInputError("数据集目录条目无效")
    with store.engine.begin() as connection:
        connection.execute(delete(algorithm_catalog))
        connection.execute(delete(dataset_catalog))
        connection.execute(delete(models))
        if body["models"]:
            connection.execute(insert(models), body["models"])
        if body["algorithms"]:
            connection.execute(insert(algorithm_catalog), body["algorithms"])
        if body["datasets"]:
            connection.execute(insert(dataset_catalog), body["datasets"])
    return snapshot["digest"]


def fleet_blueprint(store) -> Blueprint:
    routes = Blueprint("fleet", __name__)

    @routes.get("/api/fleet/config")
    def config():
        origin = request.headers.get("Origin") or request.host_url.rstrip("/")
        if origin.rstrip("/") not in allowed_origins():
            return jsonify(error="Workbench origin is not allowed"), 403
        nodes = []
        for item in node_config():
            nodes.append(item | {"token": issue_node_token(item["id"], origin)})
        return jsonify(node_id=NODE_ID, primary_node_id=PRIMARY_NODE_ID, nodes=nodes,
                       token_ttl_seconds=TOKEN_TTL_SECONDS)

    @routes.get("/api/fleet/catalog")
    def get_catalog():
        if NODE_ID != PRIMARY_NODE_ID:
            return jsonify(error="Catalog export is available from the primary node"), 404
        return jsonify(catalog_snapshot(store))

    @routes.post("/api/fleet/catalog/sync")
    def sync_catalog():
        if NODE_ID == PRIMARY_NODE_ID:
            return jsonify(error="The primary node is already authoritative"), 409
        payload = request.get_json(silent=True)
        digest = _sync_catalog_snapshot(store, payload)
        return jsonify(node_id=NODE_ID, catalog_digest=digest)

    return routes
