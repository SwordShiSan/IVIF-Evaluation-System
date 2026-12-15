"""Workbench API and durable worker jobs for AI import and analysis."""
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import Column, String, JSON, Table, select
from sqlalchemy.dialects.sqlite import insert

from .asset_catalog import dataset_is_published, ensure_algorithm_release
from .ai_analysis import analyze, build_facts, PROMPT_VERSION
from .ai_import import LIMIT, import_model
from .datasets import _digest
from .history import RunHistory
from .run_inputs import RunInputError, load_manifest, text_field, device_field
from .run_store import models, schema, now
from .training import training_declaration

jobs = Table("ai_jobs", schema, Column("id", String, primary_key=True),
             Column("kind", String, nullable=False), Column("status", String, nullable=False),
             Column("payload", JSON, nullable=False), Column("result", JSON),
             Column("created_at", String, nullable=False))


def json_body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise RunInputError("请求需要 JSON 对象")
    return value


def import_payload(settings, body, store=None):
    name = text_field(body.get("name"), "name")
    declaration = training_declaration(body.get("training"), None)
    if declaration["status"] == "untrained":
        raise RunInputError("含有推理权重的算法不能声明为未训练")
    smoke = body.get("smoke")
    if not isinstance(smoke, list) or not 1 <= len(smoke) <= 5:
        raise RunInputError("请选择 1 至 5 个验证范围")
    protocols, checks = {}, []
    for item in smoke:
        if not isinstance(item, dict):
            raise RunInputError("真实样本验证配置无效")
        dataset = text_field(item.get("dataset_id"), "dataset_id")
        if store is not None and not dataset_is_published(settings, store, dataset):
            raise RunInputError(f"数据集 {dataset} 未发布，不能用于算法试跑")
        manifest = load_manifest(settings, dataset)
        samples = item.get("sample_ids")
        if not isinstance(samples, list) or not 1 <= len(samples) <= 3 or not all(
                isinstance(value, str) and 0 < len(value) <= 100 for value in samples):
            raise RunInputError("每个验证范围必须提供 1 至 3 个样本 ID")
        metrics = item.get("metrics")
        if not isinstance(metrics, list) or not 1 <= len(metrics) <= 18 or not all(
                isinstance(value, str) for value in metrics):
            raise RunInputError("验证配置需要指标列表")
        checks.append({"dataset_id": dataset, "scope": item.get("scope", "val"),
                       "condition": item.get("condition"), "sample_ids": samples,
                       "metrics": metrics, "device": device_field(item.get("device", "cpu")),
                       "task_mode": item.get("task_mode", "auto")})
        protocols[dataset] = manifest["protocol"]
    return {"name": name, "training": declaration, "smoke": checks, "protocols": protocols,
            "notes": text_field(body["notes"], "notes") if body.get("notes") else "",
            "weight": text_field(body["weight"], "weight") if body.get("weight") else None,
            "folder": text_field(body["folder"], "folder") if body.get("folder") else None}


def run_ai_job(settings, store):
    claimed = None
    with store.engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        candidate = connection.execute(select(jobs).where(jobs.c.status == "QUEUED").order_by(
            jobs.c.created_at, jobs.c.id).limit(1)).mappings().first()
        if candidate:
            updated = connection.execute(jobs.update().where(
                jobs.c.id == candidate["id"], jobs.c.status == "QUEUED",
            ).values(status="RUNNING"))
            if updated.rowcount == 1:
                claimed = dict(connection.execute(select(jobs).where(
                    jobs.c.id == candidate["id"],
                )).mappings().one())
    if claimed is None:
        return False
    row = claimed
    try:
        if row["kind"] == "analysis":
            status, result = "SUCCEEDED", analyze(row["payload"])
        else:
            def report(progress):
                with store.engine.begin() as connection:
                    connection.execute(jobs.update().where(
                        jobs.c.id == row["id"], jobs.c.status == "RUNNING"
                    ).values(result=progress))

            status, result = import_model(settings, store, row["id"], row["payload"], progress=report)
            if status == "SUCCEEDED" and isinstance(result.get("model_id"), str):
                model_id = result["model_id"]
                record = store.get(models, model_id)
                if record:
                    ensure_algorithm_release(store, model_id, record["package"],
                                             metadata={"source": "ai-import", "job_id": row["id"],
                                                       "validation": "real-sample-accepted"})
    except Exception as error:
        from .deepseek import error_message
        status = "FAILED"
        if row["kind"] == "import":
            current = store.get(jobs, row["id"]) or {}
            latest = current.get("result") or {}
            result = {"error": error_message(error)[:4000],
                      "attempts": getattr(error, "attempts", latest.get("attempts", [])),
                      "stage": latest.get("stage"), "message": latest.get("message")}
        else:
            result = {"error": error_message(error)[:2000]}
    with store.engine.begin() as connection:
        connection.execute(jobs.update().where(jobs.c.id == row["id"], jobs.c.status == "RUNNING")
                           .values(status=status, result=result))
    return True


def recover_interrupted_jobs(store):
    # The workbench deploys a single coordinated worker.
    with store.engine.begin() as connection:
        rows = connection.execute(select(jobs).where(jobs.c.status == "RUNNING")).mappings().all()
        for row in rows:
            result = dict(row["result"] or {})
            result["error"] = "执行进程已重启，请重试任务；未通过验收的候选不会登记"
            result["stage"] = result.get("stage", "执行中断")
            for attempt in result.get("attempts", []):
                if attempt.get("status") == "RUNNING":
                    attempt.update(status="FAILED", stage="执行中断",
                                   error="执行进程重启；该候选未登记")
            connection.execute(jobs.update().where(jobs.c.id == row["id"], jobs.c.status == "RUNNING").values(
                status="FAILED", result=result))


