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

"""Tests for loading the downloaded remote tree.

The copy must hold the same objects as the server: any difference shows up
in the review as a change made on both sides. Reported on the Gramps forum
(https://gramps.discourse.group/t/gramps-web-sync-strange-behaviour/10349):
with note IDs like ``N00850`` and the note ID format in the preferences left
at ``N%04d``, importing the XML export renamed every note to ``N0850``, and
the sync offered to merge 1771 unchanged notes.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from const import C_UPD_BOTH
from gramps.cli.user import User
from gramps.gen.config import config
from gramps.gen.db import DbTxn
from gramps.gen.db.utils import make_database
from gramps.gen.lib import Note, NoteType
from gramps.plugins.export.exportxml import export_data
from remotetree import load_tree
from session import State

from .fakes import export_json_lines
from .scenario import T0, SyncScenario

#: Text as pasted from a web page, with Windows line endings and a tab.
TEXT = "https://example.org/record\r\n\r\nBorn:\t20 November 1869"


def add_note(db, gramps_id: str, text: str = TEXT, changed_at: float = T0) -> str:
    """Add a note to ``db`` and return its handle."""
    note = Note(text)
    note.set_gramps_id(gramps_id)
    note.set_type(NoteType.CITATION)
    with DbTxn("add note", db) as trans:
        db.add_note(note, trans)
    # add_note stamps the current time; set the one the test wants
    with DbTxn("set change", db) as trans:
        db.commit_note(note, trans, changed_at)
    return note.handle


class PreferencesMixin:
    """Sets the note ID format in the preferences for one test."""

    def use_note_id_format(self, id_format: str) -> None:
        previous = config.get("preferences.nprefix")
        config.set("preferences.nprefix", id_format)
        self.addCleanup(config.set, "preferences.nprefix", previous)


class LoadTreeTest(PreferencesMixin, unittest.TestCase):
    """:func:`remotetree.load_tree`."""

    def setUp(self) -> None:
        self.use_note_id_format("N%04d")
        self.tmpdir = tempfile.mkdtemp(prefix="remotetree_")
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.source = make_database("sqlite")
        self.source.load(":memory:")
        self.addCleanup(self.source.close)
        self.handle = add_note(self.source, "N00850")

    def load(self, path: str):
        db = load_tree(Path(path), User(auto_accept=True, quiet=True))
        self.addCleanup(db.close)
        return db.get_note_from_handle(self.handle)

    def test_json_lines_keep_every_object_exactly(self) -> None:
        path = os.path.join(self.tmpdir, "tree.jsonl")
        export_json_lines(self.source, path)
        note = self.load(path)
        self.assertEqual(note.gramps_id, "N00850")
        self.assertEqual(note.get(), TEXT)
        self.assertEqual(note.change, T0)
        self.assertEqual(
            note.serialize(),
            self.source.get_note_from_handle(self.handle).serialize(),
        )

    def test_gramps_xml_keeps_the_ids(self) -> None:
        path = os.path.join(self.tmpdir, "tree.gramps")
        self.assertTrue(export_data(self.source, path, User(quiet=True)))
        note = self.load(path)
        self.assertEqual(note.gramps_id, "N00850")
        self.assertEqual(note.change, T0)

    def test_an_unreadable_file_raises(self) -> None:
        path = os.path.join(self.tmpdir, "tree.jsonl")
        Path(path).write_text("not json\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_tree(Path(path), User(quiet=True))


class UnchangedNotesTest(PreferencesMixin, unittest.TestCase):
    """Notes no one changed are not reported, whatever the ID preferences."""

    def make_scenario(self) -> SyncScenario:
        self.use_note_id_format("N%04d")
        scenario = SyncScenario()
        self.addCleanup(scenario.close)
        scenario.seed_person("I0001", surname="Doe", changed_at=T0)
        add_note(scenario.db1, "N00850")
        add_note(scenario.db1, "N2725", text="A note with a short ID")
        scenario.share()
        return scenario

    def test_downloaded_as_json_lines(self) -> None:
        scenario = self.make_scenario()
        result = scenario.run()
        self.assertEqual(result.session.changes, [])
        self.assertIs(result.final_state, State.DONE)

    def test_downloaded_as_gramps_xml(self) -> None:
        scenario = self.make_scenario()
        scenario.server.json_export = False
        result = scenario.run()
        # XML loses carriage returns, so the text may differ; the IDs may not
        self.assertNotIn("N0850", result.change_ids(C_UPD_BOTH))
        for _kind, _handle, _class, obj1, obj2 in result.session.changes:
            self.assertEqual(obj1.gramps_id, obj2.gramps_id)


if __name__ == "__main__":
    unittest.main()
