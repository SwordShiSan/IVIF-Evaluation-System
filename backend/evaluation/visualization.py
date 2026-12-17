"""Chart specifications built from published evaluation evidence."""

from hashlib import sha256
from functools import lru_cache
from io import BytesIO
from math import isfinite
from pathlib import Path
from threading import Lock
import heapq
import re
from base64 import b64encode
from xml.etree import ElementTree

from .comparison import _signature
from .metrics import METRICS
from .review import ReviewError

FONT_DIR = Path(__file__).parent / "assets" / "fonts"
COLORS = ["#27658A", "#B56835", "#36806B", "#855B91", "#A64F60", "#547B9E", "#81753D", "#526477"]
VERSION = 1
VL_VERSION = "6.4"
_font_lock = Lock()
_fonts_ready = False


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _metric(name):
    if not isinstance(name, str) or name not in METRICS:
        raise ReviewError("chart_metric", "未知指标", 422)
    return METRICS[name]


def _base(values, **parts):
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "data": {"values": values},
        "background": "#ffffff",
        "config": {
            "font": "Noto Sans SC",
            "axis": {"labelFont": "Noto Sans SC", "titleFont": "Noto Sans SC",
                     "labelColor": "#405469", "titleColor": "#203449",
                     "domainColor": "#afbdc9", "tickColor": "#afbdc9",
                     "gridColor": "#e9eef2", "labelFontSize": 12, "titleFontSize": 13},
            "legend": {"labelFont": "Noto Sans SC", "titleFont": "Noto Sans SC"},
            "view": {"stroke": None},
        },
        **parts,
    }


def _chart(kind, title, caption, spec):
    return {"version": VERSION, "kind": kind, "title": title, "caption": caption, "spec": spec}


def _color(field, labels):
    return {"field": field, "type": "nominal",
            "scale": {"domain": labels, "range": COLORS[:len(labels)]}, "legend": None}


def _direction(metric):
    return "越高越好" if _metric(metric).higher_better else "越低越好"


def overview(review, condition=""):
    summary = review.summary()
    rows = []
    for row in summary["rows"]:
        if (row.get("condition") or "") != condition:
            continue
        metric = row["metric"]
        if metric not in METRICS:
            continue
        try:
            group, _, _ = _signature(review, summary, row, metric, condition)
            reason = None
        except (ValueError, KeyError):
            group, reason = None, "指标覆盖或评分协议不完整"
        rows.append(row | {"higher_better": METRICS[metric].higher_better, "group": group,
                           "comparison_reason": reason})
    return {"version": VERSION, "rows": rows}


def _violin(series, metric):
    values = []
    labels = [item["label"] for item in series]
    for item in series:
        label = item["label"]
        for point in item.get("density", []):
            width = point["relative_density"]
            values.append({"label": label, "type": "density", "score": point["score"],
                           "left": -width, "right": width})
        if item.get("median") is not None:
            values.append({"label": label, "type": "summary", **{
                key: item.get(key) for key in ("min", "q1", "median", "q3", "max", "n")}})
    layers = [
        {"transform": [{"filter": "datum.type === 'density'"}],
         "mark": {"type": "area", "orient": "horizontal", "opacity": .7},
         "encoding": {"x": {"field": "left", "type": "quantitative", "scale": {"domain": [-1, 1]}, "axis": None},
                      "x2": {"field": "right"},
                      "y": {"field": "score", "type": "quantitative", "title": metric.upper(),
                            "scale": {"zero": False}},
                      "color": _color("label", labels)}},
        {"transform": [{"filter": "datum.type === 'summary'"}],
         "mark": {"type": "rule", "color": "#34485a", "strokeWidth": 1.5},
         "encoding": {"x": {"value": 70}, "y": {"field": "min", "type": "quantitative", "title": metric.upper(),
                                               "scale": {"zero": False}}, "y2": {"field": "max"}}},
        {"transform": [{"filter": "datum.type === 'summary'"}],
         "mark": {"type": "rule", "color": "#263b50", "strokeWidth": 7, "strokeCap": "round"},
         "encoding": {"x": {"value": 70}, "y": {"field": "q1", "type": "quantitative", "title": metric.upper(),
                                               "scale": {"zero": False}}, "y2": {"field": "q3"}}},
        {"transform": [{"filter": "datum.type === 'summary'"}],
         "mark": {"type": "point", "filled": True, "size": 65, "color": "#ffffff", "stroke": "#263b50"},
         "encoding": {"x": {"value": 70}, "y": {"field": "median", "type": "quantitative", "title": metric.upper(),
                                               "scale": {"zero": False}},
                      "tooltip": [{"field": key, "type": "quantitative", "format": ".4~g"}
                                  for key in ("min", "q1", "median", "q3", "max", "n")]}},
    ]
    # A fixed 140 pixel facet keeps the summary aligned with the density center.
    return _base(values, facet={"column": {"field": "label", "type": "nominal", "sort": labels,
                                          "title": None, "header": {"labelLimit": 120}}},
                 spec={"width": 140, "height": 270, "layer": layers},
                 resolve={"scale": {"y": "shared"}})


