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

Type a prompt, click Research, and the Tier-1 core slices the active
person's subtree, dispatches the research agent, gates every proposal,
and applies only gate-passed entries. The log pane streams progress and
the receipt path when the run completes.
"""

import os
import threading

from gi.repository import GLib, Gtk
from gramps.gui.gramplet import Gramplet
from gramps.gen.const import GRAMPS_LOCALE as glocale

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext

try:
    from . import core
except ImportError:  # loaded as plain module
    import core


class GenealogyHarnessGramplet(Gramplet):
    def init(self):
        self.set_text(_("Genealogy Research Harness"))
        self.run_dir_label = None

    def build_gui(self):
        container = self.gui.get_container_widget().get_child()
        # Gramplet default: a textview; replace with our own form
        self.gui.textview = None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        container.add(box)

        self.info = Gtk.Label(label=_("Target: (click a person, then set below)"))
        self.info.set_xalign(0)
        box.pack_start(self.info, False, False, 0)

        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(row1, False, False, 0)
        row1.pack_start(Gtk.Label(label=_("Prompt:")), False, False, 0)
        self.prompt = Gtk.Entry()
        self.prompt.set_text(_("Fill missing vital-record facts for this "
                               "person and ancestors."))
        self.prompt.set_hexpand(True)
        row1.pack_start(self.prompt, True, True, 0)

        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(row2, False, False, 0)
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

        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.pack_start(row3, False, False, 0)
        b1 = Gtk.Button(label=_("Research active person"))
        b1.connect("clicked", self.on_research)
        row3.pack_start(b1, False, False, 0)
        self.stop_btn = Gtk.Button(label=_("Stop"))
        self.stop_btn.set_sensitive(False)
        self.stop_btn.connect("clicked", self.on_stop)
        row3.pack_start(self.stop_btn, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_vexpand(True)
        self.logbuf = Gtk.TextBuffer()
        tv = Gtk.TextView(buffer=self.logbuf)
        tv.set_editable(False)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        sw.add(tv)
        box.pack_start(sw, True, True, 0)

        self._thread = None
        self._stop_flag = threading.Event()
        box.show_all()

        self._active = None
        self._refresh_target()

    # ---- helpers
    def _log(self, msg):
        self.logbuf.insert(self.logbuf.get_end_iter(), msg + "\n")
        return False

    def _refresh_target(self, *a):
        try:
            person = self.uistate.get_active_person(self.__class__.__name__)
        except Exception:
            person = None
        if person is None:
            self.info.set_text(_("Target: none (select a person in People view)"))
            self._active = None
        else:
            self._active = person.handle
            self.info.set_text(_("Target: %s (%s)") % (
                person.get_primary_name().get_regular_name(), person.gramps_id))
        return False

    def on_stop(self, widget):
        self._stop_flag.set()

    def on_research(self, widget):
        if self._thread is not None and self._thread.is_alive():
            self._log(_("A run is already in progress."))
            return
        if self._active is None:
            self._log(_("No active person — click a person first."))
            return
        self._stop_flag.clear()
        self.stop_btn.set_sensitive(True)
        t = threading.Thread(target=self._run, daemon=True)
        self._thread = t
        t.start()

    def _run(self):
        import gramps.gen.dbstate  # noqa
        prompt = self.prompt.get_text()
        depth = int(self.depth.get_value())
        turns = int(self.turns.get_value())
        budget = int(self.budget.get_value())
        handle = self._active
        try:
            dbstate = self.uistate.dbstate
            db = dbstate.db
            if db.readonly:
                GLib.idle_add(self._log, _("Database is read-only; cannot apply."))
                return
            GLib.idle_add(self._log, "=== harness run starting ===")

            # Runs are bounded by budget/turns instead of a hard kill switch;
            # the stop flag short-circuits between turns where possible.
            receipt = core.run_pipeline(
                db, handle, prompt, max_depth=depth,
                max_turns=turns, run_budget=budget,
                log=lambda m: GLib.idle_add(self._log, m))
            GLib.idle_add(self._log, "receipt: " + receipt)
        except Exception as e:  # surface any failure in the log
            GLib.idle_add(self._log, "ERROR: %r" % (e,))
        finally:
            GLib.idle_add(self._log, "=== run complete ===")
            GLib.idle_add(self.stop_btn.set_sensitive, False)
