"""Infinite Movie · Writer (173): the storyboard plan node + its LLM stage routes.

The Writer sits after Settings and before the Artist (the image engine): it turns the
story into the storyboard plan (contract v1, docs/154-plan-kompakt-fable.md) and hands
it on over sync. execute only CREATES or PASSES the plan (no LLM call) - the LLM stages
run in the browser via the two routes below, which call the story_writer.py functions
(154a) with the LLM cfg from the settings chain (LLM node shape, llm_nodes.llm_cfg).
Route pattern (llm_check, llm_nodes.py): local callers
only (settings_nodes._own_addresses), the stage runs in a worker thread (asyncio.to_thread).
The stage cfg forces free_vram off: the route runs inside the ComfyUI server process,
and llm_gen's unload_all_models (llm_nodes.py:175-181) must not touch the running
server's model cache from a route thread.
"""

from __future__ import annotations

import json
import os

from comfy_api.latest import io

from . import clip_prompts, storyboard_plan, story_batch, story_writer
from ..nodes import SYNC
from ..settings_nodes import SETTINGS, chain_settings

# 213: the revision-aware response merge helpers (storyboard_plan), exposed for the plan UI
# (the browser mirrors them one-to-one in web/im_storyboard_state.js; the route surface is
# unchanged in P1 - no UI integration yet).
merge_response = storyboard_plan.merge_response
merge_scene_response = storyboard_plan.merge_scene_response

STAGES = ("shots", "beats", "cast", "fields", "image_prompts", "action_prompts", "transition")

# 215e: the bar labels of the writer LLM stages (Teil C: english, readable). The plan stages
# (run_stage) and the story batch stages (run_batch_stage) share the same vocabulary.
_STAGE_LABELS = {
    "shots": "Shots",
    "beats": "Scenes",
    "cast": "Cast",
    "fields": "Scenes",
    "image_prompts": "Image prompts",
    "action_prompts": "Director prompts",
    "transition": "Director prompts",
}
_BATCH_LABELS = {
    "raw": "Refine story",
    "cast": "Cast",
    "refine": "Refine story",
}


def _writer_progress(stage, done, total, label):
    """Broadcast one finished LLM call of a writer stage to the browser (event
    infinite_movie.writer_progress, pattern infinite_movie.prompt_progress in
    director_prompts.py). The stage routes run OUTSIDE the prompt queue, so media.send_ui
    (the queued client only) would not reach the tab - a plain send_sync broadcast does.
    The payload carries no node id (the POST body has none): the browser finds the running
    Writer (web/im_prompt_progress.js). No server (tests) -> no-op."""
    try:
        from server import PromptServer

        PromptServer.instance.send_sync(
            "infinite_movie.writer_progress",
            {"node": None, "stage": stage, "done": done, "total": total, "label": label})
    except Exception:  # noqa: BLE001
        pass


def _stage_llm_calls(stage, d, only, variant_id):
    """The number of LLM calls the stage makes (the progress bar's total): beats / cast /
    transition = 1; fields / image_prompts / action_prompts = 1 when targeted (only or
    variant_id), else one per scene (max 1). An action_prompts similarity retry or a
    locked-only scene can make the real count deviate - the bar caps at 100 %."""
    if stage in ("shots", "beats", "cast", "transition"):
        return 1
    if stage in ("fields", "image_prompts", "action_prompts"):
        if only is not None and str(only).strip() != "":
            return 1
        if variant_id is not None and str(variant_id).strip() != "":
            return 1
        try:
            return max(1, len(story_writer._scenes(d)))
        except (ValueError, AttributeError):
            return 1
    return 1


def _counting_ask(base_ask, stage, total, label):
    """The counting layer around the stage ask (215e): after every finished LLM call it
    broadcasts the progress (done/total). A plain wrapper - the signature and the dispatch
    calls stay unchanged."""
    state = {"done": 0}

    def ask(cfg, text, images, system, max_tokens):
        out = base_ask(cfg, text, images, system, max_tokens)
        state["done"] += 1
        _writer_progress(stage, state["done"], total, label)
        return out

    return ask


def _parse_plan(plan):
    """The plan widget value as a dict: a dict or a JSON string; empty/None -> None;
    unusable -> ValueError with the first 400 characters."""
    if plan is None:
        return None
    if isinstance(plan, dict):
        return plan
    s = str(plan).strip()
    if not s:
        return None
    try:
        d = json.loads(s)
    except json.JSONDecodeError:
        raise ValueError("the plan is not valid JSON: " + s[:400]) from None
    if not isinstance(d, dict):
        raise ValueError("the plan is not a JSON object: " + s[:400])
    return d


