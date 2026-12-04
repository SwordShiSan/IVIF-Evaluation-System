"""Run local, registered model packages in separate restricted containers."""

from collections.abc import Mapping
import csv
import hashlib
from importlib.metadata import PackageNotFoundError, version
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from uuid import uuid4

from PIL import Image

from .dataset_assets import AssetError, resolve_asset
from .hashing import file_digest


MODEL_INPUTS = frozenset({"infrared", "visible"})
AUXILIARY_INPUTS = frozenset({"inf_sam", "vis_sam"})
DOWNSTREAM_ARTIFACTS = {"detection": "detections", "segmentation": "segmentation_mask"}
MODEL_ARTIFACTS = {"fused_image": ("fused", ".png"), "detections": ("detections", ".json"),
                   "segmentation_mask": ("segmentation", ".png")}
BOOTSTRAP = Path(__file__).with_name("model_bootstrap.py")
DESCRIBE_TIMEOUT = max(1, int(os.getenv("IVIF_DESCRIBE_TIMEOUT_SECONDS", "120")))


def configured_timeout(name: str, default: int) -> int:
    """Read a positive timeout in seconds, keeping long jobs deployable by environment."""
    value = os.getenv(name, str(default))
    try:
        seconds = int(value)
    except (TypeError, ValueError) as error:
        raise RuntimeError(f"{name} must be an integer number of seconds") from error
    return max(1, seconds)


INFERENCE_TIMEOUT = configured_timeout("IVIF_MODEL_INFERENCE_TIMEOUT_SECONDS", 1800)


class RunnerError(RuntimeError):
    """The configured model or runtime could not satisfy an invocation."""


