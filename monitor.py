"""Francesco's six GTK4 gauges, reusable by the tray and runnable standalone."""
from __future__ import annotations

import argparse
import concurrent.futures
import math
from pathlib import Path
import subprocess

import gi
import psutil

gi.require_version("Gtk", "4.0")
gi.require_foreign("cairo")
from gi.repository import Gtk, GLib

from backend import cpu_temperature
from config import Target
from desktop import install_escape, position_window


class CircularGauge:
    def __init__(self, drawing_area, title, max_val, unit, color):
        self.da = drawing_area
        self.title = title
        self.value = None
        self.max_val = max_val
        self.unit = unit
        self.color = color
        self.da.set_draw_func(self.on_draw)

    def update(self, new_value, new_max=None):
        if new_max is not None and new_max > 0:
            self.max_val = float(new_max)
        self.value = None if new_value is None else max(0.0, float(new_value))
        self.da.queue_draw()

    def on_draw(self, area, cr, width, height):
        cx, cy = width / 2.0, height / 2.0
        radius = min(cx, cy) - 8.0
        line_width = 7.5

        fg_color = area.get_color()

        # 1. Traccia di sfondo
        cr.set_line_width(line_width)
        cr.set_source_rgba(fg_color.red, fg_color.green, fg_color.blue, 0.15)
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.stroke()

        # 2. Arco di avanzamento
        ratio = min(1.0, self.value / self.max_val) if self.value is not None and self.max_val > 0 else 0
        start_angle = -math.pi / 2.0
        end_angle = start_angle + (2 * math.pi * ratio)

        cr.set_line_cap(1)  # CAIRO_LINE_CAP_ROUND
        cr.set_source_rgb(*self.color)
        cr.arc(cx, cy, radius, start_angle, end_angle)
        cr.stroke()

        # 3. Valore principale al centro
        cr.select_font_face("Sans", 0, 1)  # Bold
        cr.set_font_size(13.5 if self.unit == "G" else 14)
        cr.set_source_rgba(fg_color.red, fg_color.green, fg_color.blue, 0.95)

        if self.value is None:
            val_text = "—"
        elif self.unit == "G":
            val_text = f"{self.value:.1f}G"
        else:
            val_text = f"{self.value:.0f}{self.unit}"

        ext = cr.text_extents(val_text)
        cr.move_to(cx - (ext.width / 2 + ext.x_bearing), cy - 2)
        cr.show_text(val_text)

        # 4. Etichetta inferiore
        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(9.5)
        cr.set_source_rgba(fg_color.red, fg_color.green, fg_color.blue, 0.65)

        sub_text = f"{self.title} /{self.max_val:.0f}"
        ext_sub = cr.text_extents(sub_text)
        cr.move_to(cx - (ext_sub.width / 2 + ext_sub.x_bearing), cy + 13)
        cr.show_text(sub_text)



