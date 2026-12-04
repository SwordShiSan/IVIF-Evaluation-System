"""Verify and extract one dataset or metadata bundle into a candidate release."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


METADATA_KINDS = {"catalog", "auxiliary_manifest", "deployment_inventory"}


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_name(name):
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or "\\" in name
            or any(part in ("", ".", "..") for part in path.parts)):
        raise ValueError(f"Invalid archive path: {name}")
    return path


def install(archive_path, release_manifest_path, release_root):
    archive_path = Path(archive_path).resolve(strict=True)
    release_manifest = json.loads(Path(release_manifest_path).read_bytes())
    archive_record = release_manifest["archives"].get(archive_path.name)
    if archive_record is None or digest_file(archive_path) != archive_record["sha256"]:
        raise ValueError(f"Archive digest differs: {archive_path.name}")
    release_root = Path(release_root).resolve()
    release_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)):
            raise ValueError("Archive contains duplicate paths")
        for entry in entries:
            _safe_name(entry.filename)
            if entry.external_attr >> 16 & 0o170000 == 0o120000:
                raise ValueError(f"Archive contains a symbolic link: {entry.filename}")

        if archive_path.name == "dataset-metadata.zip":
            expected = {
                entry["path"]: entry for entry in release_manifest["files"]
                if entry["kind"] in METADATA_KINDS
            }
            if set(names) != set(expected):
                raise ValueError("Metadata archive entries differ from the release manifest")
        else:
            if "bundle-manifest.json" not in names:
                raise ValueError("Dataset archive has no bundle manifest")
            bundle = json.loads(archive.read("bundle-manifest.json"))
            if bundle.get("dataset_manifest_sha256") != release_manifest["dataset_manifests"].get(
                    bundle.get("dataset_id")):
                raise ValueError("Dataset bundle is bound to a different catalog manifest")
            expected = {entry["path"]: entry for entry in bundle["files"]}
            published = {entry["path"]: entry for entry in release_manifest["files"]}
            if any(path not in published or published[path]["sha256"] != item["sha256"]
                   for path, item in expected.items()):
                raise ValueError("Dataset bundle differs from the release manifest")
            if set(names) != set(expected) | {"bundle-manifest.json"}:
                raise ValueError("Dataset archive entries differ from its bundle manifest")

        extracted = 0
        for name, record in expected.items():
            relative = _safe_name(name)
            target = release_root.joinpath(*relative.parts)
            current = release_root
            for part in relative.parts[:-1]:
                current = current / part
                if current.exists() and current.is_symlink():
                    raise ValueError(f"Release path contains a symbolic link: {name}")
                current.mkdir(exist_ok=True)
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"Refusing to overwrite a release asset: {name}")
            partial = target.with_name(target.name + ".partial")
            try:
                digest = hashlib.sha256()
                with archive.open(name) as source, partial.open("wb") as output:
                    while chunk := source.read(4 * 1024 * 1024):
                        digest.update(chunk)
                        output.write(chunk)
                if digest.hexdigest() != record["sha256"]:
                    raise ValueError(f"Extracted asset digest differs: {name}")
                if "size" in record and partial.stat().st_size != record["size"]:
                    raise ValueError(f"Extracted asset size differs: {name}")
                partial.replace(target)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
            extracted += 1
    return extracted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("release_manifest", type=Path)
    parser.add_argument("release_root", type=Path)
    args = parser.parse_args()
    try:
        count = install(args.archive, args.release_manifest, args.release_root)
    except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as error:
        parser.error(str(error))
    print(f"Installed and verified {count} files from {args.archive.name}")


if __name__ == "__main__":
    main()
