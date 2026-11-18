"""Infinite Movie · Artist jobs (213-P2): the render source is the plan's explicit
per-slot requests (plan["pending_requests"]), never an empty visible card. Each
request is snapshotted once into an immutable job (request_id, item_id, variant_id,
op, prompt, seed, refs, base_file, width, height, source_sig) and becomes exactly
one engine job - all requested slots, not only the picked one. The jobs come back
topologically ordered by their refs to other requested items (a cycle or an invalid
ref fails before the expansion).

The request may carry the UI's immutable capture (213-snapshot): reference_versions
(one {id, file} record per ref, refs order, the exact saved PNG of the picked slot
at request time), width + height (the captured engine size) and project_key. When
present they are authoritative: a frozen ref resolves to its captured file even if
the item is re-rendered in the same run (no dependency edge, no fallback to a newer
variant), the captured dimensions win over the current settings, and a foreign
project_key is rejected. When absent, the previous current-plan behavior applies."""

from __future__ import annotations

import json
import os

from . import artist_nodes
from .image_engine import DEFAULT_SEED

# The user-facing ref limit per request (the engine itself supports up to 8).
MAX_USER_REFS = 4
# Character/prop assets render square; backdrops and scenes use the settings size.
ASSET_SIZE = (1024, 1024)
# The render ops of a request.
OPS = ("t2i", "edit", "closer", "wider")


def _slot(item: dict, variant_id: str) -> int:
    """The 1-based slot number of the image slot id inside the item's variants (the
    slot record id must match when present; the fallback id is <item-id>-i<num>).
    ValueError when the slot does not exist."""
    variants = [v for v in (item.get("variants") or []) if isinstance(v, dict)]
    item_id = str(item.get("id") or "")
    for i, v in enumerate(variants, start=1):
        vid = str(v.get("id") or f"{item_id}-i{i}")
        if vid == str(variant_id):
            return i
    raise ValueError(f"InfiniteMovieArtist: the image slot '{variant_id}' does not exist "
                     f"for item '{item_id}'")


def _seed(item: dict, seed, index: int) -> int:
    """The job seed: the request seed when set, otherwise a fresh seed
    (DEFAULT_SEED + index, bumped past the seeds already used by the item's slots,
    so a rerender never reuses a rendered seed)."""
    used = set()
    for v in (item.get("variants") or []):
        if isinstance(v, dict):
            try:
                s = int(v.get("seed") or 0)
            except (TypeError, ValueError):
                s = 0
            if s:
                used.add(s)
    try:
        seed = int(seed or 0)
    except (TypeError, ValueError):
        seed = 0
    if seed <= 0:
        seed = DEFAULT_SEED + index
        while seed in used:
            seed += 1
    return seed


# The safe pixel budget of the engine/image_size convention (image_engine._fit_size
# fits to <= 1 MP on the 16 px grid; artist_nodes.image_size rounds to the 32 grid,
# which may exceed 1 MP slightly). Captured dimensions beyond it are rejected.
MAX_REQUEST_AREA = int(1024 * 1024 * 1.05)


def _ref_snapshots(req: dict, rid: str, refs: list[str], work: str) -> list[dict] | None:
    """The request's frozen reference versions (reference_versions): exactly one
    {id, file} record per ref id, in the refs order, each an existing plain PNG name
    in the work folder (no separators, no absolute path, no traversal). None when the
    field is absent (the current-plan ref behavior applies)."""
    raw = req.get("reference_versions")
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) != len(refs):
        raise ValueError(f"InfiniteMovieArtist: the request '{rid}' must carry exactly one "
                         "reference version per ref (in the refs order)")
    out = []
    for rec, ref_id in zip(raw, refs):
        if not isinstance(rec, dict) or str(rec.get("id") or "").strip() != ref_id:
            raise ValueError(f"InfiniteMovieArtist: the reference versions of the request "
                             f"'{rid}' do not match the refs (one record per id, refs order)")
        name = str(rec.get("file") or "").strip().replace("\\", "/")
        if not name or os.path.isabs(name) or "/" in name or not name.lower().endswith(".png"):
            raise ValueError(f"InfiniteMovieArtist: the reference version of the request "
                             f"'{rid}' must be a plain PNG name in the work folder: {name}")
        if not os.path.isfile(os.path.join(work, name)):
            raise ValueError(f"InfiniteMovieArtist: the reference version is not in the work "
                             f"folder: {name}")
        out.append({"id": ref_id, "file": name})
    return out


