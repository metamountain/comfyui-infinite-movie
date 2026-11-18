// Writer plan UI (task 178, 195, 213-P3): the storyboard plan of the Writer node (InfiniteMovieWriter)
// as a board: toolbar (scene count -/value/+ 1-12 + "✎ Write scenes"/"↻ Regenerate scenes" = stages
// beats -> fields + "✎ Image prompts" = the image_prompts stage of every scene + "✎ Director prompts"
// = the action_prompts stage of every scene incl. the last), a cast bar (name: look per figure + ↻ per
// figure), and one row per scene: number tile (the Artist image of the picked variant, else gray) +
// prompt box of the SAME height (shot select + ↻ rewrite, the beat, the editable image prompt) + the
// text drafts A-D (click = pick via the writer route, the picked one from scene.draft_pick) + the image
// prompt variants (text edit, lock, stale, per-variant ↻ regenerate via variant_id, click head = pick:
// prompt_pick, the text becomes edit) + the Director/action variants (same controls, action_pick, the
// text becomes transition). The plan is JSON in the widget `plan` (contract v1 + the 213 state fields);
// every mutation goes through the P1 helpers (im_storyboard_state.js, mirrors storyboard_plan.py):
// scene count via setSceneCount (archive/restore, stable ids), picks via setVariantPick (clears the
// dormant archived pick), answers only via mergeResponse/mergeSceneResponse correlated with BOTH the
// base revision captured before the POST and the project_key. The LLM stages run in the browser via
// POST /infinite_movie/writer/stage and /pick (writer_nodes.py) with llm = the LLM of the settings
// chain. CSS of the Director board (.imsb-*) comes from im_storyboard.js (import, not copy).
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fcReviewToast, imWidget, llmCfgOf, llmNodeOf, promptsNodeOf, settingsNodeOf, writerPromptConfig } from "./im_common.js";
import { imToggleWidget } from "./im_settings.js";
import "./im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-cnt, .imsb-pp)
import { cleanTitle } from "./im_sb_variants.js";
import { SB_GAP, SB_MARGIN, SB_CELL_W, SB_CELL_H, SB_PROMPT_W, SB_DRAFT_W, SB_TOOLBAR_H, SB_HDR_H, sbGeom, sbSig, up10, up100, sbSize } from "./im_sb_geom.js";
import { createStoryBatchPanel } from "./im_writer_batch.js";
import { fcScheduleLayout, fcWorkflowLayout } from "./infinite_movie_layout.js";
import {
  SCENE_MIN, SCENE_MAX, SCENE_DEFAULT,
  revision, clampSceneCount, clampVariantCount, setSceneCount, setVariantPick,
  mergeResponse, mergeSceneResponse,
} from "./im_storyboard_state.js";

// 10 px grid: positions and sizes on 10 px. The board geometry (tile iw x ih, row = ih + 10, film format
// from the Settings node) is the Director/Cut height system (im_sb_geom.js).
const CAST_H = 30;   // cast bar (name: look per figure + a rewrite button)
const IMW_VAR_W = 240; // unified 240px (4:3) column width matching Artist grid cells

// Draft boxes A-D (text): the letter in its own 18 px head row, the text below, the picked one outlined
// black. Variant boxes (image prompts / Director actions): number + stale badge + lock + regenerate in
// the 18 px head row (click head = pick), the editable text below, the picked one outlined black, a
// locked one darkened.
const CSS = `
.imw-d { position:absolute; background:#1b1b1b; border:1px solid #444; border-radius:3px; display:flex;
  flex-direction:column; cursor:pointer; overflow:visible; }
.imw-d .hd { height:18px; line-height:18px; font:700 11px system-ui; color:#aaa; padding:0 5px; flex:none; }
.imw-d .tx { flex:1; min-height:0; overflow:visible; font:12px system-ui; color:#ddd; padding:4px;
  white-space:pre-wrap; word-break:break-word; }
.imw-d.sel { border:3px solid #000; }
.imw-v { position:absolute; background:#1b1b1b; border:1px solid #444; border-radius:3px; display:flex;
  flex-direction:column; cursor:pointer; overflow:visible; }
.imw-v .hd { height:18px; flex:none; display:flex; align-items:center; gap:5px; font:700 11px system-ui;
  color:#8a8a8a; padding:0 5px; }
.imw-v .st { font:700 9px system-ui; color:#999; background:#333; border-radius:2px; padding:0 4px; }
.imw-v .lk { margin-left:auto; font:11px system-ui; }
.imw-v .rg { font:11px system-ui; padding:0 2px; }
.imw-v .tx { flex:1; min-height:0; overflow:visible; font:12px system-ui; color:#ccc; padding:4px;
  white-space:pre-wrap; word-break:break-word; outline:none; }
.imw-v .tx:focus { border:1px solid #a78756; }
.imw-v.sel { border:3px solid #000; }
.imw-v.lk { background:#242424; }
.imw-v.lk .tx { color:#999; }
.imw-a .hd { color:#7f9fc0; }
.imw-cnt { display:flex; align-items:center; gap:6px; }
.imw-cnt input { width:48px; background:#1b1b1b; color:#ddd; border:1px solid #444; border-radius:3px;
  font:600 12px system-ui; padding:2px 3px; }
.imw-cnt b { cursor:pointer; padding:0 3px; }
.imw-cnt b:disabled { opacity:.38; cursor:default; }
.imsb-pp button { height:18px; padding:0 7px; margin-left:8px; font:600 10px system-ui; }
.imw-btn-primary { background:#353535 !important; border:1px solid #6a6a6a !important; color:#f0f0f0 !important;
  font-weight:700 !important; padding:0 12px !important; border-radius:4px !important; }
.imw-btn-primary:hover:not(:disabled) { background:#444 !important; border-color:#888 !important; }
.imw-hdr { position:absolute; top:0; left:0; height:${SB_HDR_H}px; display:flex; align-items:center;
  font:700 11px system-ui; color:#9a9a9a; text-transform:uppercase; letter-spacing:.05em;
  border-bottom:1px solid #383838; }
.imw-hdr > div { position:absolute; top:0; height:${SB_HDR_H}px; line-height:${SB_HDR_H}px;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; padding:0 4px; box-sizing:border-box; }
.imw-sc { position:absolute; background:#1b1b1b; border:1px solid #444; border-radius:3px; display:flex;
  flex-direction:column; padding:6px; box-sizing:border-box; gap:6px; overflow:hidden; }
.imw-sc .hd { height:22px; flex:none; display:flex; align-items:center; gap:6px; font:700 12px system-ui; color:#ddd; }
.imw-sc .beat { flex:1; min-height:0; overflow:auto; font:12px/1.35 system-ui; color:#ccc;
  white-space:pre-wrap; word-break:break-word; }
`;
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: CSS }));

