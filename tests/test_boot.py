"""Boot-order and service-dependency rules.

These tests are written as images: a small buildfile, the finding it should
produce, and nothing else.  When a test asserts that clean input is silent, the
same test is also the regression guard against a rule that fires on everything.
"""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ifsdoctor import boot, parser, rules  # noqa: E402

EXAMPLES = ROOT / "examples"
BROKEN = EXAMPLES / "broken-gateway.build"
ROOTFS = EXAMPLES / "root"


def script(lines, bootstrap=True, entries=("libc.so",)):
    parts = []
    if bootstrap:
        parts.append("[virtual=x86_64,raw] .bootstrap = {\n    startup-x86_64 -m 1G\n    PATH=/proc/boot procnto-smp-instr\n}")
    parts.append("[+script] .script = {\n" + "\n".join("    " + line for line in lines) + "\n}")
    for entry in entries:
        parts.append(entry)
    return parser.parse("\n\n".join(parts))


def codes(report):
    return {issue.code for issue in report.issues}


def boot_codes(source, root=None):
    """Boot-rule codes only: the image rules are covered in test_rules.py."""
    return codes(rules.check(source, root=root, script_check=False))


class ClassificationTest(unittest.TestCase):
    def test_bootstrap_steps_are_first(self):
        build = script(["devc-ser8250 -u1 0x3f8,4"])
        steps = boot.build_steps(build)
        self.assertEqual([step.role for step in steps[:2]], ["startup", "kernel"])
        self.assertEqual(steps[2].program, "devc-ser8250")

    def test_programs_are_classified_by_family(self):
        build = script([
            "devb-eide blk",
            "io-sock -d e1000",
            "dhcpcd",
            "mount -T io-blk /dev/hd0 /mnt",
            "waitfor /dev/hd0",
            "reopen /dev/ser1",
            "display_msg hello",
            "/proc/boot/app",
        ], entries=())
        roles = {step.program: step.role for step in boot.build_steps(build) if step.index >= 0}
        self.assertEqual(roles["devb-eide"], "storage-driver")
        self.assertEqual(roles["io-sock"], "network-stack")
        self.assertEqual(roles["dhcpcd"], "dhcp")
        self.assertEqual(roles["mount"], "mount")
        self.assertEqual(roles["waitfor"], "waitfor")
        self.assertEqual(roles["reopen"], "reopen")
        self.assertEqual(roles["display_msg"], "words")
        self.assertEqual(roles["app"], "service")

    def test_storage_driver_publishes_its_automount_device(self):
        build = script(["devb-eide blk automount=hd0t179:/:qnx6", "waitfor /dev/hd0t179"])
        steps = [step for step in boot.build_steps(build) if step.index >= 0]
        self.assertIn(boot.CAP_STORAGE, steps[0].provides)
        self.assertIn("/dev/hd0t179", steps[0].devices)

    def test_network_driver_option_becomes_an_interface(self):
        with_driver = script(["io-sock -d e1000"])
        self.assertIn(boot.CAP_NET_IF, [step for step in boot.build_steps(with_driver) if step.index >= 0][0].provides)
        with_module = script(["io-sock -m phy"])
        provides = [step for step in boot.build_steps(with_module) if step.index >= 0][0].provides
        self.assertIn(boot.CAP_NET, provides)
        self.assertNotIn(boot.CAP_NET_IF, provides)

    def test_variables_in_front_of_a_program_are_skipped(self):
        build = script(["PATH=/proc/boot:/bin LD_LIBRARY_PATH=/proc/boot io-sock -d e1000"])
        steps = [step for step in boot.build_steps(build) if step.index >= 0]
        self.assertEqual(steps[0].program, "io-sock")


