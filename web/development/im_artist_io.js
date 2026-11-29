// Artist board I/O (split from im_artist.js): the API/network layer - the Writer stage calls,
// image request queueing, asset upload, Save As / Export and the render-completion reconciliation.
// It builds on the pure state helpers (im_artist_state.js) and talks to ComfyUI through `api`.
//
// It must NOT import im_artist.js (that would be a cycle). The DOM/UI callbacks it needs
// (refresh, change, fieldStatus, layoutRows, render) are injected once by im_artist.js through
// setArtistUi(); until then the hooks are no-ops so importing this module is side-effect free.
import { api } from "../../../scripts/api.js";
import { fcReviewToast, fcQueueFixedSeeds, imWidget, llmCfgOf, llmNodeOf, writerPromptConfig } from "../im_common.js";
import { addAsset, mergeResponse, revision } from "./im_storyboard_state.js";
import {
  autoAttachAssetToScenes, gridCounts, itemById, pickedIndex, readPlan, requestSize,
  sceneImagePrompt, settingsOf, slotSignature, writerNodeOf, writePlan,
} from "./im_artist_state.js";

// UI callbacks provided by im_artist.js (the DOM owner). No-ops until setArtistUi() runs.
let UI = { refresh() {}, change() {}, fieldStatus() {}, layoutRows() {}, render() {} };
export function setArtistUi(hooks) { UI = hooks; }

export function writerConfig(node) {
  const sm = llmNodeOf(settingsOf(node));
  if (!sm) throw new Error("Connect the LLM node to Settings LLM before generating text");
  const cfg = llmCfgOf(sm);
  if (!cfg) throw new Error("LLM: the endpoint is empty");
  return { ...cfg, ...writerPromptConfig(writerNodeOf(node)) };
}

export async function regenerateText(node, id, key = "look", k = 0) {
  const target = `${id}:${key}:${k}`;
  if (node._ima.busy?.has(target)) return;
  (node._ima.busy ||= new Set()).add(target);
  UI.fieldStatus(node, target, "Generating text…");
  try {
    const w = writerNodeOf(node), p = readPlan(w), base = revision(p), snapshot = structuredClone(p);
    const item = itemById(snapshot, id); if (!item) return;
    const asset = key === "look", variantId = asset ? "" : `${id}-${key === "prompt_variants" ? "p" : "a"}${k + 1}`;
    // Explicit same-field regeneration is consent to replace even a manually locked field.
    if (!asset) { item[key] ||= []; item[key][k] ||= { id:variantId, text:"" }; item[key][k].locked = false; }
    const s = settingsOf(node), value = name => imWidget(s, name)?.value;
    const r = await api.fetchApi("/infinite_movie/writer/stage", { method:"POST", timeoutMs:null,
      body:JSON.stringify({ stage:asset ? "cast" : key === "prompt_variants" ? "image_prompts" : "action_prompts",
        plan:snapshot, only:id, variant_id:variantId, llm:writerConfig(node),
        counts:{ image_prompt_count:1, director_prompt_count:1, aspect:value("aspect"), long_side:value("long_side") } }) });
    const d = await r.json(); if (!r.ok || d.error) throw new Error(d.error || `HTTP ${r.status}`);
    const answer = typeof d.plan === "string" ? JSON.parse(d.plan) : d.plan;
    const current = readPlan(w);
    if (current.project_key !== p.project_key || revision(current) !== base || answer?.project_key !== p.project_key) throw new Error("Stale text result; current edits kept. Retry.");
    // Take exactly the requested field; a cast stage can also rename an entry, which this button must not do.
    const next = structuredClone(current), out = itemById(next,id), source = itemById(answer,id);
    if (asset) { if (!source?.look) throw new Error("Writer returned no asset prompt"); out.look = source.look; }
    else {
      const result = source?.[key]?.find(v => v.id === variantId) || source?.[key]?.[k];
      if (!result?.text) throw new Error("Writer returned no targeted text");
      out[key] ||= []; out[key][k] = { ...result, locked:itemById(current,id)?.[key]?.[k]?.locked || false };
      if (key === "prompt_variants" && Number(out.prompt_pick || 0) === k) { out.edit = result.text; out.images_stale = true; }
      if (key === "action_variants" && Number(out.action_pick || 0) === k) out.transition = result.text;
    }
    writePlan(w, mergeResponse(current,next,base)); UI.fieldStatus(node,target,""); UI.refresh(node);
  } catch (e) { UI.fieldStatus(node,target,`${e.message || e}`); }
  finally { node._ima.busy.delete(target); }
}

export function pendingTargets(node,p) {
  const out=[],counts=gridCounts(node,p.scenes);
  for(const item of [...(p.cast || []),...p.scenes]) {
    if(item.accepted===false)continue;
    const scene=p.scenes.includes(item),prompt=scene?sceneImagePrompt(p,item,p.scenes.indexOf(item)):String(item.look || "").trim();
    if(!prompt || (item.refs || []).some(id=>{const r=itemById(p,id);return !r?.variants?.[pickedIndex(r)]?.file;}))continue;
    for(let k=0;k<(scene?counts.images:Math.max(1,item.variants?.length || 0));k++)if(!item.variants?.[k]?.file)out.push([item.id,k]);
  }
  return out;
}

