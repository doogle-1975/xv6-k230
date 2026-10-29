#!/usr/bin/env python3
"""Boot the actual xv6 image and verify shell and filesystem via QEMU's UART."""
import argparse
import os
from pathlib import Path
import re
import select
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--log', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    log = Path(args.log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [args.qemu, '-machine', 'virt', '-bios', 'none',
               '-kernel', 'kernel/kernel', '-m', '128M', '-smp', '3',
               '-nographic', '-monitor', 'none',
               '-global', 'virtio-mmio.force-legacy=false',
               '-drive', 'file=fs.img,if=none,format=raw,id=x0',
               '-device', 'virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0']
    data = bytearray()
    process = None
    with log.open('wb') as stream:
        stream.write(('Command: ' + repr(command) + '\n').encode())
        version = subprocess.check_output([args.qemu, '--version'])
        stream.write(version)
        stream.flush()
        try:
            process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

            def expect(pattern, timeout=30):
                deadline = time.monotonic() + timeout
                while True:
                    match = re.search(pattern, data)
                    if match:
                        del data[:match.end()]
                        return
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Timed out waiting for ' + repr(pattern))
                    readable, _, _ = select.select([process.stdout], [], [], 0.2)
                    if readable:
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            raise RuntimeError('QEMU output ended before ' + repr(pattern))
                        stream.write(chunk)
                        stream.flush()
                        data.extend(chunk)

            def send(command):
                process.stdin.write(command.encode() + b'\n')
                process.stdin.flush()

            expect(rb'init: starting sh\r?\n')
            expect(rb'\$ ')
            send('echo XV6_BOOT_OK')
            expect(rb'\r?\nXV6_BOOT_OK\r?\n')
            expect(rb'\$ ')
            send('echo XV6_FILE_OK > smoke.tmp')
            expect(rb'\$ ')
            send('cat smoke.tmp')
            expect(rb'\r?\nXV6_FILE_OK\r?\n')
            expect(rb'\$ ')
            send('rm smoke.tmp')
            expect(rb'\$ ')
            send('cat smoke.tmp')
            expect(rb'\r?\ncat: cannot open smoke.tmp\r?\n')
            expect(rb'\$ ')
            send('echo XV6_PIPE_OK | cat')
            expect(rb'\r?\nXV6_PIPE_OK\r?\n')
            expect(rb'\$ ')
            stream.write(b'\nRESULT: PASS (boot, shell, file write/read/remove, pipe)\n')
            print('PASS: boot, shell, file write/read/remove, pipe. Log:', log)
        except Exception as exc:
            stream.write(('\nRESULT: FAIL: ' + str(exc) + '\n').encode())
            raise
        finally:
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == '__main__':
    main()
