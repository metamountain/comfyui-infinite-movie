"""Image engine discovery + marker template (Auftrag 203, 218).

Two ways to define the image engine:

Implicit (default, 203): the Artist finds the single active image engine
component in the dynprompt: a link-connected set of known image engine classes
with exactly one KSampler, exactly one VAEDecode, exactly one
EmptyFlux2LatentImage and exactly one CLIPTextEncode reachable upstream from
KSampler.positive. No marker nodes and no engine input - the ordinary model
chain (loaders -> CLIPTextEncode -> KSampler -> VAEDecode) IS the engine.
Muted groups are absent from the API prompt, so muting all but one engine
group switches engines.

Explicit (218): the engine is bounded by the marker nodes
InfiniteImageEditEngineIn (prompt/seed/width/height + ref1..ref8 outputs) and
InfiniteImageEditEngineOut (images input, image_engine output). Anything in
between is the engine - any loaders/samplers/edit models (FLUX.2 Klein,
Qwen-Image-Edit, ...), unknown classes included. The Artist input
'image_engine' is lazy (no Strong-Link, the chain is not executed directly);
image_template_auto reads the wiring from the dynprompt and build_image_job
replaces the links to the EngineIn outputs with the job's literals/refs.

image_template_auto() builds the marker template (the contract of
build_image_job, structure of tools/tests/fixtures/flux_klein_api.json)
directly from the component:
- the positive CLIPTextEncode text -> the marker (ENGINE_PROMPT).
- the KSampler seed -> the literal 42.
- the EmptyFlux2LatentImage width/height -> the literals 1024.
- refs: a ReferenceMultiLatent gets synthetic LoadImage marker nodes
  (ref1.png..ref8.png) on its autogrow slots images.image1..images.image8;
  the classic LoadImage -> ImageScaleToTotalPixels -> VAEEncode ->
  ReferenceLatent chain keeps its own LoadImage nodes, converted to the
  markers in chain order (0-8 refs).
- the VAEDecode output -> an internal SaveImage (_save).

build_image_job() turns the template into a runnable API dict:
- prompt/seed/width/height set as literals (width/height fitted to <= 1 MP,
  multiples of 16).
- filled ref slots: the LoadImage output is replaced by a literal image tensor.
- free ref slots: the feeders (LoadImage, ImageScaleToTotalPixels, VAEEncode)
  are dropped and the ReferenceLatent is bypassed (output 0 = its conditioning
  input), processed in ascending slot order so the chain stays connected.
- unknown class types -> ValueError.
"""

from __future__ import annotations

import re

from comfy_api.latest import io
from comfy_execution.graph_utils import is_link

from .expansion import _replace_links_to


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

# Marker values (match tools/tests/fixtures/flux_klein_api.json).
PROMPT_MARKER = "ENGINE_PROMPT"
REF_MARKER = "ref{}.png"
DEFAULT_SEED = 42
DEFAULT_SIZE = 1024

# Known classes in the image engine template (flux_klein_api.json + SaveImage).
_KNOWN_CLASSES = {
    "UNETLoader", "CLIPLoader", "VAELoader", "CLIPTextEncode", "LoadImage",
    "ImageScaleToTotalPixels", "VAEEncode", "ReferenceLatent", "ConditioningZeroOut",
    "KSampler", "EmptyFlux2LatentImage", "VAEDecode", "SaveImage",
    "ReferenceMultiLatent",   # core "Set Reference Multi Latent": up to 8 refs in ONE node (user 2026-11-16)
}

# The image engine vocabulary: the template classes minus the internal SaveImage.
_ENGINE_CLASSES = _KNOWN_CLASSES - {"SaveImage"}

# ---------------------------------------------------------------------------
# Explicit In/Out marker nodes (218)
# ---------------------------------------------------------------------------

