#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       Jericho Whittaker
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

# Genealogy Research Harness — Tier-1 deterministic core.
# No LLM-specific logic: slice -> dispatch -> parse -> gate -> apply -> receipt.
# The model proposes facts; the gates judge. Mirrors harness_first two-tier patterns.
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import difflib

from gramps.gen.lib import EventType as _ET

DATA_DIR = os.path.expanduser("~/.local/share/gramps/genealogy_harness")
FIELDS = ("birth_date", "birth_place", "death_date", "death_place",
          "burial_date", "burial_place",
          "marriage_date", "marriage_place")

DISPATCH_TEMPLATE = """SYSTEM CONTRACT — genealogy research agent:
1. You are researching the people in the MANIFEST below: missing vital-record
   facts, MISSING ancestors/relatives, and source documents about them.
2. Use web search and page extraction (WikiTree, FamilySearch public pages,
   USGenWeb, kygenweb, FindAGrave, obituaries, census indexes). Do NOT guess.
3. STRICT person matching — skip anything you cannot confidently match:
   - given name consistent (nicknames OK), surname matches,
   - birth date within +-2y of an exact proposal (+-10y if ABT/estimated),
   - county-level place consistency with what is already known,
   - skip sources that say "dates are estimates".
4. Only propose facts for fields marked MISSING. Never propose a value for a
   field already shown. One fact per field, best single candidate only.
5. Every entry MUST carry a source_url pointing at the page you actually read.
6. If you find nothing for a person, return nothing for them — silence is
   correct. Never fabricate.
7. BUDGET: you have a limited turn budget. Spend at most 2/3 of it
   researching; then STOP and emit the final facts block even if research
   feels incomplete. An incomplete block is better than none.

ENTRY TYPES (one JSON array, all types mixed):
- FACT: {{"gid": "...", "field": "birth_date", "value": "24 NOV 1861",
          "source_url": "https://...", "confidence": "high"}}
  fields: birth_date birth_place death_date death_place burial_place
          marriage_date
- NEW PERSON (only for relatives you can prove exist and tie to a person in
  the manifest): {{"type": "person", "anchor_gid": "I0253", "relation":
  "parent", "name": "Simon Burris", "sex": "M", "birth_date": "ABT 1840",
  "death_date": "", "birth_place": "", "death_place": "", "source_url":
  "https://...", "confidence": "high"}}
  relation: parent | spouse | child (relative of the anchor person).
  Omit unknown optional fields entirely. If the surname is unknown, still
  include the name you have (e.g. "Fronia").
- DOCUMENT (a downloadable file or the text of a source about a person):
  {{"type": "document", "gid": "I0255", "title": "Earl Lacefield obituary,
  Central City Messenger, 10 Nov 1960", "url": "https://.../obit.png",
  "summary": "short description of what the document says", "source_type":
  "obituary", "source_url": "https://..."}}
  url must be a DIRECT link to the file (image/pdf/text) when one exists —
  not a landing page. If only a text page exists, put the extracted text in
  "summary" and use the page URL as url. source_type: obituary | census |
  vital-record | newspaper | cemetery | other.

OUTPUT CONTRACT — your final message must be EXACTLY one fenced block:
```facts
[ ...entries... ]
```
No prose outside the block. Dates uppercase GEDCOM style (e.g. 6 OCT 1915,
ABT 1886). Places comma-separated: "Butler, Butler, Kentucky, United States".

USER INSTRUCTION:
{user_prompt}

MANIFEST (fields already known are shown; only MISSING fields are researchable):
{manifest}
"""


# ---------------------------------------------------------------- slicing

def _fmt_date(ev):
    if ev is None:
        return ""
    d = ev.get_date_object()
    try:
        txt = d.get_text()
    except Exception:
        txt = str(d)
    return txt or ""


def _place_str(db, ev):
    if ev is None:
        return ""
    ph = ev.get_place_handle()
    if not ph:
        return ""
    pl = db.get_place_from_handle(ph)
    if pl is None:
        return ""
    try:
        return pl.get_title() or (pl.get_name().get_value() if pl.get_name() else "")
    except Exception:
        return ""


def _event_str(db, ev):
    if ev is None:
        return ""
    parts = []
    d = _fmt_date(ev)
    if d:
        parts.append(str(d))
    pn = _place_str(db, ev)
    if pn:
        parts.append(str(pn))
    return " ".join(parts)


def _person_summary(db, handle, seen, depth, max_depth, out):
    if handle is None or handle in seen or depth > max_depth:
        return
    seen.add(handle)
    p = db.get_person_from_handle(handle)
    if p is None:
        return
    name = p.get_primary_name().get_regular_name()
    birth = db.get_event_from_handle(p.get_birth_ref().ref) if p.get_birth_ref() else None
    death = db.get_event_from_handle(p.get_death_ref().ref) if p.get_death_ref() else None
    burial = None
    for er in p.get_event_ref_list():
        ev = db.get_event_from_handle(er.ref)
        if ev is not None and int(ev.get_type()) == _ET.BURIAL:
            burial = ev
            break
    parents = []
    if p.get_main_parents_family_handle():
        fam = db.get_family_from_handle(p.get_main_parents_family_handle())
        if fam:
            parents = [fam.get_father_handle(), fam.get_mother_handle()]
    spouses, children = [], []
    for fh in p.get_family_handle_list():
        fam = db.get_family_from_handle(fh)
        if fam is None:
            continue
        other = fam.get_mother_handle() if fam.get_father_handle() == handle else fam.get_father_handle()
        if other:
            spouses.append(other)
        children.extend([cr.ref for cr in fam.get_child_ref_list()])
    lines = [
        f"PERSON gid={p.gramps_id} name={name} sex={p.get_gender()}",
        f"  birth: date={(_fmt_date(birth) or 'MISSING')} place={(_place_str(db, birth) or 'MISSING')}",
        f"  death: date={(_fmt_date(death) or 'MISSING')} place={(_place_str(db, death) or 'MISSING')}",
        f"  burial: date={(_fmt_date(burial) or 'MISSING')} place={(_place_str(db, burial) or 'MISSING')}",
    ]
    for other, label in [(spouses, "spouse"), (parents, "parent"), (children, "child")]:
        for oh in other:
            op = db.get_person_from_handle(oh) if oh else None
            if op:
                lines.append(f"  {label}: gid={op.gramps_id} {op.get_primary_name().get_regular_name()}")
    out.append("\n".join(lines))
    for oh in parents + spouses + children:
        _person_summary(db, oh, seen, depth + 1, max_depth, out)


