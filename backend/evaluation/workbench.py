"""Flask read APIs and same-origin frontend for the evaluation workbench."""

from io import BytesIO
from hashlib import sha256
from functools import lru_cache
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from flask import Blueprint, abort, jsonify, render_template, request, send_file
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

from .comparison import compare
from .asset_catalog import (algorithm_is_published, published_dataset_ids,
                            dataset_is_published)
from .deployed_catalog import deployed_catalog
from .fleet import NODE_ID, NODE_LABEL
from .history import STATUSES, run_item
from .review import Review, ReviewError, class_palette, image_bytes, report_image
from .run_inputs import RunInputError, checked_path, load_manifest


MAX_REPORT_SAMPLES = 6
MAX_RESULT_PACKAGE_BYTES = 128 * 1024 * 1024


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


def _sample_keys(data):
    keys = data.get("sample_keys", [])
    if (not isinstance(keys, list) or len(keys) > MAX_REPORT_SAMPLES
            or any(not isinstance(key, str) for key in keys)):
        raise ValueError(f"最多选择 {MAX_REPORT_SAMPLES} 个样本证据")
    if len(set(keys)) != len(keys):
        raise ValueError("样本证据不能重复")
    return keys


def _report_figures(active, keys):
    figures = []
    for key in keys:
        sample = active.sample(key)
        task_families = list(active.task())
        for family in task_families or [None]:
            detail = active.evidence(key, family)
            images = []
            for kind, title in (("infrared", "红外"), ("visible", "可见光"),
                                ("enhanced_visible", "可见光预增强"), ("fused_image", "融合"),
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
    return figures


def _render_report(active, keys):
    html = render_template("run_report.html", run=active.summary(), figures=_report_figures(active, keys)).encode("utf-8")
    if len(html) > 24 * 1024 * 1024:
        raise ReviewError("report_large", "报告体积超限，请减少所选样本", 413)
    return html


@lru_cache(maxsize=8)
def _overlay_font(size):
    return ImageFont.truetype(str(Path(__file__).parent / "assets/fonts/NotoSansSC-Regular.ttf"), size)


def _detection_labels(draw, image_size, boxes, classes):
    width, height = image_size
    if min(width, height) < 80:
        return
    font = _overlay_font(max(12, min(32, round(width / 75))))
    occupied = []
    for box, is_prediction, color in boxes:
        x1, y1, x2, y2 = box["xyxy"]
        name = classes[box["class_id"]]
        score = box.get("score")
        label = (f"Pred · {name} {score:.2f}" if score is not None else f"Pred · {name}") if is_prediction else f"GT · {name}"
        bounds = draw.textbbox((0, 0), label, font=font)
        tw, th = bounds[2] - bounds[0] + 8, bounds[3] - bounds[1] + 6
        if tw > width or th > height:
            continue
        left = min(max(0, round(x1)), width - tw)
        for top in (round(y1) - th, round(y1), round(y2) + 1):
            top = min(max(0, top), height - th)
            rect = (left, top, left + tw, top + th)
            if any(rect[0] < r[2] and rect[2] > r[0] and rect[1] < r[3] and rect[3] > r[1] for r in occupied):
                continue
            draw.rectangle(rect, fill=color)
            draw.text((left + 4 - bounds[0], top + 3 - bounds[1]), label, font=font, fill="#203449")
            occupied.append(rect)
            break


def task_overlay_bytes(active, sample, detail=None):
    """Render an original-size task visualization from frozen run assets."""
    detail = detail or active.evidence(sample["sample_key"])
    protocol = active.snapshot.get("task_protocol") or {}
    try:
        if detail["task"] == "detection":
            image = Image.open(BytesIO(active.asset(sample, "fused_image"))).convert("RGB")
            draw = ImageDraw.Draw(image)
            width = max(2, image.width // 500)
            boxes = ([(box, False, "#42e6a3") for box in detail["targets"]]
                     + [(box, True, "#fb9267") for box in detail["predictions"]])
            for box, _, color in boxes:
                draw.rectangle(tuple(box["xyxy"]), outline=color, width=width)
            _detection_labels(draw, image.size, boxes, protocol["classes"])
        elif detail["task"] == "segmentation":
            base = Image.open(BytesIO(active.asset(sample, "fused_image"))).convert("RGBA")
            colored = Image.open(BytesIO(image_bytes(
                active.asset(sample, "segmentation_mask"), palette=class_palette(protocol),
                ignore=protocol.get("ignore_ids", ()),
            ))).convert("RGBA")
            if base.size != colored.size:
                raise ReviewError("overlay_invalid", "分割掩码与融合图尺寸不匹配", 422)
            alpha = colored.getchannel("A").point(lambda value: round(value * 112 / 255))
            colored.putalpha(alpha)
            image = Image.alpha_composite(base, colored).convert("RGB")
        else:
            raise ReviewError("overlay_unavailable", "该运行没有检测或分割预测", 404)
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
    except ReviewError:
        raise
    except (KeyError, OSError, ValueError, TypeError, UnidentifiedImageError,
            Image.DecompressionBombError) as error:
        raise ReviewError("overlay_invalid", "无法生成任务可视化图", 422) from error


def workbench_blueprint(settings, history, store):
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
        for dataset_id in published_dataset_ids(settings, store):
            manifest = deployed_catalog(load_manifest(settings, dataset_id))
            items.append({key: manifest[key] for key in ("dataset_id", "dataset_version", "default_scope",
                                                        "protocol", "manifest_sha256")} | {
                "dataset_name": manifest.get("dataset_name", dataset_id.upper()),
                "deployed_only": manifest.get("deployed_only", False),
                "scopes": {key: {field: value for field, value in scope.items() if field != "samples"}
                           for key, scope in manifest["scopes"].items()},
            })
        return jsonify(datasets=items)

    @routes.get("/api/datasets/<dataset_id>/samples")
    def catalog_samples(dataset_id):
        if not dataset_is_published(settings, store, dataset_id):
            raise RunInputError("数据集版本未发布或不可用")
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

    @routes.get("/api/datasets/<dataset_id>/samples/<path:sample_key>/preview")
    def sample_preview(dataset_id, sample_key):
        if not dataset_is_published(settings, store, dataset_id):
            raise ReviewError("dataset_unavailable", "数据集版本未发布或不可用", 404)
        manifest = deployed_catalog(load_manifest(settings, dataset_id))
        scope = request.args.get("scope", manifest["default_scope"])
        modality = request.args.get("modality", "visible")
        if modality not in ("infrared", "visible"):
            raise ValueError("modality must be infrared or visible")
        if scope not in manifest["scopes"]:
            raise ValueError("Unknown scope")
        sample = next((item for item in manifest["scopes"][scope]["samples"]
                       if item["sample_key"] == sample_key), None)
        if sample is None:
            raise ReviewError("sample_unavailable", "样本不在当前已部署范围内", 404)
        asset = sample.get(modality)
        if asset is None:
            raise ReviewError("asset_unavailable", f"样本缺少{modality}图像", 404)
        try:
            path = checked_path(settings.data_root, f"{manifest['relative_root']}/{asset['path']}")
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != asset["sha256"]:
                raise ReviewError("asset_changed", "样本图像摘要与数据清单不符", 409)
            with Image.open(BytesIO(raw)) as decoded:
                image = ImageOps.contain(decoded.convert("RGB"), (480, 360), Image.Resampling.LANCZOS)
                output = BytesIO()
                image.save(output, format="JPEG", quality=82, optimize=True)
        except ReviewError:
            raise
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as error:
            raise ReviewError("asset_unreadable", "样本预览图无法读取", 422) from error
        response = send_file(BytesIO(output.getvalue()), mimetype="image/jpeg", max_age=0)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, max-age=300"
        return response

    @routes.get("/api/model-packages")
    def registry():
        available = [row for row in history.model_packages()
                     if algorithm_is_published(store, row["model_id"])]
        return jsonify(models=sorted(available, key=lambda row: (row["name"], row["model_id"])))

    @routes.get("/api/runs")
    def runs():
        limit, offset = _page()
        if request.args.get("status") and request.args["status"] not in STATUSES:
            raise ValueError("Unknown run status")
        if request.args.get("purpose") and request.args["purpose"] not in {"evaluation", "acceptance", "historical"}:
            raise ValueError("Unknown run purpose")
        records, more = history.list_runs(request.args, limit=limit, offset=offset)
        return jsonify(runs=[run_item(source, row) | {
            "node_id": NODE_ID, "node_label": NODE_LABEL,
            "execution_node": row.get("snapshot", {}).get("execution_node"),
        } for source, row in records],
                       sources=list(history.roots), has_more=more)

    @routes.get("/api/runs/<run_id>/summary")
    def summary(run_id):
        active = review(run_id)
        return jsonify(active.summary() | {
            "node_id": NODE_ID, "node_label": NODE_LABEL,
            "execution_node": active.snapshot.get("execution_node"),
        })

    @routes.get("/api/runs/<run_id>/samples")
    def samples(run_id):
        limit, offset = _page()
        active = review(run_id)
        filters = [(key, request.args[key]) for key in ("metric", "condition", "status") if key in request.args]
        rows = [row for row in active.csv_rows("samples") if all(row[key] == value for key, value in filters)]
        return jsonify(samples=rows[offset:offset + limit], total=len(rows))

    @routes.get("/api/runs/<run_id>/task-samples")
    def task_samples(run_id):
        limit, offset = _page()
        family = request.args.get("family", "")
        return jsonify(review(run_id).task_samples(family, offset, limit))

    @routes.get("/api/runs/<run_id>/distribution")
    def distribution(run_id):
        active = review(run_id)
        metric = request.args.get("metric", "")
        condition = request.args.get("condition", "")
        return jsonify(active.distribution(metric, condition))

    @routes.get("/api/runs/<run_id>/pr-curve")
    def pr_curve(run_id):
        active = review(run_id)
        try:
            class_id = int(request.args.get("class_id", "-1"))
            threshold = float(request.args.get("iou_threshold", "0.5"))
        except ValueError as error:
            raise ReviewError("curve_query", "类别编号或 IoU 阈值无效", 422) from error
        return jsonify(active.pr_curve(class_id, threshold))

    @routes.get("/api/runs/<run_id>/evidence")
    def evidence(run_id):
        family = request.args.get("family")
        return jsonify(review(run_id).evidence(request.args.get("sample_key", ""), family))

    @routes.get("/api/runs/<run_id>/assets/<kind>")
    def asset(run_id, kind):
        active = review(run_id)
        active.directory()
        sample = active.sample(request.args.get("sample_key", ""))
        raw = active.asset(sample, kind)
        if kind == "detections" or (kind == "label" and "boxes" in sample["label"]):
            response = jsonify(active.boxes(raw, sample, predictions=kind == "detections"))
            if kind == "detections" and request.args.get("download") == "1":
                response.headers["Content-Disposition"] = f'attachment; filename="{run_id}-predictions.json"'
        else:
            protocol = active.snapshot.get("task_protocol") or {}
            palette = None
            if kind in ("label", "segmentation_mask"):
                palette = class_palette(protocol)
                if not palette:
                    raise ReviewError("mask_protocol_missing", "掩码类别协议不可用", 422)
            if kind == "segmentation_mask" and request.args.get("format") == "id":
                try:
                    with Image.open(BytesIO(raw)) as image:
                        if image.format != "PNG" or image.mode not in ("L", "P"):
                            raise ReviewError("invalid_mask", "预测掩码不是单通道 PNG", 422)
                        output = Image.frombytes("L", image.size, image.tobytes())
                        encoded = BytesIO()
                        output.save(encoded, format="PNG")
                except (OSError, Image.DecompressionBombError) as error:
                    raise ReviewError("invalid_mask", "预测掩码无法解码", 422) from error
                response = send_file(BytesIO(encoded.getvalue()), mimetype="image/png", max_age=0,
                                     as_attachment=request.args.get("download") == "1",
                                     download_name=f"{run_id}-mask-id.png")
            else:
                response = send_file(BytesIO(image_bytes(raw, palette=palette, ignore=protocol.get("ignore_ids", []))),
                                     mimetype="image/png", max_age=0)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @routes.get("/api/runs/<run_id>/assets/overlay")
    def overlay(run_id):
        active = review(run_id)
        sample = active.sample(request.args.get("sample_key", ""))
        detail = active.evidence(sample["sample_key"], request.args.get("family"))
        sample_hash = sha256(sample["sample_key"].encode("utf-8")).hexdigest()[:12]
        response = send_file(BytesIO(task_overlay_bytes(active, sample, detail)), mimetype="image/png", max_age=0,
                             as_attachment=True, download_name=f"{run_id}-{sample_hash}-overlay.png")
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
        keys = _sample_keys(_json_body())
        html = _render_report(active, keys)
        return send_file(BytesIO(html), mimetype="text/html", as_attachment=True,
                         download_name=f"{run_id}.html")

    @routes.post("/api/runs/<run_id>/package")
    def result_package(run_id):
        active = review(run_id)
        keys = _sample_keys(_json_body())
        files = {}
        total_bytes = 0

        def add_file(name, data):
            nonlocal total_bytes
            if not isinstance(data, bytes):
                data = data.encode("utf-8")
            if (name.startswith("/") or "\\" in name or ".." in Path(name).parts
                    or name in files):
                raise ReviewError("package_path", "结果包路径无效", 500)
            total_bytes += len(data)
            if total_bytes > MAX_RESULT_PACKAGE_BYTES:
                raise ReviewError("package_large", "结果包超过 128 MiB，请减少所选图像", 413)
            files[name] = data

        summary = active.summary()
        run_json = json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
        add_file("run.json", run_json)
        config = active.path("config.json").read_bytes()
        if json.loads(config) != active.snapshot:
            raise ReviewError("snapshot_changed", "发布快照与运行记录不符", 409)
        add_file("config.json", config)
        add_file("artifacts.json", active.path("artifacts.json").read_bytes())
        task_path = active.directory() / "task-results.json"
        if active.snapshot.get("task_protocol") and task_path.is_file():
            add_file("task-results.json", task_path.read_bytes())
        result = active.record.get("result") or {}
        for filename in result.get("csv", []):
            key = filename[:-4] if filename.endswith(".csv") else filename
            add_file(f"csv/{filename}", active.csv_path(key).read_bytes())
        report = _render_report(active, keys)
        add_file("report.html", report)

        evidence_index = []
        for key in keys:
            sample = active.sample(key)
            digest_dir = sha256(key.encode("utf-8")).hexdigest()[:16]
            task_families = list(active.task())
            task_details = [active.evidence(key, family) for family in task_families]
            details = task_details or [active.evidence(key)]
            entry = {"sample_key": key, "sample_id": sample["sample_id"],
                     "condition": sample.get("condition"), "tasks": task_families, "assets": []}
            for kind in ("infrared", "visible", "enhanced_visible", "enhanced_infrared",
                         "fused_image", "label", "detections", "segmentation_mask"):
                if not any(detail["assets"].get(kind, {}).get("status") == "ok" for detail in details):
                    continue
                raw = active.asset(sample, kind)
                if kind == "detections":
                    suffix = ".json"
                else:
                    if kind in ("infrared", "visible", "label"):
                        asset = sample[kind]
                    else:
                        asset = active.artifact_index().get(key, {}).get("artifacts", {}).get(kind)
                    suffix = Path(asset["path"]).suffix if asset else ""
                    suffix = suffix or (".png" if kind != "label" else ".bin")
                archive_path = f"evidence/{digest_dir}/{kind}{suffix.lower()}"
                add_file(archive_path, raw)
                asset_item = {"kind": kind, "path": archive_path, "bytes": len(raw),
                              "sha256": sha256(raw).hexdigest()}
                entry["assets"].append(asset_item)
                if kind == "label" and "boxes" in sample["label"]:
                    boxes = active.boxes(raw, sample, predictions=False)
                    box_path = f"evidence/{digest_dir}/ground-truth-pixel-xyxy.json"
                    box_bytes = json.dumps(boxes, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
                    add_file(box_path, box_bytes)
                    entry["assets"].append({"kind": "ground-truth-pixel-xyxy", "path": box_path,
                                            "bytes": len(box_bytes), "sha256": sha256(box_bytes).hexdigest()})
            for detail in task_details:
                required = (("fused_image", "detections") if detail["task"] == "detection" else
                            ("fused_image", "segmentation_mask") if detail["task"] == "segmentation" else ())
                if not required or not all(detail["assets"].get(kind, {}).get("status") == "ok" for kind in required):
                    continue
                visualization = task_overlay_bytes(active, sample, detail)
                visual_kind = "task-overlay" if len(task_details) == 1 else f"{detail['task']}-overlay"
                visual_path = f"evidence/{digest_dir}/{visual_kind}.png"
                add_file(visual_path, visualization)
                entry["assets"].append({"kind": visual_kind, "path": visual_path,
                                        "bytes": len(visualization), "sha256": sha256(visualization).hexdigest()})
                if detail["task"] == "segmentation":
                    palette = class_palette(active.snapshot["task_protocol"])
                    ignore = active.snapshot["task_protocol"].get("ignore_ids", ())
                    for kind, filename in (("label", "ground-truth-color.png"),
                                           ("segmentation_mask", "prediction-color.png")):
                        if detail["assets"].get(kind, {}).get("status") != "ok":
                            continue
                        colorized = image_bytes(active.asset(sample, kind), palette=palette, ignore=ignore)
                        color_path = f"evidence/{digest_dir}/{filename}"
                        add_file(color_path, colorized)
                        entry["assets"].append({"kind": filename[:-4], "path": color_path,
                                                "bytes": len(colorized), "sha256": sha256(colorized).hexdigest()})
            evidence_index.append(entry)
        add_file("evidence-index.json", json.dumps(evidence_index, ensure_ascii=False,
                                                     allow_nan=False, indent=2).encode("utf-8"))
        readme = ("# IVIF 评测结果包\n\n"
                  f"- 运行：`{active.info['id']}`\n- 数据集：`{active.info['dataset_id']}` / `{active.info['scope']}`\n"
                  f"- 模型：{active.info['model_name']}\n- 计划样本：{active.info['planned_count']}\n"
                  f"- 证据图像：{len(evidence_index)} 个已选样本\n\n"
                  "完整逐图结果和任务表位于 `csv/`；`report.html` 可离线打开。原始证据和所选样本任务可视化位于 `evidence/`，"
                  "映射见 `evidence-index.json`。`manifest.json` 校验归档成员的 SHA-256 和字节数。\n")
        add_file("README.md", readme)
        manifest = {"schema_version": 1, "run_id": active.info["id"], "files": [
            {"path": name, "bytes": len(data), "sha256": sha256(data).hexdigest()}
            for name, data in sorted(files.items())
        ]}
        add_file("manifest.json", json.dumps(manifest, ensure_ascii=False, allow_nan=False,
                                               indent=2).encode("utf-8"))
        archive = BytesIO()
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=1) as zipped:
            for name, data in files.items():
                zipped.writestr(name, data)
        archive.seek(0)
        return send_file(archive, mimetype="application/zip", as_attachment=True,
                         download_name=f"{run_id}-results.zip")

    @routes.post("/api/run-comparisons")
    def comparison():
        data = _json_body()
        refs = data.get("runs")
        metric, condition = data.get("metric"), data.get("condition", "")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 8 or not isinstance(metric, str) or not isinstance(condition, str):
            raise ValueError("请选择 1 至 8 个运行和一个指标")
        if any(not isinstance(row, dict) or not isinstance(row.get("id"), str)
               or not isinstance(row.get("source", "main"), str) for row in refs):
            raise ValueError("Invalid run reference")
        pairs = [(row["id"], row.get("source", "main")) for row in refs]
        if len(set(pairs)) != len(pairs):
            raise ValueError("比较运行不能重复")
        reviews = [review(run_id, source) for run_id, source in pairs]
        strict_training = data.get("strict_training")
        if strict_training is not None and not isinstance(strict_training, bool):
            raise ValueError("strict_training must be a boolean")
        # Legacy clients may still send strict_training. Provenance is now
        # reported as context and does not gate protocol-compatible comparisons.
        return jsonify(compare(reviews, metric, condition))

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
    @routes.get("/runs/<node>/<source>/<run_id>")
    @routes.get("/runs/<source>/<run_id>")
    @routes.get("/compare")
    @routes.get("/algorithms/import")
    @routes.get("/algorithms")
    @routes.get("/datasets")
    def index(**_):
        if not (frontend / "index.html").is_file():
            return "请先在 frontend 运行 npm run build。", 503
        return send_file(frontend / "index.html", max_age=0)

    from .visual_api import register_visual_routes
    register_visual_routes(routes, review, store, task_overlay_bytes)
    return routes


def html_download(template, filename, **data):
    html = render_template(template, **data).encode("utf-8")
    if len(html) > 24 * 1024 * 1024:
        raise ReviewError("report_large", "报告体积超限，请减少所选样本", 413)
    return send_file(BytesIO(html), mimetype="text/html", as_attachment=True,
                     download_name=f"{filename}.html")
