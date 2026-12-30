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
CrispWeb overview pages.

States the statistics, updates, calendar, media, repository, citation,
heatmap, home, contact, download, introduction, and index pages of the
site.
"""

import datetime
import os
import re
import tempfile
from collections import defaultdict
from time import localtime, strftime, time

from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.errors import HandleError
from gramps.gen.lib import (
    Citation,
    Date,
    Event,
    EventType,
    Family,
    Media,
    NameType,
    Note,
    Person,
    Place,
    Repository,
    Source,
)
from gramps.gen.lib.date import Today, gregorian
from gramps.gen.plug.report import Bibliography
from gramps.gen.utils.alive import probably_alive
from gramps.gen.utils.config import get_researcher
from gramps.gen.utils.db import get_death_or_fallback
from gramps.gen.utils.file import create_checksum, media_path_full
from gramps.gen.utils.image import image_size
from gramps.gen.utils.thumbnails import run_thumbnailer
from gramps.plugins.lib.libhtml import Html
from gramps.plugins.webreport.calendar import (
    CalendarPage,
    _regular_surname,
    get_divorce_event,
    get_marriage_event,
)
from gramps.plugins.webreport.citation import CitationPages
from gramps.plugins.webreport.common import (
    _EVENTMAP,
    FULLCLEAR,
    html_escape,
)
from gramps.plugins.webreport.contact import ContactPage
from gramps.plugins.webreport.download import DownloadPage
from gramps.plugins.webreport.heatmap import HeatmapPage
from gramps.plugins.webreport.home import HomePage
from gramps.plugins.webreport.introduction import IntroductionPage
from gramps.plugins.webreport.media import MediaPages
from gramps.plugins.webreport.multilang import IndexPage
from gramps.plugins.webreport.multiselect import (
    get_surnames_list,
    get_tags_list,
)
from gramps.plugins.webreport.repository import RepositoryPages
from gramps.plugins.webreport.statistics import StatisticsPage
from gramps.plugins.webreport.thumbnail import ThumbnailPreviewPage
from gramps.plugins.webreport.updates import UpdatesPage

from crisp_base import (
    _CRISP_UNKNOWN_SURNAME,
    CrispBasePage,
    CrispRecordMixin,
    _crisp_alpha_bucket,
    _crisp_bcp47_lang,
    _crisp_clean_url,
    _crisp_heat_slug,
    _crisp_index_label,
    _crisp_json_for_script,
    _crisp_media_bucket,
    _crisp_media_format_label,
    _crisp_media_icon_name,
    _crisp_media_kind,
    _crisp_media_mime,
    _crisp_robots_meta,
    _crisp_surname_absent,
    crisp_stylesheet_url,
)
from crisp_directories import _crisp_anchor, _crisp_ordering_chip

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


class CrispStatisticsPage(CrispRecordMixin, CrispBasePage, StatisticsPage):
    """
    Statistics page renderer compiling every statistical domain into one
    section card above a summary list of key value metrics. The figures
    are read from the database view, so the page reports the same records
    that the site presents.
    """

    def __init__(self, report, the_lang, the_title, step):
        """
        Builds the statistics page of a generation pass from the records
        of the database view, and advances the progress step.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        output_file, sio = self.report.create_file("statistics")
        statistics_page, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                _("Statistics"),
                description=self._crisp_directory_description(
                    _("Statistics")
                ),
            )
        )
        step()

        males, females, others, unknown = self.get_gender(
            self.r_db.iter_person_handles()
        )

        media_refs = 0
        media_bytes = 0
        notfound = []
        for media in self.r_db.iter_media():
            media_refs += 1
            full_name = media_path_full(self.r_db, media.get_path())
            try:
                if full_name:
                    media_bytes += os.path.getsize(full_name)
            except (OSError, TypeError):
                notfound.append(media.get_path())

        if media_bytes <= 999999:
            mbytes = self._("less than 1")
        else:
            mbytes = str(media_bytes)[: len(str(media_bytes)) - 6]

        unique_surnames = len(set(self.r_db.surname_list))

        with Html("div", class_="content", id="Statistics") as statistics:
            outerwrapper += statistics

            statistics += self._stat_card(
                self._("Individuals"),
                [
                    (self._("Number of individuals"),
                     self.r_db.get_number_of_people()),
                    (self._("Males"), males),
                    (self._("Females"), females),
                    (self._("Individuals with other gender"), others),
                    (self._("Individuals with unknown gender"), unknown),
                ],
                "stat-individuals",
            )
            statistics += self._stat_card(
                self._("Family Information"),
                [
                    (self._("Number of families"),
                     self.r_db.get_number_of_families()),
                    (self._("Unique surnames"), unique_surnames),
                ],
                "stat-family",
            )
            statistics += self._stat_card(
                self._("Images and documents"),
                [
                    (self._("Total number of images and documents used"),
                     media_refs),
                    (self._("Number of different images and documents"),
                     self.r_db.get_number_of_media()),
                    (self._("Total size of images and documents"),
                     "%s %s" % (mbytes, self._("MB", "Megabyte"))),
                    (self._("Missing images and documents"), len(notfound)),
                ],
                "stat-media",
            )
            statistics += self._stat_card(
                self._("Miscellaneous"),
                [
                    (self._("Number of events"),
                     self.r_db.get_number_of_events()),
                    (self._("Number of places"),
                     self.r_db.get_number_of_places()),
                    (self._("Number of sources"),
                     self.r_db.get_number_of_sources()),
                    (self._("Number of citations"),
                     self.r_db.get_number_of_citations()),
                    (self._("Number of repositories"),
                     self.r_db.get_number_of_repositories()),
                ],
                "stat-misc",
            )
            statistics += self._stat_card(
                self._("Site Content"),
                [
                    (self._("Selection"),
                     report.filter.get_name(self.rlocale)),
                    (self._("Individuals"),
                     len(self.report.bkref_dict[Person])),
                    (self._("Families"),
                     len(self.report.bkref_dict[Family])),
                    (self._("Events"), len(self.report.bkref_dict[Event])),
                    (self._("Places"), len(self.report.bkref_dict[Place])),
                    (self._("Sources"), len(self.report.bkref_dict[Source])),
                    (self._("Citations"),
                     len(self.report.bkref_dict[Citation])),
                    (self._("Repositories"),
                     len(self.report.bkref_dict[Repository])),
                ],
                "stat-site",
            )

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(statistics_page, output_file, sio, 0)

    def _stat_card(self, banner, rows, section_id):
        """
        Returns one statistical domain as the card of its section, whose
        banner names the domain above a summary list of key value metrics.
        """
        section, body = self._crisp_section(section_id, html_escape(banner))
        summary = Html("dl", class_="crisp-summary crisp-stat-summary")
        body += summary
        for label, value in rows:
            self._crisp_summary_row(
                summary, html_escape(label), html_escape("%s" % value)
            )
        return section


