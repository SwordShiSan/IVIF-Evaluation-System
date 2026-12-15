"""Validate and freeze paths and versioned inputs for an evaluation run."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from .datasets import _digest


class RunInputError(ValueError):
    """A request cannot be evaluated with the configured assets."""


@dataclass(frozen=True)
class Settings:
    data_root: Path
    catalog_root: Path
    model_root: Path
    state_root: Path
    iqa_cache: Path
    cpu_image: str = "ivif-evaluation-runtime:cpu"
    cuda_image: str = "ivif-evaluation-runtime:cuda"
    auxiliary_root: Path | None = None
    downstream_defaults: Path | None = None
    history_sources: Path | None = None
    asset_root: Path | None = None
    asset_staging_root: Path | None = None
    segmif_auxiliary_root: Path | None = None

    @classmethod
    def from_env(cls):
        paths = [Path(os.environ[name]).resolve() for name in (
            "IVIF_DATA_ROOT", "IVIF_CATALOG_ROOT", "IVIF_MODEL_ROOT",
            "IVIF_STATE_ROOT", "IVIF_IQA_CACHE",
        )]
        auxiliary = os.getenv("IVIF_AUX_ROOT")
        defaults = os.getenv("IVIF_DOWNSTREAM_DEFAULTS")
        history = os.getenv("IVIF_HISTORY_SOURCES")
        asset_root = os.getenv("IVIF_ASSET_ROOT")
        asset_staging = os.getenv("IVIF_ASSET_STAGING_ROOT")
        segmif_auxiliary = os.getenv("IVIF_SEGMIF_AUX_ROOT")
        return cls(*paths, os.getenv("IVIF_CPU_IMAGE", cls.cpu_image),
                   os.getenv("IVIF_CUDA_IMAGE", cls.cuda_image),
                   Path(auxiliary).resolve() if auxiliary else None,
                   Path(defaults).resolve() if defaults else None,
                   Path(history).resolve() if history else None,
                   Path(asset_root).resolve() if asset_root else None,
                   Path(asset_staging).resolve() if asset_staging else None,
                   Path(segmif_auxiliary).resolve() if segmif_auxiliary else None)

    def auxiliary_for(self, name):
        return self.segmif_auxiliary_root if name == "segmif_mask" else self.auxiliary_root

    def runtime_images(self, kind):
        if kind == "preprocessor":
            return {device: os.getenv(f"IVIF_{device.upper()}_IMAGE",
                                      f"ivif-evaluation-runtime:{device}")
                    for device in ("cpu", "cuda")}
        prefix, tag = {
            "detection": ("YOLO", "mtfusion"),
            "segmentation": ("SEGFORMER", "segformer"),
        }[kind]
        return {device: os.getenv(f"IVIF_{prefix}_{device.upper()}_IMAGE",
                                  f"ivif-evaluation-{tag}:{device}")
                for device in ("cpu", "cuda")}

def text_field(value, field):
    if not isinstance(value, str) or not value or len(value) > 512 or "\0" in value:
        raise RunInputError(f"{field} must be a non-empty string")
    return value


def device_field(device):
    if not isinstance(device, str) or not re.fullmatch(r"cpu|cuda:(0|[1-9][0-9]*)", device):
        raise RunInputError("device must be cpu or cuda:N")
    return device


def checked_path(root, relative, *, directory=False):
    relative = text_field(relative, "path")
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts) or "\\" in relative or PureWindowsPath(relative).drive:
        raise RunInputError(f"Invalid relative path: {relative}")
    root = root.resolve()
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise RunInputError(f"Linked paths are unsupported: {relative}")
    path = current.resolve()
    expected = path.is_dir() if directory else path.is_file()
    if not path.is_relative_to(root) or not expected:
        raise RunInputError(f"Missing {'directory' if directory else 'file'}: {relative}")
    return path


def file_digest(path):
    result = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def directory_digest(root):
    def onerror(error):
        raise error

    entries = {}
    for directory, dirs, files in os.walk(root, onerror=onerror):
        current = Path(directory)
        for name in [*dirs, *files]:
            path = current / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise RunInputError(f"Model package contains a linked path: {path.name}")
        for name in files:
            path = current / name
            if not path.is_file():
                raise RunInputError(f"Model package contains a non-file asset: {path.name}")
            entries[path.relative_to(root).as_posix()] = file_digest(path)
    return _digest(entries)


def package_paths(settings, package):
    directory = checked_path(settings.model_root, package["package"], directory=True)
    parts = directory.relative_to(settings.model_root.resolve()).parts
    if parts[0].casefold() == "ai-generated":
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[1]):
            raise RunInputError("AI 模型包路径无效")
        from .model_runner import ai_sandbox_available
        if not ai_sandbox_available():
            raise RunInputError("当前节点未通过 Docker 或 Bubblewrap 隔离能力检查，不能运行 AI 生成模型")
    for protected in (settings.state_root, settings.data_root, settings.catalog_root,
                      settings.iqa_cache, settings.auxiliary_root, settings.segmif_auxiliary_root,
                      settings.asset_staging_root):
        if protected is None:
            continue
        protected = protected.resolve()
        if directory.is_relative_to(protected) or protected.is_relative_to(directory):
            raise RunInputError("Model package overlaps another evaluation directory")
    checked_path(directory, package["entry"])
    weight = checked_path(settings.model_root, package["weight"]) if package["weight"] else None
    return directory, weight


def verify_package(settings, package):
    directory, weight = package_paths(settings, package)
    if directory_digest(directory) != package["code_sha256"]:
        raise RunInputError("Model package bytes changed")
    if weight is not None and file_digest(weight) != package["weight_sha256"]:
        raise RunInputError("Model weights changed")
    return directory, weight


def load_manifest(settings, dataset, version=None):
    if not isinstance(dataset, str) or not re.fullmatch(r"[a-z0-9-]{1,60}", dataset):
        raise RunInputError("dataset_id must be a catalog identifier")
    if version is None:
        relative = f"{dataset}.json"
    else:
        if not isinstance(version, str) or not re.fullmatch(r"[0-9a-f]{64}", version):
            raise RunInputError("dataset_version must be a SHA-256 identifier")
        candidate = f"versions/{dataset}/{version}.json"
        try:
            path = checked_path(settings.catalog_root, candidate)
            relative = candidate
        except RunInputError:
            # Schema-v1 legacy manifests were not stored in a versioned subdirectory.
            relative = f"{dataset}.json"
        else:
            relative = candidate
    path = checked_path(settings.catalog_root, relative)
    try:
        manifest = json.loads(path.read_bytes())
        digest = manifest.pop("manifest_sha256")
        if (manifest["schema_version"] != 1 or manifest["dataset_id"] != dataset
                or digest != _digest(manifest)):
            raise RunInputError("Dataset manifest digest or schema does not match")
    except (AttributeError, TypeError, KeyError, json.JSONDecodeError) as error:
        raise RunInputError("Invalid dataset manifest") from error
    manifest["manifest_sha256"] = digest
    return manifest


def select_samples(manifest, scope, condition, sample_ids=None, *, sample_keys=None):
    if scope not in manifest["scopes"]:
        raise RunInputError(f"Unknown scope: {scope}")
    samples = manifest["scopes"][scope]["samples"]
    if condition is not None:
        samples = [sample for sample in samples if sample["condition"] == condition]
    if sample_ids is not None and sample_keys is not None:
        raise RunInputError("Provide sample_ids or sample_keys, not both")
    if sample_keys is not None:
        if (not isinstance(sample_keys, list) or not sample_keys
                or not all(isinstance(item, str) for item in sample_keys)
                or len(set(sample_keys)) != len(sample_keys)):
            raise RunInputError("sample_keys must contain distinct sample keys")
        requested = set(sample_keys)
        samples = [sample for sample in samples if sample["sample_key"] in requested]
        if len(samples) != len(requested):
            raise RunInputError("Selection contains unknown sample keys for the selected scope or condition")
    elif sample_ids is not None:
        if (not isinstance(sample_ids, list) or not sample_ids
                or not all(isinstance(item, str) for item in sample_ids)
                or len(set(sample_ids)) != len(sample_ids)):
            raise RunInputError("sample_ids must contain distinct sample identifiers")
        requested = set(sample_ids)
        samples = [sample for sample in samples if sample["sample_id"] in requested]
        if len(samples) != len(requested) or {sample["sample_id"] for sample in samples} != requested:
            raise RunInputError("Selection contains unknown or ambiguous sample IDs")
    if not samples:
        raise RunInputError("The selected range has no samples")
    return [{
        "sample_key": sample["sample_key"], "sample_id": sample["sample_id"],
        "condition": sample["condition"], "eligible_metrics": sample["eligible_metrics"],
        **{asset: {
            **sample[asset],
            "path": (PurePosixPath(manifest["relative_root"]) / sample[asset]["path"]).as_posix(),
        } if sample.get(asset) else None for asset in ("infrared", "visible", "label")},
    } for sample in samples]


def stage_sample(root, sample, staging_root=None):
    """Read and verify the exact bytes sent to the runner and metric evaluator."""
    for asset in ("infrared", "visible"):
        stage_asset(root, sample, asset, staging_root)


def stage_asset(root, sample, name, staging_root=None):
    source = sample.get(name)
    if source is None:
        raise RunInputError(f"Missing {name} for {sample['sample_id']}")
    path = checked_path(root, source["path"])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != source["sha256"]:
        raise RunInputError(f"Input digest changed: {source['path']}")
    if staging_root is not None:
        target = staging_root / source["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