def _bars(values, title, direction=True, by_label=False):
    order = {"field": "value", "op": "max", "order": "descending" if direction else "ascending"}
    return _base(values, width=420, height={"step": 32}, padding={"left": 5, "right": 45, "top": 8, "bottom": 5},
                 layer=[
        {"mark": {"type": "bar", "cornerRadiusEnd": 3, "size": 19},
         "encoding": {"y": {"field": "label", "type": "nominal", "sort": order, "title": None},
                      "x": {"field": "value", "type": "quantitative", "title": title,
                            "scale": {"zero": True, "nice": True}},
                      "color": _color("label", [item["label"] for item in values]) if by_label else {"value": COLORS[0]},
                      "tooltip": [{"field": "label"}, {"field": "value", "format": ".5~g"}]}},
        {"transform": [{"filter": "datum.value >= 0"}], "mark": {"type": "text", "align": "left", "dx": 5},
         "encoding": {"y": {"field": "label", "type": "nominal", "sort": order},
                      "x": {"field": "value", "type": "quantitative"},
                      "text": {"field": "value", "type": "quantitative", "format": ".4~g"}}},
        {"transform": [{"filter": "datum.value < 0"}], "mark": {"type": "text", "align": "right", "dx": -5},
         "encoding": {"y": {"field": "label", "type": "nominal", "sort": order},
                      "x": {"field": "value", "type": "quantitative"},
                      "text": {"field": "value", "type": "quantitative", "format": ".4~g"}}},
    ])


def _distribution_chart(review, kind, metric, condition):
    _metric(metric)
    dist = review.distribution(metric, condition)
    if kind == "violin":
        series = [dist | {"label": review.info["model_name"], "n": dist["finite_count"]}]
        spec = _violin(series, metric)
        caption = f"有限分数 n={dist['finite_count']}，箱体为四分位区间，中点为中位数。{_direction(metric)}。"
    else:
        values = [item | {"label": f"{item['start']:.4g} – {item['end']:.4g}"} for item in dist["bins"]]
        if len(values) == 1 and values[0]["start"] == values[0]["end"]:
            value = values[0]["start"]
            values[0]["start"], values[0]["end"] = value - max(abs(value) * .01, .01), value + max(abs(value) * .01, .01)
        spec = _base(values, width=420, height=250, mark={"type": "bar", "color": COLORS[0]},
                     encoding={"x": {"field": "start", "type": "quantitative", "title": metric.upper(),
                                     "scale": {"zero": False}}, "x2": {"field": "end"},
                               "y": {"field": "count", "type": "quantitative", "title": "样本数"},
                               "tooltip": [{"field": "label", "title": "区间"}, {"field": "count", "title": "样本数"}]})
        caption = f"有限分数 n={dist['finite_count']}。{_direction(metric)}。"
    chart = _chart(kind, f"{metric.upper()} · {'分布' if kind == 'violin' else '直方图'}", caption, spec)
    chart["stats"] = [{"label": label, "value": dist[key]} for key, label in
                      (("finite_count", "有效样本"), ("min", "最小值"), ("q1", "第一四分位"),
                       ("median", "中位数"), ("q3", "第三四分位"), ("max", "最大值"))]
    return chart


