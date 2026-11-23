"""Clip shot lists from plain-text prompt files (prompts/*.txt).

One prompt = one .txt file in prompts/ (the system prompt the LLM gets, edited in any text
editor; read on every run, so a saved change applies to the next run). The Writer picks the
file by name (widget `prompt`). The prompt makes the LLM answer with JSON:

    {"shots": [{"title", "time", "camera", "image", "action", "sound"}, ...], "style": "..."}

parse() reads that JSON, apply() writes it into the storyboard plan (one shot = one scene).
"""
from __future__ import annotations

import json
import os

PROMPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
NONE = "(none)"
SHOT_KEYS = ("title", "time", "camera", "image", "action", "sound")


def list_files() -> list[str]:
    """The prompt file names (prompts/*.txt), sorted."""
    try:
        return sorted(f for f in os.listdir(PROMPT_DIR) if f.lower().endswith(".txt"))
    except OSError:
        return []


def read(name: str) -> str:
    """The text of prompts/<name> ('' for (none) / empty). Only plain file names inside prompts/."""
    name = str(name or "").strip()
    if not name or name == NONE:
        return ""
    if os.path.basename(name) != name or not name.lower().endswith(".txt"):
        raise ValueError(f"prompt file '{name}' must be a .txt file name in prompts/")
    path = os.path.join(PROMPT_DIR, name)
    if not os.path.isfile(path):
        raise ValueError(f"prompt file '{name}' not found in prompts/")
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def fill(text: str, shots: int) -> str:
    """The prompt text with its placeholders filled: {shots} = the Writer's scene count."""
    return str(text or "").replace("{shots}", str(int(shots)))


def parse(answer: str) -> tuple[list[dict], str]:
    """The LLM JSON answer -> ([{title, time, camera, image, action, sound}], style).
    Takes the outermost {...} (a ```json fence around it is fine); anything else raises."""
    text = str(answer or "")
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("the LLM answer is not JSON (the prompt file must ask for the shots JSON)")
    try:
        data = json.loads(text[a:b + 1])
    except ValueError as e:
        raise ValueError(f"the LLM answer is broken JSON: {e}") from e
    raw = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise ValueError("the LLM answer has no \"shots\" list")
    shots = [{k: str(s.get(k) or "").strip() for k in SHOT_KEYS} for s in raw if isinstance(s, dict)]
    shots = [s for s in shots if s["title"] or s["action"] or s["image"]]
    if not shots:
        raise ValueError("the LLM answer has no shots")
    return shots, str(data.get("style") or "").strip()


def apply(plan: dict, shots: list[dict], style: str) -> dict:
    """A NEW plan with one scene per shot (scene count = shot count, 1-12) and the style.
    Scene fields: beat = "TITLE: action", shot = camera, subject = image (the first frame),
    action = action; the whole shot is kept in scene.clip."""
    from . import storyboard_plan
    if not shots:
        raise ValueError("no shots")
    out = storyboard_plan.set_scene_count(plan, len(shots))
    scenes = [s for s in out["scenes"] if isinstance(s, dict)]
    for scene, shot in zip(scenes, shots):
        scene["beat"] = f"{shot['title']}: {shot['action']}" if shot["title"] else shot["action"]
        scene["shot"] = shot["camera"]
        scene["shot_auto"] = False
        scene["subject"] = shot["image"]
        scene["action"] = shot["action"]
        scene["clip"] = dict(shot)
    if style:
        out["style"] = style
    return out
