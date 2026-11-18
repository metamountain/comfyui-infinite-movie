"""Infinite Movie · LLM + Story Prompts (2026-11-11, user: "node for a local LLM, the small ones are no good for
complex prompts"; 213, user: "rebuso is only serves as llm - extract the prompt part and give it a new name";
214B, user: "use the same node for pipeline configuration and ordinary LLM calls"):
TWO nodes: the connection (which also answers ordinary questions) and the prompts.

- InfiniteMovieLLM: the LLM CONNECTION (provider, endpoint, model, api_key_env, thinking, temperature,
  timeout, free_vram). Plugs into Settings › `LLM`: connected, the Auto Prompts write their prompt (still per
  image pair: JSON description, then the shot text) with a vision LLM on a server instead of the small model
  ComfyUI loads itself. `provider` fills endpoint/model/key name with the usual defaults (local server, Ollama,
  LM Studio, OpenAI, Gemini, OpenRouter); all of them speak the OpenAI chat API. The API key is never stored in
  the workflow: only the NAME of an environment variable.
  The same node also answers ORDINARY questions (214B): an optional image, a prompt and a system prompt go in,
  the answer comes out as a plain STRING (output `answer`, index 1). The system prompt defaults to the
  universal "You are a helpful assistant." - type your own instructions into it. Empty prompt and no image = no
  call, so a config-only node in the film chain never touches the network.
- InfiniteMovieStoryPrompts: the PROMPT part (story, storyboard_instruction, instruction). Feeds the Writer
  (storyboard) or Settings › `prompts` (film chain). Nothing here starts, stops or unloads another program.
"""

from __future__ import annotations

import base64
import io as _io
import json
import os
import re
import urllib.request

from comfy_api.latest import io

from .settings_nodes import STORY_MODE, STORY_PROMPTS

THINKING = ["off", "low", "medium", "high"]

# provider -> endpoint, model, api_key_env, local (local = OpenAI-compatible server that takes chat_template_kwargs
# for thinking and a seed; cloud APIs reject unknown fields). Ports are the programs' documented defaults.
PROVIDERS = {
    "local server (llama.cpp, vLLM)": {"endpoint": "http://127.0.0.1:8080/v1", "model": "", "api_key_env": "",
                                       "local": True},
    "Ollama": {"endpoint": "http://127.0.0.1:11434/v1", "model": "", "api_key_env": "", "local": True},
    "LM Studio": {"endpoint": "http://127.0.0.1:1234/v1", "model": "", "api_key_env": "", "local": True},
    "OpenAI": {"endpoint": "https://api.openai.com/v1", "model": "gpt-4o", "api_key_env": "OPENAI_API_KEY", "local": False},
    "Gemini": {"endpoint": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.5-flash",
               "api_key_env": "GEMINI_API_KEY", "local": False},
    "OpenRouter": {"endpoint": "https://openrouter.ai/api/v1", "model": "", "api_key_env": "OPENROUTER_API_KEY",
                   "local": False},
    "custom": {"endpoint": "", "model": "", "api_key_env": "", "local": True},
}

LLM_SYSTEM = (
    "You write the prompt for one short video shot: image 1 is its first frame, image 2 its last frame. Write exactly "
    "ONE flowing sentence in present tense, max {words} words, that names the start state (what the scene looks like "
    "in the first frame), describes the gradual shift - motion, light, weather, season, materials, atmosphere - and "
    "arrives at the end state of the last frame, so a video model can animate the transition smoothly. "
    "Describe only what is there and what happens, in positive words (never 'no', 'not', 'none', 'without'). "
    "Never mention images, frames or the camera.")


def _endpoint(cfg: dict) -> str:
    return str(cfg.get("endpoint") or "").strip().rstrip("/")


