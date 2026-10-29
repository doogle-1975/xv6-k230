#!/usr/bin/env python3
"""Optionally rebuild the bundled firmware from its complete sources, without an SDK."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.firmware.bundle import DEFAULT, Firmware, info


def source_hash(source):
    h = hashlib.sha256()
    for path in sorted(source.rglob('*')):
        if not path.is_file() or any(p in ('.git', '__pycache__') for p in path.relative_to(source).parts):
            continue
        h.update(str(path.relative_to(source)).encode() + b'\0' + info(path)['sha256'].encode())
    return h.hexdigest()


def extract(archive, destination):
    destination = destination.resolve()
    destination.mkdir()
    with tarfile.open(archive) as stream:
        for member in stream.getmembers():
            target = destination / member.name
            if not target.resolve().is_relative_to(destination) or member.isdev():
                raise ValueError('Unsafe source archive member: ' + member.name)
            if member.issym() or member.islnk():
                link = (target.parent if member.issym() else destination) / member.linkname
                if not link.resolve().is_relative_to(destination):
                    raise ValueError('Source archive link escapes extraction directory')
        # Recheck each target after preceding members create symlinks. Some Ubuntu
        # Python 3.10 data_filter backports resolve relative links against the archive
        # root instead of the link's parent; use our checked filter consistently.
        def checked(member, path):
            target = destination / member.name
            if (not target.resolve().is_relative_to(destination) or
                    not (member.isfile() or member.isdir() or member.issym() or member.islnk())):
                raise ValueError('Unsafe extraction target: ' + member.name)
            if member.issym() or member.islnk():
                link = (target.parent if member.issym() else destination) / member.linkname
                if not link.resolve().is_relative_to(destination):
                    raise ValueError('Unsafe extraction link: ' + member.name)
            return member
        if hasattr(tarfile, 'data_filter'):
            stream.extractall(destination, filter=checked)
        else:
            for member in stream.getmembers():
                checked(member, destination)
                stream.extract(member, destination)


def run(command, log):
    print('+', ' '.join(map(str, command)), flush=True)
    with log.open('ab') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                env={**os.environ, 'PYTHONNOUSERSITE': '1'})
    if result.returncode:
        raise RuntimeError('Build failed: ' + str(log) + '\n' + log.read_text(errors='replace')[-4000:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-dir', type=Path,
                        default=Path(os.environ.get('FIRMWARE_DIR', DEFAULT)))
    parser.add_argument('--output', type=Path, required=True, help='New directory under .local')
    args = parser.parse_args()
    firmware = Firmware(args.firmware_dir, require_sources=True)
    firmware.check_boot()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / '.local') or out == ROOT / '.local':
        raise ValueError('Choose a new firmware output directory under .local')
    out.parent.mkdir(parents=True, exist_ok=True)
    cross = os.environ.get('TOOLPREFIX', 'riscv64-linux-gnu-')
    jobs = '-j' + os.environ.get('JOBS', '4')
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='firmware-build-') as temporary:
        work = Path(temporary)
        result = work / 'result'
        firmware.copy_to(result)
        for component, dirname in [('opensbi', 'opensbi-1.4'), ('uboot', 'u-boot-2022.10')]:
            extract(firmware.directory / f'sources/{component}.tar.gz', work / component)
            source = work / component / dirname
            record = json.loads((result / f'sources/{component}-build.json').read_text())
            if source_hash(source) != record['source_tree_sha256']:
                raise ValueError('Source archive/tree fingerprint mismatch: ' + component)
            build = work / (component + '-output'); build.mkdir()
            command = ['make', '-C', str(source), f'O={build}', f'CROSS_COMPILE={cross}']
            log = out.parent / (out.name + '-' + component + '.log')
            if component == 'opensbi':
                run([*command, jobs, 'PLATFORM=generic', 'FW_TEXT_START=0',
                     'FW_JUMP=y', 'FW_PAYLOAD=n', 'FW_DYNAMIC=n'], log)
                mapping = {'fw_jump.bin': 'platform/generic/firmware/fw_jump.bin',
                           'fw_jump.elf': 'platform/generic/firmware/fw_jump.elf'}
            else:
                shutil.copyfile(firmware.directory / 'uboot.config', build / '.config')
                run([*command, 'olddefconfig'], log)
                run([*command, jobs, 'PYTHON=/usr/bin/python3', 'PYTHON3=/usr/bin/python3'], log)
                mapping = {'spl.bin': 'u-boot-spl-k230.bin', 'uboot.img': 'fn_u-boot.img',
                           'uboot.config': '.config'}
            for name, built in mapping.items():
                shutil.copyfile(build / built, result / name)
            record = {'source_tree_sha256': source_hash(source),
                      'compiler': subprocess.check_output([cross + 'gcc', '--version'], text=True).splitlines()[0],
                      'outputs': {name: info(result / name)['sha256'] for name in mapping},
                      'recipe': 'tools/firmware/build.py; bundled source + uboot.config',
                      'hardware_status': 'NOT RUN: fresh firmware rebuild'}
            (result / f'sources/{component}-build.json').write_text(json.dumps(record, indent=2) + '\n')
        extract(firmware.directory / 'sources/board-dts.tar.gz', work / 'board')
        board = work / 'board/linux-dts'
        dts = board / 'arch/riscv/boot/dts/canaan/k230-canmv-dongshanpi.dts'
        with (work / 'board.pp.dts').open('wb') as stream:
            subprocess.run(['gcc', '-E', '-nostdinc', '-undef', '-D__DTS__', '-x',
                            'assembler-with-cpp', '-I', str(board / 'include'), str(dts)],
                           stdout=stream, check=True)
        subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', str(result / 'board.dtb'),
                        str(work / 'board.pp.dts')], check=True)
        board_record = json.loads((result / 'sources/board-source.json').read_text())
        board_record['dtb_sha256'] = info(result / 'board.dtb')['sha256']
        (result / 'sources/board-source.json').write_text(json.dumps(board_record, indent=2) + '\n')
        manifest = firmware.manifest
        manifest['origin'] = {'note': 'Rebuilt from bundled source archives; no SDK inputs required'}
        manifest['hardware_status'] = 'NOT RUN: fresh firmware rebuild'
        manifest['files'] = {name: info(result / name) for name in manifest['files']}
        (result / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        Firmware(result, require_sources=True).check_boot()
        result.rename(out)
    print('Built self-contained firmware:', out)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit('ERROR: ' + str(exc))
