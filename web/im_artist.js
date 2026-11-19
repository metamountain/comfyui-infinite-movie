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
import { fcReviewToast, fcQueueFixedSeeds, getLink, imBindCanvasPan, imWidget, llmCfgOf, llmNodeOf, settingsNodeOf, writerPromptConfig } from "./im_common.js";
import { revision, addAsset, setVariantPick, mergeResponse } from "./im_storyboard_state.js";
import "./im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-bd)
import { cleanTitle } from "./im_sb_variants.js";
import { SB_GAP, SB_MARGIN, SB_CELL_W, SB_CELL_H, SB_PROMPT_W, SB_TOOLBAR_H, SB_HDR_H, sbGeom, sbSig, up10, up100, sbSize } from "./im_sb_geom.js";
import { fcScheduleLayout } from "./infinite_movie_layout.js";

// 10 px grid: positions and sizes on 10 px. The board geometry (tile iw x ih, row = ih + 10, film format
// from the Settings node) is the Director/Cut height system (im_sb_geom.js).
const MAX_VARIANTS = 4, MAX_REFS = 3;
const GRID_CELL_W = SB_CELL_W, GRID_CELL_H = SB_CELL_H, GRID_COL_GAP = SB_GAP, GRID_ROW_GAP = SB_GAP;
const REFERENCE_COLUMNS = 1;
const ASSET_PANEL_H = 320;

const CSS = `
.ima-hb { position:absolute; left:4px; right:4px; top:4px; display:flex; gap:4px; z-index:5;
  opacity:0; pointer-events:none; transition:opacity 0.15s; }
.imsb-t:hover .ima-hb { opacity:1; pointer-events:auto; }
.ima-hb button { flex:1; min-width:0; height:24px; border-radius:0; border:1px solid #4a4a4a;
  background:#2b2b2be6; color:#ddd; cursor:pointer; font:600 12px system-ui; padding:0; }
.ima-hb button:hover { background:#383838; }
.ima-chips { position:absolute; left:4px; right:4px; bottom:4px; display:flex; flex-wrap:wrap; gap:3px; z-index:4; }
.ima-chip { background:#000a; border:1px solid #4a4a4a; border-radius:0; padding:0 5px; line-height:16px;
  font:600 10px system-ui; color:#ddd; cursor:pointer; }
.ima-chip:hover { background:#383838; }
.imsb-t.ima-sel { border:1px solid #888; }
.ima-row { position:absolute; left:0; display:grid; gap:${GRID_COL_GAP}px; align-items:stretch; }
.ima-cell { width:${GRID_CELL_W}px; min-height:${GRID_CELL_H}px; box-sizing:border-box; padding:6px; display:flex; flex-direction:column;
  gap:6px; color:#ddd; background:#1b1b1b; border:1px solid #383838; border-radius:0; cursor:pointer; overflow:hidden; }
.ima-cell.has-content { border-style:solid; }
.ima-cell.picked { border-color:#777; }
.ima-cell-h { min-height:18px; flex:none; display:flex; align-items:center; gap:6px; color:#aaa; font:700 11px system-ui; }
.ima-cell-mark { margin-left:auto; color:#aaa; font:10px system-ui; }
.ima-cell-text { flex:1; min-height:0; color:#ddd; font:12px/1.35 system-ui; white-space:pre-wrap; word-break:break-word; overflow:auto; }
.ima-cell-image { width:100%; flex:1; min-height:0; align-self:center; background:#141414; border:1px solid #383838; display:flex;
  align-items:center; justify-content:center; color:#777; font:11px system-ui; overflow:hidden; }
.ima-cell-image img { width:100%; height:100%; object-fit:contain; display:block; }
.ima-cell-stale { color:#c99b51; font:10px system-ui; }
.ima-cell-actions { display:flex; justify-content:flex-end; gap:10px; }
.ima-save { min-width:80px; height:30px; box-sizing:border-box; padding:0 10px; border:1px solid #555;
  border-radius:0; background:#292929; color:#ddd; cursor:pointer; font:600 11px system-ui; }
.ima-save:hover { background:#383838; }
.ima-save:disabled { color:#777; cursor:default; }
.ima-assets { position:absolute; left:0; right:0; display:flex; flex-direction:column; gap:10px; }
.ima-hdr { position:absolute; top:0; left:0; height:${SB_HDR_H}px; display:flex; align-items:center;
  font:700 11px system-ui; color:#9a9a9a; text-transform:uppercase; letter-spacing:.05em;
  border-bottom:1px solid #383838; }
.ima-hdr > div { position:absolute; top:0; height:${SB_HDR_H}px; line-height:${SB_HDR_H}px;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; padding:0 4px; box-sizing:border-box; }
.ima-assets-title { flex:0 0 30px; height:30px; display:flex; align-items:center; padding:0 10px;
  border-bottom:1px solid #383838; color:#ddd; font:700 12px system-ui; letter-spacing:.04em; }
.ima-assets-grid { display:grid; grid-template-columns:repeat(auto-fill,190px); gap:10px; width:100%; }
.ima-asset { position:relative; width:190px; height:310px; min-height:310px; max-height:310px;
  box-sizing:border-box; padding:4px; display:flex; flex-direction:column; gap:3px;
  background:#171717; border:1px solid #383838; border-radius:0; overflow:hidden; }
.ima-asset-prompt { box-sizing:border-box; width:100%; flex:1; min-height:28px; overflow:auto; padding:3px 4px;
  border:1px solid #383838; border-radius:0; background:#202020; color:#ddd; font:11px/1.25 system-ui; white-space:pre-wrap; resize:none; }
.ima-asset-preview { box-sizing:border-box; width:100%; height:110px; flex:0 0 110px; margin-left:0; object-fit:contain;
  border:1px solid #383838; background:#080808; display:block; }
.ima-asset-note { position:absolute; left:10px; bottom:10px; padding:5px 10px; background:#000b;
  color:#ddd; font:10px system-ui; }
.ima-reference { min-height:150px; padding:6px; gap:6px; justify-content:center;
  background:#000; border:1px solid #383838; }
.ima-reference-empty { display:flex; width:100%; height:100%; align-items:center; justify-content:center;
  color:#454545; font:12px system-ui; }
.ima-reference-head { height:20px; flex:0 0 20px; color:#999; font:700 10px system-ui; }
.ima-reference-grid { width:126px; height:126px; margin:auto; display:grid; grid-template-columns:repeat(2,60px);
  grid-template-rows:repeat(2,60px); gap:6px; }
.ima-reference-grid img { width:60px; height:60px; display:block; object-fit:cover; background:#111; }
.ima-image-cell { position:relative; padding:0; }
.ima-image-cell .ima-cell-h { position:absolute; z-index:2; top:10px; left:10px; right:10px; padding:0 10px;
  height:20px; min-height:20px; background:#000a; }
.ima-image-cell .ima-cell-image { position:absolute; inset:0; width:100%; height:100%; border:0; }
.ima-image-cell .ima-cell-stale { position:absolute; z-index:2; left:10px; right:10px; bottom:10px;
  padding:5px; background:#000b; }
.ima-image-cell .ima-cell-text { position:absolute; z-index:2; left:10px; right:10px; bottom:50px; max-height:60px;
  padding:5px; background:#000b; overflow:hidden; }
.ima-image-cell .ima-cell-actions { position:absolute; z-index:3; right:10px; bottom:10px; }
`;
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: CSS }));
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: `
.ima-assets{height:auto;min-height:200px}.ima-assets-title{gap:6px}.ima-assets-grid{grid-template-columns:repeat(auto-fill,190px);gap:10px;width:100%}
.ima-asset input,.ima-asset select{min-width:0;background:#222;color:#ddd;border:1px solid #484848;border-radius:0;font:11px system-ui;height:20px}
.ima-asset-head,.ima-controls{display:flex;flex-wrap:wrap;gap:2px;flex:none}.ima-asset-head input{flex:1;min-width:0}.ima-controls button{font:10px/14px system-ui;background:#292929;color:#ddd;border:1px solid #484848;border-radius:0;cursor:pointer;padding:1px 4px}
.ima-field-status{font:10px system-ui;color:#bbb;max-width:190px;overflow-wrap:anywhere}
.ima-cell>.ima-controls{position:relative;z-index:4;margin-top:auto}.ima-image-cell>.ima-controls{position:absolute;bottom:28px;left:5px;right:5px}
.ima-cell textarea{width:100%;min-height:70px;flex:none;box-sizing:border-box;background:#222;color:#ddd;font:11px system-ui;resize:none;overflow:hidden}
.ima-reference-grid>span{position:relative}.ima-reference-grid button{position:absolute;right:0;bottom:0;font:9px system-ui}.ima-reference.land{border-color:#777}.ima-reference.ref-error{border-color:#888}
` }));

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
  let previous; try { previous = JSON.parse(old || "null"); } catch {}
  if (revision(plan) <= revision(previous)) plan.revision = revision(previous) + 1;
  const serialized = JSON.stringify(plan);
  widget.value = serialized;
  widget.callback?.(serialized);
  w.onWidgetChanged?.("plan", serialized, old, widget);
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
  const sub = `Infinite Movie/Storyboards/${plan.project_key || cleanTitle(plan.title)}/work`;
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