def _request(cfg: dict, path: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    url = _endpoint(cfg) + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    env = str(cfg.get("api_key_env") or "").strip()
    key = os.environ.get(env, "").strip() if env else ""
    if env and not key:
        raise RuntimeError(f"LLM: environment variable {env} is not set - set it to your API key and restart "
                           f"ComfyUI (the key itself is never stored in the workflow).")
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"LLM: {url} answered {e.code}: {body}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"LLM: {url} not reachable ({e}). Is the server running?") from None


def pick_model(listing: dict) -> str:
    """Model id from GET /models: the loaded one, else a preset, else the first that did not fail.

    A llama.cpp router lists its presets next to every model in its HF cache; the cache ids (org/Repo:QUANT) are
    tried before the presets and can be unloadable, so they are skipped unless nothing else is left.
    """
    data = listing.get("data") or listing.get("models") or []
    rows = []
    for m in data:
        if not isinstance(m, dict):
            continue
        mid = m.get("id") or m.get("model") or m.get("name")
        if not mid:
            continue
        st = m.get("status")
        if isinstance(st, dict):
            status, failed = str(st.get("value", "")).lower(), bool(st.get("failed"))
        else:
            status, failed = str(st or "").lower(), False
        if failed:
            continue
        rows.append((mid, status, str(m.get("source") or "").lower()))
    for mid, status, _src in rows:
        if status == "loaded":
            return mid
    for mid, _status, src in rows:
        if src == "preset":
            return mid
    return rows[0][0] if rows else ""


def resolve_model(cfg: dict) -> str:
    m = str(cfg.get("model") or "").strip()
    if not m and not cfg.get("local", True):
        raise RuntimeError("LLM: enter a vision model id in the LLM node's model field (cloud APIs list many models).")
    return m or pick_model(_request(cfg, "/models", timeout=15))


def image_urls(images, long_side: int = 1024) -> list[str]:
    """IMAGE batch [B,H,W,3] or a list of file paths -> data URLs (JPEG, long side <= long_side)."""
    if images is None:
        return []
    import numpy as np
    from PIL import Image
    out = []
    for frame in images:
        if isinstance(frame, str):
            im = Image.open(frame).convert("RGB")
        else:
            im = Image.fromarray((frame.clamp(0, 1).cpu().numpy() * 255 + 0.5).astype(np.uint8))
        k = long_side / max(im.size)
        if k < 1:
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        buf = _io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        out.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"))
    return out


def build_payload(cfg: dict, model: str, system: str, text: str, urls: list[str], max_tokens: int,
                  temperature: float, seed: int) -> dict:
    """Chat-completions request (pure, testable). Thinking via chat_template_kwargs (llama.cpp / vLLM chat templates);
    servers without it ignore the field. Thinking gets extra token budget on top of the answer."""
    # an empty text part is rejected by some APIs (OpenAI) - an image-only question sends image parts only
    content = ([{"type": "text", "text": text}] if text else []) + [{"type": "image_url", "image_url": {"url": u}} for u in urls]
    think = str(cfg.get("thinking") or "off")
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "max_tokens": int(max_tokens) + (0 if think == "off" else 4096),
        "temperature": float(cfg.get("temperature", temperature) if temperature >= 0.5 else temperature),
        "stream": False,
    }
    if cfg.get("local", True):   # cloud APIs reject unknown fields; thinking there is the model's own business
        payload["seed"] = int(seed)
        payload["chat_template_kwargs"] = ({"enable_thinking": False} if think == "off" else {"reasoning_effort": think})
    else:
        payload["max_tokens"] = int(max_tokens)
    return payload