def _project_title(title, story) -> str:
    """The project name (folder + file names <title>_01.png): the title widget, else the
    first three words of the story."""
    t = str(title or "").strip()
    if t:
        return t
    return " ".join(str(story or "").split()[:3])


def _scene_index(plan: dict, only):
    """The 0-based scene index of an only value: a scene id ('s2') or a number (0-based).
    None/empty -> None (the stage default)."""
    if only is None or str(only).strip() == "":
        return None
    s = str(only).strip()
    scenes = story_writer._scenes(plan)
    for k, sc in enumerate(scenes):
        if isinstance(sc, dict) and str(sc.get("id") or "") == s:
            return k
    try:
        k = int(s)
    except ValueError:
        ids = ", ".join(str(sc.get("id") or "") for sc in scenes if isinstance(sc, dict))
        raise ValueError(f"unknown scene '{s}' (the plan has: {ids})") from None
    if not (0 <= k < len(scenes)):
        raise ValueError(f"scene {k} does not exist (the plan has {len(scenes)} scenes)")
    return k


def _action_images(plan: dict, k: int) -> list:
    """The picked rendered image of scene k (the picked variant file,
    story_writer.picked_image_file) as the visual context of the action prompt stage:
    [absolute path] when the file exists, [] otherwise (the stage falls back to the textual
    context). The file name is client data: basename only, resolved against the storyboard
    work folder (stable project key when present, title for standalone legacy plans)."""
    file = str(story_writer.picked_image_file(plan, k) or "").strip()
    if not file:
        return []
    if os.path.isabs(file):
        path = file
    else:
        from .artist_nodes import work_dir, work_dir_for_key   # lazy: circular import
        key = str(plan.get("project_key") or "").strip()
        folder = work_dir_for_key(key) if key else work_dir(str(plan.get("title") or "").strip())
        path = os.path.join(folder, os.path.basename(file))
    return [path] if os.path.isfile(path) else []


def _transition_images(plan: dict, k: int) -> list:
    """The rendered scene images of the pair (k, k+1) from the plan (file paths, as
    write_transition takes them); the last scene needs none; a missing image ->
    ValueError (the scenes must be rendered first)."""
    scenes = story_writer._scenes(plan)
    if k >= len(scenes) - 1:
        return []
    a = str(scenes[k].get("image") or "").strip()
    b = str(scenes[k + 1].get("image") or "").strip()
    if not a or not b:
        raise ValueError("render the scenes first (the plan has no scene images)")
    return [a, b]


def _llm_cfg(llm, ask=None) -> dict:
    """The LLM cfg of a stage call (the settings llm dict, Story Mode shape). free_vram is
    forced off: the route runs inside the ComfyUI server process, and unloading the
    server's own models from a route thread would hang it (llm_gen, llm_nodes.py:175-181).
    Without a fake ask the endpoint must be set."""
    cfg = dict(llm) if isinstance(llm, dict) else {}
    if ask is None and not str(cfg.get("endpoint") or "").strip():
        raise ValueError("no LLM configured (the settings llm endpoint is empty)")
    cfg["free_vram"] = False
    return cfg