function castTile(node, plan, c, i, top = 0) {
  const st = node._ima, { iw, ih } = st.size;
  const t = tileBase(node, plan, c, i * (iw + SB_GAP), top, iw, ih,
    String(c.kind || "").trim() || String(i + 1), 20);
  t.appendChild(el("div", "lb", c.name || c.id));
  st.board.appendChild(t);
}

function gridCounts(node, scenes) {
  const raw = parseInt(imWidget(node, "image_variants")?.value, 10);
  const images = Number.isInteger(raw) && raw > 0 ? Math.max(1, Math.min(4, raw)) : 1;
  return {
    prompts: 1,
    images,
    actions: 1,
  };
}

function countSource(node) {
  return imWidget(node, "image_variants") ? "Artist" : "defaults";
}

function sceneImagePrompt(plan, scene, index) {
  const rows = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  let pick = parseInt(scene?.prompt_pick, 10);
  if (!Number.isInteger(pick) || pick < 0 || pick >= rows.length) pick = 0;
  return String(rows[pick]?.text || scene?.edit || imagePrompt(plan, index) || "").trim();
}

function cell(node, title, text, { selected = false, content = false, stale = false, onClick = null } = {}) {
  const card = el("div", `ima-cell${content ? " has-content" : ""}${selected ? " picked" : ""}`);
  card.appendChild(el("div", "ima-cell-h", title));
  if (text) card.appendChild(el("div", "ima-cell-text", text));
  if (stale) card.appendChild(el("div", "ima-cell-stale", "Image belongs to an earlier prompt"));
  if (onClick) {
    card.dataset.clickable = "1";
    card.onclick = (event) => { event.stopPropagation(); onClick(); };
  } else if (!text) card.appendChild(el("div", "ima-cell-text", "Waiting for Writer"));
  return card;
}

function pickPrompt(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  const variants = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  const variant = variants[variantIndex];
  if (!scene || !variant) return;
  const next = setVariantPick(plan, scene.id, "image_prompt", variantIndex);
  const s = itemById(next, scene.id);
  s.edit = String(variant.text || "");
  if ((s.variants || []).some((v) => String(v?.file || "").trim())) s.images_stale = true;
  writePlan(w, next);
  render(node);
  w._imwRender?.();
}

function pickImage(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  if (!scene || !Array.isArray(scene.variants) || !scene.variants[variantIndex]) return;
  writePlan(w, setVariantPick(plan, scene.id, "image", variantIndex));
  render(node);
}

function pickAction(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  const variants = Array.isArray(scene?.action_variants) ? scene.action_variants.filter((v) => v && typeof v === "object") : [];
  const variant = variants[variantIndex];
  if (!scene || !variant) return;
  const next = setVariantPick(plan, scene.id, "action", variantIndex);
  itemById(next, scene.id).transition = String(variant.text || "");
  writePlan(w, next);
  render(node);
}

