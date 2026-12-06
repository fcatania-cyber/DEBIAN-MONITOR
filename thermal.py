"""Temperature state and per-sensor critical-edge detection; no GUI dependencies."""
from __future__ import annotations

import math


class ThermalState:
    def __init__(self, sensors, hysteresis=3.0):
        self.sensors = sensors
        self.hysteresis = hysteresis
        self.values = {}
        self.latched = set()
        for target, settings in sensors.items():
            for kind in ("cpu", "gpu"):
                if settings.get(kind, False):
                    self.values[(target, kind)] = None

    def threshold(self, key, band):
        target, kind = key
        default = {"cpu": {"warning": 80, "critical": 90},
                   "gpu": {"warning": 75, "critical": 85}}
        return float(self.sensors[target].get(f"{kind}_{band}", default[kind][band]))

    def observe(self, key, value):
        """Return True only for a newly critical sensor; missing data never rearms it."""
        if key not in self.values:
            return False
        if value is not None and not math.isfinite(value):
            value = None
        self.values[key] = value
        if value is None:
            return False
        critical = self.threshold(key, "critical")
        if value >= critical:
            if key not in self.latched:
                self.latched.add(key)
                return True
        elif value <= critical - self.hysteresis:
            self.latched.discard(key)
        return False

    @property
    def level(self):
        values = [(key, value) for key, value in self.values.items() if value is not None]
        if any(value >= self.threshold(key, "critical") for key, value in values):
            return "critical"
        if any(value >= self.threshold(key, "warning") for key, value in values):
            return "warn"
        if not values or len(values) != len(self.values):
            return "unknown"
        return "ok"
