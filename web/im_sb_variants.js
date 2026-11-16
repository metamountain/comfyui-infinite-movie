// Shared variant tiles (Writer drafts A-D, Artist variants A-D): 1-4 tiles side by side, the
// picked one outlined black. New CSS rules only for .imv-var* (gray/black, no colors).
const CSS = `
.imv-var { display:flex; gap:6px; align-items:stretch; }
.imv-var .imv-t { position:relative; border-radius:4px; background:#222; border:1px solid #4a4a4a; overflow:hidden;
  cursor:pointer; display:flex; flex-direction:column; }
.imv-var .imv-t img { width:100%; height:100%; object-fit:cover; display:block; pointer-events:none; }
.imv-var .imv-t.ph { background:#5a5a5a; }
.imv-var .imv-t.empty { border-style:dashed; color:#888; justify-content:center; align-items:center; font:11px system-ui; }
.imv-var .imv-t.sel { border:3px solid #000; }
.imv-var .imv-t .no { position:absolute; left:3px; top:3px; background:#000a; border-radius:3px; padding:0 5px;
  font:700 11px system-ui; color:#ddd; }
.imv-var .imv-t .tx { flex:1; min-height:0; margin:0; padding:3px 5px; font:11px system-ui; color:#ddd;
  overflow:hidden; white-space:pre-wrap; word-break:break-word; }
`;
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: CSS }));

// Like the Python _clean_title (artist_nodes.py): lower, [a-z0-9_-] (other characters -> _),
// stripped of edge underscores; empty -> "project".
export function cleanTitle(s) {
  const t = String(s || "").trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
  return t || "project";
}

// 1-4 variant tiles side by side: items [{label:"A", img?:url, text?:str, empty?:bool}],
// tile width = height x (opts.fmt ?? 1), the picked index outlined black 3px, click -> onPick(i).
export function variantColumns(items, pick, onPick, opts = {}) {
  const h = opts.h || 100;
  const w = Math.round(h * (opts.fmt ?? 1));
  const wrap = document.createElement("div");
  wrap.className = "imv-var";
  (items || []).slice(0, 4).forEach((it, i) => {
    const t = document.createElement("div");
    t.className = "imv-t" + (i === pick ? " sel" : "") + (it?.empty ? " empty" : "");
    t.style.width = `${w}px`;
    t.style.height = `${h}px`;
    t.title = it?.title || `Variant ${it?.label || i + 1}`;
    if (it?.img) {
      const img = document.createElement("img");
      img.src = it.img;
      img.draggable = false;
      t.appendChild(img);
    }
    if (it?.text != null && it.text !== "") {
      const tx = document.createElement("div");
      tx.className = "tx";
      tx.textContent = it.text;
      t.appendChild(tx);
    }
    const no = document.createElement("div");
    no.className = "no";
    no.textContent = String(it?.label ?? i + 1);
    t.appendChild(no);
    t.onclick = () => onPick?.(i);
    wrap.appendChild(t);
  });
  return wrap;
}
