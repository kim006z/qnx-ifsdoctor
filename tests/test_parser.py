import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import parser  # noqa: E402
from ifsdoctor.model import Command  # noqa: E402


class ParseAttributesTest(unittest.TestCase):
    def test_virtual_and_flags(self):
        attributes = parser.parse_attributes("[virtual=x86_64,raw]")
        self.assertEqual(attributes.virtual, "x86_64,raw")

    def test_script_flag(self):
        attributes = parser.parse_attributes("[+script]")
        self.assertTrue(attributes.script)

    def test_link_type(self):
        attributes = parser.parse_attributes("[type=link]")
        self.assertEqual(attributes.entry_type, "link")

    def test_perms_uid_gid(self):
        attributes = parser.parse_attributes("[perms=0644 uid=0 gid=1]")
        self.assertEqual(attributes.perms, "0644")
        self.assertEqual(attributes.uid, "0")
        self.assertEqual(attributes.gid, "1")

    def test_multiple_groups(self):
        attributes = parser.parse_attributes("[+script] [perms=0755]")
        self.assertTrue(attributes.script)
        self.assertEqual(attributes.perms, "0755")

    def test_renders_back(self):
        attributes = parser.parse_attributes("[type=link]")
        self.assertEqual(attributes.to_buildfile(), "[type=link]")


class ParseBuildfileTest(unittest.TestCase):
    SOURCE = """\
# top comment
[virtual=x86_64,raw] .bootstrap = {
    startup-x86_64 -m 1G
    PATH=/proc/boot procnto-smp-instr
}

[+script] .script = {
    devc-ser8250 -u1 0x3f8,4
    reopen /dev/ser1
}

[type=link] /dev/console = /dev/ser1
[perms=0644] /etc/app.conf = config/app.conf
libc.so
"""

    def setUp(self):
        self.build = parser.parse(self.SOURCE, path="<test>")

    def test_no_parse_errors(self):
        self.assertEqual(self.build.errors, [])

    def test_section_kinds(self):
        kinds = [(s.name, s.kind) for s in self.build.sections]
        self.assertEqual(kinds, [(".bootstrap", "bootstrap"), (".script", "script"), (".list", "list")])

    def test_bootstrap_is_commands(self):
        bootstrap = self.build.bootstrap
        self.assertEqual(len(bootstrap.entries), 0)
        self.assertEqual(len(bootstrap.commands), 2)

    def test_env_prefix_is_skipped_for_program(self):
        bootstrap = self.build.bootstrap
        self.assertEqual(bootstrap.commands[0].program, "startup-x86_64")
        self.assertEqual(bootstrap.commands[1].program, "procnto-smp-instr")

    def test_bare_name_lands_in_proc_boot(self):
        entries = {e.dest: e for e in self.build.entries}
        self.assertIn("/proc/boot/libc.so", entries)

    def test_dest_src_pair(self):
        entries = {e.dest: e for e in self.build.entries}
        self.assertEqual(entries["/etc/app.conf"].src, "config/app.conf")
        self.assertEqual(entries["/etc/app.conf"].attributes.perms, "0644")

    def test_link_entry(self):
        entries = {e.dest: e for e in self.build.entries}
        link = entries["/dev/console"]
        self.assertTrue(link.is_link)
        self.assertEqual(link.src, "/dev/ser1")

    def test_line_numbers_are_real(self):
        entries = {e.dest: e for e in self.build.entries}
        self.assertEqual(entries["/proc/boot/libc.so"].line, 14)

    def test_unterminated_section_is_reported(self):
        build = parser.parse("[+script] .script = {\n    reopen\n")
        self.assertTrue(build.errors)
        self.assertIn("never closed", build.errors[0].message)

    def test_comments_and_blank_lines_are_ignored(self):
        build = parser.parse("# only a comment\n\n")
        self.assertEqual(build.sections, [])
        self.assertEqual(build.errors, [])

    def test_command_program_none_for_assignments(self):
        self.assertIsNone(Command(text="SOCK=/dev/socket", line=1, section=".script").program)
        self.assertIsNone(Command(text="# comment", line=1, section=".script").program)
        self.assertEqual(Command(text="display_msg Ready", line=1, section=".script").program, "display_msg")


class ExampleFilesTest(unittest.TestCase):
    def test_examples_parse_without_errors(self):
        for path in sorted((ROOT / "examples").glob("*.build")):
            with self.subTest(path=path.name):
                build = parser.parse_file(str(path))
                self.assertEqual(build.errors, [], f"{path.name} should parse cleanly")

    def test_clean_example_shape(self):
        build = parser.parse_file(str(ROOT / "examples" / "qemu-x86_64.build"))
        self.assertIsNotNone(build.bootstrap)
        self.assertEqual(len(build.scripts), 1)
        self.assertEqual(len(build.entries), 9)


if __name__ == "__main__":
    unittest.main()