def slice_manifest(db, person_handle, max_depth=2):
    out, seen = [], set()
    _person_summary(db, person_handle, seen, 0, max_depth, out)
    return "\n\n".join(out)


# ---------------------------------------------------------------- dispatch

def _hermes_bin():
    p = shutil.which("hermes")
    return p or os.path.expanduser("~/.local/bin/hermes")


def build_dispatch_prompt(user_prompt, manifest):
    return DISPATCH_TEMPLATE.format(user_prompt=user_prompt or
                                    "Fill missing vital-record facts for these people.",
                                    manifest=manifest)


def run_agent(prompt_text, run_dir, max_turns=60, run_budget=900):
    qf = os.path.join(run_dir, "dispatch_prompt.txt")
    with open(qf, "w") as f:
        f.write(prompt_text)
    cmd = [_hermes_bin(), "chat", "--query-file", qf, "--oneshot", "--yolo",
           "--format", "text", "--max-turns", str(max_turns),
           "--run-budget", str(run_budget)]
    env = dict(os.environ)
    env.setdefault("HOME", os.path.expanduser("~"))
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=run_budget + 180, env=env)
    out_path = os.path.join(run_dir, "agent_out.txt")
    with open(out_path, "w") as f:
        f.write(proc.stdout or "")
        if proc.returncode != 0:
            f.write("\n\n[exit %d]\n%s" % (proc.returncode, proc.stderr or ""))
    return proc.stdout or "", proc.returncode


# ---------------------------------------------------------------- parse

def _is_placeholder(d):
    return "..." in json.dumps(d, default=str)


def _clean_agent_text(t):
    """Strip ANSI escapes/control chars from hermes chat stdout."""
    t = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", t)
    return "".join(ch if ch in "\n\t" or ord(ch) >= 32 else " " for ch in t)


