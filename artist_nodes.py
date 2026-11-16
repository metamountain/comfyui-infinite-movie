"""Infinite Movie · Artist (174b/174c): renders the pending images of the storyboard plan
with the image engine (FLUX.2 Klein, 0-8 reference images) into
<output>/Infinite Movie/Storyboards/<title>/work/ as <id>_<seed>.png. The export route
(POST /infinite_movie/artist/export) writes the picked scene PNGs + transition TXTs, the
cast, all variants and plan.json (work/) to <folder>/Storyboards/<title>/.

The Artist sits after the Writer (the plan travels over sync, the plan input wins).
It renders every cast item and scene whose picked variant has an empty file
(contract v1: "Leeres file = Render-Auftrag") and returns the scene images, the
updated plan and the project folder. The expanded graph (enable_expand) adds one
engine job per pending image: the template comes from the connected image engine
group (image_engine.image_template), the refs are links to the save nodes of jobs
of this run, ArtistLoad nodes for rendered variants, or the connected scene_N/cast_N
inputs. A closer/wider edit takes ref_1 = Prep(Load(own scene)). The internal nodes
(Load/Prep/Save) are in the extension list only so /object_info knows them.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from comfy_api.latest import io
from comfy_execution.graph_utils import is_link

from . import story_writer
from .image_engine import DEFAULT_SEED, build_image_job, image_template
from .nodes import SYNC
from .settings_nodes import SETTINGS, get_setting, resolve_size
from .writer_nodes import _parse_plan

ARTIST_DIR = "Infinite Movie/Storyboards"
MAX_VARIANTS = 4


# Paths + size

def _output_root() -> str:
    import folder_paths
    return folder_paths.get_output_directory()


def _clean_title(title) -> str:
    """lower, [a-z0-9_-] (spaces and other characters -> _, stripped); empty -> project."""
    s = re.sub(r"[^a-z0-9_-]+", "_", str(title or "").strip().lower())
    return s.strip("_") or "project"


def project_dir(title: str) -> str:
    """<output>/<ARTIST_DIR>/<clean title> (the storyboard project folder)."""
    return os.path.join(_output_root(), ARTIST_DIR, _clean_title(title))


def work_dir(title: str) -> str:
    """project_dir/work - one PNG per variant (<id>_<seed>.png)."""
    return os.path.join(project_dir(title), "work")


def image_size(settings) -> tuple[int, int]:
    """(width, height) from the settings aspect/long_side (resolve_size, 32 grid), scaled
    proportionally to <= 1 MP and rounded to 32 again (like resolve_size): the ratio stays
    within ~1 % of the film size (175 anm. 1: 912x1136 vs 1088x1344)."""
    w, h = resolve_size(get_setting(settings, "aspect"), get_setting(settings, "long_side"))
    area = int(w) * int(h)
    max_area = 1024 * 1024
    if area > max_area:
        scale = (max_area / area) ** 0.5
        w, h = int(w * scale), int(h * scale)
    r32 = lambda v: max(32, int(round(v / 32)) * 32)
    return r32(w), r32(h)


# Export (174c)

def export_plan(plan, folder) -> str:
    """Export the storyboard to <folder>/Storyboards/<title>/: <title>_NN.png (the picked
    scene variant, two digits) + <title>_NN.txt (the transition, none for the last scene);
    the cast, all variants and plan.json go to work/. Same-named files are replaced, nothing
    else is deleted. folder (the settings output folder) must stay under the output directory
    (no '..'). Returns the exported project folder."""
    d = _parse_plan(plan)
    if d is None:
        raise ValueError("InfiniteMovieArtist: no plan")
    root = os.path.abspath(_output_root())
    base = str(folder or "").strip()
    if base:
        if ".." in base.replace("\\", "/").split("/"):
            raise ValueError("InfiniteMovieArtist: folder must not contain '..'")
        if not os.path.isabs(base):
            base = os.path.join(root, base)
        else:
            from .media import _inside
            if not _inside(base, root):
                raise ValueError("InfiniteMovieArtist: folder must stay under the output directory")
    else:
        base = root
    title = str(d.get("title") or "").strip() or " ".join(str(d.get("story") or "").split()[:3])
    title = _clean_title(title)
    dest = os.path.join(base, "Storyboards", title)
    dest_work = os.path.join(dest, "work")
    src_work = work_dir(str(d.get("title") or "").strip())
    os.makedirs(dest_work, exist_ok=True)

    def _copy(name, dst):
        # file names come from the plan (client data): plain names only, never a path
        src = os.path.join(src_work, os.path.basename(str(name)))
        if os.path.isfile(src) and os.path.abspath(src) != os.path.abspath(dst):
            shutil.copy2(src, dst)

    scenes = [s for s in (d.get("scenes") or []) if isinstance(s, dict)]
    for i, s in enumerate(scenes, start=1):
        f = str(_picked_variant(s).get("file") or "").strip()
        if f:
            _copy(f, os.path.join(dest, f"{title}_{i:02d}.png"))
        if i < len(scenes) and str(s.get("transition") or "").strip():
            with open(os.path.join(dest, f"{title}_{i:02d}.txt"), "w", encoding="utf-8") as fh:
                fh.write(str(s["transition"]).strip() + "\n")
    for c in (d.get("cast") or []):
        if isinstance(c, dict) and str(_picked_variant(c).get("file") or "").strip():
            _copy(_picked_variant(c)["file"], os.path.join(dest_work, f"{title}_cast_{c.get('id') or 'x'}.png"))
    for item in list(d.get("cast") or []) + scenes:
        for v in (item.get("variants") or []):
            if isinstance(v, dict) and str(v.get("file") or "").strip():
                _copy(v["file"], os.path.join(dest_work, os.path.basename(str(v["file"]))))
    with open(os.path.join(dest_work, "plan.json"), "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=2)
    return dest


# Plan helpers (contract v1)

def _item_by_id(plan: dict, item_id: str):
    """The cast item or scene with the given id (None when absent)."""
    for c in (plan.get("cast") or []):
        if isinstance(c, dict) and str(c.get("id") or "") == str(item_id):
            return c
    for s in (plan.get("scenes") or []):
        if isinstance(s, dict) and str(s.get("id") or "") == str(item_id):
            return s
    return None


def _picked_variant(item: dict) -> dict:
    """The picked variant (variants[pick], out of range -> the last one); {} when none."""
    variants = item.get("variants")
    variants = [v for v in variants if isinstance(v, dict)] if isinstance(variants, list) else []
    if not variants:
        return {}
    try:
        pick = int(item.get("pick") or 0)
    except (TypeError, ValueError):
        pick = 0
    if not (0 <= pick < len(variants)):
        pick = len(variants) - 1
    return variants[pick]


def _last_rendered_file(item: dict) -> str:
    """The file of the newest variant with a non-empty file ("" when none)."""
    variants = item.get("variants")
    if not isinstance(variants, list):
        return ""
    for v in reversed(variants):
        if isinstance(v, dict):
            f = str(v.get("file") or "").strip()
            if f:
                return f
    return ""


def _scene_op(scene: dict) -> str:
    """The render op of a scene: t2i (no refs), closer/wider (the edit field is the keyword), edit."""
    refs = [str(r) for r in (scene.get("refs") or [])]
    if not refs:
        return "t2i"
    edit = str(scene.get("edit") or "").strip().lower()
    if edit in ("closer", "wider"):
        return edit
    return "edit"


def _topo_order(pending: dict) -> list[str]:
    """Stable topological order: a scene comes after the pending scenes it refs; a cycle -> ValueError."""
    ids = set(pending)
    indeg = {sid: 0 for sid in ids}
    dependents = {sid: [] for sid in ids}
    for sid, (k, s) in pending.items():
        for r in (s.get("refs") or []):
            r = str(r)
            if r in ids:
                indeg[sid] += 1
                dependents[r].append(sid)
    order = []
    remaining = dict(pending)
    while remaining:
        pick = next((sid for sid in remaining if indeg[sid] == 0), None)
        if pick is None:
            stuck = ", ".join(sid for sid in remaining if indeg[sid] > 0)
            raise ValueError(f"InfiniteMovieArtist: reference cycle in the plan: {stuck}")
        order.append(pick)
        del remaining[pick]
        for d in dependents[pick]:
            indeg[d] -= 1
    return order


def pending_jobs(plan: dict) -> list[dict]:
    """Every cast item and scene whose picked (or last) variant has file == "" as a render
    job. Order: cast first (list order), then the scenes topologically by refs (a ref to a
    pending item comes first); a cycle -> ValueError. job = {"id", "seed", "prompt", "refs",
    "op", "file"} - the seed is the variant seed (0 -> DEFAULT_SEED + job index)."""
    cast = [c for c in (plan.get("cast") or []) if isinstance(c, dict)]
    scenes = [s for s in story_writer._scenes(plan) if isinstance(s, dict)]

    jobs = []
    for c in cast:
        if str(_picked_variant(c).get("file") or "").strip():
            continue
        jobs.append({"id": str(c.get("id") or ""), "seed": 0,
                     "prompt": str(c.get("look") or "").strip(),
                     "refs": [str(r) for r in (c.get("refs") or [])],
                     "op": "t2i", "file": ""})

    pending = {}
    for k, s in enumerate(scenes):
        if str(_picked_variant(s).get("file") or "").strip():
            continue
        pending[str(s.get("id") or "")] = (k, s)
    for sid in _topo_order(pending):
        k, s = pending[sid]
        op = _scene_op(s)
        prompt = str(s.get("edit") or "").strip() if op != "t2i" else story_writer.image_prompt(plan, k)
        jobs.append({"id": sid, "seed": 0, "prompt": prompt,
                     "refs": [str(r) for r in (s.get("refs") or [])],
                     "op": op, "file": ""})

    for i, job in enumerate(jobs):
        item = _item_by_id(plan, job["id"])
        seed = 0
        if item is not None:
            try:
                seed = int(_picked_variant(item).get("seed") or 0)
            except (TypeError, ValueError):
                seed = 0
        if seed == 0:
            seed = DEFAULT_SEED + i
        job["seed"] = seed
        job["file"] = f"{job['id']}_{seed}.png"
    return jobs


def assign_files(plan: dict, jobs: list[dict]) -> dict:
    """Deep copy of the plan with each job's file name written into the picked variant
    (variants[pick]["file"] = job["file"]; a missing picked variant is appended)."""
    out = copy.deepcopy(plan)
    for job in jobs:
        item = _item_by_id(out, job["id"])
        if item is None:
            continue
        variants = item.get("variants")
        if not isinstance(variants, list):
            variants = []
            item["variants"] = variants
        try:
            pick = int(item.get("pick") or 0)
        except (TypeError, ValueError):
            pick = 0
        if 0 <= pick < len(variants):
            variants[pick]["file"] = job["file"]
        else:
            variants.append({"file": job["file"], "seed": job["seed"], "score": "", "note": ""})
            item["pick"] = len(variants) - 1
    return out


# Internal nodes

class InfiniteMovieArtistLoad(io.ComfyNode):
    """Internal: loads a storyboard PNG (absolute, or relative to the ComfyUI output
    folder) as an image tensor [1, H, W, 3] float 0..1."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtistLoad",
            display_name="Artist Load (internal) · Infinite Movie",
            search_aliases=["infinite movie", "artist", "internal"],
            category="Infinite Movie/internal",
            description="Loads a storyboard PNG from the work folder as an image tensor.",
            inputs=[
                io.String.Input("path", force_input=True,
                                tooltip="The PNG path (absolute, or relative to the ComfyUI output folder)."),
            ],
            outputs=[io.Image.Output("image")],
        )

    @classmethod
    def execute(cls, path=""):
        p = str(path or "").strip()
        if not p:
            raise ValueError("InfiniteMovieArtistLoad: empty path")
        if not os.path.isabs(p):
            p = os.path.join(_output_root(), p)
        if not os.path.isfile(p):
            raise ValueError(f"InfiniteMovieArtistLoad: no file at {p}")
        with Image.open(p) as im:
            arr = np.ascontiguousarray(np.array(im.convert("RGB"), dtype=np.float32) / 255.0)
        return io.NodeOutput(torch.from_numpy(arr).unsqueeze(0))


