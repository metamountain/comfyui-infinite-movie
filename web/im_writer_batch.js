// Story-input cascade for InfiniteMovieWriter (task 189/190, 213-P3):
// one premise + hand-entered scene parts -> two raw stories -> optional story details
// (characters) -> two refinements per raw story. The full batch JSON is persisted in the hidden
// advanced `batch` widget; the DOM controls are a view/editor over that value. 213-P3: the cascade
// is optional at every step - "Use for scenes" at the premise, each raw story and each developed
// story takes that text DIRECTLY into the scene plan (no intermediary stories or character data
// required, the backend supports refinement without details), the chosen text/source is recorded
// in the batch (selected_source) and the other branches stay stored.
import { api } from "../../scripts/api.js";
import { fcReviewToast, imWidget } from "./im_common.js";

const FIELDS = [
  ["name", "Name"], ["role", "Role"], ["goal", "Goal"],
  ["relationships", "Relationships"], ["visual", "Visual identity"],
];

const CSS = `
.imb-panel { width:100%; box-sizing:border-box; padding:0;
  color:#dedede; background:transparent; border:0;
  font:12px system-ui,sans-serif; display:flex; flex-direction:column; gap:10px; overflow:visible; }
.imb-panel * { box-sizing:border-box; }
.imb-box { width:100%; height:150px; min-height:150px; max-height:150px; padding:8px 10px;
  background:#171717; border:1px solid #383838; border-radius:0; display:flex; flex-direction:column;
  gap:6px; overflow:hidden; }
.imb-head { display:flex; align-items:center; gap:8px; height:20px; flex:none; }
.imb-title { font-size:12px; font-weight:700; color:#f0f0f0; letter-spacing:.02em; white-space:nowrap; }
.imb-sub { color:#969696; font-size:11px; margin-left:auto; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.imb-panel button { flex:none; color:#e6e6e6; background:#292929; border:1px solid #555;
  border-radius:0; padding:4px 8px; font:600 11px system-ui; cursor:pointer; }
.imb-panel button:hover:not(:disabled) { background:#3a3a3a; border-color:#888; }
.imb-panel button:disabled { opacity:.38; cursor:default; }
.imb-panel button.imb-btn-primary { background:#353535; border-color:#6a6a6a; color:#f0f0f0; font-weight:700; padding:0 12px; height:28px; }
.imb-panel button.imb-btn-primary:hover:not(:disabled) { background:#444; border-color:#888; }
.imb-panel textarea,.imb-panel input { min-width:0; color:#e3e3e3; background:#202020;
  border:1px solid #484848; border-radius:0; padding:6px; font:12px/1.35 system-ui;
  outline:none; resize:none; }
.imb-panel textarea:focus,.imb-panel input:focus { border-color:#777; }
.imb-premise-row { display:flex; flex:1; min-height:0; gap:10px; align-items:stretch; margin:0; }
.imb-premise-row .imb-premise { flex:1; min-height:0; height:100%; margin:0; }
.imb-premise { width:100%; height:100%; margin:0; }
.imb-actions { display:flex; flex:none; height:28px; align-items:center; justify-content:flex-end; gap:8px; margin:0; }
.imb-section { margin-top:10px; border-top:1px solid #343434; padding-top:10px; }
.imb-section-h { display:flex; align-items:center; gap:10px; margin-bottom:10px; color:#bbb; font-weight:700; }
.imb-parts { display:flex; flex-direction:column; gap:10px; }
.imb-part { display:grid; grid-template-columns:minmax(280px,1fr) 70px 140px 30px 30px;
  gap:10px; align-items:start; }
.imb-part textarea { height:46px; min-height:46px; resize:vertical; }
.imb-part input { height:30px; }
.imb-lock { width:30px; height:30px; padding:0!important; font-size:13px!important; }
.imb-status { color:#8f8f8f; font-size:10px; padding:0 0 10px; }
.imb-status.stale { color:#e0a252; }
.imb-table { display:grid; grid-template-columns:280px 310px 280px 280px; gap:10px; min-width:1180px;
  align-items:start; }
.imb-colhead { display:flex; align-items:center; height:20px; padding:0 0; color:#9f9f9f;
  font-size:10px; text-transform:uppercase; letter-spacing:.06em; }
.imb-branch { display:contents; }
.imb-card { min-width:0; padding:10px; border:1px solid #3e3e3e; border-radius:3px;
  background:#202020; display:flex; flex-direction:column; gap:10px; }
.imb-card.stale { border-color:#9a6e31; }
.imb-card-h { display:flex; align-items:center; gap:10px; min-height:20px; flex-wrap:wrap; }
.imb-card-title { color:#e4e4e4; font-weight:700; }
.imb-card-state { color:#8d8d8d; font-size:10px; margin-left:auto; }
.imb-rawtext { width:100%; height:190px; min-height:190px; }
.imb-reftext { width:100%; height:230px; min-height:230px; }
.imb-charlist { display:flex; flex-direction:column; gap:10px; overflow:visible; }
.imb-char { padding:10px; background:#191919; border:1px solid #333; border-radius:3px; }
.imb-charhead { display:flex; gap:10px; align-items:center; margin-bottom:10px; color:#adadad; font-size:10px; }
.imb-field { display:grid; grid-template-columns:80px minmax(0,1fr) 30px; gap:10px; align-items:center; margin:10px 0; }
.imb-field label { overflow:hidden; color:#9f9f9f; white-space:nowrap; text-overflow:ellipsis; font-size:10px; }
.imb-field textarea { height:30px; min-height:30px; resize:vertical; }
.imb-lockfield { width:30px; height:30px; padding:0!important; font-size:11px!important; }
.imb-notes { color:#999; font-size:10px; line-height:1.3; }
.imb-notes b { color:#bbb; }
.imb-picked { border-color:#a88756; box-shadow:inset 0 0 0 1px #a88756; }
.imb-empty { color:#777; font-style:italic; padding:9px 2px; }
`;
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: CSS }));

