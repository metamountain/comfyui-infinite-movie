# Models and download sizes

[← README](../README.md)

Put the files into the folders under `ComfyUI/models/`. You only need **one** engine.

| Use | Files | Download |
|---|---|---|
| **MiniMax H3** (default engine, with sound) | 5 files | **42.0 GB** |
| Prompt writer `qwen3vl_4b_bf16` (optional: writes the prompts) | 1 file | **8.9 GB** |
| LTX 2.5 (other engine, 🔒 gated) | 4 files | 38.7 GB |
| Wan 2.2 (other engine, no sound) | 6 files | 36.9 GB |
| **Upscale** (group 5, optional): RelayVSR x4 `relayvsr_x4_int8_convrot` + `relayvsr_flash_vae_x4` | 2 files | **5.3 GB** |
| LTX Refine (alternative, `2xLiveActionV1_SPAN`) | 1 file | 0.01 GB |

**MiniMax H3**

| File | Folder | Size | Download |
|---|---|---|---|
| `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | `diffusion_models` | 21.0 GB | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors) |
| `minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors` | `loras` | 2.0 GB | [lightx2v/Minimax-h3-Turbo](https://huggingface.co/lightx2v/Minimax-h3-Turbo/resolve/main/minimax_h3_fl2v_turbo_8step_v1.1_768p_comfyui_bf16.safetensors) |
| `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | `text_encoders` | 15.7 GB | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors) |
| `minimax_h3_video_vae_int8_convrot.safetensors` | `vae` | 2.8 GB | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_video_vae_int8_convrot.safetensors) |
| `minimax_h3_audio_vae_fp32.safetensors` | `vae` | 0.6 GB | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors) |

**Prompt writer** (Settings › `prompt_model`; any Qwen3-VL in `text_encoders` works, `off` = write prompts yourself)

| File | Folder | Size | Download |
|---|---|---|---|
| `qwen3vl_4b_bf16.safetensors` | `text_encoders` | 8.9 GB | [Comfy-Org/Qwen3-VL](https://huggingface.co/Comfy-Org/Qwen3-VL/resolve/main/text_encoders/qwen3vl_4b_bf16.safetensors) |

The model links for LTX 2.5 and Wan 2.2 are in their engine workflows (help note) and in `models.json`.
**LTX 2.5 is gated:** accept the license on [Hugging Face](https://huggingface.co/Lightricks/LTX-2.5) first; for the
automatic download set the environment variable `HF_TOKEN` to your Hugging Face token.
