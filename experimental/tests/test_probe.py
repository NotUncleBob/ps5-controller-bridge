"""Compile the probe locally against a fake registry. No console access."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from prepare_probe import stamp_probe


@unittest.skipUnless(os.name == 'posix' and shutil.which('cc'), 'Native probe tests require Linux and cc')
class NativeProbe(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lab = self.root / 'lab'
        self.lab.mkdir()
        self.request = 'a' * 32
        self.source = (Path(__file__).parents[1] / 'bt_registry_probe.c').resolve()
        driver = self.root / 'driver.c'
        driver.write_text('''#include <unistd.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
static int mode, calls;
static ssize_t fake_write(int fd, const void *data, size_t size) {
    ++calls;
    if (mode==1 && calls==1) { errno=EINTR; return -1; }
    if (mode==2 && calls==1) { errno=ENOSPC; return -1; }
    if (mode==1 && size>17) size=17;
    return write(fd,data,size);
}
#define write fake_write
#define main probe_main
#include "''' + self.source.as_posix() + '''"
#undef main
#undef write
int sceRegMgrGetBin(long key, void *value, int size) {
    int slot=(int)((key-302055680L)/65536L)+1;
    memset(value,0,(size_t)size);
    if (slot==1 || (mode==3 && slot==2)) {
        const unsigned char identity[]={0xff,0xee,0xdd,0xcc,0xbb,0xaa};
        memcpy(value,identity,6);
    }
    return 0;
}
int main(int argc, char **argv) { mode=argc>1 ? atoi(argv[1]):0; return probe_main(); }
''')
        self.exe = self.root / 'probe'
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-DDIR_LAB="' + self.lab.as_posix() + '"', str(driver), '-o', str(self.exe)],
                       check=True, capture_output=True)
        self.exe.write_bytes(stamp_probe(self.exe.read_bytes(), self.request))

    def run_probe(self, mode=0, mac='AA:BB:CC:DD:EE:FF\n'):
        (self.lab / f'target-{self.request}.txt').write_text(mac)
        run = subprocess.run([str(self.exe), str(mode)], capture_output=True, text=True, timeout=5)
        result = json.loads((self.lab / f'probe-summary-{self.request}.json').read_text())
        return run, result

    def test_valid_request_is_private_and_complete(self):
        run, result = self.run_probe()
        self.assertEqual(run.returncode, 0)
        self.assertTrue(result['ok'])
        self.assertEqual(result['saved_bytes'], 1000)
        record = next(self.lab.glob('controller-*.bin'))
        self.assertEqual(record.stat().st_size, 1000)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('FFEEDDCCBBAA', run.stdout)

    def test_short_writes_and_eintr_are_completed(self):
        run, result = self.run_probe(mode=1)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(result['saved_bytes'], 1000)

    def test_failed_record_write_never_reports_success(self):
        run, result = self.run_probe(mode=2)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(result['ok'])
        self.assertEqual(result['saved_bytes'], 0)
        self.assertFalse(list(self.lab.glob('controller-*.bin')))

    def test_duplicate_matches_are_rejected(self):
        _, result = self.run_probe(mode=3)
        self.assertEqual(result['matching_records'], 2)
        self.assertFalse(result['ok'])
        self.assertFalse(list(self.lab.glob('controller-*.bin')))

    def test_invalid_mac_suffix_is_rejected(self):
        _, result = self.run_probe(mac='AA:BB:CC:DD:EE:FF junk')
        self.assertFalse(result['ok'])
        self.assertEqual(result['readable_records'], 0)

    def test_no_matching_controller(self):
        _, result = self.run_probe(mac='00:11:22:33:44:55')
        self.assertEqual(result['matching_records'], 0)
        self.assertFalse(result['ok'])


if __name__ == '__main__':
    unittest.main()
