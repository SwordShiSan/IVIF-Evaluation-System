"""Register the MTFusion SAM images alongside a phase-one dataset manifest."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from .dataset_assets import _decoded_image
from .datasets import _digest, _write_json
from .run_inputs import RunInputError, checked_path


AUXILIARY_SOURCES = {"vis_sam": "visible", "inf_sam": "infrared"}
ARCHIVE_DATASETS = {"m3fd": "M3FD", "fmb": "FMB"}


def _mask_dimensions(data, path):
    with _decoded_image(data, "invalid_auxiliary_image") as image:
        if image.format != "PNG" or image.mode != "L":
            raise RunInputError(f"Expected a single-channel 8-bit PNG auxiliary image: {path}")
        return image.size


def _read_member(archive, members, path):
    count = members[path]
    if count != 1:
        reason = "Missing" if count == 0 else "Duplicate"
        raise RunInputError(f"{reason} ZIP member: {path}")
    return archive.read(path)


def _write_mask(output, relative, data):
    path = output / relative
    if not path.resolve().is_relative_to(output):
        raise RunInputError(f"Auxiliary output path leaves the output directory: {relative}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == data:
        return
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _register_mask(archive, members, output, dataset_id, prefix, name, source):
    # SAM maps were produced for the modalities in the archive root. The
    # catalog's test layout can reuse them when the corresponding bytes agree.
    filename = PurePosixPath(source["path"]).name
    if not re.fullmatch(r"[^/\\:\x00]+\.png", filename, re.IGNORECASE):
        raise RunInputError(f"Invalid catalog image filename: {filename}")
    source_folder = "vis" if name == "vis_sam" else "inf"
    original = f"{prefix}/{source_folder}/{filename}"
    if sha256(_read_member(archive, members, original)).hexdigest() != source["sha256"]:
        raise RunInputError(f"ZIP source bytes differ from the dataset catalog: {original}")
    member = f"{prefix}/{name}/{filename}"
    data = _read_member(archive, members, member)
    width, height = _mask_dimensions(data, member)
    if (width, height) != (source["width"], source["height"]):
        raise RunInputError(f"Auxiliary image size differs from its source: {member}")
    relative = f"auxiliary/{dataset_id}/{name}/{filename}"
    _write_mask(output, relative, data)
    return {
        "path": relative, "member": member, "sha256": sha256(data).hexdigest(),
        "width": width, "height": height, "mode": "L", "source_sha256": source["sha256"],
    }


def build_auxiliary_manifest(archive_path, manifest, output):
    """Extract only cataloged SAM images and index them by full sample key."""
    dataset_id = manifest["dataset_id"]
    if dataset_id not in ARCHIVE_DATASETS:
        raise RunInputError(f"No SAM archive layout registered for: {dataset_id}")
    prefix = ARCHIVE_DATASETS[dataset_id]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    samples = {}
    cache = {}
    with ZipFile(archive_path) as archive:
        members = Counter(archive.namelist())
        split_path = f"{prefix}/val.txt"
        split_bytes = _read_member(archive, members, split_path)
        val_names = [line.strip() for line in split_bytes.decode("utf-8-sig").splitlines()
                     if line.strip()]
        reference_order = {name: position for position, name in enumerate(val_names)}
        if len(reference_order) != len(val_names):
            raise RunInputError(f"Duplicate filename in ZIP split: {split_path}")
        for scope in ("val", "test"):
            for sample in manifest["scopes"].get(scope, {}).get("samples", ()):
                assets = {}
                issues = {}
                for name, source_name in AUXILIARY_SOURCES.items():
                    source = sample[source_name]
                    if source is None:
                        issues[name] = f"Catalog has no {source_name} image"
                        continue
                    cache_key = (name, PurePosixPath(source["path"]).name, source["sha256"])
                    if cache_key in cache:
                        assets[name] = cache[cache_key]
                        continue
                    try:
                        asset = _register_mask(
                            archive, members, output, dataset_id, prefix, name, source,
                        )
                    except (ValueError, BadZipFile) as error:
                        issues[name] = str(error)
                    else:
                        assets[name] = cache[cache_key] = asset
                filename = PurePosixPath(sample["visible"]["path"]).name if sample["visible"] else ""
                samples[sample["sample_key"]] = {
                    "reference_order": reference_order.get(filename),
                    "assets": assets,
                    "issues": issues,
                }
    document = {
        "schema_version": 1, "dataset_id": dataset_id,
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        "source_archive": archive_path.name, "reference_index": split_path,
        "reference_index_sha256": sha256(split_bytes).hexdigest(), "samples": samples,
    }
    document["manifest_sha256"] = _digest(document)
    _write_json(output / f"{dataset_id}.json", document)
    return document


def load_auxiliary_manifest(root, manifest):
    """Load the SAM catalog bound to the specified phase-one dataset manifest."""
    dataset = manifest["dataset_id"]
    try:
        path = checked_path(root, f"{dataset}.json")
        document = json.loads(path.read_bytes())
        digest = document.pop("manifest_sha256")
        if (document["schema_version"] != 1 or document["dataset_id"] != dataset
                or document["dataset_manifest_sha256"] != manifest["manifest_sha256"]
                or digest != _digest(document) or not isinstance(document["samples"], dict)):
            raise RunInputError(f"SAM manifest digest or dataset binding changed for {dataset}")
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise RunInputError(f"Invalid SAM manifest for {dataset}") from error
    document["manifest_sha256"] = digest
    return document


def attach_auxiliary_inputs(aux_manifest, sample, names):
    """Return only the model inputs declared for the selected sample."""
    entry = aux_manifest["samples"].get(sample["sample_key"], {})
    inputs = {}
    for name in names:
        asset = entry.get("assets", {}).get(name)
        source = sample[AUXILIARY_SOURCES[name]]
        if asset is None:
            reason = entry.get("issues", {}).get(name, "No registered auxiliary image")
            raise RunInputError(f"Missing {name} for {sample['sample_id']}: {reason}")
        if (source is None or asset["source_sha256"] != source["sha256"]
                or (asset["width"], asset["height"]) != (source["width"], source["height"])):
            raise RunInputError(f"Auxiliary {name} source alignment changed for {sample['sample_id']}")
        inputs[name] = asset
    return inputs


def stage_auxiliary_input(root, name, asset, staging_root=None):
    """Verify frozen auxiliary bytes and copy them into the model's read-only input view."""
    relative = asset["path"]
    source = checked_path(root, relative)
    data = source.read_bytes()
    if sha256(data).hexdigest() != asset["sha256"]:
        raise RunInputError(f"Auxiliary {name} digest changed: {relative}")
    if _mask_dimensions(data, relative) != (asset["width"], asset["height"]):
        raise RunInputError(f"Auxiliary {name} size changed: {relative}")
    if staging_root is not None:
        target = staging_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_bytes())
        digest = manifest.pop("manifest_sha256")
        if manifest["schema_version"] != 1 or digest != _digest(manifest):
            raise RunInputError("Dataset manifest digest or schema does not match")
        manifest["manifest_sha256"] = digest
        auxiliary = build_auxiliary_manifest(args.archive, manifest, args.output)
    except (KeyError, OSError, ValueError, BadZipFile) as error:
        parser.error(str(error))
    counts = Counter(name for entry in auxiliary["samples"].values() for name in entry["assets"])
    issue_count = sum(len(entry["issues"]) for entry in auxiliary["samples"].values())
    print(f"{manifest['dataset_id']}: {dict(counts)} catalog entries across val and test, "
          f"{issue_count} issues. SHA-256 {auxiliary['manifest_sha256']}")


if __name__ == "__main__":
    main()
