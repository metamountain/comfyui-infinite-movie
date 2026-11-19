// Infinite Movie · workflow layout. Called from the "🔗 AUTO LAYOUT" button on the Director
// (imported by web/im_director.js).
//
// User 2026-11-03 ("engine at the very top", "help always in the middle above the fields", "box at the front separately"),
// 2026-11-13 ("README outside the groups, without a group, Settings 1, engine 0, README as tall as the groups"):
//                 ┌ 0 ENGINE (help on the left, nodes in columns) ┐
//                 └───────────────────────────────────────────────┘
//    README       ┌ 1 Settings ┐┌ 2 Images ┐┌ 3 Prompts ┐┌ 4 Director ┐┌ 5 Cut ┐┌ 6 Even Motion + Film ┐┌ 7 Upscale ┐┌ 8 GIF ┐
//   (no group,    │  help      ││  help    ││  help     ││  help      ││  help ││  help                │  ← ONE row
//    row height)  │  Nodes     ││  Nodes   ││  Nodes    ││  Nodes     ││  Nodes││  Nodes               │
// Each help note "Help: N · …" sits on top INSIDE its group "N · …". Notes without a matching group stack on the
// left like the README. Anchor: x = README note, y = top edge of the engine.
import { app } from "../../scripts/app.js";
import { fcChooseRefreshAll } from "./im_cut_state.js";
import { filmAspect, filmSquare } from "./im_viewer.js";

const T = 30;        // node title bar
const HEAD = 80;     // group header: title (32) + room for the node badge (#id …)
const PAD = 20;      // margin left/right/bottom
const GAP = 20;      // uniform gap between groups (matches PAD)
const NGAP = 20;     // uniform gap between nodes inside a group
const MINW = 440;    // minimum width of a group
// user 2026-11-15 ("graph and players maximised to the format, height variable, width fixed"): one fixed width for
// every player column (Cut's preview + analysis, Even Motion, Upscale, GIF) - variants only widen Cut itself
const PLAYER_W = 600;
// user 2026-11-15 ("everything on a simple grid, no rounding errors"): every constant above is a multiple of R, node
// sizes are rounded UP to it (csH), positions snapped - edges that should meet meet exactly.
const R = 20;
const up = (v) => Math.ceil(v / R) * R;
const snap = (v) => Math.round(v / R) * R;
const csH = (n) => up(n.computeSize()[1]);

const inRect = (n, r) => n.pos[0] >= r[0] - 5 && n.pos[1] >= r[1] - 5 && n.pos[0] < r[0] + r[2] && n.pos[1] < r[1] + r[3];
const gRect = (g) => [g.pos[0], g.pos[1], g.size[0], g.size[1]];
const findGroup = (groups, re) => groups.find((g) => re.test(g.title || ""));
const isEngineGroup = (g) => /ENGINE/i.test(g.title || "");
const isNote = (n) => /Note/i.test(n.type || "");
const isHelp = (n) => /^\s*help/i.test(n.title || "");
// "Help: 2 · Director" / "2 · Director" → number 2 and key "director". Only a LEADING group number counts, otherwise
// "ENGINE: Wan 2.2" would match "Help: 2 · Images".
const numOf = (t) => { const m = /^\s*(?:help\s*:?\s*)?(\d+)\s*·/i.exec(t || ""); return m ? +m[1] : null; };
const keyOf = (t) => (t || "").replace(/^\s*help\s*:?/i, "").replace(/[\d·:.\-]+/g, " ").trim().toLowerCase();
const helpFits = (note, grp) => {
  const a = numOf(note.title), b = numOf(grp.title);
  if (a != null && b != null) return a === b;
  return keyOf(note.title) === keyOf(grp.title);
};

// Height of the help block on top in a group (title bar + note + spacing)
const helpH = (help) => (help ? T + help.size[1] + NGAP : 0);

// Group: help centered on top, below it nodes one under another (stack) or side by side (side).
function colSize(nodes, side, help) {
  const hw = help ? help.size[0] : 0;
  if (!nodes.length) return [Math.max(MINW, hw + 2 * PAD), HEAD + (help ? T + help.size[1] : 0) + PAD];
  if (side) {
    const w = nodes.reduce((s, n) => s + n.size[0], 0) + PAD * (nodes.length - 1);
    return [Math.max(MINW, w + 2 * PAD, hw + 2 * PAD), HEAD + helpH(help) + T + Math.max(...nodes.map((n) => n.size[1])) + PAD];
  }
  const w = Math.max(...nodes.map((n) => n.size[0]));
  const h = HEAD + helpH(help) + nodes.reduce((s, n) => s + T + n.size[1], 0) + NGAP * (nodes.length - 1) + PAD;
  return [Math.max(MINW, w + 2 * PAD, hw + 2 * PAD), h];
}

