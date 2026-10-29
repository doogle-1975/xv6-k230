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
    parser.add_argument('--machine', choices=('virt', 'k230'), default='virt')
    parser.add_argument('--firmware')
    parser.add_argument('--dtb', default='.local/k230/k230.dtb')
    parser.add_argument('--kernel', help='Override the K230 kernel ELF')
    parser.add_argument('--sd-image', help='Attach a raw SD image to K230 slot 1')
    parser.add_argument('--usertest', action='append', default=[],
                        help='Run this upstream usertests case after the shell checks')
    parser.add_argument('--suite', choices=('quick', 'full'),
                        help='Run upstream usertests -q or usertests (up to 30 minutes)')
    args = parser.parse_args()
    if args.suite and args.usertest:
        parser.error('--suite and --usertest are mutually exclusive')
    root = Path(__file__).resolve().parents[2]
    log = Path(args.log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [args.qemu, '-machine', 'virt', '-bios', 'none',
               '-kernel', 'kernel/kernel', '-m', '128M', '-smp', '3',
               '-nographic', '-monitor', 'none',
               '-global', 'virtio-mmio.force-legacy=false',
               '-drive', 'file=fs.img,if=none,format=raw,id=x0',
               '-device', 'virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0']
    if args.machine == 'k230':
        if not args.firmware:
            parser.error('--firmware is required for k230')
        command = [args.qemu, '-machine', 'k230', '-bios', args.firmware,
                   '-kernel', args.kernel or '.local/k230/kernel.elf', '-dtb', args.dtb,
                   '-m', '2G', '-smp', '1', '-nographic', '-monitor', 'none']
        if args.sd_image:
            command += ['-drive', 'if=sd,index=1,format=raw,file=' + str(Path(args.sd_image).resolve())]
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
                    if b'panic:' in data or b'SOME TESTS FAILED' in data or b'FAILED --' in data:
                        raise RuntimeError('Kernel panic or usertests failure; see UART log')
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
            for name in args.usertest:
                if not re.fullmatch(r'[A-Za-z0-9_]+', name):
                    raise ValueError('Invalid usertest name')
                send('usertests ' + name)
                expect(rb'\r?\nALL TESTS PASSED\r?\n', timeout=180)
                expect(rb'\$ ')
            if args.suite:
                send('usertests -q' if args.suite == 'quick' else 'usertests')
                expect(rb'\r?\nALL TESTS PASSED\r?\n', timeout=1800)
                expect(rb'\$ ')
                stream.write(('\nUSERTESTS SUITE: PASS ' + args.suite + '\n').encode())
            if args.usertest:
                stream.write(('\nUSERTESTS: PASS ' + ', '.join(args.usertest) + '\n').encode())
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