def run_stage(stage, plan, only=None, llm=None, ask=None, seed=None, counts=None,
              variant_id=None, prompt=None) -> dict:
    """One LLM stage of the storyboard plan as a plain function (the route handler wraps
    it, the tests call it directly with a fake ask). stage = beats | cast | fields |
    image_prompts | action_prompts | transition (story_writer.write_beats / write_cast /
    write_fields / write_image_prompts / write_action_prompts / write_transition).
    only: a scene id or index (beats/fields - that scene; transition - the first scene of
    the pair; image_prompts/action_prompts - that scene), a cast id (cast); empty = the
    stage default (fields/image_prompts/action_prompts -> all scenes, transition -> scene 1).
    Every only/per-scene rewrite snapshots first (inside story_writer).
    seed: {story, scenes, style, title} from the Writer widgets - an empty plan is created from it
    first (task 184: Write all on a fresh Writer, no Run needed).
    counts: the settings dict (or a subset) with the variant counts (192):
    image_prompt_count / director_prompt_count, clamped 1-4 inside story_writer.
    variant_id (213, image_prompts / action_prompts only): the targeted single-slot
    regeneration (<scene-id>-<p|a><n>) - the scene is taken from the id, `only` is ignored.
    Returns the NEW plan as a dict."""
    d = _parse_plan(plan)
    if d is None and isinstance(seed, dict) and str(seed.get("story") or "").strip():
        story = str(seed.get("story") or "").strip()
        try:
            n = int(seed.get("scenes") or 4)
        except (TypeError, ValueError):
            n = 4
        d = story_writer.new_plan(story, n, str(seed.get("style") or ""))
        d["title"] = _project_title(str(seed.get("title") or ""), story)
    if d is None:
        raise ValueError("the plan is empty - write a story in the Writer first")
    cfg = _llm_cfg(llm, ask)
    stage = str(stage or "").strip()
    notes = ""
    if stage in ("beats", "fields"):
        notes = str(cfg.get("scene_instructions") or "").strip()
    elif stage in ("image_prompts", "action_prompts", "transition"):
        notes = str(cfg.get("prompt_instructions") or "").strip()
    base_ask = ask or story_writer._default_ask
    if notes:
        notes_inner = base_ask

        def notes_ask(cfg, text, images, system, max_tokens):
            guidance = "\n\nAdditional creative guidance. Keep the required output format:\n" + notes
            return notes_inner(cfg, text, images, system + guidance, max_tokens)

        base_ask = notes_ask
    # 215e: the counting layer broadcasts one infinite_movie.writer_progress per finished
    # LLM call (total = the stage's call count). The dispatch calls below are unchanged.
    ask = _counting_ask(base_ask, stage, _stage_llm_calls(stage, d, only, variant_id),
                        _STAGE_LABELS.get(stage, stage))

    if stage == "shots":
        # One LLM call: system = the prompt file (prompts/<prompt>.txt, read now), user = the story.
        system = clip_prompts.read(prompt)
        if not system:
            raise ValueError("pick a prompt file in the Writer toolbar first")
        story = str(d.get("story") or "").strip()
        if not story:
            raise ValueError("the story is empty - write the idea in the Writer first")
        # {shots} in the file = the Writer's scene count (the counter in the toolbar = the plan's scenes)
        want = len([x for x in d.get("scenes") or [] if isinstance(x, dict)]) or int(d.get("n") or 4)
        system = clip_prompts.fill(system, want)
        shots, style = clip_prompts.parse(ask(cfg, story, None, system, 400 + 350 * want))
        shots = shots[:want]
        return clip_prompts.apply(d, shots, style)
    if stage == "beats":
        return story_writer.write_beats(cfg, d, only=_scene_index(d, only), ask=ask)
    if stage == "cast":
        cid = None if only is None or str(only).strip() == "" else str(only).strip()
        return story_writer.write_cast(cfg, d, only=cid, ask=ask)
    if stage == "fields":
        k = _scene_index(d, only)
        if k is None:
            return story_writer.write_all_fields(cfg, d, ask=ask)
        return story_writer.write_fields(cfg, d, k, ask=ask)
    if stage == "image_prompts":
        vid = str(variant_id or "").strip()
        if vid:
            _kind, _num, sid = storyboard_plan.variant_slot(vid)
            k = _scene_index(d, sid)
            return story_writer.write_image_prompts(cfg, d, k, counts, ask=ask, variant_id=vid)
        k = _scene_index(d, only)
        if k is None:
            out = d
            for kk in range(len(story_writer._scenes(d))):
                out = story_writer.write_image_prompts(cfg, out, kk, counts, ask=ask)
            return out
        return story_writer.write_image_prompts(cfg, d, k, counts, ask=ask)
    if stage == "action_prompts":
        vid = str(variant_id or "").strip()
        if vid:
            _kind, _num, sid = storyboard_plan.variant_slot(vid)
            k = _scene_index(d, sid)
            return story_writer.write_action_prompts(cfg, d, k, counts, _action_images(d, k),
                                                     ask=ask, variant_id=vid)
        k = _scene_index(d, only)
        if k is None:
            out = d
            for kk in range(len(story_writer._scenes(d))):
                out = story_writer.write_action_prompts(cfg, out, kk, counts,
                                                        _action_images(out, kk), ask=ask)
            return out
        return story_writer.write_action_prompts(cfg, d, k, counts, _action_images(d, k), ask=ask)
    if stage == "transition":
        k = _scene_index(d, only)
        if k is None:
            k = 0
        return story_writer.write_transition(cfg, d, k, _transition_images(d, k), ask=ask)
    raise ValueError(f"unknown stage '{stage}' (beats, cast, fields, image_prompts, action_prompts, transition)")


def run_pick(plan, sid, i) -> dict:
    """Restore draft i of the scene sid (story_writer.pick_draft). Returns the NEW plan
    as a dict."""
    d = _parse_plan(plan)
    if d is None:
        raise ValueError("the plan is empty - create it in the Writer node first")
    if sid is None or str(sid).strip() == "":
        raise ValueError("no scene id (sid)")
    return story_writer.pick_draft(d, str(sid).strip(), i)


