"""Infinite Movie · Story Writer (192, 193): the prompt variant stages of the storyboard plan
(start-image prompts + processual Director/action prompts) as pure functions, split out of
story_writer.py to keep both modules small (story_writer keeps thin lazy-import wrappers for
the import surface). The scene contract (contract v1) is additive: prompt_variants /
prompt_pick (the picked one is scene.edit) and action_variants / action_pick (the picked one
is scene.transition), plus images_stale; locked variants are kept by their stable id
(<scene-id>-p<n> / <scene-id>-a<n>), only the unlocked slots are generated, and the source
fingerprints (prompt_src / action_src) mark variants stale when the source fields change.
Every stage takes `ask=None` as its LAST parameter (default story_writer._default_ask,
llm_nodes.llm_gen, llm_nodes.py:172), so the stages are testable with a fake `ask` (no
server, no GPU). 193: the action stage generates the configured count for EVERY scene,
including the last - each selected scene image gets its own Director/action prompt, exported
as <title>_NN.txt; the legacy pair-to-pair write_transition (scene k -> k+1) still blanks
the last scene. 213: the counts are clamped 1-4 (storyboard_plan.clamp_variant_count);
the source fingerprints additionally cover the render format (aspect, long_side from the
settings dict) and the detailed refs (per ref: id + picked rendered file + seed/version);
a count shrink archives the trimmed slots in the scene's variant_archive (the inactive data
is preserved, restored first by the next grow); the picked start-image prompt is written
into edit on EVERY scene (also the ones with refs); and an optional variant_id (by keyword,
AFTER ask) does a targeted single-slot regeneration - exactly one unlocked slot is rewritten,
nothing else changes (no other slot, no fingerprints, no images_stale, no count change).
"""

from __future__ import annotations

import hashlib
import json

from . import storyboard_plan, story_writer

def variant_scene_fields() -> dict:
    """The 192 variant contract fields of a new scene (additive - optional for legacy plans,
    check_plan does not require them): the picked prompt variant is scene.edit (213: on every
    scene, also the ones with refs), the picked action variant is scene.transition; the source
    fingerprints are internal (stale detection)."""
    return {"prompt_variants": [], "prompt_pick": 0, "action_variants": [], "action_pick": 0,
            "images_stale": False, "prompt_src": "", "action_src": ""}


def _picked_variant(record: dict):
    """The picked (or last) variant record of a scene or cast entry (the 'variants' list, the
    'pick' index; None when the record has no variants)."""
    variants = [v for v in (record.get("variants") or []) if isinstance(v, dict)]
    if not variants:
        return None
    try:
        pick = int(record.get("pick") or 0)
    except (TypeError, ValueError):
        pick = 0
    if not (0 <= pick < len(variants)):
        pick = len(variants) - 1
    return variants[pick]


def picked_image_file(plan: dict, k) -> str:
    """The picked (or last) variant file of scene k (the file name, as the Artist stores it;
    '' when the scene has no variants)."""
    scenes = story_writer._scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    rec = _picked_variant(scenes[k])
    return str(rec.get("file") or "").strip() if rec else ""


def _refs_src(plan: dict, k: int) -> list:
    """The reference sources of scene k (213, part of the variant source fingerprints): per
    ref the reference id, the picked rendered file and its seed (version) - a cast ref is the
    picked variant of the cast entry, a scene ref the picked variant of the referenced scene,
    an unknown ref contributes its id only."""
    s = story_writer._scenes(plan)[k]
    scenes = story_writer._scenes(plan)
    by_cast = {str(c.get("id") or ""): c for c in (plan.get("cast") or []) if isinstance(c, dict)}
    out = []
    for r in (s.get("refs") or []):
        rid = str(r)
        rec = _picked_variant(by_cast[rid]) if rid in by_cast else None
        if rec is None and rid not in by_cast:
            ref_scene = next((x for x in scenes if isinstance(x, dict)
                              and str(x.get("id") or "") == rid), None)
            rec = _picked_variant(ref_scene) if ref_scene is not None else None
        try:
            seed = int(rec.get("seed") or 0) if rec else 0
        except (TypeError, ValueError):
            seed = 0
        out.append({"id": rid, "file": str(rec.get("file") or "").strip() if rec else "",
                    "seed": seed})
    return out


