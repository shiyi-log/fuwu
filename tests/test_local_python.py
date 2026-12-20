"""检查本地测试替身的环境与真实 SSH 调用相互隔离。"""

import os
import sys
import unittest
from unittest.mock import patch

from tests.local_python import start_local_python


class LocalPythonTests(unittest.TestCase):
    def test_only_library_path_is_added_to_child_environment(self):
        for runtime in ({}, {"LD_LIBRARY_PATH": "/ci/python/lib:/ci/extra/lib"}):
            with self.subTest(runtime=runtime), patch.dict(
                os.environ, {"SSH_AUTH_SOCK": "ignored", "PYTHONPATH": "ignored", **runtime}, clear=True,
            ), patch("tests.local_python.Popen") as launch:
                original = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
                start_local_python(["-c", "pass"], env=original)
                self.assertEqual(original, {"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
                launch.assert_called_once_with([sys.executable, "-I", "-c", "pass"], env={**original, **runtime})
