"""Infinite Movie - frame metrics and ffmpeg helpers (extracted from review_nodes.py, 2026-11-20).

Grayscale analysis (96x120, frames chunk by chunk, never as an IMAGE batch)
for the Cut node (InfiniteMovieChooser): the three cheap quality checks
(CUT / FLICKER / PARTICLES), the jerk and seam metrics, and the preview
images (animated WebP, still, contact sheet, last frame).

review_nodes.py re-exports everything from this module, so existing access
via review_nodes.<name> keeps working.
"""
from __future__ import annotations

import os
import subprocess

import cv2
import numpy as np

from .media import _count_frames, _ffmpeg, _motion_check, _no_window, _run_ffmpeg_to

# ---------------------------------------------------------------------------
# Particle detection (moved from ghost_nodes.py, 75)
# ---------------------------------------------------------------------------
HP_SIGMA = 3.0      # high-pass radius
BLOB_T = 10         # minimum contrast (gray value) of a particle
AREA_MIN, AREA_MAX = 2, 60
SMOOTH_T = 6.0      # max. local std in the median frame for "smooth" (sky)
MATCH_R = 14.0      # px, max. jump per frame
STILL_PX = 2.5      # total-path threshold for "stationary"


def _sky_mask(gray: np.ndarray) -> np.ndarray:
    med = np.median(gray, axis=0).astype(np.float32)
    mu = cv2.blur(med, (15, 15))
    var = cv2.blur(med * med, (15, 15)) - mu * mu
    m = (np.sqrt(np.maximum(var, 0)) < SMOOTH_T).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    _, lab = cv2.connectedComponents(m, 8)
    top = set(np.unique(lab[0, :])) - {0}
    m = np.isin(lab, list(top)).astype(np.uint8)
    return cv2.erode(m, np.ones((9, 9), np.uint8))


def _detect(frame: np.ndarray, mask: np.ndarray) -> np.ndarray:
    f = frame.astype(np.float32)
    hp = np.abs(f - cv2.GaussianBlur(f, (0, 0), HP_SIGMA))
    bw = ((hp > BLOB_T) & (mask > 0)).astype(np.uint8)
    n, _, stats, cent = cv2.connectedComponentsWithStats(bw, 8)
    keep = [cent[i] for i in range(1, n) if AREA_MIN <= stats[i, cv2.CC_STAT_AREA] <= AREA_MAX]
    return np.array(keep, np.float32).reshape(-1, 2)


def _track(dets: list[np.ndarray]) -> list[list[tuple[int, float, float]]]:
    tracks: list[list[tuple[int, float, float]]] = []
    active: list[int] = []
    for t, pts in enumerate(dets):
        used = np.zeros(len(pts), bool)
        nxt = []
        for ti in active:
            if len(pts) == 0:
                continue
            _, x, y = tracks[ti][-1]
            d = np.hypot(pts[:, 0] - x, pts[:, 1] - y)
            d[used] = 1e9
            j = int(np.argmin(d))
            if d[j] <= MATCH_R:
                used[j] = True
                tracks[ti].append((t, float(pts[j, 0]), float(pts[j, 1])))
                nxt.append(ti)
        for j in np.where(~used)[0]:
            tracks.append([(t, float(pts[j, 0]), float(pts[j, 1]))])
            nxt.append(len(tracks) - 1)
        active = nxt
    return tracks


def _is_still(t) -> bool:
    path = sum(np.hypot(t[i][1] - t[i - 1][1], t[i][2] - t[i - 1][2]) for i in range(1, len(t)))
    net = np.hypot(t[-1][1] - t[0][1], t[-1][2] - t[0][2])
    return path < STILL_PX * 2 and net < STILL_PX