export async function requestImages(node, targets, op = "t2i", instruction = null) {
  const w = writerNodeOf(node), p = readPlan(w); if (!p) return;
  if ((p.pending_requests || []).length) throw new Error("An image request is active; wait for completion before starting another");
  const requests = targets.map(([id,k]) => {
    const it = itemById(p,id); if (!it || it.accepted === false) throw new Error("Keep the proposed asset before generating");
    const prompt = instruction ?? (id.startsWith("c") ? String(it.look || "").trim() : sceneImagePrompt(p,it,p.scenes.indexOf(it)));
    if (!prompt) throw new Error(`${id}: enter a prompt first`);
    it.variants ||= []; while (it.variants.length <= k) it.variants.push({ file:"", seed:0 });
    it.variants[k].id ||= `${id}-i${k+1}`;
    const refs = [...(it.refs || [])], base = op === "t2i" ? "" : it.variants[k].file || "";
    const [width,height]=requestSize(node,it);
    if (op !== "t2i" && !base) throw new Error("This action needs a successful base image");
    for (const rid of refs) { const ref = itemById(p,rid); if (!ref?.variants?.[pickedIndex(ref)]?.file) throw new Error(`Reference ${rid} has no successful image`); }
    return { request_id:`rid-${crypto.randomUUID().replace(/-/g,"").slice(0,12)}`, item_id:id, variant_id:it.variants[k].id,
      op,prompt,seed:Math.floor(Math.random()*2000000000)+1,refs,base_file:base,width,height,source_sig:slotSignature(p,id,k,node),
      reference_versions:refs.map(id => { const r = itemById(p,id); return {id,file:r.variants[pickedIndex(r)].file}; }),
      project_key:p.project_key, base_revision:revision(p)+1, status:"generating", previous:structuredClone(it.variants[k]) };
  });
  if (!requests.length) return;
  node._ima.started ||= new Set();for(const r of requests)node._ima.started.add(r.request_id);
  p.pending_requests = requests; writePlan(w,p); UI.render(node);
  try { const result = await fcQueueFixedSeeds([String(node.id)]); if (result === false) throw new Error("Queue declined the request"); }
  catch (e) { failRequests(node,e.message || String(e)); }
}

export function failRequests(node,error,promptId = null) {
  UI.change(node,p => {
    const pending = p.pending_requests || [], failed = pending.filter(r => !promptId || !r.prompt_id || r.prompt_id === promptId);
    (p.artist_requests ||= []).push(...failed.map(r => ({...r,status:"error",error})));
    p.pending_requests = pending.filter(r => !failed.includes(r));
  });
}

export function undoImage(node,id,k) {
  UI.change(node,p => { const v = itemById(p,id)?.variants?.[k]; if (v?.history?.length) { const previous = v.history.pop(); Object.assign(v,previous); } });
}

export function acceptCompletion(node,data) {
  const w = writerNodeOf(node), p = w && readPlan(w); if (!p || data.project_key !== p.project_key) return;
  const request = (p.pending_requests || []).find(r => r.request_id === data.request_id && r.item_id === data.item_id && r.variant_id === data.variant_id && r.source_sig === data.source_sig);
  if (!request || !data.file || /[\\/]/.test(data.file)) return;
  const it = itemById(p,data.item_id), k = it?.variants?.findIndex(v => v.id === data.variant_id);
  if (k == null || k < 0) return;
  // Sibling successes may advance revision. The immutable source signature guards this exact field.
  if (slotSignature(p,it.id,k,node) !== request.source_sig) {
    request.status = "stale"; request.error = "Stale image result; current content kept";
  } else {
    const old = it.variants[k], history = [...(old.history || [])];
    if (old.file) { const {history:_,...prior} = old; history.push(prior); }
    it.variants[k] = {...old,file:data.file,seed:data.seed,status:"done",history};
    autoAttachAssetToScenes(p, it.id);
    it.images_stale = false; request.status = "done";
  }
  (p.artist_requests ||= []).push(request); p.pending_requests = p.pending_requests.filter(r => r !== request);
  writePlan(w,mergeResponse(p,p,revision(p))); UI.refresh(node);
}

export async function recoverRequests(node) {
  const w=writerNodeOf(node),p=w&&readPlan(w),pending=(p?.pending_requests || []).filter(r=>!node._ima.started?.has(r.request_id));
  if(!pending.length || node._ima.recovering)return;
  node._ima.recovering=true;
  try {
    const response=await api.fetchApi('/history?max_items=100');if(!response.ok)throw new Error(`History HTTP ${response.status}`);
    const history=await response.json();
    for(const job of Object.values(history))for(const output of Object.values(job.outputs || {}))for(const data of output.sbgen || [])acceptCompletion(node,data);
    const queueResponse=await api.fetchApi('/queue');if(!queueResponse.ok)throw new Error(`Queue HTTP ${queueResponse.status}`);
    const queue=JSON.stringify(await queueResponse.json());
    UI.change(node,current=>{
      const retained=[];
      for(const r of current.pending_requests || []) {
        if(!pending.some(p=>p.request_id===r.request_id)||queue.includes(r.request_id)){retained.push(r);continue;}
        (current.artist_requests ||= []).push({...r,status:'error',error:'Interrupted request; previous image retained. Retry.'});
      }
      current.pending_requests=retained;
    },false);UI.refresh(node);
  } catch(e) {UI.fieldStatus(node,'assets',`Cannot reconcile interrupted image requests: ${e.message}`);}
  finally {node._ima.recovering=false;}
}