def read_metrics():
    # Runs on a dedicated worker; no subprocess or sampling blocks the GTK loop.
    # Physical RAM in use; psutil excludes reclaimable memory via available RAM.
    ram_percent = psutil.virtual_memory().percent
    cpu_load = psutil.cpu_percent(interval=None)
    cpu_temp, cpu_error = cpu_temperature(Target("local", None))
    gpu_load = gpu_temp = used = total = None
    errors = [f"CPU: {cpu_error}"] if cpu_error else []
    try:
        result = subprocess.run(
            ["nvidia-smi", "-i", "0",
             "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            text=True, capture_output=True, timeout=2, check=True)
        fields = result.stdout.strip().split(",")
        if len(fields) != 4:
            raise ValueError("Unexpected nvidia-smi output")
        values = []
        for field in fields:
            try:
                number = float(field.strip())
                values.append(number if math.isfinite(number) else None)
            except ValueError:
                values.append(None)
        gpu_load, gpu_temp, used, total = values
        used = used / 1024 if used is not None else None
        total = total / 1024 if total is not None else None
        if any(value is None for value in values):
            errors.append("GPU: alcuni valori non disponibili")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        errors.append(f"GPU: {error}")
    return (ram_percent, cpu_load, cpu_temp, gpu_load, gpu_temp, used, total), "\n".join(errors)


class HardwareMonitor:
    def __init__(self, app, ui_path, on_visibility=None):
        self.builder = Gtk.Builder.new_from_file(str(ui_path))
        self.window = self.builder.get_object("main_window")
        self.window.set_application(app)
        self.window.add_css_class("hardware-monitor")
        self.window.connect("close-request", self._close_request)
        self.on_visibility = on_visibility or (lambda visible: None)
        self.gauges = [
            CircularGauge(self.builder.get_object("draw_ram_load"), "RAM", 100, "%", (0.10, 0.70, 0.70)),
            CircularGauge(self.builder.get_object("draw_cpu_load"), "CPU", 100, "%", (0.20, 0.60, 0.95)),
            CircularGauge(self.builder.get_object("draw_cpu_temp"), "CPU", 100, "°C", (0.95, 0.45, 0.15)),
            CircularGauge(self.builder.get_object("draw_gpu_load"), "GPU", 100, "%", (0.15, 0.80, 0.45)),
            CircularGauge(self.builder.get_object("draw_gpu_temp"), "GPU", 90, "°C", (0.90, 0.25, 0.40)),
            CircularGauge(self.builder.get_object("draw_gpu_vram"), "VRAM", 16, "G", (0.65, 0.35, 0.90)),
        ]
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="gauges")
        self.pending = None
        self.timer = None
        self.closed = False
        install_escape(self.window, self.hide)

    @property
    def visible(self):
        return self.window.get_visible()

    def show(self):
        if self.closed:
            return
        self.window.present()
        position_window(self.window, top_right=True)
        if self.timer is None:
            self.timer = GLib.timeout_add(1000, self._tick)
        self._tick()
        self.on_visibility(True)

    def hide(self):
        self.window.set_visible(False)
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        self.on_visibility(False)

    def _close_request(self, _window):
        self.hide()
        return True

    def _tick(self):
        if not self.closed and self.pending is None:
            self.pending = self.pool.submit(read_metrics)
            self.pending.add_done_callback(lambda future: GLib.idle_add(self._complete, future))
        return GLib.SOURCE_CONTINUE

    def _complete(self, future):
        self.pending = None
        if self.closed:
            return GLib.SOURCE_REMOVE
        try:
            values, error = future.result()
        except Exception as failure:
            values, error = (None,) * 7, str(failure)
        for gauge, value in zip(self.gauges, values[:6]):
            gauge.update(value)
        if values[6] is not None:
            self.gauges[5].update(values[5], values[6])
        self.window.set_tooltip_text(error or None)
        return GLib.SOURCE_REMOVE

    def shutdown(self):
        self.closed = True
        self.hide()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()


def load_styles(display, path):
    provider = Gtk.CssProvider()
    provider.load_from_path(str(path))
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class MonitorApp(Gtk.Application):
    def __init__(self, ui_path, css_path):
        super().__init__(application_id="org.omen.HardwareMonitor")
        self.ui_path, self.css_path = ui_path, css_path
        self.monitor = None

    def do_activate(self):
        if self.monitor is None:
            self.monitor = HardwareMonitor(self, self.ui_path, self._visibility)
            load_styles(self.monitor.window.get_display(), self.css_path)
        self.monitor.show()

    def _visibility(self, visible):
        if not visible:
            self.quit()

    def do_shutdown(self):
        if self.monitor:
            self.monitor.shutdown()
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", type=Path, default=Path(__file__).resolve().with_name("monitor.ui"))
    parser.add_argument("--css", type=Path, default=Path(__file__).resolve().with_name("main.css"))
    args = parser.parse_args()
    raise SystemExit(MonitorApp(args.ui, args.css).run([]))
