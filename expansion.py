"""Expansion graph builder for InfiniteMovieRender.

Builds the per-segment sub-graphs from the verified API templates
(wan22_flf2v_lightning / ltx25_flf2v) and wires in the InfiniteMovieRender-specific
output nodes (InfiniteMovieSegmentSave, InfiniteMovieSegmentPaths collector).

Key mechanics (verified against core source, v0.42):
- The expand graph is a plain dict (same format as GraphBuilder.finalize()).
- Literal tensor values in node inputs work at execution time
  (execution.py:164-195, get_input_data wraps non-link inputs in a list).
- Nodes with literal tensor inputs get an unhashable (NaN) cache key and are
  therefore always re-executed (caching.py:55, to_hashable).
- Loader nodes (scalar inputs only) get hashable cache keys and are executed
  once, then cached (caching.py:83-149, CacheKeySetInputSignature).
- Output nodes (is_output_node=True -> OUTPUT_NODE=True) in the expansion are
  added to the execution list and DO run (execution.py:581-615).
- The LoadImage nodes' outputs are replaced with literal tensor values so the
  segment nodes consume the actual image tensors instead of loading from disk.
"""

from __future__ import annotations

import hashlib
import json
import os

from comfy_execution.graph_utils import is_link

# ---------------------------------------------------------------------------
# Preset configuration
# ---------------------------------------------------------------------------

_HERE = os.path.dirname(os.path.abspath(__file__))
_TEMPLATES_DIR = os.path.join(_HERE, "templates")


# 151: variant letters, A is always present; variant k (0-based) = LETTERS[k].
LETTERS = "abcd"

# Seed offset of each variant over the A seed (B unchanged from Auftrag 61: +500).
VARIANT_SEED_OFFSET = {"a": 0, "b": 500, "c": 250, "d": 750}


def segment_path(output_dir, index):
    """Single source of truth for segment file names (Auftrag 54)."""
    return os.path.join(output_dir, f"seg_{index:03d}.mp4")


def segment_path_v(output_dir, index, letter):
    """Variant file name (151): A = seg_XXX.mp4, B/C/D = seg_XXX_<letter>.mp4 next to it."""
    letter = str(letter).lower()
    if letter == "a":
        return segment_path(output_dir, index)
    return os.path.join(output_dir, f"seg_{index:03d}_{letter}.mp4")


def segment_path_b(output_dir, index):
    """Variant B file name (Auftrag 61): seg_XXX_b.mp4 next to seg_XXX.mp4."""
    return segment_path_v(output_dir, index, "b")


