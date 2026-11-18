"""Infinite Movie · Storyboard plan state (213-P1): the pure plan-state helpers of the
storyboard plan, split out of story_writer.py so the browser can mirror them one-to-one
(web/im_storyboard_state.js, same names in camelCase). The plan gains FIVE state fields
(additive - optional for legacy plans, check_plan does not require them):
  - revision    int, starts at 1; EVERY plan mutation increments it by exactly 1
  - project_key 12 hex chars (uuid4), assigned once in new_plan and never changed by any
                helper - it is independent of the title (and of the story)
  - scene_seq   the monotonic scene id counter (the next scene id is s<scene_seq+1>);
                removed or archived ids are never reused
  - asset_seq   the monotonic cast/asset id counter (the next id is c<asset_seq+1>)
  - scene_archive  the disabled scenes (remove_scene / set_scene_count shrink), in
                removal order; restore_scene / set_scene_count grow bring them back
                (front first) with their full content and selections
Every scene gains variant_archive (a dict keyed by the variant kind "image_prompt" /
"image" / "action"): the variant slots trimmed by a count shrink, restored first by the
next count grow. Every cast entry gains origin ("manual" | "auto") and accepted (bool);
manual entries and accepted auto entries are protected by write_cast's merge (it never
replaces or deletes them, never overwrites their fields, and never assigns scene refs
to them). All helpers take the plan and return a NEW plan (deep copy - the input is
never mutated); a plan without the state fields (legacy) is upgraded in place on the
copy. The merge helpers (merge_response / merge_scene_response) protect the user's
plan against stale LLM responses: a response is only applied when the plan it was
computed on (base_revision) still matches the current plan's revision.
"""

from __future__ import annotations

import copy
import re
import uuid

from . import story_writer

SCENE_MIN = 1
SCENE_MAX = 12
SCENE_DEFAULT = 4
VARIANT_MIN = 1
VARIANT_MAX = 4
DEFAULT_VARIANT_COUNTS = {"image_prompt_count": 3, "image_variant_count": 3, "director_prompt_count": 2}
# The variant kind -> (the scene list field, the pick field, the default count).
VARIANT_KINDS = {
    "image_prompt": ("prompt_variants", "prompt_pick", DEFAULT_VARIANT_COUNTS["image_prompt_count"]),
    "image": ("variants", "pick", DEFAULT_VARIANT_COUNTS["image_variant_count"]),
    "action": ("action_variants", "action_pick", DEFAULT_VARIANT_COUNTS["director_prompt_count"]),
}
# The settings key that configures the count of each variant kind.
KIND_COUNT_KEY = {"image_prompt": "image_prompt_count", "image": "image_variant_count",
                  "action": "director_prompt_count"}


def _copy(plan: dict) -> dict:
    return copy.deepcopy(plan)


def _scenes(plan: dict) -> list:
    return story_writer._scenes(plan)


def _as_int(value, default: int = 0) -> int:
    try:
        if isinstance(value, str) and not re.fullmatch(r"[+-]?[0-9]+", value.strip()):
            return default
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def revision(plan: dict) -> int:
    """The plan's revision counter (0 when absent - legacy plans)."""
    return _as_int(plan.get("revision"))


def project_key(plan: dict) -> str:
    """The stable project key (12 hex chars, independent of the title); '' when absent."""
    return str(plan.get("project_key") or "")


def bump_revision(plan: dict) -> None:
    """Increment the plan's revision by exactly 1 (every plan mutation calls this once)."""
    plan["revision"] = revision(plan) + 1


_bump = bump_revision


def _scene_nums(scenes: list) -> int:
    """The highest scene number in the id list (0 when none parses)."""
    nums = [int(m.group(1)) for s in scenes if isinstance(s, dict)
            for m in [re.match(r"s(\d+)$", str(s.get("id") or ""))] if m]
    return max(nums, default=0)


def _asset_nums(cast: list) -> int:
    """The highest cast number in the id list (0 when none parses)."""
    nums = [int(m.group(1)) for c in cast if isinstance(c, dict)
            for m in [re.match(r"c(\d+)$", str(c.get("id") or ""))] if m]
    return max(nums, default=0)


def _new_scene(sid: str) -> dict:
    """A new scene: the contract v1 empty scene (story_writer._empty_scene) plus the 213
    state fields (draft_pick 0, empty variant_archive)."""
    scene = story_writer._empty_scene(sid)
    scene["draft_pick"] = 0
    scene["variant_archive"] = {}
    return scene


def clamp_scene_count(value, default: int = SCENE_DEFAULT) -> int:
    """An int scene count clamped to 1-12 (non-numeric -> default)."""
    return max(SCENE_MIN, min(SCENE_MAX, _as_int(value, default)))


