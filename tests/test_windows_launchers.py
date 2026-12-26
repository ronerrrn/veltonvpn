"""Local launchers must work from Explorer without activating a venv."""

import io
import os
import runpy
import shutil
import subprocess
import sys
import unittest
import venv
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_missing_dependency_reports_install_command(self):
        error = io.StringIO()
        with patch.dict(sys.modules, {"uvicorn": None}), redirect_stderr(error):
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(str(ROOT / "run_web.py"), run_name="__main__")
        self.assertIn("uvicorn", error.getvalue())
        self.assertIn("-m pip install -r requirements.txt", str(stopped.exception))

    @unittest.skipUnless(os.name == "nt", "Windows batch launchers")
    def test_batch_selects_local_python_and_propagates_exit_code(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "project with spaces"
            venv.EnvBuilder(with_pip=False).create(root / ".venv")
            for bat, script, args in (
                ("start_web.bat", "run_web.py", []),
                ("deploy_to_server.bat", "deploy.py", ["--check"]),
            ):
                with self.subTest(bat=bat):
                    shutil.copyfile(ROOT / bat, root / bat)
                    # Stub both entry points. Never start a real deployment.
                    (root / script).write_text(
                        "import sys\nfrom pathlib import Path\n"
                        "assert Path(sys.prefix) == Path.cwd() / '.venv'\n"
                        f"assert sys.argv[1:] == {args!r}\n"
                        "sys.exit(37)\n",
                        encoding="utf-8",
                    )
                    result = subprocess.run(
                        ["cmd.exe", "/d", "/c", "call", str(root / bat), *args],
                        cwd=temp, capture_output=True, timeout=15,
                        env={**os.environ, "VELTON_NO_PAUSE": "1"},
                    )
                    self.assertEqual(result.returncode, 37, result.stderr)
