"""Translate directory and index layouts into planned sample inputs."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from .dataset_assets import AssetError, resolve_asset


IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"})


@dataclass(frozen=True)
class SampleFiles:
    scope: str
    condition: str | None
    sample_id: str
    original_name: str
    infrared: str | None
    visible: str | None
    training_overlap: bool
    ambiguous: bool


def read_index(root, filename, scope, issue, metrics):
    entries = defaultdict(list)
    try:
        contents = resolve_asset(root, filename).read_text(encoding="utf-8-sig")
    except (AssetError, OSError, UnicodeError) as error:
        issue(scope, None, None, filename, getattr(error, "code", "invalid_index"),
              "Cannot read the split index as UTF-8.", metrics)
        return entries

    for line_number, line in enumerate(contents.splitlines(), 1):
        name = line.strip()
        if not name:
            continue
        posix_name = PurePosixPath(name)
        windows_name = PureWindowsPath(name)
        if (name != posix_name.name or name != windows_name.name or windows_name.drive
                or ":" in name or posix_name.suffix.lower() not in IMAGE_SUFFIXES):
            issue(scope, None, None, filename, "invalid_index_entry",
                  f"Line {line_number} must name one image file.", metrics)
            continue
        entries[posix_name.stem.casefold()].append(name)
    return entries


def dataset_directory(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise AssetError("unsafe_path", "Directory points outside the dataset root.")
    if not path.is_dir():
        raise AssetError("missing_directory", "Dataset directory is missing.")
    return path


def index_directory(root, relative, suffixes, scope, condition, issue, metrics):
    entries = defaultdict(list)
    try:
        directory = dataset_directory(root, relative)
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if path.suffix.lower() in suffixes and not path.is_dir():
                entries[path.stem.casefold()].append(f"{relative}/{path.name}")
    except (AssetError, OSError, RuntimeError) as error:
        issue(scope, condition, None, relative, getattr(error, "code", "unreadable_directory"),
              "Cannot list the dataset directory.", metrics)
    return entries


def plan_pairs(root, scope, condition, infrared_dir, visible_dir, issue, metrics,
               index=None, training_keys=frozenset()):
    infrared = index_directory(root, infrared_dir, IMAGE_SUFFIXES, scope, condition, issue, metrics)
    visible = index_directory(root, visible_dir, IMAGE_SUFFIXES, scope, condition, issue, metrics)
    keys = index.keys() if index is not None else infrared.keys() | visible.keys()
    for key in sorted(keys):
        declared = index[key] if index is not None else []
        ir_paths = infrared.get(key, [])
        vis_paths = visible.get(key, [])
        name = PurePosixPath((declared or vis_paths or ir_paths)[0]).name
        sample_id = PurePosixPath(name).stem
        ambiguous = False
        for asset, paths in (("val.txt", declared), (infrared_dir, ir_paths), (visible_dir, vis_paths)):
            if len(paths) > 1:
                issue(scope, condition, sample_id, asset, "duplicate_key",
                      f"Multiple entries share this sample key: {', '.join(paths)}.", metrics)
                ambiguous = True
        for directory, paths in ((infrared_dir, ir_paths), (visible_dir, vis_paths)):
            if len(paths) == 1 and PurePosixPath(paths[0]).stem != sample_id:
                issue(scope, condition, sample_id, paths[0], "case_mismatch",
                      "The image stem does not match the sample ID case exactly.", metrics)
                ambiguous = True
            if not paths:
                issue(scope, condition, sample_id, f"{directory}/{name}", "missing_file",
                      "The sample has no image in this modality.", metrics)
        if key in training_keys:
            issue(scope, condition, sample_id, "train.txt", "split_overlap",
                  "The evaluation sample is also listed in the training split.", metrics)
        yield SampleFiles(
            scope, condition, sample_id, name,
            ir_paths[0] if len(ir_paths) == 1 else None,
            vis_paths[0] if len(vis_paths) == 1 else None,
            key in training_keys, ambiguous,
        )


def indexed_samples(root, issue, metrics, training_keys):
    index = read_index(root, "val.txt", "val", issue, metrics)
    yield from plan_pairs(root, "val", None, "inf", "vis", issue, metrics,
                          index, training_keys)


def test_samples(root, issue, metrics, training_keys):
    yield from plan_pairs(root, "test", None, "test/inf", "test/vis", issue, metrics,
                          training_keys=training_keys)


def condition_samples(root, issue, metrics, _training_keys):
    try:
        conditions = sorted(path.name for path in root.iterdir() if path.is_dir())
    except OSError:
        issue("test", None, None, ".", "unreadable_directory",
              "Cannot list degradation conditions.", metrics)
        return
    if not conditions:
        issue("test", None, None, ".", "missing_conditions",
              "No degradation condition directories were found.", metrics)
    groups = defaultdict(list)
    for condition in conditions:
        groups[condition.casefold()].append(condition)
    for names in groups.values():
        if len(names) > 1:
            issue("test", None, None, ".", "duplicate_condition",
                  f"Condition names collide: {', '.join(names)}.", metrics)
            continue
        condition = names[0]
        yield from plan_pairs(root, "test", condition, f"{condition}/test/Infrared",
                              f"{condition}/test/Visible", issue, metrics)


LAYOUTS = {
    "val": ("val", indexed_samples),
    "test": ("test", test_samples),
    "conditions": ("test", condition_samples),
}
