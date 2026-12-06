"""Native Plasma StatusNotifierItem over Gio D-Bus; no GTK3/AppIndicator or Qt."""
import logging
import math
import os
import sys

import cairo
from gi.repository import Gio, GLib

log = logging.getLogger(__name__)
INTERFACE = "org.kde.StatusNotifierItem"
PATH = "/StatusNotifierItem"
COLORS = {"ok": (0.08, 0.67, 0.57), "warn": (0.91, 0.55, 0.10),
          "critical": (0.90, 0.22, 0.30), "unknown": (0.48, 0.52, 0.62)}
XML = """
<node><interface name="org.kde.StatusNotifierItem">
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="WindowId" type="u" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="OverlayIconName" type="s" access="read"/>
  <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionIconName" type="s" access="read"/>
  <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionMovieName" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <signal name="NewIcon"/>
  <signal name="NewAttentionIcon"/>
  <signal name="NewToolTip"/>
  <signal name="NewStatus"><arg type="s"/></signal>
</interface></node>
"""


def icon_pixels(size, level):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surface)
    cr.scale(size / 32, size / 32)
    color = COLORS[level]
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(*color, 0.20)
    cr.set_line_width(3)
    cr.arc(16, 16, 12.5, 0, math.tau)
    cr.stroke()
    gradient = cairo.LinearGradient(4, 4, 28, 28)
    gradient.add_color_stop_rgb(0, *color)
    gradient.add_color_stop_rgb(1, *[min(1.0, c + 0.20) for c in color])
    cr.set_source(gradient)
    cr.set_line_width(3)
    cr.arc(16, 16, 12.5, -math.pi / 2, math.pi * 1.15)
    cr.stroke()
    cr.set_source_rgb(0.10, 0.14, 0.22)
    cr.arc(16, 16, 9.5, 0, math.tau)
    cr.fill()
    cr.set_source_rgb(1, 1, 1)
    cr.set_line_width(1.8)
    for index, (x, y) in enumerate([(9, 17), (12, 17), (14, 12), (17, 21), (20, 15), (23, 15)]):
        (cr.move_to if index == 0 else cr.line_to)(x, y)
    cr.stroke()
    surface.flush()
    raw = bytes(surface.get_data())
    stride = surface.get_stride()
    # Cairo uses native-endian ARGB32; SNI requires network-endian ARGB.
    pixels = b"".join(int.from_bytes(raw[y * stride + x * 4:y * stride + x * 4 + 4],
                                    sys.byteorder).to_bytes(4, "big")
                      for y in range(size) for x in range(size))
    return size, size, pixels


class Tray:
    def __init__(self, title, activate, availability):
        self.title = title
        self.activate = activate
        self.availability = availability
        self.level = "unknown"
        self.description = "Rilevamento sensori in corso"
        self.closed = False
        self.owned = False
        self.watchers = set()
        self.icons = {level: [icon_pixels(size, level) for size in (32, 64)] for level in COLORS}
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        self.registration = self.bus.register_object(PATH, info, self._method, self._property, None)
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.owner = Gio.bus_own_name_on_connection(
            self.bus, self.name, Gio.BusNameOwnerFlags.NONE, self._acquired, self._lost)
        self.watches = [
            Gio.bus_watch_name_on_connection(self.bus, name, Gio.BusNameWatcherFlags.NONE,
                                            self._appeared, self._vanished)
            for name in ("org.kde.StatusNotifierWatcher", "org.freedesktop.StatusNotifierWatcher")
        ]

    def _acquired(self, *_args):
        self.owned = True
        for watcher in self.watchers:
            self._register(watcher)

    def _lost(self, *_args):
        self.owned = False
        if not self.closed:
            self.availability(False)

    def _appeared(self, _bus, name, _owner):
        self.watchers.add(name)
        if self.owned:
            self._register(name)

    def _vanished(self, _bus, name):
        self.watchers.discard(name)
        if not self.watchers and not self.closed:
            self.availability(False)

    def _register(self, watcher):
        self.bus.call(watcher, "/StatusNotifierWatcher", watcher, "RegisterStatusNotifierItem",
                      GLib.Variant("(s)", (self.name,)), None, Gio.DBusCallFlags.NONE,
                      4000, None, self._registered)

    def _registered(self, connection, result):
        try:
            connection.call_finish(result)
        except GLib.Error as error:
            log.warning("Tray registration failed: %s", error)
            if not self.closed:
                self.availability(False)
        else:
            if not self.closed:
                self.availability(True)

    def _method(self, _bus, _sender, _path, _interface, method, parameters, invocation):
        if method in ("Activate", "ContextMenu", "SecondaryActivate"):
            self.activate(*parameters.unpack())
        invocation.return_value(GLib.Variant("()", ()))

    def _property(self, _bus, _sender, _path, _interface, name):
        pixmaps = self.icons[self.level]
        props = {
            "Category": ("s", "Hardware"), "Id": ("s", "debian-monitor"),
            "Title": ("s", self.title), "Status": ("s", "NeedsAttention" if self.level == "critical" else "Active"),
            "WindowId": ("u", 0), "IconName": ("s", ""),
            "IconPixmap": ("a(iiay)", pixmaps),
            "OverlayIconName": ("s", ""), "OverlayIconPixmap": ("a(iiay)", []),
            "AttentionIconName": ("s", ""), "AttentionIconPixmap": ("a(iiay)", pixmaps),
            "AttentionMovieName": ("s", ""),
            "ToolTip": ("(sa(iiay)ss)", ("", pixmaps, self.title, self.description)),
            "ItemIsMenu": ("b", False), "Menu": ("o", "/"),
        }
        signature, value = props[name]
        return GLib.Variant(signature, value)

    def update(self, level, description):
        changed = level != self.level
        tooltip_changed = description != self.description
        self.level, self.description = level, description
        if changed:
            for signal in ("NewIcon", "NewAttentionIcon"):
                self.bus.emit_signal(None, PATH, INTERFACE, signal, None)
            self.bus.emit_signal(None, PATH, INTERFACE, "NewStatus",
                                 GLib.Variant("(s)", ("NeedsAttention" if level == "critical" else "Active",)))
        if tooltip_changed:
            self.bus.emit_signal(None, PATH, INTERFACE, "NewToolTip", None)

    def close(self):
        self.closed = True
        for watch in self.watches:
            Gio.bus_unwatch_name(watch)
        Gio.bus_unown_name(self.owner)
        self.bus.unregister_object(self.registration)
