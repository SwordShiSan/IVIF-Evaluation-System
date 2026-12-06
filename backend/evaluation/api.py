"""Local Flask API for registering model packages and submitting evaluation runs."""

from importlib.metadata import PackageNotFoundError, version
from datetime import datetime, timezone
import csv
import io
import subprocess
from uuid import uuid4

from flask import Flask, jsonify, request, send_file

from .auxiliary_assets import attach_auxiliary_inputs, load_auxiliary_manifest, stage_auxiliary_input
from .datasets import _digest
from .downstream import MissingDownstream, resolve_downstream, task_request
from .history import RunHistory, run_item
from .deployed_catalog import check_submission, deployed_catalog
from .metrics import METRICS, TASK_FAMILIES, iqa_resource_paths, probe_metrics
from .model_runner import (
    DOWNSTREAM_ARTIFACTS, MODEL_INPUTS, RunnerError, available_cuda_devices, describe_model, probe_device,
    resolve_runtime_image, sample_seed,
)
from .run_inputs import (
    RunInputError, Settings, device_field, directory_digest, file_digest, load_manifest,
    package_paths, select_samples, stage_asset, stage_sample, text_field, verify_package,
)
from .run_plan import Provider, plan_artifacts
from .run_store import RunStore, models, previews
from .review import Review
from .workbench import workbench_blueprint


PROTOCOL_VERSION = 3
MEAN_EXCLUSIONS = {"fmb": [13]}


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


def metrics_metadata(metric_ids):
    return [{
        "id": metric_id, "family": METRICS[metric_id].family,
        "inputs": list(METRICS[metric_id].inputs),
        "higher_better": METRICS[metric_id].higher_better,
        **({"aggregation": "dataset"} if METRICS[metric_id].family in TASK_FAMILIES else {}),
    } for metric_id in metric_ids]


def register_package(settings, data):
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
    kind = data.get("kind", "fusion")
    if kind not in ("fusion", *DOWNSTREAM_ARTIFACTS):
        raise RunInputError("kind must be fusion, detection or segmentation")
    downstream = kind != "fusion"
    if downstream and weight is None:
        raise RunInputError("A downstream model package requires a checkpoint")
    runtime = settings.runtime_images(kind) if downstream else {
        "cpu": settings.cpu_image, "cuda": settings.cuda_image,
    }
    probe_image = resolve_runtime_image(runtime["cpu"])
    package["runtime"] = {**runtime, "description_image": probe_image}
    options = {"weight": weight} if downstream else {}
    package["capabilities"] = describe_model(directory, package["entry"], probe_image, "cpu", **options)
    capabilities = package["capabilities"]
    if downstream:
        contexts = capabilities.get("contexts", [])
        if not contexts or any(context["inputs"] != ["fused_image"]
                               or context["artifacts"] != [DOWNSTREAM_ARTIFACTS[kind]]
                               for context in contexts):
            raise RunInputError(f"A {kind} package must declare fused_image input and its task output")
        package["kind"] = kind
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
        if settings.auxiliary_root is None:
            raise RunInputError("IVIF_AUX_ROOT is required for inputs: " + ", ".join(auxiliary_names))
        auxiliary = load_auxiliary_manifest(settings.auxiliary_root, manifest)
    for sample in samples:
        stage_sample(settings.data_root, sample)
        if has_task:
            stage_asset(settings.data_root, sample, "label")
        else:
            sample.pop("label", None)
        if auxiliary:
            assets = attach_auxiliary_inputs(auxiliary, sample, auxiliary_names)
            for name, asset in assets.items():
                stage_auxiliary_input(settings.auxiliary_root, name, asset)
            sample.update(assets)
            sample["reference_order"] = auxiliary["samples"][sample["sample_key"]]["reference_order"]
        sample["seed"] = sample_seed(seed, sample["sample_key"])
    if auxiliary:
        samples.sort(key=lambda sample: (sample["reference_order"] is None,
                                         sample["reference_order"], sample["sample_key"]))
    return auxiliary["manifest_sha256"] if auxiliary else None


