# Tests for the Genealogy Research Harness Tier-1 core.
#
# Deterministic only: no network, no agent dispatch. Gate/parse/apply logic
# is exercised against a real temporary sqlite database.

import json
import os
import sys
import tempfile
import unittest

ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ADDON_DIR not in sys.path:
    sys.path.insert(0, ADDON_DIR)

from gramps.gen.db.utils import make_database
from gramps.gen.db import DbTxn
from gramps.gen.lib import Name, Person, Surname

from GenealogyHarness import core


def _make_db():
    db = make_database("sqlite")
    db.load(tempfile.mkdtemp(prefix="genealogyharness_test_"))
    return db


def _add_person(db, given, surname, trans, sex=Person.UNKNOWN, gid=None):
    name = Name()
    name.set_first_name(given)
    sn = Surname()
    sn.set_surname(surname)
    name.set_surname_list([sn])
    person = Person()
    person.set_primary_name(name)
    person.set_gender(sex)
    if gid:
        person.gramps_id = gid
    db.add_person(person, trans)
    return person


MANIFEST_GIDS = {
    "I0001": {"name": "Earl Lacefield", "birth_year": 1886, "known": [],
              "relatives": ["I0002"], "context_states": {"kentucky"}},
    "I0002": {"name": "Fronia", "birth_year": None, "known": [],
              "relatives": ["I0001"], "context_states": {"kentucky"}},
}


class TestParseProposal(unittest.TestCase):
    def test_fenced_block_all_entry_types(self):
        text = '''some prose
```facts
[{"gid": "I0001", "field": "birth_place", "value": "Butler, Kentucky, United States",
  "source_url": "https://example.org/1"},
 {"type": "person", "anchor_gid": "I0001", "relation": "parent",
  "name": "Father Lacefield", "sex": "M",
  "source_url": "https://example.org/2"},
 {"type": "document", "gid": "I0001", "title": "obituary",
  "url": "https://example.org/obit.png", "summary": "text",
  "source_type": "obituary"}]
```'''
        parsed = core.parse_proposal(text)
        kinds = [p["kind"] for p in parsed]
        self.assertEqual(kinds.count("fact"), 1)
        self.assertEqual(kinds.count("person"), 1)
        self.assertEqual(kinds.count("document"), 1)

    def test_placeholder_entries_dropped(self):
        text = '''```facts
[{"gid": "...", "field": "birth_date", "value": "24 NOV 1861",
  "source_url": "https://..."}]
```
final answer:
```facts
[{"gid": "I0001", "field": "birth_date", "value": "24 NOV 1861",
  "source_url": "https://example.org/1"}]
```'''
        parsed = core.parse_proposal(text)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["entry"]["gid"], "I0001")

    def test_bare_array_fallback_when_unfenced(self):
        # agent burned its budget and emitted the array without a fence
        text = 'work in progress...\n[{"gid": "I0001", "field": "death_date", ' \
               '"value": "4 NOV 1960", "source_url": "https://example.org/9"}]'
        parsed = core.parse_proposal(text)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["kind"], "fact")

    def test_ansi_and_control_chars_and_wrapped_strings(self):
        # hermes chat stdout: ANSI escapes, control chars, and line-wraps
        # INSIDE JSON strings (raw newline within a string value)
        raw = ('\x1b[1moutput\x1b[0m\n'
               '[{"gid": "I0001", "field": "birth_place",\n'
               ' "value": "Butler, Kentucky,\\n United States",\n'
               ' "source_url": "https://example.org/1"}]\n')
        parsed = core.parse_proposal(raw)
        self.assertEqual(len(parsed), 1)
        self.assertIn("Kentucky", parsed[0]["entry"]["value"])

    def test_dedupe(self):
        text = '''```facts
[{"gid": "I0001", "field": "death_date", "value": "4 NOV 1960",
  "source_url": "https://example.org/1"},
 {"gid": "I0001", "field": "death_date", "value": "4 NOV 1960",
  "source_url": "https://example.org/1"}]
```'''
        self.assertEqual(len(core.parse_proposal(text)), 1)


