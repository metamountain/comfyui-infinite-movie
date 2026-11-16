"""Infinite Movie · Story Writer (154a, contract v1): the LLM stages of the storyboard plan as
pure functions. Contract: docs/154-plan-storyboard-workflow.md + docs/154-plan-kompakt-fable.md
(scenes carry ids s1..sN, fixed, never renumbered, plus shot_auto, mood, intention, state, refs,
edit, drafts, pick; cast entries carry kind, refs, variants). Every LLM stage takes `ask=None` as
its LAST parameter (default llm_nodes.llm_gen, llm_nodes.py:172, temperature/seed from the LLM
cfg), so the stages are testable with a fake `ask` (no server, no GPU). Each stage has its system
prompt as a module constant and a parser; an unusable answer raises ValueError with the first 400
characters of the raw answer; think blocks before the JSON are ignored (llm_nodes.parse_storyboard,
llm_nodes.py:239). Stages: new_plan -> write_beats (LLM 1) -> write_cast (LLM 2) -> write_fields /
write_all_fields (LLM 3) -> image_prompt (code) -> write_transition (LLM 4, vision) -> plan_text /
check_plan. add_scene / remove_scene manage the scene list (removed ids are dropped from refs);
snapshot / pick_draft keep up to 4 drafts of the scene text fields; every only=/per-scene rewrite
snapshots first. The LLM system prompts append the matching section of storyboard_skill.load()
(beats -> dramaturgy, cast -> flux, fields/transition -> camera).
"""

from __future__ import annotations

import copy
import json
import re

_THINK_RE = re.compile("<" + "think" + ">" + r".*?" + "<" + "/think" + ">", re.S)

CAMERA_KEYS = ("shot", "angle", "height", "lens", "movement")
SCENE_KEYS = ("id", "beat", "shot", "shot_auto", "mood", "intention", "cast", "subject", "object",
              "action", "foreground", "background", "style", "camera", "state", "refs", "edit",
              "transition", "image", "image_src", "variants", "seed", "drafts", "pick")
CAST_KEYS = ("id", "name", "kind", "look", "refs", "variants")
DRAFT_KEYS = ("beat", "shot", "shot_auto", "mood", "intention", "subject", "object", "action",
              "foreground", "background", "style", "camera", "state", "edit", "transition")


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


def _default_ask(cfg, text, images, system, max_tokens):
    """The default ask: llm_nodes.llm_gen (llm_nodes.py:172); images=None -> text only (image_urls,
    llm_nodes.py:115). Imported lazily so this module stays importable without the node stack."""
    from . import llm_nodes
    temperature = float(cfg.get("temperature", 0.7))
    seed = int(cfg.get("seed", 0))
    return llm_nodes.llm_gen(cfg, text, images, system, max_tokens, temperature, seed)


def _system(base: str, section: str) -> str:
    """The stage system prompt + the matching storyboard skill section (storyboard_skill.load,
    read at call time so the user can edit the file without a restart)."""
    from . import storyboard_skill
    return base + "\n\n" + storyboard_skill.load(section)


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


def _empty_scene(sid: str) -> dict:
    return {"id": sid, "beat": "", "shot": "", "shot_auto": True, "mood": "", "intention": "",
            "cast": [], "subject": "", "object": "", "action": "", "foreground": "", "background": "",
            "style": "", "camera": {k: "" for k in CAMERA_KEYS}, "state": {}, "refs": [], "edit": "",
            "transition": "", "image": "", "image_src": "", "variants": [], "seed": 0,
            "drafts": [], "pick": 0}


def _scenes(plan: dict) -> list:
    scenes = plan.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError("the plan has no scenes list")
    return scenes


def _beats_lines(plan: dict, skip: int | None = None) -> str:
    return "\n".join(f"Scene {k + 1}: {s.get('beat') or '(empty)'}"
                     for k, s in enumerate(_scenes(plan)) if k != skip)


