#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026 Gramps Development Team
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
# MA 02110-1301, USA.
#

"""
CrispWeb person pages.

States the individual directory of the site and the profile page of one
person.
"""

import unicodedata
from collections import defaultdict
from decimal import Decimal
from operator import itemgetter

from gramps.gen.config import config
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.display.name import displayer as _nd
from gramps.gen.lib import (
    ChildRefType,
    Date,
    Event,
    FamilyRelType,
    Name,
    Person,
)
from gramps.gen.lib.date import Today
from gramps.gen.plug.report import Bibliography
from gramps.gen.proxy import LivingProxyDb
from gramps.gen.relationship import get_relationship_calculator
from gramps.gen.utils.alive import probably_alive
from gramps.gen.utils.place import conv_lat_lon
from gramps.plugins.lib.libhtml import Html
from gramps.plugins.webreport.common import (
    DROPMASTERS,
    FAMILYLINKS,
    FULLCLEAR,
    GOOGLE_MAPS,
    MARKER_PATH,
    MARKERS,
    AlphabeticIndex,
    _find_death_date,
    create_indexes_pages,
    get_surname_from_person,
    html_escape,
)
from gramps.plugins.webreport.person import PersonPages

from crisp_base import (
    _CRISP_DNA_HIDE_TAG,
    _CRISP_DNA_LINK_TAG,
    CrispBasePage,
    CrispRecordMixin,
    _crisp_alpha_bucket,
    _crisp_alphabet_navigation,
    _crisp_bucket_absent,
    _crisp_index_label,
    _crisp_is_dna_reference,
    _crisp_json_for_script,
    _crisp_living_display_name,
    _crisp_partial_navigation,
    _crisp_person_has_tag,
)

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


