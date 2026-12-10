import importlib
import io
import sys
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import signalbox

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


class Package(unittest.TestCase):
    def test_states_its_version(self):
        self.assertRegex(signalbox.__version__, r"^\d+\.\d+\.\d+")


class Pyproject(unittest.TestCase):
    """What pipx and other installers read: the command, the version, the packages."""

    def setUp(self):
        self.project = tomllib.loads(PYPROJECT.read_text())

    def test_the_signalbox_command_runs_the_command_line_with_its_arguments(self):
        module, _, name = self.project["project"]["scripts"]["signalbox"].partition(":")
        entry = getattr(importlib.import_module(module), name)
        printed = io.StringIO()
        with mock.patch.object(sys, "argv", ["signalbox", "--version"]), redirect_stdout(printed):
            code = entry()
        self.assertEqual(code, 0)
        self.assertIn(signalbox.__version__, printed.getvalue())

    def test_the_version_is_the_package_s_and_every_package_is_listed(self):
        self.assertEqual(self.project["tool"]["setuptools"]["dynamic"]["version"], {"attr": "signalbox.__version__"})
        root = PYPROJECT.parent
        found = sorted(str(path.parent.relative_to(root)).replace("/", ".") for path in (root / "signalbox").rglob("__init__.py"))
        self.assertEqual(sorted(self.project["tool"]["setuptools"]["packages"]), found)

    def test_it_asks_for_the_python_the_readme_promises_and_nothing_else(self):
        self.assertEqual(self.project["project"]["requires-python"], ">=3.11")
        self.assertNotIn("dependencies", self.project["project"])


if __name__ == "__main__":
    unittest.main()
