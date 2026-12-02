"""Read and validate immutable assets used by dataset manifests."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from math import isfinite
from pathlib import Path
from typing import Iterator, TypedDict

from PIL import Image


class AssetError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class FileAsset(TypedDict):
    path: str
    sha256: str


class ImageAsset(FileAsset):
    width: int
    height: int
    mode: str


class DetectionBox(TypedDict):
    class_id: int
    xyxy: list[float]


class DetectionLabel(FileAsset):
    boxes: list[DetectionBox]


class SegmentationLabel(ImageAsset):
    class_ids: list[int]


def resolve_asset(root: Path, relative: str) -> Path:
    """Resolve a canonical relative POSIX path inside the dataset root."""
    parts = relative.split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(
        char in relative for char in ("\\", ":", "\0")
    ):
        raise AssetError("unsafe_path", "Expected a relative POSIX file path")

    try:
        root = root.resolve()
        path = root.joinpath(*parts).resolve()
    except (OSError, RuntimeError) as error:
        raise AssetError("unsafe_path", f"Cannot resolve file path: {error}") from error

    if not path.is_relative_to(root):
        raise AssetError("unsafe_path", "The file path leaves the dataset root")
    if not path.is_file():
        raise AssetError("missing_file", "Expected an existing regular file")
    return path


def _read_bytes(root: Path, relative: str) -> tuple[FileAsset, bytes]:
    path = resolve_asset(root, relative)
    try:
        data = path.read_bytes()
    except FileNotFoundError as error:
        raise AssetError("missing_file", "File disappeared while reading") from error
    except OSError as error:
        raise AssetError("unreadable_file", str(error)) from error
    return {"path": relative, "sha256": sha256(data).hexdigest()}, data


@contextmanager
def _decoded_image(data: bytes, error_code: str) -> Iterator[Image.Image]:
    with BytesIO(data) as buffer:
        try:
            image = Image.open(buffer)
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
            raise AssetError(error_code, f"Cannot open image: {error}") from error
        with image:
            try:
                image.load()
            except (OSError, SyntaxError, ValueError) as error:
                raise AssetError(error_code, f"Cannot decode image: {error}") from error
            yield image


def _image_metadata(asset: FileAsset, image: Image.Image) -> ImageAsset:
    return {
        **asset,
        "width": image.width,
        "height": image.height,
        "mode": image.mode,
    }


def read_image(root: Path, relative: str) -> ImageAsset:
    asset, data = _read_bytes(root, relative)
    with _decoded_image(data, "invalid_image") as image:
        return _image_metadata(asset, image)


def yolo_to_xyxy(
    center_x: float,
    center_y: float,
    width: float,
    height: float,
    image_size: tuple[int, int],
) -> list[float]:
    """Convert normalized YOLO coordinates to half-open pixel boundaries."""
    values = (center_x, center_y, width, height)
    tolerance = 1e-6
    if not all(isfinite(value) and -tolerance <= value <= 1 + tolerance for value in values):
        raise ValueError("YOLO coordinates must be finite and normalized to [0, 1]")
    if width <= 0 or height <= 0:
        raise ValueError("YOLO box width and height must be positive")

    left = center_x - width / 2
    top = center_y - height / 2
    right = center_x + width / 2
    bottom = center_y + height / 2
    if min(left, top) < -tolerance or max(right, bottom) > 1 + tolerance:
        raise ValueError("YOLO box extends outside the image")

    # Absorb only sub-pixel roundoff at image boundaries.
    left = max(left, 0.0)
    top = max(top, 0.0)
    right = min(right, 1.0)
    bottom = min(bottom, 1.0)
    if right <= left or bottom <= top:
        raise ValueError("YOLO box has no area inside the image")
    pixel_width, pixel_height = image_size
    return [left * pixel_width, top * pixel_height, right * pixel_width, bottom * pixel_height]


def read_detection_label(
    root: Path,
    relative: str,
    *,
    image_size: tuple[int, int],
    num_classes: int,
) -> DetectionLabel:
    asset, data = _read_bytes(root, relative)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise AssetError("invalid_label", "Expected a UTF-8 YOLO label file") from error

    boxes: list[DetectionBox] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            label, cx, cy, width, height = line.split()
            class_id = int(label)
            if not 0 <= class_id < num_classes:
                raise ValueError(f"Class ID {class_id} is outside [0, {num_classes})")
            xyxy = yolo_to_xyxy(float(cx), float(cy), float(width), float(height), image_size)
        except ValueError as error:
            raise AssetError("invalid_label", f"Line {line_number}: {error}") from error
        boxes.append({"class_id": class_id, "xyxy": xyxy})
    return {**asset, "boxes": boxes}


def read_segmentation_label(
    root: Path,
    relative: str,
    *,
    image_size: tuple[int, int],
    num_classes: int,
    ignore_ids: Sequence[int] = (),
) -> SegmentationLabel:
    asset, data = _read_bytes(root, relative)
    with _decoded_image(data, "invalid_label") as image:
        if image.format != "PNG" or image.mode not in {"L", "P"}:
            raise AssetError("invalid_label", "Expected a grayscale or indexed PNG mask")
        if image.size != image_size:
            raise AssetError("size_mismatch", f"Mask size {image.size} differs from image size {image_size}")

        # For a mode P image getcolors returns palette indices, preserving class IDs.
        class_ids = sorted(index for _, index in image.getcolors(maxcolors=256))
        invalid_ids = set(class_ids).difference(range(num_classes), ignore_ids)
        if invalid_ids:
            raise AssetError("invalid_label", f"Unexpected mask class IDs: {sorted(invalid_ids)}")
        return {**_image_metadata(asset, image), "class_ids": class_ids}
