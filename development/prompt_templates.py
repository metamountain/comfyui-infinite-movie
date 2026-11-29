"""215a: LLM prompt templates of the Writer chain (prompts/templates.json, 5 stages).
Every LLM call is one stage: shared_rules + instruction + JSON output template
(docs: prompts/templates.md). User edits: prompts/templates.user.json (same keys,
only changed entries; delete it = original) - shared_rules as a whole, per stage
instruction and output_template. Routes (only from this computer, pattern
llm_nodes._register_routes): GET /infinite_movie/templates -> default/user/merged;
POST .../templates saves the overrides; POST .../templates/reset deletes one entry."""
import copy
import json
import os

DEFAULT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "templates.json")
USER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "templates.user.json")


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_atomic(path, data):
    """Write via a temp file + os.replace, so a crash never leaves a half file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def _user_file():
    """The user overrides, or {} - a broken file falls back to the original with a console warning."""
    if not os.path.isfile(USER_FILE):
        return {}
    try:
        data = _read_json(USER_FILE)
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovie] templates.user.json is broken, using the original: {e}")
        return {}
    if not isinstance(data, dict):
        print("[InfiniteMovie] templates.user.json is not an object, using the original")
        return {}
    return data


def load():
    """templates.json with templates.user.json mixed on top, entry by entry: shared_rules as a whole,
    per stage the keys instruction and output_template."""
    merged = _read_json(DEFAULT_FILE)
    user = _user_file()
    if isinstance(user.get("shared_rules"), str):
        merged["shared_rules"] = user["shared_rules"]
    stages = dict(merged.get("stages") or {})
    u_stages = user.get("stages")
    if isinstance(u_stages, dict):
        for name, entry in u_stages.items():
            if not isinstance(entry, dict):
                continue
            stage = dict(stages.get(name) or {})
            for key in ("instruction", "output_template"):
                if key in entry:
                    stage[key] = entry[key]
            stages[name] = stage
    merged["stages"] = stages
    return merged


def _fill(text, fmt):
    """Replace {key} for every passed key; unpassed placeholders stay literal."""
    for k, v in fmt.items():
        text = text.replace("{" + str(k) + "}", str(v))
    return text


def _fill_template(obj, fmt):
    """Fill the template placeholders; a list with exactly one element is
    multiplied to variant_count elements (only if variant_count is passed)."""
    if isinstance(obj, dict):
        return {k: _fill_template(v, fmt) for k, v in obj.items()}
    if isinstance(obj, list):
        items = [_fill_template(v, fmt) for v in obj]
        if len(items) == 1 and fmt.get("variant_count") is not None:
            try:
                items = [copy.deepcopy(items[0]) for _ in range(int(fmt["variant_count"]))]
            except (TypeError, ValueError):
                pass
        return items
    if isinstance(obj, str):
        return _fill(obj, fmt)
    return obj


def system(stage, **fmt):
    """The full system prompt of one stage: first line 'STAGE: <name>' (the test
    stubs route on it), then shared_rules + formatted instruction + JSON output
    template (placeholders filled, one-item lists multiplied to variant_count)."""
    data = load()
    stages = data.get("stages") or {}
    if stage not in stages:
        raise ValueError(f"unknown stage: {stage}")
    entry = stages[stage]
    shared = str(data.get("shared_rules") or "")
    instruction = _fill(str(entry.get("instruction") or ""), fmt)
    template = _fill_template(entry.get("output_template") or {}, fmt)
    return (f"STAGE: {stage}\n" + shared + "\n\nINSTRUCTION: " + instruction +
            "\n\nJSON OUTPUT TEMPLATE:\n" + json.dumps(template))


def join(item, glue):
    """One answer list element -> one prompt text. A dict: the fields in their
    order (the LLM answers in template order), empty fields dropped, end
    punctuation of the parts removed, joined with glue, one period at the end.
    A string stays a string (glue='. ' image, ', ' action)."""
    if isinstance(item, str):
        return item
    if not isinstance(item, dict):
        return str(item)
    parts = []
    for v in item.values():
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            v = ", ".join(str(x) for x in v if x not in (None, ""))
        s = str(v).strip()
        if not s:
            continue
        s = s.rstrip(" \t").rstrip(".,;:!?\u2026")
        if s:
            parts.append(s)
    if not parts:
        return ""
    return glue.join(parts) + "."


def parse(stage, raw):
    """The LLM answer -> dict: story_writer.repair_json_object, then the top-level
    keys of the stage output_template must be present, else ValueError with the key."""
    from . import story_writer
    fixed = story_writer.repair_json_object(raw)
    try:
        data = json.loads(fixed) if fixed else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError(f"{stage}: answer is not a JSON object")
    template = (load().get("stages") or {}).get(stage, {}).get("output_template") or {}
    for key in template:
        if key not in data:
            raise ValueError(f"{stage}: answer misses {key}")
    return data


def save_user(overrides):
    """Sanitize + atomically save the user overrides; an empty result deletes the
    file. Returns the saved dict ({} when the file was deleted)."""
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be a JSON object")
    saved = {}
    if isinstance(overrides.get("shared_rules"), str):
        saved["shared_rules"] = overrides["shared_rules"]
    stages = {}
    if isinstance(overrides.get("stages"), dict):
        for name, entry in overrides["stages"].items():
            if not isinstance(entry, dict):
                continue
            keep = {}
            if isinstance(entry.get("instruction"), str):
                keep["instruction"] = entry["instruction"]
            if "output_template" in entry:
                keep["output_template"] = entry["output_template"]
            if keep:
                stages[name] = keep
    if stages:
        saved["stages"] = stages
    if saved:
        _write_atomic(USER_FILE, saved)
    elif os.path.isfile(USER_FILE):
        os.remove(USER_FILE)
    return saved


def reset_user(stage):
    """Delete one stage entry, shared_rules or the whole file (stage = 'all'); returns the rest ({} if gone)."""
    if stage == "all":
        if os.path.isfile(USER_FILE):
            os.remove(USER_FILE)
        return {}
    user = _user_file()
    if stage == "shared_rules":
        user.pop("shared_rules", None)
    else:
        stages = user.get("stages")
        if isinstance(stages, dict):
            stages.pop(stage, None)
        if not stages:
            user.pop("stages", None)
    if user:
        _write_atomic(USER_FILE, user)
    elif os.path.isfile(USER_FILE):
        os.remove(USER_FILE)
    return {} if not os.path.isfile(USER_FILE) else _user_file()


def _register_routes():
    """The template routes (module docstring); only from this computer, like
    /infinite_movie/llm_check. In try/except: without a server PromptServer.instance
    is None (RAG nodeapi.md:228)."""
    try:
        from aiohttp import web
        from server import PromptServer

        from ..settings_nodes import _own_addresses

        @PromptServer.instance.routes.get("/infinite_movie/templates")
        async def _get(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"ok": False, "message": "only from this computer"}, status=403)
            return web.json_response({"default": _read_json(DEFAULT_FILE), "user": _user_file(), "merged": load()})

        @PromptServer.instance.routes.post("/infinite_movie/templates")
        async def _post(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"ok": False, "message": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                return web.json_response({"ok": False, "message": "body must be a JSON object"}, status=400)
            try:
                saved = save_user(data)
            except ValueError as e:
                return web.json_response({"ok": False, "message": str(e)}, status=400)
            return web.json_response({"ok": True, "saved": saved})

        @PromptServer.instance.routes.post("/infinite_movie/templates/reset")
        async def _reset(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"ok": False, "message": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            stage = str((data or {}).get("stage") or "")
            if not stage:
                return web.json_response({"ok": False, "message": "stage is required"}, status=400)
            return web.json_response({"ok": True, "remaining": reset_user(stage)})
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovie] template route not registered: {e}")


_register_routes()
