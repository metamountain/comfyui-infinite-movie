// Writer plan UI (task 178, 195, 213-P3): the storyboard plan of the Writer node (InfiniteMovieWriter)
// as a board: toolbar (scene count -/value/+ 1-12 + "✎ Write scenes"/"↻ Regenerate scenes" = stages
// beats -> fields + "✎ Image prompts" = the image_prompts stage of every scene + "✎ Director prompts"
// = the action_prompts stage of every scene incl. the last), a cast bar (name: look per figure + ↻ per
// figure), and one row per scene with always three fixed columns: "Scene · Camera" (the shot select +
// ↻ rewrite + the editable beat), "Image Prompt" (the image_prompt variant box: text edit, lock, stale,
// per-variant ↻ regenerate via variant_id, click head = pick prompt_pick, the text becomes edit - else an
// editable box on scene.edit) and "Director Prompt" (the same controls for action_prompt, action_pick,
// the text becomes transition - else an editable box on scene.transition). The plan is JSON in the widget
// `plan` (contract v1 + the 213 state fields);
// every mutation goes through the P1 helpers (im_storyboard_state.js, mirrors storyboard_plan.py):
// scene count via setSceneCount (archive/restore, stable ids), picks via setVariantPick (clears the
// dormant archived pick), answers only via mergeResponse/mergeSceneResponse correlated with BOTH the
// base revision captured before the POST and the project_key. The LLM stages run in the browser via
// POST /infinite_movie/writer/stage and /pick (writer_nodes.py) with llm = the LLM of the settings
// chain. CSS of the Director board (.imsb-*) comes from im_storyboard.js (import, not copy).
import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";
import { fcReviewToast, imBindCanvasPan, imWidget, llmCfgOf, llmNodeOf, promptsNodeOf, settingsNodeOf, writerPromptConfig } from "../im_common.js";
import { imToggleWidget } from "../im_settings.js";
import "../im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-cnt, .imsb-pp)
import { SHOTS, el, readPlan, writePlan, bumpLocal, sceneCountOf, imagePrompt } from "./im_writer_plan.js";
import { sbGeom, sbSig, sbSize } from "./im_sb_geom.js";
import { MODULE, GAP, MARGIN, PAD, BAND, ROW_TOP, INSTRUCTIONS_H, boardPad, injectGridCss } from "../im_ui_grid.js";
import { createStoryBatchPanel } from "./im_writer_batch.js";
import { fcScheduleLayout, fcWorkflowLayout } from "../infinite_movie_layout.js";
import {
  SCENE_MIN, SCENE_MAX, SCENE_DEFAULT,
  revision, clampSceneCount, clampVariantCount, setSceneCount, setVariantPick,
  mergeResponse, mergeSceneResponse,
} from "./im_storyboard_state.js";
injectGridCss();

