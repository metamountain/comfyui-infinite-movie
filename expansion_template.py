"""Template and engine-graph extraction for InfiniteMovieRender.

This module holds the cohesive helpers that turn a live engine graph
(Engine In -> model chain -> Engine Out) into the marker-based template and
cfg that build_segment (in expansion.py) consumes:

- PRESET_CONFIGS: the internal knowledge table of the example engine groups.
- load_template: load a verified API-format template JSON by preset name.
- engine_to_template: extract the engine chain from a dynprompt and return
  (template, cfg).
- _extract_flat_chain / _chain_to_template / _derive_cfg_from_graph: the
  internal chain-extraction and cfg-derivation steps.

expansion.py re-exports every symbol above, so existing imports
(expansion.load_template, expansion.engine_to_template, expansion.PRESET_CONFIGS)
keep working unchanged. This module never imports expansion.py (no cycle).
"""

from __future__ import annotations

import json
import os

from comfy_execution.graph_utils import is_link

_HERE = os.path.dirname(os.path.abspath(__file__))
_TEMPLATES_DIR = os.path.join(_HERE, "templates")


PRESET_CONFIGS = {
    "wan22_flf2v_lightning": {
        "template": "wan22_flf2v_lightning_api.json",
        "fps": 16,
        "default_width": 576,
        "default_height": 720,
        "default_length": 81,
        "length_mod": 4,        # valid lengths: 4n + 1
        "start_image_marker": "START_IMAGE.png",
        "end_image_marker": "END_IMAGE.png",
        "prompt_marker": "PROMPT_POSITIVE",
        "seed_class_types": ("KSamplerAdvanced",),
        "size_class_type": "WanFirstLastFrameToVideo",
        "size_inputs": ("width", "height", "length"),
        "save_class_type": "SaveImage",
    },
    "ltx25_flf2v": {
        "template": "ltx25_flf2v_api.json",
        "fps": 24,
        "default_width": 768,
        "default_height": 960,
        "default_length": 121,
        "length_mod": 8,        # valid lengths: 8n + 1
        "start_image_marker": "START_IMAGE.png",
        "end_image_marker": "END_IMAGE.png",
        "prompt_marker": "PROMPT_POSITIVE",
        "seed_class_types": ("RandomNoise",),
        "size_class_type": "EmptyLTXVLatentVideo",
        "size_inputs": ("width", "height", "length"),
        "save_class_type": "SaveImage",
    },
}


