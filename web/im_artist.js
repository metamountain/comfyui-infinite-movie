// Artist board UI (task 179): the storyboard plan of the connected Writer node (InfiniteMovieWriter,
// the JSON widget `plan` - one source of truth) as a board: toolbar ("Generate pending images" = the
// variants with an empty file across cast + scenes, queues the full graph like the Director; "📂 Export"
// = POST /infinite_movie/artist/export with the settings output folder), the scene assets panel in the
// top band (one 180x180 card per figure/place/object, scroll inside) and one row per scene: the prompt
// cell, the reference cell (2x2 of 70x70), the image cells (click = pick; generate/edit/closer/wider/undo)
// and the Director prompt cell - every cell one module (180x180, never content-sized). The layout
// (every size, padding, font and color) is in im_ui_grid.js (injected once); the plan/geometry helpers
// live in im_artist_state.js and the API/upload/save layer in im_artist_io.js (its DOM callbacks are
// injected via setArtistUi below).
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { fcReviewToast, imBindCanvasPan, imWidget } from "./im_common.js";
import { addAsset, setVariantPick, SCENE_DEFAULT } from "./im_storyboard_state.js";
import "./im_storyboard.js";   // loads its CSS block (.imsb-tb, .imsb-t, .imsb-p, .imsb-bd)
import { sbSize } from "./im_sb_geom.js";
import { MODULE, GAP, MARGIN, ROW_TOP, boardPad, injectGridCss } from "./im_ui_grid.js";
import { fcScheduleLayout } from "./infinite_movie_layout.js";
import {
  writerNodeOf, readPlan, writePlan, itemById, pickedIndex, variantUrl,
  sceneImagePrompt, gridCounts, nodeIndex, signature,
  autoAttachAssetToScenes, MAX_REFS, REFERENCE_COLUMNS,
} from "./im_artist_state.js";
import {
  setArtistUi, regenerateText, pendingTargets, requestImages, failRequests, undoImage,
  acceptCompletion, recoverRequests, chooseImages, fileDrop, doSaveAs, doExport,
} from "./im_artist_io.js";

export { slotSignature } from "./im_artist_state.js";

// Initialize: the layout grid CSS once, and the DOM callbacks the I/O layer needs (the function
// declarations below are hoisted, so this may run before their definitions).
injectGridCss();
setArtistUi({ refresh, change, fieldStatus, render });

const el = (tag, cls, txt) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  return e;
};

function countSource(node) {
  return imWidget(node, "image_variants") ? "Artist" : "defaults";
}

function cell(node, title, text, { selected = false, content = false, stale = false, onClick = null } = {}) {
  const card = el("div", `ima-cell${content ? " has-content" : ""}${selected ? " picked" : ""}`);
  card.appendChild(el("div", "ima-cell-h", title));
  if (text) card.appendChild(el("div", "ima-cell-text", text));
  if (stale) card.appendChild(el("div", "ima-cell-stale", "Image belongs to an earlier prompt"));
  if (onClick) {
    card.dataset.clickable = "1";
    card.onclick = (event) => { event.stopPropagation(); onClick(); };
  } else if (!text) card.appendChild(el("div", "ima-cell-text", "Waiting for Writer"));
  return card;
}

function pickPrompt(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  const variants = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  const variant = variants[variantIndex];
  if (!scene || !variant) return;
  const next = setVariantPick(plan, scene.id, "image_prompt", variantIndex);
  const s = itemById(next, scene.id);
  s.edit = String(variant.text || "");
  if ((s.variants || []).some((v) => String(v?.file || "").trim())) s.images_stale = true;
  writePlan(w, next);
  render(node);
  w._imwRender?.();
}

function pickImage(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  if (!scene || !Array.isArray(scene.variants) || !scene.variants[variantIndex]) return;
  writePlan(w, setVariantPick(plan, scene.id, "image", variantIndex));
  render(node);
}

function pickAction(node, sceneIndex, variantIndex) {
  const w = writerNodeOf(node), plan = w && readPlan(w), scene = plan?.scenes?.[sceneIndex];
  const variants = Array.isArray(scene?.action_variants) ? scene.action_variants.filter((v) => v && typeof v === "object") : [];
  const variant = variants[variantIndex];
  if (!scene || !variant) return;
  const next = setVariantPick(plan, scene.id, "action", variantIndex);
  itemById(next, scene.id).transition = String(variant.text || "");
  writePlan(w, next);
  render(node);
}