class InfiniteImageEditEngineIn(io.ComfyNode):
    """Engine Image Edit In (218): pack node WITHOUT inputs.

    Provides the engine parameters (prompt, seed, width, height) and the 8
    reference image slots (ref1..ref8). In a normal run execute() returns
    placeholders ("", 0, 1024, 1024, None x8) - the chain is NOT executed
    directly, because the Artist input 'image_engine' is lazy (no Strong-Link).
    The Artist reads the wiring from the dynprompt and replaces the links to
    these outputs with the job's literals/refs (build_image_job).
    """

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteImageEditEngineIn",
            display_name="Engine Image Edit In",
            search_aliases=["infinite movie", "engine", "image", "edit", "in"],
            category="Infinite Movie/0 Setup",
            description="Build your image edit model between Engine Image Edit In and "
                        "Engine Image Edit Out (any loaders/samplers/edit model, e.g. "
                        "FLUX.2 Klein or Qwen-Image-Edit). The prompt/seed/size and the "
                        "reference images (ref1..ref8) are provided per job by the Artist.",
            inputs=[],
            outputs=[
                io.String.Output(display_name="prompt",
                                 tooltip="Prompt (STRING) - per job from the Artist."),
                io.Int.Output(display_name="seed",
                              tooltip="Seed (INT) - per job from the Artist."),
                io.Int.Output(display_name="width",
                              tooltip="Width (INT) - per job from the Artist."),
                io.Int.Output(display_name="height",
                              tooltip="Height (INT) - per job from the Artist."),
                *[io.Image.Output(display_name=f"ref{k}",
                                  tooltip=f"Reference image {k} (IMAGE) - per job from the Artist.")
                  for k in range(1, 9)],
            ],
        )

    @classmethod
    def execute(cls) -> io.NodeOutput:
        # Placeholders: the chain is NOT executed directly (image_engine is lazy,
        # no Strong-Link). The real values are provided by the Artist per job.
        return io.NodeOutput(
            "",    # prompt
            0,     # seed
            1024,  # width
            1024,  # height
            None,  # ref1
            None,  # ref2
            None,  # ref3
            None,  # ref4
            None,  # ref5
            None,  # ref6
            None,  # ref7
            None,  # ref8
        )


class InfiniteImageEditEngineOut(io.ComfyNode):
    """Engine Image Edit Out (218): pack node.

    Takes the engine result (images), provides image_engine (INFINITE_IMAGE_ENGINE).
    Connect it to the Artist's 'image_engine' input (optional). execute() returns a
    placeholder ({}); the chain is NOT executed directly (image_engine is lazy).
    """

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteImageEditEngineOut",
            display_name="Engine Image Edit Out",
            search_aliases=["infinite movie", "engine", "image", "edit", "out"],
            category="Infinite Movie/0 Setup",
            description="Build your image edit model between Engine Image Edit In and "
                        "Engine Image Edit Out (any loaders/samplers/edit model). Connect "
                        "the output to the Artist's image_engine input (optional).",
            inputs=[
                io.Image.Input("images", optional=True,
                               tooltip="The engine result (IMAGE), e.g. from the edit model."),
            ],
            outputs=[
                io.Custom("INFINITE_IMAGE_ENGINE").Output(display_name="image_engine",
                                                         tooltip="Image engine (INFINITE_IMAGE_ENGINE) - "
                                                                 "connect to the Artist's image_engine input."),
            ],
        )

    @classmethod
    def execute(cls, images=None) -> io.NodeOutput:
        # Placeholder: the chain is NOT executed directly (image_engine is lazy).
        return io.NodeOutput({})


IMAGE_ENGINE_NODE_LIST = [InfiniteImageEditEngineIn, InfiniteImageEditEngineOut]

# ReferenceMultiLatent autogrow instance keys (comfy_extras/nodes_edit_model.py):
# the prompt key is "images.image<N>"; the core node sorts the instances by the
# numeric suffix and skips the empty ones, so the slots may be 1..8.
_MULTI_IMAGE_KEY = re.compile(r"^images\.image(\d+)$")


def _to_dict(dynprompt_or_api) -> dict:
    """Convert a DynamicPrompt object to a plain dict (no-op for dicts)."""
    if hasattr(dynprompt_or_api, "original_prompt"):
        dp: dict = {}
        dp.update(dynprompt_or_api.original_prompt)
        dp.update(dynprompt_or_api.ephemeral_prompt)
        dp.update(dynprompt_or_api.node_overrides)
        return dp
    return dynprompt_or_api