def clamp_variant_count(value, default: int) -> int:
    """An int variant count clamped to 1-4 (non-numeric -> default)."""
    return max(VARIANT_MIN, min(VARIANT_MAX, _as_int(value, default)))


def new_plan(story: str, n: int = SCENE_DEFAULT, style: str = "") -> dict:
    """A new plan (contract v1 + the 213 state fields): n scenes with the fixed ids
    s1..sN (never renumbered, never reused), revision 1, a fresh stable project_key
    (independent of the title), scene_seq = n, asset_seq 0, empty scene_archive.
    n is clamped 1-12."""
    n = clamp_scene_count(n)
    plan = {"version": 1, "story": str(story or ""), "style": str(style or ""), "n": n, "cast": []}
    plan["scenes"] = [_new_scene(f"s{k + 1}") for k in range(n)]
    plan["revision"] = 1
    plan["project_key"] = uuid.uuid4().hex[:12]
    plan["scene_seq"] = n
    plan["asset_seq"] = 0
    plan["scene_archive"] = []
    return plan


def next_scene_id(plan: dict) -> str:
    """The next scene id: s<scene_seq+1> (a legacy plan without scene_seq falls back to
    the max of the current scene numbers + 1)."""
    seq = _as_int(plan.get("scene_seq"), _scene_nums(_scenes(plan)))
    return f"s{seq + 1}"


def next_asset_id(plan: dict) -> str:
    """The next cast/asset id: c<asset_seq+1> (a legacy plan without asset_seq falls back
    to the max of the current cast numbers + 1)."""
    seq = _as_int(plan.get("asset_seq"), _asset_nums(plan.get("cast") or []))
    return f"c{seq + 1}"


def allocate_asset_id(plan: dict) -> str:
    """The next cast/asset id (c<asset_seq+1>), with the sequence synced to the current
    cast list and advanced - for the caller that creates the entry (mutates the plan)."""
    plan["asset_seq"] = max(_as_int(plan.get("asset_seq")), _asset_nums(plan.get("cast") or []))
    cid = f"c{plan['asset_seq'] + 1}"
    plan["asset_seq"] += 1
    return cid


_VARIANT_RE = re.compile(r"^(.+)-([pa])(\d+)$")


def variant_slot(variant_id):
    """The (kind, slot number, scene id) of a variant id (<scene-id>-<p|a><n>): 'p' ->
    'image_prompt', 'a' -> 'action'. Unusable -> ValueError with the id."""
    m = _VARIANT_RE.match(str(variant_id or "").strip())
    if m is None:
        raise ValueError(f"the variant id '{variant_id}' is not a variant id "
                         "(<scene-id>-p<n> or <scene-id>-a<n>)")
    return ("image_prompt" if m.group(2) == "p" else "action"), int(m.group(3)), m.group(1)


def add_scene(plan: dict, after_id=None) -> dict:
    """Insert a new empty scene after the scene with id after_id (None = append at the
    end). The new id is monotonic (s<scene_seq+1>) - removed and archived ids are never
    reused. Bumps the revision. Returns a NEW plan."""
    if len(_scenes(plan)) >= SCENE_MAX:
        raise ValueError("scene count must stay within 1-12")
    out = _copy(plan)
    scenes = _scenes(out)
    out["scene_seq"] = max(_as_int(out.get("scene_seq")), _scene_nums(scenes))
    scene = _new_scene(f"s{out['scene_seq'] + 1}")
    out["scene_seq"] += 1
    if after_id is None:
        scenes.append(scene)
    else:
        idx = next((i for i, s in enumerate(scenes)
                    if isinstance(s, dict) and str(s.get("id") or "") == str(after_id)), None)
        if idx is None:
            raise ValueError(f"scene id {after_id} is not in the plan")
        scenes.insert(idx + 1, scene)
    out["n"] = len(scenes)
    _bump(out)
    return out


def remove_scene(plan: dict, scene_id) -> dict:
    """Disable the scene with this id: it moves to the plan's scene_archive (its full
    content and selections) and its id is dropped from every other scene's refs (and
    cast lists). restore_scene brings it back. Bumps the revision. Returns a NEW plan."""
    if len(_scenes(plan)) <= SCENE_MIN:
        raise ValueError("scene count must stay within 1-12")
    out = _copy(plan)
    scenes = _scenes(out)
    idx = next((i for i, s in enumerate(scenes)
                if isinstance(s, dict) and str(s.get("id") or "") == str(scene_id)), None)
    if idx is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    scene = scenes.pop(idx)
    for s in scenes:
        if not isinstance(s, dict):
            continue
        refs = s.get("refs")
        if isinstance(refs, list):
            s["refs"] = [r for r in refs if str(r) != str(scene_id)]
        cast = s.get("cast")
        if isinstance(cast, list):
            s["cast"] = [c for c in cast if str(c) != str(scene_id)]
    out.setdefault("scene_archive", []).append(scene)
    out["n"] = len(scenes)
    _bump(out)
    return out