def new_plan(story: str, n: int = 4, style: str = "") -> dict:
    """Empty plan (contract v1, docs/154-plan-kompakt-fable.md): version 1, n scenes with the
    fixed ids s1..sN (never renumbered) and empty fields (camera with all 5 keys, state {},
    refs [], drafts [], pick 0, image/image_src empty, variants [], seed 0). n is clamped 1-12."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 4
    n = max(1, min(12, n))
    plan = {"version": 1, "story": str(story or ""), "style": str(style or ""), "n": n, "cast": []}
    plan["scenes"] = [_empty_scene(f"s{k + 1}") for k in range(n)]
    return plan


def add_scene(plan: dict, after_id=None) -> dict:
    """Insert a new empty scene after the scene with id after_id (None = append at the end).
    The new id is s<max+1> - removed ids are never reused. Returns a NEW plan."""
    out = _copy_plan(plan)
    scenes = _scenes(out)
    nums = [int(m.group(1)) for s in scenes if isinstance(s, dict)
            for m in [re.match(r"s(\d+)$", str(s.get("id") or ""))] if m]
    scene = _empty_scene(f"s{max(nums, default=0) + 1}")
    if after_id is None:
        scenes.append(scene)
    else:
        idx = next((i for i, s in enumerate(scenes)
                    if isinstance(s, dict) and str(s.get("id") or "") == str(after_id)), None)
        if idx is None:
            raise ValueError(f"scene id {after_id} is not in the plan")
        scenes.insert(idx + 1, scene)
    out["n"] = len(scenes)
    return out


def remove_scene(plan: dict, scene_id) -> dict:
    """Remove the scene with this id; the id is dropped from every other scene's refs (and
    cast lists). Returns a NEW plan."""
    out = _copy_plan(plan)
    scenes = _scenes(out)
    idx = next((i for i, s in enumerate(scenes)
                if isinstance(s, dict) and str(s.get("id") or "") == str(scene_id)), None)
    if idx is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    del scenes[idx]
    for s in scenes:
        if not isinstance(s, dict):
            continue
        refs = s.get("refs")
        if isinstance(refs, list):
            s["refs"] = [r for r in refs if str(r) != str(scene_id)]
        cast = s.get("cast")
        if isinstance(cast, list):
            s["cast"] = [c for c in cast if str(c) != str(scene_id)]
    out["n"] = len(scenes)
    return out


def write_beats(cfg: dict, plan: dict, only=None, ask=None) -> dict:
    """LLM 1: beat (one sentence) + mood + intention per scene, and the shot only when the
    scene's shot_auto is True - a manually set shot is kept. The scenes are consecutive
    keyframes of ONE action with a tension arc. only=k -> scene k is rewritten (its previous
    text fields are saved as a draft first), the other beats go in as context. NEW plan."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    n = len(scenes)
    if only is None:
        schema = ("{" + ", ".join(
            f'"scene_{k + 1}": {{"beat": "<one sentence>", "mood": "<one word or short phrase>", '
            f'"intention": "<what this scene does for the tension arc>", "shot": "<shot size>"}}'
            for k in range(n)) + "}")
        raw = ask(cfg, f"Story: {plan.get('story') or ''}\nWrite the beat, the mood, the intention "
                       f"and the shot for all {n} scenes.\nJSON:",
                  None, _system(BEATS_SYSTEM.replace("{schema}", schema), "dramaturgy"),
                  300 * n + 100)
        d = _parse_json(raw)
        out = _copy_plan(plan)
        for k in range(n):
            row = d.get(f"scene_{k + 1}")
            beat = str(row.get("beat") or "").strip() if isinstance(row, dict) else ""
            if not beat:
                raise ValueError(f"scene {k + 1} has no beat: {str(raw)[:400]}")
            s = out["scenes"][k]
            s["beat"] = beat
            s["mood"] = str(row.get("mood") or "").strip()
            s["intention"] = str(row.get("intention") or "").strip()
            if s.get("shot_auto", True):
                s["shot"] = str(row.get("shot") or "").strip()
        return out
    k = int(only)
    if not (0 <= k < n):
        raise ValueError(f"scene {k} does not exist (the plan has {n} scenes)")
    out = snapshot(plan, str(scenes[k].get("id") or f"s{k + 1}"))
    system = _system(BEATS_SYSTEM.replace("{schema}",
        '{"beat": "<one sentence>", "mood": "<one word or short phrase>", '
        '"intention": "<what this scene does for the tension arc>", "shot": "<shot size>"}'), "dramaturgy")
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nThe other scenes (context, unchanged):\n"
                   f"{_beats_lines(plan, skip=k)}\nRewrite scene {k + 1} only.\nJSON:",
              None, system, 400)
    d = _parse_json(raw)
    beat = str(d.get("beat") or "").strip()
    if not beat:
        raise ValueError(f"no beat in the LLM answer: {str(raw)[:400]}")
    s = out["scenes"][k]
    s["beat"] = beat
    s["mood"] = str(d.get("mood") or "").strip()
    s["intention"] = str(d.get("intention") or "").strip()
    if s.get("shot_auto", True):
        s["shot"] = str(d.get("shot") or "").strip()
    return out


