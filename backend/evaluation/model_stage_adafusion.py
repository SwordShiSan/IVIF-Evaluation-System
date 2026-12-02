"""Prepare a local AdaFusion3 model package, leaving the research tree intact."""

from argparse import ArgumentParser
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


MODEL_FILES = ("__init__.py", "AdaFusion.py", "Encoder.py", "Decoder.py", "MoEBlock.py", "ModuleUtils.py")
ORIGINAL = "self.loss = torch.tensor(0.0).cuda()"
DEVICE_AWARE = "self.loss = inp_img_A.new_zeros(())"


def stage(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("The destination must be a new directory outside the original AdaFusion3 tree.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).resolve().parents[1] / "examples/model_packages/adafusion/adapter.py"
    with TemporaryDirectory(prefix="ivif-stage-", dir=destination.parent) as folder:
        package = Path(folder) / "package"
        model = package / "model"
        model.mkdir(parents=True)
        shutil.copyfile(template, package / "adapter.py")
        for name in MODEL_FILES:
            shutil.copyfile(source / "model" / name, model / name)
        forward = model / "AdaFusion.py"
        text = forward.read_bytes()
        if text.count(ORIGINAL.encode()) != 1:
            raise ValueError("The AdaFusion3 source does not match the expected single CUDA scalar creation.")
        forward.write_bytes(text.replace(ORIGINAL.encode(), DEVICE_AWARE.encode(), 1))
        package.rename(destination)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        stage(arguments.source, arguments.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
