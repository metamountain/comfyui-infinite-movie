# Storyboard Skill

Single knowledge file for the Storyboard node. Each LLM stage loads ONLY its section,
so the context stays small. The user can edit this file; the reset button restores the original.
Source plan: `docs/154-plan-storyboard-workflow.md` (sections "Skill-Datei", "Dropdowns", "Prüf-Schleife").

## 1. Camera

### 1.1 Shot presets — the "Einstellung" dropdown (exactly these 11 entries)

One sentence of effect + one FLUX prompt formulation per entry.

| Preset | Effect | FLUX formulation |
|---|---|---|
| auto | The LLM decides which shot serves the beat best; no preset is forced. | No camera term in the prompt; the LLM adds one of the terms below. |
| wide | Establishes place and context; the characters are small in the environment, the viewer orients. | "wide shot of a 1970s diner interior, two women in a corner booth, full room visible, static camera." |
| two-shot | Both characters in one frame; the relationship and the power dynamic read at a glance. | "two-shot of two women facing each other across a diner table, both in frame, eye-level, static." |
| medium | The classic dialogue shot from the waist up; the focus is on the characters and their gestures. | "medium shot of a woman in a diner booth from the waist up, facing a burger on the table, eye-level." |
| over the shoulder | One character's shoulder in the foreground frames the other; it creates intimacy and the sense of listening. | "over the shoulder shot from behind a blonde woman, her shoulder in the foreground, a brunette woman across the table in focus." |
| close-up | The face fills the frame; emotion and reaction become the story. | "close-up of a brunette woman's face in a diner booth, eyes and mouth filling the frame, shallow depth of field." |
| extreme close-up (eyes, mouth) | A single feature; tension or threat becomes unbearable. | "extreme close-up of a woman's eyes, only the eyes and eyebrows visible, shallow depth of field." |
| insert (detail: burger, gun, feet) | A close shot of an object or detail that carries meaning; the audience reads it as a clue or a payoff. | "insert shot of a burger on a white diner plate, shallow depth of field, a gun blurred on the table in the background." |
| low angle (trunk shot) | The camera is low and looks up; the subject becomes dominant, threatening, powerful. | "low angle shot looking up at a woman standing over an open car trunk, she towers over the camera, wide-angle lens." |
| overhead (god's eye) | Straight down from above; the scene becomes a flat, fate-like, detached composition. | "overhead god's eye shot straight down onto a diner table with two women, a burger and a gun, flat top-down composition." |
| POV | The camera is a character's eye; the audience sees exactly what that character sees. | "POV shot from a seated diner customer's eye level across the table toward a blonde woman, the table edge at the bottom of the frame." |

Notes:
- "wide shot", "medium shot", "close-up", "low angle", "aerial view" are proven camera terms in the
  user's FLUX.2 Klein workflow (guide 08, "Kamera-Begriffe"). The other terms are standard
  cinematography vocabulary; keep them short and lowercase in the prompt.
- ⊕ / ⊖ (one step closer / wider) walks: wide → medium → close-up → extreme close-up → insert.

### 1.2 Sub-vocabulary (angle, height, lens, movement, direction, 180° rule)

- Angle: low / eye-level / high / bird's eye. FLUX: "low angle", "eye-level", "high angle", "bird's eye view".
- Height: FLUX: "camera 20 m above", "camera at table height", "camera at knee height".
- Lens: FLUX: "24 mm wide-angle lens", "35 mm lens", "50 mm lens", "85 mm portrait lens, shallow depth of field", "100 mm macro lens".
- Movement: FLUX: "static camera", "slow push-in", "slow pull-back", "slow pan left to right", "tracking shot".
- Direction: FLUX: "facing the camera", "seen from behind", "in profile", "three-quarter view".
- 180° rule: keep the camera on one side of the axis of action between consecutive shots of the same
  scene, so left/right stays consistent; crossing it reads as a jump cut. FLUX has no direct term —
  enforce it in the prompt: "same side of the table as the previous shot, the blonde woman on the left of frame."

## 2. Dramaturgy (Tarantino patterns)

- Build-up: wide (establish) → medium (dialogue) → close-up (reaction) → insert/detail at the climax.
  Vary the shot size from scene to scene; do not stay at one size.
- Diner dialogue: open with a wide two-shot, cut to medium shot/reverse shot, tighten to close-up when
  the dialogue heats up. The camera may move independently of the speaker: in the Reservoir Dogs opening
  diner scene the camera does a slow 360° dolly circle around the table while dialogue partly runs off-screen,
  and it switches to classic shot/reverse shot when a character gets angry (Beleg: research-tarantino-diner.md,
  nofilmschool.com/reservoir-dogs-opening-camera-analysis, slashfilm.com/1070944).
- Insert: cut to a meaningful object (burger, gun, clock, pill) to direct attention without dialogue.
  The Matrix builds tension with tighter and tighter shot/reverse shot and peaks with an insert shot of
  the red and blue pills (Beleg: viewinder.com/180-rule); an insert emphasizes a detail by cutting in
  closer — object, text, body part (Beleg: backstage.com/magazine/article/what-is-an-insert-shot-film-examples-75545).
- Trunk shot: low angle from below the trunk looking up at the person standing over it. It deliberately
  breaks the shot/reverse-shot standard with a deep angle and a wide-angle lens, making the standing
  person dominant (Beleg: premiumbeat.com/blog/quentin-tarantino-trunk-shot/; low angles make a subject
  appear larger, taller, more powerful — adobe.com low-angle-shot).
- Reaction close-up: cut to the listener's face at the key line — the reaction is the story. A reaction
  shot is typically a close-up in which a character visibly responds to the previous shot, often the
  third shot of a three-shot unit (Beleg: shea.mit.edu film lexicon, "REACTION SHOT").
- Climax: slow motion plus insert. Acceptance example: the bullet hits the burger in ultra slow motion,
  the burger explodes, the two women laugh (plan, Abnahme-Beispiel "Diner").
- Continuity: same character, clothing, lighting and props between consecutive shots; keep the 180° axis;
  consistent screen direction (a character looking left stays looking left) (Beleg: filmglossary.ccnmtl.columbia.edu/term/180-degree-rule).
- Jackie Brown style note: long takes with few cuts, 1.85:1 (Beleg: theasc.com/article/jackie-brown/).

## 3. FLUX.2 Klein prompting

Source: RAG guide 08 (`guides/08-flux2-klein-t2i-edit.md`) + `flux2-klein-troubleshooting.md`.

- T2I structure: subject + style, short: "a hedgehock. ABCanimal style." (guide 08:119).
  Scene prompt order: camera term first, then subject + action, then environment, then style;
  character `look` strings verbatim (plan, Stufe 4).
- Camera terms work as style: "close-up", "medium shot", "wide shot", "low angle", "aerial view";
  camera as style: "shot on leica m5", "Photography"; light: "after rain", "white uniform sky",
  "keep light direction" (guide 08:135-138).
- References (1–8): address them by position, "the woman in image 1", "change lawn to a green meadow image2"
  (guide 08:78,123). Each reference image goes through its own ReferenceLatent node in a chain.
- Edit: imperative + positional reference; protect what must stay: "keep composition !",
  "keep light direction and composition" (guide 08:123-125).
- Zoom via edit: "zoom in on …", "close-up of …" as an edit prompt on the source image → reframing
  within the same resolution; there is no dedicated zoom node (guide 08:127-129).
- Outpaint: not documented for FLUX.2 Klein; workaround: generate at the target size, then edit
  (guide 08:131-133).
- Rerender trick (forces a full redraw instead of a near-copy): FilmGrain 0.2–0.4 before VAEEncode +
  "remove grain. sharpen details. rerender image 1 high resolution." (guide 08:63-65).
- Parameters: distilled 4 steps, euler + Flux2Scheduler + SamplerCustomAdvanced, cfg 1, denoise 1; W/H divisible by 16, (W·H)/256 ≤ 4096
  (≈ 1 MP) (guide 08:100-109).
- What Klein is bad at: text rendering can be inaccurate or distorted; it is not factually correct
  (hallucinations possible); prompt adherence is style-dependent; no inpainting/outpainting variant
  documented (flux2-klein-troubleshooting.md:31-33,38).

## 4. Checking (LLM 5, vision)

- Per scene: image + target fields → JSON `{score, camera: {shot, angle, height} as seen, ok[], missing[], edit, prompt_fix}` (plan, Prüf-Schleife).
- Camera first: shot size, angle, height, direction — check these before any detail.
- Score scale 0–10, threshold 8/10, max 3 attempts; all attempts saved as variants A–D with their score,
  the user selects (plan, Prüf-Schleife).
- Decision table (error type → repair):

| Failure | Repair |
|---|---|
| Shot size too wide (needs to be closer) | Edit zoom: crop + edit "close-up of …" / "zoom in on …" |
| Shot size too tight (needs to be wider) | Outpaint: shrink the image onto a larger canvas + edit (Klein workaround: generate at target size, then edit) |
| Angle or direction wrong | Re-render with `prompt_fix` |
| Detail wrong (prop, clothing, face) | Edit |

- Whole series (contact sheet of all scenes): check shot-size variation, the build-up
  wide → medium → close-up → detail at the climax, 180° axis jumps, and continuity
  (same character, clothing, light). Output: hints per scene (plan, Prüf-Schleife).
- Before the loop may run automatically: test on ~12 image/prompt pairs from existing renders, half
  deliberately wrong, the majority camera errors (close-up instead of wide, low instead of high angle,
  from the front instead of from behind) → measure hit rate and false alarms per error type (plan, Prüf-Schleife).
