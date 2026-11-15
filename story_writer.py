"""Infinite Movie · Story Writer (154a): the LLM stages of the storyboard plan as pure functions.

Contract: docs/154-plan-storyboard-workflow.md (the plan dict) and docs/154a-auftrag-story-writer.md
(the stages). Every LLM stage takes `ask=None` as its LAST parameter; the default ask is
`llm_nodes.llm_gen` (llm_nodes.py:172) with the temperature and seed from the LLM cfg, so the
stages are testable with a fake `ask` (no server, no GPU). Each stage has its system prompt as a
module constant ("Answer ONLY with this JSON: …") and a parser; an unusable answer raises
ValueError with the first 400 characters of the raw answer. Think blocks before the JSON are
ignored (pattern llm_nodes.parse_storyboard, llm_nodes.py:239).

Stages: new_plan (empty plan) -> write_beats (LLM 1) -> write_cast (LLM 2) -> write_fields /
write_all_fields (LLM 3) -> image_prompt (code, no LLM) -> write_transition (LLM 4, vision,
the two finished scene images) -> plan_text / check_plan (readable text / problems).
"""

from __future__ import annotations

import copy
import json
import re

_THINK_RE = re.compile("<" + "think" + ">" + r".*?" + "<" + "/think" + ">", re.S)

CAMERA_KEYS = ("shot", "angle", "height", "lens", "movement")
SCENE_KEYS = ("beat", "shot", "cast", "subject", "object", "action", "foreground", "background",
              "style", "camera", "transition", "image", "image_src", "variants", "seed")

# ---------------------------------------------------------------------------
# System prompts (one per LLM stage; {schema} is filled in per call).
# ---------------------------------------------------------------------------

BEATS_SYSTEM = (
    "You write the storyboard beats of a short film made of video shots. The scenes are CONSECUTIVE "
    "KEYFRAMES of ONE continuous action with a tension arc (calm build-up, the turn, the resolution) "
    "- not independent motifs. For each scene write: beat = ONE sentence in present tense saying what "
    "HAPPENS in that scene; shot = the camera size (wide, medium, close-up, extreme close-up). "
    "Answer ONLY with this JSON:\n{schema}")

CAST_SYSTEM = (
    "You build the cast of a short film from its storyboard. The cast lists every character, object "
    "or place that appears in AT LEAST 2 scenes (details of a single scene are not cast). For each "
    "entry: name = a short label; look = ONE fixed visual description that stays identical in every "
    "scene (age, build, face, hair, clothing and colors - or material and light for objects and "
    "places). For each scene list the cast ids that appear in it. Answer ONLY with this JSON:\n{schema}")

FIELDS_SYSTEM = (
    "You write the image fields of ONE scene of a short film. The scene is one keyframe of the "
    "storyboard; the other scenes are context, do not write them. Write: subject = the main figure "
    "or object; object = what it acts on or with; action = what is happening in this frame; "
    "foreground = what is close to the camera; background = what is behind; style = the visual style "
    "(empty = keep the film style); camera = shot, angle, height, lens, movement. Positive words "
    "only, never mention images or frames. Answer ONLY with this JSON:\n{schema}")

TRANSITION_SYSTEM = (
    "You write the prompt for one short video shot: image 1 is its first frame, image 2 its last "
    "frame. Write exactly ONE flowing sentence in present tense, max 40 words, that names the start "
    "state (what the scene looks like in the first frame), describes the gradual shift - motion, "
    "light, weather, season, materials, atmosphere - and arrives at the end state of the last frame, "
    "so a video model can animate the transition smoothly. Describe only what is there and what "
    "happens, in positive words (never 'no', 'not', 'none', 'without'). Never mention images, frames "
    "or the camera. Answer ONLY with this JSON:\n"
    '{"transition": "<one sentence>"}')


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------

def _default_ask(cfg, text, images, system, max_tokens):
    """The default ask: llm_nodes.llm_gen (llm_nodes.py:172); images=None -> text only (image_urls,
    llm_nodes.py:115). Imported lazily so this module stays importable without the node stack."""
    from . import llm_nodes
    temperature = float(cfg.get("temperature", 0.7))
    seed = int(cfg.get("seed", 0))
    return llm_nodes.llm_gen(cfg, text, images, system, max_tokens, temperature, seed)


