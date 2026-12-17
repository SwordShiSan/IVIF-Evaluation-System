"""Offline HTML and PDF reports from the same chart specifications."""

from base64 import b64encode
import csv
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
from io import StringIO
import json
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

from .review import ReviewError, image_bytes
from .visualization import FONT_DIR, _font_subset, render_figure, run_chart

TEMPLATE = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                       autoescape=select_autoescape(("html",)))
FONT = "NotoSansSC-Regular.ttf"
_font_lock = Lock()


def _data_uri(raw, mime):
    return "data:" + mime + ";base64," + b64encode(raw).decode("ascii")


def _thumbnail(raw):
    with Image.open(BytesIO(raw)) as image:
        image = image.convert("RGB")
        image.thumbnail((900, 600), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()


def evidence_images(review, keys, overlay):
    result = []
    for key in keys:
        sample = review.sample(key)
        detail = review.evidence(key)
        images = []
        for kind, title in (("infrared", "红外"), ("visible", "可见光"),
                            ("enhanced_infrared", "红外增强"), ("enhanced_visible", "可见光增强"),
                            ("fused_image", "融合图"), ("label", "真值掩码"),
                            ("segmentation_mask", "预测掩码")):
            if kind == "label" and detail["task"] != "segmentation":
                continue
            if (detail["assets"].get(kind) or {}).get("status") != "ok":
                continue
            palette = detail["palette"] if kind in ("label", "segmentation_mask") else None
            raw = image_bytes(review.asset(sample, kind), palette=palette,
                              ignore=(review.snapshot.get("task_protocol") or {}).get("ignore_ids", ()))
            images.append({"title": title, "raw": _thumbnail(raw)})
        if detail["task"] in ("detection", "segmentation"):
            images.append({"title": "任务叠加图", "raw": _thumbnail(overlay(review, sample, detail))})
        result.append({"title": str(detail["sample_id"]) + (" · " + detail["condition"] if detail.get("condition") else ""),
                       "images": images})
    return result


def document(review, options, overlay, analysis=None):
    if not isinstance(options, dict):
        raise ReviewError("report_options", "报告配置无效", 422)
    keys = options.get("sample_keys", [])
    charts = options.get("charts", [])
    sections = options.get("sections", ["metrics", "charts", "tasks", "evidence", "analysis"])
    if (not isinstance(keys, list) or len(keys) > 6 or any(not isinstance(k, str) for k in keys)
            or len(set(keys)) != len(keys) or not isinstance(charts, list) or len(charts) > 12
            or any(not isinstance(c, dict) for c in charts) or not isinstance(sections, list)
            or any(not isinstance(s, str) or s not in {"metrics", "charts", "tasks", "evidence", "analysis"} for s in sections)):
        raise ReviewError("report_options", "报告章节、图表或样本数量无效", 422)
    summary = review.summary()
    task = summary.get("tasks", {})
    meta = [("模型", summary.get("model_name", "")), ("数据集", summary.get("dataset_id", "")),
            ("范围", summary.get("scope", "")), ("设备", summary.get("device", "")),
            ("运行", summary.get("id", "")), ("清单 SHA-256", summary.get("manifest_sha256", "")),
            ("权重 SHA-256", summary.get("model_sha256") or "未记录")]
    training = (summary.get("training") or {}).get("fusion") or {}
    if training:
        datasets = [str(item.get("dataset_id", "")) for item in training.get("datasets", [])]
        meta.append(("训练来源", " · ".join(filter(None, [training.get("category_label"), "、".join(datasets)]))))
    return {
        "title": "红外与可见光融合评测报告", "metadata": meta,
        "rows": summary["rows"] if "metrics" in sections else [],
        "tasks": task if "tasks" in sections else {},
        "charts": [run_chart(review, chart) for chart in charts] if "charts" in sections else [],
        "evidence": evidence_images(review, keys, overlay) if "evidence" in sections else [],
        "analysis": analysis if "analysis" in sections else None,
    }


def html_report(doc):
    charts = [chart | {"src": _data_uri(render_figure(chart, "svg"), "image/svg+xml")} for chart in doc["charts"]]
    evidence = [{"title": item["title"], "images": [
        {"title": image["title"], "src": _data_uri(image["raw"], "image/png")} for image in item["images"]
    ]} for item in doc["evidence"]]
    result = TEMPLATE.get_template("visual_report.html").render(**(doc | {"charts": charts, "evidence": evidence}))
    class TextCharacters(HTMLParser):
        def __init__(self):
            super().__init__()
            self.characters = set()

        def handle_data(self, data):
            self.characters.update(data)

    text = TextCharacters()
    text.feed(result)
    font = b64encode(_font_subset("".join(sorted(text.characters)))).decode("ascii")
    style = "<style>@font-face{font-family:'Noto Sans SC';src:url(data:font/woff;base64," + font + ") format('woff');}</style>"
    result = result.replace("</head>", style + "</head>", 1)
    raw = result.encode("utf-8")
    if len(raw) > 24 * 1024 * 1024:
        raise ReviewError("report_large", "报告超过 24 MiB，请减少图表或样本", 413)
    return raw


def pdf_report(doc):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                                    Image as PdfImage, KeepTogether)

    with _font_lock:
        if "NotoSansSC" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("NotoSansSC", str(FONT_DIR / FONT)))
    output = BytesIO()
    pdf = SimpleDocTemplate(output, pagesize=A4, leftMargin=22*mm, rightMargin=22*mm,
                           topMargin=23*mm, bottomMargin=20*mm, title=doc["title"])
    ink, muted, accent = colors.HexColor("#203449"), colors.HexColor("#526477"), colors.HexColor("#27658A")
    styles = {
        "title": ParagraphStyle("title", fontName="NotoSansSC", fontSize=21, leading=29, textColor=ink, spaceAfter=12),
        "heading": ParagraphStyle("heading", fontName="NotoSansSC", fontSize=14, leading=20, textColor=accent,
                                  spaceBefore=15, spaceAfter=8, keepWithNext=True),
        "body": ParagraphStyle("body", fontName="NotoSansSC", fontSize=9, leading=14, textColor=ink,
                               wordWrap="CJK", spaceAfter=4),
        "small": ParagraphStyle("small", fontName="NotoSansSC", fontSize=8, leading=12, textColor=muted,
                                wordWrap="CJK"),
        "center": ParagraphStyle("center", fontName="NotoSansSC", fontSize=9, leading=13, alignment=TA_CENTER,
                                 textColor=muted, wordWrap="CJK"),
    }
    def p(value, style="body"):
        return Paragraph(escape(str(value if value is not None else "—")), styles[style])

    def table(rows, widths):
        t = Table([[p(cell, "small") for cell in row] for row in rows], colWidths=widths,
                  repeatRows=1, hAlign="LEFT")
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf1f5")),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fb")]),
                               ("LINEBELOW", (0, 0), (-1, 0), .6, accent),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 5),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
        return t

    def image(raw, width, max_height):
        with Image.open(BytesIO(raw)) as im:
            ratio = im.height / im.width
        height = min(max_height, width * ratio)
        width = height / ratio
        return PdfImage(BytesIO(raw), width=width, height=height, hAlign="CENTER")

    story = [p(doc["title"], "title")]
    story.extend(p(str(k) + "  ·  " + str(v), "small") for k, v in doc["metadata"])
    if doc["rows"]:
        story.append(p("指标汇总", "heading"))
        comparison = doc.get("comparison", False)
        rows = [["模型", "指标", "分数", "相对 Ours", "有效 / 计划", "设备"]] if comparison else [
            ["指标", "条件", "分数", "有效 / 计划", "设备"]]
        for row in doc["rows"]:
            value = row.get("mean")
            score = f"{value:.6g}" if value is not None else "—"
            counts = f"{row.get('success_count', 0)} / {row.get('planned_count', 0)}"
            if comparison:
                delta = f"{row['delta']:+.5g}" if "delta" in row else "—"
                rows.append([row["label"], row["metric"].upper(), score, delta, counts, row.get("device", "")])
            else:
                rows.append([row["metric"].upper(), row.get("condition") or "总体", score, counts, row.get("device", "")])
        widths = [34, 22, 24, 25, 34, 27] if comparison else [31, 38, 30, 40, 27]
        story.append(table(rows, [width * mm for width in widths]))
    for chart in doc["charts"]:
        story.append(KeepTogether([p(chart["title"], "heading"),
                                   image(render_figure(chart, "png"), 160*mm, 105*mm),
                                   p(chart["caption"], "small"), Spacer(1, 4*mm)]))
    for family, task in doc["tasks"].items():
        story.append(p("检测类别结果" if family == "detection" else "分割类别结果", "heading"))
        counts = [("有效像素", task.get("valid_pixels"))] if family == "segmentation" else [("真值框", task.get("target_count"))]
        counts.append(("评测样本", task.get("evaluated_count")))
        story.append(p(" · ".join(f"{label} {value}" for label, value in counts if value is not None), "small"))
        fields = (("class_name", "target_count", "prediction_count", "ap50", "ap50_95") if family == "detection"
                  else ("class_name", "target_count", "prediction_count", "iou", "in_mean"))
        rows = [["类别", "真值数", "预测数", "AP@0.50", "AP@0.50:0.95"] if family == "detection"
                else ["类别", "真值像素", "预测像素", "IoU", "参与均值"]]
        def display(value):
            return f"{value:.5g}" if isinstance(value, float) else value
        rows.extend([[display(row.get(field)) for field in fields] for row in task.get("class_rows", [])])
        story.append(table(rows, [46*mm, 28*mm, 28*mm, 30*mm, 34*mm]))
    for sample in doc["evidence"]:
        story.append(p("样本 " + sample["title"], "heading"))
        for item in sample["images"]:
            story.append(KeepTogether([image(item["raw"], 110*mm, 70*mm), p(item["title"], "center")]))
    if doc.get("analysis"):
        story.append(p("AI 分析", "heading"))
        for heading, claims in doc["analysis"].items():
            story.append(p(heading, "heading"))
            story.extend(p(item["claim"] + "  [" + ", ".join(item["evidence_ids"]) + "]") for item in claims)

    def page(canvas, current):
        canvas.saveState()
        canvas.setFont("NotoSansSC", 8)
        canvas.setFillColor(muted)
        canvas.drawString(22*mm, 12*mm, "IVIF 评测工作台")
        canvas.drawRightString(A4[0] - 22*mm, 12*mm, str(current.page))
        canvas.restoreState()
    pdf.build(story, onFirstPage=page, onLaterPages=page)
    raw = output.getvalue()
    if len(raw) > 32 * 1024 * 1024:
        raise ReviewError("report_large", "PDF 超过 32 MiB，请减少图表或样本", 413)
    return raw


