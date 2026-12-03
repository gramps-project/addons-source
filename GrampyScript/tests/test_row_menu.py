"""
Tests for the Table tab's right-click menu: Make Active and Edit...
on a row about a record.

Builds real Gtk.Menu widgets, so it needs a (possibly virtual, e.g.
Xvfb) display.
"""

import os
import sys
import unittest

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ADDON_DIR)

try:
    from gi.repository import Gtk
except ImportError as err:
    raise unittest.SkipTest("PyGObject not available: %s" % err)

import importlib.util

# Load GrampyScript.py by path: run from the repo root, the name
# "GrampyScript" is the addon's directory (a namespace package), not
# the module inside it.
_spec = importlib.util.spec_from_file_location(
    "grampyscript_module", os.path.join(ADDON_DIR, "GrampyScript.py")
)
grampyscript_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(grampyscript_module)


class _FakeUIState:
    def __init__(self):
        self.calls = []

    def set_active(self, handle, nav_type, nav_group=0):
        self.calls.append((handle, nav_type))


def _make_gramplet():
    # Skip Gramplet.__init__ (it needs a whole Gramps GUI); the row menu
    # only uses uistate and edit_object.
    gramplet = object.__new__(grampyscript_module.GrampyScript)
    gramplet.uistate = _FakeUIState()
    gramplet.edited = []
    gramplet.edit_object = lambda table_name, handle: gramplet.edited.append(
        (table_name, handle)
    )
    return gramplet


class TestRowMenu(unittest.TestCase):
    def test_make_active_sets_active_object_of_its_type(self):
        gramplet = _make_gramplet()
        menu = gramplet.build_row_menu("Family", "F0001HANDLE")
        items = menu.get_children()
        self.assertEqual(
            [item.get_label() for item in items], ["Make Active", "Edit..."]
        )
        items[0].activate()
        self.assertEqual(gramplet.uistate.calls, [("F0001HANDLE", "Family")])
        self.assertEqual(gramplet.edited, [])

    def test_edit_opens_editor(self):
        gramplet = _make_gramplet()
        menu = gramplet.build_row_menu("Person", "I0001HANDLE")
        menu.get_children()[1].activate()
        self.assertEqual(gramplet.edited, [("Person", "I0001HANDLE")])
        self.assertEqual(gramplet.uistate.calls, [])

    def test_every_editable_type_gets_a_menu(self):
        gramplet = _make_gramplet()
        for table_name in grampyscript_module.GrampyScript.EDITORS:
            self.assertIsNotNone(gramplet.build_row_menu(table_name, "H"))

    def test_row_not_about_a_record_has_no_menu(self):
        gramplet = _make_gramplet()
        self.assertIsNone(gramplet.build_row_menu(None, None))
        self.assertIsNone(gramplet.build_row_menu("", ""))
        # Tags can't be made active or edited from here.
        self.assertIsNone(gramplet.build_row_menu("Tag", "T0001HANDLE"))


class _FakePage:
    def __init__(self, nav_type, nav_group=0):
        self._nav_type = nav_type
        self.nav_group = nav_group

    def navigation_type(self):
        return self._nav_type


class _FakeDashboard:
    pass


class _FakeViewManager:
    def __init__(self, page):
        self.active_page = page


class _FakeSelectionUIState:
    def __init__(self, page, active):
        self.viewmanager = _FakeViewManager(page)
        self.active = active

    def get_active(self, nav_type, nav_group=0):
        return self.active.get((nav_type, nav_group))


class TestGetSelected(unittest.TestCase):
    def _gramplet(self, page, active):
        gramplet = object.__new__(grampyscript_module.GrampyScript)
        gramplet.uistate = _FakeSelectionUIState(page, active)
        gramplet.fetched = []
        gramplet.get_active_data_for = lambda table_name, handle: (
            gramplet.fetched.append((table_name, handle)) or {"handle": handle}
        )
        return gramplet

    def test_active_record_of_the_current_views_type(self):
        gramplet = self._gramplet(
            _FakePage("Family"), {("Family", 0): "F1", ("Person", 0): "I1"}
        )
        self.assertEqual(gramplet.get_selected_data(), {"handle": "F1"})
        self.assertEqual(gramplet.fetched, [("Family", "F1")])

    def test_uses_the_views_own_navigation_group(self):
        gramplet = self._gramplet(
            _FakePage("Person", nav_group=1), {("Person", 0): "I0", ("Person", 1): "I1"}
        )
        self.assertEqual(gramplet.get_selected_data(), {"handle": "I1"})

    def test_none_with_nothing_active(self):
        gramplet = self._gramplet(_FakePage("Family"), {})
        self.assertIsNone(gramplet.get_selected_data())

    def test_none_from_a_view_without_records(self):
        gramplet = self._gramplet(_FakeDashboard(), {("Person", 0): "I1"})
        self.assertIsNone(gramplet.get_selected_data())


if __name__ == "__main__":
    unittest.main()
