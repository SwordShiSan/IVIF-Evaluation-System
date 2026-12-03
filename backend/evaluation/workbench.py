"""Flask read APIs and same-origin frontend for the evaluation workbench."""

from io import BytesIO
import json
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, send_file

from .comparison import compare
from .dataset_specs import DATASETS
from .deployed_catalog import deployed_catalog
from .history import STATUSES, run_item
from .review import Review, ReviewError, class_palette, image_bytes, report_image
from .run_inputs import checked_path, load_manifest


def _page():
    limit = int(request.args.get("limit", 30))
    offset = int(request.args.get("offset", 0))
    if not 1 <= limit <= 100 or not 0 <= offset <= 1_000_000:
        raise ValueError("Invalid pagination")
    return limit, offset


def _json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def workbench_blueprint(settings, history):
    routes = Blueprint("workbench", __name__, template_folder="templates")
    frontend = Path(__file__).resolve().parents[2] / "frontend/dist"

    def review(run_id, source=None):
        return Review(settings, history, request.args.get("source", "main") if source is None else source, run_id)

    @routes.app_errorhandler(ReviewError)
    def review_failed(error):
        return jsonify(error=str(error), code=error.code), error.status

    @routes.get("/api/datasets")
    def datasets():
        items = []
        for spec in DATASETS:
            if not (settings.catalog_root / f"{spec.dataset_id}.json").is_file():
                continue
            manifest = deployed_catalog(load_manifest(settings, spec.dataset_id))
            items.append({key: manifest[key] for key in ("dataset_id", "dataset_version", "default_scope",
                                                        "protocol", "manifest_sha256")} | {
                "deployed_only": manifest.get("deployed_only", False),
                "scopes": {key: {field: value for field, value in scope.items() if field != "samples"}
                           for key, scope in manifest["scopes"].items()},
            })
        return jsonify(datasets=items)

    @routes.get("/api/datasets/<dataset_id>/samples")
    def catalog_samples(dataset_id):
        limit, offset = _page()
        manifest = deployed_catalog(load_manifest(settings, dataset_id))
        scope = request.args.get("scope", manifest["default_scope"])
        condition = request.args.get("condition")
        if scope not in manifest["scopes"]:
            raise ValueError("Unknown scope")
        search = request.args.get("q", "").lower()
        rows = [{key: item[key] for key in ("sample_id", "sample_key", "condition", "eligible_metrics")}
                for item in manifest["scopes"][scope]["samples"]
                if (not condition or item["condition"] == condition) and search in item["sample_id"].lower()]
        return jsonify(samples=rows[offset:offset + limit], total=len(rows))

    @routes.get("/api/model-packages")
    def registry():
        return jsonify(models=sorted(history.model_packages(), key=lambda row: (row["name"], row["model_id"])))

    @routes.get("/api/runs")
    def runs():
        limit, offset = _page()
        if request.args.get("status") and request.args["status"] not in STATUSES:
            raise ValueError("Unknown run status")
        records, more = history.list_runs(request.args, limit=limit, offset=offset)
        return jsonify(runs=[run_item(source, row) for source, row in records],
                       sources=list(history.roots), has_more=more)

    @routes.get("/api/runs/<run_id>/summary")
    def summary(run_id):
        return jsonify(review(run_id).summary())

    @routes.get("/api/runs/<run_id>/samples")
    def samples(run_id):
        limit, offset = _page()
        active = review(run_id)
        filters = [(key, request.args[key]) for key in ("metric", "condition", "status") if key in request.args]
        rows = [row for row in active.csv_rows("samples") if all(row[key] == value for key, value in filters)]
        return jsonify(samples=rows[offset:offset + limit], total=len(rows))

    @routes.get("/api/runs/<run_id>/evidence")
    def evidence(run_id):
        return jsonify(review(run_id).evidence(request.args.get("sample_key", "")))

    @routes.get("/api/runs/<run_id>/assets/<kind>")
    def asset(run_id, kind):
        active = review(run_id)
        active.directory()
        sample = active.sample(request.args.get("sample_key", ""))
        raw = active.asset(sample, kind)
        if kind == "detections" or (kind == "label" and "boxes" in sample["label"]):
            response = jsonify(active.boxes(raw, sample, predictions=kind == "detections"))
        else:
            protocol = active.snapshot.get("task_protocol") or {}
            palette = None
            if kind in ("label", "segmentation_mask"):
                palette = class_palette(protocol)
                if not palette:
                    raise ReviewError("mask_protocol_missing", "掩码类别协议不可用", 422)
            response = send_file(BytesIO(image_bytes(raw, palette=palette, ignore=protocol.get("ignore_ids", []))),
                                 mimetype="image/png", max_age=0)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @routes.get("/api/runs/<run_id>/snapshot")
    def snapshot(run_id):
        active = review(run_id)
        data = active.path("config.json")
        if json.loads(data.read_bytes()) != active.snapshot:
            raise ReviewError("snapshot_changed", "发布快照与运行记录不符", 409)
        return send_file(data, mimetype="application/json", as_attachment=True, download_name=f"{run_id}.json")

    @routes.post("/api/runs/<run_id>/report")
    def report(run_id):
        active = review(run_id)
        keys = _json_body().get("sample_keys", [])
        if not isinstance(keys, list) or len(keys) > 6 or any(not isinstance(key, str) for key in keys):
            raise ValueError("HTML 报告最多选择 6 个样本")
        if len(set(keys)) != len(keys):
            raise ValueError("报告样本不能重复")
        figures = []
        for key in keys:
            sample, detail = active.sample(key), active.evidence(key)
            images = []
            for kind, title in (("infrared", "红外"), ("visible", "可见光"), ("fused_image", "融合"),
                                ("label", "真值掩码"), ("segmentation_mask", "预测掩码")):
                if kind == "label" and detail["task"] != "segmentation":
                    continue
                item = detail["assets"].get(kind)
                if item:
                    source, error = None, item.get("error")
                    if item["status"] == "ok":
                        try:
                            source = report_image(active, sample, detail, kind)
                        except ReviewError as failure:
                            error = str(failure)
                    images.append({"title": title, "src": source, "error": error})
            figures.append((detail, images))
        return html_download("run_report.html", run_id, run=active.summary(), figures=figures)

    @routes.post("/api/run-comparisons")
    def comparison():
        data = _json_body()
        refs = data.get("runs")
        metric, condition = data.get("metric"), data.get("condition", "")
        if not isinstance(refs, list) or not 2 <= len(refs) <= 8 or not isinstance(metric, str) or not isinstance(condition, str):
            raise ValueError("请选择 2 至 8 个运行和一个指标")
        if any(not isinstance(row, dict) or not isinstance(row.get("id"), str)
               or not isinstance(row.get("source", "main"), str) for row in refs):
            raise ValueError("Invalid run reference")
        pairs = [(row["id"], row.get("source", "main")) for row in refs]
        if len(set(pairs)) != len(pairs):
            raise ValueError("比较运行不能重复")
        return jsonify(compare([review(run_id, source) for run_id, source in pairs], metric, condition))

    @routes.get("/assets/<path:filename>")
    def frontend_asset(filename):
        try:
            path = checked_path(frontend / "assets", filename)
        except ValueError:
            abort(404)
        return send_file(path)

    @routes.get("/")
    @routes.get("/new")
    @routes.get("/runs")
    @routes.get("/runs/<source>/<run_id>")
    @routes.get("/compare")
    def index(**_):
        if not (frontend / "index.html").is_file():
            return "请先在 frontend 运行 npm run build。", 503
        return send_file(frontend / "index.html", max_age=0)

    return routes


def html_download(template, filename, **data):
    html = render_template(template, **data).encode("utf-8")
    if len(html) > 24 * 1024 * 1024:
        raise ReviewError("report_large", "报告体积超限，请减少所选样本", 413)
    return send_file(BytesIO(html), mimetype="text/html", as_attachment=True,
                     download_name=f"{filename}.html")