def answer_text(resp: dict) -> str:
    try:
        msg = resp["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"LLM: unexpected answer {str(resp)[:300]}") from None
    text = msg.get("content") or ""
    if isinstance(text, list):   # some servers return content parts
        text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
    _, sep, rest = text.partition("</think>")
    text = re.sub(r"<think>.*", "", rest if sep else text, flags=re.S).strip()
    if not text and msg.get("reasoning_content"):
        raise RuntimeError("LLM: the model only thought and gave no answer - raise max tokens or set thinking off.")
    return text


def llm_gen(cfg: dict, text: str, images, system: str, max_length: int, temperature: float, seed: int) -> str:
    """Same signature as autoprompt._gen (clip -> cfg). The describe pass (temperature 0.2) keeps its low temperature,
    the story pass uses the node's temperature."""
    if cfg.get("free_vram", True):
        try:   # ComfyUI's own models off the GPU, so the LLM server has room (own process only)
            import comfy.model_management as mm
            mm.unload_all_models()
            mm.soft_empty_cache()
        except Exception:  # noqa: BLE001
            pass
    model = cfg.get("_model") or resolve_model(cfg)
    cfg["_model"] = model
    payload = build_payload(cfg, model, system, text, image_urls(images), max_length, temperature, seed)
    return answer_text(_request(cfg, "/chat/completions", payload, timeout=float(cfg.get("timeout", 180))))


llm_gen.needs_images = True


# ---------------------------------------------------------------------------
# Story mode (user 2026-11-11: "story mode as a switch, the red thread also as system prompt"):
# pass 1 = storyboard: the LLM sees ALL images of the film in order and writes the arc + one beat per shot (cached per
# film), pass 2 = per shot as before (image pair), with the arc and its beat as context. The red thread (`story`)
# goes into the system prompt of every call.
STORYBOARD_SYSTEM = (
    "You plan a short film made of video shots. You get all key images in film order; shot k runs from image k to "
    "image k+1. Write a coherent story arc across all shots: a clear progression, variety, and a meaningful "
    "build-up, matching what the images show. Each shot field is ONE sentence saying what HAPPENS during that shot - "
    "the change from its start image to its end image - not what one image shows. Answer ONLY with this JSON:\n"
    "{schema}\nPositive words only, never mention images or frames.")


def _shot_to(k: int, total: int, cuts=(), opens=()) -> str:
    """Where shot k goes: 'image k+2'; a cut row is not filmed - only a hard scene change to the next image;
    an open film (cut row with prompt) runs to an open end, then a hard cut."""
    nxt = f"image {(k + 1) % total + 1}"
    if k in opens:
        return f"an open end (no end image), then a hard cut to {nxt}"
    return f"{nxt} as a hard cut (not filmed, the scene changes)" if k in cuts else nxt


def storyboard_schema(n: int, total: int | None = None, cuts=(), opens=()) -> str:
    """Fixed JSON template with one named field per shot (a list made the 27B model put all beats into one string)."""
    # Each placeholder names its transition: with plain "<one sentence>" the 27B model described image k instead of
    # image k -> k+1 (beats shifted by one, test 2026-11-11).
    total = total or n
    fields = ", ".join(f'"shot_{k + 1}": "<what happens from image {k + 1} to {_shot_to(k, total, cuts, opens)}>"'
                       for k in range(n))
    return '{"arc": "<2-3 sentences>", ' + fields + "}"


def storyboard_system(text, n: int, total: int, loop: bool, cuts=(), opens=()) -> str:
    """Storyboard system prompt from the (editable) text: the default text is loop-free; the loop note is filled
    into a {loop} placeholder (edited texts) or appended when loop is set. Without {schema} the JSON template is
    appended, so an edited text can never break the parsing."""
    text = str(text or "").strip() or STORYBOARD_SYSTEM
    schema = storyboard_schema(n, total, cuts, opens)
    if "{loop}" in text:
        text = text.replace("{loop}", ", the last shot returns to image 1" if loop else "")
    elif loop:
        text += " The film is a loop: the last shot returns to image 1."
    if "{schema}" in text:
        return text.replace("{schema}", schema)
    return f"{text}\nAnswer ONLY with this JSON:\n{schema}"


def red_thread(system: str, story: str) -> str:
    story = str(story or "").strip()
    return f"{system}\n\nThe whole film follows this red thread: {story}" if story else system


def parse_storyboard(text: str, n: int):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    d = None
    m = re.search(r"\{.*\}", text, flags=re.S)
    if m:
        try:
            d = json.loads(m.group(0))
        except json.JSONDecodeError:
            d = None
    if not isinstance(d, dict):
        # a cut-off or dirty answer (missing final brace) is repaired before giving up
        from . import story_writer   # lazy: story_writer imports this module lazily too
        repaired = story_writer.repair_json_object(text)
        if repaired is None:
            return None
        try:
            d = json.loads(repaired)
        except json.JSONDecodeError:
            return None
    shots = [str(d.get(f"shot_{k + 1}") or "").strip() for k in range(n)]
    if not all(shots):   # also accept the list form
        shots = [str(x).strip() for x in (d.get("shots") or []) if str(x).strip()]
    if len(shots) < n:
        return None
    return {"arc": str(d.get("arc") or "").strip(), "shots": shots[:n]}


def storyboard(cfg: dict, files: list, loop: bool, story: str, seed: int = 0, cache_dir=None, ask=None,
               cuts=(), opens=()):
    """Arc + one beat per shot for the whole film, cached by images (path, size, mtime) + red thread + model.
    ask(cfg, text, files, system, max_tokens) is swappable for tests."""
    import hashlib
    import os
    n = len(files) if loop else len(files) - 1
    if n < 1:
        return None
    stat = [(f, os.path.getsize(f), int(os.path.getmtime(f))) for f in files]
    cuts = sorted(int(k) for k in cuts or ())   # shots replaced by a hard cut (Director storyboard cut)
    opens = sorted(int(k) for k in opens or ())   # open films (cut rows with a prompt)
    key = hashlib.sha1(json.dumps([stat, loop, cuts, opens, str(story or ""), cfg.get("model"), _endpoint(cfg),
                                   str(cfg.get("storyboard_instruction") or "")]).encode()).hexdigest()[:16]
    if cache_dir is None:
        try:
            import folder_paths
            cache_dir = folder_paths.get_temp_directory()
        except Exception:  # noqa: BLE001
            import tempfile
            cache_dir = tempfile.gettempdir()
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"im_storyboard_{key}.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            sb = json.load(f)
        announce_storyboard(sb, cached=True)
        return sb
    system = red_thread(storyboard_system(cfg.get("storyboard_instruction"), n, len(files), loop, cuts, opens), story)
    lines = "\n".join(f"Shot {k + 1}: image {k + 1} -> {_shot_to(k, len(files), cuts, opens)}" for k in range(n))
    ask = ask or (lambda c, t, fs, sy, mt: llm_gen(c, t, fs, sy, mt, 0.7, seed))
    raw = ask(cfg, f"{len(files)} key images in film order.\n{lines}\nJSON:", files, system, 250 * n + 300)
    sb = parse_storyboard(raw, n)
    if not sb:
        print(f"[InfiniteMovieLLM] storyboard unusable (need {n} beats), shots are written from their pairs only:\n"
              f"{str(raw)[:600]}")
    if sb:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sb, f, ensure_ascii=False, indent=1)
        print(f"[InfiniteMovieLLM] storyboard: {sb['arc']}\n" + "\n".join(f"  {k + 1}. {b}" for k, b in enumerate(sb["shots"])))
    announce_storyboard(sb, raw=None if sb else str(raw)[:600])
    return sb


