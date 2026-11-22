// Prompt writing progress in the Director's storyboard (user 2026-11-15: "separate progress bar for prompt
// generation, estimate the time, log it, refine the estimate, same look as image gen").
// The server (director_prompts.write_prompts) sends infinite_movie.prompt_progress: start (count + estimates from
// the timing log), plan_done, prompt / prompt_done per film, done. The estimate refines itself during the run:
// measured prompt durations replace the logged median as soon as the first one is done.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fmtTime } from "./im_progress.js";

export const PP_CSS = `
.imsb-pp { flex-basis:100%; height:22px; border-radius:3px; background:#202020; display:flex; align-items:center;
  padding:0 6px; box-sizing:border-box; visibility:hidden; }
.imsb-pp span { font:bold 11px system-ui; color:#fff; background:rgba(20,20,20,0.85); padding:2px 6px; border-radius:3px;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }`;

// Remaining seconds and fraction of a running prompt job (state p, now in ms).
export function promptEta(p, now) {
  const el = (now - p.t0) / 1000;
  const avg = p.done.length ? p.done.reduce((a, b) => a + b, 0) / p.done.length : p.estPrompt;
  let rem;
  if (p.phase === "plan") rem = Math.max(p.estPlan - el, 1) + p.n * avg;
  else if (p.phase === "prompt") rem = Math.max(avg - (now - p.kStart) / 1000, 1) + avg * (p.n - p.k - 1);
  else rem = 0;
  return { el, rem, frac: p.phase === "done" ? 1 : el / (el + rem) };
}

function draw(node) {
  const p = node._impp, bar = node._imsb?.pbar;
  if (!p || !bar) return;
  const { el, rem, frac } = promptEta(p, p.end || Date.now());
  const pct = Math.round(Math.min(1, Math.max(0, frac)) * 100);
  bar.style.visibility = "visible";
  bar.style.background = p.phase === "done" ? "#1a7f37"
    : `linear-gradient(90deg, #39ff14 0%, #39ff14 ${pct}%, #202020 ${pct}%, #202020 100%)`;   // = Cut's render bar
  bar.firstChild.textContent = p.phase === "done" ? `✓ ${p.n} prompt${p.n === 1 ? "" : "s"} written · ${fmtTime(el)}`
    : p.phase === "plan" ? `✎ Story plan… · ${fmtTime(rem)} left`
    : `✎ Prompt ${p.k + 1}/${p.n} · ${fmtTime(rem)} left`;
  bar.title = `Estimate from earlier runs: plan ${Math.round(p.estPlan)} s, prompt ${Math.round(p.estPrompt)} s` +
    (p.done.length ? ` · this run: ${(p.done.reduce((a, b) => a + b, 0) / p.done.length).toFixed(1)} s per prompt` : "");
}

function stop(node, hideAfterMs) {
  const p = node._impp;
  if (!p) return;
  clearInterval(p.timer);
  if (!p.end) { p.end = Date.now(); p.phase = "done"; }
  draw(node);
  setTimeout(() => { if (node._impp === p && node._imsb?.pbar) node._imsb.pbar.style.visibility = "hidden"; }, hideAfterMs);
}

// The Writer and the Artist carry the same bar element (grid toolbar row 2, always visible): mirror the
// prompt job there, and return it to "idle" when the job ends.
function sideBars() {
  const out = [];
  for (const n of app.graph?._nodes || []) {
    const bar = n._imw?.pbar || n._ima?.pbar;
    if (bar) out.push(bar);
  }
  return out;
}

function drawSideBars(node) {
  const p = node._impp;
  if (!p) return;
  const { el, rem, frac } = promptEta(p, p.end || Date.now());
  const pct = Math.round(Math.min(1, Math.max(0, frac)) * 100);
  const text = p.phase === "done" ? `✓ ${p.n} prompt${p.n === 1 ? "" : "s"} written · ${fmtTime(el)}`
    : p.phase === "plan" ? `✎ Story plan… · ${fmtTime(rem)} left`
    : `✎ Prompt ${p.k + 1}/${p.n} · ${fmtTime(rem)} left`;
  for (const bar of sideBars()) {
    if (bar._imwp) continue;   // 215e: a writer stage owns the bar (progress / error)
    bar._impp = true;
    bar.style.background = p.phase === "done" ? "#1a7f37"
      : `linear-gradient(90deg, #39ff14 0%, #39ff14 ${pct}%, #202020 ${pct}%, #202020 100%)`;
    bar.replaceChildren();
    const span = document.createElement("span");
    span.textContent = text;
    bar.appendChild(span);
  }
}

function idleSideBars() {
  for (const bar of sideBars()) {
    if (bar._imwp) continue;   // 215e: a writer stage owns the bar (progress / error)
    if (!bar._impp) continue;
    bar._impp = false;
    bar.style.background = "";
    bar.replaceChildren();
    const span = document.createElement("span");
    span.textContent = "idle";
    bar.appendChild(span);
  }
}

// ---------------------------------------------------------------------------
// 215e: Writer stage progress (event infinite_movie.writer_progress): the real fill of the
// Writer/Artist bars (.imsb-pp, toolbar row 2) while the writer LLM stages run. The server
// (writer_nodes.run_stage / run_batch_stage) sends one event per finished LLM call:
// {node, stage, done, total, label}. Fill width = done/total, text "<Label> – scene k/n ·
// 42 % · 0:12". When the action ends (the node is no longer busy): the error + retry (as
// before) or idle. The bar is owned via _impp (paintPbar in im_writer.js yields) and _imwp
// (the Director's side-bar mirror above skips it).
// ---------------------------------------------------------------------------