def _scatter(review, x_metric, y_metric, condition):
    for metric in (x_metric, y_metric):
        if _metric(metric).family not in ("fusion", "iqa"):
            raise ReviewError("chart_metric", "散点图需要逐样本指标", 422)
    if x_metric == y_metric:
        raise ReviewError("chart_metric", "请选择两个不同指标", 422)
    pairs = {}
    for row in review.csv_rows("samples"):
        if row["metric"] not in (x_metric, y_metric) or (row.get("condition") or "") != condition:
            continue
        if row["status"] == "ok" and _number(row.get("score")):
            pairs.setdefault(row["sample_key"], {})[row["metric"]] = row["score"]
    values = [{"key": key, "x": row[x_metric], "y": row[y_metric]}
              for key, row in pairs.items() if x_metric in row and y_metric in row]
    total = len(values)
    if total > 2000:
        values = heapq.nsmallest(2000, values, key=lambda item: sha256(item["key"].encode()).digest())
    values.sort(key=lambda item: item["key"])
    spec = _base(values, width=420, height=270,
                 params=[{"name": "viewport", "select": {"type": "interval", "bind": "scales"}}],
                 mark={"type": "circle", "size": 38, "opacity": .65, "color": COLORS[0]},
                 encoding={"x": {"field": "x", "type": "quantitative", "title": x_metric.upper(), "scale": {"zero": False}},
                           "y": {"field": "y", "type": "quantitative", "title": y_metric.upper(), "scale": {"zero": False}},
                           "tooltip": [{"field": "key", "title": "样本"},
                                       {"field": "x", "title": x_metric.upper(), "format": ".5~g"},
                                       {"field": "y", "title": y_metric.upper(), "format": ".5~g"}]})
    return _chart("scatter", f"{x_metric.upper()} 与 {y_metric.upper()}", f"配对样本 {total} 个，显示 {len(values)} 个。", spec)


def run_chart(review, options):
    kind = options.get("kind", "")
    metric = options.get("metric", "")
    condition = options.get("condition", "")
    if not isinstance(kind, str) or not isinstance(condition, str):
        raise ReviewError("chart_options", "图表类型或条件无效", 422)
    if kind in ("violin", "histogram"):
        if _metric(metric).family not in ("fusion", "iqa"):
            raise ReviewError("chart_metric", "任务指标为整集统计，没有逐样本分布", 422)
        return _distribution_chart(review, kind, metric, condition)
    if kind == "scatter":
        return _scatter(review, metric, options.get("y_metric", ""), condition)
    tasks = review.task()
    if kind == "classes":
        family = options.get("family", "")
        field = options.get("field", "")
        if (not isinstance(family, str) or not isinstance(field, str) or family not in tasks
                or field not in ({"ap50", "ap50_95"} if family == "detection" else {"iou"})):
            raise ReviewError("chart_task", "类别指标不可用", 422)
        values = [{"label": row["class_name"], "value": row.get(field)}
                  for row in tasks[family]["class_rows"] if _number(row.get(field))]
        return _chart(kind, "逐类 " + field.upper(), "无有效真值或并集的类别可能没有分数。",
                      _bars(values, field.upper()))
    if kind == "confusion":
        task = tasks.get("segmentation")
        if not task:
            raise ReviewError("chart_task", "没有分割结果", 422)
        normalized = options.get("normalized") in (True, "true", "1")
        names = (review.snapshot.get("task_protocol") or {}).get("classes", [])
        values = []
        for i, row in enumerate(task["confusion_matrix"]):
            total = sum(row)
            for j, count in enumerate(row):
                values.append({"truth": names[i], "prediction": names[j], "count": count,
                               "value": count / total if normalized and total else (None if normalized else count)})
        spec = _base(values, width={"step": 25}, height={"step": 25}, mark="rect",
                     encoding={"x": {"field": "prediction", "type": "nominal", "sort": names, "title": "预测类别"},
                               "y": {"field": "truth", "type": "nominal", "sort": names, "title": "真值类别"},
                               "color": {"field": "value", "type": "quantitative",
                                         "scale": {"scheme": "blues", "domainMin": 0, **({"domainMax": 1} if normalized else {})},
                                         "title": "行比例" if normalized else "像素数"},
                               "tooltip": [{"field": "truth", "title": "真值"}, {"field": "prediction", "title": "预测"},
                                           {"field": "count", "title": "像素数"}, {"field": "value", "format": ".2%" if normalized else ",d"}]})
        return _chart(kind, "分割混淆矩阵", "真值为行，预测为列。", spec)
    if kind == "pr":
        try:
            class_id = int(options.get("class_id", 0))
            threshold = float(options.get("iou", .5))
        except (ValueError, TypeError) as error:
            raise ReviewError("chart_task", "类别或阈值无效", 422) from error
        curve = review.pr_curve(class_id, threshold)
        points = curve["points"]
        if not points:
            spec = _base([{"message": "暂无 PR 点"}], width=420, height=80,
                         mark={"type": "text", "fontSize": 16, "color": "#526477"},
                         encoding={"text": {"field": "message"}})
            return _chart(kind, f"{curve['class_name']} · PR",
                          f"IoU={threshold:.2f}，该类别没有可绘制的 PR 点。", spec)
        if len(points) > 1500:
            points = [points[round(i * (len(points) - 1) / 1499)] for i in range(1500)]
        spec = _base(points, width=420, height=270, mark={"type": "line", "color": COLORS[0], "point": True},
                     encoding={"x": {"field": "recall", "type": "quantitative", "title": "召回率", "scale": {"domain": [0, 1]}},
                               "y": {"field": "precision", "type": "quantitative", "title": "精确率", "scale": {"domain": [0, 1]}},
                               "order": {"field": "rank", "type": "quantitative"},
                               "tooltip": [{"field": "recall", "format": ".3f"}, {"field": "precision", "format": ".3f"},
                                           {"field": "score", "title": "置信度", "format": ".3f"}]})
        return _chart(kind, f"{curve['class_name']} · PR", f"IoU={threshold:.2f}，显示 {len(points)} 个点。", spec)
    raise ReviewError("chart_kind", "未知图表类型", 422)