class CrispUpdatesPage(CrispBasePage, UpdatesPage):
    """
    Updates page renderer presenting the records that changed within the
    reporting window in two views. The view by record type states the
    changed records of each type on the card of their own section, and the
    view by date collates the records of every type on one card in
    descending order of change time. A type that states no changed record
    states no section, and the page states no introductory sentence above
    its sections.
    """

    def __init__(self, report, the_lang, the_title):
        """
        Renders the views of the updates page from the records of the
        database view: the view by record type and the view by date.
        """
        self._crisp_init(report, the_lang, the_title)
        ldatec = 0
        self.inc_repository = self.report.options["inc_repository"]
        self.inc_families = self.report.options["inc_families"]
        self.inc_events = self.report.options["inc_events"]
        self.inc_places = self.report.options["inc_places"]
        self.inc_sources = self.report.options["inc_sources"]
        self.inc_gallery = False
        self.days = self.report.options["maxdays"]
        self.nbr = self.report.options["maxupdates"]
        self.maxdays = int(time()) - (86400 * self.days)
        self._updates_order = {}

        self.object_types = [Person]
        if self.inc_families:
            self.object_types.append(Family)
        if self.inc_events:
            self.object_types.append(Event)
        if self.inc_places:
            self.object_types.append(Place)
        if self.inc_sources:
            self.object_types.append(Source)
        if self.inc_repository:
            self.object_types.append(Repository)
        if (
            self.report.options["gallery"]
            and not self.report.options["create_thumbs_only"]
        ):
            self.inc_gallery = True
            self.object_types.append(Media)

        self.updates_by_type(ldatec)
        self.updates_by_date(ldatec)

    def updates_by_type(self, ldatec):
        """
        Writes the view of the page by record type: the cards of the types
        that state a changed record beneath the switch of the views and
        the jump bar of the sections.
        """
        output_file, sio = self.report.create_file("updates")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("New and updated objects"),
            description=self._crisp_directory_description(
                self._("New and updated objects")
            ),
        )

        sections = []
        for object_type in self.object_types:
            block = self._updates_block(object_type)
            if block is None:
                continue
            section_id, label = self._updates_type_section(object_type)
            sections.append((section_id, label, block))
        notes_block = self._updates_notes_block()
        if notes_block is not None:
            sections.append(("updates_notes", self._("Notes"), notes_block))

        with Html("div", class_="content", id="Updates") as section:
            outerwrapper += section
            section += self._updates_view_switch(False)
            if len(sections) > 1:
                section += self._updates_jump_bar(sections)
            for _dummy_id, _dummy_label, block in sections:
                section += block

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, ldatec)

    def updates_by_date(self, ldatec):
        """
        Writes the chronological view of the changed records: every type
        collated on the card of one section and ordered newest first, each
        row stating the change time, the type of the record as a flat
        label, and the record itself.
        """
        output_file, sio = self.report.create_file("updates_date")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("New and updated objects, by date"),
            description=self._crisp_directory_description(
                self._("New and updated objects, by date")
            ),
        )

        entries = self._updates_date_entries()

        with Html("div", class_="content", id="UpdatesByDate") as section:
            outerwrapper += section
            section += self._updates_view_switch(True)
            if entries:
                card, body = self._crisp_section(
                    "updates_by_date", self._("All changes")
                )
                roster = Html("ul", class_="crisp-person-roster")
                for timestamp, label, content, meta in entries:
                    roster += self._updates_date_row(
                        timestamp, label, content, meta
                    )
                body += roster
                section += card

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, ldatec)

    def _updates_view_switch(self, date_view):
        """
        Returns the switch between the view by record type and the view by
        date, the view of the caller marked as the current view.
        """
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Updates view")},
        )
        tools += _crisp_ordering_chip(
            self._("By record type"), "updates" + self.ext, not date_view
        )
        tools += _crisp_ordering_chip(
            self._("By date"), "updates_date" + self.ext, date_view
        )
        return tools

    def _updates_jump_bar(self, sections):
        """
        Returns the jump bar of the view by record type, holding one chip
        per section that states a changed record.
        """
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Updated record types")},
        )
        for section_id, label, _dummy_block in sections:
            tools += Html(
                "a",
                label,
                href="#%s" % section_id,
                class_="crisp-tool-chip",
                inline=True,
            )
        return tools

    def _updates_type_section(self, object_type):
        """
        Returns the identifier of the section of one object type and the
        label that its banner states.
        """
        sections = (
            (Person, "updates_people", self._("People")),
            (Family, "updates_families", self._("Families")),
            (Event, "updates_events", self._("Events")),
            (Place, "updates_places", self._("Places")),
            (Source, "updates_sources", self._("Sources")),
            (Repository, "updates_repositories", self._("Repositories")),
            (Media, "updates_media", self._("Media")),
        )
        for candidate, section_id, label in sections:
            if candidate is object_type:
                return section_id, label
        return "", ""

    def _updates_type_label(self, object_type):
        """
        Returns the name of one object type as a record of that type names
        itself on a row of the view by date.
        """
        labels = {
            Person: self._("Person"),
            Family: self._("Family"),
            Event: self._("Event"),
            Place: self._("Place"),
            Source: self._("Source"),
            Repository: self._("Repository"),
            Media: self._("Media"),
        }
        return labels.get(object_type, "")

    def _updates_block(self, object_type):
        """
        Returns one object type of the page as the card of its section, or
        None when no record of the type changed within the reporting
        window.
        """
        records = self.list_people_changed(object_type)
        if records is None:
            return None
        section_id, banner = self._updates_type_section(object_type)
        section, body = self._crisp_section(section_id, banner)
        body += records
        return section

    def _updates_safe_get(self, getter, handle):
        """
        Returns a record through a getter, or None when the getter states
        no record for the handle.
        """
        try:
            return getter(handle)
        except HandleError:
            return None

    def _updates_change_time(self, getter, handle):
        """
        Returns the change time of a record, zero when the record is
        absent.
        """
        obj = self._updates_safe_get(getter, handle)
        if obj is None:
            return 0
        return obj.get_change_time()

    def _updates_sorted_handles(self, object_type, fct, handles=None):
        """
        Returns the handles of one object type in descending order of
        change time, caching the order on the page. The handles default
        to the entry of the object dictionary of the report when the
        caller omits them.
        """
        obj_list = self._updates_order.get(object_type)
        if obj_list is None:
            if handles is None:
                handles = self.report.obj_dict[object_type]
            obj_list = sorted(
                handles,
                key=lambda handle: self._updates_change_time(
                    fct, handle
                ),
                reverse=True,
            )
            self._updates_order[object_type] = obj_list
        return obj_list

    def _updates_records(self, object_type):
        """
        Returns the records of one object type that changed within the
        reporting window as a list of change time and record link pairs in
        descending order of change time. The list holds no more records
        than the report option states.
        """
        getters = {
            Person: self.r_db.get_person_from_handle,
            Family: self.r_db.get_family_from_handle,
            Event: self.r_db.get_event_from_handle,
            Place: self.r_db.get_place_from_handle,
            Source: self.r_db.get_source_from_handle,
            Repository: self.r_db.get_repository_from_handle,
            Media: self.r_db.get_media_from_handle,
        }
        fct = getters[object_type]

        records = []
        for handle in self._updates_sorted_handles(object_type, fct):
            obj = self._updates_safe_get(fct, handle)
            if obj is None:
                continue
            timestamp = obj.get_change_time()
            if timestamp - self.maxdays <= 0:
                break
            name = self._updates_name(object_type, handle, obj)
            if name is None:
                continue
            if len(records) >= self.nbr:
                break
            records.append((timestamp, name))
        return records

    def list_people_changed(self, object_type):
        """
        Returns the records of one object type that changed within the
        reporting window as a roster of change date and record, or None
        when the type states no such record.
        """
        records = self._updates_records(object_type)
        if not records:
            return None
        roster = Html("ul", class_="crisp-person-roster")
        for timestamp, name in records:
            roster += self._updates_row(timestamp, name)
        return roster

    def _updates_row(self, timestamp, content):
        """
        Returns one row of the updates roster: the date and the hour of
        the change, followed by the record that the change touched.
        """
        item = Html("li")
        item += self._updates_time(timestamp)
        item += " "
        item += content
        return item

    def _updates_time(self, timestamp):
        """
        Returns the date and the hour of one change as the time element
        of an updates roster row.
        """
        tims = localtime(timestamp)
        odat = Date(tims.tm_year, tims.tm_mon, tims.tm_mday)
        date_text = self.rlocale.get_date(odat) + strftime(" %X", tims)
        return Html(
            "time",
            html_escape(date_text),
            class_="crisp-update-date",
            datetime=strftime("%Y-%m-%dT%H:%M:%S", tims),
            inline=True,
        )

    def _updates_name(self, object_type, handle, obj):
        """
        Returns the link of a record of one object type as it stands in a
        row of the updates page, or None when the type states no link.
        """
        if object_type == Person:
            return self.new_person_link(handle)
        if object_type == Family:
            return self.family_link(
                handle, self.report.get_family_name(obj)
            )
        if object_type == Event:
            if self._crisp_event_hidden(obj):
                return None
            return self._updates_event_name(handle, obj)
        if object_type == Place:
            return self.place_link(
                handle, self._crisp_place_display(obj)
            )
        if object_type == Source:
            return self.source_link(handle, obj.get_title())
        if object_type == Repository:
            return self.repository_link(handle, obj.get_name())
        if object_type == Media:
            return self._updates_media_link(handle, obj)
        return None

    def _updates_media_link(self, handle, media):
        """
        Returns the link of one media record as the label of its updates
        row.
        """
        label = media.get_description() or media.get_gramps_id()
        label = label or self._("Media")
        url = self.report.build_url_fname_html(handle, "img")
        return Html("a", html_escape(label), href=url, inline=True)

    def _updates_event_backlink(self, obj_type, r_handle):
        """
        Returns the link of one record that states an event, or None when
        the record stays outside the site.
        """
        if obj_type == "Person":
            if r_handle not in self.report.bkref_dict[Person]:
                return None
            return self.new_person_link(r_handle)
        if r_handle not in self.report.bkref_dict[Family]:
            return None
        family = self._updates_safe_get(
            self.r_db.get_family_from_handle, r_handle
        )
        if family is None:
            return None
        return self.family_link(
            r_handle, self.report.get_family_name(family)
        )

    def _updates_event_referents(self, handle, classes):
        """
        Returns the links of the records that state one event. One record
        states its link once, however many references it carries.
        """
        backlinks = sorted(
            self.r_db.find_backlink_handles(
                handle, include_classes=classes
            ),
            key=lambda item: (classes.index(item[0]), item[1]),
        )
        links = []
        seen = set()
        for obj_type, r_handle in backlinks:
            if r_handle in seen:
                continue
            seen.add(r_handle)
            link = self._updates_event_backlink(obj_type, r_handle)
            if link is not None:
                links.append(link)
        return links

    def _updates_event_name(self, handle, event):
        """
        Returns the name of an event as its type followed by the links of
        the records that state it, a family event naming the family of
        the partners. One record states its link once, however many
        references it carries.
        """
        event_type = event.get_type()
        label = self._crisp_event_label(event)
        if int(event_type) in _EVENTMAP:
            classes = ["Family", "Person"]
        else:
            classes = ["Person"]
        links = self._updates_event_referents(handle, classes)

        target = Html("span", class_="crisp-update-target", inline=True)
        target += html_escape(label)
        if not links:
            return target
        target += ": "
        for index, link in enumerate(links):
            if index:
                target += ", "
            target += link
        return target

    def _updates_notes(self):
        """
        Returns the notes that changed within the reporting window as a
        list of change time, opening excerpt, and referent links triples in
        descending order of change time. The list holds no more notes than
        the report option states.
        """
        fct = self.r_db.get_note_from_handle
        obj_list = self._updates_sorted_handles(
            Note, fct, self.r_db.get_note_handles()
        )

        show_private = self.report.options.get("incl_private", False)
        notes = []
        for handle in obj_list:
            note = self._updates_safe_get(fct, handle)
            if note is None:
                continue
            timestamp = note.get_change_time()
            if timestamp - self.maxdays <= 0:
                break
            if getattr(note, "private", False) and not show_private:
                continue
            links = self._updates_note_targets(handle)
            if not links:
                continue
            if len(notes) >= self.nbr:
                break
            excerpt = html_escape(note.get()[:50].strip()) or self._("Note")
            notes.append((timestamp, excerpt, links))
        return notes

    def _updates_link_line(self, links):
        """
        Returns the quiet line that names the records holding one note, a
        comma between the links.
        """
        meta = Html("div", class_="crisp-event-meta")
        for index, link in enumerate(links):
            if index:
                meta += ", "
            meta += link
        return meta

    def list_notes(self):
        """
        Returns the notes that changed within the reporting window as a
        roster of change date, referent, and excerpt, or None when no
        note states a referent that the site presents.
        """
        notes = self._updates_notes()
        if not notes:
            return None
        roster = Html("ul", class_="crisp-person-roster")
        for timestamp, excerpt, links in notes:
            row = self._updates_row(
                timestamp,
                Html(
                    "span",
                    excerpt,
                    class_="crisp-update-snippet",
                    inline=True,
                ),
            )
            row += self._updates_link_line(links)
            roster += row
        return roster

    def _updates_notes_block(self):
        """
        Returns the notes of the page as the card of their section, or
        None when no note changed within the reporting window.
        """
        notes = self.list_notes()
        if notes is None:
            return None
        section, body = self._crisp_section("updates_notes", self._("Notes"))
        body += notes
        return section

    def _updates_date_entries(self):
        """
        Returns every changed record of the page as a list of change time,
        type label, record content, and secondary line entries in
        descending order of change time. A note states its opening as the
        content and the records that hold it on the secondary line.
        """
        entries = []
        for object_type in self.object_types:
            label = self._updates_type_label(object_type)
            for timestamp, content in self._updates_records(object_type):
                entries.append((timestamp, label, content, None))
        for timestamp, excerpt, links in self._updates_notes():
            content = Html(
                "span",
                excerpt,
                class_="crisp-update-snippet",
                inline=True,
            )
            meta = self._updates_link_line(links)
            entries.append((timestamp, self._("Note"), content, meta))
        entries.sort(key=lambda entry: entry[0], reverse=True)
        return entries

    def _updates_date_row(self, timestamp, label, content, meta):
        """
        Returns one row of the view by date: the change time, the type of
        the record as a flat label, and the record that the change
        touched, with the quiet line of a note beneath it.
        """
        item = Html("li")
        item += self._updates_time(timestamp)
        item += " "
        item += Html(
            "span",
            label,
            class_="crisp-meta-label crisp-update-record-type",
            inline=True,
        )
        item += " "
        item += content
        if meta is not None:
            item += meta
        return item

    def _updates_note_targets(self, handle):
        """
        Returns the links of the records that state one note in the order
        of their record classes, or an empty list when no referent of the
        note stands on the site.
        """
        classes = [
            "Person",
            "Family",
            "Event",
            "Place",
            "Media",
            "Source",
            "Citation",
            "Repository",
        ]
        backlinks = sorted(
            self.r_db.find_backlink_handles(
                handle, include_classes=classes
            ),
            key=lambda item: (classes.index(item[0]), item[1]),
        )
        links = []
        seen = set()
        for obj_type, r_handle in backlinks:
            if r_handle in seen:
                continue
            seen.add(r_handle)
            link = self._updates_referent_link(obj_type, r_handle)
            if link is not None:
                links.append(link)
        return links

    def _updates_person_referent(self, handle, obj):
        """
        Returns the link of a person referent of a note.
        """
        return self.new_person_link(handle)

    def _updates_family_referent(self, handle, obj):
        """
        Returns the link of a family referent of a note.
        """
        return self.family_link(handle, self.report.get_family_name(obj))

    def _updates_event_referent_link(self, r_handle, event):
        """
        Returns the link of one event referent of a note, or None when the
        event stays hidden from the site.
        """
        if self._crisp_event_hidden(event):
            return None
        return self.event_link(r_handle, self._crisp_event_label(event))

    def _updates_place_referent(self, handle, obj):
        """
        Returns the link of a place referent of a note.
        """
        return self.place_link(handle, self._crisp_place_display(obj))

    def _updates_media_referent(self, handle, obj):
        """
        Returns the link of a media referent of a note.
        """
        return self._updates_media_link(handle, obj)

    def _updates_source_referent(self, handle, obj):
        """
        Returns the link of a source referent of a note.
        """
        return self.source_link(handle, obj.get_title())

    def _updates_citation_referent(self, handle, obj):
        """
        Returns the source link of a citation referent of a note.
        """
        return self.source_link(
            obj.get_reference_handle(), self._("Citation")
        )

    def _updates_repository_referent(self, handle, obj):
        """
        Returns the link of a repository referent of a note.
        """
        return self.repository_link(handle, obj.get_name())

    def _updates_referent_link(self, obj_type, r_handle):
        """
        Returns the link that one referent of a note states on the
        updates page, or None when the referent stays outside the site
        or its record class stays outside the report options.
        """
        mapping = {
            "Person": (
                True,
                Person,
                None,
                self._updates_person_referent,
            ),
            "Family": (
                self.inc_families,
                Family,
                self.r_db.get_family_from_handle,
                self._updates_family_referent,
            ),
            "Event": (
                self.inc_events,
                Event,
                self.r_db.get_event_from_handle,
                self._updates_event_referent_link,
            ),
            "Place": (
                self.inc_places,
                Place,
                self.r_db.get_place_from_handle,
                self._updates_place_referent,
            ),
            "Media": (
                self.inc_gallery,
                Media,
                self.r_db.get_media_from_handle,
                self._updates_media_referent,
            ),
            "Source": (
                self.inc_sources,
                Source,
                self.r_db.get_source_from_handle,
                self._updates_source_referent,
            ),
            "Citation": (
                self.inc_sources,
                Citation,
                self.r_db.get_citation_from_handle,
                self._updates_citation_referent,
            ),
            "Repository": (
                self.inc_repository,
                Repository,
                self.r_db.get_repository_from_handle,
                self._updates_repository_referent,
            ),
        }
        entry = mapping.get(obj_type)
        if entry is None:
            return None
        enabled, cls, getter, builder = entry
        if not enabled or r_handle not in self.report.bkref_dict[cls]:
            return None
        if getter is None:
            return builder(r_handle, None)
        obj = self._updates_safe_get(getter, r_handle)
        if obj is None:
            return None
        return builder(r_handle, obj)


