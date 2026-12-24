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
"""Read the Townlands.ie no-geometry download without extracting the ZIP."""

# -------------------------------------------------------------------------
# Python modules
# -------------------------------------------------------------------------
import csv
import io
import unicodedata
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from typing import NamedTuple

_NAME_FIELDS = ("NAME_TAG", "NAME_EN", "NAME_GA", "ALT_NAME", "ALT_NAME_G")
_REQUIRED = {"NAME_TAG", "CO_NAME", "CP_NAME", "BAR_NAME", "ED_NAME"}
_FOLD = str.maketrans("áéíóú’‘ʼ", "aeiou'''")


class Townland(NamedTuple):
    """One result, in the order used by the Places view."""

    name: str
    county: str
    civil_parish: str
    barony: str
    electoral_division: str
    latitude: str
    longitude: str
    url: str


def _key(name):
    """Match complete names, including canonically equivalent Irish text."""
    text = unicodedata.normalize("NFC", name.casefold()).translate(_FOLD)
    return " ".join(text.split())


def _text(value):
    """Some downloads contain UTF-8 bytes interpreted as Latin-1."""
    text = (value or "").strip()
    if "Ã" in text or "â" in text or "Â" in text:
        try:
            return text.encode("latin-1").decode("utf-8")
        except UnicodeError:
            pass
    return text


def _townland_url(url):
    """Only offer links to the source site, even for a user-supplied CSV."""
    for prefix in ("http://www.townlands.ie/", "https://www.townlands.ie/"):
        if url.startswith(prefix):
            return "https://www.townlands.ie/" + url[len(prefix) :]
    return ""


@contextmanager
def _open_csv(filename):
    if zipfile.is_zipfile(filename):
        with zipfile.ZipFile(filename) as archive:
            try:
                entry = archive.getinfo("townlands-no-geom.csv")
            except KeyError as exc:
                raise ValueError("Missing townlands-no-geom.csv") from exc
            with archive.open(entry) as stream:
                with io.TextIOWrapper(stream, encoding="utf-8-sig", newline="") as text:
                    yield text
    else:
        with open(filename, encoding="utf-8-sig", newline="") as text:
            yield text


class TownlandIndex:
    """Index all aliases and retain distinct places even within one county."""

    def __init__(self):
        self._by_name = defaultdict(list)

    def load(self, filename):
        """Yield progress periodically so the Gramplet can process UI events."""
        by_name = defaultdict(list)
        with _open_csv(filename) as stream:
            rows = csv.DictReader(stream)
            if not _REQUIRED.issubset(rows.fieldnames or ()):
                raise ValueError("Missing townland columns")
            for number, row in enumerate(rows, start=1):
                if number % 1000 == 0:
                    yield number
                if not (row["NAME_TAG"] or "").strip() or any(
                    row[key] is None for key in _REQUIRED
                ):
                    raise ValueError("Incomplete townland record")
                names = [_text(row.get(field)) for field in _NAME_FIELDS]
                townland = Townland(
                    " / ".join(dict.fromkeys(name for name in names[:3] if name)),
                    _text(row["CO_NAME"]),
                    _text(row["CP_NAME"]),
                    _text(row["BAR_NAME"]),
                    _text(row["ED_NAME"]),
                    _text(row.get("LATITUDE")),
                    _text(row.get("LONGITUDE")),
                    _townland_url(_text(row.get("T_IE_URL"))),
                )
                keys = {_key(part) for name in names for part in name.split(";")}
                for key in keys - {""}:
                    by_name[key].append(townland)
        if not by_name:
            raise ValueError("Empty townland file")
        self._by_name = by_name

    def lookup(self, names):
        """Return each candidate once across all the selected place's names."""
        matches = {}
        for name in names:
            for townland in self._by_name.get(_key(name), ()):
                matches[townland] = None
        return sorted(matches, key=lambda row: (row.county, row.civil_parish, row.name))
