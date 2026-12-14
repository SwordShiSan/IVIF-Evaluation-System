"""Versioned asset catalog APIs and background dataset import jobs."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, jsonify, request, send_file
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from .dataset_import import publish_dataset_release, validate_dataset_import
from .dataset_specs import DATASETS
from .datasets import _digest, _write_json
from .run_inputs import (RunInputError, checked_path, load_manifest, text_field)
from .run_store import algorithm_catalog, asset_jobs, dataset_catalog, models, now


def _slug(value):
    value = re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")
    return value[:60] or "algorithm"


def _algorithm_release(store, model_id):
    return store.get(algorithm_catalog, model_id)


def algorithm_is_published(store, model_id):
    if not isinstance(model_id, str):
        return False
    record = _algorithm_release(store, model_id)
    return record is None or record["status"] == "PUBLISHED"


def ensure_algorithm_release(store, model_id, package, *, algorithm_id=None, version=None,
                             metadata=None, status="PUBLISHED"):
    if store.get(models, model_id) is None:
        raise RunInputError("model_id 未登记")
    if status not in {"PUBLISHED", "RETIRED"}:
        raise RunInputError("算法版本状态无效")
    algorithm_id = algorithm_id or _slug(package.get("name", "algorithm"))
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?", algorithm_id):
        raise RunInputError("algorithm_id 仅可包含小写字母、数字和短横线")
    version = version or model_id[:12]
    if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", version):
        raise RunInputError("算法版本标识无效")
    existing = _algorithm_release(store, model_id)
    if existing:
        if existing["algorithm_id"] != algorithm_id or existing["version"] != version:
            raise RunInputError("已发布算法版本不可更改标识；请使用新模型权重/代码生成新版本")
        return existing
    with store.engine.connect() as connection:
        duplicate = connection.execute(select(algorithm_catalog.c.model_id).where(
            algorithm_catalog.c.algorithm_id == algorithm_id,
            algorithm_catalog.c.version == version).limit(1)).first()
    if duplicate:
        raise RunInputError("algorithm_id 与 version 已被其他模型版本占用")
    timestamp = now()
    record = {"model_id": model_id, "algorithm_id": algorithm_id, "version": version,
              "status": status, "metadata": metadata or {},
              "created_at": timestamp, "updated_at": timestamp}
    with store.engine.begin() as connection:
        connection.execute(insert(algorithm_catalog).values(**record).on_conflict_do_nothing())
        saved = connection.execute(select(algorithm_catalog).where(
            algorithm_catalog.c.model_id == model_id)).mappings().first()
    return dict(saved)


def active_dataset_release(store, dataset_id):
    with store.engine.connect() as connection:
        row = connection.execute(select(dataset_catalog).where(
            dataset_catalog.c.dataset_id == dataset_id,
            dataset_catalog.c.status == "PUBLISHED",
        ).order_by(dataset_catalog.c.published_at.desc(), dataset_catalog.c.version.desc()).limit(1)).mappings().first()
    return dict(row) if row else None


def dataset_has_releases(store, dataset_id):
    with store.engine.connect() as connection:
        return connection.execute(select(dataset_catalog.c.release_id).where(
            dataset_catalog.c.dataset_id == dataset_id).limit(1)).first() is not None


def dataset_is_published(settings, store, dataset_id):
    if not isinstance(dataset_id, str):
        return False
    release = active_dataset_release(store, dataset_id)
    if release:
        try:
            manifest = load_manifest(settings, dataset_id)
            return manifest["manifest_sha256"] == release["manifest_sha256"]
        except (OSError, ValueError, KeyError):
            return False
    if dataset_has_releases(store, dataset_id):
        return False
    return dataset_id in {item.dataset_id for item in DATASETS} and (
        settings.catalog_root / f"{dataset_id}.json"
    ).is_file()


def published_dataset_ids(settings, store):
    identifiers = {item.dataset_id for item in DATASETS
                   if (settings.catalog_root / f"{item.dataset_id}.json").is_file()
                   and dataset_is_published(settings, store, item.dataset_id)}
    with store.engine.connect() as connection:
        rows = connection.execute(select(dataset_catalog.c.dataset_id).where(
            dataset_catalog.c.status == "PUBLISHED").distinct()).all()
    identifiers.update(row[0] for row in rows
                       if dataset_is_published(settings, store, row[0]))
    return sorted(identifiers)


def _job_response(row):
    return {key: row.get(key) for key in ("id", "kind", "status", "result", "created_at", "updated_at")}


def _save_job(store, identifier, kind, payload):
    timestamp = now()
    store.put(asset_jobs, identifier, kind=kind, status="QUEUED", payload=payload,
              result=None, created_at=timestamp, updated_at=timestamp)
    return {"id": identifier, "kind": kind, "status": "QUEUED"}


def recover_catalog_jobs(store):
    with store.engine.begin() as connection:
        rows = connection.execute(select(asset_jobs).where(asset_jobs.c.status == "RUNNING")).mappings().all()
        for row in rows:
            result = dict(row["result"] or {})
            result["error"] = "目录任务在工作进程重启时中断，请重新验证；未发布任何部分版本"
            connection.execute(asset_jobs.update().where(
                asset_jobs.c.id == row["id"], asset_jobs.c.status == "RUNNING"
            ).values(status="FAILED", result=result, updated_at=now()))


def run_catalog_job(settings, store):
    claimed = None
    with store.engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        candidate = connection.execute(select(asset_jobs).where(asset_jobs.c.status == "QUEUED").order_by(
            asset_jobs.c.created_at, asset_jobs.c.id).limit(1)).mappings().first()
        if candidate:
            updated = connection.execute(asset_jobs.update().where(
                asset_jobs.c.id == candidate["id"], asset_jobs.c.status == "QUEUED",
            ).values(status="RUNNING", updated_at=now()))
            if updated.rowcount == 1:
                claimed = dict(connection.execute(select(asset_jobs).where(
                    asset_jobs.c.id == candidate["id"],
                )).mappings().one())
    if claimed is None:
        return False
    row = claimed
    try:
        if row["kind"] == "validate_dataset":
            validated = validate_dataset_import(settings, row["payload"])
            report = validated["report"]
            report_root = settings.asset_root / "reports" / "dataset-drafts"
            report_root.mkdir(parents=True, exist_ok=True)
            report_path = report_root / f"{row['id']}.json"
            _write_json(report_path, report)
            result = {
                "dataset_id": report["dataset_id"], "dataset_version": report.get("dataset_version"),
                "manifest_sha256": report.get("manifest_sha256"), "publishable": report["publishable"],
                "issue_count": report["issue_count"], "unresolved_issue_count": report["unresolved_issue_count"],
                "excluded_count": report["excluded_count"], "sample_counts": report["sample_counts"],
                "scopes": report["scopes"], "issues": report["issues"][:200],
                "issues_truncated": max(0, len(report["issues"]) - 200) + report.get("issues_truncated", 0),
                "report_path": report_path.relative_to(settings.asset_root).as_posix(),
            }
        elif row["kind"] == "publish_dataset":
            result = publish_dataset_release(settings, store, row["payload"]["config"], row["id"])
        else:
            raise RunInputError("未知资产目录任务")
        status = "SUCCEEDED"
    except Exception as error:
        status, result = "FAILED", {"error": str(error)[:3000]}
    with store.engine.begin() as connection:
        connection.execute(asset_jobs.update().where(
            asset_jobs.c.id == row["id"], asset_jobs.c.status == "RUNNING"
        ).values(status=status, result=result, updated_at=now()))
    return True


def _version_rows(store, table, key, value):
    with store.engine.connect() as connection:
        rows = connection.execute(select(table).where(getattr(table.c, key) == value).order_by(
            table.c.updated_at.desc())).mappings().all()
    return [dict(row) for row in rows]


def asset_catalog_blueprint(settings, store, history):
    routes = Blueprint("asset_catalog", __name__)

    def body():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise RunInputError("请求需要 JSON 对象")
        return value

    def find_job(identifier):
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise RunInputError("导入任务标识无效")
        return store.get(asset_jobs, identifier)

    @routes.get("/api/admin/staging-directories")
    def staging_directories():
        root = settings.asset_staging_root
        if root is None or not root.is_dir():
            raise RunInputError("共享暂存目录未配置或不存在")
        items = []
        for path in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
            if path.name.startswith(".") or not path.is_dir():
                continue
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                continue
            items.append({"name": path.name, "relative_path": path.name})
        return jsonify(directories=items)

    @routes.get("/api/admin/algorithms")
    def algorithms():
        rows = []
        for package in history.model_packages():
            model_id = package["model_id"]
            release = _algorithm_release(store, model_id)
            rows.append(package | (release or {
                "algorithm_id": _slug(package.get("name", "algorithm")),
                "version": model_id[:12], "status": "PUBLISHED", "legacy": True,
                "metadata": {},
            }))
        rows.sort(key=lambda row: (row["algorithm_id"], row["version"], row["model_id"]))
        return jsonify(algorithms=rows)

    @routes.get("/api/admin/algorithms/<model_id>")
    def algorithm_detail(model_id):
        package_record = store.get(models, model_id)
        if package_record is None:
            return jsonify(error="算法版本不存在"), 404
        release = _algorithm_release(store, model_id)
        if release is None:
            package = package_record["package"]
            release = {"algorithm_id": _slug(package.get("name", "algorithm")),
                       "version": model_id[:12], "status": "PUBLISHED", "legacy": True,
                       "metadata": {}}
        return jsonify(algorithm=package_record["package"] | release)

    @routes.post("/api/admin/algorithms")
    def register_algorithm_version():
        data = body()
        model_id = text_field(data.get("model_id"), "model_id")
        package_record = store.get(models, model_id)
        if package_record is None:
            raise RunInputError("model_id 未登记；请先完成普通登记或 AI 导入验收")
        metadata = data.get("metadata", {})
        if not isinstance(metadata, dict):
            raise RunInputError("metadata 必须是 JSON 对象")
        if len(json.dumps(metadata, ensure_ascii=False)) > 16_384:
            raise RunInputError("metadata 过大")
        release = ensure_algorithm_release(
            store, model_id, package_record["package"],
            algorithm_id=data.get("algorithm_id"), version=data.get("version"),
            metadata=metadata, status="PUBLISHED",
        )
        return jsonify(algorithm=release), 201

    @routes.post("/api/admin/algorithms/<model_id>/publish")
    def publish_algorithm(model_id):
        package_record = store.get(models, model_id)
        if package_record is None:
            raise RunInputError("算法版本不存在")
        release = _algorithm_release(store, model_id) or ensure_algorithm_release(
            store, model_id, package_record["package"])
        with store.engine.begin() as connection:
            connection.execute(algorithm_catalog.update().where(
                algorithm_catalog.c.model_id == model_id
            ).values(status="PUBLISHED", updated_at=now()))
        return jsonify(algorithm=release | {"status": "PUBLISHED"})

    @routes.post("/api/admin/algorithms/<model_id>/retire")
    def retire_algorithm(model_id):
        package_record = store.get(models, model_id)
        if package_record is None:
            raise RunInputError("算法版本不存在")
        if _algorithm_release(store, model_id) is None:
            ensure_algorithm_release(store, model_id, package_record["package"])
        with store.engine.begin() as connection:
            connection.execute(algorithm_catalog.update().where(
                algorithm_catalog.c.model_id == model_id
            ).values(status="RETIRED", updated_at=now()))
        return jsonify(model_id=model_id, status="RETIRED")

    @routes.get("/api/admin/datasets")
    def datasets():
        releases = []
        with store.engine.connect() as connection:
            rows = connection.execute(select(dataset_catalog).order_by(
                dataset_catalog.c.dataset_id, dataset_catalog.c.published_at.desc())).mappings().all()
        for row in rows:
            release = dict(row)
            manifest = load_manifest(settings, release["dataset_id"], release["version"])
            release["protocol"] = manifest["protocol"]
            release["scopes"] = {name: {key: value for key, value in scope.items() if key != "samples"}
                                 for name, scope in manifest["scopes"].items()}
            releases.append(release)
        legacy = []
        for item in DATASETS:
            manifest_path = settings.catalog_root / f"{item.dataset_id}.json"
            if manifest_path.is_file() and not dataset_has_releases(store, item.dataset_id):
                manifest = load_manifest(settings, item.dataset_id)
                legacy.append({"dataset_id": item.dataset_id, "version": manifest["dataset_version"],
                               "status": "PUBLISHED", "legacy": True,
                               "manifest_sha256": manifest["manifest_sha256"],
                               "protocol": manifest["protocol"],
                               "scopes": {name: {key: value for key, value in scope.items()
                                                 if key != "samples"}
                                          for name, scope in manifest["scopes"].items()}})
        return jsonify(datasets=releases, legacy=legacy)

    @routes.get("/api/admin/datasets/<dataset_id>")
    def dataset_detail(dataset_id):
        if not re.fullmatch(r"[a-z0-9-]{1,60}", dataset_id):
            raise RunInputError("dataset_id 格式无效")
        with store.engine.connect() as connection:
            rows = connection.execute(select(dataset_catalog).where(
                dataset_catalog.c.dataset_id == dataset_id
            ).order_by(dataset_catalog.c.published_at.desc(), dataset_catalog.c.version.desc())
            ).mappings().all()
        releases = []
        for row in rows:
            release = dict(row)
            manifest = load_manifest(settings, dataset_id, release["version"])
            release["protocol"] = manifest["protocol"]
            release["scopes"] = {name: {key: value for key, value in scope.items() if key != "samples"}
                                 for name, scope in manifest["scopes"].items()}
            releases.append(release)
        legacy = None
        if not releases:
            manifest_path = settings.catalog_root / f"{dataset_id}.json"
            if manifest_path.is_file() and dataset_id in {item.dataset_id for item in DATASETS}:
                manifest = load_manifest(settings, dataset_id)
                legacy = {"dataset_id": dataset_id, "version": manifest["dataset_version"],
                          "status": "PUBLISHED", "legacy": True,
                          "manifest_sha256": manifest["manifest_sha256"],
                          "protocol": manifest["protocol"],
                          "scopes": {name: {key: value for key, value in scope.items()
                                            if key != "samples"}
                                     for name, scope in manifest["scopes"].items()}}
        if not releases and legacy is None:
            return jsonify(error="数据集不存在"), 404
        return jsonify(dataset_id=dataset_id, releases=releases, legacy=legacy)

    @routes.post("/api/admin/dataset-imports")
    def submit_dataset_validation():
        from .dataset_import import normalize_import_config
        payload = body()
        normalize_import_config(settings, payload)
        identifier = uuid4().hex
        return jsonify(_save_job(store, identifier, "validate_dataset", payload)), 202

    @routes.get("/api/admin/dataset-imports/<identifier>")
    def dataset_import_status(identifier):
        row = find_job(identifier)
        if not row or row["kind"] not in {"validate_dataset", "publish_dataset"}:
            return jsonify(error="未知数据集任务"), 404
        return jsonify(_job_response(row))

    @routes.get("/api/admin/dataset-imports/<identifier>/report")
    def dataset_import_report(identifier):
        row = find_job(identifier)
        if not row or row["kind"] != "validate_dataset" or not (row.get("result") or {}).get("report_path"):
            return jsonify(error="清洗报告尚不可用"), 404
        report = checked_path(settings.asset_root, row["result"]["report_path"])
        return send_file(report, mimetype="application/json", as_attachment=True,
                         download_name=f"{row['payload']['dataset_id']}-{identifier}-cleaning.json")

    @routes.post("/api/admin/dataset-imports/<identifier>/publish")
    def publish_dataset_import(identifier):
        row = find_job(identifier)
        if not row or row["kind"] != "validate_dataset":
            return jsonify(error="未知数据集验证任务"), 404
        if row["status"] != "SUCCEEDED" or not (row["result"] or {}).get("publishable"):
            return jsonify(error="只有无未解决问题的已验证草稿可以发布"), 409
        job_id = uuid4().hex
        job = _save_job(store, job_id, "publish_dataset", {"config": row["payload"]})
        return jsonify(job), 202

    @routes.post("/api/admin/datasets/<dataset_id>/versions/<version>/retire")
    def retire_dataset_version(dataset_id, version):
        release_id = f"{dataset_id}:{version}"
        record = store.get(dataset_catalog, release_id)
        if not record:
            return jsonify(error="数据集版本不存在"), 404
        with store.engine.begin() as connection:
            connection.execute(dataset_catalog.update().where(
                dataset_catalog.c.release_id == release_id
            ).values(status="RETIRED", updated_at=now()))
            latest = connection.execute(select(dataset_catalog).where(
                dataset_catalog.c.dataset_id == dataset_id,
                dataset_catalog.c.status == "PUBLISHED",
            ).order_by(dataset_catalog.c.published_at.desc()).limit(1)).mappings().first()
        active_path = settings.catalog_root / f"{dataset_id}.json"
        if latest:
            latest_path = checked_path(settings.catalog_root, latest["manifest_path"])
            temporary = active_path.with_suffix(".rollback.tmp")
            temporary.write_bytes(latest_path.read_bytes())
            temporary.replace(active_path)
        else:
            active_path.unlink(missing_ok=True)
        return jsonify(dataset_id=dataset_id, version=version, status="RETIRED")

    @routes.post("/api/admin/datasets/<dataset_id>/versions/<version>/publish")
    def republish_dataset_version(dataset_id, version):
        release_id = f"{dataset_id}:{version}"
        record = store.get(dataset_catalog, release_id)
        if not record:
            return jsonify(error="数据集版本不存在"), 404
        manifest = load_manifest(settings, dataset_id, version)
        if manifest["manifest_sha256"] != record["manifest_sha256"]:
            return jsonify(error="数据集清单摘要与目录记录不符"), 409
        from .run_inputs import select_samples, stage_asset, stage_sample
        for scope_name, scope in manifest["scopes"].items():
            for sample in scope["samples"]:
                staged, = select_samples(manifest, scope_name, sample["condition"], [sample["sample_id"]])
                stage_sample(settings.data_root, staged)
                if staged.get("label"):
                    stage_asset(settings.data_root, staged, "label")
        # When deployment uses an allow-list, only restore a release whose full
        # immutable sample inventory is still present and verified.
        from .deployed_catalog import deployed_catalog
        deployed_catalog(manifest)

        active_path = settings.catalog_root / f"{dataset_id}.json"
        previous_active = active_path.read_bytes() if active_path.is_file() else None
        temporary = active_path.with_suffix(f".{uuid4().hex}.publish.tmp")
        version_path = checked_path(settings.catalog_root, record["manifest_path"])
        temporary.write_bytes(version_path.read_bytes())
        temporary.replace(active_path)
        timestamp = now()
        try:
            with store.engine.begin() as connection:
                connection.execute(dataset_catalog.update().where(
                    dataset_catalog.c.release_id == release_id
                ).values(status="PUBLISHED", published_at=timestamp, updated_at=timestamp))
        except BaseException:
            if previous_active is None:
                active_path.unlink(missing_ok=True)
            else:
                rollback = active_path.with_suffix(f".{uuid4().hex}.rollback.tmp")
                rollback.write_bytes(previous_active)
                rollback.replace(active_path)
            raise
        return jsonify(dataset_id=dataset_id, version=version, status="PUBLISHED")

    @routes.get("/api/admin/datasets/<dataset_id>/versions/<version>/report")
    def dataset_release_report(dataset_id, version):
        record = store.get(dataset_catalog, f"{dataset_id}:{version}")
        if not record:
            return jsonify(error="数据集版本不存在"), 404
        relative = f"reports/{version}-cleaning.json"
        if not (settings.asset_root / relative).is_file():
            relative = f"reports/datasets/{dataset_id}/{version}/cleaning-report.json"
        report = checked_path(settings.asset_root, relative)
        return send_file(report, mimetype="application/json", as_attachment=True,
                         download_name=f"{dataset_id}-{version[:12]}-cleaning.json")

    return routes
