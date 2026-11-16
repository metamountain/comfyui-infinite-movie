// Artist board UI (task 179): the storyboard plan of the connected Writer node (InfiniteMovieWriter,
// the JSON widget `plan` - one source of truth) as a board: toolbar ("RENDER n" = the variants with an
// empty file across cast + scenes, queues the full graph like the Director; "📂 Export" = POST
// /infinite_movie/artist/export with the settings output folder), a cast row (tile per figure/place/object,
// H 100) and one row per scene: image tile (H 120, the picked variant) + the variant columns
// (im_sb_variants.js, click = pick) + the prompt box of the SAME height (the image prompt or the edit
// field, editable, blur -> plan.edit). Hover bar per tile (gray): ↻ new variant (same prompt, new seed),
// ✎ edit instruction (scene: -> edit, refs[0] = own scene), ⊕/⊖ closer/wider variant (scene),
// ↶ remove the last variant (pick the previous). Refs are chips on the tile (click = remove); a tile
// dragged onto another adds its id to the target's refs (max 8). The CSS of the Director board (.imsb-*)
// comes from im_storyboard.js (import, not copy); the new classes are .ima-* (gray/black only).
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fcReviewToast, getLink, imWidget, settingsNodeOf } from "./im_common.js";
import { imResolveSize } from "./im_settings.js";
import "./im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-bd)
import { cleanTitle, variantColumns } from "./im_sb_variants.js";

// 10 px grid: positions and sizes on 10 px (the toolbar height 66 px is the Director's .imsb-tb class).
const GAP = 10, MARGIN = 10, TOOLBAR_H = 66, CAST_H = 100, ROW_H = 130, TILE_H = 120;
const PROMPT_W = 250, VAR_H = 100, VAR_FMT = 0.8, VAR_GAP = 6;
const MAX_VARIANTS = 4, MAX_REFS = 8;

const CSS = `
.ima-hb { position:absolute; left:4px; right:4px; top:4px; display:flex; gap:4px; z-index:5;
  opacity:0; pointer-events:none; transition:opacity 0.15s; }
.imsb-t:hover .ima-hb { opacity:1; pointer-events:auto; }
.ima-hb button { flex:1; min-width:0; height:24px; border-radius:3px; border:1px solid #4a4a4a;
  background:#2b2b2be6; color:#ddd; cursor:pointer; font:600 12px system-ui; padding:0; }
.ima-hb button:hover { background:#383838; }
.ima-chips { position:absolute; left:4px; right:4px; bottom:4px; display:flex; flex-wrap:wrap; gap:3px; z-index:4; }
.ima-chip { background:#000a; border:1px solid #4a4a4a; border-radius:3px; padding:0 5px; line-height:16px;
  font:600 10px system-ui; color:#ddd; cursor:pointer; }
.ima-chip:hover { background:#383838; }
`;
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: CSS }));

const el = (tag, cls, txt) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  return e;
};

// ---------------------------------------------------------------------------
// Plan: read/write the JSON widget `plan` of the connected Writer (one source of truth).
// ---------------------------------------------------------------------------

// The connected Writer: the plan input first, then the sync input (the origin node of the link).
function writerNodeOf(node) {
  const graph = node.graph;
  if (!graph) return null;
  for (const name of ["plan", "sync"]) {
    const inp = node.inputs?.find((i) => i.name === name);
    if (inp?.link == null) continue;
    const src = graph.getNodeById(getLink(graph, inp.link)?.origin_id);
    if (src && src.comfyClass === "InfiniteMovieWriter") return src;
  }
  return null;
}

// The Settings of the chain: the Writer's chain (the settings travel in sync), else the own input.
function settingsOf(node) {
  return settingsNodeOf(writerNodeOf(node) || node);
}

function readPlan(w) {
  const v = imWidget(w, "plan")?.value;
  if (!v) return null;
  try {
    const d = JSON.parse(v);
    return d && typeof d === "object" && !Array.isArray(d) && Array.isArray(d.scenes) ? d : null;
  } catch {
    return null;   // broken JSON: shown as empty, the next write replaces it
  }
}

function writePlan(w, plan) {
  const widget = imWidget(w, "plan");
  if (!widget) return;
  const text = JSON.stringify(plan);
  if (widget.value === text) return;
  const old = widget.value;
  widget.value = text;
  widget.callback?.(text);
  w.onWidgetChanged?.("plan", text, old, widget);
  w.graph?.incrementVersion?.();
}

// The cast item or scene with the given id (mirror of artist_nodes._item_by_id).
function itemById(plan, id) {
  for (const c of plan.cast || []) if (c && typeof c === "object" && String(c.id || "") === String(id)) return c;
  for (const s of plan.scenes || []) if (s && typeof s === "object" && String(s.id || "") === String(id)) return s;
  return null;
}

