"""Dashboard metric ordering and RAM sampling without a GTK display."""
import concurrent.futures
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


def load_dashboard():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_args: None
    gi.require_foreign = lambda *_args: None
    repository = types.ModuleType("gi.repository")
    repository.Gtk = types.SimpleNamespace(Application=object)
    repository.GLib = types.SimpleNamespace(SOURCE_REMOVE=False, SOURCE_CONTINUE=True)
    desktop = types.ModuleType("desktop")
    desktop.install_escape = Mock()
    desktop.position_window = Mock()
    spec = importlib.util.spec_from_file_location("dashboard_under_test", Path(__file__).with_name("monitor.py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"gi": gi, "gi.repository": repository, "desktop": desktop}):
        spec.loader.exec_module(module)
    return module


dashboard = load_dashboard()


class DashboardTests(unittest.TestCase):
    def sample(self, gpu_result=None, gpu_error=None):
        with patch.object(dashboard.psutil, "virtual_memory",
                          return_value=types.SimpleNamespace(percent=37.5)), \
             patch.object(dashboard.psutil, "cpu_percent", return_value=18), \
             patch.object(dashboard, "cpu_temperature", return_value=(62, None)), \
             patch.object(dashboard.subprocess, "run", side_effect=gpu_error,
                          return_value=types.SimpleNamespace(stdout=gpu_result or "")):
            return dashboard.read_metrics()

    def test_ram_is_first_and_vram_total_remains_separate(self):
        values, error = self.sample("42, 55, 4096, 16384")
        self.assertEqual(values, (37.5, 18, 62, 42, 55, 4, 16))
        self.assertEqual(error, "")

    def test_ram_survives_missing_nvidia_tool(self):
        values, error = self.sample(gpu_error=FileNotFoundError("nvidia-smi"))
        self.assertEqual(values[:3], (37.5, 18, 62))
        self.assertEqual(values[3:], (None, None, None, None))
        self.assertIn("GPU", error)

    def make_monitor(self):
        monitor = dashboard.HardwareMonitor.__new__(dashboard.HardwareMonitor)
        monitor.closed = False
        monitor.gauges = [Mock() for _ in range(6)]
        monitor.window = Mock()
        monitor.pending = Mock()
        return monitor

    def test_completed_sample_updates_ram_and_vram_at_correct_indices(self):
        monitor = self.make_monitor()
        future = concurrent.futures.Future()
        future.set_result(((37.5, 18, 62, 42, 55, 4, 16), ""))
        self.assertFalse(monitor._complete(future))
        self.assertIsNone(monitor.pending)
        for gauge, value in zip(monitor.gauges, (37.5, 18, 62, 42, 55, 4)):
            self.assertEqual(gauge.update.call_args_list[0].args, (value,))
        monitor.gauges[-1].update.assert_called_with(4, 16)
        monitor.window.set_tooltip_text.assert_called_once_with(None)

    def test_failed_sample_clears_all_six_gauges(self):
        monitor = self.make_monitor()
        future = concurrent.futures.Future()
        future.set_exception(RuntimeError("sampling failed"))
        monitor._complete(future)
        for gauge in monitor.gauges:
            gauge.update.assert_called_once_with(None)
        monitor.window.set_tooltip_text.assert_called_once_with("sampling failed")


if __name__ == "__main__":
    unittest.main()