def _parse_json(text: str) -> dict:
    """The JSON object of a raw LLM answer: think blocks and markdown fences are ignored (pattern
    llm_nodes.parse_storyboard, llm_nodes.py:239). Unusable -> ValueError with the first 400 chars."""
    text = _THINK_RE.sub("", text or "")
    m = re.search(r"\{.*\}", text, flags=re.S)
    if m is None:
        # A truncated answer (cut off by max_tokens) has an opening brace but no closing one.
        m = re.search(r"\{.*", text, flags=re.S)
    if m is None:
        raise ValueError("no JSON object in the LLM answer: " + str(text)[:400])
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        raise ValueError("the LLM answer is not valid JSON: " + str(text)[:400]) from None
    if not isinstance(d, dict):
        raise ValueError("the LLM answer is not a JSON object: " + str(text)[:400])
    return d


def _copy_plan(plan: dict) -> dict:
    return copy.deepcopy(plan)


def _empty_scene() -> dict:
    return {"beat": "", "shot": "", "cast": [], "subject": "", "object": "", "action": "",
            "foreground": "", "background": "", "style": "",
            "camera": {k: "" for k in CAMERA_KEYS}, "transition": "",
            "image": "", "image_src": "", "variants": [], "seed": 0}


def _scenes(plan: dict) -> list:
    scenes = plan.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError("the plan has no scenes list")
    return scenes


def _beats_lines(plan: dict, skip: int | None = None) -> str:
    return "\n".join(f"Scene {k + 1}: {s.get('beat') or '(empty)'}"
                     for k, s in enumerate(_scenes(plan)) if k != skip)


# ---------------------------------------------------------------------------
# 1. new_plan.
# ---------------------------------------------------------------------------

def new_plan(story: str, n: int = 4, style: str = "") -> dict:
    """Empty plan (contract docs/154-plan-storyboard-workflow.md): version 1, n scenes with empty
    fields (camera with all 5 keys, image/image_src empty, variants [], seed 0). n is clamped to 1-12."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 4
    n = max(1, min(12, n))
    plan = {"version": 1, "story": str(story or ""), "style": str(style or ""), "n": n, "cast": []}
    plan["scenes"] = [_empty_scene() for _ in range(n)]
    return plan


# ---------------------------------------------------------------------------
# 2. write_beats (LLM 1).
# ---------------------------------------------------------------------------

def write_beats(cfg: dict, plan: dict, only=None, ask=None) -> dict:
    """LLM 1: beat (one sentence) + shot (camera size) per scene. The scenes are consecutive
    keyframes of ONE action with a tension arc (template: the shark scene in promptgen.odt).
    only=k -> scene k is rewritten, the other beats go into the prompt as context and stay
    unchanged. Returns a NEW plan (the input is not mutated)."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    n = len(scenes)
    if only is None:
        schema = "{" + ", ".join(f'"scene_{k + 1}": {{"beat": "<one sentence>", "shot": "<shot size>"}}'
                                 for k in range(n)) + "}"
        raw = ask(cfg, f"Story: {plan.get('story') or ''}\nWrite the beat and the shot for all {n} "
                       f"scenes.\nJSON:", None, BEATS_SYSTEM.replace("{schema}", schema), 200 * n + 100)
        d = _parse_json(raw)
        out = _copy_plan(plan)
        for k in range(n):
            row = d.get(f"scene_{k + 1}")
            beat = str(row.get("beat") or "").strip() if isinstance(row, dict) else ""
            if not beat:
                raise ValueError(f"scene {k + 1} has no beat: {str(raw)[:400]}")
            out["scenes"][k]["beat"] = beat
            out["scenes"][k]["shot"] = str(row.get("shot") or "").strip()
        return out
    k = int(only)
    if not (0 <= k < n):
        raise ValueError(f"scene {k} does not exist (the plan has {n} scenes)")
    system = BEATS_SYSTEM.replace("{schema}", '{"beat": "<one sentence>", "shot": "<shot size>"}')
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nThe other scenes (context, unchanged):\n"
                   f"{_beats_lines(plan, skip=k)}\nRewrite scene {k + 1} only.\nJSON:",
              None, system, 300)
    d = _parse_json(raw)
    beat = str(d.get("beat") or "").strip()
    if not beat:
        raise ValueError(f"no beat in the LLM answer: {str(raw)[:400]}")
    out = _copy_plan(plan)
    out["scenes"][k]["beat"] = beat
    out["scenes"][k]["shot"] = str(d.get("shot") or "").strip()
    return out