def sample_seed(global_seed: int, sample_key: str) -> int:
    digest = sha256(f"{global_seed}\n{sample_key}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)


def resolve_runtime_image(image: str) -> str:
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        packages = ("torch", "torchvision", "pyiqa", "numpy", "Pillow", "ultralytics", "mmcv")
        versions = {}
        for package in packages:
            try:
                versions[package] = version(package)
            except PackageNotFoundError:
                continue
        fingerprint = json.dumps({"python": os.sys.version.split()[0], "packages": versions}, sort_keys=True)
        return "sha256:" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True, encoding="utf-8", errors="replace", timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        detail = (getattr(error, "stderr", "") or str(error)).strip()
        raise RunnerError(f"Docker cannot resolve the configured runtime image: {detail[-2000:]}") from error
    image_id = result.stdout.strip()
    if re.fullmatch(r"sha256:[0-9a-f]{64}", image_id) is None:
        raise RunnerError("Docker returned an invalid runtime image ID.")
    return image_id


def _check_device(device):
    if not isinstance(device, str) or re.fullmatch(r"cpu|cuda:(0|[1-9][0-9]*)", device) is None:
        raise RunnerError("Device must be cpu or cuda:N.")


def probe_device(image: str, device: str) -> None:
    _check_device(device)
    if device == "cpu":
        resolve_runtime_image(image)
        return
    # Expose all devices so the explicitly requested CUDA index keeps its meaning.
    check = (
        "import sys, torch; device = sys.argv[1]; "
        "assert torch.cuda.is_available(), 'CUDA is unavailable in this runtime'; "
        "torch.zeros(1, device=device).cpu()"
    )
    _docker_run(image, device, ["-B", "-c", check, device], [], DESCRIBE_TIMEOUT)


def available_cuda_devices(image: str) -> list[dict[str, str]]:
    """Return CUDA devices visible to the same runtime used by evaluation."""
    code = (
        "import json, torch; "
        "print(json.dumps([{'device': f'cuda:{i}', 'name': torch.cuda.get_device_name(i)} "
        "for i in range(torch.cuda.device_count())] if torch.cuda.is_available() else []))"
    )
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        try:
            completed = subprocess.run(
                [sys.executable, "-B", "-c", code], capture_output=True, text=True,
                timeout=DESCRIBE_TIMEOUT, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RunnerError(f"Could not inspect CUDA devices: {error}") from error
    else:
        command = [
            "docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=128",
            "--log-driver=none", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--gpus=all", "--entrypoint=python", image, "-B", "-c", code,
        ]
        try:
            completed = subprocess.run(
                command, capture_output=True, text=True, timeout=DESCRIBE_TIMEOUT, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RunnerError(f"Could not inspect CUDA devices: {error}") from error
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-1200:]
        raise RunnerError(f"CUDA runtime is unavailable: {detail or 'device query failed'}")
    try:
        devices = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        raise RunnerError("CUDA runtime returned an invalid device list") from error
    if not isinstance(devices, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("device"), str)
        or not isinstance(item.get("name"), str) for item in devices
    ):
        raise RunnerError("CUDA runtime returned an invalid device list")
    return devices


def _bind(source: Path, target: str, *, writable: bool = False) -> str:
    # Docker parses --mount as a CSV record, including paths containing commas.
    parts = ["type=bind", f"source={source.resolve(strict=True)}", f"target={target}"]
    if not writable:
        parts.append("readonly")
    fields = StringIO(newline="")
    csv.writer(fields, lineterminator="").writerow(parts)
    return fields.getvalue()


def _docker_run(image, device, arguments, mounts, timeout):
    _check_device(device)
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        # Explicit owner-operated mode for hosts without Docker. It runs only trusted
        # registered packages; the default remains a network-disabled Docker sandbox.
        paths = {}
        for mount in mounts:
            row = next(csv.reader([mount]))
            values = dict(part.split("=", 1) for part in row if "=" in part)
            if values.get("type") == "bind":
                paths[values["target"]] = Path(values["source"])

        def local_path(value):
            if not isinstance(value, str) or not value.startswith("/ivif/"):
                return value
            target = max((name for name in paths if value == name or value.startswith(name + "/")),
                         key=len, default=None)
            return str(paths[target] / value[len(target):].lstrip("/")) if target else value

        command = [sys.executable]
        command.extend(local_path(argument) for argument in arguments)
        environment = os.environ.copy()
        checkpoint = next((local_path(path) for path in paths
                           if path.startswith("/ivif/checkpoint")), "/ivif/checkpoint.pt")
        environment.update({
            "IVIF_BOOTSTRAP_MODEL_ROOT": local_path("/ivif/model"),
            "IVIF_BOOTSTRAP_RESULT_ROOT": local_path("/ivif/result"),
            "IVIF_BOOTSTRAP_REQUEST": local_path("/ivif/request.json"),
            "IVIF_BOOTSTRAP_CHECKPOINT": checkpoint,
        })
        try:
            with TemporaryFile() as errors:
                result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=errors,
                                        env=environment, timeout=timeout, check=False)
                if result.returncode:
                    errors.seek(max(0, errors.tell() - 2400))
                    detail = errors.read().decode("utf-8", errors="replace").strip()
                    raise RunnerError(f"Trusted local model process exited with code {result.returncode}: "
                                      f"{detail[-2000:]}")
        except subprocess.TimeoutExpired as error:
            raise RunnerError(f"Trusted local model process timed out after {timeout} seconds.") from error
        except OSError as error:
            raise RunnerError(f"Trusted local model process could not start: {error}") from error
        return
    name = f"ivif-model-{uuid4().hex}"
    command = [
        "docker", "run", "--rm", "--pull=never", "--name", name,
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--pids-limit=128",
        "--log-driver=none", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=512m",
        "--env=PYTHONDONTWRITEBYTECODE=1", "--env=OMP_NUM_THREADS=4",
        "--env=MKL_NUM_THREADS=4", "--env=HOME=/tmp", "--env=MPLCONFIGDIR=/tmp/matplotlib",
        "--entrypoint=python",
    ]
    if device != "cpu":
        command += ["--gpus=all"]
    if os.name == "posix":
        command += ["--user", f"{os.getuid()}:{os.getgid()}"]
    if mounts:
        command += ["--workdir=/ivif/model"]
    for mount in mounts:
        command += ["--mount", mount]
    command += [image, *arguments]
    try:
        with TemporaryFile() as errors:
            result = subprocess.run(
                command, stdout=subprocess.DEVNULL, stderr=errors, timeout=timeout, check=False,
            )
            if result.returncode:
                # Limit log material returned to the API.
                errors.seek(max(0, errors.tell() - 2400))
                detail = errors.read().decode("utf-8", errors="replace").strip()
                raise RunnerError(f"Model container exited with code {result.returncode}: {detail}")
    except subprocess.TimeoutExpired as error:
        try:
            subprocess.run(
                ["docker", "rm", "--force", name], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=20, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        raise RunnerError(f"Model container timed out after {timeout} seconds.") from error
    except OSError as error:
        raise RunnerError(f"Docker could not start the model container: {error}") from error


def _entry_mounts(package, entry, scratch):
    try:
        original = resolve_asset(package, entry)
    except AssetError as error:
        raise RunnerError(f"Invalid model entry: {error}") from error
    if original.suffix != ".py":
        raise RunnerError("The model entry must be a Python file.")
    return [_bind(package, "/ivif/model"), _bind(BOOTSTRAP, "/ivif/bootstrap.py"),
            _bind(scratch, "/ivif/result", writable=True)]


def _read_response(scratch):
    try:
        path = resolve_asset(scratch, "response.json")
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("The model response exceeds 16 MiB.")
        response = json.loads(path.read_text(encoding="utf-8"))
    except (AssetError, OSError, ValueError) as error:
        raise RunnerError(f"Model response is missing or invalid: {error}") from error
    if not isinstance(response, dict):
        raise RunnerError("The model response must be a JSON object.")
    return response


def _names(value, supported):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(name, str) and name in supported for name in value)
            and len(value) == len(set(value)))