// The picked variant index (artist_nodes._picked_variant): pick, out of range -> the last one.
function pickedIndex(item) {
  const n = Array.isArray(item?.variants) ? item.variants.length : 0;
  let pick = parseInt(item?.pick, 10);
  if (!Number.isInteger(pick) || pick < 0 || pick >= n) pick = Math.max(0, n - 1);
  return pick;
}

// The /view URL of a variant file: <output>/Infinite Movie/Storyboards/<clean title>/work/<file>
// (artist_nodes.work_dir + the <id>_<seed>.png naming), type=output.
function variantUrl(plan, item, k) {
  const v = Array.isArray(item?.variants) ? item.variants[k] : null;
  const file = v && typeof v === "object" ? String(v.file || "").trim() : "";
  if (!file) return "";
  const sub = `Infinite Movie/Storyboards/${cleanTitle(plan.title)}/work`;
  return api.apiURL(`/view?filename=${encodeURIComponent(file)}&subfolder=${encodeURIComponent(sub)}&type=output`);
}

const CAMERA_KEYS = ["shot", "angle", "height", "lens", "movement"];

// JS mirror of story_writer.image_prompt (line 397, duplicated from im_writer.js - the function is
// not exported there): "<camera>: <subject>, <action>, <object>. <Name>: <look>, <state>. … the
// <name> from image N. Foreground: … Background: … Style: …"
function imagePrompt(plan, k) {
  const s = plan.scenes[k];
  if (!s) return "";
  const cam = s.camera && typeof s.camera === "object" ? s.camera : {};
  const camera = CAMERA_KEYS.map((f) => String(cam[f] || "").trim()).filter(Boolean).join(", ");
  const main = ["subject", "action", "object"].map((f) => String(s[f] || "").trim()).filter(Boolean).join(", ");
  const head = camera && main ? `${camera}: ${main}` : (camera || main);
  const byId = {};
  for (const c of plan.cast || []) if (c && typeof c === "object") byId[String(c.id || "")] = c;
  const refs = (s.refs || []).map(String);
  const state = s.state && typeof s.state === "object" ? s.state : {};
  const castParts = [];
  for (const cid of s.cast || []) {
    const c = byId[String(cid)];
    if (!c) continue;
    const name = String(c.name || "").trim();
    const look = String(c.look || "").trim();
    const st = String(state[name] || "").trim();
    const pos = refs.includes(String(cid)) ? refs.indexOf(String(cid)) + 1 : 0;
    let part;
    if (pos) part = name ? `the ${name} from image ${pos}` : `the figure from image ${pos}`;
    else if (look) part = name ? `${name}: ${look}` : look;
    else continue;
    castParts.push(st ? `${part}, ${st}` : part);
  }
  const fg = String(s.foreground || "").trim();
  const bg = String(s.background || "").trim();
  const sty = String(s.style || "").trim() || String(plan.style || "").trim();
  const tail = (fg ? [`Foreground: ${fg}`] : []).concat(bg ? [`Background: ${bg}`] : [], sty ? [`Style: ${sty}`] : []);
  return (head ? [head] : []).concat(castParts, tail).map((p) => `${p}.`).join(" ");
}

// The render op of a scene (mirror of artist_nodes._scene_op): t2i (no refs), closer/wider
// (the edit field is the keyword), edit.
function sceneOp(s) {
  const refs = (s.refs || []).map(String);
  if (!refs.length) return "t2i";
  const e = String(s.edit || "").trim().toLowerCase();
  return e === "closer" || e === "wider" ? e : "edit";
}

// Append {file:"", seed, op} (max 4, the oldest unpicked one is dropped), pick = the new variant.
function pushVariant(item, op) {
  if (!Array.isArray(item.variants)) item.variants = [];
  item.variants.push({ file: "", seed: Math.floor(Math.random() * 2147483647), op, score: "", note: "" });
  while (item.variants.length > MAX_VARIANTS) {
    const idx = item.variants.findIndex((v, i) => i !== pickedIndex(item));
    item.variants.splice(idx < 0 ? 0 : idx, 1);
    if (pickedIndex(item) > idx) item.pick = pickedIndex(item) - 1;
  }
  item.pick = item.variants.length - 1;
}

// Remove the last variant, pick the previous one.
function popVariant(item) {
  const v = Array.isArray(item.variants) ? item.variants : [];
  if (!v.length) return;
  v.pop();
  const p = parseInt(item.pick, 10);
  item.pick = Number.isInteger(p) && p < v.length ? p : Math.max(0, v.length - 1);
}

