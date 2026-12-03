"""Create and restore checksummed, quiescent evaluation-state bundles."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .run_inputs import checked_path, file_digest


def _inventory(root):
    database = root / "runs.sqlite3"
    if not database.is_file():
        raise ValueError("runs.sqlite3 is missing")
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT id, status, result FROM runs").fetchall()
    busy = [run_id for run_id, status, _ in rows if status in {"QUEUED", "RUNNING"}]
    if busy:
        raise ValueError("Stop API writes and drain/stop workers before backup; active runs: " + ", ".join(busy))
    relative = {"runs.sqlite3"}
    for run_id, status, encoded in rows:
        if status in {"SUCCEEDED", "PARTIAL", "FAILED"}:
            result = json.loads(encoded) if encoded else {}
            path = result.get("output_directory") or f"runs/{run_id}"
            if not path.startswith("runs/") or "\\" in path:
                raise ValueError(f"Invalid output path in run {run_id}")
            candidate = root / path
            if candidate.is_dir():
                relative.add(path)
    return sorted(relative)


def create_backup(state_root, destination):
    root = Path(state_root).resolve()
    output = Path(destination).resolve()
    if output.exists():
        raise FileExistsError(f"Backup destination already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    paths = _inventory(root)
    # Keep staged paths near the archive so Windows sandbox Temp prefixes do
    # not push nested run artifact paths past MAX_PATH.
    with TemporaryDirectory(prefix="ivif-backup-", dir=output.parent) as temporary:
        stage = Path(temporary)
        # Use SQLite's online backup API so an existing WAL is checkpointed consistently.
        with closing(sqlite3.connect(root / "runs.sqlite3")) as source:
            with closing(sqlite3.connect(stage / "runs.sqlite3")) as target:
                source.backup(target)
                check = target.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise ValueError(f"SQLite backup integrity check failed: {check}")
        staged = ["runs.sqlite3"]
        for relative in paths[1:]:
            source = checked_path(root, relative, directory=True)
            target = stage / relative
            shutil.copytree(source, target)
            staged.append(relative)
        hashes = {}
        for relative in staged:
            path = stage / relative
            if path.is_dir():
                for item in path.rglob("*"):
                    if item.is_file():
                        hashes[item.relative_to(stage).as_posix()] = file_digest(item)
            else:
                hashes[relative] = file_digest(path)
        (stage / "backup-manifest.json").write_text(json.dumps({
            "schema_version": 1, "files": hashes,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=3) as archive:
            for item in sorted(stage.rglob("*")):
                if item.is_file():
                    archive.write(item, item.relative_to(stage).as_posix())
    return {"path": str(output), "files": len(hashes), "sha256": file_digest(output)}


def restore_backup(archive_path, destination):
    source = Path(archive_path).resolve()
    target = Path(destination).resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("Restore destination must be empty; existing files were not changed")
    target.mkdir(parents=True, exist_ok=True)
    with ZipFile(source) as archive:
        names = archive.namelist()
        if any(PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts or "\\" in name
               for name in names):
            raise ValueError("Backup contains an unsafe archive path")
        if "backup-manifest.json" not in names or "runs.sqlite3" not in names:
            raise ValueError("Backup is missing its manifest or database")
        manifest = json.loads(archive.read("backup-manifest.json"))
        expected = manifest.get("files", {})
        with TemporaryDirectory(prefix="ivif-restore-", dir=target.parent) as temporary:
            stage = Path(temporary)
            for name in names:
                if name.endswith("/"):
                    continue
                path = stage.joinpath(*PurePosixPath(name).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(name))
            for name, digest in expected.items():
                path = checked_path(stage, name)
                if file_digest(path) != digest:
                    raise ValueError(f"Backup checksum mismatch: {name}")
            if set(expected) != {name for name in names if name not in {"backup-manifest.json"}}:
                raise ValueError("Backup inventory does not match its archive entries")
            with closing(sqlite3.connect(stage / "runs.sqlite3")) as connection:
                check = connection.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise ValueError(f"Restored SQLite integrity check failed: {check}")
            for item in stage.iterdir():
                destination_item = target / item.name
                if destination_item.exists():
                    raise FileExistsError(f"Restore would overwrite: {destination_item}")
                shutil.move(str(item), str(destination_item))
    return {"destination": str(target), "files": len(expected), "sha256": file_digest(source)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("state_root", type=Path)
    backup.add_argument("archive", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("destination", type=Path)
    args = parser.parse_args()
    result = (create_backup(args.state_root, args.archive) if args.command == "backup"
              else restore_backup(args.archive, args.destination))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
