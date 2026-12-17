"""Read-only visualization and report endpoints."""

from base64 import b64decode
from io import BytesIO

from flask import jsonify, request, send_file
from PIL import Image

from .metrics import METRICS
from .review import ReviewError
from .visual_reports import document, html_report, pdf_report, report_bundle
from .visualization import comparison_chart, overview, render_figure, run_chart


def _body():
    if request.content_length and request.content_length > 24 * 1024 * 1024:
        raise ReviewError("report_large", "请求超过 24 MiB", 413)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ReviewError("visual_options", "请求需要 JSON 配置", 422)
    return body


def _format_file(raw, mime, name, inline=False):
    response = send_file(BytesIO(raw), mimetype=mime, download_name=name, as_attachment=not inline)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _report_file(doc, body, name, review=None):
    format = body.get("format", "html")
    if format == "html":
        raw, mime = html_report(doc), "text/html; charset=utf-8"
    elif format == "pdf":
        raw, mime = pdf_report(doc), "application/pdf"
    elif format == "zip":
        raw, mime = report_bundle(doc, review), "application/zip"
    else:
        raise ReviewError("report_format", "报告格式需为 html、pdf 或 zip", 422)
    return _format_file(raw, mime, name + "." + format, body.get("inline") is True)


def _analysis(store, identifier, refs):
    if not identifier:
        return None
    from .ai_jobs import jobs
    if not isinstance(identifier, str) or len(identifier) != 64:
        raise ReviewError("analysis_invalid", "分析编号无效", 422)
    job = store.get(jobs, identifier)
    result = (job or {}).get("result") or {}
    if (not job or job["kind"] != "analysis" or job["status"] != "SUCCEEDED"
            or result.get("facts", {}).get("runs") != refs):
        raise ReviewError("analysis_invalid", "分析结果与所选运行不匹配", 422)
    return result["report"]


def _comparison_document(body, store):
    entries = body.get("entries", [])
    comparison_chart({"kind": "matrix", "entries": entries})
    sections = body.get("sections", ["metrics", "charts", "evidence"])
    charts = body.get("charts", [])
    evidence = body.get("evidence", [])
    if (not isinstance(sections, list) or any(s not in ("metrics", "charts", "evidence", "analysis") for s in sections)
            or not isinstance(charts, list) or len(charts) > 12
            or not isinstance(evidence, list) or len(evidence) > 6):
        raise ReviewError("report_options", "比较报告配置无效", 422)
    rows, meta = [], []
    for entry in entries:
        label = entry["label"]
        info = entry.get("info") or {}
        if not isinstance(info, dict):
            raise ReviewError("report_options", "运行信息无效", 422)
        meta.append((label, " · ".join(str(info.get(k, ""))[:100] for k in ("dataset", "scope", "node", "source", "id", "device"))))
        if "metrics" in sections:
            for row in entry["rows"]:
                rows.append({"label": label, "metric": row["metric"], "mean": row.get("mean"),
                             "condition": body.get("condition", ""), "device": str(info.get("device", ""))[:40],
                             "group": row.get("group"), "higher_better": METRICS[row["metric"]].higher_better,
                             "success_count": row.get("success_count", 0), "planned_count": row.get("planned_count", 0)})
    images = []
    if "evidence" in sections:
        for sample in evidence:
            if not isinstance(sample, dict) or not isinstance(sample.get("images"), list) or len(sample["images"]) > 8:
                raise ReviewError("report_evidence", "图像证据无效", 422)
            decoded = []
            for item in sample["images"]:
                try:
                    raw = b64decode(item["base64"], validate=True)
                    if len(raw) > 4 * 1024 * 1024:
                        raise ValueError()
                    with Image.open(BytesIO(raw)) as image:
                        if image.format != "PNG" or image.width * image.height > 2_000_000:
                            raise ValueError()
                        output = BytesIO()
                        image.convert("RGB").save(output, format="PNG")
                    decoded.append({"title": str(item.get("title", ""))[:100], "raw": output.getvalue()})
                except (KeyError, ValueError, TypeError, OSError, Image.DecompressionBombError) as error:
                    raise ReviewError("report_evidence", "图像证据无法解码", 422) from error
            images.append({"title": str(sample.get("title", ""))[:100], "images": decoded})
    ours = body.get("ours")
    if ours:
        meta.insert(0, ("Ours 基准", str(ours)[:100]))
    for row in rows:
        matching = next((r for r in entries if r["label"] == row["label"]), None)
        current = next((r for r in matching["rows"] if r["metric"] == row["metric"]), None)
        baseline = next((r for r in entries if r["label"] == ours), None)
        base_row = next((r for r in baseline["rows"] if r["metric"] == row["metric"]), None) if baseline else None
        if (current and base_row and current.get("group") and current["group"] == base_row.get("group")
                and current.get("mean") is not None and base_row.get("mean") is not None):
            row["delta"] = base_row["mean"] - current["mean"]
    refs = [{"id": (entry.get("info") or {}).get("id"), "source": (entry.get("info") or {}).get("source")} for entry in entries]
    analysis = _analysis(store, body.get("analysis_id"), refs) if "analysis" in sections else None
    return {"title": "多算法评测对比报告", "metadata": meta, "rows": rows, "comparison": True,
            "tasks": {}, "analysis": analysis, "evidence": images,
            "charts": [comparison_chart(c | {"entries": entries}) for c in charts] if "charts" in sections else []}


def register_visual_routes(routes, review, store, overlay):
    @routes.get("/api/runs/<run_id>/visualization")
    def visualization(run_id):
        active = review(run_id)
        if request.args.get("kind") == "overview":
            return jsonify(overview(active, request.args.get("condition", "")))
        return jsonify(run_chart(active, request.args))

    @routes.get("/api/runs/<run_id>/figure")
    def figure(run_id):
        chart = run_chart(review(run_id), request.args)
        format = request.args.get("format", "svg")
        raw = render_figure(chart, format)
        return _format_file(raw, "image/svg+xml" if format == "svg" else "image/png",
                            f"{run_id}-{chart['kind']}.{format}")

    @routes.post("/api/runs/<run_id>/visual-report")
    def visual_report(run_id):
        body = _body()
        active = review(run_id)
        ref = {"id": run_id, "source": request.args.get("source", "main")}
        analysis = _analysis(store, body.get("analysis_id"), [ref])
        doc = document(active, body, overlay, analysis)
        return _report_file(doc, body, run_id, active)

    @routes.post("/api/visualizations/comparison")
    def compare_visualization():
        return jsonify(comparison_chart(_body()))

    @routes.post("/api/visualizations/figure")
    def compare_figure():
        body = _body()
        chart = comparison_chart(body)
        format = body.get("format", "svg")
        raw = render_figure(chart, format)
        return _format_file(raw, "image/svg+xml" if format == "svg" else "image/png",
                            f"comparison-{chart['kind']}.{format}")

    @routes.post("/api/visualizations/comparison-report")
    def compare_report():
        body = _body()
        return _report_file(_comparison_document(body, store), body, "ivif-comparison")