const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

function sceneSlots(rawId) {
  return ["f1", "f2"].map((suffix) => ({
    id: `${rawId}-${suffix}`, parent_raw: rawId, text: "", status: "pending",
    preserved_beats: [], added_details: [], locked: false, stale: false,
  }));
}

function rawSlots() {
  return ["r1", "r2"].map((id) => ({
    id, text: "", status: "pending", locked: false, stale: false, cast_stale: false,
    characters: [], refinements: sceneSlots(id),
  }));
}

function makeBatch(node) {
  const initial = String(imWidget(node, "story")?.value || "").trim();
  const id = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return {
    version: 1, id: `b-${id}`,
    input: { premise: initial, title: String(imWidget(node, "title")?.value || "").trim(),
      style: String(imWidget(node, "style")?.value || "").trim(),
      scene_count: parseInt(imWidget(node, "scenes")?.value, 10) || 4, scene_parts: [] },
    raw_stories: rawSlots(), selected_refinement: "",
    selected_source: { kind: "", id: "" },   // 213-P3: the text used for the scenes (premise / raw / refinement)
  };
}

function readBatch(node) {
  const value = imWidget(node, "batch")?.value;
  if (typeof value === "string" && value.trim()) {
    try {
      const d = JSON.parse(value);
      if (d?.version === 1 && d.input && Array.isArray(d.input.scene_parts) &&
          Array.isArray(d.raw_stories) && d.raw_stories.length === 2 &&
          d.raw_stories.every((r) => Array.isArray(r.refinements) && r.refinements.length === 2)) return d;
    } catch { /* recover below without dropping the node */ }
  }
  return makeBatch(node);
}

function writeBatch(node, batch) {
  const widget = imWidget(node, "batch");
  if (!widget) return;
  const value = JSON.stringify(batch);
  if (widget.value === value) return;
  const old = widget.value;
  widget.value = value;
  widget.callback?.(value);
  node.onWidgetChanged?.("batch", value, old, widget);
  node.graph?.incrementVersion?.();
}

