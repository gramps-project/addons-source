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

"""Tests for the Irish surname filter."""

# -------------------------------------------------------------------------
# Standard Python modules
# -------------------------------------------------------------------------
import os
import sys
import unittest

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

# -------------------------------------------------------------------------
# Gramps modules
# -------------------------------------------------------------------------
from gramps.gen.lib import Name, Person, Surname

from irishsurname import HasIrishSurname


def surname(text, prefix=""):
    result = Surname()
    result.set_surname(text)
    result.set_prefix(prefix)
    return result


class TestIrishSurname(unittest.TestCase):
    def setUp(self):
        self.person = Person()
        self.person.get_primary_name().add_surname(surname("Brien", "O'"))

    def matches(self, query):
        rule = HasIrishSurname([query])
        rule.requestprepare(None, None)
        return rule.apply_to_one(None, self.person)

    def test_prefix_and_apostrophe_variants(self):
        for query in ("OBrien", "o’brien", "OʼBrien", "O Brien", "O'Brien"):
            with self.subTest(query=query):
                self.assertTrue(self.matches(query))

    def test_alternate_name_and_decomposed_fada(self):
        alternate = Name()
        alternate.add_surname(surname("Bhriain", "Ní"))
        self.person.add_alternate_name(alternate)
        before = self.person.serialize()
        for query in ("Ni Bhriain", "Ní Bhriain", "NI\u0301 BHRIAIN"):
            self.assertTrue(self.matches(query))
        self.assertEqual(self.person.serialize(), before)

    def test_each_surname_is_matched_separately(self):
        self.person.get_primary_name().add_surname(surname("Carthy", "Mac"))
        self.assertTrue(self.matches("McCarthy"))
        self.assertTrue(self.matches("O'Brien"))
        self.assertFalse(self.matches("Brien MacCarthy"))

    def test_whole_surname_without_assuming_translation(self):
        self.person.get_primary_name().set_first_name("Murphy")
        for query in ("", " ’ ", "Brien", "O'Bri", "Ó Briain", "Murphy"):
            with self.subTest(query=query):
                self.assertFalse(self.matches(query))

    def test_missing_surname(self):
        self.person = Person()
        self.assertFalse(self.matches("O'Brien"))