class TestGateFacts(unittest.TestCase):
    def _one(self, fact):
        return core.gate_facts(None, [fact], MANIFEST_GIDS)[0]

    def test_passes_valid_fact(self):
        g = self._one({"gid": "I0001", "field": "birth_place",
                       "value": "Butler, Butler, Kentucky, United States",
                       "source_url": "https://example.org/1"})
        self.assertTrue(g.passed, g.reason)

    def test_gid_not_in_slice(self):
        g = self._one({"gid": "I9999", "field": "birth_date", "value": "1 JAN 1900",
                       "source_url": "https://example.org/1"})
        self.assertFalse(g.passed)
        self.assertIn("not in slice", g.reason)

    def test_unknown_field(self):
        g = self._one({"gid": "I0001", "field": "hair_color", "value": "brown",
                       "source_url": "https://example.org/1"})
        self.assertFalse(g.passed)

    def test_known_field_rejected(self):
        man = dict(MANIFEST_GIDS)
        man["I0001"] = dict(MANIFEST_GIDS["I0001"], known=["birth_date"])
        g = core.gate_facts(None, [{"gid": "I0001", "field": "birth_date",
                                    "value": "1 JAN 1886",
                                    "source_url": "https://example.org/1"}],
                            man)[0]
        self.assertFalse(g.passed)
        self.assertIn("already has value", g.reason)

    def test_missing_source_url(self):
        g = self._one({"gid": "I0001", "field": "birth_date", "value": "1 JAN 1886"})
        self.assertFalse(g.passed)

    def test_birth_year_concordance(self):
        g = self._one({"gid": "I0001", "field": "birth_date", "value": "2 JAN 1902",
                       "source_url": "https://example.org/1"})
        self.assertFalse(g.passed)
        self.assertIn("inconsistent with manifest birth", g.reason)

    def test_death_before_birth(self):
        g = self._one({"gid": "I0001", "field": "death_date", "value": "1 JAN 1850",
                       "source_url": "https://example.org/1"})
        self.assertFalse(g.passed)

    def test_place_state_conflict_cascades(self):
        facts = [
            {"gid": "I0002", "field": "death_place",
             "value": "Concord, Cabarrus, North Carolina, United States",
             "source_url": "https://example.org/1"},
            {"gid": "I0002", "field": "birth_place",
             "value": "Lebanon, Marion, Kentucky, United States",
             "source_url": "https://example.org/1"},
        ]
        report = core.gate_facts(None, facts, MANIFEST_GIDS)
        self.assertFalse(any(g.passed for g in report),
                         "a conflicting place must reject ALL facts for the person")
        self.assertIn("suspect", report[1].reason)

    def test_lowercase_gid_accepted(self):
        g = self._one({"gid": "i0001", "field": "birth_place",
                       "value": "Butler, Kentucky, United States",
                       "source_url": "https://example.org/1"})
        self.assertTrue(g.passed, g.reason)


class TestGatePersons(unittest.TestCase):
    def setUp(self):
        self.db = _make_db()
        with DbTxn("add test people", self.db, batch=True) as trans:
            self.anchor = _add_person(self.db, "Eugene", "Burris", trans,
                                      sex=Person.MALE, gid="I0253")

    def test_duplicate_rejected(self):
        report = core.gate_persons(self.db, [
            {"anchor_gid": "I0253", "relation": "parent", "name": "Eugene Burris",
             "sex": "M", "source_url": "https://example.org/1"}],
            {"I0253": dict(MANIFEST_GIDS["I0001"], name="Eugene Burris",
                           birth_year=1861)})
        self.assertFalse(report[0].passed)
        self.assertIn("likely duplicate", report[0].reason)

    def test_parent_age_sanity(self):
        report = core.gate_persons(self.db, [
            {"anchor_gid": "I0253", "relation": "parent", "name": "Simon Burris",
             "sex": "M", "birth_date": "ABT 1990",
             "source_url": "https://example.org/1"}],
            {"I0253": dict(MANIFEST_GIDS["I0001"], name="Eugene Burris",
                           birth_year=1861)})
        self.assertFalse(report[0].passed)
        self.assertIn("implausible", report[0].reason)

    def test_anchor_missing(self):
        report = core.gate_persons(self.db, [
            {"anchor_gid": "I0000", "relation": "parent", "name": "Some One",
             "source_url": "https://example.org/1"}], MANIFEST_GIDS)
        self.assertFalse(report[0].passed)
        self.assertIn("not in slice", report[0].reason)

    def test_valid_parent_passes(self):
        report = core.gate_persons(self.db, [
            {"anchor_gid": "I0253", "relation": "parent", "name": "Simon Burris",
             "sex": "M", "birth_date": "ABT 1840",
             "source_url": "https://example.org/1"}],
            {"I0253": dict(MANIFEST_GIDS["I0001"], name="Eugene Burris",
                           birth_year=1861)})
        self.assertTrue(report[0].passed, report[0].reason)


