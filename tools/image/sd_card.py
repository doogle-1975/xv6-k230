#!/usr/bin/env python3
"""Inspect, plan, flash and verify a K230 SD card bundle (Linux, 512-byte sectors)."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import zlib

import sd_image

ROOT = Path(__file__).resolve().parents[2]
FORMAT = 'xv6-k230-sd-card-v1'
IMAGE_SECTORS = 256 * 1024 * 1024 // 512
MIN_SECTORS = 4 * 1024 * 1024 * 1024 // 512
ROOT_LAST = IMAGE_SECTORS - 34
CHUNK = 1024 * 1024


def sha256(stream):
    stream.seek(0)
    result = hashlib.sha256()
    while data := stream.read(CHUNK):
        result.update(data)
    stream.seek(0)
    return result.hexdigest()


def metadata(sectors):
    """Keep partition bounds fixed; place GPT backup at the actual card end."""
    if sectors < IMAGE_SECTORS or sectors > 0x100000000:
        raise ValueError('Unsupported card geometry')
    parts = sd_image.metadata(sectors)
    entries = parts[2]
    struct.pack_into('<Q', entries, 128 + 40, ROOT_LAST)
    crc = zlib.crc32(entries)
    for lba in (1, sectors - 1):
        header = parts[lba]
        struct.pack_into('<Q', header, 40, 0xf000)  # protect ROM/SPL/U-Boot raw area
        struct.pack_into('<I', header, 88, crc)
        header[16:20] = bytes(4)
        struct.pack_into('<I', header, 16, zlib.crc32(header[:92]))
    return parts


class Bundle:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.manifest = json.loads((self.directory / 'manifest.json').read_text())
        if self.manifest.get('format') != FORMAT:
            raise ValueError('Unknown bundle format')
        self.image = self.directory / 'sdcard.img'
        self.size = IMAGE_SECTORS * 512
        if self.manifest['image']['bytes'] != self.size:
            raise ValueError('Unexpected template image size')

    @contextlib.contextmanager
    def checked_image(self):
        fd = os.open(self.image, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            status = os.fstat(fd)
            if not stat.S_ISREG(status.st_mode) or status.st_size != self.size:
                raise ValueError('Bundle image must be a regular file of the declared size')
            if sha256(stream) != self.manifest['image']['sha256']:
                raise ValueError('Bundle image SHA256 mismatch; no writes performed')
            after_hash = os.fstat(fd)
            if (status.st_size,status.st_mtime_ns,status.st_ctime_ns) != (
                    after_hash.st_size,after_hash.st_mtime_ns,after_hash.st_ctime_ns):
                raise ValueError('Bundle changed while hashing')
            for lba, data in metadata(IMAGE_SECTORS).items():
                stream.seek(lba * 512)
                if stream.read(len(data)) != data:
                    raise ValueError('Bundle GPT does not match the supported layout')
            stream.seek(0)
            yield stream
            final = os.fstat(fd)
            if (status.st_size,status.st_mtime_ns,status.st_ctime_ns) != (
                    final.st_size,final.st_mtime_ns,final.st_ctime_ns):
                raise ValueError('Bundle changed during operation; target verification is invalid')


def check_geometry(size, sector_size):
    if sector_size != 512 or size % 512:
        raise ValueError('Only 512-byte logical sectors are supported')
    sectors = size // 512
    if not MIN_SECTORS <= sectors <= 0x100000000:
        raise ValueError('First release requires a 4 GiB or larger SDHC/SDXC card, at most 2 TiB')
    return sectors


def validate_device_tree(tree):
    """Fail closed on fixed disks, partitions, mounted descendants and holders."""
    if tree.get('type') != 'disk' or not tree.get('rm') or tree.get('ro'):
        raise ValueError('Target must be a writable removable whole disk')
    check_geometry(int(tree['size']), int(tree['log-sec']))

    def visit(node):
        if node.get('mountpoints') and any(node['mountpoints']):
            raise ValueError('Target or a descendant is mounted/in use (including swap)')
        for child in node.get('children', []):
            if child.get('type') != 'part':
                raise ValueError('Target has non-partition descendants/holders')
            visit(child)
    visit(tree)


def device_tree(path):
    result = subprocess.check_output([
        # util-linux emits a flat JSON list without NAME unless --tree is
        # explicit. Preserve children so mounted partitions cannot be missed.
        'lsblk', '--json', '--tree', '--bytes', '--output',
        'PATH,TYPE,SIZE,RO,RM,MOUNTPOINTS,MODEL,SERIAL,LOG-SEC', str(path)], text=True)
    devices = json.loads(result)['blockdevices']
    if len(devices) != 1 or Path(devices[0]['path']).resolve() != path:
        raise ValueError('Ambiguous target identity')
    return devices[0]


@contextlib.contextmanager
def target(path, write, regular=False):
    path = Path(path)
    if path.is_symlink():
        raise ValueError('Use the actual target path, not a symbolic link')
    path = path.resolve(strict=True)
    before = path.stat()
    tree = None
    if regular:
        if not path.is_relative_to(ROOT / '.local') or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError('Test target must be a single-link regular file inside repository .local')
    else:
        if not stat.S_ISBLK(before.st_mode):
            raise ValueError('--device requires a block device (use --file for isolated file tests)')
        tree = device_tree(path)
        validate_device_tree(tree)
    flags = os.O_RDWR if write else os.O_RDONLY
    if not regular:
        flags |= os.O_EXCL  # Linux block-device exclusive claim prevents concurrent mounts.
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        current = os.fstat(fd)
        if (before.st_dev, before.st_ino, before.st_rdev) != (current.st_dev, current.st_ino, current.st_rdev):
            raise ValueError('Target changed while opening')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if regular:
            size, logical = current.st_size, 512
        else:
            size = struct.unpack('Q', fcntl.ioctl(fd, 0x80081272, bytes(8)))[0]  # BLKGETSIZE64
            logical = struct.unpack('I', fcntl.ioctl(fd, 0x1268, bytes(4)))[0]  # BLKSSZGET
            after = device_tree(path)
            validate_device_tree(after)
            if after != tree or int(after['size']) != size:
                raise ValueError('Target identity/state changed while opening')
            sysdev = Path('/sys/dev/block') / f'{os.major(current.st_rdev)}:{os.minor(current.st_rdev)}'
            if (sysdev / 'partition').exists():
                raise ValueError('Refusing a partition target')
            for node in [sysdev, *sysdev.glob('*')]:
                holders = node / 'holders'
                if holders.is_dir() and any(holders.iterdir()):
                    raise ValueError('Target or partition has active holders')
        yield fd, check_geometry(size, logical), tree or {'path':str(path), 'type':'test-file', 'size':size}
    finally:
        os.close(fd)


def expected_chunks(stream, sectors):
    """Template prefix with MBR and primary GPT patched for this target size."""
    stream.seek(0)
    patches = {lba: data for lba, data in metadata(sectors).items() if lba < 34}
    offset = 0
    while chunk := stream.read(CHUNK):
        data = bytearray(chunk)
        for lba, replacement in patches.items():
            pos = lba * 512 - offset
            if 0 <= pos < len(data):
                if pos + len(replacement) > len(data):
                    raise ValueError('Internal GPT chunk boundary error')
                data[pos:pos + len(replacement)] = replacement
        yield offset, data
        offset += len(chunk)
    for lba, data in metadata(sectors).items():
        if lba >= sectors - 33:
            yield lba * 512, data


def write_all(fd, data, offset):
    data = memoryview(data)
    while data:
        count = os.pwrite(fd, data, offset)
        if count <= 0:
            raise OSError('Short target write')
        data = data[count:]
        offset += count


def verify(stream, fd, sectors):
    for offset, data in expected_chunks(stream, sectors):
        if os.pread(fd, len(data), offset) != data:
            raise ValueError(f'Readback mismatch at byte offset 0x{offset:x}')


def operate(bundle, path, regular, action):
    if Path(path).resolve() == bundle.image.resolve():
        raise ValueError('Source image cannot also be the target')
    with bundle.checked_image() as stream, target(path, action == 'flash', regular) as (fd, sectors, description):
        plan = {'action':action, 'target':description, 'sectors':sectors,
                'template_bytes':bundle.size, 'backup_gpt_lba':sectors-1,
                'root_partition_lbas':[sd_image.ROOT_START,ROOT_LAST],
                'effect':'Replaces the entire template prefix and GPT metadata at the physical card end'}
        print(json.dumps(plan, indent=2), flush=True)
        if action == 'dry-run':
            return plan
        if action == 'flash':
            for offset, data in expected_chunks(stream, sectors):
                write_all(fd, data, offset)
            os.fsync(fd)
            if not regular:
                fcntl.ioctl(fd, 0x1261)  # BLKFLSBUF: invalidate block cache before readback.
            else:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        verify(stream, fd, sectors)
        print('PASS: template prefix, root image and both target-sized GPT copies verified', flush=True)
        return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['inspect','dry-run','flash','verify'])
    parser.add_argument('--bundle', required=True, help='Directory containing manifest.json and sdcard.img')
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--device', help='Actual removable whole-disk path, e.g. /dev/sdb')
    choice.add_argument('--file', help='Existing sparse regular test file under .local, never /dev')
    parser.add_argument('--confirm-device', help='For flash to hardware, repeat the exact --device path')
    args = parser.parse_args()
    bundle = Bundle(args.bundle)
    if args.action == 'inspect':
        with bundle.checked_image():
            print(json.dumps(bundle.manifest, indent=2))
        if args.device:
            print(json.dumps(device_tree(Path(args.device).resolve(strict=True)), indent=2))
        return
    path = args.device or args.file
    if not path:
        parser.error('Specify --device or --file')
    if args.action == 'flash' and args.device and args.confirm_device != args.device:
        parser.error('Hardware flash requires --confirm-device matching --device exactly')
    operate(bundle, path, bool(args.file), args.action)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
