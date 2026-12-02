"""Dataset layout and evaluation protocol declarations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetSpec:
    dataset_id: str
    relative_root: str
    layouts: tuple[str, ...]
    classes: tuple[str, ...] = ()
    label_format: str | None = None
    ignore_ids: tuple[int, ...] = ()

    @property
    def task_metric(self) -> str | None:
        return {"yolo": "detection", "mask": "segmentation"}.get(self.label_format)

    @property
    def allowed_metrics(self) -> tuple[str, ...]:
        if self.layouts == ("conditions",):
            return ("iqa",)
        return ("fusion", "iqa") + ((self.task_metric,) if self.task_metric else ())


DATASETS = (
    DatasetSpec(
        "m3fd", "M3FD_test/M3FD", ("val", "test"),
        ("People", "Car", "Bus", "Lamp", "Motorcycle", "Truck"), "yolo",
    ),
    DatasetSpec(
        "llvip", "LLVIP_test/LLVIP", ("val", "test"), ("Person",), "yolo",
    ),
    DatasetSpec(
        "fmb", "FMB_test/FMB", ("val", "test"),
        ("background", "Road", "Sidewalk", "Building", "Lamp", "Sign", "Vegetation",
         "Sky", "Person", "Car", "Truck", "Bus", "Motorcycle", "Bicycle", "Pole"),
        "mask", (255,),
    ),
    DatasetSpec(
        "msrs", "MSRS_test/MSRS", ("val", "test"),
        ("unlabeled", "car", "person", "bike", "curve", "car_stop", "guardrail",
         "color_cone", "bump"),
        "mask", (255,),
    ),
    DatasetSpec("ddl-12", "DDL-12_test/DDL-12", ("conditions",)),
)