function sceneRow(node, plan, scene, sceneIndex, counts) {
  const st = node._ima;
  const prompts = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  const images = Array.isArray(scene?.variants) ? scene.variants.filter((v) => v && typeof v === "object") : [];
  const actions = Array.isArray(scene?.action_variants) ? scene.action_variants.filter((v) => v && typeof v === "object") : [];
  const promptText = scene ? sceneImagePrompt(plan, scene, sceneIndex) : "";
  let promptPick = parseInt(scene?.prompt_pick, 10);
  if (!Number.isInteger(promptPick) || promptPick < 0 || promptPick >= prompts.length) promptPick = -1;
  let actionPick = parseInt(scene?.action_pick, 10);
  if (!Number.isInteger(actionPick) || actionPick < 0 || actionPick >= actions.length) actionPick = -1;
  const row = el("div", "ima-row");
  const columns = counts.prompts + REFERENCE_COLUMNS + counts.images + counts.actions;
  row.style.cssText = `grid-template-columns:repeat(${columns},${GRID_CELL_W}px);`;
  for (let k = 0; k < counts.prompts; k++) {
    const variant = prompts[k];
    const text = String(variant?.text || "").trim();
    const card = cell(node, `Scene ${sceneIndex + 1} · Prompt ${String.fromCharCode(65 + k)}`,
      text || (!scene ? "" : "Waiting for Writer prompt"), {
        selected: promptPick === k, content: !!text,
        stale: !!variant?.stale,
        onClick: variant ? () => pickPrompt(node, sceneIndex, k) : null,
      });
    if (scene) textControls(node, card, scene, "prompt_variants", k);
    row.appendChild(card);
  }
  row.appendChild(referenceCell(node, plan, scene, sceneIndex));
  for (let k = 0; k < counts.images; k++) {
    const variant = images[k];
    const card = cell(node, `Scene ${sceneIndex + 1} · Image ${String.fromCharCode(65 + k)}`, "",
      { selected: pickedIndex(scene) === k && !!variant, content: !!variant, stale: !!scene?.images_stale,
        onClick: variant ? () => pickImage(node, sceneIndex, k) : null });
    card.classList.add("ima-image-cell");
    const url = scene && variant ? variantUrl(plan, scene, k) : "";
    const imageBox = imageField(`${scene?.id || sceneIndex}:i${k+1}`,url,"ima-cell-image");
    if (!url) imageBox.textContent = variant ? "Image pending" : "Empty slot";
    card.querySelector(".ima-cell-text")?.remove();
    card.insertBefore(imageBox, card.querySelector(".ima-cell-stale") || null);
    if (scene) {
      const controls = el("div", "ima-controls");
      actionButton(controls, variant?.file ? "Regenerate" : "Generate", () => requestImages(node, [[scene.id, k]]));
      if(variant)actionButton(controls,"Select",()=>pickImage(node,sceneIndex,k));
      if (variant?.file) {
        actionButton(controls,"Edit",()=>{
          if(card.querySelector("textarea"))return;
          card.classList.add('editing');
          const input=textField(`${scene.id}:image-edit:${k}`,promptText);input.style.cssText="position:relative;flex:1;min-height:0;width:100%;z-index:6;resize:none;";
          const actions=el("div","ima-controls");actions.style.cssText="position:relative;z-index:6";
          actionButton(actions,"Apply",()=>requestImages(node,[[scene.id,k]],"edit",input.value));actionButton(actions,"Cancel",()=>render(node));card.append(input,actions);input.focus();
        });
        actionButton(controls, "Closer", () => requestImages(node, [[scene.id, k]], "closer"));
        actionButton(controls, "Wider", () => requestImages(node, [[scene.id, k]], "wider"));
        actionButton(controls, "Undo", () => undoImage(node, scene.id, k));
      }
      const req = (plan.pending_requests || []).find(r => r.item_id === scene.id && r.variant_id === `${scene.id}-i${k + 1}`);
      if (req) controls.appendChild(el("span", "ima-field-status", req.status || "pending"));
      const lastReq = (plan.artist_requests || []).findLast?.(r => r.item_id === scene.id && r.variant_id === `${scene.id}-i${k + 1}`);
      const failure = lastReq && lastReq.status !== "done" ? lastReq : null;
      if (!req && failure) { controls.appendChild(el("span", "ima-field-status", failure.error || failure.status)); actionButton(controls, "Retry", () => requestImages(node, [[scene.id, k]], failure.op, failure.op === "edit" ? failure.prompt : null)); }
      card.appendChild(controls);
    }
    const file = String(variant?.file || "").trim();
    if (file && plan?.title) {
      const actions = el("div", "ima-cell-actions");
      const save = el("button", "ima-save", "Save As");
      save.type = "button";
      save.title = "Save this storyboard image to a location you choose";
      save.onclick = (event) => {
        event.stopPropagation();
        doSaveAs(plan, file);
      };
      save.onpointerdown = (event) => event.stopPropagation();
      actions.appendChild(save);
      card.appendChild(actions);
    }
    row.appendChild(card);
  }
  for (let k = 0; k < counts.actions; k++) {
    const variant = actions[k];
    const text = String(variant?.text || "").trim();
    const card = cell(node, `Scene ${sceneIndex + 1} · Director ${String.fromCharCode(65 + k)}`,
      text || (!scene ? "" : "Waiting for Director prompt"), {
        selected: actionPick === k, content: !!text, stale: !!variant?.stale,
        onClick: variant ? () => pickAction(node, sceneIndex, k) : null,
      });
    if (scene) textControls(node, card, scene, "action_variants", k);
    row.appendChild(card);
  }
  if(scene) {
    const generate=el("div","ima-controls");
    actionButton(generate,"Generate scene images",()=>requestImages(node,Array.from({length:counts.images},(_,k)=>[scene.id,k]).filter(([,k])=>!scene.variants?.[k]?.file)));
    row.firstElementChild?.appendChild(generate);
  }
  st.board.appendChild(row);
  const rh = up10(Math.max(GRID_CELL_H, ...Array.from(row.children).map(c => c.offsetHeight)));
  for (const card of row.children) card.style.height = `${rh}px`;
  return row;
}

function actionButton(parent, label, fn) {
  const b = el("button", null, label); b.type = "button";
  b.onpointerdown = e => e.stopPropagation();
  b.onclick = e => { e.stopPropagation(); Promise.resolve().then(fn).catch(err => {
    const scope=parent.closest('.ima-asset,.ima-cell'),target=scope?.querySelector('.ima-field-status');
    if(target)target.textContent=String(err.message || err);else fcReviewToast(String(err), "#d93025");
  }); };
  parent.appendChild(b); return b;
}

// Small field templates: every instance has a stable item/slot identity and a local action bar.
function textField(id, value, cls = "", onInput = null) {
  const input=el("textarea",cls); input.dataset.fieldId=id; input.value=value || "";
  input.onpointerdown=e=>e.stopPropagation();input.onclick=e=>e.stopPropagation();
  input.oninput=()=>{onInput?.(input.value);sizeTextField(input);const n=app.graph?._nodes?.find(n=>n._ima?.root.contains(input));if(n)layoutRows(n);};return input;
}
function sizeTextField(input){input.style.height="auto";input.style.height=`${Math.max(60,input.scrollHeight+2)}px`;}
function layoutRows(node){
  const st=node._ima;if(!st?.size)return;
  let top=up10(SB_HDR_H+10);
  for(const row of st.board.querySelectorAll('.ima-row')){row.style.top=`${top}px`;top+=up10(Math.max(GRID_CELL_H,row.offsetHeight))+GRID_ROW_GAP;}
  const assets=st.board.querySelector('.ima-assets');
  if(assets){assets.style.top=`${top}px`;top+=up10(assets.offsetHeight)+GRID_ROW_GAP;}
  const h=top-GRID_ROW_GAP;st.size.h=h;st.size.domH=up10(SB_TOOLBAR_H+h+24);st.board.style.height=`${h}px`;if(sbSize(node,st.size.w))fcScheduleLayout();node.setDirtyCanvas?.(true,true);
}
function imageField(id,url,cls,alt="") {
  const box=el("div",cls);box.dataset.fieldId=id;
  if(url){const img=el("img");img.src=url;img.alt=alt;img.draggable=false;img.style.cssText="width:100%;height:100%;object-fit:cover";box.appendChild(img);}return box;
}
function refresh(node) {
  const active=document.activeElement;
  if(active && node._ima.root.contains(active) && ["TEXTAREA","INPUT","SELECT"].includes(active.tagName))return;
  render(node);
}

function change(node, fn, redraw = true) {
  const w = writerNodeOf(node), p = w && readPlan(w); if (!p) return;
  fn(p); writePlan(w, p); if (redraw) render(node); return p;
}

function fieldStatus(node, key, text) {
  node._ima.messages ||= {}; node._ima.messages[key] = text;
  for (const e of node._ima.root.querySelectorAll("[data-status]")) if (e.dataset.status === key) e.textContent = text;
}

function statusElement(node, key) {
  const e = el("span", "ima-field-status", node._ima.messages?.[key] || ""); e.dataset.status = key; return e;
}

function writerConfig(node) {
  const sm = llmNodeOf(settingsOf(node));
  if (!sm) throw new Error("Connect the LLM node to Settings LLM before generating text");
  const cfg = llmCfgOf(sm);
  if (!cfg) throw new Error("LLM: the endpoint is empty");
  return { ...cfg, ...writerPromptConfig(writerNodeOf(node)) };
}

