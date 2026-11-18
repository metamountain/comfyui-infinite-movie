"""Expanded image-engine graph helpers for the Infinite Movie Artist (213-P2): one
engine job per explicit render request. Node ids and save paths carry request +
item + slot, so parallel variants of one item never collide. A ref links to the
exact picked slot of the referenced item: the save node of this run's request for
that slot, or an ArtistLoad of the picked file (a missing ref fails before the
expansion). A ref with a frozen reference version (213-snapshot) instead loads the
exact captured file - authoritative even when the item is re-rendered in this run.
An edit/closer/wider request loads the chosen base image (immutable)
as ref 1; closer/wider additionally run the ArtistPrep zoom on it."""

from __future__ import annotations

import os

from comfy_execution.graph_utils import is_link

from .image_engine import build_image_job


def _picked_variant(item: dict) -> dict:
    """The picked image variant of an item ({} when it has none)."""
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


def _dp_dict(dynprompt_or_api) -> dict:
    """DynamicPrompt -> plain dict (original + ephemeral + overrides); a dict passes through."""
    if hasattr(dynprompt_or_api, "original_prompt"):
        dp: dict = {}
        dp.update(dynprompt_or_api.original_prompt)
        dp.update(dynprompt_or_api.ephemeral_prompt)
        dp.update(dynprompt_or_api.node_overrides)
        return dp
    return dynprompt_or_api or {}


def _job_prefix(uid: str, job: dict) -> str:
    """The node id prefix of a job: <uid>_<request_id>_<item_id>_<slot>_ (unique per
    request + item + slot, so parallel variants of one item never share an id)."""
    return f"{uid}_{job['request_id']}_{job['item_id']}_{job['slot']}_"


def _ref_link(graph: dict, uid: str, job: dict, rid: str, pos: int,
              by_id: dict, picked_save: dict, work: str):
    """The ref slot value: the frozen reference version of the request first (the exact
    captured file as an ArtistLoad - authoritative even when the item is re-rendered in
    this run), otherwise the save link of this run's request for the picked slot of the
    referenced item, otherwise an ArtistLoad of the picked file. A ref to an item whose
    picked slot is neither requested nor rendered -> ValueError."""
    for rec in job.get("reference_versions") or []:
        if str(rec.get("id") or "").strip() != rid:
            continue
        name = str(rec.get("file") or "").strip().replace("\\", "/")
        if not name or os.path.isabs(name) or "/" in name or not name.lower().endswith(".png"):
            raise ValueError(f"InfiniteMovieArtist: the frozen reference of {job['item_id']} "
                             f"is not a plain PNG name: {name}")
        path = os.path.join(work, name)
        if not os.path.isfile(path):
            raise ValueError(f"InfiniteMovieArtist: the frozen reference of {job['item_id']} "
                             f"is not in the work folder: {name}")
        lid = f"{_job_prefix(uid, job)}art_ref{pos}"
        graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                      "inputs": {"path": path}}
        return [lid, 0]
    if rid in picked_save:
        return [picked_save[rid], 0]
    item = by_id.get(rid)
    file = str(_picked_variant(item).get("file") or "").strip() if item else ""
    if not file:
        raise ValueError(f"InfiniteMovieArtist: the ref '{rid}' of {job['item_id']} has no "
                         "rendered image - render it first")
    lid = f"{_job_prefix(uid, job)}art_ref{pos}"
    graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                  "inputs": {"path": os.path.join(work, file)}}
    return [lid, 0]


def build_artist_graph(plan: dict, jobs: list[dict], template: dict, uid: str,
                       work: str) -> dict:
    """The expanded graph for the job snapshots (already topologically ordered by
    artist_jobs.snapshot_jobs): one engine job per request with the per-job width/
    height, the save path <work>/<file> (unique per request + item + slot) and the
    completion metadata (meta, JSON) on the save node. Returns the graph dict."""
    graph: dict = {}
    by_id = {}
    for item in (plan.get("cast") or []) + (plan.get("scenes") or []):
        if isinstance(item, dict):
            by_id[str(item.get("id") or "")] = item

    # which requested job renders the picked slot of each item (the ref targets)
    picked_save: dict = {}
    for job in jobs:
        item = by_id.get(job["item_id"])
        if item is None:
            continue
        variants = [v for v in (item.get("variants") or []) if isinstance(v, dict)]
        try:
            pick = int(item.get("pick") or 0)
        except (TypeError, ValueError):
            pick = 0
        if not (0 <= pick < len(variants)):
            continue
        picked_id = str(variants[pick].get("id") or f"{job['item_id']}-i{pick + 1}")
        if str(job.get("variant_id")) == picked_id:
            picked_save[job["item_id"]] = f"{_job_prefix(uid, job)}art_save"

    for job in jobs:
        prefix = _job_prefix(uid, job)
        refs = [_ref_link(graph, uid, job, rid, pos, by_id, picked_save, work)
                for pos, rid in enumerate(job["refs"], start=1)]

        if job["op"] in ("closer", "wider", "edit"):
            # the chosen base image (immutable, loaded from the work folder) is ref 1
            base = str(job.get("base_file") or "").strip()
            if not base:
                raise ValueError(f"InfiniteMovieArtist: {job['item_id']} has no base image for "
                                 f"the {job['op']} edit - choose the rendered image first")
            lid = f"{prefix}art_own"
            graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                          "inputs": {"path": os.path.join(work, base)}}
            if job["op"] == "edit":
                refs = [[lid, 0]] + refs
            else:
                pid = f"{prefix}art_prep"
                graph[pid] = {"class_type": "InfiniteMovieArtistPrep",
                              "inputs": {"image": [lid, 0], "mode": job["op"]}}
                refs = [[pid, 0]] + refs

        job_graph = build_image_job(template, job["prompt"], job["seed"],
                                    job["width"], job["height"], refs)
        save_node = job_graph.get("_save")
        if save_node is None or not is_link(save_node.get("inputs", {}).get("images")):
            raise ValueError("InfiniteMovieArtist: the engine template has no decode output")
        img_src = save_node["inputs"]["images"]
        job_graph.pop("_save")

        original = set(job_graph)
        for nid in list(job_graph):
            job_graph[prefix + nid] = job_graph.pop(nid)
        for node in job_graph.values():
            for key, value in list((node.get("inputs") or {}).items()):
                if is_link(value) and str(value[0]) in original:
                    node["inputs"][key] = [prefix + str(value[0]), value[1]]

        save_id = f"{prefix}art_save"
        graph[save_id] = {"class_type": "InfiniteMovieArtistSave",
                          "inputs": {"image": [prefix + str(img_src[0]), img_src[1]],
                                     "path": os.path.join(work, job["file"]),
                                     "meta": job["meta"]}}
        graph.update(job_graph)
    return graph