def write_cast(cfg: dict, plan: dict, only=None, ask=None) -> dict:
    """LLM 2: cast = every character/object/place in >= 2 scenes (ids c1, c2, ...), look = fixed
    visual description; per scene the cast ids (unknown ids dropped). only='c2' -> only that entry
    is rewritten (id and scene assignments stay). Returns a NEW plan."""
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
        system = _system(CAST_SYSTEM.replace(
            "{schema}", '{"name": "<short label>", "kind": "<character, object or place>", '
                        '"look": "<fixed visual description>"}'), "flux")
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
                if str(d.get("kind") or "").strip():
                    c["kind"] = str(d["kind"]).strip()
        return out
    schema = ('{"cast": [{"id": "c1", "name": "<short label>", "kind": "<character, object or place>", '
              '"look": "<fixed visual description>"}], '
              + ", ".join(f'"scene_{k + 1}": ["c1"]' for k in range(n)) + "}")
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nScenes:\n{_beats_lines(plan)}\nJSON:",
              None, _system(CAST_SYSTEM.replace("{schema}", schema), "flux"), 400 + 150 * n)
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
                     "kind": str(row.get("kind") or "").strip(),
                     "look": look,
                     "refs": [],
                     "variants": []})
    ids = {c["id"] for c in cast}
    out["cast"] = cast
    for k in range(n):
        row = d.get(f"scene_{k + 1}")
        if not isinstance(row, list):
            row = []
        out["scenes"][k]["cast"] = [str(x) for x in row if str(x) in ids]
    return out


