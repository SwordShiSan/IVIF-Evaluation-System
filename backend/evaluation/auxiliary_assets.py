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
from .run_inputs import RunInputError, checked_path, file_digest


AUXILIARY_SOURCES = {"vis_sam": "visible", "inf_sam": "infrared"}
AUXILIARY_SOURCES["segmif_mask"] = "visible"
ARCHIVE_DATASETS = {"m3fd": "M3FD", "fmb": "FMB"}


def _mask_dimensions(data, path):
    with _decoded_image(data, "invalid_auxiliary_image") as image:
        if image.format != "PNG" or image.mode != "L":
            raise RunInputError(f"Expected a single-channel 8-bit PNG auxiliary image: {path}")
        return image.size


def _auxiliary_dimensions(data, path, name):
    if name != "segmif_mask":
        return _mask_dimensions(data, path)
    with _decoded_image(data, "invalid_auxiliary_image") as image:
        if image.format != "PNG" or image.mode not in {"L", "RGB"}:
            raise RunInputError(f"Expected a grayscale or RGB SegMiF PNG: {path}")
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


def _collect_samples(manifest, split_bytes, split_path, register):
    val_names = [line.strip() for line in split_bytes.decode("utf-8-sig").splitlines()
                 if line.strip()]
    reference_order = {name: position for position, name in enumerate(val_names)}
    if len(reference_order) != len(val_names):
        raise RunInputError(f"Duplicate filename in split: {split_path}")
    samples = {}
    for scope in ("val", "test"):
        for sample in manifest["scopes"].get(scope, {}).get("samples", ()):
            assets = {}
            issues = {}
            for name, source_name in AUXILIARY_SOURCES.items():
                source = sample[source_name]
                if source is None:
                    issues[name] = f"Catalog has no {source_name} image"
                    continue
                try:
                    assets[name] = register(scope, name, source)
                except (OSError, ValueError, BadZipFile) as error:
                    issues[name] = str(error)
            filename = PurePosixPath(sample["visible"]["path"]).name if sample["visible"] else ""
            samples[sample["sample_key"]] = {
                "reference_order": reference_order.get(filename),
                "assets": assets,
                "issues": issues,
            }
    return samples


def _publish_manifest(manifest, output, split_path, split_bytes, samples, **source):
    document = {
        "schema_version": 1, "dataset_id": manifest["dataset_id"],
        "dataset_manifest_sha256": manifest["manifest_sha256"],
        **source, "reference_index": split_path,
        "reference_index_sha256": sha256(split_bytes).hexdigest(), "samples": samples,
    }
    document["manifest_sha256"] = _digest(document)
    _write_json(output / f"{manifest['dataset_id']}.json", document)
    return document


def build_auxiliary_manifest(archive_path, manifest, output):
    """Extract only cataloged SAM images and index them by full sample key."""
    dataset_id = manifest["dataset_id"]
    if dataset_id not in ARCHIVE_DATASETS:
        raise RunInputError(f"No SAM archive layout registered for: {dataset_id}")
    prefix = ARCHIVE_DATASETS[dataset_id]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    cache = {}
    with ZipFile(archive_path) as archive:
        members = Counter(archive.namelist())
        split_path = f"{prefix}/val.txt"
        split_bytes = _read_member(archive, members, split_path)

        def register(_scope, name, source):
            key = (name, PurePosixPath(source["path"]).name, source["sha256"])
            if key not in cache:
                cache[key] = _register_mask(archive, members, output, dataset_id, prefix, name, source)
            return cache[key]

        samples = _collect_samples(manifest, split_bytes, split_path, register)
    return _publish_manifest(manifest, output, split_path, split_bytes, samples,
                             source_archive=archive_path.name)


def _register_directory_mask(data_root, dataset, dataset_relative, output, dataset_id, scope, name, source):
    filename = PurePosixPath(source["path"]).name
    if not re.fullmatch(r"[^/\\:\x00]+\.png", filename, re.IGNORECASE):
        raise RunInputError(f"Invalid catalog image filename: {filename}")
    source_folder = "vis" if name == "vis_sam" else "inf"
    base = PurePosixPath("test") if scope == "test" else PurePosixPath()
    expected_source = (base / source_folder / filename).as_posix()
    if source["path"] != expected_source:
        raise RunInputError(f"Unexpected {scope} source path in catalog: {source['path']}")
    if file_digest(checked_path(dataset, expected_source)) != source["sha256"]:
        raise RunInputError(f"Directory source bytes differ from the dataset catalog: {expected_source}")

    mask = (base / name / filename).as_posix()
    candidate = dataset / mask
    if scope == "test" and not (candidate.exists() or candidate.is_symlink()):
        root_source = (PurePosixPath(source_folder) / filename).as_posix()
        if file_digest(checked_path(dataset, root_source)) != source["sha256"]:
            raise RunInputError(f"Cannot reuse root SAM for different test source bytes: {root_source}")
        mask = (PurePosixPath(name) / filename).as_posix()
    source_path = (dataset_relative / mask).as_posix()
    data = checked_path(data_root, source_path).read_bytes()
    width, height = _mask_dimensions(data, source_path)
    if (width, height) != (source["width"], source["height"]):
        raise RunInputError(f"Auxiliary image size differs from its source: {source_path}")
    digest = sha256(data).hexdigest()
    relative = f"auxiliary/{dataset_id}/{name}/{digest}.png"
    _write_mask(output, relative, data)
    return {
        "path": relative, "source_path": source_path, "sha256": digest,
        "width": width, "height": height, "mode": "L", "source_sha256": source["sha256"],
    }