def comparison_chart(body):
    kind, metric = body.get("kind"), body.get("metric", "")
    entries = body.get("entries", [])
    if kind not in ("bars", "matrix", "violin") or not isinstance(entries, list) or not 2 <= len(entries) <= 8:
        raise ReviewError("chart_comparison", "请选择 2 至 8 条运行", 422)
    rows, labels, series = [], [], []
    group = body.get("group")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ReviewError("chart_comparison", "运行数据无效", 422)
        label = entry.get("label", "")
        if not isinstance(label, str) or not 1 <= len(label) <= 100 or label in labels:
            raise ReviewError("chart_comparison", "运行标签无效或重复", 422)
        labels.append(label)
        items = entry.get("rows", [])
        if not isinstance(items, list) or len(items) > len(METRICS):
            raise ReviewError("chart_comparison", "指标数量无效", 422)
        seen = set()
        for row in items:
            if not isinstance(row, dict):
                raise ReviewError("chart_comparison", "指标数据无效", 422)
            name, value, signature = row.get("metric"), row.get("mean"), row.get("group")
            _metric(name)
            if name in seen or (value is not None and not _number(value)):
                raise ReviewError("chart_comparison", "指标数据无效", 422)
            if signature is not None and (not isinstance(signature, str) or not re.fullmatch(r"[a-f0-9]{64}", signature)):
                raise ReviewError("chart_comparison", "评分协议摘要无效", 422)
            seen.add(name)
            rows.append({"label": label, "metric": name.upper(), "id": name, "value": value, "group": signature})
        dist = entry.get("distribution")
        if dist is not None:
            if not isinstance(dist, dict) or not isinstance(dist.get("density", []), list) or len(dist["density"]) > 100:
                raise ReviewError("chart_comparison", "分布数据无效", 422)
            stats = {key: dist.get(key) for key in ("min", "q1", "median", "q3", "max", "n")}
            if any(value is not None and not _number(value) for value in stats.values()):
                raise ReviewError("chart_comparison", "分布统计无效", 422)
            density = dist.get("density", [])
            if any(not isinstance(p, dict) or not _number(p.get("score")) or
                   not _number(p.get("relative_density")) or not 0 <= p["relative_density"] <= 1 for p in density):
                raise ReviewError("chart_comparison", "分布密度无效", 422)
            series.append(stats | {"label": label, "density": density})
    if kind == "matrix":
        counts = {}
        for row in rows:
            if row["group"] and row["value"] is not None:
                counts.setdefault((row["id"], row["group"]), []).append(row["value"])
        for row in rows:
            values = counts.get((row["id"], row["group"]), [])
            if len(values) >= 2 and row["value"] is not None:
                low, high = min(values), max(values)
                level = (row["value"] - low) / (high - low) if high > low else .5
                row["level"] = level if METRICS[row["id"]].higher_better else 1 - level
            else:
                row["level"] = None
        spec = _base(rows, width={"step": 90}, height={"step": 28}, layer=[
            {"mark": "rect", "encoding": {"x": {"field": "label", "type": "nominal", "sort": labels, "title": None},
                                           "y": {"field": "metric", "type": "nominal", "title": None},
                                           "color": {"field": "level", "type": "quantitative",
                                                     "scale": {"domain": [0, 1], "scheme": "tealblues"}, "title": "组内相对表现"},
                                           "tooltip": [{"field": "label"}, {"field": "metric"}, {"field": "value", "format": ".5~g"}]}},
            {"mark": {"type": "text", "color": "#182e40"}, "encoding": {
                "x": {"field": "label", "type": "nominal", "sort": labels},
                "y": {"field": "metric", "type": "nominal"},
                "text": {"field": "value", "type": "quantitative", "format": ".4~g"}}},
        ])
        return _chart(kind, "指标对比矩阵", "颜色仅在同一指标、兼容组内归一化，数值为原始分数。", spec)
    _metric(metric)
    selected = [row for row in rows if row["id"] == metric and row["group"] == group and _number(row["value"])]
    if not group or len(selected) < 2:
        raise ReviewError("chart_comparison", "此图需要至少两条评分协议兼容的运行", 422)
    if kind == "bars":
        values = [{"label": row["label"], "value": row["value"]} for row in selected]
        return _chart(kind, metric.upper() + " · 算法比较", _direction(metric),
                      _bars(values, metric.upper(), METRICS[metric].higher_better, by_label=True))
    selected_labels = {row["label"] for row in selected}
    series = [item for item in series if item["label"] in selected_labels]
    if len(series) != len(selected):
        raise ReviewError("chart_comparison", "缺少逐样本分布", 422)
    return _chart(kind, metric.upper() + " · 分布比较", _direction(metric) + "，中点为中位数。", _violin(series, metric))