def _components(dp: dict) -> list[set]:
    """The undirected link-connected components over the image engine classes."""
    vocab = {nid for nid, n in dp.items() if n.get("class_type") in _ENGINE_CLASSES}
    seen: set = set()
    comps: list[set] = []
    for start in sorted(vocab):
        if start in seen:
            continue
        comp: set = set()
        stack = [start]
        while stack:
            nid = stack.pop()
            if nid in comp or nid not in vocab:
                continue
            comp.add(nid)
            for value in (dp[nid].get("inputs") or {}).values():
                if is_link(value):
                    src = str(value[0])
                    if src in vocab and src not in comp:
                        stack.append(src)
            for cid, c in dp.items():
                if cid not in vocab or cid in comp:
                    continue
                for value in (c.get("inputs") or {}).values():
                    if is_link(value) and str(value[0]) == nid:
                        stack.append(cid)
                        break
        seen |= comp
        comps.append(comp)
    return comps


def _upstream(graph: dict, start_ids) -> set:
    """All nodes reachable backwards from start_ids (inclusive)."""
    out: set = set()
    stack = list(start_ids)
    while stack:
        nid = stack.pop()
        if nid in out or nid not in graph:
            continue
        out.add(nid)
        for value in (graph[nid].get("inputs") or {}).values():
            if is_link(value):
                src = str(value[0])
                if src not in out:
                    stack.append(src)
    return out


# ---------------------------------------------------------------------------
# Explicit In/Out engine (218)
# ---------------------------------------------------------------------------

def _resolve_image_edit_out(dp: dict):
    """The active InfiniteImageEditEngineOut of the dynprompt (None when absent).

    Muted groups are absent from the API prompt, so only the active EngineOuts
    are seen here. Resolution (mirrors expansion.engine_to_template for the
    Director):
    - if an Artist's 'image_engine' input links to an EngineOut, EXACTLY that
      EngineOut is used (a link to a muted/missing EngineOut -> hard error);
    - otherwise the single active EngineOut is used;
    - several active and none connected -> error with the node IDs.
    """
    outs = {nid for nid, n in dp.items()
            if n.get("class_type") == "InfiniteImageEditEngineOut"}
    if not outs:
        return None
    linked = set()
    for nid, n in dp.items():
        if n.get("class_type") == "InfiniteMovieArtist":
            eng = (n.get("inputs") or {}).get("image_engine")
            if is_link(eng):
                linked.add(str(eng[0]))
    linked_in_outs = linked & outs
    if linked and not linked_in_outs:
        raise ValueError(
            "InfiniteMovieImageEngine: the connected image edit engine (Artist · "
            "image_engine) is muted or missing - unmute it or connect an active "
            "Engine Image Edit Out (to the Artist).")
    if len(linked_in_outs) == 1:
        return next(iter(linked_in_outs))
    if len(linked_in_outs) > 1:
        ids = ", ".join(sorted(linked_in_outs))
        raise ValueError(
            f"InfiniteMovieImageEngine: multiple image edit engines connected to "
            f"Artists ({ids}) - connect one per Artist or mute the rest.")
    if len(outs) == 1:
        return next(iter(outs))
    ids = ", ".join(sorted(outs))
    raise ValueError(
        f"InfiniteMovieImageEngine: multiple image edit engines active ({ids}) - "
        f"mute all but one or connect one to the Artist's image_engine input.")