class CrispCalendarPage(CrispRecordMixin, CrispBasePage, CalendarPage):
    """
    Calendar pages renderer stating the calendar as one page per month. A
    month page holds one section card per day that carries an event, a
    year page lists the active days of every month, and a day page states
    the events of one date. Every row reads from the collected calendar
    dictionaries of the report, so no page states the matrix of the
    legacy calendar.
    """

    # Ceiling of the count of years that the report states at once.
    _CAL_MAX_YEARS = 18

    # Order of the anniversaries of one day: a birthday opens the day, a
    # wedding follows, and the anniversary of a death closes it.
    _CAL_KINDS = {"Birthday": 0, "Anniversary": 1, "Death": 2}

    def display_pages(self, the_lang, the_title):
        """
        States the calendar under the plain site title, so the document
        title of a calendar page carries the title of the site and the
        label of the page alone.
        """
        self._crisp_init(self.report, the_lang, the_title)
        self.the_title = the_title
        self.write_report()

    def write_report(self):
        """
        Writes the pages of the calendar. Every year of the span states
        its months, and a report that states single days states the index
        of the year and the page of each active day.
        """
        self.collect_data(self.start_year)
        # The calendar states the anniversaries of the record alone, so the
        # holiday table of the legacy report stays empty.
        self.holidays = {}

        if self.multiyear:
            nyears = (self.end_year - self.start_year) + 1
            if 0 < nyears < self._CAL_MAX_YEARS + 1:
                num_years = nyears
            else:
                num_years = self._CAL_MAX_YEARS
        else:
            num_years = 1

        for cal_year in range(self.start_year, self.start_year + num_years):
            day_nav_map = self._build_day_nav_map(cal_year)
            self.webcalendar(cal_year)
            if self.makeoneday:
                self.year_glance(cal_year)
                for key in sorted(day_nav_map):
                    prev_key, next_key = day_nav_map[key]
                    self.one_day(
                        cal_year,
                        int(key[4:6]),
                        int(key[6:8]),
                        prev_key,
                        next_key,
                    )
            self.create_page_index()

    def _person_is_deceased(self, person):
        """
        Returns True when a person states a death or a burial event that
        carries a date or a place, and False otherwise.
        """
        refs = []
        death_ref = person.get_death_ref()
        if death_ref is not None:
            refs.append(death_ref)
        refs.extend(person.get_primary_event_ref_list())
        for ref in refs:
            event = self.r_db.get_event_from_handle(ref.ref)
            if event is None:
                continue
            if int(event.get_type()) not in (
                EventType.DEATH,
                EventType.BURIAL,
            ):
                continue
            event_date = event.get_date_object()
            if (
                (event_date and not event_date.is_empty())
                or event.get_place_handle()
            ):
                return True
        return False

    def _cal_record_link(self, handle, subdir, display_name):
        """
        Returns the display name of a record, linked to the page of the
        record when the report states links to the pages of the record.
        """
        name = html_escape(display_name)
        if not self.link_to_narweb:
            return name
        url = self.report.build_url_fname_html(handle, subdir, uplink=False)
        if not self.usecms:
            url = url.replace(subdir, "../../%s" % subdir, 1)
        return str(Html("a", name, href=url))

    def _cal_person_link(self, person_handle, display_name):
        """
        Returns the display name of a person, linked to the page of the
        person when the report states links to the pages of the record.
        """
        return self._cal_record_link(person_handle, "ppl", display_name)

    def _cal_family_link(self, family_handle, display_name):
        """
        Returns the display name of a couple, linked to the page of the
        family when the report states links to the pages of the record.
        """
        return self._cal_record_link(family_handle, "fam", display_name)

    def add_day_item(
        self,
        text,
        year,
        month,
        day,
        event,
        age_at_death,
        dead_event_date,
        deceased=False,
    ):
        """
        Adds a birthday, an anniversary, or the anniversary of a death to
        the day of its month. An entry of another kind states no entry of
        the calendar, and an entry whose month or day is unknown states no
        day.
        """
        if event not in ("Birthday", "Anniversary", "Death"):
            return
        if month <= 0 or day <= 0:
            return
        try:
            event_date = Date(year, month, day)
        except ValueError:
            return
        month_dict = self.calendar.get(month, {})
        day_list = month_dict.get(day, [])
        day_list.append(
            (
                text,
                event,
                event_date,
                age_at_death,
                dead_event_date,
                deceased,
            )
        )
        month_dict[day] = day_list
        self.calendar[month] = month_dict

    def collect_data(self, this_year):
        """
        Collects the calendar entries of one year from the database. A
        birthday surname that states the married surname of a wife
        collects under the style of the report, and the page states the
        previous surname of the record beside the display name.
        """
        db = self.r_db
        style = getattr(self, "maiden_name", "own")
        self._nee_mode = style in ("spouse_first_nee", "spouse_last_nee")
        if style == "spouse_first_nee":
            maiden_style = "spouse_first"
        elif style == "spouse_last_nee":
            maiden_style = "spouse_last"
        else:
            maiden_style = style

        total = len(self.report.obj_dict[Person]) + 1
        with self.r_user.progress(
            self.report.pgrs_title(self.the_lang),
            _("Reading database..."),
            total,
        ) as step:
            for person_handle in sorted(self.report.obj_dict[Person]):
                step()
                person = db.get_person_from_handle(person_handle)
                if person is None:
                    continue
                self._collect_person(
                    db,
                    person,
                    this_year,
                    maiden_style,
                )

    def _birthday_surname(self, db, person, family_list, maiden_style):
        """
        Returns the married surname that a birthday collects under, or
        None when the name of a wife states her own surname.
        """
        if person.gender != Person.FEMALE:
            return None
        if maiden_style not in ("spouse_first", "spouse_last"):
            return None
        if not family_list:
            return None
        if maiden_style == "spouse_first":
            fhandle = family_list[0]
        else:
            fhandle = family_list[-1]
        fam = db.get_family_from_handle(fhandle)
        if fam is None:
            return None
        father_handle = fam.get_father_handle()
        mother_handle = fam.get_mother_handle()
        if mother_handle != person.handle or not father_handle:
            return None
        father = db.get_person_from_handle(father_handle)
        if father is None:
            return None
        return _regular_surname(
            person.gender,
            father.get_primary_name(),
        )

    def _collect_person(self, db, person, this_year, maiden_style):
        """
        Collects the birthday, the anniversary of a death, and the
        wedding anniversaries of one person for the calendar year.
        """
        deceased = self._person_is_deceased(person)
        family_list = person.get_family_handle_list()
        self._collect_birthday(
            db, person, this_year, family_list, maiden_style, deceased
        )
        self._collect_death(db, person, this_year, deceased)
        self._collect_weddings(db, person, this_year, family_list)

    def _collect_birthday(
        self, db, person, this_year, family_list, maiden_style, deceased
    ):
        """
        Collects the birthday of one person for the calendar year.
        """
        birth_ref = person.get_birth_ref()
        birth_date = Date()
        if birth_ref:
            birth_event = db.get_event_from_handle(birth_ref.ref)
            if birth_event is not None:
                birth_date = birth_event.get_date_object()

        if not self.birthday or not birth_date.is_regular():
            return
        birth_date_g = gregorian(birth_date)
        year = birth_date_g.get_year()
        month = birth_date_g.get_month()
        day = birth_date_g.get_day()
        if month <= 0 or day <= 0:
            return
        prob_alive_date = Date(this_year, month, day)
        month, day = birth_date_g.anniversary(this_year)
        father_surname = self._birthday_surname(
            db, person, family_list, maiden_style
        )
        short_name = self.get_name(person, father_surname)
        alive = not deceased and probably_alive(
            person, db, prob_alive_date
        )
        if (self.alive and alive) or not self.alive:
            text = self._cal_person_link(person.handle, short_name)
            self.add_day_item(
                text,
                year,
                month,
                day,
                "Birthday",
                None,
                birth_date_g,
                deceased=deceased,
            )

    def _collect_death(self, db, person, this_year, deceased):
        """
        Collects the anniversary of the death of one person for the
        calendar year.
        """
        if not self.death_anniv:
            return
        death_event = get_death_or_fallback(db, person)
        if not death_event:
            return
        death_date = death_event.get_date_object()
        if not death_date.is_regular():
            return
        death_date_g = gregorian(death_date)
        year = death_date_g.get_year() or this_year
        month = death_date_g.get_month()
        day = death_date_g.get_day()
        if month <= 0 or day <= 0:
            return
        short_name = self.get_name(person)
        prob_alive_date = Date(this_year, month, day)
        alive = not deceased and probably_alive(
            person, db, prob_alive_date
        )
        if (self.alive and alive) or not self.alive:
            text = self._cal_person_link(person.handle, short_name)
            self.add_day_item(
                text,
                year,
                month,
                day,
                "Death",
                None,
                death_date,
                deceased=True,
            )

    def _collect_weddings(self, db, person, this_year, family_list):
        """
        Collects the wedding anniversaries of one person for the calendar
        year.
        """
        if not self.anniv:
            return
        for fhandle in family_list:
            fam = db.get_family_from_handle(fhandle)
            if fam is None:
                continue
            if fam.get_father_handle() != person.handle:
                continue
            spouse_handle = fam.get_mother_handle()
            if not spouse_handle:
                continue
            spouse = db.get_person_from_handle(spouse_handle)
            if spouse is None:
                continue
            self._collect_wedding(
                db, person, spouse, fam, this_year
            )

    def _collect_wedding(
        self,
        db,
        person,
        spouse,
        fam,
        this_year,
    ):
        """
        Collects one wedding anniversary of a person: the union of the
        couple. A union whose partners both state as living, and which
        states no divorce, states an entry of the calendar.
        """
        if self._person_is_deceased(person):
            return
        if self._person_is_deceased(spouse):
            return
        if get_divorce_event(db, fam):
            return
        marriage_event = get_marriage_event(db, fam)
        if not marriage_event:
            return
        event_date = marriage_event.get_date_object()
        if not event_date.is_regular():
            return
        event_date = gregorian(event_date)
        year = event_date.get_year()
        month, day = event_date.anniversary(this_year)
        prob_alive_date = Date(this_year, month, day)

        alive1 = probably_alive(person, db, prob_alive_date)
        alive2 = probably_alive(spouse, db, prob_alive_date)
        if not alive1 or not alive2:
            return

        sections = getattr(self.report, "_crisp_sections", {})
        use_family_link = (
            sections.get("families", False)
            and fam.handle in self.report.obj_dict[Family]
        )
        if use_family_link:
            couple = self._("%(spouse)s and %(person)s") % {
                "spouse": self.get_name(spouse),
                "person": self.get_name(person),
            }
            text = self._cal_family_link(fam.handle, couple)
        else:
            spouse_name = self._cal_person_link(
                spouse.handle, self.get_name(spouse)
            )
            short_name = self._cal_person_link(
                person.handle, self.get_name(person)
            )
            spse = self._("%(spouse)s and %(person)s")
            text = spse % {
                "spouse": spouse_name,
                "person": short_name,
            }
        self.add_day_item(
            text,
            year,
            month,
            day,
            "Anniversary",
            None,
            Date(0, 0, 0),
            deceased=False,
        )

    def get_name(self, person, maiden_name=None):
        """
        Returns the display name of a person under the name format of the
        report. A wife whose entry states the married surname closes her
        name with her own surname in parentheses, so the calendar states
        both the name that she married under and the name that she was
        born with.
        """
        if person is None:
            return ""

        display_name = super().get_name(person, maiden_name)
        if (
            not getattr(self, "_nee_mode", False)
            or maiden_name is None
            or person.gender != Person.FEMALE
        ):
            return display_name

        married_name = None
        for name in person.get_alternate_names():
            if int(name.get_type()) == NameType.MARRIED:
                married_name = name
                break
        married_surname = (
            married_name.get_primary_surname().get_surname()
            if married_name is not None
            else maiden_name
        )
        married_surname = (married_surname or "").strip()
        own_surname_obj = person.get_primary_name().get_primary_surname()
        own_surname = (own_surname_obj.get_surname() or "").strip()

        if (
            own_surname
            and married_surname
            and own_surname.casefold() != married_surname.casefold()
        ):
            return "%s (%s %s)" % (
                display_name,
                self._("n\u00e9e"),
                own_surname,
            )
        return display_name

    def _build_day_nav_map(self, year):
        """
        Returns the address of every day of a calendar year beside the
        addresses of the day before it and the day after it. A day that
        carries an entry of the calendar states a page, and the first and
        the last day of the year state no neighbour beyond the span.
        """
        keys = []
        for month in range(1, 13):
            for day in range(1, 32):
                if self.calendar.get(month, {}).get(day):
                    keys.append("%04d%02d%02d" % (year, month, day))

        nav_map = {}
        for index, key in enumerate(keys):
            prev_key = keys[index - 1] if index else None
            if index + 1 < len(keys):
                next_key = keys[index + 1]
            else:
                next_key = None
            nav_map[key] = (prev_key, next_key)
        return nav_map

    def _day_events(self, year, month, day):
        """
        Returns the events of one day as rows of a kind label, a subject,
        and a quiet detail. The anniversaries of the day follow in the
        order of the year of the record, a birthday before a wedding and
        a wedding before an anniversary of a death. An entry of an
        incomplete date states no row.
        """
        # A day that the calendar does not state states no row.
        try:
            Date(year, month, day)
        except ValueError:
            return []
        collected = []
        for entry in self.calendar.get(month, {}).get(day, []):
            (
                text,
                kind,
                event_date,
                age_at_death,
                dead_date,
                deceased,
            ) = entry
            if event_date == Date.EMPTY:
                continue
            nyears = year - event_date.get_year()
            if nyears < 0:
                continue
            order = self._CAL_KINDS.get(kind, len(self._CAL_KINDS))
            key = (event_date.get_year(), order)
            collected.append(
                (
                    key,
                    kind,
                    text,
                    event_date,
                    dead_date,
                )
            )
        collected.sort(key=lambda item: item[0])

        rows = []
        for item in collected:
            kind = item[1]
            text = item[2]
            event_date = item[3]
            dead_date = item[4]
            if kind == "Birthday":
                detail = self._birthday_detail(dead_date)
                rows.append((self._("Birthday"), text, detail))
            elif kind == "Anniversary":
                detail = self._anniversary_detail(event_date)
                rows.append((self._("Anniversary"), text, detail))
            elif kind == "Death":
                detail = self._death_detail(dead_date)
                rows.append((self._("Death"), text, detail))
        return rows

    def _birthday_detail(self, dead_date):
        """
        Returns the quiet detail of a birthday: the birth date that the
        calendar entry states.
        """
        born_str = ""
        if isinstance(dead_date, Date):
            born_str = self.rlocale.get_date(dead_date)
        return self._("Born %s") % born_str

    def _anniversary_detail(self, event_date):
        """
        Returns the quiet detail of a wedding anniversary: the date of
        the marriage, or the label of the wedding when the record states
        no date.
        """
        marr_str = ""
        if event_date.get_year() > 0:
            marr_str = self.rlocale.get_date(event_date)
        if not marr_str:
            return self._("Wedding")
        return self._("Married %s") % marr_str

    def _death_detail(self, dead_date):
        """
        Returns the quiet detail of the anniversary of a death: the date
        of the death, or an empty detail when the record states no date.
        """
        death_str = ""
        if isinstance(dead_date, Date):
            death_str = self.rlocale.get_date(dead_date)
        if death_str:
            return self._("Died %s") % death_str
        return ""

    def _day_label(self, month, day):
        """
        Returns the label of one day of a month: the name of the month and
        the number of the day in the order of the date format of the site,
        and no year, so a heading of a day stays evergreen. The date
        displayer states a year of zero, so the label reads the month
        vocabulary of the displayer directly.
        """
        displayer = self.rlocale.date_displayer
        month_name = displayer.long_months[month].capitalize()
        if getattr(displayer, "format", 0) in (2, 3):
            return "%s %d" % (month_name, day)
        return "%d %s" % (day, month_name)

    def _cal_roster(self, rows):
        """
        Returns the events of one day as the roster of the day, where a
        row states the kind of the event, its subject, and its detail.
        """
        roster = Html("ul", class_="crisp-person-roster crisp-cal-roster")
        for kind_label, subject, detail in rows:
            row = Html("li", class_="crisp-cal-row")
            roster += row
            row += Html(
                "span",
                kind_label,
                class_="crisp-meta-label crisp-cal-kind",
                inline=True,
            )
            row += " "
            row += Html(
                "span",
                subject,
                class_="crisp-cal-subject",
                inline=True,
            )
            if detail:
                row += " "
                row += Html(
                    "span",
                    detail,
                    class_="crisp-lifespan",
                    inline=True,
                )
        return roster

    def _cal_heading_bar(self, label, prev_url, next_url):
        """
        Returns the heading bar of a calendar page: the control of the
        period before the label, the label itself, and the control of the
        period after it. A boundary of the calendar states an inert
        control in place of a link, the arrow of every control is hidden
        from a screen reader, and the link controls state an accessible
        name that reads the period that they reach.
        """
        bar = Html("div", class_="crisp-cal-header")
        if prev_url:
            bar += Html(
                "a",
                "&lsaquo;",
                href=prev_url,
                class_="crisp-cal-nav",
                **{"aria-label": self._("Previous")},
                inline=True,
            )
        else:
            bar += Html(
                "span",
                "&lsaquo;",
                class_="crisp-cal-nav crisp-cal-nav-disabled",
                **{"aria-hidden": "true"},
                inline=True,
            )
        bar += Html("h2", label, inline=True)
        if next_url:
            bar += Html(
                "a",
                "&rsaquo;",
                href=next_url,
                class_="crisp-cal-nav",
                **{"aria-label": self._("Next")},
                inline=True,
            )
        else:
            bar += Html(
                "span",
                "&rsaquo;",
                class_="crisp-cal-nav crisp-cal-nav-disabled",
                **{"aria-hidden": "true"},
                inline=True,
            )
        return bar

    def _neighbour_month_url(self, year, month, offset):
        """
        Returns the address of the neighbouring month page, wrapping at
        the boundary of the calendar span.
        """
        target_month = month + offset
        target_year = year
        if target_month < 1:
            target_month = 12
            target_year -= 1
        elif target_month > 12:
            target_month = 1
            target_year += 1
        if target_year < self.start_year:
            target_year = self.end_year
        elif target_year > self.end_year:
            target_year = self.start_year
        name = str(target_month) + self.ext
        if target_year == year:
            return name
        return "../%s/%s" % (target_year, name)

    def month_navigation(self, nr_up, year, current_key):
        """
        Returns the navigation row of the months of a calendar page. Every
        month reaches its page in the folder of the year, the month of the
        page states the current state of the row, and a year index
        control follows the months where the report states that index.
        """
        navigation = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Calendar months")},
        )
        short_months = self.rlocale.date_displayer.short_months
        for month in range(1, 13):
            name = short_months[month]
            href = str(month) + self.ext
            if current_key is not None and str(month) == str(current_key):
                navigation += Html(
                    "a",
                    name,
                    href=href,
                    attr='aria-current="page"',
                    class_="crisp-tool-current",
                    inline=True,
                )
            else:
                navigation += Html("a", name, href=href, inline=True)

        if self.makeoneday:
            href = "fullyearlinked" + self.ext
            if current_key == "fullyearlinked":
                navigation += Html(
                    "a",
                    self._("All months"),
                    href=href,
                    attr='aria-current="page"',
                    class_="crisp-tool-current",
                    inline=True,
                )
            else:
                navigation += Html(
                    "a", self._("All months"), href=href, inline=True
                )
        return navigation

    def year_glance(self, year):
        """
        Writes the index of the days of one year. The page states the
        navigation row of the months above one card that holds a row per
        month, where a row states the name of the month and a control to
        each day of the month that carries an event.
        """
        date_displayer = self.rlocale.date_displayer
        cal_fname = "cal/%s/fullyearlinked" % str(year)
        output_file, sio = self.report.create_file(cal_fname)

        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("All months"),
            cal=2,
            description=self._crisp_directory_description(
                self._("Calendar")
            ),
        )

        with Html("div", class_="content", id="YearGlance") as content:
            outerwrapper += content
            content += self.month_navigation(2, year, "fullyearlinked")

            section, body = self._crisp_section(
                "all-months", self._("All months")
            )
            content += section
            roster = Html(
                "ul", class_="crisp-person-roster crisp-cal-year-list"
            )
            body += roster
            for month in range(1, 13):
                roster += self._year_month_row(year, month, date_displayer)

        footer = self.write_footer(None, cal=2)
        outerwrapper += (FULLCLEAR, footer)
        self.xhtml_writer(page, output_file, sio, 0)

    def _year_month_row(self, year, month, date_displayer):
        """
        Returns one row of the index of a year: the name of the month and
        a control to each day of the month that carries an event.
        """
        rows_by_day = {}
        for day in range(1, 32):
            events = self._day_events(year, month, day)
            if events:
                rows_by_day[day] = events

        label = date_displayer.long_months[month].capitalize()
        row = Html("li", class_="crisp-cal-row")
        row += Html("a", label, href="%d%s" % (month, self.ext), inline=True)

        if rows_by_day:
            days = Html("span", class_="crisp-cal-days")
            row += days
            for day in sorted(rows_by_day):
                days += Html(
                    "a",
                    str(day),
                    href="%04d%02d%02d%s" % (year, month, day, self.ext),
                    class_="crisp-cal-day-pill",
                    **{
                        "aria-label": html_escape(
                            self._day_label(month, day)
                        )
                    },
                    inline=True,
                )
        return row

    def one_day(self, year, month, day, prev_key, next_key):
        """
        Writes the page of one day of the calendar. The page states the
        navigation row of the months, the heading bar of the day, and one
        card that holds the events of that day.
        """
        cal_fname = "cal/%s/%04d%02d%02d" % (str(year), year, month, day)
        output_file, sio = self.report.create_file(cal_fname)

        day_label = self._day_label(month, day)
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            day_label,
            cal=2,
            description=self._crisp_directory_description(
                self._("Calendar")
            ),
        )

        with Html("div", class_="content", id="OneDay") as content:
            outerwrapper += content
            content += self.month_navigation(2, year, str(month))

            prev_url = None
            if prev_key:
                prev_url = prev_key + self.ext
            next_url = None
            if next_key:
                next_url = next_key + self.ext
            content += self._cal_heading_bar(day_label, prev_url, next_url)

            section, body = self._crisp_section("day-events", self._("Events"))
            content += section
            body += self._cal_roster(self._day_events(year, month, day))

        footer = self.write_footer(None, cal=2)
        outerwrapper += (FULLCLEAR, footer)
        self.xhtml_writer(page, output_file, sio, 0)

    def create_page_index(self):
        """
        Writes the entry page of the calendar. A script reaches the month
        of the current date at once, a reader without a script receives
        the refresh of the document, and the card of the page states
        every month of the year so that either reader arrives at a month.
        """
        year = Today().get_year()
        cal_fname = "cal/%s/index" % str(year)
        output_file, sio = self.report.create_file(cal_fname)

        page, head, dummy_body, outerwrapper = self.write_header(
            self._("Calendar"),
            cal=2,
            description=self._crisp_directory_description(
                self._("Calendar")
            ),
        )
        noscript = Html("noscript")
        noscript += Html(
            "meta",
            attr='http-equiv="refresh" content="0; url=1%s"' % self.ext,
            indent=False,
        )
        head += noscript
        head += (
            "<script>window.location.replace("
            "String(new Date().getMonth() + 1) + %s);</script>"
            % _crisp_json_for_script(self.ext)
        )

        with Html("div", class_="content", id="WebCalIndex") as content:
            outerwrapper += content
            content += self.month_navigation(2, year, None)

            section, body = self._crisp_section(
                "all-months", self._("All months")
            )
            content += section
            roster = Html(
                "ul", class_="crisp-person-roster crisp-cal-year-list"
            )
            body += roster
            long_months = self.rlocale.date_displayer.long_months
            for month in range(1, 13):
                row = Html("li", class_="crisp-cal-row")
                roster += row
                row += Html(
                    "a",
                    long_months[month].capitalize(),
                    href="%d%s" % (month, self.ext),
                    inline=True,
                )

        footer = self.write_footer(None, cal=2)
        outerwrapper += (FULLCLEAR, footer)
        self.xhtml_writer(page, output_file, sio, 0)

    def webcalendar(self, year):
        """
        Writes one page per month of the calendar. A month page states the
        navigation row of the months, the heading bar of the month, and
        one section card per day that carries an event.
        """
        date_displayer = self.rlocale.date_displayer
        for month in range(1, 13):
            month_label = date_displayer.long_months[month].capitalize()
            cal_fname = "cal/%s/%s" % (str(year), str(month))
            output_file, sio = self.report.create_file(cal_fname)
            page, dummy_head, dummy_body, outerwrapper = self.write_header(
                month_label,
                cal=2,
                description=self._crisp_directory_description(
                    self._("Calendar")
                ),
            )

            with Html("div", class_="content", id="WebCal") as content:
                outerwrapper += content
                content += self.month_navigation(2, year, str(month))
                content += self._cal_heading_bar(
                    month_label,
                    self._neighbour_month_url(year, month, -1),
                    self._neighbour_month_url(year, month, 1),
                )
                written = 0
                for day in range(1, 32):
                    rows = self._day_events(year, month, day)
                    if not rows:
                        continue
                    written += 1
                    content += self._day_card(year, month, day, rows)
                if not written:
                    section, body = self._crisp_section(
                        "empty-month", month_label
                    )
                    content += section
                    body += Html(
                        "p",
                        self._("No events recorded for %s.") % month_label,
                    )

            footer = self.write_footer(None, cal=2)
            outerwrapper += (FULLCLEAR, footer)
            self.xhtml_writer(page, output_file, sio, 0)

    def _day_card(self, year, month, day, rows):
        """
        Returns the card of one day of a month: a band that names the day
        and opens the page of that day where the report states single
        days, above the roster of the events of the day.
        """
        day_label = self._day_label(month, day)
        if self.makeoneday:
            href = "%04d%02d%02d%s" % (year, month, day, self.ext)
            day_title = Html("a", day_label, href=href, inline=True)
        else:
            day_title = day_label
        section, body = self._crisp_section("day-%02d" % day, day_title)
        body += self._cal_roster(rows)
        return section