def render_figure(chart, format):
    global _fonts_ready
    import vl_convert as vlc
    with _font_lock:
        if not _fonts_ready:
            vlc.register_font_directory(str(FONT_DIR))
            _fonts_ready = True
    if format == "svg":
        svg = vlc.vegalite_to_svg(chart["spec"], vl_version=VL_VERSION, allowed_base_urls=[])
        # Embed a small, licensed font subset so exported Chinese labels work offline.
        characters = "".join(sorted(set("".join(ElementTree.fromstring(svg).itertext()))))
        font = _font_subset(characters)
        style = ("<style>@font-face{font-family:'Noto Sans SC';src:url(data:font/woff;base64,"
                 + b64encode(font).decode("ascii") + ") format('woff');}</style>")
        start = svg.index(">", svg.index("<svg")) + 1
        return (svg[:start] + style + svg[start:]).encode("utf-8")
    if format == "png":
        # Vega uses CSS pixels at 96 dpi. Preserve the physical size and record 300 dpi.
        from io import BytesIO
        from PIL import Image
        raw = vlc.vegalite_to_png(chart["spec"], vl_version=VL_VERSION, scale=300 / 96, allowed_base_urls=[])
        with Image.open(BytesIO(raw)) as image:
            output = BytesIO()
            image.save(output, format="PNG", dpi=(300, 300))
            return output.getvalue()
    raise ReviewError("chart_format", "图形格式需为 svg 或 png", 422)


@lru_cache(maxsize=32)
def _font_subset(characters):
    from fontTools import subset
    options = subset.Options()
    options.layout_features = ["*"]
    font = subset.load_font(str(FONT_DIR / "NotoSansSC-Regular.ttf"), options)
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(text=characters)
    subsetter.subset(font)
    font.flavor = "woff"
    output = BytesIO()
    font.save(output)
    font.close()
    return output.getvalue()
