"""Container-side bridge between the evaluation worker and a model package."""

from argparse import ArgumentParser, Namespace
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys

try:
    from hashlib import file_digest
except ImportError:  # Python 3.10 compatibility for direct-file container execution.
    def file_digest(fileobj, digest="sha256"):
        result = hashlib.new(digest)
        for chunk in iter(lambda: fileobj.read(1024 * 1024), b""):
            result.update(chunk)
        return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("describe", "infer"))
    parser.add_argument("entry")
    arguments = parser.parse_args()
    package = Path(os.getenv("IVIF_BOOTSTRAP_MODEL_ROOT", "/ivif/model"))
    destination = Path(os.getenv("IVIF_BOOTSTRAP_RESULT_ROOT", "/ivif/result"))
    if arguments.operation == "infer":
        request = json.loads(Path(os.getenv("IVIF_BOOTSTRAP_REQUEST", "/ivif/request.json"))
                             .read_text(encoding="utf-8"))
        expected_digest = request.get("weight_sha256")
        if request["weight_path"] is not None:
            if not expected_digest:
                raise ValueError("A mounted checkpoint requires a frozen SHA-256 digest.")
            with Path(request["weight_path"]).open("rb") as checkpoint:
                if file_digest(checkpoint, "sha256").hexdigest() != expected_digest:
                    raise ValueError("The mounted checkpoint no longer matches the registered digest.")

    entry = (package / arguments.entry).resolve(strict=True)
    if not entry.is_relative_to(package):
        raise ValueError("The model entry lies outside the package.")
    sys.path.insert(0, str(package))
    source = package / "source"
    manifest = package / "manifest.json"
    generated = manifest.is_file() and source.is_dir() and package.parent.name == "ivif"
    checkpoint_extension = Path(json.loads(manifest.read_text(encoding="utf-8")).get("weight") or "").suffix.lower() \
        if generated else ""
    if generated:
        sys.path.insert(0, str(source))
    spec = spec_from_file_location("_ivif_model_entry", entry)
    if spec is None or spec.loader is None:
        raise ValueError("The model entry must be a Python file.")
    entry_module = module_from_spec(spec)
    sys.modules[spec.name] = entry_module
    spec.loader.exec_module(entry_module)
    if arguments.operation == "describe":
        response = entry_module.describe()
    elif checkpoint_extension in {".pt", ".pth", ".ckpt"}:
        import torch
        with torch.serialization.safe_globals([Namespace]):
            response = entry_module.infer(request)
    else:
        response = entry_module.infer(request)
    (destination / "response.json").write_text(
        json.dumps(response, ensure_ascii=False, allow_nan=False), encoding="utf-8",
    )


if __name__ == "__main__":
    main()
