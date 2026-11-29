import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { IM_REGEN, addRegenerateButton, fcReviewToast, llmNodeOf, wrapQueue } from "./im_common.js";
import { IM_ROLE_COLORS } from "./im_film.js";
app.registerExtension({
  name: "InfiniteMovie.GpuPreflight",
  setup() {
    wrapQueue();
  },
});

app.registerExtension({
  name: "InfiniteMovie.AutoPromptRegenerate",
  nodeCreated(node) {
    if (node.comfyClass === "InfiniteMovieAutoPrompt") addRegenerateButton(node);
  },
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "InfiniteMovieAutoPrompt") return;
    const origExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      origExecuted?.apply(this, arguments);
      const text = Array.isArray(message?.text) ? message.text.join("") : message?.text;
      const pw = this.widgets?.find((w) => w.name === "prompt");
      if (pw && typeof text === "string" && text.trim() && text !== pw.value) {
        this._fcRegenWrote = text;   // keep prompt_hint (result, not user)
        this.properties = this.properties || {};
        this.properties.im_last_generated = text;
        pw.value = text;
        pw.callback?.(pw.value);
      }
      if (this._fcRegenBtn) this._fcRegenBtn.name = IM_REGEN;
      this.setDirtyCanvas?.(true, true);
    };
  },
});

// Settings: everything always open (user 2026-11-03: „settings always open, no all settings button“).
// Size = aspect + long_side (rounded to 32, like settings_nodes.resolve_size); the result is shown
// in the label of long_side („long_side → 768×960“).
export function imToggleWidget(w, show) {
  if (!w) return;
  if (w._imOrigComputeSize === undefined) w._imOrigComputeSize = w.computeSize ?? null;
  w.hidden = !show;
  if (show) {
    if (w._imOrigComputeSize) w.computeSize = w._imOrigComputeSize;
    else delete w.computeSize;
    delete w.computedHeight;
  } else {
    w.computeSize = () => [0, -4];
    w.computedHeight = 0;
  }
}

export function imResolveSize(aspect, longSide) {
  const m = /^(\d+):(\d+)/.exec(String(aspect ?? "")) || [0, 4, 5];   // old/invalid value -> 4:5
  const rw = +m[1], rh = +m[2];
  const r32 = (v) => Math.max(32, Math.round(v / 32) * 32);
  const long = r32(longSide || 960);
  return rw >= rh ? [long, r32(long * rh / rw)] : [r32(long * rw / rh), long];
}

function imSettingsSizeLabel(node) {
  const a = node.widgets?.find((w) => w.name === "aspect");
  const l = node.widgets?.find((w) => w.name === "long_side");
  if (!a || !l) return;
  // 69: "from images" – the ratio comes from the director's first image, no calculation here.
  if (a.value === "from images") {
    l.label = "long_side → from image 1";
    node.setDirtyCanvas?.(true, true);
    return;
  }
  const [w, h] = imResolveSize(a.value, l.value);
  l.label = `long_side → ${w}×${h}`;
  node.setDirtyCanvas?.(true, true);
}

app.registerExtension({
  name: "InfiniteMovie.SettingsSize",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieSettings") return;
    for (const name of ["aspect", "long_side"]) {
      const w = node.widgets?.find((x) => x.name === name);
      if (!w || w._imSizeHooked) continue;
      w._imSizeHooked = true;
      const prevCb = w.callback;
      w.callback = function (...a) {
        const r = prevCb?.apply(this, a);
        imSettingsSizeLabel(node);
        return r;
      };
    }
    const prevConf = node.onConfigure;
    node.onConfigure = function (...args) {
      const r = prevConf?.apply(this, args);
      setTimeout(() => imSettingsSizeLabel(node), 0);
      return r;
    };
    setTimeout(() => imSettingsSizeLabel(node), 0);
  },
});

