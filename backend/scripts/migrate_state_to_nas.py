"""Back up, restore, and verify a quiescent workbench state on the authorized NAS."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation.backup import create_backup, restore_backup


AUTHORIZED_ROOT = Path("/nas/lailihao103/projects/IVIF-Evaluation-System-Stage6")


def _state_rows(root: Path):
    with closing(sqlite3.connect(root / "runs.sqlite3")) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise ValueError(f"SQLite integrity check failed at {root}: {integrity}")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
        result_column = "result" if "result" in columns else "NULL"
        rows = connection.execute(
            f"SELECT id, status, created_at, updated_at, {result_column} FROM runs ORDER BY id"
        ).fetchall()
        active = [row[0] for row in rows if row[1] in {"QUEUED", "RUNNING"}]
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("asset_jobs", "ai_jobs"):
            if table in tables:
                active.extend(row[0] for row in connection.execute(
                    f'SELECT id FROM "{table}" WHERE status IN (?, ?)', ("QUEUED", "RUNNING")))
        if active:
            raise ValueError("Drain all run, catalog and AI queues before state migration: "
                             + ", ".join(active[:30]))
        return rows


def migrate(source: Path, destination: Path, archive: Path, *, authorized_root=AUTHORIZED_ROOT):
    root = authorized_root.resolve(strict=True)
    source = source.resolve(strict=True)
    destination = destination.resolve()
    archive = archive.resolve()
    if not source.is_dir() or source == destination:
        raise ValueError("Source and destination must be distinct state directories")
    if not destination.is_relative_to(root) or not archive.is_relative_to(root):
        raise ValueError("Destination and backup must remain under the authorized NAS project")
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError("NAS state destination must be empty")
    source_rows = _state_rows(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    archive.parent.mkdir(parents=True, exist_ok=True)
    backup = create_backup(source, archive)

    rehearsal = Path(mkdtemp(prefix="restore-check-", dir=destination.parent))
    try:
        restore_backup(archive, rehearsal)
        rehearsal_rows = _state_rows(rehearsal)
        if rehearsal_rows != source_rows:
            raise ValueError("Empty-directory restore differs from the source SQLite records")
    finally:
        shutil.rmtree(rehearsal)

    restore_backup(archive, destination)
    with closing(sqlite3.connect(destination / "runs.sqlite3")) as connection:
        connection.execute("PRAGMA journal_mode=DELETE")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    destination_rows = _state_rows(destination)
    if destination_rows != source_rows or integrity != "ok":
        raise ValueError("NAS state verification failed after restore")
    status_counts = {}
    for row in destination_rows:
        status_counts[row[1]] = status_counts.get(row[1], 0) + 1
    return {"source": str(source), "destination": str(destination), "archive": backup["path"],
            "archive_sha256": backup["sha256"], "files": backup["files"],
            "run_count": len(destination_rows), "status_counts": status_counts,
            "integrity_check": integrity, "journal_mode": "DELETE",
            "empty_directory_restore": "passed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(migrate(args.source, args.destination, args.archive), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