def _extract_image_edit_chain(dp: dict, out_nid: str) -> tuple[dict, str]:
    """The engine chain between the EngineIn and the EngineOut (218).

    Traces upstream from the source of EngineOut.images (following input links
    backwards) and collects every reachable node. Exactly one
    InfiniteImageEditEngineIn must be in the chain. Returns (template, in_nid)
    where template is the chain minus the EngineIn (the EngineOut is not part of
    the chain) with the links to the EngineIn outputs kept as-is, and in_nid is
    the EngineIn node id (the marker for build_image_job).
    """
    out_node = dp[out_nid]
    images = (out_node.get("inputs") or {}).get("images")
    if not is_link(images):
        raise ValueError("InfiniteMovieImageEngine: the Engine Image Edit Out has no "
                         "images input - wire the engine result to it")
    start = str(images[0])
    chain: dict = {}
    visited: set = set()
    stack = [start]
    while stack:
        nid = stack.pop()
        if nid in visited or nid not in dp:
            continue
        visited.add(nid)
        node = dp[nid]
        chain[nid] = node
        for value in (node.get("inputs") or {}).values():
            if is_link(value):
                src = str(value[0])
                if src not in visited:
                    stack.append(src)
    ins = [nid for nid in chain if chain[nid].get("class_type") == "InfiniteImageEditEngineIn"]
    if len(ins) != 1:
        raise ValueError(
            "InfiniteMovieImageEngine: expected exactly one Engine Image Edit In in the "
            f"engine chain (found {len(ins)}) - start the chain at an Engine Image Edit In")
    in_nid = ins[0]
    template = {nid: {"class_type": dp[nid]["class_type"],
                      "inputs": dict(dp[nid].get("inputs") or {})}
                for nid in chain if nid != in_nid}
    return template, in_nid


def _image_template_explicit(dp: dict, out_nid: str) -> dict:
    """The marker template of the explicit In/Out engine (218).

    The chain between the EngineIn and the EngineOut (any nodes, unknown classes
    included) plus an internal SaveImage (_save) on the source of EngineOut.images.
    The links to the EngineIn outputs are kept as-is; the EngineIn id is stored
    under the _engine_in key so build_image_job can replace them.
    """
    template, in_nid = _extract_image_edit_chain(dp, out_nid)
    images = (dp[out_nid].get("inputs") or {}).get("images")
    template["_save"] = {"class_type": "SaveImage",
                         "inputs": {"images": images,
                                    "filename_prefix": "infinite_movie"}}
    template["_engine_in"] = in_nid
    return template


def _component_roles(dp: dict, comp: set):
    """The roles of a valid image engine component (None when invalid).

    Valid: exactly one KSampler, exactly one VAEDecode, exactly one
    EmptyFlux2LatentImage and exactly one CLIPTextEncode reachable upstream
    from KSampler.positive; the node feeding KSampler.positive and every
    input source of the component stay inside it (only the known classes may
    build the engine).
    """
    ks = [n for n in comp if dp[n].get("class_type") == "KSampler"]
    dec = [n for n in comp if dp[n].get("class_type") == "VAEDecode"]
    lat = [n for n in comp if dp[n].get("class_type") == "EmptyFlux2LatentImage"]
    if len(ks) != 1 or len(dec) != 1 or len(lat) != 1:
        return None
    ksid, dec_id, lat_id = ks[0], dec[0], lat[0]
    pos_val = (dp[ksid].get("inputs") or {}).get("positive")
    if not is_link(pos_val):
        return None
    feed = str(pos_val[0])
    if feed not in comp:
        return None
    for nid in comp:
        for value in (dp[nid].get("inputs") or {}).values():
            if is_link(value) and str(value[0]) not in comp:
                return None
    encs = [n for n in (_upstream(dp, {feed}) & comp)
            if dp[n].get("class_type") == "CLIPTextEncode"]
    if len(encs) != 1:
        return None
    multi = [n for n in comp if dp[n].get("class_type") == "ReferenceMultiLatent"]
    if len(multi) > 1:
        return None
    return {"ids": comp, "ksampler": ksid, "decode": dec_id, "latent": lat_id,
            "positive": encs[0], "multi": multi[0] if multi else None}


def find_image_engine(dynprompt_or_api) -> dict:
    """The single active image engine component of the dynprompt.

    Muted groups are absent from the API prompt, so only the active engine is
    seen here. Returns the roles dict of _component_roles (ids, ksampler,
    decode, latent, positive, multi). Raises ValueError for zero or multiple
    valid components.
    """
    dp = _to_dict(dynprompt_or_api)
    candidates = []
    for comp in _components(dp):
        roles = _component_roles(dp, comp)
        if roles is not None:
            candidates.append(roles)
    if not candidates:
        raise ValueError("InfiniteMovieImageEngine: no image engine - add a model chain "
                         "(loaders -> CLIPTextEncode -> KSampler -> VAEDecode with an "
                         "EmptyFlux2LatentImage)")
    if len(candidates) > 1:
        ks = ", ".join(sorted(c["ksampler"] for c in candidates))
        raise ValueError(f"InfiniteMovieImageEngine: multiple image engines active "
                         f"(KSampler {ks}) - mute all but one")
    return candidates[0]


