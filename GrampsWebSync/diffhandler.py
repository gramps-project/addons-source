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


"""Class managing the difference between two databases."""

from __future__ import annotations

import logging
from collections import Counter
from copy import deepcopy
from datetime import datetime

from gramps.gen.db import DbTxn
from gramps.gen.db.base import DbReadBase
from gramps.gen.lib import Person
from gramps.gen.merge.diff import diff_dbs
from gramps.gen.user import User

from const import (
    A_ADD_LOC,
    A_ADD_REM,
    A_DEL_LOC,
    A_DEL_REM,
    A_MRG_REM,
    A_UPD_LOC,
    A_UPD_REM,
    C_ADD_LOC,
    C_ADD_REM,
    C_DEL_LOC,
    C_DEL_REM,
    C_UPD_BOTH,
    C_UPD_LOC,
    C_UPD_REM,
    MODE_BIDIRECTIONAL,
    MODE_RESET_TO_LOCAL,
    MODE_RESET_TO_REMOTE,
    OBJ_LST,
    Action,
    Actions,
    GrampsObject,
)

LOG = logging.getLogger("grampswebsync")


class WebApiSyncDiffHandler:
    """Class managing the difference between two databases."""

    def __init__(
        self,
        db1: DbReadBase,
        db2: DbReadBase,
        user: User,
        last_synced: float | None = None,
    ) -> None:
        """Initialize given the two databases and a User instance."""
        self.db1 = db1
        self.db2 = db2
        self.user = user
        self._diff_dbs = self.get_diff_dbs()
        self.differences: dict[tuple[str, str], tuple[GrampsObject, GrampsObject]] = {
            (obj1.handle, obj_type): (obj1, obj2)
            for (obj_type, obj1, obj2) in self._diff_dbs[0]
        }
        self.missing_from_db1: dict[tuple[str, str], GrampsObject] = {
            (obj.handle, obj_type): obj for (obj_type, obj) in self._diff_dbs[1]
        }
        self.missing_from_db2: dict[tuple[str, str], GrampsObject] = {
            (obj.handle, obj_type): obj for (obj_type, obj) in self._diff_dbs[2]
        }
        self._latest_common_timestamp = self.get_latest_common_timestamp()
        LOG.debug("Last synced timestamp from config: %s (%s)",
                 last_synced,
                 datetime.fromtimestamp(last_synced).strftime('%Y-%m-%d %H:%M:%S %Z') if last_synced else "None")
        LOG.debug("Latest common timestamp calculated: %s (%s)",
                 self._latest_common_timestamp,
                 datetime.fromtimestamp(self._latest_common_timestamp).strftime('%Y-%m-%d %H:%M:%S %Z'))
        if last_synced and last_synced > self._latest_common_timestamp:
            # if the last sync timestamp in the config is later than
            # the latest common timestamp, use it
            self._latest_common_timestamp = int(last_synced)
            LOG.debug("Using last synced timestamp as cutoff: %s (%s)",
                     self._latest_common_timestamp,
                     datetime.fromtimestamp(self._latest_common_timestamp).strftime('%Y-%m-%d %H:%M:%S %Z'))

    def get_diff_dbs(
        self,
    ) -> tuple[
        list[tuple[str, GrampsObject, GrampsObject]],
        list[tuple[str, GrampsObject]],
        list[tuple[str, GrampsObject]],
    ]:
        """Return a database diff tuple: changed, missing from 1, missing from 2."""
        return diff_dbs(self.db1, self.db2, user=self.user)

    def get_latest_common_timestamp(self) -> int:
        """Get the timestamp of the latest common object."""
        dates = [
            self._get_latest_common_timestamp(class_name) or 0 for class_name in OBJ_LST
        ]
        return max(dates)

    def _get_latest_common_timestamp(self, class_name: str) -> int | None:
        """Get the timestamp of the latest common object of given type."""
        handles_func = self.db1.method("get_%s_handles", class_name)
        handle_func = self.db1.method("get_%s_from_handle", class_name)
        handle_func_db2 = self.db2.method("get_%s_from_handle", class_name)
        assert handles_func and handle_func and handle_func_db2  # for type checker
        # all handles in db1
        all_handles = set(handles_func())
        # all handles missing in db2
        missing_in_db2 = set(
            handle
            for handle, obj_type in self.missing_from_db2.keys()
            if obj_type == class_name
        )
        # all handles of objects that are different
        different = set(
            handle
            for handle, obj_type in self.differences.keys()
            if obj_type == class_name
        )
        # handles of all objects that are the same
        same_handles = all_handles - missing_in_db2 - different
        if not same_handles:
            return None
        date = 0
        for handle in same_handles:
            obj = handle_func(handle)
            obj2 = handle_func_db2(handle)
            if obj.change == obj2.change:  # make sure last mod dates are equal
                date = max(date, obj.change)
        return date

    @property
    def modified_in_db1(
        self,
    ) -> dict[tuple[str, str], tuple[GrampsObject, GrampsObject]]:
        """Objects that have been modifed in db1."""
        return {
            k: (obj1, obj2)
            for k, (obj1, obj2) in self.differences.items()
            if obj1.change > self._latest_common_timestamp
            and obj2.change <= self._latest_common_timestamp
        }

    @property
    def modified_in_db2(
        self,
    ) -> dict[tuple[str, str], tuple[GrampsObject, GrampsObject]]:
        """Objects that have been modifed in db1."""
        return {
            k: (obj1, obj2)
            for k, (obj1, obj2) in self.differences.items()
            if obj1.change <= self._latest_common_timestamp
            and obj2.change > self._latest_common_timestamp
        }

    @property
    def modified_in_both(
        self,
    ) -> dict[tuple[str, str], tuple[GrampsObject, GrampsObject]]:
        """Objects that have been modifed in both databases."""
        # bind once: each property access rebuilds the whole dict
        modified_in_db1 = self.modified_in_db1
        modified_in_db2 = self.modified_in_db2
        return {
            k: v
            for k, v in self.differences.items()
            if k not in modified_in_db1 and k not in modified_in_db2
        }

    @property
    def added_to_db1(self) -> dict[tuple[str, str], GrampsObject]:
        """Objects that have been added to db1."""
        return {
            k: obj
            for (k, obj) in self.missing_from_db2.items()
            if obj.change > self._latest_common_timestamp
        }

    @property
    def added_to_db2(self) -> dict[tuple[str, str], GrampsObject]:
        """Objects that have been added to db2."""
        return {
            k: obj
            for (k, obj) in self.missing_from_db1.items()
            if obj.change > self._latest_common_timestamp
        }

    @property
    def deleted_from_db1(self) -> dict[tuple[str, str], GrampsObject]:
        """Objects that have been deleted from db1."""
        added_to_db2 = self.added_to_db2
        return {
            k: v for k, v in self.missing_from_db1.items() if k not in added_to_db2
        }

    @property
    def deleted_from_db2(self) -> dict[tuple[str, str], GrampsObject]:
        """Objects that have been deleted from db2."""
        added_to_db1 = self.added_to_db1
        return {
            k: v for k, v in self.missing_from_db2.items() if k not in added_to_db1
        }

    def get_changes(self) -> Actions:
        """Get a list of objects and corresponding changes."""
        lst = []
        for (handle, obj_type), (obj1, obj2) in self.modified_in_both.items():
            lst.append((C_UPD_BOTH, handle, obj_type, obj1, obj2))
        for (handle, obj_type), obj in self.added_to_db1.items():
            lst.append((C_ADD_LOC, handle, obj_type, obj, None))
        for (handle, obj_type), obj in self.added_to_db2.items():
            lst.append((C_ADD_REM, handle, obj_type, None, obj))
        for (handle, obj_type), obj in self.deleted_from_db1.items():
            lst.append((C_DEL_LOC, handle, obj_type, None, obj))
        for (handle, obj_type), obj in self.deleted_from_db2.items():
            lst.append((C_DEL_REM, handle, obj_type, obj, None))
        for (handle, obj_type), (obj1, obj2) in self.modified_in_db1.items():
            lst.append((C_UPD_LOC, handle, obj_type, obj1, obj2))
        for (handle, obj_type), (obj1, obj2) in self.modified_in_db2.items():
            lst.append((C_UPD_REM, handle, obj_type, obj1, obj2))

        # Log summary of sync decisions
        LOG.debug("=== SYNC DECISION SUMMARY ===")
        LOG.debug("Cutoff timestamp used: %s (%s)",
                 self._latest_common_timestamp,
                 datetime.fromtimestamp(self._latest_common_timestamp).strftime('%Y-%m-%d %H:%M:%S %Z'))
        LOG.debug("Added to local (remote objects): %d", len(self.added_to_db1))
        LOG.debug("Added to remote (local objects): %d", len(self.added_to_db2))
        LOG.debug("Deleted from local: %d", len(self.deleted_from_db1))
        LOG.debug("Deleted from remote: %d", len(self.deleted_from_db2))
        LOG.debug("Modified in local: %d", len(self.modified_in_db1))
        LOG.debug("Modified in remote: %d", len(self.modified_in_db2))
        LOG.debug("Modified in both: %d", len(self.modified_in_both))
        LOG.debug("=== END SUMMARY ===")
        return lst

    def get_actions(self) -> Actions:
        """Get a list of objects and corresponding actions."""
        lst = []
        for (handle, obj_type), (obj1, obj2) in self.modified_in_both.items():
            lst.append((A_MRG_REM, handle, obj_type, obj1, obj2))
        for (handle, obj_type), obj in self.added_to_db1.items():
            lst.append((A_ADD_REM, handle, obj_type, obj, None))
        for (handle, obj_type), obj in self.added_to_db2.items():
            lst.append((A_ADD_LOC, handle, obj_type, None, obj))
        for (handle, obj_type), obj in self.deleted_from_db1.items():
            lst.append((A_DEL_REM, handle, obj_type, None, obj))
        for (handle, obj_type), obj in self.deleted_from_db2.items():
            lst.append((A_DEL_LOC, handle, obj_type, obj, None))
        for (handle, obj_type), (obj1, obj2) in self.modified_in_db1.items():
            lst.append((A_UPD_REM, handle, obj_type, obj1, obj2))
        for (handle, obj_type), (obj1, obj2) in self.modified_in_db2.items():
            lst.append((A_UPD_LOC, handle, obj_type, obj1, obj2))
        return lst

    def commit_action(self, action: Action, trans1: DbTxn, trans2: DbTxn) -> None:
        """Commit an action into local and remote transaction objects."""
        typ, handle, obj_type, obj1, obj2 = action
        if typ == A_DEL_LOC:
            method = self.db1.method("remove_%s", obj_type)
            assert method  # for type checker
            method(handle, trans1)
        elif typ == A_DEL_REM:
            method = self.db2.method("remove_%s", obj_type)
            assert method  # for type checker
            method(handle, trans2)
        elif typ == A_ADD_LOC:
            self._write("add", self.db1, obj_type, obj2, trans1)
        elif typ == A_ADD_REM:
            self._write("add", self.db2, obj_type, obj1, trans2)
        elif typ == A_UPD_LOC:
            self._write("commit", self.db1, obj_type, obj2, trans1)
        elif typ == A_UPD_REM:
            self._write("commit", self.db2, obj_type, obj1, trans2)
        elif typ == A_MRG_REM:
            assert obj1 and obj2  # for type checker
            obj_merged = deepcopy(obj2)
            obj1_nogid = deepcopy(obj1)
            obj1_nogid.gramps_id = None
            obj_merged.merge(obj1_nogid)
            self._write("commit", self.db1, obj_type, obj_merged, trans1)
            self._write("commit", self.db2, obj_type, obj_merged, trans2)

    @staticmethod
    def _write(
        verb: str, db: DbReadBase, obj_type: str, obj: GrampsObject, trans: DbTxn
    ) -> None:
        """Write an object to ``db``, keeping the data that belongs to ``db`` alone.

        :param verb: ``"add"`` or ``"commit"``.
        """
        method = db.method(f"{verb}_%s", obj_type)
        assert method  # for type checker
        method(keep_familysearch_sync(db, obj), trans)

    def commit_actions(self, actions: Actions, trans1: DbTxn, trans2: DbTxn) -> None:
        """Commit several actions into local and remote transaction objects."""
        for action in actions:
            self.commit_action(action, trans1, trans2)

    def renumber_clashing_ids(self, actions: Actions) -> Actions:
        """Give added objects whose Gramps ID is already taken a fresh one.

        Only meaningful for bidirectional sync, where both trees end up with
        the union of their objects. An object added on one side may carry the
        same Gramps ID as a different object on the other side; applied as is,
        both trees would hold a duplicate. Objects added locally are renumbered
        first, so the remote tree keeps its IDs where possible.

        :param actions: The bidirectional actions about to be committed.
        :returns: The actions with each clashing addition carrying its new ID,
            plus an update writing that ID to the side the object came from.
        """
        final_ids = self._final_gramps_ids(actions)
        result = list(actions)
        extra: Actions = []
        for add_type in (A_ADD_REM, A_ADD_LOC):
            for index, action in enumerate(result):
                typ, handle, obj_type, obj1, obj2 = action
                if typ != add_type:
                    continue
                obj = obj1 if typ == A_ADD_REM else obj2
                old_id = getattr(obj, "gramps_id", None)
                if not old_id or final_ids[obj_type][old_id] < 2:
                    continue
                renamed = deepcopy(obj)
                renamed.gramps_id = self._free_gramps_id(obj_type, final_ids[obj_type])
                final_ids[obj_type][old_id] -= 1
                final_ids[obj_type][renamed.gramps_id] += 1
                LOG.info(
                    "Renumbering %s %s to %s: the ID is taken on the other side",
                    obj_type,
                    old_id,
                    renamed.gramps_id,
                )
                if typ == A_ADD_REM:
                    result[index] = (A_ADD_REM, handle, obj_type, renamed, None)
                    extra.append((A_UPD_LOC, handle, obj_type, obj, renamed))
                else:
                    result[index] = (A_ADD_LOC, handle, obj_type, None, renamed)
                    extra.append((A_UPD_REM, handle, obj_type, renamed, obj))
        return result + extra

    def _final_gramps_ids(self, actions: Actions) -> dict[str, Counter[str]]:
        """Count the Gramps IDs per type both trees will hold after a sync.

        Starts from the remote tree and applies what the actions change there;
        after a bidirectional sync the local tree holds the same objects.
        """
        counts: dict[str, Counter[str]] = {}
        for obj_type in OBJ_LST:
            ids_func = self.db2.method("get_%s_gramps_ids", obj_type)
            if ids_func is not None:
                counts[obj_type] = Counter(ids_func())
        for typ, _handle, obj_type, obj1, obj2 in actions:
            ids = counts.get(obj_type)
            if ids is None:
                continue
            if typ in (A_DEL_REM, A_UPD_REM):
                ids[obj2.gramps_id] -= 1
            if typ in (A_ADD_REM, A_UPD_REM):
                ids[obj1.gramps_id] += 1
        return counts

    def _free_gramps_id(self, obj_type: str, taken: Counter[str]) -> str:
        """Return a Gramps ID unused in either tree and not yet handed out."""
        find_next = self.db1.method("find_next_%s_gramps_id", obj_type)
        assert find_next  # for type checker
        while True:
            candidate = find_next()
            if taken[candidate] == 0:
                return candidate


