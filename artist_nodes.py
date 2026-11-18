"""Infinite Movie · Artist (174b/174c/213-P2): renders the explicit render requests of
the storyboard plan (plan["pending_requests"], one per requested image slot) with the
image engine (FLUX.2 Klein, 0-8 reference images) into
<output>/Infinite Movie/Storyboards/<project key>/work/ as <item>_<slot>_<seed>.png.
The work folder is keyed by the stable plan.project_key (independent of the mutable
title; legacy plans without a key fall back to the title). The variant records only
gain the file on the completion event (sbgen) after the actual save - the plan output
carries the planned target in the request (planned_file), never in the variant.

The export route (POST /infinite_movie/artist/export) writes the picked scene PNGs +
transition TXTs, the cast, all variants and plan.json (work/) to
<folder>/Storyboards/<title>/ (a relative folder stays under the output directory, an
explicitly chosen absolute folder is used as is). The save-as route
(POST /infinite_movie/artist/save_as) copies one work PNG to a user-chosen path via
the native Windows SaveFileDialog (local callers only). The upload route
(POST /infinite_movie/artist/asset/upload, multipart project_key/asset_id/image)
decodes one PNG/JPEG/WebP and writes it as an RGB/RGBA PNG into the project work
folder (CPU only, atomic, local callers only).

The Artist sits after the Writer (the plan travels over sync, the plan input wins)
and returns the plan and the project folder. The expanded graph (enable_expand)
adds one engine job per requested slot: the template comes from the single active
image engine (image_engine.image_template_auto), the refs link to the save node of
this run's request for the picked slot of the referenced item or to ArtistLoad nodes
of rendered variants. A closer/wider edit takes ref_1 = Prep(Load(chosen base image)).
The internal nodes (Load/Prep/Save) are in the extension list only so /object_info
knows them.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import uuid

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from comfy_api.latest import io

from . import story_writer
from .artist_graph import _dp_dict, _picked_variant, build_artist_graph
from .artist_jobs import snapshot_jobs
from .image_engine import image_template_auto
from .media import win_save_dialog
from .nodes import SYNC
from .settings_nodes import SETTINGS, _own_addresses, get_setting, resolve_size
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
    """project_dir/work - one PNG per variant (legacy: <id>_<seed>.png)."""
    return os.path.join(project_dir(title), "work")


_PROJECT_KEY_RE = re.compile(r"^[0-9a-f]{12}$")


def _clean_key(project_key: str) -> str:
    """A valid project key (12 lowercase hex chars); anything else is rejected."""
    key = str(project_key or "").strip().lower()
    if not _PROJECT_KEY_RE.match(key):
        raise ValueError(f"InfiniteMovieArtist: the project key is invalid: {project_key!r}")
    return key


def project_dir_for_key(project_key: str) -> str:
    """<output>/<ARTIST_DIR>/<project key> (the storyboard project folder, keyed by the
    stable plan.project_key - independent of the mutable title)."""
    return os.path.join(_output_root(), ARTIST_DIR, _clean_key(project_key))


def work_dir_for_key(project_key: str) -> str:
    """project_dir_for_key/work - one PNG per variant (<item>_<slot>_<seed>.png)."""
    return os.path.join(project_dir_for_key(project_key), "work")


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

def export_plan(plan, folder, project_key: str = "") -> str:
    """Export the storyboard to <folder>/Storyboards/<title>/: <title>_NN.png (the picked
    scene variant, two digits) + <title>_NN.txt (the scene's transition/action prompt when
    nonempty - including the last scene, 193); the cast, all variants and plan.json go to
    work/. Same-named files are replaced, nothing else is deleted. The source work folder
    is keyed by the project key when given (otherwise the title, legacy). folder (the
    settings output folder) follows film_folder: a relative folder stays under the output
    directory (no '..'), an explicitly chosen absolute folder is used as is. Returns the
    exported project folder."""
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
        base = root
    title = str(d.get("title") or "").strip() or " ".join(str(d.get("story") or "").split()[:3])
    title = _clean_title(title)
    dest = os.path.join(base, "Storyboards", title)
    dest_work = os.path.join(dest, "work")
    key = str(project_key or "").strip()
    if key:
        src_work = work_dir_for_key(key)
    else:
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
        if str(s.get("transition") or "").strip():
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


# Save As (201)

def resolve_save_source(title: str, file, project_key: str = "") -> str:
    """The source of a save-as: an existing PNG inside the project work folder (keyed by
    the project key when given, otherwise by the title, legacy). The file must be a plain
    file name (no separators, no absolute path, no '..'); anything else is rejected.
    Returns the absolute source path. Raises ValueError on a bad name, FileNotFoundError
    when the file is missing."""
    raw = str(file or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("InfiniteMovieArtist: the save source file is empty")
    if os.path.isabs(raw) or "/" in raw:
        raise ValueError("InfiniteMovieArtist: the save source must be a plain file name (no path)")
    name = os.path.basename(raw)
    if not name.lower().endswith(".png"):
        raise ValueError(f"InfiniteMovieArtist: the save source must be a PNG file: {name}")
    key = str(project_key or "").strip()
    if key:
        wd = os.path.abspath(work_dir_for_key(key))
    else:
        wd = os.path.abspath(work_dir(title))
    src = os.path.abspath(os.path.join(wd, name))
    if not src.startswith(wd + os.sep):
        raise ValueError("InfiniteMovieArtist: the save source must stay inside the project work folder")
    if not os.path.isfile(src):
        raise FileNotFoundError(f"InfiniteMovieArtist: no such image in the work folder: {name}")
    return src


def _win_save_dialog(start_dir: str, name: str) -> str:
    """The native Windows SaveFileDialog (GetSaveFileNameW) in a child process, starting in
    start_dir with name pre-filled (PNG filter). '' = cancelled."""
    return win_save_dialog(start_dir, name, title="Save storyboard image",
                           file_filter="PNG images (*.png)|*.png", default_ext="png")


def save_as_png(title: str, file, start_dir: str = "", suggested_name: str = "",
                dialog=None, project_key: str = "") -> dict:
    """The save-as core (synchronous, testable): the source must be an existing PNG inside
    the project work folder (keyed by the project key when given, otherwise by the title,
    legacy); the native SaveFileDialog (dialog(start, name), '' = cancelled) picks the
    destination; the source is copied there with shutil.copy2 (no re-compression).
    Returns {"ok": True, "path": <chosen>} or {"ok": True, "cancelled": True}. Raises
    ValueError on a bad input, FileNotFoundError on a missing source, RuntimeError/OSError
    when the dialog or the copy fails."""
    if dialog is None:
        dialog = _win_save_dialog
    src = resolve_save_source(title, file, project_key)
    start = str(start_dir or "").strip()
    if not start or not os.path.isdir(start):
        start = os.path.dirname(src)
    name = os.path.basename(str(suggested_name or "").strip().replace("\\", "/"))
    if not name:
        name = os.path.basename(src)
    dest = dialog(start, name)
    if not dest:
        return {"ok": True, "cancelled": True}
    dest = os.path.abspath(dest)
    if dest != src:
        shutil.copy2(src, dest)
    return {"ok": True, "path": dest}


def _save_as_local(remote: str) -> bool:
    """The save-as route is only for a browser on the ComfyUI computer (the dialog opens
    there) and only on Windows."""
    return os.name == "nt" and (remote or "") in _own_addresses()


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
    """Internal: saves the image as a PNG at the exact path (the folder is created,
    atomic write) and passes it on. Only after the successful save it reports the
    completion to the UI (sbgen): the file name plus the completion metadata (meta,
    JSON) - the plan gains the file only on this event, a failure leaves the previous
    file untouched and emits nothing."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtistSave",
            display_name="Artist Save (internal) · Infinite Movie",
            search_aliases=["infinite movie", "artist", "internal"],
            category="Infinite Movie/internal",
            is_output_node=True,
            description="Saves the image as a PNG at the exact path (the folder is "
                        "created, atomic) and reports the completion (sbgen) after the save.",
            inputs=[
                io.Image.Input("image"),
                io.String.Input("path", force_input=True,
                                tooltip="The exact PNG path (the folder is created)."),
                io.String.Input("meta", default="", force_input=True,
                                tooltip="The completion metadata as JSON (project key, "
                                        "request/item/variant ids, source signature, seed)."),
            ],
            outputs=[io.Image.Output("image")],
        )

    @classmethod
    def execute(cls, image, path="", meta=""):
        p = str(path or "").strip()
        if not p:
            raise ValueError("InfiniteMovieArtistSave: empty path")
        if not os.path.isabs(p):
            p = os.path.join(_output_root(), p)
        folder = os.path.dirname(p)
        if folder:
            os.makedirs(folder, exist_ok=True)
        t = image.clamp(0, 1).mul(255).round().to(torch.uint8).cpu().numpy()
        # atomic: a failed save leaves the previous file untouched
        tmp = f"{p}.tmp-{uuid.uuid4().hex[:8]}"
        try:
            Image.fromarray(t[0]).save(tmp, format="PNG")
            os.replace(tmp, p)
        except Exception:
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise
        entry = {"file": os.path.basename(p)}
        m = str(meta or "").strip()
        if m:
            try:
                parsed = json.loads(m)
                if isinstance(parsed, dict):
                    entry.update(parsed)
            except (ValueError, TypeError):
                pass  # a bad meta must not fake a completion without metadata
        return io.NodeOutput(image, ui={"sbgen": [entry]})