def _request_size(req: dict, rid: str) -> tuple[int, int] | None:
    """The request's captured dimensions (width + height together): authoritative,
    validated positive integers on the engine 16 px grid within the image_size pixel
    budget. None when both are absent (the per-kind/Settings defaults apply)."""
    w, h = req.get("width"), req.get("height")
    if (w is None) != (h is None):
        raise ValueError(f"InfiniteMovieArtist: the request '{rid}' must carry width and "
                         "height together (or neither)")
    if w is None:
        return None
    for v in (w, h):
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"InfiniteMovieArtist: the dimensions of the request '{rid}' "
                             "must be integers")
        if v <= 0:
            raise ValueError(f"InfiniteMovieArtist: the dimensions of the request '{rid}' "
                             "must be positive")
        if v % 16:
            raise ValueError(f"InfiniteMovieArtist: the dimensions of the request '{rid}' "
                             "must be multiples of 16")
    if w * h > MAX_REQUEST_AREA:
        raise ValueError(f"InfiniteMovieArtist: the dimensions of the request '{rid}' "
                         "exceed the engine pixel budget")
    return w, h


def _topo_jobs(jobs: list[dict]) -> list[dict]:
    """The jobs in a stable topological order: an item comes after the requested items
    it refs (a ref to an already-rendered item is not an edge; a self ref is a cycle).
    A job with frozen reference versions resolves its refs to existing files - no
    live edge, no false cycle (not even a frozen self reference).
    A cycle -> ValueError (before the expansion)."""
    by_item: dict[str, list[dict]] = {}
    for job in jobs:
        by_item.setdefault(job["item_id"], []).append(job)
    deps = {item: set() for item in by_item}
    for item, js in by_item.items():
        for job in js:
            if job.get("reference_versions"):
                continue
            for r in job["refs"]:
                if r in by_item:
                    deps[item].add(r)
    placed: set = set()
    order: list[dict] = []
    remaining = list(by_item)
    while remaining:
        ready = [i for i in remaining if deps[i] <= placed]
        if not ready:
            raise ValueError("InfiniteMovieArtist: reference cycle in the render requests: "
                             + ", ".join(remaining))
        for i in ready:
            order.extend(by_item[i])
            placed.add(i)
            remaining.remove(i)
    return order


