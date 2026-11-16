"""Expanded image-engine graph helpers for the Infinite Movie Artist."""

from __future__ import annotations

import os

from comfy_execution.graph_utils import is_link

from .image_engine import build_image_job


def _picked_variant(item: dict) -> dict:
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
    variants = item.get("variants")
    if not isinstance(variants, list):
        return ""
    for variant in reversed(variants):
        if isinstance(variant, dict):
            file = str(variant.get("file") or "").strip()
            if file:
                return file
    return ""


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
              by_id: dict, job_save: dict, work: str):
    """The ref slot value: a save link for a job in this run, otherwise an ArtistLoad."""
    if rid in job_save:
        return [job_save[rid], 0]
    item = by_id.get(rid)
    file = str(_picked_variant(item).get("file") or "").strip() if item else ""
    if not file:
        raise ValueError(f"InfiniteMovieArtist: the ref '{rid}' of {jid} has no rendered file - "
                         "render it first")
    lid = f"{uid}_{jid}_art_ref{pos}"
    graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                  "inputs": {"path": os.path.join(work, file)}}
    return [lid, 0]


def build_artist_graph(plan: dict, jobs: list[dict], template: dict, uid: str,
                       work: str, width: int, height: int) -> tuple[dict, list]:
    """Build the expanded graph and scene save links for the images output."""
    graph: dict = {}
    by_id = {}
    for item in (plan.get("cast") or []) + (plan.get("scenes") or []):
        if isinstance(item, dict):
            by_id[str(item.get("id") or "")] = item

    job_save: dict = {}
    scene_links: list = []
    for job in jobs:
        jid = job["id"]
        item = by_id.get(jid)
        refs = [_ref_link(graph, uid, jid, rid, pos, by_id, job_save, work)
                for pos, rid in enumerate(job["refs"][:8], start=1)]

        if job["op"] in ("closer", "wider"):
            own_file = _last_rendered_file(item) if item else ""
            if not own_file:
                raise ValueError(f"InfiniteMovieArtist: {jid} has no own image for the {job['op']} "
                                 "edit - render the base image first")
            lid = f"{uid}_{jid}_art_own"
            graph[lid] = {"class_type": "InfiniteMovieArtistLoad",
                          "inputs": {"path": os.path.join(work, own_file)}}
            pid = f"{uid}_{jid}_art_prep"
            graph[pid] = {"class_type": "InfiniteMovieArtistPrep",
                          "inputs": {"image": [lid, 0], "mode": job["op"]}}
            refs = [[pid, 0]] + refs

        job_graph = build_image_job(template, job["prompt"], job["seed"], width, height, refs)
        save_node = job_graph.get("_save")
        if save_node is None or not is_link(save_node.get("inputs", {}).get("images")):
            raise ValueError("InfiniteMovieArtist: the engine template has no decode output")
        img_src = save_node["inputs"]["images"]
        job_graph.pop("_save")

        prefix = f"{uid}_{jid}_"
        original = set(job_graph)
        for nid in list(job_graph):
            job_graph[prefix + nid] = job_graph.pop(nid)
        for node in job_graph.values():
            for key, value in list((node.get("inputs") or {}).items()):
                if is_link(value) and str(value[0]) in original:
                    node["inputs"][key] = [prefix + str(value[0]), value[1]]

        save_id = f"{uid}_{jid}_art_save"
        graph[save_id] = {"class_type": "InfiniteMovieArtistSave",
                          "inputs": {"image": [prefix + str(img_src[0]), img_src[1]],
                                     "path": os.path.join(work, job["file"])}}
        graph.update(job_graph)
        job_save[jid] = save_id
        if jid.startswith("s"):
            scene_links.append([save_id, 0])
    return graph, scene_links