def _batch_llm_calls(stage, b, branch):
    """The number of LLM calls the batch stage makes (the progress bar's total, 215e):
    raw / cast = 1; refine = 2 when the branch is a raw story id (both refinements),
    1 when it is a refinement id. A near-copy retry can make the real count higher -
    the bar caps at 100 %."""
    if stage in ("raw", "cast"):
        return 1
    if stage == "refine":
        branch = str(branch or "").strip()
        for raw in b["raw_stories"]:
            if raw["id"] == branch:
                return 2
        return 1
    return 1


def run_batch_stage(stage, batch, branch=None, llm=None, ask=None) -> dict:
    """One LLM stage of the story batch (189) as a plain function (the route handler
    wraps it, the tests call it directly with a fake ask). stage = raw | cast | refine
    (story_batch.write_raw / write_cast / write_refine). branch: raw -> a raw story
    id (required); cast -> a raw story id (required); refine -> a raw
    story id (both refinements) or a refinement id (one). The LLM cfg comes from the
    settings chain (free_vram forced off, _llm_cfg). Returns the NEW batch as a dict."""
    b = story_batch.parse_batch(batch)
    cfg = _llm_cfg(llm, ask)
    stage = str(stage or "").strip()
    # 215e: the counting layer broadcasts one infinite_movie.writer_progress per finished
    # LLM call (total = the stage's call count). The dispatch calls below are unchanged.
    ask = _counting_ask(ask or story_batch._default_ask, stage, _batch_llm_calls(stage, b, branch),
                        _BATCH_LABELS.get(stage, stage))
    if stage == "raw":
        rid = None if branch is None or str(branch).strip() == "" else str(branch).strip()
        return story_batch.write_raw(cfg, b, rid, ask)
    if stage == "cast":
        if branch is None or str(branch).strip() == "":
            raise ValueError("the cast stage needs a raw story id (branch)")
        return story_batch.write_cast(cfg, b, str(branch).strip(), ask)
    if stage == "refine":
        if branch is None or str(branch).strip() == "":
            raise ValueError("the refine stage needs a raw story or refinement id (branch)")
        branch = str(branch).strip()
        for raw in b["raw_stories"]:  # a raw story id -> both its refinements
            if raw["id"] == branch:
                return story_batch.write_refine(cfg, b, branch, None, ask)
        for raw in b["raw_stories"]:  # a refinement id -> that one refinement
            for ref in raw["refinements"]:
                if ref["id"] == branch:
                    return story_batch.write_refine(cfg, b, raw["id"], ref["id"], ask)
        fids = ", ".join(ref["id"] for raw in b["raw_stories"] for ref in raw["refinements"])
        raise ValueError(f"unknown refinement id '{branch}' (available: {fids})")
    raise ValueError(f"unknown batch stage '{stage}' (raw, cast, refine)")