// The Writer layout (module 180, gap 20, margin 20, toolbar 40, header 20, rows 180 on a 200 pitch) is
// the binding grid in im_ui_grid.js. The Writer always has three columns; the only extra block is the
// optional LLM-rules panel (INSTRUCTIONS_H) below the scene rows.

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
  // The LLM-rules panel (Writer-only, below the scene rows): the grid classes carry every size, the
  // position (top = ROW_TOP + n*200) is set in render().
  const panel = el("div", "imw-instructions");
  const head = el("div", "imw-instr-head");
  const heading = el("span", null, "LLM Rules (Optional Override)");
  heading.title = "Optional custom LLM instructions for this Writer. Leave empty to use the built-in defaults.";
  const restore = el("button", "imw-instr-restore", "↺ Restore defaults");
  restore.type = "button";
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
  const cols = el("div", "imw-instr-cols");
  const meta = [
    ["scene_instructions", "Scene Breakdown Rules (Col 1)",
     "Custom LLM instructions for splitting the story into scenes & camera fields (Column 1: Scene · Camera). Leave empty for default rules."],
    ["prompt_instructions", "Prompt Rules (Cols 2 & 3)",
     "Custom LLM instructions for Column 2 (Image Prompt) and Column 3 (Director Prompt). Leave empty for default rules."],
  ];
  for (const [key, title, tip] of meta) {
    const label = el("label", null, title);
    label.title = tip;
    const input = el("textarea");
    input.placeholder = "Default rules active (type here only to override)";
    input.title = tip;
    input.dataset.instruction = key;
    input.addEventListener("input", () => {
      node.properties ||= {};
      node.properties.im_writer_prompts = { ...writerPromptConfig(node), [key]: input.value };
      node.graph?.change?.();
      render(node);
    });
    label.appendChild(input);
    cols.appendChild(label);
  }
  panel.appendChild(cols);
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
    { stage: name, plan: plan || "", only, llm: writerLlm(node), seed, counts, variant_id: variantId,
      prompt: promptFileOf(node) });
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
  if (pbar._impp) return;   // a prompt job owns the bar (im_prompt_progress.js)
  pbar.replaceChildren();
  if (st.error) {
    const msg = el("span", null, `✗ ${st.error.label}: ${st.error.message}`);
    msg.title = st.error.message;
    const retry = el("button", null, "retry");
    retry.title = `Retry: ${st.error.label}`;
    retry.onclick = () => { const fn = st.error.fn; st.error = null; paintPbar(node); fn(); };
    pbar.append(msg, retry);
  } else if (st.busy) {
    pbar.appendChild(el("span", null, st.phase || "working…"));
  } else {
    pbar.appendChild(el("span", null, "idle"));   // the bar stays visible (grid CSS)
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
  // A prompt file picked in the toolbar: one LLM call writes the shot list (stage shots) instead of
  // beats/cast/fields; the image and director prompts follow as before.
  const head = promptFileOf(node) ? [["shots", undefined]]
    : [["beats", undefined], ["cast", undefined], ["fields", undefined]];
  const stages = [
    ...head,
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

// One variant box (image prompt or Director action): the head row (number, stale, lock, regenerate;
// click = pick) + the editable text (blur = the variant text, the effective edit/transition follows
// the picked index).
function variantBox(node, plan, s, i, kind, k, v, left, top, sceneNo) {
  const key = kind === "image_prompt" ? "prompt_variants" : "action_variants";
  const pickKey = kind === "image_prompt" ? "prompt_pick" : "action_pick";
  const letter = kind === "image_prompt" ? "p" : "a";
  const vb = el("div", `imw-v ${kind === "action" ? "imw-a" : ""}` + (k === s[pickKey] ? " sel" : "") + (v.locked ? " lk" : ""));
  vb.dataset.sid = s.id;
  vb.dataset.kind = kind;
  vb.dataset.var = String(k);
  vb.style.cssText = `left:${left}px;top:${top}px`;   // width/height = one module (grid CSS)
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
  const st = node._imw;
  // Scene row k: top 720 + k*200, height 180 (grid table). Each cell is one module (180x180, grid CSS);
  // the column left = 10 + col*200 (el-relative, margin 20 from the node edge).
  const top = ROW_TOP + i * (MODULE + GAP);
  const col = (k) => PAD + k * (MODULE + GAP);
  // Column 1: Scene # + Shot + Rewrite + full Beat
  const scCell = el("div", "imw-sc");
  scCell.style.cssText = `left:${col(0)}px;top:${top}px`;
  const scHd = el("div", "hd");
  scHd.appendChild(el("span", "imw-num", `#${i + 1}`));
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
  sel.className = "imw-shot";   // the size, font and color are in the grid CSS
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
  const re = el("span", "ct", "↻");   // the size and position are in the grid CSS
  re.title = `Rewrite scene ${i + 1} (stage fields, only=${s.id})`;
  re.onpointerdown = (e) => e.stopPropagation();
  re.onclick = (e) => { e.stopPropagation(); rewriteScene(node, s, i); };
  scHd.append(sel, re);
  scCell.appendChild(scHd);
  const beatEl = el("div", "beat", String(s.beat || ""));
  beatEl.contentEditable = "true";
  beatEl.onkeydown = (e) => e.stopPropagation();
  beatEl.onblur = () => {
    const p = readPlan(node);
    const sc = p?.scenes?.find((x) => String(x.id) === s.id);
    if (!sc) return;
    const v = beatEl.innerText.replace(/\n+$/, "");
    if (v !== String(sc.beat || "")) { sc.beat = v; bumpLocal(p); writePlan(node, p); }
  };
  scCell.appendChild(beatEl);
  st.board.appendChild(scCell);

  // Columns 2-3: always "Image Prompt" + "Director Prompt" - the first variant box of each kind, else
  // an editable box (scene.edit / scene.transition).
  const pvars = Array.isArray(s.prompt_variants) ? s.prompt_variants.filter((v) => v && typeof v === "object") : [];
  const avars = Array.isArray(s.action_variants) ? s.action_variants.filter((v) => v && typeof v === "object") : [];
  if (pvars.length) {
    st.board.appendChild(variantBox(node, plan, s, i, "image_prompt", 0, pvars[0], col(1), top, i + 1));
  } else {
    const box = el("div", "imw-v");
    box.dataset.sid = s.id;
    box.style.cssText = `left:${col(1)}px;top:${top}px`;
    const ed = el("div", "tx");
    ed.contentEditable = "true";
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
  }
  if (avars.length) {
    st.board.appendChild(variantBox(node, plan, s, i, "action", 0, avars[0], col(2), top, i + 1));
  } else {
    const box = el("div", "imw-v");
    box.dataset.sid = s.id;
    box.style.cssText = `left:${col(2)}px;top:${top}px`;
    const ed = el("div", "tx");
    ed.contentEditable = "true";
    ed.textContent = String(s.transition || "");
    ed.onkeydown = (e) => e.stopPropagation();
    ed.onblur = () => {
      const p = readPlan(node);
      const sc = p?.scenes?.find((x) => String(x.id) === s.id);
      if (!sc) return;
      const v = ed.innerText.replace(/\n+$/, "");
      if (v !== String(sc.transition || "")) { sc.transition = v; bumpLocal(p); writePlan(node, p); }
    };
    box.appendChild(ed);
    st.board.appendChild(box);
  }
}

export function render(node) {
  const st = node._imw;
  if (!st) return;
  st.storyPanel?.render?.();
  const plan = readPlan(node);
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const { iw, ih, row } = sbGeom(node);
  // Always three columns: node width = 20 + 3*200 = 620, content width = 580 (3 modules + 2 gaps).
  const COLS = 3;
  const n = scenes.length;
  const w = MARGIN + COLS * (MODULE + GAP);
  // DOM widget height = 720 + n*200 (grid table) + the Writer-only LLM-rules panel (INSTRUCTIONS_H).
  // A pure function of the constants - never content-sized.
  const domH = ROW_TOP + n * (MODULE + GAP) + INSTRUCTIONS_H;
  const config = writerPromptConfig(node);
  for (const input of st.instructions.querySelectorAll("[data-instruction]")) {
    if (input !== document.activeElement) input.value = config[input.dataset.instruction];
  }
  st.size = { iw, ih, row, w, n, domH };
  // scene count control: the value is directly editable, the buttons are disabled at the limits
  const cur = scenes.length || (parseInt(imWidget(node, "scenes")?.value, 10) || SCENE_DEFAULT);
  st.cntNum.value = String(cur);
  st.cntLess.disabled = cur <= SCENE_MIN;
  st.cntMore.disabled = cur >= SCENE_MAX;
  // the write button switches to Regenerate once the plan has beats
  st.bWrite.textContent = scenes.some((s) => String(s.beat || "").trim()) ? "↻ Rewrite scenes" : "✎ Write scenes";
  st.board.replaceChildren();
  // Column header bar: top 680, height 20, the full content width (grid CSS); the column titles sit at
  // 10 + col*200 (el-relative), matching the scene cells.
  const hdr = el("div", "imw-hdr");
  const colTitles = ["Scene · Camera", "Image Prompt", "Director Prompt"];
  colTitles.forEach((title, idx) => {
    const col = el("div", null, idx ? title : null);
    col.style.left = `${idx * (MODULE + GAP)}px`;
    col.style.width = `${MODULE}px`;
    // column 1 = "Scenes" + the prompt-file select (it decides how Write scenes fills this column)
    if (!idx) { col.className = "imw-hdr-scenes"; col.append(el("span", null, "Scenes"), st.selPrompt); }
    hdr.appendChild(col);
  });
  st.board.appendChild(hdr);
  scenes.forEach((s, i) => sceneRow(node, plan, s, i));
  // LLM-rules panel below the scene rows: top 720 + n*200, width 580, height 150 (grid constants).
  st.instructions.style.left = `${PAD}px`;
  st.instructions.style.top = `${ROW_TOP + n * (MODULE + GAP)}px`;
  st.instructions.style.width = `${BAND}px`;
  st.instructions.style.height = `${INSTRUCTIONS_H - 10}px`;
  // re-layout the groups (debounced) only when the node size actually changed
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
  const root = el("div", "imsb imsb-zero imw-root");
  imBindCanvasPan(root);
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
        const nextStyle = String(imWidget(node, "style")?.value || "");
        const changed = next.story !== text || String(next.style || "") !== nextStyle;
        next.story = text;
        next.style = nextStyle;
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
  const bWrite = el("button", "imw-btn-primary imw-b-write", "✎ Write scenes");
  bWrite.title = "Writes the scene plan in four LLM stages: beats, fields, image prompts, director prompts (the LLM of the settings chain)";
  bWrite.onclick = () => writeScenes(node);
  const bImg = el("button", "imw-btn-primary imw-b-img", "✎ Images");
  bImg.title = "Writes the start-image prompt of every scene (stage image_prompts; one per scene)";
  bImg.onclick = () => imagePrompts(node);
  const bDir = el("button", "imw-btn-primary imw-b-dir", "✎ Director");
  bDir.title = "Writes the Director/action prompt of every scene incl. the last one (stage action_prompts; one per scene)";
  bDir.onclick = () => directorPrompts(node);
  const bLayout = el("button", "imw-b-layout", "🔗 Layout");
  bLayout.title = "Align Settings, Writer, Artist and Image Engine";
  bLayout.onclick = () => fcWorkflowLayout(node);
  // Prompt file (prompts/*.txt, listed live by the route): set = Write scenes runs the stage shots.
  const selPrompt = document.createElement("select");
  selPrompt.className = "imw-prompt";
  selPrompt.title = "Prompt file (prompts/*.txt) for Write scenes - edit the file in any text editor, "
    + "the change applies to the next run. (none) = the built-in beats/cast/fields stages.";
  selPrompt.onmousedown = (e) => { e.stopPropagation(); fillPromptSelect(node, selPrompt); };
  selPrompt.onkeydown = (e) => e.stopPropagation();
  selPrompt.onchange = () => setWriterWidget(node, "prompt", selPrompt.value);
  fillPromptSelect(node, selPrompt);
  const pbar = el("div", "imsb-pp");
  pbar.appendChild(el("span", null, "idle"));   // the bar is always visible (grid CSS); idle = the text "idle"
  tb.append(cnt, bWrite, bImg, bDir, bLayout, pbar);
  const board = el("div", "imsb-bd");
  const instructions = promptInstructions(node);
  // the prompt-file select sits in the column-1 header (render)
  // The story panel is the Writer's top band (top 80, height 580): the raw story box and the refined
  // story box (grid CSS). The scene rows start below it (top 720); the LLM-rules panel is below the rows.
  root.append(tb, board, storyPanel.root, instructions);
  const st = node._imw = { root, board, pbar, selPrompt, cntNum: num, cntLess: less, cntMore: more, bWrite, storyPanel, instructions,
                           size: null, sig: "", w: 0, busy: false, phase: "", error: null };
  node._imwRender = () => render(node);
  // The DOM-widget height is a pure function of the scene count (grid table + the LLM-rules panel); the
  // fallback (before the first render) assumes the default scene count. +20: the frontend's DOM-widget
  // host renders 20px shorter than the requested height (measured on the Vite frontend), so the board
  // must request domH + 20 for the host to reach domH.
  const height = () => (st.size?.domH || (ROW_TOP + SCENE_DEFAULT * (MODULE + GAP) + INSTRUCTIONS_H)) + 20 + boardPad(root, st.dw);   // + the BOARD_Y pad (im_ui_grid.js)
  const dw = st.dw = node.addDOMWidget("im_writer", "div", root, { serialize: false, getMinHeight: height, getMaxHeight: height });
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
      for (const k of ["plan", "batch", "story", "scenes", "style", "title", "prompt"]) {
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
        if (this._imw?.selPrompt) fillPromptSelect(this, this._imw.selPrompt);
        for (const k of ["plan", "batch", "story", "scenes", "style", "title", "prompt"]) {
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

// The picked prompt file ("" = none) - the hidden widget `prompt` (persisted in the workflow).
function promptFileOf(node) {
  const v = String(imWidget(node, "prompt")?.value || "").trim();
  return v === "(none)" ? "" : v;
}

// Fill the toolbar select with prompts/*.txt (GET /infinite_movie/writer/prompts, read live:
// a new file shows up on the next click). A picked file that is gone stays listed, marked missing.
async function fillPromptSelect(node, sel) {
  let files = [];
  try {
    const r = await api.fetchApi("/infinite_movie/writer/prompts");
    files = (await r.json()).files || [];
  } catch { /* route unreachable: keep the current list */ return; }
  const cur = promptFileOf(node);
  const names = ["", ...files];
  if (cur && !files.includes(cur)) names.push(cur);
  const want = names.map((n) => (n === "" ? "(none)" : n === cur && !files.includes(n) ? `${n} (missing)` : n)).join("|");
  if (sel.dataset.list !== want) {
    sel.replaceChildren(...names.map((n) => {
      const o = document.createElement("option");
      o.value = n;
      o.textContent = n === "" ? "(none)" : n === cur && !files.includes(n) ? `${n} (missing)` : n;
      return o;
    }));
    sel.dataset.list = want;
  }
  sel.value = cur;
}
