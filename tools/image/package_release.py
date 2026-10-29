#!/usr/bin/env python3
"""Export a self-contained flasher, SD image and corresponding build sources."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

import sd_card

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.firmware.bundle import Firmware, info


def digest(path):
    with path.open('rb') as stream:
        return sd_card.sha256(stream)


def acceptance(path, bundle):
    receipt = json.loads(path.read_text())
    if (receipt.get('format') != 'xv6-k230-publication-acceptance-v1' or
            receipt.get('result') != 'PASS' or receipt.get('image') != bundle.manifest['image'] or
            receipt.get('hardware_full_tests') != 74 or receipt.get('full_power_cycle_confirmed') is not True):
        raise ValueError('Acceptance must bind this image to a full hardware test and power cycle')
    for name, key in [('sd_card.py', 'flasher_sha256'), ('sd_image.py', 'sd_image_module_sha256')]:
        if digest(ROOT / 'tools/image' / name) != receipt.get(key):
            raise ValueError('Acceptance does not match the exported tool: ' + name)
    logs = []
    for record in receipt.get('logs', []):
        log = (path.parent / record['path']).resolve()
        if not log.is_relative_to(path.parent.resolve()) or digest(log) != record['sha256']:
            raise ValueError('Hardware log path/hash mismatch')
        logs.append(log)
    if not logs:
        raise ValueError('Hardware acceptance requires preserved logs')
    return receipt, logs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True)
    parser.add_argument('--output', required=True, help='New directory under .local/releases')
    parser.add_argument('--firmware-dir', type=Path, help='Optional firmware directory; must match the image snapshot')
    parser.add_argument('--acceptance', type=Path, help='Optional matching new hardware receipt; never inherit historical acceptance')
    args = parser.parse_args()
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT):
        raise ValueError('Commit source changes before exporting a release')
    out = Path(args.output).resolve()
    if not out.is_relative_to(ROOT / '.local/releases') or out == ROOT / '.local/releases':
        raise ValueError('Release output must be under repository .local/releases')
    archive = Path(str(out) + '.tar.gz')
    sums = Path(str(archive) + '.sha256')
    if any(p.exists() for p in (out, archive, sums)):
        raise ValueError('Output exists; published local artifacts are never overwritten')
    bundle = sd_card.Bundle(args.bundle)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if bundle.manifest.get('tracked_dirty') or bundle.manifest.get('code_commit') != head:
        raise ValueError('Rebuild the bundle from this clean commit before exporting corresponding sources')
    receipt, logs = acceptance(args.acceptance.resolve(), bundle) if args.acceptance else (None, [])
    snapshot = bundle.directory / 'firmware'
    if bundle.manifest.get('firmware') != {'directory': 'firmware', 'manifest': info(snapshot / 'manifest.json')}:
        raise ValueError('Bundle firmware snapshot differs from build manifest')
    firmware = Firmware(args.firmware_dir or snapshot, require_sources=True)
    firmware.check_boot()
    if (firmware.directory / 'manifest.json').read_bytes() != (snapshot / 'manifest.json').read_bytes():
        raise ValueError('Selected firmware differs from the image; rebuild the image with --firmware-dir')
    # Bind the firmware snapshot to the actual image content recorded by the builder.
    for name, segment in [('spl.bin', 'spl-primary'), ('uboot.img', 'uboot')]:
        if info(firmware.directory / name) != {k: v for k, v in bundle.manifest['segments'][segment].items() if k != 'offset'}:
            raise ValueError('Bundle uses different firmware: ' + segment)
    if info(firmware.directory / 'board.dtb') != bundle.manifest['boot_files']['board.dtb']:
        raise ValueError('Bundle uses a different board DTB')
    from formats import legacy_image
    legacy_image(bundle.directory / 'boot/fw_jump.uImage', firmware.directory / 'fw_jump.bin')
    out.parent.mkdir(parents=True, exist_ok=True)
    with bundle.checked_image(), tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        temporary = Path(temporary)
        payload = temporary / out.name
        payload.mkdir()
        shutil.copyfile(bundle.image, payload / 'sdcard.img')
        shutil.copyfile(ROOT / 'tools/image/sd_card.py', payload / 'flash_sd.py')
        shutil.copyfile(ROOT / 'tools/image/sd_image.py', payload / 'sd_image.py')
        shutil.copyfile(bundle.directory / 'manifest.json', payload / 'BUILD-MANIFEST.json')
        manifest = dict(bundle.manifest)
        # No new hardware receipt means the new image remains a candidate.
        manifest['hardware_status'] = ('PASS: matching new hardware receipt included' if receipt else
                                       'NOT RUN for this image; historical acceptance is not inherited')
        (payload / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        if receipt:
            evidence = payload / 'hardware'; evidence.mkdir()
            shutil.copyfile(args.acceptance, evidence / 'ACCEPTANCE.json')
            for log in logs:
                relative = log.relative_to(args.acceptance.resolve().parent)
                target = evidence / relative; target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(log, target)
        sources = payload / 'sources'; sources.mkdir()
        with (sources / 'xv6-k230.tar').open('wb') as stream:
            subprocess.run(['git', 'archive', '--format=tar', '--prefix=xv6-k230/', 'HEAD'], cwd=ROOT,
                           stdout=stream, check=True)
        licenses = payload / 'LICENSES'; licenses.mkdir()
        shutil.copyfile(ROOT / 'LICENSE', licenses / 'xv6.txt')
        firmware.copy_to(payload / 'firmware')
        shutil.copytree(firmware.directory / 'LICENSES', licenses / 'firmware')
        (payload / 'README.md').write_text('''# xv6-k230 SD bundle

Linux/Python 3.10+/lsblk are sufficient to flash this bundle; a RISC-V compiler is needed to rebuild xv6. No K230 SDK is required.
manifest.json states the hardware status of this exact image. Historical logs inside project sources
refer to their original image and commits and do not automatically accept this candidate.

Identify the removable reader and unmount its partitions. Replace /dev/sdX with its actual whole-disk path:

```sh
lsblk -b -o NAME,PATH,SIZE,MODEL,TRAN,RM,RO,TYPE,MOUNTPOINTS
sudo /usr/bin/python3 flash_sd.py dry-run --bundle . --device /dev/sdX
sudo /usr/bin/python3 flash_sd.py flash --bundle . --device /dev/sdX --confirm-device /dev/sdX
sudo /usr/bin/python3 flash_sd.py verify --bundle . --device /dev/sdX
sync
udisksctl power-off -b /dev/sdX
```

Flashing replaces card contents. Run each step only after the previous one succeeds. Use a >=4 GiB
SDHC/SDXC card with 512-byte logical sectors. Power the board off, insert the card and select SD boot.
Expect XV6_SD_ONLY_BOOT followed by an xv6 shell. Create a file, sync, fully power-cycle and read it back.
Run usertests to validate 68 quick + 6 slow cases. One CPU, 1-bit PIO, 2000 filesystem blocks.

sources/ includes the project tree with its default firmware. firmware/ preserves the exact selected
firmware, corresponding source archives, configuration and transitive board DTS inputs.
LICENSES/ contains component license texts. Follow docs/guides to rebuild without a K230 SDK.
SHA256SUMS checks file integrity; BUILD-MANIFEST.json preserves build-time provenance.
Normal sync before power loss has been tested historically; power failure during writes is outside scope.
''')
        package = {'code_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                   'image_sha256': manifest['image']['sha256'],
                   'hardware_status': manifest['hardware_status'],
                   'flasher_sha256': digest(payload / 'flash_sd.py')}
        (payload / 'PACKAGE.json').write_text(json.dumps(package, indent=2) + '\n')
        files = sorted(path for path in payload.rglob('*') if path.is_file())
        (payload / 'SHA256SUMS').write_text(''.join(digest(path) + '  ' + str(path.relative_to(payload)) + '\n' for path in files))
        subprocess.run(['/usr/bin/python3', '-B', str(payload / 'flash_sd.py'), 'inspect', '--bundle', str(payload)],
                       cwd='/tmp', stdout=subprocess.DEVNULL, check=True)
        packed = temporary / archive.name
        with tarfile.open(packed, 'w:gz') as stream:
            stream.add(payload, arcname=out.name)
        payload.rename(out)
        packed.rename(archive)
    sums.write_text(digest(archive) + '  ' + archive.name + '\n')
    print(json.dumps({'directory': str(out), 'archive': str(archive),
                      'archive_sha256': digest(archive), 'hardware_status': manifest['hardware_status']}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit('ERROR: ' + str(exc))
