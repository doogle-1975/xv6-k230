"""Verify serial forwarding, explicit S-record gating and terminal restoration."""
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import termios
import time
import unittest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/serial'))
import srec
PYTHON = '/usr/bin/python3'


class SerialTests(unittest.TestCase):
    def test_serial_is_human_gated_and_restores_settings(self):
        master, slave = os.openpty()
        before = termios.tcgetattr(slave)
        with tempfile.TemporaryDirectory(dir=ROOT / '.local') as tmp:
            source = Path(tmp) / 'probe.srec'
            source.write_text(srec.encode(b'local serial gate test', 0x200000))
            expected = b''.join(line + b'\r\n' for line in source.read_bytes().splitlines())
            log = Path(tmp) / 'serial.log'
            process = subprocess.Popen([PYTHON, 'tools/serial/serial_console.py', '--device', os.ttyname(slave),
                                        '--log', str(log), '--srec', str(source)], cwd=ROOT,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            output = bytearray()

            def wait_output(marker):
                deadline = time.monotonic() + 5
                while marker not in output:
                    self.assertLess(time.monotonic(), deadline)
                    if select.select([process.stdout], [], [], .1)[0]:
                        part = os.read(process.stdout.fileno(), 65536)
                        self.assertTrue(part)
                        output.extend(part)

            try:
                wait_output(b'Ctrl-T sends')
                self.assertFalse(select.select([master], [], [], .1)[0])
                process.stdin.write(b'version\r')
                process.stdin.flush()
                self.assertTrue(select.select([master], [], [], 3)[0])
                self.assertEqual(os.read(master, 4096), b'version\r')
                process.stdin.write(b'\x14')
                process.stdin.flush()
                wait_output(b'Transfer refused')
                self.assertFalse(select.select([master], [], [], .1)[0])
                message = b'## Ready for S-Record download ...\r\n'
                os.write(master, message)
                wait_output(message)
                process.stdin.write(b'\x14')
                process.stdin.flush()
                received = bytearray()
                deadline = time.monotonic() + 10
                while len(received) < len(expected):
                    self.assertLess(time.monotonic(), deadline)
                    if select.select([master], [], [], .1)[0]:
                        received.extend(os.read(master, 65536))
                self.assertEqual(bytes(received), expected)
                self.assertIn(message, log.read_bytes())
                process.stdin.write(b'\x1d')
                process.stdin.flush()
                process.wait(timeout=5)
                self.assertEqual(process.returncode, 0)
                self.assertEqual(termios.tcgetattr(slave), before)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                process.stdin.close()
                process.stdout.close()
                os.close(master)
                os.close(slave)


if __name__ == '__main__':
    unittest.main()
