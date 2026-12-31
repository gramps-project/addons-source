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

"""The FamilySearch sync status of a person stays in its own tree."""

from __future__ import annotations

import unittest

from const import MODE_BIDIRECTIONAL, MODE_RESET_TO_LOCAL, MODE_RESET_TO_REMOTE
from session import State

from .scenario import (
    DEFAULT_URL,
    DEFAULT_USERNAME,
    T0,
    T2,
    T3,
    SyncScenario,
)

LOCAL = "LOCL-111"
REMOTE = "REMO-222"


def set_fsid(db, gramps_id: str, fsid: str) -> None:
    """Record a FamilySearch status, as a FamilySearch refresh does."""
    person = db.get_person_from_gramps_id(gramps_id)
    db.set_familysearch_person_status(person.handle, {"fsid": fsid})


def get_fsid(db, gramps_id: str) -> str | None:
    """Return the FamilySearch ID in the status of a person."""
    person = db.get_person_from_gramps_id(gramps_id)
    return db.get_familysearch_person_status(person.handle).get("fsid")


class FamilySearchSyncTest(unittest.TestCase):
    """Syncing people that carry a FamilySearch status."""

    def make_scenario(self) -> SyncScenario:
        """Return a shared scenario whose person has a status on each side."""
        scenario = SyncScenario()
        self.addCleanup(scenario.close)
        scenario.seed_person("I0001", surname="Doe", changed_at=T0)
        scenario.seed_person("I0002", surname="Roe", changed_at=T0)
        scenario.share()
        set_fsid(scenario.db1, "I0001", LOCAL)
        set_fsid(scenario.remote.db, "I0001", REMOTE)
        return scenario

    def assert_statuses_kept(self, scenario: SyncScenario) -> None:
        self.assertEqual(get_fsid(scenario.db1, "I0001"), LOCAL)
        self.assertEqual(get_fsid(scenario.remote.db, "I0001"), REMOTE)

    def test_remote_edit(self) -> None:
        scenario = self.make_scenario()
        scenario.remote.edit_person("I0001", surname="Mueller", changed_at=T2)
        scenario.run()
        self.assertEqual(scenario.local.surname("I0001"), "Mueller")
        self.assert_statuses_kept(scenario)

    def test_local_edit(self) -> None:
        scenario = self.make_scenario()
        scenario.local.edit_person("I0001", surname="Müller", changed_at=T2)
        scenario.run()
        self.assertEqual(scenario.remote.surname("I0001"), "Müller")
        self.assert_statuses_kept(scenario)

    def test_conflict(self) -> None:
        scenario = self.make_scenario()
        scenario.local.edit_person("I0001", surname="Müller", changed_at=T2)
        scenario.remote.edit_person("I0001", surname="Mueller", changed_at=T3)
        scenario.run()
        self.assertEqual(scenario.local.surname("I0001"), "Mueller")
        self.assert_statuses_kept(scenario)

    def test_reset_modes(self) -> None:
        for mode in (MODE_RESET_TO_LOCAL, MODE_RESET_TO_REMOTE):
            with self.subTest(mode=mode):
                scenario = self.make_scenario()
                scenario.local.edit_person("I0001", surname="Müller", changed_at=T2)
                scenario.run(mode=mode)
                self.assertEqual(
                    scenario.local.surname("I0001"), scenario.remote.surname("I0001")
                )
                self.assert_statuses_kept(scenario)

    def test_added_people_arrive_without_a_status(self) -> None:
        scenario = self.make_scenario()
        scenario.local.add_person("I9001", changed_at=T2)
        set_fsid(scenario.db1, "I9001", LOCAL)
        scenario.remote.add_person("I9002", changed_at=T2)
        set_fsid(scenario.remote.db, "I9002", REMOTE)
        scenario.run()
        self.assertEqual(get_fsid(scenario.db1, "I9001"), LOCAL)
        self.assertIsNone(get_fsid(scenario.remote.db, "I9001"))
        self.assertIsNone(get_fsid(scenario.db1, "I9002"))
        self.assertEqual(get_fsid(scenario.remote.db, "I9002"), REMOTE)

    def test_refresh_during_the_review(self) -> None:
        scenario = self.make_scenario()
        scenario.remote.edit_person("I0001", surname="Mueller", changed_at=T2)
        session = scenario.make_session()
        session.submit_credentials(DEFAULT_URL, DEFAULT_USERNAME, "secret", True)
        self.assertIs(session.state, State.REVIEW)
        set_fsid(scenario.db1, "I0001", "NEWR-333")
        session.confirm(MODE_BIDIRECTIONAL)
        self.assertIs(session.state, State.DONE)
        self.assertEqual(scenario.local.surname("I0001"), "Mueller")
        self.assertEqual(get_fsid(scenario.db1, "I0001"), "NEWR-333")


if __name__ == "__main__":
    unittest.main()
