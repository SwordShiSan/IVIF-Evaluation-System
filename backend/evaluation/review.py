"""Read normalized metrics and verified evidence from a published run."""

from base64 import b64encode
import csv
from hashlib import sha256
from io import BytesIO
import json
from math import exp, isfinite, sqrt

from PIL import Image, ImageDraw, ImageOps

from .history import run_item
from .run_inputs import RunInputError, checked_path
from .task_metrics import _boxes, detection_matches, detection_summary, read_reference_yolo_targets


CSV_FILES = {
    "samples": "samples.csv", "summary": "summary.csv", "classes": "classes.csv",
    "detection-matches": "detection-matches.csv", "pr-curves": "pr-curves.csv",
    "confusion-matrix": "confusion-matrix.csv",
}
PALETTE = ("#727f91", "#35c486", "#ffad51", "#a78bfa", "#38bdf8", "#fb7185", "#f2d055",
           "#69d8ee", "#f472b6", "#5891ff", "#c084fc", "#46deb8", "#ee6b55", "#cbdf6e", "#c59a72")
COUNTS = frozenset({
    "planned_count", "success_count", "failed_count", "undefined_count", "infinite_count",
    "finite_count", "evaluated_count", "target_count", "valid_pixels", "scored_class_count",
    "class_id", "rank",
})
FLOATS = frozenset({"score", "mean", "iou", "iou_threshold", "precision", "recall"})
ASSET_KINDS = ("infrared", "visible", "enhanced_visible", "enhanced_infrared",
               "fused_image", "detections", "segmentation_mask", "label")


class ReviewError(ValueError):
    def __init__(self, code, message, status=404):
        super().__init__(message)
        self.code = code
        self.status = status


def finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def violin_density(values, point_count=81):
    """Return a bounded Gaussian-kernel density curve normalized for violin width."""
    if len(values) < 2:
        return []
    low, high = min(values), max(values)
    if not high > low:
        return []
    count = len(values)
    mean = sum(values) / count
    deviation = sqrt(sum((value - mean) ** 2 for value in values) / count)
    ordered = sorted(values)

    def quantile(fraction):
        position = (count - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, count - 1)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)

    robust_deviation = (quantile(.75) - quantile(.25)) / 1.34
    scale = min(deviation, robust_deviation) if robust_deviation > 0 else deviation
    bandwidth = .9 * scale * count ** -.2
    if not bandwidth > 0:
        return []
    step = (high - low) / (point_count - 1)
    densities = []
    for index in range(point_count):
        score = low + index * step
        density = sum(exp(-.5 * ((score - value) / bandwidth) ** 2) for value in values)
        densities.append((score, density))
    maximum = max(value for _, value in densities)
    if not maximum > 0:
        return []
    return [{"score": score, "relative_density": density / maximum}
            for score, density in densities]


def class_palette(protocol):
    return {str(index): PALETTE[index % len(PALETTE)]
            for index in range(len(protocol.get("classes", [])))}


