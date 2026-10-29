"""Portable firmware inputs shared by validation, image creation and release export."""
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / 'firmware/k230-dongshanpi'
CONTRACT = {'opensbi_entry': 0, 'kernel_entry': 0x200000,
            'timebase_frequency': 27000000, 'env_offset': 0x1e0000,
            'env_size': 65536, 'sd_controller': 1}
BINARIES = ('spl.bin', 'uboot.img', 'fw_jump.bin', 'fw_jump.elf', 'board.dtb', 'uboot.config')
SOURCES = ('sources/opensbi.tar.gz', 'sources/uboot.tar.gz', 'sources/board-dts.tar.gz',
           'sources/opensbi-build.json', 'sources/uboot-build.json', 'sources/board-source.json')


def info(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(data)
    return {'bytes': path.stat().st_size, 'sha256': digest.hexdigest()}


def vendor_payload(path):
    data = path.read_bytes()
    if (len(data) < 532 or data[:4] != b'K230' or
            struct.unpack_from('<II', data, 4) != (len(data) - 528, 0) or
            any(data[44:532]) or hashlib.sha256(data[528:]).digest() != data[12:44]):
        raise ValueError('Invalid non-encrypted K230 header/SHA: ' + str(path))
    return data[532:]


class Firmware:
    def __init__(self, directory=DEFAULT, require_sources=False):
        self.directory = Path(directory).resolve()
        self.manifest = json.loads((self.directory / 'manifest.json').read_text())
        if (self.manifest.get('format') != 'xv6-k230-firmware-v1' or
                self.manifest.get('board') != 'k230-canmv-dongshanpi-lpddr4-2667' or
                self.manifest.get('contract') != CONTRACT):
            raise ValueError('Unsupported firmware board/boot contract')
        files = self.manifest['files']
        for name in (*BINARIES, *(SOURCES if require_sources else ())):
            if name not in files:
                raise ValueError('Firmware manifest missing ' + name)
        if require_sources and not any(name.startswith('LICENSES/') for name in files):
            raise ValueError('Release firmware requires license texts')
        for name, wanted in files.items():
            relative = PurePosixPath(name)
            path = self.directory / name
            if (not relative.parts or relative.is_absolute() or '..' in relative.parts or
                    '\\' in name or name == 'manifest.json' or
                    not path.resolve().is_relative_to(self.directory) or
                    any(parent.is_symlink() for parent in (path, *path.parents)
                        if parent != self.directory and parent.is_relative_to(self.directory))):
                raise ValueError('Unsafe firmware manifest path: ' + name)
            if not path.is_file() or info(path) != wanted:
                raise ValueError('Firmware content differs from manifest: ' + name)
        if require_sources:
            for component, mapping in (
                ('uboot', {'spl.bin': 'u-boot-spl-k230.bin', 'uboot.img': 'fn_u-boot.img',
                           'uboot.config': '.config'}),
                ('opensbi', {'fw_jump.bin': 'platform/generic/firmware/fw_jump.bin',
                             'fw_jump.elf': 'platform/generic/firmware/fw_jump.elf'})):
                record = json.loads((self.directory / f'sources/{component}-build.json').read_text())
                for name, legacy_name in mapping.items():
                    wanted = record['outputs'].get(name, record['outputs'].get(legacy_name))
                    if wanted != files[name]['sha256']:
                        raise ValueError('Corresponding firmware build record differs: ' + name)
            board = json.loads((self.directory / 'sources/board-source.json').read_text())
            if board['dtb_sha256'] != files['board.dtb']['sha256']:
                raise ValueError('Corresponding board source record differs')

    def check_boot(self):
        # Import here so this module also works before the image tooling is invoked.
        from tools.image.formats import elf_layout
        import zlib
        config = (self.directory / 'uboot.config').read_text().splitlines()
        for required in ('CONFIG_TARGET_K230_CANMV_DONGSHANPI=y',
                         'CONFIG_CANMV_DONGSHANPI_LPDDR4_2667=y', 'CONFIG_CRC32_VERIFY=y',
                         'CONFIG_ENV_OFFSET=0x1e0000', 'CONFIG_ENV_SIZE=0x10000',
                         'CONFIG_CMD_EXT4=y', 'CONFIG_BOARD_LATE_INIT=y'):
            if required not in config:
                raise ValueError('U-Boot configuration missing ' + required)
        vendor_payload(self.directory / 'spl.bin')
        image = vendor_payload(self.directory / 'uboot.img')
        if len(image) < 64:
            raise ValueError('Truncated U-Boot legacy header')
        fields = struct.unpack('>7I4B32s', image[:64])
        header = bytearray(image[:64]); header[4:8] = bytes(4)
        if (fields[0] != 0x27051956 or zlib.crc32(header) != fields[1] or
                len(image[64:]) != fields[3] or zlib.crc32(image[64:]) != fields[6] or
                (fields[4], fields[5], *fields[7:11]) != (0, 0, 17, 26, 5, 1)):
            raise ValueError('Invalid U-Boot legacy image/CRC')
        if not gzip.decompress(image[64:]):
            raise ValueError('Empty U-Boot payload')
        layout = elf_layout(self.directory / 'fw_jump.elf', self.directory / 'fw_jump.bin', 0)
        if layout['memory_end'] >= CONTRACT['kernel_entry']:
            raise ValueError('OpenSBI overlaps kernel load address')
        timebase = subprocess.check_output(
            ['fdtget', str(self.directory / 'board.dtb'), '/cpus', 'timebase-frequency'], text=True)
        if int(timebase.strip()) != CONTRACT['timebase_frequency']:
            raise ValueError('Board DTB must use the K230 27 MHz timebase')
        return layout

    def copy_to(self, destination):
        destination = Path(destination)
        destination.mkdir()
        for name in self.manifest['files']:
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.directory / name, path)
        shutil.copyfile(self.directory / 'manifest.json', destination / 'manifest.json')
        # Verify the snapshot rather than relying on the original directory remaining present.
        return Firmware(destination)


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Check a self-contained firmware directory; no SDK needed')
    parser.add_argument('--firmware-dir', type=Path, default=Path(os.environ.get('FIRMWARE_DIR', DEFAULT)))
    parser.add_argument('--require-sources', action='store_true')
    args = parser.parse_args()
    firmware = Firmware(args.firmware_dir, args.require_sources)
    print(json.dumps({'directory': str(firmware.directory), 'layout': firmware.check_boot(),
                      'files': len(firmware.manifest['files']), 'result': 'PASS'}, indent=2))


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(ROOT))
    main()