def preview_run(settings, store, data):
    model_id = text_field(data.get("model_id"), "model_id")
    model = store.get(models, model_id)
    if model is None:
        raise RunInputError("Unknown model_id")
    manifest = load_manifest(settings, data.get("dataset_id"))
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
    package = model["package"]
    if package.get("kind") in DOWNSTREAM_ARTIFACTS:
        raise RunInputError("model_id must identify a fusion package")
    verify_package(settings, package)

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
    return {
        "protocol_version": PROTOCOL_VERSION, "purpose": purpose, "scope": scope, "condition": condition,
        "dataset_id": manifest["dataset_id"], "dataset_version": manifest["dataset_version"],
        "manifest_sha256": manifest["manifest_sha256"], "model_id": model_id, "model": package,
        "device": device, "image": image, "seed": seed, "samples": samples,
        "metrics": metrics_metadata(selected), "metric_runtime": library_versions(selected), "plan": plan,
        "iqa_assets": iqa_assets,
        "context": context,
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
    settings = settings or Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    history = RunHistory(store, settings.state_root, settings.history_sources)
    app = Flask(__name__, static_folder=None)
    app.register_blueprint(workbench_blueprint(settings, history))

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
        issue = None
        try:
            image = resolve_runtime_image(settings.cuda_image)
            available.extend(available_cuda_devices(image))
        except RunnerError as error:
            issue = str(error)
        captured_at = datetime.now(timezone.utc).isoformat()
        telemetry, telemetry_issue = [], None
        try:
            completed = subprocess.run(
                ["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3, check=False,
            )
            if completed.returncode:
                telemetry_issue = (completed.stderr or completed.stdout).strip()[-500:] or "nvidia-smi failed"
            else:
                for row in csv.reader(io.StringIO(completed.stdout)):
                    if len(row) != 5:
                        continue
                    index, name, used, total, utilization = (item.strip() for item in row)
                    def number_or_none(value):
                        try:
                            return int(value)
                        except ValueError:
                            return None
                    telemetry.append({"device": f"cuda:{index}", "name": name,
                                      "memory_used_mb": number_or_none(used), "memory_total_mb": number_or_none(total),
                                      "utilization_percent": number_or_none(utilization)})
        except (OSError, subprocess.TimeoutExpired, ValueError) as error:
            telemetry_issue = str(error)
        return jsonify(devices=available, gpu_issue=issue, gpu_telemetry={
            "scope": "shared-host", "captured_at": captured_at, "devices": telemetry,
            "issue": telemetry_issue,
        })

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
        package = register_package(settings, _body())
        key = _digest(package)
        store.put(models, key, package=package)
        return jsonify(model_id=key, **package), 201

    @app.post("/api/runs/preview")
    def preview():
        data = _body()
        snapshot, unavailable = preview_run(settings, store, data)
        if snapshot is None:
            manifest = load_manifest(settings, data.get("dataset_id"))
            available = [key for key in _chosen_metrics(manifest, {"metrics": None})
                         if key not in unavailable and METRICS[key].family not in TASK_FAMILIES]
            return jsonify(error="Requested metrics are unavailable", unavailable=unavailable,
                           available_metrics=available), 422
        key = _digest(snapshot)
        store.put(previews, key, snapshot=snapshot)
        return jsonify(
            preview_id=key, planned_count=len(snapshot["samples"]), plan=snapshot["plan"],
            metrics=snapshot["metrics"], device=snapshot["device"], scope=snapshot["scope"],
            condition=snapshot["condition"], manifest_sha256=snapshot["manifest_sha256"],
            context=snapshot["context"], task_protocol=snapshot["task_protocol"],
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
            manifest = load_manifest(settings, snapshot["dataset_id"])
            if manifest["manifest_sha256"] != snapshot["manifest_sha256"]:
                raise RunInputError("Dataset manifest changed after preview")
            check_submission(manifest, snapshot)
            verify_package(settings, snapshot["model"])
            if snapshot.get("downstream"):
                verify_package(settings, snapshot["downstream"]["model"])
            record = store.submit(uuid4().hex, request_key, frozen)
        if record["preview_id"] != preview_id:
            return jsonify(error="Idempotency-Key was used for a different preview"), 409
        return jsonify(run_id=record["id"], status=record["status"]), 202

    @app.get("/api/runs/<run_id>")
    def status(run_id):
        source = request.args.get("source", "main")
        record = history.get(source, run_id)
        if record is None:
            return jsonify(error="Unknown run"), 404
        return jsonify(run_item(source, record))

    @app.get("/api/runs/<run_id>/csv/<name>")
    def download(run_id, name):
        path = Review(settings, history, request.args.get("source", "main"), run_id).csv_path(name)
        return send_file(path, as_attachment=True, download_name=path.name, mimetype="text/csv")

    return app