function sceneRow(node, plan, scene, sceneIndex, counts) {
  const st = node._ima;
  const prompts = Array.isArray(scene?.prompt_variants) ? scene.prompt_variants.filter((v) => v && typeof v === "object") : [];
  const images = Array.isArray(scene?.variants) ? scene.variants.filter((v) => v && typeof v === "object") : [];
  const actions = Array.isArray(scene?.action_variants) ? scene.action_variants.filter((v) => v && typeof v === "object") : [];
  const promptText = scene ? sceneImagePrompt(plan, scene, sceneIndex) : "";
  let promptPick = parseInt(scene?.prompt_pick, 10);
  if (!Number.isInteger(promptPick) || promptPick < 0 || promptPick >= prompts.length) promptPick = -1;
  let actionPick = parseInt(scene?.action_pick, 10);
  if (!Number.isInteger(actionPick) || actionPick < 0 || actionPick >= actions.length) actionPick = -1;
  const row = el("div", "ima-row");
  const columns = counts.prompts + REFERENCE_COLUMNS + counts.images + counts.actions;
  row.style.gridTemplateColumns = `repeat(${columns},${MODULE}px)`;   // one module per column (left/top set in render)
  for (let k = 0; k < counts.prompts; k++) {
    const variant = prompts[k];
    const text = String(variant?.text || "").trim();
    const card = cell(node, `Scene ${sceneIndex + 1} · Prompt ${String.fromCharCode(65 + k)}`,
      text || (!scene ? "" : "Waiting for Writer prompt"), {
        selected: promptPick === k, content: !!text,
        stale: !!variant?.stale,
        onClick: variant ? () => pickPrompt(node, sceneIndex, k) : null,
      });
    if (scene) textControls(node, card, scene, "prompt_variants", k);
    row.appendChild(card);
  }
  row.appendChild(referenceCell(node, plan, scene, sceneIndex));
  for (let k = 0; k < counts.images; k++) {
    const variant = images[k];
    const card = cell(node, `Scene ${sceneIndex + 1} · Image ${String.fromCharCode(65 + k)}`, "",
      { selected: pickedIndex(scene) === k && !!variant, content: !!variant, stale: !!scene?.images_stale,
        onClick: variant ? () => pickImage(node, sceneIndex, k) : null });
    card.classList.add("ima-image-cell");
    const url = scene && variant ? variantUrl(plan, scene, k) : "";
    const imageBox = imageField(`${scene?.id || sceneIndex}:i${k+1}`,url,"ima-cell-image");
    if (!url) imageBox.textContent = variant ? "Image pending" : "Empty slot";
    card.querySelector(".ima-cell-text")?.remove();
    card.insertBefore(imageBox, card.querySelector(".ima-cell-stale") || null);
    if (scene) {
      const controls = el("div", "ima-controls");
      actionButton(controls, variant?.file ? "Regenerate" : "Generate", () => requestImages(node, [[scene.id, k]]), "ima-b-gen");
      if(variant)actionButton(controls,"Select",()=>pickImage(node,sceneIndex,k),"ima-b-select");
      if (variant?.file) {
        actionButton(controls,"Edit",()=>{
          if(card.querySelector("textarea"))return;
          card.classList.add('editing');
          const input=textField(`${scene.id}:image-edit:${k}`,promptText,"ima-image-edit");
          const actions=el("div","ima-controls ima-edit-actions");   // the z-index is in the grid CSS
          actionButton(actions,"Apply",()=>requestImages(node,[[scene.id,k]],"edit",input.value),"ima-b-apply");actionButton(actions,"Cancel",()=>render(node),"ima-b-cancel");card.append(input,actions);input.focus();
        },"ima-b-edit");
        actionButton(controls, "Closer", () => requestImages(node, [[scene.id, k]], "closer"), "ima-b-closer");
        actionButton(controls, "Wider", () => requestImages(node, [[scene.id, k]], "wider"), "ima-b-wider");
        actionButton(controls, "Undo", () => undoImage(node, scene.id, k), "ima-b-undo");
      }
      const req = (plan.pending_requests || []).find(r => r.item_id === scene.id && r.variant_id === `${scene.id}-i${k + 1}`);
      if (req) controls.appendChild(el("span", "ima-field-status", req.status || "pending"));
      const lastReq = (plan.artist_requests || []).findLast?.(r => r.item_id === scene.id && r.variant_id === `${scene.id}-i${k + 1}`);
      const failure = lastReq && lastReq.status !== "done" ? lastReq : null;
      if (!req && failure) { controls.appendChild(el("span", "ima-field-status", failure.error || failure.status)); actionButton(controls, "Retry", () => requestImages(node, [[scene.id, k]], failure.op, failure.op === "edit" ? failure.prompt : null), "ima-b-retry"); }
      card.appendChild(controls);
    }
    const file = String(variant?.file || "").trim();
    if (file && plan?.title) {
      const actions = el("div", "ima-cell-actions");
      const save = el("button", "ima-save", "Save As");
      save.type = "button";
      save.title = "Save this storyboard image to a location you choose";
      save.onclick = (event) => {
        event.stopPropagation();
        doSaveAs(plan, file);
      };
      save.onpointerdown = (event) => event.stopPropagation();
      actions.appendChild(save);
      card.appendChild(actions);
    }
    row.appendChild(card);
  }
  for (let k = 0; k < counts.actions; k++) {
    const variant = actions[k];
    const text = String(variant?.text || "").trim();
    const card = cell(node, `Scene ${sceneIndex + 1} · Director ${String.fromCharCode(65 + k)}`,
      text || (!scene ? "" : "Waiting for Director prompt"), {
        selected: actionPick === k, content: !!text, stale: !!variant?.stale,
        onClick: variant ? () => pickAction(node, sceneIndex, k) : null,
      });
    if (scene) textControls(node, card, scene, "action_variants", k);
    row.appendChild(card);
  }
  if(scene) {
    const generate=el("div","ima-controls");
    actionButton(generate,"Generate scene images",()=>requestImages(node,Array.from({length:counts.images},(_,k)=>[scene.id,k]).filter(([,k])=>!scene.variants?.[k]?.file)),"ima-b-genall");
    row.firstElementChild?.appendChild(generate);
  }
  st.board.appendChild(row);
  return row;   // the cells are one module (180x180, grid CSS) - no content sizing
}

