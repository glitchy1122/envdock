import unittest

from envdock.parser import parse_text


class ParserBasicsTests(unittest.TestCase):
    def test_empty_text(self):
        parsed = parse_text("")
        self.assertEqual(parsed.entries, [])
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.duplicates, [])
        self.assertEqual(parsed.hints, {})
        self.assertEqual(parsed.to_map(), {})

    def test_simple_assignments(self):
        parsed = parse_text("PORT=3000\nDEBUG=true\n")
        self.assertEqual(
            [(e.key, e.value, e.line, e.exported) for e in parsed.entries],
            [("PORT", "3000", 1, False), ("DEBUG", "true", 2, False)],
        )
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.duplicates, [])

    def test_value_may_contain_equals(self):
        parsed = parse_text("TOKEN=abc=def==\n")
        self.assertEqual(parsed.to_map()["TOKEN"].value, "abc=def==")

    def test_comments_and_blank_lines_are_ignored(self):
        parsed = parse_text("# leading comment\n\n   # indented comment\nA=1\n\n# trailing\n")
        self.assertEqual([e.key for e in parsed.entries], ["A"])
        self.assertEqual(parsed.to_map()["A"].line, 4)
        self.assertEqual(parsed.errors, [])

    def test_export_prefix(self):
        parsed = parse_text("export API_KEY=secret\n  export  SPACED=1\n")
        first, second = parsed.entries
        self.assertEqual((first.key, first.value, first.exported), ("API_KEY", "secret", True))
        self.assertEqual((second.key, second.value, second.exported), ("SPACED", "1", True))

    def test_export_without_space_is_an_ordinary_key(self):
        parsed = parse_text("export=1\n")
        self.assertEqual(parsed.to_map()["export"].value, "1")
        self.assertFalse(parsed.entries[0].exported)

    def test_whitespace_around_key_and_equals(self):
        parsed = parse_text("  KEY  =  value  \n")
        self.assertEqual(parsed.to_map()["KEY"].value, "value")

    def test_bom_is_stripped(self):
        parsed = parse_text("\ufeffA=1\n")
        self.assertEqual(parsed.to_map()["A"].value, "1")
        self.assertEqual(parsed.errors, [])

    def test_crlf_line_endings(self):
        parsed = parse_text("A=1\r\nB=2\r\n")
        self.assertEqual([e.key for e in parsed.entries], ["A", "B"])
        self.assertEqual(parsed.to_map()["B"].line, 2)


