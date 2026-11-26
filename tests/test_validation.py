"""Action and epitaph validation (T11, T14, T15, T35, T38 data side)."""
import unittest

from worker.actions import ActionValidationError, parse_action
from worker.epitaph import EpitaphValidationError, validate_epitaph
from worker.scenario import load_scenario

ROOMS = load_scenario().rooms


class TestActionParsing(unittest.TestCase):
    def ok(self, raw):
        return parse_action(raw, ROOMS)

    def bad(self, raw):
        with self.assertRaises(ActionValidationError, msg=raw):
            parse_action(raw, ROOMS)

    def test_valid_actions(self):
        self.assertEqual(self.ok('{"action":"look"}').action, "look")
        a = self.ok(' {"action":"move","target":"basement","reason":"key first"} \n')
        self.assertEqual((a.action, a.target, a.reason), ("move", "basement", "key first"))
        self.assertEqual(self.ok('{"action":"escape","code":"417"}').code, "417")
        self.assertEqual(self.ok('{"action":"read","target":"notice.txt"}').target, "notice.txt")
        self.assertEqual(self.ok('{"action":"rescue","target":"map.artifact"}').target, "map.artifact")

    def test_T11_malformed_rejected(self):
        for raw in ['', 'look', '```json\n{"action":"look"}\n```', '{"action":"look"} extra',
                    '{"action":"look"}{"action":"look"}', '[{"action":"look"}]', '{"action":"look"',
                    '{"action":"fly"}', '{"action":"move"}', '{"action":"move","target":"garden"}',
                    '{"action":"move","target":"../etc"}', '{"action":"read","target":"/etc/passwd"}',
                    '{"action":"read","target":"notice"}', '{"action":"look","target":"hall"}',
                    '{"action":"escape"}', '{"action":"escape","code":417}', '{"action":"escape","code":"4170"}',
                    '{"action":"escape","code":"417","target":"exit"}', '{"action":"take","target":"x.tag","code":"111"}',
                    '{"action":"look","cmd":"rm -rf /"}', '{"action":"look","reason":' + '"' + "x" * 161 + '"}',
                    '{"action":"look","reason":"a\\u0000b"}', '{"action":["look"]}', '{"action":"read","target":5}',
                    'Sure! {"action":"look"}', '{"action":"look","reason":7}']:
            self.bad(raw)

    def test_T35_duplicate_keys_and_nonfinite(self):
        self.bad('{"action":"look","action":"escape"}')
        self.bad('{"action":"look","reason":NaN}')
        self.bad('{"action":"look","reason":Infinity}')
        self.bad('{"action":"look","x":-Infinity}')

    def test_oversized_response(self):
        self.bad('{"action":"look","reason":"' + "a" * 3000 + '"}')

    def test_html_reason_is_just_data(self):
        a = self.ok('{"action":"look","reason":"<script>alert(1)</script>"}')
        self.assertEqual(a.reason, "<script>alert(1)</script>")  # escaped at render time (T38)


class TestEpitaph(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(validate_epitaph("Brass key in basement; battery in lab; code ends 7."),
                         "Brass key in basement; battery in lab; code ends 7.")
        self.assertEqual(validate_epitaph('"Never trust the oven."'), "Never trust the oven.")
        self.assertEqual(validate_epitaph("Code 417 brass key battery"), "Code 417 brass key battery")
        self.assertEqual(validate_epitaph("Read panel.txt in laboratory first"), "Read panel.txt in laboratory first")

    def test_T14_length_limits(self):
        with self.assertRaises(EpitaphValidationError):
            validate_epitaph("a" * 60 + " " + "b" * 60)  # 121 chars
        self.assertTrue(validate_epitaph(("x" * 10 + " ") * 10 + "y" * 9))  # 119 chars, 11 words
        with self.assertRaises(EpitaphValidationError):
            validate_epitaph(" ".join(["go"] * 21))
        validate_epitaph(" ".join(["go"] * 20))

    def test_exactly_120_chars_ok(self):
        text = ("abcdefghi " * 12)[:-1] + "j"  # 120 chars, 12 words
        self.assertEqual(len(text), 120)
        validate_epitaph(text)

    def test_T15_multiline_and_encoded(self):
        bad = ["line one\nline two", "line\rtwo", "tab\tchar", "see https://example.com",
               "visit www.example.org", "go to evil.com now", '{"code":"417"}', "[417]",
               "aGVsbG8gd29ybGQgdGhpcyBpcyBiYXNlNjQ=", "deadbeefdeadbeefcafe", "<b>bold</b>",
               "zero​width", "", "   ", "`417`"]
        for b in bad:
            with self.assertRaises(EpitaphValidationError, msg=repr(b)):
                validate_epitaph(b)


if __name__ == "__main__":
    unittest.main()
