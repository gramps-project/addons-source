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
"""Check the Irish search templates without contacting any archive."""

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

from gramps.gen.dbstate import DbState
from gramps.gen.lib import Person, Surname

from constants import DEFAULT_ENABLED_FILES, URL_SAFE_CHARS
from entity_data_builder import EntityDataBuilder
from model_row_generator import ModelRowGenerator
from url_formatter import UrlFormatter
from website_loader import WebsiteLoader


class TestIrishLinks(unittest.TestCase):
    def setUp(self):
        config = Mock()
        config.get_list.return_value = ["ie-links.csv"]
        with patch(
            "website_loader.USER_DATA_CSV_DIR", os.path.join(ADDON_DIR, "missing")
        ):
            links = WebsiteLoader.load_websites(config)
        self.patterns = {
            (link.nav_type, link.title): link.url_pattern
            for link in links
            if link.country_code == "IE" and link.is_enabled == "1"
        }
        self.generator = ModelRowGenerator(Mock())

    def link(self, view, title, **values):
        pattern = self.patterns[view, title]
        url = self.generator.safe_percent_format(pattern, values)
        # WebSearch quotes the assembled URL when the link is opened.
        return urlsplit(quote(url, safe=URL_SAFE_CHARS))

    def test_opt_in(self):
        self.assertNotIn("ie-links.csv", DEFAULT_ENABLED_FILES)
        self.assertIn(("People", "IrishGenealogy.ie"), self.patterns)
        self.assertIn(("Places", "Catholic Parish Registers"), self.patterns)

    def test_separate_prefix_preserves_original_name(self):
        builder = EntityDataBuilder(DbState(), Mock())
        person = Person()
        surname = Surname()
        surname.set_prefix("O’")
        surname.set_surname("Brien")
        person.get_primary_name().add_surname(surname)
        values, _ = builder.get_person_data(person)
        self.assertEqual(values["surname"], "O’ Brien")
        self.assertEqual(values["surname_joined"], "O'Brien")
        url = self.link("People", "1911 census of Ireland", **values)
        self.assertEqual(parse_qs(url.fragment)["surname__icontains"], ["O'Brien"])

    def test_surname_joined_only_removes_spaces_after_apostrophes(self):
        builder = EntityDataBuilder(DbState(), Mock())
        for prefix, name, expected in (
            ("D’", "Angelo", "D'Angelo"),
            ("L'", "Huillier", "L'Huillier"),
            ("Ní", "Bhriain", "Ní Bhriain"),
            ("van der", "Berg", "van der Berg"),
        ):
            with self.subTest(prefix=prefix):
                person = Person()
                surname = Surname()
                surname.set_prefix(prefix)
                surname.set_surname(name)
                person.get_primary_name().add_surname(surname)
                values, _ = builder.get_person_data(person)
                self.assertEqual(values["surname"], f"{prefix} {name}")
                self.assertEqual(values["surname_joined"], expected)

    def test_short_urls_hide_fragment_search_terms(self):
        formatter = UrlFormatter(Mock())
        self.assertEqual(
            formatter.remove_url_query_params("example.org/#name=Bríd"), "example.org/"
        )

    def test_census_searches(self):
        for year in ("1901", "1911", "1926"):
            with self.subTest(year=year):
                title = year + " census of Ireland"
                surname = "O'Brien & Ní #1"
                url = self.link("People", title, surname_joined=surname, given="Áine")
                self.assertEqual(url.hostname, "nationalarchives.ie")
                self.assertFalse(url.query)
                params = parse_qs(url.fragment)
                self.assertEqual(params["surname__icontains"], [surname])
                if year == "1926":
                    self.assertIn("/search-the-1926-census/", url.path)
                    self.assertEqual(params["first_name__icontains"], ["Áine"])
                    self.assertNotIn("census_year", params)
                else:
                    self.assertIn("/search-the-census/", url.path)
                    self.assertEqual(params["census_year"], [year])
                    self.assertEqual(params["firstname__icontains"], ["Áine"])
                url = self.link("Places", title, place="Dún Chaoin")
                self.assertEqual(
                    parse_qs(url.fragment)["townland__icontains"], ["Dún Chaoin"]
                )

    def test_query_values(self):
        title = "Griffith's Valuation"
        person = self.link("People", title, surname_joined="O'Neill", given="Seán")
        self.assertEqual(
            parse_qs(person.query), {"surname": ["O'Neill"], "firstname": ["Seán"]}
        )
        for site, key in [(title, "q"), ("Logainm", "txt")]:
            place = "A+B & C #4 %20"
            url = self.link("Places", site, place=place)
            self.assertEqual(parse_qs(url.query), {key: [place]})

    def test_preescaped_template_and_literal_percent(self):
        url = self.generator.safe_percent_format(
            "https://example.org/?path=a%2Fb&q=%(place)s#records",
            {"place": "A%2FB+C"},
        )
        opened = urlsplit(quote(url, safe=URL_SAFE_CHARS))
        self.assertEqual(opened.fragment, "records")
        self.assertEqual(parse_qs(opened.query), {"path": ["a/b"], "q": ["A%2FB+C"]})

    def test_template_separators_and_missing_values(self):
        url = self.generator.safe_percent_format(
            "https://example.org/?q=%(given)s+%(surname)s&lang=en#results",
            {"given": "Mary Ann"},
        )
        self.assertEqual(
            url, "https://example.org/?q=Mary Ann+%(surname)s&lang=en#results"
        )
