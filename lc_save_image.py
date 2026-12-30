"""
LC Save Image + LC Save Metadata
--------------------------------
Save IMAGE with Comfy workflow chunks and optional CivitAI parameters.

Metadata lives on a separate node (pipe-in, no pipe-out).
Model 1 and Model 2 names share one comma-separated widget.
Primary CivitAI field is a single AIR or URL (CiviScribe-style, no lookup).
"""

from __future__ import annotations

import json
import os
import re
import struct
import zlib

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

import folder_paths

from .lc_pipe_io import PIPE_TYPE
from .lc_civitai_hashes import collect_hashes, format_hash_fields, civitai_resources_payload
from .lc_lora_metadata import collect_lora_metadata, image_ancestors, inactive_lora_files
from . import lc_civitai_lookup  # noqa: F401  (loaded here so LC Save Video can find it)


META_TYPE = "LC_SAVE_META"
_CIVITAI_COMFY_LIMIT = 900_000  # bytes of prompt + workflow text; CivitAI refuses about 1 MiB and up


def _text_chunk(key: str, text: str) -> tuple[bytes, bytes]:
    """A plain tEXt chunk, or an uncompressed iTXt one when the text is not Latin-1 (same rule as PngInfo.add_text)."""
    try:
        return b"tEXt", key.encode("latin-1") + b"\0" + text.encode("latin-1")
    except UnicodeEncodeError:
        return b"iTXt", key.encode("latin-1") + b"\0\0\0\0\0" + text.encode("utf-8")


def _append_before_iend(path: str, chunks: list[tuple[bytes, bytes]]) -> None:
    """Write chunks into a saved PNG right before IEND (after the last IDAT)."""
    with open(path, "rb") as f:
        b = f.read()
    if b[-8:-4] != b"IEND":
        raise ValueError(f"{path}: PNG does not end with IEND")
    body = b"".join(struct.pack(">I", len(d)) + cid + d + struct.pack(">I", zlib.crc32(cid + d) & 0xFFFFFFFF)
                    for cid, d in chunks)
    with open(path, "wb") as f:
        f.write(b[:-12] + body + b[-12:])


def _tensor_to_pil(image) -> Image.Image:
    t = image
    if hasattr(t, "cpu"):
        t = t.detach().cpu()
    arr = np.asarray(t)
    if arr.ndim == 4:
        arr = arr[0]
    if arr.ndim != 3:
        raise ValueError("LC Save Image: expected IMAGE [B,H,W,C] or [H,W,C].")
    if arr.shape[-1] > 4:
        arr = arr[..., :4]
    pixels = np.clip(arr.astype(np.float32) * 255.0, 0, 255).astype(np.uint8)
    if pixels.shape[-1] == 1:
        return Image.fromarray(pixels[..., 0], mode="L")
    if pixels.shape[-1] == 2:  # grey + alpha
        return Image.fromarray(pixels, mode="LA")
    if pixels.shape[-1] == 3:
        return Image.fromarray(pixels, mode="RGB")
    return Image.fromarray(pixels, mode="RGBA")


def _txt(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def _pipe_get(pipe, *keys):
    if not isinstance(pipe, dict):
        return None
    for k in keys:
        if k in pipe and pipe[k] is not None and pipe[k] != "":
            return pipe[k]
    return None


# %model %seed ... in filename / path / Easy Folder / Advanced Folder text, filled from the
# metadata pipe. %name and %name% both work. Missing value or no metadata = the token is dropped.
_TOKEN_KEYS = {
    "model": "models", "modelname": "models", "checkpoint": "models", "ckpt": "models",
    "seed": "seed", "steps": "steps", "cfg": "cfg",
    "sampler": "sampler", "sampler_name": "sampler", "scheduler": "scheduler",
    "denoise": "denoise", "width": "width", "height": "height",
}
_TOKEN_RX = re.compile(r"%(" + "|".join(sorted(_TOKEN_KEYS, key=len, reverse=True)) + r")(?![A-Za-z0-9])%?", re.I)


def _token_value(name: str, meta: dict) -> str:
    v = meta.get(_TOKEN_KEYS[name.lower()])
    if v is None or v == "":
        return ""
    if _TOKEN_KEYS[name.lower()] == "models":
        first = str(v).split(",")[0].strip().replace("\\", "/").rsplit("/", 1)[-1]
        v = re.sub(r"\.(safetensors|ckpt|pt|pth|gguf|sft|bin)$", "", first, flags=re.I)
    elif isinstance(v, float):
        v = f"{v:g}"
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(v)).strip()


