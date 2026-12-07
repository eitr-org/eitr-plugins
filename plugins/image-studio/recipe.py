"""Pinned Image Studio runtime and the files for the Z-Image Turbo recipe."""
from typing import NamedTuple


class Asset(NamedTuple):
    flag: str
    url: str
    size: int
    sha256: str

    @property
    def name(self):
        return self.url.rsplit('/', 1)[-1]


MODEL = 'Z-Image Turbo'
RUNTIME = Asset('', 'https://github.com/leejet/stable-diffusion.cpp/releases/download/'
                'master-1106-532d2c1/sd-master-532d2c1-bin-Linux-Ubuntu-26.04-x86_64-vulkan.zip',
                42_212_329, 'ca30fe17f1735cdfb4c8561b75799070c25cc86a9e5438f4c0e1b163baae4e12')
WEIGHTS = (
    Asset('--diffusion-model', 'https://huggingface.co/leejet/Z-Image-Turbo-GGUF/resolve/'
          'c61c0e422dc8b541b7548cf33a4ef8302b0f8085/z_image_turbo-Q4_K.gguf',
          3_864_250_304, '14b375ab4f226bc5378f68f37e899ef3c2242b8541e61e2bc1aff40976086fbd'),
    Asset('--llm', 'https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/'
          'a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf',
          2_497_281_120, '3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'),
    Asset('--vae', 'https://huggingface.co/Comfy-Org/Z-Image-Turbo/resolve/'
          '6fc90a3b1b653e935a0d175e260736de25b84df5/split_files/vae/ae.safetensors',
          335_304_388, 'afc8e28272cd15db3919bacdb6918ce9c1ed22e96cb12c4d5ed0fba823529e38'),
)
UPSCALER = Asset('--upscale-model', 'https://github.com/xinntao/Real-ESRGAN/releases/download/'
                 'v0.1.0/RealESRGAN_x4plus.pth', 67_040_989,
                 '4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1')
ASSETS = (RUNTIME, *WEIGHTS, UPSCALER)
TOTAL = sum(asset.size for asset in ASSETS)
DISK_RESERVE = 2_000_000_000
STEPS = 8
ALIGNMENT = 16
UPSCALE_FACTOR = 4
UPSCALE_TILE = 128
MAX_EDGE = 2368
MIN_DIRECT_SCALE = 0.9

SIZES = ('1080p', '1440p', '4k')
TARGETS = {
    '1:1': ((1080, 1080), (1440, 1440), (2160, 2160)),
    '4:3': ((1440, 1080), (1920, 1440), (2880, 2160)),
    '3:2': ((1620, 1080), (2160, 1440), (3240, 2160)),
    '16:9': ((1920, 1080), (2560, 1440), (3840, 2160)),
    '21:9': ((2560, 1080), (3440, 1440), (5120, 2160)),
    '32:9': ((3840, 1080), (5120, 1440), (7680, 2160)),
    '3:4': ((1080, 1440), (1440, 1920), (2160, 2880)),
    '2:3': ((1080, 1620), (1440, 2160), (2160, 3240)),
    '9:16': ((1080, 1920), (1440, 2560), (2160, 3840)),
}


class Plan(NamedTuple):
    target: tuple[int, int]
    generated: tuple[int, int]
    enlarged: bool


def align_up(pixels):
    return (pixels + ALIGNMENT - 1) // ALIGNMENT * ALIGNMENT


def plan_size(width, height, budget):
    if width <= 0 or height <= 0 or budget < ALIGNMENT**2:
        raise ValueError('Image dimensions and generation budget must be positive.')
    max_width, max_height = align_up(width), align_up(height)
    target = (width, height)
    if max_width * max_height <= budget and max(max_width, max_height) <= MAX_EDGE:
        return Plan(target, (max_width, max_height), False)

    # Maximize the scale covered by both edges. Cross multiplication keeps the
    # score exact even when the target ratio cannot be represented on the grid.
    best = 0
    # The model loses coherence past MAX_EDGE on either side even within the budget.
    for columns in range(1, min(max_width, MAX_EDGE) // ALIGNMENT + 1):
        candidate_width = columns * ALIGNMENT
        rows = budget // (candidate_width * ALIGNMENT)
        candidate_height = min(max_height, MAX_EDGE, rows * ALIGNMENT)
        best = max(best, min(candidate_width * height, candidate_height * width))

    # Drop surplus pixels from either edge that would only be cropped away.
    generated = (align_up((best + height - 1) // height),
                 align_up((best + width - 1) // width))
    # A small shortfall is resized directly; the 4x upscaler only pays off for larger gaps.
    return Plan(target, generated, best < MIN_DIRECT_SCALE * width * height)