async function regenerateText(node, id, key = "look", k = 0) {
  const target = `${id}:${key}:${k}`;
  if (node._ima.busy?.has(target)) return;
  (node._ima.busy ||= new Set()).add(target);
  fieldStatus(node, target, "Generating text…");
  try {
    const w = writerNodeOf(node), p = readPlan(w), base = revision(p), snapshot = structuredClone(p);
    const item = itemById(snapshot, id); if (!item) return;
    const asset = key === "look", variantId = asset ? "" : `${id}-${key === "prompt_variants" ? "p" : "a"}${k + 1}`;
    // Explicit same-field regeneration is consent to replace even a manually locked field.
    if (!asset) { item[key] ||= []; item[key][k] ||= { id:variantId, text:"" }; item[key][k].locked = false; }
    const s = settingsOf(node), value = name => imWidget(s, name)?.value;
    const r = await api.fetchApi("/infinite_movie/writer/stage", { method:"POST", timeoutMs:null,
      body:JSON.stringify({ stage:asset ? "cast" : key === "prompt_variants" ? "image_prompts" : "action_prompts",
        plan:snapshot, only:id, variant_id:variantId, llm:writerConfig(node),
        counts:{ image_prompt_count:1, director_prompt_count:1, aspect:value("aspect"), long_side:value("long_side") } }) });
    const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || `HTTP ${r.status}`);
    const answer = typeof d.plan === "string" ? JSON.parse(d.plan) : d.plan;
    const current = readPlan(w);
    if (current.project_key !== p.project_key || revision(current) !== base || answer?.project_key !== p.project_key) throw new Error("Stale text result; current edits kept. Retry.");
    // Take exactly the requested field; a cast stage can also rename an entry, which this button must not do.
    const next = structuredClone(current), out = itemById(next,id), source = itemById(answer,id);
    if (asset) { if (!source?.look) throw new Error("Writer returned no asset prompt"); out.look = source.look; }
    else {
      const result = source?.[key]?.find(v => v.id === variantId) || source?.[key]?.[k];
      if (!result?.text) throw new Error("Writer returned no targeted text");
      out[key] ||= []; out[key][k] = { ...result, locked:itemById(current,id)?.[key]?.[k]?.locked || false };
      if (key === "prompt_variants" && Number(out.prompt_pick || 0) === k) { out.edit = result.text; out.images_stale = true; }
      if (key === "action_variants" && Number(out.action_pick || 0) === k) out.transition = result.text;
    }
    writePlan(w, mergeResponse(current,next,base)); fieldStatus(node,target,""); refresh(node);
  } catch (e) { fieldStatus(node,target,`${e.message || e}`); }
  finally { node._ima.busy.delete(target); }
}

function textControls(node, card, scene, key, k) {
  const target = `${scene.id}:${key}:${k}`, controls = el("div", "ima-controls");
  card.dataset.item = scene.id; card.dataset.field = key; card.dataset.slot = k;
  actionButton(controls, "Regenerate", () => regenerateText(node,scene.id,key,k));
  actionButton(controls, "Edit", () => {
    if (card.querySelector("textarea")) return;
    const text = card.querySelector(".ima-cell-text"); if (text) text.hidden = true;
    const input = textField(`${scene.id}:${key}:${k}`,scene[key]?.[k]?.text);
    card.classList.add("editing");card.insertBefore(input,controls); const edit = el("div","ima-controls");
    actionButton(edit,"Apply",() => change(node,p => {
      const s = itemById(p,scene.id), v = (s[key] ||= []);
      v[k] = { ...v[k], id:v[k]?.id || `${s.id}-${key === "prompt_variants" ? "p" : "a"}${k+1}`, text:input.value, locked:true };
      if (key === "prompt_variants" && Number(s.prompt_pick || 0) === k) { s.edit = input.value; s.images_stale = true; }
      if (key === "action_variants" && Number(s.action_pick || 0) === k) s.transition = input.value;
    }));
    actionButton(edit,"Cancel",() => render(node)); controls.after(edit);sizeTextField(input);layoutRows(node); input.focus();
  });
  actionButton(controls,scene[key]?.[k]?.locked ? "Unlock" : "Lock", () => change(node,p => {
    const s = itemById(p,scene.id); s[key] ||= []; s[key][k] ||= { id:`${s.id}-${key === "prompt_variants" ? "p" : "a"}${k+1}`,text:"" };
    s[key][k].locked = !s[key][k].locked;
  }));
  if (scene[key]?.[k]) actionButton(controls,"Select",() => key === "prompt_variants" ? pickPrompt(node,nodeIndex(node,scene.id),k) : pickAction(node,nodeIndex(node,scene.id),k));
  card.append(controls,statusElement(node,target));
}

function nodeIndex(node,id) { return readPlan(writerNodeOf(node)).scenes.findIndex(s => s.id === id); }
export function slotSignature(p,id,k,node = null) {
  const it = itemById(p,id); if (!it) return "";
  return JSON.stringify({ prompt:id.startsWith("c") ? it.look : sceneImagePrompt(p,it,p.scenes.indexOf(it)), shot:it.shot,
    style:it.style || p.style || "", dimensions:node ? requestSize(node,it) : null,
    refs:(it.refs || []).map(id => { const r = itemById(p,id); return [id,r?.variants?.[pickedIndex(r)]?.file || ""]; }),
    slot:it.variants?.[k]?.id || `${id}-i${k+1}` });
}

// Mirrors settings_nodes.resolve_size and artist_nodes.image_size (32px grid, <=1MP).
function requestSize(node,it) {
  if(["character","prop"].includes(it.kind))return [1024,1024];
  const s=settingsOf(node),match=String(imWidget(s,"aspect")?.value || "4:5").match(/^(\d+):(\d+)/),rw=Number(match?.[1] || 4),rh=Number(match?.[2] || 5);
  const r32=v=>Math.max(32,Math.round(v/32)*32),long=r32(Number(imWidget(s,"long_side")?.value || 960));
  let width=rw>=rh?long:r32(long*rw/rh),height=rw>=rh?r32(long*rh/rw):long;
  if(width*height>1024*1024){const scale=Math.sqrt(1024*1024/(width*height));width=r32(Math.trunc(width*scale));height=r32(Math.trunc(height*scale));}
  return [width,height];
}

function pendingTargets(node,p) {
  const out=[],counts=gridCounts(node,p.scenes);
  for(const item of [...(p.cast || []),...p.scenes]) {
    if(item.accepted===false)continue;
    const scene=p.scenes.includes(item),prompt=scene?sceneImagePrompt(p,item,p.scenes.indexOf(item)):String(item.look || "").trim();
    if(!prompt || (item.refs || []).some(id=>{const r=itemById(p,id);return !r?.variants?.[pickedIndex(r)]?.file;}))continue;
    for(let k=0;k<(scene?counts.images:Math.max(1,item.variants?.length || 0));k++)if(!item.variants?.[k]?.file)out.push([item.id,k]);
  }
  return out;
}