// 63 (2026-11-03): Settings › output_folder – the "📂 Choose folder" button opens a
// native folder dialog on the ComfyUI machine (POST /infinite_movie/choose_folder)
// and enters the path into the output_folder field. Assemble writes the finished
// film to <output_folder>/<save_name>.mp4 then.
// The button widget is NOT serialized (serialize=false, model: the Regenerate button
// in addRegenerateButton), so the positional widgets_values stay the same length.
app.registerExtension({
  name: "InfiniteMovie.SettingsChooseFolder",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieSettings") return;
    // Guard: recreate the button after a configure() (workflow load), but not twice.
    if (node.widgets?.some((x) => x.name === "📂 Choose folder")) return;
    const w = node.widgets?.find((x) => x.name === "output_folder");
    if (!w) return;
    const btn = node.addWidget("button", "📂 Choose folder", null, async () => {
      // user 2026-11-15: the normal Windows folder dialog (like Preview Image MM), no folder browser in the page
      let d;
      try {
        d = await (await api.fetchApi("/infinite_movie/folder_dialog", { method: "POST", body: JSON.stringify({ path: String(w.value ?? "") }) })).json();
      } catch (e) { d = { ok: false, message: String(e) }; }
      if (d.local === false) { fcReviewToast("Folder dialog only on the ComfyUI computer - type the path into output_folder", "#e68929"); return; }
      if (!d.ok) { fcReviewToast(`Folder dialog failed: ${d.message || "?"}`, "#d93025"); return; }
      const path = d.path;
      if (path) {
        w.value = path;
        w.callback?.(w.value);
        node.setDirtyCanvas(true, true);
      }
    });
    btn.serialize = false;
    btn.tooltip = "Open a native folder picker on the ComfyUI machine and store the path in output_folder. " +
      "Even Motion writes the finished film to <output_folder>/<save_name>.mp4. Empty = next to the shots.";
  },
});

app.registerExtension({
  name: "InfiniteMovie.RoleColors",
  nodeCreated(node) {
    const c = IM_ROLE_COLORS[node.comfyClass];
    if (!c || node.color) return;
    node.color = c[0];
    node.bgcolor = c[1];
  },
});

// 93 (user 2026-11-09): update hint on the director. The server compares the pyproject version with the newest
// released registry version (version_check.py, 6-h cache). Only a hint – updating happens via the manager.
let imVersionP = null;
const imVersion = () => (imVersionP ??= api.fetchApi("/infinite_movie/version")
  .then((r) => (r.ok ? r.json() : null)).catch(() => null));
app.registerExtension({
  name: "InfiniteMovie.UpdateHint",
  nodeCreated(node) {
    if (node.comfyClass !== "InfiniteMovieRender") return;
    imVersion().then((v) => {
      if (!v?.update || node.widgets?.some((w) => w.name === "im_update")) return;
      const w = node.addWidget("button", "im_update", null, () => fcReviewToast(
        "Update: ComfyUI-Manager → Custom Nodes Manager → search “Infinite Movie” → Update, then restart ComfyUI.", "#2a6"),
        { serialize: false });
      w.serialize = false;
      w.label = `⬆ Update ${v.latest} available (installed ${v.installed})`;
      w.color = "#2a6";
      node.setSize([node.size[0], Math.max(node.size[1], node.computeSize()[1])]);
      node.setDirtyCanvas?.(true, true);
    });
  },
});

