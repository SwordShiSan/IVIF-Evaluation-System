"""Recalculate published sample scores using the supplied reference scripts."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import runpy


COMPARABLE_STATUSES = {"ok", "undefined", "positive_infinity", "negative_infinity"}


def _load_runs(run_dirs):
    rows = []
    for run_dir in run_dirs:
        config = json.loads((run_dir / "config.json").read_text(encoding="utf-8-sig"))
        samples = {sample["sample_key"]: sample for sample in config["samples"]}
        with (run_dir / "samples.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["family"] in {"fusion", "iqa"}:
                    rows.append((run_dir, samples[row["sample_key"]], row))
    return rows


def _fusion_references(rows, references, data_root):
    import cv2
    import numpy as np

    evaluator = runpy.run_path(str(references / "Evaluator.py"))["Evaluator"]
    single = runpy.run_path(str(references / "test_iqa.py"))["Evaluator"]
    evaluator_methods = {
        name.lower(): getattr(evaluator, name)
        for name in ("MI", "MSE", "CC", "PSNR", "SCD", "VIFF", "Qabf", "SSIM")
    }
    if rows:
        print(f"Recalculating {len(rows)} reference fusion scores.", flush=True)

    def gray(path, single_image):
        data = np.fromfile(path, dtype=np.uint8)
        if single_image:
            return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE).astype(np.float32)
        color = cv2.imdecode(data, cv2.IMREAD_COLOR).astype(np.float32)
        return np.rint(cv2.cvtColor(color, cv2.COLOR_BGR2GRAY))

    for run_dir, sample, row in rows:
        metric = row["metric"].lower()
        fused_path = run_dir / row["fused_image"]
        if metric in {"en", "sd", "sf", "ag"}:
            score = getattr(single, metric.upper())(gray(fused_path, True))
        else:
            sources = (gray(data_root / sample[key]["path"], False) for key in ("infrared", "visible"))
            inputs = (gray(fused_path, False), *sources)
            if metric == "ssim":
                # The float representation in Evaluator.py has the same 8-bit values.
                # uint8 allows the reference function to infer data_range=255.
                inputs = tuple(image.astype(np.uint8) for image in inputs)
            score = evaluator_methods[metric](*inputs)
        yield run_dir, row, float(score)


def _iqa_references(rows, device):
    from PIL import Image
    import pyiqa
    import torch
    from torchvision import transforms

    requested = torch.device(device)
    for metric in sorted({row["metric"] for _, _, row in rows}):
        print(f"Recalculating {metric} on {requested}.", flush=True)
        model = pyiqa.create_metric(metric, device=requested, as_loss=False)
        for run_dir, _, row in rows:
            if row["metric"] == metric:
                with Image.open(run_dir / row["fused_image"]) as image:
                    batch = transforms.ToTensor()(image.convert("RGB")).unsqueeze(0).to(requested)
                yield run_dir, row, model(batch).item()
        del model
        if requested.type == "cuda":
            torch.cuda.empty_cache()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dirs", nargs="+", type=Path)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--references", type=Path, required=True)
    parser.add_argument("--iqa-cache-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--absolute-tolerance", type=float, default=1e-6)
    parser.add_argument("--relative-tolerance", type=float, default=1e-6)
    args = parser.parse_args()
    if any(
        not math.isfinite(tolerance) or tolerance < 0
        for tolerance in (args.absolute_tolerance, args.relative_tolerance)
    ):
        parser.error("comparison tolerances must be finite and nonnegative")

    os.environ["TORCH_HOME"] = str(args.iqa_cache_root.resolve() / "torch")
    os.environ["XDG_CACHE_HOME"] = str(args.iqa_cache_root.resolve())
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    os.environ.setdefault("MKL_NUM_THREADS", "4")

    rows = _load_runs(args.run_dirs)
    comparable = [
        item for item in rows if item[2]["status"] in COMPARABLE_STATUSES and item[2]["fused_image"]
    ]
    fusion_rows = [item for item in comparable if item[2]["family"] == "fusion"]
    iqa_rows = [item for item in comparable if item[2]["family"] == "iqa"]
    skipped = [
        {"run": run_dir.name, **row}
        for run_dir, _, row in rows
        if row["status"] not in COMPARABLE_STATUSES or not row["fused_image"]
    ]
    observed = [
        *_fusion_references(fusion_rows, args.references, args.data_root),
        *_iqa_references(iqa_rows, args.device),
    ]
    comparisons = []
    for run_dir, row, reference in observed:
        actual = float(row["score"]) if row["score"] else None
        if math.isnan(reference):
            reference_status = "undefined"
        elif math.isinf(reference):
            reference_status = "positive_infinity" if reference > 0 else "negative_infinity"
        else:
            reference_status = "ok"
        match = row["status"] == reference_status
        difference = None
        if reference_status == "ok":
            match = match and actual is not None and math.isclose(
                actual, reference,
                abs_tol=args.absolute_tolerance, rel_tol=args.relative_tolerance,
            )
            difference = abs(actual - reference) if actual is not None else None
        comparisons.append({
            "run": run_dir.name,
            "sample_key": row["sample_key"],
            "metric": row["metric"],
            "observed": actual,
            "observed_status": row["status"],
            "reference": reference if reference_status == "ok" else None,
            "reference_status": reference_status,
            "absolute_difference": difference,
            "match": match,
        })
    mismatches = sum(not row["match"] for row in comparisons)
    report = {
        "device": args.device,
        "absolute_tolerance": args.absolute_tolerance,
        "relative_tolerance": args.relative_tolerance,
        "expected_rows": len(rows),
        "compared_rows": len(comparisons),
        "mismatches": mismatches,
        "skipped": skipped,
        "comparisons": comparisons,
    }
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Compared {len(comparisons)} / {len(rows)} rows. Mismatches: {mismatches}.")
    return int(not rows or skipped or mismatches or len(comparisons) != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