async function requestImages(node, targets, op = "t2i", instruction = null) {
  const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
  if ((p.pending_requests || []).length) throw new Error("An image request is active; wait for completion before starting another");
  const requests = targets.map(([id,k]) => {
    const it = itemById(p,id); if (!it || it.accepted === false) throw new Error("Keep the proposed asset before generating");
    const prompt = instruction ?? (id.startsWith("c") ? String(it.look || "").trim() : sceneImagePrompt(p,it,p.scenes.indexOf(it)));
    if (!prompt) throw new Error(`${id}: enter a prompt first`);
    it.variants ||= []; while (it.variants.length <= k) it.variants.push({ file:"", seed:0 });
    it.variants[k].id ||= `${id}-i${k+1}`;
    const refs = [...(it.refs || [])], base = op === "t2i" ? "" : it.variants[k].file || "";
    const [width,height]=requestSize(node,it);
    if (op !== "t2i" && !base) throw new Error("This action needs a successful base image");
    for (const rid of refs) { const ref = itemById(p,rid); if (!ref?.variants?.[pickedIndex(ref)]?.file) throw new Error(`Reference ${rid} has no successful image`); }
    return { request_id:`rid-${crypto.randomUUID().replace(/-/g,"").slice(0,12)}`, item_id:id, variant_id:it.variants[k].id,
      op,prompt,seed:Math.floor(Math.random()*2000000000)+1,refs,base_file:base,width,height,source_sig:slotSignature(p,id,k,node),
      reference_versions:refs.map(id => { const r = itemById(p,id); return {id,file:r.variants[pickedIndex(r)].file}; }),
      project_key:p.project_key, base_revision:revision(p)+1, status:"generating", previous:structuredClone(it.variants[k]) };
  });
  if (!requests.length) return;
  node._ima.started ||= new Set();for(const r of requests)node._ima.started.add(r.request_id);
  p.pending_requests = requests; writePlan(w,p); render(node);
  try { const result = await fcQueueFixedSeeds([String(node.id)]); if (result === false) throw new Error("Queue declined the request"); }
  catch (e) { failRequests(node,e.message || String(e)); }
}

function failRequests(node,error,promptId = null) {
  change(node,p => {
    const pending = p.pending_requests || [], failed = pending.filter(r => !promptId || !r.prompt_id || r.prompt_id === promptId);
    (p.artist_requests ||= []).push(...failed.map(r => ({...r,status:"error",error})));
    p.pending_requests = pending.filter(r => !failed.includes(r));
  });
}

function undoImage(node,id,k) {
  change(node,p => { const v = itemById(p,id)?.variants?.[k]; if (v?.history?.length) { const previous = v.history.pop(); Object.assign(v,previous); } });
}

// After a render or upload succeeds, attach the asset to the refs of every scene that casts it
// (max MAX_REFS refs per scene, no duplicates). The scene's cast membership is the source of truth
// for which assets belong to which scene; refs only carry the image references.
function autoAttachAssetToScenes(plan, assetId) {
  const asset = itemById(plan, assetId);
  if (!asset?.variants?.[pickedIndex(asset)]?.file) return;
  for (const s of plan.scenes || []) {
    if (!(s.cast || []).map(String).includes(String(assetId))) continue;
    s.refs ||= [];
    if (s.refs.length >= MAX_REFS || s.refs.includes(String(assetId))) continue;
    s.refs.push(String(assetId));
  }
}

function acceptCompletion(node,data) {
  const w = writerNodeOf(node), p = w && readPlan(w); if (!p || data.project_key !== p.project_key) return;
  const request = (p.pending_requests || []).find(r => r.request_id === data.request_id && r.item_id === data.item_id && r.variant_id === data.variant_id && r.source_sig === data.source_sig);
  if (!request || !data.file || /[\\/]/.test(data.file)) return;
  const it = itemById(p,data.item_id), k = it?.variants?.findIndex(v => v.id === data.variant_id);
  if (k == null || k < 0) return;
  // Sibling successes may advance revision. The immutable source signature guards this exact field.
  if (slotSignature(p,it.id,k,node) !== request.source_sig) {
    request.status = "stale"; request.error = "Stale image result; current content kept";
  } else {
    const old = it.variants[k], history = [...(old.history || [])];
    if (old.file) { const {history:_,...prior} = old; history.push(prior); }
    it.variants[k] = {...old,file:data.file,seed:data.seed,status:"done",history};
    autoAttachAssetToScenes(p, it.id);
    it.images_stale = false; request.status = "done";
  }
  (p.artist_requests ||= []).push(request); p.pending_requests = p.pending_requests.filter(r => r !== request);
  writePlan(w,mergeResponse(p,p,revision(p))); refresh(node);
}

async function recoverRequests(node) {
  const w=writerNodeOf(node),p=w&&readPlan(w),pending=(p?.pending_requests || []).filter(r=>!node._ima.started?.has(r.request_id));
  if(!pending.length || node._ima.recovering)return;
  node._ima.recovering=true;
  try {
    const response=await api.fetchApi('/history?max_items=100');if(!response.ok)throw new Error(`History HTTP ${response.status}`);
    const history=await response.json();
    for(const job of Object.values(history))for(const output of Object.values(job.outputs || {}))for(const data of output.sbgen || [])acceptCompletion(node,data);
    const queueResponse=await api.fetchApi('/queue');if(!queueResponse.ok)throw new Error(`Queue HTTP ${queueResponse.status}`);
    const queue=JSON.stringify(await queueResponse.json());
    change(node,current=>{
      const retained=[];
      for(const r of current.pending_requests || []) {
        if(!pending.some(p=>p.request_id===r.request_id)||queue.includes(r.request_id)){retained.push(r);continue;}
        (current.artist_requests ||= []).push({...r,status:'error',error:'Interrupted request; previous image retained. Retry.'});
      }
      current.pending_requests=retained;
    },false);refresh(node);
  } catch(e) {fieldStatus(node,'assets',`Cannot reconcile interrupted image requests: ${e.message}`);}
  finally {node._ima.recovering=false;}
}

function chooseImages(node,id = null) {
  const input = el("input"); input.type = "file"; input.accept = "image/*"; input.multiple = !id;
  input.onchange = async () => { const files = [...input.files]; input.value = ""; await uploadFiles(node,files,id); };
  input.click();
}

async function uploadFiles(node,files,id = null) {
  const target = id || "assets";
  if (!files.length) return;
  if (id && files.length !== 1) { fieldStatus(node,target,"Drop one image here; use Scene Assets for multiple files"); return; }
  if (files.some(f => !["image/png","image/jpeg","image/webp"].includes(f.type))) { fieldStatus(node,target,"Choose PNG, JPEG or WebP images"); return; }
  for (const file of files) {
    const w = writerNodeOf(node); let p = readPlan(w); if (!p) return;
    let aid = id;
    if (!aid) { p = addAsset(p,file.name.replace(/\.[^.]+$/,""),"character",""); aid = p.cast.at(-1).id; writePlan(w,p); }
    const project = p.project_key, base = revision(p);
    fieldStatus(node,aid,"Uploading…");
    try {
      const form = new FormData(); form.append("project_key",project); form.append("asset_id",aid); form.append("image",file,file.name);
      const r = await api.fetchApi("/infinite_movie/artist/asset/upload",{method:"POST",body:form});
      const d = await r.json(); if (!r.ok || d.error || !d.file) throw new Error(d.error || `Upload HTTP ${r.status}`);
      const current = readPlan(w);
      if (current.project_key !== project || revision(current) !== base) throw new Error("Stale upload; current edits kept. Retry.");
      const c = itemById(current,aid); if (!c) throw new Error("Asset was removed");
      c.variants ||= []; const k = pickedIndex(c), old = c.variants[k];
      c.variants[k] = {id:`${aid}-i${k+1}`,file:d.file,seed:0,source:"upload",width:d.width,height:d.height,history:old?.file ? [...(old.history || []),{...old,history:undefined}] : []};
      autoAttachAssetToScenes(current, aid);
      writePlan(w,current); fieldStatus(node,aid,""); refresh(node);
    } catch(e) { fieldStatus(node,aid,e.message || String(e)); refresh(node); }
  }
}

