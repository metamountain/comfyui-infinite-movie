// Storyboard (Writer/Artist) geometry = the binding layout grid (docs/ui-raster.md, user 2026-11-20):
// one module 180x180, gap 20, margin 20, toolbar 40, header 20. Every cell is one module; rows are
// ALWAYS 180 high (never content-sized). Node width = 20 + columns*200.
import { boardGeometry } from "../im_storyboard_model.js";
import { boardFormat } from "../im_storyboard_io.js";
import { settingsNodeOf, getLink } from "../im_common.js";
import { MODULE, GAP, MARGIN, PAD, BAR, TOOLBAR, BAND, ROW_TOP } from "../im_ui_grid.js";
// The Writer/Artist layout constants live in im_ui_grid.js (the single source). These names are kept
// for the existing call sites; they carry no numbers of their own.
export const SB_GAP = GAP, SB_MARGIN = MARGIN, SB_CELL_W = MODULE, SB_CELL_H = MODULE, SB_PROMPT_W = MODULE, SB_DRAFT_W = MODULE, SB_TOOLBAR_H = TOOLBAR, SB_HDR_H = BAR;
export { PAD, BAND, ROW_TOP };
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
export const up10 = (v) => Math.ceil(v / 10) * 10;
export const up20 = (v) => Math.ceil(v / 20) * 20; // the layout's R=20 snap: sizes on this grid are layout no-ops
export const up100 = (v) => Math.ceil(v / 100) * 100;

// Fixed grid (docs/ui-raster.md): the node size is a pure function of the layout (the DOM widget's
// last_y) and the fixed content height (st.size.domH, computed in the render functions from the
// constants + row/asset counts). No DOM measurement and no peer sync - the Writer and Artist share
// the same toolbar + header offset, so their scene rows are level by construction (rule 5), and the
// size is stable (no feedback loop, RAG: 610<->620 oscillation).
export function sbSize(node, width) {
  const state = node._imw || node._ima;
  state.width = up20(width);
  const ownLy = node?.widgets?.find((w) => w.name === "im_writer" || w.name === "im_artist")?.last_y || 0;
  const w = state.width || node.size[0];
  // +90 = the node's bottom chrome (the DOM-widget host starts ~22px below last_y in the current
  // frontend and ends ~68px above the node bottom, so the node must be last_y + domH + 90 for the
  // host to reach domH; measured 2026-11-21 on the Vite frontend, Writer and Artist both sum to 90).
  const h = up10(ownLy + (state.size?.domH || 0) + 90);
  const changed = node.size[0] !== w || node.size[1] !== h;
  if (changed) node.setSize([w, h]);
  return changed;
}