def storyboard_text(sb, raw=None) -> str:
    """Plan as plain text for the LLM node (user: "can't see the result of the plan")."""
    if not sb:
        return "Plan failed - shots are written from their image pairs only.\nLLM answer:\n" + str(raw or "")
    return f"Arc: {sb['arc']}\n\n" + "\n".join(f"Shot {k + 1}: {b}" for k, b in enumerate(sb["shots"]))


def announce_storyboard(sb, cached: bool = False, raw=None):
    """Send the plan to the browser (event infinite_movie.storyboard), shown in the LLM node."""
    from .media import send_ui
    send_ui("infinite_movie.storyboard", {"text": storyboard_text(sb, raw), "cached": bool(cached)})


def shot_context(sb, k: int) -> str:
    if not sb or not (0 <= k < len(sb.get("shots", []))):
        return ""
    return (f"\nStory of the whole film: {sb['arc']}\nThis shot ({k + 1} of {len(sb['shots'])}) must show this "
            f"change: {sb['shots'][k]}")


def llm_label(cfg: dict) -> str:
    """'LLM <model>' for the log - the model that actually answers (resolved once and cached in cfg)."""
    if not cfg.get("_model"):
        try:
            cfg["_model"] = resolve_model(cfg)
        except RuntimeError:
            pass
    return f"LLM {cfg.get('_model') or str(cfg.get('model') or '').strip() or '(server default)'}"


# default role for ordinary questions asked through the LLM node (214B)
UNIVERSAL_SYSTEM = "You are a helpful assistant."