function fileDrop(node,zone,id = null) {
  const external = e => [...(e.dataTransfer?.types || [])].includes("Files");
  zone.addEventListener("dragover",e => { if (external(e)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "copy"; } });
  zone.addEventListener("drop",e => { if (!external(e)) return; e.preventDefault(); e.stopPropagation(); uploadFiles(node,[...e.dataTransfer.files],id); });
}

function sceneAssetsPanel(node,plan) {
  const panel = el("section","ima-assets"), head = el("div","ima-assets-title","Scene Assets"), grid = el("div","ima-assets-grid");
  actionButton(head,"Add asset",() => { const w = writerNodeOf(node), p = readPlan(w); if (p) {writePlan(w,addAsset(p,"New asset","character",""));render(node);} });
  actionButton(head,"Upload images",() => chooseImages(node));
  actionButton(head,"Undo remove",() => change(node,p => {const last = p.asset_archive?.pop();if (last) p.cast.push(last);}));
  actionButton(head,"✎ Write asset prompts",async () => { const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
    const empty = (p.cast || []).filter(c => !String(c.look || "").trim());
    const targets = empty.length ? empty : (p.cast || []);
    for (const c of targets) await regenerateText(node, c.id); });
  actionButton(head,"Generate all assets",() => { const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
    const pairs = (p.cast || []).filter(c => !c.variants?.[pickedIndex(c)]?.file).map(c => [c.id, pickedIndex(c)]);
    if (pairs.length) requestImages(node, pairs); });
  actionButton(head,"Place in scenes",() => change(node,p => { for (const c of p.cast || []) if (c.variants?.[pickedIndex(c)]?.file) autoAttachAssetToScenes(p,c.id); }));
  head.appendChild(statusElement(node,"assets")); panel.append(head,grid); fileDrop(node,panel);
  for (const c of plan?.cast || []) {
    const card = el("div","ima-asset"); card.dataset.asset = c.id;
    const header = el("div","ima-asset-head"), name = el("input"), kind = el("select"); name.value = c.name || ""; name.ariaLabel = "Asset name";
    for (const [value,label] of [["character","Character"],["prop","Prop"],["backdrop","Backdrop"]]) { const o = el("option",null,label);o.value=value;kind.appendChild(o); }
    kind.value = ({person:"character",object:"prop",place:"backdrop"})[c.kind] || c.kind || "character";
    name.oninput = () => change(node,p => {itemById(p,c.id).name=name.value;},false);
    kind.onchange = () => change(node,p => {itemById(p,c.id).kind=kind.value;},false);
    header.append(name,kind); card.appendChild(header);
    const prompt = textField(`${c.id}:look`,c.look,"ima-asset-prompt",value=>change(node,p=>{itemById(p,c.id).look=value;},false));prompt.ariaLabel="Asset prompt";
    const textButtons = el("div","ima-controls"); actionButton(textButtons,String(c.look || "").trim() ? "↻ Rewrite asset prompt" : "✎ Write asset prompt",() => regenerateText(node,c.id));
    card.append(prompt,textButtons,statusElement(node,`${c.id}:look:0`));
    const url = variantUrl(plan,c,pickedIndex(c)),image=imageField(`${c.id}:i${pickedIndex(c)+1}`,url,"ima-asset-preview",c.name || c.id);
    image.ondblclick = (e) => { e.stopPropagation(); chooseImages(node, c.id); };
    image.title = `${c.name || c.id} (double-click to load image)`;
    if (url) {
      image.draggable=true;image.ondragstart=e => {e.dataTransfer.setData("application/x-im-asset",JSON.stringify({id:c.id}));e.dataTransfer.effectAllowed="copy";};
    }
    fileDrop(node,image,c.id); card.appendChild(image);
    const buttons=el("div","ima-controls");actionButton(buttons,"Load",() => chooseImages(node,c.id));
    actionButton(buttons,url ? "Regenerate" : "Generate",() => requestImages(node,[[c.id,pickedIndex(c)]]));
    actionButton(buttons,"Previous",() => change(node,p => {const it=itemById(p,c.id), n=it.variants?.length || 0;if(n)it.pick=(pickedIndex(it)+n-1)%n;}));
    actionButton(buttons,"Next",() => change(node,p => {const it=itemById(p,c.id), n=it.variants?.length || 0;if(n)it.pick=(pickedIndex(it)+1)%n;}));
    actionButton(buttons,"Undo",() => undoImage(node,c.id,pickedIndex(c)));
    actionButton(buttons,c.accepted === false ? "Dismiss" : "Remove",() => change(node,p => {const at=p.cast.findIndex(x=>x.id===c.id);(p.asset_archive ||= []).push(p.cast.splice(at,1)[0]);for(const s of p.scenes)s.refs=(s.refs || []).filter(id=>id!==c.id);}));
    if(c.accepted === false) actionButton(buttons,"Keep",() => change(node,p => {itemById(p,c.id).accepted=true;}));
    if(url)actionButton(buttons,"Save As",() => doSaveAs(plan,c.variants[pickedIndex(c)].file));
    const pending=(plan.pending_requests || []).find(r=>r.item_id===c.id);
    const failed=(plan.artist_requests || []).findLast?.(r=>r.item_id===c.id && r.status!=="done");
    if(pending)buttons.appendChild(el('span','ima-field-status',pending.status || 'pending'));
    else if(failed){buttons.appendChild(el('span','ima-field-status',failed.error || failed.status));actionButton(buttons,'Retry',()=>requestImages(node,[[c.id,pickedIndex(c)]],failed.op));}
    // 1-click scene assignment: toggle the asset in refs (max 4) and cast of a scene, or all scenes.
    const sceneRow = el("div","ima-controls"); sceneRow.appendChild(el("span",null,"Scenes:"));
    const toggleInScenes = sceneIds => change(node,p => {
      for (const sid of sceneIds) {
        const s = itemById(p,sid); if (!s) continue;
        if ((s.refs || []).includes(c.id)) { s.refs = s.refs.filter(id => id !== c.id); s.cast = (s.cast || []).filter(id => id !== c.id); }
        else if ((s.refs || []).length < MAX_REFS) { s.refs = [...(s.refs || []),c.id]; s.cast = [...(s.cast || []),c.id]; }
      }
    });
    for (const [i,s] of (plan?.scenes || []).entries()) {
      const b = actionButton(sceneRow,`#${i+1}`,() => toggleInScenes([s.id]));
      if ((s.refs || []).includes(c.id)) b.style.cssText = "background:#4a4a4a;border-color:#aaa;color:#fff;font-weight:700;";
    }
    actionButton(sceneRow,"All",() => toggleInScenes((plan?.scenes || []).map(s => s.id)));
    card.append(sceneRow,buttons,statusElement(node,c.id)); grid.appendChild(card);
  }
  return panel;
}