# ---------------------------------------------------------------------------
# Template extraction
# ---------------------------------------------------------------------------

def _attach_multi_refs(template: dict, multi_id: str):
    """The ReferenceMultiLatent ref slots: drop every existing images.imageN
    input and attach the synthetic LoadImage markers (ref1.png..ref8.png) to
    the slots images.image1..images.image8."""
    multi = template[multi_id]
    for key in [k for k in multi["inputs"] if _MULTI_IMAGE_KEY.match(k)]:
        del multi["inputs"][key]
    for k in range(1, 9):
        li_id = f"_li_{k}"
        template[li_id] = {"class_type": "LoadImage",
                           "inputs": {"image": REF_MARKER.format(k)}}
        multi["inputs"][f"images.image{k}"] = [li_id, 0]


def _mark_classic_refs(template: dict, positive_id: str, ksid: str):
    """The classic ref chain (LoadImage -> ImageScaleToTotalPixels -> VAEEncode
    -> ReferenceLatent, chained on the positive conditioning): convert the
    LoadImage of slot k to the marker ref{k}.png in chain order (0-8 refs).

    The chain is walked backwards from KSampler.positive through the
    ReferenceLatents with their LoadImage -> ImageScaleToTotalPixels ->
    VAEEncode feeders and must end at the positive encode. A ReferenceLatent
    without a latent is not a ref slot and ends the walk; a deviating feeder
    class or a chain that does not end at the positive encode -> ValueError.
    """
    pos_val = template[ksid]["inputs"].get("positive")
    if not is_link(pos_val):
        return
    chain = []
    current = str(pos_val[0])
    while template.get(current, {}).get("class_type") == "ReferenceLatent":
        latent = template[current]["inputs"].get("latent")
        if not is_link(latent):
            break    # a ReferenceLatent without a latent is a passthrough: it ends the ref chain
        enc_id = str(latent[0])
        if template.get(enc_id, {}).get("class_type") != "VAEEncode":
            raise ValueError(f"InfiniteMovieImageEngine: unknown class "
                             f"{template.get(enc_id, {}).get('class_type')!r} in the reference chain "
                             f"(expected VAEEncode)")
        pixels = template[enc_id]["inputs"].get("pixels")
        if not is_link(pixels):
            raise ValueError("InfiniteMovieImageEngine: the reference chain has no pixels")
        scale_id = str(pixels[0])
        if template.get(scale_id, {}).get("class_type") != "ImageScaleToTotalPixels":
            raise ValueError(f"InfiniteMovieImageEngine: unknown class "
                             f"{template.get(scale_id, {}).get('class_type')!r} in the reference chain "
                             f"(expected ImageScaleToTotalPixels)")
        image = template[scale_id]["inputs"].get("image")
        if not is_link(image):
            raise ValueError("InfiniteMovieImageEngine: the reference chain has no image")
        load_id = str(image[0])
        if template.get(load_id, {}).get("class_type") != "LoadImage":
            raise ValueError(f"InfiniteMovieImageEngine: unknown class "
                             f"{template.get(load_id, {}).get('class_type')!r} in the reference chain "
                             f"(expected LoadImage)")
        chain.append((current, load_id))
        cond = template[current]["inputs"].get("conditioning")
        if not is_link(cond):
            raise ValueError("InfiniteMovieImageEngine: the reference chain has no conditioning")
        current = str(cond[0])
    if current != positive_id:
        raise ValueError("InfiniteMovieImageEngine: the reference chain does not start "
                         "at the positive CLIPTextEncode")
    if len(chain) > 8:
        raise ValueError("InfiniteMovieImageEngine: too many reference slots (max 8)")
    for k, (_rl_id, load_id) in enumerate(reversed(chain), start=1):
        template[load_id]["inputs"]["image"] = REF_MARKER.format(k)