function setWidget(node, name, value) {
  const widget = imWidget(node, name);
  if (!widget) return;
  const old = widget.value;
  widget.value = value;
  widget.callback?.(value);
  node.onWidgetChanged?.(name, value, old, widget);
  node.graph?.incrementVersion?.();
}

function stamp(batch) {
  return JSON.stringify({
    premise: batch.input.premise, title: batch.input.title, style: batch.input.style,
    scene_count: batch.input.scene_count,
    scene_parts: batch.input.scene_parts.map(({ id, text, order, target }) => ({ id, text, order, target })),
  });
}

function syncInput(node, batch, premise, filterParts = false) {
  const before = stamp(batch);
  batch.input.premise = String(premise ?? batch.input.premise ?? "").trim();
  batch.input.title = String(imWidget(node, "title")?.value || "").trim();
  batch.input.style = String(imWidget(node, "style")?.value || "").trim();
  batch.input.scene_count = Math.max(1, Math.min(12, parseInt(imWidget(node, "scenes")?.value, 10) || 4));
  // Empty placeholder rows are UI-only; the backend receives only complete manual parts.
  if (filterParts) batch.input.scene_parts = (batch.input.scene_parts || []).filter((p) => String(p.text || "").trim());
  if (before !== stamp(batch)) {
    batch.selected_refinement = "";
    for (const raw of batch.raw_stories) {
      if (raw.status === "done") raw.stale = true;
      raw.cast_stale = true;
      for (const ref of raw.refinements) if (ref.status === "done") ref.stale = true;
    }
  }
  return batch;
}

function markCastAndRefinementsStale(raw) {
  raw.cast_stale = false;
  for (const ref of raw.refinements) if (ref.status === "done") ref.stale = true;
}

async function postStage(node, batch, stage, branch) {
  if (node._imbStageBusy) throw new Error("A story stage is already running.");
  node._imbStageBusy = true;
  try {
    batch = syncInput(node, batch, node._imbPremise?.value ?? batch.input.premise, true);
    if (!String(batch.input.premise || "").trim()) throw new Error("Enter a film premise first.");
    if (stage === "raw" && !branch && batch.raw_stories.some((r) => r.locked)) {
      throw new Error("Unlock each raw story you want regenerated; use the per-story button.");
    }
    writeBatch(node, batch);
    node._imbPanelRoot?.querySelectorAll("button,textarea,input,select").forEach((item) => { item.disabled = true; });
    const response = await api.fetchApi("/infinite_movie/writer/batch", {
      method: "POST", body: JSON.stringify({ batch, stage, branch: branch || "", llm: node._imbLlm() }),
    });
    let data = null;
    try { data = await response.json(); } catch { /* show the HTTP status below */ }
    if (data?.error) throw new Error(data.error);
    if (!response.ok) throw new Error(`/infinite_movie/writer/batch failed (HTTP ${response.status})`);
    if (typeof data?.batch !== "string") throw new Error("Batch route returned no batch JSON.");
    const updated = JSON.parse(data.batch);
    if (stage === "raw") {
      for (const raw of updated.raw_stories) {
        if (!branch || raw.id === branch) { raw.stale = false; raw.cast_stale = true; }
      }
      if (!branch || updated.selected_refinement?.startsWith(`${branch}-`)) updated.selected_refinement = "";
    } else if (stage === "cast") {
      const raw = updated.raw_stories.find((r) => r.id === branch);
      if (raw) {
        raw.cast_stale = false; raw.refinements.forEach((r) => { r.stale = true; });
        if (updated.selected_refinement?.startsWith(`${branch}-`)) updated.selected_refinement = "";
      }
    } else if (stage === "refine") {
      for (const raw of updated.raw_stories) {
        for (const ref of raw.refinements) if (!branch || raw.id === branch || ref.id === branch) ref.stale = false;
      }
    }
    writeBatch(node, updated);
    return updated;
  } finally {
    node._imbStageBusy = false;
    node._imbRender?.();
  }
}

function button(label, title, fn, disabled = false, cls = "") {
  const b = el("button", cls, label);
  b.title = title || "";
  b.disabled = disabled;
  b.onclick = (event) => { event.stopPropagation(); fn(event); };
  b.onpointerdown = (event) => event.stopPropagation();
  return b;
}

