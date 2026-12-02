"""Prepare the supplied MTFusion code and CLIP weights as a local model package."""

from argparse import ArgumentParser
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


TEMPLATE = Path(__file__).resolve().parents[1] / "examples/model_packages/mtfusion"
PORTABLE_SOURCES = (
    "models/__init__.py", "models/model.py", "models/encoder_agg.py", "models/modules.py",
    "models/position_encoding.py", "models/Detect_head.py", "models/Seg_head.py",
    "models/Count_head.py", "models/Fusion_head.py", "models/FreqFusion.py",
    "engine/__init__.py", "engine/logger.py", "utils/__init__.py", "utils/pyt_utils.py",
    "utils/box_ops.py", "utils/det_postprocess.py", "utils/transforms.py",
    "data/text/agnostic_text.txt", "data/text/related_detect_text.txt",
    "data/text/realted_segmentation_text.txt",
)


def replace_once(text, original, replacement):
    if text.count(original) != 1:
        raise ValueError(f"MTFusion source differs from the expected code: {original}")
    return text.replace(original, replacement, 1)


def _patch(package, path, replacements):
    source = package / path
    text = source.read_text(encoding="utf-8")
    for original, portable in replacements:
        text = replace_once(text, original, portable)
    source.write_text(text, encoding="utf-8")


def stage(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("The destination must be a new directory outside the original MTFusion tree.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ivif-stage-", dir=destination.parent) as folder:
        package = Path(folder) / "package"
        for relative in PORTABLE_SOURCES:
            target = package / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / relative, target)
        shutil.copyfile(TEMPLATE / "adapter.py", package / "adapter.py")
        (package / "assets").mkdir()
        shutil.copyfile(source / "ViT-B-32.pt", package / "assets/ViT-B-32.pt")
        _patch(package, "models/encoder_agg.py", (
            ("import math\n", "import math\nimport os\nfrom pathlib import Path\n"),
            ('clip.load("ViT-B/32", device="cuda:0")',
             'clip.load(str(Path(__file__).resolve().parents[1] / "assets" / "ViT-B-32.pt"), '
             'device=os.environ["IVIF_MTFUSION_DEVICE"])'),
        ))
        _patch(package, "models/position_encoding.py", (
            ("torch.ones((b, h, w), dtype=torch.bool).cuda(non_blocking=True)",
             "torch.ones((b, h, w), dtype=torch.bool, device=x.device)"),
        ))
        # The supplied source has its no-SAM ablation active. The original SAM
        # constructor and forward call are beside it in the same source.
        _patch(package, "models/modules.py", (
            ("#self.semantic_inject_block = SemanticMapInjectBlock(feature_channel=v_dim, "
             "semantic_channel=1,num_heads=num_heads)\n\n"
             "        # without sam\n"
             "        self.proj_out_vi=nn.Conv2d(v_dim, v_dim, kernel_size=3,padding=1)\n"
             "        self.proj_out_ir=nn.Conv2d(v_dim, v_dim, kernel_size=3,padding=1)",
             "self.semantic_inject_block = SemanticMapInjectBlock(feature_channel=v_dim, "
             "semantic_channel=1,num_heads=num_heads)"),
            ("#vi, ir = self.semantic_inject_block(vi, ir, vi_semantic, ir_semantic)\n"
             "        # without sam\n"
             "        vi = self.proj_out_vi(vi)\n"
             "        ir = self.proj_out_ir(ir)",
             "vi, ir = self.semantic_inject_block(vi, ir, vi_semantic, ir_semantic)"),
        ))
        _patch(package, "utils/det_postprocess.py", (
            ("def __init__(self, nc=6):", 'def __init__(self, nc=6, device="cpu"):'),
            ("self.device = 'cuda:0'", "self.device = torch.device(device)"),
            ("torch.stack([img_w, img_h, img_w, img_h], dim=1).cuda(non_blocking=True)",
             "torch.stack([img_w, img_h, img_w, img_h], dim=1).to(boxes.device)"),
        ))
        package.rename(destination)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        stage(args.source, args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