class InfiniteMovieLLM(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieLLM",
            display_name="LLM Infinite",
            category="Infinite Movie/0 Setup",
            search_aliases=["infinite movie", "llm", "openai", "ollama", "lm studio", "gemini", "openrouter",
                            "local llm", "vision", "prompt model", "server", "ask", "chat", "answer",
                            "normal llm"],
            description="The LLM connection: provider, endpoint, model, key name, thinking, temperature, timeout. "
                        "Plug `LLM` into Settings › `LLM`: a bigger vision LLM (local server, Ollama, LM Studio "
                        "or a cloud API) writes the shot prompts instead of the small prompt model. The prompts "
                        "themselves live in the Story Prompts node. Unplugged or bypassed = off. The same node "
                        "also answers ordinary questions: an optional image, a prompt and a system prompt go in, "
                        "the answer comes out as a plain STRING (`answer`). Empty prompt and no image = no call.",
            inputs=[
                io.Combo.Input("provider", options=list(PROVIDERS), default=next(iter(PROVIDERS)),
                               tooltip="Fills endpoint, model and api_key_env with the usual values; change them "
                                       "freely afterwards. All providers speak the OpenAI chat API."),
                io.String.Input("endpoint", default=PROVIDERS[next(iter(PROVIDERS))]["endpoint"],
                                tooltip="Base URL of the OpenAI-compatible API, always ending in /v1. Defaults: "
                                        "llama.cpp http://127.0.0.1:8080/v1, vLLM http://127.0.0.1:8000/v1, Ollama "
                                        "http://127.0.0.1:11434/v1, LM Studio http://127.0.0.1:1234/v1. Another "
                                        "computer: its address instead of 127.0.0.1. The model must read images "
                                        "(vision)."),
                io.String.Input("model", default="",
                                tooltip="Model id exactly as the server lists it under /v1/models, e.g. llama.cpp: "
                                        "the file or preset name, Ollama: qwen2.5vl:7b, OpenAI: gpt-4o, OpenRouter: "
                                        "google/gemini-2.5-flash. Empty (local servers only) = the loaded model, else "
                                        "a router preset, else the first listed (models that failed to load are "
                                        "skipped)."),
                io.String.Input("api_key_env", default="",
                                tooltip="NAME of the environment variable that holds your API key, e.g. "
                                        "OPENAI_API_KEY. The key itself is never stored in the workflow. Empty = no key "
                                        "(local servers)."),
                io.Combo.Input("thinking", options=THINKING, default="off",
                               tooltip="Reasoning before answering (local servers with chat_template_kwargs, e.g. "
                                       "llama.cpp, vLLM). off = fastest; low/medium for tricky image pairs."),
                io.Float.Input("temperature", default=0.7, min=0.0, max=2.0, step=0.05,
                               tooltip="Creativity of the shot text (the image description pass always runs at 0.2)."),
                io.Int.Input("timeout", advanced=True, default=180, min=10, max=1800,
                             tooltip="Seconds to wait for one answer (a sleeping server may need to load first)."),
                io.Boolean.Input("free_vram", advanced=True, default=True,
                                 tooltip="Unload ComfyUI's own models before asking, so a local LLM has room on the GPU."),
                io.Int.Input("max_tokens", advanced=True, default=1024, min=16, max=16384, step=16,
                             tooltip="Maximum tokens in an ordinary answer (thinking counts too). Used by the "
                                     "`answer` output only; the film chain sizes its own calls. Empty answer? "
                                     "Raise this or set thinking off."),
                io.Image.Input("image", optional=True,
                               tooltip="Optional image (or batch) for an ordinary question - the model should "
                                       "see it. Vision model required. Empty prompt and no image = no call."),
                io.String.Input("prompt", multiline=True, default="", optional=True, force_input=True,
                                tooltip="Your message to the model for an ordinary question (the image is "
                                        "attached automatically). Empty prompt and no image = no call (the node "
                                        "only provides the connection)."),
                io.String.Input("system_prompt", multiline=True, default=UNIVERSAL_SYSTEM, optional=True,
                                force_input=True,
                                tooltip="The model's role for an ordinary question. Defaults to the universal "
                                        "'You are a helpful assistant.' - type more specific instructions here."),
            ],
            outputs=[
                STORY_MODE.Output("llm", display_name="LLM",
                                  tooltip="Plug into Infinite Movie · Settings › LLM."),
                io.String.Output("answer", display_name="answer",
                                 tooltip="The model's reply to an ordinary question (plain STRING - wire it "
                                         "anywhere). Empty when there is no prompt and no image."),
            ],
        )

    @classmethod
    def execute(cls, provider="custom", endpoint="", model="", api_key_env="", thinking="off", temperature=0.7,
                timeout=180, free_vram=True, max_tokens=1024, image=None, prompt="",
                system_prompt=UNIVERSAL_SYSTEM) -> io.NodeOutput:
        conn = llm_cfg(provider, endpoint, model, api_key_env, thinking, temperature, timeout, free_vram)
        answer = ""
        text = str(prompt or "").strip()
        if conn["llm"] and (text or image is not None):
            system = str(system_prompt or "").strip() or UNIVERSAL_SYSTEM
            answer = llm_gen(conn["llm"], text, image, system, int(max_tokens), float(temperature), 0)
        return io.NodeOutput(conn, answer)


