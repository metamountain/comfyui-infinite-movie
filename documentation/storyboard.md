# Storyboard (Writer · Artist)

[← README](../README.md)

**In development, off by default.** The Writer, Artist and image-engine nodes load only when ComfyUI starts
with the environment variable `IM_DEV=1`: add `set IM_DEV=1` above the `python` line of the launcher batch
file (e.g. `run_nvidia_gpu.bat`), or start with `IM_DEV=1 python main.py` on Linux/macOS. Without it the
nodes are not in the node menu and the example workflow shows them as missing.

## What it does

Turn a story into a film-ready storyboard. The **Writer** (an LLM) turns your story into a plan: scenes,
cast/assets and per-scene image + director prompts. The **Artist** renders the plan with the local image
engine (FLUX.2 Klein in the example workflow) into pickable image variants, and lets you add references,
re-render, zoom and upload. **Export** writes the picked images and their transition texts to a folder you
hand to the **Director** of `Infinite Movie.json`, which renders the film.

## How it works

```mermaid
flowchart LR
  story["story text (Writer node)"] --> writer["Writer: LLM stages beats, cast, fields, image prompts, director prompts"]
  writer --> plan["plan: scenes s1..sN, assets c1.., prompt + draft variants"]
  plan --> board["board: pick drafts, edit prompts, upload assets, attach references"]
  board --> render["Artist: one engine job per requested slot (t2i / edit / closer / wider)"]
  render --> engine["image engine (group 0 · Image Engine, auto-discovered)"]
  engine --> variants["image variants A-D per item"]
  variants --> export["📂 Export"]
  export --> folder["<output>/Infinite Movie/Storyboards/<title>/"]
  folder --> director["Director of Infinite Movie.json: 📂 Load images…"]
```

## Setup

Workflow file: `development/example_workflows/Infinite Movie - Storyboard.json`. It has four numbered groups:

| Group | Content |
|---|---|
| **0 · Image Engine** | The engine chain: `UNETLoader` + `CLIPLoader` (type `flux2`) + `VAELoader`, `CLIPTextEncode → ConditioningZeroOut → ReferenceMultiLatent` (the reference slots) + `EmptyFlux2LatentImage → KSampler` (4 steps, euler, cfg 1) `→ VAEDecode`. The Artist discovers it automatically. |
| **1 · Settings** | `Settings · Infinite Movie` (aspect `4:5 · portrait (Instagram)`, long side `960`, output folder, film name, 📦 Check models), `LLM Infinite` (the connection the Writer asks for the plan and the prompts) and `LLM Load/Unload` (runs on every queue, see below). |
| **2 · Writer** | `Infinite Storyboard · Writer`. |
| **3 · Artist** | `Infinite Storyboard · Artist` — connect the Writer's `plan` and `sync` outputs to it. |

Models (file → folder under `ComfyUI/models/`):

| File | Folder | Used by |
|---|---|---|
| `flux-2-klein-9b.safetensors` | `diffusion_models/` | UNETLoader — the image engine |
| `qwen_3_8b_fp8mixed.safetensors` | `text_encoders/` | CLIPLoader (type `flux2`) — text encoder |
| `flux2-vae.safetensors` | `vae/` | VAELoader |
| your `prompt_model`, e.g. `qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors` (optional) | `text_encoders/` | Settings fallback: writes the prompts itself when no LLM server is connected |

The LLM runs on a server, not in ComfyUI: the example points `LLM Infinite` at a local llama.cpp/vLLM server (`http://127.0.0.1:8080/v1`).
`LLM Load/Unload` runs on every queue: with `action = status` (as in the example) it only reports which models the server holds;
`load` / `unload` / `unload all` actually load or unload them, e.g. to free the GPU for the image engine.

## Writer

Node `Infinite Storyboard · Writer` (menu `Infinite Movie/0 Setup`). Visible widgets: **title**, **story**,
**scenes** (1–12, default 4), **style**; hidden widgets keep the **plan**, the story **batch** and the
prompt-file selection, so the plan and all story branches are saved with the workflow. Its `settings` input
carries the LLM connection (from an `LLM Infinite` node in group 1, or the Settings `prompt_model` fallback);
its outputs are `plan` (top) and `sync`, both wired to the Artist.

Story input: type the story into the `story` widget, or use the story panel — a short premise in **1 · RAW STORY**,
**✎ Refine story** (→ **↻ Refine story**) expands it into **2 · REFINED STORY** (also copied to the `story` widget), then
**✎ Write prompts** generates scenes, cast, image and director prompts from that story (or the premise directly).

Toolbar:

| Control | Effect |
|---|---|
| **✎ Write scenes** (label switches to **↻ Rewrite scenes** once the plan has beats) | the full LLM pipeline: beats → cast → fields → image prompts → director prompts, one prompt per scene each |
| **✎ Images** | rewrite only the image prompts of every scene |
| **✎ Director** | rewrite only the director (action) prompts of every scene, including the last one |
| prompt-file select | lists `development/prompts/*.txt`; with one picked, Write scenes writes the shot list from that file instead of beats/cast/fields |
| scenes **−/value/+** | scene count 1–12; added scenes get fresh ids (`sN+1`), removed/archived ids are never reused |

