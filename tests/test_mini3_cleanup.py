"""Concurrent display cleanup must not recreate or retain a dead session."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('bash') and shutil.which('flock'), 'requires Bash/flock')
class Mini3Cleanup(unittest.TestCase):
    def test_waiting_restore_exits_after_another_restore_removes_session(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = (ROOT / 'assets/native/clock-isolation.sh').read_text()
            # Only temporary files: no sysfs writes, mounts, or shared locks.
            (root / 'clock-isolation.sh').write_text(source.replace(
                '/tmp/alisa-clock-eyes-restore.lock', str(root / 'restore.lock')))
            shutil.copyfile(ROOT / 'assets/native/clock-display.sh', root / 'clock-display.sh')
            env = {**os.environ, 'BASE': folder, 'FIXTURE': folder}
            result = subprocess.run(['bash', '-euc', r'''
. "$BASE/clock-isolation.sh"
iso_mounted() { return 1; }
session="$FIXTURE/session"
mkdir -p "$session/original" "$session/shadow"
printf '/sys/devices/alisa-fixture/leds\n' > "$session/real"
waiter=''
cleanup() { [ -z "$waiter" ] || kill "$waiter" 2>/dev/null || true; }
trap cleanup EXIT
(
    flock() {
        : > "$FIXTURE/waiting"
        while [ ! -f "$FIXTURE/go" ]; do sleep .01; done
        command flock "$@"
    }
    iso_restore "$session"
) &
waiter=$!
for attempt in $(seq 1 200); do
    [ ! -f "$FIXTURE/waiting" ] || break
    sleep .01
done
[ -f "$FIXTURE/waiting" ]
# A queued restoration must not create a lock inside the deletable session.
[ ! -e "$session/restore.lock" ]
iso_restore "$session"
[ ! -d "$session" ]
: > "$FIXTURE/go"
wait "$waiter"
waiter=''
[ ! -d "$session" ]
# Repeated cleanup and the guardian both terminate after removal.
iso_restore "$session"
iso_guard "$session" 999999999
'''], env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode())


if __name__ == '__main__':
    unittest.main()
