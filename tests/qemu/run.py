#!/usr/bin/env python3
"""Run requested emulator/system checks and save a truthful per-step receipt."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
PYTHON = '/usr/bin/python3'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full', action='store_true')
    parser.add_argument('--model-only', action='store_true', help='Explicitly request only xv6/host checks, excluding native qtest')
    parser.add_argument('--firmware-dir', type=Path, help='Use a custom self-contained firmware directory')
    parser.add_argument('--bundle', help='Existing complete SD bundle for full image tests')
    args = parser.parse_args()
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out = ROOT / '.local/validation' / stamp
    out.mkdir(parents=True)
    receipt = {'format': 'xv6-publication-tests-v1', 'started_utc': stamp,
               'code_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
               'dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT)),
               'scope': 'xv6-model-and-host' if args.model_only else 'native-qtest-and-xv6-model-and-host',
               'suite': 'full' if args.full else 'smoke',
               'hardware': 'NOT RUN; emulator tests do not boot physical ROM/SPL/U-Boot',
               'steps': [], 'result': 'RUNNING'}
    runenv = dict(os.environ)
    if args.firmware_dir:
        runenv['FIRMWARE_DIR'] = str(args.firmware_dir.resolve())
        if 'FW_JUMP_ELF' in runenv:
            parser.error('Use either --firmware-dir or FW_JUMP_ELF, not both')

    def save():
        (out / 'result.json').write_text(json.dumps(receipt, indent=2) + '\n')

    def step(name, command):
        print('RUN', name, flush=True)
        started = time.monotonic()
        log = out / (name + '.log')
        with log.open('wb') as stream:
            stream.write(('Command: ' + repr(command) + '\n').encode()); stream.flush()
            result = subprocess.run(command, cwd=ROOT, env=runenv,
                                    stdout=stream, stderr=subprocess.STDOUT)
        record = {'name': name, 'command': command, 'exit_code': result.returncode,
                  'seconds': round(time.monotonic() - started, 2), 'log': log.name,
                  'sha256': hashlib.sha256(log.read_bytes()).hexdigest()}
        receipt['steps'].append(record)
        save()
        if result.returncode:
            print(log.read_text(errors='replace')[-6000:], file=sys.stderr)
            raise RuntimeError(f'{name} failed; see {log}')
        print('PASS', name, flush=True)

    try:
        step('qemu-environment', [PYTHON, 'tools/qemu/manage.py', 'ensure'])
        paths = json.loads((ROOT / '.local/qemu/paths.json').read_text())
        receipt['qemu'] = paths
        runenv.setdefault('QEMU', paths['binary'])
        runenv.setdefault('SD_QEMU', runenv['QEMU'])
        receipt['system_qemu'] = runenv['QEMU']
        receipt['sd_qemu'] = runenv['SD_QEMU']
        if not args.model_only:
            step('native-qtest', [PYTHON, 'tools/qemu/manage.py', 'qtest'])
        step('firmware', ['./tools/dev.sh', 'check-firmware'])
        selected_firmware = Path(runenv.get('FIRMWARE_DIR', ROOT / 'firmware/k230-dongshanpi'))
        receipt['firmware_manifest_sha256'] = hashlib.sha256((selected_firmware / 'manifest.json').read_bytes()).hexdigest()
        receipt['firmware_elf'] = runenv.get('FW_JUMP_ELF', str(selected_firmware / 'fw_jump.elf'))
        receipt['firmware_elf_sha256'] = hashlib.sha256(Path(receipt['firmware_elf']).read_bytes()).hexdigest()
        for name in ['test-host', 'smoke', 'probe-smoke', 'smoke-k230']:
            step(name, ['./tools/dev.sh', name])
        if args.full:
            for name in ['test-boot-guards', 'sdprobe-model', 'test-sdportable', 'test-sdportable-full']:
                step(name, ['./tools/dev.sh', name])
            log = ROOT / '.local/k230-sd-portable/full.log'
            count = len(re.findall(rb'^test [A-Za-z0-9_]+:', log.read_bytes(), re.M))
            if count != 74:
                raise RuntimeError(f'Expected 74 usertests, observed {count}')
            receipt['usertests'] = {'count': count, 'log_sha256': hashlib.sha256(log.read_bytes()).hexdigest()}
            bundle = args.bundle or '.local/validation-bundle-' + stamp
            if not args.bundle:
                step('build-card-image', ['./tools/dev.sh', 'build-sd-card', '--output', bundle])
            step('card-image', ['./tools/dev.sh', 'test-sd-card', '--bundle', bundle])
        receipt['result'] = 'PASS'
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        receipt['result'] = 'FAIL'
        receipt['error'] = str(exc)
        print('ERROR:', exc, file=sys.stderr)
    finally:
        save()
        print('Receipt:', out / 'result.json', flush=True)
    return 0 if receipt['result'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