function actionButton(parent, label, fn, cls = "") {
  const b = el("button", cls || null, label); b.type = "button";
  b.onpointerdown = e => e.stopPropagation();
  b.onclick = e => { e.stopPropagation(); Promise.resolve().then(fn).catch(err => {
    const scope=parent.closest('.ima-asset,.ima-cell'),target=scope?.querySelector('.ima-field-status');
    if(target)target.textContent=String(err.message || err);else fcReviewToast(String(err), "#d93025");
  }); };
  parent.appendChild(b); return b;
}

// Small field templates: every instance has a stable item/slot identity and a local action bar.
function textField(id, value, cls = "", onInput = null) {
  // No content-based sizing: the textarea keeps its fixed grid size and scrolls inside (grid CSS).
  const input=el("textarea",cls); input.dataset.fieldId=id; input.value=value || "";
  input.onpointerdown=e=>e.stopPropagation();input.onclick=e=>e.stopPropagation();
  input.oninput=()=>{onInput?.(input.value);};return input;
}
function imageField(id,url,cls,alt="") {
  const box=el("div",cls);box.dataset.fieldId=id;
  if(url){const img=el("img");img.src=url;img.alt=alt;img.draggable=false;box.appendChild(img);}   // the img size is in the grid CSS
  return box;
}
function refresh(node) {
  const active=document.activeElement;
  if(active && node._ima.root.contains(active) && ["TEXTAREA","INPUT","SELECT"].includes(active.tagName))return;
  render(node);
}

function change(node, fn, redraw = true) {
  const w = writerNodeOf(node), p = w && readPlan(w); if (!p) return;
  fn(p); writePlan(w, p); if (redraw) render(node); return p;
}

function fieldStatus(node, key, text) {
  node._ima.messages ||= {}; node._ima.messages[key] = text;
  for (const e of node._ima.root.querySelectorAll("[data-status]")) if (e.dataset.status === key) e.textContent = text;
}

function statusElement(node, key) {
  const e = el("span", "ima-field-status", node._ima.messages?.[key] || ""); e.dataset.status = key; return e;
}