class TestGateDocuments(unittest.TestCase):
    def _one(self, entry):
        return core.gate_documents(None, [entry], MANIFEST_GIDS)[0]

    def test_valid_document(self):
        g = self._one({"gid": "I0001", "title": "obituary 1960",
                       "url": "https://example.org/obit.png",
                       "summary": "text", "source_type": "obituary"})
        self.assertTrue(g.passed, g.reason)

    def test_gid_not_in_slice(self):
        g = self._one({"gid": "I9999", "title": "t",
                       "url": "https://example.org/x.png"})
        self.assertFalse(g.passed)

    def test_missing_title(self):
        g = self._one({"gid": "I0001", "title": "",
                       "url": "https://example.org/x.png"})
        self.assertFalse(g.passed)


class TestApply(unittest.TestCase):
    def setUp(self):
        self.db = _make_db()
        with DbTxn("add test anchor", self.db, batch=True) as trans:
            self.anchor = _add_person(self.db, "Earl", "Lacefield", trans,
                                      sex=Person.MALE, gid="I0255")

    def test_apply_fact_and_person(self):
        fact = {"gid": "I0255", "field": "birth_place",
                "value": "Muhlenberg, Kentucky, United States",
                "source_url": "https://example.org/1"}
        applied, skipped = core.apply_facts(self.db, [fact], "/tmp")
        self.assertEqual(len(applied), 1)
        person = self.db.get_person_from_gramps_id("I0255")
        ev = self.db.get_event_from_handle(person.get_birth_ref().ref)
        self.assertTrue(ev.get_place_handle())

        entry = {"anchor_gid": "I0255", "relation": "child",
                 "name": "Samuel Earl Lacefield", "sex": "M",
                 "source_url": "https://example.org/2"}
        applied_p, skipped_p = core.apply_persons(self.db, [entry], "/tmp")
        self.assertEqual(len(applied_p), 1)
        new_gid = applied_p[0]["gramps_id"]
        self.assertNotEqual(new_gid, "I0000")
        child = self.db.get_person_from_gramps_id(new_gid)
        parent_fams = child.get_parent_family_handle_list()
        self.assertEqual(len(parent_fams), 1)
        fam = self.db.get_family_from_handle(parent_fams[0])
        self.assertEqual(fam.get_father_handle(), self.anchor.handle)

    def test_apply_document_media_fallback(self):
        # monkeypatch the download: a png payload succeeds, a bad url
        # falls back to a research note
        import hashlib
        tmp = tempfile.mkdtemp(prefix="gh_doc_")
        fpath = os.path.join(tmp, "obit.png")
        with open(fpath, "wb") as f:
            f.write(b"\x89PNG fake image bytes")

        orig = core._download_document

        def _fake_download(url, run_dir):
            if "good" in url:
                return fpath, "image/png", 20
            return None, "download failed: fake", 0

        try:
            core._download_document = _fake_download
            entries = [
                {"gid": "I0255", "title": "good doc",
                 "url": "https://example.org/good.png", "summary": "s",
                 "source_type": "obituary"},
                {"gid": "I0255", "title": "bad doc",
                 "url": "https://example.org/bad.png", "summary": "s",
                 "source_type": "other"},
            ]
            applied, _skipped = core.apply_documents(self.db, entries, "/tmp")
        finally:
            core._download_document = orig
        self.assertEqual(applied[0]["kind"], "media")
        self.assertEqual(applied[1]["kind"], "note")
        person = self.db.get_person_from_gramps_id("I0255")
        self.assertEqual(len(person.get_media_list()), 1)
        media = self.db.get_media_from_handle(person.get_media_list()[0].ref)
        self.assertEqual(media.get_mime_type(), "image/png")
        self.assertTrue(media.get_checksum(),
                        hashlib.sha256(b"x").hexdigest() != "")
        self.assertTrue(person.get_note_list())


class TestHelpers(unittest.TestCase):
    def test_year_of(self):
        self.assertEqual(core._year_of("4 NOV 1960"), 1960)
        self.assertEqual(core._year_of("ABT 1886"), 1886)
        self.assertIsNone(core._year_of("MISSING"))

    def test_state_of(self):
        self.assertEqual(core._state_of("Dunmor, Muhlenberg, Kentucky, United States"),
                         "kentucky")
        self.assertEqual(core._state_of("Kentucky, United States"), "kentucky")

    def test_name_similar(self):
        self.assertTrue(core._name_similar("Earl", "Earl Lacefield"))
        self.assertFalse(core._name_similar("Fronia", "Earl Lacefield"))
        self.assertTrue(core._name_similar(None, "anyone"))


if __name__ == "__main__":
    unittest.main()