class OrderTest(unittest.TestCase):
    def test_mount_before_a_storage_driver_is_an_error(self):
        build = script(["mount -T io-blk /dev/hd0t179 /data"])
        self.assertIn("E101", boot_codes(build))

    def test_mount_after_a_storage_driver_is_only_missing_a_wait(self):
        build = script(["devb-eide blk", "mount -T io-blk /dev/hd0t179 /data"])
        found = boot_codes(build)
        self.assertNotIn("E101", found)
        self.assertIn("W103", found)

    def test_waitfor_before_the_mount_clears_the_warning(self):
        build = script(["devb-eide blk", "waitfor /dev/hd0t179", "mount -T io-blk /dev/hd0t179 /data"])
        self.assertNotIn("W103", boot_codes(build))

    def test_network_application_before_the_stack_is_an_error(self):
        build = script(["dhcpcd", "io-sock -d e1000"])
        self.assertIn("E102", boot_codes(build))

    def test_network_application_after_the_stack_is_fine(self):
        build = script(["io-sock -d e1000", "dhcpcd", "ifconfig en0 10.0.2.15/24 up"])
        self.assertEqual(boot_codes(build), set())

    def test_dhcp_without_an_interface_is_a_warning(self):
        build = script(["io-sock -m phy", "dhcpcd"])
        self.assertIn("W106", boot_codes(build))

    def test_reopen_before_a_serial_driver_is_a_warning(self):
        build = script(["reopen /dev/ser1", "devc-ser8250 -u1 0x3f8,4"])
        self.assertIn("W105", boot_codes(build))

    def test_reopen_after_a_serial_driver_is_fine(self):
        build = script(["devc-ser8250 -u1 0x3f8,4", "reopen /dev/ser1"])
        self.assertEqual(boot_codes(build), set())

    def test_duplicate_waitfor_is_a_note(self):
        build = script(["devc-ser8250", "waitfor /dev/ser1", "waitfor /dev/ser1"])
        self.assertIn("W108", boot_codes(build))

    def test_starting_the_stack_twice_is_reported(self):
        build = script(["io-sock -d e1000", "io-sock -d e1000"])
        self.assertIn("W114", boot_codes(build))

    def test_stack_without_driver_or_module_is_a_warning(self):
        build = script(["io-sock"])
        self.assertIn("W104", boot_codes(build))

    def test_phy_module_without_a_devnp_driver_is_a_warning(self):
        build = script(["io-sock -m phy"], entries=("libc.so", "io-sock"))
        self.assertIn("W116", boot_codes(build))

    def test_waitfor_on_a_node_nothing_creates_is_a_warning(self):
        build = script(["devc-ser8250", "waitfor /dev/hd9t179"])
        self.assertIn("W107", boot_codes(build))

    def test_waitfor_on_an_image_file_is_fine(self):
        build = script(["waitfor /proc/boot/libc.so"], entries=("libc.so",))
        self.assertNotIn("W107", boot_codes(build))

    def test_mount_point_missing_from_the_image_is_a_warning(self):
        build = script(["devb-eide blk", "waitfor /dev/hd0", "mount -T io-blk /dev/hd0 /data"])
        self.assertIn("W112", boot_codes(build))

    def test_mount_point_present_in_the_image_is_fine(self):
        build = script(["devb-eide blk", "waitfor /dev/hd0", "mount -T io-blk /dev/hd0 /data"],
                       entries=("libc.so", "[perms=0644] /data/keep.txt = ../config/keep.txt"))
        self.assertNotIn("W112", boot_codes(build))

    def test_boot_checks_can_be_disabled(self):
        build = script(["dhcpcd", "io-sock -d e1000"])
        report = rules.check(build, boot_check=False)
        self.assertNotIn("E102", codes(report))
        self.assertIsNone(report.boot)


class DependencyGraphTest(unittest.TestCase):
    def test_a_consumer_records_its_provider(self):
        build = script(["devb-eide blk", "waitfor /dev/hd0", "mount -T io-blk /dev/hd0 /data"])
        analysis = boot.analyse(build, image_entries=build.entries)
        steps = [step for step in analysis.steps if step.index >= 0]
        mount = [step for step in steps if step.role == "mount"][0]
        driver = [step for step in steps if step.role == "storage-driver"][0]
        self.assertIn(driver.index, mount.depends_on)

    def test_network_app_depends_on_the_stack(self):
        build = script(["io-sock -d e1000", "dhcpcd"])
        analysis = boot.analyse(build, image_entries=build.entries)
        dhcp = [step for step in analysis.steps if step.role == "dhcp"][0]
        stack = [step for step in analysis.steps if step.role == "network-stack"][0]
        self.assertIn(stack.index, dhcp.depends_on)

    def test_timeline_is_cumulative_and_ordered(self):
        build = script(["devc-ser8250", "reopen /dev/ser1", "io-sock -d e1000", "ifconfig en0 up"])
        analysis = boot.analyse(build, image_entries=build.entries)
        steps = [step for step in analysis.steps if step.index >= 0]
        times = [step.at_ms for step in steps]
        self.assertEqual(times, sorted(times))
        self.assertEqual(analysis.total_ms, sum(step.estimate_ms for step in analysis.steps))

    def test_timeline_text_names_every_step(self):
        build = parser.parse_file(str(BROKEN))
        analysis = boot.analyse(build, image_entries=build.entries)
        text = boot.render_timeline(analysis)
        for program in ("devc-ser8250", "io-sock", "devb-eide", "mount"):
            self.assertIn(program, text)
        self.assertIn("estimated total", text)

    def test_no_script_means_no_steps(self):
        build = parser.parse("[virtual=x86_64,raw] .bootstrap = {\n startup-x86_64\n PATH=/proc/boot procnto-smp-instr\n}\nlibc.so\n")
        analysis = boot.analyse(build, image_entries=build.entries)
        self.assertEqual([step for step in analysis.steps if step.index >= 0], [])
        self.assertEqual(analysis.issues, [])

    def test_the_broken_fixture_tells_a_coherent_story(self):
        build = parser.parse_file(str(BROKEN))
        analysis = boot.analyse(build, image_entries=build.entries)
        found = {issue.code for issue in analysis.issues}
        self.assertIn("E102", found)   # dhcpcd before io-sock
        self.assertIn("W103", found)   # mount without waitfor
        self.assertIn("W116", found)   # phy module, no devnp driver

    def test_fixes_are_attached_to_boot_issues(self):
        build = parser.parse_file(str(BROKEN))
        analysis = boot.analyse(build, image_entries=build.entries)
        w103 = [issue for issue in analysis.issues if issue.code == "W103"][0]
        self.assertIsNotNone(w103.fix)
        self.assertTrue(w103.fix.safe)
        edits = w103.fix.edits
        self.assertEqual(edits[0].action, "insert_before")
        self.assertIn("waitfor /dev/hd0t179", edits[0].text)


if __name__ == "__main__":
    unittest.main()