function textControls(node, card, scene, key, k) {
  const target = `${scene.id}:${key}:${k}`, controls = el("div", "ima-controls");
  card.dataset.item = scene.id; card.dataset.field = key; card.dataset.slot = k;
  actionButton(controls, "Regenerate", () => regenerateText(node,scene.id,key,k), "ima-b-regen");
  actionButton(controls, "Edit", () => {
    if (card.querySelector("textarea")) return;
    const text = card.querySelector(".ima-cell-text"); if (text) text.hidden = true;
    const input = textField(`${scene.id}:${key}:${k}`,scene[key]?.[k]?.text);
    card.classList.add("editing");card.insertBefore(input,controls); const edit = el("div","ima-controls");
    actionButton(edit,"Apply",() => change(node,p => {
      const s = itemById(p,scene.id), v = (s[key] ||= []);
      v[k] = { ...v[k], id:v[k]?.id || `${s.id}-${key === "prompt_variants" ? "p" : "a"}${k+1}`, text:input.value, locked:true };
      if (key === "prompt_variants" && Number(s.prompt_pick || 0) === k) { s.edit = input.value; s.images_stale = true; }
      if (key === "action_variants" && Number(s.action_pick || 0) === k) s.transition = input.value;
    }),"ima-b-apply");
    actionButton(edit,"Cancel",() => render(node),"ima-b-cancel"); controls.after(edit); input.focus();
  },"ima-b-edit");
  actionButton(controls,scene[key]?.[k]?.locked ? "Unlock" : "Lock", () => change(node,p => {
    const s = itemById(p,scene.id); s[key] ||= []; s[key][k] ||= { id:`${s.id}-${key === "prompt_variants" ? "p" : "a"}${k+1}`,text:"" };
    s[key][k].locked = !s[key][k].locked;
  }),"ima-b-lock");
  if (scene[key]?.[k]) actionButton(controls,"Select",() => key === "prompt_variants" ? pickPrompt(node,nodeIndex(node,scene.id),k) : pickAction(node,nodeIndex(node,scene.id),k),"ima-b-select");
  card.append(controls,statusElement(node,target));
}

