#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       Jericho Whittaker
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
#

"""Genealogy Research Harness gramplet — the GUI front end.

Threading model: the Gramps db is NOT thread-safe (sqlite3 default
check_same_thread), so phases 1 (slice) and 3 (gate/apply) run on the
main thread; only the agent subprocess (phase 2) runs in a worker
thread with no db access.
"""

import threading

from gi.repository import GLib, Gtk
from gramps.gen.plug import Gramplet
from gramps.gen.const import GRAMPS_LOCALE as glocale

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext

try:
    from . import core
except ImportError:  # loaded as plain module by the plugin manager
    import core


class GenealogyHarnessGramplet(Gramplet):
    def init(self):
        # Gramps 6 pattern (see e.g. plugins/gramplet/children.py): build the
        # form here — the framework never calls build_gui() itself — and
        # swap it in for the gramplet's default textview.
        self.gui.WIDGET = self._build_form()
        self.gui.get_container_widget().remove(self.gui.textview)
        self.gui.get_container_widget().add(self.gui.WIDGET)
        self.gui.WIDGET.show()
        self.set_tooltip(_("Two-tier gated AI research harness"))
        self._refresh_target()

    def _build_form(self):
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self.info = Gtk.Label(label=_("Target: none (click a person below)"))
        self.info.set_xalign(0)
        self.info.set_line_wrap(True)
        vbox.pack_start(self.info, False, False, 0)

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row1.pack_start(Gtk.Label(label=_("Prompt:")), False, False, 0)
        self.prompt = Gtk.Entry()
        self.prompt.set_text(_("Fill missing vital-record facts for this "
                               "person and ancestors."))
        self.prompt.set_hexpand(True)
        row1.pack_start(self.prompt, True, True, 0)
        vbox.pack_start(row1, False, False, 0)

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row2.pack_start(Gtk.Label(label=_("Depth:")), False, False, 0)
        adj = Gtk.Adjustment(value=2, lower=1, upper=5, step_increment=1)
        self.depth = Gtk.SpinButton(adjustment=adj)
        row2.pack_start(self.depth, False, False, 0)
        row2.pack_start(Gtk.Label(label=_("Turns:")), False, False, 0)
        adj2 = Gtk.Adjustment(value=60, lower=5, upper=200, step_increment=5)
        self.turns = Gtk.SpinButton(adjustment=adj2)
        row2.pack_start(self.turns, False, False, 0)
        row2.pack_start(Gtk.Label(label=_("Budget(s):")), False, False, 0)
        adj3 = Gtk.Adjustment(value=900, lower=120, upper=3600, step_increment=60)
        self.budget = Gtk.SpinButton(adjustment=adj3)
        row2.pack_start(self.budget, False, False, 0)
        vbox.pack_start(row2, False, False, 0)

        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b1 = Gtk.Button(label=_("Research active person"))
        b1.connect("clicked", self.on_research)
        row3.pack_start(b1, False, False, 0)
        vbox.pack_start(row3, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_vexpand(True)
        sw.set_hexpand(True)
        self.logbuf = Gtk.TextBuffer()
        tv = Gtk.TextView(buffer=self.logbuf)
        tv.set_editable(False)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        sw.add(tv)
        vbox.pack_start(sw, True, True, 0)

        self._thread = None
        self._run_dir = None
        vbox.show_all()
        return vbox

    def db_changed(self):
        self._refresh_target()

    def active_changed(self, handle):
        self._refresh_target(handle)

    # ---- helpers
    def _log(self, msg):
        if not hasattr(self, "logbuf"):  # db_changed can fire before build_gui
            return False
        self.logbuf.insert(self.logbuf.get_end_iter(), msg + "\n")
        return False

    def _refresh_target(self, *a):
        if not hasattr(self, "info"):  # not built yet
            return False
        try:
            handle = self.get_active("Person")
        except Exception:
            handle = None
        if not handle:
            self.info.set_text(_("Target: none (click a person in People view)"))
            return False
        try:
            person = self.dbstate.db.get_person_from_handle(handle)
        except Exception:
            return False
        if person is None:
            self.info.set_text(_("Target: none (click a person in People view)"))
        else:
            self.info.set_text(_("Target: %s (%s)") % (
                person.get_primary_name().get_regular_name(), person.gramps_id))
        return False

    def on_research(self, widget):
        if self._thread is not None and self._thread.is_alive():
            self._log(_("A run is already in progress."))
            return
        handle = self.get_active("Person")
        if not handle:
            self._log(_("No active person — click a person first."))
            return
        try:
            db = self.dbstate.db
        except Exception as e:
            self._log(_("No open database: %r") % (e,))
            return
        if db.readonly:
            self._log(_("Database is read-only; cannot apply."))
            return

        prompt = self.prompt.get_text()
        depth = int(self.depth.get_value())
        turns = int(self.turns.get_value())
        budget = int(self.budget.get_value())

        # phase 1 on the main thread (db access)
        try:
            self._run_dir, dispatch_prompt, target = core.prepare_run(
                db, handle, prompt, depth, log=self._log)
        except Exception as e:
            self._log(_("Slice failed: %r") % (e,))
            return
        self._log(_("Target: %s") % target)

        # phase 2 in a worker thread (subprocess only, no db)
        self._thread = threading.Thread(
            target=self._agent_phase,
            args=(dispatch_prompt, turns, budget, handle, depth),
            daemon=True)
        self._thread.start()

    def _agent_phase(self, dispatch_prompt, turns, budget, handle, depth):
        try:
            parsed, rc = core.execute_run(
                self._run_dir, dispatch_prompt, turns, budget,
                log=lambda m: GLib.idle_add(self._log, m))  # UI updates must be on main thread
            GLib.idle_add(self._finalize_phase, parsed, rc, handle, depth)
        except Exception as e:
            GLib.idle_add(self._log, "ERROR: %r" % (e,))
            GLib.idle_add(self._log, _("=== run failed ==="))

    def _finalize_phase(self, parsed, rc, handle, depth):
        # phase 3 back on the main thread (db access)
        try:
            db = self.dbstate.db
            meta = {"person_handle": handle, "max_depth": depth,
                    "agent_exit": rc}
            receipt = core.finalize_run(db, self._run_dir, parsed, meta,
                                        log=self._log)
            self._log(_("receipt: %s") % receipt)
        except Exception as e:
            self._log("ERROR: %r" % (e,))
        self._log(_("=== run complete ==="))
        return False