class Review:
    def __init__(self, settings, history, source, run_id):
        record = history.get(source, run_id)
        if record is None:
            raise ReviewError("run_not_found", "运行不存在")
        self.record = record
        self.info = run_item(source, record)
        self.snapshot = record["snapshot"]
        self.samples = {sample["sample_key"]: sample for sample in self.snapshot["samples"]}
        self.assets_root = settings.data_root
        self.history_root = history.roots[source]
        self.runs_root = self.history_root / "runs"
        self.index = None

    def directory(self):
        if self.record["status"] in ("QUEUED", "RUNNING"):
            raise ReviewError("not_published", "运行结果尚未发布", 409)
        try:
            output_directory = (self.record.get("result") or {}).get("output_directory")
            if output_directory:
                if not output_directory.startswith("runs/") or ":" in output_directory or "\\" in output_directory:
                    raise RunInputError("Invalid published output directory")
                return checked_path(self.history_root, output_directory, directory=True)
            return checked_path(self.runs_root, self.info["id"], directory=True)
        except RunInputError as error:
            raise ReviewError("result_missing", "运行没有发布结果") from error

    def path(self, filename):
        try:
            return checked_path(self.directory(), filename)
        except RunInputError as error:
            raise ReviewError("result_missing", f"缺少结果文件 {filename}") from error

    def csv_path(self, name):
        filename = CSV_FILES.get(name)
        if not filename or filename not in (self.record["result"] or {}).get("csv", []):
            raise ReviewError("csv_missing", "CSV 不可用")
        return self.path(filename)

    def csv_rows(self, name):
        with self.csv_path(name).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                yield {key: (int(value) if value else None) if key in COUNTS
                       else finite(value) if key in FLOATS else value
                       for key, value in row.items()}

    def task(self):
        if not self.snapshot.get("task_protocol"):
            return {}
        document = json.loads(self.path("task-results.json").read_bytes())
        return document

    def summary(self):
        from .training import training_facts
        task = {}
        for key, value in self.task().items():
            task[key] = {field: item for field, item in value.items() if field not in {"samples", "pr_curves"}}
        rows = list(self.csv_rows("summary"))
        for row in rows:
            details = task.get(row["family"], {})
            for key in ("evaluated_count", "target_count", "valid_pixels"):
                if row.get(key) is None and key in details:
                    row[key] = details[key]
            if row.get("scored_class_count") is None and row["family"] == "segmentation":
                row["scored_class_count"] = sum(item["in_mean"] for item in details.get("class_rows", []))
        return self.info | {
            "rows": rows, "tasks": task, "metrics": self.snapshot["metrics"],
            "manifest_sha256": self.snapshot["manifest_sha256"],
            "dataset_version": self.snapshot["dataset_version"],
            "seed": self.snapshot["seed"], "metric_runtime": self.snapshot["metric_runtime"],
            "model_sha256": self.snapshot["model"]["weight_sha256"],
            "preprocessor": ({"model_id": self.snapshot["preprocessor"]["model_id"],
                              "name": self.snapshot["preprocessor"]["model"]["name"],
                              "condition": self.snapshot["preprocessor"]["condition"],
                              "input": self.snapshot["preprocessor"]["input"],
                              "artifact": self.snapshot["preprocessor"]["artifact"]}
                             if self.snapshot.get("preprocessor") else None),
            "training": training_facts(self.snapshot),
            "protocol_version": self.snapshot["protocol_version"],
        }

    def distribution(self, metric_id, condition=""):
        metric = next((item for item in self.snapshot.get("metrics", []) if item["id"] == metric_id), None)
        if metric is None:
            raise ReviewError("metric_unavailable", "该运行没有此指标", 404)
        rows = [row for row in self.csv_rows("samples")
                if row["metric"] == metric_id and row["condition"] == condition]
        statuses = {}
        scores = []
        for row in rows:
            statuses[row["status"]] = statuses.get(row["status"], 0) + 1
            if row["status"] == "ok" and row["score"] is not None:
                scores.append({"sample_key": row["sample_key"], "sample_id": row["sample_id"],
                               "score": row["score"], "condition": row["condition"]})
        values = sorted(item["score"] for item in scores)

        def quantile(fraction):
            if not values:
                return None
            position = (len(values) - 1) * fraction
            lower = int(position)
            upper = min(lower + 1, len(values) - 1)
            return values[lower] + (values[upper] - values[lower]) * (position - lower)

        bins = []
        if values:
            low, high = values[0], values[-1]
            width = (high - low) / 10 if high > low else 0
            counts = [0] * (10 if width else 1)
            for value in values:
                index = min(9, int((value - low) / width)) if width else 0
                counts[index] += 1
            bins = [{"start": low + index * width if width else low,
                     "end": low + (index + 1) * width if width else high,
                     "count": count} for index, count in enumerate(counts)]
        ordered = sorted(scores, key=lambda item: item["score"],
                         reverse=bool(metric.get("higher_better")))
        return {
            "metric": metric_id, "condition": condition, "higher_better": metric.get("higher_better", True),
            "planned_count": len(rows), "status_counts": statuses, "finite_count": len(values),
            "min": values[0] if values else None, "q1": quantile(.25), "median": quantile(.5),
            "q3": quantile(.75), "max": values[-1] if values else None, "bins": bins,
            "density": violin_density(values),
            "best_samples": ordered[:5], "worst_samples": list(reversed(ordered[-5:])),
        }

    def task_samples(self, family, offset=0, limit=20):
        results = self.task()
        task = results.get(family)
        if family not in ("detection", "segmentation") or task is None:
            raise ReviewError("task_unavailable", "该运行没有此类任务预测", 404)
        sample_results = task.get("samples", {})
        rows = [{"sample_key": sample["sample_key"], "sample_id": sample["sample_id"],
                 "condition": sample.get("condition"),
                 "status": sample_results.get(sample["sample_key"], {}).get("status", "missing")}
                for sample in self.snapshot["samples"]]
        return {"family": family, "samples": rows[offset:offset + limit], "total": len(rows)}

    def pr_curve(self, class_id, iou_threshold=0.5):
        task = self.task()
        detection = task.get("detection")
        if detection is None:
            raise ReviewError("curve_unavailable", "该运行没有检测结果", 404)
        if iou_threshold not in detection.get("iou_thresholds", []):
            raise ReviewError("curve_threshold", "IoU 阈值不可用", 422)
        if not 0 <= class_id < len(self.snapshot.get("task_protocol", {}).get("classes", [])):
            raise ReviewError("curve_class", "检测类别编号无效", 422)
        try:
            rows = [row for row in self.csv_rows("pr-curves")
                    if row["class_id"] == class_id and row["iou_threshold"] == iou_threshold]
        except ReviewError as error:
            if error.code != "csv_missing":
                raise
            protocol = self.snapshot["task_protocol"]
            contributions = []
            for sample in self.snapshot["samples"]:
                if sample.get("label") is None:
                    continue
                visible = sample.get("visible") or {}
                prediction = json.loads(self.asset(sample, "detections"))
                label_raw = self.asset(sample, "label")
                label_path = checked_path(self.assets_root, sample["label"]["path"])
                if sha256(label_raw).hexdigest() != sample["label"]["sha256"]:
                    raise ReviewError("asset_changed", "真值摘要与冻结记录不符", 409)
                targets = read_reference_yolo_targets(
                    label_path, (visible["width"], visible["height"]),
                )
                contributions.append(detection_matches(
                    prediction, targets, class_count=len(protocol["classes"]),
                    image_size=(visible["width"], visible["height"]),
                ))
            rows = [row for row in detection_summary(contributions, protocol["classes"])["pr_curves"]
                    if row["class_id"] == class_id and row["iou_threshold"] == iou_threshold]
        return {"class_id": class_id,
                "class_name": self.snapshot["task_protocol"]["classes"][class_id],
                "iou_threshold": iou_threshold,
                "points": [{key: row[key] for key in ("rank", "score", "precision", "recall")}
                           for row in rows]}

    def artifact_index(self):
        if self.index is None:
            self.index = json.loads(self.path("artifacts.json").read_bytes())
        return self.index

    def sample(self, key):
        sample = self.samples.get(key)
        if sample is None:
            raise ReviewError("sample_not_found", "运行快照中没有该样本")
        return sample

    def asset(self, sample, kind):
        if kind not in ASSET_KINDS:
            raise ReviewError("asset_kind", "资产类型不可用")
        if kind in ("visible", "infrared", "label"):
            root, asset = self.assets_root, sample.get(kind)
        else:
            root = self.directory()
            asset = self.artifact_index().get(sample["sample_key"], {}).get("artifacts", {}).get(kind)
        if not asset:
            raise ReviewError("asset_missing", "该样本没有此资产")
        try:
            if ":" in asset["path"]:
                raise RunInputError("Invalid asset path")
            path = checked_path(root, asset["path"])
            with path.open("rb") as stream:
                raw = stream.read(64 * 1024 * 1024 + 1)
        except (RunInputError, OSError) as error:
            raise ReviewError("asset_missing", "已登记资产不可读取") from error
        if len(raw) > 64 * 1024 * 1024:
            raise ReviewError("asset_large", "资产大于展示限制", 413)
        if sha256(raw).hexdigest() != asset["sha256"]:
            raise ReviewError("asset_changed", "资产摘要与冻结记录不符", 409)
        return raw

    def boxes(self, raw, sample, *, predictions):
        visible = sample.get("visible") or {}
        protocol = self.snapshot.get("task_protocol") or {}
        try:
            rows = json.loads(raw) if predictions else sample["label"]["boxes"]
            _boxes(rows, len(protocol.get("classes", [])), predictions=predictions,
                   image_size=(visible["width"], visible["height"]))
        except (ValueError, TypeError, KeyError) as error:
            raise ReviewError("invalid_detection", "检测框格式、坐标或类别无效", 422) from error
        return rows

    def evidence(self, key, family=None):
        sample = self.sample(key)
        self.directory()
        target = sample.get("label")
        task = self.snapshot.get("task_protocol") or {}
        task_results = self.task()
        if family and family not in task_results:
            raise ReviewError("task_unavailable", "该运行没有此类任务预测", 404)
        family = family or next(iter(task_results), "")
        task_sample = task_results.get(family, {}).get("samples", {}).get(key, {}) if family else {}
        palette = class_palette(task)
        items = {}
        targets, predictions = [], []
        names = ["infrared", "visible"]
        if self.snapshot.get("preprocessor"):
            preprocessor = self.snapshot["preprocessor"]
            modality = preprocessor.get("input_by_condition", {}).get(sample.get("condition"))
            names.append("enhanced_" + modality if modality else preprocessor.get("artifact") or "enhanced_visible")
        names.append("fused_image")
        if target:
            names.append("label")
        if family:
            names.append("detections" if family == "detection" else "segmentation_mask")
        for kind in names:
            try:
                raw = self.asset(sample, kind)
                if kind == "label" and "boxes" in target:
                    targets = self.boxes(raw, sample, predictions=False)
                if kind == "detections":
                    predictions = self.boxes(raw, sample, predictions=True)
                items[kind] = {"status": "ok"}
            except ReviewError as error:
                items[kind] = {"status": error.code, "error": str(error)}
        matches = [row for row in self.csv_rows("detection-matches") if row["sample_key"] == key] if family == "detection" else []
        task_metrics = {}
        if family == "detection":
            details = task_sample.get("details", {})
            task_metrics = {name: details.get(name, 0) for name in ("iou_threshold", "tp", "fp", "fn")}
        elif family == "segmentation" and task_sample.get("confusion_matrix"):
            matrix = task_sample["confusion_matrix"]
            class_count = len(task.get("classes", []))
            per_class_iou = []
            for class_id in range(class_count):
                intersection = int(matrix[class_id][class_id])
                target_count = sum(matrix[class_id])
                prediction_count = sum(matrix[row][class_id] for row in range(class_count))
                union = target_count + prediction_count - intersection
                per_class_iou.append(intersection / union if union else None)
            task_metrics = {name: task_sample.get(name) for name in ("valid_pixels", "correct_pixels")}
            task_metrics["per_class_iou"] = per_class_iou
        visible = sample["visible"] or {}
        return {
            "sample_key": key, "sample_id": sample["sample_id"], "condition": sample.get("condition"),
            "width": visible.get("width"), "height": visible.get("height"), "assets": items,
            "task": family, "classes": task.get("classes", []), "palette": palette,
            "targets": targets, "predictions": predictions, "matches": matches,
            "task_metrics": task_metrics,
            "scores": [row for row in self.csv_rows("samples") if row["sample_key"] == key],
        }


