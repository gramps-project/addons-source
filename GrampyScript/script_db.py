#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026      Doug Blank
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

"""
The `db` a script sees: the same names a Gramps Connect Gramplet has, so
one script runs in both.

db.get_raw_<type>_data(handle) gives a record as stored (its JSON
fields, e.g. person.family_list, family.child_ref_list[0].ref), wrapped
the same way people()/families()/... wrap theirs, so row() shows it as a
record and double-click/right-click work on it. Everything else is the
real Gramps database's own method.

Kept free of GTK imports so it can be tested without a running Gramps.
"""

# Table name, as Gramps' own _get_table_func() takes it -> the lowercase
# name in db.get_raw_<name>_data().
RAW_TABLES = {
    "Person": "person",
    "Family": "family",
    "Event": "event",
    "Place": "place",
    "Repository": "repository",
    "Source": "source",
    "Citation": "citation",
    "Media": "media",
    "Note": "note",
    "Tag": "tag",
}


class ScriptDb:
    """
    Wraps the real Gramps database; `wrap` turns a raw record (a dict of
    its stored fields) into what a script works with.
    """

    def __init__(self, database, wrap):
        self._database = database
        self._wrap = wrap
        for table_name, name in RAW_TABLES.items():
            setattr(
                self,
                "get_raw_%s_data" % name,
                self._make_raw_getter(table_name),
            )

    def _make_raw_getter(self, table_name):
        def get_raw_data(handle):
            if not handle:
                return None
            data = self._database._get_table_func(table_name, "raw_func")(handle)
            if data is None:
                return None
            return self._wrap(dict(data))

        return get_raw_data

    def __getattr__(self, name):
        # Only reached for names not set above: the real database's own.
        return getattr(self._database, name)

    def __dir__(self):
        return sorted(set(dir(self._database)) | set(self.__dict__) - {"_database", "_wrap"})
