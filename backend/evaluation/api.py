"""Local Flask API for registering model packages and submitting evaluation runs."""

from importlib.metadata import PackageNotFoundError, version
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import os
import subprocess
import re
import sys
from uuid import uuid4
from functools import lru_cache

from flask import Flask, jsonify, request, send_file

from .asset_catalog import (algorithm_is_published, asset_catalog_blueprint,
                            dataset_is_published, ensure_algorithm_release)
from .auxiliary_assets import attach_auxiliary_inputs, load_input_auxiliary_manifest, stage_auxiliary_input
from .datasets import _digest
from .downstream import MissingDownstream, resolve_downstream, task_request
from .history import RunHistory, run_item
from .deployed_catalog import check_submission, deployed_catalog
from .metrics import METRICS, TASK_FAMILIES, iqa_resource_paths, probe_metrics
from .model_runner import (
    DOWNSTREAM_ARTIFACTS, MODEL_INPUTS, RunnerError, ai_sandbox_available, cuda_device_inventory,
    describe_model, probe_device,
    resolve_runtime_image, sample_seed,
)
from .run_inputs import (
    RunInputError, Settings, device_field, directory_digest, file_digest, load_manifest,
    package_paths, select_samples, stage_asset, stage_sample, text_field, verify_package,
)
from .run_plan import Provider, plan_artifacts
from .run_store import RunStore, models, previews, runs
from .review import Review
from .workbench import workbench_blueprint
from .fleet import (NODE_ID, NODE_LABEL, PRIMARY_NODE_ID, catalog_snapshot, fleet_blueprint,
                    gpu_uuid, node_identity, normalize_gpu_uuid)


PROTOCOL_VERSION = 3
MEAN_EXCLUSIONS = {"fmb": [13]}


@lru_cache(maxsize=4)
def _cuda_inventory(image):
    return cuda_device_inventory(image)