# ---------------------------------------------------------------------------
# 3. write_cast (LLM 2).
# ---------------------------------------------------------------------------

def write_cast(cfg: dict, plan: dict, only=None, ask=None) -> dict:
    """LLM 2: cast = every character/object/place in >= 2 scenes (ids c1, c2, ...), look = fixed
    visual description; per scene the cast ids. Unknown ids in scenes are dropped. only='c2' -> only
    that entry is rewritten (id and scene assignments stay). Returns a NEW plan."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    n = len(scenes)
    out = _copy_plan(plan)
    if only is not None:
        cid = str(only)
        entry = next((c for c in (plan.get("cast") or [])
                      if isinstance(c, dict) and str(c.get("id") or "") == cid), None)
        if entry is None:
            raise ValueError(f"cast id {cid} is not in the plan")
        system = CAST_SYSTEM.replace("{schema}",
                                     '{"name": "<short label>", "look": "<fixed visual description>"}')
        raw = ask(cfg, f"Story: {plan.get('story') or ''}\nScenes:\n{_beats_lines(plan)}\n"
                       f"Rewrite the cast entry {cid} (name: {entry.get('name') or ''}) only.\nJSON:",
                  None, system, 300)
        d = _parse_json(raw)
        look = str(d.get("look") or "").strip()
        if not look:
            raise ValueError(f"no look in the LLM answer: {str(raw)[:400]}")
        for c in out["cast"]:
            if isinstance(c, dict) and str(c.get("id") or "") == cid:
                c["look"] = look
                if str(d.get("name") or "").strip():
                    c["name"] = str(d["name"]).strip()
        return out
    schema = ('{"cast": [{"id": "c1", "name": "<short label>", "look": "<fixed visual description>"}], '
              + ", ".join(f'"scene_{k + 1}": ["c1"]' for k in range(n)) + "}")
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nScenes:\n{_beats_lines(plan)}\nJSON:",
              None, CAST_SYSTEM.replace("{schema}", schema), 400 + 150 * n)
    d = _parse_json(raw)
    cast = []
    for i, row in enumerate(d.get("cast") or []):
        if not isinstance(row, dict):
            continue
        look = str(row.get("look") or "").strip()
        if not look:
            raise ValueError(f"cast entry {i + 1} has no look: {str(raw)[:400]}")
        cast.append({"id": str(row.get("id") or f"c{i + 1}"),
                     "name": str(row.get("name") or f"cast {i + 1}").strip(),
                     "look": look})
    ids = {c["id"] for c in cast}
    out["cast"] = cast
    for k in range(n):
        row = d.get(f"scene_{k + 1}")
        if not isinstance(row, list):
            row = []
        out["scenes"][k]["cast"] = [str(x) for x in row if str(x) in ids]
    return out


# ---------------------------------------------------------------------------
# 4. write_fields (LLM 3).
# ---------------------------------------------------------------------------

def write_fields(cfg: dict, plan: dict, k, ask=None) -> dict:
    """LLM 3: subject, object, action, foreground, background, style, camera{shot, angle, height,
    lens, movement} for scene k. Context: story, all beats, cast (with look), the neighbouring
    scenes. Scene style empty -> the plan style. Returns a NEW plan."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    cast_lines = "\n".join(f"{c.get('id') or '?'} {c.get('name') or ''}: {c.get('look') or ''}".rstrip()
                           for c in (plan.get("cast") or [])
                           if isinstance(c, dict) and str(c.get("look") or "").strip())
    neigh = [f"Scene {j + 1} (neighbour): {scenes[j].get('beat') or '(empty)'}"
             for j in (k - 1, k + 1) if 0 <= j < len(scenes)]
    schema = ('{"subject": "...", "object": "...", "action": "...", "foreground": "...", '
              '"background": "...", "style": "...", "camera": {"shot": "...", "angle": "...", '
              '"height": "...", "lens": "...", "movement": "..."}}')
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nFilm style: {plan.get('style') or ''}\n"
                   f"Storyboard (all beats):\n{_beats_lines(plan)}\n"
                   + (f"Cast (fixed looks, use the names as-is):\n{cast_lines}\n" if cast_lines else "")
                   + (f"Neighbouring scenes:\n" + "\n".join(neigh) + "\n" if neigh else "")
                   + f"Write the fields of scene {k + 1} only.\nJSON:",
              None, FIELDS_SYSTEM.replace("{schema}", schema), 700)
    d = _parse_json(raw)
    if not str(d.get("subject") or "").strip():
        raise ValueError(f"no subject in the LLM answer: {str(raw)[:400]}")
    cam = d.get("camera")
    if not isinstance(cam, dict):
        raise ValueError(f"camera is not an object: {str(raw)[:400]}")
    out = _copy_plan(plan)
    s = out["scenes"][k]
    for f in ("subject", "object", "action", "foreground", "background", "style"):
        s[f] = str(d.get(f) or "").strip()
    for f in CAMERA_KEYS:
        s["camera"][f] = str(cam.get(f) or "").strip()
    if not s["style"]:
        s["style"] = str(plan.get("style") or "")
    return out