def _image_prompt_src(plan: dict, k: int, counts=None) -> dict:
    """The source fields of the start-image prompt variants of scene k (the fingerprint base):
    the fields image_prompt uses plus the story and the beat (the context the variants stay
    faithful to), and (213) the render format (aspect, long_side from the settings dict) and
    the detailed refs (id + picked file + seed/version)."""
    s = story_writer._scenes(plan)[k]
    cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
    by_id = {str(c.get("id") or ""): c for c in (plan.get("cast") or []) if isinstance(c, dict)}
    state = s.get("state") if isinstance(s.get("state"), dict) else {}
    cast = []
    for cid in (s.get("cast") or []):
        c = by_id.get(str(cid))
        if not c:
            continue
        name = str(c.get("name") or "").strip()
        cast.append([name, str(c.get("look") or "").strip(), str(state.get(name) or "").strip()])
    counts = counts or {}
    return {"story": str(plan.get("story") or "").strip(),
            "beat": str(s.get("beat") or "").strip(),
            "subject": str(s.get("subject") or "").strip(),
            "object": str(s.get("object") or "").strip(),
            "action": str(s.get("action") or "").strip(),
            "foreground": str(s.get("foreground") or "").strip(),
            "background": str(s.get("background") or "").strip(),
            "style": str(s.get("style") or "").strip() or str(plan.get("style") or "").strip(),
            "camera": [str(cam.get(f) or "").strip() for f in story_writer.CAMERA_KEYS],
            "shot": str(s.get("shot") or "").strip(),
            "cast": cast,
            "aspect": str(counts.get("aspect") or ""),
            "long_side": str(counts.get("long_side") or ""),
            "refs": _refs_src(plan, k)}


def _action_prompt_src(plan: dict, k: int, counts=None) -> dict:
    """The source fields of the Director/action prompt variants of scene k (the fingerprint
    base): the beat, the picked rendered image (file + seed/version), the picked start-image
    prompt text, and (213) the render format (aspect, long_side) and the detailed refs."""
    s = story_writer._scenes(plan)[k]
    rec = _picked_variant(s)
    pvariants = [v for v in (s.get("prompt_variants") or []) if isinstance(v, dict)]
    ptext = ""
    if pvariants:
        try:
            ppick = int(s.get("prompt_pick") or 0)
        except (TypeError, ValueError):
            ppick = 0
        if not (0 <= ppick < len(pvariants)):
            ppick = 0
        ptext = str(pvariants[ppick].get("text") or "").strip()
    counts = counts or {}
    return {"beat": str(s.get("beat") or "").strip(),
            "image": str(rec.get("file") or "").strip() if rec else "",
            "image_seed": int(rec.get("seed") or 0) if rec else 0,
            "prompt": str(s.get("edit") or "").strip() or ptext,
            "shot": str(s.get("shot") or "").strip(),
            "aspect": str(counts.get("aspect") or ""),
            "long_side": str(counts.get("long_side") or ""),
            "refs": _refs_src(plan, k)}


