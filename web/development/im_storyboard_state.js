// The storyboard plan state (213-P1) - pure functions, no DOM, no ComfyUI.
// Mirrors storyboard_plan.py one-to-one (same rules, camelCase names): the plan carries
// revision (every mutation +1), project_key (stable, independent of the title),
// scene_seq / asset_seq (monotonic ids, never reused), scene_archive (disabled scenes,
// restored front first) and per-scene variant_archive (variant slots trimmed by a count
// shrink, restored first by the next grow). Every function takes the plan and returns a
// NEW plan (structuredClone - the input is never mutated). mergeResponse /
// mergeSceneResponse protect the user's plan against stale LLM responses: a response is
// only applied when the plan it was computed on (baseRevision) still matches the
// current plan's revision.

export const SCENE_MIN = 1;
export const SCENE_MAX = 12;
export const SCENE_DEFAULT = 4;
export const VARIANT_MIN = 1;
export const VARIANT_MAX = 4;
export const DEFAULT_VARIANT_COUNTS = { image_prompt_count: 3, image_variant_count: 3, director_prompt_count: 2 };
// The variant kind -> [the scene list field, the pick field, the default count].
export const VARIANT_KINDS = {
  image_prompt: ["prompt_variants", "prompt_pick", DEFAULT_VARIANT_COUNTS.image_prompt_count],
  image: ["variants", "pick", DEFAULT_VARIANT_COUNTS.image_variant_count],
  action: ["action_variants", "action_pick", DEFAULT_VARIANT_COUNTS.director_prompt_count],
};
// The settings key that configures the count of each variant kind.
export const KIND_COUNT_KEY = { image_prompt: "image_prompt_count", image: "image_variant_count", action: "director_prompt_count" };

const asInt = (v, d = 0) => {
  if (typeof v === "string" && !/^[+-]?[0-9]+$/.test(v.trim())) return d;
  if (v === null || v === undefined || typeof v === "object") return d;
  return Number.isFinite(Number(v)) ? Math.trunc(Number(v)) : d;
};

export const revision = (plan) => asInt(plan?.revision);
export const projectKey = (plan) => String(plan?.project_key || "");

const bump = (plan) => { plan.revision = revision(plan) + 1; };

const sceneNums = (scenes) => {
  let max = 0;
  for (const s of scenes || []) {
    const m = /^s(\d+)$/.exec(String(s?.id || ""));
    if (m) max = Math.max(max, Number(m[1]));
  }
  return max;
};

const assetNums = (cast) => {
  let max = 0;
  for (const c of cast || []) {
    const m = /^c(\d+)$/.exec(String(c?.id || ""));
    if (m) max = Math.max(max, Number(m[1]));
  }
  return max;
};

// A new scene: the contract v1 empty scene (same shape as story_writer._empty_scene) plus
// the 213 state fields (draft_pick 0, empty variant_archive).
export const emptyScene = (sid) => ({
  id: sid, beat: "", shot: "", shot_auto: true, mood: "", intention: "",
  cast: [], subject: "", object: "", action: "", foreground: "", background: "",
  style: "", camera: { shot: "", angle: "", height: "", lens: "", movement: "" },
  state: {}, refs: [], edit: "", transition: "", image: "", image_src: "",
  variants: [], seed: 0, drafts: [], pick: 0, draft_pick: 0,
  prompt_variants: [], prompt_pick: 0, action_variants: [], action_pick: 0,
  images_stale: false, prompt_src: "", action_src: "", variant_archive: {},
});

export const clampSceneCount = (value, d = SCENE_DEFAULT) => Math.max(SCENE_MIN, Math.min(SCENE_MAX, asInt(value, d)));
export const clampVariantCount = (value, d) => Math.max(VARIANT_MIN, Math.min(VARIANT_MAX, asInt(value, d)));

export const newPlan = (story, n = SCENE_DEFAULT, style = "") => {
  const count = clampSceneCount(n);
  const plan = {
    version: 1, story: String(story || ""), style: String(style || ""), n: count, cast: [],
    scenes: Array.from({ length: count }, (_, k) => emptyScene(`s${k + 1}`)),
    revision: 1, project_key: crypto.randomUUID().replace(/-/g, "").slice(0, 12),
    scene_seq: count, asset_seq: 0, scene_archive: [],
  };
  return plan;
};