class InfiniteMovieArtistPrep(io.ComfyNode):
    """Internal: prepares the own scene image for a closer/wider edit - closer crops the
    center (0.6) and scales it back, wider shrinks to 1/1.5, centers it and fills the
    border with gray 0.5. The output always has the input size."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtistPrep",
            display_name="Artist Prep (internal) · Infinite Movie",
            search_aliases=["infinite movie", "artist", "internal"],
            category="Infinite Movie/internal",
            description="closer: center crop 0.6 + scale back. wider: shrink 1/1.5, "
                        "center, gray 0.5 border.",
            inputs=[
                io.Image.Input("image"),
                io.String.Input("mode", default="closer", force_input=True,
                                tooltip="closer or wider."),
            ],
            outputs=[io.Image.Output("image")],
        )

    @classmethod
    def execute(cls, image, mode="closer"):
        mode = str(mode or "").strip().lower()
        if mode not in ("closer", "wider"):
            raise ValueError(f"InfiniteMovieArtistPrep: unknown mode '{mode}' (closer, wider)")
        t = image
        h, w = int(t.shape[-3]), int(t.shape[-2])
        if mode == "closer":
            ch = max(16, int(round(h * 0.6)))
            cw = max(16, int(round(w * 0.6)))
            top = (h - ch) // 2
            left = (w - cw) // 2
            # F.interpolate is channels-first: [B, H, W, C] -> [B, C, H, W]
            crop = t[..., top:top + ch, left:left + cw, :].permute(0, 3, 1, 2)
            return io.NodeOutput(F.interpolate(crop, size=(h, w), mode="bilinear",
                                               align_corners=False).permute(0, 2, 3, 1))
        nh = max(1, int(round(h / 1.5)))
        nw = max(1, int(round(w / 1.5)))
        small = F.interpolate(t.permute(0, 3, 1, 2), size=(nh, nw), mode="bilinear",
                              align_corners=False).permute(0, 2, 3, 1)
        out = torch.full_like(t, 0.5)
        top = (h - nh) // 2
        left = (w - nw) // 2
        out[..., top:top + nh, left:left + nw, :] = small
        return io.NodeOutput(out)


class InfiniteMovieArtistSave(io.ComfyNode):
    """Internal: saves the image as a PNG at the exact path (the folder is created) and
    passes it on, reporting the file name to the UI (sbgen)."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtistSave",
            display_name="Artist Save (internal) · Infinite Movie",
            search_aliases=["infinite movie", "artist", "internal"],
            category="Infinite Movie/internal",
            is_output_node=True,
            description="Saves the image as a PNG at the exact path (the folder is "
                        "created) and passes it on.",
            inputs=[
                io.Image.Input("image"),
                io.String.Input("path", force_input=True,
                                tooltip="The exact PNG path (the folder is created)."),
            ],
            outputs=[io.Image.Output("image")],
        )

    @classmethod
    def execute(cls, image, path=""):
        p = str(path or "").strip()
        if not p:
            raise ValueError("InfiniteMovieArtistSave: empty path")
        if not os.path.isabs(p):
            p = os.path.join(_output_root(), p)
        folder = os.path.dirname(p)
        if folder:
            os.makedirs(folder, exist_ok=True)
        t = image.clamp(0, 1).mul(255).round().to(torch.uint8).cpu().numpy()
        Image.fromarray(t[0]).save(p, format="PNG")
        return io.NodeOutput(image, ui={"sbgen": [{"file": os.path.basename(p)}]})