def restore_scene(plan: dict, scene_id) -> dict:
    """Bring the archived scene with this id back at the end of the scene list, with its
    full content and its selections (its own variant lists are intact in the archive, so
    the picks stay valid). Bumps the revision. Returns a NEW plan."""
    if len(_scenes(plan)) >= SCENE_MAX:
        raise ValueError("scene count must stay within 1-12")
    out = _copy(plan)
    archive = out.get("scene_archive") or []
    idx = next((i for i, s in enumerate(archive)
                if isinstance(s, dict) and str(s.get("id") or "") == str(scene_id)), None)
    if idx is None:
        raise ValueError(f"scene id {scene_id} is not in the plan's archive")
    scene = archive.pop(idx)
    _scenes(out).append(scene)
    out["n"] = len(_scenes(out))
    _bump(out)
    return out


def set_scene_count(plan: dict, n) -> dict:
    """The scene count (clamped 1-12): a shrink moves the LAST scenes to the archive, a
    grow restores archived scenes first (front first, with their content and
    selections) and fills the rest with new empty scenes. Bumps the revision.
    Returns a NEW plan."""
    n = clamp_scene_count(n)
    out = _copy(plan)
    scenes = _scenes(out)
    out["scene_seq"] = max(_as_int(out.get("scene_seq")), _scene_nums(scenes))
    if n < len(scenes):
        out["scene_archive"] = scenes[n:] + (out.get("scene_archive") or [])
        del scenes[n:]
    else:
        archive = out.get("scene_archive") or []
        while len(scenes) < n and archive:
            scenes.append(archive.pop(0))
        while len(scenes) < n:
            out["scene_seq"] += 1
            scenes.append(_new_scene(f"s{out['scene_seq']}"))
    out["n"] = len(scenes)
    _bump(out)
    return out


def add_asset(plan: dict, name, kind: str = "", look: str = "") -> dict:
    """A new MANUAL cast entry (origin "manual", accepted True, empty refs/variants,
    pick 0): the id is monotonic (c<asset_seq+1>), never reused. Bumps the revision.
    Returns a NEW plan."""
    out = _copy(plan)
    cast = out.setdefault("cast", [])
    out["asset_seq"] = max(_as_int(out.get("asset_seq")), _asset_nums(cast))
    cid = f"c{out['asset_seq'] + 1}"
    out["asset_seq"] += 1
    cast.append({"id": cid, "name": str(name or "").strip(), "kind": str(kind or "").strip(),
                 "look": str(look or "").strip(), "refs": [], "variants": [], "pick": 0,
                 "origin": "manual", "accepted": True})
    _bump(out)
    return out


def accept_asset(plan: dict, cid) -> dict:
    """Mark the cast entry with this id as accepted (an auto proposal the user kept -
    from then on it is protected like a manual entry). Bumps the revision.
    Returns a NEW plan."""
    out = _copy(plan)
    entry = next((c for c in (out.get("cast") or [])
                  if isinstance(c, dict) and str(c.get("id") or "") == str(cid)), None)
    if entry is None:
        raise ValueError(f"cast id {cid} is not in the plan")
    entry["accepted"] = True
    _bump(out)
    return out


def _empty_slot(kind: str, sid: str, n: int) -> dict:
    """An empty variant slot of the kind (the prompt/action slots carry their stable id
    <scene-id>-<p|a><n>; the image slots are the render records the Artist fills)."""
    if kind == "image":
        return {"file": "", "seed": 0}
    letter = "p" if kind == "image_prompt" else "a"
    return {"id": f"{sid}-{letter}{n}", "text": "", "locked": False, "stale": False}


