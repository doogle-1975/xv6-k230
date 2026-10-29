#!/usr/bin/env python3
"""Independent GPT CRC/geometry fault cases against the C parser."""
import os
from pathlib import Path
import struct
import subprocess
import zlib
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/image'))
import sd_image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '.local/gpt-tests'
SECTORS = 8388608


def fix_header(b):
    struct.pack_into('<I', b, 16, 0)
    struct.pack_into('<I', b, 16, zlib.crc32(b[:struct.unpack_from('<I', b, 12)[0]]))


def table_edit(blocks, offset, value):
    for lba in (2, SECTORS - 33):
        blocks[lba][offset:offset + len(value)] = value
    crc = zlib.crc32(blocks[2])
    for lba in (1, SECTORS - 1):
        struct.pack_into('<I', blocks[lba], 88, crc)
        fix_header(blocks[lba])


def header_edit(blocks, at, offset, fmt, value):
    struct.pack_into(fmt, blocks[at], offset, value)
    fix_header(blocks[at])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checker = OUT / 'check'
    subprocess.run(['gcc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I.',
                    '-fsanitize=address,undefined', '-fno-pie', '-no-pie', '-o', str(checker),
                    'tests/host/gpt_check.c', 'platform/k230/gpt.c', 'platform/k230/sd_pio.c'],
                   cwd=ROOT, check=True)
    cases = [
        ('valid', lambda b: None, True),
        ('sdk-first-usable', lambda b: [header_edit(b, k, 40, '<Q', 0xf000) for k in (1, SECTORS-1)], True),
        ('mbr-signature', lambda b: b[0].__setitem__(510, 0), False),
        ('hybrid-mbr', lambda b: b[0].__setitem__(466, 0x83), False),
        ('protective-size', lambda b: struct.pack_into('<I', b[0], 458, 100), False),
        ('header-crc', lambda b: b[1].__setitem__(16, b[1][16] ^ 1), False),
        ('backup-crc', lambda b: b[SECTORS-1].__setitem__(16, b[SECTORS-1][16] ^ 1), False),
        ('revision', lambda b: header_edit(b, 1, 8, '<I', 0x20000), False),
        ('current-lba', lambda b: header_edit(b, 1, 24, '<Q', 2), False),
        ('entry-count', lambda b: header_edit(b, 1, 80, '<I', 129), False),
        ('entry-size', lambda b: header_edit(b, 1, 84, '<I', 256), False),
        ('array-differs', lambda b: b[2].__setitem__(0, b[2][0] ^ 1), False),
        ('array-crc', lambda b: [b[k].__setitem__(0, b[k][0] ^ 1) for k in (2,SECTORS-33)], False),
        ('disk-guid', lambda b: header_edit(b, SECTORS-1, 56, '<I', 0), False),
        ('table-overflow', lambda b: header_edit(b, 1, 72, '<Q', (1 << 64) - 16), False),
        ('table-collides', lambda b: header_edit(b, 1, 72, '<Q', 3), False),
        ('partition-overlap', lambda b: table_edit(b, 160, struct.pack('<Q', 0xf000)), False),
        ('partition-bounds', lambda b: table_edit(b, 168, struct.pack('<Q', SECTORS)), False),
        ('partition-guid', lambda b: table_edit(b, 144, sd_image.BOOT_GUID), False),
        ('partition-type', lambda b: table_edit(b, 128, bytes([1]) * 16), False),
        ('partition-name', lambda b: table_edit(b, 184, 'other!'.encode('utf-16le')), False),
        ('partition-readonly', lambda b: table_edit(b, 176, struct.pack('<Q', 1 << 60)), False),
        ('partition-missing', lambda b: table_edit(b, 128, bytes(128)), False),
    ]
    report = []
    for name, mutate, accept in cases:
        blocks = {k: bytearray(v) for k, v in sd_image.metadata(SECTORS).items()}
        mutate(blocks)
        image = OUT / (name + '.img')
        with image.open('wb') as stream:
            stream.truncate(SECTORS * 512)
            for lba, data in blocks.items():
                stream.seek(lba * 512)
                stream.write(data)
        result = subprocess.run([str(checker), str(image), str(SECTORS)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                env={**os.environ, 'ASAN_OPTIONS':'detect_leaks=0'}, text=True)
        if result.returncode != (0 if accept else 1):
            raise RuntimeError(name + ': ' + result.stdout)
        report.append(name + ': ' + result.stdout.strip())
        image.unlink()
    (OUT / 'tests.log').write_text('\n'.join(report) + '\n')
    print('\n'.join(report))


if __name__ == '__main__':
    main()