// ---------------------------------------------------------------------------
// Tiles: hover bar (gray buttons) + ref chips + drag & drop
// ---------------------------------------------------------------------------

// One hover-bar button: read the plan, mutate the item, write it back, redraw.
function barButton(bar, label, title, fn) {
  const b = el("button", null, label);
  b.title = title;
  b.onclick = (e) => {
    e.stopPropagation();
    const node = bar._node, w = writerNodeOf(node);
    const p = w && readPlan(w);
    const it = p && itemById(p, bar._id);
    if (!it) return;
    if (fn(it) === false) return;   // cancelled (the prompt() dialog)
    writePlan(w, p);
    render(node);
  };
  bar.appendChild(b);
}

function hoverBar(node, plan, item) {
  const bar = el("div", "ima-hb");
  bar._node = node;
  bar._id = String(item.id || "");
  const isScene = String(item.id || "").startsWith("s");
  barButton(bar, "↻", "New variant (same prompt, new seed)",
    (it) => pushVariant(it, isScene ? sceneOp(it) : "t2i"));
  if (isScene) {
    barButton(bar, "✎", "Edit instruction (into edit; refs[0] = own scene)", (it) => {
      const v = prompt("Edit instruction (closer, wider, or free text):", String(it.edit || ""));
      if (v === null) return false;
      it.edit = v.trim();
      const own = String(it.id);
      it.refs = [own, ...(it.refs || []).map(String).filter((r) => r !== own)];
    });
    barButton(bar, "⊕", "Closer variant (edit = closer)", (it) => { it.edit = "closer"; pushVariant(it, "closer"); });
    barButton(bar, "⊖", "Wider variant (edit = wider)", (it) => { it.edit = "wider"; pushVariant(it, "wider"); });
  }
  barButton(bar, "↶", "Remove the last variant (pick the previous)", (it) => popVariant(it));
  return bar;
}

// Ref chips (cast/scene ids): a click removes the ref.
function chipRow(node, item, bottom) {
  const row = el("div", "ima-chips");
  row.style.bottom = `${bottom}px`;
  for (const r of (item.refs || []).map(String)) {
    const chip = el("span", "ima-chip", r);
    chip.title = `Remove ref ${r}`;
    chip.onclick = (e) => {
      e.stopPropagation();
      const w = writerNodeOf(node);
      const p = w && readPlan(w);
      const it = p && itemById(p, item.id);
      if (!it) return;
      it.refs = (it.refs || []).map(String).filter((x) => x !== r);
      writePlan(w, p);
      render(node);
    };
    row.appendChild(chip);
  }
  return row;
}

// Drag a tile onto another: the dragged id lands in the target's refs (max 8, no self, no duplicates).
function makeDraggable(node, item, t) {
  t.draggable = true;
  t.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", String(item.id || ""));
    e.dataTransfer.effectAllowed = "copy";
  });
  t.addEventListener("dragover", (e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    t.classList.add("land");
  });
  t.addEventListener("dragleave", () => t.classList.remove("land"));
  t.addEventListener("drop", (e) => {
    e.preventDefault();
    t.classList.remove("land");
    const rid = e.dataTransfer.getData("text/plain");
    if (!rid || rid === String(item.id || "")) return;
    const w = writerNodeOf(node);
    const p = w && readPlan(w);
    const it = p && itemById(p, item.id);
    if (!it) return;
    const refs = (it.refs || []).map(String);
    if (refs.includes(rid)) return;
    if (refs.length >= MAX_REFS) { fcReviewToast(`Max ${MAX_REFS} refs`, "#e68929"); return; }
    it.refs = [...refs, rid];
    writePlan(w, p);
    render(node);
  });
}

// A tile (.imsb-t from im_storyboard.js): the picked variant image, else gray, the badge, the hover
// bar, the ref chips, draggable.
function tileBase(node, plan, item, left, top, w, h, badge, chipBottom) {
  const t = el("div", "imsb-t");
  t.style.cssText = `left:${left}px;top:${top}px;width:${w}px;height:${h}px`;
  const url = variantUrl(plan, item, pickedIndex(item));
  if (url) {
    const img = el("img");
    img.src = url;
    img.draggable = false;
    t.appendChild(img);
  } else t.classList.add("ph");
  t.appendChild(el("div", "no", badge));
  t.appendChild(hoverBar(node, plan, item));
  t.appendChild(chipRow(node, item, chipBottom));
  makeDraggable(node, item, t);
  return t;
}

