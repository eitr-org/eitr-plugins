"""Resolution planning and final PNGs produced through a fake sd-cli."""
import json
import os
import subprocess
from unittest.mock import patch

from test_image_studio import ImageStudioFixture


FAKE_CLI = """#!/usr/bin/env python3
import os
import sys
from PIL import Image, ImageDraw, PngImagePlugin

def argument(flag):
    return sys.argv[sys.argv.index(flag) + 1]

width, height = int(argument('--width')), int(argument('--height'))
print('step 3 of 8', flush=True)
if '--upscale-model' in sys.argv:
    assert argument('--upscale-model').endswith('/RealESRGAN_x4plus.pth')
    assert argument('--upscale-tile-size') == '128'
    if not os.environ.get('EITR_TEST_SKIP_UPSCALE'):
        print(f'[I] upscaler.cpp:71 - upscaling from ({width} x {height}) to ({width * 4} x {height * 4})', flush=True)
        print('\\r  |====>    | 2/20 - 0.2s/it\\r  |========>| 20/20 - 0.3s/it', flush=True)
        width *= 4
        height *= 4
image = Image.new('RGB', (width, height), 'red')
ImageDraw.Draw(image).rectangle((2, 2, width - 3, height - 3), fill='green')
metadata = PngImagePlugin.PngInfo()
metadata.add_text('parameters', 'fake sd-cli output')
image.save(argument('--output'), pnginfo=metadata)
"""


