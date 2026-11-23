// Binding layout grid for the Writer and the Artist (docs/214b-auftrag-ui-raster.md, docs/ui-raster.md):
// ONE module 180x180, gap 20, margin 20, module padding 10 (inner 160x160). Node width = 20 + columns*200.
// Vertical positions inside the DOM widget (el-relative, the SAME in Writer and Artist):
//   toolbar top 20 h 40 (buttons 20 high) | top band top 80 h 580 | column header bar top 680 h 20 |
//   scene row k top 720 + k*200 h 180 | DOM widget height 720 + n*200.
// This file is the ONLY place that holds the Writer/Artist layout: every size, padding, font and color.
// The other files keep their behavior and call injectGridCss(); they no longer carry layout CSS.
//
// The %10 rule (docs/ui-raster.md): every element's left/top/width/height is divisible by 10. A 1px border
// plus 10px padding would put a container's children at box+11, so containers WITH element children draw
// their 1px line with `outline` (layout-neutral, the same 1px line); leaf elements (buttons, inputs,
// selects, textareas) keep a `border` (their own rect stays on the grid). Content-sized elements get a
// fixed %10 width + overflow hidden - the grid never grows with the content.
export const MODULE = 180, GAP = 20, MARGIN = 20, PAD = 10, BAR = 20, TOOLBAR = 40, BAND = 580, ROW_TOP = 720;

// Writer and Artist sit side by side at the same node top; their scene rows must line up although the
// nodes have different slots/widgets above the board (Writer: DOM widget at y 46, Artist: y 90).
// Every board therefore starts at the SAME node-relative y: the root is moved down by BOARD_Y - widget.y
// (position:relative top) and the requested height grows by the same amount. Pure function of the
// widget's y (fixed by the node's slots), so no jumps.
export const BOARD_Y = 100;
export function boardPad(root, dw) {
  const y = Number(dw?.y);
  const pad = Number.isFinite(y) ? Math.max(0, BOARD_Y - y) : 0;
  const top = `${pad}px`, h = `calc(100% - ${pad}px)`;   // the host is pad taller; the root keeps domH
  if (root.style.top !== top) { root.style.top = top; root.style.height = h; }
  return pad;
}
// Writer-only extra (not in the grid table): the optional LLM-rules panel below the scene rows.
export const INSTRUCTIONS_H = 160;

