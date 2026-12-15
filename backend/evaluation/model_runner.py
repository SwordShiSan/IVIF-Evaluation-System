"""Run local, registered model packages in separate restricted containers."""

from collections.abc import Mapping
import csv
import hashlib
from importlib.metadata import PackageNotFoundError, version
from hashlib import sha256
from io import StringIO
import json
from functools import lru_cache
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
from .gpu_inventory import cuda_device_inventory as _probe_cuda_devices
from .hashing import file_digest


MODEL_INPUTS = frozenset({"infrared", "visible"})
AUXILIARY_INPUTS = frozenset({"inf_sam", "vis_sam", "segmif_mask"})
DOWNSTREAM_ARTIFACTS = {"detection": "detections", "segmentation": "segmentation_mask"}
MODEL_ARTIFACTS = {"fused_image": ("fused", ".png"), "detections": ("detections", ".json"),
                   "segmentation_mask": ("segmentation", ".png"),
                   "enhanced_visible": ("preprocessed", ".png"),
                   "enhanced_infrared": ("preprocessed", ".png")}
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
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        resolve_runtime_image(image)
        if device == "cpu":
            return
        try:
            timeout = max(1, int(os.getenv("IVIF_CUDA_PROBE_TIMEOUT_SECONDS", "45")))
        except ValueError as error:
            raise RunnerError("IVIF_CUDA_PROBE_TIMEOUT_SECONDS must be an integer") from error
        check = (
            "import sys, torch; device = sys.argv[1]; "
            "assert torch.cuda.is_available(), 'CUDA is unavailable'; "
            "torch.empty(1, device=device).cpu()"
        )
        try:
            result = subprocess.run([sys.executable, "-B", "-c", check, device],
                                    capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as error:
            raise RunnerError(f"CUDA device {device} probe timed out after {timeout} seconds") from error
        except OSError as error:
            raise RunnerError(f"CUDA device {device} probe could not start: {error}") from error
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()[-500:]
            raise RunnerError(f"CUDA device {device} is unavailable: {detail or 'device probe failed'}")
        return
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


def cuda_device_inventory(image: str) -> dict[str, list[dict[str, str]]]:
    """Probe CUDA devices independently so one broken card does not hide its peers."""
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        if "IVIF_GPU_UUID_MAP" in os.environ:
            mapped = []
            for item in os.getenv("IVIF_GPU_UUID_MAP", "").split(";"):
                index, separator, value = item.partition("=")
                if not separator or not index.isdigit():
                    continue
                value = value.strip()
                candidate = value[4:] if value[:4].casefold() == "gpu-" else value
                if re.fullmatch(r"[0-9a-fA-F-]{32,36}", candidate):
                    mapped.append({"device": f"cuda:{int(index)}", "name": "",
                                   "gpu_uuid": "GPU-" + candidate.lower()})
            mapped.sort(key=lambda row: int(row["device"].partition(":")[2]))
            return {"healthy": mapped, "failed": []}
        try:
            return _probe_cuda_devices()
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise RunnerError(f"Could not inspect CUDA devices: {error}") from error
    code = (
        "import json, torch; healthy=[]; failed=[]; "
        "def_uuid=lambda value: ('GPU-'+(value.decode('ascii',errors='ignore') if isinstance(value,bytes) else str(value)).removeprefix('GPU-')) if value is not None else None; "
        "count=torch.cuda.device_count() if torch.cuda.is_available() else 0; "
        "\nfor i in range(count):\n"
        " uuid=None; name=''\n"
        " try:\n  props=torch.cuda.get_device_properties(i); name=props.name; uuid=def_uuid(getattr(props,'uuid',None)); "
        "  torch.empty(1, device=f'cuda:{i}').cpu(); "
        "  healthy.append({'device': f'cuda:{i}', 'name': name, 'gpu_uuid': uuid})\n"
        " except Exception as error:\n  failed.append({'device': f'cuda:{i}', 'name': name, 'gpu_uuid': uuid, 'error': str(error)[-500:]})\n"
        "print(json.dumps({'healthy': healthy, 'failed': failed}))"
    )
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
    except (OSError, subprocess.SubprocessError) as error:
        raise RunnerError(f"Could not inspect CUDA devices: {error}") from error
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-1200:]
        raise RunnerError(f"CUDA runtime is unavailable: {detail or 'device query failed'}")
    try:
        result = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        raise RunnerError("CUDA runtime returned an invalid device list") from error
    if (not isinstance(result, dict) or not isinstance(result.get("healthy"), list)
            or not isinstance(result.get("failed"), list) or any(
        not isinstance(item, dict) or not isinstance(item.get("device"), str)
        or not isinstance(item.get("name"), str)
        or (item.get("gpu_uuid") is not None and not isinstance(item.get("gpu_uuid"), str))
        for item in result["healthy"]
    ) or any(not isinstance(item, dict) or not isinstance(item.get("device"), str)
             or not isinstance(item.get("name"), str)
             or (item.get("gpu_uuid") is not None and not isinstance(item.get("gpu_uuid"), str))
             or not isinstance(item.get("error"), str) for item in result["failed"])):
        raise RunnerError("CUDA runtime returned an invalid device list")
    return result


