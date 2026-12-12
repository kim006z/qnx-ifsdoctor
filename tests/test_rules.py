import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import cli, parser, rules  # noqa: E402

EXAMPLES = ROOT / "examples"
CLEAN = EXAMPLES / "qemu-x86_64.build"
BROKEN = EXAMPLES / "broken-gateway.build"
ROOTFS = EXAMPLES / "root"


def check(path, **kwargs):
    return rules.check(parser.parse_file(str(path)), **kwargs)


def codes(report):
    return {issue.code for issue in report.issues}


class CleanImageTest(unittest.TestCase):
    def test_clean_example_has_no_findings(self):
        report = check(CLEAN, root=str(ROOTFS))
        self.assertEqual([(i.code, i.message) for i in report.issues], [])

    def test_clean_example_exit_code_is_zero(self):
        self.assertEqual(check(CLEAN, root=str(ROOTFS)).exit_code(), 0)

    def test_image_tree_has_files_links_and_sizes(self):
        report = check(CLEAN, root=str(ROOTFS))
        kinds = {node.path: node.kind for node in report.nodes}
        self.assertEqual(kinds["/dev/console"], "link")
        self.assertEqual(kinds["/proc/boot/sensord"], "file")
        sensord = next(n for n in report.nodes if n.path == "/proc/boot/sensord")
        self.assertGreater(sensord.size, 0)
        self.assertGreater(report.total_bytes, 0)


class BrokenImageTest(unittest.TestCase):
    def setUp(self):
        self.report = check(BROKEN, root=str(ROOTFS))

    def test_reports_expected_codes(self):
        found = codes(self.report)
        for expected in ("E012", "E020", "E024", "W022", "W023", "W030", "W031"):
            self.assertIn(expected, found)

    def test_exit_code_is_two(self):
        self.assertEqual(self.report.exit_code(), 2)

    def test_errors_are_listed_before_warnings(self):
        severities = [issue.severity for issue in self.report.sorted_issues()]
        self.assertEqual(severities[0], "error")
        self.assertEqual(severities[-1], "warning")


class RuleUnitTest(unittest.TestCase):
    def test_missing_bootstrap(self):
        build = parser.parse("libc.so\n")
        report = rules.check(build)
        self.assertIn("E010", codes(report))

    def test_second_bootstrap(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"
            "[virtual=aarch64,raw] .bootstrap = {\n startup-aarch64\n}\n"
        )
        report = rules.check(parser.parse(source))
        self.assertIn("E011", codes(report))

    def test_script_builtins_are_not_reported(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"
            "[+script] .script = {\n reopen /dev/ser1\n display_msg hello\n export TERM=qansi\n}\n"
            "libc.so\n"
        )
        report = rules.check(parser.parse(source))
        self.assertNotIn("W031", codes(report))

    def test_missing_program_in_script(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"
            "[+script] .script = {\n io-pkt-v6-hc -d e1000\n}\n"
            "libc.so\n"
        )
        report = rules.check(parser.parse(source))
        self.assertIn("W031", codes(report))

    def test_script_check_can_be_disabled(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"
            "[+script] .script = {\n io-pkt-v6-hc -d e1000\n}\nlibc.so\n"
        )
        report = rules.check(parser.parse(source), script_check=False)
        self.assertNotIn("W031", codes(report))

    def test_invalid_perms(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"
            "libc.so\n"
            "[perms=9999] /proc/boot/app\n"
        )
        report = rules.check(parser.parse(source))
        self.assertIn("W021", codes(report))

    def test_size_limit(self):
        report = rules.check(parser.parse_file(str(CLEAN)), root=str(ROOTFS), size_limit=1)
        self.assertIn("W040", codes(report))

    def test_missing_source_without_root_is_not_guessed(self):
        report = rules.check(parser.parse_file(str(BROKEN)))
        self.assertNotIn("E024", codes(report))

    def test_no_entries(self):
        report = rules.check(parser.parse("[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\n"))
        self.assertIn("W041", codes(report))


class CliTest(unittest.TestCase):
    def run_cli(self, argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def test_json_report_shape(self):
        code, output = self.run_cli([str(BROKEN), "--json", "--root", str(ROOTFS)])
        payload = json.loads(output)
        self.assertEqual(code, 2)
        self.assertIn("summary", str(payload.keys()))
        self.assertEqual(payload["buildfile"], str(BROKEN))
        self.assertGreater(payload["summary"]["errors"], 0)
        self.assertTrue(payload["issues"])
        first = payload["issues"][0]
        for key in ("code", "severity", "message", "line", "hint"):
            self.assertIn(key, first)
        self.assertTrue(any(node["path"] == "/proc/boot/gatewayd" for node in payload["image"]))

    def test_tree_output(self):
        code, output = self.run_cli([str(CLEAN), "--tree", "--no-color", "--root", str(ROOTFS)])
        self.assertEqual(code, 0)
        self.assertIn("simulated image", output)
        self.assertIn("/dev/console", output)
        self.assertIn("total", output)

    def test_quiet_prints_nothing(self):
        code, output = self.run_cli([str(CLEAN), "--quiet", "--root", str(ROOTFS)])
        self.assertEqual(code, 0)
        self.assertEqual(output, "")

    def test_missing_file_fails_loudly(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = pathlib.Path(folder) / "nope.build"
            with self.assertRaises(FileNotFoundError):
                cli.main([str(missing)])


if __name__ == "__main__":
    unittest.main()