// The Writer/Artist DOM-widget root (class "imsb imsb-zero imw-root" / "imsb imsb-zero ima-root"): the
// frontend insets the fixed host 10 px per side, so the content is 10 px from el's edge = 20 px from the
// node edge (the binding margin). The blocks are positioned absolutely inside el; el keeps no padding so a
// block's top/left is el-relative.
const CSS = `
.imsb.imsb-zero { position:relative; box-sizing:border-box; padding:0; margin:0; font:13px/20px system-ui,sans-serif; color:var(--input-text); }
.imsb.imsb-zero * { box-sizing:border-box; }
.imsb.imsb-zero .imsb-bd { position:absolute; left:0; top:0; right:0; bottom:0; }

/* ============ WRITER TOOLBAR: top 20, height 40, row 1 = buttons (20 high), row 2 = progress bar ============
   Button width = label + 20, rounded up to 10 (the padding is 5px/side + 1px border, so the label never clips). */
.imw-root .imsb-tb { position:absolute; left:${PAD}px; right:${PAD}px; top:20px; margin:0;
  display:grid; grid-template-columns:170px 110px 80px 80px 80px; grid-template-rows:${BAR}px ${BAR}px;
  column-gap:10px; row-gap:0; justify-content:center; }
.imw-root .imsb-tb button { height:${BAR}px; border:1px solid var(--border-color); background:var(--comfy-input-bg);
  color:var(--input-text); cursor:pointer; font:600 12px/${BAR}px system-ui; padding:0 5px; border-radius:0;
  overflow:hidden; white-space:nowrap; }
.imw-root .imsb-tb button:hover:not(:disabled) { border-color:var(--input-text); }
.imw-root .imsb-tb button:disabled { opacity:.38; cursor:default; }
.imw-root .imw-btn-primary { border-color:var(--input-text); color:var(--input-text); font-weight:700; }
.imw-root .imw-btn-primary:hover:not(:disabled) { background:var(--comfy-menu-bg); border-color:var(--input-text); }
.imw-root .imsb-cnt { grid-column:1; grid-row:1; display:flex; align-items:center; gap:10px; height:${BAR}px;
  padding:0; border:0; outline:1px solid var(--border-color); background:var(--comfy-input-bg); border-radius:0; cursor:default; }
.imw-root .imsb-cnt span { width:60px; flex:none; font:600 12px/${BAR}px system-ui; color:var(--input-text); }
.imw-root .imsb-cnt b { width:${BAR}px; flex:none; padding:0; text-align:center; cursor:pointer; font:700 12px/${BAR}px system-ui; color:var(--input-text); }
.imw-root .imsb-cnt input { width:40px; flex:none; height:${BAR}px; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; font:600 12px/${BAR}px system-ui; padding:0; }
.imw-root .imw-b-write { grid-column:2; grid-row:1; }
.imw-root .imw-b-img { grid-column:3; grid-row:1; }
.imw-root .imw-b-dir { grid-column:4; grid-row:1; }
.imw-root .imw-b-layout { grid-column:5; grid-row:1; }
/* progress bar: toolbar row 2, full width, ALWAYS visible (idle = the text "idle") -
   overrides the Director's PP_CSS (22px/3px/#202020/hidden) */
.imw-root .imsb-pp { position:absolute; top:${BAR}px; left:0; right:0; height:${BAR}px; box-sizing:border-box;
  display:flex; align-items:center; gap:10px; padding:0 10px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; visibility:visible; }
.imw-root .imsb-pp span { flex:1; min-width:0; font:12px/${BAR}px system-ui; color:var(--descrip-text);
  padding:0; background:transparent; border-radius:0;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.imw-root .imsb-pp button { width:50px; flex:none; height:${BAR}px; border:1px solid var(--border-color);
  background:var(--comfy-input-bg); color:var(--input-text); cursor:pointer; font:600 12px/${BAR}px system-ui;
  padding:0 5px; border-radius:0; }
/* progress fill (docs/215e): absolute, width set inline (pct), behind the text (z-index 0) */
.imw-root .imsb-pp .imsb-ppf { position:absolute; left:0; top:0; bottom:0; background:var(--p-primary-color, var(--border-color));
  z-index:0; pointer-events:none; }
.imw-root .imsb-pp > span, .imw-root .imsb-pp > button { position:relative; z-index:1; }

/* ============ WRITER TOP BAND: top 80, height 580, width 580 (3 modules) ============
   Raw story box top 80 height 180 (text 100); Refined story box top 280 height 380 (text 300).
   Inside each box (padding 10): title bar 20, gap 10, text, gap 10, button bar 20. */
.imw-root .imb-panel { position:absolute; left:${PAD}px; top:80px; width:${BAND}px; height:${BAND}px; margin:0;
  display:flex; flex-direction:column; overflow:hidden; }
.imw-root .imb-panel > div { display:flex; flex-direction:column; gap:${GAP}px; }
.imw-root .imb-box { width:100%; height:${MODULE}px; min-height:${MODULE}px; max-height:${MODULE}px; padding:${PAD}px;
  background:var(--comfy-menu-bg); outline:1px solid var(--border-color); border-radius:0;
  display:flex; flex-direction:column; gap:10px; overflow:hidden; }
.imw-root .imb-box-tall { height:${MODULE * 2 + GAP}px; min-height:${MODULE * 2 + GAP}px; max-height:${MODULE * 2 + GAP}px; }
.imw-root .imb-head { display:flex; align-items:center; gap:10px; height:${BAR}px; flex:none; }
.imw-root .imb-title { width:160px; font:700 12px/${BAR}px system-ui; color:var(--input-text); letter-spacing:.02em;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.imw-root .imb-sub { width:260px; margin-left:auto; color:var(--descrip-text); font:12px/${BAR}px system-ui;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.imw-root .imb-premise-row { display:flex; flex:1; min-height:0; gap:10px; align-items:stretch; margin:0; }
.imw-root .imb-premise { flex:1; min-height:0; width:100%; height:100%; margin:0; resize:none; overflow:auto;
  background:var(--comfy-input-bg); color:var(--input-text); border:1px solid var(--border-color);
  border-radius:0; padding:${PAD}px; font:13px/${BAR}px system-ui; }
.imw-root .imb-actions { display:flex; flex:none; height:${BAR}px; align-items:center; justify-content:flex-end; gap:10px; margin:0; }
.imw-root .imb-actions button { width:110px; height:${BAR}px; border:1px solid var(--border-color); background:var(--comfy-input-bg);
  color:var(--input-text); cursor:pointer; font:600 12px/${BAR}px system-ui; border-radius:0; padding:0 5px; }
.imw-root .imb-actions button:hover:not(:disabled) { border-color:var(--input-text); }
.imw-root .imb-actions button:disabled { opacity:.38; cursor:default; }
.imw-root .imb-btn-primary { border-color:var(--input-text); color:var(--input-text); font-weight:700; }
.imw-root .imb-btn-primary:hover:not(:disabled) { background:var(--comfy-menu-bg); border-color:var(--input-text); }
.imw-root .imb-style-lbl { width:40px; flex:none; font:600 12px/${BAR}px system-ui; color:var(--descrip-text); }
.imw-root .imb-style-in { flex:1; min-width:0; height:${BAR}px; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; padding:0 10px; font:13px/${BAR}px system-ui; }

/* ============ COLUMN HEADER BAR: top 680, height 20, the full content width ============ */
.imw-root .imw-hdr { position:absolute; top:680px; left:${PAD}px; width:${BAND}px; height:${BAR}px; margin:0;
  display:flex; align-items:center; font:700 12px/${BAR}px system-ui; color:var(--descrip-text);
  text-transform:uppercase; letter-spacing:.05em; }
.imw-root .imw-hdr > div { position:absolute; top:0; height:${BAR}px; line-height:${BAR}px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; padding:0 10px; }

/* ============ WRITER SCENE CELLS: one module each (180x180, padding 10) ============ */
.imw-root .imw-sc { position:absolute; width:${MODULE}px; height:${MODULE}px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; display:flex; flex-direction:column;
  padding:${PAD}px; gap:10px; overflow:hidden; }
.imw-root .imw-sc .hd { height:${BAR}px; flex:none; display:flex; align-items:center; gap:10px;
  font:700 12px/${BAR}px system-ui; color:var(--descrip-text); }
.imw-root .imw-sc .hd > span:first-child { width:${BAR}px; text-align:center; }
.imw-root .imw-sc select { width:100px; height:${BAR}px; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; font:12px/${BAR}px system-ui; padding:0 10px; }
.imw-root .imw-sc .ct { margin-left:auto; width:${BAR}px; text-align:center; cursor:pointer; }
.imw-root .imw-sc .beat { flex:1; min-height:0; overflow:auto; font:13px/${BAR}px system-ui; color:var(--descrip-text);
  white-space:pre-wrap; word-break:break-word; }
/* variant box (image prompt / Director action): one module, head row (number, stale, lock, regenerate) + text */
.imw-root .imw-v { position:absolute; width:${MODULE}px; height:${MODULE}px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; display:flex; flex-direction:column;
  cursor:pointer; overflow:hidden; }
.imw-root .imw-v.sel { outline-color:var(--input-text); }
.imw-root .imw-v.lk { background:var(--comfy-input-bg); }
.imw-root .imw-v.lk .tx { color:var(--descrip-text); }
.imw-root .imw-v .hd { height:${BAR}px; flex:none; display:flex; align-items:center; gap:10px;
  font:700 12px/${BAR}px system-ui; color:var(--descrip-text); padding:0 ${PAD}px; }
.imw-root .imw-v .hd > span:first-child { width:${BAR}px; text-align:center; }
.imw-root .imw-v .st { width:40px; text-align:center; font:700 12px/${BAR}px system-ui; color:var(--input-text);
  background:var(--comfy-input-bg); border-radius:0; }
.imw-root .imw-v .lk { margin-left:auto; width:${BAR}px; text-align:center; font:12px/${BAR}px system-ui; }
.imw-root .imw-v .rg { width:${BAR}px; text-align:center; font:12px/${BAR}px system-ui; }
.imw-root .imw-v .tx { flex:1; min-height:0; overflow:auto; font:13px/${BAR}px system-ui; color:var(--input-text);
  padding:${PAD}px; white-space:pre-wrap; word-break:break-word; outline:none; }
.imw-root .imw-v .tx:focus { outline:1px solid var(--input-text); outline-offset:-1px; }

/* ============ WRITER LLM-RULES PANEL: below the scene rows, width 580, height 150 (grid constants) ============ */
.imw-root .imw-instructions { position:absolute; padding:${PAD}px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; display:flex; flex-direction:column; gap:10px; overflow:hidden; }
.imw-root .imw-instr-head { display:flex; flex:none; height:${BAR}px; align-items:center; gap:10px; }
.imw-root .imw-instr-head > span { width:290px; flex:none; font:700 12px/${BAR}px system-ui; color:var(--input-text);
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.imw-root .imw-instr-restore { margin-left:auto; width:110px; flex:none; height:${BAR}px; border:1px solid var(--border-color);
  background:var(--comfy-input-bg); color:var(--input-text); cursor:pointer; font:600 12px system-ui;
  border-radius:0; padding:0 5px; }
.imw-root .imw-hdr > .imw-hdr-scenes { display:flex; align-items:center; gap:10px; padding:0 0 0 10px;
  box-sizing:border-box; overflow:visible; }
.imw-root .imw-hdr-scenes > span { width:60px; flex:none; overflow:hidden; }
.imw-root .imw-hdr .imw-prompt { width:100px; text-transform:none; letter-spacing:normal; flex:none; height:${BAR}px; box-sizing:border-box;
  border:1px solid var(--border-color); background:var(--comfy-input-bg); color:var(--input-text);
  font:600 12px/${BAR}px system-ui; padding:0 5px; border-radius:0; }
.imw-root .imw-instr-cols { display:grid; grid-template-columns:270px 270px; gap:10px; flex:1; min-height:0; }
.imw-root .imw-instr-cols label { display:flex; flex-direction:column; gap:10px; min-height:0;
  font:600 12px/${BAR}px system-ui; color:var(--descrip-text); }
.imw-root .imw-instr-cols textarea { display:block; width:270px; flex:1; min-height:0; box-sizing:border-box;
  resize:none; overflow:auto; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; padding:${PAD}px; font:13px/${BAR}px system-ui; }

/* ============ ARTIST TOOLBAR: top 20, height 20, one left-aligned row (buttons 20 high) ============
   Button width = label + 20, rounded up to 10 (the padding is 5px/side + 1px border, so the label never clips). */
.ima-root .imsb-tb { position:absolute; left:${PAD}px; right:${PAD}px; top:20px; margin:0; height:${BAR}px;
  min-height:${BAR}px; /* beats the Director's leaked min-height:36px */
  display:flex; align-items:center; justify-content:flex-start; gap:10px; }
.ima-root .imsb-tb button { height:${BAR}px; border:1px solid var(--border-color); background:var(--comfy-input-bg);
  color:var(--input-text); cursor:pointer; font:600 12px/${BAR}px system-ui; padding:0 5px; border-radius:0;
  overflow:hidden; white-space:nowrap; flex:none; }
.ima-root .imsb-tb button:hover:not(:disabled) { border-color:var(--input-text); }
.ima-root .imsb-tb button:disabled { opacity:.38; cursor:default; }
.ima-root .ima-b-render { width:190px; }
.ima-root .ima-b-export { width:80px; }
.ima-root .ima-status { width:260px; font:12px/${BAR}px system-ui; color:var(--descrip-text);
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
/* progress bar: below the toolbar row, full width, ALWAYS visible (idle = the text "idle") */
.ima-root .imsb-pp { position:absolute; top:${BAR}px; left:0; right:0; height:${BAR}px; box-sizing:border-box;
  display:flex; align-items:center; gap:10px; padding:0 10px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; visibility:visible; }
.ima-root .imsb-pp span { flex:1; min-width:0; font:12px/${BAR}px system-ui; color:var(--descrip-text);
  padding:0; background:transparent; border-radius:0;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
/* progress fill (docs/215e): absolute, width set inline (pct), behind the text (z-index 0) */
.ima-root .imsb-pp .imsb-ppf { position:absolute; left:0; top:0; bottom:0; background:var(--p-primary-color, var(--border-color));
  z-index:0; pointer-events:none; }
.ima-root .imsb-pp > span, .ima-root .imsb-pp > button { position:relative; z-index:1; }

/* ============ ARTIST TOP BAND: top 80, height 580, the full content width ============
   The assets title bar (40 high, two rows) + the asset tiles (180x180, scroll inside). */
.ima-root .ima-assets { position:absolute; left:${PAD}px; right:${PAD}px; top:80px; height:${BAND}px; margin:0;
  display:flex; flex-direction:column; overflow:hidden; }
.ima-root .ima-assets-title { flex:0 0 ${TOOLBAR}px; height:${TOOLBAR}px; display:grid;
  grid-template-columns:110px 80px 110px 100px 160px 150px; grid-template-rows:${BAR}px ${BAR}px;
  column-gap:10px; row-gap:0; align-items:center; color:var(--input-text); font:700 12px system-ui;
  letter-spacing:.04em; border-bottom:1px solid var(--border-color); }
.ima-root .ima-assets-title > span { grid-column:1; grid-row:1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.ima-root .ima-assets-title button { height:${BAR}px; border:1px solid var(--border-color); background:var(--comfy-input-bg);
  color:var(--input-text); cursor:pointer; font:600 12px/${BAR}px system-ui; border-radius:0; padding:0 5px;
  overflow:hidden; white-space:nowrap; }
.ima-root .ima-assets-title button:hover:not(:disabled) { border-color:var(--input-text); }
.ima-root .ima-assets-title button:disabled { opacity:.38; cursor:default; }
.ima-root .ima-assets-title .ima-field-status { grid-column:2; grid-row:2; }
.ima-root .ima-assets-grid { flex:1; min-height:0; overflow-y:auto; display:grid;
  grid-template-columns:repeat(auto-fill,${MODULE}px); gap:${GAP}px; padding:${PAD}px; align-content:start; }
/* asset card: one module 180x180, padding 10, the content scrolls inside (the module never grows) */
.ima-root .ima-asset { position:relative; width:${MODULE}px; height:${MODULE}px; min-height:${MODULE}px; max-height:${MODULE}px;
  box-sizing:border-box; padding:${PAD}px; display:flex; flex-direction:column; gap:10px; background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; overflow:auto; }
.ima-root .ima-asset input, .ima-root .ima-asset select { min-width:0; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; font:12px system-ui; height:${BAR}px; }
.ima-root .ima-asset-head { display:flex; flex:none; gap:10px; }
.ima-root .ima-asset-head input { width:90px; }
.ima-root .ima-asset-head select { width:60px; }
.ima-root .ima-asset-prompt { box-sizing:border-box; width:100%; height:40px; min-height:40px; flex:none; overflow:auto;
  padding:${PAD}px; border:1px solid var(--border-color); border-radius:0; background:var(--comfy-input-bg);
  color:var(--input-text); font:13px/${BAR}px system-ui; white-space:pre-wrap; resize:none; }
.ima-root .ima-asset-preview { box-sizing:border-box; width:100%; height:60px; flex:0 0 60px;
  background:var(--comfy-input-bg); border:1px solid var(--border-color); display:block; overflow:hidden; }
.ima-root .ima-asset-preview img { width:100%; height:100%; object-fit:contain; display:block; }
.ima-root .ima-asset .ima-controls { display:flex; flex-wrap:wrap; gap:10px; flex:none; }
.ima-root .ima-field-status { display:block; height:${BAR}px; line-height:${BAR}px; font:12px system-ui; color:var(--descrip-text);
  overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.ima-root .ima-controls .ima-field-status { width:60px; flex:none; }
.ima-root .ima-asset .ima-scene-toggle { display:flex; flex-wrap:wrap; gap:10px; flex:none; align-items:center; }
.ima-root .ima-asset .ima-scene-toggle > span { width:60px; font:600 12px/${BAR}px system-ui; color:var(--descrip-text); }
.ima-root .ima-asset .ima-scene-toggle button { width:${BAR}px; padding:0; }
.ima-root .ima-asset .ima-scene-toggle button.ima-scene-all { width:30px; }

/* ============ ARTIST COLUMN HEADER BAR: top 680, height 20 (width set in render) ============ */
.ima-root .ima-hdr { position:absolute; top:680px; left:${PAD}px; height:${BAR}px; margin:0; display:flex; align-items:center;
  font:700 12px/${BAR}px system-ui; color:var(--descrip-text); text-transform:uppercase; letter-spacing:.05em; }
.ima-root .ima-hdr > div { position:absolute; top:0; height:${BAR}px; line-height:${BAR}px; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; padding:0 10px; }

/* ============ ARTIST SCENE ROWS: top 720 + k*200, every cell one module (180x180) ============ */
.ima-root .ima-row { position:absolute; left:${PAD}px; display:grid; gap:${GAP}px; align-items:stretch; }
.ima-root .ima-cell { width:${MODULE}px; height:${MODULE}px; box-sizing:border-box; padding:${PAD}px;
  display:flex; flex-direction:column; gap:10px; color:var(--input-text); background:var(--comfy-menu-bg);
  outline:1px solid var(--border-color); border-radius:0; cursor:pointer; overflow:auto; }
.ima-root .ima-cell.picked { outline-color:var(--input-text); }
.ima-root .ima-cell-h { height:${BAR}px; min-height:${BAR}px; flex:none; display:flex; align-items:center; gap:10px;
  color:var(--descrip-text); font:700 12px system-ui; white-space:nowrap; overflow:hidden; }
.ima-root .ima-cell-text { flex:1; min-height:0; color:var(--input-text); font:13px/${BAR}px system-ui;
  white-space:pre-wrap; word-break:break-word; overflow:auto; }
.ima-root .ima-cell-stale { color:var(--descrip-text); font:12px system-ui; }
.ima-root .ima-controls { display:flex; flex-wrap:wrap; gap:10px; flex:none; }
.ima-root .ima-controls button { font:12px/${BAR}px system-ui; background:var(--comfy-input-bg); color:var(--input-text);
  border:1px solid var(--border-color); border-radius:0; cursor:pointer; padding:0 5px; height:${BAR}px;
  overflow:hidden; white-space:nowrap; flex:none; } /* never shrink: a full row wraps, the width stays on the grid */
.ima-root .ima-controls button:hover:not(:disabled) { border-color:var(--input-text); }
.ima-root .ima-controls button:disabled { opacity:.38; cursor:default; }
.ima-root .ima-controls button.on { background:var(--input-text); border-color:var(--input-text);
  color:var(--comfy-menu-bg); font-weight:700; }
/* fixed %10 widths for the content-sized action buttons (the grid never grows with the label) */
.ima-root .ima-b-load { width:50px; }
.ima-root .ima-b-gen { width:90px; }
.ima-root .ima-b-prev { width:70px; } /* "Previous" */
.ima-root .ima-b-next { width:50px; }
.ima-root .ima-b-undo { width:50px; }
.ima-root .ima-b-remove { width:70px; }
.ima-root .ima-b-keep { width:50px; }
.ima-root .ima-b-saveas { width:60px; }
.ima-root .ima-b-retry { width:50px; }
.ima-root .ima-b-writetext { width:150px; }
.ima-root .ima-b-regen { width:90px; }
.ima-root .ima-b-edit { width:50px; }
.ima-root .ima-b-lock { width:60px; }
.ima-root .ima-b-select { width:60px; }
.ima-root .ima-b-closer { width:60px; }
.ima-root .ima-b-wider { width:60px; }
.ima-root .ima-b-apply { width:60px; }
.ima-root .ima-b-cancel { width:60px; }
.ima-root .ima-b-genall { width:150px; } /* "Generate all assets" (head) / "Generate scene images" (card) */
.ima-root .ima-edit-actions { position:relative; z-index:6; }
.ima-root .ima-cell textarea { width:100%; height:60px; min-height:60px; flex:none; box-sizing:border-box;
  background:var(--comfy-input-bg); color:var(--input-text); font:13px/${BAR}px system-ui; resize:none;
  overflow:auto; border:1px solid var(--border-color); border-radius:0; padding:${PAD}px; }
.ima-root .ima-cell textarea.ima-image-edit { position:relative; flex:1; min-height:0; width:100%; z-index:6; resize:none; }
/* the image cell: the image fills the module (no border), the head/controls/stale float over it */
.ima-root .ima-image-cell { position:relative; padding:0; }
.ima-root .ima-image-cell .ima-cell-h { position:absolute; z-index:2; top:10px; left:10px; right:10px; width:160px;
  padding:0 10px; height:${BAR}px; min-height:${BAR}px; background:var(--comfy-menu-bg); }
.ima-root .ima-image-cell .ima-cell-image { position:absolute; inset:0; width:100%; height:100%; border:0;
  display:flex; align-items:center; justify-content:center; color:var(--descrip-text); font:12px system-ui; overflow:hidden; }
.ima-root .ima-image-cell .ima-cell-image img { width:100%; height:100%; object-fit:contain; display:block; }
.ima-root .ima-image-cell .ima-cell-stale { position:absolute; z-index:2; left:10px; right:10px; bottom:10px;
  width:160px; height:${BAR}px; padding:0 10px; background:var(--comfy-menu-bg); overflow:hidden; }
.ima-root .ima-image-cell .ima-controls { position:absolute; bottom:30px; left:10px; width:160px; z-index:4; }
.ima-root .ima-image-cell .ima-cell-actions { position:absolute; z-index:3; right:10px; bottom:10px; }
.ima-root .ima-save { width:80px; height:${BAR}px; padding:0 10px; border:1px solid var(--border-color); border-radius:0;
  background:var(--comfy-input-bg); color:var(--input-text); cursor:pointer; font:600 12px system-ui; }
/* the reference cell: 2x2 of 70x70 squares (gap 20) inside the 160x160 inner area */
.ima-root .ima-reference { padding:${PAD}px; gap:10px; justify-content:center; background:var(--comfy-menu-bg); }
.ima-root .ima-reference.land, .ima-root .ima-reference.ref-error { outline-color:var(--input-text); }
.ima-root .ima-reference-empty { display:flex; width:100%; height:100%; align-items:center; justify-content:center;
  color:var(--descrip-text); font:12px system-ui; }
.ima-root .ima-reference-grid { width:160px; height:160px; margin:auto; display:grid;
  grid-template-columns:repeat(2,70px); grid-template-rows:repeat(2,70px); gap:${GAP}px; }
.ima-root .ima-reference-grid > span { position:relative; width:70px; height:70px; }
.ima-root .ima-reference-grid img { width:70px; height:70px; display:block; object-fit:cover; background:var(--comfy-input-bg); }
.ima-root .ima-reference-grid button { position:absolute; right:0; bottom:0; width:${BAR}px; height:${BAR}px; padding:0;
  font:12px system-ui; }
.ima-root .ima-reference-grid b { position:absolute; left:0; top:0; width:${BAR}px; height:${BAR}px; line-height:${BAR}px;
  text-align:center; padding:0; font:700 12px system-ui; pointer-events:none;
  background:var(--comfy-menu-bg); color:var(--input-text); }
.ima-root .ima-reference-grid b.ima-ref-own { background:var(--input-text); color:var(--comfy-menu-bg); }
`;

let injected = false;
export function injectGridCss() {
  if (injected) return;
  injected = true;
  if (document.getElementById("im-ui-grid")) return;
  const s = document.createElement("style");
  s.id = "im-ui-grid";
  s.textContent = CSS;
  document.head.appendChild(s);
  assertNoJsCssComments(CSS, "im-ui-grid");
}

// CSS has no // comments: a // at top level is an invalid token, and the parser's error recovery
// swallows everything up to the next } - i.e. the whole following rule (2026-11-21: three rules
// were silently deleted this way). Flag any // that survives comment/string stripping (a :// is a
// URL scheme, not a comment).
function assertNoJsCssComments(css, id) {
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, "");
  const bad = [];
  for (let i = 0; (i = stripped.indexOf("//", i)) >= 0; i += 2)
    if (stripped[i - 1] !== ":") bad.push("..." + stripped.slice(Math.max(0, i - 24), i + 24).replace(/\s+/g, " "));
  if (bad.length) console.error(`[im_ui_grid] #${id} CSS contains // (not a CSS comment - it swallows the next rule):`, bad);
}
injectGridCss();
