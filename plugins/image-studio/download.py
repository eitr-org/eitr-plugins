#!/usr/bin/env python3
"""Download and verify the pinned files, retaining only resumable partial downloads."""
import hashlib
import http.client
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

import recipe
import studio

CHUNK = 1024 * 1024


def transfer(asset, destination, progress):
    part = studio.part_path(destination)
    if part.is_symlink():
        part.unlink()
    offset = studio.file_size(part)
    if offset > asset.size:
        part.unlink()
        offset = 0
    if offset < asset.size:
        headers = {'Accept-Encoding': 'identity'}
        if offset:
            headers['Range'] = f'bytes={offset}-'
        with urlopen(Request(asset.url, headers=headers), timeout=30) as reply:
            if reply.status == 206 and offset:
                expected = f'bytes {offset}-{asset.size - 1}/{asset.size}'
                if reply.headers.get('Content-Range') != expected:
                    raise ValueError(f'{asset.name}: server returned an unexpected byte range.')
            elif reply.status == 200:
                offset = 0
            else:
                raise ValueError(f'{asset.name}: server returned HTTP {reply.status}.')
            length = reply.headers.get('Content-Length')
            if length is not None and length != str(asset.size - offset):
                raise ValueError(f'{asset.name}: server reported an unexpected size.')
            with part.open('ab' if offset else 'wb') as stream:
                while block := reply.read1(CHUNK):
                    offset += len(block)
                    if offset > asset.size:
                        stream.close()
                        part.unlink()
                        raise ValueError(f'{asset.name}: download exceeded its expected size.')
                    stream.write(block)
                    progress(offset)
    if offset != asset.size:
        raise ValueError(f'{asset.name}: download ended early. Retry to resume.')
    progress(offset, 'Verifying')
    with part.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != asset.sha256:
        part.unlink()
        raise ValueError(f'{asset.name}: checksum mismatch. Retry to download it again.')
    part.replace(destination)


def extract_runtime(archive, directory):
    with zipfile.ZipFile(archive) as package:
        members = package.infolist()
        names = [member.filename for member in members]
        if (len(set(names)) != len(names) or 'sd-cli' not in names or
                sum(member.file_size for member in members) > 128 * 1024 * 1024):
            raise ValueError('Unexpected runtime archive contents.')
        for member in members:
            name = member.filename
            mode = stat.S_IFMT(member.external_attr >> 16)
            if (name != member.orig_filename or name in ('', '.', '..') or '/' in name or '\\' in name
                    or ':' in name or mode not in (0, stat.S_IFREG) or member.is_dir()):
                raise ValueError('Unsafe runtime archive member.')
        with tempfile.TemporaryDirectory(dir=directory, prefix='.unpack-') as temporary:
            staging = Path(temporary) / 'runtime'
            staging.mkdir(mode=0o700)
            for member in members:
                target = staging / member.filename
                with package.open(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output, CHUNK)
                target.chmod(0o700 if target.name == 'sd-cli' else 0o600)
            target = directory / 'runtime'
            if target.exists():
                shutil.rmtree(target)
            staging.replace(target)


def download(directory):
    with studio.job(directory, 'downloading', completed=0, total=0) as (progress, _lock):
        pending = [asset for asset in recipe.ASSETS if not studio.installed(directory, asset)]
        required = studio.remaining(directory) + recipe.DISK_RESERVE
        if pending and studio.free_bytes(directory) < required:
            raise ValueError('Free up disk space before downloading.')
        progress['total'] = sum(asset.size for asset in pending)
        completed = 0
        last_write = 0

        def update(count, phase='Downloading'):
            nonlocal last_write
            now = time.monotonic()
            if phase != progress.get('phase') or now - last_write >= 0.25:
                progress.update(completed=completed + count, phase=phase)
                studio.write_json(directory / 'progress.json', progress)
                last_write = now

        for asset in pending:
            path = studio.asset_path(directory, asset)
            path.parent.mkdir(exist_ok=True, mode=0o700)
            progress.update(file=asset.name, phase='')
            update(min(asset.size, studio.file_size(studio.part_path(path))))
            if asset != recipe.RUNTIME or not path.is_file():
                transfer(asset, path, update)
            if asset == recipe.RUNTIME:
                update(asset.size, 'Unpacking')
                with path.open('rb') as stream:
                    matches = hashlib.file_digest(stream, 'sha256').hexdigest() == asset.sha256
                if not matches or studio.file_size(path) != asset.size:
                    path.unlink()
                    raise ValueError('Runtime archive checksum or size mismatch. Retry to download it again.')
                extract_runtime(path, directory)
                path.unlink()
            completed += asset.size
        progress.update(completed=completed, file='', phase='')


if __name__ == '__main__':
    if len(sys.argv) != 1:
        raise SystemExit('Usage: download.py')
    studio.install_signal_handlers()
    try:
        download(studio.data_dir())
    except studio.Cancelled:
        raise SystemExit(130)
    except (OSError, ValueError, http.client.HTTPException, zipfile.BadZipFile) as error:
        raise SystemExit(str(error))
