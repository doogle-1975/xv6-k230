"""Regression for util-linux JSON topology; never opens a block device."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/image'))
import sd_card


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.disk = {'path':'/dev/sdb','type':'disk','size':31914983424,
                     'ro':False,'rm':True,'mountpoints':[None],
                     'model':'Storage Device','serial':'121220160204','log-sec':512,
                     'children':[
                         {'path':'/dev/sdb1','type':'part','mountpoints':[None]},
                         {'path':'/dev/sdb2','type':'part','mountpoints':[None]}]}

    def discover(self, devices):
        with patch.object(sd_card.subprocess, 'check_output',
                          return_value=json.dumps({'blockdevices':devices})):
            return sd_card.device_tree(Path('/dev/sdb'))

    def test_explicit_tree_preserves_unmounted_partitions(self):
        def lsblk(command, **kwargs):
            self.assertEqual(command[-1], '/dev/sdb')
            # Captured util-linux 2.37.2 behavior: PATH without NAME is flat
            # unless --tree was requested. This fails against the old command.
            if '--tree' in command:
                devices = [self.disk]
            else:
                devices = [{k:v for k,v in self.disk.items() if k != 'children'},
                           *self.disk['children']]
            return json.dumps({'blockdevices':devices})
        with patch.object(sd_card.subprocess,'check_output',side_effect=lsblk):
            tree = sd_card.device_tree(Path('/dev/sdb'))
        self.assertEqual(len(tree['children']), 2)
        sd_card.validate_device_tree(tree)

    def test_mounted_child_is_still_rejected(self):
        self.disk['children'][0]['mountpoints'] = ['/media/testuser/xv6-boot']
        with self.assertRaisesRegex(ValueError,'mounted'):
            sd_card.validate_device_tree(self.discover([self.disk]))

    def test_swap_child_is_still_rejected(self):
        self.disk['children'][1]['mountpoints'] = ['[SWAP]']
        with self.assertRaisesRegex(ValueError,'mounted'):
            sd_card.validate_device_tree(self.discover([self.disk]))

    def test_fixed_disk_is_still_rejected(self):
        self.disk['rm'] = False
        with self.assertRaisesRegex(ValueError,'removable whole disk'):
            sd_card.validate_device_tree(self.discover([self.disk]))

    def test_multiple_roots_remain_ambiguous(self):
        other = copy.deepcopy(self.disk); other['path'] = '/dev/sdc'
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            self.discover([self.disk,other])

    def test_wrong_path_remains_ambiguous(self):
        self.disk['path'] = '/dev/sdc'
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            self.discover([self.disk])

    def test_flat_partitions_are_not_silently_discarded(self):
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            self.discover([self.disk,*self.disk['children']])

    def test_installed_lsblk_json_has_nested_topology(self):
        result = subprocess.check_output([
            'lsblk','--json','--tree','--bytes','--output',
            'PATH,TYPE,SIZE,RO,RM,MOUNTPOINTS,MODEL,SERIAL,LOG-SEC'], text=True)
        devices = json.loads(result)['blockdevices']
        self.assertFalse(any(node['type']=='part' for node in devices))
        if not any(node.get('children') for node in devices):
            self.skipTest('No partitioned disks exposed by this host')
        self.assertTrue(any(child['type']=='part' for node in devices
                            for child in node.get('children',[])))


if __name__ == '__main__':
    unittest.main()
