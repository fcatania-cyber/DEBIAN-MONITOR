"""GTK4 tray control center. Editable layouts: main.ui and monitor.ui."""
from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime
import logging
from pathlib import Path
import signal
import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib

from backend import cpu_temperature, gpu_temperature, service_action, service_log, service_status
from config import load_config
from desktop import install_escape, position_window
from monitor import HardwareMonitor, load_styles
from thermal import ThermalState
from tray import Tray

log = logging.getLogger(__name__)
LEVELS = {
    "ok": ("● SISTEMA STABILE", "Tutto sotto controllo.", "Controllo termico attivo in background."),
    "warn": ("● TEMPERATURE ELEVATE", "Il sistema si sta scaldando.", "Apri il monitor per vedere i dettagli."),
    "critical": ("● SOGLIA CRITICA", "Diamo un’occhiata al sistema.", "Monitor aperto automaticamente per temperatura critica."),
    "unknown": ("● SENSORI DA VERIFICARE", "In attesa di un quadro completo.", "Uno o più sensori non sono ancora disponibili."),
}


def builder_for(path, object_id):
    builder = Gtk.Builder()
    builder.add_objects_from_file(str(path), [object_id])
    return builder


class Monitor(Gtk.Application):
    def __init__(self, config, ui_path, monitor_ui, css_path):
        super().__init__(application_id="org.francesco.DebianMonitor")
        self.config = config
        self.ui_path, self.monitor_ui, self.css_path = ui_path, monitor_ui, css_path
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="monitor")
        self.pending = {}
        self.states = {}
        self.sensor_errors = {}
        self.thermal = ThermalState(config.sensors)
        self.rows = {}
        self.dialogs = []
        self.timers = []
        self.panel = None
        self.dashboard = None
        self.tray = None
        self.closed = False
        self.startup_error = False

    def do_activate(self):
        if self.panel is not None:
            self.show_panel()
            return
        self.hold()  # Closing/hiding a window must not stop background monitoring.
        try:
            self.build_panel()
            self.dashboard = HardwareMonitor(self, self.monitor_ui, self.monitor_visibility)
            load_styles(self.panel.get_display(), self.css_path)
            self.tray = Tray(f"DEBIAN-MONITOR — {self.config.profile}",
                             self.toggle_panel, self.tray_availability)
            self.timers.append(GLib.timeout_add_seconds(self.config.interval_seconds, self.refresh))
            self.timers.append(GLib.timeout_add(100, self.collect))
            self.render()
            self.refresh()
        except Exception:
            log.exception("Could not start DEBIAN-MONITOR")
            self.startup_error = True
            self.quit()

    def build_panel(self):
        self.builder = builder_for(self.ui_path, "control_window")
        self.panel = self.builder.get_object("control_window")
        self.panel.set_application(self)
        self.panel.connect("close-request", self.close_panel)
        self.builder.get_object("profile_label").set_label(f"{self.config.profile} / CONTROL CENTER")
        self.builder.get_object("hide_button").connect("clicked", lambda _button: self.hide_all())
        self.builder.get_object("monitor_button").connect("clicked", self.open_monitor)
        self.builder.get_object("refresh_button").connect("clicked", lambda _button: self.refresh())
        self.builder.get_object("exit_button").connect("clicked", lambda _button: self.quit())
        install_escape(self.panel, self.hide_all)
        for service in self.config.services:
            row = builder_for(self.ui_path, "service_row")
            key = (service.target, service.unit)
            row.get_object("service_name").set_label(service.name)
            row.get_object("service_action").connect("clicked", self.toggle_service, service)
            row.get_object("service_log").connect("clicked", self.request_log, service)
            self.builder.get_object("services_box").append(row.get_object("service_row"))
            self.rows[key] = row

    def show_panel(self, anchor=None):
        self.panel.present()
        position_window(self.panel, anchor=anchor)

    def open_monitor(self, _button=None):
        self.panel.set_visible(False)
        self.dashboard.show()

    def toggle_panel(self, x, y):
        if self.panel.get_visible() or self.dashboard.visible:
            self.hide_all()
        else:
            self.show_panel((x, y) if x >= 0 and y >= 0 else None)

    def hide_all(self):
        self.panel.set_visible(False)
        if self.dashboard:
            self.dashboard.hide()

    def close_panel(self, _window):
        self.hide_all()
        return True

    def monitor_visibility(self, visible):
        if self.panel is not None:
            self.builder.get_object("monitor_button").set_label(
                "Monitor aperto ↗" if visible else "Apri monitor ↗")

    def tray_availability(self, available):
        if not available and not self.closed:
            self.show_panel()
            self.message("Tray non disponibile: il pannello resta accessibile. Verifica la tray di Plasma.")

    def message(self, text):
        label = self.builder.get_object("message_label")
        label.set_label(text)
        label.set_visible(bool(text))

    def submit(self, key, function, callback, *args):
        if key in self.pending or self.closed:
            return False
        self.pending[key] = (self.pool.submit(function, *args), callback)
        return True

    def collect(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        # Pop before callback: a callback can safely enqueue further work.
        completed = [(key, future, callback) for key, (future, callback) in list(self.pending.items())
                     if future.done()]
        for key, future, callback in completed:
            self.pending.pop(key, None)
            try:
                callback(future.result())
            except Exception as error:
                log.exception("Background request failed: %s", key)
                self.message(str(error))
        return GLib.SOURCE_CONTINUE

    def refresh(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        for key in self.thermal.values:
            name, kind = key
            function = cpu_temperature if kind == "cpu" else gpu_temperature
            self.submit(("sensor", *key), function,
                        lambda result, sensor=key: self.store_temperature(sensor, result),
                        self.config.targets[name])
        for service in self.config.services:
            self.poll_service(service)
        return GLib.SOURCE_CONTINUE

    def poll_service(self, service):
        self.submit(("status", service.target, service.unit), service_status,
                    lambda result: self.store_service(service, result),
                    self.config.targets[service.target], service.unit)

    def store_temperature(self, key, result):
        value, error = result
        self.sensor_errors[key] = error
        newly_critical = self.thermal.observe(key, value)
        self.render()
        if newly_critical:
            self.open_monitor()

    def store_service(self, service, result):
        self.states[(service.target, service.unit)] = result
        self.render()

    def render(self):
        level = self.thermal.level
        tag, title, detail = LEVELS[level]
        health = self.builder.get_object("health_card")
        for css_class in LEVELS:
            health.remove_css_class(css_class)
        health.add_css_class(level)
        self.builder.get_object("health_tag").set_label(tag)
        self.builder.get_object("health_title").set_label(title)
        self.builder.get_object("health_detail").set_label(detail)
        sensor_notes = []
        for (target, kind), value in self.thermal.values.items():
            error = self.sensor_errors.get((target, kind))
            reading = f"{value:.0f} °C" if value is not None else (error or "In attesa")
            sensor_notes.append(f"{target.upper()} / {kind.upper()}: {reading}")
        health.set_tooltip_text("\n".join(sensor_notes) or "Nessun sensore configurato")
        active = 0
        for service in self.config.services:
            key = (service.target, service.unit)
            row = self.rows[key]
            state, error = self.states.get(key, ("unknown", None))
            active += state == "active"
            row.get_object("service_state").set_label(f"{service.target.upper()} / {state}")
            row.get_object("service_row").set_tooltip_text(error or service.unit)
            dot = row.get_object("service_dot")
            for css_class in LEVELS:
                dot.remove_css_class(css_class)
            dot.add_css_class({"active": "ok", "failed": "critical", "inactive": "unknown",
                               "activating": "warn", "deactivating": "warn"}.get(state, "unknown"))
            button = row.get_object("service_action")
            busy = any((kind, *key) in self.pending for kind in ("action", "status"))
            enabled = state in ("active", "inactive", "failed")
            button.set_label("Stop" if state == "active" else "Start" if enabled else "Unavailable")
            button.set_sensitive(enabled and not busy)
            row.get_object("service_log").set_sensitive(("log", *key) not in self.pending)
        self.builder.get_object("services_summary").set_label(f"{active}/{len(self.rows)} attivi")
        self.builder.get_object("updated_label").set_label(f"Aggiornato {datetime.now():%H:%M:%S}")
        if self.tray:
            self.tray.update(level, f"{tag}\n" + "\n".join(sensor_notes))

    def toggle_service(self, _button, service):
        key = (service.target, service.unit)
        state, _error = self.states.get(key, ("unknown", None))
        if state not in ("active", "inactive", "failed"):
            return
        verb = "stop" if state == "active" else "start"
        if self.submit(("action", *key), service_action,
                       lambda result: self.finish_action(service, result),
                       self.config.targets[service.target], service.unit, verb):
            self.message("")
            self.render()

    def finish_action(self, service, result):
        success, message = result
        if not success:
            self.message(f"{service.name}: {message}")
        self.poll_service(service)
        self.render()

    def request_log(self, _button, service):
        if self.submit(("log", service.target, service.unit), service_log,
                       lambda result: self.show_log(service, result),
                       self.config.targets[service.target], service.unit):
            self.render()

    def show_log(self, service, result):
        success, content = result
        builder = builder_for(self.ui_path, "log_window")
        window = builder.get_object("log_window")
        window.set_application(self)
        window.set_transient_for(self.panel)
        window.set_title(f"{service.target.upper()} / {service.name} — journal")
        builder.get_object("log_text").get_buffer().set_text(content if success else f"Log error:\n{content}")
        builder.get_object("close_log").connect("clicked", lambda _button: window.close())
        window.connect("close-request", self.close_log)
        self.dialogs.append(window)
        install_escape(window, window.close)
        window.present()
        self.render()

    def close_log(self, window):
        if window in self.dialogs:
            self.dialogs.remove(window)
        return False

    def do_shutdown(self):
        self.closed = True
        for timer in self.timers:
            GLib.source_remove(timer)
        if self.tray:
            self.tray.close()
        if self.dashboard:
            self.dashboard.shutdown()
        for dialog in list(self.dialogs):
            dialog.destroy()
        if self.panel:
            self.panel.destroy()
        self.pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", type=Path, default=Path(__file__).resolve().with_name(".env"))
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().with_name("config.toml"))
    parser.add_argument("--ui", type=Path, default=Path(__file__).resolve().with_name("main.ui"))
    parser.add_argument("--monitor-ui", type=Path, default=Path(__file__).resolve().with_name("monitor.ui"))
    parser.add_argument("--css", type=Path, default=Path(__file__).resolve().with_name("main.css"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        config = load_config(str(args.env), str(args.config))
        for path in (args.ui, args.monitor_ui, args.css):
            if not path.is_file():
                raise FileNotFoundError(path)
    except (OSError, ValueError, KeyError) as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2
    app = Monitor(config, args.ui, args.monitor_ui, args.css)
    def stop():
        app.quit()
        return GLib.SOURCE_REMOVE
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, stop)
    result = app.run([sys.argv[0]])
    return 2 if app.startup_error else result


if __name__ == "__main__":
    raise SystemExit(main())