def reconcile_variant_slots(scene: dict, kind: str, count) -> list:
    """Resize slots on a private scene copy; active + archive keep their stable order.

    A dormant pick stores slot identity and the temporary fallback identity. A changed
    active pick cancels it. Explicit selection through set_variant_pick cancels it even
    when the user deliberately chooses the fallback again.
    """
    key, pick_key, default = VARIANT_KINDS[kind]
    count = clamp_variant_count(count, default)
    records = [v for v in (scene.get(key) or []) if isinstance(v, dict)]
    archive = scene.setdefault("variant_archive", {}).setdefault(kind, [])
    combined = records + archive
    for i, rec in enumerate(combined):
        rec.setdefault("id", f"{scene.get('id') or ''}-i{i + 1}")
    pick = _as_int(scene.get(pick_key))
    selected = records[pick].get("id") if 0 <= pick < len(records) else None
    dormant = scene.setdefault("variant_selection", {})
    pending = dormant.get(kind)
    if pending and selected != pending["fallback"]:
        dormant.pop(kind, None)
        pending = None
    if not pending and count < len(records) and pick >= count:
        pending = {"id": selected, "fallback": records[0].get("id")}
        dormant[kind] = pending
    while len(combined) < count:
        rec = _empty_slot(kind, str(scene.get("id") or ""), len(combined) + 1)
        rec.setdefault("id", f"{scene.get('id') or ''}-i{len(combined) + 1}")
        combined.append(rec)
    records = combined[:count]
    scene[key] = records
    scene["variant_archive"][kind] = combined[count:]
    desired = pending["id"] if pending else selected
    restored = next((i for i, v in enumerate(records) if v.get("id") == desired), None)
    scene[pick_key] = restored if restored is not None else (pick if selected is None and 0 <= pick < count else 0)
    if pending and restored is not None:
        dormant.pop(kind, None)
    return records


def set_variant_pick(plan: dict, scene_id, kind, pick) -> dict:
    """Explicit selection, including reselecting the fallback of a dormant pick."""
    key, pick_key, _ = VARIANT_KINDS[kind]
    out = _copy(plan)
    scene = next((s for s in _scenes(out) if str(s.get("id")) == str(scene_id)), None)
    if scene is None or not 0 <= _as_int(pick, -1) < len(scene.get(key) or []):
        raise ValueError("the selected variant does not exist")
    scene[pick_key] = _as_int(pick)
    scene.setdefault("variant_selection", {}).pop(kind, None)
    _bump(out)
    return out


def set_variant_count(plan: dict, scene_id, kind, count) -> dict:
    """The variant count of ONE scene (clamped 1-4, kind image_prompt / image / action):
    a shrink archives the trimmed slots in the scene's variant_archive (the inactive
    data is preserved), a grow restores the archived slots first (front first) and fills
    the rest with empty slots. A valid pick is kept, an out-of-range pick -> 0. Bumps the
    revision. Returns a NEW plan."""
    if kind not in VARIANT_KINDS:
        raise ValueError(f"unknown variant kind '{kind}' (image_prompt, image, action)")
    key, pick_key, default = VARIANT_KINDS[kind]
    count = clamp_variant_count(count, default)
    out = _copy(plan)
    s = next((s for s in _scenes(out) if isinstance(s, dict) and str(s.get("id") or "") == str(scene_id)), None)
    if s is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    reconcile_variant_slots(s, kind, count)
    _bump(out)
    return out


def merge_response(current: dict, response: dict, base_revision) -> dict:
    """A full LLM response (a whole plan) against the user's current plan: the response
    is applied only when the plan it was computed on (base_revision) still matches the
    current plan's revision - a stale response (the user changed the plan in the mean
    time) is discarded, the current plan is returned unchanged. Both plans are deep
    copied (the inputs are never mutated)."""
    if not isinstance(current, dict):
        raise ValueError("the current plan is not a dict")
    if not isinstance(response, dict):
        raise ValueError("the response plan is not a dict")
    if revision(current) != _as_int(base_revision) or project_key(current) != project_key(response):
        return _copy(current)
    out = _copy(response)
    out["project_key"] = project_key(current)
    out["revision"] = revision(current) + 1
    return out


def merge_scene_response(current: dict, response: dict, base_revision, scene_id) -> dict:
    """A per-scene LLM response (a whole plan, but only the scene with scene_id may
    change) against the user's current plan: when the revisions match, only that scene
    is taken from the response - the user's newer edits in the OTHER scenes (and the
    plan-level fields) are kept. A stale response is discarded (the current plan is
    returned unchanged). Both plans are deep copied (the inputs are never mutated)."""
    if not isinstance(current, dict):
        raise ValueError("the current plan is not a dict")
    if not isinstance(response, dict):
        raise ValueError("the response plan is not a dict")
    if revision(current) != _as_int(base_revision) or project_key(current) != project_key(response):
        return _copy(current)
    out = _copy(current)
    cur_scene = next((s for s in _scenes(out) if isinstance(s, dict)
                      and str(s.get("id") or "") == str(scene_id)), None)
    if cur_scene is None:
        raise ValueError(f"scene id {scene_id} is not in the plan")
    resp_scene = next((s for s in _scenes(response) if isinstance(s, dict)
                       and str(s.get("id") or "") == str(scene_id)), None)
    if resp_scene is None:
        raise ValueError(f"scene id {scene_id} is not in the response plan")
    cur_scene.clear()
    cur_scene.update(copy.deepcopy(resp_scene))
    _bump(out)
    return out