function castTile(node, plan, c, i) {
  const st = node._ima, { B } = st.size;
  const t = tileBase(node, plan, c, i * (B + GAP), 0, B, CAST_H,
    String(c.kind || "").trim() || String(i + 1), 20);
  t.appendChild(el("div", "lb", c.name || c.id));
  st.board.appendChild(t);
}

function sceneRow(node, plan, s, i) {
  const st = node._ima, { B, castOff } = st.size;
  const top = castOff + i * ROW_H;
  st.board.appendChild(tileBase(node, plan, s, 0, top, B, TILE_H, String(i + 1), 4));
  // prompt box, SAME height as the tile (the image prompt or the edit field, editable)
  const box = el("div", "imsb-p");
  box.style.cssText = `left:${B + GAP}px;top:${top}px;width:${PROMPT_W}px;height:${TILE_H}px`;
  box.appendChild(el("div", "hd", `Scene ${i + 1}`));
  const ed = document.createElement("div");
  ed.contentEditable = "true";
  ed.style.cssText = "flex:1;min-height:0;overflow:auto;background:#1b1b1b;color:#ddd;border:1px solid #444;border-radius:3px;" +
    "font:12px system-ui;padding:4px;white-space:pre-wrap;word-break:break-word;outline:none;";
  ed.textContent = String(s.edit || "").trim() ? s.edit : imagePrompt(plan, i);
  ed.onkeydown = (e) => e.stopPropagation();
  ed.onblur = () => {
    const w = writerNodeOf(node);
    const p = w && readPlan(w);
    const sc = p?.scenes?.[i];
    if (!sc) return;
    const v = ed.innerText.replace(/\n+$/, "");
    if (v !== String(sc.edit || "")) { sc.edit = v; writePlan(w, p); }
  };
  box.appendChild(ed);
  st.board.appendChild(box);
  // variant columns (images), click = pick
  const variants = Array.isArray(s.variants) ? s.variants.filter((v) => v && typeof v === "object") : [];
  const pick = pickedIndex(s);
  const items = variants.map((v, k) => ({
    label: "ABCD"[k],
    img: variantUrl(plan, s, k),
    empty: !String(v.file || "").trim(),
    title: `Variant ${"ABCD"[k]}${v.file ? "" : " (pending)"} - click to pick`,
  }));
  const vc = variantColumns(items, pick, (k) => {
    const w = writerNodeOf(node);
    const p = w && readPlan(w);
    const sc = p?.scenes?.[i];
    if (!sc) return;
    sc.pick = k;
    writePlan(w, p);
    render(node);
  }, { h: VAR_H, fmt: VAR_FMT });
  vc.style.position = "absolute";
  vc.style.left = `${B + GAP + PROMPT_W + GAP}px`;
  vc.style.top = `${top + (TILE_H - VAR_H) / 2}px`;
  st.board.appendChild(vc);
}

// ---------------------------------------------------------------------------
// Toolbar actions
// ---------------------------------------------------------------------------

async function doExport(node) {
  const w = writerNodeOf(node);
  const plan = w && readPlan(w);
  if (!plan) { fcReviewToast("No plan - run the Writer first", "#e68929"); return; }
  const s = settingsOf(node);
  const folder = s ? (imWidget(s, "output_folder")?.value || "") : "";
  try {
    const r = await api.fetchApi("/infinite_movie/artist/export", { method: "POST", body: JSON.stringify({ plan, folder }) });
    const d = r.ok ? await r.json() : { error: `HTTP ${r.status}` };
    if (d.error) fcReviewToast(`Export: ${d.error}`, "#d93025");
    else fcReviewToast(`Exported: ${d.folder}`);
  } catch (e) {
    fcReviewToast(`Export: ${e}`, "#d93025");
  }
}

// ---------------------------------------------------------------------------
// Board geometry + render
// ---------------------------------------------------------------------------

// Film format for the tiles: the Settings aspect (imResolveSize), the task fallback 16:9 when there is
// no Settings node or the aspect is "from images" (the image size is not known here).
function artistFormat(node) {
  const s = settingsOf(node);
  const aspect = s ? imWidget(s, "aspect")?.value : "";
  if (!aspect || aspect === "from images") return { w: 16, h: 9 };
  const [w, h] = imResolveSize(aspect, imWidget(s, "long_side")?.value || 960);
  return { w, h };
}

function signature(node) {
  const w = writerNodeOf(node);
  const s = settingsOf(node);
  const link = (n, k) => n?.inputs?.find((i) => i.name === k)?.link;
  return [imWidget(w, "plan")?.value, imWidget(s, "aspect")?.value, imWidget(s, "long_side")?.value,
    link(node, "plan"), link(node, "sync")].join("|");
}

