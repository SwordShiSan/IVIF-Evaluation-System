"""Regression tests for chart data, offline reports and the public routes."""

from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image

from evaluation.review import ReviewError
from evaluation.visual_reports import document, html_report, pdf_report, report_bundle
from evaluation.visualization import comparison_chart, render_figure, run_chart
from evaluation.workbench import task_overlay_bytes
import test_workbench as workbench_fixture


class ExampleReview:
    info = {"model_name": "融合模型"}
    snapshot = {"task_protocol": {"classes": ["背景", "目标"]}}

    def summary(self):
        return {"id": "a" * 32, "model_name": "融合模型", "dataset_id": "fmb", "scope": "val",
                "device": "cpu", "manifest_sha256": "abc", "rows": [{"metric": "en", "mean": 2.0,
                "condition": "", "device": "cpu", "success_count": 2, "planned_count": 2}],
                "tasks": self.task()}

    def distribution(self, metric, condition=""):
        return {"finite_count": 2, "min": 1., "q1": 1.5, "median": 2., "q3": 2.5, "max": 3.,
                "density": [{"score": 1., "relative_density": .5}, {"score": 2., "relative_density": 1.},
                            {"score": 3., "relative_density": .5}],
                "bins": [{"start": 1., "end": 2., "count": 1}, {"start": 2., "end": 3., "count": 1}]}

    def csv_rows(self, name):
        return iter([{"metric": metric, "condition": "", "status": "ok", "score": value, "sample_key": key}
                     for key, metric, value in [("a", "en", 1.), ("a", "ssim", .5),
                                                ("b", "en", 3.), ("b", "ssim", .8)]])

    def task(self):
        return {"detection": {"class_rows": [{"class_name": "目标", "ap50": .6, "ap50_95": .4}]},
                "segmentation": {"class_rows": [{"class_name": "背景", "iou": .8, "in_mean": True}],
                                 "confusion_matrix": [[7, 1], [2, 4]]}}

    def pr_curve(self, class_id, threshold):
        return {"class_name": "目标", "points": [{"rank": 1, "recall": .5, "precision": 1., "score": .9},
                                                    {"rank": 2, "recall": 1., "precision": .5, "score": .5}]}


@pytest.mark.parametrize("options", [
    {"kind": "violin", "metric": "en"}, {"kind": "histogram", "metric": "en"},
    {"kind": "scatter", "metric": "en", "y_metric": "ssim"},
    {"kind": "classes", "family": "detection", "field": "ap50"},
    {"kind": "classes", "family": "segmentation", "field": "iou"},
    {"kind": "confusion", "normalized": True}, {"kind": "pr", "class_id": 0, "iou": .5},
])
def test_every_chart_renders_offline(options):
    chart = run_chart(ExampleReview(), options)
    svg = render_figure(chart, "svg")
    assert b"<svg" in svg and b"@font-face" in svg
    png = Image.open(BytesIO(render_figure(chart, "png")))
    assert png.width > 100 and abs(png.info["dpi"][0] - 300) < 1


def test_comparison_respects_groups_and_metric_direction():
    entries = [{"label": label, "rows": [{"metric": "mse", "mean": value, "group": "a" * 64}]}
               for label, value in [("A", 2.), ("B", 1.)]]
    chart = comparison_chart({"kind": "matrix", "entries": entries})
    assert [row["level"] for row in chart["spec"]["data"]["values"]] == [0., 1.]
    assert b"<svg" in render_figure(chart, "svg")
    with pytest.raises(ReviewError):
        comparison_chart({"kind": "bars", "metric": "mse", "group": "b" * 64, "entries": entries})
    with pytest.raises(ReviewError):
        comparison_chart({"kind": "matrix", "entries": [None, {}]})
    with pytest.raises(ReviewError):
        comparison_chart({"kind": "matrix", "entries": [{"label": "A", "rows": [None]}, {"label": "B"}]})