def load_template(preset: str) -> dict:
    """Load the API-format template dict for the given preset."""
    cfg = PRESET_CONFIGS[preset]
    path = os.path.join(_TEMPLATES_DIR, cfg["template"])
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def engine_to_template(dynprompt, director_id) -> tuple[dict, dict]:
    """Extract the engine graph from the dynprompt and return (template, cfg).

    The engine graph is the chain between an InfiniteStoryEngineStart and an
    InfiniteStoryEngineResult, either flat on the canvas or inside a subgraph
    (Task 57e: flat chain AND subgraph prefix).

    Resolution of the Engine Out (Task 57e, user decision 2026-11-01):
    - If the Director's `engine` input is a link in the dynprompt, EXACTLY that
      Engine Out is used (the connected one).
    - Otherwise, the single non-muted InfiniteStoryEngineResult in the prompt is
      used (muted nodes, mode=2, are absent from the API prompt).
    - If none -> error "Add an engine group ...".
    - If several active and none connected -> error with the node IDs.

    The chain is converted to a template with the marker structure that
    build_segment expect (see _chain_to_template).

    Returns (template, cfg) where template is the extracted engine graph
    (API-format dict) and cfg is the configuration derived from the graph.
    """
    # Convert DynamicPrompt to dict if needed (Task 41: dynprompt is a
    # DynamicPrompt object, not a dict - original_prompt + ephemeral_prompt + node_overrides)
    if hasattr(dynprompt, 'original_prompt'):
        _dp: dict = {}
        _dp.update(dynprompt.original_prompt)
        _dp.update(dynprompt.ephemeral_prompt)
        _dp.update(dynprompt.node_overrides)
        dynprompt = _dp

    # All Engine Out nodes in the prompt (muted ones are absent).
    outs = {nid: n for nid, n in dynprompt.items()
            if n.get("class_type") == "InfiniteStoryEngineResult"}

    # Resolve the connected Engine Out via the Director's `engine` input link.
    # Muted EngineOuts are absent from the dynprompt, so a link to a muted one
    # is NOT in `outs` -> hard error (no silent fallback to another engine).
    out_nid = None
    connected = False
    director = dynprompt.get(str(director_id))
    if director is not None:
        eng = (director.get("inputs") or {}).get("engine")
        if is_link(eng):
            connected = True
            src = str(eng[0])
            if src in outs:
                out_nid = src
    if out_nid is None:
        if connected:
            raise ValueError(
                "InfiniteMovieRender: the connected engine (Director · engine) is muted or "
                "missing – unmute it or connect an active Engine Result (to Director).")
        if not outs:
            raise ValueError(
                "InfiniteMovieRender: Add an engine group (Engine In → model chain → "
                "Engine Out), see example workflows.")
        if len(outs) > 1:
            ids = ", ".join(sorted(outs))
            raise ValueError(
                f"InfiniteMovieRender: multiple engine groups active ({ids}) – mute all "
                f"but one engine group or connect one to Director · engine.")
        out_nid = next(iter(outs))
    out_node = dynprompt[out_nid]

    # Extract the chain: flat (reverse BFS from the Engine Out) or subgraph prefix.
    if ":" in out_nid:
        prefix = out_nid.split(":")[0]
        chain = {}
        for nid, n in dynprompt.items():
            if nid.startswith(prefix + ":"):
                chain[nid.split(":", 1)[1]] = n
    else:
        chain = _extract_flat_chain(dynprompt, out_nid)

    # Convert the chain to a template with the marker structure.
    template = _chain_to_template(chain)

    # Derive the cfg from the template + the Engine Out node.
    cfg = _derive_cfg_from_graph(template, out_node)

    return template, cfg


def _extract_flat_chain(dynprompt: dict, out_nid: str) -> dict:
    """Extract the flat engine chain (Task 57e, finding 1): all nodes reachable
    backwards from the Engine Out until the Engine In (inclusive).

    Follows input links backwards (towards the sources). The Engine In has no
    inputs, so the traversal stops there. The Director is NOT reached (it is fed
    by the Engine Out's output, not the other way around).
    """
    chain: dict = {}
    visited: set = set()
    stack = [out_nid]
    while stack:
        nid = stack.pop()
        if nid in visited:
            continue
        visited.add(nid)
        node = dynprompt.get(nid)
        if node is None:
            continue
        chain[nid] = node
        for key, value in (node.get("inputs") or {}).items():
            if is_link(value):
                src = str(value[0])
                if src not in visited:
                    stack.append(src)
    return chain