function placeCol(nodes, side, help, x, y, w) {
  if (help) help.pos = [x + (w - help.size[0]) / 2, y + HEAD + T];
  const top0 = y + HEAD + helpH(help);
  if (side) {
    let nx = x + PAD;
    for (const n of nodes) { n.pos = [nx, top0 + T]; nx += n.size[0] + PAD; }
    return;
  }
  let top = top0;
  for (const n of nodes) { n.pos = [x + PAD, top + T]; top += T + n.size[1] + NGAP; }
}

function placeSettings(nodes, x, top, width) {
  for (const n of nodes) {
    n.size = [width, n.size[1]];
    n.pos = [x, top + T];
    top += T + n.size[1] + NGAP;
  }
  return top - NGAP;
}

// ---------------------------------------------------------------------------
// Storyboard workflow (task 180): the graph has a Writer (no Director). Columns left to right
// Settings | Writer | Artist, top flush, the image engine group below the Artist. Same group
// language as the film workflow (MINW, HEAD, PAD, role colors, everything on R). The film path
// below is untouched.
// ---------------------------------------------------------------------------

const SB_ROLE_COLORS = { settings: "#8a6d3a", writer: "#6a4a8a", artist: "#3a8a7a", engine: "#5a4a8a" };   // film workflow roles
const sbEngineOrder = new WeakMap();

// A group per role title: reuse the existing one (idempotent), otherwise create it.
function sbGroupOf(g, title, color) {
  const existing = (g._groups || []).find((x) => (x.title || "") === title);
  if (existing) { existing.color = color; return existing; }
  const GroupCls = globalThis.LiteGraph?.LGraphGroup || globalThis.LGraphGroup;
  const grp = new GroupCls(title);
  grp.color = color;
  g.add(grp);
  return grp;
}

// user 2026-11-13 ("compress the engine"): help on the LEFT, the nodes in columns by data flow (column = longest
// chain of links from an engine-internal source: loaders -> Engine In -> sampler -> decode -> Engine Out), each column
// stacked top-down. Height = max(help, tallest column). Shared by the film and the storyboard layout. Returns {w, h}.
function engineColumns(g, ms, help, ex, top, maxH = Infinity) {
  const set = new Set(ms), depth = new Map();
  const dep = (n, guard = 0) => {
    if (depth.has(n)) return depth.get(n);
    if (guard > 40) return 0;
    let d = 0;
    for (const i of n.inputs || []) {
      if (i.link == null) continue;
      const l = g.links?.[i.link] ?? g.links?.get?.(i.link);
      const o = l && g.getNodeById(l.origin_id);
      if (o && set.has(o) && o !== n) d = Math.max(d, dep(o, guard + 1) + 1);
    }
    depth.set(n, d);
    return d;
  };
  ms.forEach((n) => dep(n));
  const cols = [];
  let ordered = [...ms].sort((a, b) => a.pos[1] - b.pos[1]);
  if (Number.isFinite(maxH)) {
    // Wrapped columns change y order. Reusing that output as the next input permutes the engine.
    let order = sbEngineOrder.get(g);
    if (!order) { order = new Map(ms.map((n, i) => [n.id, i])); sbEngineOrder.set(g, order); }
    for (const n of ordered) if (!order.has(n.id)) order.set(n.id, order.size);
    ordered.sort((a, b) => order.get(a.id) - order.get(b.id));
  }
  for (const n of ordered) (cols[depth.get(n)] ||= []).push(n);
  // maxH (storyboard, task 182): a column taller than maxH wraps into several columns side by side (8 reference
  // chains would otherwise stack into a tower); the film engine keeps one column per depth (maxH = Infinity).
  const used = [];
  for (const c of cols.filter(Boolean)) {
    let cur = [], h = 0;
    for (const n of c) {
      const nh = T + n.size[1] + NGAP;
      if (cur.length && h + nh > maxH) { used.push(cur); cur = []; h = 0; }
      cur.push(n); h += nh;
    }
    if (cur.length) used.push(cur);
  }
  const helpW = help ? help.size[0] + PAD : 0;
  let cx = ex + PAD + helpW, bh = 0;
  for (const c of used) {
    let cy = top + HEAD + T;
    for (const n of c) { n.pos = [cx, cy]; cy += n.size[1] + NGAP + T; }
    bh = Math.max(bh, cy - NGAP - T - (top + HEAD));
    cx += Math.max(...c.map((n) => n.size[0])) + PAD;
  }
  if (help) help.pos = [ex + PAD, top + HEAD + T];
  return { w: Math.max(MINW, cx - ex), h: HEAD + Math.max(help ? T + help.size[1] : 0, bh) + PAD };
}

