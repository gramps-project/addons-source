#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026    Omar Sarhan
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
"""Look up the selected place in a local Townlands.ie download."""

# -------------------------------------------------------------------------
# Python modules
# -------------------------------------------------------------------------
import csv
import zipfile
import zlib

# -------------------------------------------------------------------------
# GTK modules
# -------------------------------------------------------------------------
from gi.repository import Gtk

# -------------------------------------------------------------------------
# Gramps modules
# -------------------------------------------------------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.plug import Gramplet
from gramps.gui.display import display_url

from townland_index import Townland, TownlandIndex

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


class IrishTownlands(Gramplet):
    """Show every possible match without editing the selected place."""

    def init(self):
        self.filename = None
        self.index = None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        controls = Gtk.Box(spacing=4)
        download = Gtk.LinkButton.new_with_label(
            "https://www.townlands.ie/en/page/download/", _("Townlands.ie downloads")
        )
        controls.pack_start(download, False, False, 0)
        self.chooser = Gtk.FileChooserButton.new(
            _("Choose the townlands no-geom CSV or ZIP"), Gtk.FileChooserAction.OPEN
        )
        self.chooser.set_local_only(True)
        self.chooser.connect("file-set", self._file_selected)
        controls.pack_start(self.chooser, True, True, 0)
        box.pack_start(controls, False, False, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        box.pack_start(self.status, False, False, 0)
        self.rows = Gtk.ListStore(*([str] * len(Townland._fields)))
        view = Gtk.TreeView(model=self.rows)
        for column, title in enumerate(
            (
                _("Townland"),
                _("County"),
                _("Civil parish"),
                _("Barony"),
                _("Electoral division"),
                _("Latitude"),
                _("Longitude"),
            )
        ):
            header = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=column)
            header.set_resizable(True)
            header.set_sort_column_id(column)
            view.append_column(header)
        view.connect("row-activated", self._open_townland)
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        box.pack_start(scroll, True, True, 0)
        credit = Gtk.LinkButton.new_with_label(
            "https://www.openstreetmap.org/copyright", _("© OpenStreetMap contributors")
        )
        box.pack_start(credit, False, False, 0)

        container = self.gui.get_container_widget()
        container.remove(self.gui.textview)
        container.add(box)
        box.show_all()

    def db_changed(self):
        self.connect_signal("Place", self.update)
        self.connect(self.dbstate.db, "place-update", self.update)
        self.connect(self.dbstate.db, "place-delete", self.update)

    def on_load(self):
        if self.gui.data:
            self.filename = self.gui.data[0]
            self.chooser.set_filename(self.filename)

    def on_save(self):
        self.gui.data = [self.filename] if self.filename else []

    def _file_selected(self, chooser):
        self.filename = chooser.get_filename()
        self.index = None
        self.update()

    def _open_townland(self, view, path, column):
        url = self.rows[path][-1]
        if url:
            display_url(url)

    def main(self):
        self.rows.clear()
        if not self.filename:
            self.status.set_text(
                _("Choose the Townlands no-geom CSV or its ZIP from Townlands.ie.")
            )
            return
        if not self.dbstate.is_open() or not self.get_active("Place"):
            self.status.set_text(_("Select a place to look up its names."))
            return
        if self.index is None:
            index = TownlandIndex()
            try:
                for count in index.load(self.filename):
                    self.status.set_text(_("Reading townlands… %d") % count)
                    yield True
            except (
                EOFError,
                OSError,
                ValueError,
                csv.Error,
                zipfile.BadZipFile,
                zlib.error,
                RuntimeError,
            ) as error:
                self.status.set_text(
                    _(
                        "Cannot read the townlands file. Choose a no-geom CSV or ZIP.\n%s"
                    )
                    % error
                )
                return
            self.index = index

        place = self.get_active_object("Place")
        if not place:
            self.status.set_text(_("Select a place to look up its names."))
            return
        matches = self.index.lookup(name.get_value() for name in place.get_all_names())
        for match in matches:
            self.rows.append(match)
        if matches:
            self.status.set_text(
                _(
                    "Matches for the selected place: %d. Double-click a row to open Townlands.ie."
                )
                % len(matches)
            )
        else:
            self.status.set_text(
                _("No townland matched the selected place or its alternative names.")
            )
