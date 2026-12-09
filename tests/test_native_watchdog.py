"""Watchdog decisions using the station launcher and private process fixtures."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(sys.platform == 'win32', 'requires a POSIX shell and file locks')
class NativeWatchdog(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.base = self.root / 'native'
        self.runtime = self.root / 'runtime'
        self.tools = self.root / 'tools'
        self.commands = self.root / 'commands'
        self.proc = self.root / 'proc'
        for folder in (self.base / 'bin', self.runtime, self.tools, self.commands, self.proc):
            folder.mkdir(parents=True)
        self.launcher = self.base / 'run.sh'
        body = (ROOT / 'engines/native/station/run.sh').read_text()
        for original, fixture in (
            ('/data/opt/alisa-standalone', self.base),
            ('/data/opt/alisa-cli', self.tools),
            ('/tmp/alisa-standalone', self.runtime),
            ('/proc/', self.proc),
        ):
            body = body.replace(original, str(fixture) + ('/' if original.endswith('/') else ''))
        self.launcher.write_text(body)
        self.script(self.commands / 'pidof', 'exit 1')
        self.script(self.commands / 'logger', 'printf "%s\\n" "$*" >> "$FIXTURE_LOG"')
        self.script(self.commands / 'nohup', 'printf "%s\\n" "$*" >> "$FIXTURE_LAUNCHES"')
        self.script(self.commands / 'flock',
                    'exec ' + shlex.quote(sys.executable) + ' -c '
                    + shlex.quote('import fcntl, sys; fcntl.flock(int(sys.argv[-1]), '
                                  'fcntl.LOCK_EX | (fcntl.LOCK_NB if "-n" in sys.argv else 0))')
                    + ' "$@"')
        self.script(self.tools / 'vpn.sh', 'test "$1" = ready && test -f "$(dirname "$0")/vpn-ready"')
        self.script(self.base / 'bin/alisa-standalone', 'exit 2')
        (self.tools / 'native-autostart').touch()
        self.env = {**os.environ, 'PATH': str(self.commands) + os.pathsep + os.environ['PATH'],
                    'FIXTURE_LOG': str(self.root / 'log'), 'FIXTURE_LAUNCHES': str(self.root / 'launches')}

    @staticmethod
    def script(path, body):
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o700)

    def invoke(self, *args):
        result = subprocess.run(['sh', str(self.launcher), *args], env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def launches(self, count=0):
        path = self.root / 'launches'
        deadline = time.monotonic() + 2
        while True:
            launches = path.read_text().splitlines() if path.exists() else []
            if len(launches) >= count or time.monotonic() >= deadline:
                return launches
            time.sleep(.01)

    def test_recovers_a_missing_monitor_and_logs_attempt(self):
        self.invoke('recover')
        self.assertEqual(self.launches(1), [f'sh {self.launcher} monitor'])
        self.assertIn('watchdog', (self.root / 'log').read_text())

    def test_live_monitor_is_left_alone(self):
        (self.runtime / 'monitor.pid').write_text('123\n')
        process = self.proc / '123'
        process.mkdir()
        (process / 'cmdline').write_bytes(f'sh\0{self.launcher}\0monitor\0'.encode())
        self.invoke('recover')
        self.assertEqual(self.launches(), [])

    def test_required_vpn_must_be_ready_before_recovery(self):
        (self.tools / 'vpn-required').touch()
        (self.base / 'runtime.env').write_text(
            'export ALISA_VPN_REQUIRED=1\nexport ALISA_PROXY_URL=socks5h://127.0.0.1:18081\n'
            f'export LD_PRELOAD={self.tools}/mark.so\nexport ALISA_ICE_BIND_ADDRESS=172.31.254.1\n')
        (self.tools / 'mark.so').touch()
        self.invoke('recover')
        self.assertEqual(self.launches(), [])
        (self.tools / 'vpn-ready').touch()
        self.invoke('recover')
        self.assertEqual(self.launches(1), [f'sh {self.launcher} monitor'])

    def test_missing_vpn_environment_blocks_recovery_even_with_ready_tunnel(self):
        (self.tools / 'vpn-required').touch()
        (self.tools / 'vpn-ready').touch()
        self.invoke('recover')
        self.assertEqual(self.launches(), [])

    def test_manual_stop_pauses_until_a_manual_start(self):
        self.invoke('stop')
        self.assertTrue((self.runtime / 'recovery-paused').exists())
        self.invoke('recover')
        self.assertEqual(self.launches(), [])
        self.invoke('start')
        self.assertFalse((self.runtime / 'recovery-paused').exists())
        self.assertCountEqual(self.launches(2), [f'sh {self.launcher} monitor', f'sh {self.launcher} watch'])

    def test_disabling_autostart_prevents_recovery(self):
        (self.tools / 'native-autostart').unlink()
        self.invoke('recover')
        self.assertEqual(self.launches(), [])

    def test_update_pause_is_independent_of_manual_stop(self):
        self.invoke('stop', '--update')
        self.invoke('recover')
        self.assertEqual(self.launches(), [])
        (self.runtime / 'update-paused').unlink()
        self.invoke('recover')
        self.assertEqual(self.launches(1), [f'sh {self.launcher} monitor'])
        self.invoke('stop')
        self.invoke('stop', '--update')
        (self.runtime / 'update-paused').unlink()
        self.invoke('recover')
        self.assertEqual(self.launches(), [f'sh {self.launcher} monitor'])

    def test_lifecycle_lock_is_held_during_monitor_exec_handoff(self):
        import fcntl

        self.env['FIXTURE_ROOT'] = str(self.root)
        self.script(self.commands / 'nohup', '''
if [ "$3" = monitor ]; then
    : > "$FIXTURE_ROOT/monitor-entered"
    for i in 1 2 3 4 5 6 7 8 9 10; do
        [ ! -e "$FIXTURE_ROOT/allow-exit" ] || exit 0
        sleep .2
    done
fi
''')
        self.addCleanup((self.root / 'allow-exit').touch)
        self.invoke('start')
        deadline = time.monotonic() + 2
        while not (self.root / 'monitor-entered').exists():
            if time.monotonic() >= deadline:
                self.fail('monitor did not enter the delayed exec fixture')
            time.sleep(.01)
        with (self.runtime / 'lifecycle.lock').open() as lock:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
