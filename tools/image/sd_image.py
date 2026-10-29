#!/usr/bin/env python3
"""Create synthetic GPT SD images under .local; never opens a host block device."""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import struct
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[2]
LINUX_GUID = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4').bytes_le
ROOT_GUID = uuid.UUID('d6a59472-1101-410a-8c0e-12e700b903dd').bytes_le
DISK_GUID = uuid.UUID('04ae6889-9663-4384-a6c0-21704d033b5a').bytes_le
BOOT_GUID = uuid.UUID('fb72c68c-a0a2-43f4-bdf7-570361cfb370').bytes_le
ROOT_START = 0x40000


def header(at, other, sectors, entries_lba, array_crc):
    b = bytearray(512)
    struct.pack_into('<8sIIIIQQQQ16sQIII', b, 0, b'EFI PART', 0x10000,
                     92, 0, 0, at, other, 34, sectors - 34, DISK_GUID,
                     entries_lba, 128, 128, array_crc)
    struct.pack_into('<I', b, 16, zlib.crc32(b[:92]))
    return b


def metadata(sectors=8388608):
    if sectors < ROOT_START + 4096:
        raise ValueError('Synthetic image too small')
    mbr = bytearray(512)
    mbr[450] = 0xee
    struct.pack_into('<II', mbr, 454, 1, min(sectors - 1, 0xffffffff))
    mbr[510:512] = b'\x55\xaa'
    entries = bytearray(16384)
    for index, name, guid, first, last in [
            (0, 'boot', BOOT_GUID, 0xf000, 0x36fff),
            (1, 'rootfs', ROOT_GUID, ROOT_START, sectors - 34)]:
        struct.pack_into('<16s16sQQQ72s', entries, index * 128,
                         LINUX_GUID, guid, first, last, 0, name.encode('utf-16le'))
    crc = zlib.crc32(entries)
    return {0: mbr, 1: header(1, sectors - 1, sectors, 2, crc),
            2: entries, sectors - 33: entries,
            sectors - 1: header(sectors - 1, 1, sectors, sectors - 33, crc)}


def create(path, fs=None, sectors=8388608):
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT / '.local'):
        raise ValueError('Image destination must be under this repository .local')
    if path.exists() and not stat.S_ISREG(path.stat().st_mode):
        raise ValueError('Image destination must be a regular file')
    path.parent.mkdir(parents=True, exist_ok=True)
    image = None if fs is None else Path(fs).read_bytes()
    if image is not None and len(image) != 2000 * 1024:
        raise ValueError('Expected a 2000-block xv6 filesystem')
    blocks = metadata(sectors)
    with path.open('wb') as stream:
        stream.truncate(sectors * 512)
        for lba, data in blocks.items():
            stream.seek(lba * 512)
            stream.write(data)
        if image is not None:
            stream.seek(ROOT_START * 512)
            stream.write(image)
    record = {'format': 'synthetic-k230-gpt-v1', 'sectors': sectors,
              'root_first_lba': ROOT_START, 'root_last_lba': sectors - 34,
              'root_guid': str(uuid.UUID(bytes_le=ROOT_GUID)),
              'metadata': {str(k): {'bytes': len(v), 'crc32': f'{zlib.crc32(v):08x}'}
                           for k, v in blocks.items()}}
    if image is not None:
        record['fs_sha256'] = hashlib.sha256(image).hexdigest()
    path.with_suffix('.json').write_text(json.dumps(record, indent=2) + '\n')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output')
    parser.add_argument('--fs')
    args = parser.parse_args()
    print(json.dumps(create(args.output, args.fs), indent=2))