def _try_json_array(body):
    """json.loads a JSON-array text; retries with newlines collapsed (the
    CLI renderer wraps lines inside strings)."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        try:
            data = json.loads(re.sub(r"\s+", " ", body))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, list) else None


def parse_proposal(agent_text):
    """Collect candidate entries from ALL fenced blocks (any tag).
    Classifies: fact (gid+field), person (anchor_gid+relation),
    document (gid+url). Drops placeholder/example entries. Falls back to
    bare JSON arrays when no fenced block yields entries."""
    agent_text = _clean_agent_text(agent_text)
    candidates = []
    blocks = [m.group(1).strip()
              for m in re.finditer(r"```[a-zA-Z]*[ \t]*\n(.*?)```", agent_text, re.S)]
    for body in blocks:
        data = _try_json_array(body)
        if not data:
            continue
        candidates.extend(_classify(data))
    if not candidates:
        # fallback: agent drifted from the contract — scan for bare JSON arrays
        for m in re.finditer(r"\[\s*\{.*?\}\s*\]", agent_text, re.S):
            data = _try_json_array(m.group(0))
            if data:
                candidates.extend(_classify(data))
    # dedupe by (kind, identity)
    seen, out = set(), []
    for kind, d in candidates:
        if kind == "fact":
            key = (kind, d.get("gid"), d.get("field"), d.get("value"), d.get("source_url"))
        elif kind == "person":
            key = (kind, d.get("anchor_gid"), d.get("relation"), d.get("name"))
        else:
            key = (kind, d.get("gid"), d.get("url"))
        if key in seen:
            continue
        seen.add(key)
        out.append({"kind": kind, "entry": d})
    return out


def _classify(data):
    out = []
    for d in data:
        if not isinstance(d, dict) or _is_placeholder(d):
            continue
        kind = _entry_kind(d)
        if kind == "fact" and d.get("gid") and d.get("field"):
            out.append(("fact", d))
        elif kind == "person" and d.get("anchor_gid") and d.get("relation") \
                and d.get("name"):
            out.append(("person", d))
        elif kind == "document" and d.get("gid") and d.get("url"):
            out.append(("document", d))
    return out


def _entry_kind(d):
    t = str(d.get("type", "")).strip().lower()
    if t in ("person", "new_person"):
        return "person"
    if t == "document":
        return "document"
    if t == "fact" or "field" in d:
        return "fact"
    if "anchor_gid" in d and "relation" in d:
        return "person"
    if "url" in d and "field" not in d:
        return "document"
    return "unknown"


# ---------------------------------------------------------------- gating

class GateResult:
    def __init__(self, fact, passed, reason=""):
        self.fact, self.passed, self.reason = fact, passed, reason

    def as_dict(self):
        d = dict(self.fact)
        d.update(passed=self.passed, reason=self.reason)
        return d


def _name_similar(proposed_hint, person_name):
    if not proposed_hint:
        return True
    a = re.sub(r"[^a-z ]", "", proposed_hint.lower()).split()
    b = re.sub(r"[^a-z ]", "", person_name.lower()).split()
    if not a or not b:
        return False
    if a[0] == b[0]:
        return True
    return difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio() >= 0.8


def _year_of(date_txt):
    m = re.search(r"(\d{4})", date_txt or "")
    return int(m.group(1)) if m else None


def _state_of(place_value):
    """'Dunmor, Muhlenberg, Kentucky, United States' -> 'kentucky'"""
    parts = [p.strip() for p in str(place_value).split(",") if p.strip()]
    if len(parts) >= 2:
        return parts[-2].lower()
    if len(parts) == 1 and len(parts[0]) > 2:
        return parts[0].lower()
    return ""


def gate_facts(db, facts, manifest_gids):
    """manifest_gids: {gid: {'name', 'birth_year', 'known', 'context_states',
                             'relatives': [gid,...]}}
    Person-level suspicion: if any place fact for a person conflicts with the
    family context states, ALL of that person's facts are rejected
    (a conflicting place usually means the agent matched the wrong person)."""
    # pass 1: field-level checks
    results = []
    for fact in facts:
        gid = str(fact.get("gid", "")).strip().upper()
        field = str(fact.get("field", "")).strip().lower()
        value = str(fact.get("value", "")).strip()
        url = str(fact.get("source_url", "")).strip()
        fact["gid"] = gid
        person_name = manifest_gids.get(gid, {}).get("name", "")
        if gid not in manifest_gids:
            results.append(GateResult(fact, False, "gid not in slice")); continue
        if field not in FIELDS:
            results.append(GateResult(fact, False, f"unknown field {field!r}")); continue
        if field in manifest_gids[gid].get("known", ()):
            results.append(GateResult(fact, False, "field already has value in slice")); continue
        if not value:
            results.append(GateResult(fact, False, "empty value")); continue
        if not url.startswith(("http://", "https://")):
            results.append(GateResult(fact, False, "missing source_url")); continue
        if "*" in value or value.upper() in ("UNKNOWN", "Y", "?"):
            results.append(GateResult(fact, False, "placeholder value")); continue
        if "date" in field and not re.match(r"^(ABT|EST|CAL|AFT|BEF|BET)?\s*\d{1,2}\s+\w{3,9}\s+\d{4}$|^(ABT|EST|CAL|AFT|BEF|BET)?\s*\d{4}$|^BET\s", value.upper()):
            results.append(GateResult(fact, False, f"unparseable date {value!r}")); continue
        if field.endswith("_date"):
            y = _year_of(value)
            if y is None or not (1000 <= y <= 2035):
                results.append(GateResult(fact, False, "year out of range")); continue
            by = manifest_gids[gid].get("birth_year")
            if by and field == "death_date" and y < by - 2:
                results.append(GateResult(fact, False, f"death {y} before birth {by}")); continue
            if by and field == "birth_date":
                tolerance = 10 if value.upper().startswith(("ABT", "EST", "CAL")) else 2
                if abs(y - by) > tolerance:
                    results.append(GateResult(fact, False,
                        f"birth {y} inconsistent with manifest birth {by}")); continue
        if field.endswith("_place"):
            if value.startswith(",") or value.endswith(",") or len(value) < 3:
                results.append(GateResult(fact, False, "malformed place")); continue
            ctx = manifest_gids[gid].get("context_states", set())
            if ctx:
                st = _state_of(value)
                if st and st not in ctx:
                    results.append(GateResult(fact, False,
                        f"place state {st!r} inconsistent with family context "
                        f"{sorted(ctx)}")); continue
        if not _name_similar(fact.get("person_hint"), person_name):
            results.append(GateResult(fact, False, "name mismatch vs slice")); continue
        results.append(GateResult(fact, True, ""))

    # pass 2: person-level suspicion cascade
    suspects = set()
    for g in results:
        if not g.passed and "inconsistent with family context" in g.reason:
            suspects.add(g.fact["gid"])
    if suspects:
        for g in results:
            if g.passed and g.fact["gid"] in suspects:
                g.passed = False
                g.reason = ("person suspect: another fact for them conflicted "
                            "with family context")
    return results


_RELATION_SANITY = {  # (min_gap_years, max_gap_years) between new person's
                      # birth and the anchor's birth
    "parent": (12, 70),
    "child": (-70, -12),
    "spouse": (-60, 60),
}


def gate_persons(db, entries, manifest_gids):
    """New-person proposals: anchor must exist, relationship age-sane,
    no likely duplicate already in the tree, URL required."""
    results = []
    # surname index once per run
    surname_map = {}
    for ph in db.get_person_handles(sort_handles=False):
        p = db.get_person_from_handle(ph)
        surname_map.setdefault(p.get_primary_name().get_surname().lower(),
                               []).append(p)
    for e in entries:
        gid = str(e.get("anchor_gid", "")).strip().upper()
        relation = str(e.get("relation", "")).strip().lower()
        name = str(e.get("name", "")).strip()
        url = str(e.get("source_url", "")).strip()
        if gid not in manifest_gids:
            results.append(GateResult(e, False, "anchor_gid not in slice")); continue
        if relation not in _RELATION_SANITY:
            results.append(GateResult(e, False, f"bad relation {relation!r}")); continue
        if not name or len(name) < 2:
            results.append(GateResult(e, False, "missing name")); continue
        if not url.startswith(("http://", "https://")):
            results.append(GateResult(e, False, "missing source_url")); continue
        # age sanity: new person's birth vs anchor's birth
        by = _year_of(e.get("birth_date", ""))
        anchor_by = manifest_gids[gid].get("birth_year")
        lo, hi = _RELATION_SANITY[relation]
        if by and anchor_by and not (anchor_by - hi <= by <= anchor_by - lo):
            results.append(GateResult(e, False,
                f"{relation} birth {by} implausible vs anchor birth {anchor_by}")); continue
        # duplicate check: same surname + similar given name in the tree
        tokens = name.split()
        surname = tokens[-1].lower() if len(tokens) > 1 else ""
        given = " ".join(tokens[:-1]) if len(tokens) > 1 else name
        dups = []
        for p in surname_map.get(surname, []):
            pn = p.get_primary_name()
            sim = difflib.SequenceMatcher(
                None, given.lower(), pn.get_first_name().lower()).ratio()
            if sim >= 0.8:
                dups.append(p)
        if dups:
            p = dups[0]
            results.append(GateResult(e, False,
                "likely duplicate of %s %s" % (
                    p.gramps_id, p.get_primary_name().get_regular_name()))); continue
        results.append(GateResult(e, True, ""))
    return results


_ALLOWED_DOC_TYPES = {
    "image/jpeg": "jpg", "image/png": "png", "image/gif": "gif",
    "image/tiff": "tif", "application/pdf": "pdf",
}
_DOC_EXT_FALLBACK = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                     ".png": "image/png", ".gif": "image/gif",
                     ".tif": "image/tiff", ".pdf": "application/pdf"}


def gate_documents(db, entries, manifest_gids):
    """Document proposals: gid in slice, real URL, title. The actual
    download is verified at apply time by Tier-1, not by the agent."""
    results = []
    for e in entries:
        gid = str(e.get("gid", "")).strip().upper()
        url = str(e.get("url", "")).strip()
        title = str(e.get("title", "")).strip()
        summary = str(e.get("summary", "")).strip()
        if gid not in manifest_gids:
            results.append(GateResult(e, False, "gid not in slice")); continue
        if not url.startswith(("http://", "https://")):
            results.append(GateResult(e, False, "missing url")); continue
        if not title:
            results.append(GateResult(e, False, "missing title")); continue
        if len(summary) > 20000:
            results.append(GateResult(e, False, "summary too long")); continue
        if _is_placeholder(e):
            results.append(GateResult(e, False, "placeholder entry")); continue
        results.append(GateResult(e, True, ""))
    return results


# ---------------------------------------------------------------- apply

def _empty_place(ev):
    return not ev.get_place_handle()


def _resolve_place(db, value, trans):
    """Find a place by title or create one. Returns (place, created)."""
    from gramps.gen.lib import Place, PlaceName
    want = value.strip().lower()
    for ph in db.get_place_handles():
        pl = db.get_place_from_handle(ph)
        if pl is None:
            continue
        title = (pl.get_title() or "").strip().lower()
        name_v = ""
        if pl.get_name():
            name_v = (pl.get_name().get_value() or "").strip().lower()
        if title == want or name_v == want:
            return pl, False
    pl = Place()
    pn = PlaceName()
    pn.set_value(value)
    pl.set_name(pn)
    pl.title = value
    db.add_place(pl, trans)
    return pl, True


def _set_date(ev, value):
    from gramps.gen.datehandler import parser as date_parser
    d = date_parser.parse(value)
    if d is not None:
        ev.set_date_object(d)
        return True
    return False


def _ensure_event(db, person, kind, trans):
    """kind: 'birth'|'death'|'burial' -> (event, created)"""
    from gramps.gen.lib import Event, EventRef, EventRoleType, EventType
    ref = {"birth": person.get_birth_ref, "death": person.get_death_ref}.get(kind)
    if kind == "birth":
        ref, etype = person.get_birth_ref(), EventType.BIRTH
    elif kind == "death":
        ref, etype = person.get_death_ref(), EventType.DEATH
    else:
        ref, etype = None, EventType.BURIAL
        for er in person.get_event_ref_list():
            ev = db.get_event_from_handle(er.ref)
            if ev is not None and int(ev.get_type()) == _ET.BURIAL:
                return ev, False
    if ref is not None:
        ev = db.get_event_from_handle(ref.ref)
        if ev is not None:
            return ev, False
    ev = Event()
    ev.set_type(etype)
    eh = db.add_event(ev, trans)
    er = EventRef()
    er.set_reference_handle(eh)
    er.set_role(EventRoleType.PRIMARY)
    if kind == "birth":
        person.set_birth_ref(er)
    elif kind == "death":
        person.set_death_ref(er)
    else:
        person.add_event_ref(er)
    return ev, True


def _add_note(db, obj, text, trans):
    from gramps.gen.lib import Note, NoteType
    note = Note()
    note.set(text)
    note.set_type(NoteType.RESEARCH)
    nh = db.add_note(note, trans)
    obj.add_note(nh)


def apply_facts(db, passed_facts, run_dir):
    """Apply gate-passed facts. Returns (applied, skipped) lists of dicts.
    Re-checks emptiness at apply time (gate saw a slice; DB may have moved)."""
    from gramps.gen.db import DbTxn
    from gramps.gen.lib import (Event, EventRef, EventRoleType,
                                EventType, FamilyRelType)
    applied, skipped = [], []
    stamp = time.strftime("%d %b %Y")

    def _marriage_event(fam):
        for er in fam.get_event_ref_list():
            ev = db.get_event_from_handle(er.ref)
            if ev is not None and ev.get_type() == EventType.MARRIAGE:
                return ev
        return None

    with DbTxn("Genealogy harness apply", db, batch=True) as trans:
        for fact in passed_facts:
            gid, field = str(fact.get("gid")), str(fact.get("field"))
            value = str(fact.get("value")).strip()
            url = str(fact.get("source_url")).strip()
            person = None
            if hasattr(db, "get_person_from_gramps_id"):
                person = db.get_person_from_gramps_id(gid)
            if person is None:
                skipped.append({**fact, "reason": "gid not found at apply time"})
                continue

            if field.startswith("marriage_"):
                if field != "marriage_date":
                    skipped.append({**fact, "reason": "field not supported"})
                    continue
                target_fam = None
                for fh in person.get_family_handle_list():
                    fam = db.get_family_from_handle(fh)
                    if fam is None:
                        continue
                    ev = _marriage_event(fam)
                    if ev is None:
                        target_fam = (fam, Event(), True)
                        break
                    if not _fmt_date(ev).strip():
                        target_fam = (fam, ev, False)
                        break
                if target_fam is None:
                    skipped.append({**fact, "reason": "no family with empty marriage date"})
                    continue
                fam, ev, created = target_fam
                if not _set_date(ev, value):
                    skipped.append({**fact, "reason": "date parse failed"})
                    continue
                fam.set_relationship(FamilyRelType.MARRIED)
                if created:
                    ev.set_type(EventType.MARRIAGE)
                    eh = db.add_event(ev, trans)
                    er = EventRef()
                    er.set_reference_handle(eh)
                    er.set_role(EventRoleType.FAMILY)
                    fam.add_event_ref(er)
                _add_note(db, ev, f"Research-filled {stamp} (harness): {url}", trans)
                db.commit_event(ev, trans)
                db.commit_family(fam, trans)
                applied.append(dict(fact))
                continue

            kind = {"birth": "birth", "death": "death", "burial": "burial"}[field.split("_")[0]]
            ev, _created = _ensure_event(db, person, kind, trans)
            if field.endswith("_date"):
                if _fmt_date(ev).strip():
                    skipped.append({**fact, "reason": "date already set"})
                    continue
                if not _set_date(ev, value):
                    skipped.append({**fact, "reason": "date parse failed"})
                    continue
            else:
                if not _empty_place(ev):
                    skipped.append({**fact, "reason": "place already set"})
                    continue
                pl, _new = _resolve_place(db, value, trans)
                ev.set_place_handle(pl.handle)
            _add_note(db, ev, f"Research-filled {stamp} (harness): {url}", trans)
            db.commit_event(ev, trans)
            db.commit_person(person, trans)
            applied.append(dict(fact))
    return applied, skipped


def apply_persons(db, passed_entries, run_dir):
    """Create gate-passed new persons and link them to their anchor.
    Returns (applied, skipped) dicts."""
    from gramps.gen.db import DbTxn
    from gramps.gen.lib import (Event, EventRef, EventRoleType, EventType,
                                ChildRef, Family, FamilyRelType, Name,
                                Person, Surname)
    applied, skipped = [], []
    stamp = time.strftime("%d %b %Y")

    def gid2person(gid):
        return db.get_person_from_gramps_id(gid)

    # next person id: scan tree for max I-number (headless dbs lack the index)
    max_n = 0
    for ph in db.get_person_handles(sort_handles=False):
        m = re.match(r"^I0*(\d+)$",
                     db.get_person_from_handle(ph).gramps_id or "")
        if m:
            max_n = max(max_n, int(m.group(1)))
    gid_counter = max_n + 1

    with DbTxn("Genealogy harness apply-persons", db, batch=True) as trans:
        for e in passed_entries:
            anchor = gid2person(str(e.get("anchor_gid", "")).strip().upper())
            if anchor is None:
                skipped.append({**e, "reason": "anchor not found at apply time"})
                continue
            name_txt = str(e.get("name", "")).strip()
            tokens = name_txt.split()
            name = Name()
            if len(tokens) > 1:
                name.set_first_name(" ".join(tokens[:-1]))
                sn = Surname()
                sn.set_surname(tokens[-1])
                name.set_surname_list([sn])
            else:
                name.set_first_name(name_txt)
            person = Person()
            person.set_primary_name(name)
            sex = str(e.get("sex", "U")).strip().upper()[:1]
            person.set_gender({"M": Person.MALE,
                               "F": Person.FEMALE}.get(sex, Person.UNKNOWN))
            # optional vital events
            for field, kind in (("birth_date", "birth"), ("death_date", "death")):
                val = str(e.get(field, "")).strip()
                if not val:
                    continue
                ev = Event()
                ev.set_type({"birth": EventType.BIRTH,
                             "death": EventType.DEATH}[kind])
                if not _set_date(ev, val):
                    continue
                eh = db.add_event(ev, trans)
                er = EventRef()
                er.set_reference_handle(eh)
                er.set_role(EventRoleType.PRIMARY)
                if kind == "birth":
                    person.set_birth_ref(er)
                else:
                    person.set_death_ref(er)
                url = str(e.get("source_url", "")).strip()
                _add_note(db, ev, f"Research-filled {stamp} (harness): {url}", trans)
                db.commit_event(ev, trans)
            _add_note(db, person,
                      "Research-added {stamp} (harness) as {rel} of {anchor}: {url}".format(
                          stamp=stamp,
                          rel=e.get("relation"), anchor=anchor.gramps_id,
                          url=e.get("source_url")), trans)
            # assign gid ourselves: headless-loaded dbs have no gid index
            person.gramps_id = "I%04d" % gid_counter
            gid_counter += 1
            ph = db.add_person(person, trans)
            db.commit_person(person, trans)

            relation = str(e.get("relation", "")).lower()
            fam = Family()
            fam.set_relationship(FamilyRelType.MARRIED)
            new_is_male = person.get_gender() == Person.MALE
            anchor_is_male = anchor.get_gender() == Person.MALE
            if relation == "parent":
                # anchor is the child; new person is a parent
                if new_is_male:
                    fam.set_father_handle(ph)
                else:
                    fam.set_mother_handle(ph)
                fam_h = db.add_family(fam, trans)
                anchor.add_parent_family_handle(fam_h)
                db.commit_family(fam, trans)
                db.commit_person(anchor, trans)
            elif relation == "spouse":
                if new_is_male and not anchor_is_male:
                    fam.set_father_handle(ph); fam.set_mother_handle(anchor.handle)
                elif anchor_is_male and not new_is_male:
                    fam.set_father_handle(anchor.handle); fam.set_mother_handle(ph)
                else:
                    fam.set_father_handle(anchor.handle if anchor_is_male else ph)
                    fam.set_mother_handle(ph if anchor_is_male else anchor.handle)
                fam_h = db.add_family(fam, trans)
                anchor.add_family_handle(fam_h)
                person.add_family_handle(fam_h)
                db.commit_family(fam, trans)
                db.commit_person(anchor, trans)
            else:  # child: the NEW person is a child of the anchor
                target_fam = None
                for fh in anchor.get_family_handle_list():
                    fam0 = db.get_family_from_handle(fh)
                    if fam0 is not None and (fam0.get_father_handle()
                                             or fam0.get_mother_handle()):
                        target_fam = fam0
                        break
                cr = ChildRef()
                cr.set_reference_handle(ph)  # new person is the child
                if target_fam is not None:
                    target_fam.add_child_ref(cr)
                    person.add_parent_family_handle(target_fam.handle)
                    db.commit_family(target_fam, trans)
                else:
                    # no existing spouse family: create anchor-as-parent
                    # family and place the new person in it as a child
                    if anchor_is_male:
                        fam.set_father_handle(anchor.handle)
                    else:
                        fam.set_mother_handle(anchor.handle)
                    fam.add_child_ref(cr)
                    fam_h = db.add_family(fam, trans)
                    anchor.add_family_handle(fam_h)
                    person.add_parent_family_handle(fam_h)
                    db.commit_family(fam, trans)
                    db.commit_person(anchor, trans)
                db.commit_person(person, trans)
            applied.append({"gramps_id": person.gramps_id, "name": name_txt,
                            "relation": relation, "anchor": anchor.gramps_id})
    return applied, skipped


def _download_document(url, run_dir):
    """Tier-1 download with verification. Returns (filepath, mime, size)
    or (None, error_reason, 0). Never trusts agent-side downloads."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (genealogy-harness)"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = resp.read(26 * 1024 * 1024)
            if len(data) >= 26 * 1024 * 1024:
                return None, "file too large", 0
    except Exception as exc:
        return None, "download failed: %s" % exc, 0
    ext = _ALLOWED_DOC_TYPES.get(ctype)
    if ext is None:
        ext = _DOC_EXT_FALLBACK.get(os.path.splitext(url.split("?")[0])[1].lower())
    if ext is None and ctype.startswith("text/"):
        return None, "text content — use summary note instead", 0
    if ext is None:
        return None, "unsupported content-type %r" % ctype, 0
    fname = "doc_%s_%s.%s" % (time.strftime("%Y%m%d_%H%M%S"),
                              re.sub(r"[^a-z0-9]+", "-",
                                     os.path.splitext(url.split("?")[0])[1].lower().lstrip("."))[:40],
                              ext)
    path = os.path.join(DATA_DIR, "media")
    os.makedirs(path, exist_ok=True)
    fpath = os.path.join(path, fname)
    with open(fpath, "wb") as f:
        f.write(data)
    return fpath, ctype, len(data)


