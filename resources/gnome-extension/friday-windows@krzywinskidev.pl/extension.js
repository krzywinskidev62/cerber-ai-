// F.R.I.D.A.Y. Windows — window list / activate / minimize / close for the F.R.I.D.A.Y. assistant.
// On Wayland only the compositor (GNOME Shell) may touch other clients' windows, so the assistant asks it over
// session D-Bus. Close() is the same as clicking the window's X: apps still ask about unsaved work.

import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const IFACE = `
<node>
  <interface name="pl.krzywinskidev.FridayWindows">
    <method name="Version"><arg type="s" direction="out" name="version"/></method>
    <method name="List"><arg type="s" direction="out" name="windows_json"/></method>
    <method name="Close">
      <arg type="s" direction="in" name="ids_json"/>
      <arg type="s" direction="out" name="results_json"/>
    </method>
    <method name="Activate">
      <arg type="s" direction="in" name="id"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Minimize">
      <arg type="s" direction="in" name="id"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
  </interface>
</node>`;

const LISTED_TYPES = [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG, Meta.WindowType.MODAL_DIALOG];

function userWindows() {
    return global.get_window_actors()
        .map(a => a.meta_window)
        .filter(w => w && !w.is_skip_taskbar() && LISTED_TYPES.includes(w.get_window_type()));
}

function findWindow(id) {
    return userWindows().find(w => String(w.get_id()) === String(id)) || null;
}

export default class FridayWindowsExtension extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/pl/krzywinskidev/FridayWindows');
    }

    disable() {
        if (this._dbus) {
            this._dbus.flush();
            this._dbus.unexport();
            this._dbus = null;
        }
    }

    Version() {
        return String(this.metadata.version ?? 1);
    }

    List() {
        const tracker = Shell.WindowTracker.get_default();
        return JSON.stringify(userWindows().map(w => {
            const app = tracker.get_window_app(w);
            const ws = w.get_workspace();
            return {
                id: String(w.get_id()),
                title: w.get_title() || '',
                wm_class: w.get_wm_class() || '',
                app: app ? app.get_name() : '',
                app_id: app ? (app.get_id() || '') : '',
                pid: w.get_pid(),
                focus: w.has_focus(),
                minimized: w.minimized,
                user_time: w.get_user_time(),
                workspace: ws ? ws.index() : -1,
            };
        }));
    }

    Close(idsJson) {
        let ids = [];
        try {
            ids = JSON.parse(idsJson);
        } catch (e) {
            return JSON.stringify([{error: `bad json: ${e}`}]);
        }
        const now = global.get_current_time();
        return JSON.stringify(ids.map(id => {
            const w = findWindow(id);
            if (!w)
                return {id: String(id), ok: false, error: 'not found'};
            if (!w.can_close())
                return {id: String(id), ok: false, error: 'window cannot be closed'};
            w.delete(now);
            return {id: String(id), ok: true};
        }));
    }

    Activate(id) {
        const w = findWindow(id);
        if (!w)
            return false;
        Main.activateWindow(w);
        return true;
    }

    Minimize(id) {
        const w = findWindow(id);
        if (!w || !w.can_minimize())
            return false;
        w.minimize();
        return true;
    }
}
