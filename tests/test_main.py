import os
import signal
import subprocess
import sys
import threading

# Stands in for arecord: 20 ms of silence every 20 ms. It dies on a broken pipe once needledrop stops reading.
FAKE_ARECORD = """\
#!{python}
import sys, time
while True:
    sys.stdout.buffer.write(bytes(3840))
    sys.stdout.buffer.flush()
    time.sleep(0.02)
"""

CONFIG = """\
audio:
  alsa_device: test
  sample_rate: 48000
  sample_duration_seconds: 12
recognition:
  interval_seconds: 20
  min_track_change_seconds: 30
"""


def test_sigterm_stops_the_outputs_and_exits_cleanly(tmp_path):
    # systemd and Docker stop the service with SIGTERM.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    arecord = bin_dir / "arecord"
    arecord.write_text(FAKE_ARECORD.format(python=sys.executable))
    arecord.chmod(0o755)
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}

    proc = subprocess.Popen(
        [sys.executable, "-m", "needledrop", "--config", str(config)],
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    lines: list[str] = []
    started = threading.Event()

    def read_stderr() -> None:
        for line in proc.stderr:
            lines.append(line)
            if "Started with 0 output(s)" in line:
                started.set()

    reader = threading.Thread(target=read_stderr, daemon=True)
    reader.start()
    try:
        assert started.wait(timeout=30), "".join(lines)
        proc.send_signal(signal.SIGTERM)
        returncode = proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    reader.join(timeout=5)
    log = "".join(lines)
    assert returncode == 0, log
    assert "Stopped 0 output(s)" in log