function fcStoryboardLayout(g, second = false) {
  // Same grid rules as the film workflow: every node size rounded up to R first.
  for (const n of g._nodes || []) n.size = [up(n.size[0]), up(n.size[1])];
  const cls = (n) => n?.comfyClass || n?.type;
  const byType = (t) => (g._nodes || []).filter((n) => cls(n) === t);
  const settings = [...byType("InfiniteMovieSettings"), ...byType("InfiniteMovieLLM"), ...byType("InfiniteMovieStoryPrompts")];
  const writers = byType("InfiniteMovieWriter");
  const artists = byType("InfiniteMovieArtist");
  if (!writers.length) return;
  // Engine members (task 182): every node that is not Settings/Writer/Artist and not a note - the loaders, Image Engine
  // In/Out and the model chain between them. (Following Engine In's links reached the Artist via its `engine` input
  // and missed the loaders.)
  const pack = new Set([...settings, ...writers, ...artists]);
  const engineMembers = (g._nodes || []).filter((n) => !pack.has(n) && !isNote(n));
  // Help notes "Help: N · …" (task 182, like the film workflow): on top INSIDE their group, group width minus PAD on
  // both sides, HELP_H tall; the engine help sits on the LEFT of the engine group.
  const notes = (g._nodes || []).filter((n) => isNote(n) && isHelp(n));
  const helpFor = (title) => notes.find((n) => helpFits(n, { title })) || null;
  const HELP_H = 120;
  // One group per role: help on top, nodes stacked below at their natural size (never stretched - the
  // Writer/Artist boards re-render to their exact width and would fight a stretch).
  const placeCol = (title, color, nodes, x, y) => {
    if (!nodes.length) return null;
    const grp = sbGroupOf(g, title, color), help = helpFor(title);
    const w = up(Math.max(MINW, ...nodes.map((n) => n.size[0] + 2 * PAD)));
    let ny = y + HEAD + T;
    if (help) { help.size = [w - 2 * PAD, HELP_H]; help.pos = [x + PAD, ny]; ny += HELP_H + NGAP + T; }
    let bottom;
    if (nodes === settings) bottom = placeSettings(nodes, x + PAD, ny - T, w - 2 * PAD);
    else {
      for (const n of nodes) { n.pos = [x + PAD, ny]; ny += T + n.size[1] + NGAP; }
      bottom = ny - NGAP - T;
    }
    const h = up(bottom - y + PAD);
    grp.pos = [x, y];
    grp.size = [w, h];
    grp.recomputeInsideNodes?.();
    return { grp, w, h };
  };
  const involved = [...settings, ...writers, ...artists, ...engineMembers];
  // Anchor to the EXISTING group positions, not the node positions: placeCol puts the nodes INSIDE
  // the groups offset by PAD/HEAD, so anchoring to the nodes would shift every node by (PAD, HEAD+T)
  // on each re-layout - the debounced Writer/Artist re-layouts would drift the graph away. The film
  // path anchors to its groups the same way (TOP/XR). Fall back to the node positions only when no
  // group exists yet (the very first layout of a fresh graph).
  const roleGroups = (g._groups || []).filter((gr) => /^\d · /.test(gr.title || ""));
  const X0 = roleGroups.length ? snap(Math.min(...roleGroups.map((gr) => gr.pos[0])))
    : (involved.length ? snap(Math.min(...involved.map((n) => n.pos[0]))) : 0);
  const Y0 = roleGroups.length ? snap(Math.min(...roleGroups.map((gr) => gr.pos[1])))
    : (involved.length ? snap(Math.min(...involved.map((n) => n.pos[1]))) : 0);
  // 0 · Engine(s) on TOP (identical to Infinite Movie.json), then 1 · Settings | 2 · Writer | 3 · Artist in ONE row below.
  let rowY = Y0;
  if (engineMembers.length) {
    const engineGroups = (g._groups || []).filter((gr) => !/^[123] · /.test(gr.title || "") && /engine/i.test(gr.title || ""));
    let ey = Y0;
    if (engineGroups.length > 1) {
      const assigned = new Set();
      const buckets = engineGroups.map((gr) => {
        gr.recomputeInsideNodes?.();
        const mem = (gr._nodes || []).filter((n) => !pack.has(n) && !isNote(n) && !assigned.has(n));
        for (const n of mem) assigned.add(n);
        return { grp: gr, mem };
      });
      const rest = engineMembers.filter((n) => !assigned.has(n));
      if (rest.length) buckets[0].mem.push(...rest);
      for (const { grp, mem } of buckets) {
        if (!mem.length) continue;
        const help = helpFor(grp.title || "0 · Image Engine");
        if (help) help.size = [MINW - 2 * PAD, HELP_H];
        const { w, h } = engineColumns(g, mem, help, X0, ey, 600);
        grp.pos = [X0, ey];
        grp.size = [up(w), up(h)];
        grp.recomputeInsideNodes?.();
        ey += up(h) + GAP;
      }
      rowY = ey;
    } else {
      const title = "0 · Image Engine", grp = sbGroupOf(g, title, SB_ROLE_COLORS.engine), help = helpFor(title);
      if (help) help.size = [MINW - 2 * PAD, HELP_H];
      const { w, h } = engineColumns(g, engineMembers, help, X0, ey, 600);
      grp.pos = [X0, ey];
      grp.size = [up(w), up(h)];
      grp.recomputeInsideNodes?.();
      rowY = ey + up(h) + GAP;
    }
  }
  let x = X0;
  for (const [title, color, nodes] of [
    ["1 · Settings", SB_ROLE_COLORS.settings, settings],
    ["2 · Writer", SB_ROLE_COLORS.writer, writers],
    ["3 · Artist", SB_ROLE_COLORS.artist, artists],
  ]) {
    const c = placeCol(title, color, nodes, x, rowY);
    if (c) { x += c.w + GAP; }
  }
  // Grid: every node and group position on R (sizes are already multiples of R).
  for (const n of g._nodes || []) { n.pos = [snap(n.pos[0]), snap(n.pos[1])]; n.size = [up(n.size[0]), up(n.size[1])]; }
  for (const gr of g._groups || []) { gr.pos = [snap(gr.pos[0]), snap(gr.pos[1])]; gr.size = [up(gr.size[0]), up(gr.size[1])]; }
  g.setDirtyCanvas?.(true, true);
  // Second pass: newly created nodes only get their real height after the first draw.
  if (!second) setTimeout(() => fcStoryboardLayout(g, true), 250);
}

