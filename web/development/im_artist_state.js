// Artist board state (split from im_artist.js): the pure plan/variant/geometry helpers that read and
// write the Writer's `plan` JSON widget (one source of truth). No DOM building and no network calls
// here; the UI (im_artist.js) and the API/upload/save layer (im_artist_io.js) build on top of these
// helpers. The layout CSS lives in im_ui_grid.js (injected by im_artist.js).
import { api } from "../../../scripts/api.js";
import { getLink, imWidget, settingsNodeOf } from "../im_common.js";
import { sbSig } from "./im_sb_geom.js";
import { revision } from "./im_storyboard_state.js";
import { cleanTitle } from "./im_sb_variants.js";

// Data limits (not layout): the layout constants and every size/padding/font/color are in im_ui_grid.js.
const MAX_VARIANTS = 4, MAX_REFS = 3;
const REFERENCE_COLUMNS = 1;

export { MAX_REFS, REFERENCE_COLUMNS };

// ---------------------------------------------------------------------------
// Plan: read/write the JSON widget `plan` of the connected Writer (one source of truth).
// ---------------------------------------------------------------------------

// The connected Writer: the plan input first, then the sync input (the origin node of the link).
export function writerNodeOf(node) {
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
export function settingsOf(node) {
  return settingsNodeOf(writerNodeOf(node) || node);
}

export function readPlan(w) {
  const v = imWidget(w, "plan")?.value;
  if (!v) return null;
  try {
    const d = JSON.parse(v);
    return d && typeof d === "object" && !Array.isArray(d) && Array.isArray(d.scenes) ? d : null;
  } catch {
    return null;   // broken JSON: shown as empty, the next write replaces it
  }
}

export function writePlan(w, plan) {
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
export function itemById(plan, id) {
  for (const c of plan.cast || []) if (c && typeof c === "object" && String(c.id || "") === String(id)) return c;
  for (const s of plan.scenes || []) if (s && typeof s === "object" && String(s.id || "") === String(id)) return s;
  return null;
}

// The picked variant index (artist_nodes._picked_variant): pick, out of range -> the last one.
export function pickedIndex(item) {
  const n = Array.isArray(item?.variants) ? item.variants.length : 0;
  let pick = parseInt(item?.pick, 10);
  if (!Number.isInteger(pick) || pick < 0 || pick >= n) pick = Math.max(0, n - 1);
  return pick;
}

// The /view URL of a variant file: <output>/Infinite Movie/Storyboards/<clean title>/work/<file>
// (artist_nodes.work_dir + the <id>_<seed>.png naming), type=output.
export function variantUrl(plan, item, k) {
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
export function imagePrompt(plan, k) {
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
export function sceneOp(s) {
  const refs = (s.refs || []).map(String);
  if (!refs.length) return "t2i";
  const e = String(s.edit || "").trim().toLowerCase();
  return e === "closer" || e === "wider" ? e : "edit";
}

// Append {file:"", seed, op} (max 4, the oldest unpicked one is dropped), pick = the new variant.
export function pushVariant(item, op) {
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
export function popVariant(item) {
  const v = Array.isArray(item.variants) ? item.variants : [];
  if (!v.length) return;
  v.pop();
  const p = parseInt(item.pick, 10);
  item.pick = Number.isInteger(p) && p < v.length ? p : Math.max(0, v.length - 1);
}

export function sceneImagePrompt(plan, scene, index) {
  const rows = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  let pick = parseInt(scene?.prompt_pick, 10);
  if (!Number.isInteger(pick) || pick < 0 || pick >= rows.length) pick = 0;
  return String(rows[pick]?.text || scene?.edit || imagePrompt(plan, index) || "").trim();
}

// Mirrors settings_nodes.resolve_size and artist_nodes.image_size (32px grid, <=1MP).
export function requestSize(node, it) {
  if (["character", "prop"].includes(it.kind)) return [1024, 1024];
  const s = settingsOf(node), match = String(imWidget(s, "aspect")?.value || "4:5").match(/^(\d+):(\d+)/), rw = Number(match?.[1] || 4), rh = Number(match?.[2] || 5);
  const r32 = v => Math.max(32, Math.round(v / 32) * 32), long = r32(Number(imWidget(s, "long_side")?.value || 960));
  let width = rw >= rh ? long : r32(long * rw / rh), height = rw >= rh ? r32(long * rh / rw) : long;
  if (width * height > 1024 * 1024) { const scale = Math.sqrt(1024 * 1024 / (width * height)); width = r32(Math.trunc(width * scale)); height = r32(Math.trunc(height * scale)); }
  return [width, height];
}

export function slotSignature(p, id, k, node = null) {
  const it = itemById(p, id); if (!it) return "";
  return JSON.stringify({ prompt: id.startsWith("c") ? it.look : sceneImagePrompt(p, it, p.scenes.indexOf(it)), shot: it.shot,
    style: it.style || p.style || "", dimensions: node ? requestSize(node, it) : null,
    refs: (it.refs || []).map(id => { const r = itemById(p, id); return [id, r?.variants?.[pickedIndex(r)]?.file || ""]; }),
    slot: it.variants?.[k]?.id || `${id}-i${k + 1}` });
}

// After a render or upload succeeds, attach the asset to the refs of every scene that casts it
// (max MAX_REFS refs per scene, no duplicates). The scene's cast membership is the source of truth
// for which assets belong to which scene; refs only carry the image references.
export function autoAttachAssetToScenes(plan, assetId) {
  const asset = itemById(plan, assetId);
  if (!asset?.variants?.[pickedIndex(asset)]?.file) return;
  for (const s of plan.scenes || []) {
    if (!(s.cast || []).map(String).includes(String(assetId))) continue;
    s.refs ||= [];
    if (s.refs.length >= MAX_REFS || s.refs.includes(String(assetId))) continue;
    s.refs.push(String(assetId));
  }
}

export function nodeIndex(node, id) { return readPlan(writerNodeOf(node)).scenes.findIndex(s => s.id === id); }

// The board re-renders when the plan of the Writer, the film format (Settings) or a reconnect changes.
export function signature(node) {
  const w = writerNodeOf(node);
  const link = (n, k) => n?.inputs?.find((i) => i.name === k)?.link;
  const variants = imWidget(node, "image_variants")?.value ?? "";
  return [imWidget(w, "plan")?.value, sbSig(node), variants, link(node, "plan"), link(node, "sync")].join("|");
}

export function gridCounts(node, scenes) {
  const raw = parseInt(imWidget(node, "image_variants")?.value, 10);
  const images = Number.isInteger(raw) && raw > 0 ? Math.max(1, Math.min(4, raw)) : 1;
  return {
    prompts: 1,
    images,
    actions: 1,
  };
}