class _CrispMediaView:
    """
    The database view of the media pages with the media of a withheld
    record left out of the list of media handles, so the unused list, the
    counts, and the pages of the media tab state no such record. Every
    other call reaches the database of the report unchanged.
    """

    def __init__(self, database, withheld):
        self._crisp_database = database
        self._crisp_withheld = withheld

    def get_media_handles(self):
        """
        Returns the handles of the media records except those of the
        withheld records, in the order of the database view.
        """
        return [
            handle
            for handle in self._crisp_database.get_media_handles()
            if handle not in self._crisp_withheld
        ]

    def __getattr__(self, name):
        """
        Returns the attribute of the database view of the report for
        every name that this view does not state itself.
        """
        return getattr(self._crisp_database, name)


class CrispMediaPages(CrispRecordMixin, CrispBasePage, MediaPages):
    """
    Media directory and media detail pages of the site, rendered through
    the seams of the CrispWeb page base.
    """

    def display_pages(self, the_lang, the_title):
        """
        Generates the media directory and the media pages. A media that a
        record of the tree references while no page of the site reaches it
        belongs to a record that the site withholds, so it leaves the site
        with that record: it states no page, no file, and no row of the
        unused list. A media that no record references states a row of the
        unused list alone.
        """
        withheld = self.report._crisp_withheld_media()
        if not withheld:
            super().display_pages(the_lang, the_title)
            return
        database = self.r_db
        self.r_db = _CrispMediaView(database, withheld)
        try:
            super().display_pages(the_lang, the_title)
        finally:
            self.r_db = database

    def medialistpage(
        self, report, the_lang, the_title, sorted_media_handles
    ):
        """
        Renders the media directory of the site. The used records of the
        database view collate into one section card per bucket of their
        titles: a decade for a title that opens with a year, a letter for
        a title that opens with a letter, and the symbol or untitled card
        for the rest, beneath a sticky jump bar of those buckets. The
        unused records of the site keep a card of their own. Every row
        states the preview of its record, the link of the record, the
        date, and the mime type, and the page states no description
        paragraph.
        """
        self._crisp_init(report, the_lang, the_title)

        if self.create_images_index:
            output_file, sio = self.report.create_file("media")
        self.cur_fname = self.report.cur_fname
        result = self.write_header(
            self._("Media"),
            description=self._crisp_directory_description(
                self._("Media")
            ),
        )
        medialistpage, dummy_head, dummy_body, outerwrapper = result

        ldatec = 0
        with Html("div", class_="content", id="Gallery") as medialist:
            outerwrapper += medialist

            buckets, ordered, labels, ldatec = self._media_list_buckets(
                sorted_media_handles
            )

            nav = self._media_alpha_nav(ordered, labels)
            if nav is not None:
                medialist += nav

            if self.create_unused_media:
                media_count = len(self.r_db.get_media_handles())
            else:
                media_count = len(self.report.obj_dict[Media])
            message = self._("Creating list of media pages")
            with self.r_user.progress(
                self.report.pgrs_title(the_lang),
                message,
                media_count + 1,
            ) as step:
                for label in ordered:
                    medialist += self._media_bucket_section(
                        label, labels[label], buckets[label], step
                    )

                unused_section, ldatec = self._media_unused_section(
                    step, ldatec
                )
                if unused_section is not None:
                    medialist += unused_section

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.report.cur_fname = self.cur_fname
        if self.create_images_index:
            self.xhtml_writer(medialistpage, output_file, sio, ldatec)

    def _media_list_buckets(self, sorted_media_handles):
        """
        Returns the media records of the directory as buckets keyed by
        their title order, the bucket order, the anchors of the buckets,
        and the latest change time of the records.
        """
        ldatec = 0
        buckets = defaultdict(list)
        sort_keys = {}
        for media_handle in sorted_media_handles:
            media = self.r_db.get_media_from_handle(media_handle)
            if media is None:
                continue
            if media.get_change_time() > ldatec:
                ldatec = media.get_change_time()
            title = media.get_description() or ""
            label, order = _crisp_media_bucket(title)
            buckets[label].append((title, media_handle, media))
            sort_keys[label] = order
        ordered = sorted(buckets, key=lambda label: sort_keys[label])

        anchors = set()
        labels = {}
        for position, label in enumerate(ordered, 1):
            labels[label] = _crisp_anchor(label, position, anchors)
        return buckets, ordered, labels, ldatec

    def _media_alpha_nav(self, ordered, labels):
        """
        Returns the alphabet bar of the media directory, or None when the
        directory holds one bucket.
        """
        if len(ordered) <= 1:
            return None
        nav = Html(
            "nav",
            class_="crisp-alpha-nav",
            **{"aria-label": self._("Alphabetical index")},
        )
        for label in ordered:
            if len(label) == 1 and label.isalpha():
                aria = self._("Media beginning %s") % label
            else:
                aria = self._("Media: %s") % label
            nav += Html(
                "a",
                html_escape(label),
                href="#%s" % labels[label],
                class_="crisp-alpha-chip",
                **{"aria-label": html_escape(aria)},
                inline=True,
            )
        return nav

    def _media_bucket_section(self, label, anchor, entries, step):
        """
        Returns one section card of the media directory holding the rows
        of one bucket.
        """
        section, body = self._crisp_section(anchor, html_escape(label))
        roster = Html("ul", class_="crisp-person-roster")
        body += roster
        ordered_entries = sorted(
            entries,
            key=lambda entry: self.rlocale.sort_key(entry[0] or ""),
        )
        for title, media_handle, media in ordered_entries:
            roster += self._media_roster_row(
                media_handle,
                title or self._("[untitled]"),
                media,
            )
            step()
        return section

    def _media_unused_section(self, step, ldatec):
        """
        Returns the section card of the unused records of the site with
        the latest change time of those records, or None and the stated
        change time when no unused record stands on the site.
        """
        if not self.unused_media_handles:
            return None, ldatec
        section, body = self._crisp_section(
            "unusedmedia",
            self._("Unused images and documents"),
        )
        roster = Html("ul", class_="crisp-person-roster")
        body += roster
        for media_handle in self.unused_media_handles:
            media = self.r_db.get_media_from_handle(media_handle)
            if media is None:
                continue
            if media.get_change_time() > ldatec:
                ldatec = media.get_change_time()
            title = media.get_description() or self._("[untitled]")
            roster += self._media_roster_row(
                media_handle, title, media
            )
            step()
        return section, ldatec


    def _media_roster_row(self, media_handle, title, media):
        """
        Returns one row of the media directory: the preview of the
        record, the link to the page of the record, the date of the
        record, and the mime type of the record, stated on one line of
        the roster. The preview states the thumbnail of an image or the
        icon of the kind of the record.
        """
        row = Html("li", inline=True)
        row += self._media_row_preview(media_handle, media)
        row += " "
        row += self.media_ref_link(media_handle, title)
        metadata = []
        date_text = self.rlocale.get_date(media.get_date_object())
        if date_text:
            metadata.append(date_text)
        mime_type = media.get_mime_type()
        fmt = _crisp_media_format_label(mime_type, media.get_path() or "")
        if fmt:
            metadata.append(html_escape(fmt))
        if metadata:
            row += " "
            row += Html(
                "span",
                ", ".join(metadata),
                class_="crisp-lifespan",
                inline=True,
            )
        return row

    def _media_row_preview(self, media_handle, media):
        """
        Returns the preview of one media directory row, wrapped in the
        link to the page of the record. An image states its thumbnail,
        a record whose preview the site cannot state resolves to the
        icon of its kind, and a record of another media kind states that
        icon directly. The image states the title of the record as its
        alternate text, falling back to the file name and then to the
        untitled label, so the preview link states the record that it
        opens.
        """
        path = media.get_path() or ""
        remote = path.startswith(("http://", "https://"))
        if not remote and path:
            full_path = media_path_full(self.r_db, path)
            exists = bool(full_path and os.path.isfile(full_path))
        else:
            exists = bool(remote)
        kind = _crisp_media_kind(media.get_mime_type(), path, exists)
        thumb_cls = "crisp-media-row-thumb"
        if kind == "image":
            thumb_src = self._crisp_thumbnail_url(
                media_handle, media, uplink=False
            )
            if self._crisp_media_frameless(media):
                thumb_cls += " crisp-media-frameless"
        else:
            thumb_src = self._crisp_root_asset_url(
                self.report.build_url_image(
                    _crisp_media_icon_name(kind), "images", False
                )
            )
        alt_text = (
            html_escape(media.get_description() or "")
            or html_escape(os.path.basename(path.replace("\\", "/")) or "")
            or self._("[untitled]")
        )
        url = (
            self.report.build_url_fname(
                media_handle, "img", 2, image=True
            )
            + self.ext
        )
        link = Html(
            "a", href=url, class_="crisp-media-row-link", inline=True
        )
        link += Html(
            "img",
            src=thumb_src,
            alt=alt_text,
            class_=thumb_cls,
            inline=True,
        )
        return link

    def media_ref_link(self, handle, name, uplink=False):
        """
        Returns the reference link of a media record without a tooltip
        attribute.
        """
        url = (
            self.report.build_url_fname(
                handle, "img", uplink=2, image=True
            )
            + self.ext
        )
        name = html_escape(name)
        return Html("a", name, href=url)

    def media_nav_link(self, handle, name, uplink=False):
        """
        Returns the navigation link of a media page without a tooltip
        attribute. The link states the name of its control as the name
        and the identifier of the anchor, and it carries the control box
        of the gallery navigation.
        """
        url = (
            self.report.build_url_fname(handle, "img", uplink, image=True)
            + self.ext
        )
        name = html_escape(name)
        return Html(
            "a",
            name,
            id=name,
            href=url,
            class_="crisp-media-nav-link",
            inline=True,
        )

    def mediapage(self, report, the_lang, the_title, media_handle, info):
        """
        Writes one media detail page. The page states its title, the
        gallery navigation, the summary card of the record with the
        preview of the record beside the summary, the regions of the
        image, its notes, attributes, sources, and references, and the
        footer of the site, and every link of the page states no tooltip
        attribute.
        """
        media = report.database.get_media_from_handle(media_handle)
        if media is None:
            return
        self._crisp_init(report, the_lang, the_title, media.gramps_id)
        prev, next_, page_number, total_pages = info

        ldatec = media.get_change_time()

        _region_items = self.media_ref_rect_regions(media_handle)

        output_file, sio = self.report.create_file(media_handle, "img")
        self.uplink = True

        self.bibli = Bibliography()

        mime_type = _crisp_media_mime(media)
        path = (media.get_path() or "").strip()
        remote_target, esc_remote, newpath, kind = (
            self._media_page_source(
                media_handle, media, path, mime_type
            )
        )
        frameless = self._crisp_media_frameless(media)

        self.copy_thumbnail(media_handle, media)
        self.page_title = media.get_description()
        esc_page_title = html_escape(self.page_title)
        # A media record that states no description states the name of
        # its file as the alternate text of its preview, so every image
        # of the page carries a label that a screen reader can state.
        file_name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        alt_text = (
            esc_page_title
            or html_escape(file_name)
            or html_escape(media.get_gramps_id())
            or html_escape(self._("Media"))
        )
        result = self.write_header(
            "%s - %s" % (self._("Media"), self.page_title),
            description=self._crisp_record_description(
                self.page_title or file_name, self._("Media")
            ),
        )
        mediapage, dummy_head, dummy_body, outerwrapper = result

        with Html(
            "div", class_="content", id="GalleryDetail"
        ) as mediadetail:
            outerwrapper += mediadetail

            mediadetail += Html(
                "h2",
                esc_page_title or self._("[untitled]"),
                inline=True,
            )

            mediadetail += self._media_detail_nav(
                prev, next_, page_number, total_pages
            )

            section, body = self._crisp_section(
                "summaryarea", self._("Summary")
            )
            mediadetail += section
            layout = Html("div", class_="crisp-summary-layout")
            body += layout

            layout += self._media_snapshot(
                media,
                kind,
                mime_type,
                newpath,
                remote_target,
                esc_remote,
                alt_text,
                frameless,
                _region_items,
            )

            summary = self._media_detail_summary(media, mime_type, path)
            if summary is not None:
                layout += summary

            self._media_detail_sections(mediadetail, media, media_handle)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(mediapage, output_file, sio, ldatec)

    def _media_page_source(self, media_handle, media, path, mime_type):
        """
        Returns the source of one media record: its remote target, the
        escaped remote target, its local copy, and the media kind of its
        preview.
        """
        remote_target = False
        if path.lower().startswith(("http://", "https://")):
            remote_target = path
        esc_remote = html_escape(remote_target) if remote_target else ""

        newpath = None
        full_path = ""
        if not remote_target and path:
            full_path = media_path_full(self.r_db, path)
        target_exists = bool(full_path and os.path.isfile(full_path))
        if target_exists:
            newpath = self.copy_source_file(media_handle, media)
        kind = _crisp_media_kind(
            mime_type, path, target_exists or bool(remote_target)
        )
        return remote_target, esc_remote, newpath, kind

    def _media_detail_nav(self, prev, next_, page_number, total_pages):
        """
        Returns the gallery navigation of a media detail page with the
        previous link, the count of the record, and the next link.
        """
        medianav = Html(
            "nav",
            id="GalleryNav",
            class_="crisp-directory-tools crisp-media-nav",
            **{"aria-label": self._("Media navigation")},
        )
        if prev:
            medianav += self.media_nav_link(
                prev, self._("Previous"), True
            )
        data = self._(
            "%(strong1_strt)s%(page_number)d%(strong_end)s "
            "of %(strong2_strt)s%(total_pages)d%(strong_end)s"
        ) % {
            "strong1_strt": '<strong id="GalleryCurrent">',
            "strong2_strt": '<strong id="GalleryTotal">',
            "strong_end": "</strong>",
            "page_number": page_number,
            "total_pages": total_pages,
        }
        medianav += Html(
            "span",
            data,
            id="GalleryPages",
            class_="crisp-media-nav-count",
        )
        if next_:
            medianav += self.media_nav_link(
                next_, self._("Next"), True
            )
        return medianav

    def _media_snapshot(
        self,
        media,
        kind,
        mime_type,
        newpath,
        remote_target,
        esc_remote,
        alt_text,
        frameless,
        region_items,
    ):
        """
        Returns the preview of one media record as the snapshot box of
        its detail page.
        """
        if kind == "missing":
            mediadisplay = self._media_snapshot_missing(
                media, remote_target, esc_remote
            )
        elif kind == "image" and remote_target:
            mediadisplay = self._media_snapshot_remote_image(
                esc_remote, remote_target, alt_text, frameless
            )
        elif kind == "image":
            mediadisplay = self._media_snapshot_local_image(
                media, newpath, alt_text, frameless, region_items
            )
        elif kind in ("video", "audio"):
            mediadisplay = self._media_snapshot_av(
                kind, newpath, remote_target, esc_remote
            )
        else:
            mediadisplay = self._media_snapshot_other(
                media,
                kind,
                mime_type,
                newpath,
                remote_target,
                esc_remote,
                alt_text,
            )
        snapshot = Html("div", class_="snapshot")
        snapshot += mediadisplay
        return snapshot

    def _media_snapshot_missing(self, media, remote_target, esc_remote):
        """
        Returns the missing preview of a media record as its display box.
        """
        errormsg = self._("The file has been moved or deleted.")
        if remote_target:
            descr = media.get_description()
            if not descr:
                descr = remote_target
            errormsg = Html(
                "a",
                html_escape(descr),
                href=esc_remote,
                **self._crisp_ext_link_attrs(remote_target),
            )
        mediadisplay = Html("div", id="MediaDisplay")
        mediadisplay += Html(
            "span",
            errormsg,
            class_="MissingImage",
        )
        return mediadisplay

    def _media_snapshot_remote_image(
        self, esc_remote, remote_target, alt_text, frameless
    ):
        """
        Returns the remote preview of an image record as its display box.
        """
        remote_img = Html(
            "img",
            src=esc_remote,
            alt=alt_text,
        )
        if frameless:
            remote_img.attr += (
                ' class = "crisp-media-frameless"'
            )
        mediadisplay = Html("div", id="GalleryDisplay")
        mediadisplay += Html(
            "a",
            href=esc_remote,
            **self._crisp_ext_link_attrs(remote_target),
        ) + remote_img
        return mediadisplay

    def _media_image_regions(self, region_items):
        """
        Returns the region link list of a local image record, or None
        when the record states no region.
        """
        if not region_items:
            return None
        ordered = Html("ol", class_="RegionBox")
        while region_items:
            (
                name,
                coord_x,
                coord_y,
                width,
                height,
                linkurl,
            ) = region_items.pop()
            ordered += Html(
                "li",
                style="left:%d%%; "
                "top:%d%%; "
                "width:%d%%; "
                "height:%d%%;"
                % (
                    coord_x,
                    coord_y,
                    width,
                    height,
                ),
            ) + (
                Html(
                    "a",
                    Html("span", name, inline=True),
                    href=linkurl,
                    inline=True,
                )
            )
        return ordered

    def _media_image_style(self, width, max_width, has_regions):
        """
        Returns the style of a local image preview from its width, the
        maximum width of the page, and the presence of a region.
        """
        if has_regions and max_width > 0:
            return (
                "width: %dpx; max-width: 100%%;"
                " height: auto;" % max_width
            )
        if 0 < width < max_width:
            return (
                "width: %dpx; max-width: 100%%;"
                " height: auto;" % width
            )
        if width <= 0 and max_width > 0:
            return (
                "max-width: min(%dpx, 100%%);"
                " height: auto;" % max_width
            )
        if max_width <= 0:
            return "max-width: 100%; height: auto;"
        return (
            "width: %dpx; max-width: 100%%;"
            " height: auto;" % max_width
        )

    def _media_snapshot_local_image(
        self, media, newpath, alt_text, frameless, region_items
    ):
        """
        Returns the local preview of an image record as its display box.
        """
        has_regions = bool(region_items)
        orig_image_path = media_path_full(self.r_db, media.get_path())
        width, height = image_size(orig_image_path)
        max_width = self.report.options["maxinitialimagewidth"]
        url = self.report.build_url_fname(
            orig_image_path, None, self.uplink
        )
        if max_width > 0:
            gallery_style = (
                "max-width: min(%dpx, 100%%); height: auto"
                % max_width
            )
        else:
            gallery_style = "max-width: 100%; height: auto"
        mediadisplay = Html(
            "div",
            id="GalleryDisplay",
            style=gallery_style,
        )
        regions = self._media_image_regions(region_items)
        if regions is not None:
            mediadisplay += regions
        if orig_image_path != newpath:
            url = self.report.build_url_fname(
                newpath,
                None,
                self.uplink,
                image=True,
            )
        s_width = self._media_image_style(
            width, max_width, has_regions
        )
        local_img = Html(
            "img",
            src=url,
            style=s_width,
            alt=alt_text,
        )
        if frameless:
            local_img.attr += (
                ' class = "crisp-media-frameless"'
            )
        mediadisplay += Html("a", href=url) + local_img
        return mediadisplay

    def _media_snapshot_av(self, kind, newpath, remote_target, esc_remote):
        """
        Returns the preview of a video or audio record as its display box
        holding the player and the link to the file.
        """
        if kind == "video":
            class_ = "crisp-media-detail-video"
        else:
            class_ = "crisp-media-detail-audio"
        if remote_target:
            url = esc_remote
        else:
            url = self.report.build_url_fname(
                newpath, None, self.uplink, image=True
            )
        mediadisplay = Html("div", id="GalleryDisplay")
        mediadisplay += Html(
            kind,
            src=url,
            controls="controls",
            preload="metadata",
            class_=class_,
        )
        link_para = Html("p", class_="crisp-media-detail-link")
        link_para += Html(
            "a",
            self._("Open file"),
            href=url,
            **self._crisp_ext_link_attrs(url),
        )
        mediadisplay += link_para
        return mediadisplay

    def _media_document_preview(self, media, mime_type, img_url):
        """
        Returns the preview image of a document record, or the stated
        image when the thumbnailer states no preview.
        """
        with tempfile.TemporaryDirectory() as dirname:
            thmb_path = os.path.join(dirname, "document.png")
            try:
                if run_thumbnailer(
                    mime_type,
                    media_path_full(self.r_db, media.get_path()),
                    thmb_path,
                    320,
                ):
                    preview = self.report.build_path(
                        "preview", media.get_handle()
                    )
                    npath = os.path.join(
                        preview, media.get_handle()
                    ) + ".png"
                    self.report.copy_file(thmb_path, npath)
                    img_url = self.report.build_url_fname(
                        npath,
                        None,
                        self.uplink,
                        image=True,
                    )
            except OSError:
                pass
        return img_url

    def _media_snapshot_other(
        self,
        media,
        kind,
        mime_type,
        newpath,
        remote_target,
        esc_remote,
        alt_text,
    ):
        """
        Returns the preview of a media record of another kind as its
        display box holding the icon of its kind and the link to the
        file.
        """
        img_url = self.report.build_url_image(
            _crisp_media_icon_name(kind),
            "images",
            self.uplink,
        )
        if not remote_target and mime_type:
            img_url = self._media_document_preview(
                media, mime_type, img_url
            )
        mediadisplay = Html("div", id="GalleryDisplay")
        link_url = ""
        if remote_target:
            link_url = esc_remote
        elif newpath:
            link_url = self.report.build_url_fname(
                newpath,
                None,
                self.uplink,
                image=True,
            )
        icon = Html(
            "img",
            src=img_url,
            class_="crisp-media-thumb",
            alt=alt_text,
        )
        if link_url:
            mediadisplay += Html(
                "a",
                href=link_url,
                **self._crisp_ext_link_attrs(link_url),
            ) + icon
        else:
            mediadisplay += icon
        return mediadisplay

    def _media_summary_date(self, media):
        """
        Returns the date of a media record as the text of its summary, or
        an empty string when the record states no date.
        """
        date = media.get_date_object()
        if date and date is not Date.EMPTY:
            return self.rlocale.get_date(date) or ""
        return ""

    def _media_summary_cites(self, media, date_text, mime_type):
        """
        Returns the citation of a media record with the citation of its
        date and the citation of its file, or None triples when the
        report states no source.
        """
        cite = None
        if self.report.options.get("inc_sources", True):
            cite = self._render_cite(
                list(media.get_citation_list())
            )
        date_cite = None
        file_cite = None
        if cite is not None:
            if date_text:
                date_cite = cite
            elif mime_type:
                file_cite = cite
        return cite, date_cite, file_cite

    def _media_cited_value(self, value, cite):
        """
        Returns a summary value carrying the citation that supports it,
        or the value alone when no citation supports it.
        """
        if cite is not None:
            return self._crisp_inline_cite(value, cite)
        return value

    def _media_detail_summary(self, media, mime_type, path):
        """
        Returns the summary card of one media record as its list of
        recorded values, or None when the record states no value.
        """
        summary = Html("dl", class_="crisp-summary")
        stated = False

        date_text = self._media_summary_date(media)
        cite, date_cite, file_cite = self._media_summary_cites(
            media, date_text, mime_type
        )
        cited = date_cite is not None or file_cite is not None

        media_gid = media.get_gramps_id()
        if not self.noid and media_gid:
            self._crisp_summary_row(
                summary, self._("Gramps ID"), media_gid
            )
            stated = True

        file_format = _crisp_media_format_label(mime_type, path)
        if file_format:
            value = self._media_cited_value(
                html_escape(file_format), file_cite
            )
            self._crisp_summary_row(
                summary, self._("File Type"), value
            )
            stated = True

        if date_text:
            value = self._media_cited_value(date_text, date_cite)
            self._crisp_summary_row(
                summary, self._("Date"), value
            )
            stated = True

        tags = self._crisp_tag_chips(media)
        if tags is not None:
            self._crisp_summary_row(summary, self._("Tags"), tags)
            stated = True

        if cite is not None and not cited:
            self._crisp_summary_row(
                summary, self._("Citations"), cite
            )
            stated = True

        if stated:
            return summary
        return None

    def _media_detail_sections(self, mediadetail, media, media_handle):
        """
        Adds the notes, attributes, sources, and references of one media
        record to its detail page.
        """
        notelist = self.display_note_list(media.get_note_list(), Media)
        if notelist is not None:
            mediadetail += notelist

        attrlist = self._crisp_filter_attrs(
            media.get_attribute_list()
        )
        if attrlist:
            attrsection, attrtable = self.display_attribute_header()
            self.display_attr_list(attrlist, attrtable)
            mediadetail += attrsection

        if self.report.options.get("inc_sources", True):
            srclist = self.display_media_sources(media)
            if srclist is not None:
                mediadetail += srclist

        reflist = self.display_bkref_list(Media, media_handle)
        if reflist is not None:
            mediadetail += reflist


