import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fcReviewToast } from "./im_common.js";
import { fcRenderLine, fcRun } from "./im_cut_state.js";
import { imToggleWidget } from "./im_settings.js";
import { imSyncSet, imvSeek, imvShotDur, imvTime } from "./im_sync.js";
import { filmSquare } from "./im_viewer.js";
// ---------------------------------------------------------------------------
// InfiniteMovie.Film (2026-11-03): show the finished film + „Saved: …“ status.
// Before the run: „Waiting for the film…“; while ComfyUI renders: „Rendering…“.
// ---------------------------------------------------------------------------
const FC_FILM_W = 360, FC_FILM_BAR_H = 26;
// user 2026-11-15: the video box = node width - 20 in the film's format (im_viewer filmAspect), no longer square.
const fcFilmSide = (node) => filmSquare(node, FC_FILM_W);
// Film or a single shot (sent by Cut's ▶ play) – only offered when the node hangs on Cut (user 2026-11-13).
const fcFilmSource = (node) => (node.properties?.im_source === "shot" && node._fc_shot) ? "shot" : "film";
const fcLinkOrigin = (node, name) => {
  const i = node.inputs?.find((x) => x.name === name);
  const l = i?.link != null ? (node.graph?.links?.[i.link] ?? node.graph?.links?.get?.(i.link)) : null;
  return l ? node.graph.getNodeById(l.origin_id) : null;
};
const fcFromCut = (node) => {
  const o = fcLinkOrigin(node, "video_path");
  return (o?.comfyClass || o?.type) === "InfiniteMovieChooser";
};
const FC_FILM_TL_H = 16;
const FC_FILM_TL_COLORS = ["#1f6feb", "#8957e5", "#2ea043", "#d29922"];
// Shot analysis for the timeline: the node's own, else the one of the Cut feeding it.
const fcFilmViz = (node) => node.properties?.im_viz || fcLinkOrigin(node, "video_path")?.properties?.im_viz || null;
// Timeline under the video: one numbered band per shot, width = shot length; click jumps the film there.
function fcFilmTimeline(node) {
  const tl = node._fc_film_tl, shots = fcFilmViz(node)?.shots || [];
  const durs = shots.map(imvShotDur), total = durs.reduce((a, b) => a + b, 0);
  tl.style.visibility = total > 0 ? "visible" : "hidden";
  const sig = durs.map((d, i) => d.toFixed(3) + (shots[i].cut ? "c" : "")).join(",");
  if (tl.dataset.sig === sig) return;
  tl.dataset.sig = sig;
  node._fc_film_tl_total = total;
  let start = 0;
  const bands = shots.map((sh, i) => {
    const b = document.createElement("div"), t0 = start;
    start += durs[i];
    b.className = "fc-film-band";
    b.dataset.t = String(t0);
    b.textContent = String(sh.seg);
    b.title = `Shot ${sh.seg} · ${t0.toFixed(1)} s${sh.cut ? " · ✂ hard cut after it" : ""} · click: play the film from here`;
    b.style.cssText = `flex:${durs[i] || 0.001} 1 0;min-width:0;overflow:hidden;background:${FC_FILM_TL_COLORS[i % FC_FILM_TL_COLORS.length]};` +
      "color:#fff;font:10px sans-serif;line-height:16px;text-align:center;cursor:pointer;opacity:0.8;" +
      (sh.cut ? "box-shadow:inset -3px 0 #000;" : "");   // black edge = hard cut to the next shot
    b.addEventListener("click", () => {
      const v = node._fc_film_video, before = v.getAttribute("src");
      imSyncSet("film", null);   // a single shot is showing -> back to the whole film first
      if (fcFromCut(node)) { node.properties.im_source = "film"; fcFilmRender(node); }
      if (v.getAttribute("src") === before && v.readyState >= 1) imvSeek(t0);
      else v.addEventListener("loadedmetadata", () => imvSeek(t0), { once: true });
    });
    return b;
  });
  tl.replaceChildren(...bands, node._fc_film_mark);
}
// 2026-11-13 (user: "the node looks stupid"): only what is needed – fps only with images, file only without a link.
function fcFilmWidgets(node) {
  const hide = (name, show) => {
    const w = node.widgets?.find((x) => x.name === name);
    if (!w || w.hidden === !show) return;
    imToggleWidget(w, show);
  };
  const linked = (n) => node.inputs?.find((x) => x.name === n)?.link != null;
  hide("fps", linked("images"));
  hide("file", !linked("video") && !linked("images") && !linked("video_path"));
}
// 79: current film = the newest entry of im_recent (survives reload) or _fc_film_info.
function fcFilmCurrentInfo(node) {
  if (node._fc_film_info === false) return null;   // cleared by a new shot run: no old film until the next one
  return node._fc_film_info || node.properties?.im_recent?.[0] || null;
}
const fcShortStatus = (info) => String(info?.status || "").replace(/^(Saved|Preview):\s*/, "").replace(/^[^·]*[\\/]/, "");
export function fcFilmRender(node) {
  let el = node._fc_film_el;
  if (!el) {
    el = document.createElement("div");
    el.style.cssText = "width:100%;height:100%;box-sizing:border-box;display:flex;flex-direction:column;gap:4px;";
    const video = document.createElement("video");
    video.loop = true; video.muted = true; video.autoplay = true; video.controls = true; video.playsInline = true;
    // user 2026-11-13 ("don't fix the height of the preview, min square"): the video fills the node height; the square
    // (side = width) is only the minimum, set by getMinHeight below. object-fit:contain fits portrait and landscape.
    video.style.cssText = "width:100%;flex:1 1 auto;min-height:0;object-fit:contain;background:#111;border-radius:3px;";
    // one line under the video: 📂 · status · (Film | Shot when on Cut)
    const bar = document.createElement("div");
    bar.style.cssText = `height:${FC_FILM_BAR_H}px;flex:none;display:flex;align-items:center;gap:6px;font:12px sans-serif;`;
    const btnCss = "height:22px;padding:0 8px;font:12px sans-serif;border-radius:3px;border:1px solid #555;background:#333;color:#ddd;cursor:pointer;flex:none;";
    const open = document.createElement("button");
    open.textContent = "📂"; open.title = "Open the folder of this film";
    open.style.cssText = btnCss;
    open.addEventListener("click", async () => {
      const p = fcFilmCurrentInfo(node)?.path;
      if (!p) return;
      try {
        const r = await api.fetchApi("/infinite_movie/open_folder", { method: "POST", body: JSON.stringify({ path: p }) });
        if (r.status === 403) fcReviewToast("Open folder: the server does not know this film (file moved or deleted?) - run the node again");
        else if (!r.ok) fcReviewToast("Open folder failed");
      } catch (e) { fcReviewToast("Open folder failed"); }
    });
    const status = document.createElement("div");
    status.style.cssText = "flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
    const srcBtns = {};
    const srcBox = document.createElement("div");
    srcBox.style.cssText = "display:flex;gap:2px;flex:none;";
    for (const [key, label] of [["film", "Film"], ["shot", "Shot"]]) {
      const b = document.createElement("button");
      b.textContent = label;
      b.style.cssText = btnCss;
      b.title = key === "film" ? "Show the whole film" : "Show the shot chosen with ▶ play in Cut";
      b.addEventListener("click", () => { node.properties = node.properties || {}; node.properties.im_source = key; fcFilmRender(node); });
      srcBtns[key] = b; srcBox.appendChild(b);
    }
    bar.appendChild(open); bar.appendChild(status); bar.appendChild(srcBox);
    const tl = document.createElement("div");
    tl.style.cssText = `height:${FC_FILM_TL_H}px;flex:none;display:flex;gap:1px;position:relative;border-radius:3px;overflow:hidden;`;
    const mark = document.createElement("div");   // play position on the timeline
    mark.style.cssText = "position:absolute;top:0;bottom:0;width:2px;background:#fff;left:0;pointer-events:none;display:none;";
    node._fc_film_tl = tl; node._fc_film_mark = mark;
    el.appendChild(video); el.appendChild(tl); el.appendChild(bar);
    node._fc_film_src_btns = srcBtns; node._fc_film_src_box = srcBox; node._fc_film_open = open;
    node.addDOMWidget("fc_film", "div", el, {
      serialize: false,
      getMinHeight: () => {
        const side = fcFilmSide(node);
        video.style.maxHeight = `${side}px`;   // exactly the film's box - extra node height stays below, no bars
        return (node._imv?.hostH?.() || 0) + side + FC_FILM_TL_H + FC_FILM_BAR_H + 8 + 8;
      },
    }).serialize = false;   // the option alone does not keep it out of widgets_values
    node._fc_film_el = el; node._fc_film_video = video; node._fc_film_status = status;
    // While the video plays, report its time every frame (im_sync.js "imv-time"); a seek reports once.
    const tick = () => {
      if (video.paused || !video.isConnected) { node._fc_film_raf = 0; return; }
      imvTime(video.currentTime, node.id);
      const total = node._fc_film_tl_total, whole = fcFilmSource(node) === "film" || !fcFromCut(node);
      mark.style.display = total > 0 && whole ? "" : "none";
      if (total > 0 && whole) mark.style.left = `${Math.min(100, (video.currentTime / total) * 100)}%`;
      node._fc_film_raf = requestAnimationFrame(tick);
    };
    video.addEventListener("play", () => { if (!node._fc_film_raf) node._fc_film_raf = requestAnimationFrame(tick); });
    video.addEventListener("seeked", () => imvTime(video.currentTime, node.id));
    // The film's real format (user 2026-11-15: "perfect aspect ratio"): the box follows it, no black bars
    video.addEventListener("loadedmetadata", () => {
      if (!video.videoWidth || !video.videoHeight) return;
      const ar = video.videoWidth / video.videoHeight, old = Number(node.properties?.im_ar);
      if (old > 0 && Math.abs(old - ar) < 0.01) return;
      (node.properties ||= {}).im_ar = ar;
      node.setSize([node.size[0], node.computeSize()[1]]);
      node.setDirtyCanvas?.(true, true);
    });
  }
  fcFilmWidgets(node);
  fcFilmTimeline(node);
  const info = fcFilmCurrentInfo(node);
  const v = node._fc_film_video, s = node._fc_film_status;
  const onCut = fcFromCut(node);
  const src = onCut ? fcFilmSource(node) : "film";
  node._fc_film_src_box.style.display = onCut ? "flex" : "none";
  for (const [key, b] of Object.entries(node._fc_film_src_btns || {})) {
    const on = key === src, can = key === "film" || !!node._fc_shot;
    b.style.background = on ? "#2ea043" : "#333"; b.style.borderColor = on ? "#2ea043" : "#555"; b.style.color = on ? "#fff" : "#ddd";
    b.disabled = !can; b.style.opacity = can ? "1" : "0.35";
  }
  // 2026-11-05: say WHO is running; the last film stays visible and operable.
  const runNode = fcRun.running ? (fcRun.node || "queued") : "";
  const filmRuns = /film|assemble/i.test(runNode);
  let txt, col = "#aaa";
  if (src === "shot") { txt = `▶ ${node._fc_shot.title} (from Cut)`; col = "#fff"; }
  else if (fcRun.running && filmRuns) { txt = "⏳ Building film…"; col = "#4fc3f7"; }
  else if (fcRun.running) { txt = fcRenderLine()?.text || "⏳ Rendering…"; col = "#39ff14"; }
  else if (!info) txt = "No film yet – Run, then RENDER VIDEO";
  else if (!info.exists) { txt = info.status; col = "#e3b341"; }
  else { txt = "✓ " + fcShortStatus(info) + (info.view ? "" : " (outside ComfyUI output – no preview)"); col = "#7ee787"; }
  s.textContent = txt; s.style.color = col; s.title = info?.status || txt;
  const canOpen = !!info?.exists;
  node._fc_film_open.disabled = !canOpen;
  node._fc_film_open.style.opacity = canOpen ? "1" : "0.35";
  if (src === "shot") {
    if (v.getAttribute("src") !== node._fc_shot.url) { v.setAttribute("src", node._fc_shot.url); v.muted = false; v.play?.().catch(() => {}); }
  } else if (info?.view) {
    const q = new URLSearchParams({ ...info.view, t: info.saved_at || "" });
    const url = api.apiURL(`/view?${q}`);
    if (v.getAttribute("src") !== url) { v.setAttribute("src", url); v.play?.().catch(() => {}); }
  } else if (v.getAttribute("src")) { v.removeAttribute("src"); v.load(); }
  // Player at least square: grow to the minimum, never shrink a taller node (the auto layout stretches it).
  const need = [Math.max(node.size[0], FC_FILM_W + 20), Math.max(node.size[1], node.computeSize()[1])];
  if (Math.abs(node.size[0] - need[0]) > 1 || Math.abs(node.size[1] - need[1]) > 1) node.setSize(need);
  node.setDirtyCanvas(true, true);
}
// Show a newly built film (own run, or the film Cut built); the last 3 stay in properties.im_recent (survive reload).
export function fcFilmShowFilm(node, info) {
  node._fc_film_info = info;
  if (info?.exists) {
    node.properties = node.properties || {};
    const recent = (node.properties.im_recent || []).slice();
    recent.unshift(info);
    while (recent.length > 3) recent.pop();
    node.properties.im_recent = recent;
    node.properties.im_source = "film";   // a new film was built: show it (not the last single shot)
  }
  fcFilmRender(node);
}
// Cut's ▶ play: show one shot in this Film node and switch it to "Single shot" (called from im_cut_state.js).
export function fcFilmShowShot(node, shot) {
  node._fc_shot = shot;
  node.properties = node.properties || {};
  node.properties.im_source = "shot";
  fcFilmRender(node);
}