function autoArea(node, value, title, onInput, className) {
  const a = el("textarea", className);
  a.value = String(value || "");
  a.title = title || "";
  a.style.overflow = "hidden";
  const fit = () => { a.style.height = "auto"; a.style.height = `${Math.ceil(Math.max(30, a.scrollHeight) / 10) * 10}px`; };
  a.onkeydown = (event) => event.stopPropagation();
  fit();
  a.oninput = () => { fit(); onInput(a.value); node._imwLayout?.(); };
  return a;
}

function buildPartEditor(node, batch, part, index) {
  const row = el("div", "imb-part");
  const text = autoArea(node, part.text, "Manual scene part; typing locks this text", (value) => {
    part.text = value;
    part.locked = true;
    markAllStale(batch);
    writeBatch(node, batch);
  }, "");
  const order = document.createElement("input");
  order.type = "number"; order.min = "1"; order.max = "12"; order.placeholder = "Scene #";
  order.value = part.order ?? ""; order.title = "Optional scene order";
  order.onkeydown = (event) => event.stopPropagation();
  order.oninput = () => { part.order = order.value === "" ? null : Number(order.value); markAllStale(batch); writeBatch(node, batch); };
  const target = document.createElement("input");
  target.placeholder = "Target"; target.value = part.target || ""; target.title = "Optional scene target";
  target.onkeydown = (event) => event.stopPropagation();
  target.oninput = () => { part.target = target.value; markAllStale(batch); writeBatch(node, batch); };
  const lock = button(part.locked ? "🔒" : "🔓", part.locked ? "Unlock scene part" : "Lock scene part",
    () => { part.locked = !part.locked; writeBatch(node, batch); node._imbRender?.(); });
  lock.className = "imb-lock";
  const remove = button("×", "Remove scene part", () => {
    batch.input.scene_parts.splice(index, 1); markAllStale(batch); writeBatch(node, batch); node._imbRender?.();
  });
  remove.className = "imb-lock";
  row.append(text, order, target, lock, remove);
  return row;
}

function markAllStale(batch) {
  batch.selected_refinement = "";
  for (const raw of batch.raw_stories) {
    if (raw.status === "done") raw.stale = true;
    raw.cast_stale = true;
    for (const ref of raw.refinements) if (ref.status === "done") ref.stale = true;
  }
}

function detailEditor(node, batch, raw) {
  const group = el("div", "imb-charlist");
  if (!raw.characters.length) {
    group.appendChild(el("div", "imb-empty", raw.cast_stale
      ? "The story details are stale after this story changed."
      : "No story details yet - optional, the stories can be developed without them."));
    return group;
  }
  raw.characters.forEach((character, index) => {
    const card = el("div", "imb-char");
    const head = el("div", "imb-charhead");
    head.append(el("b", null, character.name || `Story detail ${index + 1}`));
    head.append(el("span", null, character.id));
    head.appendChild(button("×", "Remove this story detail; 'Suggest details' may add it again", () => {
      raw.characters.splice(index, 1);
      markCastAndRefinementsStale(raw);
      batch.selected_refinement = "";
      writeBatch(node, batch); node._imbRender?.();
    }));
    card.appendChild(head);
    for (const [key, label] of FIELDS) {
      const line = el("div", "imb-field");
      line.appendChild(el("label", null, label));
      const field = autoArea(node, character[key], label, (value) => {
        character[key] = value;
        character.locked = Array.isArray(character.locked) ? character.locked : [];
        if (!character.locked.includes(key)) character.locked.push(key);
        markCastAndRefinementsStale(raw);
        batch.selected_refinement = "";
        writeBatch(node, batch);
      }, "");
      line.appendChild(field);
      const locked = (character.locked || []).includes(key);
      const toggle = button(locked ? "🔒" : "🔓", locked ? `Unlock ${label}` : `Lock ${label}`, () => {
        // Re-read the lock state at click time: typing locks the field without a re-render, so the
        // render-time `locked` can be stale (the toggle would then add the key a second time).
        const isLocked = (character.locked || []).includes(key);
        character.locked = Array.isArray(character.locked) ? character.locked : [];
        character.locked = isLocked ? character.locked.filter((f) => f !== key) : [...character.locked, key];
        writeBatch(node, batch); node._imbRender?.();
      });
      toggle.className = "imb-lockfield";
      line.appendChild(toggle);
      card.appendChild(line);
    }
    group.appendChild(card);
  });
  return group;
}