export const nextSceneId = (plan) => `s${asInt(plan?.scene_seq, sceneNums(plan?.scenes)) + 1}`;
export const nextAssetId = (plan) => `c${asInt(plan?.asset_seq, assetNums(plan?.cast)) + 1}`;

export const addScene = (plan, afterId = null) => {
  if (plan.scenes.length >= SCENE_MAX) throw new Error("scene count must stay within 1-12");
  const out = structuredClone(plan);
  out.scene_seq = Math.max(asInt(out.scene_seq), sceneNums(out.scenes));
  const scene = emptyScene(`s${out.scene_seq + 1}`);
  out.scene_seq += 1;
  if (afterId == null) {
    out.scenes.push(scene);
  } else {
    const idx = out.scenes.findIndex((s) => String(s?.id || "") === String(afterId));
    if (idx < 0) throw new Error(`scene id ${afterId} is not in the plan`);
    out.scenes.splice(idx + 1, 0, scene);
  }
  out.n = out.scenes.length;
  bump(out);
  return out;
};

export const removeScene = (plan, sceneId) => {
  if (plan.scenes.length <= SCENE_MIN) throw new Error("scene count must stay within 1-12");
  const out = structuredClone(plan);
  const idx = out.scenes.findIndex((s) => String(s?.id || "") === String(sceneId));
  if (idx < 0) throw new Error(`scene id ${sceneId} is not in the plan`);
  const scene = out.scenes.splice(idx, 1)[0];
  for (const s of out.scenes) {
    if (Array.isArray(s.refs)) s.refs = s.refs.filter((r) => String(r) !== String(sceneId));
    if (Array.isArray(s.cast)) s.cast = s.cast.filter((c) => String(c) !== String(sceneId));
  }
  (out.scene_archive ||= []).push(scene);
  out.n = out.scenes.length;
  bump(out);
  return out;
};

export const restoreScene = (plan, sceneId) => {
  if (plan.scenes.length >= SCENE_MAX) throw new Error("scene count must stay within 1-12");
  const out = structuredClone(plan);
  const archive = out.scene_archive || [];
  const idx = archive.findIndex((s) => String(s?.id || "") === String(sceneId));
  if (idx < 0) throw new Error(`scene id ${sceneId} is not in the plan's archive`);
  const scene = archive.splice(idx, 1)[0];
  out.scenes.push(scene);
  out.n = out.scenes.length;
  bump(out);
  return out;
};

export const setSceneCount = (plan, n) => {
  const count = clampSceneCount(n);
  const out = structuredClone(plan);
  out.scene_seq = Math.max(asInt(out.scene_seq), sceneNums(out.scenes));
  if (count < out.scenes.length) {
    out.scene_archive = [...out.scenes.splice(count), ...(out.scene_archive || [])];
  } else {
    const archive = out.scene_archive || [];
    while (out.scenes.length < count && archive.length) out.scenes.push(archive.shift());
    while (out.scenes.length < count) {
      out.scene_seq += 1;
      out.scenes.push(emptyScene(`s${out.scene_seq}`));
    }
  }
  out.n = out.scenes.length;
  bump(out);
  return out;
};

export const addAsset = (plan, name, kind = "", look = "") => {
  const out = structuredClone(plan);
  (out.cast ||= []);
  out.asset_seq = Math.max(asInt(out.asset_seq), assetNums(out.cast));
  const cid = `c${out.asset_seq + 1}`;
  out.asset_seq += 1;
  out.cast.push({
    id: cid, name: String(name || "").trim(), kind: String(kind || "").trim(),
    look: String(look || "").trim(), refs: [], variants: [], pick: 0,
    origin: "manual", accepted: true,
  });
  bump(out);
  return out;
};

export const acceptAsset = (plan, cid) => {
  const out = structuredClone(plan);
  const entry = out.cast?.find((c) => String(c?.id || "") === String(cid));
  if (!entry) throw new Error(`cast id ${cid} is not in the plan`);
  entry.accepted = true;
  bump(out);
  return out;
};

const emptySlot = (kind, sid, n) => {
  if (kind === "image") return { file: "", seed: 0 };
  const letter = kind === "image_prompt" ? "p" : "a";
  return { id: `${sid}-${letter}${n}`, text: "", locked: false, stale: false };
};