# ---------------------------------------------------------------------------
# Thresholds (constants at the top of the file, Auftrag 31)
# ---------------------------------------------------------------------------
# CUT: largest step >= 35 % of the start->end change AND > 8
# (same rule as InfiniteMovieAssemble-`check`, _motion_check reused).
CUT_SHARE_MIN = 0.35
CUT_STEP_MIN = 8.0
# FLICKER: mean brightness per frame L[t] (0-255), d = diff(L),
# sign changes of d with |d| > 1.5 in both neighboring steps;
# FLICKER if count >= 3.
FLICKER_DELTA_MIN = 1.5
FLICKER_COUNT_MIN = 3
# PARTICLES: particle detection (ghost_nodes) on every 2nd frame;
# PARTICLES if >= 5 stationary particle tracks with length >= 6.
PARTICLES_TRACKS_MIN = 5
PARTICLES_LEN_MIN = 6
# Suspicion level (level 0-3) per check:
#   CUT:       largest step 35-50 % -> 2, > 50 % -> 3
#   FLICKER:   3-5 changes -> 1, 6-9 -> 2, >= 10 -> 3
#   PARTICLES: 5-9 tracks -> 1, 10-19 -> 2, >= 20 -> 3
#   level = max of the individual levels; >= 2 flags -> at least 2.
GRAY_W, GRAY_H = 96, 120  # small format like _motion_check


def _cut_level(share: float) -> int:
    if share > 0.50:
        return 3
    if share >= CUT_SHARE_MIN:
        return 2
    return 0


def _flicker_level(count: int) -> int:
    if count >= 10:
        return 3
    if count >= 6:
        return 2
    if count >= FLICKER_COUNT_MIN:
        return 1
    return 0


def _particles_level(tracks: int) -> int:
    if tracks >= 20:
        return 3
    if tracks >= 10:
        return 2
    if tracks >= PARTICLES_TRACKS_MIN:
        return 1
    return 0


def _read_gray_frames(path: str, every: int = 1) -> np.ndarray:
    """Read every `every`-th frame as gray GRAY_W x GRAY_H, shape (n, H, W) float32.
    Frames chunk by chunk (one ffmpeg call, rawvideo) - never as an IMAGE batch."""
    raw = _ffmpeg_run_gray(path, every)
    a = np.frombuffer(raw, np.uint8)
    n = a.size // (GRAY_W * GRAY_H)
    if n < 1:
        return np.zeros((0, GRAY_H, GRAY_W), np.float32)
    return a[: n * GRAY_W * GRAY_H].reshape(n, GRAY_H, GRAY_W).astype(np.float32)


