"""Bounded PyTorch CUDA enumeration for API and deployment tooling."""

from __future__ import annotations

import json
import os
import subprocess
import sys


def cuda_device_inventory(*, timeout: float | None = None) -> dict[str, list[dict[str, str]]]:
    """List CUDA-visible cards by stable UUID without allocating on every GPU.

    Exact-device CUDA allocation is checked during preview and immediately before
    a worker claims a run. The inventory endpoint instead relies on PyTorch device
    properties plus nvidia-smi telemetry, so one stalled card cannot block the
    entire fleet list.
    """
    timeout = timeout or max(30.0, float(os.getenv("IVIF_GPU_INVENTORY_TIMEOUT_SECONDS", "120")))
    code = r'''
import csv, json, os, subprocess, torch
def normalize(value):
    if isinstance(value, bytes): value = value.decode("ascii", errors="ignore")
    value = str(value or "").strip()
    if value[:4].casefold() == "gpu-": value = value[4:]
    return "GPU-" + value.lower() if len(value.replace("-", "")) == 32 else None
def configured_map():
    result = {}
    for entry in os.environ.get("IVIF_GPU_UUID_MAP", "").split(";"):
        index, separator, value = entry.partition("=")
        uuid = normalize(value) if separator and index.isdigit() else None
        if uuid: result[int(index)] = uuid
    return result
def nvidia_map(expected_count):
    physical = {}
    command = ["nvidia-smi", "--query-gpu=index,uuid", "--format=csv,noheader,nounits"]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=8, check=False)
        for row in csv.reader(completed.stdout.splitlines()):
            if len(row) != 2: continue
            try: index = int(row[0].strip())
            except ValueError: continue
            uuid = normalize(row[1])
            if uuid: physical[index] = uuid
    except (OSError, subprocess.SubprocessError):
        pass
    if len(physical) < expected_count:
        misses = 0
        for index in range(max(32, expected_count + 8)):
            if index in physical: continue
            try:
                result = subprocess.run(["nvidia-smi", "-i", str(index), "--query-gpu=uuid",
                                         "--format=csv,noheader,nounits"],
                                        capture_output=True, text=True, timeout=3, check=False)
            except (OSError, subprocess.SubprocessError):
                result = None
            uuid = normalize(result.stdout.strip().splitlines()[-1]) if result and result.returncode == 0 and result.stdout.strip() else None
            if uuid:
                physical[index] = uuid
                misses = 0
            elif len(physical) >= expected_count:
                misses += 1
                if misses >= 2: break
    visible = os.environ.get("CUDA_VISIBLE_DEVICES", "").strip()
    if visible:
        tokens = [item.strip() for item in visible.split(",") if item.strip()]
        mapped = {}
        for logical, token in enumerate(tokens):
            uuid = normalize(token)
            if uuid is None and token.isdigit(): uuid = physical.get(int(token))
            if uuid: mapped[logical] = uuid
        if len(mapped) == expected_count: return mapped
    ordered = [physical[index] for index in sorted(physical)]
    return {index: value for index, value in enumerate(ordered[:expected_count])}
count = torch.cuda.device_count() if torch.cuda.is_available() else 0
properties = {}
for index in range(count):
    try:
        props = torch.cuda.get_device_properties(index)
        properties[index] = {"device": f"cuda:{index}", "name": props.name,
                             "gpu_uuid": normalize(getattr(props, "uuid", None))}
    except Exception as error:
        properties[index] = {"device": f"cuda:{index}", "name": "", "gpu_uuid": None,
                             "error": str(error)[-500:]}
fallback = configured_map()
if len(fallback) < count and any(item["gpu_uuid"] is None for item in properties.values()):
    fallback = nvidia_map(count)
healthy, failed = [], []
for index, item in properties.items():
    uuid = item["gpu_uuid"] or fallback.get(index)
    item["gpu_uuid"] = uuid
    if uuid is None or "error" in item:
        item["error"] = item.get("error") or "CUDA runtime and nvidia-smi did not provide a stable GPU UUID"
        failed.append(item)
    else:
        healthy.append(item)
print(json.dumps({"healthy": healthy, "failed": failed}))
'''
    try:
        completed = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                                   text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"Could not enumerate CUDA devices: {error}") from error
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-1000:]
        raise RuntimeError(f"Could not enumerate CUDA devices: {detail or 'device query failed'}")
    try:
        result = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        raise RuntimeError("CUDA runtime returned an invalid device inventory") from error
    if (not isinstance(result, dict) or not isinstance(result.get("healthy"), list)
            or not isinstance(result.get("failed"), list)):
        raise RuntimeError("CUDA runtime returned an invalid device inventory")
    return result