def _valid_context(item):
    if not isinstance(item, dict) or set(item) != {"id", "dataset_id", "classes", "inputs", "artifacts"}:
        return False
    classes = item["classes"]
    return (
        all(isinstance(item[key], str) and re.fullmatch(r"[a-z0-9-]{1,60}", item[key])
            for key in ("id", "dataset_id"))
        and _names(item["inputs"], MODEL_INPUTS | AUXILIARY_INPUTS | {"fused_image"})
        and (MODEL_INPUTS <= set(item["inputs"]) and "fused_image" not in item["inputs"]
             or item["inputs"] == ["fused_image"])
        and _names(item["artifacts"], MODEL_ARTIFACTS)
        and isinstance(classes, list) and all(isinstance(name, str) and name for name in classes)
        and len(set(classes)) == len(classes)
        and (bool(classes) or set(item["artifacts"]) == {"fused_image"})
    )


def validate_description(description):
    if set(description) == {"inputs", "artifacts"}:
        if _names(description["inputs"], MODEL_INPUTS) and _names(description["artifacts"], MODEL_ARTIFACTS):
            return
    if set(description) == {"contexts"}:
        contexts = description["contexts"]
        if (isinstance(contexts, list) and contexts and all(_valid_context(item) for item in contexts)
                and len({item["id"] for item in contexts}) == len(contexts)):
            return
    raise RunnerError("describe() must declare supported inputs and artifacts, or unique dataset task contexts.")


def describe_model(package: Path, entry: str, image: str, device: str = "cpu", *, weight=None) -> dict:
    with TemporaryDirectory(prefix="ivif-describe-") as folder:
        scratch = Path(folder)
        mounts = _entry_mounts(package, entry, scratch)
        if weight is not None:
            mounts.append(_bind(weight, _weight_path(weight)))
        _docker_run(image, device, ["-B", "/ivif/bootstrap.py", "describe", entry],
                    mounts, DESCRIBE_TIMEOUT)
        description = _read_response(scratch)
    validate_description(description)
    return description


def _verify_inputs(data_root, samples, names=MODEL_INPUTS):
    verified = {}
    for sample in samples:
        for modality in names:
            asset = sample[modality]
            relative, digest = asset["path"], asset["sha256"]
            if relative not in verified:
                try:
                    with resolve_asset(data_root, relative).open("rb") as stream:
                        verified[relative] = file_digest(stream, "sha256").hexdigest()
                except (AssetError, OSError) as error:
                    raise RunnerError(f"Cannot read staged model input {relative}: {error}") from error
            if verified[relative] != digest:
                raise RunnerError(f"Staged model input no longer matches its digest: {relative}")


def _accept_artifact(scratch, output, sample, kind, relative):
    directory, extension = MODEL_ARTIFACTS[kind]
    if not isinstance(relative, str) or PurePosixPath(relative).suffix.lower() != extension:
        raise ValueError(f"{kind} must reference a {extension} file.")
    source = resolve_asset(scratch, relative)
    if extension == ".png":
        with Image.open(source) as artifact:
            artifact.load()
            if artifact.format != "PNG":
                raise ValueError(f"{kind} must be PNG data.")
            dimensions = sample.get("fused_image", sample.get("visible", {}))
            if "width" in dimensions and "height" in dimensions:
                if artifact.size != (dimensions["width"], dimensions["height"]):
                    raise ValueError(f"{kind} dimensions differ from the staged source.")
            if kind == "segmentation_mask" and artifact.mode not in {"L", "P"}:
                raise ValueError("Segmentation masks must store class indices.")
    filename = sha256(sample["sample_key"].encode("utf-8")).hexdigest() + extension
    destination = output / directory / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return f"{directory}/{filename}"


