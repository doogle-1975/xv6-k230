#!/usr/bin/env python3
"""Human-operated serial console with an RX log in the shared workspace.

No boot/reset commands are generated. Input is forwarded only when typed on
the invoking terminal. Ctrl-] exits; device settings are restored on exit.
"""
import argparse
import datetime
import errno
import fcntl
import json
import os
from pathlib import Path
import select
import sys
import termios
import time
import tty
import hashlib
import srec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', default='/dev/ttyUSB0')
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--log', required=True)
    parser.add_argument('--srec', type=Path,
                        help='Optional bounded payload; Ctrl-T sends only after U-Boot loads is ready')
    args = parser.parse_args()
    speed = getattr(termios, 'B' + str(args.baud), None)
    if speed is None:
        parser.error('Unsupported baud rate')
    lines = None
    selected_data = None
    if args.srec:
        selected_data = args.srec.read_bytes()
        text = selected_data.decode('ascii')
        srec.decode(text)
        lines = [line.encode() + b'\r\n' for line in text.splitlines()]
    path = Path(args.log).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Check the log destination before taking ownership of the device.
    with path.open('ab'):
        pass
    try:
        fd = os.open(args.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except PermissionError:
        raise SystemExit('No serial permission. In the normal Ubuntu terminal run:\n'
                         '  sudo setfacl -m u:$(id -un):rw ' + args.device +
                         '\nThen restart this console. USB reconnects may reset the ACL.')
    previous = None
    stdin_state = None
    exclusive = False
    stdin_fd = sys.stdin.fileno()
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        exclusive = True
        previous = termios.tcgetattr(fd)
        attrs = termios.tcgetattr(fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB |
                      getattr(termios, 'CRTSCTS', 0) | termios.HUPCL)
        attrs[2] |= termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0
        attrs[4] = speed
        attrs[5] = speed
        attrs[6][termios.VMIN] = 1
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        info = {'device': args.device, 'baud': args.baud,
                'started_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                'mode': 'human-operated; RX-only log; no automatic commands'}
        if args.srec:
            info['srec'] = {'path': str(args.srec.resolve()),
                            'sha256': hashlib.sha256(selected_data).hexdigest()}
        path.with_suffix('.json').write_text(json.dumps(info, indent=2) + '\n')
        print('Serial console ready: ' + args.device + ' @ ' + str(args.baud) +
              '\nRX log: ' + str(path) + '\nCtrl-] exits. No automatic commands.', flush=True)
        if os.isatty(stdin_fd):
            stdin_state = termios.tcgetattr(stdin_fd)
            tty.setraw(stdin_fd)
        if lines:
            print('Ctrl-T sends the selected S-record after the U-Boot loads-ready message.', flush=True)
        pending = bytearray()
        rx_tail = b''
        loads_ready = False
        sending = False
        index = 0
        next_line = 0
        display_cr = False
        with path.open('ab', buffering=0) as log:
            while True:
                if sending and not pending and time.monotonic() >= next_line:
                    if index == len(lines):
                        sending = False
                        print('\r\nS-record sent; wait for U-Boot summary and verify CRC32.', flush=True)
                    else:
                        pending.extend(lines[index])
                        index += 1
                delay = max(0, next_line - time.monotonic()) if sending and not pending else None
                readers, writers, _ = select.select([fd, stdin_fd], [fd] if pending else [], [], delay)
                if fd in readers:
                    try:
                        chunk = os.read(fd, 65536)
                    except BlockingIOError:
                        chunk = None
                    except OSError as exc:
                        if exc.errno not in (errno.EIO, errno.ENODEV):
                            raise
                        print('\nSerial device disconnected.', file=sys.stderr)
                        break
                    if chunk == b'':
                        break
                    if chunk:
                        log.write(chunk)
                        # xv6 emits bare LF; display it without a staircase on
                        # the local raw terminal, while preserving the RX log.
                        display = bytearray()
                        for value in chunk:
                            if value == 10 and not display_cr:
                                display.append(13)
                            display.append(value)
                            display_cr = value == 13
                        sys.stdout.buffer.write(display)
                        sys.stdout.buffer.flush()
                        rx_tail = (rx_tail + chunk)[-1024:]
                        marker = b'## Ready for S-Record download ...'
                        if marker in rx_tail:
                            loads_ready = True
                            rx_tail = rx_tail.split(marker)[-1]
                        if b'download aborted' in rx_tail or b'Cannot overwrite reserved area' in rx_tail:
                            sending = False
                            loads_ready = False
                            pending.clear()
                if stdin_fd in readers:
                    chunk = os.read(stdin_fd, 4096)
                    if not chunk or b'\x1d' in chunk:
                        break
                    if b'\x14' in chunk:
                        if lines and loads_ready and not pending and not sending:
                            sending = True
                            loads_ready = False
                            index = 0
                            next_line = time.monotonic()
                            print('\r\nSending selected S-record to payload RAM...', flush=True)
                        else:
                            print('\r\nTransfer refused: select --srec and wait for U-Boot loads-ready.', flush=True)
                    elif not sending:
                        pending.extend(chunk)
                if fd in writers:
                    try:
                        count = os.write(fd, pending)
                        del pending[:count]
                        if sending and not pending:
                            next_line = time.monotonic() + 0.003
                    except BlockingIOError:
                        pass
    finally:
        if stdin_state is not None:
            termios.tcsetattr(stdin_fd, termios.TCSANOW, stdin_state)
        try:
            if previous is not None:
                try:
                    termios.tcsetattr(fd, termios.TCSANOW, previous)
                except termios.error:
                    pass  # The USB device may have disappeared.
        finally:
            if exclusive:
                try:
                    fcntl.ioctl(fd, termios.TIOCNXCL)
                except OSError:
                    pass
            os.close(fd)
        print('\nSerial console closed.', flush=True)


if __name__ == '__main__':
    main()