function rawCard(node, batch, raw, index) {
  const picked = batch.selected_source?.kind === "raw" && batch.selected_source?.id === raw.id;
  const card = el("section", `imb-card${raw.stale ? " stale" : ""}${picked ? " imb-picked" : ""}`);
  const head = el("div", "imb-card-h");
  head.append(el("span", "imb-card-title", `Raw story ${index + 1}`));
  head.append(el("span", `imb-card-state${raw.stale ? " stale" : ""}`, raw.stale ? "stale" : raw.status));
  head.appendChild(button(raw.locked ? "🔒" : "🔓", raw.locked ? "Unlock raw story" : "Lock raw story",
    () => { raw.locked = !raw.locked; writeBatch(node, batch); node._imbRender?.(); }));
  head.appendChild(button("↻", "Regenerate only this raw story", () => {
    postStage(node, batch, "raw", raw.id).catch((error) => fcReviewToast(`Raw story: ${error}`, "#d93025"));
  }, raw.locked));
  head.appendChild(button(picked ? "Selected · Use for scenes" : "Use for scenes",
    "Use this raw story directly for the scenes (no character data required)",
    () => node._imbUseStory?.(raw.text, "raw", raw.id), !raw.text.trim() || raw.stale));
  card.appendChild(head);
  const text = autoArea(node, raw.text, "Typing locks this raw story; unlock it before regenerating", (value) => {
    raw.text = value; raw.status = value.trim() ? "done" : "pending"; raw.locked = true;
    raw.stale = false; markCastAndRefinementsStale(raw); batch.selected_refinement = ""; writeBatch(node, batch);
  }, "imb-rawtext");
  card.appendChild(text);
  return card;
}

function detailColumn(node, batch, raw, index) {
  const card = el("section", `imb-card${raw.cast_stale ? " stale" : ""}`);
  const head = el("div", "imb-card-h");
  head.append(el("span", "imb-card-title", `Story details · ${index + 1}`));
  head.append(el("span", "imb-card-state", raw.cast_stale ? "stale" : raw.characters.length ? `${raw.characters.length} details` : "optional"));
  head.appendChild(button("+ Add detail", "Add a story detail manually (optional)", () => {
    const maxId = raw.characters.reduce((n, c) => Math.max(n, Number(new RegExp(`^${raw.id}-c(\\d+)$`).exec(c.id || "")?.[1] || 0)), 0);
    const next = maxId + 1;
    raw.characters.push({ id: `${raw.id}-c${next}`, locked: [], name: "", role: "", goal: "", relationships: "", visual: "" });
    markCastAndRefinementsStale(raw); batch.selected_refinement = "";
    writeBatch(node, batch); node._imbRender?.();
  }));
  head.appendChild(button("Suggest details", "Suggest the story details (characters) from this raw story (optional)", () => {
    postStage(node, batch, "cast", raw.id).catch((error) => fcReviewToast(`Story details: ${error}`, "#d93025"));
  }, !raw.text.trim() || raw.stale));
  card.appendChild(head);
  card.appendChild(detailEditor(node, batch, raw));
  card.appendChild(button("Generate 2 refinements", `Generate both refinements for raw story ${index + 1} (works without story details)`, () => {
    postStage(node, batch, "refine", raw.id).catch((error) => fcReviewToast(`Refinements: ${error}`, "#d93025"));
  }, !raw.text.trim() || raw.stale || raw.refinements.some((r) => r.locked)));
  return card;
}