def _csv_bytes(rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        # Treat user-provided labels as text in spreadsheet applications.
        values = {key: ("'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@"))
                        else value) for key, value in row.items()}
        writer.writerow(values)
    return output.getvalue().encode("utf-8-sig")


def report_bundle(doc, review=None):
    """Package the displayed report with publication figures and its provenance."""
    output, manifest, size = BytesIO(), {}, 0
    with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=6) as archive:
        def add(name, raw):
            nonlocal size
            size += len(raw)
            if size > 128 * 1024 * 1024:
                raise ReviewError("report_large", "结果包超过 128 MiB，请减少图表或样本", 413)
            archive.writestr(name, raw)
            manifest[name] = {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}

        add("report.html", html_report(doc))
        add("report.pdf", pdf_report(doc))
        add("tables/metrics.csv", _csv_bytes(doc["rows"]))
        for family, task in doc["tasks"].items():
            add("tables/" + family + "-classes.csv", _csv_bytes(task.get("class_rows", [])))
            if family == "segmentation" and task.get("confusion_matrix"):
                matrix = [{"truth_id": i, **{str(j): count for j, count in enumerate(row)}}
                          for i, row in enumerate(task["confusion_matrix"])]
                add("tables/segmentation-confusion.csv", _csv_bytes(matrix))
        for index, chart in enumerate(doc["charts"], 1):
            base = f"figures/{index:02d}-{chart['kind']}"
            add(base + ".svg", render_figure(chart, "svg"))
            add(base + ".png", render_figure(chart, "png"))
            add(base + ".vl.json", json.dumps(chart["spec"], ensure_ascii=False, allow_nan=False).encode("utf-8"))
        for i, sample in enumerate(doc["evidence"], 1):
            for j, image in enumerate(sample["images"], 1):
                add(f"evidence/{i:02d}-{j:02d}.png", image["raw"])
        if review is not None:
            for kind in ("summary", "samples", "classes", "detection-matches", "pr-curves", "confusion-matrix"):
                try:
                    path = review.csv_path(kind)
                except ReviewError as error:
                    if error.code in ("csv_missing", "result_missing"):
                        continue
                    raise
                if path.stat().st_size + size > 128 * 1024 * 1024:
                    raise ReviewError("report_large", "结果包超过 128 MiB，请使用原始 CSV 下载", 413)
                add("raw/" + path.name, path.read_bytes())
            add("config.json", review.path("config.json").read_bytes())
        add("manifest.json", json.dumps({"version": 1, "files": manifest}, ensure_ascii=False,
                                         indent=2).encode("utf-8"))
    return output.getvalue()
