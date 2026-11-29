# Prompt templates (Writer chain)

Datei: `prompts/templates.json`. Eigene Änderungen: `prompts/templates.user.json` (gleiche Schlüssel, nur geänderte
Einträge). **Zurücksetzen = `.user.json` löschen.**

Jeder LLM-Aufruf = `shared_rules` + `instruction` der Stufe + `output_template`. Die Antwort muss exakt die Schlüssel
des `output_template` haben, sonst wird sie verworfen.

## Flowchart

```mermaid
flowchart TD
    R[/"raw_story (user)"/] --> S1
    N[/"scene_count"/] --> S1
    S1["1_refine_story<br/>Writer · Refine<br/>out: story_lines[]"] --> S2
    S2["2_cast<br/>Writer · Write prompts 1/2<br/>out: cast[], cast_per_scene[]"] --> S3
    S1 --> S3
    S3["3_storyboard_scenes<br/>Writer · Write prompts 2/2<br/>out: scenes[]"] --> S4
    S2 --> S4
    S4["4_image_prompts (per scene)<br/>Artist<br/>out: image_prompts[]"] --> F(["FLUX still"])
    F -->|chosen image| S5
    S3 --> S5
    S5["5_action_prompts (per scene)<br/>Director<br/>out: action_prompts[]"] --> L(["LTX video"])
    B[["shared_rules"]] -.-> S1 & S2 & S3 & S4 & S5
```

## Schema

| Stufe | Knopf / Node | Input | Output-Schlüssel |
|---|---|---|---|
| `1_refine_story` | Writer · Refine | `raw_story`, `scene_count` | `story_lines`: [string × scene_count] |
| `2_cast` | Writer · Write prompts (1/2) | `story_lines` | `cast`: [{`cast_id`, `name`, `look`}], `cast_per_scene`: [{`scene_number`, `cast_ids`}] |
| `3_storyboard_scenes` | Writer · Write prompts (2/2) | `story_lines`, `cast` | `scenes`: [{`scene_number`, `beat`, `shot_size`, `camera_angle`, `main_subject`, `subject_action`, `background`}] |
| `4_image_prompts` | Artist (je Szene) | `scene`, `cast_in_scene`, `reference_slots`, `variant_count` | `image_prompts`: [string] |
| `5_action_prompts` | Director (je Szene) | `scene.beat`, `chosen_image_prompt`, `variant_count` | `action_prompts`: [string] |

## Platzhalter in `instruction`

| Platzhalter | Bedeutung |
|---|---|
| `{scene_count}` | Anzahl Szenen (Standard 4, max 24) |
| `{scene_number}` | Nummer der aktuellen Szene, ab 1 |
| `{variant_count}` | Anzahl Varianten je Szene |

## Grenzen (werden geprüft)

`look` ≤ 12 Wörter · `beat` ≤ 15 · Bildprompt ≤ 35 · Aktionsprompt ≤ 30 · keine Verneinungen · keine mm ·
Bildprompt ohne Kamerabewegung · „from image N“ nur mit Referenz-Slot.
