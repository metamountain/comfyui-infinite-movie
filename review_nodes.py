"""InfiniteMovieChooser (Auftrag 61): variants builder for the Cut node.

Two variants (A/B, up to A-D) per transition as tiles + a comparison tile.
An algorithm pre-selects the better variant automatically (CUT/FLICKER/
PARTICLES level + jerk metric); the user can override per transition.
The chosen paths replace segments in the shots pipe (variants is
preserved), so the downstream Assemble gets the chosen segments.

The frame/metrics/ffmpeg helpers live in review_metrics.py and are
re-exported here for backward compatibility (tests and tools access
them via review_nodes.<name>).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil

import numpy as np

from comfy_api.latest import io

from .media import _inside
from .nodes import SYNC
# Settings come inside sync (2026-11-13); settings_nodes only imports .vram at module level -> no cycle.
from .settings_nodes import get_setting
# 2026-11-20: frame/metrics/ffmpeg helpers extracted to review_metrics.py
# (no cycle: review_metrics only imports .media). Re-exported so that
# review_nodes.<name> access (tests, tools) keeps working.
from .review_metrics import (
    AREA_MAX,
    AREA_MIN,
    BLOB_T,
    CUT_SHARE_MIN,
    CUT_STEP_MIN,
    FLICKER_COUNT_MIN,
    FLICKER_DELTA_MIN,
    GRAY_H,
    GRAY_W,
    HP_SIGMA,
    JERK_HARD,
    LEVEL_STRONG,
    MATCH_R,
    PARTICLES_LEN_MIN,
    PARTICLES_TRACKS_MIN,
    SHEET_GRID,
    SHEET_TILE,
    SMOOTH_T,
    STILL_PX,
    _check_cut,
    _check_flicker,
    _check_particles,
    _cut_level,
    _detect,
    _ffmpeg_run_gray,
    _flicker_level,
    _is_still,
    _jerk_metric,
    _make_last,
    _make_sheet,
    _make_still,
    _particles_level,
    _read_frame_gray,
    _read_gray_frames,
    _review_segment,
    _segment_sig,
    _seam_metric,
    _sky_mask,
    _track,
    sheet_picks,
)

# Extra images per variant: cache key -> (generator, file extension, entry in the ui)
_EXTRAS = {"sheet_file": (_make_sheet, "_sheet.webp", "sheet"), "last_file": (_make_last, "_last.webp", "last")}


def _short_err(what: str, e: Exception) -> str:
    """One short line for the Choose UI: '<what> failed: <last line of the error>'."""
    msg = str(e).strip().splitlines()
    print(f"[InfiniteMovieChooser] {what} failed: {e!r}")
    return f"{what} failed: {(msg[-1] if msg else type(e).__name__)[:120]}"


def _video_ref(path: str, choose_dir: str, subfolder: str, name: str) -> dict | None:
    """115: /view address of the full video (with sound) of one variant:
    directly if the file is already in the ComfyUI output or temp folder,
    otherwise a link (or copy) into choose_dir, so the browser can play it.
    Model: gif_nodes.view_ref. Existing file of the same size is kept."""
    if not os.path.exists(path):
        return None
    import folder_paths
    ap = os.path.abspath(path)
    for kind, base in (("output", folder_paths.get_output_directory()), ("temp", folder_paths.get_temp_directory())):
        base = os.path.abspath(base)
        if _inside(ap, base):
            sub, fname = os.path.split(os.path.relpath(ap, base))
            return {"filename": fname, "subfolder": sub, "type": kind}
    dest = os.path.join(choose_dir, name)
    if not (os.path.exists(dest) and os.path.getsize(dest) == os.path.getsize(path)):
        if os.path.exists(dest):
            os.remove(dest)
        try:
            os.link(path, dest)
        except OSError:
            shutil.copy2(path, dest)
    return {"filename": name, "subfolder": subfolder, "type": "temp"}


def _variant_entry(path: str, choose_dir: str, subfolder: str, variant_key: str,
                   cache: dict, cache_key: str) -> tuple[dict, bool]:
    """Preview (animated WebP) + still + checks + jerk for one
    variant. Cached by size/mtime (like the review node). Returns (entry, changed)."""
    if not os.path.exists(path):
        return {"preview": None, "still": None, "video": None, "flags": [], "level": 0,
                "info": f"segment file not found: {os.path.basename(path)}",
                "errors": [f"file missing: {os.path.basename(path)}"],
                "jerk": 0.0, "score": 0.0}, False
    size, mtime = _segment_sig(path)
    sig = f"{size}:{mtime:.6f}"
    cached = cache.get(cache_key)
    if cached and cached.get("sig") == sig and cached.get("preview_file") and \
            os.path.exists(os.path.join(choose_dir, cached["preview_file"])) and \
            cached.get("still_file") and os.path.exists(os.path.join(choose_dir, cached["still_file"])):
        made = False
        errors = []
        for key, (fn, suffix, ui) in _EXTRAS.items():
            if cached.get(key) and os.path.exists(os.path.join(choose_dir, cached[key])):
                continue
            try:   # older cache entries: fetch missing extra images
                f = cached["still_file"].replace("_still.webp", suffix)
                fn(path, os.path.join(choose_dir, f))
                cached[key] = f
                made = True
            except Exception as e:  # noqa: BLE001
                cached[key] = None
                errors.append(_short_err(ui, e))
        return {
            "preview": {"filename": cached["preview_file"], "subfolder": subfolder, "type": "temp"},
            "still": {"filename": cached["still_file"], "subfolder": subfolder, "type": "temp"},
            # 115: full video with sound (same hash as the still)
            "video": _video_ref(path, choose_dir, subfolder, cached["still_file"].replace("_still.webp", ".mp4")),
            **{ui: ({"filename": cached[key], "subfolder": subfolder, "type": "temp"} if cached.get(key) else None)
               for key, (_fn, _sfx, ui) in _EXTRAS.items()},
            "flags": cached.get("flags", []),
            "level": cached.get("level", 0),
            "info": cached.get("info", ""),
            "jerk": cached.get("jerk", 0.0),
            "score": cached.get("score", 0.0),
            # 116b2: motion curve (max 64 points, 0..1); old cache entries have none.
            "curve": cached.get("curve", []),
            "errors": errors + ([cached["info"]] if str(cached.get("info", "")).startswith("choose failed") else []),
        }, made
    h = hashlib.md5(sig.encode("utf-8")).hexdigest()[:8]
    preview_file = f"{variant_key}_{h}.webp"
    still_file = f"{variant_key}_{h}_still.webp"
    out_webp = os.path.join(choose_dir, preview_file)
    out_still = os.path.join(choose_dir, still_file)
    extra_files = {key: f"{variant_key}_{h}{sfx}" for key, (_fn, sfx, _ui) in _EXTRAS.items()}
    errors = []
    try:
        res = _review_segment(path, out_webp)
        _make_still(path, out_still)
        for key, (fn, _sfx, ui) in _EXTRAS.items():
            try:
                fn(path, os.path.join(choose_dir, extra_files[key]))
            except Exception as e:  # noqa: BLE001  (extra - preview/checks keep running)
                extra_files[key] = None
                errors.append(_short_err(ui, e))
        jerk = _jerk_metric(path)
    except Exception as e:  # noqa: BLE001
        res = {"flags": [], "level": 0, "info": f"choose failed: {e}"}
        errors.append(f"choose failed: {str(e).strip().splitlines()[-1][:120] if str(e).strip() else type(e).__name__}")
        jerk = 0.0
    level = res["level"]
    score = level * 10 + jerk
    # 116b2: motion curve (cumulative change 0..1, max 64 points) for the
    # frontend; optional - a read failure must not fail the entry.
    curve: list[float] = []
    try:
        from .retime_nodes import _read_rgb, motion_curve
        frames, _w, _h = _read_rgb(path)
        cum = motion_curve(frames)
        if len(cum):
            pts = np.interp(np.linspace(0, len(cum) - 1, min(64, len(cum))),
                            np.arange(len(cum)), cum)
            curve = [round(float(v), 3) for v in pts]
    except Exception:  # noqa: BLE001
        curve = []
    cache[cache_key] = {"sig": sig, "preview_file": preview_file, "still_file": still_file, **extra_files,
                        "flags": res["flags"], "level": level, "info": res["info"],
                        "jerk": jerk, "score": score, "curve": curve}
    return {
        "preview": {"filename": preview_file, "subfolder": subfolder, "type": "temp"},
        "still": {"filename": still_file, "subfolder": subfolder, "type": "temp"},
        # 115: full video with sound (same hash as the still)
        "video": _video_ref(path, choose_dir, subfolder, f"{variant_key}_{h}.mp4"),
        **{ui: ({"filename": extra_files[key], "subfolder": subfolder, "type": "temp"} if extra_files[key] else None)
           for key, (_fn, _sfx, ui) in _EXTRAS.items()},
        "flags": res["flags"],
        "level": level,
        "info": res["info"],
        "jerk": jerk,
        "score": score,
        "curve": curve,
        "errors": errors,
    }, True


def _auto_choose(a_entry: dict, b_entry: dict) -> tuple[str, float, float, str]:
    """Auto choice (Auftrag 61): score = level*10 + jerk, lower is better,
    ties go to A. Returns (winner, a_score, b_score, reason)."""
    a_score = a_entry["score"]
    b_score = b_entry["score"]
    winner = "a" if a_score <= b_score else "b"
    reason = (f"A: level {a_entry['level']}, jerk {a_entry['jerk']:.2f} (score {a_score:.2f}); "
              f"B: level {b_entry['level']}, jerk {b_entry['jerk']:.2f} (score {b_score:.2f})")
    return winner, a_score, b_score, reason


def _is_bad(e: dict) -> bool:
    return int(e.get("level", 0)) >= LEVEL_STRONG or float(e.get("jerk", 0.0)) >= JERK_HARD


def _auto_strong(a_entry: dict, b_entry: dict) -> bool:
    """True only if one variant is clearly bad and the other clearly better."""
    for bad, good in ((a_entry, b_entry), (b_entry, a_entry)):
        if not _is_bad(bad) or _is_bad(good):
            continue
        return True
    if _is_bad(a_entry) and _is_bad(b_entry):
        # both bad: only recommend with a clear margin (one level or 40 % less jerk)
        la, lb = int(a_entry.get("level", 0)), int(b_entry.get("level", 0))
        ja, jb = float(a_entry.get("jerk", 0.0)), float(b_entry.get("jerk", 0.0))
        return abs(la - lb) >= 1 or min(ja, jb) < 0.6 * max(ja, jb)
    return False


def _parse_choices(choices: str, n: int) -> list[str]:
    """Parse the choices string ('auto,c,auto') into a list of 'a'-'d'/'auto'
    per segment. Missing / invalid entries become 'auto'."""
    parts = [p.strip().lower() for p in str(choices or "").split(",")]
    result = []
    for i in range(n):
        if i < len(parts) and parts[i] in ("a", "b", "c", "d"):
            result.append(parts[i])
        else:
            result.append("auto")
    return result


def _auto_rank(scores: dict) -> tuple[str, str | None]:
    """(best, second) letter: lowest score wins, ties to the earlier letter (dict insertion order)."""
    ranked = sorted(scores.items(), key=lambda kv: float(kv[1]))
    best = ranked[0][0]
    second = ranked[1][0] if len(ranked) > 1 else None
    return best, second


def _output_used(prompt, node_id, slot: int) -> bool:
    """True if some node in the queued prompt takes output `slot` of node `node_id` (links are [id, slot])."""
    if not isinstance(prompt, dict):
        return False
    for n in prompt.values():
        for v in (n.get("inputs") or {}).values() if isinstance(n, dict) else ():
            if isinstance(v, list) and len(v) == 2 and str(v[0]) == str(node_id) and v[1] == slot:
                return True
    return False


class InfiniteMovieChooser(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="InfiniteMovieChooser",
            display_name="Cut · Infinite Movie",
            search_aliases=["infinite movie", "infinite_movie", "cut", "choose", "chooser", "variant", "variants"],
            category="Infinite Movie/2 Render",
            description="Variants builder (Auftrag 61, 151: up to A-D): for each transition, shows the variants "
                        "side by side with a comparison tile. An algorithm pre-selects the better variant (CUT/FLICKER/"
                        "PARTICLES level + jerk metric); the user can override per transition. 116b2: the "
                        "chosen segments are concatenated into the final film (with audio) and written to the "
                        "output folder - Even Motion is no longer needed. The sync pipe carries the chosen "
                        "segments + film_path.",
            is_output_node=True,
            inputs=[
                SYNC.Input("sync", display_name="sync",
                           tooltip="Pipe with all shots (segment paths, folder, name, fps, loop, variants) "
                                   "from Infinite Movie · Director."),
                io.String.Input("choices", advanced=True, default="",
                                tooltip="Hidden (written by the frontend): per-transition choice, e.g. 'auto,c,auto' "
                                        "('a'-'d' overrides the automatic choice)."),
                io.Combo.Input("variants", options=["1", "2", "3", "4"], default="1", optional=True,
                               tooltip="Variants per shot (A, B, C, D) - synced with the Director."),
            ],
            outputs=[
                # 116b2: Cut assembles the film itself (model: retime_nodes
                # InfiniteMovieAssemble); Even Motion is no longer needed.
                # 2026-11-13 (user: "sync immer nach ganz oben"): sync, settings first, then the film outputs.
                SYNC.Output("sync", display_name="sync",
                             tooltip="Pipe with the chosen segment paths (segments replaced, variants preserved) "
                                     "and film_path (116b2)."),
                io.String.Output("video_path",
                                 tooltip="Path to the assembled film (the chosen shots concatenated, "
                                         "VHS-compatible). Same as the film written to the output folder."),
                io.Image.Output("last_frame",
                                tooltip="The last frame of the finished film as IMAGE - connect it to the "
                                        "Director's image input to continue the film from where it ends."),
                io.Image.Output("first_frame",
                                tooltip="The first frame of the finished film as IMAGE - e.g. to render a lead-in "
                                        "that ends where the film starts, or to loop a follow-up back to the start."),
                io.Image.Output("images",
                                tooltip="All frames of the finished film as IMAGE batch - e.g. into VHS Video Combine "
                                        "(with frame_rate). Only read when this output is connected: a long film "
                                        "needs a lot of RAM (about 4 bytes per pixel per frame)."),
                io.Float.Output("frame_rate", tooltip="Frames per second of the finished film (for VHS Video Combine)."),
            ],
            hidden=[io.Hidden.unique_id, io.Hidden.prompt, io.Hidden.extra_pnginfo],
        )

    @classmethod
    def execute(cls, sync, choices="", variants="1"):
        if sync is None:
            raise ValueError("InfiniteMovieChooser: sync pipe required")
        # 2026-11-13: the settings travel inside sync (from the Director)
        settings = sync.get("settings")
        segments = list(sync.get("segments", []))
        variants = sync.get("variants", None)
        has_variants = variants is not None and len(variants) == len(segments)
        n = len(segments)
        if n == 0:
            raise ValueError("InfiniteMovieChooser: no segment paths provided")
        choice_list = _parse_choices(choices, n)
        unique_id = None
        try:
            unique_id = str(cls.hidden.unique_id)
        except AttributeError:
            unique_id = "choose"
        import folder_paths
        temp_root = folder_paths.get_temp_directory()
        subfolder = os.path.join("infinite_movie_choose", unique_id)
        choose_dir = os.path.join(temp_root, subfolder)
        os.makedirs(choose_dir, exist_ok=True)
        cache_file = os.path.join(choose_dir, "cache.json")
        try:
            cache = json.loads(open(cache_file, encoding="utf-8").read()) if os.path.exists(cache_file) else {}
        except Exception:  # noqa: BLE001
            cache = {}
        entries: list[dict] = []
        chosen_segments: list[str] = []
        changed = False
        films = list(sync.get("films") or range(n))   # film id per segment (storyboard row; cut rows have none)
        for i in range(n):
            number = int(films[i]) + 1 if i < len(films) else i + 1   # = the Director's film number, seeds follow it
            a_path = str(segments[i])
            # 151: up to four variants per film (A always present; B/C/D only when the Director rendered them)
            nv = len(variants[i]) if has_variants else 1
            letters = list("abcd"[:nv])
            vpaths = [str(p) for p in variants[i]] if has_variants else [a_path]
            ventry: dict[str, dict] = {}
            for letter in letters:
                e, ch = _variant_entry(vpaths["abcd".index(letter)], choose_dir, subfolder,
                                       letter, cache, f"{i}_{letter}")
                changed = changed or ch
                ventry[letter] = e
            scores = {L: ventry[L]["score"] for L in letters}
            a_score, b_score = scores.get("a"), scores.get("b")
            if nv >= 2:
                best, second = _auto_rank(scores)
                strong = _auto_strong(ventry[best], ventry[second])
                reason = "; ".join(
                    f"{L.upper()}: level {ventry[L]['level']}, jerk {ventry[L]['jerk']:.2f} (score {scores[L]:.2f})"
                    for L in letters)
                if not strong:
                    auto_winner, reason = "a", "no clear difference – your choice. " + reason
                else:
                    auto_winner = best
            else:
                strong = False
                auto_winner = "a"
                reason = ""
            # a choice for a letter that does not (anymore) exist falls back to the auto choice
            chosen = choice_list[i] if choice_list[i] in letters else auto_winner
            chosen_path = vpaths["abcd".index(chosen)]
            chosen_segments.append(chosen_path)
            print(f"[InfiniteMovieChooser] shot {number}: chosen={chosen} auto={auto_winner} "
                  f"score_a={a_score} score_b={b_score} {reason}".rstrip())
            entries.append({
                "index": i,
                "number": number,
                "has_variants": nv > 1,
                "a": ventry.get("a"),
                "b": ventry.get("b"),
                "c": ventry.get("c"),
                "d": ventry.get("d"),
                "letters": letters,
                "scores": scores,
                "auto": auto_winner,
                "auto_reason": reason,
                "auto_strong": strong,
                "score_a": a_score,
                "score_b": b_score,
                "chosen": chosen,
            })
        # 78: seam per shot: last frame of shot i vs first frame of
        # shot i+1 (with loop: last -> first). Same downscaling/difference
        # as _jerk_metric; threshold JERK_HARD. Measured on the chosen segments.
        loop = bool(sync.get("loop", False))
        cuts = {int(k) for k in sync.get("hard_cuts") or []}
        for i in range(n):
            entries[i]["cut"] = i in cuts   # hard cut to the next film (storyboard cut), no seam to measure
            if i in cuts:
                nxt = None
            elif i + 1 < n:
                nxt = i + 1
            elif loop:
                nxt = 0
            else:
                nxt = None
            if nxt is None:
                entries[i]["seam"] = 0.0
                entries[i]["seam_bad"] = False
                entries[i]["seam_next"] = None
                continue
            seam = _seam_metric(chosen_segments[i], chosen_segments[nxt])
            entries[i]["seam"] = seam
            entries[i]["seam_bad"] = seam >= JERK_HARD
            entries[i]["seam_next"] = entries[nxt]["number"]   # film number of the neighbor (loop: the first)
        if changed:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(cache, f)
        # 116b2: assemble the film from the chosen segments (model: retime_nodes
        # InfiniteMovieAssemble). Settings › output_folder wins over save_folder.
        from .media import _concat_segments, _has_audio_stream
        from .retime_nodes import first_frame, last_frame
        from .settings_nodes import film_folder
        of = str(get_setting(settings, "output_folder") or "").strip()
        folder = film_folder(settings) if of else str(sync.get("save_folder", ""))
        sn = str(sync.get("save_name", "film"))
        free_vram = bool(get_setting(settings, "free_vram"))
        free_ram = bool(get_setting(settings, "free_ram"))
        meta = {}
        _hidden_prompt = getattr(getattr(cls, "hidden", None), "prompt", None)
        if _hidden_prompt is not None:
            meta["prompt"] = _hidden_prompt
        _hidden_pnginfo = getattr(getattr(cls, "hidden", None), "extra_pnginfo", None)
        if isinstance(_hidden_pnginfo, dict):
            meta.update(_hidden_pnginfo)
        film_path = ""
        last = None
        first = None
        film_ref = None
        _total, _fps = 0, 0.0
        ui = {"infinite_movie_choose": entries}
        try:
            film_path, _check, _total, _fps = _concat_segments(
                chosen_segments, folder, sn, loop,
                free_vram, free_ram, metadata=meta or None,
                audio=bool(get_setting(settings, "audio")))
            last = last_frame(film_path)
            first = first_frame(film_path)
            film_ref = _video_ref(film_path, choose_dir, subfolder, os.path.basename(film_path))
            # Film-done notice in the frontend (user 2026-11-13: "status message when the film is done, clearly").
            ui["film_info"] = [{"path": film_path, "name": os.path.basename(film_path),
                                "seconds": round(_total / _fps, 1) if _fps else 0.0,
                                "shots": len(chosen_segments), "audio": _has_audio_stream(film_path)}]
        except Exception as e:  # noqa: BLE001 - tiles stay visible; film reported in ui
            film_path = ""
            last = None
            first = None
            film_ref = None
            # 116c1: film error visible in the viewer (display: 116c2)
            ui["film_error"] = [str(e)]
            print(f"[InfiniteMovieChooser] film not written: {e}")
        # 116b2: raw copies of the chosen shots (film order), Settings › raw.
        if get_setting(settings, "raw"):
            try:
                raw_dir = os.path.join(folder, "raw")
                os.makedirs(raw_dir, exist_ok=True)
                for i, p in enumerate(chosen_segments, start=1):
                    if os.path.exists(p):
                        shutil.copy2(p, os.path.join(raw_dir, f"{sn}_shot{i:02d}.mp4"))
            except Exception as e:  # noqa: BLE001
                print(f"[InfiniteMovieChooser] raw copies failed: {e}")
        # 116c1: viewer data (heatmap, frames, particles) per chosen shot -
        # the analysis moved from Even Motion to Cut (display: 116c2). Same
        # _viz_shot data as retime_nodes, but for the rendered shots (all
        # frames, no re-selection). Cached per file signature in
        # choose_dir/viz/<key>/viz.json; a failing shot is logged and skipped,
        # Cut keeps running.
        fps = float(sync.get("fps") or 24.0)
        viz_shots: list[dict] = []
        for i, path in enumerate(chosen_segments):
            try:
                sig = _segment_sig(path)
                key = hashlib.sha1(f"{path}|{sig}".encode("utf-8")).hexdigest()[:12]
                vdir = os.path.join(choose_dir, "viz", key)
                vfile = os.path.join(vdir, "viz.json")
                if os.path.exists(vfile):
                    with open(vfile, encoding="utf-8") as f:
                        d = json.load(f)
                else:
                    os.makedirs(vdir, exist_ok=True)
                    from .retime_nodes import _read_rgb, _viz_shot
                    frames, _, _ = _read_rgb(path)
                    d = _viz_shot(frames, np.arange(len(frames)), 0, vdir, fps)
                    d["seg"] = i + 1
                    d["subfolder"] = (subfolder + "/viz/" + key).replace(os.sep, "/")
                    with open(vfile, "w", encoding="utf-8") as f:
                        json.dump(d, f, separators=(",", ":"))
                d["cut"] = i in cuts   # not cached: the board may mark the same shot differently
                viz_shots.append(d)
            except Exception as e:  # noqa: BLE001
                print(f"[InfiniteMovieChooser] viz shot {i + 1} skipped: {e}")
        out_sync = dict(sync)
        out_sync["segments"] = chosen_segments
        out_sync["film_path"] = film_path
        if film_ref is not None:
            ui["film"] = [film_ref]
        # 116c1: viewer data for the frontend (display: 116c2)
        ui["im_viz"] = [{"shots": viz_shots, "timeline": None,
                         "subfolder": subfolder.replace(os.sep, "/")}]
        images = None
        if film_path and _output_used(getattr(getattr(cls, "hidden", None), "prompt", None), unique_id, 4):
            try:
                from .media import film_frames
                images = film_frames(film_path, int(_total or 0), disk_dir=choose_dir)
            except Exception as e:  # noqa: BLE001
                from .media import warn_ui
                warn_ui(str(e) if isinstance(e, MemoryError) else f"images output: {e}")   # the film itself is fine
                print(f"[InfiniteMovieChooser] images output failed: {e}")
        return io.NodeOutput(out_sync, film_path, last, first, images, float(_fps or fps), ui=ui)


REVIEW_NODE_LIST = [InfiniteMovieChooser]