function refinementCard(node, batch, raw, ref, rawIndex, refIndex) {
  const picked = batch.selected_source?.kind === "refinement" && batch.selected_source?.id === ref.id;
  const card = el("section", `imb-card${ref.stale ? " stale" : ""}${picked ? " imb-picked" : ""}`);
  const head = el("div", "imb-card-h");
  head.append(el("span", "imb-card-title", `Refinement ${refIndex + 1}`));
  head.append(el("span", "imb-card-state", ref.stale ? "stale" : ref.status));
  head.appendChild(button(ref.locked ? "🔒" : "🔓", ref.locked ? "Unlock refinement" : "Lock refinement",
    () => { ref.locked = !ref.locked; writeBatch(node, batch); node._imbRender?.(); }));
  head.appendChild(button("↻", "Regenerate only this refinement", () => {
    postStage(node, batch, "refine", ref.id).catch((error) => fcReviewToast(`Refinement: ${error}`, "#d93025"));
  }, ref.locked || !raw.text.trim() || raw.stale));
  card.appendChild(head);
  const text = autoArea(node, ref.text, "Typing locks this refinement; unlock it before regenerating", (value) => {
    ref.text = value; ref.status = value.trim() ? "done" : "pending"; ref.locked = true;
    ref.stale = false; writeBatch(node, batch);
  }, "imb-reftext");
  card.appendChild(text);
  if (ref.preserved_beats?.length || ref.added_details?.length) {
    const notes = el("div", "imb-notes");
    if (ref.preserved_beats?.length) notes.append(el("div", null, `Preserved: ${ref.preserved_beats.join(" · ")}`));
    if (ref.added_details?.length) notes.append(el("div", null, `Added: ${ref.added_details.join(" · ")}`));
    card.appendChild(notes);
  }
  card.appendChild(button(picked ? "Selected · Use for scenes" : "Use for scenes",
    "Use this developed story directly for the scenes (no character data required)",
    () => node._imbUseStory?.(ref.text, "refinement", ref.id),
    ref.status !== "done" || ref.stale || raw.stale));
  return card;
}

