"""Проверки обходного триггера по громкости.

Тесты используют временные поддельные amixer и голосовой клиент: ALSA,
микрофон и настоящий ChatGPT они не трогают.
"""
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIGGER = ROOT / "volume-trigger" / "trigger.sh"

AMIXER = """#!/usr/bin/env python3
import os
from pathlib import Path

queue = Path(os.environ["FAKE_VOLUME_QUEUE"])
lines = queue.read_text().splitlines()
value = lines[0] if lines else "60"
if lines:
    queue.write_text("\\n".join(lines[1:]) + ("\\n" if len(lines) > 1 else ""))
print(f"  Mono: Playback {value} [{value}%] [on]")
"""

VOICE_CLIENT = """#!/usr/bin/env python3
import os
import sys
from pathlib import Path

root = Path(os.environ["FAKE_CLIENT_DIR"])
action = sys.argv[1] if len(sys.argv) > 1 else ""
with (root / "calls").open("a") as log:
    log.write(action + "\\n")
"""


class ObserveVolume(unittest.TestCase):
    def observe(self, events):
        code = """
. "$TRIGGER"
action=
for event in "$@"; do
    value=${event%:*}
    now=${event#*:}
    action=
    observe_volume "$value" "$now"
    printf '%s\\n' "${action:-}"
done
"""
        args = [f"{value}:{at}" for value, at in events]
        result = subprocess.run(
            ["sh", "-c", code, "sh", *args],
            env={**os.environ, "TRIGGER": str(TRIGGER)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_open_fires_on_the_third_level_without_waiting_for_restore(self):
        self.assertEqual(
            self.observe([(10, 100), (40, 101), (20, 102)]),
            ["", "", "open"],
        )

    def test_close_fires_on_the_third_level_without_waiting_for_restore(self):
        self.assertEqual(
            self.observe([(10, 100), (20, 101), (40, 102)]),
            ["", "", "close"],
        )

    def test_restore_level_does_not_fire_or_start_a_new_sequence(self):
        self.assertEqual(
            self.observe(
                [(10, 100), (40, 101), (20, 102), (60, 103),
                 (10, 104), (20, 105), (40, 106)]
            ),
            ["", "", "open", "", "", "", "close"],
        )

    def test_unrelated_level_breaks_a_partial_sequence(self):
        self.assertEqual(
            self.observe([(10, 100), (40, 101), (60, 102), (10, 103),
                          (40, 104), (20, 105)]),
            ["", "", "", "", "", "open"],
        )

    def test_stale_partial_sequence_resets_after_twelve_seconds(self):
        self.assertEqual(
            self.observe([(10, 100), (40, 105), (20, 113)]),
            ["", "", ""],
        )

    def test_timeout_counts_from_the_first_level_not_the_last(self):
        self.assertEqual(
            self.observe([(10, 100), (40, 110), (20, 111)]),
            ["", "", "open"],
        )


class RunTrigger(unittest.TestCase):
    def start_fixture(self, volumes):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        bindir = root / "bin"
        bindir.mkdir()
        amixer = bindir / "amixer"
        amixer.write_text(AMIXER)
        amixer.chmod(0o700)
        client = root / "client.py"
        client.write_text(VOICE_CLIENT)
        client.chmod(0o700)
        queue = root / "volumes"
        queue.write_text("\n".join(str(value) for value in volumes) + "\n")
        uptime = root / "uptime"
        uptime.write_text("100 0\n")
        env = {
            **os.environ,
            "PATH": str(bindir) + os.pathsep + os.environ["PATH"],
            "FAKE_VOLUME_QUEUE": str(queue),
            "FAKE_CLIENT_DIR": str(root),
            "VOICE_CLIENT": str(client),
            "VOICE_STATE": str(root / "state"),
            "POLL_DELAY": ".02",
            "UPTIME_FILE": str(uptime),
        }
        process = subprocess.Popen(
            ["sh", str(TRIGGER), "run"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(self.stop_fixture, process)
        return process, root

    @staticmethod
    def stop_fixture(process):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        for stream in (process.stdout, process.stderr):
            if stream:
                stream.close()

    def wait_for(self, root, expected, timeout=4):
        calls = root / "calls"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if calls.exists() and expected in calls.read_text().splitlines():
                return
            time.sleep(.02)
        self.fail("Не дождались действия: " + expected)

    def test_three_levels_open_the_chat(self):
        _process, root = self.start_fixture(
            [60, 10, 10, 40, 40, 20, 20] + [60] * 20
        )
        self.wait_for(root, "open")
        self.assertNotIn("new", (root / "calls").read_text().splitlines())

    def test_three_levels_close_the_chat(self):
        _process, root = self.start_fixture(
            [60, 10, 10, 20, 20, 40, 40] + [60] * 20
        )
        self.wait_for(root, "close")

    def test_restore_does_not_repeat_the_action(self):
        _process, root = self.start_fixture(
            [60, 10, 10, 40, 40, 20, 20, 60, 60, 60] + [60] * 20
        )
        self.wait_for(root, "open")
        time.sleep(.3)
        self.assertEqual((root / "calls").read_text().splitlines().count("open"), 1)

    def test_single_volume_change_does_nothing(self):
        _process, root = self.start_fixture(
            [60, 10, 10, 60, 60] + [60] * 20
        )
        time.sleep(.4)
        self.assertFalse((root / "calls").exists())


if __name__ == "__main__":
    unittest.main()
