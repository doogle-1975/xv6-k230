#!/usr/bin/env python3
"""Download and privately install the pinned, tested Xuantie toolchain."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'tools/toolchain/lock.json').read_text())
INSTALL = ROOT / '.local/toolchains'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def verify_archive(path):
    if digest(path) != LOCK['sha256']:
        raise ValueError('Toolchain archive SHA256 mismatch: ' + str(path))


def verify_tools(directory):
    for name, wanted in LOCK['tools_sha256'].items():
        if digest(directory / name) != wanted:
            raise ValueError('Toolchain binary differs from locked archive: ' + name)
    gcc = directory / 'bin' / (LOCK['target'] + '-gcc')
    version = subprocess.check_output([str(gcc), '--version'], text=True).splitlines()[0]
    target = subprocess.check_output([str(gcc), '-dumpmachine'], text=True).strip()
    if target != LOCK['target'] or LOCK['version_marker'] not in version:
        raise ValueError('Unexpected compiler target/version')
    with tempfile.TemporaryDirectory(dir=INSTALL) as temporary:
        output = Path(temporary) / 'probe.o'
        subprocess.run([str(gcc), '-march=rv64imac_zicsr_zifencei', '-mabi=lp64',
                        '-ffreestanding', '-x', 'c', '-c', '-o', str(output), '-'],
                       input=b'int k230_toolchain_probe(void) { return 230; }\n', check=True)
        elf = output.read_bytes()
        if elf[:6] != b'\x7fELF\x02\x01' or int.from_bytes(elf[18:20], 'little') != 243:
            raise ValueError('Compiler did not produce little-endian RISC-V ELF64')
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='Use an existing archive without network access')
    parser.add_argument('--url', default=LOCK['url'], help='HTTPS mirror or file:// transport; fixed SHA256 still mandatory')
    args = parser.parse_args()
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'amd64'):
        raise ValueError('This fixed toolchain package supports Linux x86_64 hosts')
    if urlparse(args.url).scheme not in ('https', 'file'):
        raise ValueError('Toolchain URL must use HTTPS (or file:// for offline transport tests)')
    archive = args.archive.resolve() if args.archive else None
    if archive:
        verify_archive(archive)
    INSTALL.mkdir(parents=True, exist_ok=True)
    destination = INSTALL / LOCK['name']
    if destination.exists():
        if not (destination / 'xv6-install.json').is_file():
            raise ValueError('Unowned installation exists; preserve it before retrying')
        version = verify_tools(destination)
        print('Using verified cached toolchain:', destination)
    else:
        if not archive:
            cache = ROOT / '.cache/toolchains'
            cache.mkdir(parents=True, exist_ok=True)
            archive = cache / LOCK['archive']
            if not archive.exists():
                partial = archive.with_suffix(archive.suffix + '.part')
                subprocess.run(['curl', '--fail', '--location', '--http1.1',
                                '--retry', '5', '--retry-delay', '2', '--connect-timeout', '15',
                                '--continue-at', '-', '--output', str(partial), args.url], check=True)
                verify_archive(partial)
                partial.rename(archive)
            else:
                verify_archive(archive)
        with tempfile.TemporaryDirectory(prefix='.install-', dir=INSTALL) as temporary:
            temporary = Path(temporary)
            # Authenticate before extracting. The package includes trusted internal symlinks.
            verify_archive(archive)
            subprocess.run(['tar', '--no-same-owner', '-xf', str(archive), '-C', str(temporary)], check=True)
            source = temporary / LOCK['name']
            version = verify_tools(source)
            (source / 'xv6-install.json').write_text(json.dumps({
                'archive_sha256': LOCK['sha256'], 'version': version,
                'tools_sha256': LOCK['tools_sha256']}, indent=2) + '\n')
            source.rename(destination)
    paths = {'format': 'xv6-toolchain-v1', 'archive_sha256': LOCK['sha256'],
             'relative_prefix': LOCK['name'] + '/bin/' + LOCK['target'] + '-',
             'version': version}
    (INSTALL / 'paths.json').write_text(json.dumps(paths, indent=2) + '\n')
    print('PASS: compiler identity and RV64 object compilation')
    print('Project scripts will select this private toolchain automatically.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit('ERROR: ' + str(exc))
