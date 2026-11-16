"""Infinite Movie · Storyboard Skill (170): the single knowledge file of the Storyboard node.

The file prompts/storyboard_skill.md has four sections (## 1. Camera, ## 2. Dramaturgy,
## 3. FLUX.2 Klein prompting, ## 4. Checking). Each LLM stage loads ONLY its section, so the
context stays small. When prompts/storyboard_skill.user.md exists it takes precedence (the user
edited the file); the reset button of the UI deletes the user file. The file is read at call
time, so an edit is picked up without a restart.

Also the shot vocabulary: SHOTS (the 11 entries of the "Einstellung" dropdown), SHOT_FLUX (the
FLUX formulation per entry, table 1.1 of the skill file) and closer()/wider() (one step on the
ladder wide -> medium -> close-up -> extreme close-up -> insert, skill file line 31).
"""

from __future__ import annotations

import os
import re

_PROMPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
_BASE_NAME = "storyboard_skill.md"
_USER_NAME = "storyboard_skill.user.md"

# section aliases -> the number in the "## <n>." heading
_ALIASES = {"camera": "1", "dramaturgy": "2", "flux": "3", "checking": "4"}

_HEAD_RE = re.compile(r"^## (\d+)\. ", re.M)


def _file_path() -> str:
    """The skill file to read: the user file when it exists, else the original."""
    user = os.path.join(_PROMPTS_DIR, _USER_NAME)
    if os.path.isfile(user):
        return user
    return os.path.join(_PROMPTS_DIR, _BASE_NAME)


def sections() -> dict:
    """The skill file as {number: section text}, split at the '## <n>.' headings (the heading
    line belongs to its section)."""
    with open(_file_path(), "r", encoding="utf-8") as f:
        text = f.read()
    out = {}
    matches = list(_HEAD_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[m.group(1)] = text[m.start():end].strip()
    return out


def load(section) -> str:
    """The text of ONE section of the skill file. section = '1'..'4' or the alias
    camera/dramaturgy/flux/checking. Unknown section -> ValueError."""
    key = _ALIASES.get(str(section).strip().lower(), str(section).strip())
    secs = sections()
    if key not in secs:
        raise ValueError(f"unknown storyboard skill section {section!r} (have: {sorted(secs)})")
    return secs[key]


# ---------------------------------------------------------------------------
# Shot vocabulary (table 1.1 of the skill file).
# ---------------------------------------------------------------------------

# The 11 entries of the "Einstellung" dropdown, in dropdown order.
SHOTS = ["auto", "wide", "two-shot", "medium", "over the shoulder", "close-up",
         "extreme close-up", "insert", "low angle", "overhead", "POV"]

# The FLUX formulation per entry (table 1.1, third column).
SHOT_FLUX = {
    "auto": "No camera term in the prompt; the LLM adds one of the terms below.",
    "wide": "wide shot of a 1970s diner interior, two women in a corner booth, full room visible, static camera.",
    "two-shot": "two-shot of two women facing each other across a diner table, both in frame, eye-level, static.",
    "medium": "medium shot of a woman in a diner booth from the waist up, facing a burger on the table, eye-level.",
    "over the shoulder": "over the shoulder shot from behind a blonde woman, her shoulder in the foreground, a brunette woman across the table in focus.",
    "close-up": "close-up of a brunette woman's face in a diner booth, eyes and mouth filling the frame, shallow depth of field.",
    "extreme close-up": "extreme close-up of a woman's eyes, only the eyes and eyebrows visible, shallow depth of field.",
    "insert": "insert shot of a burger on a white diner plate, shallow depth of field, a gun blurred on the table in the background.",
    "low angle": "low angle shot looking up at a woman standing over an open car trunk, she towers over the camera, wide-angle lens.",
    "overhead": "overhead god's eye shot straight down onto a diner table with two women, a burger and a gun, flat top-down composition.",
    "POV": "POV shot from a seated diner customer's eye level across the table toward a blonde woman, the table edge at the bottom of the frame.",
}

# The closer/wider ladder (skill file: "one step closer / wider walks: ...").
_LADDER = ("wide", "medium", "close-up", "extreme close-up", "insert")


def closer(shot) -> str:
    """One step CLOSER on the ladder wide -> medium -> close-up -> extreme close-up -> insert.
    Shots off the ladder (incl. 'auto') come back unchanged; the ladder ends clamp."""
    s = str(shot or "").strip()
    if s not in _LADDER:
        return s
    i = _LADDER.index(s)
    return _LADDER[min(i + 1, len(_LADDER) - 1)]


def wider(shot) -> str:
    """One step WIDER on the ladder (the inverse of closer). Same rules as closer."""
    s = str(shot or "").strip()
    if s not in _LADDER:
        return s
    i = _LADDER.index(s)
    return _LADDER[max(i - 1, 0)]