class InfiniteMovieWriter(io.ComfyNode):
    """The Writer: story -> storyboard plan (contract v1) -> sync for the Artist. execute
    creates the plan (empty plan widget -> story_writer.new_plan) or passes the
    UI-maintained one through, and writes the title widget into plan.title - no LLM call.
    The LLM stages (beats, cast, fields, transition) and draft picking run in the browser
    via the /infinite_movie/writer/stage and /pick routes."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieWriter",
            display_name="Infinite Storyboard · Writer",
            search_aliases=["infinite movie", "infinite_movie", "writer", "storyboard", "plan",
                            "story", "beats", "cast"],
            category="Infinite Movie/0 Setup",
            description="Turns the story into the storyboard plan (contract v1: scenes with fixed ids, "
                        "cast, image fields, transitions) and hands it to the Artist over sync. execute "
                        "only creates or passes the plan (no LLM); the LLM stages (beats, cast, fields, "
                        "transition) run from the plan UI via the writer routes with the LLM from settings.",
            inputs=[
                # Sockets first (optional - the frontend sorts required ones above optional ones),
                # then widgets (pattern Director, nodes.py:250-280).
                SETTINGS.Input("settings", optional=True, display_name="settings",
                               tooltip="Settings chain (LLM, output folder, …). Without it the built-in "
                                       "defaults apply; the LLM of the plan stages comes from here."),
                io.String.Input("title", default="", display_name="title",
                                tooltip="Project name: the output folder and the file names <title>_01.png. "
                                        "Empty = the first three words of the story. Stored as plan.title."),
                io.String.Input("story", default="", multiline=True, display_name="story",
                                tooltip="The story (the red thread) the storyboard is written from."),
                io.Int.Input("scenes", default=4, min=1, max=12, display_name="scenes",
                             tooltip="Number of scenes (1-12), used when the plan is empty."),
                io.String.Input("style", default="", display_name="style",
                                tooltip="Visual style of the film (used when the plan is empty)."),
                io.String.Input("plan", default="", advanced=True, display_name="plan",
                                tooltip="Hidden: the storyboard plan as JSON, maintained by the plan UI. "
                                        "Empty = a new plan is created from the story."),
                io.String.Input("batch", default="", advanced=True, display_name="batch",
                                tooltip="Hidden: the story batch as JSON (189), maintained by the story UI. "
                                        "Persisted in the workflow; execute ignores it."),
                io.String.Input("prompt", default="", advanced=True, display_name="prompt",
                                tooltip="Hidden: the prompt file (prompts/*.txt) picked in the toolbar. "
                                        "Set = Write scenes runs the stage shots instead of beats/cast/fields."),
            ],
            outputs=[
                # Most important output on top (task 173), then sync for the Artist.
                io.String.Output("plan", display_name="plan",
                                 tooltip="The storyboard plan as JSON (contract v1)."),
                SYNC.Output("sync", display_name="sync",
                            tooltip="The plan and the settings, for the Artist (Writer -> Artist)."),
            ],
        )

    @classmethod
    def execute(cls, settings=None, title="", story="", scenes=4, style="", plan="", batch="", prompt=""):
        # batch (190): the story batch JSON is persisted by the browser UI in this serialized
        # widget; execute deliberately ignores it (the scene-plan behavior is unchanged).
        d = _parse_plan(plan)
        if d is None:
            d = story_writer.new_plan(story, scenes, style)
        story_text = str(story or "").strip() or str(d.get("story") or "").strip()
        d["title"] = _project_title(title, story_text)
        sync = {"settings": chain_settings(settings), "plan": d}
        return io.NodeOutput(json.dumps(d, ensure_ascii=False), sync)


WRITER_NODE_LIST = [InfiniteMovieWriter]


def _register_routes():
    """POST /infinite_movie/writer/stage {stage, plan, only, llm, seed, counts, variant_id}
    -> {plan} | {error}: one LLM stage of the plan (run_stage; variant_id = the targeted
    single-slot regeneration of image_prompts / action_prompts, 213). POST
    /infinite_movie/writer/pick {plan, sid, i} -> {plan} | {error}: restore a draft
    (run_pick). POST /infinite_movie/writer/batch {batch, stage, branch, llm} -> {batch} |
    {error} (400): one LLM stage of the story batch (run_batch_stage, 189).
    Only local callers (llm_check pattern, llm_nodes.py:449-452); the stage runs in a worker
    thread (asyncio.to_thread)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from ..settings_nodes import _own_addresses

        @PromptServer.instance.routes.post("/infinite_movie/writer/stage")
        async def _stage(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"error": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            try:
                plan = await asyncio.to_thread(
                    run_stage, data.get("stage"), data.get("plan"), data.get("only"), data.get("llm"), None,
                    data.get("seed"), data.get("counts"), variant_id=data.get("variant_id"),
                    prompt=data.get("prompt"))
            except (ValueError, RuntimeError) as e:
                return web.json_response({"error": str(e)})
            return web.json_response({"plan": json.dumps(plan, ensure_ascii=False)})

        @PromptServer.instance.routes.get("/infinite_movie/writer/prompts")
        async def _prompts(request):
            # The prompt files (prompts/*.txt) - read live, a new file shows up without a restart.
            return web.json_response({"files": clip_prompts.list_files()})

        @PromptServer.instance.routes.post("/infinite_movie/writer/pick")
        async def _pick(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"error": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            try:
                plan = await asyncio.to_thread(run_pick, data.get("plan"), data.get("sid"), data.get("i"))
            except (ValueError, RuntimeError) as e:
                return web.json_response({"error": str(e)})
            return web.json_response({"plan": json.dumps(plan, ensure_ascii=False)})

        @PromptServer.instance.routes.post("/infinite_movie/writer/batch")
        async def _batch(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"error": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            try:
                out = await asyncio.to_thread(
                    run_batch_stage, data.get("stage"), data.get("batch"), data.get("branch"),
                    data.get("llm"), None)
            except (ValueError, RuntimeError) as e:
                return web.json_response({"error": str(e)}, status=400)
            return web.json_response({"batch": json.dumps(out, ensure_ascii=False)})
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieWriter] writer route not registered: {e}")


_register_routes()
