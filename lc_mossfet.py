"""(Down)load MOSSFET VAE: the full MOSSFET decoder for MOSS Image. The Optimizer's VAE picker loads it through here too.

Loader adapted from comfyui_mossfet.py by wertz6969 (Apache-2.0, https://huggingface.co/wertz6969/MOSSFET).
License text: https://www.apache.org/licenses/LICENSE-2.0
Changes: detection by the file's own keys, first-use download, the LC node, use from the LC Model Optimizer.

MOSSFET is the FLUX.2 encoder with a deeper decoder: 50 residual blocks where ComfyUI builds 12, so the stock Load VAE
drops 38 of them. Here the stock VAE is built first (its packing, tiling and memory handling stay ComfyUI's) and the
extra blocks are added behind the last one of each stage.
"""

from __future__ import annotations

import os
import re

import folder_paths

REPO = "wertz6969/MOSSFET"
FILE = "mossfet.safetensors"
V2 = "mossfet_v2.safetensors"
SIZES = {FILE: 933561588, V2: 933561596}  # the ones this node downloads
_RESNET = re.compile(r"decoder\.up_blocks\.([0-3])\.resnets\.(0|[1-9][0-9]*)\.(.+)")
_BASE_DEPTH = 3
_MIN_DEPTHS = (23, 13, 9, 5)  # blocks per stage in both releases


def is_mossfet(path):
    """True when the file has more decoder blocks than a FLUX.2 VAE. Reads the header only."""
    if not path.lower().endswith(".safetensors"):
        return False
    try:
        from safetensors import safe_open

        with safe_open(path, "pt") as f:
            return any(m and int(m[2]) >= _BASE_DEPTH for m in map(_RESNET.fullmatch, f.keys()))
    except Exception:
        return False


def _split(sd):
    """(the stock FLUX.2 part in ComfyUI's names, the extra blocks per stage, blocks per stage)"""
    from comfy import diffusers_convert

    base, extra, seen = {}, [{} for _ in _MIN_DEPTHS], [set() for _ in _MIN_DEPTHS]
    for key, tensor in sd.items():
        m = _RESNET.fullmatch(key)
        if m:
            stage, block = int(m[1]), int(m[2])
            seen[stage].add(block)
            if block >= _BASE_DEPTH:
                extra[stage][f"{block - _BASE_DEPTH}.{m[3]}"] = tensor
                continue
        base[key] = tensor
    depths = [len(s) for s in seen]
    if any(s != set(range(len(s))) or len(s) < low for s, low in zip(seen, _MIN_DEPTHS)):
        raise ValueError(f"[LC] This MOSSFET VAE is incomplete (decoder blocks {depths}, expected at least {list(_MIN_DEPTHS)}). "
                         "Delete the file and download it again.")
    return diffusers_convert.convert_vae_state_dict(base), extra, depths


def load_mossfet(path):
    import comfy.sd
    import comfy.utils
    from comfy import model_management
    from comfy.ldm.modules.diffusionmodules.model import ResnetBlock
    from torch import nn

    class Tail(nn.ModuleList):
        """The last stock block, then every extra one: ComfyUI's decoder only calls three slots per stage."""

        @property
        def out_channels(self):
            return self[-1].out_channels

        def forward(self, x, *args, **kwargs):
            for block in self:
                x = block(x, *args, **kwargs)
            return x

    base, extra, depths = _split(comfy.utils.load_torch_file(path))
    vae = comfy.sd.VAE(sd=base)
    vae.throw_exception_if_invalid()
    if vae.get_sd().keys() != base.keys():
        raise ValueError(f"[LC] {os.path.basename(path)} is not a complete MOSSFET VAE. Delete the file and download it again.")
    for level, state, depth in zip(reversed(vae.first_stage_model.decoder.up), extra, depths, strict=True):
        if len(level.block) != _BASE_DEPTH:
            raise RuntimeError("[LC] This ComfyUI builds the FLUX.2 decoder differently, so MOSSFET can't load. Use flux2-vae and "
                               "report it to LC123.")
        last = level.block[-1]
        blocks = nn.ModuleList(ResnetBlock(in_channels=last.out_channels, temb_channels=0, fused_norm=last.fused_norm)
                               for _ in range(depth - _BASE_DEPTH)).to(vae.vae_dtype)
        model_management.archive_model_dtypes(blocks)
        blocks.load_state_dict(state, strict=True, assign=vae.patcher.is_dynamic())
        level.block[-1] = Tail([last, *blocks]).eval()
    vae.size = vae.patcher.size = model_management.module_size(vae.first_stage_model)
    vae.patcher.cached_patcher_init = (_reload, (path,))
    print(f"[LC] MOSSFET VAE loaded in full: {sum(depths)} decoder blocks.")
    return vae


def _reload(path, disable_dynamic=False):
    return load_mossfet(path).patcher


def _base(name):
    return os.path.basename(name.replace("\\", "/"))


def _files():
    """v1, then v2 (both download when missing), then any other MOSSFET file in models/vae."""
    return [*SIZES] + [n for n in folder_paths.get_filename_list("vae")
                     if "mossfet" in _base(n).lower() and n.lower().endswith(".safetensors") and _base(n) not in SIZES]


def _ensure(name):
    path = folder_paths.get_full_path("vae", name)
    if path:
        return path
    for n in folder_paths.get_filename_list("vae"):  # moved into a subfolder
        if _base(n) == _base(name):
            return folder_paths.get_full_path_or_raise("vae", n)
    if name not in SIZES:
        raise FileNotFoundError(f"[LC] {name} isn't in models/vae.")
    from .lc_first_download import download, hf_url

    dest = download(hf_url(REPO, name), os.path.join(folder_paths.get_folder_paths("vae")[0], name), "MOSSFET VAE", "0.93 GB")
    folder_paths.filename_list_cache.pop("vae", None)
    if os.path.getsize(dest) != SIZES[name]:
        raise RuntimeError(f"[LC] {name} downloaded but is not the expected file. Delete it and try again.")
    return dest


class LCMossfetVAELoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"vae_name": (_files(), {
            "default": FILE,
            "tooltip": "mossfet.safetensors is v1, the blind-tested one. mossfet_v2.safetensors is the author's newer "
                       "version. Looks in models/vae and its subfolders."})}}

    RETURN_TYPES = ("VAE",)
    RETURN_NAMES = ("vae",)
    FUNCTION = "load"
    CATEGORY = "LC123/loaders"
    DESCRIPTION = ("Loads the MOSSFET VAE for MOSS Image with its whole decoder: the same picture, crisper, with better skin. "
                   "ComfyUI's own Load VAE skips 38 of its blocks.\nMissing file: downloads on the first run (0.93 GB).")

    def load(self, vae_name):
        path = _ensure(vae_name)
        if not is_mossfet(path):
            raise ValueError(f"[LC] {vae_name} is not a MOSSFET VAE. Use Load VAE for it.")
        return (load_mossfet(path),)


NODE_CLASS_MAPPINGS = {"LCMossfetVAELoader": LCMossfetVAELoader}
NODE_DISPLAY_NAME_MAPPINGS = {"LCMossfetVAELoader": "(Down)load MOSSFET VAE"}