// 213: the old Story Mode node split into LLM (connection) + Story Prompts (the prompt part).
// LLM node: check connection + provider fill + the plan result box (the film chain's plan lands here).
app.registerExtension({
  name: "InfiniteMovie.LLMNode",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "InfiniteMovieLLM") return;
    const onCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function (...a) {
      const r = onCreated?.apply(this, a);
      // 2026-11-11 (user: "the model could be shown"): after the check, an empty model field says which one answers
      const CHECK = "🔌 Check connection";
      if (!this.widgets?.find((w) => w.name === CHECK)) {
        const cb = this.addWidget("button", CHECK, null, async () => {
          const val = (k) => String(this.widgets?.find((x) => x.name === k)?.value ?? "");
          cb.label = "⏳ checking ...";
          this.setDirtyCanvas?.(true, true);
          let res;
          try {
            const r = await api.fetchApi("/infinite_movie/llm_check", { method: "POST",
              body: JSON.stringify({ endpoint: val("endpoint"), model: val("model"), api_key_env: val("api_key_env") }) });
            res = await r.json();
          } catch (e) { res = { ok: false, message: String(e) }; }
          cb.label = `${res.ok ? "🟢" : "🔴"} ${res.message}`;
          cb.tooltip = res.message;
          // 217: keep the found model on the node - the Load button uses it when the model field is empty.
          // The endpoint is stored with it: a model found on another server is never loaded here.
          if (res.ok && res.model) {
            this.properties = this.properties || {};
            this.properties.im_check_model = res.model;
            this.properties.im_check_endpoint = val("endpoint");
          }
          const mw = this.widgets?.find((x) => x.name === "model");
          if (mw) mw.label = res.ok && res.model && !val("model") ? `model (auto: ${res.model})` : undefined;
          this.setDirtyCanvas?.(true, true);
        });
        cb.serialize = false;
        cb.options = { ...(cb.options || {}), serialize: false };
        cb.tooltip = "Asks the server once for its models. Green = reachable (shows the model that will answer).";
      }
      // 217: unload/load act at once on the endpoint (no queue, no POST /prompt). The result shows on the
      // button for a few seconds (full model list in the tooltip), then the button gets its name back.
      const llmButton = (name, tooltip, busy, action, pickModel) => {
        if (this.widgets?.find((w) => w.name === name)) return;
        const b = this.addWidget("button", name, null, async () => {
          if (b._imBusy) return;
          const val = (k) => String(this.widgets?.find((x) => x.name === k)?.value ?? "");
          const show = (label, tip) => {
            clearTimeout(b._imReset);
            b.label = label;
            b.tooltip = tip;
            this.setDirtyCanvas?.(true, true);
            b._imReset = setTimeout(() => { b.label = name; b.tooltip = tooltip; this.setDirtyCanvas?.(true, true); }, 6000);
          };
          const model = pickModel(val);
          if (model === null) { show("🔴 set model or run Check first", tooltip); return; }
          clearTimeout(b._imReset);
          b._imBusy = true;
          b.label = busy;
          this.setDirtyCanvas?.(true, true);
          let res;
          try {
            const r = await api.fetchApi("/infinite_movie/llm_control", { method: "POST",
              body: JSON.stringify({ endpoint: val("endpoint"), model, action }) });
            res = await r.json();
          } catch (e) { res = { ok: false, message: String(e) }; }
          b._imBusy = false;
          show(`${res.ok ? "🟢" : "🔴"} ${res.message}`, res.status || res.message);
        });
        b.serialize = false;
        b.options = { ...(b.options || {}), serialize: false };
        b.tooltip = tooltip;
      };
      llmButton("⏏ Unload model", "Frees the LLM's VRAM now (llama.cpp router or Ollama). Empty model = all loaded models.",
        "⏳ unloading ...", "unload", (val) => val("model"));
      llmButton("▶ Load model", "Loads the model now (model field, else the one Check found on this endpoint).",
        "⏳ loading ...", "load", (val) => {
          if (val("model")) return val("model");
          const p = this.properties || {};
          return p.im_check_model && p.im_check_endpoint === val("endpoint") ? String(p.im_check_model) : null;
        });
      // 2026-11-11 (user: "can't see the result of the plan"): plan shown read-only (selectable, copyable) at the
      // bottom; kept in properties.im_plan so it survives a reload. Filled by the event infinite_movie.storyboard.
      if (!this.widgets?.find((w) => w.name === "im_plan")) {
        const lbl = this.addCustomWidget({
          name: "im_label_plan", type: "im_label", value: null, serialize: false, options: { serialize: false },
          computeSize: () => [0, 22],
          draw(ctx, _n, _w, y) {
            ctx.save(); ctx.fillStyle = "#e8e8e8"; ctx.font = "bold 13px Arial";
            ctx.fillText("④ Last answer", 14, y + 16); ctx.restore();
          },
          mouse() { return false; },
        });
        const ta = document.createElement("textarea");
        ta.readOnly = true;
        ta.placeholder = "The model's last answer appears here.";
        ta.style.cssText = "width:100%;height:100%;resize:none;box-sizing:border-box;font:11px monospace;" +
          "background:#1a1a1a;color:#ddd;border:1px solid #444;border-radius:4px;padding:4px;";
        ta.value = this.properties?.im_plan || "";
        this._imPlanEl = ta;
        this.addDOMWidget("im_plan", "textarea", ta, { serialize: false, getMinHeight: () => 72,
          getValue: () => ta.value, setValue: () => {} }).serialize = false;
        void lbl;
      }
      // provider fills endpoint / model / api_key_env (table from llm_nodes.PROVIDERS), only on a user change
      const pw = this.widgets?.find((w) => w.name === "provider");
      if (pw && !pw._imWrapped) {
        pw._imWrapped = true;
        const cb = pw.callback;
        pw.callback = async (v, ...rest) => {
          const out = cb?.call(pw, v, ...rest);
          try {
            const table = await (await api.fetchApi("/infinite_movie/llm_providers")).json();
            const p = table?.[pw.value];
            if (p) for (const k of ["endpoint", "model", "api_key_env"]) {
              const w = this.widgets?.find((x) => x.name === k);
              if (w) w.value = p[k] ?? "";
            }
            this.setDirtyCanvas?.(true, true);
          } catch (e) { console.warn("[InfiniteMovie] llm_providers", e); }
          return out;
        };
      }
      this.setSize?.([this.size[0], Math.max(this.size[1], this.computeSize()[1])]);
      return r;
    };
  },
});