def available_cuda_devices(image: str) -> list[dict[str, str]]:
    """Return healthy CUDA devices visible to the same runtime used by evaluation."""
    return cuda_device_inventory(image)["healthy"]


@lru_cache(maxsize=1)
def ai_sandbox_available() -> bool:
    """Check the configured generated-code isolation mode, including user namespaces."""
    mode = os.getenv("IVIF_RUNNER_MODE", "docker")
    if mode != "trusted-local":
        try:
            subprocess.run(["docker", "info"], capture_output=True, timeout=5, check=True)
            return True
        except (OSError, subprocess.SubprocessError):
            return False
    if os.getenv("IVIF_AI_SANDBOX") != "bwrap":
        return False
    try:
        command = _bubblewrap_base() + [sys.executable, "-B", "-c", "pass"]
        subprocess.run(command, env={"PATH": "/usr/bin"}, capture_output=True, timeout=10, check=True)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _bubblewrap_base():
    # Older distributions lack --clearenv and may reject remounting the new root.
    # The caller supplies an empty environment. The root is a private tmpfs and
    # host paths are bound read-only unless explicitly supplied as output mounts.
    command = [os.getenv("IVIF_BWRAP_PATH", "bwrap"), "--unshare-all", "--unshare-user",
               "--die-with-parent", "--new-session", "--cap-drop", "ALL",
               "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin",
               "--setenv", "PYTHONNOUSERSITE", "1", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
               "--setenv", "OMP_NUM_THREADS", "4", "--setenv", "MKL_NUM_THREADS", "4",
               "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run",
               "--dir", "/ivif", "--ro-bind", "/usr", "/usr"]
    for path in ("/lib", "/lib64", "/etc/ld.so.cache"):
        if Path(path).exists():
            command.extend(["--ro-bind", path, path])
    prefix = Path(sys.prefix).resolve()
    if not prefix.is_relative_to(Path("/usr")):
        command.extend(["--ro-bind", str(prefix), str(prefix)])
    configured = os.getenv("IVIF_AI_RUNTIME_PATHS", "").split(os.pathsep)
    paths = [Path(p).resolve(strict=True) for p in configured if p]
    if paths:
        if any(not p.is_dir() for p in paths):
            raise ValueError("AI runtime paths must be directories")
        for path in paths:
            command.extend(["--ro-bind", str(path), str(path)])
        command.extend(["--setenv", "PYTHONPATH", os.pathsep.join(map(str, paths))])
    return command


def _bind(source: Path, target: str, *, writable: bool = False) -> str:
    # Docker parses --mount as a CSV record, including paths containing commas.
    parts = ["type=bind", f"source={source.resolve(strict=True)}", f"target={target}"]
    if not writable:
        parts.append("readonly")
    fields = StringIO(newline="")
    csv.writer(fields, lineterminator="").writerow(parts)
    return fields.getvalue()


