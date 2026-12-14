# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       David Straub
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

"""Load the downloaded copy of the remote tree into an in-memory database."""

from __future__ import annotations

# -------------------------------------------------------------------------
#
# Standard Python modules
#
# -------------------------------------------------------------------------
from pathlib import Path

# -------------------------------------------------------------------------
#
# Gramps modules
#
# -------------------------------------------------------------------------
from const import JSON_EXTENSION
from gramps.gen.db import DbTxn
from gramps.gen.db.utils import import_from_filename, make_database
from gramps.gen.lib.json_utils import string_to_object
from gramps.gen.user import User

#: ID formats for importing XML. Without a zero-padded width they match no
#: imported ID, so the importer keeps every ID as it is instead of rewriting it
#: into the format set in the user's preferences.
_VERBATIM_ID_FORMATS = ("I%d", "O%d", "F%d", "S%d", "C%d", "P%d", "E%d", "R%d", "N%d")


def load_tree(path: Path, user: User):
    """Load a downloaded export into a new in-memory database.

    :param path: A JSON Lines (``.jsonl``) or Gramps XML (``.gramps``) file.
    :param user: Reports the progress of an XML import.
    :returns: The database.
    :raises ValueError: If the file cannot be read.
    """
    db = make_database("sqlite")
    db.load(":memory:")
    try:
        if path.suffix == f".{JSON_EXTENSION}":
            _load_json_lines(db, path)
        else:
            _load_xml(db, path, user)
    except BaseException:
        db.close()
        raise
    return db


def _load_json_lines(db, path: Path) -> None:
    """Store each object of a JSON Lines export unchanged, change time included."""
    with DbTxn("Gramps Web Sync", db, batch=True) as trans:
        with open(path, encoding="utf-8") as file:
            for number, line in enumerate(file, start=1):
                if not line.strip():
                    continue
                obj = string_to_object(line)
                commit = db.method("commit_%s", obj.__class__.__name__)
                if commit is None:
                    raise ValueError(
                        f"line {number}: unexpected {obj.__class__.__name__}"
                    )
                commit(obj, trans, obj.change)


def _load_xml(db, path: Path, user: User) -> None:
    """Import a Gramps XML export, keeping its Gramps IDs."""
    db.set_feature("skip-import-additions", True)
    db.set_prefixes(*_VERBATIM_ID_FORMATS)
    if not import_from_filename(db, str(path), user):
        raise ValueError("the Gramps XML import failed")