def write_all_fields(cfg: dict, plan: dict, ask=None) -> dict:
    """LLM 3 over every scene (loop)."""
    out = plan
    for k in range(len(_scenes(plan))):
        out = write_fields(cfg, out, k, ask=ask)
    return out


# ---------------------------------------------------------------------------
# 5. image_prompt (code, no LLM).
# ---------------------------------------------------------------------------

def image_prompt(plan: dict, k) -> str:
    """The image prompt for scene k WITHOUT the LLM:
    "<shot>, <angle>, <height>, <lens>, <movement>: <subject>, <action>, <object>. <Name>: <look>.
    ... Foreground: <foreground>. Background: <background>. Style: <style>." - empty parts are
    dropped (no double commas or dots), every cast member of the scene appears with its look
    word-for-word."""
    scenes = _scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    s = scenes[k]
    cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
    camera = ", ".join(str(cam.get(f) or "").strip() for f in CAMERA_KEYS if str(cam.get(f) or "").strip())
    main = ", ".join(str(s.get(f) or "").strip() for f in ("subject", "action", "object")
                     if str(s.get(f) or "").strip())
    head = f"{camera}: {main}" if camera and main else (camera or main)
    by_id = {str(c.get("id") or ""): c for c in (plan.get("cast") or []) if isinstance(c, dict)}
    cast_parts = []
    for cid in (s.get("cast") or []):
        c = by_id.get(str(cid))
        if not c:
            continue
        look = str(c.get("look") or "").strip()
        if not look:
            continue
        name = str(c.get("name") or "").strip()
        cast_parts.append(f"{name}: {look}" if name else look)
    fg = str(s.get("foreground") or "").strip()
    bg = str(s.get("background") or "").strip()
    st = str(s.get("style") or "").strip() or str(plan.get("style") or "").strip()
    tail = ([f"Foreground: {fg}"] if fg else []) + ([f"Background: {bg}"] if bg else []) \
        + ([f"Style: {st}"] if st else [])
    segs = [head] if head else []
    segs += cast_parts + tail
    return " ".join(p + "." for p in segs)


# ---------------------------------------------------------------------------
# 6. write_transition (LLM 4, vision).
# ---------------------------------------------------------------------------

