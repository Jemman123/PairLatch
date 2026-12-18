"""Download and verify an official PairLatch update without touching user data."""

import argparse
import ctypes
import hashlib
import json
import os
import plistlib
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

REPOSITORY = 'Jemman123/PairLatch'
API = f'https://api.github.com/repos/{REPOSITORY}'
TAG = re.compile(r'v(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?\Z')
MAX_PACKAGE = 100 * 1024 * 1024


def version(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError('Unsupported PairLatch release version')
    major, minor, patch, candidate = match.groups()
    return int(major), int(minor), int(patch), candidate is None, int(candidate or 0)


def read_url(url):
    return urlopen(Request(url, headers={'User-Agent': 'PairLatch-Updater'}), timeout=30)


def select_release(current, include_candidates):
    with read_url(f'{API}/releases?per_page=30') as stream:
        releases = json.load(stream)
    candidates = [release for release in releases if not release['draft']
                  and TAG.fullmatch(release['tag_name'])
                  and (include_candidates or not release['prerelease'])
                  and version(release['tag_name']) > version(current)]
    return max(candidates, key=lambda release: version(release['tag_name']), default=None)


def release_asset(release, name):
    matches = [asset for asset in release['assets'] if asset['name'] == name]
    if len(matches) != 1:
        raise ValueError(f'The release must contain exactly one {name}')
    asset = matches[0]
    expected = f'https://github.com/{REPOSITORY}/releases/download/{release["tag_name"]}/{name}'
    if asset['browser_download_url'] != expected:
        raise ValueError('Unexpected installer download URL')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', asset.get('digest') or ''):
        raise ValueError('The release does not provide a valid SHA-256 digest')
    if not 0 < asset['size'] <= MAX_PACKAGE:
        raise ValueError('Unexpected release asset size')
    return asset


def download(asset, destination):
    digest = hashlib.sha256()
    size = 0
    with destination.open('xb') as out, read_url(asset['browser_download_url']) as response:
        while data := response.read(128 * 1024):
            size += len(data)
            if size > asset['size']:
                raise ValueError('The downloaded asset exceeds its published size')
            digest.update(data)
            out.write(data)
    actual = digest.hexdigest()
    if size != asset['size'] or 'sha256:' + actual != asset['digest']:
        raise ValueError('The downloaded asset did not match GitHub’s published digest')
    return actual


def stage(release, directory, platform):
    name = 'PairLatch-macOS.dmg' if platform == 'darwin' else 'PairLatch-Windows-x64-Setup.exe'
    manifest_asset = release_asset(release, 'SHA256SUMS.txt')
    if manifest_asset['size'] > 4096:
        raise ValueError('Unexpected checksum manifest size')
    manifest = directory / 'SHA256SUMS.txt'
    download(manifest_asset, manifest)
    rows = [row.split() for row in manifest.read_text(encoding='ascii').splitlines()]
    counts = [row[0] for row in rows if len(row) == 2 and row[1] == name]
    if len(counts) != 1 or not re.fullmatch(r'[0-9a-f]{64}', counts[0]):
        raise ValueError('The checksum manifest is missing the installer digest')
    asset = release_asset(release, name)
    if asset['digest'] != 'sha256:' + counts[0]:
        raise ValueError('GitHub and the checksum manifest disagree')
    package = directory / name
    download(asset, package)
    return package


def mac_bundle(path):
    with (path / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    if info.get('CFBundleIdentifier') != 'io.github.jemman123.PairLatch':
        raise ValueError('Select the installed PairLatch release bundle')
    return info


def stop_mac(path, pid):
    executable = str(path / 'Contents/MacOS/PairLatch')
    result = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'comm='],
                            capture_output=True, text=True)
    if result.returncode == 1 and not result.stdout.strip():
        return
    if result.returncode or result.stdout.strip() != executable:
        raise ValueError('The running process is not this PairLatch installation')
    os.kill(pid, signal.SIGTERM)
    for _ in range(40):
        result = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'comm='],
                                capture_output=True, text=True)
        if result.stdout.strip() != executable:
            return
        time.sleep(0.25)
    raise ValueError('Quit PairLatch and try the update again')


def pause_mac(installed):
    control = Path.home() / 'PairLatch Exchange' / '.pairlatch'
    if not control.exists():
        return
    if control.is_symlink() or control.parent.is_symlink() or not control.is_dir():
        raise ValueError('Check the PairLatch control directory before updating')
    sys.path.insert(0, str(installed / 'Contents/Resources/Agent'))
    try:
        from consent import transition, write
    finally:
        sys.path.pop(0)
    write(control / 'mac.json', transition())


