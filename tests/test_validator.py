import unittest

from envdock.parser import parse_text
from envdock.scanner import Reference
from envdock.validator import (
    CODE_DUPLICATE,
    CODE_EMPTY,
    CODE_EXTRA,
    CODE_MISSING,
    CODE_TYPE,
    CODE_UNDOCUMENTED,
    CODE_UNKNOWN_TYPE,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    Finding,
    is_empty_value,
    is_valid_type_value,
    sort_findings,
    undocumented_findings,
    validate,
)


def codes(findings):
    return [(f.code, f.key, f.severity) for f in findings]


class DiffTests(unittest.TestCase):
    def test_identical_files_produce_no_findings(self):
        actual = parse_text("A=1\nB=2\n")
        example = parse_text("A=1\nB=2\n")
        self.assertEqual(validate(actual, example), [])

    def test_missing_keys_are_errors(self):
        actual = parse_text("A=1\n")
        example = parse_text("B=2\nA=1\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_MISSING, "B", SEVERITY_ERROR)])
        self.assertEqual(findings[0].line, 1)
        self.assertEqual(findings[0].message, "defined in .env.example, missing from .env")

    def test_extra_keys_are_warnings(self):
        actual = parse_text("A=1\nLEGACY=2\n")
        example = parse_text("A=1\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_EXTRA, "LEGACY", SEVERITY_WARNING)])
        self.assertEqual(findings[0].line, 2)
        self.assertEqual(findings[0].message, "in .env, not documented in .env.example")

    def test_missing_and_extra_together(self):
        actual = parse_text("EXTRA=1\n")
        example = parse_text("DOCUMENTED=1\n")
        findings = validate(actual, example)
        self.assertEqual(
            codes(findings),
            [
                (CODE_MISSING, "DOCUMENTED", SEVERITY_ERROR),
                (CODE_EXTRA, "EXTRA", SEVERITY_WARNING),
            ],
        )

    def test_extra_key_with_empty_value_is_only_extra(self):
        actual = parse_text("EXTRA=\n")
        example = parse_text("")
        self.assertEqual(codes(validate(actual, example)), [(CODE_EXTRA, "EXTRA", SEVERITY_WARNING)])


class EmptyValueTests(unittest.TestCase):
    def test_is_empty_value(self):
        for value in ["", "   ", "\t", "\n"]:
            self.assertTrue(is_empty_value(value), repr(value))
        for value in ["x", " 0 ", "false"]:
            self.assertFalse(is_empty_value(value), repr(value))

    def test_empty_actual_with_non_empty_example_is_an_error(self):
        for env_text in ["A=\n", "A=   \n", 'A=""\n', "A=''\n", 'A="   "\n']:
            with self.subTest(env=env_text):
                findings = validate(parse_text(env_text), parse_text("A=placeholder\n"))
                self.assertEqual(codes(findings), [(CODE_EMPTY, "A", SEVERITY_ERROR)])
                self.assertEqual(
                    findings[0].message,
                    "value is empty (example has a placeholder)",
                )

    def test_empty_actual_and_empty_example_is_fine(self):
        self.assertEqual(validate(parse_text("A=\n"), parse_text("A=\n")), [])
        self.assertEqual(validate(parse_text('A=""\n'), parse_text("A=   \n")), [])

    def test_non_empty_actual_with_empty_example_is_fine(self):
        self.assertEqual(validate(parse_text("A=value\n"), parse_text("A=\n")), [])


class TypeRuleTests(unittest.TestCase):
    def test_int_valid_and_invalid(self):
        for value in ["0", "3000", "-5", "-0", "999999999999999999999"]:
            self.assertTrue(is_valid_type_value("int", value), value)
        for value in ["", "1.5", "+5", "abc", "1 2", "1_000", "0x10", "1e3", "\u0663", "--1", "-"]:
            self.assertFalse(is_valid_type_value("int", value), value)

    def test_bool_valid_and_invalid(self):
        for value in ["true", "false", "TRUE", "False", "1", "0", "yes", "NO", "On", "off"]:
            self.assertTrue(is_valid_type_value("bool", value), value)
        for value in ["", "maybe", "2", "-1", "y", "n", "on ", " true"]:
            self.assertFalse(is_valid_type_value("bool", value), value)

    def test_url_valid_and_invalid(self):
        for value in [
            "http://example.com",
            "https://example.com",
            "HTTPS://Example.com/Path?q=1#frag",
            "http://localhost:3000",
            "http://127.0.0.1:8080/a",
            "https://user:pass@example.com/path",
        ]:
            self.assertTrue(is_valid_type_value("url", value), value)
        for value in [
            "",
            "example.com",
            "ftp://example.com",
            "http://",
            "https:///path",
            "http://exa mple.com",
            "not a url",
            "http://example.com:abc",
            "http://example.com:99999",
            "mailto:user@example.com",
        ]:
            self.assertFalse(is_valid_type_value("url", value), value)

    def test_unknown_type_is_never_valid(self):
        self.assertFalse(is_valid_type_value("uuid", "anything"))

    def test_type_hint_reports_invalid_value_without_echoing_it(self):
        example = parse_text("# @type:int\nPORT=3000\n")
        actual = parse_text("PORT=secret-value\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_TYPE, "PORT", SEVERITY_ERROR)])
        self.assertEqual(findings[0].message, "expected int, got an invalid value")
        self.assertNotIn("secret-value", findings[0].message)

    def test_valid_values_pass_all_types(self):
        example = parse_text(
            "# @type:int\nPORT=3000\n"
            "# @type:url\nAPI_URL=https://example.com\n"
            "# @type:bool\nDEBUG=false\n"
        )
        actual = parse_text("PORT=-1\nAPI_URL=http://localhost:8000\nDEBUG=YES\n")
        self.assertEqual(validate(actual, example), [])

    def test_empty_actual_gets_empty_error_but_not_type_error(self):
        example = parse_text("# @type:int\nPORT=3000\n")
        actual = parse_text("PORT=\n")
        self.assertEqual(codes(validate(actual, example)), [(CODE_EMPTY, "PORT", SEVERITY_ERROR)])

    def test_hints_are_skipped_when_example_value_is_empty(self):
        example = parse_text("# @type:int\nPORT=\n")
        actual = parse_text("PORT=not-an-int\n")
        self.assertEqual(validate(actual, example), [])

    def test_unknown_type_is_a_warning(self):
        example = parse_text("# @type:uuid\nID=123\n")
        actual = parse_text("ID=123\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_UNKNOWN_TYPE, "ID", SEVERITY_WARNING)])
        self.assertEqual(findings[0].message, "unknown @type:uuid hint in .env.example")

    def test_unknown_type_warning_still_applies_when_example_value_is_empty(self):
        example = parse_text("# @type:uuid\nID=\n")
        actual = parse_text("ID=abc\n")
        self.assertEqual(codes(validate(actual, example)), [(CODE_UNKNOWN_TYPE, "ID", SEVERITY_WARNING)])

    def test_unknown_type_is_per_hint_token(self):
        example = parse_text("# @type:int\n# @type:uuid\nX=1\n")
        actual = parse_text("X=2\n")
        self.assertEqual(codes(validate(actual, example)), [(CODE_UNKNOWN_TYPE, "X", SEVERITY_WARNING)])

    def test_missing_key_gets_no_type_finding(self):
        example = parse_text("# @type:int\nPORT=3000\n")
        actual = parse_text("")
        self.assertEqual(codes(validate(actual, example)), [(CODE_MISSING, "PORT", SEVERITY_ERROR)])


class DuplicateValidationTests(unittest.TestCase):
    def test_duplicate_in_actual_file_is_an_error(self):
        actual = parse_text("A=1\nA=2\n")
        example = parse_text("A=1\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_DUPLICATE, "A", SEVERITY_ERROR)])
        self.assertEqual(findings[0].message, "line 2 duplicates line 1")

    def test_duplicate_in_example_file_is_an_error(self):
        actual = parse_text("A=1\n")
        example = parse_text("A=1\nA=2\n")
        findings = validate(actual, example)
        self.assertEqual(codes(findings), [(CODE_DUPLICATE, "A", SEVERITY_ERROR)])
        self.assertEqual(findings[0].message, "line 2 duplicates line 1 in .env.example")

    def test_last_value_wins_for_type_checks(self):
        example = parse_text("# @type:int\nA=1\n")
        valid_last = validate(parse_text("A=not-int\nA=2\n"), example)
        self.assertEqual(codes(valid_last), [(CODE_DUPLICATE, "A", SEVERITY_ERROR)])
        invalid_last = validate(parse_text("A=2\nA=not-int\n"), example)
        self.assertEqual(
            codes(invalid_last),
            [
                (CODE_TYPE, "A", SEVERITY_ERROR),
                (CODE_DUPLICATE, "A", SEVERITY_ERROR),
            ],
        )


class OrderingTests(unittest.TestCase):
    def test_categories_are_ordered_and_keys_sorted(self):
        example = parse_text(
            "# @type:int\nZED=1\n"
            "MISSING_B=1\n"
            "MISSING_A=1\n"
            "# @type:int\nINT_BAD=1\n"
            "# @type:uuid\nWEIRD=1\n"
            "DUP=1\n"
            "DUP=2\n"
        )
        actual = parse_text(
            "ZED=1\n"
            "INT_BAD=abc\n"
            "DUP=1\n"
            "MY_EXTRA=1\n"
            "WEIRD=1\n"
        )
        findings = validate(actual, example)
        self.assertEqual(
            [f.code for f in findings],
            [
                CODE_MISSING,
                CODE_MISSING,
                CODE_TYPE,
                CODE_DUPLICATE,
                CODE_EXTRA,
                CODE_UNKNOWN_TYPE,
            ],
        )
        self.assertEqual([f.key for f in findings[:2]], ["MISSING_A", "MISSING_B"])

    def test_sort_findings_orders_undocumented_by_path_line_then_key(self):
        findings = [
            Finding(code=CODE_UNDOCUMENTED, severity=SEVERITY_WARNING, key="B", path="b.py", line=1, snippet="x"),
            Finding(code=CODE_UNDOCUMENTED, severity=SEVERITY_WARNING, key="A", path="a.py", line=10, snippet="x"),
            Finding(code=CODE_UNDOCUMENTED, severity=SEVERITY_WARNING, key="A", path="a.py", line=9, snippet="x"),
            Finding(code=CODE_MISSING, severity=SEVERITY_ERROR, key="Z", message="m"),
            Finding(code=CODE_EXTRA, severity=SEVERITY_WARNING, key="C", message="m"),
        ]
        ordered = sort_findings(findings)
        self.assertEqual(
            [(f.code, f.path, f.line, f.key) for f in ordered],
            [
                (CODE_MISSING, None, None, "Z"),
                (CODE_EXTRA, None, None, "C"),
                (CODE_UNDOCUMENTED, "a.py", 9, "A"),
                (CODE_UNDOCUMENTED, "a.py", 10, "A"),
                (CODE_UNDOCUMENTED, "b.py", 1, "B"),
            ],
        )


class ScanFindingTests(unittest.TestCase):
    def test_only_undocumented_keys_are_flagged(self):
        example = parse_text("DOCUMENTED=1\n")
        refs = [
            Reference(key="DOCUMENTED", path="a.py", line=1, column=0, pattern='os.getenv("DOCUMENTED")'),
            Reference(key="REDIS_URL", path="src/cache.py", line=9, column=4, pattern='os.getenv("REDIS_URL")'),
            Reference(key="STRIPE_KEY", path="src/payments.ts", line=14, column=11, pattern="process.env.STRIPE_KEY"),
        ]
        findings = undocumented_findings(refs, example)
        self.assertEqual(
            codes(findings),
            [
                (CODE_UNDOCUMENTED, "REDIS_URL", SEVERITY_WARNING),
                (CODE_UNDOCUMENTED, "STRIPE_KEY", SEVERITY_WARNING),
            ],
        )
        self.assertEqual(findings[0].path, "src/cache.py")
        self.assertEqual(findings[0].line, 9)
        self.assertEqual(findings[0].snippet, 'os.getenv("REDIS_URL")')
        self.assertEqual(findings[1].path, "src/payments.ts")
        self.assertEqual(findings[1].snippet, "process.env.STRIPE_KEY")

    def test_empty_example_flags_every_reference(self):
        refs = [Reference(key="X", path="app.js", line=2, column=0, pattern="process.env.X")]
        findings = undocumented_findings(refs, parse_text(""))
        self.assertEqual(codes(findings), [(CODE_UNDOCUMENTED, "X", SEVERITY_WARNING)])


if __name__ == "__main__":
    unittest.main()