def apply_documents(db, passed_entries, run_dir):
    """Download + attach research documents as Media or notes.
    File (image/pdf) -> Media object + MediaRef. Text-only -> research note."""
    from gramps.gen.db import DbTxn
    from gramps.gen.lib import Media, MediaRef
    applied, skipped = [], []
    stamp = time.strftime("%d %b %Y")
    with DbTxn("Genealogy harness apply-documents", db, batch=True) as trans:
        for e in passed_entries:
            gid = str(e.get("gid", "")).strip().upper()
            person = db.get_person_from_gramps_id(gid)
            if person is None:
                skipped.append({**e, "reason": "gid not found at apply time"})
                continue
            url = str(e.get("url", "")).strip()
            title = str(e.get("title", "")).strip()
            summary = str(e.get("summary", "")).strip()
            src_type = str(e.get("source_type", "other")).strip() or "other"
            fpath, mime, size = _download_document(url, run_dir)
            if fpath is not None and mime in _ALLOWED_DOC_TYPES:
                media = Media()
                media.set_path(fpath)
                media.set_mime_type(mime)
                media.set_description(title[:200])
                import hashlib
                media.set_checksum(hashlib.sha256(open(fpath, "rb").read()).hexdigest())
                note_txt = ("Research document added {stamp} (harness).\n"
                            "Type: {t}\nSource: {url}\nFile: {f} ({sz} bytes)\n"
                            "{summ}").format(stamp=stamp, t=src_type, url=url,
                                             f=fpath, sz=size, summ=summary)
                _add_note(db, media, note_txt, trans)
                mh = db.add_media(media, trans)
                mref = MediaRef()
                mref.set_reference_handle(mh)
                person.add_media_reference(mref)
                db.commit_media(media, trans)
                db.commit_person(person, trans)
                applied.append({"gid": gid, "title": title, "kind": "media",
                                "file": fpath, "bytes": size, "mime": mime})
            else:
                # fallback: research note with summary + source
                note_txt = ("Research document {stamp} (harness) — {t}\n"
                            "Source: {url}\nDownload: {why}\n\n{summ}").format(
                    stamp=stamp, t=src_type, url=url,
                    why=(mime if fpath is None else "stored outside tree"),
                    summ=summary or "(no text extracted)")
                _add_note(db, person, note_txt, trans)
                db.commit_person(person, trans)
                applied.append({"gid": gid, "title": title, "kind": "note",
                                "url": url,
                                "download_note": mime if fpath is None else ""})
    return applied, skipped