export function fcWorkflowLayout(director, second = false) {
  const g = director?.graph || app.graph;
  if (!g) return;
  // Storyboard workflow (Writer/Artist, no Director): its own layout, the film path below is untouched.
  if ((g._nodes || []).some((n) => (n.comfyClass || n.type) === "InfiniteMovieWriter")) {
    fcStoryboardLayout(g, second);
    return;
  }
  if (!director) director = (g._nodes || []).find((n) => (n.comfyClass || n.type) === "InfiniteMovieRender");
  if (!director) return;
  // Adapt Choose to the current shot count, then measure.
  fcChooseRefreshAll();
  // user 2026-11-15 ("all my nodes, MM nodes too, on the 10 grid"): every node's size rounded up to R first
  for (const n of g._nodes || []) n.size = [up(n.size[0]), up(n.size[1])];
  const groups = g._groups || [];
  const engines = groups.filter(isEngineGroup);
  // Core nodes NEVER belong to the engine, even if they currently sit over an engine group.
  const CORE = new Set(["InfiniteMovieSettings", "InfiniteMovieLLM", "InfiniteMovieStoryPrompts", "InfiniteMovieStyle", "InfiniteMovieRender",
    "InfiniteMovieChooser", "InfiniteMovieAssemble", "InfiniteMovieFilm"]);
  const allNotes = (g._nodes || []).filter(isNote);
  const engineHelp = engines.map((e) => allNotes.find((n) => isHelp(n) && helpFits(n, e)) || null);
  const inEngine = (n) => !CORE.has(n.comfyClass) && !isNote(n)
    && engines.some((e) => inRect(n, gRect(e)));
  // Determine members BEFORE any moving (the engine lands where something else used to be).
  const engineMembers = engines.map((e) => (g._nodes || []).filter((n) => inEngine(n) && inRect(n, gRect(e))));
  // 8 Upscale (optional, B3 2026-11-04): block like the engine, members determined BEFORE moving.
  const upGrp = groups.find((x) => !isEngineGroup(x) && /upscale/i.test(x.title || ""));
  const upMembers = upGrp ? (g._nodes || []).filter((n) => !isNote(n) && !inEngine(n) && inRect(n, gRect(upGrp))) : [];
  const upHelp = upGrp ? allNotes.find((n) => isHelp(n) && helpFits(n, upGrp)) || null : null;
  const upSet = new Set(upMembers);
  // 9 Movie to GIF (optional, 2026-11-13): right of Upscale, help on top, the GIF node(s) below.
  const gifGrp = groups.find((x) => !isEngineGroup(x) && /gif/i.test(x.title || ""));
  const gifHelp = gifGrp ? allNotes.find((n) => isHelp(n) && helpFits(n, gifGrp)) || null : null;
  const gifNodes = (g._nodes || []).filter((n) => (n.comfyClass || n.type) === "InfiniteMovieGif" && !inEngine(n) && !upSet.has(n));
  const nodes = (g._nodes || []).filter((n) => !inEngine(n) && !upSet.has(n));
  const byType = (t) => nodes.filter((n) => n.comfyClass === t || n.type === t);

  const G = (re) => findGroup(groups.filter((x) => !isEngineGroup(x)), re);
  // 2026-11-13 (user: "the finished film below in our Film node, the same in 6 7 8", "6 7 8 all players square, 6 7 8
  // the same width"): Cut / Even Motion / Upscale on top, a Film node with a SQUARE player at the bottom of each group;
  // groups 6, 7, 8 share one inner width (the widest of Cut, Even Motion, the Upscale block).
  // comfyClass || type: nodes created at runtime (LiteGraph.createNode) can lack comfyClass
  const cls = (n) => n?.comfyClass || n?.type;
  const isFilm = (n) => cls(n) === "InfiniteMovieFilm";
  const upBlock = upMembers.filter((n) => !isFilm(n)), upFilms = upMembers.filter(isFilm);
  const linkAt = (id) => g.links?.[id] ?? g.links?.get?.(id);
  const filmSrc = (f) => { const i = (f.inputs || []).find((x) => x.link != null); const l = i && linkAt(i.link); return l ? g.getNodeById(l.origin_id) : null; };
  const allFilms = byType("InfiniteMovieFilm");
  const cutFilms = allFilms.filter((f) => cls(filmSrc(f)) === "InfiniteMovieChooser");
  const asmFilms = allFilms.filter((f) => !cutFilms.includes(f));
  const cutAnas = byType("InfiniteMovieAnalysis");   // Movie Analysis: under Cut's preview, same width
  const asm = byType("InfiniteMovieAssemble"), cut = byType("InfiniteMovieChooser");
  // user 2026-11-15 ("4 5 like 5, no air"): the Upscale block is one column at the player width - loaders on top
  // (left to right as they were), the upscaler below - so group 8 is as narrow as Even Motion
  if (upBlock.length > 1) {
    const ord = [...upBlock].sort((p, q) => p.pos[0] - q.pos[0] || p.pos[1] - q.pos[1]);
    const x0 = Math.min(...ord.map((n) => n.pos[0]));
    let y = Math.min(...ord.map((n) => n.pos[1]));
    for (const n of ord) {
      n.size = [Math.max(PLAYER_W, n.computeSize?.()[0] || 0), n.size[1]];
      n.pos = [x0, y];
      y += n.size[1] + NGAP + T;
    }
  }
  const blockW = upBlock.length ? Math.max(...upBlock.map((n) => n.pos[0] + n.size[0])) - Math.min(...upBlock.map((n) => n.pos[0])) : 0;
  // user 2026-11-13: "after 6 the work is done, 7 8 are extras" -> Cut (group 6) alone sets the width of 6-9;
  // a wider Upscale block only widens group 8 itself
  const inner678 = PLAYER_W;
  for (const a of asm) a.size = [inner678, csH(a)];
  // players: width first (user 2026-11-15: "width!"), the height follows from the film's format (im_viewer filmAspect)
  for (const f of [...cutFilms, ...asmFilms, ...upFilms, ...cutAnas]) {
    if (f.properties) { delete f.properties.im_fit_h; delete f.properties.im_sq; }
    f.size = [inner678, f.size[1]];
  }
  // the analysis box = the preview's video box (same height, same format)
  if (cutFilms.length) for (const a of cutAnas) { a.properties ||= {}; a.properties.im_sq = filmSquare(cutFilms[0], 0); a.properties.im_ar = filmAspect(cutFilms[0]); }
  for (const f of [...cutFilms, ...asmFilms, ...upFilms, ...cutAnas]) f.size = [inner678, csH(f)];
  // ONE row, order = numbers 2…7
  // 2026-11-11 (213: the split Story Mode node): help note "Story Mode …" sits right under the Story Prompts node (not with the README)
  const storyHelp = byType("InfiniteMovieStoryPrompts").length ? allNotes.filter((n) => /story mode/i.test(n.title || "")) : [];
  const SET = 0, DIR = 1, CUT = 2;   // row indices
  const row = [
    // 124c: the storyboard lives in the Director - prompt writing settings (Style, Story Mode) join Settings
    [G(/settings/i), [...byType("InfiniteMovieSettings"), ...byType("InfiniteMovieLLM"), ...byType("InfiniteMovieStoryPrompts"), ...byType("InfiniteMovieStyle"), ...storyHelp]],
    [G(/director/i), [director]],
    // user 2026-11-13 ("widen 6, double it - the bottom edge of the 4 images is the bottom edge"): Cut and its preview
    // side by side, so group 6 is no taller than the image column
    [G(/cut|choose/i), [...cut, ...cutFilms], true],
    [G(/even motion|assemble/i), [...asm, ...asmFilms], false],
  ];
  const used = new Set([...engineHelp, upHelp, gifHelp, ...storyHelp].filter(Boolean));
  const rowHelp = row.map(([grp]) => {
    const h = grp && allNotes.find((n) => isHelp(n) && !used.has(n) && helpFits(n, grp));
    if (h) used.add(h);
    return h || null;
  });
  // README + all notes without their own group: no group (user 2026-11-13), one under another on the left.
  // An old README group is removed.
  const oldReadme = G(/readme/i);
  if (oldReadme) g.remove(oldReadme);
  const restNotes = allNotes.filter((n) => !used.has(n))
    .sort((a, b) => (/readme/i.test(b.title || "") ? 1 : 0) - (/readme/i.test(a.title || "") ? 1 : 0));

  // Anchor: x = README note (otherwise the settings/first group of the row), y = top edge of the engine (very top)
  const firstGrp = row.find(([grp]) => grp)?.[0];
  const XR = snap(restNotes.length ? restNotes[0].pos[0] : firstGrp ? firstGrp.pos[0] : director.pos[0] - PAD);
  const TOP = snap(engines.length ? Math.min(...engines.map((e) => e.pos[1])) : (firstGrp ? firstGrp.pos[1] : director.pos[1] - T - HEAD));
  for (const n of restNotes) n.size = [up(n.size[0]), up(n.size[1])];
  const rw = restNotes.length ? Math.max(...restNotes.map((n) => n.size[0])) : 0;
  const X0 = restNotes.length ? XR + rw + GAP : XR;

  // 1 Engine at the very top: groups side by side, help centered on top, content as a block below
  let Y = TOP;
  if (engines.length) {
    let ex = X0, HE = 0;
    // user 2026-11-13 ("compress the engine"): help on the LEFT, the nodes in columns by data flow (column = longest
    // chain of links from an engine-internal source: loaders -> Engine In -> sampler -> decode -> Engine Out), each
    // column stacked top-down. Height = max(help, tallest column) instead of help + hand-made block.
    engines.forEach((e, k) => {
      const { w, h } = engineColumns(g, engineMembers[k], engineHelp[k], ex, TOP);
      e.pos = [ex, TOP]; e.size = [w, h];
      ex += w + GAP; HE = Math.max(HE, h);
    });
    Y = TOP + HE + GAP;
  }

  // 2…7 ONE row, same height, help centered on top each. Images: one row per image (chain side by side).
  // 2026-11-11 (user: "help notes on top all the same height, same margin"): one height for all help notes of the
  // row (2…8) = the tallest; width = group width minus PAD on both sides (set after the widths are known).
  const rowHelps = [...rowHelp, upHelp].filter(Boolean);
  const HH = rowHelps.length ? Math.max(...rowHelps.map((h) => h.size[1])) : 0;
  // the help never makes a group wider: the nodes set the width, the help is stretched to it afterwards
  for (const h of rowHelps) h.size = [MINW - 2 * PAD, HH];
  // Cut's column: the Movie Analysis on top, the preview below, both full width in the film's format
  const oneCol = cut.length && cutFilms.length === 1;
  const sizes = row.map(([, ns, side], k) => colSize(ns, side, rowHelp[k]));
  // user 2026-11-13 ("groups modular, 2 or 3 widths, no more"): one module width U = a Cut column (Cut node + margins)
  // or the storyboard, whichever is wider. Settings and Director are U wide, Cut (Cut + preview side by side) 2U + GAP.
  // user 2026-11-15 ("1 2 3 as wide as 3, spread better"): Settings, Director and Cut share one width = the widest
  // of them; Cut keeps its node on the left and its preview column on the right edge.
  // natural widths, not the last layout's (the nodes were stretched to U before - that would only ever grow)
  // Keep each group at its own tight natural width (Settings stays compact, Director/Cut keep their board width).
  const natW = (k) => Math.max(MINW, ...row[k][1].filter((n) => !isHelp(n)).map((n) =>
    (n === director && n._imsb?.size?.w) || n.computeSize?.()[0] || n.size[0]).map((w) => w + 2 * PAD));
  sizes[SET][0] = up(natW(SET));
  sizes[DIR][0] = up(natW(DIR));
  for (const n of row[DIR][1]) if (!isHelp(n)) n.size = [sizes[DIR][0] - 2 * PAD, n.size[1]];
  if (row[CUT][0]) sizes[CUT][0] = up(Math.max(MINW, sizes[CUT][0]));
  row.forEach((_, k) => { const h = rowHelp[k]; if (h) h.size = [sizes[k][0] - 2 * PAD, HH]; });
  let x = X0;
  row.forEach(([grp, ns, side], k) => {
    if (!ns.length && !grp) return;
    if (k === SET && ns.length) {
      const help = rowHelp[k];
      if (help) help.pos = [x + PAD, Y + HEAD + T];
      const bottom = placeSettings(ns, x + PAD, Y + HEAD + helpH(help), sizes[k][0] - 2 * PAD);
      sizes[k][1] = bottom - Y + PAD;
    } else placeCol(ns, side, rowHelp[k], x, Y, sizes[k][0]);
    if (grp) grp.pos = [x, Y];
    x += sizes[k][0] + GAP;
  });

  // user 2026-11-13 ("Director and Cut as tall as the layout allows, content as big as possible"): first both at
  // their natural height (so they never make the row taller), they grow to the group bottom after H123 is known.
  for (const n of [director, ...cut]) {
    n.properties ||= {};
    delete n.properties.imv_h;
    n.size = [n.size[0], csH(n)];
  }
  // Cut: top flush with the Director, its flexible head (im_twin) puts row i at prompt box i
  for (const c of cut) c.pos = [c.pos[0], director.pos[1]];
  // Cut: the preview sits at the right edge of the double-width group
  if (row[CUT][0]) for (const f of cutFilms) f.pos = [row[CUT][0].pos[0] + sizes[CUT][0] - PAD - f.size[0], f.pos[1]];
  // A single Film player beside Cut: the analysis top flush with Director and Cut, the preview below it - or lower,
  // level with the players of the groups behind (user 2026-11-15: "video preview same y, same size")
  const placeCutCol = (bottom = null) => {
    if (!oneCol) return;
    const f = cutFilms[0], a = cutAnas[0], top = a ? director.pos[1] + a.size[1] + NGAP + T : director.pos[1];
    f.pos = [f.pos[0], Math.max(top, bottom != null ? bottom - f.size[1] : top)];
    if (a) a.pos = [f.pos[0], f.pos[1] - T - NGAP - a.size[1]];   // user 2026-11-15: the analysis right above the preview
  };
  placeCutCol();
  // Group height from the real content: groups 1-3 keep the full row height, groups 4-6 share one lower height
  // (the smallest that fits all three).
  const bottom123 = Math.max(...row.slice(0, 3).flatMap(([, ns]) => ns.map((n) => n.pos[1] + n.size[1])),
    ...cutAnas.map((n) => n.pos[1] + n.size[1]));
  // Upscale content (block + Film players below) counts for the 4-6 height, not the 1-3 height
  const needUp = () => {
    if (!upGrp || !upMembers.length) return 0;
    const ms = upBlock.length ? upBlock : upMembers;
    const blockH = Math.max(...ms.map((n) => n.pos[1] + n.size[1])) - Math.min(...ms.map((n) => n.pos[1] - T));
    return HEAD + helpH(upHelp) + blockH + (upBlock.length ? upFilms.reduce((s, f) => s + NGAP + T + f.size[1], 0) : 0) + PAD;
  };
  let upNeed = needUp();
  // GIF: width = 6/7/8 (square preview), its full height counts for the 4-6 height
  let gifNeed = 0;
  if (gifGrp && gifNodes.length) {
    for (const n of gifNodes) { n.size = [inner678, n.size[1]]; n.size = [inner678, csH(n)]; }
    gifNeed = HEAD + helpH(gifHelp) + gifNodes.reduce((s, n) => s + T + n.size[1] + NGAP, 0) + PAD;
  }
  // Tight per-group height (no empty vertical space in Settings, Even Motion, Upscale, or GIF).
  const H456 = up(Math.max(sizes[3][1], upNeed, gifNeed));
  placeCutCol();
  const H123 = up(Math.max(sizes[DIR][1], sizes[CUT][1], bottom123 - Y + PAD));
  const cutBottom = row[CUT][0]
    ? Math.max(...row[CUT][1].map((n) => n.pos[1] + n.size[1]), ...cutAnas.map((n) => n.pos[1] + n.size[1]), Y + HEAD + PAD) - Y + PAD
    : sizes[CUT][1];
  row.forEach(([grp], k) => {
    if (!grp) return;
    const h = k === SET ? sizes[SET][1] : (k === DIR ? H123 : (k === CUT ? cutBottom : sizes[k][1]));
    grp.size = [sizes[k][0], up(h)];
  });
  // Film player(s) of 6 and 7 sit at the bottom edge of their group
  for (const [fs, hh] of [[cutFilms.length === 1 && cut.length ? [] : cutFilms, cutBottom], [asmFilms, sizes[3][1]]]) { let b = Y + hh - PAD; for (const f of [...fs].reverse()) { f.pos = [f.pos[0], b - f.size[1]]; b -= T + f.size[1] + NGAP; } }
  // user 2026-11-13 ("never collapse the graph, always open"): Even Motion reaches down to its Film player, so its
  // analysis graph (image preview below the widgets) always has room inside group 7 - also before the first run
  for (const a of asm) {
    a.size = [a.size[0], csH(a)];   // the graph in its own format at full width (im_viewer imvArea), no stretching
  }
  // 8 Upscale right of 7, content as a block, help centered on top, same height as the row
  if (upGrp && upMembers.length) {
    // block = loaders + upscaler as they are arranged; the Film player(s) below it (same width as group 7)
    const ms = upBlock.length ? upBlock : upMembers;
    const minX = Math.min(...ms.map((n) => n.pos[0])), minY = Math.min(...ms.map((n) => n.pos[1] - T));
    const maxY = Math.max(...ms.map((n) => n.pos[1] + n.size[1]));
    const w = Math.max(MINW, inner678 + 2 * PAD, blockW + 2 * PAD);
    if (upHelp) upHelp.size = [w - 2 * PAD, HH];
    if (upHelp) upHelp.pos = [x + (w - upHelp.size[0]) / 2, Y + HEAD + T];
    const dx = x + PAD - minX, dy = Y + HEAD + helpH(upHelp) - minY;
    for (const n of ms) n.pos = [n.pos[0] + dx, n.pos[1] + dy];
    // Film player(s) at the bottom edge of Upscale
    let b = Y + up(upNeed) - PAD;
    for (const f of upBlock.length ? [...upFilms].reverse() : []) { f.pos = [x + PAD, b - f.size[1]]; b -= T + f.size[1] + NGAP; }
    upGrp.pos = [x, Y];
    upGrp.size = [w, up(upNeed)];
  }
  // 9 Movie to GIF right of 8 (or of 7 without Upscale): help on top, GIF node(s) one under another, row height
  if (gifGrp && gifNodes.length) {
    const gx = upGrp && upMembers.length ? upGrp.pos[0] + upGrp.size[0] + GAP : x;
    // user 2026-11-13: "4 equal squares, 3x video, 1x image preview" -> same width as 6/7/8, the GIF node (square
    // preview at its bottom) sits at the bottom edge of the group, level with the Film players
    const w = Math.max(MINW, inner678 + 2 * PAD);
    if (gifHelp) { gifHelp.size = [w - 2 * PAD, HH]; gifHelp.pos = [gx + PAD, Y + HEAD + T]; }
    // user 2026-11-13 ("make the gif node big"): settings start under the help, the (last) GIF node is stretched to the
    // bottom edge - its preview sits at the bottom of the node, level with the Film players
    let gy = Y + HEAD + helpH(gifHelp) + T;
    gifNodes.forEach((n) => {
      n.size = [inner678, csH(n)];
      n.pos = [gx + PAD, gy]; gy += n.size[1] + NGAP + T;
    });
    gifGrp.pos = [gx, Y];
    gifGrp.size = [w, up(gifNeed)];
  }

  // README at the front without a group: title bar level with the group tops, the last note reaches the group bottom
  // (the front groups 1-3 are the taller H123)
  let ry = Y + T;
  restNotes.forEach((n, k) => {
    const h = k === restNotes.length - 1 ? Math.max(100, Y + H123 - ry) : n.size[1];
    n.pos = [XR, ry]; n.size = [rw, h];
    ry += h + NGAP + T;
  });

  // grid: every node and group position on R (sizes are already multiples of R)
  for (const n of g._nodes || []) { n.pos = [snap(n.pos[0]), snap(n.pos[1])]; n.size = [up(n.size[0]), up(n.size[1])]; }
  for (const gr of groups) { gr.pos = [snap(gr.pos[0]), snap(gr.pos[1])]; gr.size = [up(gr.size[0]), up(gr.size[1])]; }
  g.setDirtyCanvas?.(true, true);
  // Second pass: newly created nodes only get their real height after the
  // first draw - without re-measuring they overlap.
  if (!second) setTimeout(() => fcWorkflowLayout(director, true), 250);
}

// Debounced re-layout (task 196): the Writer/Artist boards call this when their node size
// actually changes. One pending call at a time; fcWorkflowLayout routes by graph content,
// so the film path below stays untouched.
let _layoutTimer = null;
export function fcScheduleLayout() {
  if (_layoutTimer) clearTimeout(_layoutTimer);
  _layoutTimer = setTimeout(() => { _layoutTimer = null; fcWorkflowLayout(); }, 300);
}

// Test hook (tools/sb_layout_test.py): the storyboard workflow has no AUTO LAYOUT button
// (that one lives on the Director, which the storyboard workflow does not have).
window.__imAutoLayout = fcWorkflowLayout;
window.__imScheduleLayout = fcScheduleLayout;