# Node: InfiniteMovieArtist

class InfiniteMovieArtist(io.ComfyNode):
    """The Artist: renders the explicit render requests of the storyboard plan
    (plan["pending_requests"], one engine job per requested image slot) with the image
    engine into <output>/Infinite Movie/Storyboards/<project key>/work/ and returns the
    plan (the planned target in each request, the variant files only on the completion
    event after the actual save) and the project folder."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieArtist",
            display_name="Infinite Storyboard · Artist",
            search_aliases=["infinite movie", "infinite_movie", "artist", "storyboard", "images", "cast"],
            category="Infinite Movie/1 Story",
            description="Renders the explicit render requests of the storyboard plan (one engine job "
                        "per requested image slot) with the image engine; the variant files are written "
                        "into the plan only on the completion event after the actual save.",
            is_output_node=True,
            enable_expand=True,
            inputs=[
                # Sockets first (all optional - the frontend sorts required ones above optional ones).
                SYNC.Input("sync", optional=True, display_name="sync",
                           tooltip="From the Writer (the plan and the settings). The plan/settings inputs win when set."),
                SETTINGS.Input("settings", optional=True, display_name="settings",
                               tooltip="Settings chain (aspect, long side). Without it the built-in defaults apply."),
                # 218: lazy: the image edit engine chain is not executed as an input - the
                # Artist reads the wiring from the dynprompt (image_engine.image_template_auto).
                # Unconnected = the single non-muted Engine Image Edit Out (or the implicit engine).
                io.Custom("INFINITE_IMAGE_ENGINE").Input("image_engine", optional=True, lazy=True,
                                                        display_name="image_engine",
                                                        tooltip="Engine Image Edit Out of the image edit engine to use "
                                                                "(optional). Unconnected: the single non-muted engine."),
                io.String.Input("plan", force_input=True, display_name="plan",
                                tooltip="The storyboard plan as JSON (contract v1)."),
                io.Int.Input("image_variants", default=1, min=1, max=4, optional=True,
                             tooltip="Number of image variants rendered per scene (1-4)."),
            ],
            outputs=[
                # The plan on top (most important output, task 174b), then the folder.
                io.String.Output("plan", display_name="plan",
                                 tooltip="The plan with the planned target in each render request "
                                         "(the variant files arrive on the completion event)."),
                io.String.Output("folder", display_name="folder",
                                 tooltip="The project folder (<output>/Infinite Movie/Storyboards/<project key>)."),
            ],
            hidden=[io.Hidden.unique_id, io.Hidden.dynprompt],
        )

    @classmethod
    def fingerprint_inputs(cls, **kwargs):
        return float("NaN")   # NaN != NaN: always run (the plan decides what is rendered)

    @classmethod
    def check_lazy_status(cls, *args, **kwargs):
        return []   # the lazy image_engine input is never awaited (read from the dynprompt)

    @classmethod
    def execute(cls, sync=None, settings=None, plan="", image_engine=None, image_variants=1):
        d = _parse_plan(plan)
        if d is None and isinstance(sync, dict) and isinstance(sync.get("plan"), dict):
            d = sync["plan"]
        if d is None:
            raise ValueError("InfiniteMovieArtist: no plan - connect the Writer (plan or sync)")
        if settings is None and isinstance(sync, dict) and isinstance(sync.get("settings"), dict):
            settings = sync["settings"]
        title = str(d.get("title") or "").strip()
        key = str(d.get("project_key") or "").strip()
        if key:
            work = work_dir_for_key(key)
            folder = project_dir_for_key(key)
        else:
            work = work_dir(title)
            folder = project_dir(title)

        # the explicit render requests as immutable job snapshots (one job per requested
        # slot; a bad request or a ref cycle fails here, before the expansion)
        jobs = snapshot_jobs(d, settings, work)

        out_plan = copy.deepcopy(d)
        # the planned target of each request (separately - the variant records only gain
        # the file on the completion event after the actual save)
        planned = {job["request_id"]: job["file"] for job in jobs}
        for req in (out_plan.get("pending_requests") or []):
            if isinstance(req, dict) and str(req.get("request_id") or "") in planned:
                req["planned_file"] = planned[str(req["request_id"])]

        uid = cls.hidden.unique_id
        graph: dict = {}
        if not jobs:
            # nothing to render: the picked scene images stay visible in the
            # expanded graph (Artist Load nodes); return the plan and the folder.
            for k, s in enumerate(story_writer._scenes(d)):
                if not isinstance(s, dict):
                    continue
                sid = str(s.get("id") or f"s{k + 1}")
                f = str(_picked_variant(s).get("file") or "").strip()
                if not f:
                    continue
                lid = f"{uid}_art_load_{sid}"
                graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                              "inputs": {"path": os.path.join(work, f)}}
            return io.NodeOutput(json.dumps(out_plan, ensure_ascii=False),
                                 folder, expand=graph)

        # the engine template (the single active image engine, discovered in the dynprompt)
        dp = _dp_dict(getattr(cls.hidden, "dynprompt", None))
        template = image_template_auto(dp)

        graph = build_artist_graph(d, jobs, template, uid, work)
        return io.NodeOutput(json.dumps(out_plan, ensure_ascii=False),
                             folder, expand=graph)


ARTIST_NODE_LIST = [InfiniteMovieArtist, InfiniteMovieArtistLoad, InfiniteMovieArtistPrep, InfiniteMovieArtistSave]


def _register_routes():
    """POST /infinite_movie/artist/export {plan, folder, project_key?} -> {folder} |
    {error}: export the storyboard to <folder>/Storyboards/<title>/ (folder = the settings
    output folder: relative stays under the output dir, an explicitly chosen absolute
    folder is used as is; the source work folder is keyed by project_key when given).
    Only local callers (settings_nodes._own_addresses); the export runs in a worker
    thread (asyncio.to_thread)."""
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
                folder = await asyncio.to_thread(export_plan, data.get("plan"),
                                                 data.get("folder"),
                                                 str(data.get("project_key") or ""))
            except (ValueError, RuntimeError, OSError) as e:
                return web.json_response({"error": str(e)})
            return web.json_response({"folder": folder})
    except Exception as e:  # noqa: BLE001
        print(f"[InfiniteMovieArtist] artist route not registered: {e}")


def _register_save_as_route():
    """POST /infinite_movie/artist/save_as {title, file, start_dir?, suggested_name?,
    project_key?} -> {ok, path} | {ok, cancelled} | {ok:false, local:false} (403) |
    {ok:false, error} (400 bad input, 404 missing source, 500 dialog/copy failure): copy
    one storyboard PNG to a user-chosen path via the native Windows SaveFileDialog (the
    source work folder is keyed by project_key when given). Only local callers
    (settings_nodes._own_addresses) on Windows; the dialog runs in a worker thread
    (asyncio.to_thread) and a child process. The chosen path is never written to a node
    output or the global settings."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        @PromptServer.instance.routes.post("/infinite_movie/artist/save_as")
        async def _save_as(request):
            if not _save_as_local(request.remote):
                return web.json_response({"ok": False, "local": False}, status=403)
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                data = {}
            title = str(data.get("title") or "").strip()
            if not title:
                return web.json_response({"ok": False, "error": "title is required"}, status=400)
            try:
                payload = await asyncio.to_thread(save_as_png, title, data.get("file"),
                                                  str(data.get("start_dir") or ""),
                                                  str(data.get("suggested_name") or ""),
                                                  project_key=str(data.get("project_key") or ""))
            except FileNotFoundError as e:
                return web.json_response({"ok": False, "error": str(e)}, status=404)
            except ValueError as e:
                return web.json_response({"ok": False, "error": str(e)}, status=400)
            except Exception as e:  # noqa: BLE001 - dialog or copy failure
                return web.json_response({"ok": False, "error": str(e)}, status=500)
            return web.json_response(payload)
    except Exception as e:  # noqa: BLE001 - without a server (unit tests) no route
        print(f"[InfiniteMovieArtist] artist save_as route not registered: {e}")


