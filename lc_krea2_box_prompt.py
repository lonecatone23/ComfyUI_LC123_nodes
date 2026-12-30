"""
LC Krea2 Box Prompt 🔲
---------------------
Krea 2: each box from LC Bounding Boxes gets its own description, kept to its own part of the picture. Turn on LoRA per
box and each box can have a LoRA of its own too, which only changes that box.

Krea 2 runs one row of tokens per step: the prompt, then the picture cell by cell. A LoRA only adds to a linear layer's
output, so its addition can be worked out for the picture tokens under one box and the prompt tokens of that box's
description, and nowhere else. One model pass serves any number of boxes and the model's weights stay as they are.
Attention walls keep one person's words from reaching another. A couple of steps in, SAM 3.1 finds each body in the
unfinished picture and the LoRAs follow the body's shape instead of the box.

The engine (token LoRAs, attention walls, body finding, overlap rules, prompt wording) is adapted from Cast Canvas in
ausboss-nodes by AusBoss, Krea 2 part only:

    MIT License. Copyright (c) 2026 ausboss
    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
    rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
    permit persons to whom the Software is furnished to do so, subject to the following conditions: The above copyright
    notice and this permission notice shall be included in all copies or substantial portions of the Software.
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
    WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS
    OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
    OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
from __future__ import annotations

import copy
import json
import math
import os

import numpy as np
import torch
import torch.nn.functional as F

import comfy.conds
import comfy.lora
import comfy.lora_convert
import comfy.model_base
import comfy.model_management
import comfy.ops
import comfy.patcher_extension
import comfy.sd
import comfy.utils
import comfy.weight_adapter
import folder_paths
import node_helpers

from . import lc_first_download

KEY = "lc_krea2_box_prompt"
TAG = "[LC Krea2 Box Prompt]"
PLAN_STEPS = 2  # the whole picture reads every description first, so the model knows who is in it
PLACEMENT = 0.5  # share of the steps where a description can only form inside its box
SCAN_STEP = 2  # the bodies are looked for here, then again at two and four times this step
OUT_OF_PLACE = 1  # a picture token outside the box, or the scene's own words
OTHER_PERSON = 2  # another person's words


# ---------------------------------------------------------------- boxes
class Box:
    """One drawn box. rect is left, top, right, bottom in 0-1 fractions; number is what the user sees (from 1)."""

    def __init__(self, number, name, desc, kind, words, rect, lora=None, strength=1.0):
        self.number, self.name, self.desc, self.kind, self.words, self.rect = number, name, desc, kind, words, rect
        self.lora, self.strength = lora, strength

    @property
    def person(self):
        """A box set to character, or any box with a LoRA."""
        return self.kind == "character" or (self.lora is not None and self.kind != "text")

    @property
    def holds_ground(self):
        return self.person or self.lora is not None


def parse_rows(raw):
    """The LoRA list, one row per box: [{on, lora, strength}]."""
    try:
        rows = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return []
    return [r if isinstance(r, dict) else {} for r in rows] if isinstance(rows, list) else []


def _strength(row):
    try:
        value = float(row.get("strength", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return value if math.isfinite(value) else 1.0


def read_boxes(elements, rows):
    """LC Bounding Boxes' elements with the LoRA of the same number. Boxes to remove are left out, numbers are kept."""
    out = []
    items = [e for e in (elements if isinstance(elements, list) else []) if isinstance(e, dict)]
    for i, el in enumerate(items):
        box = el.get("tgt_bbox") or el.get("bbox")
        if el.get("kind") == "remove" or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        top, left, bottom, right = (min(max(float(v) / 1000, 0.0), 1.0) for v in box)
        if right <= left or bottom <= top:
            continue
        kind = "text" if el.get("type") == "text" else "character" if el.get("label") == "character" else "object"
        name = str(el.get("id") or "").rsplit("_", 1)[0].replace("_", " ").strip()
        row = rows[i] if i < len(rows) else {}
        lora = row.get("lora")
        strength = _strength(row)
        if not row.get("on", True) or not isinstance(lora, str) or lora in ("", "None") or strength == 0:
            lora = None
        out.append(Box(i + 1, name, str(el.get("desc") or "").strip(), kind, str(el.get("text") or ""),
                       (left, top, right, bottom), lora, strength))
    return out


