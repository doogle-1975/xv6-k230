"""Bounded S0/S3/S7 records for U-Boot's RAM-only bring-up workflow."""


def record(kind, address, data=b''):
    width = {'0': 2, '3': 4, '7': 4}[kind]
    body = bytes([width + len(data) + 1]) + address.to_bytes(width, 'big') + data
    return 'S' + kind + (body + bytes([(~sum(body)) & 255])).hex().upper() + '\n'


def encode(data, address=0x200000):
    result = record('0', 0, b'xv6-k230')
    for pos in range(0, len(data), 32):
        result += record('3', address + pos, data[pos:pos + 32])
    return result + record('7', address)


def decode(text):
    output = bytearray()
    base = None
    entry = None
    lines = text.splitlines()
    if len(lines) < 3 or not lines[0].startswith('S0') or not lines[-1].startswith('S7'):
        raise ValueError('Expected S0 header and S7 termination')
    for i, line in enumerate(lines):
        kind = line[1:2]
        if not line.startswith('S') or kind not in ('0', '3', '7'):
            raise ValueError('Unsupported S-record type')
        body = bytes.fromhex(line[2:])
        if not body or body[0] + 1 != len(body) or sum(body) & 255 != 255:
            raise ValueError('Bad S-record byte count/checksum')
        width = 2 if kind == '0' else 4
        if len(body) < width + 2:
            raise ValueError('Truncated S-record')
        address = int.from_bytes(body[1:1 + width], 'big')
        data = body[1 + width:-1]
        if kind == '0':
            if i != 0:
                raise ValueError('Repeated S0 header')
        elif kind == '3':
            if base is None:
                base = address
            if address != base + len(output) or not data or len(data) > 32:
                raise ValueError('Noncontiguous/oversized S-record data')
            output.extend(data)
        else:
            if i != len(lines) - 1 or data:
                raise ValueError('Invalid S7 termination')
            entry = address
    # Executable payload: 2..16 MiB. Compressed staging: 16..32 MiB.
    limit = {0x200000: 0x1000000, 0x1000000: 0x2000000}.get(base, 0)
    if not limit or entry != base or not output or base + len(output) >= limit:
        raise ValueError('S-record is outside the permitted K230 payload RAM window')
    return base, bytes(output)
