"""Infinite Movie · Story Writer (154a, contract v1): the LLM stages of the storyboard plan as
pure functions. Contract: docs/154-plan-storyboard-workflow.md + docs/154-plan-kompakt-fable.md
(scenes carry ids s1..sN, fixed, never renumbered, plus shot_auto, mood, intention, state, refs,
edit, drafts, pick; cast entries carry kind, refs, variants). Every LLM stage takes `ask=None` as
its LAST parameter (default llm_nodes.llm_gen, llm_nodes.py:172, temperature/seed from the LLM
cfg), so the stages are testable with a fake `ask` (no server, no GPU). Each stage has its system
prompt as a module constant and a parser; an unusable answer raises ValueError with the first 400
characters of the raw answer; think blocks before the JSON are ignored (llm_nodes.parse_storyboard,
llm_nodes.py:239). Stages: new_plan -> write_beats (LLM 1) -> write_cast (LLM 2) -> write_fields /
write_all_fields (LLM 3) -> image_prompt (code) -> write_image_prompts (LLM 5, 192) /
write_action_prompts (LLM 6, 192, vision - implemented in story_prompt_variants, kept here
as thin lazy-import wrappers) -> write_transition (LLM 4, vision) -> plan_text /
check_plan. The 192 variant stages keep the contract v1 scene fields additively
(prompt_variants / prompt_pick, action_variants / action_pick, images_stale - see
story_prompt_variants). add_scene / remove_scene manage the scene list (removed ids are dropped from refs);
snapshot / pick_draft keep up to 4 drafts of the scene text fields; every only=/per-scene rewrite
snapshots first. The LLM system prompts append the matching section of storyboard_skill.load()
(beats -> dramaturgy, cast -> flux, fields/transition -> camera). 213: the plan state helpers
live in storyboard_plan (revision, project_key, monotonic scene/asset ids, the archives) -
new_plan / add_scene / remove_scene delegate there; every stage mutation bumps the revision
(storyboard_plan.bump_revision); pick_draft sets draft_pick (the draft selection is separate
from the image pick - the picked image, files and refs are never touched); write_cast MERGES
the LLM answer into the existing cast (the manual and the accepted entries are protected -
never replaced or deleted, their fields never overwritten; fresh auto entries are unaccepted
and get no scene refs); write_image_prompts / write_action_prompts (story_prompt_variants)
take an optional variant_id (by keyword) for a targeted single-slot regeneration, and the
picked start-image prompt is written into edit on EVERY scene (also the ones with refs).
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
    "- not independent motifs. For each scene write: beat = ONE punchy sentence in present tense saying "
    "what HAPPENS in that scene - max 15 words, no filler; shot = the camera size (wide, medium, "
    "close-up, extreme close-up). "
    "Answer ONLY with this JSON:\n{schema}")

CAST_SYSTEM = (
    "You build the cast of a short film from its storyboard. The cast lists every character, object "
    "or place that appears in AT LEAST 2 scenes (details of a single scene are not cast). For each "
    "entry: name = a short label; look = ONE fixed visual description that stays identical in every "
    "scene - max 12 words, concise visual tags only (age, build, face, hair, clothing and colors - or "
    "material and light for objects and places). For each scene list the cast ids that appear in it. "
    "Answer ONLY with this JSON:\n{schema}")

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


def repair_json_object(text: str) -> str | None:
    """Best-effort repair of a JSON object answer the LLM cut off or dirtied (213: the model
    closed the array but forgot the final `}` - finish_reason stop, complete content, broken
    syntax). Returns a parseable object string, or None when no object can be recovered:
    - takes the text from the first `{`,
    - scans string-aware (quotes + escapes) with a bracket stack,
    - a balanced object that closes before the end -> that prefix (trailing chatter dropped),
    - all strings closed but brackets still open at the end -> strip a trailing comma and
      append the missing closers (the content is complete, only the syntax is broken),
    - a string left open -> the content itself is cut off mid-word -> None (no fabrication;
      the caller fails with its own clear error)."""
    s = str(text or "")
    start = s.find("{")
    if start < 0:
        return None
    s = s[start:]
    stack = []
    in_str = False
    esc = False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack or (stack[-1] == "{" and ch != "}") or (stack[-1] == "[" and ch != "]"):
                return None
            stack.pop()
            if not stack:
                prefix = s[:i + 1]
                head = prefix[:-1].rstrip()
                if head.endswith(","):   # a trailing comma before the final closer is not JSON
                    prefix = head[:-1] + ch
                return prefix
    if in_str:
        return None
    if not stack:
        return None
    out = s.rstrip()
    if out.endswith(","):
        out = out[:-1]
    for open_ch in reversed(stack):
        out += "}" if open_ch == "{" else "]"
    return out


def _parse_json(text: str) -> dict:
    """The JSON object of a raw LLM answer: think blocks and markdown fences are ignored (pattern
    llm_nodes.parse_storyboard, llm_nodes.py:239). A truncated or dirty answer is repaired first
    (repair_json_object). Unusable -> ValueError with the first 400 chars."""
    text = _THINK_RE.sub("", text or "")
    if "{" not in text:
        raise ValueError("no JSON object in the LLM answer: " + str(text)[:400])
    m = re.search(r"\{.*\}", text, flags=re.S)
    if m is not None:
        try:
            d = json.loads(m.group(0))
            if isinstance(d, dict):
                return d
        except json.JSONDecodeError:
            pass
    repaired = repair_json_object(text)
    if repaired is not None:
        try:
            d = json.loads(repaired)
            if isinstance(d, dict):
                return d
        except json.JSONDecodeError:
            pass
    raise ValueError("the LLM answer is not valid JSON: " + str(text)[:400])


def _copy_plan(plan: dict) -> dict:
    return copy.deepcopy(plan)


def _empty_scene(sid: str) -> dict:
    from . import story_prompt_variants  # lazy: the variant contract fields (192/193)
    scene = {"id": sid, "beat": "", "shot": "", "shot_auto": True, "mood": "", "intention": "",
             "cast": [], "subject": "", "object": "", "action": "", "foreground": "", "background": "",
             "style": "", "camera": {k: "" for k in CAMERA_KEYS}, "state": {}, "refs": [], "edit": "",
             "transition": "", "image": "", "image_src": "", "variants": [], "seed": 0,
             "drafts": [], "pick": 0}
    scene.update(story_prompt_variants.variant_scene_fields())
    return scene


def _scenes(plan: dict) -> list:
    scenes = plan.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError("the plan has no scenes list")
    return scenes


def _beats_lines(plan: dict, skip: int | None = None) -> str:
    return "\n".join(f"Scene {k + 1}: {s.get('beat') or '(empty)'}"
                     for k, s in enumerate(_scenes(plan)) if k != skip)


def new_plan(story: str, n: int = 4, style: str = "") -> dict:
    """Empty plan (contract v1 + the 213 state fields: revision 1, a stable project_key
    independent of the title, the monotonic scene/asset sequences, empty archives): version
    1, n scenes with the fixed ids s1..sN (never renumbered, never reused) and empty fields
    (camera with all 5 keys, state {}, refs [], drafts [], pick 0, image/image_src empty,
    variants [], seed 0). n is clamped 1-12. (213: delegates to storyboard_plan.new_plan.)"""
    from . import storyboard_plan
    return storyboard_plan.new_plan(story, n, style)


def add_scene(plan: dict, after_id=None) -> dict:
    """Insert a new empty scene after the scene with id after_id (None = append at the end).
    The new id is monotonic (s<scene_seq+1>) - removed and archived ids are never reused.
    Returns a NEW plan. (213: delegates to storyboard_plan.add_scene.)"""
    from . import storyboard_plan
    return storyboard_plan.add_scene(plan, after_id)


def remove_scene(plan: dict, scene_id) -> dict:
    """Disable the scene with this id: it moves to the plan's scene_archive (its full
    content and selections) and its id is dropped from every other scene's refs (and
    cast lists); restore_scene (storyboard_plan) brings it back. Returns a NEW plan.
    (213: delegates to storyboard_plan.remove_scene.)"""
    from . import storyboard_plan
    return storyboard_plan.remove_scene(plan, scene_id)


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
        from . import storyboard_plan
        storyboard_plan.bump_revision(out)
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
    visual description; per scene the cast ids (unknown ids dropped). 213: the answer is MERGED
    into the existing cast - the manual entries (origin manual) and the accepted entries are
    never replaced or deleted and their fields are never overwritten; an entry the answer names
    (case-insensitive) is updated in place (its id, origin, accepted, image records, refs and
    pick stay); the unmatched answer rows become new auto entries (origin auto, accepted False,
    empty refs - no scene ref is ever assigned automatically); the existing entries the answer
    does not name are kept. The existing manual/accepted/variant assets are listed in the prompt
    (id, name, kind) so the answer reuses their exact ids; the answer rows are mapped through a
    row_ids table pre-seeded with the existing ids and names. The scene cast lists are updated
    from the answer (only ids that exist after the merge) and the scene refs ids are kept in
    the scene cast lists. only='c2' -> only that entry is rewritten (id and scene
    assignments stay). Bumps the revision. Returns a NEW plan."""
    ask = ask or _default_ask
    scenes = _scenes(plan)
    n = len(scenes)
    out = _copy_plan(plan)
    from . import storyboard_plan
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
        storyboard_plan.bump_revision(out)
        return out
    schema = ('{"cast": [{"id": "c1", "name": "<short label>", "kind": "<character, object or place>", '
              '"look": "<fixed visual description>"}], '
              + ", ".join(f'"scene_{k + 1}": ["c1"]' for k in range(n)) + "}")
    existing_assets = [c for c in (plan.get("cast") or []) if isinstance(c, dict)
                       and (str(c.get("origin") or "auto") == "manual" or c.get("accepted")
                            or c.get("variants"))]
    prompt = f"Story: {plan.get('story') or ''}\nScenes:\n{_beats_lines(plan)}\n"
    if existing_assets:
        prompt += ("Existing assets (reuse their exact id and name in cast and scene_1..scene_N "
                   "when they appear):\n"
                   + "\n".join(f"- {c.get('id')}: {c.get('name')} ({c.get('kind') or 'character'})"
                               for c in existing_assets) + "\n")
    raw = ask(cfg, prompt + "JSON:",
              None, _system(CAST_SYSTEM.replace("{schema}", schema), "flux"), 400 + 150 * n)
    d = _parse_json(raw)
    cast = [c for c in (out.get("cast") or []) if isinstance(c, dict)]
    by_name = {}
    for c in cast:
        by_name.setdefault(str(c.get("name") or "").strip().lower(), c)
    out["cast"] = cast
    row_ids = {}
    for c in cast:
        cid_e = str(c.get("id") or "").strip()
        cname = str(c.get("name") or "").strip()
        if cid_e: row_ids[cid_e] = cid_e
        if cname: row_ids[cname] = cid_e
    for i, row in enumerate(d.get("cast") or []):
        if not isinstance(row, dict):
            continue
        look = str(row.get("look") or "").strip()
        if not look:
            raise ValueError(f"cast entry {i + 1} has no look: {str(raw)[:400]}")
        name = str(row.get("name") or "").strip()
        match = by_name.get(name.lower()) if name else None
        response_id = str(row.get("id") or "").strip()
        if match is not None:
            row_ids[response_id] = str(match.get("id") or "")
            row_ids[name] = str(match.get("id") or "")
        if match is not None and (str(match.get("origin") or "auto") == "manual"
                                  or match.get("accepted") or match.get("variants")):
            continue   # protected: the entry is kept as-is, the answer row is ignored
        if match is not None:
            protected_fields = match.get("manual_fields") or []
            if "look" not in protected_fields:
                match["look"] = look
            if name and "name" not in protected_fields:
                match["name"] = name
            kind = str(row.get("kind") or "").strip()
            if kind and "kind" not in protected_fields:
                match["kind"] = kind
            continue
        cid = storyboard_plan.allocate_asset_id(out)
        row_ids[response_id] = cid
        row_ids[name] = cid
        entry = {"id": cid, "name": name or f"cast {i + 1}",
                            "kind": str(row.get("kind") or "").strip(),
                            "look": look, "refs": [], "variants": [], "pick": 0,
                            "origin": "auto", "accepted": False}
        cast.append(entry)
        by_name[name.lower()] = entry
    ids = {str(c.get("id") or "") for c in out["cast"]}
    for k in range(n):
        row = d.get(f"scene_{k + 1}")
        if not isinstance(row, list):
            row = []
        mapped = [row_ids.get(str(x), str(x)) for x in row]
        ref_keep = [str(r) for r in (out["scenes"][k].get("refs") or []) if str(r) in ids]
        out["scenes"][k]["cast"] = list(dict.fromkeys([*(x for x in mapped if x in ids), *ref_keep]))
    storyboard_plan.bump_revision(out)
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
            if isinstance(c, dict)
            and (str(c.get("look") or "").strip() or str(c.get("name") or "").strip())]
    cast_lines = "\n".join(f"{c.get('name') or '?'}: {str(c.get('look') or '').strip() or '(reference image)'}"
                           for c in cast)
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
    if not isinstance(s.get("camera"), dict):
        s["camera"] = {k: "" for k in CAMERA_KEYS}
    for f in CAMERA_KEYS:
        s["camera"][f] = str(cam.get(f) or "").strip()
    if not s.get("shot_auto", True) and str(s.get("shot") or "").strip():
        s["camera"]["shot"] = str(s["shot"]).strip()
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
    max 4 drafts, the oldest drops; the picks are not touched. Bumps the revision (213).
    Returns a NEW plan."""
    out = _copy_plan(plan)
    s = next((s for s in _scenes(out) if isinstance(s, dict)
              and str(s.get("id") or "") == str(scene_id)), None)
    if s is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    draft = {f: copy.deepcopy(s.get(f)) for f in DRAFT_KEYS}
    drafts = list(s.get("drafts") or [])
    drafts.append(draft)
    s["drafts"] = drafts[-4:]
    from . import storyboard_plan
    storyboard_plan.bump_revision(out)
    return out


def pick_draft(plan: dict, scene_id, i) -> dict:
    """Restore draft i of the scene with this id into the scene's text fields and set
    draft_pick = i (213: the draft selection is separate from the image pick - the picked
    image, files and refs are never touched). Bumps the revision. Returns a NEW plan."""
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
    s["draft_pick"] = i
    from . import storyboard_plan
    storyboard_plan.bump_revision(out)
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
    from . import storyboard_plan
    if k >= len(scenes) - 1:
        out["scenes"][k]["transition"] = ""
        storyboard_plan.bump_revision(out)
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
    storyboard_plan.bump_revision(out)
    return out


# 192/193: the prompt variant stages live in story_prompt_variants (module split, 193);
# these thin wrappers keep the import surface (writer_nodes, the tests).

def write_image_prompts(cfg: dict, plan: dict, k, counts=None, ask=None, variant_id=None) -> dict:
    """LLM 5 (192): the start-image prompt variants of scene k
    (story_prompt_variants.write_image_prompts). 213: variant_id (by keyword, AFTER ask) =
    the targeted single-slot regeneration (e.g. 's3-p2')."""
    from . import story_prompt_variants
    return story_prompt_variants.write_image_prompts(cfg, plan, k, counts=counts, ask=ask,
                                                     variant_id=variant_id)


def write_action_prompts(cfg: dict, plan: dict, k, counts=None, images=None, ask=None,
                         variant_id=None) -> dict:
    """LLM 6 (192, 193): the Director/action prompt variants of scene k
    (story_prompt_variants.write_action_prompts). 213: variant_id (by keyword, AFTER ask) =
    the targeted single-slot regeneration (e.g. 's3-a1')."""
    from . import story_prompt_variants
    return story_prompt_variants.write_action_prompts(cfg, plan, k, counts=counts, images=images,
                                                      ask=ask, variant_id=variant_id)


def picked_image_file(plan: dict, k) -> str:
    """The picked (or last) variant file of scene k (story_prompt_variants.picked_image_file)."""
    from . import story_prompt_variants
    return story_prompt_variants.picked_image_file(plan, k)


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
