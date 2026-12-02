"""Select registered providers for dataset-compatible downstream tasks."""

import json

from .model_runner import DOWNSTREAM_ARTIFACTS, probe_device, resolve_runtime_image
from .run_inputs import RunInputError, text_field, verify_package
from .run_store import models


class MissingDownstream(RunInputError):
    """A task can be retried by selecting another weight or changing the metrics."""


def default_bindings_path(settings):
    return settings.downstream_defaults or settings.state_root / "downstream-defaults.json"


def resolve_downstream(settings, store, manifest, task, model_id, device):
    dataset = manifest["dataset_id"]
    origin = "user" if model_id is not None else "default"
    if model_id is None:
        try:
            bindings = json.loads(default_bindings_path(settings).read_bytes())
        except FileNotFoundError:
            bindings = {}
        model_id = bindings.get(dataset, {}).get(task)
        if model_id is None:
            raise MissingDownstream(f"No default {task} weight is registered for {dataset}")
    record = store.get(models, text_field(model_id, "downstream_model_id"))
    if record is None:
        raise RunInputError(f"Unknown downstream model_id: {model_id}")
    package = record["package"]
    context = next((item for item in package["capabilities"].get("contexts", [])
                    if item["dataset_id"] == dataset
                    and item["classes"] == manifest["protocol"]["classes"]), None)
    if package.get("kind") != task or context is None:
        raise RunInputError(f"Downstream package is incompatible with {dataset} and its ordered classes")
    verify_package(settings, package)
    image = resolve_runtime_image(package["runtime"]["cpu" if device == "cpu" else "cuda"])
    if device == "cpu" and image != package["runtime"]["description_image"]:
        raise RunInputError("The CPU downstream runtime changed. Register the model again.")
    probe_device(image, device)
    return {"model_id": model_id, "model": package, "context": context,
            "image": image, "weight_source": origin}


def task_request(data, task):
    mode = data.get("task_mode", "auto")
    if mode not in ("auto", "native", "cascade"):
        raise RunInputError("task_mode must be auto, native or cascade")
    override = data.get("downstream_model_id")
    if override is not None:
        text_field(override, "downstream_model_id")
    if mode == "native" and override is not None:
        raise RunInputError("downstream_model_id requires auto or cascade mode")
    if task not in DOWNSTREAM_ARTIFACTS and (mode != "auto" or override is not None):
        raise RunInputError("This dataset has no detection or segmentation protocol")
    return mode, override