def _register_upload_route():
    """POST /infinite_movie/artist/asset/upload (multipart: project_key, asset_id, image)
    -> {file, width, height, source: "upload"} | {error} (400 bad id/file/size/pixels,
    403 non-local): decode one PNG/JPEG/WebP and write it as an RGB/RGBA PNG into the
    project work folder (CPU only, atomic, no resize). Only local callers
    (settings_nodes._own_addresses); the decode runs in a worker thread
    (asyncio.to_thread)."""
    import asyncio
    try:
        from aiohttp import web
        from server import PromptServer

        from .artist_assets import upload_asset

        @PromptServer.instance.routes.post("/infinite_movie/artist/asset/upload")
        async def _upload(request):
            if (request.remote or "") not in _own_addresses():
                return web.json_response({"error": "only from this computer"}, status=403)
            try:
                post = await request.post()
            except Exception:  # noqa: BLE001
                return web.json_response({"error": "the upload is not a multipart form"},
                                          status=400)
            project_key = str(post.get("project_key") or "").strip()
            asset_id = str(post.get("asset_id") or "").strip()
            image = post.get("image")
            if image is None or not hasattr(image, "file"):
                return web.json_response({"error": "the image file is missing"}, status=400)
            try:
                data = image.file.read()
            except Exception as e:  # noqa: BLE001
                return web.json_response({"error": f"the image file cannot be read: {e}"},
                                          status=400)
            try:
                payload = await asyncio.to_thread(upload_asset, project_key, asset_id, data)
            except ValueError as e:
                return web.json_response({"error": str(e)}, status=400)
            except Exception as e:  # noqa: BLE001
                return web.json_response({"error": str(e)}, status=500)
            return web.json_response(payload)
    except Exception as e:  # noqa: BLE001 - without a server (unit tests) no route
        print(f"[InfiniteMovieArtist] artist upload route not registered: {e}")


_register_routes()
_register_save_as_route()
_register_upload_route()