function sceneAssetsPanel(node,plan) {
  const panel = el("section","ima-assets"), head = el("div","ima-assets-title","Scene Assets"), grid = el("div","ima-assets-grid");
  actionButton(head,"Add asset",() => { const w = writerNodeOf(node), p = readPlan(w); if (p) {writePlan(w,addAsset(p,"New asset","character",""));render(node);} });
  actionButton(head,"Upload images",() => chooseImages(node));
  actionButton(head,"Undo remove",() => change(node,p => {const last = p.asset_archive?.pop();if (last) p.cast.push(last);}));
  actionButton(head,"✎ Write asset prompts",async () => { const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
    const empty = (p.cast || []).filter(c => !String(c.look || "").trim());
    const targets = empty.length ? empty : (p.cast || []);
    for (const c of targets) await regenerateText(node, c.id); });
  actionButton(head,"Generate all assets",() => { const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
    const pairs = (p.cast || []).filter(c => !c.variants?.[pickedIndex(c)]?.file).map(c => [c.id, pickedIndex(c)]);
    if (pairs.length) requestImages(node, pairs); });
  actionButton(head,"Place in scenes",() => change(node,p => { for (const c of p.cast || []) if (c.variants?.[pickedIndex(c)]?.file) autoAttachAssetToScenes(p,c.id); }));
  head.appendChild(statusElement(node,"assets")); panel.append(head,grid); fileDrop(node,panel);
  for (const c of plan?.cast || []) {
    const card = el("div","ima-asset"); card.dataset.asset = c.id;
    const header = el("div","ima-asset-head"), name = el("input"), kind = el("select"); name.value = c.name || ""; name.ariaLabel = "Asset name";
    for (const [value,label] of [["character","Character"],["prop","Prop"],["backdrop","Backdrop"]]) { const o = el("option",null,label);o.value=value;kind.appendChild(o); }
    kind.value = ({person:"character",object:"prop",place:"backdrop"})[c.kind] || c.kind || "character";
    name.oninput = () => change(node,p => {itemById(p,c.id).name=name.value;},false);
    kind.onchange = () => change(node,p => {itemById(p,c.id).kind=kind.value;},false);
    header.append(name,kind); card.appendChild(header);
    const prompt = textField(`${c.id}:look`,c.look,"ima-asset-prompt",value=>change(node,p=>{itemById(p,c.id).look=value;},false));prompt.ariaLabel="Asset prompt";
    const textButtons = el("div","ima-controls"); actionButton(textButtons,String(c.look || "").trim() ? "↻ Rewrite asset prompt" : "✎ Write asset prompt",() => regenerateText(node,c.id),"ima-b-writetext");
    card.append(prompt,textButtons,statusElement(node,`${c.id}:look:0`));
    const url = variantUrl(plan,c,pickedIndex(c)),image=imageField(`${c.id}:i${pickedIndex(c)+1}`,url,"ima-asset-preview",c.name || c.id);
    image.ondblclick = (e) => { e.stopPropagation(); chooseImages(node, c.id); };
    image.title = `${c.name || c.id} (double-click to load image)`;
    if (url) {
      image.draggable=true;image.ondragstart=e => {e.dataTransfer.setData("application/x-im-asset",JSON.stringify({id:c.id}));e.dataTransfer.effectAllowed="copy";};
    }
    fileDrop(node,image,c.id); card.appendChild(image);
    const buttons=el("div","ima-controls");actionButton(buttons,"Load",() => chooseImages(node,c.id),"ima-b-load");
    actionButton(buttons,url ? "Regenerate" : "Generate",() => requestImages(node,[[c.id,pickedIndex(c)]]),"ima-b-gen");
    actionButton(buttons,"Previous",() => change(node,p => {const it=itemById(p,c.id), n=it.variants?.length || 0;if(n)it.pick=(pickedIndex(it)+n-1)%n;}),"ima-b-prev");
    actionButton(buttons,"Next",() => change(node,p => {const it=itemById(p,c.id), n=it.variants?.length || 0;if(n)it.pick=(pickedIndex(it)+1)%n;}),"ima-b-next");
    actionButton(buttons,"Undo",() => undoImage(node,c.id,pickedIndex(c)),"ima-b-undo");
    actionButton(buttons,c.accepted === false ? "Dismiss" : "Remove",() => change(node,p => {const at=p.cast.findIndex(x=>x.id===c.id);(p.asset_archive ||= []).push(p.cast.splice(at,1)[0]);for(const s of p.scenes)s.refs=(s.refs || []).filter(id=>id!==c.id);}),"ima-b-remove");
    if(c.accepted === false) actionButton(buttons,"Keep",() => change(node,p => {itemById(p,c.id).accepted=true;}),"ima-b-keep");
    if(url)actionButton(buttons,"Save As",() => doSaveAs(plan,c.variants[pickedIndex(c)].file),"ima-b-saveas");
    const pending=(plan.pending_requests || []).find(r=>r.item_id===c.id);
    const failed=(plan.artist_requests || []).findLast?.(r=>r.item_id===c.id && r.status!=="done");
    if(pending)buttons.appendChild(el('span','ima-field-status',pending.status || 'pending'));
    else if(failed){buttons.appendChild(el('span','ima-field-status',failed.error || failed.status));actionButton(buttons,'Retry',()=>requestImages(node,[[c.id,pickedIndex(c)]],failed.op),"ima-b-retry");}
    // 1-click scene assignment: toggle the asset in refs (max 4) and cast of a scene, or all scenes.
    const sceneRow = el("div","ima-controls ima-scene-toggle"); sceneRow.appendChild(el("span",null,"Scenes:"));
    const toggleInScenes = sceneIds => change(node,p => {
      for (const sid of sceneIds) {
        const s = itemById(p,sid); if (!s) continue;
        if ((s.refs || []).includes(c.id)) { s.refs = s.refs.filter(id => id !== c.id); s.cast = (s.cast || []).filter(id => id !== c.id); }
        else if ((s.refs || []).length < MAX_REFS) { s.refs = [...(s.refs || []),c.id]; s.cast = [...(s.cast || []),c.id]; }
      }
    });
    for (const [i,s] of (plan?.scenes || []).entries()) {
      const b = actionButton(sceneRow,`#${i+1}`,() => toggleInScenes([s.id]));
      if ((s.refs || []).includes(c.id)) b.classList.add("on");   // the active state is in the grid CSS
    }
    actionButton(sceneRow,"All",() => toggleInScenes((plan?.scenes || []).map(s => s.id)),"ima-scene-all");
    card.append(sceneRow,buttons,statusElement(node,c.id)); grid.appendChild(card);
  }
  return panel;
}

