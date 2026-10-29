#!/usr/bin/env python3
"""Verify the K230 S-mode probe with the bundled OpenSBI firmware."""
import argparse
import os
from pathlib import Path
import select
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--firmware', required=True)
    parser.add_argument('--log', default='.local/k230-probe.log')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    log = Path(args.log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    command = [args.qemu, '-machine', 'k230', '-bios', args.firmware,
               '-kernel', '.local/probe-k230-qemu/probe.elf',
               '-dtb', '.local/probe-k230-qemu/k230.dtb',
               '-m', '2G', '-smp', '1', '-nographic', '-monitor', 'none']
    data = bytearray()
    with log.open('wb') as stream:
        stream.write(('Command: ' + repr(command) + '\n').encode())
        stream.write(subprocess.check_output([args.qemu, '--version']))
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 20
            while b'PROBE_TIMER_PASS' not in data:
                if time.monotonic() >= deadline:
                    raise RuntimeError('K230 probe timed out')
                ready, _, _ = select.select([process.stdout], [], [], 0.2)
                if not ready:
                    continue
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError('QEMU exited before probe completed')
                stream.write(chunk)
                stream.flush()
                data.extend(chunk)
                if b'PROBE_FAIL' in data or b'PROBE_TRAP' in data:
                    raise RuntimeError('Probe reported failure or unexpected trap')
            for marker in (b'K230_XV6_SMODE_PROBE', b'tick=0x0000000000000003',
                           b'dtb=0x0000000002200000', b'satp=0x0000000000000000'):
                if marker not in data:
                    raise RuntimeError('Missing expected output: ' + repr(marker))
            stream.write(b'\nRESULT: PASS (K230 S-mode entry, UART, SBI TIME, 8 ticks)\n')
            print('PASS: K230 probe. Log:', log)
        except Exception as exc:
            stream.write(('\nRESULT: FAIL: ' + str(exc) + '\n').encode())
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    main()