class CrispRepositoryPages(CrispRecordMixin, CrispBasePage, RepositoryPages):
    """
    Repository directory and repository detail pages of the site,
    rendered through the seams of the CrispWeb page base.
    """

    def repositorylistpage(
        self, report, the_lang, the_title, repos_dict, keys
    ):
        """
        Renders the repository directory of the site. The page states the
        columns of the index, the type and the name of every record, and
        the untitled label of a record that states no name, and it states
        no description paragraph.
        """
        self._crisp_init(report, the_lang, the_title)

        output_file, sio = self.report.create_file("repositories")
        result = self.write_header(
            self._("Repositories"),
            description=self._crisp_directory_description(
                self._("Repositories")
            ),
        )
        repolistpage, dummy_head, dummy_body, outerwrapper = result

        ldatec = 0
        with Html(
            "div", class_="content", id="RepositoryList"
        ) as repositorylist:
            outerwrapper += repositorylist

            section, body = self._crisp_section(
                "repositories", self._("Repositories")
            )
            repositorylist += section
            roster = Html("ul", class_="crisp-person-roster")
            body += roster

            for key in keys:
                repo, handle = repos_dict[key]

                row = Html("li", inline=True)
                if repo.get_name():
                    row += self.repository_link(
                        handle,
                        repo.get_name(),
                        repo.get_gramps_id(),
                        self.uplink,
                    )
                    ldatec = max(ldatec, repo.get_change_time())
                else:
                    row += self._("[untitled]")

                row += " "
                row += Html(
                    "span",
                    html_escape(self._(repo.type.xml_str())),
                    class_="crisp-lifespan",
                    inline=True,
                )
                roster += row

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(repolistpage, output_file, sio, ldatec)

    def repositorypage(self, report, the_lang, the_title, repo, handle):
        """
        Renders one repository page: the summary of its identity, its
        addresses, its web links, its notes, and the references that
        point at it.
        """
        gid = repo.get_gramps_id()
        self._crisp_init(report, the_lang, the_title, gid)
        ldatec = repo.get_change_time()

        output_file, sio = self.report.create_file(handle, "repo")
        self.uplink = True
        repositorypage, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                self._("Repositories"),
                description=self._crisp_record_description(
                    repo.get_name(), self._("Repository")
                ),
            )
        )

        with Html(
            "div", class_="content", id="RepositoryDetail"
        ) as repositorydetail:
            outerwrapper += repositorydetail

            repositorydetail += Html(
                "h2",
                html_escape(repo.get_name() or self._("[untitled]")),
                inline=True,
            )

            section, body = self._crisp_section(
                "summaryarea", self._("Summary")
            )
            summary = Html("dl", class_="crisp-summary")
            body += summary
            stated = False

            if not self.noid and gid:
                self._crisp_summary_row(summary, self._("Gramps ID"), gid)
                stated = True

            self._crisp_summary_row(
                summary,
                self._("Type"),
                html_escape(self._(repo.get_type().xml_str())),
            )
            stated = True

            tags = self._crisp_tag_chips(repo)
            if tags is not None:
                self._crisp_summary_row(summary, self._("Tags"), tags)

            if stated:
                repositorydetail += section

            repo_address = self.display_addr_list(
                repo.get_address_list(), False
            )
            if repo_address is not None:
                repositorydetail += repo_address

            urllist = self.display_url_list(repo.get_url_list())
            if urllist is not None:
                repositorydetail += urllist

            notelist = self.display_note_list(
                repo.get_note_list(), Repository
            )
            if notelist is not None:
                repositorydetail += notelist

            ref_list = self.display_bkref_list(
                Repository, repo.get_handle()
            )
            if ref_list is not None:
                repositorydetail += ref_list

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(repositorypage, output_file, sio, ldatec)