function referenceCell(node,plan,scene,sceneIndex) {
  const card=el("div","ima-cell ima-reference");card.dataset.scene=scene?.id || "";
  const refs=scene?.refs || [];
  if (!refs.length) card.appendChild(el("div","ima-reference-empty","Reference"));
  else {
    const grid=el("div","ima-reference-grid");
    for(const [k,id] of refs.entries()) {
      const asset=itemById(plan,id), span=el("span"), img=el("img");img.src=variantUrl(plan,asset,pickedIndex(asset));img.alt=`${k+1}. ${asset?.name || id}`;span.title=k===0 ? `${img.alt} (#1 primary / composition)` : `${img.alt} (click or drag to swap with #1)`;span.tabIndex=0;
      const badge=el("b",k===0 ? "ima-ref-own" : null,String(k+1));   // the badge style is in the grid CSS
      span.draggable=true;span.ondragstart=e=>{e.dataTransfer.setData("application/x-im-asset",JSON.stringify({id,from:scene.id}));e.dataTransfer.effectAllowed="move";};
      span.ondragover=e=>{if(e.dataTransfer.types.includes("application/x-im-asset")){e.preventDefault();e.stopPropagation();}};
      span.ondrop=e=>{
        if(!e.dataTransfer.types.includes("application/x-im-asset"))return;
        let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
        if(data.from!==scene.id||data.id===id)return;
        e.preventDefault();e.stopPropagation();
        change(node,p=>{const s=itemById(p,scene.id),a=s.refs.indexOf(data.id),b=s.refs.indexOf(id);if(a>=0&&b>=0){(s.ref_undo ||= []).push([...s.refs]);[s.refs[a],s.refs[b]]=[s.refs[b],s.refs[a]];}});
      };
      if(k>0){img.style.cursor="pointer";img.onclick=e=>{e.stopPropagation();change(node,p=>{const s=itemById(p,scene.id),idx=s.refs.indexOf(id);if(idx>0){(s.ref_undo ||= []).push([...s.refs]);[s.refs[0],s.refs[idx]]=[s.refs[idx],s.refs[0]];}});};}
      actionButton(span,"×",() => change(node,p => {const s=itemById(p,scene.id);(s.ref_undo ||= []).push([...s.refs]);s.refs=s.refs.filter(r=>r!==id);}));span.prepend(img,badge);grid.appendChild(span);
    }
    card.appendChild(grid);
  }
  if(scene?.ref_undo?.length)actionButton(card,"Undo",() => change(node,p=>{const s=itemById(p,scene.id);s.refs=s.ref_undo.pop();}),"ima-b-undo");
  card.ondragover=e=>{if(scene && e.dataTransfer.types.includes("application/x-im-asset")){e.preventDefault();e.stopPropagation();card.classList.add("land");}};
  card.ondragleave=()=>card.classList.remove("land");
  card.ondrop=e=>{
    if(!scene || !e.dataTransfer.types.includes("application/x-im-asset"))return;e.preventDefault();e.stopPropagation();card.classList.remove("land");
    let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
    const p=readPlan(writerNodeOf(node)), target=itemById(p,scene.id), asset=itemById(p,data.id);
    if(!asset?.variants?.[pickedIndex(asset)]?.file || data.id===scene.id || (target.refs || []).includes(data.id))return;
    if((target.refs || []).length>=MAX_REFS){card.classList.add("ref-error");card.title=`Maximum ${MAX_REFS} references per scene`;card.appendChild(el("span","ima-field-status",card.title));return;}
    change(node,p=>{const s=itemById(p,scene.id);(s.ref_undo ||= []).push([...(s.refs || [])]);s.refs=[...(s.refs || []),data.id];if(data.from && data.from!==scene.id){const from=itemById(p,data.from);(from.ref_undo ||= []).push([...from.refs]);from.refs=from.refs.filter(id=>id!==data.id);}});
  };
  return card;
}

// ---------------------------------------------------------------------------
// Board geometry + render
// ---------------------------------------------------------------------------