def test_empty_pr_curve_explains_missing_points():
    class EmptyReview(ExampleReview):
        def pr_curve(self, class_id, threshold):
            return {"class_name": "目标", "points": []}

    chart = run_chart(EmptyReview(), {"kind": "pr", "class_id": 0})
    assert "没有可绘制" in chart["caption"]
    assert "暂无 PR 点" in chart["spec"]["data"]["values"][0]["message"]
    assert b"<svg" in render_figure(chart, "svg")


def test_report_and_bundle_are_self_contained():
    doc = document(ExampleReview(), {"charts": [{"kind": "violin", "metric": "en"}],
                                     "sections": ["metrics", "charts", "tasks"]}, lambda *args: b"")
    html = html_report(doc)
    assert "融合模型".encode() in html and b"data:image/svg+xml;base64," in html
    assert pdf_report(doc).startswith(b"%PDF-")
    with ZipFile(BytesIO(report_bundle(doc))) as archive:
        assert {"report.html", "report.pdf", "figures/01-violin.svg", "figures/01-violin.png",
                "figures/01-violin.vl.json", "tables/metrics.csv", "manifest.json"} <= set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
        assert len(manifest["files"]["report.pdf"]["sha256"]) == 64


def test_detection_overlay_preserves_size_and_draws_both_box_types():
    source = BytesIO()
    Image.new("RGB", (320, 200), "white").save(source, format="PNG")
    active = SimpleNamespace(snapshot={"task_protocol": {"classes": ["车辆"]}},
                             asset=lambda sample, kind: source.getvalue())
    detail = {"task": "detection", "targets": [{"class_id": 0, "xyxy": [20, 45, 100, 120]}],
              "predictions": [{"class_id": 0, "xyxy": [180, 80, 280, 160], "score": .91}]}
    image = Image.open(BytesIO(task_overlay_bytes(active, {}, detail)))
    assert image.size == (320, 200)
    assert image.getpixel((20, 60)) == (66, 230, 163)
    assert image.getpixel((180, 110)) == (251, 146, 103)
    assert image.getpixel((25, 40)) != (255, 255, 255)


def test_routes_with_published_run():
    fixture = workbench_fixture.WorkbenchTests()
    fixture.setUp()
    try:
        base = "/api/runs/" + workbench_fixture.RUN_A
        assert fixture.client.get(base + "/visualization?kind=overview").status_code == 200
        response = fixture.client.get(base + "/figure?kind=histogram&metric=en&format=svg")
        assert response.status_code == 200, response.json
        assert response.mimetype == "image/svg+xml"
        for format, prefix in [("html", b"<!doctype html>"), ("pdf", b"%PDF-"), ("zip", b"PK")]:
            response = fixture.client.post(base + "/visual-report", json={"format": format, "charts": [],
                "sections": ["metrics"], "sample_keys": []})
            assert response.status_code == 200, response.json
            assert response.data.startswith(prefix)
        assert fixture.client.get(base + "/figure?kind=violin&metric=missing").status_code == 422
        assert fixture.client.post(base + "/visual-report", json={"format": "bad"}).status_code == 422
        assert fixture.client.post("/api/visualizations/comparison", json={"kind": "matrix", "entries": []}).status_code == 422
        entries = [{"label": label, "info": {"id": label * 32, "source": "main", "device": "cpu"},
                    "rows": [{"metric": "mse", "mean": score, "group": "a" * 64,
                              "success_count": 2, "planned_count": 2}]}
                   for label, score in [("A", 2.), ("B", 1.)]]
        comparison = {"kind": "bars", "metric": "mse", "group": "a" * 64, "entries": entries}
        response = fixture.client.post("/api/visualizations/figure", json=comparison | {"format": "svg"})
        assert response.status_code == 200 and b"<svg" in response.data
        report = {"entries": entries, "ours": "B", "charts": [{"kind": "matrix"}, comparison],
                  "sections": ["metrics", "charts"], "format": "html"}
        response = fixture.client.post("/api/visualizations/comparison-report", json=report)
        assert response.status_code == 200 and "Ours 基准".encode() in response.data
        assert fixture.client.post("/api/visualizations/comparison-report",
                                   json=report | {"sections": [[]]}).status_code == 422
    finally:
        fixture.doCleanups()