def ai_blueprint(settings, store, history):
    routes = Blueprint("ai_jobs", __name__)

    def lookup(identifier, kind):
        if not re.fullmatch(r"[0-9a-f]{32,64}", identifier):
            raise RunInputError("任务标识无效")
        row = store.get(jobs, identifier)
        if not row or row["kind"] != kind:
            return None
        return {"id": row["id"], "status": row["status"], "result": row["result"]}

    @routes.post("/api/algorithm-imports")
    def submit_import():
        if request.mimetype == "multipart/form-data":
            if request.content_length and request.content_length > LIMIT + 1024**2:
                raise RunInputError("上传的算法文件超过 4 GiB")
            upload = request.files.get("archive")
            body = json.loads(request.form.get("config", "{}"))
        else:
            upload = None
            body = json_body()
        if not isinstance(body, dict):
            raise RunInputError("导入配置无效")
        payload = import_payload(settings, body, store)
        if bool(upload) == bool(payload["folder"]):
            raise RunInputError("请选择一个归档或一个算法目录")
        identifier = uuid4().hex
        inbox = settings.state_root / "ai-imports" / identifier
        inbox.mkdir(parents=True, mode=0o700)
        try:
            if upload:
                remaining = LIMIT
                with (inbox / "upload.zip").open("xb") as target:
                    while chunk := upload.stream.read(1024 * 1024):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise RunInputError("上传的算法文件超过 4 GiB")
                        target.write(chunk)
            store.put(jobs, identifier, kind="import", status="QUEUED", payload=payload, created_at=now())
        except BaseException:
            shutil.rmtree(inbox)
            raise
        return jsonify(id=identifier, status="QUEUED"), 202

    @routes.get("/api/algorithm-imports/<identifier>")
    def import_status(identifier):
        result = lookup(identifier, "import")
        return (jsonify(result), 200) if result else (jsonify(error="未知导入任务"), 404)

    @routes.post("/api/algorithm-imports/<identifier>/retry")
    def retry_import(identifier):
        result = lookup(identifier, "import")
        if not result or result["status"] not in {"FAILED", "NEEDS_INPUT"}:
            return jsonify(error="当前导入状态不能重试"), 409
        previous = store.get(jobs, identifier)["payload"]
        body = json_body()
        patch = {key: body[key] for key in ("weight", "notes", "training", "smoke") if key in body}
        payload = import_payload(settings, previous | patch, store)
        with store.engine.begin() as connection:
            updated = connection.execute(jobs.update().where(jobs.c.id == identifier,
                jobs.c.status.in_(("FAILED", "NEEDS_INPUT"))).values(status="QUEUED", result=None, payload=payload))
        return (jsonify(id=identifier, status="QUEUED"), 202) if updated.rowcount else (
            jsonify(error="导入已重新排队"), 409)

    @routes.post("/api/analyses")
    def submit_analysis():
        facts = build_facts(settings, history, json_body())
        identifier = _digest({"facts": facts, "prompt": PROMPT_VERSION,
                              "model": os.getenv("IVIF_DEEPSEEK_MODEL", "deepseek-flash")})
        with store.engine.begin() as connection:
            connection.execute(insert(jobs).values(id=identifier, kind="analysis",
                status="QUEUED", created_at=now(), payload=facts).on_conflict_do_nothing())
            connection.execute(jobs.update().where(jobs.c.id == identifier, jobs.c.status == "FAILED")
                               .values(status="QUEUED", result=None))
        return jsonify(lookup(identifier, "analysis")), 202

    @routes.get("/api/analyses/<identifier>")
    def analysis_status(identifier):
        result = lookup(identifier, "analysis")
        return (jsonify(result), 200) if result else (jsonify(error="未知分析任务"), 404)

    @routes.get("/api/analyses/<identifier>/export/<format>")
    def export_analysis(identifier, format):
        job = lookup(identifier, "analysis")
        if not job or job["status"] != "SUCCEEDED":
            return jsonify(error="分析结果尚不可用"), 404
        result = job["result"]
        if format == "json":
            response = jsonify(result)
        elif format == "html":
            sections = []
            for heading, key in (("结论", "findings"), ("取舍", "tradeoffs"), ("限制", "limitations")):
                items = "".join("<li>" + escape(item["claim"]) + " " +
                                " ".join(f'<a href="#{escape(ref)}">{escape(ref)}</a>' for ref in item["evidence_ids"])
                                + "</li>" for item in result["report"][key])
                sections.append(f"<h2>{heading}</h2><ul>{items}</ul>")
            for key, value in result["facts"]["evidence"].items():
                sections.append(f'<details id="{escape(key)}" open><summary>{escape(key)}</summary>'
                                f'<pre>{escape(json.dumps(value, ensure_ascii=False, indent=2))}</pre></details>')
            response = Response('<!doctype html><html lang="zh"><meta charset="utf-8">'
                                '<title>评测分析</title><h1>评测分析</h1>' + "".join(sections),
                                content_type="text/html; charset=utf-8")
        else:
            return jsonify(error="未知导出格式"), 404
        response.headers["Content-Disposition"] = f'attachment; filename="analysis-{identifier}.{format}"'
        return response

    return routes