def _nvidia_telemetry():
    fields = "index,uuid,name,memory.used,memory.total,memory.free,utilization.gpu"
    query = ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"]

    def parse(text):
        result = []
        for row in csv.reader(io.StringIO(text)):
            if len(row) != 7:
                continue
            index, uuid, name, used, total, free, utilization = (item.strip() for item in row)
            def integer(value):
                try:
                    return int(value)
                except ValueError:
                    return None
            result.append({"physical_index": int(index), "gpu_uuid": normalize_gpu_uuid(uuid),
                           "name": name, "memory_used_mb": integer(used), "memory_total_mb": integer(total),
                           "memory_free_mb": integer(free), "utilization_percent": integer(utilization),
                           "telemetry_issue": None})
        return result

    issue = None
    try:
        completed = subprocess.run(query, capture_output=True, text=True, timeout=4, check=False)
        if completed.returncode == 0:
            return parse(completed.stdout), None
        issue = (completed.stderr or completed.stdout).strip()[-500:] or "nvidia-smi query failed"
    except (OSError, subprocess.TimeoutExpired) as error:
        issue = str(error)
    devices = []
    try:
        listed = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True,
                               timeout=4, check=False)
        for line in listed.stdout.splitlines():
            match = re.match(r"^GPU\s+(\d+):\s*(.*?)(?:\s+\(UUID:\s*(GPU-[^)]+)\))?\s*$", line)
            if match:
                devices.append((int(match.group(1)), match.group(2).strip(),
                                normalize_gpu_uuid(match.group(3))))
    except (OSError, subprocess.SubprocessError):
        devices = []

    def query_device(item):
        index, name, uuid = item
        try:
            completed = subprocess.run(["nvidia-smi", "-i", str(index), f"--query-gpu={fields}",
                                        "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                       timeout=4, check=False)
            found = parse(completed.stdout) if completed.returncode == 0 else []
            if found:
                return found
            error = (completed.stderr or completed.stdout).strip()[-500:] or "GPU telemetry is unavailable"
        except (OSError, subprocess.TimeoutExpired) as error:
            error = str(error)
        return [{"physical_index": index, "gpu_uuid": uuid, "name": name,
                 "memory_used_mb": None, "memory_total_mb": None, "memory_free_mb": None,
                 "utilization_percent": None, "telemetry_issue": error}]

    if devices:
        with ThreadPoolExecutor(max_workers=min(16, len(devices))) as pool:
            rows = [row for result in pool.map(query_device, devices) for row in result]
    else:
        rows = []
    return rows, issue


def library_versions(metric_ids):
    families = {METRICS[metric].family for metric in metric_ids}
    dependencies = ["Pillow"]
    if "fusion" in families:
        dependencies.extend(("numpy", "scipy", "scikit-image", "scikit-learn",
                             "opencv-python-headless", "opencv-python"))
    if "iqa" in families:
        dependencies.extend(("pyiqa", "torch", "torchvision"))
    if families & TASK_FAMILIES and "numpy" not in dependencies:
        dependencies.append("numpy")
    installed = {}
    for name in dependencies:
        try:
            installed[name] = version(name)
        except PackageNotFoundError:
            continue
    return installed


def _installed_version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def metrics_metadata(metric_ids):
    return [{
        "id": metric_id, "family": METRICS[metric_id].family,
        "inputs": list(METRICS[metric_id].inputs),
        "higher_better": METRICS[metric_id].higher_better,
        **({"aggregation": "dataset"} if METRICS[metric_id].family in TASK_FAMILIES else {}),
    } for metric_id in metric_ids]


def _normalize_fusion_capabilities(kind, capabilities):
    """Remove incidental dataset/task metadata from fusion-only adapters.

    Import agents sometimes copy the smoke dataset's class protocol into a
    fusion-only ``describe()`` context. Those labels do not constrain where a
    fused image can be evaluated. Preserve real multi-task contexts, but expose
    pure source-pair fusion packages as dataset-agnostic capabilities.
    """
    contexts = capabilities.get("contexts") if isinstance(capabilities, dict) else None
    if kind != "fusion" or not isinstance(contexts, list) or not contexts:
        return capabilities
    if all(set(item.get("inputs", [])) == MODEL_INPUTS
           and set(item.get("artifacts", [])) == {"fused_image"}
           for item in contexts if isinstance(item, dict)) and all(
               isinstance(item, dict) for item in contexts
           ):
        return {"inputs": ["visible", "infrared"], "artifacts": ["fused_image"]}
    return capabilities


def register_package(settings, data):
    from .training import training_declaration
    package = {
        "name": text_field(data.get("name"), "name"),
        "package": text_field(data.get("package"), "package"),
        "entry": text_field(data.get("entry"), "entry"),
        "weight": data.get("weight"),
    }
    if package["weight"] is not None:
        text_field(package["weight"], "weight")
    directory, weight = package_paths(settings, package)
    package["code_sha256"] = directory_digest(directory)
    package["weight_sha256"] = file_digest(weight) if weight is not None else None
    if "training" in data:
        package["training"] = training_declaration(data["training"], package["weight_sha256"])
    kind = data.get("kind", "fusion")
    if kind not in ("fusion", "preprocessor", *DOWNSTREAM_ARTIFACTS):
        raise RunInputError("kind must be fusion, preprocessor, detection or segmentation")
    downstream = kind in DOWNSTREAM_ARTIFACTS
    if downstream and weight is None:
        raise RunInputError("A downstream model package requires a checkpoint")
    runtime = settings.runtime_images(kind) if downstream or kind == "preprocessor" else {
        "cpu": settings.cpu_image, "cuda": settings.cuda_image,
    }
    probe_image = resolve_runtime_image(runtime["cpu"])
    package["runtime"] = {**runtime, "description_image": probe_image}
    options = {"weight": weight} if downstream else {}
    package["capabilities"] = describe_model(directory, package["entry"], probe_image, "cpu", **options)
    package["capabilities"] = _normalize_fusion_capabilities(kind, package["capabilities"])
    capabilities = package["capabilities"]
    if downstream:
        contexts = capabilities.get("contexts", [])
        if not contexts or any(context["inputs"] != ["fused_image"]
                               or context["artifacts"] != [DOWNSTREAM_ARTIFACTS[kind]]
                               for context in contexts):
            raise RunInputError(f"A {kind} package must declare fused_image input and its task output")
        package["kind"] = kind
    elif kind == "preprocessor":
        contexts = capabilities.get("contexts", [capabilities])
        modalities = []
        for item in contexts:
            inputs, artifacts = item.get("inputs", []), item.get("artifacts", [])
            if len(inputs) != 1 or inputs[0] not in MODEL_INPUTS or artifacts != ["enhanced_" + inputs[0]]:
                raise RunInputError("A preprocessor must transform one source modality into its enhanced image artifact")
            modalities.append(inputs[0])
        if not modalities or len(set(modalities)) != len(modalities):
            raise RunInputError("A preprocessor must transform one source modality into its enhanced image artifact")
        dataset_id = text_field(data.get("preprocessor_dataset_id"), "preprocessor_dataset_id")
        if re.fullmatch(r"[a-z0-9-]{1,60}", dataset_id) is None:
            raise RunInputError("preprocessor_dataset_id must be a canonical dataset ID")
        conditions = data.get("supported_conditions")
        if (not isinstance(conditions, list) or not conditions
                or any(not isinstance(item, str) or not item or len(item) > 100 for item in conditions)
                or len(set(conditions)) != len(conditions)):
            raise RunInputError("A preprocessor must declare distinct supported_conditions")
        package["kind"] = "preprocessor"
        package["preprocessor"] = {"dataset_id": dataset_id, "input": modalities[0],
                                   "artifact": "enhanced_" + modalities[0], "supported_conditions": conditions}
        if len(modalities) > 1:
            mapping = data.get("condition_inputs")
            if (not isinstance(mapping, dict) or set(mapping) != set(conditions)
                    or any(value not in modalities for value in mapping.values())):
                raise RunInputError("A multi-modality preprocessor must map each condition to a supported input")
            package["preprocessor"].update(inputs=modalities, condition_inputs=mapping)
    elif not any("fused_image" in candidate["artifacts"] and "fused_image" not in candidate["inputs"]
               for candidate in capabilities.get("contexts", [capabilities])):
        raise RunInputError("A model package must produce fused_image")
    verify_package(settings, package)
    return package


def _chosen_metrics(manifest, data):
    eligible = {metric for metric, spec in METRICS.items()
                if spec.family in manifest["protocol"]["allowed_metrics"]}
    selected = data.get("metrics")
    if selected is None:
        return [key for key in METRICS if key in eligible]
    if (not isinstance(selected, list) or not selected
            or not all(isinstance(metric, str) for metric in selected)
            or len(selected) != len(set(selected))):
        raise RunInputError("metrics must contain distinct metric identifiers")
    invalid = [metric for metric in selected if metric not in eligible]
    if invalid:
        if set(invalid) & {"count", "counting", "crowd_count", "mae", "rmse", "game", "game0"}:
            raise RunInputError("Crowd counting is reserved and cannot be submitted")
        raise RunInputError(f"Metrics unavailable for this dataset: {', '.join(invalid)}")
    return selected


def _compatible_contexts(capabilities, manifest):
    return [item for item in capabilities.get("contexts", [])
            if item["dataset_id"] == manifest["dataset_id"]
            and item["classes"] == manifest["protocol"]["classes"]]


def _prepare_samples(settings, manifest, samples, inputs, has_task, seed):
    auxiliary_names = sorted(set(inputs) - MODEL_INPUTS)
    auxiliary = None
    if auxiliary_names:
        if any(settings.auxiliary_for(name) is None for name in auxiliary_names):
            raise RunInputError("IVIF_AUX_ROOT is required for inputs: " + ", ".join(auxiliary_names))
        auxiliary = load_input_auxiliary_manifest(settings.auxiliary_root, manifest, auxiliary_names,
                                                settings.segmif_auxiliary_root)
    for sample in samples:
        stage_sample(settings.data_root, sample)
        if has_task:
            stage_asset(settings.data_root, sample, "label")
        else:
            sample.pop("label", None)
        if auxiliary:
            assets = attach_auxiliary_inputs(auxiliary, sample, auxiliary_names)
            for name, asset in assets.items():
                stage_auxiliary_input(settings.auxiliary_for(name), name, asset)
            sample.update(assets)
            sample["reference_order"] = auxiliary["samples"][sample["sample_key"]]["reference_order"]
        sample["seed"] = sample_seed(seed, sample["sample_key"])
    if auxiliary:
        samples.sort(key=lambda sample: (sample["reference_order"] is None,
                                         sample["reference_order"], sample["sample_key"]))
    return auxiliary["manifest_sha256"] if auxiliary else None


def preview_run(settings, store, data):
    from .training import with_configured_training
    model_id = text_field(data.get("model_id"), "model_id")
    model = store.get(models, model_id)
    if model is None:
        raise RunInputError("Unknown model_id")
    if not algorithm_is_published(store, model_id):
        raise RunInputError("算法版本已下架，不能用于新评测")
    dataset_id = data.get("dataset_id")
    if not dataset_is_published(settings, store, dataset_id):
        raise RunInputError("数据集版本未发布或不可用")
    manifest = load_manifest(settings, dataset_id)
    available = deployed_catalog(manifest)
    scope = text_field(data.get("scope", available["default_scope"]), "scope")
    condition = data.get("condition")
    if condition is not None:
        text_field(condition, "condition")
    device = device_field(data.get("device", "cpu"))
    seed = data.get("seed", 0)
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise RunInputError("seed must be an integer between 0 and 2^63-1")
    purpose = data.get("purpose", "evaluation")
    if not isinstance(purpose, str) or purpose not in {"evaluation", "acceptance"}:
        raise RunInputError("purpose must be evaluation or acceptance")
    package = with_configured_training(model["package"])
    if package.get("kind") in DOWNSTREAM_ARTIFACTS or package.get("kind") == "preprocessor":
        raise RunInputError("model_id must identify a fusion package")
    verify_package(settings, package)

    preprocessor = None
    preprocessor_id = data.get("preprocessor_model_id")
    if preprocessor_id:
        preprocessor_id = text_field(preprocessor_id, "preprocessor_model_id")
        preprocessor_record = store.get(models, preprocessor_id)
        if preprocessor_record is None or not algorithm_is_published(store, preprocessor_id):
            raise RunInputError("Unknown or unpublished preprocessor_model_id")
        preprocessor_package = with_configured_training(preprocessor_record["package"])
        compatibility = preprocessor_package.get("preprocessor") or {}
        if preprocessor_package.get("kind") != "preprocessor":
            raise RunInputError("Selected model is not a registered preprocessor")
        if manifest["dataset_id"] != compatibility.get("dataset_id"):
            raise RunInputError("Selected preprocessor does not support this dataset")
        if (not condition and not compatibility.get("condition_inputs")) or (
                condition and condition not in compatibility.get("supported_conditions", [])):
            raise RunInputError("Selected preprocessor requires one explicitly selected supported degradation condition")
        verify_package(settings, preprocessor_package)
        preprocessor = {
            "model_id": preprocessor_id, "model": preprocessor_package,
            "image": resolve_runtime_image(preprocessor_package["runtime"][
                "cpu" if device == "cpu" else "cuda"]),
            "dataset_id": compatibility["dataset_id"], "condition": condition,
            "input": compatibility["input"], "artifact": compatibility["artifact"],
        }
        if compatibility.get("condition_inputs"):
            choice = data.get("preprocessor_input", "auto")
            if choice not in ["auto", *compatibility["inputs"]]:
                raise RunInputError("Unsupported preprocessor input modality")
            preprocessor.update(input=choice, artifact=None, condition_inputs=compatibility["condition_inputs"])

    capabilities = package["capabilities"]
    contexts = _compatible_contexts(capabilities, manifest)
    selected = _chosen_metrics(available, data)
    selection_mode = data.get("selection_mode")
    if selection_mode is None:
        samples = select_samples(available, scope, condition, data.get("sample_ids"))
    elif selection_mode == "all":
        samples = select_samples(available, scope, condition)
    elif selection_mode == "selected":
        if data.get("sample_keys") is None and data.get("sample_ids") is None:
            raise RunInputError("sample_keys are required when selection_mode is selected")
        samples = select_samples(
            available, scope, condition, data.get("sample_ids"),
            sample_keys=data.get("sample_keys"),
        )
    else:
        raise RunInputError("selection_mode must be all or selected")
    if preprocessor and preprocessor.get("condition_inputs"):
        mapping = preprocessor["condition_inputs"]
        conditions = {sample["condition"] for sample in samples}
        if not conditions <= set(mapping):
            raise RunInputError("Selected samples contain an unsupported degradation condition")
        preprocessor["input_by_condition"] = {
            key: mapping[key] if preprocessor["input"] == "auto" else preprocessor["input"]
            for key in sorted(conditions)
        }
    task_ids = [key for key in selected if METRICS[key].family in TASK_FAMILIES]
    task = next((family for family in available["protocol"]["allowed_metrics"]
                 if family in TASK_FAMILIES), None)
    mode, override = task_request(data, task)
    contexts = [item for item in contexts if "fused_image" in item["artifacts"]
                and "fused_image" not in item["inputs"]]
    if not contexts and "contexts" in capabilities:
        raise RunInputError(f"No native context compatible with {manifest['dataset_id']} and its ordered classes "
                            "can produce fused_image")
    artifact = DOWNSTREAM_ARTIFACTS.get(task)
    native_context = next((item for item in contexts if artifact in item["artifacts"]), None)
    context = native_context or next(iter(contexts), None)
    cascade = None
    skipped = {}
    if task_ids and (mode == "cascade" or override is not None or native_context is None):
        try:
            if mode == "native":
                raise MissingDownstream(f"No compatible native {task} context")
            cascade = resolve_downstream(settings, store, manifest, task, override, device)
        except MissingDownstream as error:
            if data.get("metrics") is not None or mode != "auto" or override is not None:
                return None, {key: str(error) for key in task_ids}
            skipped = {key: str(error) for key in task_ids}
            selected = [key for key in selected if key not in skipped]
    description = context or capabilities
    native_artifacts = tuple(item for item in description["artifacts"]
                             if item == "fused_image" or (native_context and not cascade))
    native = Provider(model_id, native_artifacts, tuple(description["inputs"]))
    providers = [native]
    if cascade:
        providers.append(Provider(cascade["model_id"], (artifact,), ("fused_image",)))
    required = [artifact for item in selected for artifact in METRICS[item].inputs]
    plan = plan_artifacts(required, providers, sources=MODEL_INPUTS | set(native.inputs))
    has_task = any(METRICS[item].family in TASK_FAMILIES for item in selected)
    auxiliary_sha = _prepare_samples(settings, manifest, samples, native.inputs, has_task, seed)
    unavailable = probe_metrics(selected, device, cache_dir=settings.iqa_cache)
    if unavailable:
        return None, unavailable
    image = resolve_runtime_image(package["runtime"]["cpu" if device == "cpu" else "cuda"])
    if device == "cpu" and image != package["runtime"]["description_image"]:
        raise RunInputError("The CPU model runtime changed. Register the model again.")
    probe_device(image, device)
    cache = settings.iqa_cache.resolve()
    iqa_assets = {
        metric: {path.relative_to(cache).as_posix(): file_digest(path)
                 for path in iqa_resource_paths(metric, cache)}
        for metric in selected if METRICS[metric].family == "iqa"
    }
    if cascade:
        cascade = cascade | {"model": with_configured_training(cascade["model"])}
    return {
        "protocol_version": PROTOCOL_VERSION, "purpose": purpose, "scope": scope, "condition": condition,
        "dataset_id": manifest["dataset_id"], "dataset_version": manifest["dataset_version"],
        "manifest_sha256": manifest["manifest_sha256"], "model_id": model_id, "model": package,
        "device": device, "image": image, "seed": seed, "samples": samples,
        "metrics": metrics_metadata(selected), "metric_runtime": library_versions(selected), "plan": plan,
        "iqa_assets": iqa_assets,
        "context": context, "preprocessor": preprocessor,
        "downstream": cascade, "skipped_metrics": skipped,
        "task_protocol": {
            "classes": manifest["protocol"]["classes"], "ignore_ids": manifest["protocol"]["ignore_ids"],
            "exclude_from_mean": MEAN_EXCLUSIONS.get(manifest["dataset_id"], []),
            **({
                "source": "cascade", "weight_source": cascade["weight_source"],
                "model_id": cascade["model_id"], "weight_sha256": cascade["model"]["weight_sha256"],
                "config_sha256": cascade["model"]["code_sha256"],
                "image": cascade["image"], "device": device,
            } if cascade else {"source": "native", "weight_sha256": package["weight_sha256"]}),
        } if has_task else None,
        "auxiliary_manifest_sha256": auxiliary_sha,
    }, {}


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RunInputError("Expected a JSON object")
    return data


def create_app(settings=None):
    from .ai_jobs import ai_blueprint
    settings = settings or Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    history = RunHistory(store, settings.state_root, settings.history_sources)
    app = Flask(__name__, static_folder=None)
    app.register_blueprint(workbench_blueprint(settings, history, store))
    app.register_blueprint(ai_blueprint(settings, store, history))
    app.register_blueprint(asset_catalog_blueprint(settings, store, history))
    app.register_blueprint(fleet_blueprint(store))

    @app.errorhandler(ValueError)
    @app.errorhandler(RunnerError)
    @app.errorhandler(OSError)
    def invalid(error):
        return jsonify(error=str(error)), 422

    @app.get("/api/metrics")
    def metrics():
        return jsonify(metrics=metrics_metadata(METRICS))

    @app.get("/api/devices")
    def devices():
        available = [{"device": "cpu", "name": "CPU"}]
        healthy, failed, issue = [], [], None
        try:
            image = resolve_runtime_image(settings.cuda_image)
            inventory = _cuda_inventory(image)
            healthy, failed = inventory["healthy"], inventory["failed"]
        except RunnerError as error:
            issue = str(error)
        captured_at = datetime.now(timezone.utc).isoformat()
        telemetry, telemetry_issue = _nvidia_telemetry()
        queued = store.device_queue_counts()
        min_free = max(1024, int(os.getenv("IVIF_GPU_MIN_FREE_MB", "8192")))
        excluded = {uuid for value in os.getenv("IVIF_GPU_EXCLUDED_UUIDS", "").split(",")
                    if (uuid := normalize_gpu_uuid(value)) is not None}
        physical_by_uuid = {normalize_gpu_uuid(row.get("gpu_uuid")): row for row in telemetry
                            if normalize_gpu_uuid(row.get("gpu_uuid"))}
        mapped_uuids = set()
        gpu_rows = []
        for item in healthy + failed:
            device = item["device"]
            match = re.fullmatch(r"cuda:(0|[1-9][0-9]*)", device)
            cuda_index = int(match.group(1)) if match else None
            uuid = normalize_gpu_uuid(item.get("gpu_uuid"))
            physical = physical_by_uuid.get(uuid)
            if physical and uuid:
                mapped_uuids.add(uuid)
            row = {
                "device": device, "index": cuda_index,
                "physical_index": physical.get("physical_index") if physical else None,
                "gpu_uuid": uuid,
                "name": (physical.get("name") if physical else None) or item.get("name") or "",
                "memory_used_mb": physical.get("memory_used_mb") if physical else None,
                "memory_total_mb": physical.get("memory_total_mb") if physical else None,
                "memory_free_mb": physical.get("memory_free_mb") if physical else None,
                "utilization_percent": physical.get("utilization_percent") if physical else None,
                "telemetry_issue": (physical.get("telemetry_issue") if physical else None)
                or ("CUDA UUID is missing" if not uuid else "No nvidia-smi match for CUDA UUID" if not physical else None),
            }
            counts = queued.get(device, {"queued_runs": 0, "running_runs": 0})
            row.update(counts)
            row["cuda_healthy"] = item in healthy
            row["error"] = item.get("error") or row.get("telemetry_issue")
            if uuid in excluded or not row["cuda_healthy"] or row.get("telemetry_issue"):
                row["status"] = "unavailable"
            elif row.get("memory_free_mb") is None:
                row["status"] = "unknown"
            elif counts["running_runs"]:
                row["status"] = "running"
            elif row["memory_free_mb"] < min_free:
                row["status"] = "busy"
            elif counts["queued_runs"]:
                row["status"] = "queued"
            else:
                row["status"] = "available"
            row["recommendable"] = row["status"] in {"available", "queued"}
            gpu_rows.append(row)
        for physical in telemetry:
            uuid = normalize_gpu_uuid(physical.get("gpu_uuid"))
            if uuid and uuid in mapped_uuids:
                continue
            index = physical.get("physical_index")
            device = f"physical:{index}" if isinstance(index, int) else "physical:unknown"
            gpu_rows.append({
                **physical, "device": device, "index": index, "physical_index": index,
                "queued_runs": 0, "running_runs": 0, "cuda_healthy": False,
                "error": physical.get("telemetry_issue") or "GPU is not visible to this PyTorch runtime",
                "status": "unavailable", "recommendable": False,
            })
        available.extend({key: item.get(key) for key in ("device", "name", "gpu_uuid")}
                         for item in healthy)
        runtime = {"python": sys.version.split()[0]}
        for package in ("torch", "pyiqa", "ultralytics", "mmcv"):
            package_version = _installed_version(package)
            if package_version:
                runtime[package] = package_version
        try:
            digest = catalog_snapshot(store)["digest"]
        except Exception as error:
            digest = None
            issue = issue or f"Catalog digest unavailable: {error}"
        return jsonify(node=node_identity(), primary_node_id=PRIMARY_NODE_ID, devices=available,
                       gpu_issue=issue, capabilities={"runner_mode": os.getenv("IVIF_RUNNER_MODE", "docker"),
                                                      "ai_sandbox": ai_sandbox_available()},
                       runtime=runtime, catalog_digest=digest,
                       gpu_telemetry={"scope": NODE_ID, "captured_at": captured_at,
                                      "devices": gpu_rows, "issue": telemetry_issue,
                                      "minimum_free_memory_mb": min_free})

    @app.get("/api/health/live")
    def live():
        return jsonify(status="live")

    @app.get("/api/health/ready")
    def ready():
        checks = {
            "data_root": settings.data_root.is_dir(),
            "catalog_root": settings.catalog_root.is_dir(),
            "model_root": settings.model_root.is_dir(),
            "state_root": settings.state_root.is_dir(),
        }
        return jsonify(status="ready" if all(checks.values()) else "not_ready", checks=checks), (
            200 if all(checks.values()) else 503
        )

    @app.post("/api/model-packages")
    def register():
        data = _body()
        if any(isinstance(data.get(field), str) and data[field].split("/")[0].casefold() == "ai-generated"
               for field in ("package", "weight")):
            raise RunInputError("AI 模型包必须通过导入验证发布")
        package = register_package(settings, data)
        key = _digest(package)
        store.put(models, key, package=package)
        ensure_algorithm_release(store, key, package)
        return jsonify(model_id=key, **package), 201

    @app.post("/api/runs/preview")
    def preview():
        from .training import training_facts
        data = _body()
        requested_device = data.get("device", "cpu")
        if isinstance(requested_device, str) and re.fullmatch(r"cuda:(0|[1-9][0-9]*)", requested_device):
            requested_uuid = gpu_uuid(requested_device)
            if not requested_uuid:
                return jsonify(error="Selected GPU is no longer reachable on this node",
                               device=requested_device), 409
            excluded_uuids = {uuid for value in os.getenv("IVIF_GPU_EXCLUDED_UUIDS", "").split(",")
                              if (uuid := normalize_gpu_uuid(value)) is not None}
            if requested_uuid in excluded_uuids:
                return jsonify(error="Selected GPU is excluded by this node's health configuration",
                               device=requested_device, gpu_uuid=requested_uuid), 409
        snapshot, unavailable = preview_run(settings, store, data)
        if snapshot is None:
            manifest = load_manifest(settings, data.get("dataset_id"))
            available = [key for key in _chosen_metrics(manifest, {"metrics": None})
                         if key not in unavailable and METRICS[key].family not in TASK_FAMILIES]
            return jsonify(error="Requested metrics are unavailable", unavailable=unavailable,
                           available_metrics=available), 422
        snapshot["execution_node"] = node_identity() | {
            "gpu_uuid": gpu_uuid(snapshot["device"]),
            "runtime": {"python": sys.version.split()[0],
                        **({"torch": version("torch")} if _installed_version("torch") else {})},
        }
        excluded_uuids = {uuid for value in os.getenv("IVIF_GPU_EXCLUDED_UUIDS", "").split(",")
                           if (uuid := normalize_gpu_uuid(value)) is not None}
        if snapshot["execution_node"]["gpu_uuid"] in excluded_uuids:
            return jsonify(error="Selected GPU is excluded by this node's health configuration"), 409
        if snapshot["device"].startswith("cuda:") and not snapshot["execution_node"]["gpu_uuid"]:
            return jsonify(error="Selected GPU is no longer reachable on this node"), 409
        key = _digest(snapshot)
        store.put(previews, key, snapshot=snapshot)
        return jsonify(
            preview_id=key, planned_count=len(snapshot["samples"]), plan=snapshot["plan"],
            metrics=snapshot["metrics"], device=snapshot["device"], scope=snapshot["scope"],
            node=snapshot["execution_node"],
            condition=snapshot["condition"], manifest_sha256=snapshot["manifest_sha256"],
            context=snapshot["context"], task_protocol=snapshot["task_protocol"],
            preprocessor=({"model_id": snapshot["preprocessor"]["model_id"],
                           "condition": snapshot["preprocessor"]["condition"],
                           **({"input": snapshot["preprocessor"]["input"],
                               "input_by_condition": snapshot["preprocessor"]["input_by_condition"]}
                              if "input_by_condition" in snapshot["preprocessor"] else {})}
                          if snapshot.get("preprocessor") else None),
            training=training_facts(snapshot),
            skipped_metrics=snapshot["skipped_metrics"],
            auxiliary_manifest_sha256=snapshot["auxiliary_manifest_sha256"],
        )

    @app.post("/api/runs")
    def submit():
        preview_id = text_field(_body().get("preview_id"), "preview_id")
        request_key = text_field(request.headers.get("Idempotency-Key"), "Idempotency-Key")
        record = store.by_request(request_key)
        if record is None:
            frozen = store.get(previews, preview_id)
            if frozen is None:
                raise RunInputError("Unknown preview_id")
            snapshot = frozen["snapshot"]
            if not algorithm_is_published(store, snapshot["model_id"]):
                raise RunInputError("算法版本已下架，不能提交新评测")
            if not dataset_is_published(settings, store, snapshot["dataset_id"]):
                raise RunInputError("数据集版本已下架或不可用")
            manifest = load_manifest(settings, snapshot["dataset_id"])
            if manifest["manifest_sha256"] != snapshot["manifest_sha256"]:
                raise RunInputError("Dataset manifest changed after preview")
            check_submission(manifest, snapshot)
            verify_package(settings, snapshot["model"])
            if snapshot.get("preprocessor"):
                if not algorithm_is_published(store, snapshot["preprocessor"]["model_id"]):
                    raise RunInputError("预处理器版本已下架，不能提交新评测")
                verify_package(settings, snapshot["preprocessor"]["model"])
            if snapshot.get("downstream"):
                verify_package(settings, snapshot["downstream"]["model"])
            record = store.submit(uuid4().hex, request_key, frozen)
        if record["preview_id"] != preview_id:
            return jsonify(error="Idempotency-Key was used for a different preview"), 409
        return jsonify(run_id=record["id"], status=record["status"]), 202

    @app.post("/api/runs/<run_id>/cancel")
    def cancel(run_id):
        record = store.get(runs, run_id)
        if record is None:
            return jsonify(error="Unknown run"), 404
        if store.cancel_queued(run_id):
            return jsonify(run_id=run_id, status="CANCELLED")
        if record["status"] != "QUEUED":
            return jsonify(error="Only queued runs can be cancelled", status=record["status"]), 409
        return jsonify(error="Run could not be cancelled"), 409

    @app.get("/api/runs/<run_id>")
    def status(run_id):
        source = request.args.get("source", "main")
        record = history.get(source, run_id)
        if record is None:
            return jsonify(error="Unknown run"), 404
        return jsonify(run_item(source, record) | {"node_id": NODE_ID,
                           "node_label": NODE_LABEL,
                           "execution_node": record.get("snapshot", {}).get("execution_node")})

    @app.get("/api/runs/<run_id>/csv/<name>")
    def download(run_id, name):
        path = Review(settings, history, request.args.get("source", "main"), run_id).csv_path(name)
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="text/csv")

    return app