def _segment_plan(n_images: int, loop: bool, frames: list, length: int, open_films=(), empty=(), inherit=()) -> list:
    """Ordered films as (start_idx, end_idx, seg_length, kind); kind 'scene', 'loop', 'open', 'arrive' or
    'text'. Film k is frames[k] frames long (missing = length) - the loop film too (storyboard ⏱ on the last row).

    One image without loop = an 'open' film: start image + prompt, no end image (end_idx None).
    A cut row with a prompt (open_films, user 2026-11-15) is 'open' too: start image only, no end image;
    the hard cut after it is handled by the Cut node (storyboard.hard_cuts).
    An empty (black placeholder) frame on a side (empty, user 2026-11-15: "schwarz heißt leer") drops that
    guidance: end empty (or open_films) -> 'open' (end_idx None), start empty -> 'arrive' (start_idx stays
    the row - None already means the previous film's last frame), both empty -> 'text' (end_idx None).
    The loop film follows the same rule. The one-image cases stay as they are.
    An inherit frame (inherit, user 2026-11-15: "last frame of the previous video"): the film into it has an open
    end, the film from it starts at that film's LAST FRAME (start_idx None, like pass 2 of a one-image loop).
    Empty frame followed by an inherit frame (user 2026-11-15: "the film with an open end hands its end image over
    as start image"): the film empty -> inherit starts at the last frame of the open film before, end free.
    """
    if n_images == 1:
        ends = [(0, None, "open")] + ([(None, 0, "loop")] if loop else [])
    else:
        ends = [(i, i + 1, "scene") for i in range(n_images - 1)] + ([(n_images - 1, 0, "loop")] if loop else [])
        opens = set(open_films or ())
        empties = set(empty or ())
        inh = set(inherit or ())
        ends = [(a, None, "text" if a in empties else "open") if i in opens or b in empties or b in inh
                else (a, b, "arrive" if a in empties else kind)
                for i, (a, b, kind) in enumerate(ends)]
        ends = [(None if a in inh else a, b, kind) for a, b, kind in ends]
        ends = [(None, None, "open") if kind == "text" and a in empties and (a + 1) % n_images in inh else (a, b, kind)
                for a, b, kind in ends]
    return [(a, b, frames[k] if k < len(frames) else length, kind) for k, (a, b, kind) in enumerate(ends)]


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
    (Auftrag 57e: flat chain AND subgraph prefix).

    Resolution of the Engine Out (Auftrag 57e, user decision 2026-11-01):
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
    # Convert DynamicPrompt to dict if needed (Auftrag 41: dynprompt is a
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
    """Extract the flat engine chain (Auftrag 57e, finding 1): all nodes reachable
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
    marker structure that build_segment expect (Auftrag 57e,
    Befund 3).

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
    """Derive the cfg from the extracted engine graph (Auftrag 57e, step 2).

    The cfg is derived FROM THE CHAIN, not from a preset selection:
    - fps (from the Engine Out's fps widget)
    - length_mod (from the Engine Out's length_grid, PRIORITY; else the size node)
    - default_width/height/length (from the size node)
    - family = "ltx" | "wan" | "other" (from the node classes)
    - preset (a label derived from the family, used in the segment key)
    - seed_class_types, size_class_type, size_inputs, save_class_type
    - start_image_marker, end_image_marker, prompt_marker

    PRESET_CONFIGS is NOT used here as a fallback – it stays an internal
    knowledge table for the example groups and the tests only (Auftrag 57e).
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _find_nodes_by_class(graph: dict, class_type: str) -> list[str]:
    return [nid for nid, n in graph.items() if n.get("class_type") == class_type]


def _find_loadimage_by_marker(graph: dict, marker: str) -> str | None:
    for nid, n in graph.items():
        if n.get("class_type") == "LoadImage" and n.get("inputs", {}).get("image") == marker:
            return nid
    return None


def _find_prompt_input(graph: dict, marker: str) -> tuple[str, str] | None:
    """(node id, input name) holding the prompt marker. CLIPTextEncode.text first,
    else any input whose value is the marker (e.g. MiniMaxH3ImageToVideo.prompt)."""
    for nid, n in graph.items():
        if n.get("class_type") == "CLIPTextEncode" and n.get("inputs", {}).get("text") == marker:
            return nid, "text"
    for nid, n in graph.items():
        for key, value in (n.get("inputs") or {}).items():
            if value == marker:
                return nid, key
    return None


def _replace_links_to(graph: dict, source_id: str, new_value):
    """Replace every link [source_id, idx] in the graph with new_value,
    and remove the source node itself."""
    for nid, n in list(graph.items()):
        for key, value in list(n.get("inputs", {}).items()):
            if is_link(value) and value[0] == source_id:
                n["inputs"][key] = new_value
    graph.pop(source_id, None)


# Open shot (1 image, loop off): image nodes between the end-image loader and the
# conditioning node are dropped with it; the conditioning node loses the end image.
_END_PASSTHROUGH = {"LTXVPreprocess", "ImageScale", "ImageScaleBy", "ImageScaleToTotalPixels",
                    "ImageResizeKJv2", "UpscaleCropUniversal", "ImageResize+"}
# class -> optional end-image input (deleted -> the node runs without an end frame)
_END_OPTIONAL = {"WanFirstLastFrameToVideo": "end_image", "WanFunInpaintToVideo": "end_image",
                 "Wan22FunControlToVideo": "end_image",
                 "MiniMaxH3ImageToVideo": "last_frame"}   # optional in comfy_extras/nodes_minimax_h3.py:133
# class -> {output slot: input to pass through} (node bypassed, its guide disappears)
_END_BYPASS = {"LTXVAddGuide": {0: "positive", 1: "negative", 2: "latent"}}

# Empty (black placeholder) start frame (user 2026-11-15: "schwarz heißt leer"): image nodes between the
# start-image loader and the conditioning node are dropped with it; the conditioning node loses the start image.
_START_PASSTHROUGH = _END_PASSTHROUGH
# class -> optional start-image input (deleted -> the node runs without a start frame)
_START_OPTIONAL = {"WanFirstLastFrameToVideo": "start_image", "WanFunInpaintToVideo": "start_image",
                   "MiniMaxH3ImageToVideo": "first_frame"}   # optional in comfy_extras/nodes_minimax_h3.py:148
# class -> {output slot: input to pass through} (node bypassed, its guide disappears)
_START_BYPASS = {"LTXVAddGuide": {0: "positive", 1: "negative", 2: "latent"}}


def _drop_end_image(graph: dict, source_id: str) -> None:
    """Remove the end-image loader and everything that only exists to feed the end
    frame into the model (open shot: start image + prompt, end not defined)."""
    for nid, n in list(graph.items()):
        if nid not in graph:
            continue
        for key, value in list(n.get("inputs", {}).items()):
            if not (is_link(value) and value[0] == source_id):
                continue
            cls = n["class_type"]
            if cls in _END_PASSTHROUGH:
                _drop_end_image(graph, nid)
            elif _END_OPTIONAL.get(cls) == key:
                del n["inputs"][key]
            elif cls in _END_BYPASS:
                bypass = _END_BYPASS[cls]
                for cid, c in graph.items():
                    for ck, cv in list(c.get("inputs", {}).items()):
                        if is_link(cv) and cv[0] == nid:
                            c["inputs"][ck] = n["inputs"][bypass[cv[1]]]
                graph.pop(nid, None)
            else:
                raise ValueError(
                    f"InfiniteMovieRender: an empty (black) start/end frame needs an engine that can run "
                    f"without it; '{cls}.{key}' needs it.")
    graph.pop(source_id, None)


def _drop_start_image(graph: dict, source_id: str) -> None:
    """Remove the start-image loader and everything that only exists to feed the start
    frame into the model (empty start frame: end image + prompt, start not defined)."""
    for nid, n in list(graph.items()):
        if nid not in graph:
            continue
        for key, value in list(n.get("inputs", {}).items()):
            if not (is_link(value) and value[0] == source_id):
                continue
            cls = n["class_type"]
            if cls in _START_PASSTHROUGH:
                _drop_start_image(graph, nid)
            elif _START_OPTIONAL.get(cls) == key:
                del n["inputs"][key]
            elif cls in _START_BYPASS:
                bypass = _START_BYPASS[cls]
                for cid, c in graph.items():
                    for ck, cv in list(c.get("inputs", {}).items()):
                        if is_link(cv) and cv[0] == nid:
                            c["inputs"][ck] = n["inputs"][bypass[cv[1]]]
                graph.pop(nid, None)
            else:
                raise ValueError(
                    f"InfiniteMovieRender: an empty (black) start/end frame needs an engine that can run "
                    f"without it; '{cls}.{key}' needs it.")
    graph.pop(source_id, None)


def _reusable_segment(path: str, key: str) -> bool:
    """Reuse an existing shot unless its seed or its render size changed (user 2026-11-10: only 'reseed' decides
    what is rendered again - edited prompts, images or lengths do not; a shot of another size, or one that now ends
    open / at an image (storyboard cut), cannot join the film).
    The key file still stores the full key; only its 'seed=…', 'size=…' and 'end=…' parts are compared. A missing file or
    key file -> render."""
    def head(k):
        return [p for p in k.strip().split(";") if p.startswith(("seed=", "size=", "end="))]
    try:
        return os.path.getsize(path) > 0 and head(open(path + ".key", encoding="utf-8").read()) == head(key)
    except OSError:
        return False


def _last_frame_tensor(path: str):
    """Last frame of a finished segment mp4 as an image tensor (1, H, W, 3), 0..1."""
    import av
    import numpy as np
    import torch
    last = None
    with av.open(path) as c:
        for frame in c.decode(video=0):
            last = frame
    if last is None:
        raise ValueError(f"InfiniteMovieRender: no frames in {path}")
    return torch.from_numpy(np.ascontiguousarray(last.to_ndarray(format="rgb24"))).unsqueeze(0).float() / 255.0


def _reuse_node(graph: dict, nid: str, path: str) -> str:
    """Provide just the path instead of a sampler graph (Core PrimitiveString, output 0 = STRING like SegmentSave)."""
    graph[nid] = {"class_type": "PrimitiveString", "inputs": {"value": path}}
    print(f"[InfiniteMovie] segment unchanged, reusing {os.path.basename(path)}")
    return nid


def _set_trigger(graph: dict, nid: str, src: str) -> None:
    if graph[nid]["class_type"] == "InfiniteMovieSegmentSave":
        graph[nid]["inputs"]["trigger"] = [src, 0]


def build_segment(template: dict, cfg: dict, prefix: str,
                  start_tensor, end_tensor,
                  prompt: str,
                  seed: int, width: int, height: int, length: int,
                  kind: str = "scene") -> dict:
    """Build one segment graph (prefixed copy of the template) with the
    LoadImage outputs replaced by literal tensors and the SaveImage node
    replaced by a InfiniteMovieSegmentSave node.

    kind (from _segment_plan): 'arrive' drops the start image (end image + prompt only),
    'text' drops both (prompt only); 'open' drops the end image as before (end_tensor None).

    Returns (segment_graph, save_node_id).
    """
    # 1. Prefix all node IDs and remap internal links.
    seg = {}
    for nid, n in template.items():
        new_id = prefix + nid
        new_inputs = {}
        for key, value in n.get("inputs", {}).items():
            if is_link(value):
                new_inputs[key] = [prefix + value[0], value[1]]
            else:
                new_inputs[key] = value
        seg[new_id] = {"class_type": n["class_type"], "inputs": new_inputs}

    # 2. Replace LoadImage outputs with literal tensors.
    start_src = _find_loadimage_by_marker(template, cfg["start_image_marker"])
    end_src = _find_loadimage_by_marker(template, cfg["end_image_marker"])
    if start_src is None or end_src is None:
        raise ValueError("Template missing LoadImage markers for preset")
    if kind in ("arrive", "text"):
        _drop_start_image(seg, prefix + start_src)
    else:
        _replace_links_to(seg, prefix + start_src, start_tensor)
    if end_tensor is None:
        _drop_end_image(seg, prefix + end_src)
    else:
        _replace_links_to(seg, prefix + end_src, end_tensor)

    # 3. Set prompt. (73: negative is no longer set - the negative encoder
    # stays empty; Engine In has no negative output anymore.)
    prompt_hit = _find_prompt_input(template, cfg["prompt_marker"])
    if prompt_hit is not None:
        seg[prefix + prompt_hit[0]]["inputs"][prompt_hit[1]] = prompt

    # 4. Set seed on all sampler / noise nodes.
    for nid, n in seg.items():
        if n["class_type"] in cfg["seed_class_types"]:
            for key in ("noise_seed", "seed"):   # KSamplerAdvanced/RandomNoise | KSampler
                if key in n["inputs"]:
                    n["inputs"][key] = seed

    # 5. Set size / length.
    for nid, n in seg.items():
        if n["class_type"] == cfg["size_class_type"]:
            for field in cfg["size_inputs"]:
                if field in n["inputs"]:
                    n["inputs"][field] = {"width": width, "height": height,
                                          "length": length}[field]

    # 6. Replace SaveImage with InfiniteMovieSegmentSave.
    save_src = _find_nodes_by_class(template, cfg["save_class_type"])
    if not save_src:
        raise ValueError("Template missing SaveImage node")
    save_id = prefix + save_src[0]
    # The SaveImage node's 'images' input is a link to the VAEDecode output.
    # InfiniteMovieSegmentSave keeps that link and adds path/index/trigger inputs.
    images_link = seg[save_id]["inputs"].get("images")
    # 76: wire the audio source (from EngineOut.audio, carried along as "audio"
    # on the SaveImage placeholder in _chain_to_template) to SegmentSave.audio.
    # Without an audio source (e.g. Wan) the input stays empty.
    audio_link = seg[save_id]["inputs"].get("audio")
    seg_save_inputs = {
        "frames": images_link,
        "path": "",          # filled in by the caller
        "index": 0,          # filled in by the caller
        "total": 1,          # filled in by the caller
        "fps": cfg["fps"],
        "trigger": "",       # dependency link (ignored)
    }
    # Settings > audio off: do not wire the audio -> audio decode + audio VAE never run (only linked
    # nodes of an expansion are executed).
    if is_link(audio_link) and cfg.get("audio", True):
        seg_save_inputs["audio"] = audio_link
    seg[save_id] = {
        "class_type": "InfiniteMovieSegmentSave",
        "inputs": seg_save_inputs,
    }

    return seg, save_id


# ---------------------------------------------------------------------------
# Full expansion
# ---------------------------------------------------------------------------

def build_expansion_graph(unique_id: str, preset: str,
                          images: list,
                          prompts: list[str],
                          seed: int, width: int, height: int, length: int,
                          loop: bool,
                          output_dir: str,
                          frames: list[int],
                          seed_bumps: dict | None = None,
                          template: dict | None = None,
                          cfg: dict | None = None,
                           variants: int = 1, films=None, prompts_v=None, open_films=None,
                           empty=None, inherit=None) -> tuple[dict, bool]:
    """Build the full expansion graph for InfiniteMovieRender.

    Args:
        unique_id: the InfiniteMovieRender node's unique ID (used as ID prefix root).
        preset: a label (the family name) used in the segment key.
        images: list of image tensors (each a torch tensor, HWC or CHW as
            produced by the image loader / preprocessing).
        prompts: one prompt per film (len == the number of films); film k renders with prompts[k].
        prompts_v: own prompts per variant letter (151): {"b": [...], "c": [...], "d": [...]},
            each list the same length as prompts; an empty entry (or a missing letter) = the letter
            uses A's prompt.
        seed: base seed (per-segment seed = seed + segment_index
            + 1000 * seed_bumps.get(segment_number, 0)).
        width, height, length: render size / default frame count (fallback for a missing per-film length).
        loop: whether to add the closing N->1 segment.
        output_dir: directory for segment files (also the film save_folder).
        frames: one frame count per film (already on the engine's (mod*n+1) grid);
            film k renders frames[k] frames long.
        seed_bumps: {segment number (1-based): bump count} from InfiniteMovieRender.reseed;
            each bump adds 1000 to that segment's seed, the others keep theirs.
        open_films: film ids of cut rows with a prompt (storyboard.open_films): they render an open film
            (start image only, end_idx None), a hard cut follows (storyboard.hard_cuts).
        empty: row indices whose image is the black placeholder (storyboard.is_empty_image): the frame on
            that side is dropped from the engine (kinds 'arrive' / 'text', user 2026-11-15).

    Ordering note: a InfiniteMovieSegmentPaths collector is ALWAYS built and links one
    Autogrow input per segment to the corresponding InfiniteMovieSegmentSave output, so
    it depends on every segment. InfiniteMovieRender's segment_paths output links to the
    collector, which blocks the parent until all segments finish
    (execution.py:600-613 strong links). Film assembly is not part of the expansion:
    the visible Cut / Even Motion nodes read the segments from the sync pipe.

    Returns:
        The expansion graph dict (same format as GraphBuilder.finalize()) and
        renders: True when at least one film is rendered (not reused from disk).

    template/cfg (Auftrag 57e): the engine graph extracted from the workflow
    (engine_to_template) and the cfg derived from it. No load_template /
    PRESET_CONFIGS fallback – the engine chain is the single source of truth.
    """
    if template is None or cfg is None:
        raise ValueError("build_expansion_graph requires template and cfg (Auftrag 57e)")

    n_images = len(images)
    # --- Per-segment graphs ---
    # films: film ids that are rendered (storyboard cut rows start none); the id keeps seed, file and prompt.
    plan = [(k, *p) for k, p in enumerate(_segment_plan(n_images, loop, frames, length, open_films, empty, inherit))
            if films is None or k in set(films)]
    n_segments = len(plan)
    if n_segments < 1:
        raise ValueError("InfiniteMovieRender needs at least 1 image.")

    graph: dict = {}
    save_ids: list[str] = []      # Variant A save nodes (the collector links to these)
    save_ids_v: dict[str, list[str]] = {L: [] for L in LETTERS[1:]}   # B/C/D saves (151, only when variants >= 2)
    renders = False                # True when at least one film is rendered (not reused from disk)

    prev_key, prev_save, prev_path = None, None, None   # previous segment (variant A)
    prev_i = None
    for pos, (i, start_idx, end_idx, seg_length, kind) in enumerate(plan):
        end_tensor = images[end_idx] if end_idx is not None else None
        if start_idx is None and (prev_path is None or (n_images > 1 and prev_i != i - 1)):
            raise ValueError(f"Director: the inherit frame of film {i + 1} needs the film right before it "
                             "(not the first row, no cut in between)")
        if start_idx is None:
            # 1-image loop, pass 2: start = last frame of the previous segment. Rendered in this run ->
            # link to its decoded frames (the segment waits for it); reused -> read it from the mp4.
            if graph.get(prev_save, {}).get("class_type") == "InfiniteMovieSegmentSave":
                last_id = f"{unique_id}_s{i}_prev_last"
                graph[last_id] = {"class_type": "ImageFromBatch", "inputs": {
                    "image": graph[prev_save]["inputs"]["frames"], "batch_index": -1, "length": 1}}
                start_value = [last_id, 0]
            else:
                start_value = _last_frame_tensor(prev_path)
        else:
            start_value = images[start_idx]
        seg_prompt = prompts[i]
        _b = seed_bumps or {}
        seg_seed = seed + i + 1000 * (_b.get(i + 1, 0) + _b.get(f"{i + 1}a", 0))

        # Key of everything that shapes the segment (shared by A and B except the seed):
        # InfiniteMovieSegmentSave only reuses an existing file when the key matches
        # (seed / prompt / preset / engine / images / length). 73: negative no longer applies.
        h = hashlib.md5(seg_prompt.encode("utf-8"))
        h.update(preset.encode("utf-8"))
        # The engine (model / LoRA / sampler / frame rate inside the template) and the fps shape
        # the render too - hash them so a swapped model or changed fps never reuses a stale segment.
        h.update(json.dumps(template, sort_keys=True, default=str).encode("utf-8"))
        h.update(str(cfg.get("fps", "")).encode("utf-8"))
        if start_idx is None:
            h.update(f"after:{prev_key}".encode("utf-8"))   # pass 2 follows pass 1's exact result
        for t in ((images[start_idx] if start_idx is not None else None), end_tensor):
            h.update(t.cpu().numpy().tobytes() if t is not None else b"open")
        # Settings > audio on: its own key (do not reuse silently rendered segments as "with audio");
        # off: key as before - existing segments stay valid, the film becomes silent when chained.
        if cfg.get("audio"):
            h.update(b"audio")
        base_hash = h.hexdigest()

        # --- Variant A (seed as before, seg_XXX.mp4) ---
        prefix_a = f"{unique_id}_s{i}_"
        key_a = f"seed={seg_seed};size={width}x{height};end={kind};len={seg_length};{base_hash}"
        if _reusable_segment(segment_path(output_dir, i), key_a):
            save_id_a = _reuse_node(graph, f"{prefix_a}reuse", segment_path(output_dir, i))
        else:
            seg_a, save_id_a = build_segment(
                template, cfg, prefix_a,
                start_tensor=start_value,
                end_tensor=end_tensor,
                prompt=seg_prompt,
                seed=seg_seed,
                width=width, height=height, length=seg_length,
                kind=kind,
            )
            renders = True
            # Add the segment to the graph, then fill in the save path / index.
            graph.update(seg_a)
            graph[save_id_a]["inputs"]["path"] = segment_path(output_dir, i)
            graph[save_id_a]["inputs"]["index"] = pos
            graph[save_id_a]["inputs"]["total"] = n_segments
            graph[save_id_a]["inputs"]["key"] = key_a
        save_ids.append(save_id_a)
        prev_key, prev_save, prev_path = key_a, save_id_a, segment_path(output_dir, i)
        prev_i = i

        # --- Variants B/C/D (151: seed A + per-letter offset, seg_XXX_<letter>.mp4) – only when variants >= 2 ---
        for letter in LETTERS[1:variants]:
            prefix_v = f"{unique_id}_s{i}{letter}_"
            # own prompt for this letter: own key (same prompt as A -> the key as before, existing files stay valid)
            letter_prompts = (prompts_v or {}).get(letter) or []
            prompt_v = ((letter_prompts[i] if i < len(letter_prompts) else "") or "").strip() or seg_prompt
            # per-letter seed offset (B +500 as before, C +250, D +750) with only its own bumps ("2b", "2c", "2d")
            seed_v = seed + i + VARIANT_SEED_OFFSET[letter] + 1000 * (_b.get(i + 1, 0) + _b.get(f"{i + 1}{letter}", 0))
            hash_v = base_hash if prompt_v == seg_prompt else \
                hashlib.md5(f"{base_hash}|{letter}:{prompt_v}".encode("utf-8")).hexdigest()
            key_v = f"seed={seed_v};size={width}x{height};end={kind};len={seg_length};{hash_v}"
            path_v = segment_path_v(output_dir, i, letter)
            if _reusable_segment(path_v, key_v):
                save_id_v = _reuse_node(graph, f"{prefix_v}reuse", path_v)
            else:
                seg_v, save_id_v = build_segment(
                    template, cfg, prefix_v,
                    start_tensor=start_value,
                    end_tensor=end_tensor,
                    prompt=prompt_v,
                    seed=seed_v,
                    width=width, height=height, length=seg_length,
                    kind=kind,
                )
                renders = True
                graph.update(seg_v)
                graph[save_id_v]["inputs"]["path"] = path_v
                graph[save_id_v]["inputs"]["index"] = pos
                graph[save_id_v]["inputs"]["total"] = n_segments
                graph[save_id_v]["inputs"]["key"] = key_v
            save_ids_v[letter].append(save_id_v)
        # 2026-11-03 fix: the parent does NOT wait for unconnected output nodes of the expansion -
        # Assemble started before seg_001_b.mp4 existed (smoke varianten_095500). Therefore the saves are
        # chained last -> ... -> B -> A (151: D -> C -> B -> A): each A waits for all its variants, the
        # collector for all A, its output (segment_paths) stays the A list.
        saves = [save_id_a] + [save_ids_v[L][-1] for L in LETTERS[1:variants]]
        for j in range(1, len(saves)):
            _set_trigger(graph, saves[j - 1], saves[j])

    # 75: InfiniteMovieVRAMAcquire removed from the expansion.
    # InfiniteMovieRender.execute calls vram.wait_acquire() directly before
    # building the expansion, so the acquire node is redundant.

    # --- Collector (InfiniteMovieSegmentPaths): depends on ALL segments ---
    # Always built. Links one Autogrow input per segment to the corresponding
    # InfiniteMovieSegmentSave output, so the collector (and therefore the parent
    # InfiniteMovieRender, whose segment_paths output links to it) is blocked until every
    # segment has finished (execution.py:600-613 strong links).
    collector_id = f"{unique_id}_collector"
    collector_inputs = {}
    for j, sid in enumerate(save_ids):
        collector_inputs[f"segments.segment{j}"] = [sid, 0]  # Autogrow flat: name.prefixN
    graph[collector_id] = {"class_type": "InfiniteMovieSegmentPaths",
                           "inputs": collector_inputs}

    return graph, renders