def _bubblewrap_run(device, arguments, mounts, timeout):
    if sys.platform != "linux":
        raise RunnerError("Bubblewrap requires Linux")
    command = _bubblewrap_base()
    if device != "cpu":
        for path in sorted(Path("/dev").glob("nvidia*")):
            command.extend(["--dev-bind", str(path), str(path)])
    for mount in mounts:
        parts = next(csv.reader([mount]))
        values = dict(part.split("=", 1) for part in parts if "=" in part)
        command.extend(["--ro-bind" if "readonly" in parts else "--bind",
                        values["source"], values["target"]])
    command.extend(["--chdir", "/ivif/model", sys.executable, *arguments])
    try:
        with TemporaryFile() as errors:
            process = subprocess.run(command, env={"PATH": "/usr/bin"}, stdout=subprocess.DEVNULL, stderr=errors,
                                     timeout=timeout, check=False)
            if process.returncode:
                errors.seek(max(0, errors.tell() - 2400))
                raise RunnerError(errors.read().decode("utf-8", errors="replace").strip()
                                  or "Bubblewrap model process failed")
    except subprocess.TimeoutExpired as error:
        raise RunnerError(f"Bubblewrap model process timed out after {timeout} seconds") from error
    except OSError as error:
        raise RunnerError(f"Bubblewrap could not start: {error.strerror}") from error


def _generated_package(package):
    return package.parent.name.casefold() == "ai-generated"


def _docker_run(image, device, arguments, mounts, timeout, *, generated=False):
    _check_device(device)
    if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local":
        if generated:
            if os.getenv("IVIF_AI_SANDBOX") != "bwrap":
                raise RunnerError("AI generated packages require an isolated runner")
            _bubblewrap_run(device, arguments, mounts, timeout)
            return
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
        environment.pop("IVIF_DEEPSEEK_KEY_FILE", None)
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


def _context_validation_error(item):
    required = {"id", "dataset_id", "classes", "inputs", "artifacts"}
    if not isinstance(item, dict):
        return "each context must be an object"
    if set(item) != required:
        missing = sorted(required - set(item))
        extra = sorted(set(item) - required)
        return f"context fields must be exactly {sorted(required)}; missing={missing}, extra={extra}"
    for key in ("id", "dataset_id"):
        value = item[key]
        if not isinstance(value, str) or re.fullmatch(r"[a-z0-9-]{1,60}", value) is None:
            return f"{key} must be a canonical lowercase ID (1-60 letters, digits, or hyphens; no path separators)"
    if not _names(item["inputs"], MODEL_INPUTS | AUXILIARY_INPUTS | {"fused_image"}):
        return "inputs must be a non-empty list of unique supported input names"
    if not _names(item["artifacts"], MODEL_ARTIFACTS):
        return "artifacts must be a non-empty list of unique supported artifact names"
    input_set, artifact_set = set(item["inputs"]), set(item["artifacts"])
    source_pair = MODEL_INPUTS <= input_set and "fused_image" not in input_set
    fused_only = item["inputs"] == ["fused_image"]
    preprocessor = (len(input_set) == 1 and input_set <= MODEL_INPUTS
                    and artifact_set == {"enhanced_" + next(iter(input_set))})
    if not (source_pair or fused_only or preprocessor):
        return "inputs must be an infrared-visible pair, exactly ['fused_image'], or one modality with its enhanced output"
    if (artifact_set & {"enhanced_visible", "enhanced_infrared"}) and not preprocessor:
        return "enhanced image outputs require their matching single-modality input"
    classes = item["classes"]
    if not isinstance(classes, list) or any(not isinstance(name, str) or not name for name in classes):
        return "classes must be a list of non-empty class names"
    if len(set(classes)) != len(classes):
        return "classes must not contain duplicates"
    if not classes and artifact_set not in ({"fused_image"}, {"enhanced_visible"}, {"enhanced_infrared"}):
        return "task contexts that emit detections or segmentation masks require a class protocol"
    return None


def _valid_context(item):
    return _context_validation_error(item) is None