def _src_hash(src: dict) -> str:
    """A stable fingerprint of a source-fields dict (16 hex chars)."""
    return hashlib.sha1(json.dumps(src, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _prepare_slots(scene: dict, vkind: str, count: int) -> list:
    """213: the variant slots of a scene prepared for a FULL generation (vkind
    "image_prompt" / "action") at count: records beyond count are trimmed into the scene's
    variant_archive (the inactive data is preserved, same as
    storyboard_plan.set_variant_count), a grow restores the archived slots first (front
    first) and fills the rest with empty slots. Mutates the scene (the caller works on a
    copy)."""
    return storyboard_plan.reconcile_variant_slots(scene, vkind, count)


def _merge_variants(scene: dict, kind: str, count: int, texts: list, src_changed: bool) -> list:
    """The new variant records of a scene (kind 'p' = prompt_variants, 'a' = action_variants):
    the stable ids <scene-id>-<kind><n>; a locked record is kept by id (its text is never
    replaced), an unlocked record takes the next new text, a missing record is created, the
    list is trimmed to count. src_changed -> every kept record is marked stale (the new texts
    are fresh). texts = the new texts of the UNLOCKED slots only, in slot order. The picked
    index (prompt_pick / action_pick) is carried over when still valid, else 0."""
    sid = str(scene.get("id") or "")
    key = "prompt_variants" if kind == "p" else "action_variants"
    pick_key = "prompt_pick" if kind == "p" else "action_pick"
    records = _prepare_slots(scene, "image_prompt" if kind == "p" else "action", count)
    by_id = {str(v.get("id") or ""): v for v in records}
    slots = [(str(v["id"]), bool(v.get("locked"))) for v in records]
    unlocked = sum(1 for _vid, locked in slots if not locked)
    if len(texts) != unlocked:
        raise ValueError(f"the LLM answer has {len(texts)} variants, expected {unlocked} "
                         f"(the unlocked slots of {key})")
    out = []
    ti = 0
    for vid, locked in slots:
        if locked:
            rec = by_id[vid]
            rec["stale"] = bool(rec.get("stale")) or src_changed
            out.append(rec)
        else:
            out.append({"id": vid, "text": str(texts[ti]).strip(), "locked": False, "stale": False})
            ti += 1
    scene[key] = out
    try:
        pick = int(scene.get(pick_key) or 0)
    except (TypeError, ValueError):
        pick = 0
    scene[pick_key] = pick if 0 <= pick < count else 0
    return out


def _variant_texts(raw, vkind: str, unlocked: int) -> list:
    """The variant texts of an LLM answer for the variant kind (215d: the answer follows
    the output_template of prompts/templates.json - 'image_prompt' -> stage 4_image_prompts,
    key 'image_prompts', joined '. '; 'action' -> stage 5_action_prompts, key
    'action_prompts', joined ', '): prompt_templates.parse (the top-level keys of the stage
    output_template must be present), each list element joined field by field
    (prompt_templates.join), empty results dropped, at most unlocked; fewer -> ValueError
    with the first 400 characters."""
    from . import prompt_templates
    stage, key, glue = ({"image_prompt": ("4_image_prompts", "image_prompts", ". "),
                         "action": ("5_action_prompts", "action_prompts", ", ")}[vkind])
    d = prompt_templates.parse(stage, raw)
    rows = d.get(key)
    if not isinstance(rows, list):
        raise ValueError(f"no {key} list in the LLM answer: {str(raw)[:400]}")
    texts = [prompt_templates.join(r, glue) for r in rows]
    texts = [t for t in texts if t]
    if len(texts) < unlocked:
        raise ValueError(f"the LLM answer has {len(texts)} variants, expected {unlocked}: "
                         f"{str(raw)[:400]}")
    return texts[:unlocked]


def _image_prompt_user(out: dict, k: int, count: int, prefix: str = "") -> str:
    """Build the user prompt for start-image variant generation (215d: the stage
    4_image_prompts input - the scene fields incl. light, only the cast entries of the
    scene with a look, the reference slots as before), preserving FLUX image N refs."""
    s = out["scenes"][k]
    by_id = {str(c.get("id") or ""): c for c in (out.get("cast") or []) if isinstance(c, dict)}
    by_scene = {str(sc.get("id") or ""): sc for sc in (out.get("scenes") or []) if isinstance(sc, dict)}
    ref_lines = []
    for idx, rid in enumerate(s.get("refs") or [], 1):
        rec = by_id.get(str(rid))
        if rec:
            ref_lines.append(f"image {idx} = {rec.get('name') or rid}: {rec.get('look') or ''}".rstrip(": "))
        elif str(rid) in by_scene:
            ref_lines.append(f"image {idx} = previous scene {rid}")
    light = str(s.get("light") or "").strip()
    in_scene = {str(c) for c in (s.get("cast") or [])}
    cast = [c for c in (out.get("cast") or []) if isinstance(c, dict) and str(c.get("look") or "").strip()
            and (not in_scene or str(c.get("id") or "") in in_scene)]
    cast_lines = "\n".join(f"{c.get('name') or '?'}: {c.get('look') or ''}".rstrip() for c in cast)
    return (
        f"Story: {out.get('story') or ''}\n"
        f"Scene {k + 1} ({s.get('shot') or 'auto'}): {s.get('beat') or ''}\n"
        + (f"Light: {light}\n" if light else "")
        + f"Base image prompt of the scene:\n{story_writer.image_prompt(out, k) or '(empty)'}\n"
        + ("Reference slots (address them as 'the <name> from image N'):\n" + "\n".join(ref_lines) + "\n" if ref_lines else "No reference slots.\n")
        + (f"Cast visible in this scene (describe each by its look):\n{cast_lines}\n" if cast_lines else "")
        + (prefix if prefix else "")
        + f"Write {count} start-image prompt variants.\nJSON:"
    )


def _targeted_variant(cfg: dict, plan: dict, k: int, vkind: str, ask, variant_id, images=None) -> dict:
    """213: the targeted single-slot regeneration. Exactly ONE unlocked variant slot of scene k
    (variant_id = <scene-id>-<p|a><n>, the scene prefix must match scene k) is rewritten: its
    text is replaced and its stale flag cleared. Nothing else changes - no other slot, no
    source fingerprint (prompt_src / action_src), no images_stale, no count change, no other
    scene. The effective prompt/transition is recomputed from the picked variant. Bumps the
    revision. Returns a NEW plan."""
    kind, _num, sid = storyboard_plan.variant_slot(variant_id)
    if kind != vkind:
        raise ValueError(f"variant '{variant_id}' is an {kind} slot, this stage writes {vkind} slots")
    scenes = story_writer._scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    s = scenes[k]
    if str(s.get("id") or "") != sid:
        raise ValueError(f"variant '{variant_id}' belongs to scene '{sid}', "
                         f"the stage addresses scene '{str(s.get('id') or '')}' (scene {k + 1})")
    out = story_writer._copy_plan(plan)
    os_ = out["scenes"][k]
    key = "prompt_variants" if vkind == "image_prompt" else "action_variants"
    rec = next((v for v in (os_.get(key) or []) if isinstance(v, dict)
                and str(v.get("id") or "") == str(variant_id)), None)
    if rec is None:
        raise ValueError(f"variant '{variant_id}' is not in scene {k + 1}")
    if rec.get("locked"):
        raise ValueError(f"variant '{variant_id}' is locked - unlock it before regenerating")
    ask = ask or story_writer._default_ask
    from . import prompt_templates
    if vkind == "image_prompt":
        raw = ask(cfg,
                  _image_prompt_user(out, k, 1, f"(replacing variant {variant_id})\n"),
                  None, prompt_templates.system("4_image_prompts", variant_count=1,
                                                scene_number=k + 1), 400)
    else:
        src = _action_prompt_src(out, k)
        ask_images = list(images or [])
        if ask_images:
            context = "The image is the first frame of the shot (the picked rendered still)."
        else:
            context = f"The still of the shot (the picked start-image prompt): {src.get('prompt') or '(empty)'}"
        raw = ask(cfg, f"Scene {k + 1} beat: {os_.get('beat') or ''}\n{context}\n"
                       f"(replacing variant {variant_id})\nWrite 1 processual action prompts.\nJSON:",
                  ask_images or None,
                  prompt_templates.system("5_action_prompts", variant_count=1,
                                          scene_number=k + 1), 200)
    texts = _variant_texts(raw, vkind, 1)
    rec["text"] = str(texts[0]).strip()
    rec["stale"] = False
    pick_key = "prompt_pick" if vkind == "image_prompt" else "action_pick"
    try:
        pick = int(os_.get(pick_key) or 0)
    except (TypeError, ValueError):
        pick = 0
    if not (0 <= pick < len(os_[key])):
        pick = 0
    os_[pick_key] = pick
    if vkind == "image_prompt":
        os_["edit"] = str(os_["prompt_variants"][pick].get("text") or "")
    else:
        os_["transition"] = str(os_["action_variants"][pick].get("text") or "")
    storyboard_plan.bump_revision(out)
    return out


def write_image_prompts(cfg: dict, plan: dict, k, counts=None, ask=None, variant_id=None) -> dict:
    """LLM 5 (192): image_prompt_count (1-4, default 3) start-image prompt variants of scene k
    (stable ids <scene-id>-p<n>): faithful to the scene and cast, small controlled variation.
    Locked variants are kept by id (their text is never sent as a replacement); only the
    unlocked slots are generated (all locked -> no LLM call); the picked index is carried over
    when still valid; when the source fields changed since the last run, the kept variants are
    marked stale and images_stale is set (sticky, only when the scene has rendered images -
    the images are from the old source). The picked variant's text is written into edit (the
    Artist's render path) on EVERY scene - 213: also the scenes with refs. A count shrink
    archives the trimmed slots in the scene's variant_archive, a grow restores them first.
    counts: a settings dict (image_prompt_count, clamped 1-4; aspect / long_side join the
    source fingerprint). variant_id (213, by keyword, AFTER ask): the targeted single-slot
    regeneration - exactly that one unlocked slot is rewritten, nothing else changes.
    Bumps the revision. Returns a NEW plan."""
    scenes = story_writer._scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    if variant_id:
        return _targeted_variant(cfg, plan, k, "image_prompt", ask, str(variant_id))
    out = story_writer._copy_plan(plan)
    s = out["scenes"][k]
    n = storyboard_plan.clamp_variant_count((counts or {}).get("image_prompt_count"), 3)
    src_hash = _src_hash(_image_prompt_src(out, k, counts))
    src_changed = str(s.get("prompt_src") or "") != src_hash
    sid = str(s.get("id") or "")
    _prepare_slots(s, "image_prompt", n)
    by_id = {str(v.get("id") or ""): v for v in (s.get("prompt_variants") or []) if isinstance(v, dict)}
    unlocked_n = sum(1 for rec in s["prompt_variants"] if not rec.get("locked"))
    if unlocked_n:
        ask = ask or story_writer._default_ask
        from . import prompt_templates
        raw = ask(cfg,
                  _image_prompt_user(out, k, unlocked_n),
                  None, prompt_templates.system("4_image_prompts", variant_count=unlocked_n,
                                                scene_number=k + 1), 300 * unlocked_n + 100)
        texts = _variant_texts(raw, "image_prompt", unlocked_n)
    else:
        texts = []
    _merge_variants(s, "p", n, texts, src_changed)
    s["prompt_src"] = src_hash
    # the rendered images are from the old source (only when something was rendered);
    # sticky - the UI clears it after a re-render.
    rendered = any(str(v.get("file") or "").strip()
                   for v in (s.get("variants") or []) if isinstance(v, dict))
    s["images_stale"] = bool(s.get("images_stale") or False) or (src_changed and rendered)
    # 213: edit = the picked start-image prompt on EVERY scene (the Artist's render path);
    # a scene with refs keeps its refs - the Artist decides the render op from them.
    pvariants = s.get("prompt_variants") or []
    if pvariants:
        s["edit"] = str(pvariants[s["prompt_pick"]].get("text") or "")
    storyboard_plan.bump_revision(out)
    return out


def write_action_prompts(cfg: dict, plan: dict, k, counts=None, images=None, ask=None,
                         variant_id=None) -> dict:
    """LLM 6 (192, 193): director_prompt_count (1-4, default 2) processual Director/action
    prompt variants of scene k (stable ids <scene-id>-a<n>): the motion proceeding FROM the
    picked rendered still, not a restatement of it. images = [the picked rendered image file
    path] (the visual context, as write_transition takes them); without a valid image the
    picked start-image prompt text + the beat go in as textual context. Locked variants are
    kept by id, only the unlocked slots are generated, the picked index is carried over when
    still valid, and the picked variant's text is written into transition (the exported
    <title>_NN.txt) on EVERY scene, including the last (193: each selected scene image gets
    its own Director/action prompt; the legacy pair-to-pair write_transition still blanks the
    last scene). A count shrink archives the trimmed slots in the scene's variant_archive, a
    grow restores them first. counts: a settings dict (director_prompt_count, clamped 1-4;
    aspect / long_side join the source fingerprint). variant_id (213, by keyword, AFTER ask):
    the targeted single-slot regeneration - exactly that one unlocked slot is rewritten,
    nothing else changes. Bumps the revision. Returns a NEW plan."""
    scenes = story_writer._scenes(plan)
    k = int(k)
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    if variant_id:
        return _targeted_variant(cfg, plan, k, "action", ask, str(variant_id), images=images)
    out = story_writer._copy_plan(plan)
    s = out["scenes"][k]
    n = storyboard_plan.clamp_variant_count((counts or {}).get("director_prompt_count"), 2)
    src = _action_prompt_src(out, k, counts)
    src_hash = _src_hash(src)
    src_changed = str(s.get("action_src") or "") != src_hash
    sid = str(s.get("id") or "")
    _prepare_slots(s, "action", n)
    by_id = {str(v.get("id") or ""): v for v in (s.get("action_variants") or []) if isinstance(v, dict)}
    unlocked_n = sum(1 for rec in s["action_variants"] if not rec.get("locked"))
    if unlocked_n:
        ask = ask or story_writer._default_ask
        from . import prompt_templates
        ask_images = list(images or [])
        if ask_images:
            context = "The image is the first frame of the shot (the picked rendered still)."
        else:
            context = f"The still of the shot (the picked start-image prompt): {src.get('prompt') or '(empty)'}"
        prompt_text = f"Scene {k + 1} beat: {s.get('beat') or ''}\n{context}\nWrite {unlocked_n} processual action prompts.\nJSON:"
        sys_prompt = prompt_templates.system("5_action_prompts", variant_count=unlocked_n,
                                             scene_number=k + 1)
        raw = ask(cfg, prompt_text, ask_images or None, sys_prompt, 150 * unlocked_n + 60)
        texts = _variant_texts(raw, "action", unlocked_n)
        still_words = {w for w in str(src.get("prompt") or "").lower().split() if len(w) > 2}
        def _too_similar(t):
            ws = {w for w in str(t or "").lower().split() if len(w) > 2}
            return bool(still_words and ws and (len(ws & still_words) / len(ws)) >= 0.6)
        if any(_too_similar(t) for t in texts):
            raw = ask(cfg,
                      prompt_text + "\nIMPORTANT: Do NOT paraphrase the static image prompt. Describe ONLY the motion and action.",
                      ask_images or None, sys_prompt, 150 * unlocked_n + 60)
            texts = _variant_texts(raw, "action", unlocked_n)
    else:
        texts = []
    _merge_variants(s, "a", n, texts, src_changed)
    s["action_src"] = src_hash
    av = s.get("action_variants") or []
    if av:
        s["transition"] = str(av[s["action_pick"]].get("text") or "")
    storyboard_plan.bump_revision(out)
    return out