# Expanded graph (one engine job per pending image)

def _dp_dict(dynprompt_or_api) -> dict:
    """DynamicPrompt -> plain dict (original + ephemeral + overrides); a dict passes through."""
    if hasattr(dynprompt_or_api, "original_prompt"):
        dp: dict = {}
        dp.update(dynprompt_or_api.original_prompt)
        dp.update(dynprompt_or_api.ephemeral_prompt)
        dp.update(dynprompt_or_api.node_overrides)
        return dp
    return dynprompt_or_api or {}


def _batch_link(graph: dict, uid: str, links: list) -> list | None:
    """One link for the images (ImageBatch, Core - a chain when more than two)."""
    if not links:
        return None
    if len(links) == 1:
        return links[0]
    prev = links[0]
    for i in range(1, len(links)):
        bid = f"{uid}_art_batch{i}"
        graph[bid] = {"class_type": "ImageBatch",
                      "inputs": {"images_1": prev, "images_2": links[i]}}
        prev = [bid, 0]
    return prev


def _ref_link(graph: dict, uid: str, jid: str, rid: str, pos: int,
              by_id: dict, job_save: dict, overrides: dict, work: str):
    """The ref slot value for ref id rid of job jid: a link to the save node of a job of
    this run, a literal tensor (connected scene_N/cast_N input), or an ArtistLoad."""
    if rid in job_save:
        return [job_save[rid], 0]
    if rid in overrides:
        return overrides[rid]
    item = by_id.get(rid)
    f = str(_picked_variant(item).get("file") or "").strip() if item else ""
    if not f:
        raise ValueError(f"InfiniteMovieArtist: the ref '{rid}' of {jid} has no rendered file - "
                         f"render it first (or connect it to scene_N/cast_N)")
    # _art_ infix: the template node ids are arbitrary (user's canvas), the helper ids must
    # not collide with the prefixed template ids (f"{uid}_{jid}_<template id>").
    lid = f"{uid}_{jid}_art_ref{pos}"
    graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                  "inputs": {"path": os.path.join(work, f)}}
    return [lid, 0]


