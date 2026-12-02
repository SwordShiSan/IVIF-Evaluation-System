"""SQLite-backed model versions, frozen previews and asynchronous runs."""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool


schema = MetaData()
models = Table("model_packages", schema,
               Column("id", String, primary_key=True), Column("package", JSON, nullable=False))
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
)


def now():
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)), poolclass=NullPool, connect_args={"timeout": 10},
        )

        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode = WAL")
            # Serialize schema initialization when API and worker start together.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            schema.create_all(connection)

    def put(self, table, key, **values):
        with self.engine.begin() as connection:
            connection.execute(insert(table).values(id=key, **values).on_conflict_do_nothing())

    def get(self, table, key):
        with self.engine.connect() as connection:
            row = connection.execute(select(table).where(table.c.id == key)).mappings().first()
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

    def claim(self):
        first_queued = (select(runs.c.id).where(runs.c.status == "QUEUED")
                        .order_by(runs.c.created_at, runs.c.id).limit(1).scalar_subquery())
        with self.engine.begin() as connection:
            row = connection.execute(
                runs.update().where(runs.c.id == first_queued, runs.c.status == "QUEUED")
                .values(status="RUNNING", updated_at=now()).returning(runs)
            ).mappings().first()
            return dict(row) if row else None

    def finish(self, run_id, status, result):
        with self.engine.begin() as connection:
            connection.execute(runs.update().where(
                runs.c.id == run_id, runs.c.status == "RUNNING",
            ).values(status=status, result=result, updated_at=now()))
