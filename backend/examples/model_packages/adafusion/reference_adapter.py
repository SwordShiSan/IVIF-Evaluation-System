"""Wrap the supplied AdaFusion3 test.py helpers for pixel comparison."""

from argparse import Namespace
from pathlib import Path


def describe():
    return {"inputs": ["infrared", "visible"], "artifacts": ["fused_image"]}


def infer(request):
    import original_test as reference

    torch = reference.torch
    device = torch.device(request["device"])
    with torch.no_grad(), torch.serialization.safe_globals([Namespace]):
        model = reference.create_model().to(device)
        parameters = torch.load(request["weight_path"], map_location="cpu",
                                weights_only=True, mmap=True)
        model.load_state_dict(parameters["model"])
        del parameters
        model.eval()
        root = Path(request["data_root"])
        output = Path(request["output_dir"])
        results = []
        for index, sample in enumerate(request["samples"]):
            with reference.Image.open(root / sample["infrared"]["path"]) as image:
                ir = reference.F.to_tensor(image.convert(mode="RGB")).unsqueeze(0).to(device)
            with reference.Image.open(root / sample["visible"]["path"]) as image:
                vis = reference.F.to_tensor(image.convert(mode="RGB")).unsqueeze(0).to(device)
            torch.manual_seed(sample["seed"])
            image, _ = model(vis, ir)
            filename = f"reference-{index}.png"
            reference.save_pic(reference.tensor2numpy(image), output, filename)
            results.append({"sample_key": sample["sample_key"], "artifacts": {"fused_image": filename}})
        return {"samples": results}
