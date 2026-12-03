"""Exercise the experimental getifaddrs guard with synthetic interface records."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from alisa_cli.install import native_files

ROOT = Path(__file__).resolve().parents[1]


class Lite1TunGuardInstall(unittest.TestCase):
    def test_flag_is_forwarded_to_the_reported_firmware_only(self):
        version = '0.369.1.46.4778262442.20261013.297'
        flag = 'ALICE_LITE1_TUN_IFA_GUARD'
        pipeline = {'gstPipeline': 'appsrc name=stream-src ! {SINK}'}
        config = {'audioclient': {'controller': {'playbackParams': {
            'OPUS_STREAM': pipeline.copy(), 'PCM_STREAM': pipeline.copy(),
        }}}}
        tasks = [{"arg": ["--platformd"]}, {"arg": ["--mediad"]}]

        class Station:
            def __init__(self, firmware):
                self.reads = {
                    'launch.json': json.dumps({'nodes': [{'tasks': tasks}]}),
                    'quasar.cfg': json.dumps(config), 'version_full': firmware,
                }

            def text(self, command):
                return self.reads[command.rsplit('/', 1)[-1]]

        for model, firmware, setting, enabled in (
            ('lite1', version, '1', True), ('lite1', version, '', False),
            ('lite1', 'other', '1', False), ('lite2', version, '1', False),
        ):
            with self.subTest(model=model, firmware=firmware, setting=setting), patch.dict(os.environ, {flag: setting}):
                files = native_files(Station(firmware), model)
                launch = json.loads(files['/data/opt/alisa-standalone/launch.bridge.json'])
                platformd, mediad = launch['nodes'][0]['tasks']
                self.assertEqual(flag + '=1' in platformd['envs'], enabled)
                self.assertNotIn(flag + '=1', mediad['envs'])


@unittest.skipUnless(os.name == 'posix' and shutil.which('cc'), 'Linux C toolchain')
class Lite1TunGuard(unittest.TestCase):
    def test_only_the_enabled_null_tun_address_is_replaced(self):
        provider = r'''
#include <errno.h>
#include <ifaddrs.h>
static struct sockaddr real_address = {.sa_family = AF_INET};
static struct ifaddrs records[3];
int getifaddrs(struct ifaddrs **list) {
    records[0] = (struct ifaddrs){.ifa_name="alisa-gpt", .ifa_next=&records[1]};
    records[1] = (struct ifaddrs){.ifa_name="other-tun", .ifa_next=&records[2]};
    records[2] = (struct ifaddrs){.ifa_name="alisa-gpt", .ifa_addr=&real_address};
    errno = EAGAIN;
    *list = records;
    return 0;
}
'''
        caller = r'''
#include <assert.h>
#include <errno.h>
#include <ifaddrs.h>
int main(int argc, char **argv) {
    struct ifaddrs *list;
    assert(getifaddrs(&list) == 0 && errno == EAGAIN);
    if (argv[1][0] == '1') assert(list->ifa_addr && list->ifa_addr->sa_family == AF_UNSPEC);
    else assert(list->ifa_addr == 0);
    assert(list->ifa_next->ifa_addr == 0);
    assert(list->ifa_next->ifa_next->ifa_addr->sa_family == AF_INET);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            (path / 'provider.c').write_text(provider)
            (path / 'caller.c').write_text(caller)
            subprocess.run(['cc','-shared','-fPIC','provider.c','-o','provider.so'],cwd=path,check=True)
            subprocess.run(['cc','caller.c','./provider.so','-o','caller'],cwd=path,check=True)
            source = ROOT / 'engines/native/station/vqe_tap.c'
            subprocess.run(['cc','-shared','-fPIC',str(source),'-ldl','-o','tap.so'],cwd=path,check=True)
            for value, expected in (('', '0'), ('10', '0'), ('1', '1')):
                with self.subTest(value=value):
                    subprocess.run(['./caller',expected],cwd=path,check=True,
                                   env={**os.environ,'LD_PRELOAD':str(path/'tap.so'),'ALICE_LITE1_TUN_IFA_GUARD':value})
