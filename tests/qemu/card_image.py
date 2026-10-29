#!/usr/bin/env python3
"""Exercise card flashing on sparse files; no physical devices are opened."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/image'))
import sd_card
from sdroot import Board, inspect_files, metadata_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '.local/sd-card-tests'


def rejects(function, label):
    try:
        function()
    except (ValueError, OSError):
        print('PASS rejection:', label)
        return
    raise AssertionError('Expected rejection: '+label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', default='.local/sd-card-bundle')
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--firmware', required=True)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable,'-m','unittest','discover','-s','tests/host',
                    '-p','test_sd_discovery.py','-v'],cwd=ROOT,check=True)
    checker = OUT/'gpt-check'
    subprocess.run(['gcc','-std=c11','-O2','-g','-Wall','-Wextra','-Werror',
                    '-fsanitize=address,undefined','-fno-pie','-no-pie','-I.',
                    'tests/host/gpt_check.c','platform/k230/gpt.c','platform/k230/sd_pio.c',
                    '-o',str(checker)],cwd=ROOT,check=True)
    baseline = {'type':'disk','rm':True,'ro':False,'size':4*1024**3,
                'log-sec':512,'mountpoints':[None], 'children':[
                    {'type':'part','mountpoints':[None]}]}
    sd_card.validate_device_tree(baseline)
    cases = [('fixed disk',{'rm':False}), ('read-only',{'ro':True}),
             ('partition',{'type':'part'}), ('small card',{'size':1024**3}),
             ('4096-byte sectors',{'log-sec':4096}), ('mounted disk',{'mountpoints':['/']}),
             ('mounted partition',{'children':[{'type':'part','mountpoints':['/boot']}]}),
             ('swap',{'children':[{'type':'part','mountpoints':['[SWAP]']}]}),
             ('LVM/crypt holders',{'children':[{'type':'crypt','mountpoints':[]}]}),
             ('nested mounted child',{'children':[{'type':'part','mountpoints':[],
                 'children':[{'type':'part','mountpoints':['/home']}]}]})]
    for label, changes in cases:
        node = copy.deepcopy(baseline); node.update(changes)
        rejects(lambda:sd_card.validate_device_tree(node), label)
    bundle = sd_card.Bundle(args.bundle)
    results = []
    images = []
    for gib in (4, 8):
        image = OUT/f'flashed-{gib}g.img'
        with image.open('wb') as stream:
            stream.truncate(gib*1024**3)
            stream.seek(100*1024*1024); stream.write(b'OLD CARD DATA')
        before = image.stat().st_mtime_ns
        sd_card.operate(bundle, image, True, 'dry-run')
        assert image.stat().st_mtime_ns == before
        sd_card.operate(bundle, image, True, 'flash')
        sd_card.operate(bundle, image, True, 'verify')
        # Independent production C parser and an external GPT implementation.
        subprocess.run([str(checker),str(image),str(gib*1024**3//512)],check=True,
                       env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0'})
        report = subprocess.check_output(['/usr/sbin/sgdisk','-v',str(image)],text=True)
        if 'No problems found.' not in report:
            raise AssertionError(report)
        (OUT/f'gpt-{gib}g.txt').write_text(report)
        results.append({'gib':gib,'backup_lba':gib*1024**3//512-1,
                        'gpt_metadata_sha256':metadata_hash(image)})
        images.append(image)
    with tempfile.TemporaryDirectory(dir=OUT) as temporary:
        temporary = Path(temporary)
        too_small = temporary/'small.img'; too_small.write_bytes(bytes(512))
        rejects(lambda:sd_card.operate(bundle,too_small,True,'flash'),'small regular target')
        link = temporary/'link.img'; link.symlink_to(images[0])
        rejects(lambda:sd_card.operate(bundle,link,True,'flash'),'symlink target')
        hardlink = temporary/'hardlink.img'; hardlink.hardlink_to(images[0])
        rejects(lambda:sd_card.operate(bundle,hardlink,True,'flash'),'hardlink target')
        hardlink.unlink()
        rejects(lambda:sd_card.operate(bundle,bundle.image,True,'flash'),'source equals target')
        rejects(lambda:sd_card.operate(bundle,images[0],False,'flash'),'regular file passed as block device')
        bad = temporary/'bad'; bad.mkdir()
        shutil.copyfile(bundle.directory/'manifest.json',bad/'manifest.json')
        shutil.copyfile(bundle.image,bad/'sdcard.img')
        with (bad/'sdcard.img').open('r+b') as stream:
            stream.seek(1024*1024); stream.write(b'CORRUPTED')
        before = images[0].stat().st_mtime_ns
        rejects(lambda:sd_card.operate(sd_card.Bundle(bad),images[0],True,'flash'),'bad image SHA before writes')
        assert images[0].stat().st_mtime_ns == before
        with images[1].open('r+b') as stream:
            stream.seek(30*1024*1024); byte=stream.read(1)
            stream.seek(30*1024*1024); stream.write(bytes([byte[0]^1]))
        rejects(lambda:sd_card.operate(bundle,images[1],True,'verify'),'readback corruption')
        images[1].unlink()
    # Boot the image produced by the flasher, twice; direct host kernel/firmware
    # loading validates the SD root, not ROM/SPL or U-Boot firmware execution.
    image = images[0]
    before = metadata_hash(image)
    for number in (1,2):
        board = Board(args,image,f'card-boot{number}',
                      kernel=ROOT/'.local/k230-sd-portable/kernel.elf',
                      dtb=ROOT/'.local/k230-sd-portable/k230.dtb',output=OUT)
        try:
            board.shell()
            if number == 2:
                board.send('cat sdkeep1.txt');board.expect(rb'\nCARD_ONE\r?\n');board.expect(rb'\$ ')
            board.send('echo '+('CARD_ONE > sdkeep1.txt' if number==1 else 'CARD_TWO > sdkeep2.txt'))
            board.expect(rb'\$ ');board.send('sync');board.expect(rb'\$ ')
        finally:
            board.close()
        files = inspect_files(image)
        assert files['sdkeep1.txt']=='CARD_ONE\n'
        if number==2:
            assert files['sdkeep2.txt']=='CARD_TWO\n'
        assert metadata_hash(image)==before
    (OUT/'result.json').write_text(json.dumps({
        'result':'PASS','target_sizes':results,'device_guard_negative_cases':len(cases),
        'file_guard_and_corruption_cases':7,'files':files,
        'flashed_image_two_boots':'PASS, GPT metadata unchanged',
        'rom_spl_uboot_and_physical_flashing':'NOT TESTED'},indent=2)+'\n')
    print('PASS: card flashing/readback/GPT relocation, guards and flashed-root persistence')


if __name__=='__main__':
    main()
