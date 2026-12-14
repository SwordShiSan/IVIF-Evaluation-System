"""Locate primary and historical run records without opening history for writing."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from sqlalchemy import select

from .run_inputs import RunInputError
from .run_store import models, runs


STATUSES = ("QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED")
SUMMARY_FIELDS = ("id", "status", "created_at", "updated_at", "result", "snapshot", "progress")


def _decode(row):
    record = dict(row)
    for key in ("snapshot", "result", "progress"):
        if key in record and record[key] is not None:
            record[key] = json.loads(record[key])
    return record


class RunHistory:
    def __init__(self, store, primary, sources=None):
        self.store = store
        self.roots = {"main": primary.resolve()}
        if sources is None:
            return
        configured = json.loads(sources.read_bytes())
        if not isinstance(configured, dict):
            raise RunInputError("History sources must be a JSON object")
        for name, value in configured.items():
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name) or name == "main":
                raise RunInputError(f"Invalid history source name: {name}")
            if not isinstance(value, str):
                raise RunInputError(f"Invalid history root for {name}")
            root = (sources.parent / Path(value)).resolve()
            if root in self.roots.values() or not (root / "runs.sqlite3").is_file():
                raise RunInputError(f"Invalid or duplicate history root: {name}")
            self.roots[name] = root

    def read(self, source, where="", params=(), *, upper=None):
        if source == "main":
            with self.store.engine.connect() as connection:
                columns = {row["name"] for row in connection.exec_driver_sql("PRAGMA table_info(runs)").mappings()}
                fields = ", ".join(field for field in SUMMARY_FIELDS if field in columns)
                statement = f"SELECT {fields} FROM runs {where} ORDER BY created_at DESC, id DESC"
                if upper is not None:
                    statement += " LIMIT ?"
                    params = (*params, upper)
                rows = connection.exec_driver_sql(statement, params).mappings().all()
                return [_decode(row) for row in rows]
        # The archive may use WAL. Never run schema initialization or set its journal mode.
        database = self.roots[source] / "runs.sqlite3"
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(runs)")}
            fields = ", ".join(field for field in SUMMARY_FIELDS if field in columns)
            statement = f"SELECT {fields} FROM runs {where} ORDER BY created_at DESC, id DESC"
            if upper is not None:
                statement += " LIMIT ?"
                params = (*params, upper)
            return [_decode(row) for row in connection.execute(statement, params)]

    def get(self, source, run_id):
        if source not in self.roots or not re.fullmatch(r"[a-f0-9]{32}", run_id):
            return None
        if source == "main":
            return self.store.get(runs, run_id)
        return next(iter(self.read(source, "WHERE id = ?", (run_id,), upper=1)), None)

    def list_runs(self, filters, *, limit, offset):
        source = filters.get("source")
        if source and source not in self.roots:
            raise RunInputError("Unknown history source")
        expressions = {"dataset_id": "json_extract(snapshot, '$.dataset_id')",
                       "model_id": "json_extract(snapshot, '$.model_id')", "status": "status",
                       "purpose": "COALESCE(json_extract(snapshot, '$.purpose'), 'historical')"}
        where, values = [], []
        for key, field in expressions.items():
            if filters.get(key):
                where.append(f"{field} = ?")
                values.append(filters[key])
        clause = "WHERE " + " AND ".join(where) if where else ""
        records = [(name, record)
                   for name in ([source] if source else self.roots)
                   for record in self.read(name, clause, tuple(values), upper=limit + offset + 1)]
        records.sort(key=lambda pair: (pair[1]["created_at"], pair[1]["id"], pair[0]), reverse=True)
        return records[offset:offset + limit], len(records) > offset + limit

    def model_packages(self):
        from .training import with_configured_training
        with self.store.engine.connect() as connection:
            return [dict(model_id=row.id, **with_configured_training(row.package))
                    for row in connection.execute(select(models))]


def run_item(source, record):
    snapshot = record["snapshot"]
    return {key: record[key] for key in ("id", "status", "created_at", "updated_at", "result")} | {
        "attempt_count": record.get("attempt_count", 0),
        "attempt_started_at": record.get("attempt_started_at"),
        "lease_expires_at": record.get("lease_expires_at"),
        "last_error": record.get("last_error"), "worker_id": record.get("worker_id"),
        "source": source, "dataset_id": snapshot["dataset_id"], "scope": snapshot["scope"],
        "condition": snapshot.get("condition"), "model_id": snapshot["model_id"],
        "model_name": snapshot["model"]["name"], "device": snapshot["device"],
        "planned_count": len(snapshot["samples"]), "task_protocol": snapshot.get("task_protocol"),
        "purpose": snapshot.get("purpose", "historical"), "progress": record.get("progress"),
    }
