import tempfile
import unittest
from pathlib import Path

from envdock.parser import parse_text
from envdock.sync import apply_sync, backup_path_for, missing_keys


class MissingKeysTests(unittest.TestCase):
    def test_missing_keys_are_sorted(self):
        example = parse_text("ZED=1\nALPHA=2\nMIDDLE=3\n")
        actual = parse_text("MIDDLE=keep\n")
        self.assertEqual(missing_keys(example, actual), ["ALPHA", "ZED"])

    def test_existing_env_file_means_nothing_is_missing(self):
        example = parse_text("A=1\nB=2\n")
        actual = parse_text("B=2\nA=1\n")
        self.assertEqual(missing_keys(example, actual), [])

    def test_absent_env_file_means_all_example_keys_are_missing(self):
        example = parse_text("B=1\nA=2\n")
        self.assertEqual(missing_keys(example, None), ["A", "B"])

    def test_duplicate_actual_keys_still_count_as_present(self):
        example = parse_text("A=1\nB=2\n")
        actual = parse_text("A=1\nA=2\n")
        self.assertEqual(missing_keys(example, actual), ["B"])


class BackupPathTests(unittest.TestCase):
    def test_backup_path_appends_bak(self):
        self.assertEqual(backup_path_for(Path(".env")), Path(".env.bak"))
        self.assertEqual(backup_path_for(Path("config/.env.local")), Path("config/.env.local.bak"))


class ApplySyncCreateTests(unittest.TestCase):
    def test_creates_missing_file_with_lf_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            result = apply_sync(env_path, ["B", "A"])
            self.assertTrue(result.created)
            self.assertIsNone(result.backup_path)
            self.assertEqual(result.appended, ("B", "A"))
            self.assertEqual(env_path.read_bytes(), b"B=\nA=\n")
            self.assertFalse(backup_path_for(env_path).exists())

    def test_created_file_has_no_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            apply_sync(env_path, ["A"])
            self.assertFalse(env_path.read_bytes().startswith(b"\xef\xbb\xbf"))


class ApplySyncAppendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env_path = self.root / ".env"

    def tearDown(self):
        self.tmp.cleanup()

    def _apply(self, original: bytes, keys):
        self.env_path.write_bytes(original)
        return apply_sync(self.env_path, keys)

    def test_appends_with_one_blank_line_separator(self):
        result = self._apply(b"A=1\n", ["B", "C"])
        self.assertFalse(result.created)
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\nB=\nC=\n")
        self.assertEqual(result.backup_path, self.root / ".env.bak")
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1\n")

    def test_existing_values_are_untouched_byte_for_byte(self):
        original = b"# header\nA=\"keep me\"  # inline\n  weird spacing = 1\n"
        self._apply(original, ["NEW"])
        content = self.env_path.read_bytes()
        self.assertTrue(content.startswith(original))
        self.assertTrue(content.endswith(b"\n\nNEW=\n"))

    def test_missing_trailing_newline_gets_separator(self):
        self._apply(b"A=1", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\nB=\n")

    def test_existing_blank_line_is_not_doubled(self):
        self._apply(b"A=1\n\n", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\nB=\n")

    def test_existing_trailing_blank_lines_are_preserved_as_is(self):
        self._apply(b"A=1\n\n\n", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\n\nB=\n")

    def test_empty_file_gets_no_leading_blank_line(self):
        self._apply(b"", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"B=\n")

    def test_crlf_line_endings_are_preserved(self):
        self._apply(b"A=1\r\nB=2\r\n", ["C", "D"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\r\nB=2\r\n\r\nC=\r\nD=\r\n")
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1\r\nB=2\r\n")

    def test_crlf_file_with_blank_line_already(self):
        self._apply(b"A=1\r\n\r\n", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\r\n\r\nB=\r\n")

    def test_file_without_any_newline_defaults_to_lf(self):
        self._apply(b"A=1", ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\nB=\n")

    def test_bom_is_preserved(self):
        original = b"\xef\xbb\xbfA=1\n"
        self._apply(original, ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"\xef\xbb\xbfA=1\n\nB=\n")
        self.assertEqual((self.root / ".env.bak").read_bytes(), original)

    def test_backup_overwrites_previous_backup(self):
        backup = self.root / ".env.bak"
        backup.write_bytes(b"stale backup\n")
        result = self._apply(b"A=1\n", ["B"])
        self.assertEqual(backup.read_bytes(), b"A=1\n")
        self.assertEqual(result.backup_path, backup)

    def test_backup_keeps_original_after_second_sync(self):
        self._apply(b"A=1\n", ["B"])
        result = apply_sync(self.env_path, ["C"])
        self.assertEqual((self.root / ".env.bak").read_bytes(), b"A=1\n\nB=\n")
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n\nB=\n\nC=\n")
        self.assertEqual(result.appended, ("C",))

    def test_values_are_never_copied_from_example(self):
        self._apply(b"A=secret\n", ["B", "C"])
        content = self.env_path.read_text(encoding="utf-8")
        self.assertIn("B=\n", content)
        self.assertIn("C=\n", content)

    def test_backup_failure_leaves_env_untouched(self):
        self.env_path.write_bytes(b"A=1\n")
        backup = self.root / ".env.bak"
        backup.mkdir()  # a directory cannot be replaced by the backup file
        with self.assertRaises(OSError):
            apply_sync(self.env_path, ["B"])
        self.assertEqual(self.env_path.read_bytes(), b"A=1\n")
        self.assertFalse((backup / ".env").exists())


if __name__ == "__main__":
    unittest.main()
