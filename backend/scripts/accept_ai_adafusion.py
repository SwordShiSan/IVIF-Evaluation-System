"""Run isolated acceptance for one AI-imported AdaFusion package.

The script uses the normal model registration, preview, API submission and worker
path. It deliberately covers AdaFusion only; it never loads MTFusion or SAM data.
Run it from ``backend`` with the environment pointing at an isolated state root.
"""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image, ImageChops

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from evaluation.api import create_app
from evaluation.downstream import default_bindings_path
from evaluation.metrics import METRICS
from evaluation.model_runner import DOWNSTREAM_ARTIFACTS, infer_model, resolve_runtime_image
from evaluation.run_inputs import Settings, file_digest


CASES = {
    "m3fd": [{"scope": "val", "sample_ids": ["00048", "00736"], "task": "detection"}],
    "fmb": [{"scope": "val", "sample_ids": ["00043", "00044"], "task": "segmentation"}],
    "msrs": [{"scope": "val", "sample_ids": ["00004N", "00008N"], "task": "segmentation"}],
    "llvip": [{"scope": "val", "sample_ids": ["190001", "190002"]}],
    "ddl-12": [
        {"scope": "test", "condition": "llsn", "sample_ids": ["010167", "010189"]},
        {"scope": "test", "condition": "rhrn", "sample_ids": ["010167", "010189"]},
    ],
}


def require(response, expected):
    if response.status_code != expected:
        raise RuntimeError(f"HTTP {response.status_code}: {response.get_data(as_text=True)[:2000]}")
    return response.get_json()


def parse_package_map(values):
    result = {}
    for value in values:
        if "=" not in value:
            raise argparse.ArgumentTypeError("downstream packages must use DATASET=MODEL_PACKAGE")
        dataset, package = value.split("=", 1)
        if dataset not in CASES or not package or dataset in result:
            raise argparse.ArgumentTypeError(f"invalid or duplicate downstream mapping: {value}")
        result[dataset] = package
    return result


def register_model(client, payload):
    reply = require(client.post("/api/model-packages", json=payload), 201)
    return reply["model_id"], reply


def register_downstream(settings, client, dataset, package_name):
    package = settings.model_root / package_name
    protocol_path = package / "protocol.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    task = next((kind for kind, artifact in DOWNSTREAM_ARTIFACTS.items()
                 if artifact in protocol.get("artifacts", [])), None)
    if protocol.get("dataset_id") != dataset or task is None:
        raise ValueError(f"Downstream package {package_name} does not match {dataset}")
    digest_prefix = package_name.rsplit("-", 1)[-1]
    weights = [item for item in (settings.model_root / "weights").iterdir()
               if item.is_file() and item.stem.startswith(digest_prefix)]
    if len(weights) != 1:
        raise ValueError(f"Expected one checkpoint for {package_name}, found {len(weights)}")
    weight = weights[0]
    training = {"status": "declared", "datasets": [{
        "dataset_id": dataset, "split": "train", "task": task,
    }]}
    payload = {
        "name": f"AdaFusion acceptance {task} {dataset}",
        "package": package_name,
        "entry": "adapter.py",
        "weight": weight.relative_to(settings.model_root).as_posix(),
        "kind": task,
        "training": training,
    }
    return register_model(client, payload)[0]


