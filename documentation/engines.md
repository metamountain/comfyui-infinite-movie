# Engines

[← README](../README.md)

The video model is always **visible** in the workflow as an engine group (`0 · Engine`). The engine renders one shot
(start image → end image) per call from the Director:

```
Engine Start - Infinite Story  →  your model chain  →  Engine Result - Infinite Story
```

| Engine | Workflow with only this group | fps | Frame grid | Sound |
|---|---|---|---|---|
| **MiniMax H3** (default, built into *Infinite Movie*) | `Infinite Movie - Engine MiniMax H3` | 24 | 17k+5 | yes |
| LTX 2.5 | `Infinite Movie - Engine LTX 2.5` | 24 | 8n+1 | yes |
| Wan 2.2 | `Infinite Movie - Engine Wan 2.2` | 16 | 4n+1 | no |

- **Switch engine:** open the engine workflow (Templates in the left bar › *comfyui-infinite-movie*), click its group
  title and copy it (Ctrl+C), paste it into your workflow (Ctrl+V), mute the MiniMax group (click its title, Ctrl+M)
  and press **🔗 AUTO LAYOUT** on the Director – it finds the active Engine Result by itself. Only **one** engine
  group may be active; muted groups never run.
- With several active groups, connect the wanted *Engine Result* to the Director's `engine` input.
- **Own engine (any video model):** easiest is to copy an engine group and swap the model nodes. From scratch:
  1. Double-click the canvas, add **Engine Start - Infinite Story** and **Engine Result - Infinite Story** (search "Engine").
  2. Engine Start → your model: `start_image` / `end_image` → the image-to-video (first/last frame) node, `prompt` → text
     encoder, `seed` → sampler, `width` / `height` / `length` → the video/latent size.
  3. Decoded frames (IMAGE) → Engine Result › `images` (or a VIDEO → `video`), sound → `audio`.
  4. Engine Result: `fps` = your model's fps, `length_grid` (advanced) = its frame step (Wan 4, LTX 8, H3 17).
  5. Put it in a group, mute the other engine group (Ctrl+M), press **🔗 AUTO LAYOUT**.

  There are no hidden presets – what you see is what renders.
- **MiniMax H3 group:** first/last-frame model (int8) + 8-step turbo LoRA v1.1 (768p); KSampler 8 steps, cfg 1,
  `res_multistep`, `simple`, negative = *ConditioningZeroOut*. Without the LoRA: bypass it and use 20–25 steps.
  Sound is kept only when Settings › `audio` is on.
- The H3 and LTX text encoders cannot write prompts; Settings › `prompt_model` only lists models that can generate text.

### One image

- `loop` off: an open shot – starts on the image and runs free.
- `loop` on: **two passes** – shot 1 runs free from the image, shot 2 runs from shot 1's last frame back to the image.
  Each shot has its own prompt (shot 1: what happens, shot 2: how it returns).

### Leave images out

The film has exactly the images in the **Director** – there is no `images` count to lower. To take an image out, press
**✕** next to it (removes image + prompt); to bring one back or in between: **📂 Load images…**,
**🗂 Storyboard folder…** (max 24) or hover between two images and press **+**. Reordering and the red glow of
changed prompts: [Nodes › Director](nodes.md#director).

### Cloud engines (untested)

`Infinite Movie - Engine Seedance 2.5 (cloud)`, `… Kling 3.0 (cloud)`, `… Veo 3.1 (cloud)`: first + last frame through
the ComfyUI partner nodes. **Untested** – they cost credits per shot (comfy.org account, sign in). No GPU needed.
Minimum shot length: Seedance 4 s, Kling 3 s, Veo 4 s (set the Director's `seconds`). Results differ on every call;
the seed does not fix them.

### Sound

Settings › `audio` is **off** by default (faster: the engine does not decode audio). Turn it on for engines with sound
(MiniMax H3, LTX). Cut's film keeps the sound; Even Motion's `_even` film is always silent, because evening out
changes the timing.
