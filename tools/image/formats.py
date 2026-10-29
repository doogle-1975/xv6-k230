"""Validate ELF load segments and U-Boot legacy firmware images."""
import struct
import zlib


def make_legacy(firmware, output):
    """Encode the fixed legacy OpenSBI header (equivalent to mkimage)."""
    payload = firmware.read_bytes()
    fields = [0x27051956, 0, 1700000000, len(payload), 0, 0,
              zlib.crc32(payload), 5, 26, 2, 0, b'xv6-opensbi']
    header = struct.pack('>7I4B32s', *fields)
    fields[1] = zlib.crc32(header)
    output.write_bytes(struct.pack('>7I4B32s', *fields) + payload)
    legacy_image(output, firmware)


def make_environment(text, output, size=65536):
    """Encode a little-endian, non-redundant U-Boot environment with FF padding."""
    lines = text.splitlines()
    if (not lines or any(not line or '=' not in line or '\0' in line for line in lines) or
            len({line.split('=', 1)[0] for line in lines}) != len(lines)):
        raise ValueError('Invalid or duplicate environment variables')
    body = ('\0'.join(lines) + '\0\0').encode('ascii')
    if len(body) > size - 4:
        raise ValueError('Environment exceeds configured size')
    body += b'\xff' * (size - 4 - len(body))
    output.write_bytes(struct.pack('<I', zlib.crc32(body)) + body)


def elf_layout(path, raw, entry):
    data = path.read_bytes()
    if data[:6] != b'\x7fELF\x02\x01' or len(data) < 64:
        raise ValueError('Expected little-endian ELF64: ' + str(path))
    fields = struct.unpack_from('<HHIQQQIHHHHHH', data, 16)
    if fields[1] != 243 or fields[3] != entry or fields[8] != 56:
        raise ValueError('Unexpected RISC-V ELF entry/program header')
    segments = []
    for i in range(fields[9]):
        kind, flags, off, va, pa, size, mem, align = struct.unpack_from(
            '<IIQQQQQQ', data, fields[4] + i * fields[8])
        if kind != 1:
            continue
        if va != pa or pa < entry or size > mem or off + size > len(data):
            raise ValueError('Invalid ELF load segment')
        segments.append({'address': pa, 'file_bytes': size, 'memory_bytes': mem,
                         'flags': flags, 'offset': off})
    if not segments or min(s['address'] for s in segments) != entry:
        raise ValueError('ELF load range does not start at entry')
    image = raw.read_bytes()
    end = max(s['address'] + s['file_bytes'] for s in segments)
    if len(image) != end - entry:
        raise ValueError('Raw binary length differs from ELF')
    previous_end = entry
    for s in sorted(segments, key=lambda s: s['address']):
        start = s['address'] - entry
        if s['address'] < previous_end:
            raise ValueError('Overlapping ELF segments')
        if image[start:start + s['file_bytes']] != data[s['offset']:s['offset'] + s['file_bytes']]:
            raise ValueError('Raw binary contents differ from ELF')
        previous_end = s['address'] + s['memory_bytes']
    return {'entry': entry, 'memory_end': previous_end, 'segments': segments}


def legacy_image(path, firmware):
    image = path.read_bytes()
    if len(image) < 64:
        raise ValueError('Truncated legacy image')
    magic, hcrc, stamp, size, load, entry, dcrc, osid, arch, kind, comp, name = \
        struct.unpack('>7I4B32s', image[:64])
    header = bytearray(image[:64])
    header[4:8] = bytes(4)
    if magic != 0x27051956 or zlib.crc32(header) != hcrc:
        raise ValueError('Bad legacy header CRC/magic')
    payload = image[64:]
    if len(payload) != size or zlib.crc32(payload) != dcrc or payload != firmware.read_bytes():
        raise ValueError('Bad legacy payload/CRC')
    if (load, entry, osid, arch, kind, comp) != (0, 0, 5, 26, 2, 0):
        raise ValueError('Unexpected legacy image metadata')
    return {'load': load, 'entry': entry, 'payload_bytes': size,
            'header_crc32': f'{hcrc:08x}', 'data_crc32': f'{dcrc:08x}'}
