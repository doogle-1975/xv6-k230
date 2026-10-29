#!/usr/bin/env python3
"""Boot real kernels to check RAM exclusions, rejection paths and Sv39 holes."""
import argparse
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--firmware', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    out = root / '.local/boot-guards'
    out.mkdir(parents=True, exist_ok=True)
    source = (root / 'platform/k230/qemu.dts').read_text()

    def reserved(reg=None, extra='', ranges='ranges;'):
        prop = 'size = <0 0x1000>;' if reg is None else 'reg = <' + reg + '>;'
        return source.replace('  soc {', '''
  reserved-memory {
    #address-cells = <2>;
    #size-cells = <2>;
    %s
    blocked@800fff { %s no-map; %s };
  };
  soc {''' % (ranges, prop, extra))

    reordered = source.replace('      compatible = "thead,c900-plic";\n', '')
    reordered = reordered.replace('      riscv,ndev = <208>;',
                                  '      riscv,ndev = <208>;\n      compatible = "thead,c900-plic";')
    many = ''.join('/memreserve/ 0x%x 0x1000;\n' % (0x800000 + i * 0x2000)
                   for i in range(33))
    # (name, dts, boot failure or success, seeded reserved bytes)
    cases = [
        ('small-ram', source.replace('0x80000000>;', '0x7ffffff>;'),
         'DTB lacks required RAM/CPU/timebase/PLIC properties', 0),
        ('kernel-reserve-map', source.replace('/dts-v1/;',
          '/dts-v1/;\n/memreserve/ 0x200000 0x1000;'),
         'DTB reservation overlaps kernel image', 0),
        ('kernel-reserved-node', reserved('0 0x300000 0 0x1000'),
         'DTB reservation overlaps kernel image', 0),
        ('dynamic-reservation', reserved(),
         'dynamic reserved memory needs a fixed placement', 0),
        ('translated-reservation', reserved('0 0x800000 0 0x1000',
          ranges='ranges = <0 0 0 0x1000000 0 0x100000>;'),
         'translated reserved memory is unsupported', 0),
        ('overflow-reservation', source.replace('/dts-v1/;',
          '/dts-v1/;\n/memreserve/ 0xfffffffffffff000 0x2000;'),
         'DTB address overflow', 0),
        ('too-many-reservations', source.replace('/dts-v1/;', '/dts-v1/;\n' + many),
         'too many DTB reserved ranges', 0),
        ('reserve-map', source.replace('/dts-v1/;',
          '/dts-v1/;\n/memreserve/ 0x800017 0x1;'), None, 4096),
        ('reserved-node', reserved('0 0x800fff 0 2'), None, 8192),
        ('merged-reservations', reserved('0 0x800fff 0 2').replace('/dts-v1/;',
          '/dts-v1/;\n/memreserve/ 0x800017 0x1000;'), None, 8192),
        ('property-order', reordered, None, 0),
    ]
    kernel_map = (root / '.local/k230/kernel.map').read_text()
    symbol = re.search(r'^\s*(0x[0-9a-f]+)\s+kernel_pagetable\s*$', kernel_map, re.M)
    if not symbol:
        raise RuntimeError('kernel_pagetable absent from linker map')
    pagetable_symbol = int(symbol[1], 16)

    for name, dts, failure, sentinel_bytes in cases:
        path = out / name
        path.with_suffix('.dts').write_text(dts)
        subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', str(path.with_suffix('.dtb')),
                        str(path.with_suffix('.dts'))], check=True)
        # Two local FIFOs carry the UART; stdin/stdout carry QMP. This also
        # works in environments which disallow binding Unix sockets.
        uart_path = path.with_suffix('.uart')
        fifo_paths = [Path(str(uart_path) + suffix) for suffix in ('.in', '.out')]
        uart_fds = []
        for fifo in fifo_paths:
            fifo.unlink(missing_ok=True)
            os.mkfifo(fifo, 0o600)
            uart_fds.append(os.open(fifo, os.O_RDWR | os.O_NONBLOCK))
        command = [args.qemu, '-machine', 'k230', '-bios', args.firmware,
                   '-kernel', '.local/k230/kernel.elf', '-dtb', str(path.with_suffix('.dtb')),
                   '-m', '2G', '-smp', '1', '-display', 'none',
                   '-serial', 'pipe:' + str(uart_path), '-qmp', 'stdio']
        sentinel = bytes((i * 37 + 19) % 256 for i in range(sentinel_bytes))
        if sentinel_bytes:
            path.with_suffix('.seed').write_bytes(sentinel)
            command += ['-device', 'loader,file=' + str(path.with_suffix('.seed')) +
                        ',addr=0x800000,force-raw=on']
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        data = bytearray()
        try:
            def expect(marker, timeout=30):
                deadline = time.monotonic() + timeout
                while marker not in data:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(name + ': timeout for ' + repr(marker))
                    if process.poll() is not None:
                        data.extend(process.stdout.read())
                        raise RuntimeError(name + ': QEMU exited early; see log')
                    ready, _, _ = select.select([uart_fds[1]], [], [], 0.2)
                    if ready:
                        chunk = os.read(uart_fds[1], 65536)
                        if not chunk:
                            raise RuntimeError(name + ': QEMU exited early')
                        data.extend(chunk)
                        if b'panic:' in data or b'SOME TESTS FAILED' in data:
                            raise RuntimeError(name + ': panic or test failure')

            if failure:
                expect(('k230 boot failure: ' + failure).encode())
                if b'Sv39 active' in data:
                    raise RuntimeError(name + ': unsafe DTB reached paging')
            else:
                expect(b'init: starting sh')
                expect(b'$ ')
                if sentinel_bytes:
                    os.write(uart_fds[0], b'usertests mem\n')
                    expect(b'ALL TESTS PASSED', timeout=180)
                json.loads(process.stdout.readline())

                def execute(cmd, arguments=None):
                    request = {'execute': cmd}
                    if arguments:
                        request['arguments'] = arguments
                    process.stdin.write(json.dumps(request).encode() + b'\n')
                    process.stdin.flush()
                    while True:
                        reply = json.loads(process.stdout.readline())
                        if 'error' in reply:
                            raise RuntimeError(reply)
                        if 'return' in reply:
                            return reply['return']

                execute('qmp_capabilities')
                execute('stop')

                def read_phys(address, size):
                    target = path.with_suffix('.dump')
                    execute('pmemsave', {'val': address, 'size': size, 'filename': str(target)})
                    return target.read_bytes()

                def mapped(address):
                    table = struct.unpack('<Q', read_phys(pagetable_symbol, 8))[0]
                    for shift in (30, 21, 12):
                        pte = struct.unpack('<Q', read_phys(table + ((address >> shift) & 511) * 8, 8))[0]
                        if not pte & 1:
                            return False
                        if pte & 14:
                            return True
                        table = (pte >> 10) << 12
                    return False

                # Firmware copies/extends DTB at 34 MiB. Verify it survives and
                # none of its pages enter the direct map, independently of logs.
                header = read_phys(0x2200000, 40)
                magic, size = struct.unpack_from('>II', header)
                if magic != 0xd00dfeed or not 40 <= size <= 2 * 1024 * 1024:
                    raise RuntimeError(name + ': DTB was overwritten')
                dtb = read_phys(0x2200000, size)
                path.with_suffix('.runtime.dtb').write_bytes(dtb)
                for address in range(0x2200000, 0x2200000 + size, 4096):
                    if mapped(address):
                        raise RuntimeError(name + ': reserved DTB mapped in Sv39')
                if sentinel_bytes:
                    if read_phys(0x800000, sentinel_bytes) != sentinel:
                        raise RuntimeError(name + ': reserved contents changed under allocation pressure')
                    for address in range(0x800000, 0x800000 + sentinel_bytes, 4096):
                        if mapped(address):
                            raise RuntimeError(name + ': reserved page mapped in Sv39')
                    if not mapped(0x7ff000) or not mapped(0x800000 + sentinel_bytes):
                        raise RuntimeError(name + ': usable neighbors incorrectly excluded')
                data.extend(b'\nCHECK: DTB intact, reserved pages absent from Sv39; sentinels/neighbors checked\n')
            print('PASS:', name, flush=True)
        finally:
            path.with_suffix('.log').write_bytes(('Command: ' + repr(command) + '\n').encode() + data)
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            for fd in uart_fds:
                os.close(fd)
            for fifo in fifo_paths:
                fifo.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
