#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026    doner.cloud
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
"""Check the Polish search templates without contacting any archive."""

import os
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, quote, urlsplit

try:
    import gi
except ImportError as err:
    raise unittest.SkipTest("PyGObject not available: %s" % err)

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

from constants import DEFAULT_ENABLED_FILES, URL_SAFE_CHARS
from model_row_generator import ModelRowGenerator
from website_loader import WebsiteLoader

# Where each site expects the values, and the values it gets in these tests.
PERSON = {"surname": "Łęcki & Żak #1", "given": "Józef"}
PLACE = {"place": "Łódź + Góra 100%"}
PEOPLE_SEARCHES = {
    "Index of the Repressed (IPN)": ("search[last_name]", "search[name]"),
    "Volhynia records": ("nazw_szuk", "imie_szuk"),
    "Grobonet": ("nazw", "imie"),
    "Lubelskie Korzenie forum": ("keywords", None),
    "BaSIA": ("lname", None),
    "Poznan Project": ("lastname", None),
}
PLACE_SEARCHES = {
    "Index of the Repressed (IPN)": "search[birth_place]",
    "Volhynia records": "miej_szuk",
    "Where are the records (przodkowie.info.pl)": "q",
    "Catalogue of parish registers (PTG)": "search",
    "Geographical Dictionary (1880-1902)": "find_text",
    "Polona": "searchLike",
    "Wikipedia (Polish)": "search",
}


class TestPolishLinks(unittest.TestCase):
    def setUp(self):
        config = Mock()
        config.get_list.return_value = ["pl-links.csv"]
        with patch(
            "website_loader.USER_DATA_CSV_DIR", os.path.join(ADDON_DIR, "missing")
        ):
            links = WebsiteLoader.load_websites(config)
        self.patterns = {
            (link.nav_type, link.title): link.url_pattern
            for link in links
            if link.country_code == "PL" and link.is_enabled == "1"
        }
        self.generator = ModelRowGenerator(Mock())

    def link(self, view, title, values):
        pattern = self.patterns[view, title]
        url = self.generator.safe_percent_format(pattern, values)
        # WebSearch quotes the assembled URL when the link is opened.
        return urlsplit(quote(url, safe=URL_SAFE_CHARS))

    def test_opt_in(self):
        self.assertNotIn("pl-links.csv", DEFAULT_ENABLED_FILES)
        self.assertIn(("People", "JRI-Poland"), self.patterns)
        self.assertIn(("Places", "JRI-Poland"), self.patterns)

    def test_geneteka_has_every_area_once(self):
        areas = []
        for view, title in self.patterns:
            if title.startswith("Geneteka: "):
                self.assertEqual(view, "People")
                url = self.link(view, title, PERSON)
                self.assertEqual(url.hostname, "geneteka.genealodzy.pl")
                params = parse_qs(url.query)
                self.assertEqual(params["search_lastname"], [PERSON["surname"]])
                self.assertEqual(params["search_name"], [PERSON["given"]])
                areas += params["w"]
        self.assertEqual(len(areas), 21)
        self.assertEqual(len(set(areas)), 21)

    def test_people_searches(self):
        for title, (surname_key, given_key) in PEOPLE_SEARCHES.items():
            with self.subTest(title=title):
                params = parse_qs(self.link("People", title, PERSON).query)
                self.assertEqual(params[surname_key], [PERSON["surname"]])
                if given_key:
                    self.assertEqual(params[given_key], [PERSON["given"]])

    def test_place_searches(self):
        for title, key in PLACE_SEARCHES.items():
            with self.subTest(title=title):
                params = parse_qs(self.link("Places", title, PLACE).query)
                self.assertEqual(params[key], [PLACE["place"]])

    def test_place_in_the_fragment(self):
        url = self.link("Places", "Genealogy in Archives", {"place": "Łask"})
        self.assertFalse(url.query)
        self.assertEqual(parse_qs(url.fragment)["query.city"], ["Łask"])


if __name__ == "__main__":
    unittest.main()