// The running Writer: the payload carries no node id (the POST body has none) - the one whose
// plan action (runAction) or story batch stage (postStage) is busy.
function runningWriter(d) {
  const nodes = app.graph?._nodes || [];
  if (d.node) {
    const n = nodes.find((x) => String(x.id) === String(d.node).split(":")[0]);
    if (n?._imw) return n;
  }
  return nodes.find((n) => n._imw?.busy || n._imw?.storyPanel?.busy || n._imbStageBusy) || null;
}

function drawWriterProgress(node) {
  const p = node._imwp;
  if (!p) return;
  const el = (Date.now() - p.t0) / 1000;
  const pct = Math.round(Math.min(1, p.total ? p.done / p.total : 0) * 100);
  const text = `${p.label} – scene ${p.done}/${p.total} · ${pct} % · ${fmtTime(el)}`;
  for (const bar of sideBars()) {
    // Self-healing fill: the bars are created with a span only (im_writer.js / im_artist.js),
    // and the Director's mirror replaceChildren()s them - re-create the fill when it is gone.
    let fill = bar.querySelector(":scope > .imsb-ppf");
    if (!fill) {
      fill = document.createElement("div");
      fill.className = "imsb-ppf";
      bar.insertBefore(fill, bar.firstChild);
    }
    bar._impp = true;
    bar._imwp = true;
    fill.style.width = pct + "%";
    let span = bar.querySelector(":scope > span");
    if (!span) {
      span = document.createElement("span");
      bar.appendChild(span);
    }
    span.textContent = text;
    span.style.textAlign = "right";   // the text sits on the right over the fill
  }
}

// The action ended: draw the post-state (error + retry, else idle) and release the bar.
function releaseWriterBar(node) {
  const p = node._imwp;
  if (!p) return;
  clearInterval(p.timer);
  node._imwp = null;
  const w = node._imw;
  for (const bar of sideBars()) {
    bar._impp = false;
    bar.style.background = "";
    bar.replaceChildren();
    if (w?.error) {
      // Keep the ownership (_imwp) so the Director's idle mirror does not wipe the error.
      bar._imwp = true;
      const msg = document.createElement("span");
      msg.textContent = `✗ ${w.error.label}: ${w.error.message}`;
      msg.title = w.error.message;
      const retry = document.createElement("button");
      retry.textContent = "retry";
      retry.title = `Retry: ${w.error.label}`;
      retry.onclick = () => { const fn = w.error.fn; w.error = null; fn(); };
      bar.append(msg, retry);
    } else {
      bar._imwp = false;
      const span = document.createElement("span");
      span.textContent = "idle";
      bar.appendChild(span);
    }
  }
}

function startWriterTimer(node) {
  if (!node._imwp || node._imwp.timer) return;
  node._imwp.timer = setInterval(() => {
    const p = node._imwp;
    if (!p) return;
    const w = node._imw;
    const busy = w?.busy || w?.storyPanel?.busy || node._imbStageBusy;
    if (!busy) { releaseWriterBar(node); return; }
    drawWriterProgress(node);   // refresh the elapsed time
  }, 500);
}

api.addEventListener("infinite_movie.writer_progress", (e) => {
  const d = e.detail || {};
  const node = runningWriter(d);
  if (!node?._imw) return;
  const now = Date.now();
  if (!node._imwp) {
    node._imwp = { t0: now, done: d.done || 0, total: d.total || 1, label: d.label || d.stage || "", stage: d.stage, timer: 0 };
  } else {
    Object.assign(node._imwp, { done: d.done || 0, total: d.total || 1, label: d.label || d.stage || "", stage: d.stage });
  }
  startWriterTimer(node);
  drawWriterProgress(node);
});

api.addEventListener("infinite_movie.prompt_progress", (e) => {
  const d = e.detail || {}, node = app.graph?.getNodeById?.(String(d.node).split(":")[0]);
  if (!node?._imsb) return;
  const now = Date.now();
  if (d.phase === "start") {
    clearInterval(node._impp?.timer);
    node._impp = { t0: now, n: d.n || 0, estPlan: d.est_plan || 0, estPrompt: d.est_prompt || 20, phase: d.plan ? "plan" : "prompt",
      k: 0, kStart: now, done: [], end: 0, timer: setInterval(() => { draw(node); drawSideBars(node); }, 500) };   // local redraw only, no server poll
  }
  const p = node._impp;
  if (!p) return;
  if (d.phase === "prompt") Object.assign(p, { phase: "prompt", k: d.k, kStart: now });
  if (d.phase === "prompt_done" && d.seconds > 0) p.done.push(d.seconds);
  if (d.phase === "done") { stop(node, 5000); drawSideBars(node); setTimeout(idleSideBars, 5000); return; }
  draw(node);
  drawSideBars(node);
});

// The queue drained (error / cancel included): close a bar that never got its "done".
api.addEventListener("status", (e) => {
  if (e.detail?.exec_info?.queue_remaining !== 0) return;
  for (const n of app.graph?._nodes || []) if (n._impp && !n._impp.end) stop(n, 3000);
  setTimeout(idleSideBars, 3000);
});