class ImageStudioSizesTests(ImageStudioFixture):
    def test_budget_thresholds(self):
        gib = 1024**3
        for memory, expected in ((None, 1_050_000), (0, 1_050_000), (6 * gib - 1, 1_050_000),
                                 (6 * gib, 2_100_000), (8 * gib - 1, 2_100_000),
                                 (8 * gib, 2_100_000), (16 * gib, 2_100_000)):
            with self.subTest(memory=memory):
                self.assertEqual(self.status.generation_budget(memory), expected)

    def test_all_presets_and_budgets(self):
        displays = {
            '16:9': ((1920, 1080), (2560, 1440), (3840, 2160)),
            '21:9': ((2560, 1080), (3440, 1440), (5120, 2160)),
            '32:9': ((3840, 1080), (5120, 1440), (7680, 2160)),
        }
        self.assertEqual(tuple(self.recipe.TARGETS), ('1:1', '4:3', '3:2', '16:9', '21:9', '32:9', '3:4', '2:3', '9:16'))
        self.assertEqual(self.recipe.SIZES, ('1080p', '1440p', '4k'))
        for aspect, targets in self.recipe.TARGETS.items():
            horizontal, vertical = map(int, aspect.split(':'))
            dimensions = displays.get(aspect) or tuple(
                (short * horizontal // min(horizontal, vertical), short * vertical // min(horizontal, vertical))
                for short in (1080, 1440, 2160))
            self.assertEqual(targets, dimensions)
            for size, (width, height) in zip(self.recipe.SIZES, targets, strict=True):
                self.assertEqual(self.generate.validate(aspect, size, 'a fjord'), (width, height))
                for budget in (1_050_000, 2_100_000):
                    with self.subTest(aspect=aspect, size=size, budget=budget):
                        plan = self.recipe.plan_size(width, height, budget)
                        generated_width, generated_height = plan.generated
                        self.assertEqual(plan.target, (width, height))
                        self.assertEqual((generated_width % 16, generated_height % 16), (0, 0))
                        self.assertGreaterEqual(min(plan.generated), 16)
                        self.assertLess(generated_width - width, 16)
                        self.assertLess(generated_height - height, 16)
                        self.assertLessEqual(generated_width * generated_height, budget)
                        self.assertLessEqual(max(plan.generated), self.recipe.MAX_EDGE)
                        scale = min(generated_width / width, generated_height / height)
                        self.assertEqual(plan.enlarged, scale < self.recipe.MIN_DIRECT_SCALE)
                        if scale < 1:
                            self.assertGreaterEqual(generated_width * 4, width)
                            self.assertGreaterEqual(generated_height * 4, height)
                            coverage = min(generated_width * height, generated_height * width)
                            # The smallest aligned image that would cover even one more unit
                            # of either product cannot fit.
                            better_width = (coverage // (16 * height) + 1) * 16
                            better_height = (coverage // (16 * width) + 1) * 16
                            self.assertTrue(better_width * better_height > budget
                                            or max(better_width, better_height) > self.recipe.MAX_EDGE)
                            self.assertLess(abs(generated_width - width * generated_height / height),
                                            16 * max(1, width / height))
        self.assertEqual(self.recipe.plan_size(1920, 1080, 2_100_000).generated, (1920, 1088))
        self.assertEqual(self.recipe.plan_size(3440, 1440, 2_100_000).generated, (2224, 944))

    def test_focused_monitor_and_rotations(self):
        for transform in range(8):
            monitors = [None, {'width': 7680, 'height': 2160, 'focused': False},
                        {'width': 2560, 'height': 1440, 'focused': True, 'transform': transform}]
            with self.subTest(transform=transform), \
                 patch.object(self.status, 'probe', return_value=json.dumps(monitors)) as probe:
                expected = (1440, 2560) if transform in (1, 3, 5, 7) else (2560, 1440)
                self.assertEqual(self.status.focused_screen(), expected)
                probe.assert_called_once_with('hyprctl', 'monitors', '-j')

    def test_missing_bad_or_slow_monitor_results(self):
        for response in ('', 'not json', 'null', '{}', '[]', '[{"focused":true,"width":true,"height":1440}]',
                         '[{"focused":true,"width":2560,"height":0}]', '[{"width":2560,"height":1440}]'):
            with self.subTest(response=response), patch.object(self.status, 'probe', return_value=response):
                self.assertIsNone(self.status.focused_screen())
        for error in (FileNotFoundError(), subprocess.TimeoutExpired('hyprctl', 2)):
            with patch.object(self.status.subprocess, 'run', side_effect=error) as run:
                self.assertIsNone(self.status.focused_screen())
                self.assertEqual(run.call_args.kwargs['timeout'], 2)

    def assert_png(self, path, expected, **details):
        from PIL import Image

        with Image.open(path) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertEqual(image.size, expected)
            self.assertEqual(image.text['parameters'], 'fake sd-cli output')
            self.assertEqual(image.getpixel((image.width // 2, image.height // 2)), (0, 128, 0))
        sidecar = json.loads(path.with_suffix('.json').read_text())
        self.assertEqual((sidecar['width'], sidecar['height']), expected)
        self.assertEqual(sidecar['prompt'], 'water and ink on a postcard')
        self.assertIsInstance(sidecar['enlarged'], bool)
        for key, value in details.items():
            self.assertEqual(sidecar[key], value, key)
        self.assertEqual(sorted(self.output.iterdir()), sorted((path, path.with_suffix('.json'))))

    def test_fake_cli_crops_to_the_resolved_screen(self):
        self.install_fixture(FAKE_CLI)
        with patch.object(self.status, 'graphics_memory', return_value=None), \
             patch.object(self.status, 'focused_screen') as screen:
            self.generate.generate(self.data, self.output, 'screen', '1920x1080', '  water and ink on a postcard ')
        screen.assert_not_called()
        path, = self.output.glob('*.png')
        self.assert_png(path, (1920, 1080), aspect='screen', size='1920x1080', shape='wide',
                        generated_width=1360, generated_height=768, enlarged=True)

    def test_fake_cli_crops_direct_image_and_probes_screen_only_once(self):
        from PIL import Image

        self.install_fixture(FAKE_CLI)
        with patch.object(self.status, 'graphics_memory', return_value={'bytes': 8 * 1024**3}), \
             patch.object(self.status, 'focused_screen', return_value=(1920, 1080)) as screen:
            self.generate.generate(self.data, self.output, 'screen', '1440p', 'water and ink on a postcard')
        screen.assert_called_once_with()
        path, = self.output.glob('*.png')
        self.assert_png(path, (1920, 1080), aspect='screen', size='1920x1080', shape='wide',
                        generated_width=1920, generated_height=1088, enlarged=False)
        with Image.open(path) as image:
            self.assertEqual(image.getpixel((image.width // 2, 0)), (0, 128, 0))
            self.assertEqual(image.getpixel((image.width // 2, image.height - 1)), (0, 128, 0))
            self.assertEqual(image.getpixel((0, image.height // 2)), (255, 0, 0))

    def test_fake_cli_enlarges_4k_ultrawide_and_reports_tiles(self):
        self.install_fixture(FAKE_CLI)
        history = []
        original = self.studio.write_json

        def record(path, data):
            original(path, data)
            if path.name == 'progress.json':
                history.append(dict(data))

        with patch.object(self.status, 'graphics_memory', return_value={'bytes': 8 * 1024**3}), \
             patch.object(self.studio, 'write_json', side_effect=record):
            self.generate.generate(self.data, self.output, '32:9', '4k', 'water and ink on a postcard')
        path, = self.output.glob('*.png')
        self.assert_png(path, (7680, 2160), aspect='32:9', size='4k', shape='wide',
                        generated_width=2368, generated_height=672, enlarged=True)
        self.assertTrue(any(state.get('step') == 3 and 'phase' not in state for state in history))
        self.assertTrue(any(state.get('phase') == 'enlarging' and 'tile' not in state for state in history))
        self.assertIn((2, 20), [(state.get('tile'), state.get('tiles')) for state in history])
        self.assertEqual(history[-1]['state'], 'complete')

    def test_missing_fourfold_output_is_not_published_as_success(self):
        self.install_fixture(FAKE_CLI)
        with patch.object(self.status, 'graphics_memory', return_value=None), \
             patch.dict(os.environ, {'EITR_TEST_SKIP_UPSCALE': '1'}):
            with self.assertRaisesRegex(ValueError, 'did not produce a 4× image'):
                self.generate.generate(self.data, self.output, '9:16', '4k', 'water and ink on a postcard')
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertEqual(self.studio.read_progress(self.data)['state'], 'failed')
