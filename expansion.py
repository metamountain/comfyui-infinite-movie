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
from .expansion_template import (
    PRESET_CONFIGS,
    load_template,
    engine_to_template,
    _extract_flat_chain,
    _chain_to_template,
    _derive_cfg_from_graph,
)


# ---------------------------------------------------------------------------
# Preset configuration
# ---------------------------------------------------------------------------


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


def _segment_plan(n_images: int, loop: bool, frames: list, length: int, open_films=(), empty=()) -> list:
    """Ordered films as (start_idx, end_idx, seg_length, kind); kind 'scene', 'loop' or 'open'.
    Film k is frames[k] frames long (missing = length) - the loop film too (storyboard ⏱ on the last row).

    One image without loop = an 'open' film: start image + prompt, no end image (end_idx None).
    A cut row with a prompt (open_films) is 'open' too: start image only, no end image;
    the hard cut after it is handled by the Cut node (storyboard.hard_cuts).
    An empty frame (empty: rows without an image or with the black placeholder) is an open end with a handover:
    the film into it is 'open' (end_idx None), the film out of it starts at the LAST FRAME of the film before
    (start_idx None, like pass 2 of a one-image loop). Image 1 -> empty -> image 1 (loop) thus closes seamlessly.
    Without a rendered film right before it, build_expansion_graph drops the start ('arrive' / 'text').
    """
    if n_images == 1:
        ends = [(0, None, "open")] + ([(None, 0, "loop")] if loop else [])
    else:
        ends = [(i, i + 1, "scene") for i in range(n_images - 1)] + ([(n_images - 1, 0, "loop")] if loop else [])
        opens = set(open_films or ())
        empties = set(empty or ())
        ends = [(None if a in empties else a,
                 None if i in opens or b in empties else b,
                 "open" if i in opens or b in empties else kind)
                for i, (a, b, kind) in enumerate(ends)]
    return [(a, b, frames[k] if k < len(frames) else length, kind) for k, (a, b, kind) in enumerate(ends)]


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
    """Reuse an existing shot unless its seed, its render size, its end or its images changed (edited prompts or
    lengths do not re-render - 'reseed' does; a shot of another size, one that now ends open / at an image, or one
    between other images cannot join the film).
    The key file still stores the full key; only its 'seed=…', 'size=…', 'end=…' and 'img=…' parts are compared. A key
    file written before 'img=' existed has none: its images are not compared. A missing file or key file -> render."""
    def head(k, img=True):
        return [p for p in k.strip().split(";") if p.startswith(("seed=", "size=", "end=") + (("img=",) if img else ()))]
    try:
        old = open(path + ".key", encoding="utf-8").read()
        return os.path.getsize(path) > 0 and head(old) == head(key, img=any(p.startswith("img=") for p in old.split(";")))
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

    kind (from _segment_plan, or the no-predecessor fallback in build_expansion_graph): 'arrive' drops the start image (end image + prompt only),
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
                           empty=None) -> tuple[dict, bool]:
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
        empty: row indices of empty frames (storyboard.is_empty_image): the film into one ends open, the film
            out of one starts at the last frame of the film before (_segment_plan).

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
    plan = [(k, *p) for k, p in enumerate(_segment_plan(n_images, loop, frames, length, open_films, empty))
            if films is None or k in set(films)]
    n_segments = len(plan)
    if n_segments < 1:
        raise ValueError("InfiniteMovieRender needs at least 1 image.")

    graph: dict = {}
    save_ids: list[str] = []      # Variant A save nodes (the collector links to these)
    save_ids_v: dict[str, list[str]] = {L: [] for L in LETTERS[1:]}   # B/C/D saves (151, only when variants >= 2)
    renders = False                # True when at least one film is rendered (not reused from disk)

    prev_key, prev_save, prev_path = None, None, None   # previous segment (variant A)
    prev_i, prev_img = None, ""
    for pos, (i, start_idx, end_idx, seg_length, kind) in enumerate(plan):
        end_tensor = images[end_idx] if end_idx is not None else None
        if start_idx is None and (prev_path is None or (n_images > 1 and prev_i != i - 1)):
            # empty frame without a rendered film right before it (first row, hard cut): no start image
            kind = "arrive" if end_idx is not None else "text"
        if kind in ("arrive", "text"):
            start_value = None
        elif start_idx is None:
            # after an empty frame / 1-image loop pass 2: start = last frame of the previous segment. Rendered in this run ->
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
        if start_idx is None and kind not in ("arrive", "text"):
            h.update(f"after:{prev_key}".encode("utf-8"))   # the handover follows the film before's exact result
        # the images on both sides, compared on reuse ('img='): a new image re-renders the film; a handover start is
        # the film before's last frame, so it follows that film's seed, end and images (prev_img chains them)
        hi = hashlib.md5(f"after:{prev_img}".encode("utf-8") if start_idx is None and kind not in ("arrive", "text")
                         else b"")
        for t in ((images[start_idx] if start_idx is not None else None), end_tensor):
            b = t.cpu().numpy().tobytes() if t is not None else b"open"
            h.update(b)
            hi.update(b)
        img_part = hi.hexdigest()[:12]
        # Settings > audio on: its own key (do not reuse silently rendered segments as "with audio");
        # off: key as before - existing segments stay valid, the film becomes silent when chained.
        if cfg.get("audio"):
            h.update(b"audio")
        base_hash = h.hexdigest()

        # --- Variant A (seed as before, seg_XXX.mp4) ---
        prefix_a = f"{unique_id}_s{i}_"
        key_a = f"seed={seg_seed};size={width}x{height};end={kind};img={img_part};len={seg_length};{base_hash}"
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
        prev_i, prev_img = i, f"{seg_seed}:{kind}:{img_part}"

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
            key_v = f"seed={seed_v};size={width}x{height};end={kind};img={img_part};len={seg_length};{hash_v}"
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
