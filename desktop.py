"""X11 positioning shared by the GTK control panel and hardware dashboard."""
import logging

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib

log = logging.getLogger(__name__)


def position_window(window, anchor=None, top_right=False):
    """GTK lays out first; X11 moves the mapped window in desktop coordinates."""
    GLib.timeout_add(80, _position, window, anchor, top_right)


def _position(window, anchor, top_right):
    if not window.get_visible():
        return False
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
        from Xlib import X, display
        from Xlib.protocol import event

        surface = window.get_surface()
        if not isinstance(surface, GdkX11.X11Surface):
            return False
        connection = display.Display()
        try:
            root = connection.screen().root
            x_window = connection.create_resource_object("window", surface.get_xid())
            width, height = x_window.get_geometry().width, x_window.get_geometry().height
            desktop = window.get_display()
            monitors = desktop.get_monitors()
            monitor = desktop.get_monitor_at_surface(surface)
            scale = surface.get_scale_factor()
            if anchor:
                for index in range(monitors.get_n_items()):
                    candidate = monitors.get_item(index)
                    rect = candidate.get_geometry()
                    factor = candidate.get_scale_factor()
                    if (rect.x * factor <= anchor[0] < (rect.x + rect.width) * factor
                            and rect.y * factor <= anchor[1] < (rect.y + rect.height) * factor):
                        monitor, scale = candidate, factor
                        break
            if monitor is None:
                return False
            rect = monitor.get_geometry()
            left, top = rect.x * scale, rect.y * scale
            right, bottom = (rect.x + rect.width) * scale, (rect.y + rect.height) * scale
            # Respect the panel/dock work area where the desktop publishes it.
            work = root.get_full_property(connection.intern_atom("_NET_WORKAREA"), X.AnyPropertyType)
            current = root.get_full_property(connection.intern_atom("_NET_CURRENT_DESKTOP"), X.AnyPropertyType)
            offset = int(current.value[0]) * 4 if current is not None else 0
            if work is not None and len(work.value) >= offset + 4:
                wx, wy, ww, wh = map(int, work.value[offset:offset + 4])
                if min(right, wx + ww) > max(left, wx) and min(bottom, wy + wh) > max(top, wy):
                    left, top = max(left, wx), max(top, wy)
                    right, bottom = min(right, wx + ww), min(bottom, wy + wh)
            margin = 12 * scale
            x = right - width - margin if top_right or anchor is None else anchor[0] - width
            y = top + margin if top_right or anchor is None else anchor[1] + margin
            x = max(left + margin, min(x, right - width - margin))
            y = max(top + margin, min(y, bottom - height - margin))
            x_window.configure(x=int(x), y=int(y))
            state = connection.intern_atom("_NET_WM_STATE")
            above = connection.intern_atom("_NET_WM_STATE_ABOVE")
            message = event.ClientMessage(window=x_window, client_type=state,
                                          data=(32, [1, above, 0, 1, 0]))
            root.send_event(message, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            connection.flush()
        finally:
            connection.close()
    except Exception:
        log.exception("Could not position GTK window on X11")
    return False


def install_escape(window, callback):
    from gi.repository import Gtk
    controller = Gtk.EventControllerKey()
    def pressed(_controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            callback()
            return True
        return False
    controller.connect("key-pressed", pressed)
    window.add_controller(controller)
