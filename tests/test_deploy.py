import hashlib
import io
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import deploy


class DeployTests(unittest.TestCase):
    def test_explicit_jump(self):
        args = deploy.connection("192.0.2.1", "2201", "ops@jump", "master_key", "jump key", "2202")
        self.assertEqual(args[-1], "root@192.0.2.1")
        self.assertIn("master_key", args)
        self.assertIn("2201", args)
        proxy = args[-2]
        for option in ("PreferredAuthentications=publickey", "StrictHostKeyChecking=yes",
                       "PasswordAuthentication=no", "KbdInteractiveAuthentication=no"):
            self.assertIn(option, args)
            self.assertIn(option, proxy)
        for part in ("jump key", "ops@jump", "2202", "-W", "[%h]:%p"):
            self.assertIn(part, proxy)
        self.assertNotIn("master_key", proxy)

    def test_config(self):
        args = deploy.connection("master", "", "", "", "", "")
        self.assertEqual(args[-1], "master")
        self.assertNotIn("-p", args)
        self.assertNotIn("-i", args)
        self.assertNotIn("ProxyCommand", str(args))

    def test_invalid_args(self):
        for jump in ("-oBad", "host;echo", "host%h", "fe80::1%eth0"):
            with self.assertRaises(ValueError):
                deploy.connection("master", None, jump, None, None, None)
        with self.assertRaises(ValueError):
            deploy.ssh_args("65536", None)

    def test_check_archive(self):
        def fake_ssh(args, stdin, **kwargs):
            data = stdin.read()
            self.assertIn(hashlib.sha256(data).hexdigest(), args[-1])
            self.assertNotIn("systemctl", args[-1])
            self.assertIn("sha256sum -c", args[-1])
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                self.assertEqual(set(tar.getnames()), {"bot", "bot/main.py", "web",
                                                      "run_web.py", "requirements.txt"})

        with TemporaryDirectory() as tmp, patch.object(deploy, "ROOT_DIR", Path(tmp)):
            for name in ("bot", "web", "web/.ssh"):
                (Path(tmp) / name).mkdir()
            for name in ("bot/main.py", "bot/.env", "web/.ssh/test", "bot/mock.key",
                         "run_web.py", "requirements.txt"):
                (Path(tmp) / name).touch()
            with patch.dict(os.environ, {"DEPLOY_SERVER": "master"}, clear=True), \
                    patch.object(sys, "argv", ["deploy.py", "--check"]), \
                    patch.object(subprocess, "run", side_effect=fake_ssh) as run:
                self.assertEqual(deploy.main(), 0)
                run.assert_called_once()
                run.side_effect = subprocess.CalledProcessError(255, ["ssh"])
                self.assertEqual(deploy.main(), 1)

    def test_release(self):
        script = shlex.split(deploy.remote_command("a" * 64, False))[2]
        self.assertLess(script.index("sha256sum -c"), script.index("tar -xzf"))
        self.assertIn("systemctl restart velton-web", script)
        self.assertNotIn("__ARCHIVE__", script)

    def test_release_failure_cleans_archive(self):
        bash = Path("C:/Program Files/Git/bin/bash.exe")
        if not bash.exists():
            bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash unavailable")
        data = b"invalid archive"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "deploy").mkdir()
            (root / "deploy/release.sh").write_text(
                "trap 'touch release-cleaned' EXIT\nexit 17\n", encoding="utf-8"
            )
            with patch.object(deploy, "ROOT_DIR", root):
                command = deploy.remote_command(hashlib.sha256(data).hexdigest(), False)
            script = shlex.split(command)[2].replace("/tmp/velton.", "./velton.")
            result = subprocess.run([bash, "-c", script], cwd=root, input=data, timeout=15)
            self.assertEqual(result.returncode, 17)
            self.assertTrue((root / "release-cleaned").exists())
            self.assertFalse(list(root.glob("velton.*")))
