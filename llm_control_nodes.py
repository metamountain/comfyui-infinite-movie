"""LLM Load/Unload: load, unload or list the models of a local LLM server from the graph (opt-in, only what the user sets).

Backends:
* llama.cpp router (`llama-server --models-dir/--models-preset`):
  GET /models (data[].status.value), POST /models/load {"model"}, POST /models/unload {"model"}.
* Ollama: GET /api/ps (loaded), GET /api/tags (installed),
  POST /api/generate {"model", "keep_alive": 0} = unload, {"model", "keep_alive": "<keep>"} = load.
`auto` asks GET /models first (router), then GET /api/tags (Ollama).
The `passthrough` input/output only orders the node in the graph (e.g. unload before a FLUX render).
"""
from __future__ import annotations

import json
import time
import urllib.request

from comfy_api.latest import io

BACKENDS = ["auto", "llama.cpp router", "Ollama"]
ACTIONS = ["status", "load", "unload", "unload all"]


def _base(endpoint: str) -> str:
    """Server root without a trailing /v1 or slash."""
    e = (endpoint or "").strip().rstrip("/")
    return e[:-3] if e.endswith("/v1") else e


def _http(url: str, data=None, timeout: int = 30):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"},
                                 method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip() else {}


def _try(url: str, data=None, timeout: int = 5):
    try:
        return _http(url, data, timeout)
    except Exception:  # noqa: BLE001 - probing
        return None


def detect(base: str, backend: str) -> str:
    if backend != "auto":
        return backend
    r = _try(f"{base}/models")
    if isinstance(r, dict) and isinstance(r.get("data"), list) and any("status" in m for m in r["data"]):
        return "llama.cpp router"
    if isinstance(_try(f"{base}/api/tags"), dict):
        return "Ollama"
    raise RuntimeError(f"no llama.cpp router or Ollama answers at {base}")


def router_models(base: str) -> dict[str, str]:
    """{model id: status} of a llama.cpp router."""
    r = _http(f"{base}/models", timeout=10)
    return {str(m.get("id")): str((m.get("status") or {}).get("value") or "?") for m in r.get("data") or []}


def ollama_models(base: str) -> dict[str, str]:
    """{model name: loaded/unloaded} of Ollama."""
    tags = _http(f"{base}/api/tags", timeout=10).get("models") or []
    ps = {m.get("name") for m in (_http(f"{base}/api/ps", timeout=10).get("models") or [])}
    out = {str(m.get("name")): "loaded" if m.get("name") in ps else "unloaded" for m in tags}
    out.update({str(n): "loaded" for n in ps if n not in out})
    return out


def _wait(list_fn, base: str, mid: str, want: str, timeout: int) -> str:
    """Poll until mid reaches `want`; a model that vanished from the list counts as unloaded."""
    t0 = time.time()
    while True:
        st = list_fn(base).get(mid, "unloaded" if want == "unloaded" else "?")
        if st == want or time.time() - t0 > timeout:
            return st
        time.sleep(2)


def _unload_wait(kind: str, list_fn, base: str, mid: str, timeout: int) -> None:
    """Unload mid and wait; raises when it is still not unloaded after `timeout` (never a silent success)."""
    _unload(kind, base, mid)
    st = _wait(list_fn, base, mid, "unloaded", timeout)
    if st != "unloaded":
        raise RuntimeError(f"{mid} did not unload within {timeout}s (status: {st})")


def run(endpoint: str, backend: str, action: str, model: str, keep_alive: str = "30m", timeout: int = 300) -> str:
    base = _base(endpoint)
    kind = detect(base, backend)
    list_fn = router_models if kind == "llama.cpp router" else ollama_models
    models = list_fn(base)
    model = (model or "").strip()
    if kind == "Ollama" and model and model not in models and f"{model}:latest" in models:
        model = f"{model}:latest"   # Ollama accepts the short name; the lists use the tagged one
    if action == "status":
        pass
    elif action == "unload all" or (action == "unload" and not model):
        failed = []
        for mid in [m for m, s in models.items() if s not in ("unloaded", "?")]:
            try:
                _unload_wait(kind, list_fn, base, mid, timeout)
            except Exception as e:  # noqa: BLE001 - try the others, report all at the end
                failed.append(str(e))
        if failed:
            raise RuntimeError("; ".join(failed))
    elif action == "unload":
        _unload_wait(kind, list_fn, base, model, timeout)
    elif action == "load":
        if not model:
            raise ValueError("load needs a model id (see the status output)")
        if kind == "llama.cpp router":
            _http(f"{base}/models/load", {"model": model}, timeout=60)
        else:
            _http(f"{base}/api/generate", {"model": model, "keep_alive": keep_alive or "30m"}, timeout=timeout)
        st = _wait(list_fn, base, model, "loaded", timeout)
        if st != "loaded":
            raise RuntimeError(f"{model} did not load within {timeout}s (status: {st})")
    models = list_fn(base)
    return f"{kind} @ {base}\n" + ("\n".join(f"{s:>9}  {m}" for m, s in sorted(models.items())) or "(no models)")