export const reconcileVariantSlots = (scene, kind, count) => {
  const [key, pickKey, d] = VARIANT_KINDS[kind];
  const c = clampVariantCount(count, d);
  const previous = (scene[key] || []).filter((v) => v && typeof v === "object");
  const archive = ((scene.variant_archive ||= {})[kind] ||= []);
  const combined = [...previous, ...archive];
  combined.forEach((v, i) => { v.id ??= `${scene.id || ""}-i${i + 1}`; });
  const pick = asInt(scene[pickKey]);
  const selected = previous[pick]?.id ?? null;
  const dormant = (scene.variant_selection ||= {});
  let pending = dormant[kind];
  if (pending && selected !== pending.fallback) { delete dormant[kind]; pending = null; }
  if (!pending && c < previous.length && pick >= c) {
    pending = dormant[kind] = { id: selected, fallback: previous[0].id };
  }
  while (combined.length < c) {
    const rec = emptySlot(kind, String(scene.id || ""), combined.length + 1);
    rec.id ??= `${scene.id || ""}-i${combined.length + 1}`;
    combined.push(rec);
  }
  const records = combined.slice(0, c);
  scene[key] = records;
  scene.variant_archive[kind] = combined.slice(c);
  const desired = pending ? pending.id : selected;
  const restored = records.findIndex((v) => v.id === desired);
  scene[pickKey] = restored >= 0 ? restored : (selected === null && pick >= 0 && pick < c ? pick : 0);
  if (pending && restored >= 0) delete dormant[kind];
  return records;
};

export const setVariantPick = (plan, sceneId, kind, pick) => {
  const [key, pickKey] = VARIANT_KINDS[kind];
  const out = structuredClone(plan);
  const scene = out.scenes?.find((s) => String(s.id) === String(sceneId));
  const index = asInt(pick, -1);
  if (!scene || index < 0 || index >= (scene[key] || []).length) throw new Error("the selected variant does not exist");
  scene[pickKey] = index;
  delete (scene.variant_selection ||= {})[kind];
  bump(out);
  return out;
};

export const setVariantCount = (plan, sceneId, kind, count) => {
  const spec = VARIANT_KINDS[kind];
  if (!spec) throw new Error(`unknown variant kind '${kind}' (image_prompt, image, action)`);
  const [key, pickKey, d] = spec;
  const c = clampVariantCount(count, d);
  const out = structuredClone(plan);
  const s = out.scenes?.find((x) => String(x?.id || "") === String(sceneId));
  if (!s) throw new Error(`scene id ${sceneId} is not in the plan`);
  reconcileVariantSlots(s, kind, c);
  bump(out);
  return out;
};

export const mergeResponse = (current, response, baseRevision) => {
  if (!current || typeof current !== "object" || Array.isArray(current)) throw new Error("the current plan is not a dict");
  if (!response || typeof response !== "object" || Array.isArray(response)) throw new Error("the response plan is not a dict");
  if (revision(current) !== asInt(baseRevision) || projectKey(current) !== projectKey(response)) return structuredClone(current);
  const out = structuredClone(response);
  out.project_key = projectKey(current);
  out.revision = revision(current) + 1;
  return out;
};

export const mergeSceneResponse = (current, response, baseRevision, sceneId) => {
  if (!current || typeof current !== "object" || Array.isArray(current)) throw new Error("the current plan is not a dict");
  if (!response || typeof response !== "object" || Array.isArray(response)) throw new Error("the response plan is not a dict");
  if (revision(current) !== asInt(baseRevision) || projectKey(current) !== projectKey(response)) return structuredClone(current);
  const out = structuredClone(current);
  const cur = out.scenes?.find((s) => String(s?.id || "") === String(sceneId));
  if (!cur) throw new Error(`scene id ${sceneId} is not in the plan`);
  const resp = (response.scenes || []).find((s) => String(s?.id || "") === String(sceneId));
  if (!resp) throw new Error(`scene id ${sceneId} is not in the response plan`);
  Object.keys(cur).forEach((k) => delete cur[k]);
  Object.assign(cur, structuredClone(resp));
  bump(out);
  return out;
};
