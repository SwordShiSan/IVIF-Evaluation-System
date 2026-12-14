"""Exercise the real DeepSeek import, repair gate, and native MTFusion runs.

This script must be run in a dedicated acceptance workspace, never against the
production state database. See backend/AI-PHASE-VALIDATION.md.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from evaluation.ai_jobs import run_ai_job  # noqa: E402
from evaluation.api import create_app  # noqa: E402
from evaluation.run_inputs import Settings  # noqa: E402
from evaluation.run_store import RunStore  # noqa: E402
from evaluation.worker import supervised_work_once  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402


FUSION_IQA = [
    "en", "sd", "sf", "ag", "mi", "mse", "cc", "psnr", "scd", "viff", "qabf", "ssim",
    "niqe", "brisque", "musiq", "clipiqa+", "tres", "piqe",
]
CASES = [
    ("m3fd", ["00048", "00736"], "detections", "map50"),
    ("fmb", ["00043", "00044"], "segmentation_mask", "miou"),
]


def _request(base, path, *, body=None, headers=None):
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(base + path, data=payload, headers={
        **({"Content-Type": "application/json"} if payload is not None else {}),
        **(headers or {}),
    })
    try:
        with urlopen(request, timeout=90) as response:
            data = response.read()
            return response.status, json.loads(data) if data else {}
    except HTTPError as error:
        data = error.read()
        try:
            value = json.loads(data)
        except ValueError:
            value = {"error": data.decode("utf-8", errors="replace")[-2000:]}
        return error.code, value
    except URLError as error:
        raise RuntimeError(f"Acceptance API request failed: {error.reason}") from error


def _poll(base, path, timeout, *, terminal):
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        status, value = _request(base, path)
        if status != 200:
            raise RuntimeError(f"Status endpoint failed ({status}): {value}")
        state = value.get("status")
        if state != previous:
            print(json.dumps({"event": "status", "path": path, "status": state,
                              "stage": (value.get("result") or {}).get("stage"),
                              "message": (value.get("result") or {}).get("message")},
                             ensure_ascii=False), flush=True)
            previous = state
        if state in terminal:
            return value
        time.sleep(2)
    raise TimeoutError(f"Timed out waiting for {path}")


def _worker(settings, store, stop):
    while not stop.is_set():
        worked = False
        try:
            worked = supervised_work_once(settings, store)
            if not worked:
                worked = run_ai_job(settings, store)
        except Exception as error:  # keep the dedicated worker alive for status reporting
            print(json.dumps({"event": "worker_error", "error": str(error)[-2000:]},
                             ensure_ascii=False), flush=True)
        if not worked:
            stop.wait(0.5)


def _assert(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    settings = Settings.from_env()
    inbox_root = Path(os.environ["IVIF_ALGORITHM_INBOX"]).resolve()
    source_folder = os.environ.get("IVIF_AI_ACCEPT_SOURCE_FOLDER", "MTFusion")
    weight = os.environ.get("IVIF_AI_ACCEPT_WEIGHT",
                            "checkpoints/experiment/fdsc_TA_TR_epoch-46.pth")
    output = Path(os.environ.get("IVIF_AI_ACCEPT_REPORT", settings.state_root / "acceptance-report.json"))
    timeout = int(os.environ.get("IVIF_AI_ACCEPT_TIMEOUT_SECONDS", "14400"))
    _assert((inbox_root / source_folder / weight).is_file(), "Selected MTFusion checkpoint is missing")
    _assert((inbox_root / source_folder / "eval.py").is_file(), "Original MTFusion eval.py is missing")
    _assert(os.environ.get("IVIF_RUNNER_MODE") == "trusted-local"
            and os.environ.get("IVIF_AI_SANDBOX") == "bwrap",
            "Use the isolated Bubblewrap runner in the dedicated acceptance workspace")

    report = {"device": os.environ.get("IVIF_AI_ACCEPT_DEVICE", "cuda:3"),
              "seed": 12345, "model": "MTFusion", "phases": []}
    app = create_app(settings)
    store = RunStore(settings.state_root / "runs.sqlite3")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    base = f"http://127.0.0.1:{server.server_port}"
    server_thread = Thread(target=server.serve_forever, daemon=True)
    stop = Event()
    worker = Thread(target=_worker, args=(settings, store, stop), daemon=True)
    server_thread.start()
    worker.start()

    try:
        status, ready = _request(base, "/api/health/ready")
        _assert(status == 200 and ready.get("status") == "ready",
                f"Isolated acceptance API is not ready: {ready}")
        status, devices = _request(base, "/api/devices")
        _assert(status == 200, f"Device endpoint failed: {devices}")
        report["phases"].append({"name": "api_and_device_preflight", "status": "passed",
                                 "ready": ready, "devices": devices})

        training = {"status": "declared", "datasets": [
            {"dataset_id": "m3fd", "split": "train", "task": "detection"},
            {"dataset_id": "fmb", "split": "train", "task": "segmentation"},
            {"dataset_id": "rgbt-cc", "split": "train", "task": "counting"},
        ]}
        body = {
            "name": "MTFusion DeepSeek acceptance 2026-12-07",
            "folder": source_folder,
            "weight": weight,
            "training": training,
            "device": report["device"],
            "notes": (
                "ctx IDs: m3fd-detection/m3fd, fmb-segmentation/fmb. eval.py: MRFS(mit_b4, decoder_embed_dim=512, seg=15, det=6); checkpoint['model'], strict=True. "
                "两ctx输入visible/infrared/vis_sam/inf_sam，SAM分别读同名资产并转L单通道/255；相对path拼request['data_root']，不得用源图替代。"
                "必须source_edits恢复TaskAgnosticCrossAttention的SemanticMapInjectBlock构造/前向。"
                "RGBXTransformer用Path(__file__).resolve().parents[1]/ViT-B-32.pt本地加载CLIP(jit=False,cpu)，禁止下载。设备用request['device']。"
            ),
            "smoke": [
                {"dataset_id": dataset, "scope": "val", "sample_ids": sample_ids,
                 "metrics": FUSION_IQA, "device": report["device"], "task_mode": "native"}
                for dataset, sample_ids, _, _ in CASES
            ],
        }
        model_id = os.environ.get("IVIF_AI_ACCEPT_MODEL_ID")
        if model_id:
            report["phases"].append({"name": "deepseek_import_and_repair_gate", "status": "passed",
                                     "model_id": model_id, "source": "previously_accepted_import"})
        else:
            previous_job = os.environ.get("IVIF_AI_ACCEPT_JOB_ID")
            if previous_job:
                status, queued = _request(
                    base, f"/api/algorithm-imports/{previous_job}/retry", body={"notes": body["notes"]},
                )
            else:
                status, queued = _request(base, "/api/algorithm-imports", body=body)
            _assert(status == 202, f"MTFusion import was rejected: {queued}")
            report["import_job_id"] = queued["id"]
            report["phases"].append({"name": "deepseek_import_and_repair_gate", "status": "running",
                                     "job_id": queued["id"]})
            imported = _poll(base, f"/api/algorithm-imports/{queued['id']}", timeout,
                             terminal={"SUCCEEDED", "FAILED", "NEEDS_INPUT"})
            report["import"] = imported
            if imported["status"] != "SUCCEEDED":
                report["phases"][-1]["status"] = "failed"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
                raise RuntimeError(f"DeepSeek MTFusion import did not pass: {imported.get('result')}")
            model_id = imported["result"]["model_id"]
        report["model_id"] = model_id
        if "imported" in locals():
            report["phases"][-1].update(status="passed", model_id=model_id,
                                        attempts=imported["result"].get("attempts", []))

        run_ids = {}
        for dataset, sample_ids, task_artifact, task_metric in CASES:
            preview_body = {
                "model_id": model_id, "dataset_id": dataset, "scope": "val",
                "sample_ids": sample_ids, "selection_mode": "selected",
                "metrics": [*FUSION_IQA, task_metric], "task_mode": "native",
                "device": report["device"], "seed": report["seed"], "purpose": "acceptance",
            }
            status, preview = _request(base, "/api/runs/preview", body=preview_body)
            _assert(status == 200, f"{dataset} MTFusion preview failed: {preview}")
            _assert(preview["planned_count"] == len(sample_ids), f"{dataset} sample count changed")
            context = preview.get("context") or {}
            _assert(context.get("dataset_id") == dataset,
                    f"{dataset} selected an incompatible native context: {context}")
            _assert(task_artifact in context.get("artifacts", []),
                    f"{dataset} native context does not provide {task_artifact}: {context}")
            _assert(all(item in context.get("inputs", []) for item in ("vis_sam", "inf_sam")),
                    f"{dataset} native MTFusion context is missing SAM inputs: {context}")
            _assert((preview.get("task_protocol") or {}).get("source") == "native",
                    f"{dataset} did not use MTFusion's native task output: {preview.get('task_protocol')}")
            expected_metrics = len(FUSION_IQA) + 1
            _assert(len(preview["metrics"]) == expected_metrics,
                    f"{dataset} metric count differs: {len(preview['metrics'])} / {expected_metrics}")
            key = f"ai-mtfusion-{dataset}-{uuid4().hex}"
            status, queued = _request(base, "/api/runs", body={"preview_id": preview["preview_id"]},
                                     headers={"Idempotency-Key": key})
            _assert(status == 202, f"{dataset} evaluation submission failed: {queued}")
            run_ids[dataset] = queued["run_id"]
            report.setdefault("runs", {})[dataset] = {
                "id": queued["run_id"], "preview": preview, "status": "QUEUED",
            }

        for dataset, _, _, _ in CASES:
            run_id = run_ids[dataset]
            result = _poll(base, f"/api/runs/{run_id}", timeout,
                           terminal={"SUCCEEDED", "PARTIAL", "FAILED"})
            report["runs"][dataset].update(status=result["status"], result=result.get("result"))
            _assert(result["status"] == "SUCCEEDED", f"{dataset} full evaluation failed: {result}")
            result_body = result.get("result") or {}
            expected_rows = len(report["runs"][dataset]["preview"]["metrics"]) * int(
                report["runs"][dataset]["preview"].get("planned_count", 0)
            )
            counts = result_body.get("metric_status_counts") or {}
            _assert(sum(counts.values()) == expected_rows,
                    f"{dataset} produced an incomplete metric set: {counts}")
            _assert(not {key for key, value in counts.items() if value and key not in {
                "ok", "positive_infinity", "negative_infinity"}},
                f"{dataset} has failed metric rows: {counts}")
            report["runs"][dataset]["output_directory"] = result_body.get("output_directory")

        report["phases"].append({"name": "native_detection_and_segmentation_full_metrics",
                                 "status": "passed", "run_ids": run_ids})
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"event": "acceptance_complete", "report": str(output),
                          "model_id": model_id, "run_ids": run_ids}, ensure_ascii=False), flush=True)
    except Exception:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        raise
    finally:
        stop.set()
        server.shutdown()
        server_thread.join(timeout=5)
        worker.join(timeout=5)


if __name__ == "__main__":
    main()