class CrispCitationPages(CrispBasePage, CitationPages):
    """
    Citation reference pages of the site, rendered through the seams of
    the CrispWeb page base.
    """


class CrispThumbnailPreviewPage(CrispBasePage, ThumbnailPreviewPage):
    """
    Thumbnail preview page of the site, rendered through the seams of the
    CrispWeb page base. The preview list states one section card per
    collation bucket of the media titles beneath a sticky jump bar, so a
    title that opens with a year reads in its decade, a title that opens
    with a letter reads under that letter, and the symbol and untitled
    records read last. A record of any media kind states the preview of
    its kind, and no separate roster of references repeats the strip.
    """

    def __init__(self, report, the_lang, the_title, cb_progress):
        """
        Builds the thumbnail preview page of a generation pass and
        advances the progress step of the report. Every record of the
        view states one thumbnail, an image states its preview, a record
        of another media kind states the icon of that kind, and the
        image carries the title of the record and its MIME type as its
        tooltip.
        """
        self._crisp_init(report, the_lang, the_title)
        self.create_thumbs_only = report.options["create_thumbs_only"]
        self.create_thumbs_index = self.report.options[
            "create_thumbs_index"
        ]

        media_keys = self._thumb_media_keys()
        buckets, ordered, labels = self._thumb_buckets(media_keys)

        if self.create_thumbs_index:
            output_file, sio = self.report.create_file("thumbnails")
        result = self.write_header(
            self._("Thumbnails"),
            description=self._crisp_directory_description(
                self._("Thumbnails")
            ),
        )
        thumbnailpage, dummy_head, dummy_body, outerwrapper = result

        with Html("div", class_="content", id="Preview") as previewpage:
            outerwrapper += previewpage

            nav = self._thumb_alpha_nav(ordered, labels)
            if nav is not None:
                previewpage += nav

            self._thumb_render_sections(
                previewpage, ordered, labels, buckets, cb_progress
            )

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        if self.create_thumbs_index:
            self.xhtml_writer(thumbnailpage, output_file, sio, 0)

    def _thumb_sort_key(self, handle):
        """
        Returns the collation key of a media record, with an empty title
        and an empty identifier for a handle that states no record.
        """
        photo = self.r_db.get_media_from_handle(handle)
        if photo is None:
            return (self.rlocale.sort_key(""), "")
        return (
            self.rlocale.sort_key(photo.get_description() or ""),
            photo.get_gramps_id() or "",
        )

    def _thumb_media_keys(self):
        """
        Returns the handles of the media records of the preview in
        collation order, appended with the unused records of the site
        when the report states them.
        """
        media_keys = sorted(
            self.report.obj_dict[Media],
            key=self._thumb_sort_key,
        )
        if self.create_unused_media:
            withheld = self.report._crisp_withheld_media()
            for media_ref in self.r_db.get_media_handles():
                if media_ref in self.report.obj_dict[Media]:
                    continue
                if media_ref in withheld:
                    continue
                media_keys.append(media_ref)
        return media_keys

    def _thumb_buckets(self, media_keys):
        """
        Returns the media records of the preview as buckets keyed by
        their title order, the bucket order, and the anchors of the
        buckets.
        """
        buckets = defaultdict(list)
        sort_keys = {}
        for media_handle in media_keys:
            photo = self.r_db.get_media_from_handle(media_handle)
            if photo is None:
                continue
            path = photo.get_path() or ""
            remote = path.startswith(("http://", "https://"))
            if not remote and path:
                full_path = media_path_full(self.r_db, path)
                exists = bool(full_path and os.path.isfile(full_path))
            else:
                exists = bool(remote)
            kind = _crisp_media_kind(
                photo.get_mime_type(), path, exists
            )
            desc = photo.get_description() or ""
            label, order = _crisp_media_bucket(desc)
            buckets[label].append((desc, media_handle, photo, kind))
            sort_keys[label] = order

        ordered = sorted(buckets, key=lambda label: sort_keys[label])

        anchors = set()
        labels = {}
        for position, label in enumerate(ordered, 1):
            labels[label] = _crisp_anchor(label, position, anchors)
        return buckets, ordered, labels

    def _thumb_alpha_nav(self, ordered, labels):
        """
        Returns the alphabet bar of the thumbnail preview, or None when
        the preview holds one bucket.
        """
        if len(ordered) <= 1:
            return None
        nav = Html(
            "nav",
            class_="crisp-alpha-nav",
            **{"aria-label": self._("Alphabetical index")},
        )
        for label in ordered:
            if len(label) == 1 and label.isalpha():
                aria = self._("Thumbnails beginning %s") % label
            else:
                aria = self._("Thumbnails: %s") % label
            nav += Html(
                "a",
                html_escape(label),
                href="#%s" % labels[label],
                class_="crisp-alpha-chip",
                **{"aria-label": html_escape(aria)},
                inline=True,
            )
        return nav

    def _thumb_render_sections(
        self, previewpage, ordered, labels, buckets, cb_progress
    ):
        """
        Adds the section cards of the thumbnail preview to the page, one
        card per bucket holding the thumbnail strip of its records.
        """
        for label in ordered:
            section, body = self._crisp_section(
                labels[label], html_escape(label)
            )
            previewpage += section
            strip = Html("div", class_="crisp-media-strip")
            body += strip
            entries = sorted(
                buckets[label],
                key=lambda entry: self.rlocale.sort_key(entry[0]),
            )
            for desc, media_handle, photo, kind in entries:
                strip += self._thumbnail_card(
                    media_handle, photo, desc, kind
                )
                cb_progress()

    def _thumbnail_card(self, media_handle, photo, ptitle, kind):
        """
        Returns one thumbnail of the preview strip as the card of the
        media strip of the site. An image states its preview, a record
        whose preview the site cannot state resolves to the icon of its
        kind, and a record of another media kind states that icon
        directly. The image states the title of the record and its MIME
        type as its tooltip, falling back to the file name of an
        untitled record, and its alternate text states the title of the
        record for a screen reader.
        """
        card = Html("div", class_="crisp-media-card")
        path = photo.get_path() or ""
        fname = os.path.basename(path.replace("\\", "/")) if path else ""
        mime_type = _crisp_media_mime(photo)
        fmt = _crisp_media_format_label(mime_type, path)
        base_title = (ptitle or "").strip() or fname
        title_text = (
            "%s (%s)" % (base_title, fmt)
            if (base_title and fmt)
            else base_title
        )
        alt_text = (
            html_escape(ptitle or "")
            or html_escape(fname)
            or self._("Document")
        )

        if kind == "image":
            thumb_url = self._crisp_thumbnail_url(
                media_handle, photo, uplink=False
            )
            card += self.thumb_hyper_image(
                thumb_url,
                "img",
                media_handle,
                ptitle,
                filename=fname,
                title_text=title_text,
                frameless=self._crisp_media_frameless(photo),
            )
            return card

        icon_url = self._crisp_root_asset_url(
            self.report.build_url_image(
                _crisp_media_icon_name(kind), "images", False
            )
        )
        image = Html(
            "img",
            src=icon_url,
            alt=alt_text,
            class_="crisp-media-thumb",
            inline=True,
        )
        if title_text:
            image.attr += ' title = "%s"' % html_escape(title_text)
        if self.create_thumbs_only:
            card += image
            return card
        url = (
            self.report.build_url_fname(
                media_handle, "img", 2, image=True
            )
            + self.ext
        )
        card += Html("a", href=url, inline=True) + image
        return card

    def thumb_hyper_image(
        self,
        thumbnail_url,
        subdir,
        fname,
        name,
        filename="",
        title_text="",
        frameless=False,
    ):
        """
        Returns one thumbnail of the preview strip as the cell of the
        media strip of the site, opening the page of the record when the
        site states the pages of its media. A record without a title
        states the document label as its alternate text, and the image
        states the tooltip that the caller resolves, falling back to the
        title of the record and then to the file name of an untitled
        record, so the link reaches the record without a tooltip of its
        own. An image that states transparency states no frame around
        it.
        """
        alt_text = html_escape(name) or self._("Document")
        if not title_text:
            title_text = (name or "").strip() or filename
        url = (
            "/".join(self.report.build_subdirs(subdir, fname) + [fname])
            + self.ext
        )
        thumb_cls = "crisp-media-thumb"
        if frameless:
            thumb_cls += " crisp-media-frameless"
        image = Html(
            "img",
            src=thumbnail_url,
            alt=alt_text,
            class_=thumb_cls,
            inline=True,
        )
        if title_text:
            image.attr += ' title = "%s"' % html_escape(title_text)
        if self.create_thumbs_only:
            return image
        return Html("a", href=url, inline=True) + image


