#!/usr/bin/env python3
"""Small local snapshots for the bar and panel, with best-effort GPU detection."""
import csv
import json
import re
import subprocess
import sys

import recipe
import studio

GPU_SECTION = re.compile(r'^\s*GPU\d+:\s*$', re.MULTILINE)
DEVICE_LOCAL = 'MEMORY_HEAP_DEVICE_LOCAL_BIT'


def probe(*arguments):
    try:
        return subprocess.run(arguments, capture_output=True, text=True, errors='replace',
                              timeout=2, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def vulkan_gpu():
    devices = GPU_SECTION.split(probe('vulkaninfo', '--summary'))[1:]
    graphics = [(index, device) for index, device in enumerate(devices)
                if re.search(r'deviceType\s*=\s*.*(?:DISCRETE|INTEGRATED)_GPU', device)]
    if not graphics:
        return None
    details = GPU_SECTION.split(probe('vulkaninfo', '--text'))[1:]
    candidates = []
    for index, device in graphics:
        name = re.search(r'deviceName\s*=\s*([^\n]+)', device)
        if not name:
            continue
        memory = None
        if 'DISCRETE_GPU' in device and index < len(details):
            heaps = re.split(r'memoryHeaps\[\d+\]', details[index].split('memoryTypes', 1)[0])[1:]
            local_sizes = [int(size[1]) for heap in heaps if DEVICE_LOCAL in heap
                           if (size := re.search(r'\bsize\s*=\s*(\d+)', heap))]
            memory = max(local_sizes, default=None)
        candidates.append(dict(name=name[1].strip()[:160], bytes=memory))
    return max(candidates, key=lambda gpu: gpu['bytes'] or 0, default=None)


def graphics_memory():
    output = probe('nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits')
    devices = []
    for row in csv.reader(output.splitlines(), skipinitialspace=True):
        if len(row) == 2 and row[1].strip().isdigit():
            devices.append(dict(name=row[0][:160], bytes=int(row[1]) * 1024**2))
    return max(devices, key=lambda gpu: gpu['bytes'], default=None) or vulkan_gpu()


def generation_budget(memory_bytes):
    # Z-Image Turbo garbles details past about 2.1 MP even when more memory is free.
    memory_bytes = memory_bytes or 0
    if memory_bytes >= 6 * 1024**3:
        return 2_100_000
    return 1_050_000


def focused_screen():
    try:
        monitors = json.loads(probe('hyprctl', 'monitors', '-j'))
    except ValueError:
        return None
    if not isinstance(monitors, list):
        return None
    for monitor in monitors:
        if not isinstance(monitor, dict) or monitor.get('focused') is not True:
            continue
        width, height = monitor.get('width'), monitor.get('height')
        if type(width) is int and type(height) is int and width > 0 and height > 0:
            if monitor.get('transform') in (1, 3, 5, 7):
                return height, width
            return width, height
    return None


def snapshot(*, bar=False):
    directory = studio.data_dir()
    progress = studio.read_progress(directory)
    if progress.get('state') in studio.BUSY and not studio.active(directory):
        progress = studio.read_progress(directory)
        if progress.get('state') in studio.BUSY and not studio.active(directory):
            progress.update(state='interrupted')
    result = dict(progress=progress)
    if not bar:
        ready = studio.ready(directory)
        output = studio.output_dir()
        remaining = studio.remaining(directory)
        result.update(ready=ready, model=recipe.MODEL, remaining=remaining,
                      free=studio.free_bytes(directory), required=remaining + recipe.DISK_RESERVE,
                      gpu=None if ready else graphics_memory(),
                      aspects=list(recipe.TARGETS), sizes=recipe.SIZES,
                      latest=studio.latest_image(output))
    return result


if __name__ == '__main__':
    if sys.argv[1:] not in (['--bar'], ['--json'], ['--screen']):
        raise SystemExit('Usage: status.py --bar|--json|--screen')
    try:
        result = focused_screen() if sys.argv[1:] == ['--screen'] else snapshot(bar=sys.argv[1:] == ['--bar'])
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
