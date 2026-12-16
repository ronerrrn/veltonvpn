"""Run the release script against a disposable tree and simulated systemd."""
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest


class Release(unittest.TestCase):
    def simulate(self, fail):
        script = Path("deploy/release.sh").read_text(encoding="utf-8")
        bash = Path("C:/Program Files/Git/bin/bash.exe")
        if not bash.exists():
            bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash unavailable")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "venv/bin").mkdir(parents=True)
            python = root / "venv/bin/python"
            python.write_text('#!/bin/sh\necho 8080\n')
            python.chmod(0o755)
            for name in ("bot", "web"):
                (root / name).mkdir()
                (root / name / "version").write_text("new")
            (root / "requirements.txt").write_text("same")
            (root / "run_web.py").write_text("new")
            (root / ".env").write_text("unchanged")
            with tarfile.open(root / "test.tar.gz", "w:gz") as archive:
                for name in ("bot", "web", "requirements.txt", "run_web.py"):
                    archive.add(root / name, arcname=name)
            for file in ("bot/version", "web/version", "run_web.py"):
                (root/file).write_text("old")
            stubs = """
flock() { :; }
sleep() { :; }
docker() { :; }
systemctl() { echo "$@" >> calls; }
curl() {
  if [[ "$FAIL" == 1 && "$(cat bot/version)" == new ]]; then return 1; fi
  echo '{"ok":true}'
}
"""
            script = script.replace("cd /opt/velton-bot", stubs + f"FAIL={int(fail)}")
            script = script.replace("__ARCHIVE__", "test.tar.gz")
            run = subprocess.run([str(bash), "-c", script], cwd=root, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, int(fail), run.stderr)
            for file in ("bot/version", "web/version", "run_web.py"):
                self.assertEqual((root/file).read_text(), "old" if fail else "new")
            self.assertEqual((root / ".env").read_text(), "unchanged")
            if fail:
                self.assertIn("restart velton-web velton-bot", (root / "calls").read_text())

    def test_success(self):
        self.simulate(False)

    def test_rollback(self):
        self.simulate(True)
