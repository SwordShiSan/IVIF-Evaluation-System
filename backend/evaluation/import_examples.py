"""Retrieve small, source-verified few-shot adapters for the import ReAct agent."""

from pathlib import Path


EXAMPLES = (
    {
        "id": "paired-gray-state-dict",
        "name": "ReCoNet paired grayscale reference",
        "tags": {"paired-grayscale", "pytorch-checkpoint", "test-entry"},
        "source_facts": [
            "archive/fuse.py: Fuse.__init__ constructs Fuser(loop_num=3, feather_num=64), loads the checkpoint, then moves the full module to the selected device and calls eval().",
            "archive/fuse.py: Fuse._imread reads grayscale, divides by 255, and returns a float tensor with a batch dimension added by __call__.",
            "archive/model.py: Fuser.forward accepts (infrared, visible) as two tensors and returns the final recurrent fusion tensor.",
            "archive/fuse.py: Fuse._imsave squeezes the result, converts it to a CPU image, multiplies by 255, and calls cv2.imwrite.",
        ],
        "adapter_file": "examples/model_packages/reconet/adapter.py",
    },
    {
        "id": "mmif-emma-gray-rgb-ycbcr-tiling",
        "name": "MMIF-EMMA grayscale/RGB YCbCr reference",
        "tags": {"paired-grayscale", "paired-rgb", "pytorch-checkpoint", "test-entry",
                 "ycbcr-restoration", "dimension-tiling"},
        "source_facts": [
            "test.py loads Ufuser and directly loads the selected checkpoint as a strict state_dict; the author entry's default is model/EMMA.pth.",
            "The author image reader decodes infrared with OpenCV BGR-to-gray and visible with BGR-to-RGB; both are converted to float and divided by 255.",
            "The model receives one-channel infrared and the visible Y channel in (infrared, visible-Y) order; passing three-channel visible RGB to the model is invalid.",
            "RGB2YCbCr preserves visible Cb/Cr; the fused luminance is min-max normalized per image, converted back to RGB with the author's YCbCr2RGB matrix, multiplied by 255, cast to uint8, and saved as PNG.",
            "The test script uses direct inference when both dimensions are divisible by 32; otherwise it fuses overlapping corner crops and stitches them before color restoration.",
            "The source sets CUDA_VISIBLE_DEVICES to GPU 0. An evaluation adapter must honor request['device'] and remove that process-wide pinning.",
            "The checked-in README does not identify the M3FD checkpoint's exact training split; keep weight training provenance unknown until the owner confirms it.",
        ],
        "adapter_file": "examples/model_packages/emma/adapter.py",
    },
    {
        "id": "paired-rgb-nested-checkpoint",
        "name": "AdaFusion paired RGB reference",
        "tags": {"paired-rgb", "pytorch-checkpoint", "test-entry", "nested-checkpoint",
                 "nested-stochastic-routing"},
        "source_facts": [
            "The reference adapter loads the checkpoint from request['weight_path'] with map_location='cpu', then reads the model state from checkpoint['model'] and loads it strictly.",
            "Visible and infrared are decoded as RGB tensors; the source test calls the model in visible-then-infrared order.",
            "A transitive forward-path inspection is required: model/AdaFusion.py calls DualMoEEncoder and MoECrossFusionDecoder; their nested MoE routing reaches model/MoEBlock.py RoutingFunction.forward.",
            "model/MoEBlock.py RoutingFunction.forward samples torch.randn_like(logits) without a training-only guard, so it also runs after model.eval(). A top-level Encoder/Decoder-only scan incorrectly misses this stochastic inference behavior.",
            "The adapter applies request['seed'] immediately before each sample forward, preserving the random operator and its distribution while making repeated evaluation of that sample reproducible.",
            "The result is checked for finite values, quantized to uint8, and saved as RGB PNG.",
        ],
        "adapter_file": "examples/model_packages/adafusion/adapter.py",
    },
    {
        "id": "config-ycbcr-multi-output",
        "name": "DeFusion configuration-driven multi-output reference",
        "tags": {"paired-rgb", "pytorch-checkpoint", "test-entry", "nested-checkpoint",
                 "configuration-driven", "reflect-padding", "ycbcr-restoration", "multi-output"},
        "source_facts": [
            "test.py parses option/test/IVF_Test_Dataset.yaml; that config selects UCTestSharedNetPro and models.pth.",
            "data/visir_fusion_dataset.py decodes the infrared input as grayscale then RGB, and the visible input as RGB.",
            "test.py converts visible RGB to YCbCr, repeats luminance into three channels, reflect-pads both tensors by 16, and calls the model with infrared then visible.",
            "The model returns common, upper, lower, and fusion outputs; test.py crops fusion_part, clamps its luminance, restores visible chroma, and saves through ToPILImage.",
            "The checkpoint is a nested state_dict loaded strictly; the adapter must read the configured package weight and move the model and tensors to request['device'].",
        ],
        "adapter_file": "examples/model_packages/defusion/adapter.py",
    },
)


