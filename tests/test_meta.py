import ast
import sys
import tomllib
import unittest
from pathlib import Path

import envdock

REPO_ROOT = Path(__file__).resolve().parents[1]


class ProjectMetadataTests(unittest.TestCase):
    def setUp(self):
        self.data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_version_matches_package(self):
        self.assertEqual(self.data["project"]["version"], envdock.__version__)

    def test_requires_python_and_no_runtime_dependencies(self):
        self.assertEqual(self.data["project"]["requires-python"], ">=3.11")
        self.assertEqual(self.data["project"].get("dependencies", []), [])

    def test_console_script_entry_point(self):
        self.assertEqual(
            self.data["project"]["scripts"]["envdock"],
            "envdock.cli:main",
        )

    def test_package_only_imports_stdlib(self):
        package_dir = REPO_ROOT / "envdock"
        offenders = []
        for path in sorted(package_dir.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        continue
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    top = name.split(".")[0]
                    if top and top not in sys.stdlib_module_names and top != "envdock":
                        offenders.append((path.name, name))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