def _chain_to_template(chain: dict) -> dict:
    """Convert the engine chain (with Engine In/Out) to a template with the
    marker structure that build_segment expect (Task 57e,
    Finding 3).

    - Engine In start_image/end_image (slots 0/1) -> LoadImage nodes with the
      marker file names (START_IMAGE.png / END_IMAGE.png).
    - Engine In prompt (slot 2) -> marker text on the connected
      CLIPTextEncode node (PROMPT_POSITIVE).
    - Engine In seed/width/height/length (slots 3-6) -> literals on the
      connected nodes (overwritten per segment by build_segment).
    - Engine Out -> a SaveImage fed by whatever fed its images/video input.

    The result has the same marker structure as the verified API templates, so
    build_segment (LoadImage markers -> literal tensors, prompt text,
    seed, size/length, SaveImage -> InfiniteMovieSegmentSave) works unchanged.
    """
    template = {nid: {"class_type": n["class_type"],
                      "inputs": dict(n.get("inputs") or {})}
                for nid, n in chain.items()}

    in_id = next((nid for nid, n in template.items()
                  if n.get("class_type") == "InfiniteStoryEngineStart"), None)
    out_id = next((nid for nid, n in template.items()
                   if n.get("class_type") == "InfiniteStoryEngineResult"), None)

    # --- Engine In: replace each output with a marker / literal ---
    if in_id is not None:
        # slot -> (kind, payload). kind "image" inserts a LoadImage with the
        # marker filename; "text" sets the consumer's text; "literal" sets the
        # consumer's input to a literal (overwritten per segment).
        replacements = {
            0: ("image", "START_IMAGE.png"),
            1: ("image", "END_IMAGE.png"),
            2: ("text", "PROMPT_POSITIVE"),
            # 73: negative (slot 3) removed - seed/width/height/length move
            # to slots 3-6 (Engine In has no negative output anymore).
            3: ("literal", 42),
            4: ("literal", 768),
            5: ("literal", 960),
            6: ("literal", 121),
        }
        for slot, (kind, payload) in replacements.items():
            consumers = []  # (nid, key)
            for nid, n in template.items():
                if nid == in_id:
                    continue
                for key, value in (n.get("inputs") or {}).items():
                    if is_link(value) and str(value[0]) == in_id and value[1] == slot:
                        consumers.append((nid, key))
            if not consumers:
                continue
            if kind == "image":
                li_id = f"_li_{slot}"
                template[li_id] = {"class_type": "LoadImage",
                                   "inputs": {"image": payload}}
                for nid, key in consumers:
                    template[nid]["inputs"][key] = [li_id, 0]
            else:
                for nid, key in consumers:
                    template[nid]["inputs"][key] = payload
        template.pop(in_id, None)

    # --- Engine Out: replace with a SaveImage ---
    if out_id is not None:
        out_node = template[out_id]
        images_src = None
        for key in ("images", "video"):
            value = (out_node.get("inputs") or {}).get(key)
            if is_link(value):
                images_src = (str(value[0]), value[1])
                break
        # 76: capture the audio source (if connected to EngineOut.audio) so
        # build_segment can pass it on to SegmentSave.audio.
        audio_src = None
        audio_value = (out_node.get("inputs") or {}).get("audio")
        if is_link(audio_value):
            audio_src = (str(audio_value[0]), audio_value[1])
        # Remove links to the Engine Out.
        for nid, n in list(template.items()):
            if nid == out_id:
                continue
            for key, value in list((n.get("inputs") or {}).items()):
                if is_link(value) and str(value[0]) == out_id:
                    del n["inputs"][key]
        template.pop(out_id, None)
        if images_src is not None:
            save_inputs = {"images": [images_src[0], images_src[1]],
                           "filename_prefix": "infinite_movie"}
            if audio_src is not None:
                save_inputs["audio"] = [audio_src[0], audio_src[1]]
            template["_save"] = {"class_type": "SaveImage", "inputs": save_inputs}

    return template


