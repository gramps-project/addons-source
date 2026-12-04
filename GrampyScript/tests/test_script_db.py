"""
Tests for script_db.py -- the `db` a script sees -- and for a script
that uses it the way a Gramps Connect Gramplet does
(db.get_raw_..._data(), get_selected()).

Builds a real (temp-dir) SQLite tree; no GTK required.
"""

import os
import sys
import tempfile
import unittest

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ADDON_DIR)

from gramps.gen.db import DbTxn
from gramps.gen.db.utils import make_database
from gramps.gen.lib import ChildRef, Family, Person

from datadict2 import DataDict2
from script_db import ScriptDb


# The families next to the selected one, written the Gramps Connect way.
IMMEDIATE_FAMILIES = """
family = get_selected()
parents = [db.get_raw_person_data(h)
           for h in (family.father_handle, family.mother_handle) if h]
children = [db.get_raw_person_data(ref.ref) for ref in family.child_ref_list]

for person in children:
    for h in person.family_list:
        row(db.get_raw_family_data(h))

for person in parents:
    for h in person.family_list:
        if h != family.handle:
            row(db.get_raw_family_data(h))

for person in parents:
    for h in person.parent_family_list:
        row(db.get_raw_family_data(h))
"""


def _person(db, txn, gramps_id):
    person = Person()
    person.set_gramps_id(gramps_id)
    db.add_person(person, txn)
    return person


def _family(db, txn, gramps_id, father=None, mother=None, children=()):
    family = Family()
    family.set_gramps_id(gramps_id)
    if father:
        family.set_father_handle(father.handle)
    if mother:
        family.set_mother_handle(mother.handle)
    for child in children:
        ref = ChildRef()
        ref.ref = child.handle
        family.add_child_ref(ref)
    db.add_family(family, txn)
    for parent in (father, mother):
        if parent:
            parent = db.get_person_from_handle(parent.handle)
            parent.add_family_handle(family.handle)
            db.commit_person(parent, txn)
    for child in children:
        child = db.get_person_from_handle(child.handle)
        child.add_parent_family_handle(family.handle)
        db.commit_person(child, txn)
    return family


class _TreeTestCase(unittest.TestCase):
    """
    A small tree around one family, F1 (Dad + Mom, child Kid):
      F0: Dad's parents' family (Dad is a child there)
      F2: Dad's other family, with Other
      F3: Kid's own family, with Partner
    """

    @classmethod
    def setUpClass(cls):
        cls.database = make_database("sqlite")
        cls.database.load(tempfile.mkdtemp(prefix="grampyscript_"))
        db = cls.database
        with DbTxn("build test tree", db) as txn:
            grandpa = _person(db, txn, "I0")
            dad = _person(db, txn, "I1")
            mom = _person(db, txn, "I2")
            kid = _person(db, txn, "I3")
            other = _person(db, txn, "I4")
            partner = _person(db, txn, "I5")
            cls.f0 = _family(db, txn, "F0", father=grandpa, children=[dad])
            cls.f1 = _family(db, txn, "F1", father=dad, mother=mom, children=[kid])
            cls.f2 = _family(db, txn, "F2", father=dad, mother=other)
            cls.f3 = _family(db, txn, "F3", father=kid, mother=partner)
        cls.dad = dad
        cls.kid = kid

    @classmethod
    def tearDownClass(cls):
        cls.database.close()

    def setUp(self):
        self.db = ScriptDb(self.database, lambda data: DataDict2(data))


class TestScriptDb(_TreeTestCase):
    def test_raw_data_is_the_stored_record_with_attribute_access(self):
        person = self.db.get_raw_person_data(self.dad.handle)
        self.assertIsInstance(person, DataDict2)
        self.assertEqual(person["_class"], "Person")
        self.assertEqual(person.handle, self.dad.handle)
        self.assertEqual(
            sorted(person.family_list), sorted([self.f1.handle, self.f2.handle])
        )
        self.assertEqual(list(person.parent_family_list), [self.f0.handle])

    def test_nested_paths(self):
        family = self.db.get_raw_family_data(self.f1.handle)
        self.assertEqual([ref.ref for ref in family.child_ref_list], [self.kid.handle])
        self.assertEqual(family.father_handle, self.dad.handle)

    def test_missing_handle_is_none(self):
        self.assertIsNone(self.db.get_raw_person_data("no-such-handle"))
        self.assertIsNone(self.db.get_raw_family_data(None))

    def test_every_type_has_a_raw_getter(self):
        for name in (
            "person", "family", "event", "place", "repository",
            "source", "citation", "media", "note", "tag",
        ):
            self.assertTrue(callable(getattr(self.db, "get_raw_%s_data" % name)))

    def test_other_methods_are_the_real_databases(self):
        person = self.db.get_person_from_handle(self.dad.handle)
        self.assertIsInstance(person, Person)
        self.assertEqual(self.db.get_number_of_people(), 6)
        self.assertIn("get_person_from_handle", dir(self.db))
        self.assertIn("get_raw_family_data", dir(self.db))


class TestImmediateFamiliesScript(_TreeTestCase):
    def test_lists_the_families_next_to_the_selected_one(self):
        rows = []
        selected = self.db.get_raw_family_data(self.f1.handle)
        namespace = {
            "db": self.db,
            "get_selected": lambda: selected,
            "row": lambda *values: rows.append(values),
        }
        exec(IMMEDIATE_FAMILIES, namespace)
        listed = [values[0]["gramps_id"] for values in rows]
        # Kid's own family, Dad's other family, Dad's parents' family.
        self.assertEqual(listed, ["F3", "F2", "F0"])


if __name__ == "__main__":
    unittest.main()
