"""Create the dual-modality DFPIR preprocessor without modifying a published package."""

import argparse
import json
from pathlib import Path
import shutil


CONDITIONS = {
    **{name: "visible" for name in ("VI_Noise", "VI_Over_exposure", "VI_Blur", "VI_Haze", "VI_Rain",
                                    "VI_Low_light", "VI_Haze_Low", "VI_Noise_Low", "VI_Rain_Haze",
                                    "llsn", "oelc", "rhrn")},
    **{name: "infrared" for name in ("IR_Low_contrast", "IR_Noise", "IR_Stripe_noise")},
}


def prepare(old_package, new_package, weight, report):
    old_package, new_package = Path(old_package).resolve(strict=True), Path(new_package).resolve()
    if new_package.exists():
        raise FileExistsError(f"Refusing to overwrite {new_package}")
    adapter = Path(__file__).resolve().parents[1] / "examples/model_packages/dfpir/adapter.py"
    new_package.mkdir(parents=True)
    shutil.copytree(old_package / "source", new_package / "source")
    shutil.copyfile(adapter, new_package / "adapter.py")
    payload = {"name": "DFPIR-5D", "package": new_package.name, "entry": "adapter.py", "weight": weight,
               "kind": "preprocessor", "preprocessor_dataset_id": "ddl-12",
               "supported_conditions": list(CONDITIONS), "condition_inputs": CONDITIONS}
    Path(report).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("old-package", "new-package", "weight", "report"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    prepare(args.old_package, args.new_package, args.weight, args.report)
