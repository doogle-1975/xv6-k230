#!/usr/bin/env python3
"""Shared K230 SD bundle layout and input verification (512-byte sectors)."""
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
