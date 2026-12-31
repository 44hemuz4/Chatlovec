"""Process-level regression tests: only the owned application exits."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import acquire_instance

ROOT=Path(__file__).resolve().parents[1]

class LifecycleTests(unittest.TestCase):
    def test_instance_lock_released_after_exit(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.chatlovec.lock'
            first=acquire_instance(path)
            self.assertIsNotNone(first)
            code="from app import acquire_instance; import sys; h=acquire_instance(sys.argv[1]); sys.exit(0 if h is None else 1)"
            try:
                self.assertEqual(subprocess.run([sys.executable,'-c',code,str(path)],cwd=ROOT,timeout=10).returncode,0)
            finally: first.close()
            second=acquire_instance(path)
            self.assertIsNotNone(second)
            second.close()
    def test_exit_guard_ends_blocked_non_daemon(self):
        code="""import threading
from app import arm_exit_guard
threading.Thread(target=threading.Event().wait,daemon=False).start()
arm_exit_guard(.2)
"""
        result=subprocess.run([sys.executable,'-c',code],cwd=ROOT,timeout=8)
        self.assertEqual(result.returncode,0)
