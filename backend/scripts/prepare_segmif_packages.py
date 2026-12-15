"""Prepare immutable SegMiF packages from the authorized upstream checkout."""

import argparse
import json
from pathlib import Path
import shutil

from evaluation.run_inputs import file_digest, load_manifest, Settings


def prepare(source, models, settings, report):
    source, models = Path(source).resolve(strict=True), Path(models).resolve()
    models.mkdir(parents=True, exist_ok=True)
    (models / "weights").mkdir(exist_ok=True)
    adapter = Path(__file__).resolve().parents[1] / "examples/model_packages/segmif/adapter.py"
    payloads = []
    for dataset in ("fmb", "msrs"):
        manifest = load_manifest(settings, dataset)
        protocol = {"id": f"segmif-{dataset}", "dataset_id": dataset,
                    "classes": manifest["protocol"]["classes"],
                    "inputs": ["infrared", "visible", "segmif_mask"], "artifacts": ["fused_image"]}
        checkpoint = source / f"checkpoint_{dataset}" / "model-fusion_add_final2.pth"
        fusion = source / f"checkpoint_{dataset}" / "modelfusion-final2.pth"
        digest = file_digest(checkpoint)
        target = models / f"segmif-{dataset}-{file_digest(fusion)[:12]}-{digest[:12]}"
        weight = models / "weights" / f"{digest}.pth"
        if target.exists():
            if not (target / "protocol.json").is_file():
                raise ValueError(f"Incomplete existing package: {target}")
        else:
            target.mkdir()
            (target / "source/core").mkdir(parents=True)
            # The upstream package initializer imports training-only modules.
            (target / "source/core/__init__.py").write_text("", encoding="utf-8")
            for name in ("model_fusion.py", "mix_transformer.py", "segformer_head.py"):
                shutil.copyfile(source / "core" / name, target / "source/core" / name)
            shutil.copyfile(adapter, target / "adapter.py")
            shutil.copyfile(fusion, target / "fusion.pth")
            (target / "protocol.json").write_text(json.dumps(protocol, ensure_ascii=False, indent=2), encoding="utf-8")
        if not weight.exists():
            shutil.copyfile(checkpoint, weight)
        if file_digest(weight) != digest:
            raise ValueError(f"Checkpoint digest differs: {weight}")
        payloads.append({"name": f"SegMiF-{dataset.upper()}", "package": target.name,
                         "entry": "adapter.py", "weight": f"weights/{weight.name}", "kind": "fusion",
                         "training": {"status": "declared", "role": "fusion", "input_domain": "source_pair",
                                      "datasets": [{"dataset_id": dataset, "task": "image_fusion"}]}})
    Path(report).write_text(json.dumps(payloads, ensure_ascii=False, indent=2), encoding="utf-8")
    return payloads


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.source, args.models, Settings.from_env(), args.report)