class ParserValueTests(unittest.TestCase):
    def test_empty_values(self):
        parsed = parse_text('A=\nB=   \nC=""\nD=\'\'\n')
        self.assertEqual(
            {key: entry.value for key, entry in parsed.to_map().items()},
            {"A": "", "B": "", "C": "", "D": ""},
        )
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.duplicates, [])

    def test_double_quoted_value(self):
        parsed = parse_text('GREETING="hello world"\n')
        self.assertEqual(parsed.to_map()["GREETING"].value, "hello world")

    def test_single_quoted_value(self):
        parsed = parse_text("GREETING='hello world'\n")
        self.assertEqual(parsed.to_map()["GREETING"].value, "hello world")

    def test_space_between_equals_and_quote(self):
        parsed = parse_text('A= "quoted value"\n')
        self.assertEqual(parsed.to_map()["A"].value, "quoted value")

    def test_double_quote_escapes(self):
        parsed = parse_text(r'K="line1\nline2\tindented\r\\ \"q\" \'s\'"')
        self.assertEqual(parsed.to_map()["K"].value, 'line1\nline2\tindented\r\\ "q" \'s\'')

    def test_unknown_escape_is_kept_verbatim(self):
        parsed = parse_text(r'K="\q\z"')
        self.assertEqual(parsed.to_map()["K"].value, r"\q\z")

    def test_single_quoted_values_do_not_process_escapes(self):
        parsed = parse_text("K='a\\nb\\\\c'")
        self.assertEqual(parsed.to_map()["K"].value, "a\\nb\\\\c")

    def test_inline_comment_requires_leading_whitespace(self):
        parsed = parse_text("URL=https://example.com/#fragment\nPASS=abc#123\nA=1 # comment\n")
        values = {k: v.value for k, v in parsed.to_map().items()}
        self.assertEqual(values["URL"], "https://example.com/#fragment")
        self.assertEqual(values["PASS"], "abc#123")
        self.assertEqual(values["A"], "1")

    def test_hash_at_start_of_unquoted_value_is_a_comment(self):
        parsed = parse_text("A=# just a comment\nB= # another\n")
        self.assertEqual(parsed.to_map()["A"].value, "")
        self.assertEqual(parsed.to_map()["B"].value, "")

    def test_quoted_hash_is_literal_and_trailing_comment_is_ignored(self):
        parsed = parse_text('A="a # b" # trailing\nB=\'c # d\' # trailing\n')
        self.assertEqual(parsed.to_map()["A"].value, "a # b")
        self.assertEqual(parsed.to_map()["B"].value, "c # d")

    def test_comment_directly_after_closing_quote_is_allowed(self):
        parsed = parse_text('A="value"#comment\n')
        self.assertEqual(parsed.to_map()["A"].value, "value")
        self.assertEqual(parsed.errors, [])

    def test_quotes_only_special_at_start_of_value(self):
        parsed = parse_text('A=ab"cd\nB=it\'s fine\n')
        self.assertEqual(parsed.to_map()["A"].value, 'ab"cd')
        self.assertEqual(parsed.to_map()["B"].value, "it's fine")
        self.assertEqual(parsed.errors, [])

    def test_unclosed_double_quote_is_a_parse_error(self):
        parsed = parse_text('A=1\nB="oops\nC=2\n')
        self.assertEqual(len(parsed.errors), 1)
        error = parsed.errors[0]
        self.assertEqual(error.line, 2)
        self.assertIn("Unclosed quote", error.message)
        self.assertIn("multiline", error.message)
        self.assertIsNotNone(error.hint)
        # Parsing continues after the bad line.
        self.assertEqual([e.key for e in parsed.entries], ["A", "C"])

    def test_unclosed_single_quote_is_a_parse_error(self):
        parsed = parse_text("B='oops\n")
        self.assertEqual(len(parsed.errors), 1)
        self.assertIn("Unclosed quote", parsed.errors[0].message)

    def test_multiline_value_reports_error_on_opening_line(self):
        parsed = parse_text('A=1\nB="line1\nline2"\n')
        # The opening line is an unclosed quote and the continuation line is invalid.
        self.assertEqual(parsed.errors[0].line, 2)
        self.assertIn("Unclosed quote", parsed.errors[0].message)
        self.assertTrue(any(e.line == 3 for e in parsed.errors))

    def test_escaped_quote_does_not_close_the_value(self):
        parsed = parse_text('K="say \\"hi\\""\n')
        self.assertEqual(parsed.to_map()["K"].value, 'say "hi"')
        self.assertEqual(parsed.errors, [])

    def test_escaped_trailing_backslash_before_closing_quote(self):
        parsed = parse_text('K="C:\\\\"\n')
        self.assertEqual(parsed.to_map()["K"].value, "C:\\")
        self.assertEqual(parsed.errors, [])

    def test_characters_after_closing_quote_are_an_error(self):
        parsed = parse_text('A="value" junk\n')
        self.assertEqual(len(parsed.errors), 1)
        self.assertIn("Unexpected characters after the closing quote", parsed.errors[0].message)
        self.assertEqual(parsed.entries, [])