def image_template_auto(dynprompt_or_api) -> dict:
    """The marker template of the single active image engine component
    (the contract of build_image_job, structure of flux_klein_api.json).

    dynprompt_or_api: a DynamicPrompt object or a plain API-format dict.
    Returns the template dict (API format). The user's own ref feeders are
    replaced by the markers (multi: synthetic LoadImage nodes, classic: the
    chain's LoadImage nodes) and dropped; the decode output is captured by an
    internal SaveImage (_save).

    218: an explicit In/Out engine (InfiniteImageEditEngineOut present) wins -
    the template is the chain between the EngineIn and the EngineOut (any nodes,
    unknown classes included) with the _engine_in marker. Without an EngineOut
    the implicit auto-discovery below applies (all existing behaviour).
    """
    dp = _to_dict(dynprompt_or_api)
    out_nid = _resolve_image_edit_out(dp)
    if out_nid is not None:
        return _image_template_explicit(dp, out_nid)
    roles = find_image_engine(dp)
    template = {nid: {"class_type": dp[nid]["class_type"],
                      "inputs": dict(dp[nid].get("inputs") or {})}
                for nid in roles["ids"]}
    template[roles["positive"]]["inputs"]["text"] = PROMPT_MARKER
    template[roles["ksampler"]]["inputs"]["seed"] = DEFAULT_SEED
    template[roles["latent"]]["inputs"]["width"] = DEFAULT_SIZE
    template[roles["latent"]]["inputs"]["height"] = DEFAULT_SIZE
    if roles["multi"] is not None:
        _attach_multi_refs(template, roles["multi"])
    else:
        _mark_classic_refs(template, roles["positive"], roles["ksampler"])
    template["_save"] = {"class_type": "SaveImage",
                         "inputs": {"images": [roles["decode"], 0],
                                    "filename_prefix": "infinite_movie"}}
    # keep only what the decode needs (drops the user's old ref feeders)
    keep = _upstream(template, {roles["decode"]})
    keep.add("_save")
    return {nid: template[nid] for nid in keep}


# ---------------------------------------------------------------------------
# Job building
# ---------------------------------------------------------------------------