Per scene the board shows draft variants A–D (click a draft to pick it — picking a draft only changes the
scene's text fields, never the picked images or references) and per prompt variant buttons **Regenerate** /
**Edit** / **Lock** / **Select**. The plan (scene ids `s1..sN`, asset ids `c1..cN`, prompts, drafts, refs)
is validated before every step (`check_plan`); the Writer node itself makes no LLM call when you queue —
only the board buttons run the LLM stages.

## Artist

Node `Infinite Storyboard · Artist` (menu `Infinite Movie/1 Story`): inputs `plan`, `sync`, `settings`,
`image_variants` (1–4); outputs `plan` and `folder`. Its board shows, per scene row, the prompt variants,
the reference cell (the scene's picked reference images), the image variant cells and the director prompt
variants; above them the **Scene Assets** panel (characters / props / backdrops: write the look prompt,
generate, load/upload an image, toggle the asset into scenes).

Toolbar: **Generate pending images (n)** renders every image slot that still has no file (cast and scenes
together) and **📂 Export** writes the export (below). A render request is one engine job per requested slot
(op `t2i` / `edit` / `closer` / `wider`, plus prompt, seed, references and size); a scene reference links to
the picked image of the referenced item, so a scene can depend on a cast image rendered in the same run.
Files land in `<output>/Infinite Movie/Storyboards/<project key>/work/` as `<item>_<slot>_<seed>.png`
(the key falls back to the title for old plans). Scene images use the Settings size (aspect + long side,
fitted to ≤ 1 MP); character/prop assets render square 1024×1024.

Per image cell:

| Button | Effect |
|---|---|
| **Generate** / **Regenerate** | render (re-render) the slot with the picked prompt and references |
| **Select** | pick this variant as the scene's image |
| **Edit** | re-render the slot with the free prompt you type into the cell |
| **Closer** / **Wider** | re-render one step closer / wider on the shot ladder `wide → medium → close-up → extreme close-up → insert`; a closer render also zooms the previous image (0.6 center crop), a wider one shrinks it into a border |
| **Undo** | drop the newest render of the slot, the previous file comes back |
| **Save As** | save this work PNG to a path you choose (Windows only) |
| **Retry** | appears after a failed request and repeats it with the same op |

References: the board attaches at most **3** references per scene (from the scene's cast); a render request
accepts at most **4**; the engine itself has **8** reference slots (`ref1`–`ref8` via `ReferenceMultiLatent`).
**0 references = text to image**: the empty slots are dropped and the `EmptyFlux2LatentImage` drives the
sampler. Asset uploads: PNG/JPEG/WebP, ≤ 20 MB, ≤ 32 MP, ≤ 8192 px per side.

**📂 Export** writes the picked scene images as `<title>_NN.png`, the transitions as `<title>_NN.txt` plus
the cast, all variants and `plan.json` into `<folder>/Storyboards/<title>/` (a relative folder stays under
the ComfyUI `output/` directory). Hand that folder to the **Director** of `Infinite Movie.json` with its
**📂 Load images…**: select the PNGs, and a `.txt` of the same name becomes the prompt from that image on.

## Image engine

The engine is the ordinary model chain of group **0 · Image Engine** — nothing is wired between engine and
Artist, the Artist finds it on its own:

- discovery takes the one link-connected component with exactly one `KSampler`, one `VAEDecode`, one
  `EmptyFlux2LatentImage` and one `CLIPTextEncode` (references fed by `ReferenceMultiLatent` or the classic
  `LoadImage → ImageScaleToTotalPixels → VAEEncode → ReferenceLatent` chain); any other class type in the
  chain is an error.
- the chain is not executed per scene directly: for every job the Artist expands its own copy of the engine
  template and replaces prompt, seed, size and references with the job's values.
- **switching engines**: replace the nodes of group 0 with another engine (e.g. an edit model), or keep
  several engine groups and mute all but one — muted groups are invisible to the discovery.

The code also contains explicit bounding markers `Engine Image Edit In` / `Engine Image Edit Out` (any chain
in between, unknown classes included); in this version the marker nodes are not registered in the UI
(`IMAGE_ENGINE_NODE_LIST` is empty), so stick with auto-discovery.

## Limits and known issues

- Everything here only exists with `IM_DEV=1`; a stock start has no Writer/Artist/engine nodes.
- The Writer needs a reachable LLM (server in `LLM Infinite` or `prompt_model` in Settings); a failed LLM call aborts that stage and keeps the plan's previous text.
- The per-scene images come from the Artist board buttons; the engine chain of group 0 has no output node, so a plain Queue Prompt does not render it.
- Scene count 1–12, variant slots 1–4 per field; the LLM stages currently write **one** image prompt and
  **one** director prompt per scene — add more variants with the board's Regenerate buttons.
- Engine sizes are fitted to ≤ 1 MP and multiples of 16 before the job is built.
- Reference budget per render: 3 (board) < 4 (request) < 8 (engine slots) — a request with more than 4 references fails before the render.
- **Save As** is a native Windows dialog; on Linux/macOS use Export and copy the files.