def build_artist_graph(plan: dict, jobs: list[dict], template: dict, uid: str,
                       work: str, overrides: dict, width: int, height: int) -> tuple[dict, list]:
    """The expanded graph (dict: node id -> API node) for the jobs + the scene save links
    (the images output). The template nodes of job j are prefixed with {uid}_{j}_ (links to
    them with, external ref links stay); the decode output goes to an ArtistSave."""
    graph: dict = {}
    by_id = {}
    for c in (plan.get("cast") or []):
        if isinstance(c, dict):
            by_id[str(c.get("id") or "")] = c
    for s in (plan.get("scenes") or []):
        if isinstance(s, dict):
            by_id[str(s.get("id") or "")] = s

    job_save: dict = {}
    scene_links: list = []
    for job in jobs:
        jid = job["id"]
        item = by_id.get(jid)

        # ref slots (position 1..n of the job's refs)
        refs = []
        for pos, rid in enumerate(job["refs"][:8], start=1):
            refs.append(_ref_link(graph, uid, jid, rid, pos, by_id, job_save, overrides, work))

        # closer/wider: ref_1 = Prep(Load(own scene))
        if job["op"] in ("closer", "wider"):
            own = overrides.get(jid)
            if own is None:
                own = str(_last_rendered_file(item) if item else "").strip()
                if not own:
                    raise ValueError(f"InfiniteMovieArtist: {jid} has no own image for the {job['op']} "
                                     f"edit - render the base image first")
                lid = f"{uid}_{jid}_art_own"
                graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                              "inputs": {"path": os.path.join(work, own)}}
                own = [lid, 0]
            pid = f"{uid}_{jid}_art_prep"
            graph[pid] = {"class_type": "InfiniteMovieArtistPrep",
                          "inputs": {"image": own, "mode": job["op"]}}
            refs = [[pid, 0]] + refs

        # the engine job (template -> API dict, the ref slots filled)
        job_graph = build_image_job(template, job["prompt"], job["seed"], width, height, refs)

        # the decode output (the template's _save) -> InfiniteMovieArtistSave
        save_node = job_graph.get("_save")
        if save_node is None or not is_link(save_node.get("inputs", {}).get("images")):
            raise ValueError("InfiniteMovieArtist: the engine template has no decode output")
        img_src = save_node["inputs"]["images"]
        job_graph.pop("_save")

        # rename the job nodes with the prefix (the links to them with, external links stay)
        pfx = f"{uid}_{jid}_"
        original = set(job_graph)
        for nid in list(job_graph):
            job_graph[pfx + nid] = job_graph.pop(nid)
        for n in job_graph.values():
            for key, value in list((n.get("inputs") or {}).items()):
                if is_link(value) and str(value[0]) in original:
                    n["inputs"][key] = [pfx + str(value[0]), value[1]]

        save_id = f"{uid}_{jid}_art_save"
        graph[save_id] = {"class_type": "InfiniteMovieArtistSave",
                          "inputs": {"image": [pfx + str(img_src[0]), img_src[1]],
                                     "path": os.path.join(work, job["file"])}}
        graph.update(job_graph)
        job_save[jid] = save_id
        if jid.startswith("s"):
            scene_links.append([save_id, 0])
    return graph, scene_links