def snapshot_jobs(plan: dict, settings, work: str) -> list[dict]:
    """The explicit render requests of the plan (plan["pending_requests"]) as immutable
    job snapshots - one job per requested slot, in request order, topologically
    ordered by their refs. A bad request (ids, slots, ops, refs, base file,
    unaccepted asset, a foreign project_key, malformed reference versions or
    dimensions) -> ValueError.

    The request's captured contract is honored when present: reference_versions
    (one {id, file} record per ref, refs order, existing plain PNG in the work
    folder) is copied into the job and authoritative (no fallback, no dependency
    edge); width + height (together, positive multiples of 16 within the engine
    pixel budget) win over the per-kind/Settings defaults; a project_key that
    differs from plan.project_key is rejected.

    job = {"request_id", "item_id", "variant_id", "slot", "op", "prompt", "seed",
           "refs", "reference_versions", "base_file", "width", "height",
           "source_sig", "file", "meta"}
    with file = <item_id>_<slot>_<seed>.png (unique per request + item + slot) and
    meta = the JSON completion metadata of the save node (the save node adds the
    file name to it)."""
    requests = plan.get("pending_requests")
    if requests is None:
        requests = []
    if not isinstance(requests, list):
        raise ValueError("InfiniteMovieArtist: pending_requests must be a list")

    by_id: dict = {}
    for c in (plan.get("cast") or []):
        if isinstance(c, dict):
            by_id[str(c.get("id") or "")] = ("cast", c)
    for s in (plan.get("scenes") or []):
        if isinstance(s, dict):
            by_id[str(s.get("id") or "")] = ("scene", s)

    jobs = []
    seen = set()
    taken: set = set()   # (item_id, slot, seed) pairs already assigned in this run
    for i, req in enumerate(requests):
        if not isinstance(req, dict):
            raise ValueError(f"InfiniteMovieArtist: render request {i} is not an object")
        rid = str(req.get("request_id") or "").strip()
        if not rid:
            raise ValueError(f"InfiniteMovieArtist: render request {i} has no request_id")
        if rid in seen:
            raise ValueError(f"InfiniteMovieArtist: duplicate request_id '{rid}'")
        seen.add(rid)

        # the captured project key must match the plan (no cross-project execution)
        req_key = str(req.get("project_key") or "").strip()
        plan_key = str(plan.get("project_key") or "").strip()
        if req_key and req_key != plan_key:
            raise ValueError(f"InfiniteMovieArtist: the request '{rid}' targets the project "
                             f"'{req_key}' but the plan is '{plan_key}' - no cross-project "
                             "execution")

        item_id = str(req.get("item_id") or "").strip()
        entry = by_id.get(item_id)
        if entry is None:
            raise ValueError(f"InfiniteMovieArtist: the request '{rid}' targets the unknown "
                             f"item '{item_id}'")
        kind, item = entry

        variant_id = str(req.get("variant_id") or "").strip()
        slot = _slot(item, variant_id)

        op = str(req.get("op") or "").strip().lower()
        if op not in OPS:
            raise ValueError(f"InfiniteMovieArtist: the request '{rid}' has the unknown op "
                             f"'{op}' (t2i, edit, closer, wider)")

        prompt = str(req.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(f"InfiniteMovieArtist: the request '{rid}' has an empty prompt")

        refs = [str(r).strip() for r in (req.get("refs") or []) if str(r).strip()]
        if len(refs) > MAX_USER_REFS:
            raise ValueError(f"InfiniteMovieArtist: the request '{rid}' has {len(refs)} refs "
                             f"(max {MAX_USER_REFS})")
        for r in refs:
            if r not in by_id:
                raise ValueError(f"InfiniteMovieArtist: the ref '{r}' of the request '{rid}' "
                                 "is not in the plan")

        # the frozen reference versions (the exact captured files, refs order)
        ref_snaps = _ref_snapshots(req, rid, refs, work)

        base = str(req.get("base_file") or "").strip().replace("\\", "/")
        if op == "t2i":
            if base:
                raise ValueError(f"InfiniteMovieArtist: the t2i request '{rid}' must not "
                                 "carry a base image")
        else:
            if not base:
                raise ValueError(f"InfiniteMovieArtist: the {op} request '{rid}' needs the "
                                 "chosen base image (base_file)")
            if os.path.isabs(base) or "/" in base or not base.lower().endswith(".png"):
                raise ValueError(f"InfiniteMovieArtist: the base image must be a plain PNG "
                                 f"name in the work folder: {base}")
            if not os.path.isfile(os.path.join(work, base)):
                raise ValueError(f"InfiniteMovieArtist: the base image is not in the work "
                                 f"folder: {base}")

        # empty or unaccepted assets do not render
        if kind == "cast" and item.get("accepted") is False:
            raise ValueError(f"InfiniteMovieArtist: the asset '{item_id}' is not accepted "
                             "yet - accept it before rendering")

        # the captured dimensions are authoritative; without them the per-kind/
        # Settings defaults apply
        req_size = _request_size(req, rid)
        if req_size is not None:
            width, height = req_size
        elif kind == "cast" and str(item.get("kind") or "").strip().lower() in ("character", "prop"):
            width, height = ASSET_SIZE
        else:
            width, height = artist_nodes.image_size(settings)

        seed = _seed(item, req.get("seed"), i)
        # two requests for the same item + slot must never write the same target file
        while (item_id, slot, seed) in taken:
            seed += 1
        taken.add((item_id, slot, seed))
        source_sig = str(req.get("source_sig") or "").strip()
        if not source_sig and kind == "scene":
            source_sig = str(item.get("prompt_src") or "").strip()

        jobs.append({
            "request_id": rid,
            "item_id": item_id,
            "variant_id": variant_id,
            "slot": slot,
            "op": op,
            "prompt": prompt,
            "seed": seed,
            "refs": refs,
            "reference_versions": ref_snaps,
            "base_file": base,
            "width": width,
            "height": height,
            "source_sig": source_sig,
            "file": f"{item_id}_{slot}_{seed}.png",
            "meta": json.dumps({
                "project_key": str(plan.get("project_key") or ""),
                "request_id": rid,
                "item_id": item_id,
                "variant_id": variant_id,
                "source_sig": source_sig,
                "seed": seed,
            }, ensure_ascii=False, sort_keys=True),
        })

    return _topo_jobs(jobs)
