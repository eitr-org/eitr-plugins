"""Paths, progress and the lock shared by Image Studio's short-lived workers."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile

import recipe

BUSY = ('downloading', 'generating')
IMAGE_NAME = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}_[0-9]+\.png')


class Cancelled(KeyboardInterrupt):
    pass


def handle_cancel(signum, frame):
    raise Cancelled()


def install_signal_handlers():
    signal.signal(signal.SIGTERM, handle_cancel)
    signal.signal(signal.SIGINT, handle_cancel)


def data_dir():
    """Eitr's data folder for this plugin, which plugin removal offers to delete."""
    override = os.environ.get('EITR_IMAGE_STUDIO_DATA')
    if override:
        return Path(override).resolve()
    base = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share') / 'eitr'
    return adopt_old_folder(base / 'image-studio', base / 'plugin-data/image-studio').resolve()


def adopt_old_folder(old, current):
    """Version 0.1.0 kept its models in eitr/image-studio: move them, unless a job is using them."""
    if current.exists() or old.is_symlink() or not old.is_dir():
        return current
    if active(old):
        return old
    try:
        current.parent.mkdir(parents=True, exist_ok=True)
        old.rename(current)
    except OSError:
        return old
    return current


def output_dir():
    override = os.environ.get('EITR_IMAGE_STUDIO_OUTPUT')
    if override:
        return Path(override).resolve()
    try:
        result = subprocess.run(['xdg-user-dir', 'PICTURES'], capture_output=True,
                                text=True, timeout=2, check=True)
        pictures = Path(result.stdout.rstrip('\n'))
        if pictures.is_absolute():
            return (pictures / 'AI Images').resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return (Path.home() / 'Pictures/AI Images').resolve()


def runtime_binary(directory):
    return directory / 'runtime' / 'sd-cli'


def asset_path(directory, asset):
    return directory / asset.name if asset == recipe.RUNTIME else directory / 'models' / asset.name


def part_path(path):
    return path.with_name(path.name + '.part')


def file_size(path):
    try:
        return path.stat().st_size if path.is_file() and not path.is_symlink() else 0
    except OSError:
        return 0


def installed(directory, asset):
    if asset == recipe.RUNTIME:
        binary = runtime_binary(directory)
        return binary.is_file() and os.access(binary, os.X_OK)
    return file_size(asset_path(directory, asset)) == asset.size


def ready(directory):
    return all(installed(directory, asset) for asset in recipe.ASSETS)


def remaining(directory):
    total = 0
    for asset in recipe.ASSETS:
        if installed(directory, asset):
            continue
        path = asset_path(directory, asset)
        partial = file_size(part_path(path))
        if asset == recipe.RUNTIME and file_size(path) == asset.size:
            continue
        total += asset.size - partial if partial <= asset.size else asset.size
    return total


def free_bytes(directory):
    while not directory.exists():
        directory = directory.parent
    return shutil.disk_usage(directory).free


def write_json(path, payload):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as temporary:
        staging = Path(temporary.name)
        try:
            json.dump(payload, temporary, ensure_ascii=False)
            temporary.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def read_progress(directory):
    try:
        with (directory / 'progress.json').open(encoding='utf-8') as stream:
            record = json.loads(stream.read(8192))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def job(directory, operation, **details):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    directory.chmod(0o700)
    with (directory / 'job.lock').open('a', encoding='utf-8') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Image Studio already has a job running.') from error
        progress = dict(state=operation, operation=operation, **details)
        path = directory / 'progress.json'
        write_json(path, progress)
        try:
            yield progress, lock.fileno()
            progress.update(state='complete')
        except Cancelled:
            progress.update(state='cancelled')
            raise
        except Exception as error:
            progress.update(state='failed', error=str(error)[:400])
            raise
        finally:
            write_json(path, progress)


def active(directory):
    try:
        with (directory / 'job.lock').open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def latest_image(directory):
    """The newest generated picture's name, or an empty string before the first one."""
    images = []
    try:
        for entry in directory.iterdir():
            if IMAGE_NAME.fullmatch(entry.name) and not entry.is_symlink() and entry.is_file():
                try:
                    images.append((entry.name[:19], entry.stat().st_mtime_ns, entry.name))
                except FileNotFoundError:
                    continue
    except FileNotFoundError:
        return ''
    return max(images)[2] if images else ''


def image_name(seed):
    return datetime.now().strftime('%Y-%m-%d_%H-%M-%S') + f'_{seed}.png'
