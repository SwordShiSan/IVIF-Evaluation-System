import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.migrate_state_to_nas import migrate


class StateMigrationTests(unittest.TestCase):
    def test_migration_rejects_active_run_and_ai_catalog_jobs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            database = sqlite3.connect(source / "runs.sqlite3")
            database.executescript("""
                CREATE TABLE runs(id TEXT, status TEXT, created_at TEXT, updated_at TEXT, result TEXT);
                CREATE TABLE asset_jobs(id TEXT, status TEXT);
                CREATE TABLE ai_jobs(id TEXT, status TEXT);
            """)
            database.execute("INSERT INTO runs VALUES ('run-1','SUCCEEDED','a','b','{}')")
            database.execute("INSERT INTO asset_jobs VALUES ('catalog-1','QUEUED')")
            database.execute("INSERT INTO ai_jobs VALUES ('ai-1','RUNNING')")
            database.commit()
            database.close()

            with self.assertRaisesRegex(ValueError, "Drain all run, catalog and AI queues"):
                migrate(source, root / "destination", root / "backup.zip", authorized_root=root)
            self.assertFalse((root / "backup.zip").exists())
            self.assertFalse((root / "destination").exists())


if __name__ == "__main__":
    unittest.main()
