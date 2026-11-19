"""Infinite Movie · Story Batch (189): the story-input cascade as pure functions.

One film input (+ optional manual scene parts) -> two raw story candidates -> the main
characters extracted separately for each raw story -> two refinements per raw story
(four total). The batch is a serializable JSON contract (version 1) with stable ids:
the batch id, the raw story slots r1/r2, the refinement slots <raw>-f1/<raw>-f2, the
character ids <raw>-c<n> (assigned at extraction), and the manual scene part ids
(supplied by the caller). The UI keeps the serialized batch and can discard or
regenerate one branch by id without touching the siblings.

Every stage takes `ask=None` as its LAST parameter (default llm_nodes.llm_gen,
llm_nodes.py:172, temperature/seed from the LLM cfg - the story_writer.py pattern),
so the stages are testable with a fake `ask` (no server, no GPU). Each stage returns
a NEW batch (deep copy); the input batch is never mutated, and an invalid LLM answer
raises ValueError before anything is returned (no partial mutation).

Stages: new_batch -> write_raw (1 -> 2, or one slot) -> write_cast (per raw story)
-> write_refine (per raw story, both refinements or one). Manual scene parts live in
batch.input and are carried verbatim into every stage prompt (a locked part must
appear word for word); no stage rewrites batch.input. A refinement must keep the
parent raw story's core plot and causal sequence and add concrete detail; the LLM
returns the structured lists preserved_beats / added_details, which are validated
non-empty and mutually disjoint (a near-copy - the text unchanged - is rejected,
retried ONCE, then raised; no numeric similarity threshold).
"""

from __future__ import annotations

import copy
import json
import re
import uuid

from . import story_writer

BATCH_VERSION = 1
BATCH_STAGES = ("raw", "cast", "refine")
CHARACTER_FIELDS = ("name", "role", "goal", "relationships", "visual")
RAW_SLOTS = ("r1", "r2")
REFINE_SLOTS = ("f1", "f2")

RAW_SYSTEM = (
    "You are the story writer of a short-film pipeline. From ONE film input you write "
    "TWO different raw story candidates (sibling drafts of the same premise - a different "
    "angle, structure or tone, the same story world). Keep the manual scene parts: every "
    "part must appear in BOTH candidates, and a locked part must appear word for word. "
    "Write concrete causal stories (cause -> effect), not scene lists. Each story is at "
    "least three lines: one line per beat of the causal chain. "
    "Answer ONLY with this JSON: {schema}")
RAW_ONE_SYSTEM = (
    "Rewrite ONE raw story candidate into ONE concrete, filmable refined story with "
    "exactly {scene_count} sequential visual beats (one concise sentence per line, one line per scene). "
    "Line 1 only sets up the opening moment; spread escalation, turning point, and aftermath evenly "
    "one beat per line - do NOT squeeze the whole plot into Line 1. "
    "Keep the user's exact characters, props, setting, tone and ending faithfully - do NOT invent "
    "unrelated subplots. Keep all manual scene parts (a locked part word for word). Focus on visible "
    "character action and causal continuity (cause -> effect); never mention film grain, lighting, "
    "camera, or lens terms in the story lines. Answer ONLY with this JSON: {schema}")
CAST_SYSTEM = (
    "You extract the MAIN characters of ONE raw story draft. For each character return: "
    "name, role (the story role), goal, relationships, visual (a fixed visual identity "
    "for continuity across scenes). Only fill a field when the story supports it - leave "
    "it empty otherwise, never invent. A character listed below with LOCKED fields keeps "
    "those fields exactly as given. Answer ONLY with this JSON: {schema}")
REFINE_SYSTEM = (
    "You refine ONE raw story draft of a short film. Keep the SAME core plot and causal "
    "sequence (same cause -> effect chain, same ending) - do not restructure the story. "
    "Add concrete detail: setting, action, dialogue, stakes, character behavior. The "
    "manual scene parts must stay in place, a locked part word for word. Return the "
    "refined story text plus two lists: preserved_beats (the core beats you kept, in "
    "order) and added_details (the concrete details you added). Answer ONLY with this "
    "JSON: {schema}")


