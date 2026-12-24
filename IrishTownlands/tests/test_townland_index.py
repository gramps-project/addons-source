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
"""Exercise local lookups with small synthetic Townlands.ie files."""

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

from townland_index import TownlandIndex

HEADER = (
    "NAME_TAG,NAME_GA,NAME_EN,ALT_NAME,ALT_NAME_G,CO_NAME,CP_NAME,"
    "ED_NAME,BAR_NAME,T_IE_URL,LATITUDE,LONGITUDE\n"
)
ROWS = (
    "Ballymore,An Baile Mór,Ballymore,Old Town;Other Name,,Galway,West,"
    "First,District,http://www.townlands.ie/galway/west/ballymore,53.1,-8.4\n"
    "Ballymore,An Baile Mór,,,Mór Bhaile,Galway,East,Second,District,"
    "https://www.townlands.ie/galway/east/ballymore,53.2,-8.5\n"
)


class TestTownlandIndex(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "townlands-no-geom.csv"
        self.index = TownlandIndex()

    def load(self, text):
        self.path.write_text(text, encoding="utf-8-sig")
        return list(self.index.load(self.path))

    def test_same_county_keeps_both_parishes(self):
        self.load(HEADER + ROWS)
        results = self.index.lookup(
            ["BALLYMORE", "  an  baile mo\u0301r ", "Other Name"]
        )
        self.assertEqual([row.civil_parish for row in results], ["East", "West"])
        self.assertEqual(results[0].electoral_division, "Second")
        self.assertEqual(results[0].barony, "District")
        self.assertEqual(results[0].name, "Ballymore / An Baile Mór")
        self.assertEqual(results[1].latitude, "53.1")
        self.assertEqual(results[1].longitude, "-8.4")
        self.assertEqual(
            results[1].url, "https://www.townlands.ie/galway/west/ballymore"
        )

    def test_aliases_and_complete_names(self):
        self.load(HEADER + ROWS)
        self.assertEqual(self.index.lookup(["other name"])[0].civil_parish, "West")
        self.assertEqual(self.index.lookup(["Mor Bhaile"])[0].civil_parish, "East")
        self.assertEqual(self.index.lookup([" ", "Bally", "Galway"]), [])

    def test_download_encoding_and_valid_irish(self):
        damaged = "An Baile Mór".encode("utf-8").decode("latin-1")
        self.load(HEADER + ROWS.replace("An Baile Mór", damaged, 1))
        results = self.index.lookup(["An Baile Mor"])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].name, results[1].name)
        self.assertIn("Mór", results[1].name)

    def test_zip_is_read_in_place(self):
        path = self.path.with_suffix(".zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(self.path.name, HEADER + ROWS)
        list(self.index.load(path))
        self.assertFalse(self.path.exists())
        self.assertEqual(len(self.index.lookup(["Ballymore"])), 2)

    def test_unrelated_zip(self):
        path = self.path.with_suffix(".zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("counties-no-geom.csv", HEADER + ROWS)
        with self.assertRaises(ValueError):
            list(self.index.load(path))

    def test_invalid_csv(self):
        for text in ("", "NAME_TAG\nBallymore\n", HEADER, HEADER + "Ballymore\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.load(text)

    def test_external_links_are_ignored(self):
        self.load(
            HEADER + ROWS.replace("www.townlands.ie", "www.townlands.ie.example.org")
        )
        self.assertTrue(all(not row.url for row in self.index.lookup(["Ballymore"])))

    def test_index_published_after_last_batch(self):
        self.path.write_text(HEADER + ROWS * 501, encoding="utf-8")
        batches = self.index.load(self.path)
        self.assertEqual(next(batches), 1000)
        self.assertEqual(self.index.lookup(["Ballymore"]), [])
        list(batches)
        self.assertEqual(len(self.index.lookup(["Ballymore"])), 2)