def llm_cfg(provider="custom", endpoint="", model="", api_key_env="", thinking="off", temperature=0.7,
            timeout=180, free_vram=True) -> dict:
    """Pure function: what the LLM node hands to Settings. Empty endpoint -> llm None (off). The prompt fields
    (story, storyboard_instruction, instruction) come from the Story Prompts node; Settings merges them in."""
    ep = str(endpoint or "").strip()
    llm = None
    if ep:
        llm = {"provider": provider, "endpoint": ep, "model": str(model or "").strip(),
               "api_key_env": str(api_key_env or "").strip(),
               "local": PROVIDERS.get(provider, PROVIDERS["custom"])["local"],
               "thinking": thinking, "temperature": float(temperature), "timeout": int(timeout),
               "free_vram": bool(free_vram), "story_mode": True, "story": "", "storyboard_instruction": ""}
    return {"llm": llm, "llm_instruction": ""}


class InfiniteMovieStoryPrompts(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieStoryPrompts",
            display_name="Story Prompts · Infinite Movie",
            category="Infinite Movie/0 Setup",
            search_aliases=["infinite movie", "story", "story prompts", "instruction", "prompt", "llm"],
            description="The prompts the LLM is told: the red thread (story) and the two instructions (plan + shot). "
                        "Feed it to the Writer (storyboard) or plug it into Settings › `prompts` (film chain). "
                        "The LLM connection itself lives in the LLM node.",
            inputs=[
                io.String.Input("story", multiline=True, default="",
                                tooltip="Red thread of the film, goes into every system prompt, e.g. 'one year at the "
                                        "rock house, calm, ends where it began'. Empty = the LLM finds it in the images."),
                io.String.Input("storyboard_instruction", multiline=True, default=STORYBOARD_SYSTEM,
                                tooltip="Pass 1 - what the LLM is told when it reads all images and plans the film. "
                                        "The default is loop-free; the loop note is added only when the film's loop "
                                        "is set (a {loop} placeholder in an edited text is still filled in). "
                                        "{schema} = the JSON answer template (appended if missing). "
                                        "Restore default prompts brings the original back."),
                io.String.Input("instruction", multiline=True, default=LLM_SYSTEM,
                                tooltip="Pass 2 - what the LLM is told for each shot (system prompt). {words} = "
                                        "max_words from Prompt Style. Replaces the Prompt Style text while the LLM "
                                        "is plugged in. Restore default prompts brings the original back."),
            ],
            outputs=[
                STORY_PROMPTS.Output("prompts", display_name="prompts",
                                     tooltip="Feed the Writer (storyboard) or plug into Infinite Movie · Settings › prompts."),
            ],
        )

    @classmethod
    def execute(cls, story="", storyboard_instruction="", instruction="") -> io.NodeOutput:
        return io.NodeOutput({"story": str(story or "").strip(),
                              "storyboard_instruction": str(storyboard_instruction or "").strip(),
                              "instruction": str(instruction or "").strip()})


LLM_NODE_LIST = [InfiniteMovieLLM, InfiniteMovieStoryPrompts]


def check_connection(cfg: dict) -> dict:
    """Check connection button (user: "green light only"): GET /models once. ok + the model that would answer,
    or ok False + a short reason. Never raises."""
    if not _endpoint(cfg):
        return {"ok": False, "message": "no endpoint"}
    try:
        listing = _request(cfg, "/models", timeout=10)
    except RuntimeError as e:
        return {"ok": False, "message": str(e).replace("LLM: ", "", 1)[:200]}
    want = str(cfg.get("model") or "").strip()
    data = listing.get("data") or listing.get("models") or []
    ids = [m.get("id") or m.get("model") or m.get("name") for m in data if isinstance(m, dict)]
    if want and ids and want not in ids:
        return {"ok": False, "message": f"server has no model '{want}'"}
    model = want or pick_model(listing)
    return {"ok": True, "model": model, "message": f"connected – {model or 'server default'}"}


def _register_routes():
    """GET /infinite_movie/llm_providers -> the PROVIDERS table, so the provider combo fills the fields in the browser
    (one table, not duplicated in JS). POST /infinite_movie/llm_check -> check_connection (only from this computer:
    the server would otherwise fetch any URL for anyone on the network)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from .settings_nodes import _own_addresses

        @PromptServer.instance.routes.get("/infinite_movie/llm_providers")
        async def _providers(request):
            return web.json_response(PROVIDERS)

        @PromptServer.instance.routes.post("/infinite_movie/llm_check")
        async def _check(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"ok": False, "message": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            cfg = {k: str(data.get(k) or "") for k in ("endpoint", "model", "api_key_env")}
            return web.json_response(await asyncio.to_thread(check_connection, cfg))
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieLLM] provider route not registered: {e}")


_register_routes()