# Node: InfiniteMovieArtist

class InfiniteMovieArtist(io.ComfyNode):
    """The Artist: renders every pending image of the storyboard plan (cast first,
    then the scenes topologically by refs) with the image engine into
    <output>/Infinite Movie/Storyboards/<title>/work/ and returns the scene images,
    the updated plan and the project folder."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtist",
            display_name="Artist · Infinite Movie",
            search_aliases=["infinite movie", "infinite_movie", "artist", "storyboard", "images", "cast"],
            category="Infinite Movie/1 Story",
            description="Renders the pending images of the storyboard plan (cast first, then the scenes "
                        "topologically by refs) with the image engine and writes the file names into the plan.",
            is_output_node=True,
            enable_expand=True,
            inputs=[
                # Sockets first (all optional - the frontend sorts required ones above optional ones).
                SYNC.Input("sync", optional=True, display_name="sync",
                           tooltip="From the Writer (the plan and the settings). The plan/settings inputs win when set."),
                SETTINGS.Input("settings", optional=True, display_name="settings",
                               tooltip="Settings chain (aspect, long side). Without it the built-in defaults apply."),
                io.String.Input("plan", force_input=True, display_name="plan",
                                tooltip="The storyboard plan as JSON (contract v1)."),
                # lazy: the engine group is not executed as an input - the Artist reads it from the
                # dynprompt (image_engine.image_template). Unconnected = the single active group.
                io.String.Input("engine", force_input=True, lazy=True, optional=True, display_name="engine",
                                tooltip="The Image Engine In of the engine group to use. Unconnected: the single active one."),
                *[io.Image.Input(f"scene_{i}", optional=True, display_name=f"scene_{i}",
                                 tooltip=f"Scene {i} image (override).") for i in range(1, 13)],
                *[io.Image.Input(f"cast_{i}", optional=True, display_name=f"cast_{i}",
                                 tooltip=f"Cast {i} image (override).") for i in range(1, 9)],
            ],
            outputs=[
                # Most important output on top (task 174b), then the plan and the folder.
                io.Image.Output("images", display_name="images",
                                tooltip="The rendered scene images (job order; the picked ones when nothing is pending)."),
                io.String.Output("plan", display_name="plan",
                                 tooltip="The plan with the new file names (contract v1)."),
                io.String.Output("folder", display_name="folder",
                                 tooltip="The project folder (<output>/Infinite Movie/Storyboards/<title>)."),
            ],
            hidden=[io.Hidden.unique_id, io.Hidden.dynprompt],
        )

    @classmethod
    def fingerprint_inputs(cls, **kwargs):
        return float("NaN")   # NaN != NaN: always run (the plan decides what is rendered)

    @classmethod
    def check_lazy_status(cls, *args, **kwargs):
        return []   # the lazy engine input is never awaited (read from the dynprompt)

    @classmethod
    def execute(cls, sync=None, settings=None, plan="", engine=None,
                scene_1=None, scene_2=None, scene_3=None, scene_4=None, scene_5=None, scene_6=None,
                scene_7=None, scene_8=None, scene_9=None, scene_10=None, scene_11=None, scene_12=None,
                cast_1=None, cast_2=None, cast_3=None, cast_4=None, cast_5=None, cast_6=None, cast_7=None, cast_8=None):
        d = _parse_plan(plan)
        if d is None and isinstance(sync, dict) and isinstance(sync.get("plan"), dict):
            d = sync["plan"]
        if d is None:
            raise ValueError("InfiniteMovieArtist: no plan - connect the Writer (plan or sync)")
        if settings is None and isinstance(sync, dict) and isinstance(sync.get("settings"), dict):
            settings = sync["settings"]
        title = str(d.get("title") or "").strip()
        work = work_dir(title)

        # the connected scene_N/cast_N images (literal tensors, override the file loads)
        overrides: dict = {}
        for i, im in enumerate((scene_1, scene_2, scene_3, scene_4, scene_5, scene_6,
                                scene_7, scene_8, scene_9, scene_10, scene_11, scene_12), start=1):
            if im is not None:
                overrides[f"s{i}"] = im
        for i, im in enumerate((cast_1, cast_2, cast_3, cast_4, cast_5, cast_6, cast_7, cast_8), start=1):
            if im is not None:
                overrides[f"c{i}"] = im

        jobs = pending_jobs(d)
        width, height = image_size(settings)
        out_plan = assign_files(d, jobs)

        uid = cls.hidden.unique_id
        graph: dict = {}
        if not jobs:
            # nothing to render: the picked scene images (ArtistLoad / scene_N), or an empty 1x1.
            links = []
            for k, s in enumerate(story_writer._scenes(d)):
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("id") or f"s{k + 1}")
                if sid in overrides:
                    links.append(overrides[sid])
                    continue
                f = str(_picked_variant(s).get("file") or "").strip()
                if not f:
                    continue
                lid = f"{uid}_art_load_{sid}"
                graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                              "inputs": {"path": os.path.join(work, f)}}
                links.append([lid, 0])
            images_out = _batch_link(graph, uid, links) if links else torch.zeros(1, 1, 1, 3)
            return io.NodeOutput(images_out, json.dumps(out_plan, ensure_ascii=False),
                                 project_dir(title), expand=graph)

        # the engine template (the connected engine group, else the single active one)
        dp = _dp_dict(getattr(cls.hidden, "dynprompt", None))
        eng = (dp.get(str(uid), {}).get("inputs") or {}).get("engine")
        if is_link(eng):
            in_id = str(eng[0])
        else:
            ins = sorted(nid for nid, n in dp.items()
                         if n.get("class_type") == "InfiniteMovieImageEngineIn")
            if not ins:
                raise ValueError("InfiniteMovieArtist: add an image engine group "
                                 "(Image Engine In -> model chain -> Image Engine Out)")
            if len(ins) > 1:
                raise ValueError(f"InfiniteMovieArtist: multiple image engine groups active "
                                 f"({', '.join(ins)}) - connect one to Artist · engine")
            in_id = ins[0]
        template = image_template(dp, in_id)

        graph, scene_links = build_artist_graph(d, jobs, template, uid, work, overrides,
                                                width, height)
        images_out = _batch_link(graph, uid, scene_links) if scene_links else torch.zeros(1, 1, 1, 3)
        return io.NodeOutput(images_out, json.dumps(out_plan, ensure_ascii=False),
                             project_dir(title), expand=graph)


ARTIST_NODE_LIST = [InfiniteMovieArtist, InfiniteMovieArtistLoad, InfiniteMovieArtistPrep, InfiniteMovieArtistSave]


def _register_routes():
    """POST /infinite_movie/artist/export {plan, folder} -> {folder} | {error}: export the
    storyboard to <folder>/Storyboards/<title>/ (folder = the settings output folder, must
    stay under the output dir). Only local callers (settings_nodes._own_addresses); the
    export runs in a worker thread (asyncio.to_thread)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from .settings_nodes import _own_addresses

        @PromptServer.instance.routes.post("/infinite_movie/artist/export")
        async def _export(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"error": "only from this computer"}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            try:
                folder = await asyncio.to_thread(export_plan, data.get("plan"), data.get("folder"))
            except (ValueError, RuntimeError, OSError) as e:
                return web.json_response({"error": str(e)})
            return web.json_response({"folder": folder})
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieArtist] artist route not registered: {e}")


_register_routes()