def _fill_tokens(text: str, meta: dict) -> str:
    if not text or "%" not in text:
        return text
    out, n = _TOKEN_RX.subn(lambda m: _token_value(m.group(1), meta), text)
    if not n:
        return text  # no LC tokens: leave the name alone (ComfyUI's own %date:...% etc. still work)
    # tidy what a dropped token leaves behind: "Test__x", "_-", empty folders, trailing "_"
    segs = []
    for seg in re.split(r"[\\/]", out):
        seg = re.sub(r"([_\-. ])[_\-. ]+", r"\1", seg).strip("_- .")
        if seg:
            segs.append(seg)
    lead = "/" if out.startswith(("/", "\\")) else ""
    return lead + "/".join(segs)


def _join_path(*parts: str) -> str:
    chunks = []
    for p in parts:
        s = _txt(p).replace("\\", "/").strip("/")
        if s:
            chunks.append(s)
    return "/".join(chunks)


def _saved_size(meta: dict, pil) -> tuple:
    """Size written to the metadata: the image being saved, unless LC Save Metadata has a width / height typed in."""
    w, h = pil.size
    try:
        w = int(meta.get("width_override") or 0) or w
        h = int(meta.get("height_override") or 0) or h
    except (TypeError, ValueError):
        pass
    return w, h


def _lora_weights(loras) -> list:
    """The LoRAs the image used, written the way Lora hashes is, so anything that reads one reads the other:
    Lora weights: "name: 0.8, other: 0.6". CLIP weights get their own field, only when one differs from the model
    weight. The same LoRA loaded twice adds up. A weight that could not be read is left out, never guessed."""
    model, clip = {}, {}
    for r in loras or ():
        m, c = r["strength_model"], r["strength_clip"]
        if m is None:
            continue
        model[r["name"]] = model.get(r["name"], 0.0) + m
        if c is not None:
            clip[r["name"]] = clip.get(r["name"], 0.0) + c
    # clip 0 = a model-only LoRA
    clip = {k: v for k, v in clip.items() if v != 0.0 and v != model[k]}
    out = []
    for field, rows in (("Lora weights", model), ("Lora clip weights", clip)):
        if rows:
            inner = ", ".join(f"{name}: {round(value, 4):g}" for name, value in rows.items())
            out.append(f'{field}: "{inner}"')
    return out


def _build_parameters(meta: dict, width: int, height: int, hash_bits=None, loras=None) -> str:
    positive = _txt(meta.get("positive"))
    negative = _txt(meta.get("negative"))
    steps = meta.get("steps")
    sampler = _txt(meta.get("sampler"))
    scheduler = _txt(meta.get("scheduler"))
    cfg = meta.get("cfg")
    seed = meta.get("seed")
    models = _txt(meta.get("models"))
    extra = _txt(meta.get("extra_params"))
    air = _txt(meta.get("civitai_air"))
    denoise = meta.get("denoise")

    lines = []
    if positive:
        lines.append(positive)
    if negative:
        lines.append(f"Negative prompt: {negative}")
    bits = []
    if steps not in (None, "", 0, "0"):
        try:
            bits.append(f"Steps: {int(steps)}")
        except (TypeError, ValueError):
            bits.append(f"Steps: {steps}")
    if sampler:
        bits.append(f"Sampler: {sampler}")
    if scheduler:
        bits.append(f"Schedule type: {scheduler}")
    if cfg not in (None, "", 0, 0.0, "0"):
        try:
            bits.append(f"CFG scale: {float(cfg):g}")
        except (TypeError, ValueError):
            bits.append(f"CFG scale: {cfg}")
    if seed not in (None, "", -1, "-1"):
        try:
            bits.append(f"Seed: {int(seed)}")
        except (TypeError, ValueError):
            bits.append(f"Seed: {seed}")
    bits.append(f"Size: {int(width)}x{int(height)}")
    if models:
        bits.append(f"Model: {models}")
    if denoise not in (None, "", 0, 0.0, "0"):
        try:
            bits.append(f"Denoising strength: {float(denoise):g}")
        except (TypeError, ValueError):
            pass
    if air:
        resources = civitai_resources_payload(air)
        if resources:
            # CivitAI calls an image "made on-site" when it has civitaiResources and no Version key;
            # Version marks it as an external (ComfyUI) image and keeps the resource links
            if not re.search(r"(^|,\s*)Version:", extra or ""):
                bits.append("Version: ComfyUI")
            bits.append("Civitai resources: " + json.dumps(resources, separators=(",", ":")))
    if extra:
        bits.append(extra.lstrip(", "))
    bits.extend(_lora_weights(loras))
    if hash_bits:
        for piece in hash_bits:
            if piece:
                bits.append(piece)
    if bits:
        lines.append(", ".join(bits))
    return "\n".join(lines).strip()