def validate_run(settings, client, run_id, request):
    status = require(client.get(f"/api/runs/{run_id}"), 200)
    if status["status"] != "SUCCEEDED":
        raise RuntimeError(f"Run {run_id} ended as {status['status']}: {status.get('result')}")
    result = status["result"]
    output = settings.state_root / result["output_directory"]
    snapshot = json.loads((output / "config.json").read_text(encoding="utf-8"))
    index = json.loads((output / "artifacts.json").read_text(encoding="utf-8"))
    with (output / "samples.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))

    metric_ids = [item for item in request["metrics"] if METRICS[item].family not in {"detection", "segmentation"}]
    expected = {(sample["sample_key"], metric) for sample in snapshot["samples"] for metric in metric_ids}
    actual = {(row["sample_key"], row["metric"]) for row in rows
              if row["metric"] in metric_ids}
    if actual != expected or any(row["status"] != "ok" for row in rows if row["metric"] in metric_ids):
        raise RuntimeError(f"Incomplete fusion/IQA CSV for {run_id}: expected {len(expected)}, got {len(actual)}")

    family = request.get("task")
    task_summary = None
    sample_keys = []
    for sample in snapshot["samples"]:
        key = sample["sample_key"]
        sample_keys.append(key)
        assets = index[key]["artifacts"]
        fused = assets["fused_image"]
        fused_path = output / fused["path"]
        if file_digest(fused_path) != fused["sha256"]:
            raise RuntimeError(f"Fusion image digest mismatch: {key}")
        with Image.open(fused_path) as image:
            image.load()
            if image.size != (sample["visible"]["width"], sample["visible"]["height"]):
                raise RuntimeError(f"Fusion dimensions mismatch: {key}")
            fused_size = image.size
        if family:
            artifact = DOWNSTREAM_ARTIFACTS[family]
            prediction = assets[artifact]
            prediction_path = output / prediction["path"]
            if file_digest(prediction_path) != prediction["sha256"]:
                raise RuntimeError(f"Task prediction digest mismatch: {key}")
            if family == "detection":
                decoded = json.loads(prediction_path.read_text(encoding="utf-8"))
                if not isinstance(decoded, list):
                    raise RuntimeError(f"Detection prediction is not an array: {key}")
            else:
                with Image.open(prediction_path) as mask:
                    mask.load()
                    if mask.mode not in {"L", "P"} or mask.size != fused_size:
                        raise RuntimeError(f"Segmentation mask format/dimensions mismatch: {key}")

    if family:
        task_results = json.loads((output / "task-results.json").read_text(encoding="utf-8"))
        task_summary = task_results[family]
        score_names = {"detection": ("map50", "map50_95"), "segmentation": ("miou",)}[family]
        if task_summary["failed_count"] or task_summary["evaluated_count"] != len(snapshot["samples"]):
            raise RuntimeError(f"Some {family} predictions could not be scored")
        if any(task_summary[name] is None or not math.isfinite(task_summary[name]) for name in score_names):
            raise RuntimeError(f"{family} summary is missing a finite score")

    return {
        "run_id": run_id,
        "status": status["status"],
        "dataset_id": request["dataset_id"],
        "condition": request.get("condition"),
        "sample_ids": request["sample_ids"],
        "device": snapshot["device"],
        "weight_sha256": snapshot["model"]["weight_sha256"],
        "manifest_sha256": snapshot["manifest_sha256"],
        "metric_rows": len(rows),
        "fusion_iqa_rows_expected": len(expected),
        "metric_status_counts": result["metric_status_counts"],
        "task_summary": task_summary,
        "output_directory": result["output_directory"],
        "sample_keys": sample_keys,
    }


def submit_and_validate(settings, client, request):
    """Submit one public evaluation request and validate its persisted artifacts."""
    preview = require(client.post("/api/runs/preview", json=request), 200)
    if not preview.get("preview_id"):
        raise RuntimeError(f"Preview could not be submitted: {preview}")
    submitted = require(client.post("/api/runs", json={"preview_id": preview["preview_id"]},
                                    headers={"Idempotency-Key": uuid4().hex}), 202)
    run_id = submitted["run_id"]
    print(json.dumps({"stage": "run", "dataset": request["dataset_id"],
                      "condition": request.get("condition"), "run_id": run_id,
                      "device": request["device"]}, ensure_ascii=False), flush=True)
    subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
    return validate_run(settings, client, run_id, request)


def compare_to_author_source(settings, model_root, weight, run_records, device, seed):
    """Compare every published AdaFusion PNG with a separate wrapper around test.py."""
    original = model_root / "source"
    samples_by_key = {}
    artifact_by_key = {}
    for item in run_records:
        output = settings.state_root / item["output_directory"]
        config = json.loads((output / "config.json").read_text(encoding="utf-8"))
        index = json.loads((output / "artifacts.json").read_text(encoding="utf-8"))
        for sample in config["samples"]:
            key = sample["sample_key"]
            samples_by_key[key] = {field: sample[field] for field in
                                   ("sample_key", "sample_id", "condition", "eligible_metrics",
                                    "infrared", "visible") if field in sample}
            artifact_by_key[key] = output / index[key]["artifacts"]["fused_image"]["path"]

    with TemporaryDirectory(prefix="ivif-adafusion-reference-", dir=settings.state_root) as folder:
        reference = Path(folder) / "reference"
        reference.mkdir()
        shutil.copytree(original / "model", reference / "model")
        shutil.copyfile(original / "test.py", reference / "original_test.py")
        template = Path(__file__).resolve().parents[1] / "examples/model_packages/adafusion/reference_adapter.py"
        shutil.copyfile(template, reference / "reference_adapter.py")
        result_dir = Path(folder) / "output"
        generated = infer_model(
            reference, "reference_adapter.py", resolve_runtime_image(settings.cuda_image),
            settings.data_root, weight, result_dir,
            {"device": device, "seed": seed, "samples": list(samples_by_key.values()),
             "artifacts": ["fused_image"], "weight_sha256": file_digest(weight)},
        )
        if any("error" in item for item in generated["samples"]):
            raise RuntimeError(f"Reference adapter failed: {generated['samples']}")
        differences = []
        for item in generated["samples"]:
            key = item["sample_key"]
            with Image.open(result_dir / item["artifacts"]["fused_image"]) as reference_image, \
                    Image.open(artifact_by_key[key]) as actual_image:
                difference = ImageChops.difference(reference_image.convert("RGB"), actual_image.convert("RGB"))
                maximum = max(value for _, value in difference.getextrema())
            differences.append({"sample_key": key, "max_pixel_difference": maximum})
        return {"sample_count": len(differences),
                "pixel_exact_count": sum(item["max_pixel_difference"] == 0 for item in differences),
                "max_pixel_difference": max((item["max_pixel_difference"] for item in differences), default=0),
                "samples": differences}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-package", required=True,
                        help="Model-root-relative source package containing manifest.json and source/")
    parser.add_argument("--name", default="AdaFusion")
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--dataset", action="append", choices=tuple(CASES),
                        help="Repeat to narrow the acceptance; defaults to all non-MTFusion datasets")
    parser.add_argument("--downstream-package", action="append", default=[], metavar="DATASET=PACKAGE")
    parser.add_argument("--report", type=Path, help="JSON report path; defaults under the isolated state root")
    parser.add_argument("--skip-reference", action="store_true",
                        help="Skip exact pixel comparison against the source test.py wrapper")
    args = parser.parse_args()

    settings = Settings.from_env()
    settings.state_root.mkdir(parents=True, exist_ok=True)
    source_package = settings.model_root / args.source_package
    manifest_path = source_package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_root = source_package / "source"
    weight_relative = manifest["weight"]
    weight = source_root / weight_relative
    if not weight.is_file():
        raise FileNotFoundError(f"The declared source checkpoint is missing: {weight_relative}")
    training = manifest.get("training")
    client = create_app(settings).test_client()
    datasets = args.dataset or list(CASES)
    downstream_packages = parse_package_map(args.downstream_package)
    default_bindings = {}
    for dataset in datasets:
        task = next((case.get("task") for case in CASES[dataset] if case.get("task")), None)
        if not task:
            continue
        package_name = downstream_packages.get(dataset)
        if package_name is None:
            candidates = []
            for package in settings.model_root.iterdir():
                protocol_path = package / "protocol.json"
                if not package.is_dir() or not protocol_path.is_file():
                    continue
                protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
                if protocol.get("dataset_id") == dataset and DOWNSTREAM_ARTIFACTS[task] in protocol.get("artifacts", []):
                    candidates.append(package.name)
            if len(candidates) != 1:
                raise ValueError(f"Pass --downstream-package {dataset}=NAME; compatible packages: {candidates}")
            package_name = candidates[0]
        default_bindings[dataset] = {task: register_downstream(settings, client, dataset, package_name)}
    if default_bindings:
        binding_path = default_bindings_path(settings)
        binding_path.parent.mkdir(parents=True, exist_ok=True)
        binding_path.write_text(json.dumps(default_bindings, indent=2), encoding="utf-8")

    # Exercise the public importer and the isolated worker gate. Generated packages
    # cannot be registered through /api/model-packages by design.
    fusion_iqa_metrics = sorted(metric for metric, spec in METRICS.items()
                                if spec.family in {"fusion", "iqa"})
    smoke = []
    for dataset in datasets:
        for case in CASES[dataset]:
            # The public AI-import API intentionally caps one acceptance job at
            # five validation ranges. Any remaining non-task ranges are run as
            # ordinary public evaluation requests after the adapter is accepted.
            if len(smoke) >= 5:
                continue
            smoke.append({"dataset_id": dataset, "scope": case["scope"],
                          "condition": case.get("condition"), "sample_ids": case["sample_ids"],
                          "metrics": fusion_iqa_metrics if dataset != "ddl-12" else
                          sorted(metric for metric, spec in METRICS.items() if spec.family == "iqa"),
                          "device": args.device, "task_mode": "auto"})
    os.environ["IVIF_ALGORITHM_INBOX"] = str(source_package.resolve())
    import_payload = {
        "name": args.name,
        "folder": "source",
        "weight": weight_relative,
        "training": training,
        "notes": (f"原测试入口为 test.py；主权重相对源码根目录位于 {weight_relative}。"
                  "训练数据声明以单独提交的结构化 training 字段为准，请从源码核实推理流程。"
                  "评测协议为每个样本提供 seed；若源码在 eval() 下仍执行随机算子，请在该样本前向前设置对应随机数生成器，保留随机算子的分布与调用顺序。"),
        "smoke": smoke,
    }
    import_job = require(client.post("/api/algorithm-imports", json=import_payload), 202)
    import_id = import_job["id"]
    print(json.dumps({"stage": "deepseek_import", "import_id": import_id,
                      "device": args.device, "smoke_ranges": len(smoke)}, ensure_ascii=False), flush=True)
    subprocess.run([sys.executable, "-B", "-m", "evaluation.worker", "--once"], check=True)
    imported = require(client.get(f"/api/algorithm-imports/{import_id}"), 200)
    import_result = imported.get("result") or {}
    attempts = [{key: item.get(key) for key in ("attempt", "status", "stage", "error", "model_id")}
                for item in import_result.get("attempts", [])]
    if imported["status"] != "SUCCEEDED":
        report = {"status": "FAILED", "import_id": import_id,
                  "import_status": imported["status"], "attempts": attempts,
                  "import_error": import_result.get("error") or import_result.get("message")}
        report_path = args.report or settings.state_root / "acceptance" / "ai-adafusion-acceptance.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "FAILED", "import_id": import_id,
                          "attempts": attempts, "report": str(report_path)},
                         ensure_ascii=False), flush=True)
        raise SystemExit(1)

    fusion_id = import_result["model_id"]
    store_record = require(client.get("/api/model-packages"), 200)
    fusion_record = next(item for item in store_record["models"] if item["model_id"] == fusion_id)

    records = []
    # Import smoke already measured all fusion/IQA ranges. Here we exercise the
    # three cascade task protocols against the newly accepted AI package.
    evaluation_datasets = [dataset for dataset in datasets if dataset in {"m3fd", "fmb", "msrs", "llvip"}]
    for dataset in evaluation_datasets:
        for case in CASES[dataset]:
            allowed_families = {"fusion", "iqa"}
            if case.get("task"):
                allowed_families.add(case["task"])
            selected_metrics = sorted(metric for metric, spec in METRICS.items()
                                      if spec.family in allowed_families)
            request = {"model_id": fusion_id, "dataset_id": dataset, "scope": case["scope"],
                       "sample_ids": case["sample_ids"], "device": args.device,
                       "seed": args.seed, "purpose": "acceptance", "metrics": selected_metrics}
            if case.get("condition"):
                request["condition"] = case["condition"]
            if case.get("task"):
                request["task"] = case["task"]
                request["task_mode"] = "cascade"
            records.append(submit_and_validate(settings, client, request))

    smoked = {(item["dataset_id"], item["scope"], item.get("condition")) for item in smoke}
    post_import_ranges = []
    for dataset in datasets:
        for case in CASES[dataset]:
            marker = (dataset, case["scope"], case.get("condition"))
            if marker in smoked or case.get("task"):
                continue
            if dataset == "ddl-12":
                metrics = sorted(metric for metric, spec in METRICS.items() if spec.family == "iqa")
            else:
                metrics = sorted(metric for metric, spec in METRICS.items()
                                 if spec.family in {"fusion", "iqa"})
            request = {"model_id": fusion_id, "dataset_id": dataset, "scope": case["scope"],
                       "sample_ids": case["sample_ids"], "device": args.device,
                       "seed": args.seed, "purpose": "acceptance", "metrics": metrics}
            if case.get("condition"):
                request["condition"] = case["condition"]
            records.append(submit_and_validate(settings, client, request))
            post_import_ranges.append({"dataset_id": dataset, "scope": case["scope"],
                                       "condition": case.get("condition"),
                                       "sample_ids": case["sample_ids"]})

    report = {
        "status": "SUCCEEDED",
        "import_id": import_id,
        "import_attempts": attempts,
        "import_validations": (import_result.get("attempts", [])[-1].get("validations", [])
                               if import_result.get("attempts") else []),
        "model": {"model_id": fusion_id, "name": fusion_record["name"],
                  "package": fusion_record["package"], "code_sha256": fusion_record["code_sha256"],
                  "weight_sha256": fusion_record["weight_sha256"],
                  "training": fusion_record.get("training")},
        "device": args.device,
        "seed": args.seed,
        "import_smoke_ranges": smoke,
        "post_import_ranges": post_import_ranges,
        "datasets": records,
        "expected_fusion_iqa_rows": sum(item["fusion_iqa_rows_expected"] for item in records),
    }
    if not args.skip_reference:
        model_dir = settings.model_root / fusion_record["package"]
        weight = settings.model_root / fusion_record["weight"]
        report["author_reference"] = compare_to_author_source(
            settings, model_dir, weight, records, args.device, args.seed)
        if report["author_reference"]["max_pixel_difference"] != 0:
            report["status"] = "FAILED"
    report_path = args.report or settings.state_root / "acceptance" / "ai-adafusion-acceptance.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"status": report["status"], "report": str(report_path),
                      "fusion_iqa_rows": report["expected_fusion_iqa_rows"],
                      "runs": len(records), "reference": report.get("author_reference")},
                     ensure_ascii=False), flush=True)
    if report["status"] != "SUCCEEDED":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"AdaFusion acceptance failed: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        raise
