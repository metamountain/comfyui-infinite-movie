// Storyboard (Writer/Artist) geometry = the Director/Cut height system (user 2026-11-16).
import { boardGeometry } from "./im_storyboard_model.js";
import { boardFormat } from "./im_storyboard_io.js";
import { settingsNodeOf, getLink } from "./im_common.js";
export const SB_GAP = 10, SB_MARGIN = 10, SB_PROMPT_W = 250, SB_DRAFT_W = 200, SB_TOOLBAR_H = 66;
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