def write_fields(cfg: dict, plan: dict, k, ask=None) -> dict:
    """LLM 3: subject, object, action, foreground, background, style, camera{shot, angle, height,
    lens, movement} and state (what changed for each cast figure) for scene k. The cast is
    addressed by NAME in the prompt (the ids stay in the plan); a figure without a state
    inherits the previous scene's state. The previous text fields are saved as a draft first;
    scene style empty -> the plan style. Returns a NEW plan."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    cast = [c for c in (plan.get("cast") or [])
            if isinstance(c, dict) and str(c.get("look") or "").strip()]
    cast_lines = "\n".join(f"{c.get('name') or '?'}: {c.get('look') or ''}".rstrip() for c in cast)
    neigh = [f"Scene {j + 1} (neighbour): {scenes[j].get('beat') or '(empty)'}"
             for j in (k - 1, k + 1) if 0 <= j < len(scenes)]
    schema = ('{"subject": "...", "object": "...", "action": "...", "foreground": "...", '
              '"background": "...", "style": "...", "camera": {"shot": "...", "angle": "...", '
              '"height": "...", "lens": "...", "movement": "..."}, '
              '"state": {"<cast name>": "<what changed for this figure compared to the previous scene>"}}')
    raw = ask(cfg, f"Story: {plan.get('story') or ''}\nFilm style: {plan.get('style') or ''}\n"
                   f"Storyboard (all beats):\n{_beats_lines(plan)}\n"
                   + (f"Cast (fixed looks, use the names as-is):\n{cast_lines}\n" if cast_lines else "")
                   + (f"Neighbouring scenes:\n" + "\n".join(neigh) + "\n" if neigh else "")
                   + f"Write the fields of scene {k + 1} only.\nJSON:",
              None, _system(FIELDS_SYSTEM.replace("{schema}", schema), "camera"), 900)
    d = _parse_json(raw)
    if not str(d.get("subject") or "").strip():
        raise ValueError(f"no subject in the LLM answer: {str(raw)[:400]}")
    cam = d.get("camera")
    if not isinstance(cam, dict):
        raise ValueError(f"camera is not an object: {str(raw)[:400]}")
    out = snapshot(plan, str(scenes[k].get("id") or f"s{k + 1}"))
    s = out["scenes"][k]
    for f in ("subject", "object", "action", "foreground", "background", "style"):
        s[f] = str(d.get(f) or "").strip()
    for f in CAMERA_KEYS:
        s["camera"][f] = str(cam.get(f) or "").strip()
    if not s["style"]:
        s["style"] = str(plan.get("style") or "")
    state = d.get("state") if isinstance(d.get("state"), dict) else {}
    by_name = {str(c.get("name") or ""): c for c in cast}
    by_id = {str(c.get("id") or ""): c for c in cast}
    new_state = {}
    for key, val in state.items():
        c = by_name.get(str(key)) or by_id.get(str(key))
        if c is None:
            continue
        new_state[str(c.get("name") or "")] = str(val or "").strip()
    prev_state = scenes[k - 1].get("state") if k > 0 else {}
    if not isinstance(prev_state, dict):
        prev_state = {}
    for name, val in prev_state.items():
        new_state.setdefault(str(name), str(val or "").strip())
    s["state"] = new_state
    return out


def write_all_fields(cfg: dict, plan: dict, ask=None) -> dict:
    """LLM 3 over every scene (loop)."""
    out = plan
    for k in range(len(_scenes(plan))):
        out = write_fields(cfg, out, k, ask=ask)
    return out


def snapshot(plan: dict, scene_id) -> dict:
    """Save the current text fields (DRAFT_KEYS) of the scene with this id as a new draft:
    max 4 drafts, the oldest drops; pick is not touched. Returns a NEW plan."""
    out = _copy_plan(plan)
    s = next((s for s in _scenes(out) if isinstance(s, dict)
              and str(s.get("id") or "") == str(scene_id)), None)
    if s is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    draft = {f: copy.deepcopy(s.get(f)) for f in DRAFT_KEYS}
    drafts = list(s.get("drafts") or [])
    drafts.append(draft)
    s["drafts"] = drafts[-4:]
    return out


def pick_draft(plan: dict, scene_id, i) -> dict:
    """Restore draft i of the scene with this id into the scene's text fields and set
    pick = i. Returns a NEW plan."""
    out = _copy_plan(plan)
    s = next((s for s in _scenes(out) if isinstance(s, dict)
              and str(s.get("id") or "") == str(scene_id)), None)
    if s is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    drafts = s.get("drafts") or []
    i = int(i)
    if not (0 <= i < len(drafts)):
        raise ValueError(f"the scene has no draft {i} (it has {len(drafts)} drafts)")
    for f in DRAFT_KEYS:
        s[f] = copy.deepcopy(drafts[i].get(f))
    s["pick"] = i
    return out


def image_prompt(plan: dict, k) -> str:
    """The image prompt for scene k WITHOUT the LLM: "<camera>: <subject>, <action>, <object>.
    <Name>: <look>, <state>. ... the <name> from image N. Foreground: ... Background: ...
    Style: ..." - camera first; every cast member of the scene appears with its look (and its
    state, when set) word-for-word; a cast member that is a reference image (in the scene's
    refs) is addressed as 'the <name> from image N' (N = 1-based position in refs) instead of
    repeating its look; empty parts are dropped (no double commas or dots)."""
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
    refs = [str(r) for r in (s.get("refs") or [])]
    state = s.get("state") if isinstance(s.get("state"), dict) else {}
    cast_parts = []
    for cid in (s.get("cast") or []):
        c = by_id.get(str(cid))
        if not c:
            continue
        name = str(c.get("name") or "").strip()
        look = str(c.get("look") or "").strip()
        st = str(state.get(name) or "").strip()
        pos = refs.index(str(cid)) + 1 if str(cid) in refs else 0
        if pos:
            part = f"the {name} from image {pos}" if name else f"the figure from image {pos}"
        elif look:
            part = f"{name}: {look}" if name else look
        else:
            continue
        cast_parts.append(f"{part}, {st}" if st else part)
    fg = str(s.get("foreground") or "").strip()
    bg = str(s.get("background") or "").strip()
    sty = str(s.get("style") or "").strip() or str(plan.get("style") or "").strip()
    tail = ([f"Foreground: {fg}"] if fg else []) + ([f"Background: {bg}"] if bg else []) \
        + ([f"Style: {sty}"] if sty else [])
    segs = [head] if head else []
    segs += cast_parts + tail
    return " ".join(p + "." for p in segs)


def write_transition(cfg: dict, plan: dict, k, images, ask=None) -> dict:
    """LLM 4 with images = [image of scene k, image of scene k+1] (file paths, as image_urls
    takes them). One sentence, present tense, what happens in the video from scene k to k+1,
    positive words only (pattern llm_nodes.LLM_SYSTEM, llm_nodes.py:42). Last scene -> "".
    Returns a NEW plan."""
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
              ask_images, _system(TRANSITION_SYSTEM, "camera"), 120)
    d = _parse_json(raw)
    t = str(d.get("transition") or "").strip()
    if not t:
        raise ValueError(f"no transition in the LLM answer: {str(raw)[:400]}")
    out["scenes"][k]["transition"] = t
    return out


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


def _refs_cycle(graph: dict):
    """A cycle in the scene-to-scene ref graph (incl. a self ref), as [a, b, ..., a], or None."""
    state = {}  # node: 1 = on the current path, 2 = done
    path = []

    def walk(node):
        state[node] = 1
        path.append(node)
        for nxt in graph.get(node, ()):
            if state.get(nxt) == 1:
                return path[path.index(nxt):] + [nxt]
            if state.get(nxt) != 2:
                found = walk(nxt)
                if found:
                    return found
        path.pop()
        state[node] = 2
        return None

    for node in graph:
        if state.get(node) != 2:
            found = walk(node)
            if found:
                return found
    return None


def check_plan(plan) -> list:
    """Problems of the plan (missing fields, unknown cast ids, n != len(scenes), unknown or
    cyclic or > 8 refs, a shot not in the storyboard skill); empty = ok, empty values are fine."""
    if not isinstance(plan, dict):
        return ["the plan is not a dict"]
    from . import storyboard_skill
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
        for f in CAST_KEYS:
            if f not in c:
                problems.append(f"cast entry {i + 1} has no '{f}'")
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
        shot = str(s.get("shot") or "").strip()
        if shot and shot not in storyboard_skill.SHOTS:
            problems.append(f"scene {k + 1} shot '{shot}' is not a storyboard skill shot")
    scene_ids = {str(s.get("id") or "") for s in scenes if isinstance(s, dict)}
    known = ids | scene_ids
    graph = {}
    for k, s in enumerate(scenes):
        if not isinstance(s, dict):
            continue
        refs = s.get("refs")
        if not isinstance(refs, list):
            continue
        if len(refs) > 8:
            problems.append(f"scene {k + 1} has {len(refs)} refs (max 8)")
        for r in refs:
            if str(r) not in known:
                problems.append(f"scene {k + 1} uses unknown ref '{r}'")
            elif str(r) in scene_ids:
                graph.setdefault(str(s.get("id") or f"scene {k + 1}"), []).append(str(r))
    cyc = _refs_cycle(graph)
    if cyc:
        problems.append("refs cycle: " + " -> ".join(cyc))
    return problems
