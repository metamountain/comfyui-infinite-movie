"""Infinite Movie · Writer (173): the storyboard plan node + its LLM stage routes.

The Writer sits after Settings and before the Artist (the image engine): it turns the
story into the storyboard plan (contract v1, docs/154-plan-kompakt-fable.md) and hands
it on over sync. execute only CREATES or PASSES the plan (no LLM call) - the LLM stages
run in the browser via the two routes below, which call the story_writer.py functions
(154a) with the LLM cfg from the settings chain (Story Mode shape, llm_nodes.story_mode,
llm_nodes.py:398-410). Route pattern (llm_check, llm_nodes.py:434-458): local callers
only (settings_nodes._own_addresses), the stage runs in a worker thread (asyncio.to_thread).
The stage cfg forces free_vram off: the route runs inside the ComfyUI server process,
and llm_gen's unload_all_models (llm_nodes.py:175-181) must not touch the running
server's model cache from a route thread.
"""

from __future__ import annotations

import json

from comfy_api.latest import io

from . import story_writer
from .nodes import SYNC
from .settings_nodes import SETTINGS, chain_settings

STAGES = ("beats", "cast", "fields", "transition")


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


def run_stage(stage, plan, only=None, llm=None, ask=None) -> dict:
    """One LLM stage of the storyboard plan as a plain function (the route handler wraps
    it, the tests call it directly with a fake ask). stage = beats | cast | fields |
    transition (story_writer.write_beats / write_cast / write_fields / write_transition).
    only: a scene id or index (beats/fields/transition - the first scene of the pair),
    a cast id (cast); empty = the stage default (fields -> all scenes, transition ->
    scene 1). Every only/per-scene rewrite snapshots first (inside story_writer).
    Returns the NEW plan as a dict."""
    d = _parse_plan(plan)
    if d is None:
        raise ValueError("the plan is empty - create it in the Writer node first")
    cfg = _llm_cfg(llm, ask)
    stage = str(stage or "").strip()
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
    if stage == "transition":
        k = _scene_index(d, only)
        if k is None:
            k = 0
        return story_writer.write_transition(cfg, d, k, _transition_images(d, k), ask=ask)
    raise ValueError(f"unknown stage '{stage}' (beats, cast, fields, transition)")


def run_pick(plan, sid, i) -> dict:
    """Restore draft i of the scene sid (story_writer.pick_draft). Returns the NEW plan
    as a dict."""
    d = _parse_plan(plan)
    if d is None:
        raise ValueError("the plan is empty - create it in the Writer node first")
    if sid is None or str(sid).strip() == "":
        raise ValueError("no scene id (sid)")
    return story_writer.pick_draft(d, str(sid).strip(), i)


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
            display_name="Writer · Infinite Movie",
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
    def execute(cls, settings=None, title="", story="", scenes=4, style="", plan=""):
        d = _parse_plan(plan)
        if d is None:
            d = story_writer.new_plan(story, scenes, style)
        story_text = str(story or "").strip() or str(d.get("story") or "").strip()
        d["title"] = _project_title(title, story_text)
        sync = {"settings": chain_settings(settings), "plan": d}
        return io.NodeOutput(json.dumps(d, ensure_ascii=False), sync)


WRITER_NODE_LIST = [InfiniteMovieWriter]


def _register_routes():
    """POST /infinite_movie/writer/stage {stage, plan, only, llm} -> {plan} | {error}: one LLM
    stage of the plan (run_stage). POST /infinite_movie/writer/pick {plan, sid, i} -> {plan} |
    {error}: restore a draft (run_pick). Only local callers (llm_check pattern, llm_nodes.py:449-452);
    the stage runs in a worker thread (asyncio.to_thread)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from .settings_nodes import _own_addresses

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
                    run_stage, data.get("stage"), data.get("plan"), data.get("only"), data.get("llm"))
            except (ValueError, RuntimeError) as e:
                return web.json_response({"error": str(e)})
            return web.json_response({"plan": json.dumps(plan, ensure_ascii=False)})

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
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieWriter] writer route not registered: {e}")


_register_routes()
