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

"""Match common spelling variants in Irish surnames."""

# -------------------------------------------------------------------------
# Standard Python modules
# -------------------------------------------------------------------------
from unicodedata import normalize

# -------------------------------------------------------------------------
# Gramps modules
# -------------------------------------------------------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.db import Database
from gramps.gen.filters.rules import Rule
from gramps.gen.lib import Person

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


# Fold the five vowels with a fada, leaving other diacritics intact.
_SPELLINGS = str.maketrans("áéíóú", "aeiou", "'’‘ʼ")


def surname_key(text: str) -> str:
    """Compare spellings without removing prefixes or translating names."""
    folded = normalize("NFC", text.casefold()).translate(_SPELLINGS)
    key = "".join(folded.split())
    if key.startswith("mac"):
        return "mc" + key[3:]
    return key


# -------------------------------------------------------------------------
# HasIrishSurname
# -------------------------------------------------------------------------
class HasIrishSurname(Rule):
    """Match one complete surname in any of a person's recorded names."""

    labels = [_("Surname:")]
    name = _("People with an Irish surname matching <surname>")
    description = _(
        "Compare each surname, including prefixes and alternative names. "
        "Ignore case, spaces, apostrophes and fadas, and treat Mc and Mac alike."
    )
    category = _("General filters")

    def prepare(self, db: Database, user) -> None:
        self.key = surname_key(self.list[0])

    def apply_to_one(self, db: Database, person: Person) -> bool:
        if not self.key:
            return False
        for name in [person.get_primary_name(), *person.get_alternate_names()]:
            for surname in name.get_surname_list():
                full = surname.get_prefix() + surname.get_surname()
                if surname_key(full) == self.key:
                    return True
        return False
