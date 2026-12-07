#!/usr/bin/env python3
"""Run the pinned CLI for a single image and publish the PNG and its sidecar."""
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time

import recipe
import status
import studio

STEP = re.compile(r'\bstep\s+(\d+)\s+of\s+(\d+)\b', re.IGNORECASE)
COUNTER = re.compile(r'(?:\|\s*(\d+)/(\d+)\s+-|\b(\d+)/(\d+)\s*\[)')
ENLARGING = re.compile(r'\b(?:Upscaler architecture:|upscaling from\s*\()', re.IGNORECASE)
SCREEN_SIZE = re.compile(r'([1-9][0-9]*)x([1-9][0-9]*)')
MAX_PROMPT = 4096


def command(directory, plan, seed):
    width, height = plan.generated
    arguments = [str(studio.runtime_binary(directory))]
    for asset in recipe.WEIGHTS:
        arguments.extend([asset.flag, str(studio.asset_path(directory, asset))])
    if plan.enlarged:
        upscaler = recipe.UPSCALER
        arguments.extend([upscaler.flag, str(studio.asset_path(directory, upscaler)),
                          '--upscale-tile-size', str(recipe.UPSCALE_TILE)])
    return arguments + [
        '--prompt-file', 'prompt.txt', '--width', str(width), '--height', str(height),
        '--steps', str(recipe.STEPS), '--cfg-scale', '1.0', '--seed', str(seed),
        '--output', 'image.png', '--offload-to-cpu', '--max-vram', '7',
        '--flash-attn', 'auto', '--vae-tiling', '--mmap',
    ]


def progress_step(line):
    match = STEP.search(line)
    if match:
        step, total = map(int, match.groups())
    else:
        step, total = progress_counter(line)
    return step if total == recipe.STEPS and 0 < step <= total else 0


def progress_counter(line):
    match = COUNTER.search(line)
    if match:
        return tuple(map(int, match.group(1, 2) if match[1] else match.group(3, 4)))
    return 0, 0


def validate(aspect, size, prompt):
    if not 0 < len(prompt.strip()) <= MAX_PROMPT or '\x00' in prompt:
        raise ValueError(f'Use a prompt of 1 to {MAX_PROMPT} characters.')
    if aspect == 'screen':
        match = SCREEN_SIZE.fullmatch(size)
        return tuple(map(int, match.groups())) if match else None
    if aspect not in recipe.TARGETS:
        raise ValueError('Choose an available aspect ratio.')
    if size not in recipe.SIZES:
        raise ValueError('Choose 1080p, 1440p or 4K.')
    return recipe.TARGETS[aspect][recipe.SIZES.index(size)]


def progress_update(line, progress, enlarged):
    if enlarged and ENLARGING.search(line) and progress.get('phase') != 'enlarging':
        return dict(phase='enlarging')
    if progress.get('phase') == 'enlarging':
        tile, tiles = progress_counter(line)
        if progress.get('tile', 0) < tile <= tiles:
            return dict(tile=tile, tiles=tiles)
    else:
        step = progress_step(line)
        if step > progress['step']:
            return dict(step=step)
    return {}


def render(arguments, working_dir, lock, directory, progress, enlarged):
    print('(cd ' + shlex.quote(str(working_dir)) + ' && ' + shlex.join(arguments) + ')', flush=True)
    with subprocess.Popen(arguments, cwd=working_dir, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors='replace',
                          pass_fds=(lock,)) as process:
        try:
            for line in process.stdout:
                update = progress_update(line, progress, enlarged)
                if update:
                    progress.update(update)
                    studio.write_json(directory / 'progress.json', progress)
                if line.startswith(('[E]', '[W]', '[ERROR]', '[WARN]')):
                    print(line.rstrip(), file=sys.stderr, flush=True)
            if process.wait() != 0:
                raise ValueError(f'sd-cli exited with status {process.returncode}. Check available memory and retry.')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def final_png(staging, plan):
    from PIL import Image, ImageOps, PngImagePlugin

    path = staging / 'image.png'
    if not path.is_file():
        raise ValueError('sd-cli did not write an image.')
    factor = recipe.UPSCALE_FACTOR if plan.enlarged else 1
    expected = tuple(edge * factor for edge in plan.generated)
    with Image.open(path, formats=('PNG',)) as image:
        if image.size != expected:
            reason = 'The upscaler did not produce a 4× image.' if plan.enlarged else 'sd-cli wrote an unexpected image size.'
            raise ValueError(reason)
        if image.size == plan.target:
            image.load()
            return path
        final = staging / 'final.png'
        metadata = PngImagePlugin.PngInfo()
        for key, value in image.text.items():
            metadata.add_text(key, value)
        with ImageOps.fit(image, plan.target, method=Image.Resampling.LANCZOS) as fitted:
            fitted.save(final, pnginfo=metadata)
        return final


def generate(directory, output, aspect, size, prompt):
    prompt = prompt.strip()
    target = validate(aspect, size, prompt)
    with studio.job(directory, 'generating', step=0, steps=recipe.STEPS) as (progress, lock):
        if not studio.ready(directory):
            raise ValueError('Download the required files before generating.')
        if target is None:
            target = status.focused_screen()
            if target is None:
                raise ValueError('Could not read the focused screen. Choose an aspect ratio and size.')
        if aspect == 'screen':
            size = f'{target[0]}x{target[1]}'
        gpu = status.graphics_memory()
        budget = status.generation_budget(gpu['bytes'] if gpu else None)
        plan = recipe.plan_size(*target, budget)
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output, prefix='.image-studio-') as temporary:
            staging = Path(temporary)
            (staging / 'prompt.txt').write_text(prompt, encoding='utf-8')
            seed = secrets.randbelow(2**31)
            destination = output / studio.image_name(seed)
            while destination.exists() or destination.with_suffix('.json').exists():
                seed = secrets.randbelow(2**31)
                destination = output / studio.image_name(seed)
            started = time.monotonic()
            render(command(directory, plan, seed), staging, lock, directory, progress, plan.enlarged)
            image = final_png(staging, plan)
            sidecar = destination.with_suffix('.json')
            width, height = plan.target
            generated_width, generated_height = plan.generated
            shape = 'square' if width == height else 'wide' if width > height else 'tall'
            studio.write_json(sidecar, dict(prompt=prompt, shape=shape, aspect=aspect, size=size,
                                           seed=seed, model=recipe.MODEL, seconds=round(time.monotonic() - started, 2),
                                           width=width, height=height, generated_width=generated_width,
                                           generated_height=generated_height, enlarged=plan.enlarged))
            try:
                os.replace(image, destination)
            except BaseException:
                sidecar.unlink(missing_ok=True)
                raise
            progress.update(image=destination.name)
            print(destination, flush=True)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit('Usage: generate.py ASPECT SIZE PROMPT')
    studio.install_signal_handlers()
    try:
        generate(studio.data_dir(), studio.output_dir(), *sys.argv[1:])
    except studio.Cancelled:
        raise SystemExit(130)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