def _unload(kind: str, base: str, mid: str) -> None:
    if kind == "llama.cpp router":
        _http(f"{base}/models/unload", {"model": mid}, timeout=60)
    else:
        _http(f"{base}/api/generate", {"model": mid, "keep_alive": 0}, timeout=60)


CONTROL_TIMEOUT_S = 60   # a button must not hang for minutes (the graph node keeps the long default)


def control(data: dict) -> dict:
    """POST /infinite_movie/llm_control body {endpoint, model, action}: acts at once on the endpoint
    (no queue). action is "load" or "unload" only; never raises. message says what happened,
    status holds the full model list."""
    data = data or {}
    endpoint = str(data.get("endpoint") or "")
    model = str(data.get("model") or "").strip()
    action = str(data.get("action") or "")
    if action not in ("load", "unload"):
        return {"ok": False, "message": "bad action"}
    try:
        text = run(endpoint, "auto", action, model, timeout=CONTROL_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": str(e)}
    if action == "load":
        message = f"loaded {model}"
    else:
        message = f"unloaded {model}" if model else "all models unloaded"
    return {"ok": True, "message": message, "status": text}


class InfiniteMovieLLMLoadUnload(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieLLMLoadUnload",
            display_name="LLM Load/Unload",
            category="Infinite Movie/0 Setup",
            is_output_node=True,
            search_aliases=["llm", "unload", "load", "router", "llama.cpp", "ollama", "vram", "free gpu"],
            description="Loads or unloads a model on a local LLM server (llama.cpp router or "
                        "Ollama) so the GPU is free for image or video models. Runs on every queue. Chain it "
                        "through `passthrough` to set when it runs. The server itself keeps running.",
            inputs=[
                io.String.Input("endpoint", default="http://127.0.0.1:8080",
                                tooltip="Server root, /v1 is cut off. llama.cpp router http://127.0.0.1:8080, "
                                        "Ollama http://127.0.0.1:11434."),
                io.Combo.Input("backend", options=BACKENDS, default="auto",
                               tooltip="auto = ask the server which kind it is."),
                io.Combo.Input("action", options=ACTIONS, default="unload all",
                               tooltip="status = only list. load = load `model`. unload = unload `model` "
                                       "(empty = all loaded). unload all = every loaded model."),
                io.String.Input("model", default="",
                                tooltip="Model id as listed by `status`, e.g. qwen27-iq4-229k or qwen2.5vl:7b."),
                io.String.Input("keep_alive", advanced=True, default="30m",
                                tooltip="Ollama only: how long a loaded model stays in memory."),
                io.Int.Input("timeout", advanced=True, default=300, min=10, max=1800,
                             tooltip="Seconds to wait until the model is loaded or unloaded."),
                io.AnyType.Input("passthrough", optional=True,
                                 tooltip="Any value; passed on unchanged so the node runs before what uses it."),
            ],
            outputs=[
                io.String.Output("status", tooltip="Server kind, address and every model with its status."),
                io.AnyType.Output("passthrough", tooltip="The passthrough input, unchanged."),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, **kwargs):
        return time.time()  # the server state changes outside ComfyUI: run on every queue

    @classmethod
    def execute(cls, endpoint, backend, action, model, keep_alive="30m", timeout=300, passthrough=None):
        text = run(endpoint, backend, action, model, keep_alive, timeout)
        print(f"[LLM Load/Unload] {action}: {text.splitlines()[0]}")
        return io.NodeOutput(text, passthrough, ui={"text": [text]})


LLM_CONTROL_NODE_LIST = [InfiniteMovieLLMLoadUnload]


def _register_route():
    """POST /infinite_movie/llm_control -> control (only from this computer: the server would otherwise
    load/unload models on any URL for anyone on the network)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from .settings_nodes import _own_addresses

        @PromptServer.instance.routes.post("/infinite_movie/llm_control")
        async def _control(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"ok": False, "message": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            return web.json_response(await asyncio.to_thread(control, data))
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieLLMControl] llm_control route not registered: {e}")


_register_route()