def _signals(project):
    paths = sorted(path for path in project.rglob("*") if path.is_file())
    text_parts = []
    total = 0
    for path in paths:
        if path.suffix.lower() not in {".py", ".md", ".yaml", ".yml", ".json", ".txt"}:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        remaining = 512 * 1024 - total
        if remaining <= 0:
            break
        text_parts.append(content[:remaining])
        total += min(len(content), remaining)
    text = "\n".join(text_parts).lower()
    filenames = {path.name.lower() for path in paths}
    tags = set()
    if (any(marker in text for marker in ("imread_grayscale", "imread_gray", "imread(path, 0)",
                                          "convert('l')", 'convert("l")'))
            or ("image_read_cv2" in text and "color_bgr2gray" in text)):
        tags.add("paired-grayscale")
    if (any(marker in text for marker in ("convert('rgb')", 'convert("rgb")', "imread_color"))
            or ("image_read_cv2" in text and "color_bgr2rgb" in text)):
        tags.add("paired-rgb")
    if "load_state_dict" in text or "torch.load" in text:
        tags.add("pytorch-checkpoint")
    if {"test.py", "pred.py", "inference.py", "infer.py"} & filenames:
        tags.add("test-entry")
    if "state_dict" in text or "['model']" in text or '["model"]' in text:
        tags.add("nested-checkpoint")
    if "option.parse" in text and "resume_state" in text:
        tags.add("configuration-driven")
    if "f.pad" in text and "reflect" in text:
        tags.add("reflect-padding")
    if "rgb2ycbcr" in text and "ycbcr2rgb" in text:
        tags.add("ycbcr-restoration")
    if "h % 32" in text and "w % 32" in text and "fused_temp" in text:
        tags.add("dimension-tiling")
    if "fusion_part" in text and "return common_part" in text:
        tags.add("multi-output")
    if any(marker in text for marker in ("randn_like", "torch.randn", "torch.rand(",
                                         "multinomial(", "gumbel_softmax")):
        tags.add("nested-stochastic-routing")
    return tags


def select_import_examples(project, *, limit=2):
    """Return the highest matching reference patterns, never source-specific instructions."""
    signals = _signals(Path(project))
    root = Path(__file__).resolve().parents[1]

    def rank(item):
        input_tags = item["tags"] & {"paired-grayscale", "paired-rgb"}
        if input_tags and input_tags & signals:
            input_match = 4
        elif input_tags and signals & {"paired-grayscale", "paired-rgb"}:
            input_match = -4
        else:
            input_match = 0
        return len(item["tags"] & signals) + input_match, item["id"]

    ranked = sorted(
        EXAMPLES,
        key=rank,
        reverse=True,
    )
    selected = []
    for item in ranked:
        path = root / item["adapter_file"]
        try:
            adapter = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not adapter or len(adapter) > 24000:
            continue
        selected.append({"id": item["id"], "pattern": item["name"],
                         "source_facts": item["source_facts"], "adapter": adapter})
        if len(selected) >= max(0, min(limit, 2)):
            break
    return selected