// The 11 "Einstellung" values of the storyboard skill (storyboard_skill.SHOTS, line 65) - no GET route
// exists for them and writer_nodes.py may not be modified, hence hardcoded here in dropdown order.
const SHOTS = ["auto", "wide", "two-shot", "medium", "over the shoulder", "close-up",
  "extreme close-up", "insert", "low angle", "overhead", "POV"];

const CAMERA_KEYS = ["shot", "angle", "height", "lens", "movement"];

const el = (tag, cls, txt) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  return e;
};

let _measure = null;
function measureCell(text, width) {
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

function readPlan(node) {
  const v = imWidget(node, "plan")?.value;
  if (!v) return null;
  try {
    const d = JSON.parse(v);
    return d && typeof d === "object" && !Array.isArray(d) && Array.isArray(d.scenes) ? d : null;
  } catch {
    return null;   // broken JSON: shown as empty, the next write replaces it
  }
}

function writePlan(node, plan) {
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
function bumpLocal(plan) {
  plan.revision = revision(plan) + 1;
}

function sceneCountOf(node) {
  const plan = readPlan(node);
  if (plan) return plan.scenes.filter((s) => s && typeof s === "object").length;
  return parseInt(imWidget(node, "scenes")?.value, 10) || SCENE_DEFAULT;
}

// JS mirror of story_writer.image_prompt (line 426): "<camera>: <subject>, <action>, <object>.
// <Name>: <look>, <state>. … the <name> from image N. Foreground: … Background: … Style: …"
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

// The picked variant (artist_nodes._picked_variant, line 147): variants[pick], out of range -> last.
function pickedVariant(item) {
  const variants = Array.isArray(item?.variants) ? item.variants.filter((v) => v && typeof v === "object") : [];
  if (!variants.length) return null;
  let pick = parseInt(item.pick, 10);
  if (!Number.isInteger(pick)) pick = 0;
  if (pick < 0 || pick >= variants.length) pick = variants.length - 1;
  return variants[pick];
}

// The Artist image of the scene: <output>/Infinite Movie/Storyboards/<clean title>/work/<file>
// (artist_nodes.work_dir + the <id>_<seed>.png naming), type=output.
function sceneImageUrl(plan, s) {
  const file = String(pickedVariant(s)?.file || "").trim();
  if (!file) return "";
  const sub = `Infinite Movie/Storyboards/${plan.project_key || cleanTitle(plan.title)}/work`;
  return api.apiURL(`/view?filename=${encodeURIComponent(file)}&subfolder=${encodeURIComponent(sub)}&type=output`);
}

// ---------------------------------------------------------------------------
// Writer routes (writer_nodes.py): the plan dict in, the new plan JSON string out.
// ---------------------------------------------------------------------------

async function postRoute(path, body) {
  const r = await api.fetchApi(path, { method: "POST", body: JSON.stringify(body) });
  let d = null;
  try { d = await r.json(); } catch { /* non-JSON body (e.g. a server error page) */ }
  // Non-OK: surface the server's own message when it sent one - the pbar shows it.
  if (!r.ok) throw new Error(`${path} failed (HTTP ${r.status}${d && d.error ? `: ${d.error}` : ""})`);
  if (!d) throw new Error(`${path} failed (HTTP ${r.status})`);
  if (d.error) throw new Error(d.error);
  if (typeof d.plan !== "string") throw new Error(`${path} returned no plan`);
  return JSON.parse(d.plan);
}

function writerLlm(node) {
  const s = settingsNodeOf(node);
  const sm = llmNodeOf(s);
  if (!sm) throw new Error("plug an LLM node into Settings › LLM - the Writer uses it");
  const cfg = llmCfgOf(sm);
  if (!cfg) throw new Error("LLM: the endpoint is empty");
  // The Writer's own textareas win; an empty field falls back to the Story Prompts node plugged
  // into Settings › prompts (storyboard_instruction = scene planning, instruction = per-shot prompts).
  const p = promptsNodeOf(s);
  const stored = writerPromptConfig(node);
  return {
    ...cfg,
    scene_instructions: stored.scene_instructions || String(imWidget(p, "storyboard_instruction")?.value ?? ""),
    prompt_instructions: stored.prompt_instructions || String(imWidget(p, "instruction")?.value ?? ""),
  };
}

function promptInstructions(node) {
  const panel = el("div", "imw-instructions");
  panel.style.cssText = "margin:16px 0 0;padding:10px;background:#171717;border:1px solid #383838;border-radius:4px;";
  const head = el("div", null);
  head.style.cssText = "display:flex;align-items:center;gap:10px;margin-bottom:8px;";
  const heading = el("span", null, "Prompt Instructions");
  heading.style.cssText = "font:700 12px system-ui;color:#f0f0f0;";
  heading.title = "Optional custom LLM instructions for this Writer. Leave empty to use the built-in defaults.";
  const restore = el("button", null, "↺ Restore defaults");
  restore.type = "button";
  restore.style.cssText = "margin-left:auto;height:26px;border-radius:4px;border:1px solid #4a4a4a;background:#2b2b2b;color:#ddd;cursor:pointer;font:600 11px system-ui;padding:0 10px;";
  restore.title = "Clear custom instructions and restore the built-in defaults";
  restore.onclick = () => {
    node.properties ||= {};
    node.properties.im_writer_prompts = { scene_instructions: "", prompt_instructions: "" };
    for (const ta of panel.querySelectorAll("[data-instruction]")) ta.value = "";
    node.graph?.change?.();
    render(node);
  };
  head.append(heading, restore);
  panel.appendChild(head);
  const meta = [
    ["scene_instructions", "Scene instructions",
     "Custom LLM system instructions for scene planning (beats & fields). Empty = built-in Storyboard instructions."],
    ["prompt_instructions", "Image and Director prompt instructions",
     "Custom LLM system instructions for Image & Director/motion prompts. Empty = built-in prompt rules."],
  ];
  for (const [key, title, tip] of meta) {
    const label = el("label", null, title);
    label.title = tip;
    Object.assign(label.style, { display: "block", marginTop: "8px", font: "600 11px system-ui", color: "#bbb" });
    const input = el("textarea", "imsb-p");
    input.placeholder = "Use built-in instructions";
    input.title = tip;
    Object.assign(input.style, { display: "block", width: "100%", minHeight: "72px", marginTop: "4px",
      boxSizing: "border-box", resize: "vertical", overflow: "auto", background: "#202020",
      color: "#e3e3e3", border: "1px solid #484848", borderRadius: "3px", padding: "6px", font: "12px/1.4 system-ui" });
    input.dataset.instruction = key;
    input.addEventListener("input", () => {
      node.properties ||= {};
      node.properties.im_writer_prompts = { ...writerPromptConfig(node), [key]: input.value };
      node.graph?.change?.();
      render(node);
    });
    label.appendChild(input);
    panel.appendChild(label);
  }
  return panel;
}

// The variant counts + render format for the stage routes (223: the counts are fixed to 1;
// aspect / long_side from the Settings widgets).
function stageCounts(node) {
  const s = settingsNodeOf(node);
  const v = (k) => imWidget(s, k)?.value;
  return {
    image_prompt_count: 1,
    director_prompt_count: 1,
    aspect: String(v("aspect") || ""),
    long_side: String(v("long_side") || ""),
  };
}

// One LLM stage of the plan (POST /infinite_movie/writer/stage). The base revision is captured BEFORE
// the POST; the answer is only applied through the P1 merge helpers when the plan it was computed on
// is still current (revision + project_key) - a late answer after a user edit is discarded, the
// previous text stays. sceneId -> mergeSceneResponse (only that scene is taken from the answer, the
// other scenes keep the user's uploads/refs/edits).
async function runStage(node, name, { only = "", counts = null, variantId = "", sceneId = null } = {}) {
  const plan = readPlan(node);
  const base = plan ? revision(plan) : 0;
  const seed = { story: imWidget(node, "story")?.value || "", scenes: imWidget(node, "scenes")?.value || SCENE_DEFAULT,
                 style: imWidget(node, "style")?.value || "", title: imWidget(node, "title")?.value || "" };
  const next = await postRoute("/infinite_movie/writer/stage",
    { stage: name, plan: plan || "", only, llm: writerLlm(node), seed, counts, variant_id: variantId });
  const current = readPlan(node);
  const merged = !current ? next
    : (sceneId ? mergeSceneResponse(current, next, base, sceneId) : mergeResponse(current, next, base));
  writePlan(node, merged);
  return merged;
}

// One named action: pending state in the pbar, all controls guarded while it runs, a scoped retry
// when it fails (only this action is retried). The previous plan text is kept on failure - a failed
// or stale answer is never merged.
async function runAction(node, label, fn) {
  const st = node._imw;
  if (st.busy) return;
  st.busy = true;
  st.error = null;
  st.phase = `${label}…`;
  paintPbar(node);
  setBusyControls(node, true);
  try {
    await fn();
  } catch (e) {
    st.error = { label, message: String(e.message || e), fn: () => runAction(node, label, fn) };
    paintPbar(node);
    fcReviewToast(`${label}: ${e.message || e}`, "#d93025");
  } finally {
    st.busy = false;
    setBusyControls(node, false);
    paintPbar(node);
    if (!focusedInBoard(node)) render(node);
  }
}

function setBusyControls(node, on) {
  const st = node._imw;
  for (const b of st.root.querySelectorAll("button, select")) b.disabled = on;
}

// A focused editor inside the board (editable text, select, input, textarea): re-rendering would
// rebuild the DOM and lose the caret, so progress updates wait for the blur (the 1-s signature timer
// picks the change up then).
function focusedInBoard(node) {
  const ae = document.activeElement;
  return !!(ae && node._imw.root.contains(ae) &&
    (ae.isContentEditable || ae.tagName === "SELECT" || ae.tagName === "INPUT" || ae.tagName === "TEXTAREA"));
}

function paintPbar(node) {
  const st = node._imw;
  const pbar = st.pbar;
  pbar.replaceChildren();
  if (st.error) {
    pbar.style.visibility = "visible";
    const msg = el("span", null, `✗ ${st.error.label}: ${st.error.message}`);
    msg.title = st.error.message;
    const retry = el("button", null, "retry");
    retry.title = `Retry: ${st.error.label}`;
    retry.onclick = () => { const fn = st.error.fn; st.error = null; paintPbar(node); fn(); };
    pbar.append(msg, retry);
  } else if (st.busy) {
    pbar.style.visibility = "visible";
    pbar.appendChild(el("span", null, st.phase || "working…"));
  } else {
    pbar.style.visibility = "hidden";
  }
}

function setPhase(node, text) {
  const st = node._imw;
  st.phase = text;
  if (st.busy) paintPbar(node);
}

// ---------------------------------------------------------------------------
// Board geometry + render
// ---------------------------------------------------------------------------

// The board re-renders when the plan, the scene count or the film format (Settings) changes - no button needed.
function signature(node) {
  return [imWidget(node, "plan")?.value, imWidget(node, "batch")?.value, imWidget(node, "story")?.value,
    imWidget(node, "title")?.value, imWidget(node, "style")?.value, imWidget(node, "scenes")?.value, sbSig(node)].join("|");
}

// Write scenes / Regenerate scenes: the full 5-stage pipeline
// (beats -> cast -> fields -> image_prompts -> action_prompts).
async function writeScenes(node) {
  const plan = readPlan(node);
  if (!plan && !String(imWidget(node, "story")?.value || "").trim()) {
    fcReviewToast("Write a story first", "#e68929");
    return;
  }
  const counts = stageCounts(node);
  const stages = [
    ["beats", undefined],
    ["cast", undefined],
    ["fields", undefined],
    ["image_prompts", { counts }],
    ["action_prompts", { counts }],
  ];
  await runAction(node, "Write scenes", async () => {
    for (let i = 0; i < stages.length; i++) {
      const [stage, extra] = stages[i];
      setPhase(node, `${stage} (${i + 1}/${stages.length})…`);
      await runStage(node, stage, extra);
    }
  });
}

// Image prompts of EVERY scene (stage image_prompts, only="" -> the route loops all scenes),
// one prompt per scene (223: the count is fixed to 1).
async function imagePrompts(node) {
  const n = sceneCountOf(node);
  await runAction(node, "Image prompts", async () => {
    setPhase(node, `image prompts · scene 1/${n}…`);
    await runStage(node, "image_prompts", { counts: stageCounts(node) });
  });
}

// Director/action prompts of EVERY scene incl. the last one (stage action_prompts, 193),
// one prompt per scene (223: the count is fixed to 1).
async function directorPrompts(node) {
  const n = sceneCountOf(node);
  await runAction(node, "Director prompts", async () => {
    setPhase(node, `director prompts · scene 1/${n}…`);
    await runStage(node, "action_prompts", { counts: stageCounts(node) });
  });
}

// Pick a text draft: the writer route restores the draft's fields and sets draft_pick (213: separate
// from the image pick - the picked image, files and refs are never touched).
async function pickDraft(node, sid, i) {
  const plan = readPlan(node);
  if (!plan) return;
  await runAction(node, "Draft pick", async () => {
    setPhase(node, `draft ${"ABCD"[i]} of ${sid}…`);
    const base = revision(plan);
    const next = await postRoute("/infinite_movie/writer/pick", { plan, sid, i });
    const current = readPlan(node);
    writePlan(node, current ? mergeSceneResponse(current, next, base, sid) : next);
  });
}

// Pick a variant (P1 setVariantPick: the explicit selection clears the dormant archived pick, the
// serialized selection metadata is preserved) and carry the effective text along: image_prompt ->
// scene.edit (the Artist's render path, on every scene), action -> scene.transition (the exported
// <title>_NN.txt).
function pickVariant(node, sid, kind, k) {
  const plan = readPlan(node);
  const key = kind === "image_prompt" ? "prompt_variants" : "action_variants";
  const sc = plan?.scenes?.find((s) => String(s.id) === sid);
  const v = sc && Array.isArray(sc[key]) ? sc[key][k] : null;
  if (!sc || !v) return;
  try {
    const np = setVariantPick(plan, sid, kind, k);
    const nsc = np.scenes.find((s) => String(s.id) === sid);
    if (kind === "image_prompt") nsc.edit = String(v.text || "");
    else nsc.transition = String(v.text || "");
    writePlan(node, np);
  } catch (e) {
    fcReviewToast(`Variant pick: ${e}`, "#d93025");
  }
  render(node);
}

// Lock/unlock one variant: only the variant's `locked` field changes (plus the revision); the next
// stage keeps a locked text and rewrites the unlocked slots.
function toggleVariantLock(node, sid, kind, k) {
  const plan = readPlan(node);
  const key = kind === "image_prompt" ? "prompt_variants" : "action_variants";
  const sc = plan?.scenes?.find((s) => String(s.id) === sid);
  const v = sc && Array.isArray(sc[key]) ? sc[key][k] : null;
  if (!v || typeof v !== "object") return;
  v.locked = !v.locked;
  bumpLocal(plan);
  writePlan(node, plan);
  render(node);
}

// The targeted single-slot regeneration of one variant (213): the stage with variant_id
// <scene-id>-<p|a><n> rewrites exactly that one unlocked slot, nothing else changes.
async function regenVariant(node, sid, kind, k, sceneNo) {
  const letter = kind === "image_prompt" ? "p" : "a";
  const variantId = `${sid}-${letter}${k + 1}`;
  const label = `Regenerate ${kind === "image_prompt" ? "image prompt" : "action"} ${k + 1} of scene ${sceneNo}`;
  await runAction(node, label, async () => {
    setPhase(node, `scene ${sceneNo} · ${variantId}…`);
    await runStage(node, kind === "image_prompt" ? "image_prompts" : "action_prompts",
      { counts: stageCounts(node), variantId, sceneId: sid });
  });
}

// Rewrite one scene (stage fields, only=<scene id>): the backend snapshots the scene into its drafts
// first, so the previous text stays reachable.
async function rewriteScene(node, s, i) {
  await runAction(node, `Rewrite scene ${i + 1}`, async () => {
    setPhase(node, `scene ${i + 1} · fields…`);
    await runStage(node, "fields", { only: s.id, sceneId: s.id });
  });
}

// Rewrite one cast figure (stage cast, only=<cast id>).
async function rewriteCast(node, c) {
  await runAction(node, `Cast ${c.name || c.id}`, async () => {
    setPhase(node, `cast · ${c.id}…`);
    await runStage(node, "cast", { only: c.id });
  });
}

function castBar(node, plan, cast) {
  const bar = el("div", "imsb-tb");
  bar.style.height = `${CAST_H}px`;
  for (const c of cast) {
    const label = el("span", null, `${c.name || c.id}: ${c.look || ""}`.trim());
    label.style.cssText = "flex:1;min-width:0;max-width:220px;font:600 11px system-ui;color:#ddd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
    label.title = `${c.name || c.id}: ${c.look || ""}`;
    const re = el("button", null, "↻");
    re.title = `Rewrite ${c.name || c.id} (stage cast, only=${c.id})`;
    re.onclick = () => rewriteCast(node, c);
    bar.append(label, re);
  }
  return bar;
}

// One variant box (image prompt or Director action): the head row (number, stale, lock, regenerate;
// click = pick) + the editable text (blur = the variant text, the effective edit/transition follows
// the picked index).
function variantBox(node, plan, s, i, kind, k, v, left, top, rowH, sceneNo) {
  const key = kind === "image_prompt" ? "prompt_variants" : "action_variants";
  const pickKey = kind === "image_prompt" ? "prompt_pick" : "action_pick";
  const letter = kind === "image_prompt" ? "p" : "a";
  const vb = el("div", `imw-v ${kind === "action" ? "imw-a" : ""}` + (k === s[pickKey] ? " sel" : "") + (v.locked ? " lk" : ""));
  vb.dataset.sid = s.id;
  vb.dataset.kind = kind;
  vb.dataset.var = String(k);
  vb.style.cssText = `left:${left}px;top:${top}px;width:${IMW_VAR_W}px;height:${rowH}px`;
  vb.title = (kind === "image_prompt" ? `Image prompt ${k + 1} - click the head to pick it (prompt_pick ${k})`
    : `Director action ${k + 1} - click the head to pick it (action_pick ${k})`) +
    "; edit the text below, the lock keeps it on the next stage";
  const hd = el("div", "hd");
  hd.appendChild(el("span", null, kind === "image_prompt" ? String(k + 1) : `A${k + 1}`));
  if (v.stale) hd.appendChild(el("span", "st", "stale"));
  const lk = el("span", "lk", v.locked ? "🔒" : "🔓");
  lk.title = v.locked ? "Locked - the next stage keeps this text" : "Unlocked - the next stage rewrites this text";
  lk.onpointerdown = (e) => e.stopPropagation();
  lk.onclick = (e) => { e.stopPropagation(); toggleVariantLock(node, s.id, kind, k); };
  hd.appendChild(lk);
  const rg = el("span", "rg", "↻");
  rg.title = v.locked ? "Locked - unlock it before regenerating" :
    `Regenerate only this variant (variant_id ${s.id}-${letter}${k + 1})`;
  rg.onpointerdown = (e) => e.stopPropagation();
  rg.onclick = (e) => { e.stopPropagation(); if (!v.locked) regenVariant(node, s.id, kind, k, sceneNo); };
  hd.appendChild(rg);
  hd.onclick = () => pickVariant(node, s.id, kind, k);
  vb.appendChild(hd);
  const tx = document.createElement("div");
  tx.className = "tx";
  tx.contentEditable = "true";
  tx.textContent = String(v.text || "");
  tx.onkeydown = (e) => e.stopPropagation();
  tx.onclick = (e) => e.stopPropagation();   // editing the text does not pick the variant
  tx.onblur = () => {
    const p = readPlan(node);
    const sc = p?.scenes?.find((x) => String(x.id) === s.id);
    const arr = sc && Array.isArray(sc[key]) ? sc[key] : null;
    const rec = arr ? arr[k] : null;
    const val = tx.innerText.replace(/\n+$/, "");
    if (!rec || val === String(rec.text || "")) return;
    rec.text = val;
    if (kind === "image_prompt" && sc.prompt_pick === k) sc.edit = val;
    if (kind === "action" && sc.action_pick === k) sc.transition = val;
    bumpLocal(p);
    writePlan(node, p);
  };
  vb.appendChild(tx);
  return vb;
}

function sceneRow(node, plan, s, i) {
  const st = node._imw, { rowTops, rowHs } = st.size;
  const top = up10(SB_HDR_H + 10) + rowTops[i];
  const rowH = rowHs[i];
  // Column 1: Scene # + Shot + Rewrite + full Beat (replaces the old redundant image placeholder)
  const scCell = el("div", "imw-sc");
  scCell.style.cssText = `left:0px;top:${top}px;width:${SB_CELL_W}px;height:${rowH}px`;
  const scHd = el("div", "hd");
  scHd.appendChild(el("span", null, `#${i + 1}`));
  const eff = s.shot_auto ? "auto" : (String(s.shot || "").trim() || "auto");
  const opts = SHOTS.includes(eff) ? SHOTS : [...SHOTS, eff];
  const sel = document.createElement("select");
  for (const o of opts) {
    const op = document.createElement("option");
    op.value = o;
    op.textContent = o;
    sel.appendChild(op);
  }
  sel.value = eff;
  sel.style.cssText = "background:#222;color:#ddd;border:1px solid #444;border-radius:3px;font:11px system-ui;padding:1px 3px;max-width:115px;";
  sel.title = "Shot (camera size). Choosing one turns the LLM auto shot off; 'auto' lets the LLM choose.";
  sel.onchange = () => {
    const p = readPlan(node);
    const sc = p?.scenes?.find((x) => String(x.id) === s.id);
    if (!sc) return;
    if (sel.value === "auto") { sc.shot_auto = true; sc.shot = ""; }
    else { sc.shot_auto = false; sc.shot = sel.value; }
    bumpLocal(p);
    writePlan(node, p);
    render(node);
  };
  const re = el("span", "ct", "↻");
  re.style.cssText = "margin-left:auto;cursor:pointer;padding:0 4px;";
  re.title = `Rewrite scene ${i + 1} (stage fields, only=${s.id})`;
  re.onpointerdown = (e) => e.stopPropagation();
  re.onclick = (e) => { e.stopPropagation(); rewriteScene(node, s, i); };
  scHd.append(sel, re);
  scCell.appendChild(scHd);
  const beatEl = el("div", "beat", String(s.beat || "(empty beat)"));
  scCell.appendChild(beatEl);
  st.board.appendChild(scCell);

  // Drafts A-D (only shown when > 1 draft exists)
  const drafts = Array.isArray(s.drafts) ? s.drafts.filter((d) => d && typeof d === "object") : [];
  const pvars = Array.isArray(s.prompt_variants) ? s.prompt_variants.filter((v) => v && typeof v === "object") : [];
  let off = SB_CELL_W + SB_GAP;
  // Show standalone Scene Prompt only when there are no Image Prompt variants yet (avoids duplicate prompt boxes)
  if (!pvars.length) {
    const box = el("div", "imsb-p");
    box.dataset.sid = s.id;
    box.style.cssText = `left:${off}px;top:${top}px;width:${SB_CELL_W}px;height:${rowH}px`;
    const ed = document.createElement("div");
    ed.contentEditable = "true";
    ed.style.cssText = "flex:1;min-height:0;overflow:visible;background:#1b1b1b;color:#ddd;border:1px solid #444;border-radius:3px;" +
      "font:12px system-ui;padding:4px;white-space:pre-wrap;word-break:break-word;outline:none;";
    ed.textContent = String(s.edit || "").trim() ? s.edit : imagePrompt(plan, i);
    ed.onkeydown = (e) => e.stopPropagation();
    ed.onblur = () => {
      const p = readPlan(node);
      const sc = p?.scenes?.find((x) => String(x.id) === s.id);
      if (!sc) return;
      const v = ed.innerText.replace(/\n+$/, "");
      if (v !== String(sc.edit || "")) { sc.edit = v; bumpLocal(p); writePlan(node, p); }
    };
    box.appendChild(ed);
    st.board.appendChild(box);
    off += SB_CELL_W + SB_GAP;
  }
  if (drafts.length > 1) {
    let dpick = parseInt(s.draft_pick, 10);
    if (!Number.isInteger(dpick) || dpick < 0 || dpick >= drafts.length) dpick = Math.max(0, drafts.length - 1);
    drafts.forEach((d, k) => {
      const db = el("div", "imw-d");
      if (k === dpick) db.classList.add("sel");
      db.dataset.sid = s.id;
      db.dataset.draft = String(k);
      db.style.cssText = `left:${off}px;top:${top}px;width:${SB_CELL_W}px;height:${rowH}px`;
      db.title = `Draft ${"ABCD"[k]} - click to restore it (draft_pick ${k})`;
      db.appendChild(el("div", "hd", "ABCD"[k]));
      db.appendChild(el("div", "tx", String(d.edit || "").trim() || String(d.beat || "").trim() || ""));
      db.onclick = () => pickDraft(node, s.id, k);
      st.board.appendChild(db);
      off += SB_CELL_W + SB_GAP;
    });
  }
  // Image prompt variants
  pvars.forEach((v, k) => {
    st.board.appendChild(variantBox(node, plan, s, i, "image_prompt", k, v, off + k * (SB_CELL_W + SB_GAP), top, rowH, i + 1));
  });
  off += pvars.length * (SB_CELL_W + SB_GAP);
  // Director/action variants
  const avars = Array.isArray(s.action_variants) ? s.action_variants.filter((v) => v && typeof v === "object") : [];
  avars.forEach((v, k) => {
    st.board.appendChild(variantBox(node, plan, s, i, "action", k, v, off + k * (SB_CELL_W + SB_GAP), top, rowH, i + 1));
  });
}

export function render(node) {
  const st = node._imw;
  if (!st) return;
  st.storyPanel?.render?.();
  // Cache the story panel's real height while the node is in view (0 when culled off-viewport).
  const ph = st.storyPanel.root.offsetHeight;
  if (ph > 0) st.panelH = ph;
  const plan = readPlan(node);
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const cast = plan ? (plan.cast || []).filter((c) => c && typeof c === "object") : [];
  const { iw, ih, row } = sbGeom(node);
  const nDrafts = scenes.reduce((m, s) => {
    const len = Array.isArray(s.drafts) ? s.drafts.length : 0;
    return len > 1 ? Math.max(m, len) : m;
  }, 0);
  const nPvars = scenes.reduce((m, s) => Math.max(m, Array.isArray(s.prompt_variants) ? s.prompt_variants.length : 0), 0);
  const nAvars = scenes.reduce((m, s) => Math.max(m, Array.isArray(s.action_variants) ? s.action_variants.length : 0), 0);
  const hasScenePrompt = !nPvars ? 1 : 0;
  const totalCols = 1 + hasScenePrompt + nDrafts + nPvars + nAvars;
  const w = Math.max(700, up10(2 * SB_MARGIN + totalCols * SB_CELL_W + Math.max(0, totalCols - 1) * SB_GAP));
  const ownRowHs = scenes.map((s, i) => {
    const beat = String(s.beat || "");
    const prompt = String(s.edit || "").trim() ? s.edit : imagePrompt(plan, i);
    const drafts = (Array.isArray(s.drafts) && s.drafts.length > 1 ? s.drafts : []).map((d) => String(d?.edit || d?.beat || ""));
    const pvars = (Array.isArray(s.prompt_variants) ? s.prompt_variants : []).map((v) => String(v?.text || ""));
    const avars = (Array.isArray(s.action_variants) ? s.action_variants : []).map((v) => String(v?.text || ""));
    return up100(Math.max(SB_CELL_H, 40 + measureCell(beat, SB_CELL_W - 14),
      22 + measureCell(prompt, SB_CELL_W - 14),
      ...drafts.map((text) => 22 + measureCell(text, SB_CELL_W - 12)),
      ...pvars.map((text) => 22 + measureCell(text, SB_CELL_W - 12)),
      ...avars.map((text) => 22 + measureCell(text, SB_CELL_W - 12))));
  });
  const shared = st.size?.sharedRowHs;
  const rowHs = ownRowHs.map((rh, i) => up100(Math.max(rh, shared?.[i] || 0)));
  const rowTops = [];
  let contentH = 0;
  for (const rowH of rowHs) { rowTops.push(contentH); contentH += rowH + SB_GAP; }
  if (rowHs.length) contentH -= SB_GAP;
  const h = up10(up10(SB_HDR_H + 10) + contentH);
  const config = writerPromptConfig(node);
  for (const input of st.instructions.querySelectorAll("[data-instruction]")) {
    if (input !== document.activeElement) input.value = config[input.dataset.instruction];
    if (input.offsetWidth) {
      input.style.height = "auto";
      input.style.height = `${up10(Math.max(72, input.scrollHeight + 4))}px`;
    }
  }
  const instructionsH = st.instructions.offsetHeight + 20;
  const panelH = Math.max(st.panelH || 180, st.storyPanel.root.scrollHeight) + instructionsH;
  const domH = up10(SB_TOOLBAR_H + h + panelH + 30);
  st.size = { iw, ih, row, castOff: 0, ownRowHs, rowHs, rowTops, w, h, panelH, domH };
  // scene count control: the value is directly editable, the buttons are disabled at the limits
  const cur = scenes.length || (parseInt(imWidget(node, "scenes")?.value, 10) || SCENE_DEFAULT);
  st.cntNum.value = String(cur);
  st.cntLess.disabled = cur <= SCENE_MIN;
  st.cntMore.disabled = cur >= SCENE_MAX;
  // the write button switches to Regenerate once the plan has beats
  st.bWrite.textContent = scenes.some((s) => String(s.beat || "").trim()) ? "↻ Regenerate scenes" : "✎ Write scenes";
  st.board.replaceChildren();
  st.board.style.height = `${h}px`;
  // Column headers right above Scene 1
  const hdr = el("div", "imw-hdr");
  hdr.style.width = `${w - 2 * SB_MARGIN}px`;
  const colTitles = ["Scene · Beat"];
  if (hasScenePrompt) colTitles.push("Scene Prompt");
  for (let k = 0; k < nDrafts; k++) colTitles.push(`Draft ${"ABCD"[k] || k + 1}`);
  for (let k = 0; k < nPvars; k++) colTitles.push(nPvars > 1 ? `Image Prompt ${k + 1}` : "Image Prompt");
  for (let k = 0; k < nAvars; k++) colTitles.push(nAvars > 1 ? `Director Prompt ${k + 1}` : "Director Prompt");
  colTitles.forEach((title, idx) => {
    const col = el("div", null, title);
    col.style.left = `${idx * (SB_CELL_W + SB_GAP)}px`;
    col.style.width = `${SB_CELL_W}px`;
    hdr.appendChild(col);
  });
  st.board.appendChild(hdr);
  scenes.forEach((s, i) => sceneRow(node, plan, s, i));
  // task 196: re-layout the groups (debounced) only when the node size actually changed
  const ow = node.size[0], oh = node.size[1];
  const resized = sbSize(node, w);
  st.w = node.size[0];
  if (resized || ow !== node.size[0] || oh !== node.size[1]) fcScheduleLayout();
  node.setDirtyCanvas?.(true, true);
  st.sig = signature(node);
}

// ---------------------------------------------------------------------------
// Extension
// ---------------------------------------------------------------------------

function addWriter(node) {
  if (node._imw) return;
  const root = el("div", "imsb");
  const storyPanel = createStoryBatchPanel(node, {
    writerLlm,
    useStory: async (text, source) => {
      // Use for scenes: the chosen text (premise / raw / developed story) goes straight into the
      // story widget and the scene plan - no intermediary stories or character data required. The
      // batch (all branches) stays stored in its own widget; the source is recorded in it.
      setWriterWidget(node, "story", text);
      const current = readPlan(node);
      if (current) {
        const next = setSceneCount(current, imWidget(node, "scenes")?.value ?? current.n);
        const changed = next.story !== text;
        next.story = text;
        next.story_source = structuredClone(source);
        if (changed) {
          for (const scene of [...next.scenes, ...(next.scene_archive || [])]) {
            scene.images_stale = true;
            for (const records of [scene.prompt_variants, scene.action_variants,
              ...Object.values(scene.variant_archive || {})]) {
              for (const record of records || []) record.stale = true;
            }
          }
        }
        writePlan(node, next);
      }
      render(node);
      await writeScenes(node);
    },
  });
  const tb = el("div", "imsb-tb");
  const cnt = el("div", "imsb-cnt");
  cnt.appendChild(el("span", null, "scenes"));
  const less = el("b", null, "−");
  const num = document.createElement("input");
  num.type = "number";
  num.min = String(SCENE_MIN);
  num.max = String(SCENE_MAX);
  num.title = "Scene count (1-12) - directly editable";
  const more = el("b", null, "+");
  cnt.append(less, num, more);
  const changeCount = (target) => {
    const plan = readPlan(node);
    const cur = plan ? plan.scenes.filter((s) => s && typeof s === "object").length
      : (parseInt(imWidget(node, "scenes")?.value, 10) || SCENE_DEFAULT);
    const next = clampSceneCount(target, cur);
    if (next === cur) return;
    if (plan) {
      try {
        // P1 setSceneCount: a shrink archives the removed scenes (undoable), a grow restores the
        // archived ones first (front first) and fills the rest with new stable ids.
        writePlan(node, setSceneCount(plan, next));
      } catch (e) {
        fcReviewToast(`Scene count: ${e}`, "#e68929");
        return;
      }
    }
    const w = imWidget(node, "scenes");
    if (w && w.value !== next) {
      const old = w.value;
      w.value = next;
      w.callback?.(next);
      node.onWidgetChanged?.("scenes", next, old, w);
      node.graph?.incrementVersion?.();
    }
    render(node);
  };
  less.onclick = () => changeCount(sceneCountOf(node) - 1);
  more.onclick = () => changeCount(sceneCountOf(node) + 1);
  num.onkeydown = (e) => e.stopPropagation();
  num.onchange = () => changeCount(parseInt(num.value, 10));
  const bWrite = el("button", "imw-btn-primary", "✎ Write scenes");
  bWrite.title = "Writes the scene plan in four LLM stages: beats, fields, image prompts, director prompts (the LLM of the settings chain)";
  bWrite.onclick = () => writeScenes(node);
  const bImg = el("button", "imw-btn-primary", "✎ Image prompts");
  bImg.title = "Writes the start-image prompt of every scene (stage image_prompts; one per scene)";
  bImg.onclick = () => imagePrompts(node);
  const bDir = el("button", "imw-btn-primary", "✎ Director prompts");
  bDir.title = "Writes the Director/action prompt of every scene incl. the last one (stage action_prompts; one per scene)";
  bDir.onclick = () => directorPrompts(node);
  const bLayout = el("button", null, "🔗 AUTO LAYOUT");
  bLayout.title = "Align Settings, Writer, Artist and Image Engine";
  bLayout.onclick = () => fcWorkflowLayout(node);
  const pbar = el("div", "imsb-pp");
  tb.append(cnt, bWrite, bImg, bDir, bLayout, pbar);
  const board = el("div", "imsb-bd");
  const instructions = promptInstructions(node);
  root.append(tb, storyPanel.root, instructions, board);
  const st = node._imw = { root, board, pbar, cntNum: num, cntLess: less, cntMore: more, bWrite, storyPanel, instructions,
                           size: null, sig: "", w: 0, busy: false, phase: "", error: null, panelH: 0 };
  node._imwRender = () => render(node);
  // The story panel's height is content-driven and independent of the scene count, so it is a constant
  // for the Writer. Measuring it live (getBoundingClientRect) returns 0 while the node is culled off the
  // viewport, which would make the node height jump between 560 and the real value. Cache the real height
  // (updated in render() when the panel is in view) and fall back to the panel's max-height (560).
  const height = () => st.size?.domH || up10((st.panelH || 560) + SB_TOOLBAR_H + (st.size?.h || 4 * sbGeom(node).row) + 24);
  const dw = node.addDOMWidget("im_writer", "div", root, { serialize: false, getMinHeight: height, getMaxHeight: height });
  dw.serialize = false;   // the option alone does not keep it out of widgets_values (would drop all values on load)
  Object.defineProperty(dw, "width", { get: () => node.size[0], set() {}, configurable: true });
  // The frontend clips DOM widgets where the SELECTED element is (Comfy.DOMClippingEnabled) - off for the Writer
  // (pattern im_cut.js): a selected group/node over the board would cut it off.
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
  // Changes from outside (the plan widget, the scenes widget, the Settings format, loading a workflow): redraw.
  st.timer = setInterval(() => {
    if (!node.graph) { clearInterval(st.timer); return; }
    const ae = document.activeElement;
    if (ae && st.root.contains(ae) && (ae.isContentEditable || ae.tagName === "SELECT" || ae.tagName === "INPUT" || ae.tagName === "TEXTAREA")) return;
    if (signature(node) !== st.sig || Math.abs(node.size[0] - (st.w || 0)) > 1) render(node);
  }, 1000);
  render(node);
}

app.registerExtension({
  name: "infinite_movie.writer",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieWriter") return;
    addWriter(node);
    // plan and scenes are edited on the board (the toolbar keeps the scene count) - hide both widgets
    setTimeout(() => {
      for (const k of ["plan", "batch", "story", "scenes", "style", "title"]) {
        imToggleWidget(imWidget(node, k), false);
      }
    }, 0);
    const onConfigure = node.onConfigure;
    node.onConfigure = function (...args) {
      const r = onConfigure?.apply(this, args);
      const batchIndex = this.widgets?.findIndex(w => w.name === "batch") ?? -1;
      const savedBatch = batchIndex >= 0 ? args[0]?.widgets_values?.[batchIndex] : null;
      if (typeof savedBatch === "string" && savedBatch.trim()) imWidget(this, "batch").value = savedBatch;
      this._imbPremise = null;
      setTimeout(() => {
        render(this);
        for (const k of ["plan", "batch", "story", "scenes", "style", "title"]) {
          imToggleWidget(imWidget(this, k), false);
        }
      }, 0);
      return r;
    };
  },
});

function setWriterWidget(node, name, value) {
  const widget = imWidget(node, name);
  if (!widget) return;
  const old = widget.value;
  widget.value = value;
  widget.callback?.(value);
  node.onWidgetChanged?.(name, value, old, widget);
  node.graph?.incrementVersion?.();
}
