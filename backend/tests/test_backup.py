import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluation.backup import create_backup, restore_backup
from evaluation.run_store import RunStore, runs


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.state = self.root / "state"
        self.store = RunStore(self.state / "runs.sqlite3")
        self.addCleanup(self.store.engine.dispose)
        self.snapshot = {"dataset_id": "fmb", "scope": "val", "samples": [], "model_id": "m",
                         "model": {"name": "model"}, "device": "cpu"}

    def add_run(self, status="SUCCEEDED"):
        identifier = "a" * 32
        self.store.put(runs, identifier, status=status, request_key=identifier, preview_id=identifier,
                       snapshot=self.snapshot, created_at="2026-12-03T00:00:00+00:00",
                       updated_at="2026-12-03T00:00:00+00:00", result={"csv": ["summary.csv"]})
        if status == "SUCCEEDED":
            path = self.state / "runs" / identifier
            path.mkdir(parents=True)
            (path / "summary.csv").write_text("metric\nen\n", encoding="utf-8")
        return identifier

    def test_backup_and_restore_preserve_legacy_report_files(self):
        identifier = self.add_run()
        archive = self.root / "state.zip"
        report = create_backup(self.state, archive)
        target = self.root / "restored"
        restored = restore_backup(archive, target)
        self.assertEqual(report["sha256"], restored["sha256"])
        self.assertEqual((target / "runs" / identifier / "summary.csv").read_text(encoding="utf-8"),
                         "metric\nen\n")
        with closing(sqlite3.connect(target / "runs.sqlite3")) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_backup_refuses_queued_or_running_runs(self):
        self.add_run("QUEUED")
        with self.assertRaisesRegex(ValueError, "drain/stop workers"):
            create_backup(self.state, self.root / "state.zip")

    def test_restore_refuses_to_overwrite_existing_files(self):
        self.add_run()
        archive = self.root / "state.zip"
        create_backup(self.state, archive)
        target = self.root / "existing"
        target.mkdir()
        (target / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            restore_backup(archive, target)
        self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