def image_bytes(raw, *, palette=None, ignore=()):
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format not in ("PNG", "JPEG", "BMP", "TIFF", "WEBP"):
                raise ReviewError("invalid_image", "图像格式不支持", 422)
            if palette is not None:
                if image.mode not in ("L", "P"):
                    raise ReviewError("invalid_mask", "掩码不包含单通道类别 ID", 422)
                # Copy the original IDs before installing the display palette.
                output = Image.frombytes("P", image.size, image.tobytes())
                colors = [0] * 768
                for key, color in palette.items():
                    index = int(key)
                    if 0 <= index < 256:
                        colors[index * 3:index * 3 + 3] = bytes.fromhex(color[1:])
                output.putpalette(colors)
                output.info["transparency"] = bytes(255 if str(i) in palette and i not in ignore else 0
                                                    for i in range(256))
            else:
                output = image.convert("RGB")
    except (OSError, Image.DecompressionBombError) as error:
        raise ReviewError("invalid_image", "图像解码失败", 422) from error
    buffer = BytesIO()
    output.save(buffer, "PNG")
    return buffer.getvalue()


def report_image(review, sample, detail, kind):
    palette = detail["palette"] if detail["task"] == "segmentation" and kind in ("label", "segmentation_mask") else None
    raw = image_bytes(review.asset(sample, kind), palette=palette,
                      ignore=(review.snapshot.get("task_protocol") or {}).get("ignore_ids", ()))
    with Image.open(BytesIO(raw)) as decoded:
        image = decoded.convert("RGBA")
    image = ImageOps.contain(image, (720, 480), Image.Resampling.NEAREST if palette else Image.Resampling.LANCZOS)
    if kind == "fused_image" and detail["task"] == "detection":
        draw = ImageDraw.Draw(image)
        ratio_x = image.width / detail["width"]
        ratio_y = image.height / detail["height"]
        for boxes, color in ((detail["targets"], "#32ebac"), (detail["predictions"], "#ff885e")):
            for box in boxes:
                x1, y1, x2, y2 = box["xyxy"]
                draw.rectangle((x1 * ratio_x, y1 * ratio_y, x2 * ratio_x, y2 * ratio_y), outline=color, width=2)
    elif kind == "fused_image" and detail["task"] == "segmentation":
        mask = Image.open(BytesIO(image_bytes(
            review.asset(sample, "segmentation_mask"), palette=detail["palette"],
            ignore=review.snapshot.get("task_protocol", {}).get("ignore_ids", ()),
        ))).convert("RGBA")
        mask = ImageOps.contain(mask, (720, 480), Image.Resampling.NEAREST)
        alpha = mask.getchannel("A").point(lambda value: round(value * 112 / 255))
        mask.putalpha(alpha)
        image = Image.alpha_composite(image, mask)
    buffer = BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii")
