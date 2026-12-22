# Genealogy Research Harness (Gramps plugin)

Two-tier AI research harness for Gramps, mirroring the harness_first
architecture: a frozen Tier-1 core (slice, gate, apply, receipt — zero LLM
logic) and a Tier-2 agent (hermes chat CLI with web tools) that proposes
facts the gates then judge.

## Use from the Gramps GUI

1. Restart Gramps, then open a view that can host gramplets
   (e.g. People view sidebar) and add the "Genealogy Research Harness"
   gramplet.
2. Click a person in the People view — the gramplet shows them as Target.
3. Type a prompt (default: fill missing vital-record facts for this person
   and ancestors), pick Depth (ancestor generations), Turn cap and wall
   Budget, then "Research active person".
4. The log streams progress; when it finishes it prints the receipt path.
   Facts only land if every gate passed; rejected proposals are logged with
   reasons.

## Use headless (same core, no GUI)

    /home/jericho/zion/apps/linux/gramps/venv/bin/python3 \
        ~/.local/share/gramps/gramps60/plugins/GenealogyHarness/core.py \
        --tree "Whittaker filled 2026-12-20" --person I0255 \
        --prompt "research this person, attach documents, fill missing facts" \
        --depth 2 --max-turns 60 --run-budget 900

## What the agent can propose (three entry types)

One JSON array in a single ```facts fenced block, types mixed:

- FACT: {"gid": ..., "field": "birth_date", "value": ..., "source_url": ...}
  for MISSING fields only.
- NEW PERSON: {"type": "person", "anchor_gid": ..., "relation":
  "parent"|"spouse"|"child", "name": ..., "sex": "M"|"F", "birth_date":
  optional, "death_date": optional, "source_url": ...} — created and linked
  into the tree after gating.
- DOCUMENT: {"type": "document", "gid": ..., "title": ..., "url": <direct
  link to image/pdf file>, "summary": <what it says>, "source_type":
  obituary|census|vital-record|newspaper|cemetery|other} — Tier-1 downloads
  the file itself (never trusts the agent's copy), stores it under
  DATA_DIR/media/, attaches it as a Gramps Media object with checksum and a
  source note. Text-only pages become a research note with the summary text.

Media files live in ~/.local/share/gramps/genealogy_harness/media/ and are
referenced by absolute path.

## The gates (Tier 1)

Facts:
- gid must exist in the slice manifest; unknown gids are rejected.
- field must be EMPTY in the slice (re-checked at apply time); existing
  values are never overwritten.
- source_url must be a real http(s) URL.
- dates must parse (GEDCOM style, ABT/EST/BET allowed), year 1000-2035;
  proposed birth year must match the manifest birth year (+-2 exact, +-10
  ABT); death cannot precede birth.
- place state must be consistent with the person's own + relatives' known
  places; ANY conflicting place fact rejects ALL facts for that person
  (wrong-person suspicion cascade).

New people:
- anchor must be in the slice; relation must be parent|spouse|child.
- relationship age sanity vs the anchor's birth year (parent 12-70y older,
  child 12-70y younger, spouse +-60y).
- tree-wide duplicate check: same surname + >=0.8 given-name similarity is
  rejected as a likely duplicate.

Documents:
- gid in slice, real URL, non-empty title. The download itself is verified
  at apply time (image/pdf only, 25 MB cap); failures fall back to a
  research note instead of a media object.

## Receipts and audit

Every run writes to ~/.local/share/gramps/genealogy_harness/:
- run_<ts>/manifest.txt — the exact slice the agent saw
- run_<ts>/dispatch_prompt.txt — the exact agent prompt
- run_<ts>/agent_out.txt — raw agent stdout
- run_<ts>/receipt.json — proposed / passed / rejected / applied / skipped
  plus per-type counts (facts, persons, documents_media, documents_note)
- events.jsonl — one line per run

Applied entries carry provenance notes ("Research-filled <date> (harness):
<url>", "Research-added ... as parent of <gid>: <url>", "Research document
added ...: Source: <url>") so provenance lives in the tree itself.

## Hard-won rules baked in

- Parse ALL fenced blocks + a bare-JSON fallback (agents drop the fence);
  "..."-placeholder example blocks are discarded.
- Wrong-person fills are the classic failure mode (the 1862-California
  Eugene Burris; the Concord-NC Fronia Lacefield). Gates reject on year and
  place-state contradictions; the cascade stops partial wrong-person fills.
- Fill-empty-only: corrections are never made by this harness — do those
  by hand so mistakes stay human-visible.
- Headless-loaded trees have no gramps-id index; new-person IDs are
  computed by scanning for max I-number.
- Gramps 6 API: Person.MALE/FEMALE constants (no GenderType),
  Media.set_mime_type/set_description, Family.set_relationship,
  EventRef.set_reference_handle, Note.set/.text.
