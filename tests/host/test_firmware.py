"""Portable firmware integrity and host-tool format compatibility regressions."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.firmware.bundle import DEFAULT, Firmware, info
from tools.image.formats import make_environment, make_legacy


class FirmwareTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def custom(self):
        manifest = json.loads((DEFAULT / 'manifest.json').read_text())
        manifest['files'] = {name: record for name, record in manifest['files'].items()
                             if not name.startswith(('sources/', 'LICENSES/'))}
        for name in manifest['files']:
            shutil.copyfile(DEFAULT / name, self.directory / name)
        self.write_manifest(manifest)
        return manifest

    def write_manifest(self, manifest):
        (self.directory / 'manifest.json').write_text(json.dumps(manifest))

    def test_default_with_sources(self):
        firmware = Firmware(require_sources=True)
        self.assertLess(firmware.check_boot()['memory_end'], 0x200000)

    def test_custom_snapshot_survives_original_removal(self):
        self.custom()
        firmware = Firmware(self.directory)
        firmware.copy_to(self.directory / 'snapshot')
        (self.directory / 'fw_jump.bin').unlink()
        Firmware(self.directory / 'snapshot').check_boot()

    def test_corrupt_firmware_rejected(self):
        self.custom()
        (self.directory / 'spl.bin').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'content differs'):
            Firmware(self.directory)

    def test_rehashed_bad_vendor_header_rejected(self):
        manifest = self.custom()
        data = bytearray((self.directory / 'spl.bin').read_bytes()); data[12] ^= 1
        (self.directory / 'spl.bin').write_bytes(data)
        manifest['files']['spl.bin'] = info(self.directory / 'spl.bin')
        self.write_manifest(manifest)
        with self.assertRaisesRegex(ValueError, 'header/SHA'):
            Firmware(self.directory).check_boot()

    def test_wrong_contract_rejected(self):
        manifest = self.custom(); manifest['contract']['kernel_entry'] = 0x80000000
        self.write_manifest(manifest)
        with self.assertRaisesRegex(ValueError, 'boot contract'):
            Firmware(self.directory)

    def test_missing_sources_rejected_for_release(self):
        self.custom()
        Firmware(self.directory).check_boot()
        with self.assertRaisesRegex(ValueError, 'missing sources/'):
            Firmware(self.directory, require_sources=True)

    def test_manifest_traversal_and_external_symlink_rejected(self):
        manifest = self.custom()
        manifest['files']['../outside'] = {'bytes': 0, 'sha256': '0' * 64}
        self.write_manifest(manifest)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            Firmware(self.directory)
        del manifest['files']['../outside']; self.write_manifest(manifest)
        (self.directory / 'spl.bin').unlink()
        (self.directory / 'spl.bin').symlink_to(DEFAULT / 'spl.bin')
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            Firmware(self.directory)

    def test_environment_matches_original_mkenvimage(self):
        # Golden SHA from U-Boot 2022.10 mkenvimage -s 0x10000, not from this encoder.
        output = self.directory / 'env.bin'
        make_environment('a=1\nb=two\n', output)
        self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(),
                         '88a3b8bd44db9fa57f88e47eb1fa9a6dd569d561e9891c84086c641601e14de8')
        for text in ('a=1\na=2\n', 'broken\n', 'a=' + 'x' * 65536):
            with self.assertRaises(ValueError):
                make_environment(text, output)

    def test_legacy_matches_original_mkimage(self):
        # Golden SHA from mkimage with SOURCE_DATE_EPOCH=1700000000 and this OpenSBI.
        output = self.directory / 'fw_jump.uImage'
        make_legacy(DEFAULT / 'fw_jump.bin', output)
        self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(),
                         '7b62412e88caba3d15530635a863c50a025c16b744f28a28be064508ee16e5e4')


if __name__ == '__main__':
    unittest.main()
