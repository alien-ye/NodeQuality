import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lite_runtime", ROOT / "part/lite_runtime.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class ResourceTests(unittest.TestCase):
    def test_exact_reserve_boundary_allowed(self):
        runtime.check_resources(448 * 1024 ** 2, 288 * 1024)

    def test_low_disk_rejected(self):
        with self.assertRaisesRegex(ValueError, "system reserve"):
            runtime.check_resources(448 * 1024 ** 2 - 1, 400 * 1024)

    def test_low_ram_rejected(self):
        with self.assertRaisesRegex(ValueError, "available RAM"):
            runtime.check_resources(900 * 1024 ** 2, 288 * 1024 - 1)


class PatchTests(unittest.TestCase):
    @staticmethod
    def net_fixture():
        return ("local max_threads=93\nlocal max_threads=18\n"
                "local max_threads=18\nlocal max_threads=10\n"
                "declare ping_test_count=10\ndeclare pingww_test_count=12\n"
                "nexttrace -q 8 destination\nnexttrace -q 8 destination\n"
                '[[ $response == *"traceroute to"* ]]&&break\n'
                '[[ $output == *"traceroute to"* ]]&&break\n'
                'local max_retries=10\nlocal max_retries=10\nlocal max_retries=10\n'
                'local retry_delay=5\nlocal retry_delay=5\nlocal retry_delay=5\n'
                '[[ $IPV6work -ne 0 && $IPV6check -ne 0 ]]&&check_Net "$IPV6" 6\n')

    def test_ip_preserves_tests_but_limits_dns_parallelism(self):
        source = ('check_dnsbl "$IP" 50\n'
                  '[[ $IPV6work -ne 0 && $IPV6check -ne 0 ]]&&check_IP "$IPV6" 6\n')
        patched = runtime.patch_script(source, "ip")
        self.assertIn('check_dnsbl "$IP" "${NQ_MAX_THREADS:-2}"', patched)
        self.assertIn('check_IP "$IPV6" 6\nfi', patched)

    def test_net_requires_all_four_schedulers(self):
        source = self.net_fixture()
        self.assertEqual(runtime.patch_script(source, "net").count('local max_threads=${NQ_MAX_THREADS:-2}'), 4)
        with self.assertRaisesRegex(ValueError, "scheduling changed"):
            runtime.patch_script(source.replace("local max_threads=93\n", ""), "net")

    def test_current_nexttrace_header_is_not_retried_as_failure(self):
        patched = runtime.patch_script(self.net_fixture(), "net")
        condition = next(line for line in patched.splitlines() if line.startswith('[[ ( $response'))
        condition = condition.removesuffix("&&break")
        for header, expected in [("traceroute to example", 0),
                                 ("198.51.100.1 -> 203.0.113.1, 30 hops max", 0),
                                 ("permission denied", 1)]:
            cp = subprocess.run(["bash", "-c", 'response=$1\n' + condition, "test", header], check=False)
            self.assertEqual(cp.returncode, expected)

    def test_changed_source_checksum_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td) / "source", Path(td) / "patched"
            src.write_text("unexpected upstream content")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                runtime.verify_and_patch(src, dst, "ip")
            self.assertFalse(dst.exists())


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nodequality-lite.", dir="/tmp")
        self.path = Path(self.tmp.name)
        (self.path / ".nodequality-lite-owned").touch()
        self.mounts = self.path.parent / (self.path.name + ".mounts")
        self.mounts.write_text("")

    def tearDown(self):
        self.tmp.cleanup()
        self.mounts.unlink(missing_ok=True)

    def test_cleanup_does_not_follow_child_symlink(self):
        with tempfile.TemporaryDirectory() as td:
            outside = Path(td) / "keep"
            outside.write_text("user data")
            (self.path / "link").symlink_to(Path(td), target_is_directory=True)
            runtime.safe_cleanup(self.path, self.mounts, base=Path("/tmp"))
            self.assertEqual(outside.read_text(), "user data")

    def test_missing_marker_refused(self):
        (self.path / ".nodequality-lite-owned").unlink()
        with self.assertRaisesRegex(ValueError, "unowned"):
            runtime.safe_cleanup(self.path, self.mounts, base=Path("/tmp"))
        self.assertTrue(self.path.exists())

    def test_mounted_child_refused(self):
        self.mounts.write_text(f"1 2 0:1 / {self.path}/dev rw - tmpfs tmpfs rw\n")
        with self.assertRaisesRegex(ValueError, "mount exists"):
            runtime.safe_cleanup(self.path, self.mounts, base=Path("/tmp"))


class ResultTests(unittest.TestCase):
    def test_report_keeps_final_output_without_spinner_frames(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "stages.tsv").write_text("ip_quality\tcompleted\t0\n")
            (root / "ip_quality.log").write_bytes(b"old-spinner\rnew-spinner\rFinal report\nResult\n")
            with patch.dict("os.environ", {"IP_TEST": "yes", "NET_MODE": "none", "TRACE_TEST": "no"}):
                runtime.report(root)
            page = (root / "report.html").read_text()
            self.assertNotIn("old-spinner", page)
            self.assertNotIn("new-spinner", page)
            self.assertIn("Final report", page)
            self.assertEqual(json.loads((root / "summary.json").read_text())["status"], "completed")

    def test_preparation_failure_is_not_a_completed_run(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "stages.tsv").touch()
            with patch.dict("os.environ", {"IP_TEST": "yes", "NET_MODE": "none", "TRACE_TEST": "no"}):
                runtime.report(root)
            summary = json.loads((root / "summary.json").read_text())
            self.assertEqual(summary["status"], "failed")
            self.assertEqual(summary["expected_stages"], ["ip_quality"])

    def test_empty_report_is_not_success(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "report.json"
            p.write_text("{}")
            with self.assertRaisesRegex(ValueError, "complete report"):
                runtime.validate_result(p, "ip")

    def test_valid_report_retains_endpoint_failures(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "report.json"
            payload = {"Head": {"IP": "192.0.2.1"}, "Info": {}, "Media": {"Netflix": None}}
            p.write_text(json.dumps(payload))
            self.assertEqual(runtime.validate_result(p, "ip"), payload)

    def test_cli_help_and_bad_mode(self):
        help_run = subprocess.run(["bash", str(ROOT / "NodeQuality-lite.sh"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(help_run.returncode, 0)
        bad = subprocess.run(["bash", str(ROOT / "NodeQuality-lite.sh"), "--network", "surprise"], capture_output=True, text=True, check=False)
        self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
