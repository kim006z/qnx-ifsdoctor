"""Fixes: what is applied, what is only offered, and what the patch looks like."""

import io
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import cli, fixes, parser, rules  # noqa: E402

EXAMPLES = ROOT / "examples"
BROKEN = EXAMPLES / "broken-gateway.build"
ROOTFS = EXAMPLES / "root"


def run(source, include_unsafe=False):
    build = parser.parse(source)
    report = rules.check(build, root=None)
    return fixes.apply(source, report.issues, include_unsafe=include_unsafe), report


MINIMAL = """[virtual=x86_64,raw] .bootstrap = {
    startup-x86_64 -m 1G
    PATH=/proc/boot procnto-smp-instr
}

[+script] .script = {
    devb-eide blk
    mount -T io-blk /dev/hd0t179 /data
}

[type=link] /usr/lib/ldqnx.so.2 = ../../proc/boot/libc.so.4
[perms=644] /etc/app.conf = config/app.conf

devb-eide
mount
[perms=0755] /proc/boot/app = build/app
"""


class ApplyTest(unittest.TestCase):
    def test_link_target_becomes_absolute(self):
        (repaired, applied), _ = run(MINIMAL)
        self.assertIn("[type=link] /usr/lib/ldqnx.so.2 = /proc/boot/libc.so.4", repaired)
        self.assertTrue(any(issue.code == "W022" for issue in applied))

    def test_perms_gain_their_leading_zero(self):
        (repaired, _), _ = run(MINIMAL)
        self.assertIn("[perms=0644] /etc/app.conf = config/app.conf", repaired)

    def test_a_missing_waitfor_is_inserted_before_the_mount(self):
        (repaired, _), _ = run(MINIMAL)
        lines = repaired.splitlines()
        mount_at = next(i for i, line in enumerate(lines) if "mount -T io-blk" in line)
        self.assertIn("waitfor /dev/hd0t179", lines[mount_at - 1])

    def test_duplicate_entries_lose_the_earlier_line(self):
        source = MINIMAL.replace(
            "[perms=0755] /proc/boot/app = build/app\n",
            "[perms=0755] /proc/boot/app = build/app\n[perms=0755] /proc/boot/app = build/app.old\n")
        (repaired, applied), _ = run(source)
        self.assertNotIn("/proc/boot/app = build/app.bak", repaired)
        self.assertEqual(repaired.count("/proc/boot/app = build/app"), 1)
        self.assertIn("/proc/boot/app = build/app.old", repaired)
        self.assertTrue(any(issue.code == "E020" for issue in applied))

    def test_unsafe_fixes_are_offered_but_not_applied(self):
        build = parser.parse(MINIMAL)
        report = rules.check(build)
        offered = fixes.collect(report.issues, include_unsafe=True)
        safe = fixes.collect(report.issues)
        self.assertTrue(any(issue.code == "W030" for issue in offered))
        self.assertFalse(any(issue.code == "W030" for issue in safe))

        (default_repaired, _), _ = run(MINIMAL)
        self.assertNotIn("\nlibc.so\n", default_repaired)
        (all_repaired, _), _ = run(MINIMAL, include_unsafe=True)
        self.assertIn("\nlibc.so\n", all_repaired)

    def test_clean_text_is_returned_unchanged(self):
        source = pathlib.Path(EXAMPLES / "qemu-x86_64.build").read_text()
        (repaired, applied), report = run(source)
        self.assertEqual(repaired, source)
        self.assertEqual(applied, [])
        self.assertEqual(report.issues, [])

    def test_applying_twice_changes_nothing_more(self):
        (once, _), _ = run(MINIMAL)
        (twice, applied_again), _ = run(once)
        self.assertEqual(once, twice)
        self.assertEqual(applied_again, [])

    def test_the_source_keeps_its_trailing_newline_state(self):
        without = MINIMAL.rstrip("\n")
        repaired, _ = fixes.apply(without, rules.check(parser.parse(without)).issues)
        self.assertFalse(repaired.endswith("\n"))