def validate_description(description):
    if set(description) == {"inputs", "artifacts"}:
        if (_names(description["inputs"], MODEL_INPUTS)
                and _names(description["artifacts"], MODEL_ARTIFACTS)):
            inputs, artifacts = set(description["inputs"]), set(description["artifacts"])
            source_pair = inputs == MODEL_INPUTS and "fused_image" in artifacts
            preprocessor = (len(inputs) == 1 and inputs <= MODEL_INPUTS
                            and artifacts == {"enhanced_" + next(iter(inputs))})
            if source_pair or preprocessor:
                return
    if set(description) == {"contexts"}:
        contexts = description["contexts"]
        if (isinstance(contexts, list) and contexts and all(_valid_context(item) for item in contexts)
                and len({item["id"] for item in contexts}) == len(contexts)):
            return
    # Generated packages are repaired from the smoke-test error. Include a bounded,
    # value-safe schema summary so the model can fix the actual contract mismatch
    # instead of receiving the same opaque validation error on every attempt.
    summary = {"type": type(description).__name__}
    if isinstance(description, dict):
        summary["keys"] = sorted(str(key) for key in description.keys())[:32]
        contexts = description.get("contexts")
        if isinstance(contexts, list):
            summary["contexts"] = []
            context_errors = []
            for item in contexts[:16]:
                if not isinstance(item, dict):
                    summary["contexts"].append({"type": type(item).__name__})
                    context_errors.append({"index": len(summary["contexts"]) - 1,
                                           "reason": "each context must be an object"})
                    continue
                detail = {"keys": sorted(str(key) for key in item.keys())[:32]}
                for key in ("id", "dataset_id", "inputs", "artifacts", "classes"):
                    value = item.get(key)
                    if key == "classes" and isinstance(value, list):
                        detail["classes_count"] = len(value)
                    elif isinstance(value, (str, int, float, bool)) or value is None:
                        detail[key] = value
                    elif isinstance(value, list):
                        detail[key] = [entry for entry in value[:24]
                                       if isinstance(entry, (str, int, float, bool)) or entry is None]
                    else:
                        detail[key] = type(value).__name__
                summary["contexts"].append(detail)
                reason = _context_validation_error(item)
                if reason:
                    context_errors.append({"index": len(summary["contexts"]) - 1, "reason": reason})
            if context_errors:
                summary["context_errors"] = context_errors
            elif contexts and len({item["id"] for item in contexts if isinstance(item, dict)
                                   and isinstance(item.get("id"), str)}) != len(contexts):
                summary["context_errors"] = [{"reason": "context id values must be unique"}]
    raise RunnerError(
        "describe() must declare supported inputs and artifacts, or unique dataset task contexts. "
        "Returned schema summary: " + json.dumps(summary, ensure_ascii=False, default=str)[:4000]
    )


def describe_model(package: Path, entry: str, image: str, device: str = "cpu", *, weight=None) -> dict:
    with TemporaryDirectory(prefix="ivif-describe-") as folder:
        scratch = Path(folder)
        mounts = _entry_mounts(package, entry, scratch)
        if weight is not None:
            mounts.append(_bind(weight, _weight_path(weight)))
        _docker_run(image, device, ["-B", "/ivif/bootstrap.py", "describe", entry],
                    mounts, DESCRIBE_TIMEOUT, **({"generated": True} if _generated_package(package) else {}))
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
        if os.getenv("IVIF_RUNNER_MODE", "docker") == "trusted-local" and not _generated_package(package):
            command_request.update(data_root=str(data_root.resolve()), output_dir=str(scratch_output.resolve()),
                                   weight_path=str(weight.resolve()) if weight is not None else None)
        invocation.write_text(json.dumps(command_request, ensure_ascii=False, allow_nan=False),
                              encoding="utf-8")
        mounts = _entry_mounts(package, entry, scratch_output)
        mounts.extend([_bind(data_root, "/ivif/input"), _bind(invocation, "/ivif/request.json")])
        if weight is not None:
            mounts.append(_bind(weight, _weight_path(weight)))
        _docker_run(image, request["device"], ["-B", "/ivif/bootstrap.py", "infer", entry],
                    mounts, INFERENCE_TIMEOUT, **({"generated": True} if _generated_package(package) else {}))
        return _accept_results(scratch_output, output, samples, artifacts)
