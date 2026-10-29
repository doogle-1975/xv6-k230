#!/usr/bin/env python3
"""Cold-restart SD-root persistence plus mount rejection checks using real kernels."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import time
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/image'))
import sd_image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '.local/k230-sd-model'


class Board:
    def __init__(self, args, image, label, physical=False, kernel=None, dtb=None, output=None):
        kernel = kernel or ROOT / ('.local/k230-sd/kernel.elf' if physical else '.local/k230-sd-model/kernel.elf')
        self.command = [args.qemu, '-machine','k230','-m','2G','-smp','1','-nographic',
                        '-monitor','none','-bios',args.firmware,'-kernel',str(kernel),
                        '-dtb',str(dtb or OUT/'k230.dtb'),'-drive',
                        'if=sd,index=1,format=raw,file='+str(image)]
        self.proc = subprocess.Popen(self.command,cwd=ROOT,stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        self.data = bytearray()
        self.log = bytearray(('Command: '+repr(self.command)+'\n').encode())
        self.label = label
        self.output = output or OUT

    def expect(self, pattern, permit_panic=False):
        deadline=time.monotonic()+30
        while True:
            match=re.search(pattern,self.data)
            if match:
                del self.data[:match.end()]
                return
            if not permit_panic and b'panic:' in self.data:
                raise RuntimeError(self.label+': kernel panic')
            if time.monotonic()>deadline:
                raise RuntimeError(self.label+': timeout for '+repr(pattern))
            ready,_,_=select.select([self.proc.stdout],[],[],0.2)
            if ready:
                data=os.read(self.proc.stdout.fileno(),65536)
                if not data:
                    raise RuntimeError(self.label+': QEMU exited')
                self.log.extend(data)
                self.data.extend(data)

    def send(self, text):
        self.proc.stdin.write(text.encode()+b'\n')
        self.proc.stdin.flush()

    def shell(self):
        self.expect(rb'k230: SD root GPT p2=')
        self.expect(rb'init: starting sh\r?\n')
        self.expect(rb'\$ ')

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill();self.proc.wait()
        (self.output/(self.label+'.log')).write_bytes(self.log)


def inode_file(fs, number):
    sb=struct.unpack_from('<8I',fs,1024)
    offset=sb[6]*1024+number*64
    inode=struct.unpack_from('<hhhhI13I',fs,offset)
    size=inode[4]
    addresses=list(inode[5:17])
    if inode[17]:
        addresses += list(struct.unpack_from('<256I',fs,inode[17]*1024))
    needed=(size+1023)//1024
    if needed>len(addresses) or any(x<1 or x>=2000 for x in addresses[:needed]):
        raise ValueError('Invalid filesystem inode block list')
    return b''.join(fs[x*1024:(x+1)*1024] for x in addresses[:needed])[:size]


def inspect_files(image):
    with image.open('rb') as stream:
        stream.seek(sd_image.ROOT_START*512)
        fs=stream.read(2000*1024)
    if struct.unpack_from('<I',fs,1024)[0]!=0x10203040:
        raise ValueError('Missing xv6 superblock')
    result={}
    directory=inode_file(fs,1)
    for offset in range(0,len(directory),16):
        ino,name=struct.unpack_from('<H14s',directory,offset)
        name=name.split(b'\0',1)[0]
        if ino and name in (b'sdkeep1.txt',b'sdkeep2.txt'):
            result[name.decode()]=inode_file(fs,ino).decode()
    return result


def metadata_hash(image):
    with image.open('rb') as stream:
        first=stream.read(34*512)
        stream.seek(-33*512,os.SEEK_END)
        last=stream.read(33*512)
    return hashlib.sha256(first+last).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu',required=True);p.add_argument('--firmware',required=True)
    args=p.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    image=OUT/'persist.img'
    sd_image.create(image,ROOT/'.local/k230-sd/fs.img')
    # Independent sentinels immediately outside the permitted 4000-sector window.
    guard_sectors=[sd_image.ROOT_START-1,sd_image.ROOT_START+4000]
    sentinel=bytes((i*17+41)&255 for i in range(512))
    with image.open('r+b') as stream:
        for lba in guard_sectors:
            stream.seek(lba*512);stream.write(sentinel)
    before=metadata_hash(image)
    for boot in (1,2):
        board=Board(args,image,'persist-boot'+str(boot))
        try:
            board.shell()
            if boot==2:
                board.send('cat sdkeep1.txt');board.expect(rb'\nSD_SAVED_ONE\r?\n');board.expect(rb'\$ ')
            board.send('echo '+('SD_SAVED_ONE > sdkeep1.txt' if boot==1 else 'SD_SAVED_TWO > sdkeep2.txt'))
            board.expect(rb'\$ ')
            board.send('sync');board.expect(rb'\$ ')
        finally:
            board.close()
        files=inspect_files(image)
        assert files['sdkeep1.txt']=='SD_SAVED_ONE\n'
        if boot==2:
            assert files['sdkeep2.txt']=='SD_SAVED_TWO\n'
        assert metadata_hash(image)==before
        with image.open('rb') as stream:
            for lba in guard_sectors:
                stream.seek(lba*512);assert stream.read(512)==sentinel
    print('PASS: two cold QEMU starts share SD files; host inode inspection and boundary sentinels match')
    # Stop before enabling any write when identity, GPT, or the filesystem differs.
    cases=[('reject-real-card',True,None,b'panic: SD card identity mismatch'),
           ('reject-gpt',False,'gpt',b'panic: SD root GPT'),
           ('reject-superblock',False,'superblock',b'panic: SD root requires a valid xv6 filesystem image')]
    for label,physical,damage,expected in cases:
        target=OUT/(label+'.img');sd_image.create(target,ROOT/'.local/k230-sd/fs.img')
        if damage:
            with target.open('r+b') as stream:
                stream.seek(512+16 if damage=='gpt' else sd_image.ROOT_START*512+1024)
                stream.write(bytes(4))
        with target.open('rb') as stream:
            stream.seek(sd_image.ROOT_START*512);initial=stream.read(2000*1024)
        board=Board(args,target,label,physical)
        try:
            board.expect(expected,permit_panic=True)
        finally:
            board.close()
        with target.open('rb') as stream:
            stream.seek(sd_image.ROOT_START*512);assert stream.read(2000*1024)==initial
        target.unlink()
        print('PASS:',label,'(filesystem bytes unchanged)')
    record={'result':'PASS','files_after_two_cold_starts':files,
            'gpt_metadata_sha256_before_after':before,
            'boundary_sentinels':'PASS: sectors root-1 and root+4000 unchanged',
            'kernel_sha256':hashlib.sha256((OUT/'kernel.bin').read_bytes()).hexdigest(),
            'rejected_without_filesystem_writes':[x[0] for x in cases]}
    (OUT/'persistence-result.json').write_text(json.dumps(record,indent=2)+'\n')


if __name__=='__main__':
    main()