class CrispHomePage(CrispBasePage, HomePage):
    """
    Home page of the site, rendered through the seams of the CrispWeb
    page base.
    """

    def write_header(self, the_title, cal=0):
        """
        Returns the page, head, body, and outer wrapper of the home page
        with a description that names the families of the site, so the
        entry page of the site states what the archive holds.
        """
        return super().write_header(
            the_title,
            cal=cal,
            description=self._crisp_home_description(),
        )


class CrispContactPage(CrispRecordMixin, CrispBasePage, ContactPage):
    """
    Contact page of the site, stating the contact details of the report
    as a summary card of labelled rows together with the image and the
    note of the page as cards of the site, rather than the raw span
    block of the legacy report. Every row states a value that the report
    defines and omits a field that the report leaves empty.
    """

    def __init__(self, report, the_lang, the_title):
        """
        Builds the contact page of a generation pass from the contact
        details that the report states.
        """
        self._crisp_init(report, the_lang, the_title)

        output_file, sio = self.report.create_file("contact")
        result = self.write_header(
            self._("Contact"),
            description=self._crisp_directory_description(
                self._("Contact")
            ),
        )
        contactpage, head, dummy_body, outerwrapper = result

        with Html("div", class_="content", id="Contact") as contact:
            outerwrapper += contact

            rows = self._contact_summary_rows()
            if rows:
                section, body = self._crisp_section(
                    "summaryarea", self._("Contact")
                )
                contact += section
                summary = Html("dl", class_="crisp-summary")
                body += summary
                for label, value in rows:
                    self._crisp_summary_row(summary, label, value)

            contactimg = self.add_image("contactimg", head, 200)
            if contactimg is not None:
                image_section, image_body = self._crisp_section(
                    "contactimage", self._("Media")
                )
                contact += image_section
                image_body += contactimg

            note_section, ldatec = self._contact_note_section()
            if note_section is not None:
                contact += note_section

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(contactpage, output_file, sio, 0)

    def _contact_summary_rows(self):
        """
        Returns the summary rows of the contact page, one row for each
        field that states a value. The name, address, and email follow
        the Researcher details of the Gramps preferences while the report
        asks for them and the fields of the dialog otherwise.
        """
        options = self.report.options
        use_researcher = bool(options.get("contact_use_researcher", False))
        name = email = addr = locality = ""
        city = state = postal = country = ""
        if use_researcher:
            res = get_researcher()
            name = (res.name or "").replace(",,,", "").strip()
            email = (res.email or "").strip()
            addr = (res.addr or "").strip()
            locality = (res.locality or "").strip()
            city = (res.city or "").strip()
            state = (res.state or "").strip()
            postal = (res.postal or "").strip()
            country = (res.country or "").strip()
        else:
            name = (options.get("contact_name") or "").strip()
            email = (options.get("contact_email") or "").strip()
            addr = (options.get("contact_addr") or "").strip()
            city = (options.get("contact_city") or "").strip()
            state = (options.get("contact_state") or "").strip()
            postal = (options.get("contact_postal") or "").strip()
            country = (options.get("contact_country") or "").strip()
        phone = (options.get("contact_phone") or "").strip()
        website = self._contact_links_value(
            options.get("contact_website") or ""
        )
        social = self._contact_links_value(
            options.get("contact_social") or ""
        )
        rows = []
        if name:
            rows.append((self._("Name"), html_escape(name)))
        if email:
            rows.append((self._("Email"), self._contact_email_value(email)))
        if phone:
            rows.append((self._("Telephone"), html_escape(phone)))
        if website is not None:
            rows.append((self._("Website"), website))
        if social is not None:
            rows.append((self._("Social media"), social))
        if addr:
            rows.append((self._("Address"), html_escape(addr)))
        if locality:
            rows.append((self._("Locality"), html_escape(locality)))
        if city:
            rows.append((self._("City"), html_escape(city)))
        if state:
            rows.append((self._("State/ Province"), html_escape(state)))
        if postal:
            rows.append((self._("Postal code"), html_escape(postal)))
        if country:
            rows.append((self._("Country"), html_escape(country)))
        return rows

    def _contact_email_value(self, email):
        """
        Returns the email address of the contact page as a mailto link
        when it states a standard address, and as plain text otherwise,
        so an obfuscated address of a public site reads as written.
        """
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            return html_escape(email)
        return Html(
            "a",
            html_escape(email),
            href="mailto:%s" % html_escape(email),
            inline=True,
        )

    def _contact_links_value(self, raw):
        """
        Returns the value of a contact field that states one or more web
        entries, as a link for every entry that states http or https and
        as plain text otherwise. The entries are separated by a comma or
        a semicolon and read on one line, or None when the field states
        no entry.
        """
        items = []
        for item in re.split(r"[,;]", raw):
            item = item.strip()
            if not item:
                continue
            if item.lower().startswith(("http://", "https://")):
                cleaned = _crisp_clean_url(item)
                if cleaned and self._crisp_safe_url(cleaned):
                    items.append(
                        Html(
                            "a",
                            html_escape(item),
                            href=html_escape(cleaned),
                            inline=True,
                            **self._crisp_ext_link_attrs(cleaned),
                        )
                    )
                    continue
            items.append(html_escape(item))
        if not items:
            return None
        if len(items) == 1:
            return items[0]
        span = Html("span", inline=True)
        for index, value in enumerate(items):
            if index:
                span += ", "
            span += value
        return span

    def _contact_note_section(self):
        """
        Returns the section card of the note that the report states as
        the contact note with the change time of the note, or None and
        zero when no contact note stands on the site.
        """
        ldatec = 0
        note_id = self.report.options.get("contactnote", "")
        if not note_id:
            return None, ldatec
        note = self.r_db.get_note_from_gramps_id(note_id)
        if not note:
            return None, ldatec
        ldatec = note.get_change_time()
        note_block = self.display_note_list([note.get_handle()])
        if note_block is None:
            return None, ldatec
        note_section, note_body = self._crisp_section(
            "contactnote", self._("Notes")
        )
        note_body += note_block
        return note_section, ldatec


class CrispDownloadPage(CrispBasePage, DownloadPage):
    """
    Download page of the site, rendered through the seams of the CrispWeb
    page base. The files of the report state a roster row each, holding
    the link to the file, its description, its last modification, and
    its checksum, rather than a table of the legacy report.
    """

    def __init__(self, report, the_lang, the_title):
        """
        Builds the download page of a generation pass from the files that
        the report shares.
        """
        self._crisp_init(report, the_lang, the_title)

        if not self.report.inc_download:
            return

        dl_fname = self.report.dl_fname
        dl_descr = self.report.dl_descr
        if not dl_fname:
            return

        output_file, sio = self.report.create_file("download")
        result = self.write_header(
            self._("Download"),
            description=self._crisp_directory_description(
                self._("Download")
            ),
        )
        downloadpage, dummy_head, dummy_body, outerwrapper = result

        with Html("div", class_="content", id="Download") as download:
            outerwrapper += download

            section, body = self._crisp_section(
                "download", self._("Download")
            )
            download += section
            roster = Html("ul", class_="crisp-person-roster")
            body += roster

            stated = 0
            for key in dl_fname:
                path = dl_fname[key]
                if not path:
                    continue
                fname = os.path.basename(path)
                if not fname:
                    continue
                stated += 1
                link_target = "../" + fname if the_lang else fname
                description = dl_descr.get(key, "") or ""

                roster += self._download_row(
                    fname, link_target, description, path
                )

            if not stated:
                roster += Html(
                    "li", self._("No file to download"), inline=True
                )

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(downloadpage, output_file, sio, 0)

    def _download_row(self, fname, link_target, description, path):
        """
        Returns one row of the download roster holding the link to the
        file, its description, its last modification, and its checksum.
        """
        row = Html("li")
        row += Html(
            "a", html_escape(fname), href=link_target, inline=True
        )
        if description:
            row += " "
            row += Html(
                "span",
                html_escape(description),
                class_="crisp-lifespan",
                inline=True,
            )

        metadata = []
        if os.path.exists(path):
            try:
                modified = datetime.datetime.fromtimestamp(
                    os.stat(path).st_mtime
                )
                checksum = create_checksum(path)
                if not os.path.exists(fname):
                    self.report.copy_file(path, fname)
            except OSError:
                metadata.append(self._("Cannot open file"))
            else:
                metadata.append(
                    "%s: %s" % (self._("Last Modified"), modified)
                )
                metadata.append(
                    "%s: %s"
                    % (self._("MD5"), html_escape(checksum))
                )
        else:
            metadata.append(self._("Cannot open file"))

        row += Html(
            "div", ", ".join(metadata), class_="crisp-event-meta"
        )
        return row




class CrispIntroductionPage(CrispBasePage, IntroductionPage):
    """
    Introduction page of the site, rendered through the seams of the
    CrispWeb page base.
    """

    def write_header(self, the_title, cal=0):
        """
        Returns the page, head, body, and outer wrapper of the
        introduction page with the description of a directory page.
        """
        return super().write_header(
            the_title,
            cal=cal,
            description=self._crisp_directory_description(the_title),
        )


_CRISP_LANG_REDIRECT = """
function lang() {
  var folders = %s;
  var tags = navigator.languages ||
             [navigator.language || navigator.userLanguage || ""];
  var found = folders[0];
  var matched = false;
  for (var i = 0; i < tags.length && !matched; i++) {
    var tag = String(tags[i]).replace("-", "_").toLowerCase();
    var base = tag.split("_")[0];
    for (var j = 0; j < folders.length; j++) {
      if (folders[j].toLowerCase() === tag) {
        found = folders[j];
        matched = true;
        break;
      }
    }
    for (var k = 0; k < folders.length && !matched; k++) {
      if (folders[k].toLowerCase().split("_")[0] === base) {
        found = folders[k];
        matched = true;
        break;
      }
    }
  }
  window.location.replace("./" + found + "/index%s");
}
"""


class CrispIndexPage(CrispBasePage, IndexPage):
    """
    Language index of the site, rendered through the seams of the
    CrispWeb page base. The page states the site title, the roster of
    the languages of the site, and the script that opens the folder of
    the browser language, so a reader of a multi-language site reaches
    one language of the site from its root.
    """

    def __init__(self, report, langs):
        """
        Writes the root index of a multi-language site. The page states
        one link per language, each naming its language in that language
        alone, and a reader whose browser language matches no language of
        the site reaches the first language of the report.
        """
        self._crisp_init(report, None, "index")
        self.title_str = getattr(report, "title", None) or self.title_str
        output_file, sio = report.create_file("index", ext="index")
        page, head, body = Html.page(
            html_escape(self.title_str.strip()),
            self.report.encoding,
            _crisp_bcp47_lang(langs[0][0]),
        )
        body.attr = ' onload="lang();"'

        head += Html(
            "meta",
            name="viewport",
            content="width=device-width, initial-scale=1",
            indent=False,
        )
        head += Html(
            "meta",
            name="text-scale",
            content="scale",
            indent=False,
        )
        head += Html(
            "meta",
            name="description",
            content=html_escape(
                self._crisp_meta_description(
                    self._("Home"), self._crisp_home_description()
                )
            ),
            indent=False,
        )
        robots = _crisp_robots_meta(self.report)
        if robots is not None:
            head += robots
        head += Html(
            "link",
            type="text/css",
            href=crisp_stylesheet_url(self),
            media="all",
            rel="stylesheet",
            indent=False,
        )
        folders = [lang[0] for lang in langs]
        head += Html(
            "script",
            _CRISP_LANG_REDIRECT
            % (_crisp_json_for_script(folders), self.ext),
        )

        outerwrapper = Html("div", id="outerwrapper")
        body += outerwrapper
        outerwrapper += self._crisp_skip_link()
        header = Html("header", id="header")
        outerwrapper += header
        header += Html(
            "h1",
            html_escape(self.title_str.strip()),
            id="SiteTitle",
            inline=True,
        )
        content = Html("div", class_="content", id="LangIndex")
        outerwrapper += content
        content += Html(
            "h2", html_escape(self._("Language")), inline=True
        )
        content += self._crisp_lang_roster(langs)
        outerwrapper += self.write_footer(None)

        self.xhtml_writer(page, output_file, sio, 0)
        self.report.close_file(output_file, sio, 0)

    def _crisp_lang_roster(self, langs):
        """
        Returns the roster of the languages of the site, one link per
        language, each naming its language in that language alone and
        declaring its BCP 47 code as its lang and hreflang attributes
        while opening the root index of that language. The report
        returns to its default locale after the roster.
        """
        roster = Html("ul", class_="crisp-person-roster")
        en_locale = self.report.set_locale("en")
        languages = en_locale.get_language_dict()
        for code, title in langs:
            lang_name = None
            for name, lang_code in languages.items():
                if lang_code == code:
                    lang_name = name
                    break
            if lang_name is None:
                lang_name = title
            def_locale = self.report.set_locale(code)
            local_lang = def_locale.translation.sgettext(lang_name)
            lang_txt = html_escape(local_lang)
            url = "./%s/index%s" % (code, self.ext)
            bcp47_lang = code.split(".")[0]
            bcp47_lang = bcp47_lang.replace("_", "-")
            roster += Html(
                "li",
                Html(
                    "a",
                    lang_txt,
                    href=url,
                    lang=bcp47_lang,
                    hreflang=bcp47_lang,
                    inline=True,
                ),
                inline=True,
            )
        self.report.set_locale(self.report.default_lang)
        return roster


