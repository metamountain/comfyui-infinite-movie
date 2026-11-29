# Nodes

[← README](../README.md)

| Node | What it does |
|---|---|
| **Settings · Infinite Movie** | One node for the whole workflow: `prompt_model` (local vision model that writes the prompts; `off` = write them yourself), `aspect` + `long_side` (both sides rounded to 32; 4:5 + 960 = 768×960), `output_folder` (**📂 Choose folder**, default `Infinite Movie`; inside it `cache_movies/<film_name>/` = render cache, safe to delete, `raw/` = chosen shots when `raw` is on), `film_name`, `raw` (save the chosen shots one by one), `audio` (off = faster, silent), **📦 Check models** (lists + downloads missing model files). Plus the optional inputs `llm` and `prompts` for [LLM + Story Prompts](#llm--story-prompts). Output `settings ▶ chain` → Prompt Style → Director. Before a render, Run frees the GPU (unloads the LLM); if it cannot, the render is not queued and a message says why. |
| **Prompt Style · Infinite Movie** | What the prompt model is told (`instruction`), `max_words` (5–80), `camera` (appended to the prompt; `none` = no camera line). Sits in the chain: Settings → Prompt Style → Director. |
| **LLM Infinite** | The LLM **connection** (local server (llama.cpp, vLLM), Ollama, LM Studio, OpenAI, Gemini, OpenRouter, custom): `provider` fills `endpoint`, `model`, `api_key_env`; **🔌 Check connection**; `thinking`, `temperature`, `free_vram`. Plugged into Settings › `llm`, a bigger vision LLM on the server writes the storyboard prompts instead of `prompt_model` (greyed out while plugged in) – see [LLM + Story Prompts](#llm--story-prompts). The same node also answers ordinary questions (`prompt` + optional `image` in, `answer` out). |
| **Story Prompts · Infinite Movie** | `story` = your red thread (goes into every system prompt) plus the two instructions the LLM works with – planning the film, then the per-shot prompts (`{words}` = `max_words`); **↺ Restore default prompts** brings the originals back. Output `prompts` → Settings › `prompts`. |
| **Director · Infinite Movie** | The storyboard: images on the left, one prompt per transition between its two images. Renders every shot with the active engine group and hands them to Cut. `seconds` per transition (snapped to the engine's frame grid), `loop` (last image back to the first), `variants` (`2` = render A and B per shot, pick in Cut), `seed`. Output `sync ▶ Cut` carries all data **and the settings** over this one link. Shows a progress bar with the remaining time. See [Director](#director). |
| **Engine Start - Infinite Story** / **Engine Result - Infinite Story** | Left and right edge of an engine group: Engine Start gives `start_image`, `end_image`, `prompt`, `seed`, `width`, `height`, `length` per shot to your model chain; Engine Result returns the rendered frames (+ sound), with `fps` and `length_grid`. See [Engines](engines.md). |
| **Cut · Infinite Movie** | The film is decided and made here: one tile per shot (A above B with `variants` = 2), hover plays, click picks, **✓ KEEP / ✗ REDO** per shot; **RENDER VIDEO ▶** joins the chosen shots into the film, **RERENDER n ↻** renders only the marked shots. See [Cut](#cut). |
| **Even Motion · Infinite Movie** | Optional (off by default – select the group, Ctrl+M): re-picks the frames of every shot so each carries about the same change (smooth camera moves); `time_extend` (1–4×) makes the film longer and slower at the same fps from RIFE in-between frames. Writes `<film_name>_even.mp4` (silent) – to watch or upscale it, connect its `video_path` to Film / Upscale instead of Cut's. Viewer: Graph · Timeline (grey = as rendered, coloured = evened out). |
| **Video Preview · Infinite Movie** | Plays any video in a player (`video`, `images` + audio, `video_path` or a file from `ComfyUI/input`) and passes it on as video; shows where it was saved, **📂 Open folder**. In the example workflow it sits below Cut and shows the finished film ("Film" in the help notes). |
| **Movie Analysis · Infinite Movie** | Shows Cut's per-shot analysis (**Heatmap · Frames · Particles · Sheet**) and follows the Video Preview's playback. Connect Cut's `sync` output. |
| **Movie to GIF · Infinite Movie** | Any film → animated GIF or WebP with a live preview, **save** / **save as…**. See [Movie to GIF](gif.md). |
| **RelayVSR Upscale · Infinite Movie** | Upscales a whole film of any length with RelayVSR x2/x4, segment by segment (`ram_gb` = how big a segment may get), scaled down to `longest_side` (default 1920; x4 → 1920 is the calmest and sharpest). See [Upscale](upscale.md). |
| **LTX Refine · Infinite Movie** | Refines a whole film with LTX-2.5 chunk by chunk (fits 24 GB); chunks are cached, a re-run resumes. See [Upscale](upscale.md). |
| **Auto Prompt · Infinite Movie** | Writes the prompt for one image pair with the local `prompt_model` from Settings – only on **↻ Regenerate**, never on Run; a filled prompt is used as is. Not placed in the example workflow (the Director's storyboard writes the prompts itself). |
| **H3 Loop · Infinite Movie** / **H3 Loop Decode · Infinite Movie** | Seamless loops in one MiniMax H3 pass: the end is wrapped around to the start while sampling (H3 Loop sits between the model and the scheduler); H3 Loop Decode decodes it (optionally the audio too) and returns exactly one loop (a multiple of 17 frames; feed it 17k+5 frames). |
| **Last Frame · Infinite Movie** | The last frame of a film (`video_path`) as an image – e.g. the start image of the next part of a film. Reads frame by frame. |
| **LLM Load/Unload** | Loads or unloads a model on a local LLM server (llama.cpp router or Ollama) so the GPU is free for image or video models. Runs on every queue (chain it through `passthrough` to set when it runs); the server itself keeps running. |

*Upscale Crop Universal* is not a pack node: a copy from metamountain/upscale-universal is registered when the
standalone pack is not installed. The *(internal)* Segment Save / Segment Paths / Shots Out (category
`Infinite Movie/9 Internal`) write and collect the Director's segments and are not meant to be placed by hand.
The Storyboard **Writer** / **Artist** nodes are in development (`IM_DEV=1`) – see [Storyboard](storyboard.md).

## Director

The Director **is** the storyboard – no separate Load Image or prompt nodes:

- **Images:** click an empty field or double-click an image to load one; **📂 Load images…** (several at once) or
  **🗂 Storyboard folder…** (all images of a folder, sorted by name, **max 24**). Every image is cropped to the
  format from Settings.
- **Order:** drag an image up or down (blue line = where it lands); its prompt moves with it. Prompts whose two
  images changed glow **red** – edit or regenerate them. Hover between two images: **+** inserts one there.
  **✕** removes image + prompt.
- **Prompts:** type your own (✎ own) or **↻ Regenerate prompt**; **✎ Write all prompts** writes every prompt except
  your own. ⏱ = own length for one transition.
- **Controls:** `seconds` per transition (snapped to the engine's frame grid), `loop` (last image back to the
  first), `variants` (`2` = render A and B per shot, pick in Cut), `seed`.
- **🔗 AUTO LAYOUT** tidies all groups and wires Settings → Director → Cut → Even Motion – it finds the active
  Engine Result by itself.
- Output **`sync ▶ Cut`**: all data **and the settings** travel over this one link.

Rendered shots are kept in `cache_movies/<film_name>/` (render cache, safe to delete); **RERENDER n ↻** in Cut
re-renders only the marked shots.

## Cut

With Director › `variants` = 2 every shot renders twice – **A** and **B** (seed + 500) – and you pick per shot in
Cut. Changing only the pick never re-renders.

- Hover plays a shot; click picks it (A/B with `variants` = 2). **✓ KEEP / ✗ REDO** per shot; a red
  **⚠ HARD CUT / SEAM** marks a bad join.
- **▶ play** under a shot shows it big with sound below; **▶ film** plays the finished film.
- **✎ prompt** / **⏱ seconds** change one shot and mark it REDO.
- Big button: **RENDER VIDEO ▶** joins the chosen shots into the film (with sound when Settings › `audio` is on)
  and runs everything behind Cut; **RERENDER n ↻** renders only the marked shots.
- Analysis of each shot: **Heatmap · Frames · Particles · Sheet** (shown by the Movie Analysis node).
- Outputs: `sync` → Even Motion (carries all shot data and the settings), `video_path` (the film) → Film / Upscale,
  `last_frame`, `first_frame`.

![Cut: one tile per shot, KEEP / REDO per shot, ⚠ marks bad joins](../assets/choose.png)

## LLM + Story Prompts

The small `prompt_model` writes each shot from its two images only. The two LLM nodes let a bigger vision LLM on a
server read **all** images first and plan the film – an arc plus one beat per shot – so the shots tell one story:

- **Switch on:** both nodes come **off** (purple = bypassed). Click each and press **Ctrl+B** – they turn grey like
  the others. Ctrl+B again = off (the small `prompt_model` writes).
- **Connection:** `LLM` (output, right) → Settings › `LLM` (input, top) and `prompts` (Story Prompts output) →
  Settings › `prompts`. Plugged in, `prompt_model` is greyed out – the LLM writes instead. Nothing else to wire;
  Prompt Style stays behind Settings as before.
- **Setup:** on the **LLM** node pick a `provider` (fills `endpoint`, `model`, `api_key_env`), press
  **🔌 Check connection** – green = ready. Then **↻ Regenerate prompt** / **✎ Write all prompts** in the Director –
  the plan appears in **④ Film plan** at the bottom of the LLM node.
  - local server / Ollama / LM Studio: start the server with a **vision** model; `model` empty = the loaded one.
  - OpenAI / Gemini / OpenRouter: `api_key_env` = *name* of the environment variable with your key (the key is
    never saved in the workflow).
  - on the **Story Prompts** node: the red thread and the two instructions are editable; **↺ Restore default
    prompts** brings them back.
- **Simple prompts:** unplug the `LLM` cable (or bypass the LLM node, Ctrl+B) – the small `prompt_model` writes
  again, no server needed. Plug it back in for a story film.
- **Errors** show in the ComfyUI console: `not reachable` = server not running or wrong port;
  `environment variable … is not set` = see API keys below.

| provider | endpoint (default) | what to run |
|---|---|---|
| local server (llama.cpp, vLLM) | `http://127.0.0.1:8080/v1` | llama.cpp: `llama-server -m <model>.gguf --mmproj <mmproj>.gguf`; vLLM: `vllm serve <model>` (then port 8000) |
| Ollama | `http://127.0.0.1:11434/v1` | `ollama pull <vision model>`; set `model` to its name |
| LM Studio | `http://127.0.0.1:1234/v1` | load a vision model, start the server (Developer tab) |
| OpenAI / Gemini / OpenRouter | filled in | an API key in the environment variable named in `api_key_env` |
| custom | your URL (ends in `/v1`) | anything that speaks the OpenAI chat API |

- **The model must read images** (vision / multimodal). A text-only model answers without seeing the shots.
- **`model` empty** (local servers only) = the loaded model, else the first one the server lists.
- **API keys are never stored in the workflow** (workflows get shared). `api_key_env` holds only the *name* of an
  environment variable, e.g. `OPENAI_API_KEY`. Set it before starting ComfyUI – Windows: `setx OPENAI_API_KEY "sk-…"`
  (new console afterwards), Linux/macOS: `export OPENAI_API_KEY=sk-…`.
- **`thinking`** works on local servers whose chat template supports it (llama.cpp, vLLM); `off` is fastest.
- **GPU:** with `free_vram` (advanced, on) ComfyUI frees its own models before each question, so a local LLM has
  room. The pack never stops or unloads the LLM server itself.

## Node colours

The example workflow uses colours to keep an eye on state:

- **Groups** (title colour): 0 Engine `#5a4a8a`, 1 Settings `#8a6d3a`, 2 Director `#6a4a8a`, 3 Cut `#3a8a7a`,
  4 Even Motion + Film `#3f789e`, 5 Upscale `#88A`, 6 Movie to GIF `#88A`.
- **Purple node** = bypassed (off). The optional LLM and Story Prompts nodes start that way; Ctrl+B switches them
  on (grey like the others).
- In the Director: a prompt whose two images changed glows **red** (edit or regenerate it); while dragging an
  image, a **blue** line shows where it lands.
- In the Even Motion viewer: grey = as rendered, coloured = evened out.
