"""Image Engine In/Out - pack nodes for the image engine (Auftrag 172).

Image Engine In (standalone): pack node WITHOUT inputs. Outputs: prompt
(STRING), seed (INT), width (INT), height (INT), ref_1..ref_8 (IMAGE).

Image Engine Out (standalone): pack node. Input: image (IMAGE).

The chain between In and Out is NOT executed directly. image_template()
extracts it from the dynprompt (or a plain API dict) and converts it to a
template with the marker structure of tools/tests/fixtures/flux_klein_api.json:

- In prompt (slot 0) -> marker text on the connected CLIPTextEncode (ENGINE_PROMPT).
- In seed (slot 1) -> literal on the connected node (42).
- In width/height (slots 2/3) -> literals on the connected nodes (1024).
- In ref_k (slots 4..11) -> LoadImage nodes with the marker file names (ref{k}.png).
- Out -> a SaveImage (_save) fed by whatever fed its image input.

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

from comfy_api.latest import io
from comfy_execution.graph_utils import is_link


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

class InfiniteMovieImageEngineIn(io.ComfyNode):
    """Image Engine In (standalone): pack node without inputs.

    Provides the image engine parameters (prompt, seed, width, height,
    ref_1..ref_8). In a normal run execute() returns placeholders
    (""/0/None) - the chain is NOT executed directly.
    """

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieImageEngineIn",
            display_name="Image Engine In",
            search_aliases=["infinite movie", "image engine", "pack", "start"],
            category="Infinite Movie/0 Setup",
            description="Build your image model between Image Engine In and Image Engine Out "
                        "(e.g. FLUX.2 Klein with up to 8 reference images).",
            inputs=[],
            outputs=[
                io.String.Output(display_name="prompt",
                                 tooltip="Prompt (STRING)."),
                io.Int.Output(display_name="seed",
                              tooltip="Seed (INT)."),
                io.Int.Output(display_name="width",
                              tooltip="Width (INT) - fitted to <= 1 MP, multiple of 16."),
                io.Int.Output(display_name="height",
                              tooltip="Height (INT) - fitted to <= 1 MP, multiple of 16."),
                io.Image.Output(display_name="ref_1",
                                tooltip="Reference image 1 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_2",
                                tooltip="Reference image 2 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_3",
                                tooltip="Reference image 3 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_4",
                                tooltip="Reference image 4 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_5",
                                tooltip="Reference image 5 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_6",
                                tooltip="Reference image 6 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_7",
                                tooltip="Reference image 7 (IMAGE, optional)."),
                io.Image.Output(display_name="ref_8",
                                tooltip="Reference image 8 (IMAGE, optional)."),
            ],
        )

    @classmethod
    def execute(cls) -> io.NodeOutput:
        # Placeholders: the chain is NOT executed directly.
        return io.NodeOutput(
            "",    # prompt
            0,     # seed
            0,     # width
            0,     # height
            None,  # ref_1
            None,  # ref_2
            None,  # ref_3
            None,  # ref_4
            None,  # ref_5
            None,  # ref_6
            None,  # ref_7
            None,  # ref_8
        )


class InfiniteMovieImageEngineOut(io.ComfyNode):
    """Image Engine Out (standalone): pack node.

    Takes image (IMAGE). execute() returns a placeholder - the chain is
    NOT executed directly.
    """

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieImageEngineOut",
            display_name="Image Engine Out",
            search_aliases=["infinite movie", "image engine", "pack", "result"],
            category="Infinite Movie/0 Setup",
            description="Build your image model between Image Engine In and Image Engine Out "
                        "(e.g. FLUX.2 Klein with up to 8 reference images).",
            inputs=[
                io.Image.Input("image", optional=True,
                               tooltip="Result image (IMAGE), e.g. from the VAE decode."),
            ],
            outputs=[],
        )

    @classmethod
    def execute(cls, image=None) -> io.NodeOutput:
        # Placeholder: the chain is NOT executed directly.
        return io.NodeOutput()


IMAGE_ENGINE_NODE_LIST = [InfiniteMovieImageEngineIn, InfiniteMovieImageEngineOut]


# ---------------------------------------------------------------------------
# Template extraction
# ---------------------------------------------------------------------------

# Marker values (match tools/tests/fixtures/flux_klein_api.json).
PROMPT_MARKER = "ENGINE_PROMPT"
REF_MARKER = "ref{}.png"
DEFAULT_SEED = 42
DEFAULT_SIZE = 1024

# In output slots: 0 prompt, 1 seed, 2 width, 3 height, 4..11 ref_1..ref_8.
_REF_SLOTS = {k: 3 + k for k in range(1, 9)}


def _to_dict(dynprompt_or_api) -> dict:
    """Convert a DynamicPrompt object to a plain dict (no-op for dicts)."""
    if hasattr(dynprompt_or_api, "original_prompt"):
        dp: dict = {}
        dp.update(dynprompt_or_api.original_prompt)
        dp.update(dynprompt_or_api.ephemeral_prompt)
        dp.update(dynprompt_or_api.node_overrides)
        return dp
    return dynprompt_or_api


def _find_out_for_in(dp: dict, in_id: str) -> str | None:
    """The InfiniteMovieImageEngineOut reachable forwards from the In."""
    visited = set()
    stack = [in_id]
    while stack:
        nid = stack.pop()
        if nid in visited:
            continue
        visited.add(nid)
        node = dp.get(nid)
        if node is None:
            continue
        if node.get("class_type") == "InfiniteMovieImageEngineOut":
            return nid
        for cid, c in dp.items():
            for value in (c.get("inputs") or {}).values():
                if is_link(value) and str(value[0]) == nid and cid not in visited:
                    stack.append(cid)
    return None


def _extract_chain(dp: dict, out_id: str) -> dict:
    """All nodes reachable backwards from the Out (inclusive), stopping at
    the Image Engine In (which has no inputs)."""
    chain: dict = {}
    visited: set = set()
    stack = [out_id]
    while stack:
        nid = stack.pop()
        if nid in visited:
            continue
        visited.add(nid)
        node = dp.get(nid)
        if node is None:
            continue
        chain[nid] = node
        for key, value in (node.get("inputs") or {}).items():
            if is_link(value):
                src = str(value[0])
                if src not in visited:
                    stack.append(src)
    return chain


def image_template(dynprompt_or_api, in_id) -> dict:
    """Extract the image engine chain (In -> ... -> Out) and convert it to a
    template with the marker structure of flux_klein_api.json (Auftrag 172).

    dynprompt_or_api: a DynamicPrompt object or a plain API-format dict.
    in_id: the node id of the InfiniteMovieImageEngineIn.

    Returns the template dict (API format). The Engine In/Out nodes are
    replaced by markers/literals/LoadImage nodes and a SaveImage (_save).
    """
    dp = _to_dict(dynprompt_or_api)
    in_id = str(in_id)
    in_node = dp.get(in_id)
    if in_node is None or in_node.get("class_type") != "InfiniteMovieImageEngineIn":
        raise ValueError(f"InfiniteMovieImageEngine: no Image Engine In at {in_id!r}")
    out_id = _find_out_for_in(dp, in_id)
    if out_id is None:
        raise ValueError("InfiniteMovieImageEngine: no Image Engine Out reachable from the In")
    chain = _extract_chain(dp, out_id)
    if in_id not in chain:
        raise ValueError("InfiniteMovieImageEngine: the In is not in the Out's chain")

    template = {nid: {"class_type": n["class_type"],
                      "inputs": dict(n.get("inputs") or {})}
                for nid, n in chain.items()}

    # --- Engine In: replace each output with a marker / literal / LoadImage ---
    replacements = {
        0: ("text", PROMPT_MARKER),
        1: ("literal", DEFAULT_SEED),
        2: ("literal", DEFAULT_SIZE),
        3: ("literal", DEFAULT_SIZE),
    }
    for k in range(1, 9):
        replacements[_REF_SLOTS[k]] = ("image", REF_MARKER.format(k))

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
    out_node = template[out_id]
    image_src = None
    value = (out_node.get("inputs") or {}).get("image")
    if is_link(value):
        image_src = (str(value[0]), value[1])
    for nid, n in list(template.items()):
        if nid == out_id:
            continue
        for key, value in list((n.get("inputs") or {}).items()):
            if is_link(value) and str(value[0]) == out_id:
                del n["inputs"][key]
    template.pop(out_id, None)
    if image_src is not None:
        template["_save"] = {"class_type": "SaveImage",
                             "inputs": {"images": [image_src[0], image_src[1]],
                                        "filename_prefix": "infinite_movie"}}

    return template


# ---------------------------------------------------------------------------
# Job building
# ---------------------------------------------------------------------------

# Known classes in the image engine template (flux_klein_api.json + SaveImage).
_KNOWN_CLASSES = {
    "UNETLoader", "CLIPLoader", "VAELoader", "CLIPTextEncode", "LoadImage",
    "ImageScaleToTotalPixels", "VAEEncode", "ReferenceLatent", "CFGGuider",
    "Flux2Scheduler", "KSamplerSelect", "RandomNoise", "EmptyFlux2LatentImage",
    "SamplerCustomAdvanced", "VAEDecode", "SaveImage",
}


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


def _replace_links_to(graph: dict, source_id: str, new_value):
    """Replace every link [source_id, idx] in the graph with new_value,
    and remove the source node itself."""
    for nid, n in list(graph.items()):
        for key, value in list(n.get("inputs", {}).items()):
            if is_link(value) and value[0] == source_id:
                n["inputs"][key] = new_value
    graph.pop(source_id, None)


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


def build_image_job(template: dict, prompt: str, seed: int,
                    width: int, height: int, refs: list) -> dict:
    """Turn the image engine template into a runnable API dict (Auftrag 172).

    template: the template from image_template() (marker structure).
    prompt: the actual prompt text.
    seed: the actual seed.
    width, height: the actual size (fitted to <= 1 MP, multiples of 16).
    refs: a list of 0-8 image tensors (filled ref slots).

    Returns the API dict. Free ref slots are dropped (feeders removed,
    ReferenceLatent bypassed). Unknown class types -> ValueError.
    """
    if len(refs) > 8:
        raise ValueError(f"InfiniteMovieImageEngine: too many refs ({len(refs)}, max 8)")

    # Unknown class check on the template.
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
        if n.get("class_type") == "RandomNoise":
            n["inputs"]["noise_seed"] = seed
    fw, fh = _fit_size(width, height)
    for nid, n in job.items():
        cls = n.get("class_type")
        if cls in ("Flux2Scheduler", "EmptyFlux2LatentImage"):
            n["inputs"]["width"] = fw
            n["inputs"]["height"] = fh

    # Process ref slots in ascending order (bypass of slot k rewrites slot k+1's
    # conditioning input, which must still exist).
    for k in range(1, 9):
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
