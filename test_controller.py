"""Controller behavior without a display; GTK widgets are replaced at the boundary."""
import concurrent.futures
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

from thermal import ThermalState


def load_controller():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_args: None
    repository = types.ModuleType("gi.repository")
    repository.Gtk = types.SimpleNamespace(Application=object)
    repository.GLib = types.SimpleNamespace(SOURCE_REMOVE=False, SOURCE_CONTINUE=True)
    desktop = types.ModuleType("desktop")
    desktop.install_escape = Mock()
    desktop.position_window = Mock()
    dashboard = types.ModuleType("monitor")
    dashboard.HardwareMonitor = Mock()
    dashboard.load_styles = Mock()
    tray = types.ModuleType("tray")
    tray.Tray = Mock()
    modules = {"gi": gi, "gi.repository": repository, "desktop": desktop,
               "monitor": dashboard, "tray": tray}
    spec = importlib.util.spec_from_file_location("controller_under_test", Path(__file__).with_name("main.py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


controller = load_controller()


class ControllerTests(unittest.TestCase):
    def make_monitor(self):
        monitor = controller.Monitor.__new__(controller.Monitor)
        monitor.closed = False
        monitor.panel = Mock()
        monitor.dashboard = Mock()
        monitor.dashboard.visible = False
        monitor.hide_all = Mock()
        monitor.show_panel = Mock()
        monitor.render = Mock()
        return monitor

    def test_second_click_hides_both_windows(self):
        monitor = self.make_monitor()
        monitor.panel.get_visible.return_value = True
        monitor.toggle_panel(100, 200)
        monitor.hide_all.assert_called_once()
        monitor.show_panel.assert_not_called()

    def test_click_can_dismiss_automatically_opened_dashboard(self):
        monitor = self.make_monitor()
        monitor.panel.get_visible.return_value = False
        monitor.dashboard.visible = True
        monitor.toggle_panel(100, 200)
        monitor.hide_all.assert_called_once()

    def test_hidden_windows_open_panel_at_tray_anchor(self):
        monitor = self.make_monitor()
        monitor.panel.get_visible.return_value = False
        monitor.toggle_panel(100, 200)
        monitor.show_panel.assert_called_once_with((100, 200))
        monitor.hide_all.assert_not_called()

    def test_hide_all_also_hides_dashboard(self):
        monitor = self.make_monitor()
        controller.Monitor.hide_all(monitor)
        monitor.panel.set_visible.assert_called_once_with(False)
        monitor.dashboard.hide.assert_called_once()

    def test_critical_opens_once_and_rearms_after_cooling(self):
        monitor = self.make_monitor()
        monitor.thermal = ThermalState({"local": {"cpu": True}})
        monitor.sensor_errors = {}
        monitor.store_temperature(("local", "cpu"), (92, None))
        monitor.store_temperature(("local", "cpu"), (93, None))
        monitor.dashboard.show.assert_called_once()
        monitor.store_temperature(("local", "cpu"), (86, None))
        monitor.store_temperature(("local", "cpu"), (91, None))
        self.assertEqual(monitor.dashboard.show.call_count, 2)

    def test_open_monitor_hides_panel_before_showing_gauges(self):
        monitor = self.make_monitor()
        calls = Mock()
        calls.attach_mock(monitor.panel, "panel")
        calls.attach_mock(monitor.dashboard, "dashboard")
        monitor.open_monitor()
        from unittest.mock import call
        self.assertEqual(calls.mock_calls, [
            call.panel.set_visible(False), call.dashboard.show()])

    def test_requested_tray_button_sequence(self):
        monitor = self.make_monitor()
        monitor.panel.get_visible.return_value = False
        def panel_visible(visible):
            monitor.panel.get_visible.return_value = visible
        def dashboard_visible(visible):
            monitor.dashboard.visible = visible
        monitor.panel.set_visible.side_effect = panel_visible
        monitor.dashboard.show.side_effect = lambda: dashboard_visible(True)
        monitor.dashboard.hide.side_effect = lambda: dashboard_visible(False)
        monitor.show_panel.side_effect = lambda _anchor=None: panel_visible(True)
        monitor.hide_all.side_effect = lambda: controller.Monitor.hide_all(monitor)

        monitor.toggle_panel(100, 200)  # Tray opens panel.
        self.assertTrue(monitor.panel.get_visible())
        self.assertFalse(monitor.dashboard.visible)
        monitor.open_monitor()  # Button switches from panel to gauges.
        self.assertFalse(monitor.panel.get_visible())
        self.assertTrue(monitor.dashboard.visible)
        monitor.toggle_panel(100, 200)  # Tray dismisses gauges without opening panel.
        self.assertFalse(monitor.panel.get_visible())
        self.assertFalse(monitor.dashboard.visible)
        monitor.toggle_panel(100, 200)  # Next tray click opens panel.
        self.assertTrue(monitor.panel.get_visible())
        monitor.toggle_panel(100, 200)  # Another click dismisses panel.
        self.assertFalse(monitor.panel.get_visible())

    def test_completion_keeps_work_enqueued_by_callback(self):
        monitor = self.make_monitor()
        finished = concurrent.futures.Future()
        finished.set_result("done")
        next_future = concurrent.futures.Future()
        def callback(result):
            self.assertEqual(result, "done")
            monitor.pending["followup"] = (next_future, Mock())
        monitor.pending = {"first": (finished, callback)}
        self.assertTrue(monitor.collect())
        self.assertNotIn("first", monitor.pending)
        self.assertIn("followup", monitor.pending)


if __name__ == "__main__":
    unittest.main()
