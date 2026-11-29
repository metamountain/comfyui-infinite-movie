// Writer plan helpers (split from im_writer.js): read/write of the JSON widget `plan` (the same
// contract story_writer.py keeps, plus the 213 state fields of storyboard_plan.py), the pure
// plan/config mirrors of the Python side, and the small DOM utilities shared by the board builders
// (im_writer.js) and the stage layer (im_writer_stages.js).
//
// Pure data layer: no extension registration, no board rendering, and no import of im_writer.js.
import { api } from "../../../scripts/api.js";
import { imWidget } from "../im_common.js";
import { cleanTitle } from "./im_sb_variants.js";
import { revision, SCENE_DEFAULT } from "./im_storyboard_state.js";

// The 11 "Einstellung" values of the storyboard skill (storyboard_skill.SHOTS, line 65) - no GET route
// exists for them and writer_nodes.py may not be modified, hence hardcoded here in dropdown order.
export const SHOTS = ["auto", "wide", "two-shot", "medium", "over the shoulder", "close-up",
  "extreme close-up", "insert", "low angle", "overhead", "POV"];

export const CAMERA_KEYS = ["shot", "angle", "height", "lens", "movement"];

export const el = (tag, cls, txt) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  return e;
};

let _measure = null;
export function measureCell(text, width) {
  if (!_measure) {
    _measure = document.createElement("div");
    _measure.style.cssText = "position:fixed;visibility:hidden;top:0;left:0;box-sizing:border-box;" +
      "font:12px system-ui;padding:4px;border:1px solid #444;white-space:pre-wrap;word-break:break-word;";
    document.body.appendChild(_measure);
  }
  _measure.style.width = `${width}px`;
  _measure.textContent = String(text || "");
  return _measure.offsetHeight;
}

// ---------------------------------------------------------------------------
// Plan: read/write the JSON widget `plan` (the same contract story_writer.py keeps, plus the 213
// state fields of storyboard_plan.py).
// ---------------------------------------------------------------------------

export function readPlan(node) {
  const v = imWidget(node, "plan")?.value;
  if (!v) return null;
  try {
    const d = JSON.parse(v);
    return d && typeof d === "object" && !Array.isArray(d) && Array.isArray(d.scenes) ? d : null;
  } catch {
    return null;   // broken JSON: shown as empty, the next write replaces it
  }
}

export function writePlan(node, plan) {
  const w = imWidget(node, "plan");
  if (!w) return;
  const text = plan == null ? "" : JSON.stringify(plan);
  if (w.value === text) return;
  const old = w.value;
  w.value = text;
  w.callback?.(text);
  node.onWidgetChanged?.("plan", text, old, w);
  node.graph?.incrementVersion?.();
}

// A local user change that no P1 helper covers (a variant text edit, a lock toggle): advance the
// revision so a late LLM answer computed on the old revision is not merged over it (P1 handoff).
export function bumpLocal(plan) {
  plan.revision = revision(plan) + 1;
}

export function sceneCountOf(node) {
  const plan = readPlan(node);
  if (plan) return plan.scenes.filter((s) => s && typeof s === "object").length;
  return parseInt(imWidget(node, "scenes")?.value, 10) || SCENE_DEFAULT;
}

// JS mirror of story_writer.image_prompt (line 426): "<camera>: <subject>, <action>, <object>.
// <Name>: <look>, <state>. … the <name> from image N. Foreground: … Background: … Style: …"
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
  const hasContent = !!(head || castParts.length || fg || bg);
  const sty = hasContent ? (String(s.style || "").trim() || String(plan.style || "").trim()) : "";
  const tail = (fg ? [`Foreground: ${fg}`] : []).concat(bg ? [`Background: ${bg}`] : [], sty ? [`Style: ${sty}`] : []);
  return (head ? [head] : []).concat(castParts, tail).map((p) => `${p}.`).join(" ");
}

// The picked variant (artist_nodes._picked_variant, line 147): variants[pick], out of range -> last.
export function pickedVariant(item) {
  const variants = Array.isArray(item?.variants) ? item.variants.filter((v) => v && typeof v === "object") : [];
  if (!variants.length) return null;
  let pick = parseInt(item.pick, 10);
  if (!Number.isInteger(pick)) pick = 0;
  if (pick < 0 || pick >= variants.length) pick = variants.length - 1;
  return variants[pick];
}

// The Artist image of the scene: <output>/Infinite Movie/Storyboards/<clean title>/work/<file>
// (artist_nodes.work_dir + the <id>_<seed>.png naming), type=output.
export function sceneImageUrl(plan, s) {
  const file = String(pickedVariant(s)?.file || "").trim();
  if (!file) return "";
  const sub = `Infinite Movie/Storyboards/${plan.project_key || cleanTitle(plan.title)}/work`;
  return api.apiURL(`/view?filename=${encodeURIComponent(file)}&subfolder=${encodeURIComponent(sub)}&type=output`);
}
