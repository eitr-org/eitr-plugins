"""Image Studio checks use isolated storage, fake HTTP and mock desktop actions."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/image-studio'


def load(name):
    spec = importlib.util.spec_from_file_location('image_studio_' + name, PLUGIN / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Reply(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}


class ImageStudioFixture(unittest.TestCase):
    def setUp(self):
        modules = self.enterContext(patch.dict(sys.modules))
        for name in ('recipe', 'studio', 'download', 'status', 'generate', 'action'):
            module = load(name)
            modules[name] = module
            setattr(self, name, module)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.folder / 'data'
        self.output = self.folder / 'AI Images #draft'
        self.enterContext(patch.dict(os.environ, {'EITR_IMAGE_STUDIO_DATA': str(self.data),
                                                'EITR_IMAGE_STUDIO_OUTPUT': str(self.output)}))

    def install_fixture(self, executable='#!/bin/sh\nexit 1\n', *, upscaler=True):
        runtime = self.studio.runtime_binary(self.data)
        runtime.parent.mkdir(parents=True)
        runtime.write_text(executable)
        runtime.chmod(0o700)
        assets = self.recipe.ASSETS[1:] if upscaler else self.recipe.WEIGHTS
        (self.data / 'models').mkdir()
        for asset in assets:
            with self.studio.asset_path(self.data, asset).open('wb') as stream:
                stream.truncate(asset.size)


class ImageStudioTests(ImageStudioFixture):
    def test_data_folder_is_the_plugin_data_folder_and_adopts_the_old_one(self):
        home = self.folder / 'xdg'
        old = home / 'eitr/image-studio'
        (old / 'models').mkdir(parents=True)
        (old / 'models/weights.gguf').write_bytes(b'w')
        environment = {key: value for key, value in os.environ.items() if key != 'EITR_IMAGE_STUDIO_DATA'}
        with patch.dict(os.environ, dict(environment, XDG_DATA_HOME=str(home)), clear=True):
            with self.studio.job(old, 'generating'):
                self.assertEqual(self.studio.data_dir(), old.resolve())
            current = self.studio.data_dir()
        self.assertEqual(current, (home / 'eitr/plugin-data/image-studio').resolve())
        self.assertFalse(old.exists())
        self.assertEqual((current / 'models/weights.gguf').read_bytes(), b'w')

    def test_manifest_and_pins(self):
        sys.path.insert(0, str(ROOT.parent / 'eitr/distro/lib'))
        import eitr_plugin_manifest
        manifest = eitr_plugin_manifest.manifest(PLUGIN)
        bar, = manifest['ui']['barItems']
        panel, = manifest['ui']['panels']
        self.assertEqual(bar['panel'], panel['id'])
        self.assertEqual(bar['dataCommand']['arguments'], ['--bar'])
        self.assertEqual(panel['dataCommand']['arguments'], ['--json'])
        self.assertNotIn('service', manifest)
        self.assertEqual(self.recipe.TOTAL, 6_806_089_130)
        self.assertEqual(self.recipe.UPSCALER.size, 67_040_989)
        self.assertEqual(self.recipe.UPSCALER.sha256,
                         '4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1')
        self.assertEqual([asset.flag for asset in self.recipe.WEIGHTS], ['--diffusion-model', '--llm', '--vae'])
        for asset in self.recipe.ASSETS:
            self.assertRegex(asset.sha256, r'^[0-9a-f]{64}$')
            self.assertGreater(asset.size, 0)
            self.assertTrue(asset.url.startswith('https://'))
        for asset in self.recipe.WEIGHTS:
            self.assertRegex(asset.url, r'/resolve/[0-9a-f]{40}/')
        for path in PLUGIN.iterdir():
            if path.is_file():
                self.assertLess(len(path.read_text().splitlines()), 400, path.name)

    def archive(self, extra=None):
        path = self.folder / 'runtime.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('sd-cli', 'executable')
            archive.writestr('libggml.so', 'library')
            if extra is not None:
                archive.writestr(extra, 'untrusted')
        return path

    def test_extracts_runtime_with_only_cli_executable(self):
        self.download.extract_runtime(self.archive(), self.folder)
        runtime = self.folder / 'runtime'
        self.assertEqual((runtime / 'sd-cli').stat().st_mode & 0o777, 0o700)
        self.assertEqual((runtime / 'libggml.so').stat().st_mode & 0o777, 0o600)
        self.assertEqual((runtime / 'libggml.so').read_text(), 'library')

    def test_unsafe_archive_entries_are_refused_before_publishing(self):
        link = zipfile.ZipInfo('link')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for entry in ('../escape', '/escape', '..\\escape', 'nested/../../escape', link):
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, 'Unsafe'):
                self.download.extract_runtime(self.archive(entry), self.folder)
            self.assertFalse((self.folder / 'runtime').exists())

    def asset(self, expected=b'abcdef'):
        return self.recipe.Asset('--vae', 'https://example.test/model', len(expected),
                                 hashlib.sha256(expected).hexdigest())

    def test_short_response_resumes_and_promotes_only_a_verified_file(self):
        target = self.folder / 'model'
        part = self.studio.part_path(target)
        asset = self.asset()
        record = Mock()
        replies = [Reply(b'abc'), Reply(b'def', 206, {'Content-Range': 'bytes 3-5/6', 'Content-Length': '3'})]
        with patch.object(self.download, 'urlopen', side_effect=replies) as fetch:
            with self.assertRaisesRegex(ValueError, 'ended early'):
                self.download.transfer(asset, target, record)
            self.assertFalse(target.exists())
            self.assertEqual(part.read_bytes(), b'abc')
            self.download.transfer(asset, target, record)
        self.assertEqual(fetch.call_args.args[0].get_header('Range'), 'bytes=3-')
        self.assertEqual(target.read_bytes(), b'abcdef')
        self.assertFalse(part.exists())
        record.assert_called_with(6, 'Verifying')

    def test_ignored_range_restarts_and_wrong_range_leaves_partial_intact(self):
        target = self.folder / 'model'
        part = self.studio.part_path(target)
        part.write_bytes(b'abc')
        with patch.object(self.download, 'urlopen',
                          return_value=Reply(b'def', 206, {'Content-Range': 'bytes 2-4/6'})):
            with self.assertRaisesRegex(ValueError, 'unexpected byte range'):
                self.download.transfer(self.asset(), target, Mock())
        self.assertEqual(part.read_bytes(), b'abc')
        with patch.object(self.download, 'urlopen', return_value=Reply(b'abcdef', headers={'Content-Length': '6'})):
            self.download.transfer(self.asset(), target, Mock())
        self.assertEqual(target.read_bytes(), b'abcdef')

    def test_rejects_wrong_size_and_corrupt_checksum(self):
        target = self.folder / 'model'
        for reply, message in (
            (Reply(b'abc', headers={'Content-Length': '3'}), 'unexpected size'),
            (Reply(b'abcdefgh'), 'exceeded'),
            (Reply(b'abcdeg'), 'checksum mismatch'),
        ):
            with self.subTest(message=message), patch.object(self.download, 'urlopen', return_value=reply):
                with self.assertRaisesRegex(ValueError, message):
                    self.download.transfer(self.asset(), target, Mock())
                self.assertFalse(target.exists())
                self.assertFalse(self.studio.part_path(target).exists())

    def test_free_space_gate_matches_status_and_accounts_for_downloaded_bytes(self):
        required = self.recipe.TOTAL + self.recipe.DISK_RESERVE
        with patch.object(self.studio, 'free_bytes', return_value=required - 1), \
             patch.object(self.status, 'graphics_memory', return_value=None), \
             patch.object(self.download, 'urlopen') as fetch:
            first = self.status.snapshot()
            self.assertFalse(first['ready'])
            self.assertEqual(first['remaining'], self.recipe.TOTAL)
            self.assertEqual(first['required'], required)
            self.assertLess(first['free'], first['required'])
            with self.assertRaisesRegex(ValueError, 'disk space'):
                self.download.download(self.data)
            fetch.assert_not_called()
        part = self.studio.part_path(self.studio.asset_path(self.data, self.recipe.RUNTIME))
        part.write_bytes(b'abc')
        self.assertEqual(self.studio.remaining(self.data), self.recipe.TOTAL - 3)

    def test_existing_install_downloads_only_the_new_asset(self):
        self.install_fixture(upscaler=False)
        upscaler = self.recipe.UPSCALER
        with patch.object(self.status, 'graphics_memory', return_value=None):
            snapshot = self.status.snapshot()
        self.assertFalse(snapshot['ready'])
        self.assertEqual(snapshot['remaining'], upscaler.size)
        self.assertEqual(snapshot['required'], self.recipe.DISK_RESERVE + upscaler.size)

        path = self.studio.asset_path(self.data, upscaler)
        self.studio.part_path(path).write_bytes(b'abc')
        self.assertEqual(self.studio.remaining(self.data), upscaler.size - 3)
        body = b'abcdef'
        fixture = upscaler._replace(size=len(body), sha256=hashlib.sha256(body).hexdigest())
        with patch.object(self.recipe, 'ASSETS', (*self.recipe.ASSETS[:-1], fixture)), \
             patch.object(self.studio, 'free_bytes', return_value=self.recipe.DISK_RESERVE + 3), \
             patch.object(self.download, 'urlopen',
                          return_value=Reply(b'def', 206, {'Content-Range': 'bytes 3-5/6'})) as fetch:
            self.download.download(self.data)
            self.assertTrue(self.studio.ready(self.data))
        fetch.assert_called_once()
        request = fetch.call_args.args[0]
        self.assertEqual(request.full_url, upscaler.url)
        self.assertEqual(request.get_header('Range'), 'bytes=3-')
        self.assertEqual(path.read_bytes(), body)
        progress = json.loads((self.data / 'progress.json').read_text())
        self.assertEqual((progress['completed'], progress['total']), (6, 6))

    def test_cli_flags_dimensions_prompt_file_and_progress(self):
        for dimensions in ((1920, 1080), (3840, 2160)):
            with self.subTest(dimensions=dimensions):
                plan = self.recipe.plan_size(*dimensions, 2_100_000)
                executable, *arguments = self.generate.command(self.data, plan, 42)
                paired = arguments[:arguments.index('--offload-to-cpu')]
                flags = dict(zip(paired[::2], paired[1::2]))
                self.assertEqual(executable, str(self.data / 'runtime/sd-cli'))
                self.assertEqual((int(flags['--width']), int(flags['--height'])), plan.generated)
                self.assertEqual((flags['--steps'], flags['--cfg-scale'], flags['--seed']), ('8', '1.0', '42'))
                self.assertEqual((flags['--prompt-file'], flags['--output']), ('prompt.txt', 'image.png'))
                for asset in self.recipe.WEIGHTS:
                    self.assertEqual(flags[asset.flag], str(self.data / 'models' / asset.name))
                for flag in ('--offload-to-cpu', '--max-vram', '--flash-attn', '--vae-tiling'):
                    self.assertIn(flag, arguments)
                self.assertEqual(arguments[arguments.index('--max-vram') + 1], '7')
                if plan.enlarged:
                    self.assertEqual(flags['--upscale-model'], str(self.data / 'models/RealESRGAN_x4plus.pth'))
                    self.assertEqual(flags['--upscale-tile-size'], '128')
                else:
                    self.assertNotIn('--upscale-model', flags)
                    self.assertNotIn('--upscale-tile-size', flags)
        self.assertEqual(self.generate.progress_step('step 2 of 8'), 2)
        self.assertEqual(self.generate.progress_step('████ 7/8 [10.20s/it]'), 7)
        self.assertEqual(self.generate.progress_step('  |====> | 3/8 - 1.2s/it'), 3)
        self.assertEqual(self.generate.progress_step('loading 243/244 [0s]'), 0)
        with self.assertRaises(ValueError):
            self.generate.validate('wide', '4k', 'ink sketch')
        with self.assertRaises(ValueError):
            self.generate.validate('1:1', '8k', 'ink sketch')
        with self.assertRaises(ValueError):
            self.generate.validate('1:1', '4k', ' ')

    def test_latest_image_is_the_newest_generated_picture(self):
        self.assertEqual(self.studio.latest_image(self.output), '')
        self.output.mkdir()
        names = [f'2026-12-01_10-01-{second:02d}_{second}.png' for second in range(5)]
        for name in names:
            (self.output / name).touch()
        (self.output / 'unrelated.png').touch()
        (self.output / '2026-12-01_11-00-00_22.png').symlink_to(self.output / names[0])
        (self.output / '2026-12-01_11-00-01_23.png').mkdir()
        self.assertEqual(self.studio.latest_image(self.output), names[-1])
        self.assertEqual(self.status.snapshot()['latest'], names[-1])

    def test_lock_excludes_download_and_generation_and_reports_interruption(self):
        with self.studio.job(self.data, 'generating', steps=8):
            self.assertTrue(self.studio.active(self.data))
            self.assertEqual(self.status.snapshot(bar=True)['progress']['state'], 'generating')
            with self.assertRaisesRegex(ValueError, 'already has a job'), self.studio.job(self.data, 'downloading'):
                self.fail('A second worker acquired the lock')
        self.assertFalse(self.studio.active(self.data))
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.data / 'progress.json').stat().st_mode & 0o777, 0o600)
        self.studio.write_json(self.data / 'progress.json', {'state': 'generating'})
        self.assertEqual(self.status.snapshot(bar=True)['progress']['state'], 'interrupted')

    def test_cancel_keeps_partial_and_saves_terminal_state(self):
        self.data.mkdir()
        part = self.studio.part_path(self.studio.asset_path(self.data, self.recipe.RUNTIME))
        part.write_bytes(b'partial')
        with patch.object(self.download, 'urlopen', side_effect=self.studio.Cancelled):
            with self.assertRaises(self.studio.Cancelled):
                self.download.download(self.data)
        self.assertEqual(self.studio.read_progress(self.data)['state'], 'cancelled')
        self.assertEqual(part.read_bytes(), b'partial')
        self.assertFalse(self.studio.active(self.data))

    def test_gpu_uses_nvidia_or_vulkan_discrete_heap(self):
        summary = 'Devices:\nGPU0:\n deviceType = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU\n deviceName = Radeon\n'
        details = ('GPU0:\nmemoryHeaps[0]:\n size = 3221225472\n flags:\n  MEMORY_HEAP_DEVICE_LOCAL_BIT\n'
                   'memoryHeaps[1]:\n size = 17179869184\n flags: None\n memoryTypes:\n')
        with patch.object(self.status, 'probe', return_value='NVIDIA RTX, 8192\n'):
            self.assertEqual(self.status.graphics_memory(), {'name': 'NVIDIA RTX', 'bytes': 8192 * 1024**2})
        with patch.object(self.status, 'probe', side_effect=['', summary, details]):
            self.assertEqual(self.status.graphics_memory(), {'name': 'Radeon', 'bytes': 3221225472})
        with patch.object(self.status, 'probe', return_value=''):
            self.assertIsNone(self.status.graphics_memory())

    def test_actions_use_existing_desktop_commands(self):
        self.output.mkdir()
        image = self.output / '2026-12-01_10-01-00_29.png'
        image.touch()
        sidecar = image.with_suffix('.json')
        sidecar.touch()
        with patch.object(self.action.subprocess, 'run', return_value=Mock(returncode=0)) as launch:
            self.action.run('generate', '21:9', '4k', 'water and ink on a $5 postcard')
            arguments = launch.call_args.args[0]
            self.assertEqual(arguments[:3], ['systemd-run', '--user', '--collect'])
            self.assertIn('--expand-environment=no', arguments)
            self.assertIn('--setenv=EITR_IMAGE_STUDIO_OUTPUT=' + str(self.output), arguments)
            self.assertEqual(arguments[-3:], ['21:9', '4k', 'water and ink on a $5 postcard'])
            self.action.run('generate', 'screen', '2560x1440', 'a fjord')
            self.assertEqual(launch.call_args.args[0][-3:], ['screen', '2560x1440', 'a fjord'])
            self.action.run('cancel')
            self.assertEqual(launch.call_args.args[0], ['systemctl', '--user', 'stop', self.action.UNIT])
        with patch.object(self.action.subprocess, 'Popen') as launch:
            self.action.run('open-folder')
            self.assertEqual(launch.call_args.args[0], ['xdg-open', str(self.output)])
            self.action.run('open-image')
            self.assertEqual(launch.call_args.args[0], ['xdg-open', str(image)])
        image.unlink()
        sidecar.unlink()
        with self.assertRaisesRegex(ValueError, 'No images yet'):
            self.action.run('open-image')
        with self.assertRaises(ValueError):
            self.action.run('open-image', '../secret.png')


if __name__ == '__main__':
    unittest.main()