class ParserErrorTests(unittest.TestCase):
    def test_invalid_lines_are_reported_with_line_numbers(self):
        parsed = parse_text("A=1\nJUST_A_KEY\n1BAD=2\nBAD-KEY=3\nFOO BAR=4\n")
        self.assertEqual([e.line for e in parsed.errors], [2, 3, 4, 5])
        for error in parsed.errors:
            self.assertIn("Invalid line", error.message)
            self.assertIsNotNone(error.hint)
        self.assertEqual([e.key for e in parsed.entries], ["A"])

    def test_bad_line_breaks_the_comment_block(self):
        parsed = parse_text("# @type:int\nJUNK\nX=1\n")
        self.assertEqual(parsed.hints.get("X"), ())


class ParserDuplicateTests(unittest.TestCase):
    def test_duplicate_keys_are_recorded_and_last_wins(self):
        parsed = parse_text("A=1\nA=2\nA=3\nB=4\n")
        self.assertEqual(len(parsed.duplicates), 2)
        self.assertEqual(
            (
                parsed.duplicates[0].key,
                parsed.duplicates[0].first_line,
                parsed.duplicates[0].duplicate_line,
            ),
            ("A", 1, 2),
        )
        self.assertEqual(
            (parsed.duplicates[1].key, parsed.duplicates[1].first_line, parsed.duplicates[1].duplicate_line),
            ("A", 1, 3),
        )
        self.assertEqual(parsed.to_map()["A"].value, "3")
        self.assertEqual(parsed.to_map()["A"].line, 3)

    def test_export_does_not_hide_a_duplicate(self):
        parsed = parse_text("A=1\nexport A=2\n")
        self.assertEqual(len(parsed.duplicates), 1)
        self.assertEqual(parsed.duplicates[0].key, "A")


class ParserHintTests(unittest.TestCase):
    def test_hint_in_preceding_comment_block(self):
        parsed = parse_text("# @type:int\nPORT=3000\n")
        self.assertEqual(parsed.hints.get("PORT"), ("int",))

    def test_hint_with_other_comment_lines_in_contiguous_block(self):
        parsed = parse_text("# the port\n# @type:int\n# more docs\nPORT=3000\n")
        self.assertEqual(parsed.hints.get("PORT"), ("int",))

    def test_hint_without_space_after_hash(self):
        parsed = parse_text("#@type:bool\nDEBUG=false\n")
        self.assertEqual(parsed.hints.get("DEBUG"), ("bool",))

    def test_blank_line_breaks_hint_block(self):
        parsed = parse_text("# @type:int\n\nPORT=3000\n")
        self.assertEqual(parsed.hints.get("PORT"), ())

    def test_hint_after_key_is_not_applied_to_next_key(self):
        parsed = parse_text("A=1\n# @type:int\nB=2\n")
        self.assertEqual(parsed.hints.get("A"), ())
        self.assertEqual(parsed.hints.get("B"), ("int",))

    def test_same_line_hint_is_ignored(self):
        parsed = parse_text("PORT=3000 # @type:int\n")
        self.assertEqual(parsed.hints.get("PORT"), ())

    def test_multiple_hints_in_block_are_kept_in_order_without_duplicates(self):
        parsed = parse_text("# @type:int\n# @type:int\n# @type:url\nX=1\n")
        self.assertEqual(parsed.hints.get("X"), ("int", "url"))

    def test_hints_reset_between_keys(self):
        parsed = parse_text("# @type:int\nA=1\nB=2\n")
        self.assertEqual(parsed.hints.get("A"), ("int",))
        self.assertEqual(parsed.hints.get("B"), ())

    def test_last_duplicate_assignment_wins_for_hints_too(self):
        parsed = parse_text("# @type:int\nA=1\nA=2\n")
        self.assertEqual(parsed.hints.get("A"), ())

    def test_hint_token_allows_digits_underscores_and_dashes(self):
        parsed = parse_text("# @type:iso-date_v2\nX=1\n")
        self.assertEqual(parsed.hints.get("X"), ("iso-date_v2",))


if __name__ == "__main__":
    unittest.main()
