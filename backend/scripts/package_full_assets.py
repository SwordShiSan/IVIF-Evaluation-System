"""Build hash-verified, per-dataset asset bundles for a full remote release."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

from evaluation.auxiliary_assets import attach_auxiliary_inputs, load_auxiliary_manifest
from evaluation.dataset_specs import DATASETS
from evaluation.deployed_catalog import build_full_inventory
from evaluation.run_inputs import RunInputError, checked_path, file_digest, load_manifest


def _register(assets, relative, source, sha256, kind):
    path = PurePosixPath(relative).as_posix()
    prior = assets.get(path)
    entry = {"path": path, "source": source, "sha256": sha256, "kind": kind}
    if prior is not None and (prior["source"], prior["sha256"]) != (source, sha256):
        raise RunInputError(f"Conflicting asset definitions for {path}")
    assets[path] = entry


def _write_verified(archive, entry):
    source = Path(entry["source"])
    digest = hashlib.sha256()
    with source.open("rb") as stream, archive.open(entry["path"], "w") as target:
        while chunk := stream.read(4 * 1024 * 1024):
            digest.update(chunk)
            target.write(chunk)
    if digest.hexdigest() != entry["sha256"]:
        raise RunInputError(f"Asset changed while packaging: {source}")
    entry["size"] = source.stat().st_size
    entry.pop("source")


def package_release(data_root, catalog_root, auxiliary_root, output):
    data_root = Path(data_root).resolve(strict=True)
    catalog_root = Path(catalog_root).resolve(strict=True)
    auxiliary_root = Path(auxiliary_root).resolve(strict=True)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    settings = type("Settings", (), {
        "data_root": data_root, "catalog_root": catalog_root, "auxiliary_root": auxiliary_root,
    })()
    inventory = build_full_inventory(settings)
    auxiliary = {}
    bundle_files = []
    archive_records = {}

    for spec in DATASETS:
        manifest = load_manifest(settings, spec.dataset_id)
        assets = {}
        for scope in manifest["scopes"].values():
            for sample in scope["samples"]:
                for kind in ("infrared", "visible", "label"):
                    asset = sample.get(kind)
                    if not asset:
                        continue
                    relative = f"data/{manifest['relative_root']}/{asset['path']}"
                    source = checked_path(data_root, f"{manifest['relative_root']}/{asset['path']}")
                    _register(assets, relative, source, asset["sha256"], kind)

                if spec.dataset_id in ("m3fd", "fmb"):
                    if spec.dataset_id not in auxiliary:
                        auxiliary[spec.dataset_id] = load_auxiliary_manifest(auxiliary_root, manifest)
                    inputs = attach_auxiliary_inputs(
                        auxiliary[spec.dataset_id], sample, ("vis_sam", "inf_sam")
                    )
                    for kind, asset in inputs.items():
                        source = checked_path(auxiliary_root, asset["path"])
                        relative = f"auxiliary/{asset['path']}"
                        _register(assets, relative, source, asset["sha256"], kind)

        name = f"dataset-{spec.dataset_id}.zip"
        archive_path = output / name
        file_records = []
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for entry in sorted(assets.values(), key=lambda item: item["path"]):
                _write_verified(archive, entry)
                file_records.append(entry)
            archive.writestr("bundle-manifest.json", json.dumps({
                "dataset_id": spec.dataset_id,
                "dataset_manifest_sha256": manifest["manifest_sha256"],
                "files": file_records,
            }, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        archive_records[name] = {
            "sha256": file_digest(archive_path), "size": archive_path.stat().st_size,
            "file_count": len(file_records),
        }
        bundle_files.extend(file_records)

        catalog_path = catalog_root / f"{spec.dataset_id}.json"
        bundle_files.append({
            "path": f"catalog/{spec.dataset_id}.json", "source": str(catalog_path),
            "sha256": file_digest(catalog_path), "kind": "catalog",
        })
        auxiliary_path = auxiliary_root / f"{spec.dataset_id}.json"
        if auxiliary_path.is_file():
            bundle_files.append({
                "path": f"auxiliary/{spec.dataset_id}.json", "source": str(auxiliary_path),
                "sha256": file_digest(auxiliary_path), "kind": "auxiliary_manifest",
            })

    inventory_path = output / "samples.json"
    inventory_path.write_text(json.dumps(inventory, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                              encoding="utf-8")
    bundle_files.append({
        "path": "deployment/samples.json", "source": str(inventory_path),
        "sha256": file_digest(inventory_path), "kind": "deployment_inventory",
    })

    metadata_name = "dataset-metadata.zip"
    metadata_path = output / metadata_name
    with zipfile.ZipFile(metadata_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for entry in bundle_files:
            if entry["kind"] not in ("catalog", "auxiliary_manifest", "deployment_inventory"):
                continue
            source = Path(entry["source"])
            archive.write(source, entry["path"])
    archive_records[metadata_name] = {
        "sha256": file_digest(metadata_path), "size": metadata_path.stat().st_size,
        "file_count": sum(entry["kind"] in ("catalog", "auxiliary_manifest", "deployment_inventory")
                           for entry in bundle_files),
    }
    (output / "release-manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "dataset_manifests": {
            spec.dataset_id: load_manifest(settings, spec.dataset_id)["manifest_sha256"]
            for spec in DATASETS
        },
        "inventory_sha256": file_digest(inventory_path),
        "archives": archive_records,
        "files": [{key: value for key, value in entry.items() if key != "source"}
                  for entry in bundle_files],
    }, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--catalog-root", type=Path, required=True)
    parser.add_argument("--auxiliary-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = package_release(args.data_root, args.catalog_root, args.auxiliary_root, args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print(result)


if __name__ == "__main__":
    main()