export function render(node) {
  const st = node._ima;
  if (!st) return;
  const w = writerNodeOf(node);
  const plan = w ? readPlan(w) : null;
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const cast = plan ? (plan.cast || []).filter((c) => c && typeof c === "object") : [];
  const fmt = artistFormat(node);
  const B = Math.max(60, Math.round((TILE_H * fmt.w / fmt.h) / 10) * 10);
  const castOff = cast.length ? CAST_H + GAP : 0;
  const varW = Math.round(VAR_H * VAR_FMT);
  const rowW = B + GAP + PROMPT_W + GAP + 4 * varW + 3 * VAR_GAP;
  const castW = cast.length ? cast.length * (B + GAP) - GAP : 0;
  const wpx = 2 * MARGIN + Math.max(rowW, castW);
  const h = (cast.length ? CAST_H + GAP : 0) + (scenes.length ? scenes.length * ROW_H - GAP : 0);
  st.size = { B, castOff, w: wpx, h };
  // RENDER n: the variants with an empty file (cast + scenes)
  let n = 0;
  for (const item of [...cast, ...scenes])
    for (const v of (Array.isArray(item.variants) ? item.variants : []))
      if (v && typeof v === "object" && !String(v.file || "").trim()) n++;
  st.bRender.textContent = `RENDER ${n}`;
  st.status.textContent = !w ? "connect the Writer (sync or plan)" : (!plan ? "the plan is empty - run the Writer first" : "");
  st.board.replaceChildren();
  st.board.style.height = `${h}px`;
  cast.forEach((c, i) => castTile(node, plan, c, i));
  scenes.forEach((s, i) => sceneRow(node, plan, s, i));
  st.w = node.size[0];
  node.setSize([Math.max(wpx, node.size[0]), node.computeSize()[1]]);
  node.setDirtyCanvas?.(true, true);
  st.sig = signature(node);
}

// ---------------------------------------------------------------------------
// Extension
// ---------------------------------------------------------------------------

function addArtist(node) {
  if (node._ima) return;
  const root = el("div", "imsb");
  const tb = el("div", "imsb-tb");
  const bRender = el("button", null, "RENDER 0");
  bRender.title = "Queue the pending variants (cast + scenes) through the image engine (full queue, like the Director)";
  bRender.onclick = () => app.queuePrompt(0, 1);
  const bExport = el("button", null, "📂 Export");
  bExport.title = "Export the storyboard (the picked variants + transitions) to the settings output folder";
  bExport.onclick = () => doExport(node);
  const status = el("span", null, "");
  status.style.cssText = "align-self:center;font:12px system-ui;color:#888;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
  tb.append(bRender, bExport, status);
  const board = el("div", "imsb-bd");
  root.append(tb, board);
  const st = node._ima = { root, board, bRender, status, size: null, sig: "", w: 0 };
  const height = () => TOOLBAR_H + (st.size?.h || 0) + 8;
  const dw = node.addDOMWidget("im_artist", "div", root, { serialize: false, getMinHeight: height, getMaxHeight: height });
  dw.serialize = false;   // the option alone does not keep it out of widgets_values (would drop all values on load)
  Object.defineProperty(dw, "width", { get: () => node.size[0], set() {}, configurable: true });
  // The frontend clips DOM widgets where the SELECTED element is (Comfy.DOMClippingEnabled) - off for the
  // Artist (pattern im_writer.js): a selected group/node over the board would cut it off.
  const unclip = () => {
    const w = root.parentElement;
    if (w && w.style.clipPath && w.style.clipPath !== "none") w.style.clipPath = "none";
  };
  setTimeout(() => {
    const w = root.parentElement;
    if (!w) return;
    unclip();
    new MutationObserver(unclip).observe(w, { attributes: true, attributeFilter: ["style"] });
  }, 0);
  // Changes from outside (the plan widget of the Writer, the Settings format, a reconnect, loading a
  // workflow): redraw.
  st.timer = setInterval(() => {
    if (!node.graph) { clearInterval(st.timer); return; }
    const ae = document.activeElement;
    if (ae && st.root.contains(ae) && (ae.isContentEditable || ae.tagName === "SELECT" || ae.tagName === "INPUT")) return;
    if (signature(node) !== st.sig || Math.abs(node.size[0] - (st.w || 0)) > 1) render(node);
  }, 1000);
  render(node);
}

app.registerExtension({
  name: "infinite_movie.artist",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieArtist") return;
    addArtist(node);
    const onConfigure = node.onConfigure;
    node.onConfigure = function (...args) {
      const r = onConfigure?.apply(this, args);
      setTimeout(() => render(this), 0);
      return r;
    };
  },
});
