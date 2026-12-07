#!/usr/bin/env python3
"""Panel actions. Long workers use one transient user unit, like Ollama."""
import json
from pathlib import Path
import subprocess
import sys

import generate
import studio

UNIT = 'eitr-image-studio-job.service'


def launch_worker(script, *arguments):
    directory = Path(__file__).resolve().parent
    result = subprocess.run([
        'systemd-run', '--user', '--collect', '--quiet', '--unit=' + UNIT,
        '--description=Image Studio job', '--service-type=exec', '--expand-environment=no',
        '--property=RuntimeMaxSec=86400', '--property=TimeoutStopSec=5', '--property=KillMode=mixed',
        '--setenv=EITR_IMAGE_STUDIO_DATA=' + str(studio.data_dir()),
        '--setenv=EITR_IMAGE_STUDIO_OUTPUT=' + str(studio.output_dir()),
        '--setenv=PYTHONDONTWRITEBYTECODE=1',
        '--', sys.executable, str(directory / script), *arguments,
    ], capture_output=True, timeout=4, check=False)
    if result.returncode:
        raise ValueError('Could not start Image Studio. A job may already be running.')


def open_with_default_app(path):
    subprocess.Popen(['xdg-open', str(path)], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(action, *arguments):
    if action == 'download' and not arguments:
        launch_worker('download.py')
    elif action == 'generate' and len(arguments) == 3:
        generate.validate(*arguments)
        launch_worker('generate.py', *arguments)
    elif action == 'cancel' and not arguments:
        subprocess.run(['systemctl', '--user', 'stop', UNIT], check=True, timeout=7)
    elif action == 'open-folder' and not arguments:
        open_with_default_app(studio.output_dir())
    elif action == 'open-image' and not arguments:
        name = studio.latest_image(studio.output_dir())
        if not name:
            raise ValueError('No images yet. Generate one first.')
        open_with_default_app(studio.output_dir() / name)
    else:
        raise ValueError('Unsupported action or arguments.')


if __name__ == '__main__':
    try:
        run(*sys.argv[1:])
        print(json.dumps({'ok': True}))
    except (OSError, ValueError, subprocess.SubprocessError, TypeError) as error:
        print(json.dumps({'ok': False, 'error': str(error)[:400]}))
        raise SystemExit(1)
