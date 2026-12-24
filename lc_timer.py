"""LC Timer: times every run and scores the last one against the 5 before it. The timing happens in the browser
(web/lc_timer.js), including the time left while running; the class only puts the node in the menu. It has no sockets and never runs.

Peak VRAM is read here: while a run is going, a thread reads how much of the graphics card is in use, the same number
nvidia-smi shows (every program and all of ComfyUI's memory, which PyTorch's own counter misses). The browser starts it
when a run begins and a timer is on the canvas; it ends by itself when the queue is empty."""
import logging
import os
import threading
import time

_EVERY = 0.05  # seconds between readings
_IDLE = 3.0  # seconds without a run before the thread ends
_lock = threading.Lock()
_thread = None
_peaks = {}  # prompt id -> peak bytes, newest last
_total = 0


def _reader():
    """A function giving (used, total) bytes of the card ComfyUI runs on, or None when it can't be read."""
    import torch
    import comfy.model_management as mm

    dev = mm.get_torch_device()
    if getattr(dev, "type", "") != "cuda":
        return None
    try:
        import pynvml

        pynvml.nvmlInit()
        uuid = str(torch.cuda.get_device_properties(dev).uuid)
        card = pynvml.nvmlDeviceGetHandleByUUID(uuid if uuid.startswith("GPU-") else "GPU-" + uuid)

        def nvidia():  # version 2 leaves out what the driver keeps for itself, like nvidia-smi does
            m = pynvml.nvmlDeviceGetMemoryInfo(card, version=pynvml.nvmlMemory_v2)
            return m.used, m.total

        def older():
            m = pynvml.nvmlDeviceGetMemoryInfo(card)
            return m.used, m.total

        for read in (nvidia, older):
            try:
                read()
                return read
            except Exception as e:
                why = e
        raise RuntimeError(why)
    except Exception as e:
        if os.name == "nt":  # Windows only tells PyTorch about its own share, so there is no honest number to show
            logging.info(f"[LC Timer] peak VRAM not available: {e}")
            return None

    def other():
        free, total = torch.cuda.mem_get_info(dev)
        return total - free, total

    return other


def _running():
    """The id of the prompt ComfyUI is working on, or None."""
    from server import PromptServer

    try:
        for item in list(PromptServer.instance.prompt_queue.currently_running.values()):
            return item[1]
    except Exception:
        pass
    return None


def _watch():
    global _thread, _total
    try:
        read = _reader()
        seen = time.monotonic()
        while read:
            pid = _running()
            if pid is not None:
                seen = time.monotonic()
                used, total = read()
                with _lock:
                    _total = total
                    _peaks[pid] = max(_peaks.get(pid, 0), used)
                    while len(_peaks) > 50:
                        _peaks.pop(next(iter(_peaks)))
            with _lock:
                if time.monotonic() - seen > _IDLE:
                    _thread = None
                    return
            time.sleep(_EVERY)
    except Exception as e:
        logging.info(f"[LC Timer] peak VRAM stopped: {e}")
    with _lock:
        _thread = None


def _start():
    global _thread
    with _lock:
        if _thread is None:
            _thread = threading.Thread(target=_watch, name="lc-timer-vram", daemon=True)
            _thread.start()


def _peak(pid):
    with _lock:
        used = _peaks.get(pid)
        return {"peak": round(used / 2**30, 2), "total": round(_total / 2**30, 2)} if used else {}


try:
    from aiohttp import web
    from server import PromptServer

    @PromptServer.instance.routes.post("/lc123/timer/vram")
    async def _lc_timer_vram_start(request):
        _start()
        return web.json_response({})

    @PromptServer.instance.routes.get("/lc123/timer/vram")
    async def _lc_timer_vram_peak(request):
        return web.json_response(_peak(request.rel_url.query.get("id", "")))
except Exception as e:
    logging.info(f"[LC Timer] peak VRAM routes not added: {e}")


class LCTimer:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}

    RETURN_TYPES = ()
    FUNCTION = "noop"
    CATEGORY = "LC123/utils"
    DESCRIPTION = ("Times every run and scores the last one against the 5 before it: faster in green, slower in red. "
                   "The last 10 runs are listed on the node, newest first, and saved with the workflow. "
                   "Stopped runs and fully cached runs are left out. Right-click to clear the history."
                   " While a run is going it shows the time left: this workflow's average, or the sampler's pace when that is longer."
                   " Peak VRAM is the most the whole graphics card had in use during the run, other programs and models ComfyUI kept loaded included.")

    def noop(self):
        return ()


NODE_CLASS_MAPPINGS = {"LCTimer": LCTimer}
NODE_DISPLAY_NAME_MAPPINGS = {"LCTimer": "LC Timer ⏱️"}