class CrispPersonPages(CrispRecordMixin, CrispBasePage, PersonPages):
    """
    Person pages renderer providing compact UTF-8 text trees, an accessible
    document viewer, and semantic note headings.
    """

    def individuallistpage(self, report, the_lang, the_title, ppl_handle_list):
        """
        Builds the individual directory as one page per initial letter. Each
        record is bucketed by the initial of its surname, so the alphabet
        bar of a page resolves to the page of the letter it names. A record
        written in an alphabet of its own files beneath the letter that it
        opens with, a record of CJK, Japanese, or Korean files beneath the
        label of its script, and a record without an initial files beneath
        the bucket that the bar presents as the unknown marker.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        letter_handles, script_keys = self._crisp_bucket_people(
            ppl_handle_list
        )
        self._crisp_build_individual_alpha_pages(
            letter_handles, script_keys
        )

    def _crisp_bucket_people(self, ppl_handle_list):
        """
        Returns the handles of the individual directory bucketed by the
        initial letter of their surname along with the set of script
        labels that the buckets state.
        """
        surname_handle_dict = defaultdict(list)
        for person_handle in ppl_handle_list:
            person = self.r_db.get_person_from_handle(person_handle)
            if person is None:
                continue
            surname = get_surname_from_person(self.r_db, person)
            surname_handle_dict[surname].append(person_handle)

        index = AlphabeticIndex(self.rlocale)
        for surname, handle_list in surname_handle_dict.items():
            index.addRecord(surname, handle_list)

        letter_handles = defaultdict(list)
        script_keys = set()
        index.resetBucketIterator()
        while index.nextBucket():
            if index.bucketRecordCount == 0:
                continue
            letter = index.bucketLabel
            if _crisp_bucket_absent(letter):
                self._crisp_file_absent_bucket(
                    index, letter_handles, script_keys
                )
                continue
            initial = self._crisp_bucket_initial(letter)
            while index.nextRecord():
                for handle in index.recordData or []:
                    letter_handles[initial].append(handle)
        return letter_handles, script_keys

    def _crisp_bucket_initial(self, letter):
        """
        Returns the initial letter that a bucket label opens with.
        """
        base = unicodedata.normalize("NFKD", letter)[0]
        return base.upper() if base.isalpha() else letter

    def _crisp_file_absent_bucket(
        self, index, letter_handles, script_keys
    ):
        """
        Files the records of a bucket whose label states no letter
        beneath the initial letter of each surname and beneath the
        label of its script.
        """
        while index.nextRecord():
            key, is_script = _crisp_alpha_bucket(
                index.recordName,
                unknown_label=self._("International"),
            )
            bucket_key = "" if key is None else key
            if is_script:
                script_keys.add(bucket_key)
            for handle in index.recordData or []:
                letter_handles[bucket_key].append(handle)

    def _crisp_build_individual_alpha_pages(
        self, letter_handles, script_keys
    ):
        """
        Writes the letter pages of the individual directory from the
        bucketed handles, lettered buckets leading, script buckets
        following, and the unknown bucket closing the bar.
        """
        handle_list = []
        for key in sorted(
            letter_handles,
            key=lambda value: (
                2 if value == "" else (1 if value in script_keys else 0),
                self.rlocale.sort_key(value),
            ),
        ):
            label = _crisp_index_label(key, translator=self._)
            records = []
            for handle in letter_handles[key]:
                person = self.r_db.get_person_from_handle(handle)
                if person is None:
                    continue
                records.append((handle, self.get_name(person)))
            if records:
                handle_list.append((label, records))

        index_list = [label for label, dummy_records in handle_list]

        create_indexes_pages(
            self.report,
            "individuals",
            index_list,
            self.part_individuallistpage,
            handle_list,
            locale=self.rlocale,
        )

    def part_individuallistpage(
        self,
        report,
        index_list,
        name,
        letter,
        surname_handle_list,
        part=None,
        subp=None,
        partial_list=None,
    ):
        """
        Renders one letter page of the individual directory: the alphabet
        bar of every letter of the directory, the partial bar of a letter
        that spans several pages, and the roster of the records of the
        letter.
        """
        nav_name = part_name = name
        if part != 0 and subp != 0:
            part_name += str(part)
            nav_name = part_name
        if subp and subp != 0:
            part_name += subp
        output_file, sio = self.report.create_file(part_name)
        listing_page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("Individuals"),
            description=self._crisp_directory_description(
                self._("Individuals")
            ),
        )
        ldatec = 0

        with Html("div", class_="content", id="Individuals") as directory:
            outerwrapper += directory

            alpha_nav = _crisp_alphabet_navigation(
                index_list,
                self.rlocale,
                current=part_name,
                rtl=self.dir,
                new_page="individuals",
                ext=self.ext,
                section_label=self._("Individuals"),
            )
            if alpha_nav:
                directory += alpha_nav

            if part is not None:
                partial_nav = _crisp_partial_navigation(
                    partial_list,
                    self.rlocale,
                    current=part_name,
                    rtl=self.dir,
                    ext=self.ext,
                    new_page=nav_name,
                )
                if partial_nav is not None:
                    directory += Html("div", style="clear: both;")
                    directory += partial_nav

            roster = Html("ul", class_="crisp-person-roster")
            for entry in surname_handle_list:
                person = self.r_db.get_person_from_handle(entry[0])
                if person is None:
                    continue
                if person.get_change_time() > ldatec:
                    ldatec = person.get_change_time()
                roster += self._person_roster_item(person)
            directory += roster

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(listing_page, output_file, sio, ldatec)

    def _person_roster_item(self, person):
        """
        Returns one row of the individual roster, holding the link of the
        record and the capsule of its lifespan. The capsule stands one
        space beyond the name that it follows.
        """
        item = Html("li", inline=True)
        item += self.new_person_link(
            person.get_handle(), uplink=False, person=person
        )
        capsule = self._lifespan_capsule(person)
        if capsule is not None:
            item += " "
            item += capsule
        return item

    def _crisp_summary_portrait(self):
        """
        Returns the portrait of the individual under render as the image
        of the record, or None when the record states no portrait. The
        portrait resolves strictly from an explicit marker on the record,
        with no fallback to the order of the gallery, so an unmarked
        record states no portrait.
        """
        return self._crisp_record_portrait(
            self.person, alt_text=self.page_title
        )

    def display_ind_general(self):
        """
        Returns the title of the subject and the summary section of the
        individual under render: one card that states the portrait, the
        names, the identity, the vital dates, and the tags of the record
        as a definition list. The page title states the name of the
        subject alone. Citations attached to the person record itself
        appear on the primary name row of the summary card rather than
        beside the page title, so they stay with the facts that state
        them. The primary name is labelled as the primary name when
        editorial nicknames or alternate name forms accompany it, and a
        secondary nickname carries the single word label of its own tier.
        """
        self.page_title = self.sort_name
        section_title = Html(
            "h2", html_escape(self.page_title), inline=True
        )

        section, body = self._crisp_section("summary", self._("Summary"))
        layout = Html("div", class_="crisp-summary-layout")
        body += layout

        portrait = self._crisp_summary_portrait()
        if portrait is not None:
            layout += portrait

        summary = Html("dl", class_="crisp-summary")
        layout += summary

        primary_name = self.person.get_primary_name()
        incl_private = bool(
            self.report.options.get("incl_private", False)
        )
        alternate_names = [
            name
            for name in self.person.get_alternate_names()
            if incl_private or not getattr(name, "private", False)
        ]
        tiered_names = bool(alternate_names) or bool(
            primary_name.get_nick_name()
        )

        self._crisp_person_name_rows(
            primary_name, alternate_names, tiered_names, summary
        )
        self._crisp_person_identity_rows(summary)

        return section_title, self._dna_link_note(self.person), section

    def _crisp_person_name_rows(
        self, primary_name, alternate_names, tiered_names, summary
    ):
        """
        Appends the row of the primary name and the rows of the alternate
        names to the summary list of the individual under render.
        """
        first_name = primary_name.get_first_name()
        for name in [primary_name] + alternate_names:
            is_primary = name is primary_name
            if is_primary and tiered_names:
                label = self._("Name")
            else:
                label = self._(name.get_type().xml_str())
            value = self._crisp_name_value(name, is_primary)
            self._crisp_summary_row(summary, label, value)
            self._crisp_name_extra_rows(name, first_name, summary)

    def _crisp_name_value(self, name, is_primary):
        """
        Returns the value of one name row of the summary card: the name
        form with the citations and the notes that the name states.
        """
        living = _crisp_living_display_name(
            name, self.report.options, self._
        )
        if living is not None:
            pname = html_escape(living)
        else:
            pname = html_escape(_nd.display_name(name))
        if pname[:2] == ", ":
            pname = pname[2:]
        if not is_primary:
            date_text = self.rlocale.get_date(name.date)
            if date_text:
                pname = date_text + ": " + pname

        value = Html("div", pname, class_="crisp-name-value")
        if is_primary:
            name_citations = list(
                dict.fromkeys(
                    list(name.get_citation_list())
                    + list(self.person.get_citation_list())
                )
            )
        else:
            name_citations = list(name.get_citation_list())
        cite = self._render_cite(name_citations)
        if cite is not None:
            value += cite
        notelist = name.get_note_list()
        if notelist:
            unordered = Html("ul", class_="crisp-name-notes")
            for note_handle in notelist:
                note = self.r_db.get_note_from_handle(note_handle)
                if note:
                    unordered += Html(
                        "li", self.get_note_format(note, True)
                    )
            value += unordered
        return value

    def _crisp_name_extra_rows(self, name, first_name, summary):
        """
        Appends the call name row and the nickname row of one name to
        the summary list, each distinct from the first name of the
        primary name.
        """
        call_name = name.get_call_name()
        if call_name and call_name != first_name:
            self._crisp_summary_row(
                summary, self._("Call Name"), html_escape(call_name)
            )

        nick_name = name.get_nick_name()
        if nick_name and nick_name != first_name:
            self._crisp_summary_row(
                summary, self._("Nickname"), html_escape(nick_name)
            )

    def _crisp_person_identity_rows(self, summary):
        """
        Appends the identity rows of the individual under render to the
        summary list: the Gramps ID, the gender, the vital dates, and the
        tags of the record.
        """
        person_gid = self.person.get_gramps_id()
        if not self.noid and person_gid:
            self._crisp_summary_row(
                summary, self._("Gramps ID"), person_gid
            )

        gender = self._(self.gender_map[self.person.gender])
        self._crisp_summary_row(summary, self._("Gender"), gender)

        self._crisp_vital_summary_rows(summary)

        tags = self._crisp_tag_chips(
            self.person, exclude=(_CRISP_DNA_LINK_TAG,)
        )
        if tags is not None:
            self._crisp_summary_row(summary, self._("Tags"), tags)

    def _crisp_vital_summary_rows(self, summary):
        """
        Appends the birth row and the death row of the individual under
        render to the summary list where the record states the date.
        """
        birth_date, p_birth = self._crisp_birth_row_values()
        death_date, p_death = self._crisp_death_row_values()
        if birth_date and birth_date is not Date.EMPTY:
            self._crisp_summary_row(summary, self._("Birth"), p_birth)
        if death_date and death_date is not Date.EMPTY:
            self._crisp_summary_row(summary, self._("Death"), p_death)

    def _crisp_event_place_text(self, event):
        """
        Returns the locality of an event as the summary states it, or an
        empty string when the event states no place.
        """
        if event.get_place_handle():
            return self._crisp_event_place_display(
                self.r_db.get_place_from_handle(event.get_place_handle()),
                event,
            )
        return ""

    def _crisp_birth_row_values(self):
        """
        Returns the birth date and the birth statement of the individual
        under render for its summary row.
        """
        birth_date = Date.EMPTY
        birth_ref = self.person.get_birth_ref()
        birth = None
        p_birth = ""
        if birth_ref:
            birth = self.r_db.get_event_from_handle(birth_ref.ref)
            if birth:
                birth_date = birth.get_date_object()
                p_birth = self._crisp_event_place_text(birth)

        if p_birth:
            p_birth = "%(bdat)s, %(pbirth)s" % {
                "bdat": self.rlocale.get_date(birth_date),
                "pbirth": p_birth,
            }
        elif birth_ref and birth:
            p_birth = self.rlocale.get_date(birth_date)
        return birth_date, p_birth

    def _crisp_death_row_values(self):
        """
        Returns the death date and the death statement of the individual
        under render for its summary row.
        """
        death = None
        death_ref = self.person.get_death_ref()
        p_death = ""
        if death_ref:
            death = self.r_db.get_event_from_handle(death_ref.ref)
            if death:
                p_death = self._crisp_event_place_text(death)

        death_date = _find_death_date(self.r_db, self.person)
        if p_death:
            p_death = "%(ddat)s, %(pdeath)s" % {
                "ddat": self.rlocale.get_date(death_date),
                "pdeath": p_death,
            }
        elif death_ref and death:
            p_death = self.rlocale.get_date(death_date)
        return death_date, p_death

    def _dna_link_note(self, person):
        """
        Returns the quiet line of a record that DNA confirms as a relative
        whose documentary connection the tree does not state, or None
        where the record carries no such mark. The mark is a tag of the
        record, so the researcher states the claim and the site infers
        nothing, and the line stands once in place of the chip of that
        tag.
        """
        if not self._crisp_person_has_named_tag(
            person, _CRISP_DNA_LINK_TAG
        ):
            return None
        return Html(
            "div",
            self._(
                "Related by DNA. No documented connection has been "
                "found so far."
            ),
            class_="crisp-meta-note crisp-dna-link-note",
        )

    def display_ind_events(self, place_lat_long):
        """
        Returns the events of the individual under render as one roster of
        event rows. The type of an event leads its row with the citation
        markers that support it, the date and the place share the line
        beneath it, and the description, the attributes, the participants,
        and the notes follow. The places of the events resolve into the
        family map of the page.
        """
        event_ref_list = self.person.get_event_ref_list()
        if not event_ref_list:
            return None

        cards = []
        names = self._event_subject_names()
        for event_ref in sorted(event_ref_list, key=self.sort_by_event_date):
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            if self._crisp_event_hidden(event):
                continue
            cards.append(
                self._render_event_card(
                    event,
                    event_ref,
                    place_lat_long,
                    names=names,
                )
            )
        if not cards:
            return None

        section, body = self._crisp_section("events", self._("Events"))
        roster = Html("ul", class_="crisp-event-roster")
        for card in cards:
            roster += card
        body += roster
        return section

    def _event_subject_names(self):
        """
        Returns the name forms that the rows of the events section already
        state, so a description that only repeats them is suppressed.
        """
        return tuple(self._person_name_forms(getattr(self, "person", None)))

    def individualpage(self, report, the_lang, the_title, person):
        """
        Renders the individual page from the record of the database view.
        The page states the summary, the notes, the events, the
        relationships, the parents, the ordinances, the addresses, the
        gallery, the attributes, the web links, the associations, the
        family map, the pedigree, the ancestor tree, and the sources of
        the person, and it writes the family map page of the person
        through the CrispWeb map serializer. The gathered media
        references stay in the state of the renderer, so the record of the
        database view stays read-only.
        """
        self._crisp_init(report, the_lang, the_title, person.get_gramps_id())
        place_lat_long = []
        self._current_person = person
        self._crisp_media_refs = self._collect_media_refs(person)

        self.gender_map = {
            Person.MALE: self._("male"),
            Person.FEMALE: self._("female"),
            Person.OTHER: self._("other"),
            Person.UNKNOWN: self._("unknown"),
        }

        self.person = person
        self.bibli = Bibliography()
        self.sort_name = self.get_name(person)
        self.name = self.get_name(person)

        date = self.person.get_change_time()

        self.familymappages = self.report.options["familymappages"]
        self.placemappages = self.report.options["placemappages"]
        self.mapservice = self.report.options["mapservice"]
        self.googleopts = self.report.options["googleopts"]
        self.googlemapkey = self.report.options["googlemapkey"]
        self.stamenopts = self.report.options["stamenopts"]

        self.birthorder = self.report.options["birthorder"]

        self.rel_class = get_relationship_calculator(
            reinit=True, clocale=self.rlocale
        )

        output_file, sio = self.report.create_file(
            person.get_handle(), "ppl"
        )
        self.uplink = True
        result = self.write_header(
            self.sort_name,
            description=self._crisp_person_description(self.person),
        )
        indivdetpage, dummy_head, dummy_body, outerwrapper = result

        with Html(
            "div", class_="content", id="IndividualDetail"
        ) as individualdetail:
            outerwrapper += individualdetail

            name, dna_link, summary = self.display_ind_general()
            if dna_link is None:
                individualdetail += (name, summary)
            else:
                individualdetail += (name, dna_link, summary)

            if self.report.options["notes"]:
                notelist = person.get_note_list()
                sect8 = self.display_note_list(notelist, Person)
                if sect8 is not None:
                    individualdetail += sect8

            self._crisp_individual_events_and_families(
                place_lat_long, individualdetail
            )
            self._crisp_individual_subsections(
                place_lat_long, individualdetail
            )

        footer = self.write_footer(date)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(indivdetpage, output_file, sio, date)

    def _crisp_individual_events_and_families(self, place_lat_long,
                                              individualdetail):
        """
        Appends the events, the center person, the parents, and the
        relationships sections to the detail container of the page.
        """
        sect2 = self.display_ind_events(place_lat_long)
        if sect2 is not None:
            individualdetail += sect2

        if self.report.options["relation"]:
            sect3 = self.display_ind_center_person()
            if sect3 is not None:
                individualdetail += sect3

        sect4 = self.display_ind_parents()
        if sect4 is not None:
            individualdetail += sect4

        relationships = self.display_relationships(
            self.person, place_lat_long
        )
        if relationships is not None:
            individualdetail += relationships

    def _crisp_individual_subsections(self, place_lat_long,
                                      individualdetail):
        """
        Appends the ordinances, the addresses, the gallery, the late
        notes, the attributes, the web links, the associations, the DNA
        card, the family map, the pedigree, and the sources to the detail
        container of the page.
        """
        sections = (
            self.display_lds_ordinance(self.person),
            self.display_addr_list(self.person.get_address_list(), True),
            self.disp_add_img_as_gallery(
                self._crisp_gallery_media_list(), self.person
            ),
            self._crisp_late_note_section(),
            self._crisp_attribute_section(),
            self.display_url_list(self.person.get_url_list()),
            self._crisp_association_section(),
            self.display_ind_dna(self.person),
            self._crisp_family_map_section_of_page(place_lat_long),
            self.display_ind_pedigree(),
            self._crisp_source_section(),
        )
        for section in sections:
            if section is not None:
                individualdetail += section

    def _crisp_gallery_media_list(self):
        """
        Returns the media references of the gallery of the individual
        under render, with the media of its unions and of its events when
        the report states those sections separately.
        """
        person = self.person
        media_list = person.get_media_list()[:]

        if not self.inc_families:
            for handle in person.get_family_handle_list():
                family = self.r_db.get_family_from_handle(handle)
                if family:
                    media_list += family.get_media_list()
                    for evt_ref in family.get_event_ref_list():
                        event = self.r_db.get_event_from_handle(
                            evt_ref.ref
                        )
                        if event:
                            media_list += event.get_media_list()

        if not self.inc_events:
            for evt_ref in person.get_primary_event_ref_list():
                event = self.r_db.get_event_from_handle(evt_ref.ref)
                if event:
                    media_list += event.get_media_list()
        return media_list

    def _crisp_late_note_section(self):
        """
        Returns the notes of the individual under render for a report
        that states its notes after the gallery, or None.
        """
        if self.report.options["notes"]:
            return None
        return self.display_note_list(self.person.get_note_list(), Person)

    def _crisp_attribute_section(self):
        """
        Returns the attributes section of the individual under render, or
        None when the record states no attribute.
        """
        attrlist = self._crisp_filter_attrs(
            self.person.get_attribute_list()
        )
        if not attrlist:
            return None
        attrsection, attrtable = self.display_attribute_header()
        self.display_attr_list(attrlist, attrtable)
        return attrsection

    def _crisp_association_section(self):
        """
        Returns the association roster of the individual under render, or
        None when the record states no documentary association. A DNA
        match of a kit states its own card, so the roster states no match
        of a kit in any state of the thresholds. A DNA association whose
        subject or partner carries the hiding tag, or whose subject or
        partner counts as living under the living settings of the report,
        states no row, because the withheld or redacted record states no
        DNA card that would carry the match. A DNA association that no
        kit states and that no rule withholds keeps its row and its notes
        as an ordinary association.
        """
        kits = self.report._crisp_dna_data()["by_handle"]
        own_kit = self.person.handle in kits
        subject_hidden = _crisp_person_has_tag(
            self.r_db, self.person, _CRISP_DNA_HIDE_TAG
        )
        subject_living = self.report._crisp_dna_living(self.person.handle)
        assocs = []
        for person_ref in self.person.get_person_ref_list():
            target = self.r_db.get_person_from_handle(person_ref.ref)
            withheld = (
                own_kit
                or person_ref.ref in kits
                or subject_hidden
                or _crisp_person_has_tag(
                    self.r_db, target, _CRISP_DNA_HIDE_TAG
                )
                or subject_living
                or self.report._crisp_dna_living(person_ref.ref)
            )
            if withheld and _crisp_is_dna_reference(
                self.r_db, person_ref
            ):
                continue
            assocs.append(person_ref)
        if not assocs:
            return None
        return self.display_ind_associations(assocs)

    def _crisp_family_map_section_of_page(self, place_lat_long):
        """
        Returns the family map section of the individual under render,
        writing the family map page first, or None when the record
        states no place or the report states no family map page.
        """
        if not place_lat_long:
            return None
        if not self.report.options["familymappages"]:
            return None
        sfname = self.report.cur_fname
        self._person_family_map_page(self.person, place_lat_long)
        section = self._person_family_map_section(self.person)
        self.report.cur_fname = sfname
        return section

    def _crisp_source_section(self):
        """
        Returns the sources section of the individual under render, or
        None when the report states no sources.
        """
        if not self.report.options["inc_sources"]:
            return None
        return self.display_ind_sources(self.person)

    def _person_family_map_section(self, person):
        """
        Returns the family map section of a person page as one card
        whose band is the map link of the person, so the page reaches
        the map page of the person through the clean link serializer and
        no row inside the card repeats the name of the band.
        """
        person_handle = person.get_handle()
        url = self.report.build_url_fname_html(
            person_handle, "maps", True
        )
        self.report.fam_link[person_handle] = url
        familymap, _body = self._crisp_section(
            "familymap",
            self._("Family Map"),
            with_body=False,
            band_link=url,
        )
        return familymap

    def _crisp_person_tracelife_links(self, links, person, ref, event):
        """
        Returns the popup markup of one event of a person as an encoded
        script string. The base page states the shared formatting of the
        popup, and the event states its link on the page of the record.
        """
        return self._crisp_tracelife_links(
            links, person, ref, event, inc_events=True
        )

    def _create_family_tracelife(
        self, tracelife, placetitle, latitude, longitude, seq_, links
    ):
        """
        Returns the marker list of one place of a family map page. The
        title of the place states as document text, so the popup of the
        marker never renders the markup of a record name, and as an
        encoded string, so the list is valid script whatever text a
        record holds. The family links option of the map service states
        its coordinates alone.
        """
        placetitle = html_escape(str(placetitle or ""))
        if self.mapservice == "Google":
            if self.googleopts == "FamilyLinks":
                tracelife += """
    new google.maps.LatLng(%s, %s),""" % (
                    latitude,
                    longitude,
                )
            elif self.googleopts in ["Drop", "Markers"]:
                tracelife += """
    [%s, %s, %s, %d, %s],""" % (
                    _crisp_json_for_script(placetitle),
                    latitude,
                    longitude,
                    seq_,
                    links,
                )
        else:
            tracelife += """
    [%f, %f, %s, %s],""" % (
                float(longitude),
                float(latitude),
                _crisp_json_for_script(placetitle),
                links,
            )
        return tracelife

    def _person_family_map_page(self, person, place_lat_long):
        """
        Writes the family map page of a person. The page states the
        coordinate bounds, the zoom level, the marker list, the roster of
        the places that its events state, the popup containers, the payload
        of the configured map service, and the footer of the site, and it
        states no description paragraph.
        """
        if not place_lat_long:
            return

        output_file, sio = self.report.create_file(
            person.get_handle(), "maps"
        )
        self.uplink = True
        result = self.write_header(
            self._("Family Map"),
            description=self._crisp_record_description(
                self.sort_name, self._("Family Map")
            ),
        )
        familymappage, head, body, outerwrapper = result

        number_markers = len(place_lat_long)
        (minx, maxx, miny, maxy, midx_, midy_, zoomlevel) = (
            self._crisp_family_map_bounds(place_lat_long)
        )

        place_lat_long = sorted(place_lat_long, key=itemgetter(2))

        head += self._crisp_family_map_head()

        tracelife, latitude, longitude = self._crisp_family_map_tracelife(
            person, place_lat_long, number_markers
        )
        tracelife += "];"

        with Html(
            "div", class_="content", id="FamilyMapDetail"
        ) as mapdetail:
            outerwrapper += mapdetail

            mapdetail += Html(
                "h2",
                html_escape(self._("Tracking %s") % self.get_name(person)),
                inline=True,
            )

            if self.mapservice != "Google":
                switcher = self._crisp_map_switcher_html()
                if switcher is not None:
                    mapdetail += switcher

            mapdetail += self._crisp_family_map_canvas()
            mapdetail += self._crisp_family_map_places_roster(
                place_lat_long
            )

            mapdetail += self._crisp_family_map_script(
                tracelife, midx_, midy_, zoomlevel, latitude, longitude
            )

            if self.mapservice == "Google" and self.googleopts == "Drop":
                mapdetail += Html(
                    "button",
                    self._("Drop Markers"),
                    id="drop",
                    onclick="drop()",
                    inline=True,
                )

        body.attr = 'id ="FamilyMap"'

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(familymappage, output_file, sio, 0)

    def _crisp_family_map_bounds(self, place_lat_long):
        """
        Returns the coordinate bounds of the markers of a family map page
        along with its center and its zoom level.
        """
        minx, maxx = Decimal("0.00000001"), Decimal("0.00000001")
        miny, maxy = Decimal("0.00000001"), Decimal("0.00000001")
        xwidth, yheight = [], []
        midx_, midy_, dummy_spanx, spany = [None] * 4

        if len(place_lat_long) > 1:
            for latitude, longitude, _dummy_title, _dummy_h, _dummy_e in (
                place_lat_long
            ):
                latitude, longitude = conv_lat_lon(
                    latitude, longitude, "D.D8"
                )
                xwidth.append(latitude)
                yheight.append(longitude)
            xwidth.sort()
            yheight.sort()

            minx = xwidth[0] if xwidth[0] else minx
            maxx = xwidth[-1] if xwidth[-1] else maxx
            minx, maxx = Decimal(minx), Decimal(maxx)
            midx_ = str(Decimal((minx + maxx) / 2))

            miny = yheight[0] if yheight[0] else miny
            maxy = yheight[-1] if yheight[-1] else maxy
            miny, maxy = Decimal(miny), Decimal(maxy)
            midy_ = str(Decimal((miny + maxy) / 2))

            midx_, midy_ = conv_lat_lon(midx_, midy_, "D.D8")

            spany = int(maxy - miny)

        zoomlevel = self._crisp_family_map_zoom(spany)
        return minx, maxx, miny, maxy, midx_, midy_, zoomlevel

    def _crisp_family_map_zoom(self, span):
        """
        Returns the zoom level of a family map whose markers span the
        stated number of degrees of latitude.
        """
        if span in (-3, -2, -1, 0, 1, 2, 3):
            return 6
        if span in (-4, -5, -6, -7, 4, 5, 6, 7):
            return 6
        if span in (-8, -9, -10, -11, 8, 9, 10, 11):
            return 5
        if span in (
            -11, -12, -13, -14, -15, -16, -17,
            11, 12, 13, 14, 15, 16, 17,
        ):
            return 4
        return 3

    def _crisp_family_map_head(self):
        """
        Returns the head markup of a family map page for the configured
        map service.
        """
        if self.mapservice == "Google":
            src_js = GOOGLE_MAPS + "api/js"
            if self.googlemapkey:
                src_js += "?key=" + self.googlemapkey
            return Html("script", src=src_js, inline=True)
        return self._crisp_ol_assets()

    def _crisp_family_map_tracelife(self, person, place_lat_long,
                                    number_markers):
        """
        Returns the marker payload of a family map page along with the
        latitude and the longitude of its last marker.
        """
        tracelife = "["
        latitude = longitude = None
        if number_markers > 0:
            seq_ = 0
            old_place_title = ""
            links = "''"
            for index in range(number_markers):
                (
                    latitude,
                    longitude,
                    placetitle,
                    dummy_handle,
                    event,
                ) = place_lat_long[index]
                evthdle = event.get_handle()
                bkref_list = self.report.bkref_dict[Event][evthdle]
                if not bkref_list:
                    seq_ += 1
                    continue
                if (
                    placetitle != old_place_title
                    and old_place_title != ""
                    and index != 0
                ):
                    (
                        lat,
                        lng,
                        dummy_title,
                        dummy_phandle,
                        dummy_evt,
                    ) = place_lat_long[index - 1]
                    tracelife = self._create_family_tracelife(
                        tracelife,
                        old_place_title,
                        lat,
                        lng,
                        seq_,
                        links,
                    )
                    old_place_title = placetitle
                    links = "''"
                for ref in bkref_list:
                    links = self._crisp_person_tracelife_links(
                        links,
                        person,
                        ref,
                        event,
                    )
                old_place_title = placetitle
                seq_ += 1
            tracelife = self._create_family_tracelife(
                tracelife, placetitle, latitude, longitude, seq_, links
            )
        return tracelife, latitude, longitude

    def _crisp_family_map_canvas(self):
        """
        Returns the canvas and the popup containers of a family map page
        as the markup that the detail container states.
        """
        parts = []
        with Html("div", id="map_canvas") as canvas:
            parts.append(canvas)

        if self.mapservice == "Google":
            with Html("div", id="popup") as popup:
                parts.append(popup)
        else:
            with Html(
                "div", id="popup", class_="ol-popup"
            ) as popup:
                parts.append(popup)
                popup += Html(
                    "a",
                    href="#",
                    id="popup-closer",
                    class_="ol-popup-closer",
                    **{"aria-label": self._("Close")},
                )
                popup += Html(
                    "div", id="popup-title", class_="ol-popup-title"
                )
                popup += Html(
                    "div",
                    id="popup-content",
                    class_="ol-popup-content",
                )
            with Html(
                "div", id="tooltip", class_="ol-popup"
            ) as tooltip:
                parts.append(tooltip)
                tooltip += Html("div", id="tooltip-content")
        return tuple(parts)

    def _crisp_family_map_places_roster(self, place_lat_long):
        """
        Returns the section card of the places that the events of a
        person state, one event card per place in date order.
        """
        section, section_body = self._crisp_section(
            "references", self._("Places on this map")
        )
        roster = Html("ul", class_="crisp-event-roster")
        section_body += roster

        for (
            _dummy_latitude,
            _dummy_longitude,
            placetitle,
            handle,
            event,
        ) in sorted(
            place_lat_long,
            key=lambda evt: evt[4].get_date_object(),
        ):
            card = Html("li", class_="crisp-event-card")
            roster += card

            date_text = self.rlocale.get_date(event.get_date_object())
            if date_text:
                card += Html(
                    "span",
                    date_text,
                    class_="crisp-event-date",
                    inline=True,
                )
                card += " "

            card += self.place_link(handle, placetitle, uplink=True)
            card += " "
            card += Html(
                "span",
                html_escape(self._crisp_event_label(event)),
                class_="crisp-event-meta",
                inline=True,
            )
        return section

    def _crisp_family_map_script(self, tracelife, midx_, midy_,
                                 zoomlevel, latitude, longitude):
        """
        Returns the script element of a family map page for the
        configured map service and marker payload.
        """
        jsc = Html("script", indent=False)
        marker_path = self.report.build_url_image(
            "marker.png", "images", self.uplink
        )

        if self.mapservice == "Google":
            jsc += MARKER_PATH % marker_path
            jsc += self._crisp_family_map_google_payload(
                tracelife, midx_, midy_, zoomlevel, latitude, longitude
            )
        else:
            jsc += self._crisp_family_map_ol_payload(
                tracelife, midx_, midy_, zoomlevel, latitude, longitude,
                marker_path,
            )
        return jsc

    def _crisp_family_map_google_payload(self, tracelife, midx_, midy_,
                                         zoomlevel, latitude, longitude):
        """
        Returns the Google Maps payload of a family map page for the
        configured marker options.
        """
        if midy_ is None:
            center = (latitude, longitude, int(10))
        else:
            center = (midx_, midy_, zoomlevel)
        template = {
            "FamilyLinks": FAMILYLINKS,
            "Drop": DROPMASTERS,
        }.get(self.googleopts, MARKERS)
        return template % (tracelife, *center)

    def _crisp_family_map_ol_payload(self, tracelife, midx_, midy_,
                                     zoomlevel, latitude, longitude,
                                     marker_path):
        """
        Returns the OpenLayers payload of a family map page centered on
        the mid coordinate of its markers or on its only marker.
        """
        if midy_ is None:
            lat_s, lon_s = conv_lat_lon(latitude, longitude, "D.D8")
            center_lat = float(lat_s)
            center_lon = float(lon_s)
            center_zoom = 10
        else:
            center_lat = float(midx_)
            center_lon = float(midy_)
            center_zoom = zoomlevel
        return self._crisp_ol_map_script(
            "markers",
            tracelife,
            center_lon,
            center_lat,
            center_zoom,
            marker_path,
        )

    def _format_tree_date(self, event):
        """
        Returns the full localized date of an event for a text tree
        line. A date that the locale cannot state falls back to the
        date of the report, and an event without a date states no
        date.
        """
        if event is None:
            return ""
        date = event.get_date_object()
        if date is None or date.is_empty():
            return ""
        date_text = self.rlocale.get_date(date)
        if date_text:
            return date_text
        if hasattr(self.report, "get_date"):
            return self.report.get_date(event) or ""
        return ""

    def _crisp_event_summary_parts(self, event):
        """
        Returns the localized date and locality of one event as a list
        of parts, or an empty list when the event states neither.
        """
        if event is None:
            return []
        parts = []
        date_text = self._format_tree_date(event)
        if date_text:
            parts.append(date_text)
        loc = self._get_place_locality(event.get_place_handle(), event)
        if loc:
            parts.append(loc)
        return parts

    def _crisp_vital_event_summary(self, event_ref, label_str):
        """
        Returns the summary of one vital event: the stated abbreviation
        followed by the localized date and locality of the event, or an
        empty string when the event states neither or the report hides
        its type.
        """
        if not event_ref:
            return ""
        event = self.r_db.get_event_from_handle(event_ref.ref)
        if not event:
            return ""
        if self._crisp_event_hidden(event):
            return ""
        parts = self._crisp_event_summary_parts(event)
        if not parts:
            return ""
        return label_str + " " + " ".join(parts)

    def _crisp_fallback_vital_summary(self, person, birth):
        """
        Returns the summary of the first non-hidden fallback vital event
        of a person, such as a baptism for a birth or a burial for a
        death, with the abbreviation that Gramps states for the event.
        An event that states neither a date nor a locality is skipped.
        """
        for event_ref in person.get_primary_event_ref_list():
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            if self._crisp_event_hidden(event):
                continue
            event_type = event.get_type()
            if birth:
                matches = event_type.is_birth_fallback()
            else:
                matches = event_type.is_death_fallback()
            if not matches:
                continue
            parts = self._crisp_event_summary_parts(event)
            if not parts:
                continue
            label = event_type.get_abbreviation()
            return label + " " + " ".join(parts)
        return ""

    def _format_vital_summary(self, person):
        """
        Returns the full localized vital dates and localities of a
        person as a parenthetical summary:
        (b. 1 Jan 1900 Berlin - d. 31 Dec 1970 Berlin).
        Objects withheld by the database proxies are absent from the
        database view and therefore produce no summary. A birth or a
        death that is absent or hidden falls back to the first fallback
        event of the record.
        """
        if person is None:
            return ""

        parts = []

        # Translators: abbreviation for born
        birth = self._crisp_vital_event_summary(
            person.get_birth_ref(), self._("b.")
        )
        if not birth:
            birth = self._crisp_fallback_vital_summary(person, True)
        if birth:
            parts.append(birth)

        # Translators: abbreviation for died
        death = self._crisp_vital_event_summary(
            person.get_death_ref(), self._("d.")
        )
        if not death:
            death = self._crisp_fallback_vital_summary(person, False)
        if death:
            parts.append(death)

        if parts:
            return " (" + " - ".join(parts) + ")"
        return ""

    def _get_union_label(self, fam, fam_num=None):
        """
        Returns the union prefix tag and full localized marriage date
        of a family. Standard relationship types resolve through their
        integer enumeration values, so the result is independent of
        the interface language. The earliest non-hidden marriage event
        supplies the date, and a union of unknown type states the
        unknown tag.
        """
        relationship = int(fam.get_relationship())
        lead = self._partnership_event(fam)
        has_marriage_event = lead is not None
        marriage_date = ""
        if lead is not None:
            marriage_date = self._format_tree_date(lead[0])

        tag = None
        if relationship == FamilyRelType.UNMARRIED:
            # Translators: short union prefix in descendant tree
            tag = self._("unm")
        elif relationship == FamilyRelType.CIVIL_UNION:
            # Translators: short union prefix in descendant tree
            tag = self._("civ")
        elif relationship == FamilyRelType.CUSTOM:
            custom = str(fam.get_relationship()).strip()
            if custom.casefold() == "none":
                # Translators: short union prefix in descendant tree
                tag = self._("none")
            elif custom and custom.casefold() != "custom":
                safe_custom = html_escape(custom)
                num_suffix = (
                    f" {fam_num}" if fam_num is not None else ""
                )
                date_text = (
                    f" {marriage_date}" if marriage_date else ""
                )
                return f"{safe_custom}{num_suffix}.{date_text} "
            else:
                # Translators: short union prefix in descendant tree
                tag = self._("unk")
        elif (
            relationship == FamilyRelType.MARRIED
            or has_marriage_event
        ):
            # Translators: short union prefix in descendant tree
            tag = self._("m")
        else:
            # Translators: short union prefix in descendant tree
            tag = self._("unk")

        number = str(fam_num) if fam_num is not None else ""
        date_text = f" {marriage_date}" if marriage_date else ""
        return f"{tag}{number}.{date_text} "

    def _crisp_child_relations(self, family, person):
        """
        Returns the father and mother relations that a parental family
        states for a person as integer ChildRefType values, or a pair
        of unknown relations when the family states no reference to the
        person.
        """
        handle = person.get_handle()
        for child_ref in family.get_child_ref_list():
            if child_ref.ref == handle:
                return (
                    int(child_ref.get_father_relation()),
                    int(child_ref.get_mother_relation()),
                )
        return (
            int(ChildRefType.UNKNOWN),
            int(ChildRefType.UNKNOWN),
        )

    def _crisp_select_parent_family(self, person, biological_only=False):
        """
        Returns the handle of the parental family that the ancestor tree
        follows for a person. A biological selection picks the first
        visible family with a birth relation and no stepchild relation.
        Otherwise the main parental family leads when it is visible and
        non-stepchild, then the first visible non-stepchild family, then
        the first visible family.
        """
        if person is None:
            return None
        candidates = []
        for fam_h in person.get_parent_family_handle_list():
            fam = self.r_db.get_family_from_handle(fam_h)
            if fam is None:
                continue
            frel, mrel = self._crisp_child_relations(fam, person)
            candidates.append((fam_h, frel, mrel))
        if biological_only:
            for fam_h, frel, mrel in candidates:
                rels = (frel, mrel)
                if (
                    int(ChildRefType.BIRTH) in rels
                    and int(ChildRefType.STEPCHILD) not in rels
                ):
                    return fam_h
            return None
        main_h = person.get_main_parents_family_handle()
        for fam_h, frel, mrel in candidates:
            if fam_h != main_h:
                continue
            if int(ChildRefType.STEPCHILD) in (frel, mrel):
                continue
            return fam_h
        for fam_h, frel, mrel in candidates:
            if int(ChildRefType.STEPCHILD) not in (frel, mrel):
                return fam_h
        if candidates:
            return candidates[0][0]
        return None

    def _crisp_parental_label(self, person, biological_only=False):
        """
        Returns the relation label of a person beneath a non-birth
        parental family, such as (adopted), (foster), or (stepchild),
        or an empty string when the selected family is a birth family.
        """
        fam_h = self._crisp_select_parent_family(
            person, biological_only=biological_only
        )
        if not fam_h:
            return ""
        fam = self.r_db.get_family_from_handle(fam_h)
        if fam is None:
            return ""
        frel, mrel = self._crisp_child_relations(fam, person)
        rels = (frel, mrel)
        if int(ChildRefType.ADOPTED) in rels:
            return " (" + self._("adopted") + ")"
        if int(ChildRefType.FOSTER) in rels:
            return " (" + self._("foster") + ")"
        if int(ChildRefType.STEPCHILD) in rels:
            return " (" + self._("stepchild") + ")"
        return ""

    def _render_ancestor_node(
        self, handle, current_depth, max_depth, path_stack=None,
        biological_only=False
    ):
        """
        Recursively builds an ancestor subtree to the stated depth. The
        traversal carries the handles of the branch that it descends, so
        a record that occurs twice on one branch states a visible loop
        notice rather than looping, and a shared ancestor of two
        separate branches remains renderable, because each branch
        resolves its own path.
        """
        if path_stack is None:
            path_stack = set()
        if not handle or current_depth > max_depth:
            return [], -1
        if handle in path_stack:
            return [(
                "",
                None,
                self._("[Circular reference loop detected]"),
            )], 0

        person = self.r_db.get_person_from_handle(handle)
        if not person:
            return [], -1

        current_stack = set(path_stack)
        current_stack.add(handle)

        father_h, mother_h = self._crisp_ancestor_node_parents(
            person, current_depth, max_depth, biological_only
        )

        top_lines, top_root = self._render_ancestor_node(
            father_h, current_depth + 1, max_depth, current_stack
        )
        bot_lines, bot_root = self._render_ancestor_node(
            mother_h, current_depth + 1, max_depth, current_stack
        )

        node_suffix = self._crisp_parental_label(
            person, biological_only=biological_only
        )
        return self._crisp_ancestor_branch_lines(
            top_lines, top_root, bot_lines, bot_root, handle, node_suffix
        )

    def _crisp_ancestor_node_parents(self, person, current_depth,
                                     max_depth, biological_only=False):
        """
        Returns the handles of the father and the mother of a person at
        the stated depth: the parents of the parental family that the
        ancestor tree follows for that person.
        """
        father_h = None
        mother_h = None

        if current_depth < max_depth:
            fam_h = self._crisp_select_parent_family(
                person, biological_only=biological_only
            )
            if fam_h:
                fam = self.r_db.get_family_from_handle(fam_h)
                if fam:
                    father_h = fam.get_father_handle()
                    mother_h = fam.get_mother_handle()
        return father_h, mother_h

    def _crisp_ancestor_branch_lines(self, top_lines, top_root, bot_lines,
                                     bot_root, handle, node_suffix=""):
        """
        Returns the lines of one ancestor node and the index of its focal
        line: the branch of the father leads, the focal person follows,
        and the branch of the mother closes.
        """
        lines = []

        # 1. Father (top) lines
        if top_root != -1:
            for i, (prefix, p_h, suffix) in enumerate(top_lines):
                if i < top_root:
                    branch = "        "
                elif i == top_root:
                    branch = "┌── "
                else:
                    branch = "│       "
                lines.append((branch + prefix, p_h, suffix))

        # 2. Focal person line
        focal_index = len(lines)
        lines.append(("", handle, node_suffix))

        # 3. Mother (bottom) lines
        if bot_root != -1:
            for i, (prefix, p_h, suffix) in enumerate(bot_lines):
                if i < bot_root:
                    branch = "│       "
                elif i == bot_root:
                    branch = "└── "
                else:
                    branch = "        "
                lines.append((branch + prefix, p_h, suffix))

        return lines, focal_index

    def _append_tree_node(
        self, pre_el, prefix, person_handle, partner_label="",
        suffix="", literal_text=None
    ):
        """
        Appends the connector, the person link, and the vital summary to
        pre_el without indentation tabs. A line without a person handle
        states the literal text in place of the link.
        """
        if not person_handle:
            if literal_text:
                if prefix:
                    pre_el += prefix
                pre_el += literal_text + "\n"
            return
        person = self.r_db.get_person_from_handle(person_handle)
        if not person:
            return

        link_el = self.new_person_link(
            person_handle, uplink=True, person=person
        )
        vital_str = self._format_vital_summary(person)

        if prefix:
            pre_el += prefix
        if partner_label:
            pre_el += partner_label

        pre_el += link_el

        if vital_str:
            pre_el += vital_str
        if suffix:
            pre_el += suffix
        pre_el += "\n"

    def _build_ancestor_section(
        self, focal_person, biological_only=False,
        section_id="ancestors", title=None, open_option="open_ancestors"
    ):
        """
        Returns the ancestor section for the configured depth, or None
        when the ancestor tree option is disabled, when no parent family
        exists, or when the tree holds only the focal person. The tree
        rests behind a disclosure bar, and a report that states the tree
        open states the tree alone on the card, without a bar.
        """
        if not self.report.options.get("inc_ancestors", True):
            return None

        focal_handle = focal_person.get_handle()
        max_depth = self.report.options.get("anc_depth", 4)

        fam_h = self._crisp_select_parent_family(
            focal_person, biological_only=biological_only
        )
        if not fam_h:
            return None

        lines, focal_index = self._render_ancestor_node(
            focal_handle, 1, max_depth,
            biological_only=biological_only
        )
        if focal_index < 0 or len(lines) <= 1:
            return None

        if title is None:
            title = self._("Ancestors")
        anc_div, body = self._crisp_section(
            section_id,
            title,
            collapsible=True,
            open_card=bool(
                self.report.options.get(open_option, False)
            ),
        )

        pre = Html("pre", class_="lean-tree", inline=True)

        for prefix, p_h, suffix in lines:
            if p_h is None:
                self._append_tree_node(
                    pre, prefix, None, literal_text=suffix
                )
            else:
                self._append_tree_node(
                    pre, prefix, p_h, suffix=suffix
                )

        body += pre
        return anc_div

    def _build_bio_ancestor_section(self, focal_person):
        """
        Returns a second ancestor section that follows the birth
        parental family of an adopted or foster child, or None when the
        focal person has no distinct visible biological parental family.
        """
        primary_h = self._crisp_select_parent_family(focal_person)
        if not primary_h:
            return None
        primary = self.r_db.get_family_from_handle(primary_h)
        if primary is None:
            return None
        frel, mrel = self._crisp_child_relations(primary, focal_person)
        rels = (frel, mrel)
        if (
            int(ChildRefType.ADOPTED) not in rels
            and int(ChildRefType.FOSTER) not in rels
        ):
            return None
        bio_h = self._crisp_select_parent_family(
            focal_person, biological_only=True
        )
        if not bio_h or bio_h == primary_h:
            return None
        return self._build_ancestor_section(
            focal_person,
            biological_only=True,
            section_id="bio-ancestors",
            title=self._("Biological Ancestors"),
        )

    def _crisp_living_redacted(self):
        """
        Returns True when the report replaces living names with the
        private placeholder, so the descendant tree collapses living
        branches.
        """
        mode = int(
            self.report.options.get(
                "living_people", LivingProxyDb.MODE_INCLUDE_ALL
            )
        )
        return mode == LivingProxyDb.MODE_REPLACE_COMPLETE_NAME

    def _crisp_is_redacted(self, person):
        """
        Returns True when a person record holds the redacted living name
        that the database proxies state.
        """
        if person is None or not self._crisp_living_redacted():
            return False
        name = person.get_primary_name()
        if name is None:
            return False
        first = (name.get_first_name() or "").strip()
        primary = name.get_primary_surname()
        last = (primary.get_surname() or "").strip() if primary else ""
        given_text = config.get("preferences.private-given-text")
        surname_text = config.get("preferences.private-surname-text")
        given_names = set()
        if given_text:
            given_names = {
                given_text,
                glocale.translation.gettext(given_text),
                self._(given_text),
            }
        surname_names = set()
        if surname_text:
            surname_names = {
                surname_text,
                glocale.translation.gettext(surname_text),
                self._(surname_text),
            }
        return (
            bool(first) and first in given_names
        ) or (
            bool(last) and last in surname_names
        )

    def _crisp_visible_spouse(self, person_handle, family):
        """
        Returns the handle of the other partner of a union when the
        database states that partner, or None.
        """
        father = family.get_father_handle()
        mother = family.get_mother_handle()
        if father == person_handle:
            spouse_h = mother
        elif mother == person_handle:
            spouse_h = father
        else:
            spouse_h = mother or father
        if not spouse_h:
            return None
        if self.r_db.get_person_from_handle(spouse_h) is None:
            return None
        return spouse_h

    def _crisp_visible_children(self, family, parent_handle=None):
        """
        Returns the visible non-stepchild children of a family in birth
        order, each paired with a relation suffix for an adopted or a
        foster child. A stated parent decides the relation suffix, and
        the relation that both parents state decides it otherwise.
        """
        entries = []
        father_handle = family.get_father_handle()
        mother_handle = family.get_mother_handle()
        for child_ref in family.get_child_ref_list():
            child_h = child_ref.ref
            child = self.r_db.get_person_from_handle(child_h)
            if child is None:
                continue
            frel = int(child_ref.get_father_relation())
            mrel = int(child_ref.get_mother_relation())
            rels = (frel, mrel)
            if int(ChildRefType.STEPCHILD) in rels:
                continue
            rel = None
            if parent_handle is not None:
                if parent_handle == father_handle:
                    rel = frel
                elif parent_handle == mother_handle:
                    rel = mrel
            if rel is not None:
                if rel == int(ChildRefType.ADOPTED):
                    suffix = " (" + self._("adopted") + ")"
                elif rel == int(ChildRefType.FOSTER):
                    suffix = " (" + self._("foster") + ")"
                else:
                    suffix = ""
            elif int(ChildRefType.ADOPTED) in rels:
                suffix = " (" + self._("adopted") + ")"
            elif int(ChildRefType.FOSTER) in rels:
                suffix = " (" + self._("foster") + ")"
            else:
                suffix = ""
            entries.append((child, suffix))
        entries.sort(key=lambda item: self._birth_sort_key(item[0]))
        return [
            (child.get_handle(), suffix) for child, suffix in entries
        ]

    def _render_descendant_nodes(
        self, person_handle, pre_el, prefix="", is_last=True,
        path_stack=None, current_depth=1, max_depth=0, state=None,
        suffix=""
    ):
        """
        Compiles the descendant tree lines of a branch directly into
        pre_el. Repeated people and families state a cross-reference in
        place of a second expansion, and every child branch renders
        directly without collapsing the living siblings of a path.
        """
        if path_stack is None:
            path_stack = set()
        if state is None:
            state = {
                "seen_people": set(),
                "seen_families": set(),
                "rendered_descendant": False,
            }

        branch = "└── " if is_last else "├── "

        if person_handle in path_stack:
            pre_el += prefix + branch + self._(
                "[Circular reference loop detected]"
            ) + "\n"
            if current_depth > 1:
                state["rendered_descendant"] = True
            return

        person = self.r_db.get_person_from_handle(person_handle)
        if not person:
            return

        seen_people = state["seen_people"]
        seen_families = state["seen_families"]

        if person_handle in seen_people:
            self._append_tree_node(
                pre_el,
                prefix + branch,
                person_handle,
                suffix=suffix + " (" + self._("see above") + ")",
            )
            if current_depth > 1:
                state["rendered_descendant"] = True
            return

        seen_people.add(person_handle)
        if current_depth > 1:
            state["rendered_descendant"] = True

        self._append_tree_node(
            pre_el, prefix + branch, person_handle, suffix=suffix
        )

        if max_depth > 0 and current_depth >= max_depth:
            return

        child_prefix = prefix + ("    " if is_last else "│   ")

        fam_handles = person.get_family_handle_list()
        if not fam_handles:
            return

        visible_fams = []
        for fam_h in fam_handles:
            fam = self.r_db.get_family_from_handle(fam_h)
            if fam is None:
                continue
            spouse_h = self._crisp_visible_spouse(
                person_handle, fam
            )
            children = self._crisp_visible_children(
                fam, parent_handle=person_handle
            )
            if not spouse_h and not children:
                continue
            visible_fams.append((fam, spouse_h, children))

        visible_fams.sort(
            key=lambda item: self._marriage_sort_key(item[0])
        )
        num_fams = len(visible_fams)

        union_prefix = child_prefix
        child_stack = set(path_stack)
        child_stack.add(person_handle)

        for fam_idx, (fam, spouse_h, children) in enumerate(
            visible_fams
        ):
            has_more_fams = fam_idx < (num_fams - 1)
            fam_h = fam.get_handle()
            fam_num = (fam_idx + 1) if num_fams > 1 else None
            partner_label = self._get_union_label(fam, fam_num)

            if fam_h in seen_families:
                if spouse_h:
                    self._append_tree_node(
                        pre_el,
                        union_prefix,
                        spouse_h,
                        partner_label=partner_label,
                        suffix=" (" + self._("see above") + ")",
                    )
                else:
                    pre_el += (
                        union_prefix
                        + partner_label
                        + self._("Unknown")
                        + " (" + self._("see above") + ")"
                        + "\n"
                    )
                continue

            seen_families.add(fam_h)

            if spouse_h:
                self._append_tree_node(
                    pre_el,
                    union_prefix,
                    spouse_h,
                    partner_label=partner_label,
                )
            elif num_fams > 1:
                pre_el += (
                    union_prefix + partner_label + self._("Unknown")
                    + "\n"
                )

            render_children = [
                (child_h, child_suffix)
                for child_h, child_suffix in children
            ]

            for c_idx, (child_h, child_suffix) in enumerate(
                render_children
            ):
                is_last_child = (c_idx == len(render_children) - 1)
                c_is_last = is_last_child and not has_more_fams
                self._render_descendant_nodes(
                    child_h,
                    pre_el,
                    union_prefix,
                    c_is_last,
                    child_stack,
                    current_depth + 1,
                    max_depth,
                    state,
                    child_suffix,
                )

    def _build_descendant_section(self, focal_person):
        """
        Returns the descendant section, or None when the descendant tree
        is disabled, when the depth is one generation, or when no
        descendant line is rendered beneath the focal person. The tree
        rests behind a disclosure bar, and a report that states the tree
        open states the tree alone on the card, without a bar.
        """
        if not self.report.options.get("inc_descendants", True):
            return None

        focal_handle = focal_person.get_handle()
        max_depth = self.report.options.get("desc_depth", 0)
        if max_depth == 1:
            return None

        pre = Html("pre", class_="lean-tree", inline=True)
        state = {
            "seen_people": set(),
            "seen_families": set(),
            "rendered_descendant": False,
        }
        self._render_descendant_nodes(
            focal_handle,
            pre,
            prefix="",
            is_last=True,
            path_stack=set(),
            current_depth=1,
            max_depth=max_depth,
            state=state,
        )
        if not state["rendered_descendant"]:
            return None

        desc_div, body = self._crisp_section(
            "descendants",
            self._("Descendants"),
            collapsible=True,
            open_card=bool(
                self.report.options.get("open_descendants", False)
            ),
        )

        body += pre
        return desc_div

    def display_ind_pedigree(self, *args, **kwargs):
        """
        Returns the ancestor and descendant tree containers for the
        individual under render, or None when neither tree applies.
        """
        person = None
        if args and isinstance(args[0], Person):
            person = args[0]
        if person is None:
            person = getattr(self, "_current_person", None)
        if person is None:
            person = getattr(self, "person", None)
        if person is None:
            return None

        container = Html("div", class_="lean-tree-container")
        has_section = False

        anc_section = self._build_ancestor_section(person)
        if anc_section is not None:
            container += anc_section
            has_section = True

        bio_section = self._build_bio_ancestor_section(person)
        if bio_section is not None:
            container += bio_section
            has_section = True

        desc_section = self._build_descendant_section(person)
        if desc_section is not None:
            container += desc_section
            has_section = True

        if not has_section:
            return None
        return container

    def display_tree(self, *args, **kwargs):
        """
        Returns None so that the graphic box ancestor tree is not
        emitted.
        """
        return None

    def display_ind_ancestors(self, *args, **kwargs):
        """
        Returns None so that alternative graphic ancestor renderings
        are not emitted.
        """
        return None

    def display_ancestor_tree(self, *args, **kwargs):
        """
        Returns None so that alternative graphic tree renderings are
        not emitted.
        """
        return None

    def _ancestor_tree(self, *args, **kwargs):
        """
        Returns None so that internal graphic ancestor tree builders
        produce no output.
        """
        return None

    def _dna_subject(self, person):
        """
        Returns the DNA kit that the record states, together with the
        matches of that kit, or None where the record states no kit or
        states a kit without a match.
        """
        data = self.report._crisp_dna_data()
        subject = data["by_handle"].get(person.handle)
        if subject is None or not subject["matches"]:
            return None
        return subject

    def _dna_relative(self, person):
        """
        Returns the record as a relative that the kits of the site match,
        or None where no kit states a match with it.
        """
        data = self.report._crisp_dna_data()
        return data["relatives"].get(person.handle)

    def display_ind_dna(self, person):
        """
        Returns the DNA card of a record: the card of the kit that the
        record states, or the card of the kits that match a record that
        states no kit. A kit that publishes under an alias states no card
        on the page of its record, so a restricted page never links to an
        anonymous kit. A record that states no DNA match states no card.
        """
        if person is None:
            return None
        subject = self._dna_subject(person)
        if subject is not None:
            if subject.get("anonymous"):
                return None
            return self._dna_subject_card(subject)
        relative = self._dna_relative(person)
        if relative is not None:
            return self._dna_relative_card(relative)
        return None

    def _dna_subject_card(self, subject):
        """
        Returns the DNA card of a tested kit: the line that reaches the
        directory page of the kit, and the matches of the kit as one
        roster ordered from the closest to the distantest. The band of the
        card is the control of the card and states the count of the
        matches, so the card opens and closes from the band that names it
        and no second control repeats it.
        """
        matches = sorted(
            subject["matches"], key=self._crisp_dna_sort_key
        )
        title = "%s (%d)" % (self._("DNA Matches"), len(matches))
        section, body = self._crisp_section(
            "dna",
            title,
            collapsible=True,
            open_card=bool(self.report.options.get("open_dna", False)),
        )
        line = self._dna_directory_line(subject)
        if line is not None:
            body += line
        if subject.get("note"):
            body += Html(
                "div",
                html_escape(subject["note"]),
                class_="crisp-meta-note",
            )
        roster = Html("ul", class_="crisp-person-roster crisp-dna-roster")
        for match in matches:
            roster += self._crisp_dna_row(match, uplink=True)
        body += roster
        return section

    def _dna_directory_line(self, subject):
        """
        Returns the line that reaches the directory page of a tested kit
        from the page of the kit, or None where the site states no page
        for that kit. The line states no name, because the band of the
        card already states the record.
        """
        url = self._crisp_dna_page_url(subject)
        if url is None:
            return None
        line = Html("div", class_="crisp-meta-note")
        line += Html(
            "a",
            self._("See this kit in the DNA directory."),
            href=url,
            inline=True,
        )
        return line

    def _dna_relative_card(self, relative):
        """
        Returns the DNA card of a match relative: the kits of the site
        that match the record as one roster ordered from the closest to
        the distantest. The band of the card is the control of the card
        and states the count of the kits.
        """
        entries = relative["kits"]
        title = "%s (%d)" % (self._("DNA Matches"), len(entries))
        section, body = self._crisp_section(
            "dna",
            title,
            collapsible=True,
            open_card=bool(self.report.options.get("open_dna", False)),
        )
        body += self._dna_kit_rows(entries)
        return section

    def _dna_kit_rows(self, entries):
        """
        Returns the family kits that a record matches as one roster,
        ordered from the closest to the distantest.
        """
        roster = Html("ul", class_="crisp-person-roster crisp-dna-roster")
        for entry in sorted(
            entries,
            key=lambda item: self._crisp_dna_sort_key(item["match"]),
        ):
            roster += self._crisp_dna_kit_line(
                entry, uplink=True, as_row=True
            )
        return roster

    def _render_association_entry(self, person_ref):
        """
        Returns one association of a record as a row holding the relation
        that the reference states, the link of the associated person, the
        lifespan of that person, the page detail of the citation, the
        citations that support the reference, and the notes of the
        reference. The capsule of the lifespan stands one space beyond
        the name that it follows, and the page detail and the citation
        marker follow the capsule, so all of them stand on the heading
        line rather than beneath the note cards.
        """
        entry = Html("li")

        relation = person_ref.get_relation()
        if relation:
            entry += Html(
                "span",
                html_escape(relation) + ":",
                class_="crisp-relation",
                inline=True,
            )
            entry += " "

        entry += self.new_person_link(person_ref.ref, uplink=True)

        person = self.r_db.get_person_from_handle(person_ref.ref)
        if person is not None:
            capsule = self._lifespan_capsule(person)
            if capsule is not None:
                entry += " "
                entry += capsule

        citation_handles = list(person_ref.get_citation_list())
        detail = self._association_citation_detail(citation_handles)
        if detail is not None:
            entry += " "
            entry += detail

        cite = self._render_cite(citation_handles)
        if cite is not None:
            entry += " "
            entry += cite

        for note_card in self._crisp_note_cards(
            person_ref.get_note_list(), Person
        ):
            entry += note_card

        return entry

    def display_ind_associations(self, assoclist):
        """
        Returns the associated people of the individual under render as
        one card holding a row per association: the relation, the person,
        the lifespan of that person, the page detail of the citation, the
        citations that support the reference, and the notes of the
        reference.
        """
        if not assoclist:
            return None

        section, body = self._crisp_section(
            "associations", self._("Associated people")
        )
        roster = Html(
            "ul",
            class_="crisp-person-roster crisp-associations",
        )
        body += roster
        for person_ref in assoclist:
            roster += self._render_association_entry(person_ref)
        return section

    def display_relationships(self, individual, place_lat_long):
        """
        Returns the family section of an individual as one card per
        family union, titled in the singular for a single union and in
        the plural for several. Every card is compiled from the family
        records of the database view.
        """
        family_list = individual.get_family_handle_list()
        if not family_list:
            return None

        cards = []
        families = []
        for family_handle in family_list:
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            families.append(family)
        families.sort(key=self._marriage_sort_key)
        total = len(families)
        for index, family in enumerate(families, start=1):
            cards.append(
                self._render_family_card(
                    individual,
                    family,
                    place_lat_long,
                    union_index=index if total > 1 else None,
                )
            )
        if not cards:
            return None

        if total == 1:
            banner = self._("Family")
            fam_url = self._crisp_family_page_url(families[0])
            if fam_url:
                banner = Html("a", banner, href=fam_url, inline=True)
        else:
            banner = self._("Families")
        section, body = self._crisp_section("families", banner)
        for card in cards:
            body += card
        return section

    def display_ind_center_person(self):
        """
        Returns the relationship of the individual under render to the
        center person of the report as one card, or None when the report
        states no center person, when that person is filtered from the
        site, or when the report resolves no relationship. The header band
        names the person that the relationship is stated against, and the
        body states the relationship as a sentence.
        """
        center_person = self.r_db.get_person_from_gramps_id(
            self.report.options["pid"]
        )
        if center_person is None:
            return None

        if (
            int(self.report.options["living_people"])
            != LivingProxyDb.MODE_INCLUDE_ALL
        ):
            if probably_alive(center_person, self.r_db, Today()):
                return None

        relationship = self.rel_class.get_one_relationship(
            self.r_db, center_person, self.person
        )
        if not relationship:
            return None

        living = _crisp_living_display_name(
            center_person.get_primary_name(), self.report.options, self._
        )
        if living is not None:
            center_name = living
        else:
            name = Name(center_person.get_primary_name())
            name.set_display_as(self.report.options["name_format"])
            center_name = _nd.display_name(name)

        section, body = self._crisp_section(
            "relation", html_escape(self._("Relation to %s") % center_name)
        )
        body += Html("p", html_escape(relationship), inline=True)
        return section

    def display_ind_parents(self):
        """
        Returns the parents and siblings of the individual under render as
        a roster of relation, name, and lifespan entries, compiled from
        the parental families of the record. A single parental family
        states one roster. Several parental families each state a titled
        roster beneath a sub-heading, and the profile subject is marked
        by the weight of its text alone.
        """
        parent_list = self.person.get_parent_family_handle_list()
        if not parent_list:
            return None

        blocks = self._parent_entries(parent_list)
        if not blocks:
            return None

        section, body = self._crisp_section("parents", self._("Parents"))
        for block in blocks:
            body += block
        return section

    def _parent_entries(self, parent_list):
        """
        Returns the blocks of the parents and siblings roster, compiled
        from the parental families of the individual under render. A
        single parental family states one roster. Several parental
        families each state a titled roster beneath a sub-heading, and
        the children of a parent's other unions attach to the roster of
        the parental family that holds the shared parent when the report
        states half siblings.
        """
        birthmother, birthfather = self.rel_class.get_birth_parents(
            self.r_db, self.person
        )
        parent_roles = self._crisp_parent_role_map(parent_list)
        seen = {self.person.get_handle()}
        count = len(parent_list)

        if count > 1:
            blocks = []
            for idx, family_handle in enumerate(parent_list, 1):
                family = self.r_db.get_family_from_handle(family_handle)
                if family is None:
                    continue
                entries = []
                self._render_parent_family_entries(
                    birthmother, birthfather, family, entries, True,
                    parent_roles=parent_roles,
                )
                for child_ref in family.get_child_ref_list():
                    if child_ref.ref:
                        seen.add(child_ref.ref)
                if self.report.options["showhalfsiblings"]:
                    self._render_step_family_entries(
                        family_handle, seen, entries
                    )
                if not entries:
                    continue
                label = self._crisp_parent_family_label(family, idx)
                blocks.append(
                    Html(
                        "h4",
                        html_escape(label),
                        class_="crisp-parent-family-title",
                        inline=True,
                    )
                )
                roster = Html(
                    "ul",
                    class_="crisp-person-roster crisp-parents",
                )
                for entry in entries:
                    roster += entry
                blocks.append(roster)
            return blocks

        entries = []
        first = True
        for family_handle in parent_list:
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            self._render_parent_family_entries(
                birthmother, birthfather, family, entries, first,
                parent_roles=parent_roles,
            )
            first = False
            for child_ref in family.get_child_ref_list():
                if child_ref.ref:
                    seen.add(child_ref.ref)

        if self.report.options["showhalfsiblings"]:
            for family_handle in parent_list:
                self._render_step_family_entries(
                    family_handle, seen, entries
                )
        if not entries:
            return []
        roster = Html(
            "ul",
            class_="crisp-person-roster crisp-parents",
        )
        for entry in entries:
            roster += entry
        return [roster]

    def _crisp_parent_family_label(self, family, idx):
        """
        Returns the sub-heading label of one parental family of a person
        with several parental families, naming the relation that the
        family states for the focal person.
        """
        relations = self._crisp_focal_relations(family) or (None, None)
        rels = tuple(int(rel) for rel in relations if rel is not None)
        if int(ChildRefType.ADOPTED) in rels:
            return self._("Parents %d (Adoptive)") % idx
        if int(ChildRefType.FOSTER) in rels:
            return self._("Parents %d (Foster)") % idx
        if int(ChildRefType.BIRTH) in rels:
            return self._("Parents %d (Birth)") % idx
        if int(ChildRefType.STEPCHILD) in rels:
            return self._("Parents %d (Stepfamily)") % idx
        return self._("Parents %d") % idx

    def _crisp_focal_relations(self, family):
        """
        Returns the father and mother relations of the focal person
        within a family as an integer pair, or None when the family
        holds no child reference to the focal person.
        """
        handle = self.person.get_handle()
        for child_ref in family.get_child_ref_list():
            if child_ref.ref == handle:
                return (
                    int(child_ref.get_father_relation()),
                    int(child_ref.get_mother_relation()),
                )
        return None

    def _crisp_child_relation_label(self, relation, is_father):
        """
        Returns the parent role label for a focal child from the
        ChildRefType relation that a family states for one parent, or
        None when the relation states no specific role.
        """
        rel = int(relation)
        if rel == int(ChildRefType.ADOPTED):
            if is_father:
                return self._("Adoptive father")
            return self._("Adoptive mother")
        if rel == int(ChildRefType.FOSTER):
            if is_father:
                return self._("Foster father")
            return self._("Foster mother")
        if rel == int(ChildRefType.STEPCHILD):
            if is_father:
                return self._("Stepfather")
            return self._("Stepmother")
        if rel == int(ChildRefType.BIRTH):
            if is_father:
                return self._("Father")
            return self._("Mother")
        return None

    def _crisp_parent_is_father(self, parent_handle, default_is_father):
        """
        Returns True when the parent record is male and False when it is
        female, falling back to the stated slot when the record is absent
        or states another gender.
        """
        parent = self.r_db.get_person_from_handle(parent_handle)
        if parent is not None and parent.gender == Person.MALE:
            return True
        if parent is not None and parent.gender == Person.FEMALE:
            return False
        return default_is_father

    def _crisp_parent_role_map(self, parent_list):
        """
        Returns a mapping from parent handle to the role label that the
        focal person's own parental families state for that parent, used
        where a family is rendered in which the focal person is not a
        child.
        """
        best = {}
        priority = {
            int(ChildRefType.BIRTH): 4,
            int(ChildRefType.ADOPTED): 3,
            int(ChildRefType.FOSTER): 2,
            int(ChildRefType.STEPCHILD): 1,
        }
        for family_handle in parent_list:
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            relations = self._crisp_focal_relations(family)
            if relations is None:
                continue
            frel, mrel = relations
            for parent_handle, rel, default_is_father in (
                (family.get_father_handle(), frel, True),
                (family.get_mother_handle(), mrel, False),
            ):
                if not parent_handle:
                    continue
                is_father = self._crisp_parent_is_father(
                    parent_handle, default_is_father
                )
                label = self._crisp_child_relation_label(
                    rel, is_father
                )
                if label is None:
                    continue
                rank = priority.get(int(rel), 0)
                if (
                    parent_handle not in best
                    or rank > best[parent_handle][0]
                ):
                    best[parent_handle] = (rank, label)
        return {
            handle: label for handle, (_rank, label) in best.items()
        }

    def _render_parent_family_entries(
        self, birthmother, birthfather, family, entries, first=False,
        shared_parent_handle=None, parent_roles=None
    ):
        """
        Appends the parents and the siblings of one parental family to
        entries, marking the first entry of a further parental family so
        that the family resolves beneath a hairline.
        """
        pending_class = "" if first else "crisp-family-start"
        relations = self._crisp_focal_relations(family)
        if relations is not None:
            frel, mrel = relations
        else:
            frel, mrel = None, None

        father_handle = family.get_father_handle()
        if father_handle:
            entries.append(
                self._crisp_parent_entry_for_role(
                    family,
                    father_handle,
                    birthfather,
                    frel,
                    self._crisp_parent_is_father(father_handle, True),
                    shared_parent_handle,
                    parent_roles,
                    pending_class,
                )
            )
            pending_class = ""

        mother_handle = family.get_mother_handle()
        if mother_handle:
            entries.append(
                self._crisp_parent_entry_for_role(
                    family,
                    mother_handle,
                    birthmother,
                    mrel,
                    self._crisp_parent_is_father(mother_handle, False),
                    shared_parent_handle,
                    parent_roles,
                    pending_class,
                )
            )
            pending_class = ""

        children = []
        for child_ref in family.get_child_ref_list():
            child = self.r_db.get_person_from_handle(child_ref.ref)
            if child is None:
                continue
            children.append((child, child_ref))
        children.sort(key=lambda item: self._birth_sort_key(item[0]))
        for child_ref in (item[1] for item in children):
            entry = self._crisp_sibling_entry(
                family, child_ref, pending_class
            )
            if entry is None:
                continue
            entries.append(entry)
            pending_class = ""

    def _crisp_parent_entry_for_role(
        self, family, parent_handle, birth_parent, relation,
        is_father, shared_parent_handle, parent_roles, pending_class
    ):
        """
        Returns one parent entry of the roster for the stated role. The
        role resolves from the ChildRef relation of the focal person
        within the family, or from the focal person's own parental
        family when the rendered family is a step family that shares the
        parent.
        """
        reln = None
        if relation is not None:
            reln = self._crisp_child_relation_label(relation, is_father)
        if reln is None:
            if (
                shared_parent_handle
                and parent_handle == shared_parent_handle
                and parent_roles
                and parent_handle in parent_roles
            ):
                reln = parent_roles[parent_handle]
            elif (
                shared_parent_handle
                and parent_handle != shared_parent_handle
            ):
                reln = (
                    self._("Stepfather")
                    if is_father
                    else self._("Stepmother")
                )
            elif parent_handle == birth_parent:
                reln = (
                    self._("Father")
                    if is_father
                    else self._("Mother")
                )
            elif self.step_or_not(family, parent_handle):
                reln = (
                    self._("Stepfather")
                    if is_father
                    else self._("Stepmother")
                )
            else:
                reln = ""
        return self._render_parent_entry(
            parent_handle, reln, pending_class
        )

    def _crisp_sibling_entry(self, family, child_ref, pending_class=""):
        """
        Returns one sibling entry of the roster with the relation of the
        child to the individual under render, or None when the database
        view withholds the child.
        """
        child = self.r_db.get_person_from_handle(child_ref.ref)
        if child is None:
            return None

        frel = child_ref.get_father_relation()
        mrel = child_ref.get_mother_relation()
        focal_relations = self._crisp_focal_relations(family)

        if child.get_handle() == self.person.get_handle():
            reln = self._("Self")
            subject = True
        else:
            try:
                sibling_type = self.rel_class.get_sibling_type(
                    self.r_db, self.person, child
                )
                reln = self.rel_class.get_sibling_relationship_string(
                    sibling_type, self.person.gender, child.gender
                )
                reln = reln[0].upper() + reln[1:]
                place = (
                    int(ChildRefType.ADOPTED),
                    int(ChildRefType.FOSTER),
                )
                child_place = int(frel) in place or int(mrel) in place
                focal_place = False
                if focal_relations is not None:
                    ff, fm = focal_relations
                    focal_place = ff in place or fm in place
                if (
                    focal_relations is not None
                    and sibling_type == self.rel_class.STEP_SIB
                    and (child_place or focal_place)
                ):
                    if child.gender == Person.MALE:
                        reln = self._("Brother")
                    elif child.gender == Person.FEMALE:
                        reln = self._("Sister")
                    else:
                        reln = self._("Sibling")
            except (
                AttributeError,
                TypeError,
                ValueError,
                LookupError,
                IndexError,
                KeyError,
            ):
                reln = self._("Not siblings")
            subject = False

        has_father = bool(family.get_father_handle())
        has_mother = bool(family.get_mother_handle())
        if has_father and has_mother:
            if int(frel) == int(mrel):
                if int(frel) != int(ChildRefType.BIRTH):
                    frelmrel = "(%s)" % str(frel).lower()
                else:
                    frelmrel = ""
            else:
                father_is_father = self._crisp_parent_is_father(
                    family.get_father_handle(), True
                )
                mother_is_father = self._crisp_parent_is_father(
                    family.get_mother_handle(), False
                )
                frelmrel = "(%s: %s, %s: %s)" % (
                    self._("Paternal")
                    if father_is_father
                    else self._("Maternal"),
                    str(frel),
                    self._("Paternal")
                    if mother_is_father
                    else self._("Maternal"),
                    str(mrel),
                )
        elif has_father:
            if int(frel) != int(ChildRefType.BIRTH):
                frelmrel = "(%s)" % str(frel).lower()
            else:
                frelmrel = ""
        elif has_mother:
            if int(mrel) != int(ChildRefType.BIRTH):
                frelmrel = "(%s)" % str(mrel).lower()
            else:
                frelmrel = ""
        else:
            frelmrel = ""
        return self._render_sibling_entry(
            child, reln, frelmrel, subject, pending_class
        )

    def _render_step_family_entries(
        self, parent_family_handle, seen_handles, entries
    ):
        """
        Appends the children of the other unions of one parental family's
        parents to entries, ordered by marriage and then birth, skipping
        children already listed in the focal person's parental families
        and the focal person. Each row states the standard soft row
        separation of the roster.
        """
        parent_family = self.r_db.get_family_from_handle(
            parent_family_handle
        )
        if parent_family is None:
            return
        parent_handles = []
        for handle in (
            parent_family.get_father_handle(),
            parent_family.get_mother_handle(),
        ):
            if handle and handle not in parent_handles:
                parent_handles.append(handle)

        step_families = []
        family_seen = set(
            self.person.get_parent_family_handle_list()
        )
        family_seen.add(parent_family_handle)
        for parent_handle in parent_handles:
            parent = self.r_db.get_person_from_handle(parent_handle)
            if parent is None:
                continue
            for family_handle in parent.get_family_handle_list():
                if family_handle in family_seen:
                    continue
                family = self.r_db.get_family_from_handle(family_handle)
                if family is None:
                    continue
                family_seen.add(family_handle)
                step_families.append(family)
        step_families.sort(key=self._marriage_sort_key)

        pending_class = ""
        for family in step_families:
            children = []
            for child_ref in family.get_child_ref_list():
                if child_ref.ref in seen_handles:
                    continue
                child = self.r_db.get_person_from_handle(child_ref.ref)
                if child is None:
                    continue
                children.append((child, child_ref))
            children.sort(key=lambda item: self._birth_sort_key(item[0]))
            for child, child_ref in children:
                entry = self._crisp_sibling_entry(
                    family, child_ref, pending_class
                )
                if entry is None:
                    continue
                seen_handles.add(child.get_handle())
                entries.append(entry)
                pending_class = ""

    def _render_parent_entry(self, handle, relation, entry_class):
        """
        Returns one parent entry of the roster, holding the relation
        label, the parent link, and the lifespan capsule.
        """
        person = self.r_db.get_person_from_handle(handle)
        name = self.new_person_link(handle, uplink=True, person=person)
        return self._render_roster_entry(
            relation, name, person, False, "", entry_class
        )

    def _render_sibling_entry(
        self, child, relation, relation_note, subject, entry_class
    ):
        """
        Returns one sibling entry of the roster. The profile subject is
        marked by the weight of its relation and name.
        """
        if subject:
            name = Html(
                "strong", html_escape(self.get_name(child)), inline=True
            )
        else:
            name = self.new_person_link(
                child.get_handle(), uplink=True, person=child
            )
        return self._render_roster_entry(
            relation, name, child, subject, relation_note, entry_class
        )

    def _render_roster_entry(
        self,
        relation,
        name,
        person,
        subject,
        relation_note="",
        entry_class="",
    ):
        """
        Returns one entry of the parents and siblings roster, holding the
        relation label, the name, the lifespan capsule, and the relation
        of the entry within its family. The relation label of the profile
        subject and the name of the profile subject carry the weight of
        the subject alone.
        """
        classes = ["crisp-self-row"] if subject else []
        if entry_class:
            classes.append(entry_class)
        if classes:
            entry = Html("li", class_=" ".join(classes), inline=True)
        else:
            entry = Html("li", inline=True)

        entry += Html(
            "span",
            html_escape(relation) + ":" if relation else "",
            class_="crisp-relation",
            inline=True,
        )
        if relation:
            entry += " "
        entry += name
        capsule = self._lifespan_capsule(person)
        if capsule is not None:
            entry += " "
            entry += capsule
        if relation_note:
            entry += " "
            entry += Html(
                "span",
                html_escape(relation_note),
                class_="crisp-relation-note",
                inline=True,
            )
        return entry