// Active output nodes (output_node) behind the start nodes, without director/Choose (they only render with Run).
export function fcDownstreamOutputs(startIds) {
  const g = app.graph;
  if (!g) return [];
  const linkOf = (id) => g.links?.[id] ?? g.links?.get?.(id);
  const seen = new Set(startIds.map(String)), queue = [...seen], out = [];
  while (queue.length) {
    const n = g.getNodeById(queue.shift());
    for (const o of n?.outputs || []) for (const lid of o.links || []) {
      const t = linkOf(lid)?.target_id;
      if (t == null || seen.has(String(t))) continue;
      seen.add(String(t));
      const tn = g.getNodeById(t);
      if (!tn || (tn.mode ?? 0) !== 0) continue;
      if (tn.comfyClass === "InfiniteMovieRender" || tn.comfyClass === "InfiniteMovieChooser") continue;
      queue.push(String(t));
      if (tn.constructor?.nodeData?.output_node) out.push(String(t));
    }
  }
  return out;
}


function fcFilmRefreshAll() { for (const n of (app.graph?._nodes || [])) if (n.comfyClass === "InfiniteMovieFilm") fcFilmRender(n); }
api.addEventListener("status", fcFilmRefreshAll);
setInterval(() => { if (fcRun.running) fcFilmRefreshAll(); }, 1000);   // render countdown in the status line
api.addEventListener("executing", () => setTimeout(fcFilmRefreshAll, 0));   // update the running node
// Sync bus (im_sync.js): "imv-seek" jumps the video to t; "imv-src" switches Film|Shot,
// only for nodes fed by the Cut (fcFromCut) - other Film nodes keep their own source.
window.addEventListener("imv-seek", (e) => {
  const t = e.detail?.t;
  if (t == null) return;
  for (const n of (app.graph?._nodes || [])) {
    if (n.comfyClass !== "InfiniteMovieFilm") continue;
    const v = n._fc_film_video;
    if (v) v.currentTime = t;
  }
});
window.addEventListener("imv-src", (e) => {
  const src = e.detail?.src;
  for (const n of (app.graph?._nodes || [])) {
    if (n.comfyClass !== "InfiniteMovieFilm" || !fcFromCut(n)) continue;
    n.properties = n.properties || {};
    n.properties.im_source = src === "seg" ? "shot" : "film";   // the existing Film|Shot switch
    fcFilmRender(n);
  }
});
app.registerExtension({
  name: "InfiniteMovie.Film",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "InfiniteMovieFilm") return;
    const origCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function (...args) {
      const r = origCreated ? origCreated.apply(this, args) : undefined;
      this.properties = this.properties || {};
      if (!this.properties.im_recent) this.properties.im_recent = [];
      // 79: after page reload _fc_film_info is gone (ad-hoc), but im_recent survives (serialized).
      if (this.properties.im_recent.length > 0) this._fc_film_info = this.properties.im_recent[0];
      setTimeout(() => fcFilmRender(this), 0);
      return r;
    };
    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      origExecuted?.apply(this, arguments);
      fcFilmShowFilm(this, (message && message.infinite_movie_film && message.infinite_movie_film[0]) || null);
    };
    // 2026-11-13: fps/file and the Film|Shot switch follow the connections
    const origConn = nodeType.prototype.onConnectionsChange;
    nodeType.prototype.onConnectionsChange = function (...args) {
      const r = origConn?.apply(this, args);
      if (this._fc_film_el) setTimeout(() => fcFilmRender(this), 0);
      return r;
    };
    // 2026-11-13: a saved/created value outside the list ("" after a node swap) fails validation
    // ("The value  for Video Preview's file is not available") -> back to "(none)" on load.
    const origConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function (...args) {
      const r = origConfigure?.apply(this, args);
      const w = this.widgets?.find((x) => x.name === "file");
      const vals = w?.options?.values;
      if (w && Array.isArray(vals) && vals.length && !vals.includes(w.value)) w.value = vals.includes("(none)") ? "(none)" : vals[0];
      return r;
    };
  },
});

// 2026-11-09 (user: „pos prompt always green. make the coloring logical“): fixed color by task for the own
// nodes, also for newly created ones (e.g. automatically generated Auto Prompts). LiteGraph default palette:
// green = positive prompt, cyan = engine interface. Saved colors (workflow) win.
export const IM_ROLE_COLORS = {
  InfiniteMovieAutoPrompt: ["#232", "#353"],
  InfiniteMovieStyle: ["#232", "#353"],
  InfiniteStoryEngineStart: ["#233", "#355"],
  InfiniteStoryEngineResult: ["#233", "#355"],
};
