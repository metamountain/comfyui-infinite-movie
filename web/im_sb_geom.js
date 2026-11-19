// Storyboard (Writer/Artist) geometry = the Director/Cut height system (user 2026-11-16).
import { boardGeometry } from "./im_storyboard_model.js";
import { boardFormat } from "./im_storyboard_io.js";
import { settingsNodeOf, getLink } from "./im_common.js";
export const SB_GAP = 10, SB_MARGIN = 10, SB_CELL_W = 200, SB_CELL_H = 150, SB_PROMPT_W = 200, SB_DRAFT_W = 200, SB_TOOLBAR_H = 44, SB_HDR_H = 22;
// The node whose Settings decide the format: own settings input, else the Writer behind `sync` (Artist).
export function sbFormatNode(node) {
  if (settingsNodeOf(node)) return node;
  const inp = node?.inputs?.find((i) => i.name === "sync");
  const src = inp?.link != null ? node.graph?.getNodeById(getLink(node.graph, inp.link)?.origin_id) : null;
  return src || node;
}
export function sbGeom(node) {
  const fmt = boardFormat(sbFormatNode(node), null) || { w: 4, h: 5 };
  const { iw, ih, row } = boardGeometry(fmt, [], false);
  return { fmt, iw, ih, row };
}
export const sbSig = (node) => { const g = sbGeom(node); return `${g.fmt.w}x${g.fmt.h}`; };
export const up10 = (v) => Math.ceil(v / 20) * 20;
export const up100 = (v) => Math.ceil(v / 100) * 100;

// Measure each board against its own DOM minimum; synchronized node sizes are outputs only.
export function sbSize(node, width) {
  const state = node._imw || node._ima;
  const ownLy = node?.widgets?.find((w) => w.name === "im_writer" || w.name === "im_artist")?.last_y || 0;
  state.naturalHeight = up10(Math.max(node.computeSize()[1], ownLy + state.size.domH + 30));
  state.width = width;
  const source = (n) => {
    const input = n.inputs?.find(i => i.name === "sync" && i.link != null)
      || n.inputs?.find(i => i.name === "plan" && i.link != null);
    return input ? n.graph?.getNodeById(getLink(n.graph, input.link)?.origin_id) : null;
  };
  const writer = node._imw ? node : source(node);
  const peers = [writer, ...(node.graph?._nodes || []).filter(n => n._ima && source(n) === writer)]
    .filter(n => n && (n._imw || n._ima)?.naturalHeight);
  if (!peers.includes(node)) peers.push(node);
  const height = up10(Math.max(...peers.map(n => (n._imw || n._ima).naturalHeight)));
  // Sync per-scene row heights across Writer and Artist so Scene 1..4 sit on the exact same horizontal line.
  const rawRows = peers.map(n => (n._imw || n._ima)?.size?.ownRowHs || (n._imw || n._ima)?.size?.rowHs || []);
  const maxScenes = Math.max(0, ...rawRows.map(r => r.length));
  const sharedRowHs = Array.from({ length: maxScenes }, () => SB_CELL_H);
  for (const peer of peers) {
    const st = peer._imw || peer._ima;
    if (st?.size && sharedRowHs.length && st.size.rowHs?.some((h, i) => h !== sharedRowHs[i])) {
      st.size.sharedRowHs = sharedRowHs;
      if (!st._syncingRows) {
        st._syncingRows = true;
        try {
          if (peer._imwRender) peer._imwRender();
          if (peer._imaRender) peer._imaRender();
        } finally {
          st._syncingRows = false;
        }
      }
    }
  }
  // Compensate for different socket/widget/header offsets above .imsb-bd (e.g. Writer's STORY + Prompt Instructions
  // above the scene board vs Artist's image_variants + 4 inputs) so Scene #1..#N sit on the exact same line.
  const peersOf = (n) => {
    const w = n._imw ? n : source(n);
    const list = [w, ...(n.graph?._nodes || []).filter(p => p._ima && source(p) === w)]
      .filter(p => p && (p._imw || p._ima)?.naturalHeight);
    if (!list.includes(n)) list.push(n);
    return list;
  };
  const slotCount = (n) => Math.max(n?.inputs?.length || 0, n?.outputs?.length || 0);
  const domTop = (n) => {
    const ly = n?.widgets?.find((w) => w.name === "im_writer" || w.name === "im_artist")?.last_y;
    const base = typeof ly === "number" && ly > 0 ? ly : slotCount(n) * 20;
    const st = n?._imw || n?._ima;
    const curPad = parseFloat(st?.board?.style?.marginTop || "0") || 0;
    const boardOff = st?.board ? Math.max(0, st.board.offsetTop - curPad) : 0;
    return base + boardOff;
  };
  const syncDomPadding = (list) => {
    const maxDomTop = Math.max(0, ...list.map(domTop));
    let padChanged = false;
    for (const peer of list) {
      const st = peer._imw || peer._ima;
      const pad = maxDomTop > 0 ? Math.max(0, Math.round(maxDomTop - domTop(peer))) : 0;
      if (st?.root?.style?.paddingTop) st.root.style.paddingTop = "0px";
      if (st?.board && st.board.style.marginTop !== `${pad}px`) {
        st.board.style.marginTop = `${pad}px`;
      }
      if (st._sbPad !== pad) padChanged = true;
      st._sbPad = pad;
      peer._sbLastDomTop = domTop(peer);
    }
    if (padChanged) {
      const fh = up10(Math.max(...list.map(p => {
        const st = p._imw || p._ima;
        const ly = p?.widgets?.find((w) => w.name === "im_writer" || w.name === "im_artist")?.last_y || 0;
        if (st?.size?.domH) st.naturalHeight = up10(Math.max(p.computeSize()[1], ly + st.size.domH + 30));
        return (st?.naturalHeight || 0) + (st?._sbPad || 0);
      })));
      let resized = false;
      for (const peer of list) {
        const st = peer._imw || peer._ima, w = st.width || peer.size[0];
        if (peer.size[0] !== w || peer.size[1] !== fh) { peer.setSize([w, fh]); resized = true; }
      }
      if (resized) globalThis.window?.__imScheduleLayout?.();
    }
  };
  syncDomPadding(peers);
  const fullHeight = up10(Math.max(height, ...peers.map(p => {
    const st = p._imw || p._ima;
    return (st?.naturalHeight || 0) + (st?._sbPad || 0);
  })));
  for (const peer of peers) {
    if (!peer._sbDomHooked) {
      peer._sbDomHooked = true;
      const prevDraw = peer.onDrawForeground;
      peer.onDrawForeground = function () {
        if (prevDraw) prevDraw.apply(this, arguments);
        if (domTop(this) !== this._sbLastDomTop) syncDomPadding(peersOf(this));
      };
    }
  }
  let changed = false;
  for (const peer of peers) {
    const st = peer._imw || peer._ima, w = st.width || peer.size[0];
    changed ||= peer.size[0] !== w || peer.size[1] !== fullHeight;
    peer.setSize([w, fullHeight]);
  }
  return changed;
}