def _next_counter_for_ext(folder: str, stem: str, ext: str) -> int:
    """Highest existing {stem}_NNNNN.{ext} in folder, +1. Extension-scoped
    on purpose: folder_paths.get_save_image_path()'s own counter scans
    os.listdir() with no extension filter at all, so a stem_00005.png
    makes it treat 00005 as globally "used" and skip straight to 00006
    for a same-stem .jpg save too -- even though stem_00005.jpg doesn't
    exist. That's invisible for native SaveImage (always one fixed
    extension per node instance) but real here, since this node's
    format widget can switch png/jpeg/webp on the same stem."""
    pattern = re.compile(rf"^{re.escape(stem)}_(\d+)\.{re.escape(ext)}$", re.IGNORECASE)
    max_n = 0
    try:
        for name in os.listdir(folder):
            m = pattern.match(name)
            if m:
                max_n = max(max_n, int(m.group(1)))
    except OSError:
        pass
    return max_n + 1


def _as_meta(metadata) -> dict:
    if isinstance(metadata, dict):
        out = dict(metadata)
        out["_type"] = META_TYPE
        return out
    return {"_type": META_TYPE}


class LCSaveImageMetadata:
    """Collect save metadata. Optional LC_PIPE in; widgets override. No pipe out."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "pipe": (
                    PIPE_TYPE,
                    {
                        "tooltip": "LC_PIPE in. Fills prompts, seed, steps, CFG, sampler, scheduler, size, denoise. Widgets override.",
                    },
                ),
                "positive": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": "Override pipe positive prompt.",
                    },
                ),
                "negative": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": "Override pipe negative prompt.",
                    },
                ),
                "seed_value": (
                    "INT",
                    {
                        "default": -1,
                        "min": -1,
                        "max": 0xFFFFFFFFFFFFFFFF,
                        "control_after_generate": False,
                        "tooltip": "Seed. -1 = use pipe seed if present. Plain INT — no control-after-generate.",
                    },
                ),
                "steps": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 10000,
                        "tooltip": "0 = use pipe total_steps.",
                    },
                ),
                "cfg": (
                    "FLOAT",
                    {
                        "default": 0.0,
                        "min": 0.0,
                        "max": 100.0,
                        "step": 0.05,
                        "tooltip": "0 = use pipe cfg_1.",
                    },
                ),
                "sampler": (
                    "STRING",
                    {"default": "", "tooltip": "Empty = use pipe sampler_name."},
                ),
                "scheduler": (
                    "STRING",
                    {"default": "", "tooltip": "Empty = use pipe scheduler."},
                ),
                "models": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Checkpoint names. Model 1 and Model 2 in one field, comma-separated.",
                    },
                ),
                "civitai_air": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "CivitAI AIR or model URL. Several are fine, comma-separated (e.g. the model and your workflow page). Fill it to link your workflow/model on CivitAI. Pictures and videos still read as an external generator. Models and LoRAs on pictures match by hash without it.",
                    },
                ),
                "width": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 65536,
                        "tooltip": "0 = the width of the image LC Save Image actually saves (upscaled or not). Any other number is written instead.",
                    },
                ),
                "height": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 65536,
                        "tooltip": "0 = the height of the image LC Save Image actually saves (upscaled or not). Any other number is written instead.",
                    },
                ),
                "denoise": (
                    "FLOAT",
                    {
                        "default": 0.0,
                        "min": 0.0,
                        "max": 1.0,
                        "step": 0.01,
                        "tooltip": "0 = use pipe denoise if set.",
                    },
                ),
                "extra_params": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Appended to the parameters line (LoRAs, hashes, notes).",
                    },
                ),
            },
        }

    RETURN_TYPES = (META_TYPE, "STRING")
    RETURN_NAMES = ("metadata", "parameters")
    FUNCTION = "build"
    CATEGORY = "LC123/io"
    DESCRIPTION = (
        "Save metadata for LC Save Image. Optional LC_PIPE in (no pipe out). "
        "Models are one comma-separated string. civitai_air takes one or more AIRs or URLs, comma-separated."
    )

    def build(
        self,
        pipe=None,
        positive="",
        negative="",
        seed_value=-1,
        steps=0,
        cfg=0.0,
        sampler="",
        scheduler="",
        models="",
        civitai_air="",
        width=0,
        height=0,
        denoise=0.0,
        extra_params="",
    ):
        meta = {"_type": META_TYPE}

        pos = _txt(positive) or _txt(_pipe_get(pipe, "positive_prompt"))
        neg = _txt(negative) or _txt(_pipe_get(pipe, "negative_prompt"))
        if pos:
            meta["positive"] = pos
        if neg:
            meta["negative"] = neg

        seed = int(seed_value) if seed_value is not None else -1
        if seed < 0:
            pseed = _pipe_get(pipe, "seed")
            try:
                seed = int(pseed) if pseed is not None else -1
            except (TypeError, ValueError):
                seed = -1
        if seed >= 0:
            meta["seed"] = seed

        st = int(steps or 0)
        if st <= 0:
            pst = _pipe_get(pipe, "total_steps", "steps")
            try:
                st = int(pst) if pst is not None else 0
            except (TypeError, ValueError):
                st = 0
        if st > 0:
            meta["steps"] = st

        cf = float(cfg or 0.0)
        if cf == 0.0:
            pcf = _pipe_get(pipe, "cfg_1", "cfg")
            try:
                cf = float(pcf) if pcf is not None else 0.0
            except (TypeError, ValueError):
                cf = 0.0
        if cf:
            meta["cfg"] = cf

        samp = _txt(sampler) or _txt(_pipe_get(pipe, "sampler_name", "sampler"))
        if samp:
            meta["sampler"] = samp
        sched = _txt(scheduler) or _txt(_pipe_get(pipe, "scheduler", "scheduler_name"))
        if sched:
            meta["scheduler"] = sched

        mods = _txt(models)
        if mods:
            parts = [p.strip() for p in mods.split(",") if p.strip()]
            meta["models"] = ", ".join(parts)

        air = _txt(civitai_air)
        if air:
            meta["civitai_air"] = air

        w = int(width or 0)
        h = int(height or 0)
        # A number typed on the node overrides the saved image's size; 0 = LC Save Image reads the real size.
        if w > 0:
            meta["width_override"] = w
        if h > 0:
            meta["height_override"] = h
        if w <= 0:
            try:
                w = int(_pipe_get(pipe, "width") or 0)
            except (TypeError, ValueError):
                w = 0
        if h <= 0:
            try:
                h = int(_pipe_get(pipe, "height") or 0)
            except (TypeError, ValueError):
                h = 0
        if w > 0:
            meta["width"] = w
        if h > 0:
            meta["height"] = h

        dn = float(denoise or 0.0)
        if dn == 0.0:
            pdn = _pipe_get(pipe, "denoise")
            try:
                dn = float(pdn) if pdn is not None else 0.0
            except (TypeError, ValueError):
                dn = 0.0
        if dn:
            meta["denoise"] = dn

        extra = _txt(extra_params)
        if extra:
            meta["extra_params"] = extra

        params = _build_parameters(meta, meta.get("width") or 0, meta.get("height") or 0)
        meta["parameters"] = params
        return (meta, params)


class LCSaveImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE", {"tooltip": "Batch to save. Each frame is a file."}),
                "filename": (
                    "STRING",
                    {
                        "default": "LC123",
                        "tooltip": "File stem. Easy Folder can still be wired if you prefer one combined prefix. %model %seed %steps %cfg %sampler %scheduler %denoise %width %height are filled in from the metadata socket; missing ones are dropped.",
                    },
                ),
                "path": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Subfolder under Comfy output. Empty = output root. Separators normalized. Name tokens like %model work here too.",
                    },
                ),
                "format": (
                    ["png", "jpeg", "webp"],
                    {
                        "default": "png",
                        "tooltip": "PNG keeps workflow + CivitAI text chunks. JPEG/WebP only get a short comment.",
                    },
                ),
                "quality": (
                    "INT",
                    {
                        "default": 95,
                        "min": 1,
                        "max": 100,
                        "tooltip": "JPEG / WebP quality. Ignored for PNG.",
                    },
                ),
                "embed_workflow": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "workflow",
                        "label_off": "no workflow",
                        "tooltip": "Write Comfy prompt + workflow JSON into the PNG.",
                    },
                ),
                "embed_civitai": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "parameters",
                        "label_off": "no parameters",
                        "tooltip": "Write A1111-style parameters from the metadata socket.",
                    },
                ),
                "hash_resources": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "hash files",
                        "label_off": "no hashes",
                        "tooltip": "SHA-256 AutoV2 of checkpoints, UNET, CLIP, VAE, LoRAs found in the graph. CivitAI lists resources from these hashes, not from names.",
                    },
                ),
            },
            "optional": {
                "metadata": (
                    META_TYPE,
                    {
                        "tooltip": "From LC Save Metadata. Prompts, seed, models, CivitAI AIR/URL.",
                    },
                ),
                "filename_prefix": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Optional combined prefix (Easy Folder). Used when filename is left as default and this is wired.",
                    },
                ),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
                "execution_list": "EXECUTION_LIST",
            },
        }

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("images", "saved_as", "metadata_info")
    OUTPUT_TOOLTIPS = ("The images, unchanged.", "The saved file, from the output folder.",
                       "The parameters text for this image (A1111 format): prompts, settings, and each LoRA's name, "
                       "weight and hash. Hashes need hash_resources on.")
    FUNCTION = "save"
    CATEGORY = "LC123/io"
    OUTPUT_NODE = True
    DESCRIPTION = (
        "Save images with Comfy workflow metadata. Wire LC Save Metadata for "
        "CivitAI parameters. filename + path widgets; PNG recommended."
    )

    def save(
        self,
        images,
        filename="LC123",
        path="",
        format="png",
        quality=95,
        embed_workflow=True,
        embed_civitai=True,
        hash_resources=True,
        metadata=None,
        filename_prefix="",
        prompt=None,
        extra_pnginfo=None,
        unique_id=None,
        execution_list=None,
    ):
        fmt = str(format or "png").lower().strip()
        if fmt in ("jpg", "jpeg"):
            fmt = "jpeg"
            ext = "jpg"
        elif fmt == "webp":
            ext = "webp"
        else:
            fmt = "png"
            ext = "png"
        quality = int(max(1, min(100, quality)))

        meta = _as_meta(metadata)
        batch = images
        if hasattr(batch, "cpu"):
            batch = batch.detach().cpu()
        n = int(batch.shape[0]) if hasattr(batch, "shape") else len(batch)
        if n == 0:  # an empty batch (everything filtered upstream): nothing to save
            return {"ui": {"images": []}, "result": (images, "", "")}
        first = _tensor_to_pil(batch[0])

        # %width / %height in names follow the image being saved too (or the numbers typed on LC Save Metadata)
        token_meta = dict(meta)
        token_meta["width"], token_meta["height"] = _saved_size(meta, first)
        prefix = _fill_tokens(_txt(filename_prefix), token_meta)
        stem = _fill_tokens(_txt(filename), token_meta) or "LC123"
        folder = _fill_tokens(_txt(path), token_meta)
        if prefix and (not _txt(filename) or filename == "LC123"):
            combined = prefix
        else:
            combined = _join_path(folder, stem) if folder else stem

        output_dir = folder_paths.get_output_directory()
        full_dir, file_stem, _core_counter, subfolder, _pfx = folder_paths.get_save_image_path(
            combined or "LC123", output_dir, first.size[0], first.size[1]
        )
        os.makedirs(full_dir, exist_ok=True)
        # Ignore folder_paths' own counter (extension-blind -- see
        # _next_counter_for_ext) and compute our own, scoped to the
        # extension actually being saved this run.
        counter = _next_counter_for_ext(full_dir, file_stem, ext)

        results = []
        last_path = ""

        # Hash once per save (same graph for every frame). With hash_resources
        # off nothing is hashed and no hash text is written anywhere.
        hash_bits = None
        buckets = None
        # Only what feeds this image: a LoRA or model on another branch, switched off or at strength 0 is not listed.
        scope, loras = None, {"loras": []}
        if isinstance(prompt, dict) and unique_id is not None:
            try:
                scope = image_ancestors(prompt, unique_id, execution_list)
                loras = collect_lora_metadata(prompt, unique_id, execution_list)
            except Exception as e:
                print(f"[LC123] image scope skip: {e}")
                scope, loras = None, {"loras": []}
        if hash_resources:
            try:
                used = [r["filename"] for r in loras["loras"] if r["active"] and r["upstream"] is not False]
                buckets = collect_hashes(prompt, extra_pnginfo, scope=scope,
                                         inactive_loras=inactive_lora_files(loras), used_loras=used)
                hash_bits = format_hash_fields(buckets)
            except Exception as e:
                print(f"[LC123] resource hash skip: {e}")
                buckets = None
                hash_bits = None

        used_loras = [{"name": r["name"], "file": r["filename"], "strength_model": r["strength_model"],
                       "strength_clip": r["strength_clip"]}
                      for r in loras["loras"] if r["active"] and r["upstream"] is not False]
        # what the metadata_info socket sends: the text the file gets (also when embed_civitai is off)
        metadata_info = _build_parameters(meta, *_saved_size(meta, first), hash_bits, used_loras)

        for i in range(n):
            pil = _tensor_to_pil(batch[i])
            width, height = _saved_size(meta, pil)
            params = ""
            if embed_civitai:
                params = _build_parameters(meta, width, height, hash_bits, used_loras)

            fname = f"{file_stem}_{counter:05d}.{ext}"
            dest = os.path.join(full_dir, fname)
            while os.path.exists(dest):
                counter += 1
                fname = f"{file_stem}_{counter:05d}.{ext}"
                dest = os.path.join(full_dir, fname)
            counter += 1

            save_kwargs = {}
            tail = []
            if fmt == "png":
                info = PngInfo()
                if embed_workflow:
                    texts = []
                    if prompt is not None:
                        texts.append(("prompt", json.dumps(prompt)))
                    if extra_pnginfo is not None:
                        for k, v in extra_pnginfo.items():
                            if v is None:
                                continue
                            texts.append((k, json.dumps(v) if not isinstance(v, str) else v))
                    # Big prompt / workflow text (over about 1 MB) goes after the last IDAT: before it, CivitAI can't
                    # make a thumbnail and serves the full PNG. Plain tEXt: the old "comf" chunk name breaks the PNG
                    # naming rule (Photoshop / libpng 1.6.45+ refuse the file), and compressed iTXt over 1 MB makes
                    # Pillow refuse to load the picture. CivitAI drops an oversized workflow since civitai#11266.
                    # (Pillow only honors after_idat for private chunks, so these are appended after the save.)
                    big = sum(len(t) for _, t in texts) > _CIVITAI_COMFY_LIMIT
                    for k, t in texts:
                        if big and k in ("workflow", "prompt") and (k == "workflow" or len(t) > _CIVITAI_COMFY_LIMIT):
                            tail.append(_text_chunk(k, t))
                        else:
                            info.add_text(k, t)
                if params:
                    info.add_text("parameters", params)
                if embed_civitai and used_loras:
                    # strengths for people and tools; a plain chunk, not a Civitai resources block (that one makes
                    # CivitAI label the image as made on its site)
                    info.add_text("lora_metadata", json.dumps({"loras": used_loras}, ensure_ascii=False))
                air = _txt(meta.get("civitai_air"))
                resources = civitai_resources_payload(air)
                if resources:
                    info.add_text("civitaiResources", json.dumps(resources))
                    info.add_text("civitai_air", air)
                if buckets and buckets.get("hashes_json"):
                    info.add_text("hashes", json.dumps(buckets["hashes_json"]))
                save_kwargs["pnginfo"] = info
            else:
                if pil.mode in ("RGBA", "LA"):
                    pil = pil.convert("RGB")
                save_kwargs["quality"] = quality
                if fmt == "webp":
                    save_kwargs["method"] = 4
                if params:
                    save_kwargs["comment"] = params[:20000]

            try:
                pil.save(dest, format="JPEG" if fmt == "jpeg" else fmt.upper(), **save_kwargs)
            except TypeError:
                save_kwargs.pop("comment", None)
                pil.save(dest, format="JPEG" if fmt == "jpeg" else fmt.upper(), **save_kwargs)
            if tail:
                _append_before_iend(dest, tail)
            last_path = dest
            results.append({
                "filename": fname,
                "subfolder": subfolder,
                "type": "output",
            })

        rel = last_path
        try:
            rel = os.path.relpath(last_path, output_dir)
        except Exception:
            pass

        return {
            "ui": {"images": results},
            "result": (images, rel.replace("\\", "/"), metadata_info),
        }


NODE_CLASS_MAPPINGS = {
    "LCSaveImage": LCSaveImage,
    "LCSaveImageMetadata": LCSaveImageMetadata,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "LCSaveImage": "LC Save Image 💾",
    "LCSaveImageMetadata": "LC Save Metadata 🏷️",
}
