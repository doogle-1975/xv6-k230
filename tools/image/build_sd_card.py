#!/usr/bin/env python3
"""Build a complete candidate K230 SD image; never opens a physical device."""
import argparse
import json
import os
import sys
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib

from formats import elf_layout, make_legacy, make_environment
import sd_card

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.firmware.bundle import DEFAULT, Firmware, info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='.local/sd-card-bundle')
    parser.add_argument('--firmware-dir', type=Path,
                        default=Path(os.environ.get('FIRMWARE_DIR', DEFAULT)))
    args = parser.parse_args()
    out = Path(args.output).resolve()
    if not out.is_relative_to(ROOT/'.local') or out == ROOT/'.local':
        raise ValueError('Build output must be a subdirectory of this repository .local')
    if out.exists():
        raise ValueError('Output already exists; choose a new directory to preserve deployed bundles')
    selected = Firmware(args.firmware_dir)
    selected.check_boot()
    kernel = ROOT/'.local/k230-sd-portable'
    layout = elf_layout(kernel/'kernel.elf', kernel/'kernel.bin', 0x200000)
    if layout['memory_end'] >= 0x1000000:
        raise ValueError('Kernel exceeds early RAM layout')
    fs = (kernel/'fs.img').read_bytes()
    if len(fs) != 2000*1024 or struct.unpack_from('<II',fs,1024) != (0x10203040,2000):
        raise ValueError('Invalid xv6 root filesystem')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temporary:
        stage = Path(temporary)
        snapshot = selected.copy_to(stage/'firmware')
        fw_layout = snapshot.check_boot()
        firmware = snapshot.directory
        boot = stage/'boot'; boot.mkdir()
        shutil.copyfile(kernel/'kernel.bin', boot/'xv6-kernel.bin')
        shutil.copyfile(firmware/'board.dtb', boot/'board.dtb')
        make_legacy(firmware/'fw_jump.bin', boot/'fw_jump.uImage')
        crc = f'{zlib.crc32((boot/"xv6-kernel.bin").read_bytes()):08x}'
        size = (boot/'xv6-kernel.bin').stat().st_size
        dtb_crc = f'{zlib.crc32((boot/"board.dtb").read_bytes()):08x}'
        dtb_size = (boot/'board.dtb').stat().st_size
        fw_size = (boot/'fw_jump.uImage').stat().st_size
        command = (f'itest.l ${{mmc_boot_dev_num}} == 1 && mmc dev 1 && mmc info && '
                   f'ext4load mmc 1:1 0x3000000 /fw_jump.uImage {fw_size+1:x} && itest.l ${{filesize}} == {fw_size:x} && iminfo 0x3000000 && '
                   f'ext4load mmc 1:1 0x200000 /xv6-kernel.bin {size+1:x} && itest.l ${{filesize}} == {size:x} && crc32 -v 0x200000 {size:x} {crc} && '
                   f'ext4load mmc 1:1 0x2200000 /board.dtb {dtb_size+1:x} && itest.l ${{filesize}} == {dtb_size:x} && crc32 -v 0x2200000 {dtb_size:x} {dtb_crc} && '
                   'echo XV6_SD_ONLY_BOOT && bootm 0x3000000 - 0x2200000')
        environment = ('bootdelay=3\nquick_boot=false\nmmc_boot_dev_num=1\n'
                       'baudrate=115200\nfdt_high=0xa100000\nbootcmd=run bxv6\n'
                       'bxv6='+command+'\n')
        (stage/'boot.env.txt').write_text(environment)
        make_environment(environment, stage/'env.bin')
        env = (stage/'env.bin').read_bytes()
        if len(env) != 65536 or struct.unpack_from('<I',env)[0] != zlib.crc32(env[4:]):
            raise ValueError('U-Boot environment CRC mismatch')
        boot_image = stage/'boot.ext4'
        with boot_image.open('wb') as stream:
            stream.truncate(80*1024*1024)
        subprocess.run(['/usr/sbin/mke2fs','-q','-F','-t','ext4','-b','1024','-r','1',
                        '-m','1','-L','xv6-boot','-O',
                        'none,has_journal,ext_attr,dir_index,filetype,extent,sparse_super,large_file',
                        '-E','lazy_itable_init=0,lazy_journal_init=0','-d',str(boot),str(boot_image)],check=True)
        subprocess.run(['/usr/sbin/e2fsck','-f','-n',str(boot_image)],check=True)
        for name in ('xv6-kernel.bin','fw_jump.uImage','board.dtb'):
            recovered = stage/('recovered-'+name)
            subprocess.run(['/usr/sbin/debugfs','-R',f'dump /{name} {recovered}',str(boot_image)],check=True)
            if recovered.read_bytes() != (boot/name).read_bytes():
                raise ValueError('Independent ext4 extraction mismatch: '+name)
        parts = sd_card.metadata(sd_card.IMAGE_SECTORS)
        payloads = [('spl-primary',0x100000,firmware/'spl.bin'),
                    ('spl-secondary',0x180000,firmware/'spl.bin'),
                    ('environment',0x1e0000,stage/'env.bin'),
                    ('uboot',0x200000,firmware/'uboot.img'),
                    ('environment-copy',0x380000,stage/'env.bin'),
                    ('boot',30*1024*1024,boot_image),
                    ('rootfs',128*1024*1024,kernel/'fs.img')]
        intervals = [(lba*512,lba*512+len(data),f'GPT-{lba}') for lba,data in parts.items()]
        intervals += [(offset,offset+path.stat().st_size,name) for name,offset,path in payloads]
        for i,(lo,hi,name) in enumerate(intervals):
            if not 0 <= lo < hi <= sd_card.IMAGE_SECTORS*512:
                raise ValueError('Image payload out of bounds: '+name)
            for lo2,hi2,name2 in intervals[i+1:]:
                if lo < hi2 and lo2 < hi:
                    raise ValueError('Image payloads overlap: '+name+'/'+name2)
        image = stage/'sdcard.img'
        with image.open('wb') as stream:
            stream.truncate(sd_card.IMAGE_SECTORS*512)
            for lba,data in parts.items():
                stream.seek(lba*512); stream.write(data)
            for _,offset,path in payloads:
                stream.seek(offset)
                with path.open('rb') as source:
                    shutil.copyfileobj(source,stream)
        sources = [kernel/'kernel.elf',kernel/'kernel.bin',kernel/'fs.img',
                   Path(__file__),ROOT/'tools/image/formats.py',ROOT/'tools/image/sd_card.py']
        manifest = {'format':sd_card.FORMAT,'image':info(image),
                    'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                    'tracked_dirty':bool(subprocess.check_output(['git','diff','HEAD','--'],cwd=ROOT)),
                    'kernel_build_config':json.loads((kernel/'build-config.json').read_text()),
                    'root_mode':'sd-portable','minimum_card_bytes':sd_card.MIN_SECTORS*512,
                    'kernel_layout':layout,'firmware_layout':fw_layout,
                    'firmware':{'directory':'firmware','manifest':info(firmware/'manifest.json')},
                    'boot_files':{p.name:info(p) for p in boot.iterdir()},
                    'segments':{name:{'offset':offset,**info(path)} for name,offset,path in payloads},
                    'sources':{str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path):info(path) for path in sources},
                    'hardware_status':'CANDIDATE: independent SD cold boot NOT RUN',
                    'boot_sources':'SD1 only; no eMMC paths in generated environment'}
        (stage/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        # Publish complete output only after structural/content checks succeed.
        stage.rename(out)
    with sd_card.Bundle(out).checked_image():
        pass
    print('Candidate SD bundle:',out)
    print('Hardware acceptance pending; use tools/image/sd_card.py dry-run before flash.')


if __name__ == '__main__':
    main()
