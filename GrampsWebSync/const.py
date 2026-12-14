# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2021-2024       David Straub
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


"""Constants for Gramps Web Sync."""

from __future__ import annotations

from gramps.gen.lib.primaryobj import BasicPrimaryObject as GrampsObject


# types
Action = tuple[str, str, str, GrampsObject | None, GrampsObject | None]
Actions = list[Action]


# changed: added, deleteed, updated - local/remote/both
C_ADD_LOC = "added_local"
C_ADD_REM = "added_remote"
C_DEL_LOC = "deleted_local"
C_DEL_REM = "deleted_remote"
C_UPD_LOC = "updated_local"
C_UPD_REM = "updated_remote"
C_UPD_BOTH = "updated_both"

# actions: add, delete, update, merge - local/remote
A_ADD_LOC = "add_local"
A_ADD_REM = "add_remote"
A_DEL_LOC = "del_local"
A_DEL_REM = "del_remote"
A_UPD_LOC = "upd_local"
A_UPD_REM = "upd_remote"
A_MRG_REM = "mrg_remote"


OBJ_LST = [
    "Family",
    "Person",
    "Citation",
    "Event",
    "Media",
    "Note",
    "Place",
    "Repository",
    "Source",
    "Tag",
]

#: Extension of the JSON Lines export: one object per line, as the database
#: stores it. It comes from the JSON addon, which a server may lack.
JSON_EXTENSION = "jsonl"

#: Extension of the Gramps XML export, used if the server has no JSON exporter.
XML_EXTENSION = "gramps"

# sync modes
MODE_BIDIRECTIONAL = 0
MODE_RESET_TO_LOCAL = 1
MODE_RESET_TO_REMOTE = 2

#: The modes offered, in the order they are presented. Display text lives in
#: the view, which is where translation happens.
SYNC_MODES = (MODE_BIDIRECTIONAL, MODE_RESET_TO_LOCAL, MODE_RESET_TO_REMOTE)

#: Modes that discard one side's changes wholesale rather than propagating
#: them. The view warns about these instead of presenting them as equal-weight
#: peers of the default.
DESTRUCTIVE_MODES = frozenset({MODE_RESET_TO_LOCAL, MODE_RESET_TO_REMOTE})

#: The Gramps Web API major version this branch of the addon speaks. Each
#: Gramps release line pairs with one: Gramps 6.0, which this branch targets,
#: pairs with Gramps Web API 3. A server on a later major therefore needs a
#: later *Gramps*, not a later addon -- which is why the two version errors
#: give opposite advice.
#:
#: Stated rather than derived from the minimum below: "the only major we speak
#: is whichever the minimum happens to name" is an assumption that would hold
#: silently until it did not.
API_MAJOR = 3

#: Oldest Gramps Web API this addon will sync against, as ``(major, minor)``.
#: Checked at connect time so that an unsupported server says so, instead of
#: failing later in a way that reads as a problem with the user's account.
#: Raise the minor when a newer endpoint becomes a hard requirement; the major
#: is :data:`API_MAJOR` by definition.
MIN_API_VERSION = (API_MAJOR, 0)

#: :data:`MIN_API_VERSION` as it is written out for the user.
MIN_API_VERSION_TEXT = f"{MIN_API_VERSION[0]}.{MIN_API_VERSION[1]}"

#: :data:`API_MAJOR` as it is written out for the user.
API_MAJOR_TEXT = str(API_MAJOR)

#: What the secret stored for a server is: the password, or a sync token the
#: addon created in its place (Gramps Web API with per-device sync tokens).
AUTH_PASSWORD = "password"
AUTH_SYNC_TOKEN = "sync_token"

#: Label of the sync token this computer creates, so the user can tell the
#: devices apart in Gramps Web; ``%s`` is the host name.
SYNC_TOKEN_LABEL = "Gramps Web Sync on %s"

#: Longest label the server accepts.
SYNC_TOKEN_LABEL_MAX_LENGTH = 100

#: Most sync tokens the server keeps per user, and so the most labels worth
#: trying when another computer already uses this one's name.
SYNC_TOKEN_MAX_PER_USER = 20

#: Why no sync token could be created on a server that supports them: the
#: account is at the token limit, or anything else (validation, server error).
TOKEN_PROBLEM_LIMIT = "limit"
TOKEN_PROBLEM_FAILED = "failed"
