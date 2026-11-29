# Render time

[← README](../README.md)

Measured on an RTX 4090 (24 GB) with the default MiniMax H3 group (8-step LoRA), format 4:5. Time **per shot**; a film
adds about 40 s once (loading, joining). A film with *n* images and `loop` has *n* shots (one image + `loop`: 2).

| long side (size) | 2 s | 4 s | 6 s | 8 s | 10 s |
|---|---|---|---|---|---|
| 512 (416×512) | – | 0.6 min | 0.8 min | 1.0 min | 1.3 min |
| 768 (608×768) | 0.6 min | 1.1 min | 1.4 min | 2.1 min | 2.8 min |
| 960 (768×960) | 0.8 min | 1.7 min | 2.4 min | 3.6 min | 5.0 min |
| 1152 (928×1152) | 1.3 min | 2.7 min | 3.9 min | 6.0 min | 9.3 min |
| 1344 (1088×1344) | 1.9 min | 4.2 min | 6.2 min | 9.5 min | out of memory |

Example: 4 images, `loop`, 5 s per shot at 768×960 = 9 min. Time grows faster than the pixel count (attention is
quadratic). On 24 GB, 1088×1344 is the practical limit (up to 8 s per shot). While rendering, the Director shows a
progress bar with the remaining time – from the first second on, using the durations of earlier shots **on your
machine** (stored in `ComfyUI/user/infinite_movie_timings.jsonl`), then from the shots of the running film.

Other engine groups, same machine, 768×960 per shot (warm): **LTX 2.5** distilled (8 sigmas) about 1.1 min at 2 s,
1.3 min at 5 s, 2.0 min at 8 s – faster than MiniMax from 4 s on. **Wan 2.2** (lightx2v LoRA, 4 + 4 steps, 16 fps) is
in the MiniMax range at 608×768 (0.9 min at 4 s, 3.7 min at 10 s) but loads two 14B experts, so the first shot after a
start takes about 1 min longer.