function referenceCell(node,plan,scene,sceneIndex) {
  const card=el("div","ima-cell ima-reference");card.dataset.scene=scene?.id || "";
  const refs=scene?.refs || [];
  if (!refs.length) card.appendChild(el("div","ima-reference-empty","Reference"));
  else {
    const grid=el("div","ima-reference-grid");
    for(const [k,id] of refs.entries()) {
      const asset=itemById(plan,id), span=el("span"), img=el("img");img.src=variantUrl(plan,asset,pickedIndex(asset));img.alt=`${k+1}. ${asset?.name || id}`;span.title=k===0 ? `${img.alt} (#1 primary / composition)` : `${img.alt} (click or drag to swap with #1)`;span.tabIndex=0;
      const badge=el("b",null,String(k+1));badge.style.cssText=`position:absolute;left:2px;top:2px;padding:0 4px;font:700 10px/14px system-ui;border-radius:2px;background:${k===0?"#ddd":"#000b"};color:${k===0?"#111":"#ddd"};pointer-events:none;`;
      span.draggable=true;span.ondragstart=e=>{e.dataTransfer.setData("application/x-im-asset",JSON.stringify({id,from:scene.id}));e.dataTransfer.effectAllowed="move";};
      span.ondragover=e=>{if(e.dataTransfer.types.includes("application/x-im-asset")){e.preventDefault();e.stopPropagation();}};
      span.ondrop=e=>{
        if(!e.dataTransfer.types.includes("application/x-im-asset"))return;
        let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
        if(data.from!==scene.id||data.id===id)return;
        e.preventDefault();e.stopPropagation();
        change(node,p=>{const s=itemById(p,scene.id),a=s.refs.indexOf(data.id),b=s.refs.indexOf(id);if(a>=0&&b>=0){(s.ref_undo ||= []).push([...s.refs]);[s.refs[a],s.refs[b]]=[s.refs[b],s.refs[a]];}});
      };
      if(k>0){img.style.cursor="pointer";img.onclick=e=>{e.stopPropagation();change(node,p=>{const s=itemById(p,scene.id),idx=s.refs.indexOf(id);if(idx>0){(s.ref_undo ||= []).push([...s.refs]);[s.refs[0],s.refs[idx]]=[s.refs[idx],s.refs[0]];}});};}
      actionButton(span,"×",() => change(node,p => {const s=itemById(p,scene.id);(s.ref_undo ||= []).push([...s.refs]);s.refs=s.refs.filter(r=>r!==id);}));span.prepend(img,badge);grid.appendChild(span);
    }
    card.appendChild(grid);
  }
  if(scene?.ref_undo?.length)actionButton(card,"Undo",() => change(node,p=>{const s=itemById(p,scene.id);s.refs=s.ref_undo.pop();}));
  card.ondragover=e=>{if(scene && e.dataTransfer.types.includes("application/x-im-asset")){e.preventDefault();e.stopPropagation();card.classList.add("land");}};
  card.ondragleave=()=>card.classList.remove("land");
  card.ondrop=e=>{
    if(!scene || !e.dataTransfer.types.includes("application/x-im-asset"))return;e.preventDefault();e.stopPropagation();card.classList.remove("land");
    let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
    const p=readPlan(writerNodeOf(node)), target=itemById(p,scene.id), asset=itemById(p,data.id);
    if(!asset?.variants?.[pickedIndex(asset)]?.file || data.id===scene.id || (target.refs || []).includes(data.id))return;
    if((target.refs || []).length>=MAX_REFS){card.classList.add("ref-error");card.title=`Maximum ${MAX_REFS} references per scene`;card.appendChild(el("span","ima-field-status",card.title));return;}
    change(node,p=>{const s=itemById(p,scene.id);(s.ref_undo ||= []).push([...(s.refs || [])]);s.refs=[...(s.refs || []),data.id];if(data.from && data.from!==scene.id){const from=itemById(p,data.from);(from.ref_undo ||= []).push([...from.refs]);from.refs=from.refs.filter(id=>id!==data.id);}});
  };
  return card;
}

// ---------------------------------------------------------------------------
// Toolbar actions
// ---------------------------------------------------------------------------

async function doSaveAs(plan, file) {
  try {
    // The native save dialog may stay open for up to an hour; disable the
    // 60 s fetchApi header timeout so the request is not aborted while it is open.
    const r = await api.fetchApi("/infinite_movie/artist/save_as", {
      method: "POST",
      timeoutMs: null,
      body: JSON.stringify({ title: String(plan.title || ""), project_key:plan.project_key, file, suggested_name: file }),
    });
    const d = r.ok ? await r.json() : await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
    if (d.cancelled) return;
    if (!r.ok || d.error || d.ok === false) {
      const msg = d.local === false ? "Save As requires the local Windows ComfyUI session" : (d.error || `HTTP ${r.status}`);
      fcReviewToast(`Save As: ${msg}`, "#d93025");
      return;
    }
    fcReviewToast(`Saved image: ${d.path}`);
  } catch (e) {
    fcReviewToast(`Save As: ${e}`, "#d93025");
  }
}