export function render(node) {
  const st = node._ima;
  if (!st) return;
  const w = writerNodeOf(node);
  const plan = w ? readPlan(w) : null;
  const scenes = plan ? plan.scenes.filter((s) => s && typeof s === "object") : [];
  const counts = gridCounts(node, scenes);
  const columns = counts.prompts + REFERENCE_COLUMNS + counts.images + counts.actions;
  const n = scenes.length;
  // Fixed grid (im_ui_grid.js): node width = 20 + columns*200, DOM widget height = 720 + n*200.
  // A pure function of the constants - never content-sized.
  const wpx = MARGIN + columns * (MODULE + GAP);
  const domH = ROW_TOP + n * (MODULE + GAP);
  st.board.replaceChildren();
  // Column header bar: top 680, height 20 (grid CSS); the width = the content width of this column count.
  const hdr = el("div", "ima-hdr");
  hdr.style.width = `${columns * (MODULE + GAP) - GAP}px`;
  const colTitles = [];
  for (let k = 0; k < counts.prompts; k++) colTitles.push(counts.prompts > 1 ? `Prompt ${k + 1}` : "Prompt");
  colTitles.push("References");
  for (let k = 0; k < counts.images; k++) colTitles.push(counts.images > 1 ? `Image ${k + 1}` : "Image");
  for (let k = 0; k < counts.actions; k++) colTitles.push(counts.actions > 1 ? `Director ${k + 1}` : "Director");
  colTitles.forEach((title, idx) => {
    const col = el("div", null, title);
    col.style.left = `${idx * (MODULE + GAP)}px`;
    col.style.width = `${MODULE}px`;
    hdr.appendChild(col);
  });
  st.board.appendChild(hdr);
  // Scene rows: top 720 + k*200, each cell one module (180x180, grid CSS).
  for (let i = 0; i < n; i++) {
    const rowEl = sceneRow(node, plan, scenes[i], i, counts);
    rowEl.style.top = `${ROW_TOP + i * (MODULE + GAP)}px`;
  }
  // Top band: the scene assets panel (top 80, height 580, the full content width - grid CSS).
  const assets = sceneAssetsPanel(node, plan);
  st.assetsEl = assets;
  st.board.appendChild(assets);
  st.size = { w: wpx, domH, n, columns };
  // RENDER n: the variants with an empty file (cast + scenes)
  const pending = plan ? pendingTargets(node, plan).length : 0;
  st.bRender.textContent = `Generate pending images (${pending})`;
  st.status.textContent = !w ? "connect the Writer (sync or plan)"
    : (!plan ? "the plan is empty - run the Writer first"
    : `counts ${counts.prompts}/${counts.images}/${counts.actions} (${countSource(node)})`);
  // task 196: re-layout the groups (debounced) only when the node size actually changed
  const ow = node.size[0], oh = node.size[1];
  const resized = sbSize(node, wpx);
  st.w = node.size[0];
  if (resized || ow !== node.size[0] || oh !== node.size[1]) fcScheduleLayout();
  node.setDirtyCanvas?.(true, true);
  st.sig = signature(node);
}

// ---------------------------------------------------------------------------
// Extension
// ---------------------------------------------------------------------------

