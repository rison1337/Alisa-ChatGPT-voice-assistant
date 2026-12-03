"""Exercise the station script with a fake procfs and launcher."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.369.1.46.4778262442.20261013.297'


@unittest.skipUnless(os.name == 'posix' and shutil.which('flock'), 'station shell with flock')
class Lite1ProfileStartup(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ('base', 'runtime', 'proc', 'quasar', 'data', 'tools'):
            path = self.root / name
            path.mkdir()
            setattr(self, name, path)
        self.events = self.root / 'events'
        self.events.touch()
        (self.proc / 'device-tree').mkdir()
        (self.proc / 'device-tree/compatible').write_bytes(b'yandex,station-micro\0')
        (self.quasar / 'version_full').write_text(VERSION)
        (self.proc / 'net').mkdir()
        (self.proc / 'net/tcp').write_text('0: 0100007F:2693 00000000:0000 0A 0 0 0 0 0 200\n')
        self.script = self.root / 'profile.sh'
        hook = '''kill() {
    printf 'kill %s %s\n' "$1" "$2" >> "$FIXTURE/events"
    if [ "$2" = 10 ]; then
        awk '/^PPid:/{print "PPid: 1"; next} {print}' "$PROC/11/status" > "$PROC/11/parent.new"
        mv "$PROC/11/parent.new" "$PROC/11/status"
    fi
    mv "$PROC/$2" "$FIXTURE/exited-$2"
}
'''
        script = (ROOT / 'engines/native/station/profile.sh').read_text()
        # The fixture checks the readiness predicate without the full boot budget.
        script = script.replace('wait_ready "$STOCK" 120', 'wait_ready "$STOCK" 3')
        for original, replacement in (('/data/opt/alisa-standalone', self.base),
                                      ('/tmp/alisa-standalone', self.runtime),
                                      ('/system/vendor/quasar', self.quasar),
                                      ('/data/quasar', self.data), ('PROC=/proc', 'PROC=' + str(self.proc))):
            script = script.replace(original, str(replacement))
        self.script.write_text(script.replace('umask 077', hook + 'umask 077'))
        self.env = {**os.environ, 'PATH': str(self.tools) + os.pathsep + os.environ['PATH'], 'FIXTURE': str(self.root)}
        self.tool(self.tools / 'pidof', '''found=1
for f in "$FIXTURE"/proc/[0-9]*/name; do
    [ -f "$f" ] || continue
    for wanted in "$@"; do
        if [ "$(cat "$f")" = "$wanted" ]; then
            pid=${f%/name}; printf '%s ' "${pid##*/}"; found=0
        fi
    done
done
exit "$found"
''')
        self.tool(self.tools / 'sleep', 'exit 0\n')
        self.tool(self.base / 'profile.sh', 'exit 0\n')
        self.tool(self.quasar / 'q', 'printf "q %s\n" "$*" >> "$FIXTURE/events"\n')
        self.tool(self.quasar / 'quasar_launcher2', 'printf "launch\n" >> "$FIXTURE/events"\n')

    def tool(self, path, source):
        path.write_text('#!/bin/sh\n' + source)
        path.chmod(0o700)

    def process(self, pid, binary, arg, parent):
        directory = self.proc / str(pid)
        directory.mkdir()
        (directory / 'exe').symlink_to(self.quasar / binary)
        (directory / 'name').write_text(binary)
        (directory / 'cmdline').write_bytes(f'{self.quasar / binary}\0{arg}\0'.encode())
        (directory / 'stat').write_text(f'{pid} ({binary}) S ' + '0 ' * 18 + '200\n')
        (directory / 'status').write_text(f'State: S\nPPid: {parent}\n')
        return directory

    def action(self, name):
        return subprocess.run(['sh', str(self.script), name], env=self.env, capture_output=True, timeout=12)

    def ready_profile(self, path):
        self.process(10, 'quasar_launcher2', path, 1)
        platform = self.process(11, 'maind', '--platformd', 10)
        media = self.process(12, 'maind', '--mediad', 10)
        (platform / 'fd').mkdir()
        (platform / 'fd/3').symlink_to('socket:[200]')
        return platform, media

    def test_switch_removes_old_orphan_before_starting_a_launcher(self):
        self.process(10, 'quasar_launcher2', self.quasar / 'launch.json', 1)
        self.process(11, 'maind', '--platformd', 10)
        self.process(12, 'maind', '--cli', 1)
        result = self.action('bridge')
        self.assertIn(b'audio services did not become ready', result.stderr)
        self.assertEqual(self.events.read_text().splitlines(), ['kill -TERM 10', 'kill -KILL 11', 'launch'])
        self.assertTrue((self.proc / '12').exists())
        self.assertTrue((self.runtime / 'rollback.pending').exists())

    def test_switch_waits_for_worker_owned_by_another_supervisor(self):
        self.process(11, 'maind', '--platformd', 9)
        result = self.action('bridge')
        self.assertIn(b'overlapping launch refused', result.stderr)
        self.assertEqual(self.events.read_text(), '')

    def test_switch_leaves_the_pc_bridge_running(self):
        self.process(10, 'quasar_launcher2', '/data/opt/alice-voice/launch.bridge.json', 1)
        result = self.action('bridge')
        self.assertIn(b'Unrecognized Quasar launcher', result.stderr)
        self.assertEqual(self.events.read_text(), '')

    def test_stock_readiness_requires_both_audio_services_and_the_platform_socket(self):
        platform, media = self.ready_profile(self.quasar / 'launch.json')
        self.assertEqual(self.action('wait-stock').returncode, 0)
        self.assertEqual(self.action('stock').returncode, 0)
        self.assertEqual(self.events.read_text(), '')
        (media / 'status').write_text('State: S\nPPid: 9\n')
        self.assertNotEqual(self.action('wait-stock').returncode, 0)
        (media / 'status').write_text('State: S\nPPid: 10\n')
        (platform / 'fd/3').unlink()
        self.assertNotEqual(self.action('wait-stock').returncode, 0)

    def test_commit_requires_both_audio_hooks_and_keeps_rollback_on_failure(self):
        platform, media = self.ready_profile(self.base / 'launch.bridge.json')
        pending = self.runtime / 'rollback.pending'
        pending.touch()
        (platform / 'maps').write_text(str(self.base / 'vqe_tap.so'))
        self.assertNotEqual(self.action('commit').returncode, 0)
        self.assertTrue(pending.exists())
        (media / 'maps').write_text(str(self.base / 'tts_gate.so'))
        self.assertEqual(self.action('commit').returncode, 0)
        self.assertFalse(pending.exists())

    def test_stock_recovery_checks_readiness_before_clearing_rollback(self):
        self.ready_profile(self.quasar / 'launch.json')
        ready = self.root / 'ready'
        ready.mkdir()
        for pid in ('10', '11', '12'):
            (self.proc / pid).rename(ready / pid)
        self.process(13, 'maind', '--platformd', 1)
        pending = self.runtime / 'rollback.pending'
        pending.touch()
        self.tool(self.quasar / 'q', '''[ "$1" = start ] || exit 1
printf 'q start\n' >> "$FIXTURE/events"
mv "$FIXTURE"/ready/* "$FIXTURE/proc/"
''')
        result = self.action('stock')
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(self.events.read_text().splitlines(), ['kill -KILL 13', 'q start'])
        self.assertFalse(pending.exists())

    def test_other_firmware_keeps_existing_startup(self):
        (self.quasar / 'version_full').write_text('unknown')
        self.assertEqual(self.action('wait-stock').returncode, 0)
        self.assertEqual(self.action('stock').returncode, 0)
        self.assertEqual(self.events.read_text(), 'q restart\n')