// 2026-11-11 (user: "make the prompt prompt editable, add a restore button", 213: the prompt part of the
// split Story Mode node): the three prompts are plain editable text widgets; the button puts the defaults
// from the node definition back.
app.registerExtension({
  name: "InfiniteMovie.StoryPromptsRestore",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "InfiniteMovieStoryPrompts") return;
    const req = nodeData.input?.required || {};
    const defaults = {};
    for (const k of ["storyboard_instruction", "instruction"]) defaults[k] = req[k]?.[1]?.default ?? "";
    const onCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function (...a) {
      const r = onCreated?.apply(this, a);
      if (!this.widgets?.find((w) => w.name === "↺ Restore default prompts")) {
        const b = this.addWidget("button", "↺ Restore default prompts", null, () => {
          for (const [k, v] of Object.entries(defaults)) {
            const w = this.widgets?.find((x) => x.name === k);
            if (w) { w.value = v; w.callback?.(v); }
          }
          this.setDirtyCanvas?.(true, true);
        });
        b.serialize = false;
        b.options = { ...(b.options || {}), serialize: false };   // not into the API prompt either
        b.tooltip = "Puts the original storyboard and shot instructions back.";
      }
      // 2026-11-11 (user: "the prompts have no label - can the user read minds?"): a heading above each text box.
      // serialize:false -> skipped when saving/loading widgets_values, so the order of the values is unchanged.
      const LABELS = {
        story: "① Story – red thread of your film (optional)",
        storyboard_instruction: "② Plan – the LLM reads ALL images, plans the film",
        instruction: "③ Shot – the LLM writes each shot from its 2 images",
      };
      for (const [target, text] of Object.entries(LABELS)) {
        const name = `im_label_${target}`;
        if (this.widgets?.find((w) => w.name === name)) continue;
        const lw = this.addCustomWidget({
          name, type: "im_label", value: null, serialize: false, options: { serialize: false },
          computeSize: () => [0, 22],
          draw(ctx, _node, _w, y) {
            ctx.save();
            ctx.fillStyle = "#e8e8e8";
            ctx.font = "bold 13px Arial";
            ctx.fillText(text, 14, y + 16);
            ctx.restore();
          },
          mouse() { return false; },
        });
        const i = this.widgets.indexOf(lw);
        const t = this.widgets.findIndex((w) => w.name === target);
        if (i >= 0 && t >= 0) { this.widgets.splice(i, 1); this.widgets.splice(t, 0, lw); }
      }
      this.setSize?.([this.size[0], Math.max(this.size[1], this.computeSize()[1])]);
      return r;
    };
  },
});

// Server warnings (media.warn_ui, e.g. the images output cached on disk because RAM is short): amber toast, 10 s
api.addEventListener("infinite_movie.warning", (e) => {
  const text = String(e.detail?.text || "");
  if (text) fcReviewToast("⚠ " + text, "#9a6700", 10000);
});

// 2026-11-11 (213: the split Story Mode node): the plan from the server -> every LLM node
// (text box ④ + properties, saved with the workflow)
api.addEventListener("infinite_movie.storyboard", (e) => {
  const text = String(e.detail?.text || "") + (e.detail?.cached ? "\n\n(from cache - same images, story and instruction)" : "");
  for (const n of app.graph?._nodes || []) {
    if (n.comfyClass !== "InfiniteMovieLLM") continue;
    n.properties = n.properties || {};
    n.properties.im_plan = text;
    if (n._imPlanEl) n._imPlanEl.value = text;
    n.setDirtyCanvas?.(true, true);
  }
});
app.registerExtension({
  name: "InfiniteMovie.LLMPlanRestore",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "InfiniteMovieLLM") return;
    const onCfg = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function (...a) {
      const r = onCfg?.apply(this, a);
      if (this._imPlanEl) this._imPlanEl.value = this.properties?.im_plan || "";
      return r;
    };
  },
});

// 2026-11-11 (213: the split Story Mode node): Settings – while the LLM node is plugged into "LLM", prompt_model is greyed out.
app.registerExtension({
  name: "InfiniteMovie.SettingsLLMSocket",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== "InfiniteMovieSettings") return;
    const sync = (node) => {
      const w = node.widgets?.find((x) => x.name === "prompt_model");
      if (!w) return;
      const on = !!llmNodeOf(node);   // plugged in and not bypassed/muted
      if (w.disabled === on && node._imLLMOn === on) return;
      node._imLLMOn = on;
      w.disabled = on;
      w.label = on ? "prompt_model → LLM" : undefined;
      node.setDirtyCanvas?.(true, true);
    };
    const onConn = nodeType.prototype.onConnectionsChange;
    nodeType.prototype.onConnectionsChange = function (...a) {
      const r = onConn?.apply(this, a);
      sync(this);
      return r;
    };
    const onCfg = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function (...a) {
      const r = onCfg?.apply(this, a);
      setTimeout(() => sync(this), 0);
      return r;
    };
    // bypassing Story Mode changes no connection -> also check while drawing (cheap, returns early)
    const onDraw = nodeType.prototype.onDrawForeground;
    nodeType.prototype.onDrawForeground = function (...a) {
      const r = onDraw?.apply(this, a);
      sync(this);
      return r;
    };
  },
});
