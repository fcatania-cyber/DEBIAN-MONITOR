"""Offline tests: python3 -m unittest discover -s . -p 'test_*.py'."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config import load_config
import backend


class ConfigTests(unittest.TestCase):
    def test_select_profile_and_replicable_tomcats(self):
        config = """
[machines.DELL]
[machines.DELL.targets.omen]
ssh = "omen"
[machines.DELL.sensors.local]
cpu = true
[[machines.DELL.services]]
name = "Tomcat A"
unit = "tomcat-a.service"
target = "omen"
[[machines.DELL.services]]
name = "Tomcat B"
unit = "tomcat-b.service"
target = "omen"
"""
        with tempfile.TemporaryDirectory() as root:
            env = Path(root) / ".env"
            toml = Path(root) / "config.toml"
            env.write_text("MONITOR_PROFILE=DELL\n", encoding="utf-8")
            toml.write_text(config, encoding="utf-8")
            result = load_config(str(env), str(toml))
        self.assertEqual(result.profile, "DELL")
        self.assertEqual(result.targets["omen"].ssh, "omen")
        self.assertEqual(len(result.services), 2)
        self.assertEqual(result.services[1].unit, "tomcat-b.service")

    def test_rejects_unknown_target(self):
        config = """
[machines.MINT]
[[machines.MINT.services]]
unit = "nginx.service"
target = "does-not-exist"
"""
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "config.toml"
            path.write_text(config, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(str(Path(root) / ".env"), str(path))


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.local = backend.Target("local", None)
        self.remote = backend.Target("omen", "omen")

    @patch("backend.execute")
    def test_cpu_package_sensor(self, execute):
        execute.return_value = (0, '{"coretemp-isa-0000":{"Package id 0":{"temp1_input":62.0},"Core 0":{"temp2_input":57.0}}}')
        value, error = backend.cpu_temperature(self.local)
        self.assertEqual(value, 62)
        self.assertIsNone(error)

    @patch("backend.execute")
    def test_gpu_temp(self, execute):
        execute.return_value = (0, "45\n51")
        self.assertEqual(backend.gpu_temperature(self.remote), (51.0, None))

    @patch("backend.execute")
    def test_service_state(self, execute):
        execute.return_value = (3, "inactive")
        self.assertEqual(backend.service_status(self.local, "nginx.service"), ("inactive", None))

    @patch("backend.execute")
    def test_remote_action_keeps_noninteractive_sudo(self, execute):
        execute.return_value = (1, "sudo: a password is required")
        self.assertEqual(backend.service_action(self.remote, "nginx.service", "stop"),
                         (False, "sudo: a password is required"))
        execute.assert_called_once_with(
            self.remote, ["sudo", "-n", "systemctl", "stop", "nginx.service"], timeout=15)

    @patch("backend.shutil.which", side_effect=lambda command: "/usr/bin/" + command)
    @patch("backend.execute", return_value=(0, ""))
    def test_local_action_uses_graphical_authentication(self, execute, _which):
        self.assertEqual(backend.service_action(self.local, "nginx.service", "stop"),
                         (True, "Command accepted"))
        execute.assert_called_once_with(
            self.local, ["/usr/bin/pkexec", "--disable-internal-agent",
                         "/usr/bin/systemctl", "stop", "--", "nginx.service"], timeout=120)

    @patch("backend.shutil.which", side_effect=lambda command: "/usr/bin/" + command)
    @patch("backend.execute", return_value=(126, "dismissed"))
    def test_local_auth_cancelled_does_not_retry(self, execute, _which):
        self.assertEqual(backend.service_action(self.local, "apache2.service", "start"),
                         (False, "Autorizzazione annullata."))
        execute.assert_called_once()

    @patch("backend.shutil.which", return_value=None)
    @patch("backend.execute")
    def test_missing_pkexec_does_not_launch_command(self, execute, _which):
        success, message = backend.service_action(self.local, "nginx.service", "stop")
        self.assertFalse(success)
        self.assertIn("pkexec", message)
        execute.assert_not_called()

    @patch("backend.shutil.which", side_effect=lambda command: "/usr/bin/" + command)
    @patch("backend.execute", return_value=(127, "No authentication agent found"))
    def test_auth_failure_is_reported_without_retry(self, execute, _which):
        self.assertEqual(backend.service_action(self.local, "nginx.service", "stop"),
                         (False, "No authentication agent found"))
        execute.assert_called_once()

    @patch("backend.execute")
    def test_unsupported_action_does_not_execute(self, execute):
        self.assertEqual(backend.service_action(self.local, "nginx.service", "restart"),
                         (False, "Unsupported action"))
        execute.assert_not_called()

    @patch("backend.subprocess.run")
    def test_ssh_noninteractive(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = "active\n"
        backend.execute(self.remote, ["systemctl", "is-active", "nginx.service"])
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], "ssh")
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("systemctl is-active nginx.service", argv[-1])


if __name__ == "__main__":
    unittest.main()
