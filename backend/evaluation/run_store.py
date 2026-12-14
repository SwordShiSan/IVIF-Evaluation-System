"""SQLite-backed model versions, frozen previews and asynchronous runs."""

from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

from sqlalchemy import JSON, Column, Integer, MetaData, String, Table, UniqueConstraint, create_engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool


schema = MetaData()
models = Table("model_packages", schema,
               Column("id", String, primary_key=True), Column("package", JSON, nullable=False))
algorithm_catalog = Table(
    "algorithm_catalog", schema,
    Column("model_id", String, primary_key=True),
    Column("algorithm_id", String, nullable=False),
    Column("version", String, nullable=False),
    Column("status", String, nullable=False),
    Column("metadata", JSON, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    UniqueConstraint("algorithm_id", "version", name="uq_algorithm_catalog_version"),
)
dataset_catalog = Table(
    "dataset_catalog", schema,
    Column("release_id", String, primary_key=True),
    Column("dataset_id", String, nullable=False),
    Column("version", String, nullable=False),
    Column("status", String, nullable=False),
    Column("manifest_sha256", String, nullable=False),
    Column("manifest_path", String, nullable=False),
    Column("source", JSON, nullable=False),
    Column("cleaning_report", JSON, nullable=False),
    Column("created_at", String, nullable=False),
    Column("published_at", String),
    Column("updated_at", String, nullable=False),
    UniqueConstraint("dataset_id", "version", name="uq_dataset_catalog_version"),
)
asset_jobs = Table(
    "asset_jobs", schema,
    Column("id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("status", String, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("result", JSON),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
)
previews = Table("previews", schema,
                 Column("id", String, primary_key=True), Column("snapshot", JSON, nullable=False))
runs = Table(
    "runs", schema,
    Column("id", String, primary_key=True),
    Column("request_key", String, nullable=False, unique=True),
    Column("preview_id", String, nullable=False),
    Column("status", String, nullable=False),
    Column("snapshot", JSON, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    Column("result", JSON),
    Column("attempt_count", Integer, nullable=False, default=0),
    Column("worker_id", String),
    Column("lease_token", String),
    Column("lease_expires_at", String),
    Column("attempt_started_at", String),
    Column("last_error", String),
    Column("progress", JSON),
)


def now():
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        journal_mode = os.environ.get("IVIF_SQLITE_JOURNAL_MODE", "WAL").upper()
        if journal_mode not in {"WAL", "DELETE"}:
            raise ValueError("IVIF_SQLITE_JOURNAL_MODE must be WAL or DELETE")
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)), poolclass=NullPool, connect_args={"timeout": 10},
        )

        with self.engine.begin() as connection:
            connection.exec_driver_sql(f"PRAGMA journal_mode = {journal_mode}")
            # Serialize schema initialization when API and worker start together.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            schema.create_all(connection)
            # Existing phase 2–5 databases are upgraded in place without rewriting history.
            existing = {row["name"] for row in connection.exec_driver_sql("PRAGMA table_info(runs)").mappings()}
            for name, declaration in (
                ("attempt_count", "INTEGER NOT NULL DEFAULT 0"), ("worker_id", "VARCHAR"),
                ("lease_token", "VARCHAR"), ("lease_expires_at", "VARCHAR"),
                ("attempt_started_at", "VARCHAR"), ("last_error", "VARCHAR"), ("progress", "JSON"),
            ):
                if name not in existing:
                    connection.exec_driver_sql(f"ALTER TABLE runs ADD COLUMN {name} {declaration}")

    def put(self, table, key, **values):
        with self.engine.begin() as connection:
            connection.execute(insert(table).values(id=key, **values).on_conflict_do_nothing())

    def get(self, table, key):
        primary_key, = table.primary_key.columns
        with self.engine.connect() as connection:
            row = connection.execute(select(table).where(primary_key == key)).mappings().first()
            return dict(row) if row else None

    def by_request(self, request_key):
        with self.engine.connect() as connection:
            row = connection.execute(
                select(runs).where(runs.c.request_key == request_key)
            ).mappings().first()
            return dict(row) if row else None

    def submit(self, run_id, request_key, preview):
        timestamp = now()
        with self.engine.begin() as connection:
            connection.execute(insert(runs).values(
                id=run_id, request_key=request_key, preview_id=preview["id"], status="QUEUED",
                snapshot=preview["snapshot"], created_at=timestamp, updated_at=timestamp,
            ).on_conflict_do_nothing(index_elements=[runs.c.request_key]))
            return dict(connection.execute(
                select(runs).where(runs.c.request_key == request_key)
            ).mappings().one())

    def claim(self, worker_id="worker", *, lease_seconds=30, max_attempts=2, device=None):
        timestamp = datetime.now(timezone.utc)
        current = timestamp.isoformat()
        expires = (timestamp + timedelta(seconds=lease_seconds)).isoformat()
        token = uuid4().hex
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            # Runs that have exhausted their attempts become terminal instead of remaining stuck.
            connection.execute(runs.update().where(
                runs.c.status == "RUNNING", runs.c.lease_expires_at < current,
                runs.c.attempt_count >= max_attempts,
            ).values(status="FAILED", last_error="Worker lease expired after the retry limit",
                     worker_id=None, lease_token=None, lease_expires_at=None, updated_at=current))
            eligible = ((runs.c.status == "QUEUED") | (
                (runs.c.status == "RUNNING") & (runs.c.lease_expires_at < current)
                & (runs.c.attempt_count < max_attempts)))
            if device is not None:
                active = connection.execute(select(runs.c.id).where(
                    runs.c.status == "RUNNING", runs.c.lease_expires_at >= current,
                    func.json_extract(runs.c.snapshot, "$.device") == device,
                ).limit(1)).first()
                if active:
                    return None
                eligible = eligible & (func.json_extract(runs.c.snapshot, "$.device") == device)
            candidate = connection.execute(
                select(runs.c.id).where(eligible).order_by(runs.c.created_at, runs.c.id).limit(1)
            ).scalar_one_or_none()
            if candidate is None:
                return None
            claimed = connection.execute(
                runs.update().where(runs.c.id == candidate, eligible)
                .values(status="RUNNING", worker_id=worker_id, lease_token=token,
                        lease_expires_at=expires, attempt_started_at=current,
                        attempt_count=runs.c.attempt_count + 1, updated_at=current)
            )
            if claimed.rowcount != 1:
                return None
            row = connection.execute(select(runs).where(runs.c.id == candidate)).mappings().one()
            return dict(row)

    def cancel_queued(self, run_id):
        timestamp = now()
        with self.engine.begin() as connection:
            result = connection.execute(runs.update().where(
                runs.c.id == run_id, runs.c.status == "QUEUED",
            ).values(status="CANCELLED", worker_id=None, lease_token=None, lease_expires_at=None,
                     updated_at=timestamp))
            return result.rowcount == 1

    def device_queue_counts(self):
        counts = {}
        with self.engine.connect() as connection:
            rows = connection.execute(select(runs.c.status, runs.c.snapshot).where(
                runs.c.status.in_(("QUEUED", "RUNNING")),
            )).all()
        for status, snapshot in rows:
            device = snapshot.get("device") if isinstance(snapshot, dict) else None
            if not isinstance(device, str):
                continue
            row = counts.setdefault(device, {"queued_runs": 0, "running_runs": 0})
            row["queued_runs" if status == "QUEUED" else "running_runs"] += 1
        return counts

    def renew(self, run_id, lease_token, *, lease_seconds=30):
        timestamp = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            result = connection.execute(runs.update().where(
                runs.c.id == run_id, runs.c.status == "RUNNING", runs.c.lease_token == lease_token,
            ).values(lease_expires_at=(timestamp + timedelta(seconds=lease_seconds)).isoformat(),
                     updated_at=timestamp.isoformat()))
            return result.rowcount == 1

    def set_progress(self, run_id, lease_token, progress):
        """Persist progress only while this attempt still owns the active lease."""
        timestamp = now()
        with self.engine.begin() as connection:
            result = connection.execute(runs.update().where(
                runs.c.id == run_id, runs.c.status == "RUNNING", runs.c.lease_token == lease_token,
            ).values(progress=progress, updated_at=timestamp))
            return result.rowcount == 1

    def release_for_retry(self, run_id, lease_token, error, *, max_attempts=2):
        timestamp = now()
        with self.engine.begin() as connection:
            row = connection.execute(select(runs).where(
                runs.c.id == run_id, runs.c.status == "RUNNING", runs.c.lease_token == lease_token,
            )).mappings().first()
            if row is None:
                return False
            terminal = row["attempt_count"] >= max_attempts
            connection.execute(runs.update().where(runs.c.id == run_id, runs.c.lease_token == lease_token).values(
                status="FAILED" if terminal else "QUEUED", last_error=str(error)[:2000],
                worker_id=None, lease_token=None, lease_expires_at=None, updated_at=timestamp,
                **({"result": {"error": str(error)[:2000], "attempt_count": row["attempt_count"]}}
                   if terminal else {}),
            ))
            return True

    def finish(self, run_id, lease_token, status, result):
        with self.engine.begin() as connection:
            update = connection.execute(runs.update().where(
                runs.c.id == run_id, runs.c.status == "RUNNING", runs.c.lease_token == lease_token,
            ).values(status=status, result=result, worker_id=None, lease_token=None,
                     lease_expires_at=None, last_error=result.get("error"), updated_at=now()))
            return update.rowcount == 1


def published_run_directory(state_root, record):
    """Resolve an immutable output path while retaining the legacy layout."""
    root = state_root.resolve()
    relative = (record.get("result") or {}).get("output_directory") or f"runs/{record['id']}"
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root / "runs") or not candidate.is_dir():
        raise FileNotFoundError(f"Published output directory is missing for run {record['id']}")
    return candidate