# ---------------------------------------------------------------- receipt

def write_receipt(run_dir, meta, applied, skipped, gate_report):
    receipt = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "meta": meta,
        "gates": {"total": len(gate_report),
                  "passed": sum(1 for g in gate_report if g.passed),
                  "failed": sum(1 for g in gate_report if not g.passed)},
        "applied": applied,
        "counts": {
            "facts": sum(1 for a in applied if "field" in a and "gramps_id" not in a),
            "persons": sum(1 for a in applied if "gramps_id" in a),
            "documents_media": sum(1 for a in applied if a.get("kind") == "media"),
            "documents_note": sum(1 for a in applied if a.get("kind") == "note"),
        },
        "skipped": skipped,
        "gate_report": [g.as_dict() for g in gate_report],
    }
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, "receipt.json")
    with open(path, "w") as f:
        json.dump(receipt, f, indent=2)
    with open(os.path.join(DATA_DIR, "events.jsonl"), "a") as f:
        f.write(json.dumps({"ts": receipt["timestamp"],
                            "target": meta.get("target", ""),
                            "passed": receipt["gates"]["passed"],
                            "failed": receipt["gates"]["failed"],
                            "applied": len(applied),
                            "run_dir": run_dir}) + "\n")
    return path


# ---------------------------------------------------------------- pipeline

