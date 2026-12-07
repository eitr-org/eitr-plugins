# Image Studio

Generate images on your PC with **Z-Image Turbo** by Tongyi-MAI. Prompts and
images stay on your PC. Internet access is needed for the one-time download.

## Panel and bar

- Click the picture icon to open Image Studio. During a job, the icon has a dot
  and its tooltip shows the download percentage, **Generating** or **Enlarging**.
- The download card shows the remaining download size, free disk space and detected
  graphics memory. A fresh download needs about 8.8 GB free, including
  a 2 GB reserve. The panel warns about graphics memory below 4 GB.
- **Download** fetches the pinned runtime and model files. Progress shows bytes,
  percentage and the current file. **Cancel** keeps partial downloads for retry.
- Enter a prompt, pick an **Aspect ratio** and **Size**, and select **Generate**.
  Each job runs eight steps with a random seed. **Cancel** stops the job.
  Closing the panel leaves it running.
- **Open image** opens the newest image in your default image viewer, and
  **Open folder** opens the folder where every image is saved.

## Aspect ratios and sizes

**Match my screen** uses the focused monitor's native resolution and is selected
by default when Hyprland reports it. When no screen resolution is available,
Image Studio defaults to **16:9** at **1440p**. For a fixed ratio, choose from
**1080p**, **1440p** and **4K**.

| Aspect ratio | 1080p | 1440p | 4K |
|---|---:|---:|---:|
| 16:9 | 1920 × 1080 | 2560 × 1440 | 3840 × 2160 |
| 21:9 ultrawide | 2560 × 1080 | 3440 × 1440 | 5120 × 2160 |
| 32:9 super ultrawide | 3840 × 1080 | 5120 × 1440 | 7680 × 2160 |

The same presets set the short edge to 1080, 1440 or 2160 pixels for 1:1,
4:3, 3:2, 3:4, 2:3 and 9:16. The short edge is the width for portrait images.

Image Studio chooses generation dimensions within a pixel budget based on
detected graphics memory. It uses Real-ESRGAN to enlarge images that need it,
then resizes and center-crops for the exact output resolution. Enlargement
adds time. The model draws at most about 2.1 megapixels and 2368 pixels on the
long side, because larger pictures get garbled details near the edges. On an
8 GB NVIDIA GPU a 1920 × 1080 picture takes about 40 seconds and a 4K picture,
enlarged, about two and a half minutes.

The command-line worker takes `generate.py ASPECT SIZE PROMPT`. For example,
`./generate.py 21:9 4k "a fjord at dawn"` writes a 5120 × 2160 PNG.
With `screen`, pass a size preset as a placeholder to detect the focused
monitor, or supply an already resolved resolution such as `2560x1440`.

## Downloads

| File | Download | License |
|---|---:|---|
| stable-diffusion.cpp Vulkan runtime, Linux x86_64 | 42.2 MB | MIT |
| Z-Image Turbo Q4_K diffusion model | 3.86 GB | Apache 2.0 |
| Qwen3-4B Instruct Q4_K_M text encoder | 2.50 GB | Apache 2.0 |
| Z-Image Turbo VAE | 335.3 MB | Apache 2.0 |
| Real-ESRGAN x4plus | 67.0 MB (about 64 MiB) | BSD 3-Clause |
| **Total** | **6.81 GB** | |

Each file is size-checked and SHA-256 verified before publication. Downloads use
release and revision pins from `recipe.py`. Partial files resume using HTTP Range.
An existing installation with the runtime and models downloads only the upscaler.
The runtime uses Vulkan when a compatible graphics device is available, and can
run more slowly on the CPU. It loads the model for each image and exits after
the run. A transient user job holds a file lock and publishes atomic progress
records. The plugin starts no persistent service.

## Storage and removal

- Runtime, models and progress live in
  `${EITR_IMAGE_STUDIO_DATA:-$XDG_DATA_HOME/eitr/plugin-data/image-studio}`.
  When `XDG_DATA_HOME` is unset, the base is `~/.local/share`. A folder left
  in the old `eitr/image-studio` place moves there on first use.
- Images go in **AI Images** under your XDG Pictures directory, falling back
  to `~/Pictures/AI Images`. Set `EITR_IMAGE_STUDIO_OUTPUT` to choose another
  folder. Each `YYYY-MM-DD_HH-MM-SS_<seed>.png` has a JSON file alongside it
  containing the prompt, aspect ratio, selected size, final and generated
  dimensions, whether it was enlarged, seed, model and generation time.
- Removing the plugin shows the data folder's size and asks whether to delete
  it too; keep it to reinstall later without downloading the models again.
- To reclaim the model space, finish or cancel the current job and remove the
  `models/` subdirectory in the data folder. Remove the whole data folder
  to clear the extracted runtime and progress too. Images live separately.

## Checks and license

Run `bash tools/check.sh` from this repository with a sibling Eitr checkout.
The Image Studio checks include mocked transfers and offscreen captures with
Eitr's shared controls. Plugin code is MIT, like the repository.
