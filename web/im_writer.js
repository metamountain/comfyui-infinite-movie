// Writer plan UI (task 178): the storyboard plan of the Writer node (InfiniteMovieWriter) as a board:
// toolbar (scene count 1-12 + "✎ Write all" = stages beats → cast → fields), a cast bar
// (name: look per figure + ↻ per figure), and one row per scene: number tile (the Artist image of the
// picked variant, else gray) + prompt box of the SAME height (shot select + ↻, the beat, the editable
// image prompt) + the text drafts A-D (im_sb_variants.js, click = pick via the writer route).
// The plan is JSON in the widget `plan` (contract v1, story_writer.py); the LLM stages run in the
// browser via POST /infinite_movie/writer/stage and /pick (writer_nodes.py) with llm:null = the LLM of
// the settings chain. CSS of the Director board (.imsb-*) comes from im_storyboard.js (import, not copy).
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fcReviewToast, imWidget } from "./im_common.js";
import { imToggleWidget } from "./im_settings.js";
import "./im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-cnt, .imsb-pp)
import { cleanTitle } from "./im_sb_variants.js";
import { SB_GAP, SB_MARGIN, SB_PROMPT_W, SB_DRAFT_W, SB_TOOLBAR_H, sbGeom, sbSig, up10 } from "./im_sb_geom.js";

// 10 px grid: positions and sizes on 10 px. The board geometry (tile iw x ih, row = ih + 10, film format
// from the Settings node) is the Director/Cut height system (im_sb_geom.js).
const CAST_H = 30;   // cast bar (name: look per figure + a rewrite button)
const MIN_SCENES = 1, MAX_SCENES = 12;