def prepare_run(db, person_handle, user_prompt, max_depth=2, log=None):
    """Phase 1 (main thread — touches the db): slice + manifest + prompt.

    Returns (run_dir, dispatch_prompt, target)."""
    log = log or (lambda msg: None)
    os.makedirs(DATA_DIR, exist_ok=True)
    run_dir = os.path.join(DATA_DIR, "run_" + time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(run_dir, exist_ok=True)

    person = db.get_person_from_handle(person_handle)
    target = "%s (%s)" % (person.get_primary_name().get_regular_name(), person.gramps_id)

    log("Slicing subtree around %s (depth %d)..." % (target, max_depth))
    manifest = slice_manifest(db, person_handle, max_depth)
    with open(os.path.join(run_dir, "manifest.txt"), "w") as f:
        f.write(manifest)
    log("Manifest: %d people" % manifest.count("PERSON gid="))

    return run_dir, build_dispatch_prompt(user_prompt, manifest), target


def execute_run(run_dir, prompt, max_turns=60, run_budget=900, log=None):
    """Phase 2 (worker thread — no db access): dispatch agent + parse.

    Returns (parsed entries, agent_exit_code)."""
    log = log or (lambda msg: None)
    log("Dispatching agent (max %d turns, %ds budget)..." % (max_turns, run_budget))
    agent_out, rc = run_agent(prompt, run_dir, max_turns, run_budget)
    log("Agent finished (exit %d, %d chars)" % (rc, len(agent_out)))
    parsed = parse_proposal(agent_out)
    log("Parsed %d proposals" % len(parsed))
    return parsed, rc


def _manifest_index(run_dir):
    """Parse manifest.txt into the per-gid index used by the gates."""
    with open(os.path.join(run_dir, "manifest.txt")) as f:
        manifest = f.read()
    manifest_gids = {}
    relatives = {}
    for block in manifest.split("\n\n"):
        bm = re.match(r"PERSON gid=(\S+) name=([^\n]+)", block)
        if not bm:
            continue
        gid, name = bm.group(1), bm.group(2).strip()
        known, birth_year, own_states = [], None, set()
        rels = []
        for ln in block.split("\n"):
            m2 = re.match(r"\s*(birth|death|burial): date=(.*?) place=(.*)$", ln)
            if m2:
                evname, d, pl = m2.groups()
                if evname == "birth" and d != "MISSING":
                    ym = re.search(r"(1[0-9]{3}|20[0-3][0-9])", d)
                    if ym:
                        birth_year = int(ym.group(1))
                if d != "MISSING":
                    known.append(evname + "_date")
                if pl != "MISSING":
                    known.append(evname + "_place")
                    st = _state_of(pl)
                    if st:
                        own_states.add(st)
                continue
            m3 = re.match(r"\s*(?:spouse|parent|child): gid=(\S+)", ln)
            if m3:
                rels.append(m3.group(1))
        manifest_gids[gid] = {"name": name, "birth_year": birth_year,
                              "known": known, "relatives": rels}
        relatives[gid] = own_states

    for gid, entry in manifest_gids.items():
        ctx = set(relatives.get(gid, set()))
        for rg in entry.get("relatives", []):
            ctx |= relatives.get(rg, set())
        entry["context_states"] = ctx
    return manifest_gids


def finalize_run(db, run_dir, parsed, meta=None, log=None):
    """Phase 3 (main thread — touches the db): gates + apply + receipt.

    Returns the receipt path."""
    log = log or (lambda msg: None)
    facts = [e["entry"] for e in parsed if e["kind"] == "fact"]
    person_entries = [e["entry"] for e in parsed if e["kind"] == "person"]
    doc_entries = [e["entry"] for e in parsed if e["kind"] == "document"]
    log("Parsed %d facts, %d new-person, %d document proposals" % (
        len(facts), len(person_entries), len(doc_entries)))

    manifest_gids = _manifest_index(run_dir)

    gate_report = gate_facts(db, facts, manifest_gids)
    person_report = gate_persons(db, person_entries, manifest_gids)
    doc_report = gate_documents(db, doc_entries, manifest_gids)
    gate_report = gate_report + person_report + doc_report
    passed = [g.fact for g in gate_report if g.passed]
    log("Gates: %d passed / %d rejected" % (len(passed), len(gate_report) - len(passed)))
    for g in gate_report:
        if not g.passed:
            log("  REJECT %s %s %r: %s" % (g.fact.get("gid") or g.fact.get("anchor_gid"),
                                           g.fact.get("field") or g.fact.get("relation")
                                           or g.fact.get("type", ""),
                                           g.fact.get("value") or g.fact.get("name")
                                           or g.fact.get("title", ""), g.reason))

    applied_facts, skipped_facts = apply_facts(db, [g.fact for g in gate_report
                                                    if g.passed and "field" in g.fact],
                                               run_dir)
    applied_persons, skipped_persons = apply_persons(
        db, [g.fact for g in person_report if g.passed], run_dir)
    applied_docs, skipped_docs = apply_documents(
        db, [g.fact for g in doc_report if g.passed], run_dir)
    applied = applied_facts + applied_persons + applied_docs
    skipped = skipped_facts + skipped_persons + skipped_docs
    log("Applied %d facts, %d persons, %d documents (%d skipped at apply time)" % (
        len(applied_facts), len(applied_persons), len(applied_docs), len(skipped)))
    for s in skipped:
        log("  SKIP %s %s: %s" % (s.get("gid") or s.get("anchor_gid"),
                                  s.get("field") or s.get("relation") or s.get("type"),
                                  s.get("reason")))

    meta = dict(meta or {})
    return write_receipt(run_dir, meta, applied, skipped, gate_report)


def run_pipeline(db, person_handle, user_prompt, max_depth=2,
                 max_turns=60, run_budget=900, log=None):
    """Full Tier-1 loop on an open Gramps db. Returns the receipt path.

    Headless convenience: composes prepare_run + execute_run + finalize_run.
    GUI callers should use the phases separately so that all db access
    (phases 1 and 3) stays on the main thread."""
    log = log or (lambda msg: None)
    run_dir, prompt, target = prepare_run(db, person_handle, user_prompt,
                                          max_depth, log)
    parsed, rc = execute_run(run_dir, prompt, max_turns, run_budget, log)
    meta = {"target": target, "person_handle": person_handle,
            "max_depth": max_depth, "agent_exit": rc}
    return finalize_run(db, run_dir, parsed, meta, log)


def _open_tree(tree_name):
    """Open a Gramps family tree by name, headless. Caller must close()."""
    from gramps.gen.dbstate import DbState
    from gramps.gen.db import make_database
    from gramps.gen.config import config
    config.set("database.path", os.path.expanduser(
        "~/.local/share/gramps/grampsdb"))
    from gramps.cli.clidbman import CLIDbManager
    dbstate = DbState()
    dbman = CLIDbManager(dbstate)
    for entry in dbman.family_tree_list():
        name, dirpath = entry[0], entry[1]
        if name == tree_name:
            db = make_database("sqlite")
            db.load(directory=dirpath)
            dbstate.change_database(db)
            return dbstate
    raise SystemExit("tree not found: %s" % tree_name)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Headless genealogy research harness")
    ap.add_argument("--tree", required=True)
    ap.add_argument("--person", required=True, help="Gramps ID of target person, e.g. I0044")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--max-turns", type=int, default=60)
    ap.add_argument("--run-budget", type=int, default=900)
    args = ap.parse_args()
    dbstate = _open_tree(args.tree)
    db = dbstate.db
    person = None
    for ph in db.get_person_handles(sort_handles=False):
        p = db.get_person_from_handle(ph)
        if p.gramps_id == args.person:
            person = p
            break
    if person is None:
        raise SystemExit("person not found: %s" % args.person)
    receipt = run_pipeline(db, person.handle, args.prompt,
                           max_depth=args.depth, max_turns=args.max_turns,
                           run_budget=args.run_budget, log=print)
    print("receipt:", receipt)
    db.close()

