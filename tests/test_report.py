"""The HTML report: complete, self-contained, and safe with hostile input."""

import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import parser, report as report_module, rules  # noqa: E402

EXAMPLES = ROOT / "examples"
BROKEN = EXAMPLES / "broken-gateway.build"
CLEAN = EXAMPLES / "qemu-x86_64.build"
ROOTFS = EXAMPLES / "root"


def render(path, **kwargs):
    build = parser.parse_file(str(path))
    return report_module.render(rules.check(build, **kwargs))


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.html = render(BROKEN, root=str(ROOTFS))

    def test_it_is_one_html_document(self):
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))
        self.assertIn("</html>", self.html)
        self.assertEqual(self.html.count("<html"), 1)

    def test_it_names_the_buildfile_and_the_findings(self):
        self.assertIn("broken-gateway.build", self.html)
        self.assertIn("W103", self.html)
        self.assertIn("E102", self.html)
        self.assertIn("4 error", self.html)

    def test_all_four_sections_are_present(self):
        for heading in ("Boot order", "Service dependencies", "What is in the image", "Findings"):
            self.assertIn(heading, self.html)

    def test_the_timeline_lists_the_script_steps(self):
        timeline = self.html.split("Boot order", 1)[1].split("Service dependencies", 1)[0]
        for program in ("devc-ser8250", "io-sock", "devb-eide", "mount"):
            self.assertIn(program, timeline)
        self.assertIn("ms", timeline)

    def test_the_dependency_graph_is_an_svg_with_arrows(self):
        graph = self.html.split("Service dependencies", 1)[1].split("What is in the image", 1)[0]
        self.assertIn("<svg", graph)
        self.assertIn("marker-end", graph)
        for lane in ("drivers", "network", "system"):
            self.assertIn(lane, graph)
        self.assertIn("devb-eide", graph)

    def test_sizes_come_from_the_root_directory(self):
        self.assertIn("largest entries", self.html)
        self.assertIn(" measured", self.html)
        self.assertIn("config &amp; data", self.html)
        self.assertIn("/proc/boot/gatewayd", self.html)

    def test_fix_edits_are_shown(self):
        self.assertIn("waitfor /dev/hd0t179", self.html)
        self.assertIn("safe", self.html)
        self.assertIn("needs review", self.html)

    def test_no_external_resources_are_referenced(self):
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        self.assertNotIn("<script", self.html)
        self.assertNotIn("<link", self.html)


class SafetyTest(unittest.TestCase):
    def test_hostile_paths_are_escaped(self):
        source = (
            "[virtual=x86_64,raw] .bootstrap = {\n"
            "    startup-x86_64\n"
            "    PATH=/proc/boot procnto-smp-instr\n"
            "}\n"
            "[+script] .script = {\n"
            "    display_msg <script>alert(1)</script>\n"
            "}\n"
            "<img src=x onerror=alert(2)>\n"
        )
        build = parser.parse(source, path="/tmp/evil<b>x.build")
        html = report_module.render(rules.check(build))
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("evil&lt;b&gt;x.build", html)

    def test_quotes_in_attributes_are_escaped(self):
        build = parser.parse('[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n procnto-smp-instr\n}\n"/a&b" = "c\\"d"\n')
        html = report_module.render(rules.check(build))
        self.assertNotIn('"/a&b"', html)


class CleanReportTest(unittest.TestCase):
    def test_a_clean_image_says_so(self):
        html = render(CLEAN, root=str(ROOTFS))
        self.assertIn("No findings", html)
        self.assertIn("0 error", html)

    def test_boot_checks_disabled_still_renders(self):
        html = render(CLEAN, root=str(ROOTFS), boot_check=False)
        self.assertIn("No script section to time", html)
        self.assertIn("No boot script to draw", html)

    def test_empty_image_renders_without_crashing(self):
        build = parser.parse("")
        html = report_module.render(rules.check(build))
        self.assertIn("Findings", html)
        self.assertIn("No file sizes measured", html)

    def test_the_title_is_the_file_name(self):
        html = render(CLEAN, root=str(ROOTFS))
        self.assertIn("<title>ifsdoctor · qemu-x86_64.build</title>", html)


if __name__ == "__main__":
    unittest.main()
