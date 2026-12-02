"""Stage checked downstream assets locally and register the dataset defaults."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .api import create_app
from .dataset_specs import DATASETS
from .downstream import default_bindings_path
from .model_runner import DOWNSTREAM_ARTIFACTS
from .run_inputs import Settings, directory_digest, file_digest


EXAMPLES = Path(__file__).resolve().parents[1] / "examples/model_packages"
DEFAULTS = {
    "m3fd": ("detection", "yolo", "yolo/Ours/runs/detect/train/weights/best.pt"),
    "fmb": ("segmentation", "segformer", "segformer/Results/FMB/SeAFusion/iter_160000.pth"),
    "msrs": ("segmentation", "segformer", "segformer/Results/MSRS/SeAFusion/iter_160000.pth"),
}


def replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise ValueError(f"Reference source changed in {path.name}: {old}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def stage_segformer(source, config, package):
    mmseg = package / "mmseg"
    shutil.copytree(source / "mmseg", mmseg, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copyfile(config, package / "config.py")
    # The PointRend head uses compiled MMCV operators. MiT-B3 never calls it.
    heads = mmseg / "models/decode_heads/__init__.py"
    replace(heads, "from .point_head import PointHead\n", "")
    replace(heads, "'PointHead', ", "")
    replace(mmseg / "models/decode_heads/segformer_head.py", "import attr\n", "")
    replace(mmseg / "apis/inference.py", "map_location='cpu')", "map_location='cpu', strict=True)")
    replace(mmseg / "core/evaluation/metrics.py", "dtype=np.float)", "dtype=np.float64)")
    for source in mmseg.rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        if "from IPython import embed\n" in text:
            source.write_text(text.replace("from IPython import embed\n", ""), encoding="utf-8")


def stage_package(settings, dataset, kind, adapter, checkpoint, *, segformer=None, config=None):
    protocol = next(item for item in DATASETS if item.dataset_id == dataset)
    if protocol.task_metric != kind:
        raise ValueError(f"{dataset} does not support {kind}")
    checkpoint = checkpoint.resolve(strict=True)
    settings.model_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".downstream-", dir=settings.model_root) as folder:
        staged = Path(folder) / "package"
        staged.mkdir()
        shutil.copyfile(EXAMPLES / adapter / "adapter.py", staged / "adapter.py")
        if adapter == "segformer":
            stage_segformer(segformer, config, staged)
        (staged / "protocol.json").write_text(json.dumps({
            "id": f"{adapter}-{dataset}", "dataset_id": dataset, "classes": protocol.classes,
            "inputs": ["fused_image"], "artifacts": [DOWNSTREAM_ARTIFACTS[kind]],
        }), encoding="utf-8")
        code_sha = directory_digest(staged)
        weight_sha = file_digest(checkpoint)
        name = f"{adapter}-{dataset}-{code_sha[:12]}-{weight_sha[:12]}"
        package = settings.model_root / name
        if not package.exists():
            staged.rename(package)
        elif directory_digest(package) != code_sha:
            raise ValueError(f"Existing package differs: {package}")
        weight = settings.model_root / "weights" / (weight_sha + checkpoint.suffix)
        weight.parent.mkdir(exist_ok=True)
        if not weight.exists():
            pending = Path(folder) / "checkpoint"
            shutil.copyfile(checkpoint, pending)
            if file_digest(pending) != weight_sha:
                raise ValueError("Checkpoint changed during staging")
            pending.replace(weight)
        elif file_digest(weight) != weight_sha:
            raise ValueError(f"Existing checkpoint differs: {weight}")
    return {"name": name, "kind": kind, "package": name, "entry": "adapter.py",
            "weight": weight.relative_to(settings.model_root).as_posix()}


def register_defaults(settings, references, datasets=DEFAULTS):
    client = create_app(settings).test_client()
    binding_path = default_bindings_path(settings)
    bindings = json.loads(binding_path.read_bytes()) if binding_path.is_file() else {}
    for dataset in datasets:
        kind, adapter, relative = DEFAULTS[dataset]
        weight = references / relative
        package = stage_package(settings, dataset, kind, adapter, weight,
                                segformer=references / "segformer",
                                config=weight.with_name("segformer.b3.512x512.ade.160k.py"))
        response = client.post("/api/model-packages", json=package)
        if response.status_code != 201:
            raise ValueError(f"{dataset}: {response.get_json()}")
        registered = response.get_json()
        bindings.setdefault(dataset, {})[kind] = registered["model_id"]
        print(json.dumps({"dataset_id": dataset, "model_id": registered["model_id"],
                          "weight_sha256": registered["weight_sha256"]}), flush=True)
    binding_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=binding_path.parent, delete=False) as stream:
        stream.write(json.dumps(bindings, indent=2).encode("utf-8"))
        temporary = Path(stream.name)
    temporary.replace(binding_path)
    return bindings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--dataset", action="append",
                        choices=tuple(item.dataset_id for item in DATASETS if item.task_metric))
    parser.add_argument("--checkpoint", type=Path, help="Register a user version without changing defaults")
    parser.add_argument("--config", type=Path, help="Matching SegFormer test configuration for a user version")
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.checkpoint is None:
        if args.config is not None or any(key not in DEFAULTS for key in args.dataset or []):
            parser.error("A dataset without a built-in default or a custom configuration requires --checkpoint")
        register_defaults(settings, args.references, args.dataset or DEFAULTS)
        return
    if len(args.dataset or []) != 1:
        parser.error("--checkpoint requires one --dataset")
    dataset, = args.dataset
    kind = next(item.task_metric for item in DATASETS if item.dataset_id == dataset)
    adapter = {"detection": "yolo", "segmentation": "segformer"}[kind]
    if (args.config is not None) != (kind == "segmentation"):
        parser.error("--config is required for a user SegFormer checkpoint")
    payload = stage_package(settings, dataset, kind, adapter, args.checkpoint,
                            segformer=args.references / "segformer", config=args.config)
    response = create_app(settings).test_client().post("/api/model-packages", json=payload)
    if response.status_code != 201:
        raise ValueError(response.get_json())
    print(json.dumps(response.get_json(), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
