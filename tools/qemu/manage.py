#!/usr/bin/env python3
"""Prepare one pinned, privately built QEMU; never install system-wide."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'tools/qemu/lock.json').read_text())
CONFIGURE = ['--target-list=riscv64-softmmu', '--python=/usr/bin/python3',
             '--disable-docs', '--disable-gtk', '--disable-sdl', '--disable-opengl',
             '--disable-virglrenderer', '--disable-werror', '--disable-tools',
             '--disable-guest-agent', '--disable-rust']


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def run(command, cwd=None, log=None, env=None):
    print('+', ' '.join(map(str, command)), flush=True)
    if log:
        with log.open('w') as stream:
            result = subprocess.run(command, cwd=cwd, env=env, stdout=stream,
                                    stderr=subprocess.STDOUT)
        if result.returncode:
            print(log.read_text()[-8000:], file=sys.stderr)
            raise RuntimeError(f'Command failed ({result.returncode}); full log: {log}')
    else:
        subprocess.run(command, cwd=cwd, env=env, check=True)


def check_files(source):
    expected = json.loads((ROOT / 'patches/qemu/source-files.json').read_text())
    for name, wanted in expected.items():
        if digest(source / name) != wanted:
            raise ValueError('Patched source mismatch: ' + name)


def source_fingerprint(source):
    """Detect manual edits in owned cached sources, including untracked files."""
    h = hashlib.sha256()
    for path in sorted(source.rglob('*')):
        if any(p in ('.git', '__pycache__') for p in path.relative_to(source).parts) or not path.is_file():
            continue
        h.update(str(path.relative_to(source)).encode() + b'\0')
        h.update(digest(path).encode())
    return h.hexdigest()


def prepare(args):
    patch = ROOT / LOCK['patch']
    if digest(patch) != LOCK['patch_sha256']:
        raise ValueError('Patch hash differs from lock file')
    mode = 'archive' if args.archive else 'git'
    key = hashlib.sha256(json.dumps(LOCK, sort_keys=True).encode()).hexdigest()[:12]
    cache = Path(os.environ.get('QEMU_CACHE', ROOT / '.cache/qemu')).resolve()
    owned = cache / f"{LOCK['version']}-{mode}-{key}"
    source = owned / 'source'
    marker = owned / 'prepared.json'
    build = ROOT / '.local/qemu' / mode / 'build'
    build.mkdir(parents=True, exist_ok=True)
    owned.mkdir(parents=True, exist_ok=True)
    identity = {'mode': mode, 'lock_key': key, 'patch_sha256': digest(patch)}
    if marker.exists():
        saved = json.loads(marker.read_text())
        if saved['identity'] != identity or saved['fingerprint'] != source_fingerprint(source):
            raise ValueError(f'Cached source changed; preserve edits and choose a new QEMU_CACHE: {source}')
        check_files(source)
    else:
        if source.exists():
            raise ValueError(f'Unfinished/unowned source exists; inspect it before retrying: {source}')
        if args.archive:
            archive = Path(args.archive).resolve()
            if digest(archive) != LOCK['archive_sha256']:
                raise ValueError('Archive hash differs from signed release recorded in lock file')
            source.mkdir()
            # The complete archive is authenticated by the fixed SHA before extraction.
            with tarfile.open(archive) as stream:
                for member in stream.getmembers():
                    parts = Path(member.name).parts
                    if not parts or parts[0] != 'qemu-' + LOCK['version'] or '..' in parts:
                        raise ValueError('Unexpected archive path')
                stream.extractall(owned)
            extracted = owned / ('qemu-' + LOCK['version'])
            source.rmdir()
            extracted.rename(source)
        else:
            run(['git', 'clone', '--depth=1', '--branch', LOCK['git_ref'],
                 '--single-branch', LOCK['git_url'], str(source)])
            actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, text=True).strip()
            if actual != LOCK['git_commit']:
                raise ValueError(f'Official tag points to unexpected commit: {actual}')
            # ROM submodules are not used: this target uses caller-provided OpenSBI.
            # Required Meson wrap dependencies use revisions pinned by this checkout.
        if (source / 'VERSION').read_text().strip() != LOCK['version']:
            raise ValueError('Unexpected source version')
        run(['patch', '--dry-run', '--batch', '--fuzz=0', '-p1', '-i', str(patch)], cwd=source)
        run(['patch', '--batch', '--fuzz=0', '-p1', '-i', str(patch)], cwd=source)
        check_files(source)
        marker.write_text(json.dumps({'identity': identity,
                                     'fingerprint': source_fingerprint(source)}, indent=2) + '\n')
    configure = CONFIGURE + (['--disable-download'] if mode == 'archive' else ['--enable-download'])
    config_key = {'source': str(source), 'configure': configure, 'lock_key': key}
    config_marker = build / 'xv6-config.json'
    env = {**os.environ, 'PYTHONNOUSERSITE': '1', 'PIP_NO_INDEX': '1',
           'PIP_NO_BUILD_ISOLATION': '1'}
    for command in ('git', 'patch', 'ninja', 'pkg-config', 'gcc'):
        if not shutil.which(command):
            raise ValueError('Missing build dependency: ' + command)
    if not config_marker.exists() or json.loads(config_marker.read_text()) != config_key:
        run([str(source / 'configure'), *configure], cwd=build,
            log=build.parent / 'configure.log', env=env)
        # configure may fetch pinned wrap dependencies; fingerprint their final state.
        marker.write_text(json.dumps({'identity': identity,
                                     'fingerprint': source_fingerprint(source)}, indent=2) + '\n')
        config_marker.write_text(json.dumps(config_key, indent=2) + '\n')
    run(['ninja', '-j', str(args.jobs), *LOCK['targets']], cwd=build,
        log=build.parent / 'build.log', env=env)
    paths = {'format': 'xv6-qemu-build-v1', 'source_mode': mode,
             'upstream_commit': LOCK['git_commit'] if mode == 'git' else None,
             'archive_sha256': LOCK['archive_sha256'] if mode == 'archive' else None,
             'source': str(source), 'build': str(build),
             'binary': str(build / LOCK['targets'][0]),
             'qtest': str(build / LOCK['targets'][1]),
             'patch_sha256': digest(patch),
             'binary_sha256': digest(build / LOCK['targets'][0])}
    (ROOT / '.local/qemu/paths.json').write_text(json.dumps(paths, indent=2) + '\n')
    print(json.dumps(paths, indent=2))


def qtest():
    paths = json.loads((ROOT / '.local/qemu/paths.json').read_text())
    if digest(paths['binary']) != paths['binary_sha256']:
        raise ValueError('QEMU binary changed since preparation')
    env = {**os.environ, 'QTEST_QEMU_BINARY': paths['binary']}
    run([paths['qtest']], cwd=paths['build'],
        log=ROOT / '.local/qemu/qtest.log', env=env)
    print((ROOT / '.local/qemu/qtest.log').read_text())


def ensure(args):
    receipt = ROOT / '.local/qemu/paths.json'
    if not receipt.exists():
        args.archive = args.archive or os.environ.get('QEMU_ARCHIVE')
        prepare(args)
        return
    paths = json.loads(receipt.read_text())
    if (paths.get('patch_sha256') != LOCK['patch_sha256'] or
            digest(paths['binary']) != paths['binary_sha256'] or
            not Path(paths['qtest']).is_file()):
        raise ValueError('Prepared QEMU changed; rerun prepare-qemu and inspect the cache')
    if paths['source_mode'] == 'git':
        if paths['upstream_commit'] != LOCK['git_commit']:
            raise ValueError('Prepared QEMU has the wrong Git baseline')
    elif paths.get('archive_sha256') != LOCK['archive_sha256']:
        raise ValueError('Prepared QEMU has the wrong archive baseline')
    check_files(Path(paths['source']))
    print('Using verified prepared QEMU:', paths['binary'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'ensure', 'qtest'])
    parser.add_argument('--archive', help='Verified official release archive; offline alternative to Git clone')
    parser.add_argument('--jobs', type=int, default=int(os.environ.get('JOBS', '4')))
    args = parser.parse_args()
    try:
        if args.action == 'prepare':
            prepare(args)
        elif args.action == 'ensure':
            ensure(args)
        else:
            qtest()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit('ERROR: ' + str(exc))