def _norm(text) -> str:
    """Whitespace-collapsed, lowercased text for exact-equality checks (no similarity
    scoring - only exact equality is judged)."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _story_lines(story) -> int:
    """Non-empty lines of a story. The raw-story minimum is three (one line per beat)."""
    return len([ln for ln in str(story or "").splitlines() if ln.strip()])


def _normalize_raw_story(val) -> str:
    """Coerce a raw story answer (string or list of beat lines) and split a single
    3+-sentence paragraph into one line per beat when the LLM omitted \\n in JSON."""
    if isinstance(val, list):
        return "\n".join(str(x).strip() for x in val if str(x).strip())
    story = str(val or "").strip()
    if _story_lines(story) == 1:
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", story) if p.strip()]
        if len(parts) >= 3:
            return "\n".join(parts)
    return story


def _default_ask(cfg, text, images, system, max_tokens):
    """The default ask: llm_nodes.llm_gen (llm_nodes.py:172); images=None -> text only.
    Imported lazily so this module stays importable without the node stack."""
    from . import llm_nodes
    temperature = float(cfg.get("temperature", 0.7))
    seed = int(cfg.get("seed", 0))
    return llm_nodes.llm_gen(cfg, text, images, system, max_tokens, temperature, seed)


_parse_json = story_writer._parse_json   # single source: repair + the 400-char error contract


def _new_raw(raw_id: str) -> dict:
    """One raw story slot with its two refinement slots (pending, empty)."""
    return {"id": raw_id, "text": "", "status": "pending", "characters": [],
            "refinements": [
                {"id": raw_id + "-" + slot, "text": "", "status": "pending",
                 "preserved_beats": [], "added_details": [], "parent_raw": raw_id}
                for slot in REFINE_SLOTS]}


def _clean_scene_parts(parts) -> list:
    """The manual scene parts of the batch input: [{id, text, order, target, locked}].
    A part without an id gets sp<n>; ids must be unique; the text must not be empty.
    order (int) and target (str) are optional (None when absent)."""
    out = []
    seen = set()
    for i, p in enumerate(parts or []):
        if not isinstance(p, dict):
            raise ValueError(f"scene part {i} is not an object")
        pid = str(p.get("id") or "").strip() or f"sp{i + 1}"
        if pid in seen:
            raise ValueError(f"duplicate scene part id '{pid}'")
        seen.add(pid)
        text = str(p.get("text") or "").strip()
        if not text:
            raise ValueError(f"scene part '{pid}' has no text")
        order = p.get("order")
        if order is not None:
            try:
                order = int(order)
            except (TypeError, ValueError):
                raise ValueError(f"scene part '{pid}' has an invalid order") from None
        target = str(p.get("target") or "").strip() or None
        out.append({"id": pid, "text": text, "order": order, "target": target,
                    "locked": bool(p.get("locked", False))})
    return out


def new_batch(premise, title="", style="", scene_count=4, scene_parts=None,
              batch_id=None) -> dict:
    """An empty batch (version 1): the film input plus the two raw story slots r1/r2,
    each with its two refinement slots. premise is required; scene_count is clamped
    1-12. Returns the batch as a dict (serialize it to hand it to the UI)."""
    premise = str(premise or "").strip()
    if not premise:
        raise ValueError("the batch premise is empty")
    try:
        scene_count = int(scene_count)
    except (TypeError, ValueError):
        scene_count = 4
    scene_count = max(1, min(12, scene_count))
    return {
        "version": BATCH_VERSION,
        "id": str(batch_id or ("b-" + uuid.uuid4().hex[:12])),
        "input": {
            "premise": premise,
            "title": str(title or "").strip(),
            "style": str(style or "").strip(),
            "scene_count": scene_count,
            "scene_parts": _clean_scene_parts(scene_parts),
        },
        "raw_stories": [_new_raw(slot) for slot in RAW_SLOTS],
    }


def serialize(batch: dict) -> str:
    """The batch as JSON (ensure_ascii=False so the Unicode survives the round trip)."""
    return json.dumps(batch, ensure_ascii=False, indent=2)


def parse_batch(source) -> dict:
    """Validate a batch (a dict or a JSON string) and return it unchanged: version 1,
    the film input, exactly two raw stories, exactly two refinements per raw story,
    unique ids, valid statuses, the refinement parent pointers. Any violation ->
    ValueError (no partial mutation, the caller keeps its own batch)."""
    if isinstance(source, dict):
        batch = source
    elif isinstance(source, str):
        try:
            batch = json.loads(source)
        except json.JSONDecodeError as e:
            raise ValueError("the batch is not valid JSON: " + str(e)) from None
    else:
        raise ValueError("the batch must be a JSON string or an object")
    if not isinstance(batch, dict):
        raise ValueError("the batch must be a JSON object")
    _validate_batch(batch)
    return batch


def _validate_batch(batch: dict) -> None:
    if batch.get("version") != BATCH_VERSION:
        raise ValueError(f"unknown batch version {batch.get('version')!r} "
                         f"(expected {BATCH_VERSION})")
    if not str(batch.get("id") or "").strip():
        raise ValueError("the batch has no id")
    inp = batch.get("input")
    if not isinstance(inp, dict) or not str(inp.get("premise") or "").strip():
        raise ValueError("the batch input is missing its premise")
    if not isinstance(inp.get("scene_count"), int) or inp["scene_count"] < 1:
        raise ValueError("the batch input has no valid scene_count")
    parts = inp.get("scene_parts")
    if not isinstance(parts, list):
        raise ValueError("the batch input has no scene_parts list")
    seen = set()
    for p in parts:
        if not isinstance(p, dict) or not str(p.get("id") or "").strip():
            raise ValueError("a scene part has no id")
        if p["id"] in seen:
            raise ValueError(f"duplicate scene part id '{p['id']}'")
        seen.add(p["id"])
    raws = batch.get("raw_stories")
    if not isinstance(raws, list) or len(raws) != 2:
        raise ValueError("the batch must contain exactly two raw stories")
    rids = set()
    for raw in raws:
        if not isinstance(raw, dict):
            raise ValueError("a raw story is not an object")
        rid = str(raw.get("id") or "").strip()
        if not rid or rid in rids:
            raise ValueError("a raw story has no unique id")
        rids.add(rid)
        if raw.get("status") not in ("pending", "done"):
            raise ValueError(f"raw story {rid} has an invalid status")
        chars = raw.get("characters")
        if not isinstance(chars, list):
            raise ValueError(f"raw story {rid} has no characters list")
        cids = set()
        for c in chars:
            if not isinstance(c, dict) or not str(c.get("id") or "").strip():
                raise ValueError(f"raw story {rid} has a character without an id")
            if c["id"] in cids:
                raise ValueError(f"raw story {rid} has duplicate character ids")
            cids.add(c["id"])
        refs = raw.get("refinements")
        if not isinstance(refs, list) or len(refs) != 2:
            raise ValueError(f"raw story {rid} must contain exactly two refinements")
        fids = set()
        for ref in refs:
            if not isinstance(ref, dict) or not str(ref.get("id") or "").strip():
                raise ValueError(f"raw story {rid} has a refinement without an id")
            if ref["id"] in fids:
                raise ValueError(f"raw story {rid} has duplicate refinement ids")
            fids.add(ref["id"])
            if ref.get("status") not in ("pending", "done"):
                raise ValueError(f"refinement {ref['id']} has an invalid status")
            if ref.get("parent_raw") != rid:
                raise ValueError(f"refinement {ref['id']} points at the wrong raw story")
            for key in ("preserved_beats", "added_details"):
                if not isinstance(ref.get(key), list):
                    raise ValueError(f"refinement {ref['id']} has no {key} list")


def _find_raw(batch: dict, raw_id) -> dict:
    for raw in batch["raw_stories"]:
        if raw["id"] == raw_id:
            return raw
    ids = ", ".join(r["id"] for r in batch["raw_stories"])
    raise ValueError(f"unknown raw story id '{raw_id}' (available: {ids})")


def _input_block(batch: dict) -> str:
    inp = batch["input"]
    return (f"Premise: {inp['premise']}\n"
            f"Title: {inp.get('title') or '-'}\n"
            f"Style: {inp.get('style') or '-'}\n"
            f"Requested scene count: {inp['scene_count']}")


def _scene_part_block(batch: dict) -> str:
    """The manual scene parts as a prompt block ("" when there are none)."""
    parts = batch["input"]["scene_parts"]
    if not parts:
        return ""
    lines = ["", "Manual scene parts (every part must appear in the story; "
                  "a locked part must appear word for word and must never be changed):"]
    for p in parts:
        order = f" (position {p['order']})" if p.get("order") is not None else ""
        target = f" (target: {p['target']})" if p.get("target") else ""
        lock = " [LOCKED]" if p.get("locked") else ""
        lines.append(f"- {p['id']}{order}{target}{lock}: {p['text']}")
    return "\n".join(lines)


def _reset_raw(slot: dict, story: str) -> None:
    """Set the raw story text and reset its derived data (characters, refinements) -
    a regenerated raw story invalidates its cast and its refinements."""
    slot["text"] = story
    slot["status"] = "done"
    slot["characters"] = []
    for ref in slot["refinements"]:
        ref["text"] = ""
        ref["status"] = "pending"
        ref["preserved_beats"] = []
        ref["added_details"] = []


def write_raw(cfg: dict, batch, raw_id=None, ask=None) -> dict:
    """LLM 1: the two raw story candidates (raw_id=None, one call, both slots) or a
    rewrite of one slot (raw_id = r1/r2 - its cast and refinements are reset). Both
    candidates must be non-empty, at least three lines (one line per beat) and
    different (an identical sibling is not a candidate). The film input + the manual
    scene parts go into the prompt. NEW batch."""
    batch = parse_batch(batch)
    ask = ask or _default_ask
    out = copy.deepcopy(batch)
    if raw_id is None:
        slots = out["raw_stories"]
        text = (_input_block(out) + _scene_part_block(out)
                + "\n\nWrite the two raw story candidates now.")
        raw = ask(cfg, text, None,
                  RAW_SYSTEM.replace("{schema}", '{"story_1": "...", "story_2": "..."}'),
                  2600)
        d = _parse_json(raw)
        for slot, key in zip(slots, ("story_1", "story_2")):
            story = _normalize_raw_story(d.get(key))
            if not story:
                raise ValueError(f"the LLM returned no story for {slot['id']}: "
                                 + str(raw)[:400])
            _reset_raw(slot, story)
        if _norm(slots[0]["text"]) == _norm(slots[1]["text"]):
            raise ValueError("the two raw story candidates are identical - the LLM did "
                             "not create two different drafts")
    else:
        slot = _find_raw(out, raw_id)
        sc = int(out["input"].get("scene_count") or 4)
        cur = f"\n\nCurrent refined story (improve clarity/visuals while staying faithful):\n{slot['text']}" if slot["text"] else ""
        text = _input_block(out) + _scene_part_block(out) + cur + "\n\nWrite the refined story now."
        sys_p = RAW_ONE_SYSTEM.replace("{scene_count}", str(sc)).replace("{schema}", '{"story": "..."}')
        raw = ask(cfg, text, None, sys_p, 1300)
        d = _parse_json(raw)
        story = _normalize_raw_story(d.get("story"))
        if not story:
            raise ValueError("the LLM returned no story: " + str(raw)[:400])
        _reset_raw(slot, story)
    return out


def _apply_locked(new_chars: list, old_chars: list) -> None:
    """Carry the manually locked fields over from a previous cast extraction: a new
    character matches its predecessor by name (case-insensitive), then by position.
    Its locked list is kept, and every locked field keeps the old value (the LLM
    answer for a locked field is discarded)."""
    old_by_name = {}
    for c in old_chars:
        n = str(c.get("name") or "").strip().lower()
        if n and n not in old_by_name:
            old_by_name[n] = c
    used = set()
    for i, c in enumerate(new_chars):
        old = old_by_name.get(str(c.get("name") or "").strip().lower())
        if old is None and i < len(old_chars):
            old = old_chars[i]
        if old is None or id(old) in used:
            continue
        used.add(id(old))
        locked = [f for f in (old.get("locked") or []) if f in CHARACTER_FIELDS]
        c["locked"] = sorted(locked)
        for f in locked:
            c[f] = str(old.get(f) or "")


def write_cast(cfg: dict, batch, raw_id, ask=None) -> dict:
    """LLM 2: the main characters of ONE raw story (raw_id = r1/r2, its text must be
    done). Returns structured records (id, name, role, goal, relationships, visual,
    locked) - only the known fields are kept (missing -> "", never invented), at
    least one character with a name is required, duplicate names are rejected. On a
    re-extraction the locked fields of the previous characters are preserved
    (_apply_locked). NEW batch."""
    batch = parse_batch(batch)
    ask = ask or _default_ask
    out = copy.deepcopy(batch)
    slot = _find_raw(out, raw_id)
    if not slot["text"].strip():
        raise ValueError(f"raw story {raw_id} has no text yet (run the raw stage first)")
    lines = [f"Raw story {raw_id} to extract the cast from:\n" + slot["text"],
             _scene_part_block(out)]
    old = slot["characters"]
    if old:
        lines.append("\nExisting characters (a LOCKED field must be kept exactly as "
                     "given):")
        for c in old:
            locked = ", ".join(c.get("locked") or []) or "none"
            body = {k: c.get(k, "") for k in CHARACTER_FIELDS if k != "name"}
            lines.append(f"- {c.get('name') or '(unnamed)'} (locked: {locked}): "
                         + json.dumps(body, ensure_ascii=False))
    raw = ask(cfg, "\n".join(lines), None,
              CAST_SYSTEM.replace("{schema}",
                                  '{"characters": [{"name": "...", "role": "...", '
                                  '"goal": "...", "relationships": "...", '
                                  '"visual": "..."}]}'),
              1600)
    d = _parse_json(raw)
    chars = d.get("characters")
    if not isinstance(chars, list):
        raise ValueError("the LLM returned no character list: " + str(raw)[:400])
    new_chars = []
    for i, c in enumerate(chars):
        if not isinstance(c, dict):
            raise ValueError(f"character {i} is not an object: " + str(raw)[:400])
        rec = {"id": f"{raw_id}-c{i + 1}", "locked": []}
        for k in CHARACTER_FIELDS:
            rec[k] = str(c.get(k) or "").strip()
        if not rec["name"]:
            raise ValueError(f"character {i} has no name: " + str(raw)[:400])
        new_chars.append(rec)
    if not new_chars:
        raise ValueError("the LLM returned no characters: " + str(raw)[:400])
    names = [c["name"].lower() for c in new_chars]
    dups = sorted({n for n in names if names.count(n) > 1})
    if dups:
        raise ValueError("the LLM returned duplicate character names: " + ", ".join(dups))
    _apply_locked(new_chars, old)
    slot["characters"] = new_chars
    return out


def _refine_prompt(batch: dict, slot: dict, ref: dict) -> str:
    """The refinement prompt: the parent raw story, the extracted/edited cast, the
    manual scene parts (the parent relationship stays explicit in the text)."""
    lines = [f"Refine the raw story {slot['id']} (refinement {ref['id']}):\n"
             + slot["text"]]
    if slot["characters"]:
        lines.append("\nCast (keep their identity, goals and relationships consistent):")
        for c in slot["characters"]:
            lines.append(f"- {c.get('name')} ({c.get('role') or 'role n/a'}): "
                         f"goal {c.get('goal') or '-'}; relationships "
                         f"{c.get('relationships') or '-'}; visual {c.get('visual') or '-'}")
    lines.append(_scene_part_block(batch))
    lines.append("\nReturn the refined story text, the preserved beats and the added "
                 "details now.")
    return "\n".join(lines)


def _check_refine(d: dict, parent_text: str):
    """The structural near-copy guard (no numeric similarity threshold): the text must
    be non-empty and not an exact (normalized) copy of the parent raw story; both
    lists must be non-empty lists of non-empty strings; an added detail must not
    repeat a preserved beat. Returns the problem (None = valid)."""
    text = str(d.get("text") or "").strip()
    if not text:
        return "the refined story text is empty"
    if _norm(text) == _norm(parent_text):
        return "the refinement is a near-copy of the raw story (the text is unchanged)"
    for key in ("preserved_beats", "added_details"):
        val = d.get(key)
        if not isinstance(val, list) or not val or not all(str(x).strip() for x in val):
            return f"{key} must be a non-empty list of non-empty strings"
    added = {_norm(x) for x in d["added_details"]}
    preserved = {_norm(x) for x in d["preserved_beats"]}
    if added & preserved:
        return "added_details must not repeat preserved_beats entries"
    return None


def _refine_one(cfg: dict, batch: dict, slot: dict, ref: dict, ask) -> None:
    """Refine one refinement slot in place (on the deep copy): one ask, a near-copy or
    an invalid structure is retried ONCE with the rejection reason, then ValueError
    (the caller returns nothing, so the batch is never partially mutated)."""
    schema = '{"text": "...", "preserved_beats": ["..."], "added_details": ["..."]}'
    text = _refine_prompt(batch, slot, ref)
    raw = ask(cfg, text, None, REFINE_SYSTEM.replace("{schema}", schema), 2600)
    d = _parse_json(raw)
    problem = _check_refine(d, slot["text"])
    if problem:
        raw = ask(cfg, text + f"\n\nThe previous answer was rejected: {problem}. "
                              "Return a different, more concrete refinement now.",
                  None, REFINE_SYSTEM.replace("{schema}", schema), 2600)
        d = _parse_json(raw)
        problem = _check_refine(d, slot["text"])
        if problem:
            raise ValueError(f"refinement {ref['id']} is still invalid after one "
                             f"retry: {problem}")
    ref["text"] = str(d["text"]).strip()
    ref["status"] = "done"
    ref["preserved_beats"] = [str(x).strip() for x in d["preserved_beats"]]
    ref["added_details"] = [str(x).strip() for x in d["added_details"]]


def write_refine(cfg: dict, batch, raw_id, ref_id=None, ask=None) -> dict:
    """LLM 3: the two refinements of ONE raw story (ref_id=None) or one refinement
    (ref_id = <raw>-f1/<raw>-f2). The raw story text must be done. Each refinement
    keeps the parent's core plot and causal sequence and adds concrete detail
    (_check_refine); a near-copy is retried once, then raised. NEW batch."""
    batch = parse_batch(batch)
    ask = ask or _default_ask
    out = copy.deepcopy(batch)
    slot = _find_raw(out, raw_id)
    if not slot["text"].strip():
        raise ValueError(f"raw story {raw_id} has no text yet (run the raw stage first)")
    if ref_id is None:
        refs = slot["refinements"]
    else:
        refs = [r for r in slot["refinements"] if r["id"] == ref_id]
        if not refs:
            ids = ", ".join(r["id"] for r in slot["refinements"])
            raise ValueError(f"unknown refinement id '{ref_id}' (available: {ids})")
    for ref in refs:
        _refine_one(cfg, out, slot, ref, ask)
    return out