export function createStoryBatchPanel(node, { writerLlm, useStory }) {
  const root = el("div", "imb-panel");
  node._imbPremise = null;
  const state = { root, render: null, busy: false };
  node._imwLayout = () => globalThis.requestAnimationFrame?.(() => node._imwRender?.());
  const render = () => {
    if (state.busy || (document.activeElement && root.contains(document.activeElement))) return;
    const batch = readBatch(node);
    const beforeSync = JSON.stringify(batch.input);
    syncInput(node, batch, node._imbPremise?.value ?? batch.input.premise, false);
    if (beforeSync !== JSON.stringify(batch.input)) writeBatch(node, batch);
    const content = el("div");
    const rawBox = el("div", "imb-box");
    const header = el("div", "imb-head");
    header.append(el("span", "imb-title", "1 · RAW STORY"));
    header.append(el("span", "imb-sub", "short origin prompt"));
    rawBox.appendChild(header);

    const premise = autoArea(node, batch.input.premise, "Enter your raw story / short origin prompt...", (value) => {
      syncInput(node, batch, value); writeBatch(node, batch);
    }, "imb-premise");
    node._imbPremise = premise;
    const premiseRow = el("div", "imb-premise-row");
    premiseRow.appendChild(premise);
    rawBox.appendChild(premiseRow);

    const refinedText = String(batch.raw_stories?.[0]?.text || "").trim();
    const rawActions = el("div", "imb-actions");
    const refineBtn = button(refinedText ? "↻ Refine story" : "✎ Refine story",
      "Click 1: expand Raw Story into the Refined Story box below",
      async () => {
        const b = readBatch(node);
        state.busy = true;
        render();
        try {
          const next = await postStage(node, b, "raw", "r1");
          const generated = String(next?.raw_stories?.[0]?.text || "").trim();
          if (generated) {
            const storyW = imWidget(node, "story");
            if (storyW) { storyW.value = generated; storyW.callback?.(generated); }
            const planW = imWidget(node, "plan");
            if (planW && String(planW.value || "").trim()) {
              try {
                const p = JSON.parse(planW.value);
                if (p && typeof p === "object") {
                  p.story = generated;
                  p.style = String(imWidget(node, "style")?.value || "");
                  planW.value = JSON.stringify(p);
                  planW.callback?.(planW.value);
                }
              } catch { /* ignore malformed plan JSON */ }
            }
            writeBatch(node, next);
          }
        }
        catch (error) { fcReviewToast(`Refine story: ${error}`, "#d93025"); }
        finally { state.busy = false; render(); }
      }, state.busy || !String(batch.input.premise || "").trim());
    refineBtn.classList.add("imb-btn-primary");
    rawActions.appendChild(refineBtn);
    rawBox.appendChild(rawActions);
    content.appendChild(rawBox);

    const refinedPanel = el("div", "imb-box");
    const refHeader = el("div", "imb-head");
    refHeader.append(el("span", "imb-title", "2 · REFINED STORY"));
    refHeader.append(el("span", "imb-sub", "base for cast, image & director prompts"));
    refinedPanel.appendChild(refHeader);

    let useRefinedBtn = null;
    const refinedBox = autoArea(node, batch.raw_stories?.[0]?.text || "", "Refined story (generated by Refine story or edit directly)...", (value) => {
      const b = readBatch(node);
      if (Array.isArray(b.raw_stories) && b.raw_stories[0]) {
        b.raw_stories[0].text = value;
        b.raw_stories[0].status = value.trim() ? "done" : "pending";
      }
      const storyW = imWidget(node, "story");
      if (storyW) { storyW.value = value; storyW.callback?.(value); }
      writeBatch(node, b);
      if (useRefinedBtn) useRefinedBtn.disabled = state.busy || (!String(value || "").trim() && !String(premise.value || "").trim());
    }, "imb-premise");
    const refinedRow = el("div", "imb-premise-row");
    refinedRow.appendChild(refinedBox);
    refinedPanel.appendChild(refinedRow);

    const styleW = imWidget(node, "style");
    const refActions = el("div", "imb-actions");
    if (styleW) {
      const lbl = el("span", null, "Style:");
      lbl.style.cssText = "font:600 11px system-ui;color:#aaa;flex:none;";
      const styleIn = el("input", null);
      styleIn.type = "text";
      styleIn.value = String(styleW.value || "");
      styleIn.placeholder = "Visual style (e.g. 1970s diner, film grain, warm tungsten light)";
      styleIn.style.cssText = "flex:1;height:28px;";
      styleIn.onkeydown = (e) => e.stopPropagation();
      styleIn.oninput = () => {
        styleW.value = styleIn.value;
        styleW.callback?.(styleIn.value);
        batch.input.style = styleIn.value;
        writeBatch(node, batch);
      };
      refActions.append(lbl, styleIn);
    }
    useRefinedBtn = button("✎ Write prompts",
      "Click 2: generate scenes, staffage (cast/assets), image prompts and director actions from Refined Story",
      () => {
        const base = String(refinedBox.value || "").trim() || String(premise.value || "").trim();
        const kind = String(refinedBox.value || "").trim() ? "raw" : "premise";
        node._imbUseStory?.(base, kind, kind === "raw" ? "r1" : "premise");
      }, state.busy || (!String(refinedText).trim() && !String(premise.value || "").trim()));
    useRefinedBtn.classList.add("imb-btn-primary");
    refActions.appendChild(useRefinedBtn);
    refinedPanel.appendChild(refActions);
    content.appendChild(refinedPanel);
    content.style.cssText = "display:flex;flex-direction:column;gap:10px;";
    root.replaceChildren(content);
  };

  state.render = render;
  node._imbRender = render;
  node._imbPanelRoot = root;
  node._imbLlm = () => writerLlm(node);
  node._imbUseStory = (text, kind, id) => {
    const batch = readBatch(node);
    // 213-P3: record the chosen text/source explicitly; the other branches stay stored in the batch.
    batch.selected_source = { kind, id };
    if (kind === "refinement") batch.selected_refinement = id;
    writeBatch(node, batch);
    render();
    useStory(text, { kind, id });
  };
  render();
  return state;
}
