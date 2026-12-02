"""Local Flask API for registering model packages and submitting evaluation runs."""

from importlib.metadata import PackageNotFoundError, version
from uuid import uuid4

from flask import Flask, jsonify, request, send_file

from .datasets import _digest
from .metrics import METRICS, iqa_resource_paths, probe_metrics
from .model_runner import RunnerError, describe_model, probe_device, resolve_runtime_image, sample_seed
from .run_inputs import (
    RunInputError, Settings, device_field, directory_digest, file_digest, load_manifest,
    package_paths, select_samples, stage_sample, text_field, verify_package,
)
from .run_plan import Provider, plan_artifacts
from .run_store import RunStore, models, previews, runs


CSV_FILES = {"samples": "samples.csv", "summary": "summary.csv"}
PROTOCOL_VERSION = 1


def library_versions(metric_ids):
    families = {METRICS[metric].family for metric in metric_ids}
    dependencies = ["Pillow"]
    if "fusion" in families:
        dependencies.extend(("numpy", "scipy", "scikit-image", "scikit-learn",
                             "opencv-python-headless", "opencv-python"))
    if "iqa" in families:
        dependencies.extend(("pyiqa", "torch", "torchvision"))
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
    probe_image = resolve_runtime_image(settings.cpu_image)
    package["runtime"] = {"cpu": settings.cpu_image, "cuda": settings.cuda_image,
                          "description_image": probe_image}
    package["capabilities"] = describe_model(directory, package["entry"], probe_image, "cpu")
    capabilities = package["capabilities"]
    if "fused_image" not in capabilities["artifacts"]:
        raise RunInputError("A phase two package must produce fused_image")
    verify_package(settings, package)
    return package


def _chosen_metrics(manifest, data):
    eligible = {metric for metric, spec in METRICS.items()
                if spec.family in manifest["protocol"]["allowed_metrics"]}
    selected = data.get("metrics")
    if selected is None:
        return [metric for metric in METRICS if metric in eligible]
    if (not isinstance(selected, list) or not selected
            or not all(isinstance(metric, str) for metric in selected)
            or len(selected) != len(set(selected))):
        raise RunInputError("metrics must contain distinct metric identifiers")
    invalid = [metric for metric in selected if metric not in eligible]
    if invalid:
        raise RunInputError(f"Metrics unavailable for this dataset: {', '.join(invalid)}")
    return selected


def preview_run(settings, store, data):
    model_id = text_field(data.get("model_id"), "model_id")
    model = store.get(models, model_id)
    if model is None:
        raise RunInputError("Unknown model_id")
    manifest = load_manifest(settings, data.get("dataset_id"))
    scope = text_field(data.get("scope", manifest["default_scope"]), "scope")
    condition = data.get("condition")
    if condition is not None:
        text_field(condition, "condition")
    device = device_field(data.get("device", "cpu"))
    seed = data.get("seed", 0)
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise RunInputError("seed must be an integer between 0 and 2^63-1")
    selected = _chosen_metrics(manifest, data)
    samples = select_samples(manifest, scope, condition, data.get("sample_ids"))
    package = model["package"]
    verify_package(settings, package)

    capabilities = package["capabilities"]
    native = Provider(model_id, tuple(capabilities["artifacts"]), tuple(capabilities["inputs"]))
    required = [artifact for item in selected for artifact in METRICS[item].inputs]
    plan = plan_artifacts(required, (native,))
    for sample in samples:
        stage_sample(settings.data_root, sample)
        sample["seed"] = sample_seed(seed, sample["sample_key"])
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
        "protocol_version": PROTOCOL_VERSION, "scope": scope, "condition": condition,
        "dataset_id": manifest["dataset_id"], "dataset_version": manifest["dataset_version"],
        "manifest_sha256": manifest["manifest_sha256"], "model_id": model_id, "model": package,
        "device": device, "image": image, "seed": seed, "samples": samples,
        "metrics": metrics_metadata(selected), "metric_runtime": library_versions(selected), "plan": plan,
        "iqa_assets": iqa_assets,
    }, {}


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RunInputError("Expected a JSON object")
    return data


def create_app(settings=None):
    settings = settings or Settings.from_env()
    store = RunStore(settings.state_root / "runs.sqlite3")
    app = Flask(__name__)

    @app.errorhandler(ValueError)
    @app.errorhandler(RunnerError)
    @app.errorhandler(OSError)
    def invalid(error):
        return jsonify(error=str(error)), 422

    @app.get("/api/metrics")
    def metrics():
        return jsonify(metrics=metrics_metadata(METRICS))

    @app.post("/api/model-packages")
    def register():
        package = register_package(settings, _body())
        key = _digest(package)
        store.put(models, key, package=package)
        return jsonify(model_id=key, **package), 201

    @app.post("/api/runs/preview")
    def preview():
        snapshot, unavailable = preview_run(settings, store, _body())
        if snapshot is None:
            return jsonify(error="Requested metrics are unavailable", unavailable=unavailable), 422
        key = _digest(snapshot)
        store.put(previews, key, snapshot=snapshot)
        return jsonify(
            preview_id=key, planned_count=len(snapshot["samples"]), plan=snapshot["plan"],
            metrics=snapshot["metrics"], device=snapshot["device"], scope=snapshot["scope"],
            condition=snapshot["condition"], manifest_sha256=snapshot["manifest_sha256"],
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
            if load_manifest(settings, snapshot["dataset_id"])["manifest_sha256"] != snapshot["manifest_sha256"]:
                raise RunInputError("Dataset manifest changed after preview")
            verify_package(settings, snapshot["model"])
            record = store.submit(uuid4().hex, request_key, frozen)
        if record["preview_id"] != preview_id:
            return jsonify(error="Idempotency-Key was used for a different preview"), 409
        return jsonify(run_id=record["id"], status=record["status"]), 202

    @app.get("/api/runs/<run_id>")
    def status(run_id):
        record = store.get(runs, run_id)
        if record is None:
            return jsonify(error="Unknown run"), 404
        return jsonify(**{key: record[key] for key in (
            "id", "status", "created_at", "updated_at", "result",
        )})

    @app.get("/api/runs/<run_id>/csv/<name>")
    def download(run_id, name):
        record = store.get(runs, run_id)
        result = record["result"] if record else None
        filename = CSV_FILES.get(name)
        if not filename or not result or filename not in result.get("csv", []):
            return jsonify(error="CSV is not available"), 404
        return send_file(settings.state_root.resolve() / "runs" / run_id / filename,
                         as_attachment=True, download_name=filename, mimetype="text/csv")

    return app