class CrispHeatmapPage(CrispBasePage, HeatmapPage):
    """
    Heatmap pages of the site, rendered through the seams of the CrispWeb
    page base.
    """

    def heatmaplistpage(self, report, the_lang, the_title, events):
        """
        Renders the heatmap directory of the site. The page states one
        jump bar naming each filter kind that the page carries, and it
        states the events section, the surnames section, and the tags
        section of the filter, each as one section card holding its
        alphabet bar and its column of letter cards. A filter kind whose
        records resolve to no place on the map states no section, and the
        page states no description paragraph.
        """
        date = 0
        output_file, sio = self.report.create_file("heatmaps")
        self.uplink = False
        result = self.write_header(
            self._("Heatmaps"),
            description=self._crisp_directory_description(
                self._("Heatmaps")
            ),
        )
        indlistpage, dummy_head, dummy_body, outerwrapper = result
        self.cur_fname = self.report.cur_fname

        content = Html("div", class_="content", id="Heatmaps")
        outerwrapper += content

        self._heatmap_filter_events()

        selected_surnames = self._heatmap_selected_surnames(
            the_lang, the_title
        )
        selected_tags = self._heatmap_selected_tags(the_lang, the_title)
        self.places = []

        sections = []
        event_items = [
            (self._crisp_event_type_label(evt), evt) for evt in self.events
        ]
        section = self._heatmap_card_section(
            "HeatmapEvents", self._("Events"), event_items, "heatmap_evt_"
        )
        if section is not None:
            sections.append((section, "HeatmapEvents", self._("Events")))
        surname_items = [
            (value[0], value[0]) for value in selected_surnames
        ]
        section = self._heatmap_card_section(
            "HeatmapSurnames",
            self._("Surnames"),
            surname_items,
            "heatmap_sur_",
        )
        if section is not None:
            sections.append(
                (section, "HeatmapSurnames", self._("Surnames"))
            )
        tag_items = [(value[0], value[0]) for value in selected_tags]
        section = self._heatmap_card_section(
            "HeatmapTags", self._("Tags"), tag_items, "heatmap_tag_"
        )
        if section is not None:
            sections.append((section, "HeatmapTags", self._("Tags")))

        jump_bar = self._heatmap_jump_bar(sections)
        if jump_bar is not None:
            content += jump_bar
        for section, _dummy_id, _dummy_title in sections:
            content += section

        footer = self.write_footer(date)
        outerwrapper += (FULLCLEAR, footer)

        self.report.cur_fname = self.cur_fname
        self.xhtml_writer(indlistpage, output_file, sio, date)

    def _heatmap_filter_events(self):
        """
        Keeps the events of the heatmap that resolve to a place on the
        map.
        """
        filtered_events = []
        for evt in self.events:
            if self._crisp_event_type_hidden(evt):
                continue
            self.lookingfor = self._crisp_event_type_label(evt)
            self.places = []
            self.get_all_events(evt)
            if self.places:
                filtered_events.append(evt)
        self.events[:] = filtered_events

    def _heatmap_selected_surnames(self, the_lang, the_title):
        """
        Writes the heatmap page of each selected surname that resolves to
        a place on the map and returns the surnames that stand.
        """
        selected_surnames = []
        surname_list = get_surnames_list(self.r_db)
        surname_list.sort(key=lambda entry: entry[1], reverse=True)
        for item in self.report.options["selected_surnames"]:
            index = 0
            for value in surname_list:
                if int(item) == index:
                    self.places = []
                    self.get_surname_events(value[2])
                    if self.places:
                        selected_surnames.append(value)
                        self.heatmappage(
                            self.report,
                            the_lang,
                            the_title,
                            surname=value,
                        )
                index += 1
        return selected_surnames

    def _heatmap_selected_tags(self, the_lang, the_title):
        """
        Writes the heatmap page of each selected tag that resolves to a
        place on the map and returns the tags that stand.
        """
        selected_tags = []
        tag_list = get_tags_list(self.r_db)
        for item in self.report.options["selected_tags"]:
            index = 0
            for value in tag_list:
                if int(item) == index:
                    self.places = []
                    self.get_tag_events(value)
                    if self.places:
                        selected_tags.append(value)
                        self.heatmappage(
                            self.report,
                            the_lang,
                            the_title,
                            tag=value,
                        )
                index += 1
        return selected_tags

    def _heatmap_jump_bar(self, sections):
        """
        Returns the jump bar of the heatmap directory, or None when the
        directory holds one section.
        """
        if len(sections) <= 1:
            return None
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Heatmap categories")},
        )
        for _dummy_section, section_id, title in sections:
            tools += Html(
                "a",
                title,
                href="#%s" % section_id,
                class_="crisp-tool-chip",
                inline=True,
            )
        return tools

    def _heatmap_card_section(self, section_id, title, items, prefix):
        """
        Returns one section card of the heatmap directory together with
        its alphabet bar and its column of letter cards, or None when the
        filter states no entry. An entry is a pair of the label that the
        cards state and the name that its link opens, so the cards read in
        the order of the labels and every bucket of the alphabet holds one
        card.
        """
        if not items:
            return None
        section, body = self._crisp_section(section_id, title)

        groups = {}
        scripts = {}
        for display_label, raw_key in items:
            bucket, is_script = _crisp_alpha_bucket(
                display_label,
                unknown_label=self._("International"),
            )
            groups.setdefault(bucket, []).append((display_label, raw_key))
            scripts[bucket] = is_script

        ordered = sorted(
            groups,
            key=lambda bucket: (
                2 if bucket is None else (1 if scripts.get(bucket) else 0),
                "" if bucket is None else self.rlocale.sort_key(bucket),
            ),
        )

        anchors = {}
        for bucket in ordered:
            label = _crisp_index_label(bucket, translator=self._)
            anchors[bucket] = "%s%s" % (prefix, _crisp_heat_slug(label))

        if len(ordered) > 1:
            nav = Html(
                "nav",
                class_="crisp-alpha-nav",
                **{
                    "aria-label": html_escape(self._("%s index") % title),
                },
            )
            for bucket in ordered:
                chip_text = _crisp_index_label(bucket, translator=self._)
                if len(chip_text) == 1 and chip_text.isalpha():
                    aria = self._(
                        "%(section)s beginning %(letter)s"
                    ) % {"section": title, "letter": chip_text}
                else:
                    aria = self._("%(section)s: %(label)s") % {
                        "section": title,
                        "label": chip_text,
                    }
                nav += Html(
                    "a",
                    html_escape(chip_text),
                    href="#%s" % anchors[bucket],
                    **{"aria-label": html_escape(aria)},
                    inline=True,
                )
            body += nav

        grid = Html("div", class_="crisp-directory-grid")
        body += grid
        for bucket in ordered:
            card = Html(
                "section", class_="crisp-letter-card", id=anchors[bucket]
            )
            grid += card
            card += Html(
                "h4",
                html_escape(_crisp_index_label(bucket, translator=self._)),
                inline=True,
            )
            listing = Html("ul")
            card += listing
            for _dummy_label, raw_key in sorted(
                groups[bucket],
                key=lambda entry: self.rlocale.sort_key(entry[0]),
            ):
                row = Html("li", inline=True)
                row += self.heatmap_link(raw_key)
                listing += row
        return section

    def heatmappage(
        self,
        report,
        the_lang,
        the_title,
        event_type=None,
        surname=None,
        tag=None,
    ):
        """
        Writes the heatmap page of one event type, surname, or tag. The
        page states the map canvas, the popup containers, the coordinates
        of the selected places, the marker payload, and the footer of the
        site, and it states no description paragraph. A surname filter
        that stands for a record without a surname states the unknown
        surname label in the page heading, while the address of the page
        keeps the absent heatmap slug.
        """
        date = 0
        self.places = []
        self.tracelife = []
        self.count = 0
        self.vallat = float(0.0)
        self.vallon = float(0.0)
        self.uplink = True
        if event_type and self._crisp_event_type_hidden(event_type):
            return
        if event_type:
            self.lookingfor = self._crisp_event_type_label(event_type)
            output_file, sio = self.report.create_file(
                _crisp_heat_slug(event_type), "heat"
            )
            result = self.write_header(
                event_type,
                description=self._crisp_directory_description(
                    self.lookingfor
                ),
            )
            events = self.get_all_events(event_type)
            tracelife = self.create_tracelife(self.places, events)
        elif surname:
            output_file, sio = self.report.create_file(
                _crisp_heat_slug(surname[0]), "heat"
            )
            surname_label = (
                self._(_CRISP_UNKNOWN_SURNAME)
                if _crisp_surname_absent(surname[0])
                else surname[0]
            )
            result = self.write_header(
                surname_label,
                description=self._crisp_directory_description(
                    surname_label
                ),
            )
            selected = self.get_surname_events(surname[2])
            tracelife = self.create_tracelife(self.places, selected)
        elif tag:
            output_file, sio = self.report.create_file(
                _crisp_heat_slug(tag[0]), "heat"
            )
            result = self.write_header(
                tag[0],
                description=self._crisp_directory_description(tag[0]),
            )
            selected = self.get_tag_events(tag)
            tracelife = self.create_tracelife(self.places, selected)
        else:
            return
        heatmappage, head, dummy_body, outerwrapper = result

        midx_, midy_, dummy_spanx, dummy_spany = [None] * 4

        head += self._crisp_ol_assets()

        with Html("div", class_="content", id="HeatmapMap") as maparea:
            outerwrapper += maparea

            switcher = self._crisp_map_switcher_html()
            if switcher is not None:
                maparea += switcher

            with Html("div", id="map_canvas") as canvas:
                maparea += canvas

            with Html("div", id="popup", class_="ol-popup") as popup:
                maparea += popup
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
                    "div", id="popup-content", class_="ol-popup-content"
                )
            with Html("div", id="tooltip", class_="ol-popup") as tooltip:
                maparea += tooltip
                tooltip += Html("div", id="tooltip-content")

        start_zoom = self.report.options["start_zoom"]

        if self.count:
            start_lat = self.vallat / self.count
            start_lon = self.vallon / self.count
        else:
            start_lat = 0.0
            start_lon = 0.0

        with Html(
            "script", indent=False
        ) as jsc:
            outerwrapper += jsc

            marker_path = self.report.build_url_image(
                "marker.png", "images", self.uplink
            )

            if midy_ is None:
                center_lon = float(start_lon)
                center_lat = float(start_lat)
            else:
                center_lon = float(midy_)
                center_lat = float(midx_)
            jsc += self._crisp_ol_map_script(
                "heatmap",
                tracelife,
                center_lon,
                center_lat,
                start_zoom,
                marker_path,
                self.radius,
                self.blur,
            )

        footer = self.write_footer(date)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(heatmappage, output_file, sio, date)

    def create_tracelife(self, places, handles):
        """
        Returns the marker list of the place records of a heatmap page.
        Every marker states its coordinates, the title of its place, and
        the popup links of its events, and no link states a tooltip
        attribute. A title without a place link states as document text,
        so the popup renders the title of the record alone.
        """
        number_markers = len(places)
        places_list = []
        for place in places:
            places_list.append(place.get_all())
        sorted_places = sorted(places_list, key=lambda x: x[0])
        placetitle = "unknown"
        tracelife = "["
        if number_markers > 0:
            for index in range(number_markers):
                (
                    dummy_name,
                    latitude,
                    longitude,
                    dummy_count,
                    placetitle,
                    events,
                ) = sorted_places[index]
                placetitle = html_escape(str(placetitle or ""))
                links = "''"
                for event_ID in events:
                    event = self.r_db.get_event_from_gramps_id(event_ID)
                    if event:
                        handle = event.get_place_handle()
                        if handle:
                            place = self.r_db.get_place_from_handle(
                                handle
                            )
                            if place is not None:
                                placename = (
                                    self._crisp_event_place_display(
                                        place, event
                                    )
                                )
                                p_fname = (
                                    self.report.build_url_fname(
                                        handle, "plc", self.uplink
                                    )
                                    + self.ext
                                )
                                placetitle = ' <a href="%s">%s</a>' % (
                                    html_escape(p_fname),
                                    html_escape(placename),
                                )

                        bkref_list = self.report.bkref_dict[Event][
                            event.handle
                        ]
                        for ref in bkref_list:
                            bkref_class, bkref_hdle, dummy_role = ref
                            if bkref_class == Person:
                                person = (
                                    self.r_db.get_person_from_handle(
                                        bkref_hdle
                                    )
                                )
                                links = (
                                    self._crisp_heatmap_tracelife_links(
                                        links,
                                        person,
                                        ref,
                                        event,
                                    )
                                )
                tracelife = self._create_family_tracelife(
                    tracelife, placetitle, latitude, longitude, links
                )
            tracelife += "]"
        else:
            tracelife += "]"
        return tracelife

    def _crisp_heatmap_tracelife_links(self, links, person, ref, event):
        """
        Returns the popup markup of one event of a person as an encoded
        script string. The base page states the shared formatting of the
        popup, and the report states whether the entry links the event.
        """
        return self._crisp_tracelife_links(
            links,
            person,
            ref,
            event,
            inc_events=bool(self.report.options["inc_events"]),
        )

    def _create_family_tracelife(
        self, tracelife, placetitle, latitude, longitude, links
    ):
        """
        Returns the marker list of one place of a heatmap page. The title
        of the place and the popup markup of its events state as encoded
        strings, so the list is valid script whatever text a record holds.
        """
        tracelife += """
    [%f, %f, %s, %s],""" % (
            float(longitude),
            float(latitude),
            _crisp_json_for_script(placetitle),
            links,
        )
        return tracelife