def _derive_cfg_from_graph(template: dict, out_node: dict) -> dict:
    """Derive the cfg from the extracted engine graph (Task 57e, step 2).

    The cfg is derived FROM THE CHAIN, not from a preset selection:
    - fps (from the Engine Out's fps widget)
    - length_mod (from the Engine Out's length_grid, PRIORITY; else the size node)
    - default_width/height/length (from the size node)
    - family = "ltx" | "wan" | "other" (from the node classes)
    - preset (a label derived from the family, used in the segment key)
    - seed_class_types, size_class_type, size_inputs, save_class_type
    - start_image_marker, end_image_marker, prompt_marker

    PRESET_CONFIGS is NOT used here as a fallback – it stays an internal
    knowledge table for the example groups and the tests only (Task 57e).
    """
    fps = out_node.get("inputs", {}).get("fps", 24)
    length_grid = out_node.get("inputs", {}).get("length_grid", 0)

    # Family detection from the node classes.
    classes = {n.get("class_type", "") for n in template.values()}
    if "EmptyLTXVLatentVideo" in classes or "LTXVAddGuide" in classes:
        family = "ltx"
    elif "WanFirstLastFrameToVideo" in classes:
        family = "wan"
    elif "MiniMaxH3ImageToVideo" in classes:
        family = "minimax"
    else:
        family = "other"
    preset = {"ltx": "ltx25_flf2v", "wan": "wan22_flf2v_lightning",
              "minimax": "minimax_h3_flf2v"}.get(family, "other")

    # Find the size node.
    size_class = None
    for nid, n in template.items():
        ct = n.get("class_type", "")
        if ct in ("EmptyLTXVLatentVideo", "WanFirstLastFrameToVideo"):
            size_class = ct
            break
    if size_class is None:
        # Any other engine: the first node that takes width + height + length
        # (e.g. MiniMaxH3ImageToVideo) is the size node.
        for nid, n in sorted(template.items()):
            if {"width", "height", "length"} <= set(n.get("inputs") or {}):
                size_class = n.get("class_type")
                break

    # length_mod: Engine Out's length_grid has PRIORITY, else the size node.
    if length_grid:
        length_mod = int(length_grid)
    elif size_class == "EmptyLTXVLatentVideo":
        length_mod = 8
    elif size_class == "WanFirstLastFrameToVideo":
        length_mod = 4
    else:
        length_mod = {"ltx": 8, "wan": 4, "minimax": 17}.get(family, 8)

    cfg = {
        "preset": preset,
        "family": family,
        "fps": fps,
        "length_mod": length_mod,
        "default_width": 768,
        "default_height": 960,
        "default_length": 121,
        "start_image_marker": "START_IMAGE.png",
        "end_image_marker": "END_IMAGE.png",
        "prompt_marker": "PROMPT_POSITIVE",
        "seed_class_types": ("RandomNoise",),
        "size_class_type": size_class,
        "size_inputs": ("width", "height", "length"),
        "save_class_type": "SaveImage",
    }

    # Size / length defaults from the size node.
    if size_class is not None:
        for nid, n in template.items():
            if n.get("class_type") == size_class:
                inputs = n.get("inputs", {})
                cfg["default_width"] = inputs.get("width", cfg["default_width"])
                cfg["default_height"] = inputs.get("height", cfg["default_height"])
                cfg["default_length"] = inputs.get("length", cfg["default_length"])
                break

    # Find the seed node
    for nid, n in template.items():
        ct = n.get("class_type", "")
        # 2026-11-13: plain KSampler too (MiniMax H3 engine) - before, its seed stayed
        # the Engine In literal 42: every shot, variant B and REDO used the same seed.
        if ct in ("RandomNoise", "KSamplerAdvanced", "KSampler"):
            cfg["seed_class_types"] = (ct,)
            break

    # Find the save node
    for nid, n in template.items():
        ct = n.get("class_type", "")
        if ct == "SaveImage":
            cfg["save_class_type"] = "SaveImage"
            break

    # Find the LoadImage nodes
    for nid, n in template.items():
        if n.get("class_type") == "LoadImage":
            img = n.get("inputs", {}).get("image", "")
            img = img if isinstance(img, str) else ""   # link/number (shifted widgets) -> no marker
            if "START" in img:
                cfg["start_image_marker"] = img
            elif "END" in img:
                cfg["end_image_marker"] = img

    # Find the prompt node
    for nid, n in template.items():
        if n.get("class_type") == "CLIPTextEncode":
            text = n.get("inputs", {}).get("text", "")
            text = text if isinstance(text, str) else ""  # link/number -> no marker (error 2026-11-04: int not iterable)
            if "PROMPT" in text or "POSITIVE" in text:
                cfg["prompt_marker"] = text

    return cfg