async function doExport(node) {
  const w = writerNodeOf(node);
  const plan = w && readPlan(w);
  if (!plan) { fcReviewToast("No plan - run the Writer first", "#e68929"); return; }
  const s = settingsOf(node);
  const folder = s ? (imWidget(s, "output_folder")?.value || "") : "";
  try {
    const r = await api.fetchApi("/infinite_movie/artist/export", { method: "POST", body: JSON.stringify({ plan, folder, project_key:plan.project_key }) });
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

// The board re-renders when the plan of the Writer, the film format (Settings) or a reconnect changes.
function signature(node) {
  const w = writerNodeOf(node);
  const link = (n, k) => n?.inputs?.find((i) => i.name === k)?.link;
  const variants = imWidget(node, "image_variants")?.value ?? "";
  const ah = node._ima?.assetsEl?.offsetHeight || 0;
  return [imWidget(w, "plan")?.value, sbSig(node), variants, link(node, "plan"), link(node, "sync"), ah].join("|");
}

export function render(node) {
  const st = node._ima;
  if (!st) return;
  const w = writerNodeOf(node);
  const plan = w ? readPlan(w) : null;
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const cast = plan ? (plan.cast || []).filter((c) => c && typeof c === "object") : [];
  const { iw, ih, row } = sbGeom(node);
  const castOff = 0;
  const counts = gridCounts(node, scenes);
  const columns = counts.prompts + REFERENCE_COLUMNS + counts.images + counts.actions;
  const rows = scenes.length;
  const boardW = columns * GRID_CELL_W + Math.max(0, columns - 1) * GRID_COL_GAP;
  const wpx = up10(2 * SB_MARGIN + boardW);
  st.board.style.width = `${boardW}px`;
  st.board.replaceChildren();
  // Column headers right above Scene 1 (aligned 1:1 with Writer)
  const hdr = el("div", "ima-hdr");
  hdr.style.width = `${boardW}px`;
  const colTitles = [];
  for (let k = 0; k < counts.prompts; k++) colTitles.push(counts.prompts > 1 ? `Prompt ${k + 1}` : "Prompt");
  colTitles.push("References");
  for (let k = 0; k < counts.images; k++) colTitles.push(counts.images > 1 ? `Image ${k + 1}` : "Image");
  for (let k = 0; k < counts.actions; k++) colTitles.push(counts.actions > 1 ? `Director ${k + 1}` : "Director");
  colTitles.forEach((title, idx) => {
    const col = el("div", null, title);
    col.style.left = `${idx * (GRID_CELL_W + GRID_COL_GAP)}px`;
    col.style.width = `${GRID_CELL_W}px`;
    hdr.appendChild(col);
  });
  st.board.appendChild(hdr);
  const sceneTop = up10(SB_HDR_H + 10);
  const ownRowHs = [];
  const rowHs = [];
  const shared = st.size?.sharedRowHs;
  let sceneH = 0;
  for (let i = 0; i < rows; i++) {
    const s = scenes[i] || null;
    const rowEl = sceneRow(node, plan, s, i, counts);
    const ownH = GRID_CELL_H;
    const rowH = GRID_CELL_H;
    ownRowHs.push(ownH);
    rowHs.push(rowH);
    for (const card of rowEl.children) card.style.height = `${rowH}px`;
    rowEl.style.top = `${sceneTop + sceneH}px`;
    sceneH += rowH + GRID_ROW_GAP;
  }
  const assets = sceneAssetsPanel(node, plan);
  st.assetsEl = assets;
  st.board.appendChild(assets);
  const assetsTop = up10(sceneTop + sceneH);
  assets.style.top = `${assetsTop}px`;
  const colsAvail = Math.max(1, Math.floor((boardW + 10) / 200));
  const assetRows = plan?.cast?.length ? Math.ceil(plan.cast.length / colsAvail) : 0;
  const gridH = assetRows ? assetRows * 310 + (assetRows - 1) * 10 : 0;
  const assetsH = assetRows ? up10(40 + gridH) : 40;
  const h = up10(assetsTop + assetsH);
  st.size = { iw, ih, row, castOff, w: wpx, h, ownRowHs, rowHs, domH: up10(SB_TOOLBAR_H + h + 24) };
  // RENDER n: the variants with an empty file (cast + scenes)
  const n = plan ? pendingTargets(node,plan).length : 0;
  st.bRender.textContent = `Generate pending images (${n})`;
  st.status.textContent = !w ? "connect the Writer (sync or plan)"
    : (!plan ? "the plan is empty - run the Writer first"
    : `counts ${counts.prompts}/${counts.images}/${counts.actions} (${countSource(node)})`);
  st.board.style.height = `${h}px`;
  // The board's children are absolutely positioned, so the board (and the .imsb DOM widget) would
  // otherwise shrink to the toolbar width and the variant tiles would overflow the board's right edge.
  // Pin the board to the node width minus the .imsb padding so every tile stays inside it.
  st.board.style.width = `${boardW}px`;
  // Row cards are content-sized and top-aligned; a long prompt grows its own card while short cards
  // remain 200 px tall. Row and column gaps, node dimensions and toolbar offset stay on the 10 px grid.
  // task 196: re-layout the groups (debounced) only when the node size actually changed
  const ow = node.size[0], oh = node.size[1];
  const resized = sbSize(node, wpx);
  st.w = node.size[0];
  if (resized || ow !== node.size[0] || oh !== node.size[1]) fcScheduleLayout();
  node.setDirtyCanvas?.(true, true);
  st.sig = signature(node);
}

// ---------------------------------------------------------------------------
// Extension
// ---------------------------------------------------------------------------

function addArtist(node) {
  if (node._ima) return;
  const root = el("div", "imsb imsb-zero");
  imBindCanvasPan(root);
  const tb = el("div", "imsb-tb");
  const bRender = el("button", null, "Generate pending images (0)");
  bRender.title = "Queue the pending variants (cast + scenes) through the image engine (full queue, like the Director)";
  bRender.onclick = () => {
    const p = readPlan(writerNodeOf(node)); if(!p)return;
    requestImages(node,pendingTargets(node,p)).catch(e=>fcReviewToast(e.message,"#d93025"));
  };
  const bExport = el("button", null, "📂 Export");
  bExport.title = "Export the storyboard (the picked variants + transitions) to the settings output folder";
  bExport.onclick = () => doExport(node);
  const status = el("span", null, "");
  status.style.cssText = "align-self:center;font:12px system-ui;color:#888;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
  tb.append(bRender, bExport, status);
  const board = el("div", "imsb-bd");
  root.append(tb, board);
  const st = node._ima = { root, board, bRender, status, size: null, sig: "", w: 0 };
  node._imaRender = () => render(node);
  const height = () => (st.size?.domH || up10(SB_TOOLBAR_H + 4 * sbGeom(node).row + 24)) + (st._sbPad || 0);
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
    recoverRequests(node);
    const ae = document.activeElement;
    if (ae && st.root.contains(ae) && (ae.isContentEditable || ["SELECT","INPUT","TEXTAREA"].includes(ae.tagName))) return;
    if (signature(node) !== st.sig || Math.abs(node.size[0] - (st.w || 0)) > 1) render(node);
  }, 1000);
  // Completion from expanded Save nodes is not delivered to the visible node's onExecuted hook.
  const completed = event => {
    const detail = event.detail || {};
    if (detail.display_node != null && String(detail.display_node) !== String(node.id)) return;
    for(const data of detail.output?.sbgen || [])acceptCompletion(node,data);
  };
  const failed = event => { const detail=event.detail || {};
    if(detail.node_id != null && String(detail.node_id)!==String(node.id) && !String(detail.node_id).startsWith(`${node.id}_`))return;
    if((readPlan(writerNodeOf(node))?.pending_requests || []).length)failRequests(node,detail.exception_message || "Image execution failed",detail.prompt_id);
  };
  api.addEventListener("executed",completed); api.addEventListener("execution_error",failed); api.addEventListener("execution_interrupted",failed);
  const removed=node.onRemoved;
  node.onRemoved=function(...args){clearInterval(st.timer);api.removeEventListener("executed",completed);api.removeEventListener("execution_error",failed);api.removeEventListener("execution_interrupted",failed);return removed?.apply(this,args);};
  // Empty application canvas is the only drag-out removal target. Escape/outside never changes state.
  const canvas=app.canvas?.canvas;
  const canvasOver=e=>{if(e.dataTransfer?.types?.includes("application/x-im-asset"))e.preventDefault();};
  const canvasDrop=e=>{
    if(!e.dataTransfer?.types?.includes("application/x-im-asset"))return;
    e.preventDefault();let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
    if(!data.from)return;
    const point=app.canvas.convertEventToCanvasOffset?.(e);
    if(point && app.graph.getNodeOnPos?.(point[0],point[1]))return;
    change(node,p=>{const s=itemById(p,data.from);if(s){(s.ref_undo ||= []).push([...s.refs]);s.refs=s.refs.filter(id=>id!==data.id);}});
  };
  canvas?.addEventListener("dragover",canvasOver);canvas?.addEventListener("drop",canvasDrop);
  const oldRemoved=node.onRemoved;node.onRemoved=function(...args){canvas?.removeEventListener("dragover",canvasOver);canvas?.removeEventListener("drop",canvasDrop);return oldRemoved?.apply(this,args);};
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