function addArtist(node) {
  if (node._ima) return;
  const root = el("div", "imsb imsb-zero ima-root");
  imBindCanvasPan(root);
  const tb = el("div", "imsb-tb");
  const bRender = el("button", "ima-b-render", "Generate pending images (0)");
  bRender.title = "Queue the pending variants (cast + scenes) through the image engine (full queue, like the Director)";
  bRender.onclick = () => {
    const p = readPlan(writerNodeOf(node)); if(!p)return;
    requestImages(node,pendingTargets(node,p)).catch(e=>fcReviewToast(e.message,"#d93025"));
  };
  const bExport = el("button", "ima-b-export", "📂 Export");
  bExport.title = "Export the storyboard (the picked variants + transitions) to the settings output folder";
  bExport.onclick = () => doExport(node);
  const status = el("span", "ima-status", "");   // the size and color are in the grid CSS
  const pbar = el("div", "imsb-pp");
  pbar.appendChild(el("span", null, "idle"));   // the bar is always visible (grid CSS); idle = the text "idle"
  tb.append(bRender, bExport, status, pbar);
  const board = el("div", "imsb-bd");
  root.append(tb, board);
  const st = node._ima = { root, board, bRender, status, pbar, size: null, sig: "", w: 0 };
  node._imaRender = () => render(node);
  // The DOM-widget height is a pure function of the scene count (grid table); the fallback (before the
  // first render) assumes the default scene count. +20: the frontend's DOM-widget host renders 20px
  // shorter than the requested height (measured on the Vite frontend), so the board must request
  // domH + 20 for the host to reach domH.
  const height = () => (st.size?.domH || (ROW_TOP + SCENE_DEFAULT * (MODULE + GAP))) + 20 + boardPad(root, st.dw);   // + the BOARD_Y pad (im_ui_grid.js)
  const dw = st.dw = node.addDOMWidget("im_artist", "div", root, { serialize: false, getMinHeight: height, getMaxHeight: height });
  dw.serialize = false;   // the option alone does not keep it out of widgets_values (would drop all values on load)
  Object.defineProperty(dw, "width", { get: () => node.size[0], set() {}, configurable: true });
  // The frontend clips DOM widgets where the SELECTED element is (Comfy.DOMClippingEnabled) - off for the
  // Artist (pattern im_writer.js): a selected group/node over the board would cut it off.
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
  // Changes from outside (the plan widget of the Writer, the Settings format, a reconnect, loading a
  // workflow): redraw.
  st.timer = setInterval(() => {
    if (!node.graph) { clearInterval(st.timer); return; }
    recoverRequests(node);
    const ae = document.activeElement;
    if (ae && st.root.contains(ae) && (ae.isContentEditable || ["SELECT","INPUT","TEXTAREA"].includes(ae.tagName))) return;
    if (signature(node) !== st.sig || Math.abs(node.size[0] - (st.w || 0)) > 1) render(node);
  }, 1000);
  // Completion from expanded Save nodes is not delivered to the visible node's onExecuted hook.
  const completed = event => {
    const detail = event.detail || {};
    if (detail.display_node != null && String(detail.display_node) !== String(node.id)) return;
    for(const data of detail.output?.sbgen || [])acceptCompletion(node,data);
  };
  const failed = event => { const detail=event.detail || {};
    if(detail.node_id != null && String(detail.node_id)!==String(node.id) && !String(detail.node_id).startsWith(`${node.id}_`))return;
    if((readPlan(writerNodeOf(node))?.pending_requests || []).length)failRequests(node,detail.exception_message || "Image execution failed",detail.prompt_id);
  };
  api.addEventListener("executed",completed); api.addEventListener("execution_error",failed); api.addEventListener("execution_interrupted",failed);
  const removed=node.onRemoved;
  node.onRemoved=function(...args){clearInterval(st.timer);api.removeEventListener("executed",completed);api.removeEventListener("execution_error",failed);api.removeEventListener("execution_interrupted",failed);return removed?.apply(this,args);};
  // Empty application canvas is the only drag-out removal target. Escape/outside never changes state.
  const canvas=app.canvas?.canvas;
  const canvasOver=e=>{if(e.dataTransfer?.types?.includes("application/x-im-asset"))e.preventDefault();};
  const canvasDrop=e=>{
    if(!e.dataTransfer?.types?.includes("application/x-im-asset"))return;
    e.preventDefault();let data;try{data=JSON.parse(e.dataTransfer.getData("application/x-im-asset"));}catch{return;}
    if(!data.from)return;
    const point=app.canvas.convertEventToCanvasOffset?.(e);
    if(point && app.graph.getNodeOnPos?.(point[0],point[1]))return;
    change(node,p=>{const s=itemById(p,data.from);if(s){(s.ref_undo ||= []).push([...s.refs]);s.refs=s.refs.filter(id=>id!==data.id);}});
  };
  canvas?.addEventListener("dragover",canvasOver);canvas?.addEventListener("drop",canvasDrop);
  const oldRemoved=node.onRemoved;node.onRemoved=function(...args){canvas?.removeEventListener("dragover",canvasOver);canvas?.removeEventListener("drop",canvasDrop);return oldRemoved?.apply(this,args);};
  render(node);
}

app.registerExtension({
  name: "infinite_movie.artist",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieArtist") return;
    addArtist(node);
    const onConfigure = node.onConfigure;
    node.onConfigure = function (...args) {
      const r = onConfigure?.apply(this, args);
      setTimeout(() => render(this), 0);
      return r;
    };
  },
});
