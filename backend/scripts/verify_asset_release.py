"""Verify every published asset against package_full_assets.py's release manifest."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


def verify(root, manifest_path):
    root = Path(root).resolve(strict=True)
    manifest = json.loads(Path(manifest_path).read_bytes())
    checked = 0
    expected_files = {entry["path"]: entry for entry in manifest["files"]}
    archive_paths = [root / name for name in manifest.get("archives", {})]
    source_package = any(path.exists() for path in archive_paths)

    def validate_name(name):
        relative = PurePosixPath(name)
        if relative.is_absolute() or "\\" in name or any(part in ("", ".", "..") for part in relative.parts):
            raise ValueError(f"Invalid path in release manifest: {name}")
        return relative

    # Check the generated upload package. Hashes are streamed from ZIP entries, so
    # validation does not require expanding another full copy of the datasets.
    if source_package:
        covered = set()
        for name, record in manifest["archives"].items():
            archive_path = root / name
            if not archive_path.is_file():
                raise ValueError(f"Missing release archive: {name}")
            digest = hashlib.sha256()
            with archive_path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != record["sha256"] or archive_path.stat().st_size != record["size"]:
                raise ValueError(f"Release archive digest differs: {name}")
            with zipfile.ZipFile(archive_path) as archive:
                names = [item.filename for item in archive.infolist()]
                if len(names) != len(set(names)):
                    raise ValueError(f"Archive contains duplicate paths: {name}")
                if name == "dataset-metadata.zip":
                    selected = {key: value for key, value in expected_files.items()
                                if value["kind"] in {"catalog", "auxiliary_manifest", "deployment_inventory"}}
                    if set(names) != set(selected):
                        raise ValueError("Metadata archive entries differ from the release manifest")
                else:
                    bundle = json.loads(archive.read("bundle-manifest.json"))
                    if bundle.get("dataset_id") not in manifest["dataset_manifests"] or bundle.get(
                            "dataset_manifest_sha256") != manifest["dataset_manifests"][bundle["dataset_id"]]:
                        raise ValueError(f"Dataset archive manifest differs: {name}")
                    selected = {item["path"]: item for item in bundle["files"]}
                    if "bundle-manifest.json" not in names or set(names) != set(selected) | {"bundle-manifest.json"}:
                        raise ValueError(f"Dataset archive entries differ from its bundle manifest: {name}")
                    if any(key not in expected_files or expected_files[key]["sha256"] != value["sha256"]
                           for key, value in selected.items()):
                        raise ValueError(f"Dataset archive assets differ from release manifest: {name}")
                for key, item in selected.items():
                    validate_name(key)
                    file_hash = hashlib.sha256()
                    size = 0
                    with archive.open(key) as stream:
                        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                            file_hash.update(chunk)
                            size += len(chunk)
                    if file_hash.hexdigest() != item["sha256"] or ("size" in item and size != item["size"]):
                        raise ValueError(f"Release asset digest differs: {key}")
                    if key in covered:
                        raise ValueError(f"Duplicate release asset across archives: {key}")
                    covered.add(key)
                    checked += 1
        if covered != set(expected_files):
            missing = sorted(set(expected_files) - covered)
            extra = sorted(covered - set(expected_files))
            raise ValueError(f"Archive coverage differs from release manifest (missing={missing[:3]}, extra={extra[:3]})")

    # Verify an installed release tree (the server-side post-extraction check).
    else:
        for entry in manifest["files"]:
            relative = validate_name(entry["path"])
            path = root.joinpath(*relative.parts)
            current = root
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError(f"Linked release asset: {entry['path']}")
            path = path.resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError(f"Missing release asset: {entry['path']}")
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != entry["sha256"]:
                raise ValueError(f"Release asset digest differs: {entry['path']}")
            if "size" in entry and path.stat().st_size != entry["size"]:
                raise ValueError(f"Release asset size differs: {entry['path']}")
            checked += 1
    inventory = root / ("samples.json" if source_package else "deployment/samples.json")
    if hashlib.sha256(inventory.read_bytes()).hexdigest() != manifest["inventory_sha256"]:
        raise ValueError("Deployment inventory digest differs")
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_root", type=Path)
    parser.add_argument("release_manifest", type=Path)
    args = parser.parse_args()
    try:
        count = verify(args.release_root, args.release_manifest)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(f"Verified {count} release files")


if __name__ == "__main__":
    main()