def write_transition(cfg: dict, plan: dict, k, images, ask=None) -> dict:
    """LLM 4 with images: images = [image of scene k, image of scene k+1] (file paths, as
    image_urls takes them). One sentence, present tense, what happens in the video from scene k to
    k+1, positive words only (pattern llm_nodes.LLM_SYSTEM, llm_nodes.py:42). Last scene ->
    transition "". Returns a NEW plan."""
    scenes = _scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    out = _copy_plan(plan)
    if k >= len(scenes) - 1:
        out["scenes"][k]["transition"] = ""
        return out
    ask = ask or _default_ask
    ask_images = list(images or [])
    if len(ask_images) != 2:
        raise ValueError(f"write_transition needs exactly 2 images (scene {k + 1} and scene {k + 2}), "
                         f"got {len(ask_images)}")
    raw = ask(cfg, f"Scene {k + 1}: {scenes[k].get('beat') or ''}\nScene {k + 2}: "
                   f"{scenes[k + 1].get('beat') or ''}\nImage 1 is the first frame, image 2 the last "
                   f"frame of the video shot.\nJSON:",
              ask_images, TRANSITION_SYSTEM, 120)
    d = _parse_json(raw)
    t = str(d.get("transition") or "").strip()
    if not t:
        raise ValueError(f"no transition in the LLM answer: {str(raw)[:400]}")
    out["scenes"][k]["transition"] = t
    return out


# ---------------------------------------------------------------------------
# 7/8. plan_text / check_plan.
# ---------------------------------------------------------------------------

def plan_text(plan: dict) -> str:
    """The plan as readable text: the cast on top, then per scene 'Scene k · shot', beat, image
    prompt, transition."""
    lines = []
    cast = [c for c in (plan.get("cast") or []) if isinstance(c, dict)]
    if cast:
        lines.append("Cast:")
        for c in cast:
            lines.append(f"  {c.get('id') or '?'} · {c.get('name') or '?'}: {c.get('look') or ''}")
        lines.append("")
    for k, s in enumerate(_scenes(plan)):
        lines.append(f"Scene {k + 1} · {s.get('shot') or ''}")
        if s.get("beat"):
            lines.append(f"  Beat: {s['beat']}")
        try:
            prompt = image_prompt(plan, k)
        except ValueError:
            prompt = ""
        if prompt:
            lines.append(f"  Prompt: {prompt}")
        if s.get("transition"):
            lines.append(f"  Transition: {s['transition']}")
    return "\n".join(lines)


def check_plan(plan) -> list:
    """Problems of the plan (missing fields, unknown cast ids, n != len(scenes)); empty = ok.
    Empty field VALUES are not problems - the plan is filled in stage by stage."""
    if not isinstance(plan, dict):
        return ["the plan is not a dict"]
    problems = []
    if plan.get("version") != 1:
        problems.append(f"version is {plan.get('version')!r}, expected 1")
    for f in ("story", "style", "n", "cast", "scenes"):
        if f not in plan:
            problems.append(f"missing field '{f}'")
    cast = plan.get("cast")
    scenes = plan.get("scenes")
    if not isinstance(cast, list):
        problems.append("cast is not a list")
        cast = []
    if not isinstance(scenes, list):
        problems.append("scenes is not a list")
        scenes = []
    n = plan.get("n")
    if isinstance(n, int) and n != len(scenes):
        problems.append(f"n is {n} but scenes has {len(scenes)} entries")
    ids = set()
    for i, c in enumerate(cast):
        if not isinstance(c, dict):
            problems.append(f"cast entry {i + 1} is not an object")
            continue
        for f in ("id", "name", "look"):
            if not str(c.get(f) or "").strip():
                problems.append(f"cast entry {i + 1} has no '{f}'")
        if str(c.get("id") or "").strip():
            ids.add(str(c["id"]))
    for k, s in enumerate(scenes):
        if not isinstance(s, dict):
            problems.append(f"scene {k + 1} is not an object")
            continue
        for f in SCENE_KEYS:
            if f not in s:
                problems.append(f"scene {k + 1} has no field '{f}'")
        cam = s.get("camera")
        if not isinstance(cam, dict):
            problems.append(f"scene {k + 1} has no camera object")
        else:
            for f in CAMERA_KEYS:
                if f not in cam:
                    problems.append(f"scene {k + 1} camera has no '{f}'")
        for cid in (s.get("cast") or []):
            if str(cid) not in ids:
                problems.append(f"scene {k + 1} uses unknown cast id '{cid}'")
    return problems