def keep_familysearch_sync(db: DbReadBase, obj: GrampsObject) -> GrampsObject:
    """Return ``obj`` with the FamilySearch sync status that ``db`` holds for it.

    The status belongs to one tree and is never synced. A person that is new to
    ``db`` gets an empty one.

    :param db: The database ``obj`` is about to be written to.
    :param obj: The object to write. It is not modified.
    :returns: A copy for a person, ``obj`` itself for any other type.
    """
    if not isinstance(obj, Person):
        return obj
    if db.has_person_handle(obj.handle):
        current = db.get_person_from_handle(obj.handle)
    else:
        current = Person()
    result = deepcopy(obj)
    # read from db now: a FamilySearch refresh leaves the change time alone, so
    # the check for local edits made during the review does not notice it
    result.familysearch_sync = current.familysearch_sync
    return result


def changes_to_actions(changes, sync_mode: int) -> Actions:
    """Get actions from changes depending on sync mode."""
    if sync_mode == MODE_BIDIRECTIONAL:
        change_to_action = {
            C_UPD_BOTH: A_MRG_REM,
            C_ADD_LOC: A_ADD_REM,
            C_ADD_REM: A_ADD_LOC,
            C_DEL_LOC: A_DEL_REM,
            C_DEL_REM: A_DEL_LOC,
            C_UPD_LOC: A_UPD_REM,
            C_UPD_REM: A_UPD_LOC,
        }
    elif sync_mode == MODE_RESET_TO_LOCAL:
        change_to_action = {
            C_UPD_BOTH: A_UPD_REM,
            C_ADD_LOC: A_ADD_REM,
            C_ADD_REM: A_DEL_REM,
            C_DEL_LOC: A_DEL_REM,
            C_DEL_REM: A_ADD_REM,
            C_UPD_LOC: A_UPD_REM,
            C_UPD_REM: A_UPD_REM,
        }
    elif sync_mode == MODE_RESET_TO_REMOTE:
        change_to_action = {
            C_UPD_BOTH: A_UPD_LOC,
            C_ADD_LOC: A_DEL_LOC,
            C_ADD_REM: A_ADD_LOC,
            C_DEL_LOC: A_ADD_LOC,
            C_DEL_REM: A_DEL_LOC,
            C_UPD_LOC: A_UPD_LOC,
            C_UPD_REM: A_UPD_LOC,
        }
    else:
        raise ValueError(f"Invalid sync mode: {sync_mode}")
    actions = []
    for change in changes:
        change_type, handle, obj_type, obj1, obj2 = change
        action_type = change_to_action[change_type]
        action = action_type, handle, obj_type, obj1, obj2
        actions.append(action)
    return actions


def has_local_actions(actions: Actions) -> bool:
    """Whether any of the changes affect the local database."""
    for action in actions:
        # note: A_MRG_REM affects both dbs
        if action[0] in (A_ADD_LOC, A_DEL_LOC, A_UPD_LOC, A_MRG_REM):
            return True
    return False


def has_remote_actions(actions: Actions) -> bool:
    """Whether any of the changes affect the remote database."""
    for action in actions:
        # note: A_MRG_REM affects both dbs
        if action[0] in (A_ADD_REM, A_DEL_REM, A_UPD_REM, A_MRG_REM):
            return True
    return False