def swap_mac(first, second):
    # RENAME_SWAP keeps the installed path valid if the updater is interrupted.
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    swap.restype = ctypes.c_int
    if swap(os.fsencode(first), os.fsencode(second), 0x00000002):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def install_mac(package, release, installed, pid, directory):
    import fcntl

    if not installed.is_absolute() or installed.resolve(strict=True) != installed:
        raise ValueError('The installed app must be at a direct, absolute path')
    old = mac_bundle(installed)
    mount = directory / 'volume'
    mount.mkdir()
    rollback = None
    swapped = False
    subprocess.run(['/usr/bin/hdiutil', 'attach', '-readonly', '-nobrowse',
                    '-mountpoint', str(mount), str(package)], check=True, stdout=subprocess.DEVNULL)
    try:
        candidate = mount / 'PairLatch.app'
        info = mac_bundle(candidate)
        if info.get('PairLatchRelease') != release['tag_name']:
            raise ValueError('The app in the image does not match the selected release')
        if int(info['CFBundleVersion']) <= int(old['CFBundleVersion']):
            raise ValueError('The app in the image is not newer than the installed build')
        lock_path = installed.parent / '.pairlatch-update.lock'
        with os.fdopen(os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if mac_bundle(installed) != old:
                raise ValueError('PairLatch changed while the update was downloading')
            rollback = Path(tempfile.mkdtemp(prefix='.PairLatch-previous-', dir=installed.parent))
            saved = rollback / 'PairLatch.app'
            subprocess.run(['/bin/cp', '-R', str(candidate), str(saved)], check=True)
            subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(saved)], check=True)
            subprocess.run([saved / 'Contents/MacOS/PairLatch', '--self-test'], check=True,
                           stdout=subprocess.DEVNULL, timeout=20)
            executable = str(installed / 'Contents/MacOS/PairLatch')
            processes = subprocess.check_output(['/bin/ps', '-ax', '-o', 'pid=,comm='], text=True)
            running = [int(parts[0]) for line in processes.splitlines()
                       if len(parts := line.strip().split(maxsplit=1)) == 2 and parts[1] == executable]
            if any(process != pid for process in running):
                raise ValueError('Quit the installed PairLatch app before updating')
            if pid is not None:
                pause_mac(installed)
                stop_mac(installed, pid)
            try:
                swap_mac(installed, saved)
                swapped = True
                subprocess.run(['/usr/bin/open', str(installed)], check=True)
            except (OSError, subprocess.CalledProcessError):
                if swapped:
                    swap_mac(installed, saved)
                    swapped = False
                subprocess.run(['/usr/bin/open', str(installed)], check=False)
                raise
    finally:
        subprocess.run(['/usr/bin/hdiutil', 'detach', str(mount)], check=False, stdout=subprocess.DEVNULL)
        if rollback is not None and not swapped:
            shutil.rmtree(rollback)
    return rollback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current', help='Installed release tag, such as v1.0.0-rc.2')
    parser.add_argument('--open', action='store_true', help='Open the verified package for installation')
    parser.add_argument('--apply-mac', type=Path, metavar='APP', help='Replace an installed Mac app in place')
    parser.add_argument('--pid', type=int, help='Running Mac PairLatch process to stop before replacement')
    args = parser.parse_args()
    if sys.platform not in {'darwin', 'win32'}:
        parser.exit(1, 'PairLatch updates support macOS and Windows.\n')
    if args.apply_mac and sys.platform != 'darwin' or args.pid is not None and (
        not args.apply_mac or args.pid <= 1
    ):
        parser.error('Use --apply-mac and an optional valid --pid only on macOS')
    directory = None
    try:
        release = select_release(args.current, not version(args.current)[3])
        if release is None:
            print('PairLatch is up to date.')
            return
        directory = Path(tempfile.mkdtemp(prefix='PairLatch-update-'))
        package = stage(release, directory, sys.platform)
        if args.apply_mac:
            backup = install_mac(package, release, args.apply_mac, args.pid, directory)
            shutil.rmtree(directory)
            print(f'Updated to {release["tag_name"]}. Previous application saved in {backup}.')
        elif args.open:
            if sys.platform == 'darwin':
                subprocess.run(['/usr/bin/open', str(package)], check=True)
            else:
                os.startfile(package)
        else:
            print(package)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        if directory is not None:
            shutil.rmtree(directory)
        parser.exit(1, f'Update could not be prepared. {error}\n')


if __name__ == '__main__':
    main()
