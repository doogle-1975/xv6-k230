#!/usr/bin/env python3
"""Exercise the shared SD PIO driver against a patched K230 QEMU and synthetic SDHC."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--firmware', required=True)
    args = parser.parse_args()
    out = ROOT / '.local/sdprobe-qemu'
    out.mkdir(parents=True, exist_ok=True)
    image = out / 'synthetic-sd.img'
    block0 = bytearray(512)
    block0[450] = 0xee
    block0[454:458] = (1).to_bytes(4, 'little')
    block0[458:462] = (8388608 - 1).to_bytes(4, 'little')
    block0[510:512] = b'\x55\xaa'
    block2048 = bytes((i * 29 + 0x73) & 255 for i in range(512))
    # Synthetic protective MBR only, not a valid GPT filesystem image.
    with image.open('wb') as stream:
        stream.truncate(4 * 1024**3)  # SDHC capacity; sparse, never a host device.
        stream.write(block0)
        stream.seek(2048 * 512)
        stream.write(block2048)
    expected = {0: zlib.crc32(block0), 2048: zlib.crc32(block2048)}
    assert expected == {0: 0x3b940a43, 2048: 0x2e8bfe0e}
    command = [args.qemu, '-machine', 'k230', '-m', '2G', '-smp', '1',
               '-nographic', '-monitor', 'none', '-bios', args.firmware,
               '-kernel', str(out / 'sdprobe.elf'), '-dtb', str(out / 'k230.dtb'),
               '-drive', 'if=sd,index=1,format=raw,snapshot=on,file=' + str(image)]
    data = bytearray()
    process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env={**os.environ, 'TMPDIR': str(out)})
    try:
        deadline = time.monotonic() + 30
        while b'SD_READONLY_MODEL_PASS (synthetic card image)\r\n' not in data:
            if time.monotonic() >= deadline:
                raise RuntimeError('Timed out; see .local/sdprobe-qemu/model.log')
            ready, _, _ = select.select([process.stdout], [], [], 0.2)
            if ready:
                block = os.read(process.stdout.fileno(), 65536)
                if not block:
                    raise RuntimeError('QEMU exited early')
                data.extend(block)
                if b'SD_PROBE_FAIL' in data or b'SD_PROBE_TRAP' in data:
                    raise RuntimeError('SD PIO model probe failed; see log')
        if data.count(b'sd: LBA=') != 3 or b'product=QEMU!' not in data:
            raise RuntimeError('Missing card identity or read evidence')
        with image.open('rb') as stream:
            assert stream.read(512) == block0
            stream.seek(2048 * 512)
            assert stream.read(512) == block2048
        (out / 'result.json').write_text(json.dumps({
            'qemu': str(Path(args.qemu).resolve()),
            'qemu_sha256': hashlib.sha256(Path(args.qemu).read_bytes()).hexdigest(),
            'probe_sha256': hashlib.sha256((out / 'sdprobe.bin').read_bytes()).hexdigest(),
            'model_card': '4 GiB sparse synthetic SDHC, temporary snapshot overlay',
            'expected_crc32': {str(k): f'{v:08x}' for k, v in expected.items()},
            'result': 'PASS: shared driver reads 0/2048/0 with independent host CRC oracle',
        }, indent=2) + '\n')
        data.extend(b'\nRESULT: PASS (SDHC identification, three PIO reads, image unchanged)\n')
        print('PASS: shared SD PIO driver on patched K230 QEMU')
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        (out / 'model.log').write_bytes(('Command: ' + repr(command) + '\n').encode() + data)


if __name__ == '__main__':
    main()
