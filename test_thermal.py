"""Offline regression tests for critical alerts, hysteresis and unavailable sensors."""
import unittest

from thermal import ThermalState


class ThermalTests(unittest.TestCase):
    def setUp(self):
        self.state = ThermalState({"local": {"cpu": True, "gpu": True,
                                           "cpu_warning": 80, "cpu_critical": 90,
                                           "gpu_warning": 75, "gpu_critical": 85}})
        self.cpu = ("local", "cpu")
        self.gpu = ("local", "gpu")

    def test_warning_does_not_open_dashboard(self):
        self.assertFalse(self.state.observe(self.cpu, 82))
        self.state.observe(self.gpu, 50)
        self.assertEqual(self.state.level, "warn")

    def test_critical_opens_once_and_can_be_dismissed(self):
        self.assertTrue(self.state.observe(self.cpu, 90))
        self.assertFalse(self.state.observe(self.cpu, 93))
        self.assertFalse(self.state.observe(self.cpu, 91))
        self.assertEqual(self.state.level, "critical")

    def test_hysteresis_rearms_after_cooling(self):
        self.state.observe(self.cpu, 92)
        self.assertFalse(self.state.observe(self.cpu, 89))
        self.assertFalse(self.state.observe(self.cpu, 91))
        self.state.observe(self.cpu, 87)
        self.assertTrue(self.state.observe(self.cpu, 90))

    def test_missing_data_does_not_rearm_alarm(self):
        self.state.observe(self.gpu, 86)
        self.state.observe(self.gpu, None)
        self.assertEqual(self.state.level, "unknown")
        self.assertFalse(self.state.observe(self.gpu, 86))

    def test_separate_sensor_can_trigger_new_alert(self):
        self.assertTrue(self.state.observe(self.cpu, 92))
        self.assertTrue(self.state.observe(self.gpu, 86))
        self.assertFalse(self.state.observe(self.cpu, 95))

    def test_unknown_is_not_reported_as_healthy(self):
        self.state.observe(self.cpu, 45)
        self.assertEqual(self.state.level, "unknown")
        self.state.observe(self.gpu, 40)
        self.assertEqual(self.state.level, "ok")
        self.state.observe(self.cpu, float("nan"))
        self.assertEqual(self.state.level, "unknown")

    def test_remote_sensor_uses_its_threshold(self):
        state = ThermalState({"omen": {"gpu": True, "gpu_critical": 70}})
        self.assertFalse(state.observe(("omen", "gpu"), 69))
        self.assertTrue(state.observe(("omen", "gpu"), 70))

    def test_disabled_sensor_does_not_trigger(self):
        state = ThermalState({"local": {"cpu": False}})
        self.assertFalse(state.observe(self.cpu, 120))


if __name__ == "__main__":
    unittest.main()
