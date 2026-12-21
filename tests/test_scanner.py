import tempfile
import unittest
from pathlib import Path

from envdock.scanner import SCAN_EXTENSIONS, SKIP_DIRS, scan, scan_text


class ScanTextTests(unittest.TestCase):
    def test_javascript_and_typescript_patterns(self):
        text = (
            "const a = process.env.API_URL;\n"
            'const b = process.env["SECRET_KEY"];\n'
            "const c = process.env['SINGLE_KEY'];\n"
            "const d = import.meta.env.VITE_MODE;\n"
            'const e = import.meta.env["VITE_FLAG"];\n'
            "const f = import.meta.env['VITE_OTHER'];\n"
        )
        refs = scan_text(text, "app.ts")
        self.assertEqual(
            [(r.key, r.line, r.pattern) for r in refs],
            [
                ("API_URL", 1, "process.env.API_URL"),
                ("SECRET_KEY", 2, 'process.env["SECRET_KEY"]'),
                ("SINGLE_KEY", 3, 'process.env["SINGLE_KEY"]'),
                ("VITE_MODE", 4, "import.meta.env.VITE_MODE"),
                ("VITE_FLAG", 5, 'import.meta.env["VITE_FLAG"]'),
                ("VITE_OTHER", 6, 'import.meta.env["VITE_OTHER"]'),
            ],
        )
        self.assertTrue(all(r.path == "app.ts" for r in refs))

    def test_python_patterns(self):
        text = (
            "import os\n"
            'x = os.getenv("REDIS_URL")\n'
            "y = os.getenv('DB_HOST', 'localhost')\n"
            'z = os.environ["TOKEN"]\n'
            "w = os.environ.get('TIMEOUT')\n"
            "v = os.environ.get('RETRIES', 3)\n"
        )
        refs = scan_text(text, "main.py")
        self.assertEqual(
            [(r.key, r.line, r.pattern) for r in refs],
            [
                ("REDIS_URL", 2, 'os.getenv("REDIS_URL")'),
                ("DB_HOST", 3, 'os.getenv("DB_HOST")'),
                ("TOKEN", 4, 'os.environ["TOKEN"]'),
                ("TIMEOUT", 5, 'os.environ.get("TIMEOUT")'),
                ("RETRIES", 6, 'os.environ.get("RETRIES")'),
            ],
        )

    def test_whitespace_inside_python_calls_is_tolerated(self):
        text = 'x = os.getenv( "SPACED" )\ny = os.environ[ "OTHER" ]\nz = os.environ.get( "THIRD" , 1)\n'
        refs = scan_text(text, "a.py")
        self.assertEqual([r.key for r in refs], ["SPACED", "OTHER", "THIRD"])

    def test_dynamic_access_is_ignored(self):
        text = (
            "process.env[key]\n"
            "os.environ[name]\n"
            'os.getenv(variable)\n'
            'os.environ.get(f"PREFIX_{x}")\n'
            "import.meta.env[key]\n"
        )
        self.assertEqual(scan_text(text, "app.ts"), [])

    def test_word_boundaries_prevent_false_positives(self):
        text = (
            "myprocess.env.FOO\n"
            "foo.process.env.BAR\n"
            'my_os.getenv("A")\n'
            'x.os.getenv("B")\n'
            "osx.environ['C']\n"
            "some_import.meta.env.VITE_D\n"
        )
        self.assertEqual(scan_text(text, "app.js"), [])

    def test_columns_and_order_within_a_line(self):
        text = 'x = os.getenv("FIRST") + os.getenv("SECOND")\n'
        refs = scan_text(text, "a.py")
        self.assertEqual([r.key for r in refs], ["FIRST", "SECOND"])
        self.assertLess(refs[0].column, refs[1].column)
        self.assertEqual(refs[0].column, text.index("os.getenv"))

    def test_multiple_lines_and_crlf(self):
        refs = scan_text("a\r\nb = process.env.X\r\n", "a.js")
        self.assertEqual([(r.key, r.line) for r in refs], [("X", 2)])

    def test_unicode_text_around_patterns_is_fine(self):
        refs = scan_text('# comment with é and 漢字\nx = os.getenv("KEY")\n', "a.py")
        self.assertEqual([r.key for r in refs], ["KEY"])


class ScanTreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_relative_posix_paths_and_sorting(self):
        self._write("b.py", 'x = os.getenv("B")\n')
        self._write("nested/a.py", 'x = os.getenv("A")\ny = os.getenv("A2")\n')
        self._write("a.js", "const x = process.env.JS;\n")
        refs = scan(self.root)
        self.assertEqual(
            [(r.path, r.line, r.key) for r in refs],
            [
                ("a.js", 1, "JS"),
                ("b.py", 1, "B"),
                ("nested/a.py", 1, "A"),
                ("nested/a.py", 2, "A2"),
            ],
        )

    def test_extension_filter(self):
        for ext in SCAN_EXTENSIONS:
            self._write(f"file{ext}", 'x = os.getenv("KEY")\n')
        self._write("README.md", "os.getenv('IGNORED')\n")
        self._write("notes.txt", "process.env.IGNORED\n")
        self._write("Makefile", "os.getenv('IGNORED')\n")
        refs = scan(self.root)
        self.assertEqual(len(refs), len(SCAN_EXTENSIONS))
        self.assertTrue(all(r.key == "KEY" for r in refs))

    def test_uppercase_extension_is_scanned(self):
        self._write("SCRIPT.PY", 'x = os.getenv("KEY")\n')
        self.assertEqual([r.key for r in scan(self.root)], ["KEY"])

    def test_skipped_directories(self):
        self._write("ok.py", 'x = os.getenv("VISIBLE")\n')
        for skip in SKIP_DIRS:
            self._write(f"{skip}/inner.py", 'x = os.getenv("HIDDEN")\n')
            self._write(f"sub/{skip}/deeper/inner.py", 'x = os.getenv("HIDDEN")\n')
        refs = scan(self.root)
        self.assertEqual([r.key for r in refs], ["VISIBLE"])

    def test_dotenv_files_are_skipped(self):
        self._write(".env", 'process.env.FROM_ENV=1\n')
        self._write(".env.example", 'os.getenv("FROM_EXAMPLE")\n')
        self._write(".env.py", 'os.getenv("FROM_DOTENV_PY")\n')
        self._write(".env.local.ts", "process.env.FROM_LOCAL\n")
        self._write("real.py", 'os.getenv("REAL")\n')
        self.assertEqual([r.key for r in scan(self.root)], ["REAL"])

    def test_custom_skip_dirs_and_extensions(self):
        self._write("vendor/a.py", 'x = os.getenv("VENDOR")\n')
        self._write("src/a.py", 'x = os.getenv("SRC")\n')
        self._write("src/a.txt", 'x = os.getenv("TXT")\n')
        refs = scan(
            self.root,
            skip_dirs=frozenset({"vendor"}),
            extensions=frozenset({".py", ".txt"}),
        )
        self.assertEqual([r.key for r in refs], ["SRC", "TXT"])

    def test_undecodable_bytes_are_replaced_not_fatal(self):
        path = self.root / "bad.py"
        path.write_bytes(b"# \xff\xfe\nx = os.getenv('STILL_FOUND')\n")
        refs = scan(self.root)
        self.assertEqual([(r.key, r.line) for r in refs], [("STILL_FOUND", 2)])

    def test_empty_directory(self):
        self.assertEqual(scan(self.root), [])


if __name__ == "__main__":
    unittest.main()
