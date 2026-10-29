#!/usr/bin/env python3
"""Test portable SD roots on two card sizes, persistence and identity rejections."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/image'))
import sd_image
from sdroot import Board, inspect_files, metadata_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '.local/k230-sd-portable'


def boot(args, image, label):
    return Board(args, image, label, kernel=OUT/'kernel.elf',
                 dtb=OUT/'k230.dtb', output=OUT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--firmware', required=True)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = (8388608, 16777216)  # 4/8 GiB SDHC, both differ from real SK32G.
    results = []
    for sectors in sizes:
        image = OUT/f'portable-{sectors}.img'
        sd_image.create(image, OUT/'fs.img', sectors=sectors)
        sentinel = bytes((i*23+11)&255 for i in range(512))
        guards = [sd_image.ROOT_START-1, sd_image.ROOT_START+4000]
        with image.open('r+b') as stream:
            for lba in guards:
                stream.seek(lba*512); stream.write(sentinel)
        before = metadata_hash(image)
        for number in (1, 2):
            board = boot(args, image, f'portable-{sectors}-boot{number}')
            try:
                board.shell()
                if number == 2:
                    board.send('cat sdkeep1.txt')
                    board.expect(rb'\nPORTABLE_ONE\r?\n'); board.expect(rb'\$ ')
                board.send('echo '+('PORTABLE_ONE > sdkeep1.txt' if number == 1
                                   else 'PORTABLE_TWO > sdkeep2.txt'))
                board.expect(rb'\$ '); board.send('sync'); board.expect(rb'\$ ')
            finally:
                board.close()
            files = inspect_files(image)
            assert files['sdkeep1.txt'] == 'PORTABLE_ONE\n'
            if number == 2:
                assert files['sdkeep2.txt'] == 'PORTABLE_TWO\n'
            assert metadata_hash(image) == before
            with image.open('rb') as stream:
                for lba in guards:
                    stream.seek(lba*512); assert stream.read(512) == sentinel
        results.append({'sectors':sectors, 'files':files, 'metadata_sha256':before})
        print('PASS portable card:', sectors, 'sectors; two boots, host file reads, boundary guards')
    cases = [('sdsc', b'only SDHC/SDXC block addressing supported'),
             ('guid', b'panic: SD root partition identity mismatch'),
             ('first', b'panic: SD root partition identity mismatch'),
             ('gpt', b'panic: SD root GPT'),
             ('superblock', b'panic: SD root requires a valid xv6 filesystem image')]
    for damage, expected in cases:
        image = OUT/f'reject-{damage}.img'
        sectors = 524288 if damage == 'sdsc' else sizes[0]
        sd_image.create(image, OUT/'fs.img', sectors=sectors)
        with image.open('r+b') as stream:
            if damage in ('guid', 'first'):
                parts = sd_image.metadata(sectors)
                entries = parts[2]
                if damage == 'guid':
                    entries[128+16] ^= 1
                else:
                    struct.pack_into('<Q', entries, 128+32, sd_image.ROOT_START+1)
                crc = zlib.crc32(entries)
                for lba, data in [(2, entries), (sectors-33, entries),
                                  (1, sd_image.header(1,sectors-1,sectors,2,crc)),
                                  (sectors-1, sd_image.header(sectors-1,1,sectors,sectors-33,crc))]:
                    stream.seek(lba*512); stream.write(data)
            elif damage != 'sdsc':
                stream.seek(512+16 if damage == 'gpt' else sd_image.ROOT_START*512+1024)
                stream.write(bytes(4))
            stream.seek(sd_image.ROOT_START*512)
            before = stream.read(2000*1024)
        board = boot(args, image, f'reject-{damage}')
        try:
            board.expect(expected, permit_panic=True)
        finally:
            board.close()
        with image.open('rb') as stream:
            stream.seek(sd_image.ROOT_START*512)
            assert stream.read(2000*1024) == before
        image.unlink()
        print('PASS portable rejection:', damage, '(root bytes unchanged)')
    (OUT/'portable-result.json').write_text(json.dumps({
        'result':'PASS', 'card_sizes':results, 'rejections':[n for n,_ in cases],
        'kernel_sha256':hashlib.sha256((OUT/'kernel.bin').read_bytes()).hexdigest(),
        'hardware':'NOT RUN for this new build; model capacities do not establish physical card compatibility'}, indent=2)+'\n')


if __name__ == '__main__':
    main()
