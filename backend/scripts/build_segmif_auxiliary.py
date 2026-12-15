"""Copy only cataloged test/validation SegMiF Mask2 images into an auxiliary release."""

import argparse
from hashlib import sha256
from pathlib import Path, PurePosixPath

from evaluation.auxiliary_assets import _auxiliary_dimensions, _write_mask, load_auxiliary_manifest
from evaluation.datasets import _digest, _write_json
from evaluation.run_inputs import RunInputError, checked_path
import json


def build(manifest, source, output):
    if manifest["dataset_id"] not in {"fmb", "msrs"}:
        raise RunInputError("SegMiF masks are supported for FMB and MSRS")
    source, output = Path(source).resolve(strict=True), Path(output).resolve()
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise RunInputError("Source masks and output must be separate directories")
    output.mkdir(parents=True, exist_ok=True)
    samples = {}
    for scope in ("val", "test"):
        for sample in manifest["scopes"].get(scope, {}).get("samples", []):
            visible = sample["visible"]
            filename = PurePosixPath(visible["path"]).name
            path = checked_path(source, filename)
            data = path.read_bytes()
            size = _auxiliary_dimensions(data, filename, "segmif_mask")
            if size != (visible["width"], visible["height"]):
                raise RunInputError(f"Mask size differs for {sample['sample_key']}")
            digest = sha256(data).hexdigest()
            relative = f"auxiliary/{manifest['dataset_id']}/segmif_mask/{digest}.png"
            _write_mask(output, relative, data)
            samples[sample["sample_key"]] = {
                "reference_order": None, "issues": {}, "assets": {"segmif_mask": {
                    "path": relative, "source_path": str(path), "sha256": digest,
                    "source_sha256": visible["sha256"], "width": size[0], "height": size[1],
                }},
            }
    document = {"schema_version": 1, "dataset_id": manifest["dataset_id"],
                "dataset_manifest_sha256": manifest["manifest_sha256"],
                "source_kind": "segmif_mask2_directory", "source_directory": str(source),
                "samples": samples}
    document["manifest_sha256"] = _digest(document)
    _write_json(output / f"{manifest['dataset_id']}.segmif.json", document)
    return document


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_bytes())
    digest = manifest.pop("manifest_sha256")
    if digest != _digest(manifest):
        raise RunInputError("Dataset manifest digest differs")
    manifest["manifest_sha256"] = digest
    result = build(manifest, args.source, args.output)
    print(json.dumps({"dataset": result["dataset_id"], "samples": len(result["samples"]),
                      "sha256": result["manifest_sha256"]}))


if __name__ == "__main__":
    main()