// Draft boxes A-D (text): the letter in its own 18 px head row, the text below, the picked one outlined black.
const CSS = `
.imw-d { position:absolute; background:#1b1b1b; border:1px solid #444; border-radius:3px; display:flex;
  flex-direction:column; cursor:pointer; overflow:hidden; }
.imw-d .hd { height:18px; line-height:18px; font:700 11px system-ui; color:#aaa; padding:0 5px; flex:none; }
.imw-d .tx { flex:1; min-height:0; overflow:auto; font:12px system-ui; color:#ddd; padding:4px;
  white-space:pre-wrap; word-break:break-word; }
.imw-d.sel { border:3px solid #000; }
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

// ---------------------------------------------------------------------------
// Plan: read/write the JSON widget `plan` (the same contract story_writer.py keeps).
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
  const text = JSON.stringify(plan);
  if (w.value === text) return;
  const old = w.value;
  w.value = text;
  w.callback?.(text);
  node.onWidgetChanged?.("plan", text, old, w);
  node.graph?.incrementVersion?.();
}

// scene helpers mirroring story_writer.py (new_plan/_empty_scene, add_scene, remove_scene)
function emptyScene(sid) {
  return { id: sid, beat: "", shot: "", shot_auto: true, mood: "", intention: "", cast: [],
    subject: "", object: "", action: "", foreground: "", background: "", style: "",
    camera: Object.fromEntries(CAMERA_KEYS.map((k) => [k, ""])), state: {}, refs: [], edit: "",
    transition: "", image: "", image_src: "", variants: [], seed: 0, drafts: [], pick: 0 };
}

function addScene(plan) {
  const nums = plan.scenes.filter((s) => s && typeof s === "object")
    .map((s) => /^s(\d+)$/.exec(String(s.id || ""))).filter(Boolean).map((m) => +m[1]);
  plan.scenes.push(emptyScene(`s${(nums.length ? Math.max(...nums) : 0) + 1}`));
  plan.n = plan.scenes.length;
  return plan;
}

function removeScene(plan, sid) {
  const idx = plan.scenes.findIndex((s) => s && String(s.id || "") === sid);
  if (idx < 0) return plan;
  plan.scenes.splice(idx, 1);
  for (const s of plan.scenes) {
    if (!s || typeof s !== "object") continue;
    if (Array.isArray(s.refs)) s.refs = s.refs.filter((r) => String(r) !== sid);
    if (Array.isArray(s.cast)) s.cast = s.cast.filter((c) => String(c) !== sid);
  }
  plan.n = plan.scenes.length;
  return plan;
}

// JS mirror of story_writer.image_prompt (line 397): "<camera>: <subject>, <action>, <object>.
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
  const sub = `Infinite Movie/Storyboards/${cleanTitle(plan.title)}/work`;
  return api.apiURL(`/view?filename=${encodeURIComponent(file)}&subfolder=${encodeURIComponent(sub)}&type=output`);
}

// ---------------------------------------------------------------------------
// Writer routes (writer_nodes.py): the plan dict in, the new plan JSON string out.
// ---------------------------------------------------------------------------

async function postRoute(path, body) {
  const r = await api.fetchApi(path, { method: "POST", body: JSON.stringify(body) });
  const d = r.ok ? await r.json() : null;
  if (!d) throw new Error(`${path} failed (HTTP ${r.status})`);
  if (d.error) throw new Error(d.error);
  if (typeof d.plan !== "string") throw new Error(`${path} returned no plan`);
  return JSON.parse(d.plan);
}

async function stage(node, name, only = "") {
  const plan = readPlan(node);
  if (!plan) throw new Error("the plan is empty - create it in the Writer node first (Run)");
  const next = await postRoute("/infinite_movie/writer/stage", { stage: name, plan, only, llm: null });
  writePlan(node, next);
  render(node);
}

async function pickDraft(node, sid, i) {
  const plan = readPlan(node);
  if (!plan) return;
  try {
    const next = await postRoute("/infinite_movie/writer/pick", { plan, sid, i });
    writePlan(node, next);
    render(node);
  } catch (e) {
    fcReviewToast(`Draft pick: ${e}`, "#d93025");
  }
}

// ---------------------------------------------------------------------------
// Board geometry + render
// ---------------------------------------------------------------------------

// The board re-renders when the plan, the scene count or the film format (Settings) changes - no button needed.
function signature(node) {
  return [imWidget(node, "plan")?.value, imWidget(node, "scenes")?.value, sbSig(node)].join("|");
}

function setPhase(node, text) {
  const st = node._imw;
  st.pbar.style.visibility = "visible";
  st.pbar.firstChild.textContent = text;
  if (st.bWrite) st.bWrite.textContent = text.startsWith("✎") ? text : `✎ ${text}`;
}

function endPhase(node) {
  const st = node._imw;
  st.pbar.style.visibility = "hidden";
  st.pbar.firstChild.textContent = "";
  if (st.bWrite) st.bWrite.textContent = "✎ Write all";
}

function setBusy(node, on) {
  const st = node._imw;
  st.busy = on;
  for (const b of st.root.querySelectorAll("button, select")) b.disabled = on;
  if (on) setPhase(node, "beats…");
  else endPhase(node);
}

async function writeAll(node) {
  const st = node._imw;
  if (st.busy) return;
  if (!readPlan(node)) { fcReviewToast("Create the plan first: Run the Writer once (or ▶)", "#e68929"); return; }
  setBusy(node, true);
  try {
    for (const s of ["beats", "cast", "fields"]) {
      setPhase(node, `${s}…`);
      await stage(node, s);
    }
  } catch (e) {
    fcReviewToast(`Write all: ${e}`, "#d93025");
  } finally {
    setBusy(node, false);
  }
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
    re.onclick = () => stage(node, "cast", c.id).catch((e) => fcReviewToast(`Cast ${c.name || c.id}: ${e}`, "#d93025"));
    bar.append(label, re);
  }
  return bar;
}

function sceneRow(node, plan, s, i) {
  const st = node._imw, { iw, ih, row, castOff } = st.size;
  const top = castOff + i * row;
  // number tile: the Artist image of the picked variant, else gray (iw x ih, the film format)
  const t = el("div", "imsb-t");
  t.style.cssText = `top:${top}px;width:${iw}px;height:${ih}px`;
  const url = sceneImageUrl(plan, s);
  if (url) {
    const img = el("img");
    img.src = url;
    img.draggable = false;
    t.appendChild(img);
  } else t.classList.add("ph");
  t.appendChild(el("div", "no", String(i + 1)));
  st.board.appendChild(t);
  // prompt box, SAME height as the tile (width 250 = the Director's prompt column)
  const box = el("div", "imsb-p");
  box.style.cssText = `left:${iw + SB_GAP}px;top:${top}px;width:${SB_PROMPT_W}px;height:${ih}px`;
  const hd = el("div", "hd");
  // shot select (the 11 SHOTS values; a choice sets shot + shot_auto=false, "auto" sets shot_auto=true)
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
  sel.style.cssText = "background:#1b1b1b;color:#ddd;border:1px solid #444;border-radius:3px;font:12px system-ui;padding:2px 3px;max-width:130px;";
  sel.title = "Shot (camera size). Choosing one turns the LLM auto shot off; 'auto' lets the LLM choose.";
  sel.onchange = () => {
    const p = readPlan(node);
    const sc = p?.scenes?.[i];
    if (!sc) return;
    if (sel.value === "auto") { sc.shot_auto = true; sc.shot = ""; }
    else { sc.shot_auto = false; sc.shot = sel.value; }
    writePlan(node, p);
    render(node);
  };
  const re = el("span", "ct", "↻");
  re.title = `Rewrite scene ${i + 1} (stage fields, only=${s.id}; a draft is kept)`;
  re.onpointerdown = (e) => e.stopPropagation();
  re.onclick = (e) => { e.stopPropagation(); stage(node, "fields", s.id).catch((err) => fcReviewToast(`Scene ${i + 1}: ${err}`, "#d93025")); };
  hd.append(sel, re);
  box.appendChild(hd);
  // the beat (display only; edited by the beats stage)
  const beat = el("div", null, String(s.beat || ""));
  beat.style.cssText = "font:600 11px system-ui;color:#aaa;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
  beat.title = String(s.beat || "");
  box.appendChild(beat);
  // the image prompt (editable -> plan edit on blur; empty edit shows the computed prompt)
  const ed = document.createElement("div");
  ed.contentEditable = "true";
  ed.style.cssText = "flex:1;min-height:0;overflow:auto;background:#1b1b1b;color:#ddd;border:1px solid #444;border-radius:3px;" +
    "font:12px system-ui;padding:4px;white-space:pre-wrap;word-break:break-word;outline:none;";
  ed.textContent = String(s.edit || "").trim() ? s.edit : imagePrompt(plan, i);
  ed.onkeydown = (e) => e.stopPropagation();
  ed.onblur = () => {
    const p = readPlan(node);
    const sc = p?.scenes?.[i];
    if (!sc) return;
    const v = ed.innerText.replace(/\n+$/, "");
    if (v !== String(sc.edit || "")) { sc.edit = v; writePlan(node, p); }
  };
  box.appendChild(ed);
  st.board.appendChild(box);
  // drafts A-D: text boxes of the tile height (the letter in its own 18 px head row, the text below),
  // click = pick via the writer route, the picked one outlined black
  const drafts = Array.isArray(s.drafts) ? s.drafts.filter((d) => d && typeof d === "object") : [];
  let pick = parseInt(s.pick, 10);
  if (!Number.isInteger(pick) || pick < 0 || pick >= drafts.length) pick = Math.max(0, drafts.length - 1);
  drafts.forEach((d, k) => {
    const db = el("div", "imw-d");
    if (k === pick) db.classList.add("sel");
    db.style.cssText = `left:${iw + SB_GAP + SB_PROMPT_W + SB_GAP + k * (SB_DRAFT_W + SB_GAP)}px;top:${top}px;width:${SB_DRAFT_W}px;height:${ih}px`;
    db.title = `Draft ${"ABCD"[k]} - click to restore it (pick ${k})`;
    db.appendChild(el("div", "hd", "ABCD"[k]));
    db.appendChild(el("div", "tx", String(d.edit || "").trim() || String(d.beat || "").trim() || ""));
    db.onclick = () => pickDraft(node, s.id, k);
    st.board.appendChild(db);
  });
}

export function render(node) {
  const st = node._imw;
  if (!st) return;
  const plan = readPlan(node);
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const cast = plan ? (plan.cast || []).filter((c) => c && typeof c === "object") : [];
  const { iw, ih, row } = sbGeom(node);
  const castOff = cast.length ? CAST_H + SB_GAP : 0;
  const nDrafts = scenes.reduce((m, s) => Math.max(m, Array.isArray(s.drafts) ? s.drafts.length : 0), 0);
  const w = up10(2 * SB_MARGIN + iw + SB_GAP + SB_PROMPT_W + nDrafts * (SB_GAP + SB_DRAFT_W));
  const h = scenes.length ? castOff + scenes.length * row - SB_GAP : 0;
  st.size = { iw, ih, row, castOff, w, h };
  st.cnt.textContent = String(scenes.length || (parseInt(imWidget(node, "scenes")?.value, 10) || 0));
  st.board.replaceChildren();
  st.board.style.height = `${h}px`;
  if (cast.length) st.board.appendChild(castBar(node, plan, cast));
  scenes.forEach((s, i) => sceneRow(node, plan, s, i));
  st.w = node.size[0];
  node.setSize([w, node.computeSize()[1]]);
  node.setDirtyCanvas?.(true, true);
  st.sig = signature(node);
}

// ---------------------------------------------------------------------------
// Extension
// ---------------------------------------------------------------------------

function addWriter(node) {
  if (node._imw) return;
  const root = el("div", "imsb");
  const tb = el("div", "imsb-tb");
  const cnt = el("div", "imsb-cnt");
  const less = el("b", null, "◀"), num = el("span", null, "0"), more = el("b", null, "▶");
  cnt.append("scenes", less, num, more);
  const changeScenes = (d) => {
    const plan = readPlan(node);
    const w = imWidget(node, "scenes");
    const cur = plan ? plan.scenes.filter((s) => s && typeof s === "object").length : (parseInt(w?.value, 10) || 4);
    const next = Math.max(MIN_SCENES, Math.min(MAX_SCENES, cur + d));
    if (next === cur) { fcReviewToast(next > cur ? `Max ${MAX_SCENES} scenes` : `Min ${MIN_SCENES} scene`, "#e68929"); return; }
    if (plan) {
      while (plan.scenes.length > next) removeScene(plan, plan.scenes[plan.scenes.length - 1].id);
      while (plan.scenes.length < next) addScene(plan);
      writePlan(node, plan);
    }
    if (w && w.value !== next) {
      const old = w.value;
      w.value = next;
      w.callback?.(next);
      node.onWidgetChanged?.("scenes", next, old, w);
      node.graph?.incrementVersion?.();
    }
    render(node);
  };
  less.onclick = () => changeScenes(-1);
  more.onclick = () => changeScenes(1);
  const bWrite = el("button", null, "✎ Write all");
  bWrite.title = "Writes the plan in three LLM stages: beats, cast, fields (the LLM of the settings chain)";
  bWrite.onclick = () => writeAll(node);
  const pbar = el("div", "imsb-pp");
  pbar.appendChild(el("span"));
  tb.append(cnt, bWrite, pbar);
  const board = el("div", "imsb-bd");
  root.append(tb, board);
  const st = node._imw = { root, board, pbar, cnt: num, bWrite, size: null, sig: "", w: 0, busy: false };
  const height = () => up10(SB_TOOLBAR_H + (st.size?.h || 0) + 8);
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
    if (ae && st.root.contains(ae) && (ae.isContentEditable || ae.tagName === "SELECT" || ae.tagName === "INPUT")) return;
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
    setTimeout(() => { imToggleWidget(imWidget(node, "plan"), false); imToggleWidget(imWidget(node, "scenes"), false); }, 0);
    const onConfigure = node.onConfigure;
    node.onConfigure = function (...args) {
      const r = onConfigure?.apply(this, args);
      setTimeout(() => {
        render(this);
        imToggleWidget(imWidget(this, "plan"), false);
        imToggleWidget(imWidget(this, "scenes"), false);
      }, 0);
      return r;
    };
  },
});