class DiffTest(unittest.TestCase):
    def test_diff_has_headers_and_a_hunk(self):
        source = MINIMAL
        (repaired, _), _ = run(source)
        diff = fixes.unified_diff(source, repaired, "image.build")
        self.assertIn("--- image.build", diff)
        self.assertIn("+++ image.build (fixed)", diff)
        self.assertIn("@@", diff)
        self.assertIn("+    waitfor /dev/hd0t179", diff)

    def test_no_change_means_no_diff(self):
        self.assertEqual(fixes.unified_diff("a\n", "a\n", "x"), "")

    def test_summary_names_the_codes(self):
        _, report = run(MINIMAL)
        applied = fixes.collect(report.issues)
        text = fixes.summarise(applied)
        self.assertIn("W022", text)
        self.assertIn("W103", text)

    def test_summary_of_nothing(self):
        self.assertEqual(fixes.summarise([]), "no automatic fixes available")


class CliFixTest(unittest.TestCase):
    def invoke(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_diff_prints_a_patch_and_keeps_the_exit_code(self):
        code, out, _ = self.invoke([str(BROKEN), "--root", str(ROOTFS), "--diff", "--no-color"])
        self.assertEqual(code, 2)
        self.assertIn("waitfor /dev/hd0t179", out)
        self.assertIn("(fixed)", out)

    def test_fix_writes_a_fixed_copy_and_leaves_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            source = pathlib.Path(folder) / "image.build"
            original = pathlib.Path(BROKEN).read_text()
            source.write_text(original)
            code, out, _ = self.invoke([str(source), "--root", str(ROOTFS), "--fix", "--no-color"])
            fixed = pathlib.Path(str(source) + ".fixed")
            self.assertTrue(fixed.exists())
            self.assertEqual(source.read_text(), original)
            self.assertNotEqual(fixed.read_text(), original)
            self.assertIn("wrote", out)

    def test_in_place_keeps_a_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            source = pathlib.Path(folder) / "image.build"
            original = pathlib.Path(BROKEN).read_text()
            source.write_text(original)
            self.invoke([str(source), "--root", str(ROOTFS), "--fix", "--in-place", "--no-color"])
            backup = pathlib.Path(str(source) + ".bak")
            self.assertTrue(backup.exists())
            self.assertEqual(backup.read_text(), original)
            self.assertIn("waitfor /dev/hd0t179", source.read_text())

    def test_html_report_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            target = pathlib.Path(folder) / "report.html"
            code, out, _ = self.invoke([str(BROKEN), "--root", str(ROOTFS), "--html", str(target), "--no-color"])
            self.assertEqual(code, 2)
            self.assertTrue(target.exists())
            body = target.read_text()
            self.assertIn("Boot order", body)
            self.assertIn("Service dependencies", body)
            self.assertIn("W103", body)

    def test_json_includes_boot_and_fix_counts(self):
        code, out, _ = self.invoke([str(BROKEN), "--root", str(ROOTFS), "--json"])
        payload = __import__("json").loads(out)
        self.assertEqual(code, 2)
        self.assertIn("boot", payload)
        self.assertIn("steps", payload["boot"])
        self.assertGreater(payload["fixes"]["safe"], 0)
        self.assertGreaterEqual(payload["fixes"]["all"], payload["fixes"]["safe"])
        self.assertTrue(any("fix" in issue for issue in payload["issues"]))

    def test_boot_timeline_option(self):
        code, out, _ = self.invoke([str(BROKEN), "--root", str(ROOTFS), "--boot", "--no-color"])
        self.assertIn("boot order", out)
        self.assertIn("estimated total", out)

    def test_boot_checks_can_be_switched_off_from_the_cli(self):
        code, out, _ = self.invoke([str(BROKEN), "--root", str(ROOTFS), "--no-boot-check", "--no-color"])
        self.assertNotIn("E102", out)

    def test_version(self):
        with self.assertRaises(SystemExit) as caught:
            self.invoke(["--version"])
        self.assertEqual(caught.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