export function chooseImages(node,id = null) {
  const input = document.createElement("input"); input.type = "file"; input.accept = "image/*"; input.multiple = !id;
  input.onchange = async () => { const files = [...input.files]; input.value = ""; await uploadFiles(node,files,id); };
  input.click();
}

export async function uploadFiles(node,files,id = null) {
  const target = id || "assets";
  if (!files.length) return;
  if (id && files.length !== 1) { UI.fieldStatus(node,target,"Drop one image here; use Scene Assets for multiple files"); return; }
  if (files.some(f => !["image/png","image/jpeg","image/webp"].includes(f.type))) { UI.fieldStatus(node,target,"Choose PNG, JPEG or WebP images"); return; }
  for (const file of files) {
    const w = writerNodeOf(node); let p = readPlan(w); if (!p) return;
    let aid = id;
    if (!aid) { p = addAsset(p,file.name.replace(/\.[^.]+$/,""),"character",""); aid = p.cast.at(-1).id; writePlan(w,p); }
    const project = p.project_key, base = revision(p);
    UI.fieldStatus(node,aid,"Uploading…");
    try {
      const form = new FormData(); form.append("project_key",project); form.append("asset_id",aid); form.append("image",file,file.name);
      const r = await api.fetchApi("/infinite_movie/artist/asset/upload",{method:"POST",body:form});
      const d = await r.json(); if (!r.ok || d.error || !d.file) throw new Error(d.error || `Upload HTTP ${r.status}`);
      const current = readPlan(w);
      if (current.project_key !== project || revision(current) !== base) throw new Error("Stale upload; current edits kept. Retry.");
      const c = itemById(current,aid); if (!c) throw new Error("Asset was removed");
      c.variants ||= []; const k = pickedIndex(c), old = c.variants[k];
      c.variants[k] = {id:`${aid}-i${k+1}`,file:d.file,seed:0,source:"upload",width:d.width,height:d.height,history:old?.file ? [...(old.history || []),{...old,history:undefined}] : []};
      autoAttachAssetToScenes(current, aid);
      writePlan(w,current); UI.fieldStatus(node,aid,""); UI.refresh(node);
    } catch(e) { UI.fieldStatus(node,aid,e.message || String(e)); UI.refresh(node); }
  }
}

export function fileDrop(node,zone,id = null) {
  const external = e => [...(e.dataTransfer?.types || [])].includes("Files");
  zone.addEventListener("dragover",e => { if (external(e)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "copy"; } });
  zone.addEventListener("drop",e => { if (!external(e)) return; e.preventDefault(); e.stopPropagation(); uploadFiles(node,[...e.dataTransfer.files],id); });
}

export async function doSaveAs(plan, file) {
  try {
    // The native save dialog may stay open for up to an hour; disable the
    // 60 s fetchApi header timeout so the request is not aborted while it is open.
    const r = await api.fetchApi("/infinite_movie/artist/save_as", {
      method: "POST",
      timeoutMs: null,
      body: JSON.stringify({ title: String(plan.title || ""), project_key:plan.project_key, file, suggested_name: file }),
    });
    const d = r.ok ? await r.json() : await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
    if (d.cancelled) return;
    if (!r.ok || d.error || d.ok === false) {
      const msg = d.local === false ? "Save As requires the local Windows ComfyUI session" : (d.error || `HTTP ${r.status}`);
      fcReviewToast(`Save As: ${msg}`, "#d93025");
      return;
    }
    fcReviewToast(`Saved image: ${d.path}`);
  } catch (e) {
    fcReviewToast(`Save As: ${e}`, "#d93025");
  }
}

export async function doExport(node) {
  const w = writerNodeOf(node);
  const plan = w && readPlan(w);
  if (!plan) { fcReviewToast("No plan - run the Writer first", "#e68929"); return; }
  const s = settingsOf(node);
  const folder = s ? (imWidget(s, "output_folder")?.value || "") : "";
  try {
    const r = await api.fetchApi("/infinite_movie/artist/export", { method: "POST", body: JSON.stringify({ plan, folder, project_key:plan.project_key }) });
    const d = r.ok ? await r.json() : { error: `HTTP ${r.status}` };
    if (d.error) fcReviewToast(`Export: ${d.error}`, "#d93025");
    else fcReviewToast(`Exported: ${d.folder}`);
  } catch (e) {
    fcReviewToast(`Export: ${e}`, "#d93025");
  }
}