def build_directory_auxiliary_manifest(data_root, manifest, output):
    """Register the scoped SAM images directly from an expanded dataset tree."""
    dataset_id = manifest["dataset_id"]
    if dataset_id not in ARCHIVE_DATASETS:
        raise RunInputError(f"No SAM directory layout registered for: {dataset_id}")
    data_root = data_root.resolve()
    dataset = checked_path(data_root, manifest["relative_root"], directory=True)
    dataset_relative = PurePosixPath(manifest["relative_root"])
    output = output.resolve()
    if output.is_relative_to(data_root):
        raise RunInputError("The SAM output directory must be outside the source data root")
    output.mkdir(parents=True, exist_ok=True)
    split_path = (dataset_relative / "val.txt").as_posix()
    split_bytes = checked_path(data_root, split_path).read_bytes()

    def register(scope, name, source):
        return _register_directory_mask(data_root, dataset, dataset_relative, output, dataset_id,
                                        scope, name, source)

    samples = _collect_samples(manifest, split_bytes, split_path, register)
    return _publish_manifest(manifest, output, split_path, split_bytes, samples,
                             source_kind="directory", source_dataset=dataset_relative.as_posix())


def load_auxiliary_manifest(root, manifest, namespace=None):
    """Load the SAM catalog bound to the specified phase-one dataset manifest."""
    dataset = manifest["dataset_id"]
    try:
        if namespace not in {None, "segmif"}:
            raise RunInputError("Unknown auxiliary manifest namespace")
        suffix = f".{namespace}" if namespace else ""
        path = checked_path(root, f"{dataset}{suffix}.json")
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


def load_input_auxiliary_manifest(root, manifest, names, segmif_root=None):
    """Combine independent auxiliary catalogs without changing existing SAM bindings."""
    groups = []
    if set(names) - {"segmif_mask"}:
        groups.append(load_auxiliary_manifest(root, manifest))
    if "segmif_mask" in names:
        if segmif_root is None:
            raise RunInputError("IVIF_SEGMIF_AUX_ROOT is required for SegMiF masks")
        groups.append(load_auxiliary_manifest(segmif_root, manifest, "segmif"))
    if len(groups) == 1:
        return groups[0]
    samples = {}
    for group in groups:
        for key, entry in group["samples"].items():
            target = samples.setdefault(key, {"assets": {}, "issues": {}, "reference_order": None})
            target["assets"].update(entry["assets"])
            target["issues"].update(entry["issues"])
            if entry.get("reference_order") is not None:
                target["reference_order"] = entry["reference_order"]
    return {"samples": samples, "manifest_sha256": _digest([g["manifest_sha256"] for g in groups])}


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
    if _auxiliary_dimensions(data, relative, name) != (asset["width"], asset["height"]):
        raise RunInputError(f"Auxiliary {name} size changed: {relative}")
    if staging_root is not None:
        target = staging_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--archive", type=Path, help="Dataset ZIP containing images and SAM maps")
    source.add_argument("--data-root", type=Path, help="Root of the expanded datasets")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_bytes())
        digest = manifest.pop("manifest_sha256")
        if manifest["schema_version"] != 1 or digest != _digest(manifest):
            raise RunInputError("Dataset manifest digest or schema does not match")
        manifest["manifest_sha256"] = digest
        if args.data_root:
            auxiliary = build_directory_auxiliary_manifest(args.data_root, manifest, args.output)
        else:
            auxiliary = build_auxiliary_manifest(args.archive, manifest, args.output)
    except (KeyError, OSError, ValueError, BadZipFile) as error:
        parser.error(str(error))
    counts = Counter(name for entry in auxiliary["samples"].values() for name in entry["assets"])
    issue_count = sum(len(entry["issues"]) for entry in auxiliary["samples"].values())
    print(f"{manifest['dataset_id']}: {dict(counts)} catalog entries across val and test, "
          f"{issue_count} issues. SHA-256 {auxiliary['manifest_sha256']}")


if __name__ == "__main__":
    main()
