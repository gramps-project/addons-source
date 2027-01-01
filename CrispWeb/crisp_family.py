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
CrispWeb family pages.

States the page of one family record, which presents each union of the
record as one card.
"""

import unicodedata
from collections import defaultdict

from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.display.name import displayer as _nd
from gramps.gen.lib import (
    Family,
    Name,
)
from gramps.plugins.lib.libhtml import Html
from gramps.plugins.webreport.common import (
    FULLCLEAR,
    AlphabeticIndex,
    create_indexes_pages,
    get_surname_from_person,
    html_escape,
)
from gramps.plugins.webreport.family import FamilyPages

from crisp_base import (
    CrispBasePage,
    CrispRecordMixin,
    _crisp_alpha_bucket,
    _crisp_alphabet_navigation,
    _crisp_bucket_absent,
    _crisp_index_label,
    _crisp_living_display_name,
    _crisp_partial_navigation,
    _crisp_surname_absent,
)

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


class CrispFamilyPages(CrispRecordMixin, CrispBasePage, FamilyPages):
    """
    Family pages renderer compiling each family union into the same
    database driven card as a person profile, so the page carries one
    card per union instead of a nested table. The card shares the
    partnership header, the partnership event roster, the children
    roster, and the note and source surfaces of the profile cards. The
    page states the attributes of the record, the ordinances of the
    record, and the family map as rosters of their own, so no record
    table reaches the page.
    """

    def display_note_list(self, notelist=None, parent=None, toggle=True):
        """
        Returns None because the notes of a union stand inside the card of
        the family, beneath the heading of their own block, rather than
        as a second notes surface beside it.
        """
        return None

    def display_family_relationships(
        self, family, place_lat_long, portrait=None
    ):
        """
        Returns the family card of a family page. The card is compiled
        from the family record of the database view, so the page holds
        no nested table and no multi-row spanning cell. A portrait given
        by the page stands inside the card.
        """
        return self._render_family_card(
            None, family, place_lat_long, portrait=portrait
        )

    def familylistpage(self, report, the_lang, the_title, fam_list):
        """
        Builds the family directory as one page per initial letter. A
        union files beneath the surname initial of each of its partners,
        so the page of a letter holds every union that one of its
        partners files beneath it, and the union appears once in each
        such bucket. A union whose partners state no surname resolves to
        the bucket without an initial, which the bar presents as the
        unknown marker.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        letter_handles, script_keys = self._crisp_bucket_families(fam_list)
        self._crisp_build_family_alpha_pages(letter_handles, script_keys)

    def _crisp_bucket_families(self, fam_list):
        """
        Returns the family handles of every initial bucket of the
        directory together with the buckets that state a script of their
        own.
        """
        surname_handles = defaultdict(list)
        for family_handle in fam_list:
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            for surname in self._family_partner_surnames(family):
                surname_handles[surname].append(family_handle)

        index = AlphabeticIndex(self.rlocale)
        for surname, handle_list in surname_handles.items():
            index.addRecord(surname, handle_list)

        letter_handles = defaultdict(list)
        letter_seen = defaultdict(set)
        script_keys = set()
        index.resetBucketIterator()
        while index.nextBucket():
            if index.bucketRecordCount == 0:
                continue
            letter = index.bucketLabel
            if _crisp_bucket_absent(letter):
                self._crisp_bucket_script_records(
                    index, letter_handles, letter_seen, script_keys
                )
                continue
            base = unicodedata.normalize("NFKD", letter)[0]
            initial = base.upper() if base.isalpha() else letter
            self._crisp_add_bucket_handles(
                index, initial, letter_handles, letter_seen
            )
        return letter_handles, script_keys

    def _crisp_bucket_script_records(self, index, letter_handles,
                                     letter_seen, script_keys):
        """
        Appends every family handle of a bucket without an initial to the
        bucket of the key that its scripts resolve to.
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
                if handle in letter_seen[bucket_key]:
                    continue
                letter_seen[bucket_key].add(handle)
                letter_handles[bucket_key].append(handle)

    def _crisp_add_bucket_handles(self, index, initial, letter_handles,
                                  letter_seen):
        """
        Appends every family handle of the current bucket to the bucket
        of the given initial, once per family.
        """
        while index.nextRecord():
            for handle in index.recordData or []:
                if handle in letter_seen[initial]:
                    continue
                letter_seen[initial].add(handle)
                letter_handles[initial].append(handle)

    def _crisp_build_family_alpha_pages(self, letter_handles, script_keys):
        """
        Builds the roster of every bucket of the directory and writes the
        index pages of the families.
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
                family = self.r_db.get_family_from_handle(handle)
                if family is None:
                    continue
                records.append(
                    (handle, self._family_roster_name(family))
                )
            if records:
                handle_list.append((label, records))

        index_list = [label for label, dummy_records in handle_list]

        create_indexes_pages(
            self.report,
            "families",
            index_list,
            self.part_familylistpage,
            handle_list,
            locale=self.rlocale,
        )

    def part_familylistpage(
        self,
        report,
        index_list,
        name,
        letter,
        family_handle_list,
        part=None,
        subp=None,
        partial_list=None,
    ):
        """
        Renders one letter page of the family directory: the alphabet
        bar of every letter of the directory, the partial bar of a letter
        that spans several pages, and the roster of the unions of the
        letter. A union leads with the partner whose surname files
        beneath the letter of the page, so the roster of a letter reads
        in the order that the reader scans it.
        """
        nav_name = part_name = name
        if part != 0 and subp != 0:
            part_name += str(part)
            nav_name = part_name
        if subp and subp != 0:
            part_name += subp
        output_file, sio = self.report.create_file(part_name)
        listing_page, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                self._("Families"),
                description=self._crisp_directory_description(
                    self._("Families")
                ),
            )
        )
        ldatec = 0

        with Html("div", class_="content", id="Relationships") as directory:
            outerwrapper += directory

            alpha_nav = _crisp_alphabet_navigation(
                index_list,
                self.rlocale,
                current=part_name,
                rtl=self.dir,
                new_page="families",
                ext=self.ext,
                section_label=self._("Families"),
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

            roster = Html("ul", class_="crisp-family-roster")
            for entry in family_handle_list:
                family = self.r_db.get_family_from_handle(entry[0])
                if family is None:
                    continue
                if family.get_change_time() > ldatec:
                    ldatec = family.get_change_time()
                roster += self._family_roster_item(family, letter)
            directory += roster

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(listing_page, output_file, sio, ldatec)

    def _family_partner_handles(self, family):
        """
        Returns the handles of the partners of a family in the order of
        the union, holding the partners that the record states.
        """
        return [
            handle
            for handle in (
                family.get_father_handle(),
                family.get_mother_handle(),
            )
            if handle
        ]

    def _family_partner_surnames(self, family):
        """
        Returns the distinct surnames that the partners of a family
        state, in the order of the union. A union whose partners state
        no surname returns the blank key, so the union files beneath the
        bucket that the alphabet bar presents as the unknown marker.
        """
        surnames = []
        for handle in self._family_partner_handles(family):
            person = self.r_db.get_person_from_handle(handle)
            if person is None:
                continue
            surname = get_surname_from_person(self.r_db, person)
            if _crisp_surname_absent(surname):
                continue
            if surname in surnames:
                continue
            surnames.append(surname)
        if not surnames:
            return [""]
        return surnames

    def _surname_initial(self, text):
        """
        Returns the initial of a surname or of a directory letter as one
        base letter in upper case, so an accented letter and its plain
        form resolve to the same chip of the alphabet bar, and a text
        without a letter resolves to the empty string.
        """
        normalized = unicodedata.normalize("NFKD", (text or "").strip())
        if not normalized:
            return ""
        initial = normalized[0]
        if not initial.isalpha():
            return ""
        return initial.upper()

    def _family_partner_surname_initial(self, person):
        """
        Returns the initial of the surname that a partner files beneath.
        The surname of the record states its own initial rather than the
        article of a surname prefix, so a partner whose surname reads
        with a prefix files beneath the letter of the surname word, and a
        partner without a surname files beneath no letter.
        """
        surname = get_surname_from_person(self.r_db, person)
        if _crisp_surname_absent(surname):
            return ""
        return self._surname_initial(surname)

    def _family_roster_lead(self, family, letter):
        """
        Returns the handle of the partner whose surname files beneath the
        letter of the page, or None when both partners file beneath that
        letter or neither of them does. The partner that matches leads
        the roster line of the page, so a union reads under the name that
        the reader scans for. A page that files beneath the label of a
        script rather than one letter states no leading partner.
        """
        page_initial = (
            self._surname_initial(letter) if len(letter or "") == 1 else ""
        )
        if not page_initial:
            return None
        matched = []
        for handle in self._family_partner_handles(family):
            person = self.r_db.get_person_from_handle(handle)
            if person is None:
                continue
            if self._family_partner_surname_initial(person) == page_initial:
                matched.append(handle)
        if len(matched) != 1:
            return None
        return matched[0]

    def _family_partner_order(self, family, lead_handle=None):
        """
        Returns the handles of the partners of a family in the order of
        the union, with the partner that leads the roster line first.
        """
        handles = self._family_partner_handles(family)
        if lead_handle in handles:
            handles = [lead_handle] + [
                handle for handle in handles if handle != lead_handle
            ]
        return handles

    def _family_roster_name(self, family, lead_handle=None):
        """
        Returns the partnership title of a family as the plain names of
        its partners joined by the conjunction of the locale, so the
        roster of a letter sorts by the names that it presents. The
        partner stated first leads the title of the union.
        """
        names = []
        for handle in self._family_partner_order(family, lead_handle):
            person = self.r_db.get_person_from_handle(handle)
            if person is None:
                continue
            names.append(self.report.get_person_name(person))
        if not names:
            return self._("Family")
        return (" " + self._("and") + " ").join(names)

    def _family_roster_item(self, family, letter=None):
        """
        Returns one row of the family roster: the partnership of the
        union as one hyperlink to the page of the family, followed by
        the label of the union type where the record states one. The
        partner whose surname files beneath the letter of the page leads
        the title of the union. The label stands one space beyond the
        name of the union, so a row that a reader selects copies as two
        words rather than as one.
        """
        lead_handle = None
        if letter:
            lead_handle = self._family_roster_lead(family, letter)
        item = Html("li", inline=True)
        item += Html(
            "a",
            html_escape(self._family_roster_name(family, lead_handle)),
            href=self._family_page_url(family),
            inline=True,
        )
        status = self._union_status_label(family)
        if status:
            item += " "
            item += Html(
                "span", status, class_="crisp-union-tag", inline=True
            )
        return item

    def _family_page_url(self, family):
        """
        Returns the address of the page of a family, resolved through
        the report so the directory link follows the folder structure
        of the generated site.
        """
        return (
            self.report.build_url_fname(family.get_handle(), "fam", False)
            + self.ext
        )

    def familypage(self, report, the_lang, the_title, family_handle):
        """
        Renders the page of one family record from the family record of
        the database view. The page states the family name alone as a
        third level heading, the tags of the record as metadata pills that
        open the tag directory, the card of the union, the gallery, the
        notes, the ordinances, the attributes, the family map roster, and
        the bibliography of the family citations. Every banner of the page
        stands one level beneath the subject heading, and no record table
        reaches the page.
        """
        family = self.r_db.get_family_from_handle(family_handle)
        if not family:
            return
        self._crisp_init(report, the_lang, the_title, family.get_gramps_id())
        ldatec = family.get_change_time()

        self.uplink = True
        self.page_title = self.report.get_family_name(family)
        self.familymappages = report.options["familymappages"]

        output_file, sio = self.report.create_file(
            family.get_handle(), "fam"
        )
        familydetailpage, head, dummy_body, outerwrapper = self.write_header(
            self.page_title,
            description=self._crisp_family_description(family),
        )

        with Html(
            "div", class_="content", id="RelationshipDetail"
        ) as relationshipdetail:
            outerwrapper += relationshipdetail
            self._crisp_family_header_content(family, relationshipdetail)
            self._crisp_family_subsections(family, relationshipdetail)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(familydetailpage, output_file, sio, ldatec)

    def _crisp_family_header_content(self, family, relationshipdetail):
        """
        Appends the subject heading, the tags, and the card of the union
        to the body of the family page.
        """
        relationshipdetail += Html(
            "h2", html_escape(self.page_title), inline=True
        )

        tags = self._crisp_tag_chips(family)
        if isinstance(tags, str):
            tag_line = Html("p", class_="crisp-family-tags", inline=True)
            tag_line += Html(
                "span",
                self._("Tags") + ":",
                class_="crisp-attribute-label",
                inline=True,
            )
            tag_line += " " + tags
            relationshipdetail += tag_line
        elif tags is not None:
            relationshipdetail += tags

        portrait = self._crisp_record_portrait(
            family, alt_text=self.page_title
        )
        families = self.display_family_relationships(
            family, None, portrait=portrait
        )
        if families is not None:
            relationshipdetail += families
        elif portrait is not None:
            fallback = Html("article", class_="crisp-family-card")
            fallback += portrait
            relationshipdetail += fallback

    def _crisp_family_subsections(self, family, relationshipdetail):
        """
        Appends the gallery, the notes, the ordinances, the attributes,
        the family map, and the sources of the union to the page.
        """
        cards = [self._crisp_family_gallery(family)]
        notelist = family.get_note_list()
        if notelist:
            cards.append(self.display_note_list(notelist, Family))
        if family.get_lds_ord_list():
            cards.append(self.display_lds_ordinance(family))
        attrlist = self._crisp_filter_attrs(
            family.get_attribute_list()
        )
        if attrlist:
            attrsection, attrtable = self.display_attribute_header()
            self.display_attr_list(attrlist, attrtable)
            cards.append(attrsection)
        cards.append(self._crisp_family_map_card(family))
        if self.report.options["inc_sources"]:
            srcrefs = self.display_ind_sources(family)
            if srcrefs:
                cards.append(srcrefs)
        for card in cards:
            if card is not None:
                relationshipdetail += card

    def _crisp_family_gallery(self, family):
        """
        Returns the gallery card of a union, holding the media of the
        record and of its events, or None when the site states no media.
        """
        if not self.create_media:
            return None
        media_list = list(family.get_media_list())
        if not self.inc_events:
            for event_ref in family.get_event_ref_list():
                event = self.r_db.get_event_from_handle(event_ref.ref)
                if event is None:
                    continue
                media_list += event.get_media_list()
        return self.disp_add_img_as_gallery(media_list, family)

    def _crisp_family_map_card(self, family):
        """
        Returns the family map card of a union, or None when the report
        states no family map or the union carries no map link.
        """
        if not self.familymappages:
            return None
        return self._family_map_section(family)

    def family_map_link_for_parent(self, handle, name):
        """
        Returns the map link of one parent of a union without a tooltip
        attribute. The link states the translated map caption of the
        person, the map class of the site, and the address that the
        report holds for the handle.
        """
        url = self.report.fam_link[handle]
        label = self._("Family Map for %s") % name
        return Html(
            "a", label, href=url, class_="family_map", inline=True
        )

    def _family_map_section(self, family):
        """
        Returns the map section of a family page as one section card of
        the page holding one map link per parent of the union as one
        roster of the page, so no line break block and no container of
        its own reaches the page. The section resolves to None when no
        partner of the union carries a map, so the page states no hollow
        card.
        """
        name_format = self.report.options["name_format"]
        entries = []
        for parent_handle in (
            family.get_father_handle(),
            family.get_mother_handle(),
        ):
            if not parent_handle:
                continue
            if parent_handle not in self.report.fam_link:
                continue
            parent = self.r_db.get_person_from_handle(parent_handle)
            if parent is None:
                continue
            living = _crisp_living_display_name(
                parent.get_primary_name(),
                self.report.options,
                self._,
            )
            if living is not None:
                label = html_escape(living)
            else:
                name = Name(parent.get_primary_name())
                name.set_display_as(name_format)
                label = html_escape(_nd.display_name(name))
            entries.append(
                Html(
                    "li",
                    self.family_map_link_for_parent(
                        parent_handle,
                        label,
                    ),
                    inline=True,
                )
            )
        if not entries:
            return None

        section, body = self._crisp_section(
            "familymap", self._("Family Map")
        )
        roster = Html("ul", class_="crisp-person-roster")
        for entry in entries:
            roster += entry
        body += roster
        return section