def _ffmpeg_run_gray(path: str, every: int) -> bytes:
    """ffmpeg: decode, take every `every`-th frame, scale to gray GRAY_W x GRAY_H."""
    sel = f"select=not(mod(n\\,{every}))" if every > 1 else None
    vf = f"{sel},scale={GRAY_W}:{GRAY_H}" if sel else f"scale={GRAY_W}:{GRAY_H}"
    res = subprocess.run(
        [_ffmpeg(), "-v", "error", "-i", path, "-vf", vf,
         "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, **_no_window())
    return res.stdout


def _check_cut(path: str) -> tuple[bool, int, str]:
    """CUT via _motion_check (reused, not copied).
    Returns (is_cut, level, info)."""
    jump, k, total = _motion_check(path)
    share = jump / max(total, 1.0)
    is_cut = jump > CUT_STEP_MIN and share >= CUT_SHARE_MIN
    level = _cut_level(share) if is_cut else 0
    info = f"largest step {share:.0%} of the transition (at frame {k}->{k + 1})"
    return is_cut, level, info


def _check_flicker(frames: np.ndarray) -> tuple[bool, int, str]:
    """FLICKER: mean brightness per frame, sign changes of d with |d|>1.5."""
    if frames.shape[0] < 3:
        return False, 0, "too few frames"
    L = frames.mean(axis=(1, 2))  # (n,) mean brightness per frame
    d = np.diff(L)
    # Sign changes in both neighboring steps: d[i] and d[i+1] have
    # different signs AND both |d| > FLICKER_DELTA_MIN.
    big = np.abs(d) > FLICKER_DELTA_MIN
    changes = 0
    for i in range(len(d) - 1):
        if big[i] and big[i + 1] and d[i] * d[i + 1] < 0:
            changes += 1
    is_flicker = changes >= FLICKER_COUNT_MIN
    level = _flicker_level(changes) if is_flicker else 0
    info = f"{changes} flicker steps (brightness sign changes)"
    return is_flicker, level, info


def _check_particles(frames: np.ndarray) -> tuple[bool, int, str]:
    """PARTICLES: ghost_nodes detection on the (every 2nd frame) frames."""
    if frames.shape[0] < PARTICLES_LEN_MIN:
        return False, 0, "too few frames"
    mask = _sky_mask(frames)
    dets = [_detect(f, mask) for f in frames]
    tracks = _track(dets)
    still = [t for t in tracks if len(t) >= PARTICLES_LEN_MIN and _is_still(t)]
    is_particles = len(still) >= PARTICLES_TRACKS_MIN
    level = _particles_level(len(still)) if is_particles else 0
    info = f"{len(still)} still particles (tracks >= {PARTICLES_LEN_MIN})"
    return is_particles, level, info


def _review_segment(path: str, out_webp: str) -> dict:
    """Preview (WebP) + 3 checks for one segment. Returns the ui-entry."""
    # 1. Preview: animated WebP (160 px, every 2nd frame, 12 fps, infinite loop).
    ff = _ffmpeg()
    cmd = [ff, "-y", "-i", path,
           "-vf", "select=not(mod(n\\,2)),scale=160:-2",
           "-loop", "0", "-c:v", "libwebp", "-quality", "60", out_webp]
    _run_ffmpeg_to(cmd, out_webp)
    # 2. Checks (grayscale 96x120, chunk by chunk). FLICKER needs every
    #    frame (every=1, otherwise the alternation is skipped);
    #    PARTICLES every 2nd frame (as in the docs).
    frames_all = _read_gray_frames(path, every=1)
    frames = frames_all[::2]
    flags: list[str] = []
    levels: list[int] = []
    infos: list[str] = []
    cut, cut_lv, cut_info = _check_cut(path)
    flick, flick_lv, flick_info = _check_flicker(frames)
    part, part_lv, part_info = _check_particles(frames)
    for name, hit, lv, info in (("CUT", cut, cut_lv, cut_info), ("FLICKER", flick, flick_lv, flick_info),
                                ("PARTICLES", part, part_lv, part_info)):
        if hit:
            flags.append(name)
            levels.append(lv)
            infos.append(info)
    level = max(levels) if levels else 0
    if len(flags) >= 2:
        level = max(level, 2)
    return {"flags": flags, "level": level, "info": "; ".join(infos) or "ok"}


def _segment_sig(path: str) -> tuple[int, float]:
    st = os.stat(path)
    return int(st.st_size), st.st_mtime


# 75: InfiniteMovieReview removed (not used by any workflow).
# The helper functions (_check_cut, _check_flicker, _check_particles, _review_segment,
# _segment_sig) remain - they are used by InfiniteMovieChooser.

# ---------------------------------------------------------------------------
# Jerk / seam metrics (Auftrag 61, 78)
# ---------------------------------------------------------------------------


def _jerk_metric(path: str) -> float:
    """Jerk metric (Auftrag 61): grayscale 96x120, d[t] = mean
    absolute difference of neighboring frames, jerk = max(d) / mean(d)."""
    frames = _read_gray_frames(path, every=1)
    n = frames.shape[0]
    if n < 2:
        return 0.0
    d = np.mean(np.abs(np.diff(frames, axis=0)), axis=(1, 2))  # (n-1,)
    m = float(d.mean())
    if m <= 0:
        return 0.0
    return float(d.max() / m)


def _read_frame_gray(path: str, index: int) -> np.ndarray | None:
    """A single frame (0-based) as grayscale GRAY_W x GRAY_H, shape (H, W) float32.
    Via ffmpeg select=eq(n\\,index) - just that one frame, never the whole film as
    an IMAGE batch (AGENTS rule 4)."""
    sel = f"select=eq(n\\,{index}),scale={GRAY_W}:{GRAY_H}"
    res = subprocess.run(
        [_ffmpeg(), "-v", "error", "-i", path, "-vf", sel,
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, **_no_window())
    a = np.frombuffer(res.stdout, np.uint8)
    if a.size < GRAY_W * GRAY_H:
        return None
    return a[: GRAY_W * GRAY_H].reshape(GRAY_H, GRAY_W).astype(np.float32)


def _seam_metric(path_a: str, path_b: str) -> float:
    """Seam metric (78): last frame of path_a vs first frame of path_b.
    Same downscaling (grayscale 96x120) and difference (mean
    absolute difference) as _jerk_metric. Returns the value in gray values (0-255)."""
    if not os.path.exists(path_a) or not os.path.exists(path_b):
        return 0.0
    n_a = _count_frames(path_a)
    n_b = _count_frames(path_b)
    if n_a < 1 or n_b < 1:
        return 0.0
    last_a = _read_frame_gray(path_a, n_a - 1)
    first_b = _read_frame_gray(path_b, 0)
    if last_a is None or first_b is None:
        return 0.0
    return float(np.mean(np.abs(last_a - first_b)))


def _make_still(path: str, out_still: str) -> None:
    """Still image (first frame, 160 px) as WebP - for the live preview
    (only the active column is animated, the others show the still)."""
    ff = _ffmpeg()
    cmd = [ff, "-y", "-i", path,
           "-vf", "scale=160:-2",
           "-frames:v", "1", "-c:v", "libwebp", "-quality", "60", out_still]
    _run_ffmpeg_to(cmd, out_still)


SHEET_GRID = 3          # 2026-11-08 (user: "the sheet must already be in the chooser ... 3x3 as the default")
SHEET_TILE = (240, 240)  # square per tile, image fitted (portrait/landscape, user 2026-11-09) -> sheet 720x720


def sheet_picks(n: int, grid: int = SHEET_GRID) -> list[int]:
    """Evenly distributed grid×grid frame indices (first + last frame always included, no duplicates)."""
    want = min(grid * grid, max(n, 0))
    if want <= 0:
        return []
    if want == 1:
        return [0]
    out = []
    for i in range(want):
        k = round(i * (n - 1) / (want - 1))
        if k not in out:
            out.append(k)
    return out


def _make_sheet(path: str, out_sheet: str, grid: int = SHEET_GRID) -> None:
    """Contact sheet grid×grid (default 3x3) over the whole shot as WebP - shows the course of the
    transition at a glance in the chooser, without playing it."""
    n = _count_frames(path)
    picks = sheet_picks(n, grid)
    if not picks:
        raise RuntimeError(f"no frames in {path}")
    w, h = SHEET_TILE
    sel = "+".join(f"eq(n\\,{k})" for k in picks)
    vf = (f"select={sel},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x121212,"
          f"tile={grid}x{grid}:padding=2:color=0x121212")
    cmd = [_ffmpeg(), "-y", "-i", path, "-vf", vf, "-fps_mode", "passthrough",
           "-frames:v", "1", "-c:v", "libwebp", "-quality", "75", out_sheet]
    _run_ffmpeg_to(cmd, out_sheet)


def _make_last(path: str, out_last: str) -> None:
    """Last frame (160 px) as WebP - for the seam view in the chooser (last image shot k | first image
    shot k+1). Counterpart of _make_still (first frame)."""
    n = _count_frames(path)
    if n < 1:
        raise RuntimeError(f"no frames in {path}")
    cmd = [_ffmpeg(), "-y", "-i", path, "-vf", f"select=eq(n\\,{n - 1}),scale=160:-2", "-fps_mode", "passthrough",
           "-frames:v", "1", "-c:v", "libwebp", "-quality", "60", out_last]
    _run_ffmpeg_to(cmd, out_last)


# ---------------------------------------------------------------------------
# Choice thresholds (75, user 2026-11-03: "recommendation only with strong
# indication (bad hard transitions)")
# ---------------------------------------------------------------------------
JERK_HARD = 7.0        # beyond this a hard jump; real calm LTX shots 1.8-4.8 (2026-11-03), synthetic cut clip in the test only >= 2.5
LEVEL_STRONG = 2       # review level from which an error is obvious (0-3)