def _accept_results(scratch, output, samples, artifacts):
    response = _read_response(scratch)
    if not isinstance(response.get("samples"), list) or set(response) != {"samples"}:
        raise RunnerError("infer() must return a samples array.")
    requested = {sample["sample_key"]: sample for sample in samples}
    returned = {}
    for row in response["samples"]:
        key = row.get("sample_key") if isinstance(row, Mapping) else None
        if not isinstance(key, str) or key not in requested or key in returned:
            raise RunnerError("The model returned an unknown or duplicate sample key.")
        returned[key] = row

    accepted = []
    for key, sample in requested.items():
        row = returned.get(key, {})
        paths = row.get("artifacts", {})
        result = {"sample_key": key, "artifacts": {}}
        try:
            if not set(row).issubset({"sample_key", "artifacts", "error", "metadata"}):
                raise ValueError("Model result has unrecognized fields.")
            if "error" in row:
                raise ValueError(str(row["error"])[:600])
            if not isinstance(paths, dict) or set(paths) - set(artifacts):
                raise ValueError("The model returned an unexpected artifact.")
            if "metadata" in row:
                if not isinstance(row["metadata"], dict):
                    raise ValueError("Model metadata must be an object.")
                result["metadata"] = row["metadata"]
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as error:
            result["error"] = str(error)
        else:
            for kind in artifacts:
                try:
                    if kind not in paths:
                        raise ValueError(f"The model did not return the requested artifact {kind}.")
                    result["artifacts"][kind] = _accept_artifact(scratch, output, sample, kind, paths[kind])
                except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as error:
                    result.setdefault("artifact_errors", {})[kind] = str(error)
            if result.get("artifact_errors"):
                result["error"] = "; ".join(result["artifact_errors"].values())
        accepted.append(result)
    return {"samples": accepted}


def _weight_path(weight):
    return "/ivif/checkpoint" + (".pt" if weight.suffix.lower() == ".pt" else "")


def infer_model(package: Path, entry: str, image: str, data_root: Path, weight: Path | None,
                output: Path, request: dict) -> dict:
    artifacts = request["artifacts"]
    if not _names(artifacts, MODEL_ARTIFACTS):
        raise RunnerError("Inference requires a list of supported artifacts.")
    declared = request.get("inputs", MODEL_INPUTS)
    _verify_inputs(data_root, request["samples"], declared)
    sample_fields = ("sample_key", "sample_id", "condition", "eligible_metrics", *sorted(declared))
    samples = [
        {key: sample[key] for key in sample_fields if key in sample}
        | {"seed": sample_seed(request["seed"], sample["sample_key"])}
        for sample in request["samples"]
    ]
    if len(samples) != len({sample["sample_key"] for sample in samples}):
        raise RunnerError("Inference request contains duplicate sample keys.")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="model-", dir=output) as folder:
        scratch = Path(folder)
        scratch_output = scratch / "result"
        scratch_output.mkdir()
        invocation = scratch / "request.json"
        command_request = {
            **request, "samples": samples, "data_root": "/ivif/input", "output_dir": "/ivif/result",
            "weight_path": _weight_path(weight) if weight is not None else None,
        }
        if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
            command_request.update(data_root=str(data_root.resolve()), output_dir=str(scratch_output.resolve()),
                                   weight_path=str(weight.resolve()) if weight is not None else None)
        invocation.write_text(json.dumps(command_request, ensure_ascii=False, allow_nan=False),
                              encoding="utf-8")
        mounts = _entry_mounts(package, entry, scratch_output)
        mounts.extend([_bind(data_root, "/ivif/input"), _bind(invocation, "/ivif/request.json")])
        if weight is not None:
            mounts.append(_bind(weight, _weight_path(weight)))
        _docker_run(image, request["device"], ["-B", "/ivif/bootstrap.py", "infer", entry],
                    mounts, INFERENCE_TIMEOUT)
        return _accept_results(scratch_output, output, samples, artifacts)