def canvas_size(elements, width, height):
    """The picture size: width / height when set, else the canvas the boxes were drawn on. In steps of 16."""
    for el in elements if isinstance(elements, list) else []:
        size = el.get("canvas") if isinstance(el, dict) else None
        if isinstance(size, (list, tuple)) and len(size) == 2:
            width, height = width or int(size[0]), height or int(size[1])
            break
    if not width or not height:
        raise ValueError(f"{TAG} These boxes carry no picture size. Set width and height.")
    return max(16, width // 16 * 16), max(16, height // 16 * 16)


def _cover_1d(low, high, side, cells):
    """How much of each of `cells` strips along one side lies between low and high pixels."""
    samples = 16 if cells < side else 1
    at = (torch.arange(cells * samples, dtype=torch.float32) + 0.5) * (side / (cells * samples))
    return ((at >= low) & (at < high)).float().view(cells, samples).mean(dim=1)


def box_cover(box, width, height, rows, cols):
    """[rows, cols]: the share of each cell inside the box, whose edges sit on whole pixels."""
    left, top, right, bottom = box.rect
    x0, y0 = math.floor(round(left * width, 6)), math.floor(round(top * height, 6))
    x1, y1 = math.ceil(round(right * width, 6)), math.ceil(round(bottom * height, 6))
    return _cover_1d(y0, y1, height, rows)[:, None] * _cover_1d(x0, x1, width, cols)[None, :]


def share_out(boxes, width, height, rows, cols, bodies=None):
    """[box, rows, cols]: who acts where. In an overlap the later (front) box wins, and a body that was found beats the
    bare box of a person who was not, so no cell is ever under two LoRAs."""
    bodies = bodies or {}

    def winner(i, j):
        for a, b in ((i, j), (j, i)):
            if a in bodies and b not in bodies:
                return a
        return max(i, j)

    playing = [i for i, b in enumerate(boxes) if b.holds_ground]
    cover = {i: bodies[i] if i in bodies else box_cover(boxes[i], width, height, rows, cols) for i in playing}
    weights = torch.zeros(len(boxes), rows, cols)
    for i in playing:
        weights[i] = cover[i]
        for j in playing:
            if j != i and winner(i, j) == j:
                weights[i] = weights[i] * (1 - cover[j])
    return weights


# ---------------------------------------------------------------- prompt
_ACROSS = ((0.18, "on the far left"), (0.42, "on the left"), (0.58, "in the middle"), (0.82, "on the right"))


def where(rect):
    """A box's place in words: Krea 2 can't read boxes."""
    left, top, right, bottom = rect
    mx, my = (left + right) / 2, (top + bottom) / 2
    across = "in the middle"
    if right - left < 0.8:
        across = next((words for edge, words in _ACROSS if mx < edge), "on the far right")
    if bottom - top < 0.5:
        if my < 0.36:
            return "at the top " + across
        if my > 0.64:
            return "at the bottom " + across
    return across


def _opening(text):
    return text[:1].upper() + text[1:]


def describe(box):
    """What the prompt says about a box."""
    if box.kind == "text":
        return f'the text "{box.words or box.desc or "TEXT"}". {box.desc if box.words else ""}'.strip()
    text = box.desc or (box.name if box.name and box.name != "object" else "a person" if box.person else "an object")
    text = _opening(text)
    return text if text[-1:] in ".!?" else text + "."


def build_prompt(prompt, boxes):
    """(the scene plus one line per box, [byte span of each box's line])"""
    text, spans = prompt.strip(), []
    for box in boxes:
        if text:
            text += "\n"
        start = len(text.encode("utf-8"))
        place = _opening(where(box.rect))
        text += f"{place}, {describe(box)}" if box.kind == "text" else f"{place}: {describe(box)}"
        spans.append((start, len(text.encode("utf-8"))))
    return text, spans


def token_spans(byte_counts, offset, spans):
    """Byte spans as [first, last) token ranges. A token across an edge goes to the side holding more than half of it."""
    starts = [0]
    for count in byte_counts:
        starts.append(starts[-1] + count)
    ranges = []
    for low, high in spans:
        low, high = low + offset, high + offset
        hits = [i for i, count in enumerate(byte_counts)
                if count > 0 and (min(starts[i + 1], high) - max(starts[i], low)) * 2 > count]
        ranges.append((hits[0], hits[-1] + 1) if hits else (0, 0))
    return ranges


_BYTE_FOR_CHAR = None


def _byte_table():
    """The tokenizer writes every byte as one printable character; this maps them back."""
    global _BYTE_FOR_CHAR
    if _BYTE_FOR_CHAR is None:
        plain = list(range(33, 127)) + list(range(0xA1, 0xAD)) + list(range(0xAE, 0x100))
        chars, extra = plain[:], 0
        for b in range(256):
            if b not in plain:
                plain.append(b)
                chars.append(256 + extra)
                extra += 1
        _BYTE_FOR_CHAR = {chr(c): b for b, c in zip(plain, chars)}
    return _BYTE_FOR_CHAR


def _token_bytes(clip, tokens):
    """The bytes each token stands for; an embedding stands for none."""
    wrapper = clip.tokenizer
    inner = getattr(wrapper, getattr(wrapper, "clip", ""), None)
    tokenizer = getattr(inner, "tokenizer", None)
    entries = next(iter(tokens.values()))[0]
    pieces = {} if tokenizer is None else {number: piece for piece, number in tokenizer.get_vocab().items()}
    if not entries or not isinstance(entries[0][0], int) or pieces.get(entries[0][0]) != "<|im_start|>":
        raise ValueError(f"{TAG} This text encoder doesn't fit. Krea 2 needs Qwen3-VL 4B, loaded as type krea2.")
    table = _byte_table()
    return [bytes(table.get(ch, 0x3F) for ch in pieces.get(e[0], "")) if isinstance(e[0], int) else b"" for e in entries]


def encode(clip, prompt, spans):
    """The prompt encoded, carrying which tokens belong to which box."""
    tokens = clip.tokenize(prompt)
    cond = clip.encode_from_tokens_scheduled(tokens)
    pieces = _token_bytes(clip, tokens)
    found = b"".join(pieces).find(prompt.strip().encode("utf-8"))
    if found < 0:
        raise ValueError(f"{TAG} The prompt could not be found among its own tokens. Take embeddings and (weights:1.2) out of it.")
    ranges = token_spans([len(p) for p in pieces], found, spans)
    dropped = len(pieces) - cond[0][0].shape[1]  # the encoder drops the tokens of its fixed opening
    ranges = tuple((max(a - dropped, 0), max(b - dropped, 0)) for a, b in ranges)
    return node_helpers.conditioning_set_values(cond, {KEY: ranges})


def added_tokens(clip, prompt, text):
    """How many tokens the boxes put after the scene, for LC Weighted Prompt (it counts from the end of the prompt)."""
    count = [sum(len(rows[0]) for rows in list(clip.tokenize(t).values())[:1]) for t in (text, prompt)]
    return count[0] - count[1]


# ---------------------------------------------------------------- LoRA files
class LayerAdd:
    """One adapter on one linear layer. start / size pick q, k or v out of a fused qkv output."""

    def __init__(self, adapter, start=None, size=None):
        self.adapter, self.start, self.size = adapter, start, size


class BoxLora:
    """A LoRA's tensors in memory of our own: on the CPU between runs, one copy on the graphics card per run. ComfyUI's
    loader can hand a file over as memory it reuses later, which turned a kept LoRA to garbage."""

    def __init__(self, layers, dtype):
        self.layers, self._slots, self._on = {}, [], {}
        for path, adds in layers.items():
            for add in adds:
                adapter = copy.copy(add.adapter)
                # plain linear use at full strength: the strength is applied per token
                adapter.multiplier, adapter.is_conv, adapter.conv_dim, adapter.kw_dict = 1.0, False, 0, {}
                adapter.weights = list(adapter.weights)
                for n, tensor in enumerate(adapter.weights):
                    if isinstance(tensor, torch.Tensor):
                        kind = dtype if tensor.is_floating_point() else tensor.dtype
                        adapter.weights[n] = None
                        self._slots.append((adapter, n, tensor.detach().to("cpu", dtype=kind, copy=True).contiguous()))
                self.layers.setdefault(path, []).append(LayerAdd(adapter, add.start, add.size))

    def size(self):
        return sum(t.numel() * t.element_size() for _, _, t in self._slots)

    def attach(self, device):
        copies = self._on.get(str(device))
        if copies is None:
            copies = self._on[str(device)] = [t.to(device) for _, _, t in self._slots]
        for (adapter, n, _), tensor in zip(self._slots, copies):
            adapter.weights[n] = tensor

    def detach(self):
        for adapter, n, _ in self._slots:
            adapter.weights[n] = None

    def drop_copies(self):
        self._on.clear()


def reach(layer):
    """Which tokens pass through a Krea 2 layer; None for layers every token shares (time, modulation)."""
    if layer.startswith("blocks.") or layer == "last.linear":
        return "all"
    if layer.startswith("txtfusion.layerwise_blocks."):
        return "stack"  # runs on [pictures * prompt tokens, encoder layers, channels]
    if layer.startswith(("txtfusion.", "txtmlp.")):
        return "text"
    return "image" if layer == "first" else None


def _adds_only(adapter):
    """Only an adapter that adds to a layer's output can be kept to some of its tokens."""
    base = comfy.weight_adapter.WeightAdapterBase
    kind = type(adapter)
    return (isinstance(adapter, base) and kind.h is not base.h and kind.g is base.g
            and kind.bypass_forward is base.bypass_forward)


def _read_lora(path, model):
    if path.lower().endswith((".safetensors", ".sft")):
        import safetensors.torch

        raw = safetensors.torch.load_file(path, device="cpu")
    else:
        raw = comfy.utils.load_torch_file(path, safe_load=True)
    names = comfy.lora.model_lora_keys_unet(model.model, {})
    loaded = comfy.lora.load_lora(comfy.lora_convert.convert_lora(raw), names, log_missing=False)
    present = dict(model.model.diffusion_model.named_modules())
    root, layers, left_out = "diffusion_model.", {}, 0
    for key, adapter in loaded.items():
        start = size = None
        if isinstance(key, tuple):  # one of q, k, v in a fused layer
            key, (axis, start, size) = key[0], key[1]
            if axis != 0:
                left_out += 1
                continue
        layer = key[len(root):-len(".weight")] if key.startswith(root) and key.endswith(".weight") else None
        if layer not in present or reach(layer) is None or not _adds_only(adapter):
            left_out += 1
            continue
        layers.setdefault(layer, []).append(LayerAdd(adapter, start, size))
    shown = os.path.basename(path)
    if not layers:
        raise ValueError(f"{TAG} {shown} is not a Krea 2 LoRA, or a type that can't be kept to a box (OFT, BOFT, GLoRA).")
    if left_out:
        print(f"{TAG} {shown}: {left_out} parts can't be kept to a box and were left out.")
    dtype = model.model.get_dtype_inference()
    return BoxLora(layers, dtype if dtype in (torch.bfloat16, torch.float16, torch.float32) else torch.bfloat16)


_kept = {}  # the LoRAs of the latest run, ready for the next


def load_loras(names, model):
    """{name: BoxLora}. LoRAs from the run before that are not used again are let go."""
    layout = tuple(sorted(k for k, _ in model.model.diffusion_model.named_modules() if k.startswith("blocks.0.")))
    found, keep = {}, {}
    for name in names:
        path = folder_paths.get_full_path("loras", name)
        if path is None:
            raise FileNotFoundError(f"{TAG} The LoRA {name} was not found. Pick it again on the node.")
        stamp = (path, os.path.getmtime(path), layout, str(model.model.get_dtype_inference()))
        keep[stamp] = _kept.get(stamp) or _read_lora(path, model)
        found[name] = keep[stamp]
    _kept.clear()
    _kept.update(keep)
    return found


# ---------------------------------------------------------------- finding the bodies
SAM_FILE = "sam3.1_multiplex_fp16.safetensors"


def sam_file():
    """SAM 3.1, looked for where the LC detailers keep it: models/sam3 first, then models/detection and models/checkpoints,
    shared model folders included. Not there: downloaded once to models/sam3, so the detailers find it too. Meta's own
    sam3.pt / sam3.safetensors have no usable text encoder for ComfyUI and are passed over."""
    for kind in ("sam3", "detection", "checkpoints"):
        folders = [os.path.join(folder_paths.models_dir, kind)]
        try:
            folders += folder_paths.get_folder_paths(kind)
        except Exception:
            pass  # not a model type ComfyUI knows: only the main folder
        for folder in dict.fromkeys(folders):
            for here, _, files in os.walk(folder):
                for name in sorted(files):
                    low = name.lower()
                    if low.startswith("sam3") and ("3.1" in low or "sam31" in low) and low.endswith((".safetensors", ".sft")):
                        return os.path.join(here, name)
    url = lc_first_download.hf_url("Comfy-Org/sam3.1", "checkpoints/" + SAM_FILE)
    return lc_first_download.download(url, os.path.join(folder_paths.models_dir, "sam3", SAM_FILE), "SAM 3.1", "1.7 GB")


class BodyFinder:
    """SAM 3.1, asked for "person". Read before the render: the file takes a while."""

    _held = None  # (path, model, the encoded word)

    def __init__(self, path):
        if BodyFinder._held is None or BodyFinder._held[0] != path:
            model, clip, *_ = comfy.sd.load_checkpoint_guess_config(path, output_vae=False, output_clip=True)
            if model is None or clip is None:
                raise ValueError(f"{TAG} {os.path.basename(path)} has no text encoder inside. Use sam3.1_multiplex_fp16.safetensors, "
                                 "or set follow to boxes.")
            BodyFinder._held = (path, model, clip.encode_from_tokens_scheduled(clip.tokenize("person:16")))  # up to 16 people
        _, self.model, self.word = BodyFinder._held

    def __call__(self, picture):
        """[(rect in fractions, mask)] of the people in one picture [h, w, rgb] of bytes."""
        from comfy_extras.nodes_sam3 import SAM3_Detect

        mm = comfy.model_management
        in_use = [m.model for m in mm.current_loaded_models if m.currently_used and m.model is not None]
        masks, found = SAM3_Detect.execute(self.model, picture[None].float() / 255, self.word, refine_iterations=1,
                                           individual_masks=True).args
        # making room for SAM can push the picture model off the card, and the render needs it again right away
        again = [m for m in in_use if m is not self.model and not m.is_dynamic()]
        if again:
            mm.load_models_gpu(again)
        h, w = picture.shape[:2]
        return [((r["x"] / w, r["y"] / h, (r["x"] + r["width"]) / w, (r["y"] + r["height"]) / h), mask.float().cpu())
                for r, mask in zip(found[0], masks)]


def preview(latent, latent_format):
    """The model's guess as pictures [b, h, w, rgb] of bytes, the way live previews are drawn. No VAE needed."""
    latent = latent_format.process_out(latent).float().cpu()
    if latent.ndim == 5:
        latent = latent[:, :, 0]
    if latent_format.latent_rgb_factors_reshape is not None:
        latent = latent_format.latent_rgb_factors_reshape(latent)
    rgb = torch.einsum("bchw,cr->brhw", latent, torch.tensor(latent_format.latent_rgb_factors))
    rgb = (rgb + torch.tensor(latent_format.latent_rgb_factors_bias)[None, :, None, None] + 1) / 2
    # early guesses run far past black and white: fit them back in, or dark clothes become one black patch
    flat = rgb.flatten(1)
    low = torch.quantile(flat, 0.01, dim=1).clamp(max=0)[:, None, None, None]
    high = torch.quantile(flat, 0.99, dim=1).clamp(min=1)[:, None, None, None]
    grow = max(1, round(1024 / max(rgb.shape[-2:])))
    rgb = F.interpolate((rgb - low) / (high - low), scale_factor=grow, mode="bicubic").clamp(0, 1)
    return (rgb * 255).byte().movedim(1, -1)


def tidy(mask):
    """Drop specks, fill pinholes. An arm cut off by someone in front is its own piece, so big pieces stay."""
    from scipy import ndimage

    pieces, count = ndimage.label(mask.numpy() > 0.5)
    if count == 0:
        return mask
    sizes = np.bincount(pieces.ravel())
    sizes[0] = 0
    body = (sizes >= sizes.max() * 0.02)[pieces]
    holes, _ = ndimage.label(~body)
    small = np.bincount(holes.ravel()) < body.sum() * 0.005
    small[0] = False
    return torch.from_numpy(body | small[holes]).float()


def pair_up(found, boxes):
    """(person, box) pairs with the best total overlap; both lists are rects in fractions."""
    from scipy.optimize import linear_sum_assignment

    if not found or not boxes:
        return []
    a, b = torch.tensor(found)[:, None], torch.tensor(boxes)[None]
    shared = (torch.minimum(a[..., 2:], b[..., 2:]) - torch.maximum(a[..., :2], b[..., :2])).clamp(min=0).prod(-1)
    overlap = shared / ((a[..., 2:] - a[..., :2]).prod(-1) + (b[..., 2:] - b[..., :2]).prod(-1) - shared)
    people, places = linear_sum_assignment(-overlap.numpy())
    return [(int(p), int(q)) for p, q in zip(people, places) if overlap[p, q] > 0.2]


def widen(covers):
    """Grow each body by one token for hair and loose clothes, but never onto another person."""
    out = {}
    for i, cover in covers.items():
        others = sum((c for j, c in covers.items() if j != i), torch.zeros_like(cover)).clamp(max=1)
        out[i] = torch.maximum(cover, F.max_pool2d(cover[None, None], 3, 1, 1)[0, 0] * (1 - others))
    return out


def look(latent, latent_format, boxes, grid, finder):
    """For each picture of the batch: {box: weight map [rows, cols]}."""
    people = [i for i, b in enumerate(boxes) if b.person]
    seen = []
    for picture in preview(latent, latent_format):
        found = finder(picture)
        pairs = pair_up([rect for rect, _ in found], [boxes[i].rect for i in people])
        seen.append(widen({people[q]: F.adaptive_avg_pool2d(tidy(found[p][1])[None, None], grid)[0, 0] for p, q in pairs}))
    return seen


# ---------------------------------------------------------------- one model pass
class Slice:
    """A block of picture tokens, or a run of prompt tokens, with a LoRA's weight for each."""

    def __init__(self, weight, start, grid=None, rect=None, stack=None):
        self.weight, self.start, self.grid, self.rect, self.stack = weight, start, grid, rect, stack

    def view(self, x):
        """These tokens of x [batch, tokens, channels], as a view: writing to it writes to x."""
        if self.stack is not None:
            x = x.unflatten(0, (-1, self.stack))
        if self.grid is None:
            return x[:, self.start:self.start + self.weight.shape[1]]
        top, bottom, left, right = self.rect
        rows, cols = self.grid
        return x[:, self.start:self.start + rows * cols].unflatten(1, (rows, cols))[:, top:bottom, left:right]

    def weight_like(self, target):
        return self.weight.reshape(self.weight.shape + (1,) * (target.ndim - self.weight.ndim))


class TokenLora(torch.nn.Module, comfy.ops.CombinedLinear):
    """Stands in for one linear layer during a model pass and adds the LoRAs to their tokens. A CombinedLinear, so
    ComfyUI keeps its fast path that runs the layer fused with the activation before it."""

    def __init__(self, layer, additions):
        torch.nn.Module.__init__(self)
        self.layer, self.additions = layer, additions

    def forward(self, x, *args, **kwargs):
        return self._add(self.layer(x, *args, **kwargs), x, lambda tokens: tokens.contiguous())

    def linear_input_act(self, x, input_act, act_weight=None, act_eps=0.0, residual=None, residual_scale=None):
        out = comfy.ops.linear_input_act(self.layer, x, input_act, act_weight, act_eps)
        out = self._add(out, x, lambda tokens: comfy.ops._eager_input_act(tokens, input_act, act_weight, act_eps))
        return comfy.ops._linear_residual(out, residual, residual_scale)

    def _add(self, out, x, prepare):
        ready = {}
        for add, slices in self.additions:
            target = out if add.start is None else out.narrow(-1, add.start, add.size)
            for piece in slices:
                if id(piece) not in ready:
                    ready[id(piece)] = prepare(piece.view(x))
                view = piece.view(target)
                view.addcmul_(add.adapter.h(ready[id(piece)], None).to(out.dtype), piece.weight_like(view))
        return out


class Walls:
    """Which tokens may not read each other. The prompt comes first, then the picture.

    caption_of [prompt tokens]: the number of the box a prompt token describes, 0 for the scene.
    reads [pictures, picture tokens, numbers]: true where a picture token may not read that description.
    read_by, the same shape: true where that description may not read the picture token.
    sealed: the scene's words may not read the descriptions, or they would pass them on to the whole picture.
    """

    def __init__(self, reads, read_by, caption_of, device, sealed):
        self.reads, self.read_by, self.caption_of, self.device, self.sealed = reads, read_by, caption_of, device, sealed
        self.size = reads.shape[1] + caption_of.shape[0]
        self._groups = self._bias = self._prompt_only = None

    def prompt_only(self):
        """The same walls for layers that only see the prompt."""
        if self._prompt_only is None:
            self._prompt_only = Walls(self.reads[:1, :0], self.read_by[:1, :0], self.caption_of, self.device, self.sealed)
        return self._prompt_only

    def groups(self, key_len):
        """Per picture: pairs of (tokens that read, the tokens they may read)."""
        if self._groups is None or self._groups[0] != key_len:
            tokens, count = self.reads.shape[1:]
            key_caption = torch.cat([self.caption_of, self.caption_of.new_full((tokens,), -1)])
            out = []
            for reads, read_by in zip(self.reads, self.read_by):
                # readers alike see alike: picture tokens by what they may not read, prompt tokens by box
                kind = torch.cat([-1 - self.caption_of, (reads.long() * 2 ** torch.arange(count)).sum(-1)])
                pairs = []
                for k in kind.unique().tolist():
                    visible = torch.ones(key_len, dtype=torch.bool)
                    head = visible[:self.size]
                    if k >= 0:
                        for n in range(count):
                            if k >> n & 1:
                                head[key_caption == n] = False
                    elif k == -1:
                        if self.sealed:
                            head[key_caption > 0] = False
                    else:
                        n = -1 - k
                        head[(key_caption > 0) & (key_caption != n)] = False
                        head[key_caption < 0] = ~read_by[:, n]
                    pairs.append((torch.nonzero(kind == k).flatten(), torch.nonzero(visible).flatten()))
                out.append(pairs)
            self._groups = key_len, [[(a.to(self.device), b.to(self.device)) for a, b in p] for p in out]
        return self._groups[1]

    def bias(self, key_len, dtype):
        """The same walls as an additive mask, for a pass that already has a mask."""
        if self._bias is None or self._bias.shape[-1] != key_len or self._bias.dtype != dtype:
            groups = self.groups(key_len)
            bias = torch.full((len(groups), self.size, key_len), -1e4, device=self.device, dtype=dtype)
            for n, pairs in enumerate(groups):
                for readers, keys in pairs:
                    bias[n, readers[:, None], keys] = 0
            self._bias = bias[:, None]
        return self._bias


def _guarded_attention(walls, before):
    def attend_with_walls(func, q, k, v, *args, **kwargs):
        def attend(q, k, v, *rest, **kw):
            return func(q, k, v, *rest, **kw) if before is None else before(func, q, k, v, *rest, **kw)

        axis = 1 if q.ndim == 3 else 2  # [batch, tokens, channels] or [batch, heads, tokens, channels]
        key_len, rules = k.shape[axis], walls
        if q.shape[axis] == len(walls.caption_of) == key_len and q.shape[0] <= 64:
            rules = walls.prompt_only()
        elif q.shape[axis] != walls.size or key_len < walls.size:
            return attend(q, k, v, *args, **kwargs)  # some other attention
        mask = kwargs.get("mask", args[1] if len(args) > 1 else None)
        if mask is not None:
            bias = rules.bias(key_len, q.dtype)
            if mask.dtype == torch.bool:
                mask = torch.zeros(mask.shape, device=mask.device, dtype=q.dtype).masked_fill(~mask, -1e4)
            if len(args) > 1:
                return attend(q, k, v, args[0], mask + bias, *args[2:], **kwargs)
            kwargs["mask"] = mask + bias
            return attend(q, k, v, *args, **kwargs)
        # a mask makes attention much slower: leaving out what a token may not read gives the same result
        groups, out = rules.groups(key_len), None
        for n, pairs in enumerate(groups):
            rows = slice(None) if len(groups) == 1 else slice(n, n + 1)
            for readers, keys in pairs:
                every = len(keys) == key_len
                part = attend(q[rows].index_select(axis, readers), k[rows] if every else k[rows].index_select(axis, keys),
                              v[rows] if every else v[rows].index_select(axis, keys), *args, **kwargs)
                if out is None:
                    out = part.new_empty(q.shape[0], q.shape[axis], part.shape[-1])
                out[rows].index_copy_(1, readers, part)
        return out

    return attend_with_walls


class Run:
    """Everything one set of boxes needs during sampling."""

    def __init__(self, boxes, width, height, loras, finder):
        self.boxes, self.width, self.height, self.finder = boxes, width, height, finder
        self.uses = [(i, loras[b.lora], b.strength) for i, b in enumerate(boxes) if b.lora]
        self.modules = list({id(lora): lora for _, lora, _ in self.uses}.values())
        self.active = True  # off while another prompt (a detailer, an inpaint) samples with this model
        self.handoff = None  # where a first sampler stopped early: (noise level, steps done, bodies)
        self.added = 0  # tokens the boxes put after the scene
        self.forget()

    def forget(self):
        self.found, self.looked, self._cache, self.done = None, set(), {}, 0

    @staticmethod
    def cells(x):
        return (x.shape[-2] + 1) // 2, (x.shape[-1] + 1) // 2  # one token is 2 x 2 latent pixels

    @staticmethod
    def step_of(sigma, schedule):
        """The number of the step that runs at this noise level, from 1."""
        return int((schedule.float().cpu() - float(sigma.max())).abs().argmin()) + 1

    @staticmethod
    def is_ours(guider):
        """True when a prompt of this run came from this node."""
        conds = getattr(guider, "conds", None)
        if not isinstance(conds, dict):
            return True
        return any(KEY in c or KEY in (c.get("model_conds") or {}) for group in conds.values() for c in group or [])

    def begin(self, sigmas):
        """A new picture, or the second sampler of one: it starts at the noise level where the first one stopped."""
        self.forget()
        first = float(sigmas[0]) if len(sigmas) else 0.0
        if self.handoff is not None and abs(self.handoff[0] - first) < 1e-4:
            _, self.done, self.found = self.handoff

    def end(self, sigmas):
        last = float(sigmas[-1]) if len(sigmas) else 0.0
        if last > 0:
            self.handoff = (last, self.done + len(sigmas) - 1, self.found)

    def sample(self, executor, guider, sigmas, *args, **kwargs):
        """Around one whole sampling run: room for the LoRAs before it, their copies freed after it."""
        self.active = self.is_ours(guider)
        if not self.active:  # these boxes were drawn for another picture
            try:
                return executor(guider, sigmas, *args, **kwargs)
            finally:
                self.active = True
        self.begin(sigmas)
        device = guider.model_patcher.load_device
        need = sum(lora.size() for lora in self.modules)
        if need and device.type != "cpu":  # ComfyUI doesn't count these LoRAs, so a small card needs to be asked
            mm = comfy.model_management
            mm.free_memory(need + 64 * 1024 * 1024, device, keep_loaded=[m for m in mm.current_loaded_models if m.currently_used])
        try:
            out = executor(guider, sigmas, *args, **kwargs)
            self.end(sigmas)
            return out
        finally:
            for lora in self.modules:
                lora.drop_copies()

    def after_step(self, args):
        """Sees the model's guess after each step; at a few of them, finds the people in it."""
        schedule = args["model_options"]["transformer_options"].get("sample_sigmas")
        if schedule is None or not self.active:
            return
        step, total = self.done + self.step_of(args["sigma"], schedule), self.done + len(schedule) - 1
        if step in self.looked or step >= total or step not in (SCAN_STEP, 2 * SCAN_STEP, 4 * SCAN_STEP):
            return
        if step > SCAN_STEP and step > total * 0.6:
            return
        self.looked.add(step)
        seen = look(args["denoised"], args["model"].latent_format, self.boxes, self.cells(args["denoised"]), self.finder)
        # someone found before and missed now keeps the earlier shape
        self.found = [{**old, **new} for old, new in zip(self.found or [{}] * len(seen), seen)]
        self._cache = {}
        people = [i for i, b in enumerate(self.boxes) if b.person]
        for f in self.found:
            lost = [str(self.boxes[i].number) for i in people if i not in f]
            said = f"found {len(people) - len(lost)} of {len(people)} bodies"
            print(f"{TAG} Step {step} of {total}: {said}" + (f", box {', '.join(lost)} stays a box." if lost else "."))

    @staticmethod
    def _fit(shape, rows, cols):
        """A body's shape at this picture size: LC Speed Boost starts small and grows."""
        if shape.shape == (rows, cols):
            return shape
        if shape.shape[0] >= rows and shape.shape[1] >= cols:
            return F.adaptive_avg_pool2d(shape[None, None], (rows, cols))[0, 0]
        return F.interpolate(shape[None, None], (rows, cols), mode="bilinear", align_corners=False)[0, 0].clamp(0, 1)

    def _maps(self, rows, cols, batch):
        """[pictures, box, rows, cols]; pictures is 1 when all are alike."""
        found = [f and {i: self._fit(m, rows, cols) for i, m in f.items()} for f in self.found or [None]]
        maps = torch.stack([share_out(self.boxes, self.width, self.height, rows, cols, f) for f in found])
        return maps.repeat(batch // len(maps), 1, 1, 1) if len(maps) > 1 and batch != len(maps) else maps

    def _plan(self, batch, rows, cols, text_len, spans, device, dtype, placing, together):
        key = (batch, rows, cols, text_len, spans, device, dtype, placing, together)
        if key in self._cache:
            return self._cache[key]
        weights, spans = self._maps(rows, cols, batch), spans or ()
        per_use = []
        for box, _, strength in self.uses:
            weight, picture, prompt = weights[:, box] * strength, [], []
            used = weight.abs().amax(0) > 1e-4
            down, across = (torch.nonzero(used.any(d)).flatten().tolist() for d in (1, 0))
            if down:  # the tightest block around the weight; cells in it that belong to others weigh 0
                rect = (down[0], down[-1] + 1, across[0], across[-1] + 1)
                picture = [(weight[:, rect[0]:rect[1], rect[2]:rect[3]].to(device=device, dtype=dtype)[..., None], rect)]
            if box < len(spans) and spans[box][1] > spans[box][0]:
                a, b = spans[box]
                prompt = [(torch.full((1, b - a, 1), strength, device=device, dtype=dtype), a)]
            text = [Slice(w, s) for w, s in prompt]
            per_use.append({
                "image": [Slice(w, 0, (rows, cols), rect) for w, rect in picture],
                "text": text,
                "stack": [Slice(w, s, stack=text_len) for w, s in prompt],
                "all": [Slice(w, text_len, (rows, cols), rect) for w, rect in picture] + text,
            })
        plan = per_use, None if together else self._walls(weights, spans, text_len, device, placing)
        if len(self._cache) >= 4:
            self._cache.clear()
        self._cache[key] = plan
        return plan

    def _walls(self, weights, spans, text_len, device, placing):
        """None when nothing is kept apart."""
        numbers = range(min(len(self.boxes), len(spans)))
        playing = [i for i in numbers if self.boxes[i].holds_ground]
        held = [i for i in numbers if placing or i in playing]
        if not held or not (placing or len(playing) > 1):
            return None
        rows, cols = weights.shape[2:]
        caption_of = torch.zeros(text_len, dtype=torch.long)
        kinds = torch.zeros(weights.shape[0], rows * cols, len(held) + 1, dtype=torch.uint8)
        areas = {}
        for n, i in enumerate(held, 1):
            caption_of[spans[i][0]:spans[i][1]] = n
            if i in playing:
                areas[n] = weights[:, i].flatten(1) > 0.5
            else:  # a plain object doesn't take its area from the person it sits on
                cover = box_cover(self.boxes[i], self.width, self.height, rows, cols)
                areas[n] = (cover.flatten() > 0.5).expand(weights.shape[0], -1)
        for n, area in areas.items():
            if placing:
                kinds[..., n][~area] = OUT_OF_PLACE
            if held[n - 1] in playing:
                for m, other in areas.items():
                    if m != n and held[m - 1] in playing:
                        kinds[..., n][other] = OTHER_PERSON
        read_by = torch.zeros_like(kinds, dtype=torch.bool)
        if placing:
            for n, area in areas.items():
                read_by[..., n] = ~area
        return Walls(kinds > 0, read_by, caption_of, device, placing)

    def model_pass(self, executor, x, timestep, context, *args, **kwargs):
        spans = kwargs.pop(KEY, None)
        if not self.active:
            return executor(x, timestep, context, *args, **kwargs)
        args = list(args)
        options = args[2] if len(args) > 2 else kwargs.get("transformer_options", {})
        sigma, schedule = options.get("sigmas"), options.get("sample_sigmas")
        placing, together = True, False
        if sigma is not None and schedule is not None:
            step = self.step_of(sigma, schedule)
            if step == 1 and self.looked and not self.done:
                self.forget()  # a new picture begins
            step += self.done
            placing = step <= math.ceil(PLACEMENT * (self.done + len(schedule) - 1) - 1e-6)
            together = step <= PLAN_STEPS
        per_use, walls = self._plan(x.shape[0], *self.cells(x), context.shape[1], spans, x.device, x.dtype, placing, together)
        if walls is not None or self.added:
            options = options.copy()
            options["lc_added_tokens"] = self.added
            if walls is not None:
                options["optimized_attention_override"] = _guarded_attention(walls, options.get("optimized_attention_override"))
            if len(args) > 2:
                args[2] = options
            else:
                kwargs["transformer_options"] = options
        per_layer = {}
        for (_, lora, _), slices in zip(self.uses, per_use):
            for path, adds in lora.layers.items():
                chosen = slices[reach(path)]
                if chosen:
                    per_layer.setdefault(path, []).extend((add, chosen) for add in adds)
        swapped = []
        try:
            for lora in self.modules:
                lora.attach(x.device)
            for path, additions in per_layer.items():
                parent_path, _, name = path.rpartition(".")
                parent = executor.class_obj.get_submodule(parent_path)
                swapped.append((parent, name, parent._modules[name]))
                parent._modules[name] = TokenLora(parent._modules[name], additions)
            return executor(x, timestep, context, *args, **kwargs)
        finally:
            for parent, name, original in reversed(swapped):
                parent._modules[name] = original
            for lora in self.modules:
                lora.detach()


def wrap_model(model, run):
    """A clone of the model that runs the boxes."""
    kinds = comfy.patcher_extension.WrappersMP
    model = model.clone()
    model.remove_wrappers_with_key(kinds.DIFFUSION_MODEL, KEY)
    model.remove_wrappers_with_key(kinds.SAMPLER_SAMPLE, KEY)
    model.add_wrapper_with_key(kinds.DIFFUSION_MODEL, KEY, lambda ex, *a, **k: run.model_pass(ex, *a, **k))
    model.add_wrapper_with_key(kinds.SAMPLER_SAMPLE, KEY, lambda ex, *a, **k: run.sample(ex, *a, **k))
    if run.finder is not None:
        def after_step(args):
            run.after_step(args)
            return args["denoised"]

        model.set_model_sampler_post_cfg_function(after_step)
    original = model.get_model_object("extra_conds")

    def extra_conds(**kwargs):
        out = original(**kwargs)
        if kwargs.get(KEY) is not None:
            out[KEY] = comfy.conds.CONDConstant(kwargs[KEY])
        return out

    model.add_object_patch("extra_conds", extra_conds)
    return model


# ---------------------------------------------------------------- the node
class LCKrea2BoxPrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL", {"tooltip": "A Krea 2 model. A LoRA for the whole picture (style, detail, turbo) goes on it before this node."}),
                "clip": ("CLIP", {"tooltip": "Krea 2's text encoder."}),
                "elements": ("ARRAY", {"tooltip": "The boxes from LC Bounding Boxes. Give each person a box, set it to character and "
                                                  "describe them there, trigger words included. Where boxes overlap, the later one is in front."}),
                "prompt": ("STRING", {"multiline": True, "dynamicPrompts": True, "default": "",
                                      "placeholder": "the scene: place, light, style, what they do together",
                                      "tooltip": "The scene, light, style and what the people do together. Who is in each box is written in the box."}),
                "follow": (["bodies", "boxes"], {"default": "bodies",
                           "tooltip": "bodies: SAM 3.1 finds each person two steps in, and their box follows the body's shape. The first "
                                      "use downloads SAM 3.1 (1.7 GB) to models/sam3, the same file the LC detailers use. "
                                      "boxes: the boxes stay as drawn."}),
                "lora_per_box": ("BOOLEAN", {"default": False, "label_on": "on", "label_off": "off",
                                 "tooltip": "on: pick a LoRA for each box below, and it only changes that box. "
                                            "off: the boxes work from their descriptions alone. Your picks are kept."}),
                "lora_rows": ("STRING", {"default": "[]", "multiline": True,
                                         "tooltip": "Internal: one row per box (on/lora/strength), kept by the node's own face."}),
            },
            "optional": {
                "width": ("INT", {"default": 0, "min": 0, "max": 16384, "step": 16, "tooltip": "0 = the boxes' canvas."}),
                "height": ("INT", {"default": 0, "min": 0, "max": 16384, "step": 16, "tooltip": "0 = the boxes' canvas."}),
            },
        }

    RETURN_TYPES = ("MODEL", "CONDITIONING", "INT", "INT", "STRING")
    RETURN_NAMES = ("model", "positive", "width", "height", "prompt")
    OUTPUT_TOOLTIPS = ("The model with each box kept to its place. Wire it to the sampler.",
                       "The scene and the people, encoded. Wire it to the sampler: this model needs this prompt.",
                       "Picture width, for the latent.", "Picture height, for the latent.", "The full prompt the model reads.")
    FUNCTION = "run"
    CATEGORY = "LC123/Krea 2"
    DESCRIPTION = ("Boxes for Krea 2. Draw and describe them in LC Bounding Boxes, write the scene here. Turn on LoRA per box to give "
                   "each box its own LoRA: two character LoRAs no longer blend into one face.")

    def run(self, model, clip, elements, prompt, follow="bodies", lora_per_box=False, lora_rows="[]", width=0, height=0):
        if not isinstance(model.model, comfy.model_base.Krea2):
            raise ValueError(f"{TAG} This node is for Krea 2, and this model is {type(model.model).__name__}.")
        boxes = read_boxes(elements, parse_rows(lora_rows) if lora_per_box else [])
        width, height = canvas_size(elements, width, height)
        text, spans = build_prompt(prompt, boxes)
        if not boxes:
            return {"ui": {"lc_info": ["No boxes: the prompt and the model go through unchanged."]},
                    "result": (model, clip.encode_from_tokens_scheduled(clip.tokenize(text)), width, height, text)}
        loras = load_loras(list(dict.fromkeys(b.lora for b in boxes if b.lora)), model)
        finder = None
        info = f"{sum(1 for b in boxes if b.lora)} of {len(boxes)} boxes have a LoRA." if lora_per_box else f"{len(boxes)} boxes, no LoRAs."
        if follow == "bodies" and any(b.person for b in boxes):
            try:
                path = sam_file()
            except OSError as e:  # no internet, or the download was cut short. Stop still stops the run
                info += " ⚠️ SAM 3.1 could not be downloaded: the boxes are used as drawn."
                print(f"{TAG} SAM 3.1 could not be downloaded ({e}): using the boxes as drawn. You can put {SAM_FILE} in models/sam3 yourself.")
            else:
                finder = BodyFinder(path)
        boxes_run = Run(boxes, width, height, loras, finder)
        boxes_run.added = added_tokens(clip, prompt, text)
        patched = wrap_model(model, boxes_run)
        shown = [{"name": b.name, "desc": b.desc, "type": b.kind, "x": b.rect[0], "y": b.rect[1], "w": b.rect[2] - b.rect[0],
                  "h": b.rect[3] - b.rect[1]} for b in boxes]
        return {"ui": {"lc_info": [info], "lc_boxes": [json.dumps(shown)]}, "result": (patched, encode(clip, text, spans), width, height, text)}


NODE_CLASS_MAPPINGS = {"LCKrea2BoxPrompt": LCKrea2BoxPrompt}
NODE_DISPLAY_NAME_MAPPINGS = {"LCKrea2BoxPrompt": "LC Krea2 Box Prompt 🔲"}