def _fit_size(width: int, height: int) -> tuple[int, int]:
    """Fit width/height to <= 1 MP (1024x1024) and multiples of 16."""
    area = width * height
    max_area = 1024 * 1024
    if area > max_area:
        scale = (max_area / area) ** 0.5
        width = int(width * scale)
        height = int(height * scale)
    width = max((width // 16) * 16, 16)
    height = max((height // 16) * 16, 16)
    return width, height


def _find_consumer(graph: dict, src_id: str, src_slot: int) -> str:
    """The single consumer of src_id's output slot src_slot."""
    consumers = []
    for nid, n in graph.items():
        for key, value in (n.get("inputs") or {}).items():
            if is_link(value) and str(value[0]) == src_id and value[1] == src_slot:
                consumers.append(nid)
    if len(consumers) != 1:
        raise ValueError(
            f"InfiniteMovieImageEngine: expected exactly 1 consumer of {src_id}:{src_slot}, "
            f"got {len(consumers)}")
    return consumers[0]


def _marker_load(graph: dict, k: int):
    """The LoadImage carrying the ref-k marker (None when ref k is not in the template)."""
    marker = REF_MARKER.format(k)
    for nid, n in graph.items():
        if n.get("class_type") == "LoadImage" and n.get("inputs", {}).get("image") == marker:
            return nid
    return None


def _is_ref_chain(graph: dict, load_id: str) -> bool:
    """True for the classic per-slot chain LoadImage -> ImageScaleToTotalPixels -> VAEEncode -> ReferenceLatent."""
    nxt = [nid for nid, n in graph.items() for v in (n.get("inputs") or {}).values()
           if is_link(v) and str(v[0]) == load_id]
    return len(nxt) == 1 and graph[nxt[0]].get("class_type") == "ImageScaleToTotalPixels"


def _find_ref_slot(graph: dict, k: int) -> tuple[str, str, str, str]:
    """Find the ref slot k chain: (load_id, scale_id, encode_id, ref_id).

    The LoadImage is identified by its marker file name (ref{k}.png); the
    rest of the chain is traced forwards. Unknown classes -> ValueError.
    """
    marker = REF_MARKER.format(k)
    load_id = None
    for nid, n in graph.items():
        if n.get("class_type") == "LoadImage" and n.get("inputs", {}).get("image") == marker:
            load_id = nid
            break
    if load_id is None:
        raise ValueError(f"InfiniteMovieImageEngine: no LoadImage with marker {marker!r}")
    scale_id = _find_consumer(graph, load_id, 0)
    encode_id = _find_consumer(graph, scale_id, 0)
    ref_id = _find_consumer(graph, encode_id, 0)
    if graph[scale_id]["class_type"] != "ImageScaleToTotalPixels":
        raise ValueError(
            f"InfiniteMovieImageEngine: unknown class {graph[scale_id]['class_type']!r} "
            f"in ref slot {k} (expected ImageScaleToTotalPixels)")
    if graph[encode_id]["class_type"] != "VAEEncode":
        raise ValueError(
            f"InfiniteMovieImageEngine: unknown class {graph[encode_id]['class_type']!r} "
            f"in ref slot {k} (expected VAEEncode)")
    if graph[ref_id]["class_type"] != "ReferenceLatent":
        raise ValueError(
            f"InfiniteMovieImageEngine: unknown class {graph[ref_id]['class_type']!r} "
            f"in ref slot {k} (expected ReferenceLatent)")
    return load_id, scale_id, encode_id, ref_id


def _replace_engine_in_links(job: dict, in_nid: str, slot: int, literal):
    """Replace every link [in_nid, slot] in the job with the literal value."""
    for n in job.values():
        for key, val in list((n.get("inputs") or {}).items()):
            if is_link(val) and str(val[0]) == in_nid and val[1] == slot:
                n["inputs"][key] = literal


def _drop_engine_in_ref(job: dict, in_nid: str, slot: int):
    """Drop an unused EngineIn ref slot: remove every input that reads [in_nid, slot].

    For a ReferenceMultiLatent the autogrow slot (images.imageN) simply
    disappears; for any other node (e.g. Qwen-Image-Edit) the optional input key
    is dropped. For a VAEEncode that feeds a ReferenceLatent, the ReferenceLatent
    is bypassed (its conditioning input replaces its output) and the VAEEncode is
    removed.
    """
    consumers = []
    for nid, n in job.items():
        for key, val in (n.get("inputs") or {}).items():
            if is_link(val) and str(val[0]) == in_nid and val[1] == slot:
                consumers.append((nid, key, n.get("class_type")))
    for nid, key, cls in consumers:
        if cls == "VAEEncode":
            ref_id = None
            for cid, c in job.items():
                if job.get(cid, {}).get("class_type") != "ReferenceLatent":
                    continue
                for cv in (c.get("inputs") or {}).values():
                    if is_link(cv) and str(cv[0]) == nid:
                        ref_id = cid
            if ref_id is not None:
                conditioning = job[ref_id]["inputs"].get("conditioning")
                for cid, c in list(job.items()):
                    for ck, cv in list((c.get("inputs") or {}).items()):
                        if is_link(cv) and str(cv[0]) == ref_id:
                            c["inputs"][ck] = conditioning
                job.pop(ref_id, None)
                job.pop(nid, None)
            else:
                del job[nid]["inputs"][key]
        else:
            del job[nid]["inputs"][key]


def _build_image_job_explicit(template: dict, in_nid: str, prompt: str, seed: int,
                              width: int, height: int, refs: list) -> dict:
    """The explicit In/Out engine job (218): replace the links to the EngineIn
    outputs with the job's values.

    Outputs 0..3 (prompt, seed, width, height) -> literals (width/height fitted
    to <= 1 MP, multiples of 16). Outputs 4..11 (ref1..ref8) -> the ref tensor
    for a filled slot, dropped for a free slot. The engine may contain any nodes
    (unknown classes included) - no unknown-class check here. The _engine_in
    marker is removed from the returned job.
    """
    import copy
    job = copy.deepcopy(template)
    job.pop("_engine_in", None)
    fw, fh = _fit_size(width, height)
    _replace_engine_in_links(job, in_nid, 0, prompt)
    _replace_engine_in_links(job, in_nid, 1, seed)
    _replace_engine_in_links(job, in_nid, 2, fw)
    _replace_engine_in_links(job, in_nid, 3, fh)
    for k in range(1, 9):
        slot = 3 + k
        if k - 1 < len(refs):
            _replace_engine_in_links(job, in_nid, slot, refs[k - 1])
        else:
            _drop_engine_in_ref(job, in_nid, slot)
    return job


def build_image_job(template: dict, prompt: str, seed: int,
                    width: int, height: int, refs: list) -> dict:
    """Turn the image engine template into a runnable API dict (Auftrag 172, 218).

    template: the template from image_template_auto() (marker structure).
    prompt: the actual prompt text.
    seed: the actual seed.
    width, height: the actual size (fitted to <= 1 MP, multiples of 16).
    refs: a list of 0-8 image tensors (filled ref slots).

    Returns the API dict. Free ref slots are dropped (feeders removed,
    ReferenceLatent bypassed). Unknown class types -> ValueError (implicit mode
    only - the explicit In/Out engine may contain any nodes, 218).
    """
    if len(refs) > 8:
        raise ValueError(f"InfiniteMovieImageEngine: too many refs ({len(refs)}, max 8)")

    # 218: the explicit In/Out engine (the _engine_in marker) - the engine may
    # contain any nodes, so no unknown-class check.
    in_nid = template.get("_engine_in")
    if in_nid is not None:
        return _build_image_job_explicit(template, in_nid, prompt, seed, width, height, refs)

    # Unknown class check on the template (implicit mode).
    for nid, n in template.items():
        cls = n.get("class_type")
        if cls not in _KNOWN_CLASSES:
            raise ValueError(f"InfiniteMovieImageEngine: unknown class {cls!r} at {nid!r}")

    import copy
    job = copy.deepcopy(template)

    # Set prompt, seed, size.
    for nid, n in job.items():
        if n.get("class_type") == "CLIPTextEncode" and n.get("inputs", {}).get("text") == PROMPT_MARKER:
            n["inputs"]["text"] = prompt
    for nid, n in job.items():
        if n.get("class_type") == "KSampler":
            n["inputs"]["seed"] = seed
    fw, fh = _fit_size(width, height)
    for nid, n in job.items():
        if n.get("class_type") == "EmptyFlux2LatentImage":
            n["inputs"]["width"] = fw
            n["inputs"]["height"] = fh

    # Process ref slots in ascending order (bypass of slot k rewrites slot k+1's
    # conditioning input, which must still exist).
    for k in range(1, 9):
        marker_id = _marker_load(job, k)
        if marker_id is None:
            continue   # this ref slot is not in the template
        if not _is_ref_chain(job, marker_id):
            # Generic (e.g. ReferenceMultiLatent): filled = the tensor literal, free = drop the inputs
            # that read the marker (an Autogrow slot "images.imageN" simply disappears).
            if k - 1 < len(refs):
                _replace_links_to(job, marker_id, refs[k - 1])
            else:
                for c in job.values():
                    for ck, cv in list((c.get("inputs") or {}).items()):
                        if is_link(cv) and str(cv[0]) == marker_id:
                            del c["inputs"][ck]
                job.pop(marker_id, None)
            continue
        load_id, scale_id, encode_id, ref_id = _find_ref_slot(job, k)
        if k - 1 < len(refs):
            # Filled: replace the LoadImage output with the tensor literal.
            _replace_links_to(job, load_id, refs[k - 1])
        else:
            # Free: drop the feeders and bypass the ReferenceLatent.
            ref_node = job[ref_id]
            conditioning = ref_node["inputs"]["conditioning"]
            for cid, c in list(job.items()):
                for ck, cv in list((c.get("inputs") or {}).items()):
                    if is_link(cv) and str(cv[0]) == ref_id:
                        c["inputs"][ck] = conditioning
            job.pop(ref_id, None)
            job.pop(encode_id, None)
            job.pop(scale_id, None)
            job.pop(load_id, None)

    return job
