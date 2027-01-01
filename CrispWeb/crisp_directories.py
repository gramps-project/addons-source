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
CrispWeb directory pages.

States the place, surname, source, event, and address book directories of
the site together with the helpers those directories share.
"""

from collections import defaultdict

from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.display.name import displayer as _nd
from gramps.gen.lib import (
    Date,
    Event,
    Family,
    Media,
    Person,
    Place,
    PlaceName,
    Repository,
    Source,
)
from gramps.gen.plug.report import Bibliography, utils
from gramps.plugins.lib.libhtml import Html
from gramps.plugins.webreport.addressbook import AddressBookPage
from gramps.plugins.webreport.addressbooklist import AddressBookListPage
from gramps.plugins.webreport.common import (
    FULLCLEAR,
    GOOGLE_MAPS,
    MARKER_PATH,
    MARKERS,
    AlphabeticIndex,
    get_surname_from_person,
    html_escape,
    name_to_md5,
)
from gramps.plugins.webreport.event import EventPages
from gramps.plugins.webreport.place import PlacePages
from gramps.plugins.webreport.source import SourcePages
from gramps.plugins.webreport.surname import SurnamePage
from gramps.plugins.webreport.surnamelist import SurnameListPage

from crisp_base import (
    _CRISP_ABSENT_SURNAME,
    _CRISP_UNKNOWN_SURNAME,
    N_,
    CrispBasePage,
    CrispRecordMixin,
    _crisp_alpha_bucket,
    _crisp_anchor,
    _crisp_bcp47_lang,
    _crisp_bucket_absent,
    _crisp_collation_initial,
    _crisp_collation_key,
    _crisp_json_for_script,
    _crisp_living_surname,
    _crisp_surname_absent,
)

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext
ngettext = _trans.ngettext


class CrispPlacePages(CrispRecordMixin, CrispBasePage, PlacePages):
    """
    Place pages renderer whose directory arranges the place records of the
    database view by the jurisdiction that holds them. The page states one
    section card per country, the regions of that country as shelves of
    the card, and one roster of the places beneath each shelf. A row states
    the local name of its record, the timescale of its events, the number
    of them, and the tags that it carries, and the records that state no
    country close the page in one unassigned card. A record that no event
    and no person reaches states no row at all. The page carries a sticky
    jump bar of the countries of the roster.
    """

    def placelistpage(self, report, the_lang, the_title):
        """
        Renders the place directory. Every place that an event or a person
        of the database reaches appears once, beneath the card of its
        country and beneath the shelf of its region, in the local name that
        those headings do not state, with the timescale and the tags of its
        events. The records that state no country stand at the end of the
        page in one unassigned card. A report that states the unused places
        of the database states every place of it.
        """
        self._crisp_init(report, the_lang, the_title)
        # The directory states every country of the roster on one page,
        # so no record links to another index page of the site.
        self.uplink = False

        output_file, sio = self.report.create_file("places")
        listing_page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("Places"),
            description=self._crisp_directory_description(
                self._("Places")
            ),
        )

        options = getattr(self.report, "options", {})
        include_unused = bool(options.get("inc_uplaces", False))
        indexed = getattr(self.report, "obj_dict", {}).get(Place, {})

        records, containers, ldatec = self._crisp_collect_place_records(
            include_unused, indexed
        )
        groups, country_order, region_order = self._crisp_group_place_buckets(
            records, containers, include_unused
        )
        self._crisp_render_country_cards(
            groups, country_order, region_order, outerwrapper
        )

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(listing_page, output_file, sio, ldatec)

    def _crisp_collect_place_records(self, include_unused, indexed):
        """
        Returns the places of the roster, the structural containers among
        them, and the change time of the newest of the records.
        """
        ldatec = 0
        records = {}
        for _dummy_key, value in self.report.obj_dict[PlaceName].items():
            if not isinstance(value, tuple) or len(value) < 2:
                continue
            handle = value[0]
            if isinstance(handle, tuple):
                handle = handle[0]
            if handle in records:
                continue
            if not include_unused and handle not in indexed:
                continue
            place = self.r_db.get_place_from_handle(handle)
            if place is None:
                continue
            # A record that no event and no person reaches states no
            # jurisdiction, so the directory states it only when the
            # report states every place of the database.
            if not include_unused and not self._crisp_place_referenced(
                place
            ):
                continue
            if place.get_change_time() > ldatec:
                ldatec = place.get_change_time()
            records[handle] = (
                self._place_display_title(place, value[1]),
                place,
            )
        containers = self._crisp_place_containers(records)
        return records, containers, ldatec

    def _crisp_place_containers(self, records):
        """
        Returns the handles of the records that hold another place of the
        hierarchy, so the directory states a container only where it
        carries events of its own.
        """
        containers = set()
        for handle, (_dummy_display, place) in records.items():
            parents = self.r_db.find_backlink_handles(
                place.get_handle(), include_classes=["Place"]
            )
            for _dummy_class, child in parents:
                if child == handle:
                    continue
                containers.add(handle)
                break
        return containers

    def _crisp_group_place_buckets(self, records, containers,
                                   include_unused):
        """
        Returns the rows of the directory grouped beneath their country
        and region, with the order of the countries and of the regions.
        """
        unassigned = self._("Other / Unassigned")
        buckets = self._crisp_place_era_buckets(
            records, containers, include_unused
        )
        groups = {}
        country_order = []
        region_order = {}
        entries = []
        for bucket in buckets.values():
            entries.extend(bucket)
        for handle, country, era, label in entries:
            country = country or unassigned
            if country not in groups:
                groups[country] = {}
                country_order.append(country)
            regions = groups[country]
            region = era["region"]
            if region not in regions:
                regions[region] = []
                region_order.setdefault(country, []).append(region)
            regions[region].append(
                (
                    self.rlocale.sort_key(_crisp_collation_key(era["city"])),
                    self.rlocale.sort_key(_crisp_collation_key(label)),
                    label,
                    handle,
                    era,
                )
            )

        country_order.sort(key=self.rlocale.sort_key)
        if unassigned in country_order:
            country_order.remove(unassigned)
            country_order.append(unassigned)
        for country in country_order:
            for region in region_order[country]:
                groups[country][region].sort(
                    key=lambda entry: (entry[0], entry[1])
                )
            region_order[country].sort(key=self.rlocale.sort_key)
        return groups, country_order, region_order

    def _crisp_place_era_buckets(self, records, containers, include_unused):
        """
        Returns the rows of the directory keyed by the country, region,
        and label beneath which the page states them.
        """
        buckets = {}
        for handle, (display, place) in records.items():
            if handle in containers and not self._crisp_place_holds_events(
                place
            ):
                # A container that states no event of its own is a
                # structural shelf, so it states no row at any option.
                continue
            eras = self._crisp_place_eras(
                place, include_empty=include_unused
            )
            for era in eras:
                row = self._crisp_place_bucket_row(
                    handle, display, place, era, containers, include_unused
                )
                if row is None:
                    continue
                key, country, label = row
                buckets.setdefault(key, []).append(
                    (handle, country, era, label)
                )
        return buckets

    def _crisp_place_bucket_row(self, handle, display, place, era,
                                containers, include_unused):
        """
        Returns the sort key, the country, and the label of one era of a
        place, or None when the era states no row of the directory.
        """
        if not era["count"] and not include_unused:
            # A default run states only the eras that a family event
            # reaches.
            return None
        country = era["country"]
        if not country and handle in containers:
            # A record that holds other places and states no place above
            # it opens the card of its own tree.
            country = era["local"]
        label = era["label"] or era["local"] or display.strip()
        labels = {
            era["country"].casefold(),
            era["region"].casefold(),
            era["city"].casefold(),
        }
        labels.discard("")
        if era["local"] and labels and era["local"].casefold() in labels:
            # The headings already name the record, so the record states
            # a row only where it carries events.
            if not self._crisp_place_holds_events(place):
                return None
        key = (
            country.casefold(),
            era["region"].casefold(),
            label.casefold(),
        )
        return key, country, label

    def _crisp_render_country_cards(self, groups, country_order,
                                    region_order, outerwrapper):
        """
        Appends the jump bar and every country card of the directory to
        the outer wrapper of the page.
        """
        unassigned = self._("Other / Unassigned")
        unassigned_anchor = "cluster-Unassigned"
        anchors = set()
        country_anchors = {}
        for position, country in enumerate(country_order, 1):
            if country == unassigned:
                country_anchors[country] = unassigned_anchor
                anchors.add(unassigned_anchor)
                continue
            country_anchors[country] = _crisp_anchor(
                country, position, anchors
            )

        with Html("div", class_="content", id="Places") as placelist:
            outerwrapper += placelist

            nav = Html(
                "nav",
                class_="crisp-alpha-nav",
                **{"aria-label": self._("Country index")},
            )
            placelist += nav
            for country in country_order:
                nav += Html(
                    "a",
                    html_escape(country),
                    href="#%s" % country_anchors[country],
                    class_="crisp-alpha-chip",
                    inline=True,
                )

            for country in country_order:
                section, body = self._crisp_section(
                    country_anchors[country], html_escape(country)
                )
                placelist += section
                self._crisp_render_country_body(
                    body, groups[country], region_order[country]
                )

    def _crisp_render_country_body(self, body, regions, region_order):
        """
        Appends the rows of one country card to its body: the rows that
        state no region first, then one shelf per region.
        """
        rows = regions.get("", [])
        if rows:
            self._place_directory_roster(body, rows)
        for region in region_order:
            self._crisp_render_region(body, region, regions)

    def _crisp_render_region(self, body, region, regions):
        """
        Appends one region shelf to the body of a country card: the local
        heading with its timescale and event count, then its rows.
        """
        if not region:
            return
        rows = regions[region]
        if not rows:
            return
        heading = Html(
            "h4",
            html_escape(region),
            class_="crisp-place-region",
            inline=True,
        )
        span, count = self._place_region_meta(rows)
        if span:
            heading += " "
            heading += Html(
                "span",
                html_escape(span),
                class_="crisp-lifespan",
                inline=True,
            )
        if count:
            label = ngettext(
                "%d event", "%d events", count
            ) % count
            heading += " "
            heading += Html(
                "span",
                html_escape(label),
                class_="crisp-lifespan",
                inline=True,
            )
        body += heading
        self._place_directory_roster(body, rows)

    def _place_region_meta(self, entries):
        """
        Returns the timescale and the number of the events of one shelf,
        so the heading of the shelf states the span and the count of the
        eras beneath it.
        """
        events = []
        for entry in entries:
            events.extend(entry[4]["events"])
        return self._crisp_events_span(events)

    def _place_era_spans(self, place, era):
        """
        Returns the quiet metadata of one era of a place: its timescale,
        its event count, the tags of its record, and the cross-reference
        to the other eras of the name, each as an inline span.
        """
        spans = []
        if era["span"]:
            spans.append(
                Html(
                    "span",
                    html_escape(era["span"]),
                    class_="crisp-lifespan",
                    inline=True,
                )
            )
        if era["count"]:
            label = ngettext(
                "%d event", "%d events", era["count"]
            ) % era["count"]
            spans.append(
                Html(
                    "span",
                    html_escape(label),
                    class_="crisp-lifespan",
                    inline=True,
                )
            )
        if place is not None:
            for name in self._crisp_place_tag_names(place):
                spans.append(
                    Html(
                        "span",
                        html_escape(name),
                        class_="crisp-place-tag",
                        inline=True,
                    )
                )
        return spans

    def _place_directory_roster(self, body, entries):
        """
        Appends one roster to the body of a card, with one row per era of
        a place in the collation order that the caller states. Every row
        states the local name of its era, links the page of the record
        where the site carries one, and closes with the timescale, the
        count, the tags, and the cross-reference of the era.
        """
        roster = Html("ul", class_="crisp-person-roster crisp-place-roster")
        body += roster
        for _dummy_city, _dummy_sort, label, handle, era in entries:
            row = Html(
                "li", class_="crisp-roster-row crisp-place-row", inline=True
            )
            if self._crisp_place_page_known(handle):
                row += self.place_link(handle, label, uplink=self.uplink)
            else:
                row += html_escape(label)
            place = self.r_db.get_place_from_handle(handle)
            for span in self._place_era_spans(place, era):
                row += " "
                row += span
            roster += row

    def _place_display_title(self, place, fallback):
        """
        Returns the display title of a place, falling back to the title
        of the place record and then to the name held by the report.
        """
        title = self._crisp_place_display(place)
        if not title:
            title = place.get_title() or fallback or self._("Unknown")
        return title

    def placepage(self, report, the_lang, the_title, place_handle, place_name):
        """
        Renders one place page: the title of the place, the trail of the
        hierarchy that holds it, the summary of its identity and
        coordinates, the places that it encloses, its alternative names,
        the events that state it, its gallery, its notes, its web links,
        its map, its sources, and the records that refer to it. The page
        states every section as a card of the site and links the
        stylesheet of the site alone. The trail states the records that
        enclose the place, so the page states no separate card of them.
        """
        place = report.database.get_place_from_handle(place_handle)
        if not place:
            return

        self._crisp_init(report, the_lang, the_title, place.get_gramps_id())
        page_title = self._crisp_place_current_title(place) or place_name
        page_title = page_title or place.get_title() or ""
        self.bibli = Bibliography()
        ldatec = place.get_change_time()

        output_file, sio = self.report.create_file(place_handle, "plc")
        self.uplink = True
        self.page_title = page_title

        self.placemappages = self.report.options["placemappages"]
        self.mapservice = self.report.options["mapservice"]
        self.googlemapkey = self.report.options["googlemapkey"]
        self.stamenopts = self.report.options["stamenopts"]

        result = self.write_header(
            self._("Places"),
            description=self._crisp_record_description(
                self.page_title, self._("Place")
            ),
        )
        placepage, head, dummy_body, outerwrapper = result

        lat_f, lon_f, dummy_fallback = self._crisp_resolve_place_coords(
            place
        )
        with_map = bool(
            self.placemappages
            and lat_f is not None
            and lon_f is not None
        )
        if with_map:
            head += self._place_map_assets()

        with Html("div", class_="content", id="PlaceDetail") as placedetail:
            outerwrapper += placedetail
            breadcrumbs = self._crisp_place_header_elements(
                place, placedetail
            )
            self._crisp_place_summary_section(
                place, breadcrumbs, placedetail
            )
            self._crisp_place_subsections(place, with_map, placedetail)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(placepage, output_file, sio, ldatec)

    def _crisp_place_header_elements(self, place, placedetail):
        """
        Appends the subject heading of the place and the trail of the
        records that enclose it, and returns the trail.
        """
        name = place.get_name()
        name_lang = (name.get_language() or "").strip() if name else ""
        name_bcp47 = _crisp_bcp47_lang(name_lang) if name_lang else ""
        page_lang = _crisp_bcp47_lang(
            self.the_lang or self.rlocale.language[0]
        ).split("-")[0].casefold()
        if name_bcp47 and name_bcp47.split("-")[0].casefold() != page_lang:
            heading = Html("h2", inline=True)
            heading += Html(
                "span",
                html_escape(self.page_title),
                lang=html_escape(name_bcp47),
                inline=True,
            )
            placedetail += heading
        else:
            placedetail += Html(
                "h2", html_escape(self.page_title), inline=True
            )

        breadcrumbs = self._place_breadcrumbs(place)
        if breadcrumbs:
            for breadcrumb in breadcrumbs:
                placedetail += breadcrumb
        return breadcrumbs

    def _crisp_place_summary_section(self, place, breadcrumbs,
                                     placedetail):
        """
        Appends the summary card of the place, holding its identity rows
        and its portrait, when the record states either of them.
        """
        cite = None
        if (
            self.report.options.get("inc_sources", True)
            and place.get_handle() in self.report.obj_dict.get(Place, {})
        ):
            cite = self._render_cite(list(place.get_citation_list()))

        summary = self.dump_place_summary(
            place, breadcrumbs is None, cite=cite
        )
        portrait = self._crisp_record_portrait(
            place, alt_text=self.page_title
        )
        if summary is None and portrait is None:
            return
        section, body = self._crisp_section(
            "summaryarea", self._("Summary")
        )
        layout = Html("div", class_="crisp-summary-layout")
        body += layout
        if portrait is not None:
            layout += portrait
        if summary is not None:
            layout += summary
        placedetail += section

    def _crisp_place_subsections(self, place, with_map, placedetail):
        """
        Appends the record cards of the place: the places that it
        encloses, its alternative names, its events, its gallery, its
        notes, its web links, its map, its sources, and its references.
        """
        cards = [
            self._place_children_roster(place),
            self._place_alternative_names_roster(place),
            self._place_event_roster(place, self.page_title),
        ]
        cards.extend(self._crisp_place_media_cards(place, with_map))
        cards.extend(self._crisp_place_reference_cards(place))
        for card in cards:
            if card is not None:
                placedetail += card

    def _crisp_place_media_cards(self, place, with_map):
        """
        Returns the gallery, notes, web links, and map cards of a place.
        """
        cards = []
        if (
            self.create_media
            and place.get_handle() in self.report.obj_dict.get(Place, {})
        ):
            cards.append(
                self.disp_add_img_as_gallery(
                    place.get_media_list(), place
                )
            )
        cards.append(self.display_note_list(place.get_note_list(), Place))
        cards.append(self.display_url_list(place.get_url_list()))
        if with_map:
            cards.append(self._place_map_section(place, self.page_title))
        return cards

    def _crisp_place_reference_cards(self, place):
        """
        Returns the source card and the back reference card of a place.
        """
        cards = []
        handle = place.get_handle()
        if (
            handle in self.report.obj_dict.get(Place, {})
            and self.report.options["inc_sources"]
        ):
            cards.append(self.display_ind_sources(place))
        cards.append(
            self.display_bkref_list(
                Place,
                handle,
                getattr(self, "_place_reference_exclude", set()),
            )
        )
        return cards

    def _place_map_assets(self):
        """
        Returns the library assets that the map service of the report
        requires, so a place page loads the library of the service that
        it uses and no other script. The stylesheet of the site states
        the canvas, the popup, and the controls of the map.
        """
        if self.mapservice == "Google":
            source = GOOGLE_MAPS + "api/js"
            if self.googlemapkey:
                source += "?key=" + self.googlemapkey
            return [Html("script", src=source, inline=True)]
        return self._crisp_ol_assets()

    def _place_map_section(self, place, place_name):
        """
        Returns the map of a place record as one section card: the switch
        bar of a historical layer, the canvas of the map, the popup
        containers of the configured service, and the payload that marks
        the coordinate of the record with the title of the place as
        document text, so the popup renders the title of the record and
        never the markup of its name.
        """
        lat_f, lon_f, dummy_fallback = self._crisp_resolve_place_coords(
            place
        )
        if lat_f is None or lon_f is None:
            lat_f = lon_f = 0.0

        marker_path = self.report.build_url_image(
            "marker.png", "images", self.uplink
        )

        section, body = self._crisp_section("placemap", self._("Place Map"))

        if self.mapservice != "Google":
            switcher = self._crisp_map_switcher_html()
            if switcher is not None:
                body += switcher

        body += Html("div", id="map_canvas")

        if self.mapservice == "Google":
            body += Html("div", id="popup")
        else:
            popup = Html("div", id="popup", class_="ol-popup")
            body += popup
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
            tooltip = Html("div", id="tooltip", class_="ol-popup")
            body += tooltip
            tooltip += Html("div", id="tooltip-content")

        script = Html("script", indent=False)
        body += script

        if self.mapservice == "Google":
            script += MARKER_PATH % marker_path
            script += MARKERS % (
                _crisp_json_for_script(
                    [[html_escape(place_name), lat_f, lon_f, 1, " "]]
                ),
                lat_f,
                lon_f,
                10,
            )
        else:
            tracelife = _crisp_json_for_script(
                [[lon_f, lat_f, html_escape(place_name), " "]]
            )
            script += self._crisp_ol_map_script(
                "markers",
                tracelife,
                lon_f,
                lat_f,
                10,
                marker_path,
            )

        return section


# =========================================================================
#
# Surname directory. The surname index resolves into a sticky alphabet
# jump bar above a multi-column grid of letter cards, and the person
# count index resolves into a grid of count cards. Both orderings read
# the database proxy directly, so every surname of the database view
# appears once with its person count.
#
# =========================================================================


def _crisp_ordering_chip(label, fname, current):
    """
    Returns a pill chip linking to a directory page, marked as the
    current page when current is True.
    """
    if current:
        return Html(
            "a",
            label,
            href=fname,
            attr='aria-current="page"',
            class_="crisp-tool-chip crisp-tool-current",
            inline=True,
        )
    return Html(
        "a",
        label,
        href=fname,
        class_="crisp-tool-chip",
        inline=True,
    )


def _crisp_record_group(surname, unknown_label=None):
    """
    Returns the directory key and the script flag of a record held in a
    bucket that carries no initial. A record without a surname takes the
    None key; a surname written in CJK, Japanese, or Korean takes the
    label of that script; a surname opening with a digit or a symbol
    takes the international label; and every other surname takes the
    initial letter of its own alphabet.
    """
    return _crisp_alpha_bucket(
        surname, unknown_label or _("International")
    )


def _crisp_bucket_groups(records, unknown_label=None):
    """
    Returns the groups of a bucket that carries no initial, in the order
    the records arrive. Each group holds the key and the script flag of
    its records together with the records themselves. The caller states
    the order in which the groups of the bucket reach the directory.
    """
    groups = []
    positions = {}
    for record in records:
        key, script = _crisp_record_group(record[0], unknown_label)
        position = positions.get(key)
        if position is None:
            position = len(groups)
            positions[key] = position
            groups.append((key, script, []))
        groups[position][2].append(record)
    return groups


class CrispSurnameListPage(CrispBasePage, SurnameListPage):
    """
    Surname index pages of the site: a sticky alphabet jump bar above a
    responsive grid of letter cards for the by-name ordering, and a
    responsive grid of count cards for the by-count ordering. Every card
    holds a hairline heading above the vertical list of surname links
    with the number of people carrying each surname in parentheses. The
    single occurrence group of the count ordering resolves into a
    collapsed card spanning the full width of the grid.
    """

    def __init__(
        self,
        report,
        the_lang,
        the_title,
        ppl_handle_list,
        order_by=SurnameListPage.ORDER_BY_NAME,
        filename="surnames",
    ):
        """
        Renders the surname index selected by order_by, writing the page
        to filename for the by-name ordering and to surnames_count for
        the by-count ordering.
        """
        self._crisp_init(report, the_lang, the_title)

        if order_by == self.ORDER_BY_NAME:
            output_file, sio = self.report.create_file(filename)
            heading = self._("Surnames")
        else:
            output_file, sio = self.report.create_file("surnames_count")
            heading = self._("Surnames by person count")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            heading,
            description=self._crisp_directory_description(heading),
        )

        with Html("div", class_="content", id="surnames") as directory:
            outerwrapper += directory

            surname_handle_dict = defaultdict(list)
            for person_handle in ppl_handle_list:
                person = self.r_db.get_person_from_handle(person_handle)
                surname = get_surname_from_person(self.r_db, person)
                surname_handle_dict[surname].append(person_handle)

            name_format = self.report.options["name_format"]
            directory += self._ordering_tools(order_by)

            if order_by == self.ORDER_BY_COUNT:
                directory += self._count_grid(
                    surname_handle_dict, name_format
                )
            else:
                index = AlphabeticIndex(self.rlocale)
                for surname, handle_list in surname_handle_dict.items():
                    index.addRecord(surname, handle_list)
                cluster_list = self._letter_clusters(index)
                if cluster_list:
                    directory += self._jump_bar(cluster_list)
                directory += self._letter_grid(cluster_list, name_format)

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, 0)

    def _ordering_tools(self, order_by):
        """
        Returns the ordering switch of the directory, holding a chip for
        each surname index with the current ordering marked.
        """
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Surname ordering")},
        )
        tools += self._ordering_chip(
            self._("By surname"),
            self.report.surname_fname + self.ext,
            order_by == self.ORDER_BY_NAME,
        )
        tools += self._ordering_chip(
            self._("By person count"),
            "surnames_count" + self.ext,
            order_by == self.ORDER_BY_COUNT,
        )
        return tools

    def _ordering_chip(self, label, fname, current):
        """
        Returns a pill chip linking to a surname index page, marked as
        the current page when current is True.
        """
        return _crisp_ordering_chip(label, fname, current)

    def _jump_bar(self, cluster_list):
        """
        Returns the sticky alphabet jump bar, holding one pill chip per
        cluster of the directory. The chip carries its label alone, so
        the pointer over the chip presents the letter it jumps to.
        """
        nav = Html(
            "nav",
            class_="crisp-alpha-nav",
            **{"aria-label": self._("Alphabetical index")},
        )
        for cluster in cluster_list:
            letter = cluster["label"]
            if (
                cluster.get("unknown")
                or cluster.get("script")
                or len(letter) > 1
            ):
                aria = self._("Surnames: %s") % letter
            else:
                aria = self._("Surnames beginning %s") % letter
            nav += Html(
                "a",
                html_escape(letter),
                href="#%s" % cluster["anchor"],
                class_="crisp-alpha-chip",
                **{"aria-label": html_escape(aria)},
                inline=True,
            )
        return nav

    def _letter_clusters(self, index):
        """
        Returns the letter clusters of an alphabetic index, each holding
        its label, its document anchor, the kind of label it carries, and
        the records of the cluster together with the person count of each
        record. A bucket that the index left without an initial resolves
        from the records it holds: the records without a surname meet in
        the single unknown cluster of the directory, an alphabet of its
        own meets in one cluster per letter, and the records of a
        grouped script meet in the cluster of that script. The clusters
        of such a bucket read unknown first, then the letters, then the
        scripts.
        """
        cluster_list = []
        clusters = {}
        anchors = set()
        index.resetBucketIterator()
        while index.nextBucket():
            if index.bucketRecordCount == 0:
                continue
            initial = index.bucketLabel
            records = []
            while index.nextRecord():
                records.append((index.recordName, len(index.recordData)))
            if not _crisp_bucket_absent(initial):
                self._add_cluster(
                    cluster_list, clusters, anchors, initial, records
                )
                continue
            groups = _crisp_bucket_groups(
                records, self._("International")
            )
            groups.sort(
                key=lambda group: (
                    0 if group[0] is None else (1 if not group[1] else 2),
                    self.rlocale.sort_key(group[0] or ""),
                )
            )
            for key, script, group in groups:
                self._add_cluster(
                    cluster_list, clusters, anchors, key, group, script
                )
        return cluster_list

    def _add_cluster(
        self, cluster_list, clusters, anchors, key, records, script=False
    ):
        """
        Appends the records of an alphabet bucket to the cluster carrying
        its key and returns that cluster. An absent key takes the unknown
        surname label, so every record without a surname lands in the one
        unknown card and jump chip of the directory.
        """
        absent = _crisp_surname_absent(key)
        label = self._(_CRISP_UNKNOWN_SURNAME) if absent else key
        cluster = clusters.get(label)
        if cluster is not None:
            cluster["records"].extend(records)
            return cluster
        cluster = {
            "label": label,
            "anchor": _crisp_anchor(label, len(cluster_list) + 1, anchors),
            "unknown": absent,
            "script": script,
            "records": list(records),
        }
        clusters[label] = cluster
        cluster_list.append(cluster)
        return cluster

    def _letter_grid(self, cluster_list, name_format):
        """
        Returns the responsive container of letter cards, one card per
        letter bucket of the directory.
        """
        grid = Html("div", class_="crisp-directory-grid")
        for cluster in cluster_list:
            grid += self._directory_card(
                "crisp-letter-card",
                cluster["anchor"],
                cluster["label"],
                cluster["records"],
                name_format,
            )
        return grid

    def _count_grid(self, surname_handle_dict, name_format):
        """
        Returns the responsive container of count cards, ordered from
        the most frequent surname group to the least frequent one. The
        single occurrence group resolves into an open card that spans
        every column of the grid and separates from the columns above it.
        """
        groups = defaultdict(list)
        for surname, handle_list in surname_handle_dict.items():
            groups[len(handle_list)].append(surname)

        grid = Html("div", class_="crisp-directory-grid")
        for count in sorted(groups, reverse=True):
            rows = [
                (surname, count)
                for surname in sorted(groups[count], key=self.rlocale.sort_key)
            ]
            if count == 1:
                grid += self._singleton_card(rows, name_format)
                continue
            heading = self.ngettext(
                "{count} person",
                "{count} people",
                count,
            ).replace("{count}", str(count))
            grid += self._directory_card(
                "crisp-count-card",
                "count-%d" % count,
                heading,
                rows,
                name_format,
            )
        return grid

    def _singleton_card(self, rows, name_format):
        """
        Returns the card holding the single occurrence surname group,
        labelled with the number of surnames the group carries. The card
        states its disclosure open, so the group reads in place beneath
        the name count cards of the directory, and the banner of the card
        stays a pointer that closes it.
        """
        count = len(rows)
        heading = "%s (%d)" % (
            self._("Single-Occurrence Surnames"),
            count,
        )
        card = Html(
            "details",
            attr="open",
            class_="crisp-count-card crisp-singletons-card",
            id="count-1",
        )
        card += Html(
            "summary",
            html_escape(heading),
            class_="crisp-card-title",
            inline=True,
        )
        listing = Html("ul", class_="crisp-surname-list")
        card += listing
        for surname, row_count in rows:
            listing += self._surname_row(surname, row_count, name_format)
        return card

    def _directory_card(self, card_class, anchor, heading, rows, name_format):
        """
        Returns a directory card holding a hairline heading above the
        vertical list of surname rows of the card.
        """
        card = Html("section", class_=card_class, id=anchor)
        card += Html(
            "h2",
            html_escape(heading),
            class_="crisp-card-title",
            inline=True,
        )
        listing = Html("ul", class_="crisp-surname-list")
        card += listing
        for surname, count in rows:
            listing += self._surname_row(surname, count, name_format)
        return card

    def _surname_row(self, surname, count, name_format):
        """
        Returns a directory row holding the surname link followed by the
        number of people carrying that surname in parentheses. The count
        stands one space beyond the surname, so a row that a reader copies
        states the surname and its count as two words. The link targets
        the surname page emitted for the database surname key and carries
        no title attribute, so the surname text alone describes the
        pointer target.
        """
        row = Html("li", class_="crisp-surname-row", inline=True)
        row += Html(
            "a",
            html_escape(self._surname_label(surname, name_format)),
            href=self.report.build_url_fname_html(
                self._surname_fname(surname), "srn", False
            ),
            inline=True,
        )
        row += " "
        row += Html(
            "span",
            "(%d)" % count,
            class_="crisp-surname-count",
            inline=True,
        )
        return row

    def _surname_fname(self, surname):
        """
        Returns the file name of the surname page emitted for a database
        surname key. A record without a surname takes the file name of the
        page written for it, which derives from the absent surname token
        rather than from the blank key itself.
        """
        if _crisp_surname_absent(surname):
            return name_to_md5(self._(_CRISP_ABSENT_SURNAME))
        return name_to_md5(surname)

    def _surname_label(self, surname, name_format):
        """
        Returns the surname as displayed by the directory: the unknown
        surname label for a blank record, the translated Living label
        for a surname that the living filter redacts, and the surname in
        upper case when the selected name format capitalises surnames.
        """
        living = _crisp_living_surname(
            surname, self.report.options, self._
        )
        if living is not None:
            if "SURNAME" in _nd.name_formats[name_format][1]:
                return living.upper()
            return living
        if _crisp_surname_absent(surname):
            return self._(_CRISP_UNKNOWN_SURNAME)
        if "SURNAME" in _nd.name_formats[name_format][1]:
            return surname.upper()
        return surname


class CrispSurnamePage(CrispBasePage, SurnamePage):
    """
    Surname detail pages of the site: the people who carry one surname,
    listed in one roster with their birth and death dates, their
    partners, and their parents. A record without a surname is labelled
    with the unknown surname marker in the page title and in the page
    heading, while the page keeps the file name that the surname
    directory links to.
    """

    def __init__(self, report, the_lang, the_title, surname, ppl_handle_list):
        """
        Renders the surname detail page of surname, holding one row per
        person of the given handle list.
        """
        self._crisp_init(report, the_lang, the_title)

        absent = _crisp_surname_absent(surname)
        living = _crisp_living_surname(
            surname, self.report.options, self._
        )
        if absent:
            display = self._(_CRISP_UNKNOWN_SURNAME)
        elif living is not None:
            display = living
        else:
            display = surname
        key = self._(_CRISP_ABSENT_SURNAME) if absent else surname

        output_file, sio = self.report.create_file(name_to_md5(key), "srn")
        self.uplink = True
        heading = "%s - %s" % (self._("Surname"), display)
        surnamepage, dummy_head, dummy_body, outerwrapper = self.write_header(
            heading,
            description=self._crisp_record_description(
                display, self._("Surname")
            ),
        )
        ldatec = 0

        name_format = self.report.options["name_format"]
        showpartner = self.report.options["showpartner"]
        showparents = self.report.options["showparents"]

        if absent:
            surnamed = display
        elif "SURNAME" in _nd.name_formats[name_format][1]:
            surnamed = display.upper()
        else:
            surnamed = display

        with Html("div", class_="content", id="SurnameDetail") as detail:
            outerwrapper += detail

            detail += Html("h2", html_escape(surnamed), inline=True)

            section, body = self._crisp_section(
                "surname-people", html_escape(surnamed)
            )
            detail += section
            roster = Html("ul", class_="crisp-person-roster")
            body += roster

            for person_handle in sorted(
                ppl_handle_list, key=self.sort_on_given_and_birth
            ):
                person = self.r_db.get_person_from_handle(person_handle)
                if person is None:
                    continue
                if person.get_change_time() > ldatec:
                    ldatec = person.get_change_time()

                row = Html("li")
                row += self.new_person_link(
                    person_handle, uplink=True, person=person
                )
                dates = self._surname_dates(person)
                if dates is not None:
                    row += " "
                    row += dates
                meta = self._surname_meta(
                    person, showpartner, showparents
                )
                if meta is not None:
                    row += meta
                roster += row

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(surnamepage, output_file, sio, ldatec)

    def _surname_dates(self, person):
        """
        Returns the birth and death years of a person as the capsule of a
        roster row, or None when the row states no year.
        """
        return self._lifespan_capsule(person)

    def _surname_meta(self, person, showpartner, showparents):
        """
        Returns the partners and the parents of a person as the quiet
        metadata beneath the roster row, or None when the report asks for
        neither.
        """
        lines = []
        if showpartner:
            partners = self._surname_partners(person)
            if partners:
                lines.append((self._("Partner"), partners))
        if showparents:
            parents = self._surname_parents(person)
            if parents:
                lines.append((self._("Parents"), parents))
        if not lines:
            return None

        meta = Html("div", class_="crisp-event-meta")
        for label, entries in lines:
            line = Html("p", class_="crisp-event-attribute", inline=True)
            line += Html(
                "span",
                label + ":",
                class_="crisp-attribute-label",
                inline=True,
            )
            line += " "
            for index, entry in enumerate(entries):
                if index:
                    line += ", "
                line += entry
            meta += line
        return meta

    def _surname_partners(self, person):
        """
        Returns the partners of a person as the links of their own pages,
        or an empty list when no union of the record states a partner.
        """
        links = []
        for family_handle in person.get_family_handle_list():
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            partner_handle = utils.find_spouse(person, family)
            if not partner_handle:
                continue
            links.append(self.new_person_link(partner_handle, uplink=True))
        return links

    def _surname_parents(self, person):
        """
        Returns the names of the parents of a person from the first
        parental family, or an empty list when the record states neither
        parent.
        """
        handles = person.get_parent_family_handle_list()
        if not handles:
            return []
        family = self.r_db.get_family_from_handle(handles[0])
        if family is None:
            return []
        names = []
        for parent_handle in (
            family.get_father_handle(),
            family.get_mother_handle(),
        ):
            if not parent_handle:
                continue
            parent = self.r_db.get_person_from_handle(parent_handle)
            if parent is None:
                continue
            names.append(html_escape(self.get_name(parent)))
        return names


class CrispEventPages(CrispRecordMixin, CrispBasePage, EventPages):
    """
    Event pages renderer whose directory groups the events of the
    database view beneath the banner of their own type. The jump bar
    presents the full label of every event type, and each card states
    the date, the place, the description, and the participants of the
    event.
    """

    def eventlistpage(
        self, report, the_lang, the_title, event_types, event_handle_list
    ):
        """
        Renders the event directory. Every event type resolves into one
        card beneath a jump chip of the type bar, and every record
        appears once, linked by its type and date.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        output_file, sio = self.report.create_file("events")
        listing_page, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                self._("Events"),
                description=self._crisp_directory_description(
                    self._("Events")
                ),
            )
        )
        ldatec = 0

        groups = defaultdict(list)
        for event_handle in event_handle_list:
            event = self.r_db.get_event_from_handle(event_handle)
            if event is None:
                continue
            if self._crisp_event_hidden(event):
                continue
            if event.get_change_time() > ldatec:
                ldatec = event.get_change_time()
            participants = sorted(
                self.r_db.find_backlink_handles(
                    event_handle, include_classes=["Family", "Person"]
                )
            )
            if not participants:
                continue
            label = self._crisp_event_label(event)
            groups[label].append((event, event_handle, participants))

        labels = sorted(groups, key=self.rlocale.sort_key)

        anchors = set()
        group_anchors = {}
        for position, label in enumerate(labels, 1):
            group_anchors[label] = _crisp_anchor(label, position, anchors)

        with Html("div", class_="content", id="EventList") as directory:
            outerwrapper += directory

            nav = Html(
                "nav",
                class_="crisp-alpha-nav",
                **{"aria-label": self._("Event index")},
            )
            directory += nav
            for label in labels:
                nav += Html(
                    "a",
                    html_escape(label),
                    href="#%s" % group_anchors[label],
                    class_="crisp-alpha-chip",
                    inline=True,
                )

            for label in labels:
                directory += self._event_card(
                    label, group_anchors[label], groups[label]
                )

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(listing_page, output_file, sio, ldatec)

    def _event_card(self, label, anchor, records):
        """
        Returns one event category as a card holding the banner of the
        category above the roster of its events.
        """
        section, body = self._crisp_section(anchor, html_escape(label))
        roster = Html("ul", class_="crisp-event-roster")
        body += roster
        for event, event_handle, participants in sorted(
            records, key=lambda entry: self._event_sort_key(entry[0])
        ):
            roster += self._event_row(
                event, event_handle, participants, label
            )
        return section

    def _event_sort_key(self, event):
        """
        Returns the collation key of an event row: the formatted date of
        the event, so the rows of one category read in date order.
        """
        date_text = self.rlocale.get_date(event.get_date_object())
        return self.rlocale.sort_key(date_text or "")

    def _event_row(
        self, event, event_handle, participants, type_label
    ):
        """
        Returns one row of an event card: the type and date of the event
        as the link of its page, the place of the event, its
        description, and its participants.
        """
        card = Html("li", class_="crisp-event-card")

        link_text = type_label
        date = event.get_date_object()
        if date and date is not Date.EMPTY:
            date_text = self.rlocale.get_date(date)
            if date_text:
                link_text = (link_text + " " + date_text).strip()
        card += Html(
            "a",
            html_escape(link_text),
            href=self._event_url(event_handle),
            class_="crisp-event-type",
            inline=True,
        )

        place = self._event_place(event)
        if place and place != "&nbsp;":
            card += " "
            card += place

        description = (event.get_description() or "").strip()
        if description:
            meta = Html("div", class_="crisp-event-meta")
            meta += html_escape(description)
            card += meta

        if participants:
            meta = Html("div", class_="crisp-event-meta")
            self.complete_people(meta, True, participants, uplink=False)
            card += meta
        return card

    def _event_url(self, event_handle):
        """
        Returns the page address of one event of the site.
        """
        return self.report.build_url_fname_html(event_handle, "evt", False)

    def _event_place(self, event):
        """
        Returns the place of an event as a link to its own page when the
        site carries place pages, and as plain text otherwise.
        """
        place_handle = event.get_place_handle()
        if not place_handle:
            return "&nbsp;"
        place = self.r_db.get_place_from_handle(place_handle)
        if place is None:
            return "&nbsp;"
        title = self._crisp_event_place_display(place, event)
        if not title:
            return "&nbsp;"
        if getattr(self.report, "inc_places", False):
            return self.place_link(place_handle, title, uplink=False)
        return html_escape(title)

    def _event_summary_place(self, event):
        """
        Returns the place of an event as the link of its own page from
        the directory of the event pages, as text when the site carries
        no place pages, or None when the event states no place.
        """
        place_handle = event.get_place_handle()
        if not place_handle:
            return None
        place = self.r_db.get_place_from_handle(place_handle)
        if place is None:
            return None
        title = self._crisp_event_place_display(place, event)
        if not title:
            return None
        if getattr(self.report, "inc_places", False):
            return self.place_link(place_handle, title, uplink=True)
        return html_escape(title)

    def eventpage(self, report, the_lang, the_title, event_handle):
        """
        Renders one event page: the portrait of the record, the summary
        of its identity and of its own fields, its notes, its
        attributes, its sources, its gallery, and the references that
        point at it.
        """
        event = report.database.get_event_from_handle(event_handle)
        if not event:
            return
        self._crisp_init(report, the_lang, the_title, event.get_gramps_id())

        ldatec = event.get_change_time()
        event_media_list = event.get_media_list()
        self.uplink = True
        subdirs = True
        evt_type = self._crisp_event_label(event)
        self.page_title = "%(eventtype)s" % {"eventtype": evt_type}
        self.bibli = Bibliography()

        output_file, sio = self.report.create_file(event_handle, "evt")
        eventpage, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("Events"),
            description=self._crisp_record_description(
                self.page_title, self._("Event")
            ),
        )

        with Html("div", class_="content", id="EventDetail") as eventdetail:
            outerwrapper += eventdetail

            eventdetail += Html(
                "h2", html_escape(self.page_title), inline=True
            )

            event_data = self.get_event_data(
                event, event_handle, subdirs, event.get_gramps_id()
            )
            cite = None
            if report.options["inc_sources"]:
                cite = self._render_cite(list(event.get_citation_list()))
            summary = self._crisp_event_summary(event, event_data, cite)
            if summary is not None:
                eventdetail += summary

            self._crisp_event_subsections(
                event, event_media_list, eventdetail
            )

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(eventpage, output_file, sio, ldatec)

    def _crisp_event_summary(self, event, event_data, cite):
        """
        Returns the summary card of an event page, or None when the
        record states no summary row and carries no portrait.
        """
        section, body = self._crisp_section(
            "summaryarea", self._("Summary")
        )
        layout = Html("div", class_="crisp-summary-layout")
        body += layout
        summary = Html("dl", class_="crisp-summary")
        stated = self._crisp_event_summary_rows(
            event, summary, event_data, cite
        )
        tags = self._crisp_tag_chips(event)
        if tags is not None:
            self._crisp_summary_row(summary, self._("Tags"), tags)
            stated = True
        portrait = self._crisp_record_portrait(
            event, alt_text=self.page_title
        )
        if stated:
            layout += summary
        if portrait is not None:
            layout += portrait
        if not stated and portrait is None:
            return None
        return section

    def _crisp_event_summary_rows(self, event, summary, event_data, cite):
        """
        Appends the identity and field rows of an event to the summary
        list and returns whether the record states any row.
        """
        stated = False
        evt_gid = event.get_gramps_id()
        if not self.noid and evt_gid:
            self._crisp_summary_row(summary, self._("Gramps ID"), evt_gid)
            stated = True
        cited = False
        for label, _dummy_colclass, data in event_data:
            data, cited = self._crisp_event_summary_row(
                event, label, data, cite, cited
            )
            if data:
                self._crisp_summary_row(summary, label, data)
                stated = True
        if cite is not None and not cited:
            self._crisp_summary_row(summary, self._("Citations"), cite)
            stated = True
        return stated

    def _crisp_event_summary_row(self, event, label, data, cite, cited):
        """
        Returns the place row, the citation marker, and the citation
        state of one field row of an event.
        """
        if label == self._("Place"):
            data = self._event_summary_place(event)
        if not data or cite is None or cited:
            return data, cited
        if label not in (
            self._("Date"),
            self._("Place"),
            self._("Description"),
        ):
            return data, cited
        return self._crisp_inline_cite(data, cite), True

    def _crisp_event_subsections(self, event, event_media_list,
                                 eventdetail):
        """
        Appends the note, attribute, source, gallery, and reference cards
        of an event to the page.
        """
        cards = [self.display_note_list(event.get_note_list(), Event)]
        attrlist = self._crisp_filter_attrs(event.get_attribute_list())
        if attrlist:
            attrsection, attrtable = self.display_attribute_header()
            self.display_attr_list(attrlist, attrtable)
            cards.append(attrsection)
        if self.report.options["inc_sources"]:
            cards.append(self.display_ind_sources(event))
        if self.create_media:
            addgallery = self.disp_add_img_as_gallery(
                event_media_list, event
            )
            if addgallery:
                cards.append(addgallery)
        cards.append(self.display_bkref_list(Event, event.get_handle()))
        for card in cards:
            if card is not None:
                eventdetail += card


class CrispAddressBookListPage(CrispBasePage, AddressBookListPage):
    """
    Address book index renderer presenting the record behind each entry
    as clean text: the street and city of the first address, the place
    of the first residence, and the target of the first web link. A
    person who carries no record of an entry states that entry alone.
    """

    def __init__(self, report, the_lang, the_title, has_url_addr_res):
        """
        Builds the address book index from the address, residence, and
        web link records of every person of the report.
        """
        self._crisp_init(report, the_lang, the_title)

        output_file, sio = self.report.create_file("addressbook")
        list_page, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                self._("Address Book"),
                description=self._crisp_directory_description(
                    self._("Address Book")
                ),
            )
        )

        with Html("div", class_="content", id="AddressBookList") as listing:
            outerwrapper += listing

            section, body = self._crisp_section(
                "addressbook", self._("Address Book")
            )
            listing += section
            roster = Html("ul", class_="crisp-person-roster")
            body += roster
            for (
                _dummy_sort_name,
                person_handle,
                has_add,
                has_res,
                has_url,
            ) in has_url_addr_res:
                roster += self._address_row(
                    person_handle, has_add, has_res, has_url
                )

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(list_page, output_file, sio, 0)

    def _address_row(self, person_handle, has_add, has_res, has_url):
        """
        Returns one row of the address book index, holding the person
        link above the first address, the first residence, and the first
        web link of the record.
        """
        row = Html("li")
        row += self.addressbook_link(person_handle)

        entries = (
            (self._("Address"), self._first_address(has_add)),
            (self._("Residence"), self._first_residence(has_res)),
            (self._("Web link"), self._first_web_link(has_url)),
        )
        meta = Html("div", class_="crisp-event-meta")
        stated = False
        for label, entry in entries:
            if entry is None:
                continue
            line = Html("p", class_="crisp-event-attribute", inline=True)
            line += Html(
                "span",
                label + ":",
                class_="crisp-attribute-label",
                inline=True,
            )
            line += " "
            line += entry
            meta += line
            stated = True
        if stated:
            row += meta
        return row

    @staticmethod
    def _first_address(address_list):
        """
        Returns the street and city of the first address of a person, or
        None when the record carries no address.
        """
        for address in address_list or []:
            parts = [
                value
                for value in (
                    address.get_street(),
                    address.get_locality(),
                    address.get_city(),
                    address.get_county(),
                    address.get_state(),
                )
                if value
            ]
            if parts:
                return html_escape(", ".join(parts))
        return None

    def _first_residence(self, residence_list):
        """
        Returns the place of the first residence event of a person, or
        None when the record carries no residence.
        """
        for event in residence_list or []:
            place_handle = event.get_place_handle()
            if not place_handle:
                continue
            place = self.r_db.get_place_from_handle(place_handle)
            if place is None:
                continue
            title = self._crisp_event_place_display(place, event)
            if title:
                return html_escape(title)
        return None

    def _first_web_link(self, link_list):
        """
        Returns the target of the first web link of a person as a link,
        or None when the record carries no web link.
        """
        for link in link_list or []:
            _dummy_type, uri = self._web_link_target(link)
            if not uri:
                continue
            label = link.get_description() or (link.get_path() or "").strip()
            return Html(
                "a",
                html_escape(label),
                href=html_escape(uri),
                inline=True,
                **self._crisp_ext_link_attrs(uri),
            )
        return None


class CrispAddressBookPage(
    CrispRecordMixin, CrispBasePage, AddressBookPage
):
    """
    Address page renderer presenting the addresses, the residences, and
    the web links of a person above the bibliography of the cited
    sources, so every citation identifier of the page leads to the card
    of the source that states it.
    """

    def __init__(
        self,
        report,
        the_lang,
        the_title,
        person_handle,
        has_add,
        has_res,
        has_url,
    ):
        """
        Builds one address page from the address, residence, and web link
        records of a person, and closes the page on the sources of the
        records that it presents.
        """
        person = report.database.get_person_from_handle(person_handle)
        if person is None:
            return
        self._crisp_init(report, the_lang, the_title, person.gramps_id)
        self.uplink = True

        output_file, sio = self.report.create_file(person_handle, "addr")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("Address Book"),
            description=self._crisp_directory_description(
                self._("Address Book")
            ),
        )

        with Html("div", class_="content", id="AddressBookDetail") as detail:
            outerwrapper += detail

            link = self.new_person_link(
                person_handle, uplink=True, person=person
            )
            detail += Html("h2", link, inline=True)

            if has_add:
                addresses = self.display_addr_list(has_add, None)
                if addresses is not None:
                    detail += addresses
            if has_res:
                for index, res in enumerate(has_res, 1):
                    residence = self.dump_residence(
                        res,
                        "residence" if index == 1 else "residence-%d" % index,
                    )
                    if residence is not None:
                        detail += residence
            if has_url:
                urls = self.display_url_list(has_url)
                if urls is not None:
                    detail += urls

            sources = self.display_source_refs(self.bibli)
            if sources is not None:
                detail += sources

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, 0)


class CrispSourcePages(CrispRecordMixin, CrispBasePage, SourcePages):
    """
    Source pages renderer whose directory groups every source beneath the
    tag of the record when the report groups sources by tag and the
    records carry tags, and collates every source beneath the letter of
    its title otherwise. A title that leads with a historical year or
    another numeric sequence collates beneath its first word, and the
    display text keeps the complete title of the record.
    """

    def sourcelistpage(self, report, the_lang, the_title, source_handles):
        """
        Renders the source directory. A source appears beneath the card
        of each tag of the record and beneath the card of the letter of
        its title, and the by title directory states each source once.
        Untagged sources state a card of their own at the end of the by
        tag directory.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        title_groups = defaultdict(list)
        tag_groups = defaultdict(list)
        ldatec = 0
        untagged_sources = []
        for source_handle in source_handles:
            source = self.r_db.get_source_from_handle(source_handle)
            if source is None:
                continue
            ldatec = max(ldatec, source.get_change_time())
            title = source.get_title() or self._("Unknown")
            key = _crisp_collation_key(title)
            initial = _crisp_collation_initial(title, self._("Unknown"))
            sort_key = self.rlocale.sort_key(key)
            title_groups[initial].append((sort_key, source))
            tag_names = self._source_tag_names(source)
            if not tag_names:
                untagged_sources.append((sort_key, source))
                continue
            for tag_name in tag_names:
                tag_groups[tag_name].append((sort_key, source))

        group_by_tag = bool(
            self.report.options.get("group_sources_tag", True)
        )
        if group_by_tag and tag_groups:
            self._tag_directory(tag_groups, untagged_sources, ldatec)
            self._title_directory(title_groups, ldatec, True)
        else:
            self._title_directory(title_groups, ldatec, False)

    def _source_tag_names(self, source):
        """
        Returns the names of the tags of a source record in the order the
        record states them. A handle that resolves to no tag and a tag
        that states no name are skipped.
        """
        names = []
        for tag_handle in source.get_tag_list():
            tag = self.r_db.get_tag_from_handle(tag_handle)
            if tag is None:
                continue
            name = tag.get_name()
            if not name:
                continue
            names.append(name)
        return names

    def _source_ordering_tools(self, by_tag):
        """
        Returns the ordering switch of the directory, holding a chip for
        each ordering of the sources with the current ordering marked.
        """
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("Source ordering")},
        )
        tools += _crisp_ordering_chip(
            self._("By tag"), "sources" + self.ext, by_tag
        )
        tools += _crisp_ordering_chip(
            self._("By title"), "sources_title" + self.ext, not by_tag
        )
        return tools

    def _source_order(self, labels):
        """
        Returns the label and the document unique anchor of each card of
        the directory, in the order the caller states the labels.
        """
        anchors = set()
        order = []
        for position, label in enumerate(labels, 1):
            order.append((label, _crisp_anchor(label, position, anchors)))
        return order

    def _source_jump_bar(self, order, extra_class=""):
        """
        Returns the jump bar of the directory, holding one pill chip per
        card of the directory in the order of the cards. A caller that
        states an extra class adds that class to the bar.
        """
        class_name = "crisp-alpha-nav"
        if extra_class:
            class_name += " " + extra_class
        label = self._("Tag index")
        if "crisp-tag-nav" not in extra_class:
            label = self._("Alphabetical index")
        nav = Html(
            "nav",
            class_=class_name,
            **{"aria-label": label},
        )
        for label, anchor in order:
            if "crisp-tag-nav" in extra_class:
                aria = self._("Sources: %s") % label
            elif len(label) == 1:
                aria = self._("Sources beginning %s") % label
            else:
                aria = self._("Sources: %s") % label
            nav += Html(
                "a",
                html_escape(label),
                href="#%s" % anchor,
                class_="crisp-alpha-chip",
                **{"aria-label": html_escape(aria)},
                inline=True,
            )
        return nav

    def _untagged_notice(self, untagged_count):
        """
        Returns the notice of the by tag directory that states how many
        source records carry no tag and links to the by title directory
        holding them. The paragraph states one string, so the full stop
        stays beside the link that it closes.
        """
        template = self.ngettext(
            "{count} untagged source appears in the {link}.",
            "{count} untagged sources appear in the {link}.",
            untagged_count,
        )
        template = template.replace("{count}", str(untagged_count))
        lead, _sep, tail = template.partition("{link}")
        notice = Html("p", inline=True)
        notice += lead
        notice += Html(
            "a",
            self._("By title directory"),
            href="sources_title" + self.ext,
            inline=True,
        )
        notice += tail
        return notice

    def _source_index_grid(self, groups, order):
        """
        Returns the grid of directory cards, holding the sources of each
        label in the order of the title of the record.
        """
        grid = Html("div", class_="crisp-directory-grid crisp-source-grid")
        for label, anchor in order:
            card = Html(
                "section",
                class_="crisp-letter-card crisp-source-index-card",
                id=anchor,
            )
            grid += card
            card += Html(
                "h2",
                html_escape(label),
                class_="crisp-card-title",
                inline=True,
            )
            entries = Html(
                "ul",
                class_="crisp-surname-list crisp-source-index-list",
            )
            card += entries
            for _dummy_key, source in sorted(
                groups[label], key=lambda entry: entry[0]
            ):
                row = Html(
                    "li",
                    class_="crisp-surname-row crisp-source-index-row",
                    inline=True,
                )
                row += self.source_link(
                    source.get_handle(),
                    source.get_title(),
                    source.get_gramps_id(),
                )
                entries += row
        return grid

    def _tag_directory(self, tag_groups, untagged_sources, ldatec):
        """
        Writes the by tag directory of the sources as the primary
        directory page, holding a jump chip and a card per tag of the
        database. Untagged sources state a card at the end of the
        directory, or a notice that leads to the by title directory when
        they exceed the inline limit.
        """
        output_file, sio = self.report.create_file("sources")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("Sources"),
            description=self._crisp_directory_description(
                self._("Sources")
            ),
        )
        labels = sorted(tag_groups, key=self.rlocale.sort_key)
        order = self._source_order(labels)
        groups = dict(tag_groups)
        notice = None
        label = self._("Untagged")
        if 0 < len(untagged_sources) <= 200 and label not in groups:
            anchors = {anchor for dummy_label, anchor in order}
            anchor = _crisp_anchor(label, len(order) + 1, anchors)
            order = order + [(label, anchor)]
            groups[label] = untagged_sources
        elif untagged_sources:
            notice = self._untagged_notice(len(untagged_sources))

        with Html("div", class_="content", id="Sources") as listing:
            outerwrapper += listing

            listing += self._source_ordering_tools(True)
            listing += self._source_jump_bar(
                order, extra_class="crisp-tag-nav"
            )
            if notice is not None:
                listing += notice
            listing += self._source_index_grid(groups, order)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, ldatec)

    def _title_directory(self, title_groups, ldatec, by_tag):
        """
        Writes the by title directory of the sources. The companion page
        of a by tag directory states the ordering switch, and the sole
        directory of a site without tags states the letter cards alone.
        """
        if by_tag:
            output_file, sio = self.report.create_file("sources_title")
            heading = self._("Sources by title")
        else:
            output_file, sio = self.report.create_file("sources")
            heading = self._("Sources")
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            heading,
            description=self._crisp_directory_description(heading),
        )
        labels = sorted(title_groups, key=self.rlocale.sort_key)
        order = self._source_order(labels)

        with Html("div", class_="content", id="Sources") as listing:
            outerwrapper += listing

            if by_tag:
                listing += self._source_ordering_tools(False)
            listing += self._source_jump_bar(order)
            listing += self._source_index_grid(title_groups, order)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, ldatec)

    def sourcepage(self, report, the_lang, the_title, source_handle):
        """
        Renders one source page: the portrait of the record, the summary
        of its identity and of its publication, its notes, its gallery,
        its attributes, its repositories, and the references that point
        at it.
        """
        source = report.database.get_source_from_handle(source_handle)
        if not source:
            return
        self._crisp_init(report, the_lang, the_title, source.get_gramps_id())

        self.page_title = source.get_title()
        self.navigation = self.report.options["navigation"]
        self.citationreferents = self.report.options["citationreferents"]

        output_file, sio = self.report.create_file(source_handle, "src")
        self.uplink = True
        heading = "%s - %s" % (self._("Sources"), self.page_title)
        sourcepage, dummy_head, dummy_body, outerwrapper = self.write_header(
            heading,
            description=self._crisp_record_description(
                self.page_title, self._("Source")
            ),
        )
        ldatec = source.get_change_time()

        with Html("div", class_="content", id="SourceDetail") as sourcedetail:
            outerwrapper += sourcedetail

            media_list = source.get_media_list()

            sourcedetail += Html(
                "h2", html_escape(source.get_title()), inline=True
            )

            summary = self._crisp_source_summary(source)
            if summary is not None:
                sourcedetail += summary

            self._crisp_source_subsections(
                source, source_handle, media_list, sourcedetail
            )

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(sourcepage, output_file, sio, ldatec)

    def _crisp_source_summary(self, source):
        """
        Returns the summary card of a source page, or None when the
        record states no summary row and carries no portrait.
        """
        section, body = self._crisp_section(
            "summaryarea", self._("Summary")
        )
        layout = Html("div", class_="crisp-summary-layout")
        body += layout
        summary = Html("dl", class_="crisp-summary")
        stated = self._crisp_source_summary_rows(source, summary)
        tags = self._crisp_tag_chips(source)
        if tags is not None:
            self._crisp_summary_row(summary, self._("Tags"), tags)
            stated = True
        portrait = self._crisp_record_portrait(
            source, alt_text=source.get_title()
        )
        if stated:
            layout += summary
        if portrait is not None:
            layout += portrait
        if not stated and portrait is None:
            return None
        return section

    def _crisp_source_summary_rows(self, source, summary):
        """
        Appends the identity and publication rows of a source to the
        summary list and returns whether the record states any row.
        """
        stated = False
        source_gid = False
        if not self.noid and self.gid:
            source_gid = source.get_gramps_id()
        rows = [
            (self._("Gramps ID"), source_gid),
            (self._("Author"), source.get_author()),
            (self._("Abbreviation"), source.get_abbreviation()),
            (
                self._("Publication information"),
                source.get_publication_info(),
            ),
        ]
        for label, value in rows:
            if value:
                self._crisp_summary_row(
                    summary, label, html_escape(value)
                )
                stated = True
        return stated

    def _crisp_source_subsections(self, source, source_handle,
                                  media_list, sourcedetail):
        """
        Appends the note, gallery, attribute, repository, and reference
        cards of a source to the page.
        """
        cards = [self.display_note_list(source.get_note_list(), Source)]
        if self.create_media and media_list:
            cards.append(self.disp_add_img_as_gallery(media_list, source))
        cards.append(self.write_srcattr(source.get_attribute_list()))
        cards.append(
            self.dump_repository_ref_list(source.get_reporef_list())
        )
        cards.append(self.display_bkref_list(Source, source_handle))
        for card in cards:
            if card is not None:
                sourcedetail += card

# The type label that a tag directory row states for the class of its
# record, so the label of the row reaches the message catalog.
_TAG_CLASS_LABELS = {
    Person: N_("Person"),
    Family: N_("Family"),
    Event: N_("Event"),
    Source: N_("Source"),
    Repository: N_("Repository"),
    Media: N_("Media"),
}


class CrispTagListPage(CrispRecordMixin, CrispBasePage):
    """
    Tag directory of the site: a jump bar of the tags that the site
    states above one card per tag, and each card holds the records that
    carry the tag as one roster. A row states the type of its record in
    the flat label tier and the record itself as one link, and the rows
    of a card read by the name that the site states for them.
    """

    # The order in which the records of one type reach a card of the
    # directory, so every card states the types in the same sequence.
    _TYPE_ORDER = {
        Person: 0,
        Family: 1,
        Event: 2,
        Source: 3,
        Repository: 4,
        Media: 5,
    }

    def __init__(self, report, the_lang, the_title, tag_groups):
        """
        Renders the tag directory from the groups of records that the
        report collects for every tag of the site.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        output_file, sio = self.report.create_file("tags")
        list_page, dummy_head, dummy_body, outerwrapper = (
            self.write_header(
                self._("Tags"),
                description=self._crisp_directory_description(
                    self._("Tags")
                ),
            )
        )

        anchor_map = self._crisp_tag_anchor_map()
        labels = sorted(
            [label for label in tag_groups if tag_groups[label]],
            key=self.rlocale.sort_key,
        )

        ldatec = 0
        with Html("div", class_="content", id="TagList") as listing:
            outerwrapper += listing

            listing += self._tag_jump_bar(labels, anchor_map)

            for label in labels:
                section, body = self._crisp_section(
                    anchor_map[label], html_escape(label)
                )
                listing += section
                roster = Html("ul", class_="crisp-person-roster")
                body += roster
                for row, changed in self._tag_rows(tag_groups[label]):
                    roster += row
                    ldatec = max(ldatec, changed)

        footer = self.write_footer(ldatec)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(list_page, output_file, sio, ldatec)

    def _tag_jump_bar(self, labels, anchor_map):
        """
        Returns the jump bar of the directory, holding one pill per tag
        that the site states. The chip carries the name of its tag alone,
        so the pointer over the chip presents the tag that it jumps to.
        """
        nav = Html(
            "nav",
            class_="crisp-alpha-nav crisp-tag-nav",
            **{"aria-label": self._("Tag index")},
        )
        for label in labels:
            nav += Html(
                "a",
                html_escape(label),
                href="#%s" % anchor_map[label],
                class_="crisp-alpha-chip",
                inline=True,
            )
        return nav

    def _tag_rows(self, entries):
        """
        Returns the rows of one card of the directory together with the
        change time of every record of the card, ordered by the name that
        the site states for the record, then by the type of the record,
        then by the handle of the record.
        """
        rows = []
        for obj_class, handle in entries:
            built = self._tag_row(obj_class, handle)
            if built is None:
                continue
            label, order, row, changed = built
            rows.append(
                (
                    self.rlocale.sort_key(label),
                    order,
                    handle,
                    row,
                    changed,
                )
            )
        rows.sort(key=lambda item: item[:3])
        return [(item[3], item[4]) for item in rows]

    def _tag_row(self, obj_class, handle):
        """
        Returns the name, the type order, the row, and the change time of
        one record of a tag card, or None when the record states no page
        of the site.
        """
        if obj_class is Person:
            entry = self._crisp_tag_row_person(handle)
        elif obj_class is Family:
            entry = self._crisp_tag_row_family(handle)
        elif obj_class is Source:
            entry = self._crisp_tag_row_source(handle)
        elif obj_class is Event:
            entry = self._crisp_tag_row_event(handle)
        elif obj_class is Media:
            entry = self._crisp_tag_row_media(handle)
        elif obj_class is Repository:
            entry = self._crisp_tag_row_repo(handle)
        else:
            return None
        if entry is None:
            return None
        label, link, extra, changed = entry
        row = Html("li", inline=True)
        row += Html(
            "span",
            html_escape(self._(_TAG_CLASS_LABELS[obj_class])),
            class_="crisp-meta-label crisp-tag-record-type",
            inline=True,
        )
        row += " "
        row += link
        if extra is not None:
            row += " "
            row += extra
        order = self._TYPE_ORDER.get(obj_class, len(self._TYPE_ORDER))
        return label, order, row, changed

    def _crisp_tag_row_person(self, handle):
        """
        Returns the name, the link, the lifespan, and the change time of
        one person of a tag card, or None when no such record exists.
        """
        person = self.r_db.get_person_from_handle(handle)
        if person is None:
            return None
        link = self.new_person_link(handle, uplink=False, person=person)
        extra = self._lifespan_capsule(person)
        return self.get_name(person), link, extra, person.get_change_time()

    def _crisp_tag_row_family(self, handle):
        """
        Returns the label, the link, and the change time of one family of
        a tag card, or None when no such record exists.
        """
        family = self.r_db.get_family_from_handle(handle)
        if family is None:
            return None
        label = self.report.get_family_name(family)
        link = self.family_link(
            handle, label, gid=family.get_gramps_id(), uplink=False
        )
        return label, link, None, family.get_change_time()

    def _crisp_tag_row_source(self, handle):
        """
        Returns the label, the link, and the change time of one source of
        a tag card, or None when no such record exists.
        """
        source = self.r_db.get_source_from_handle(handle)
        if source is None:
            return None
        label = source.get_title() or self._("Unknown")
        link = self.source_link(
            handle, label, gid=source.get_gramps_id(), uplink=False
        )
        return label, link, None, source.get_change_time()

    def _crisp_tag_row_event(self, handle):
        """
        Returns the label, the link, and the change time of one event of
        a tag card, or None when no such record exists.
        """
        event = self.r_db.get_event_from_handle(handle)
        if event is None:
            return None
        label = self._crisp_event_label(event)
        date = event.get_date_object()
        if date and date is not Date.EMPTY:
            date_text = self.rlocale.get_date(date)
            if date_text:
                label = (label + " " + date_text).strip()
        link = self.event_link(
            handle, label, gid=event.get_gramps_id(), uplink=False
        )
        return label, link, None, event.get_change_time()

    def _crisp_tag_row_media(self, handle):
        """
        Returns the label, the link, and the change time of one media
        record of a tag card, or None when no such record exists.
        """
        media = self.r_db.get_media_from_handle(handle)
        if media is None:
            return None
        label = (
            media.get_description()
            or media.get_gramps_id()
            or self._("Media")
        )
        link = Html(
            "a",
            html_escape(label),
            href=self.report.build_url_fname_html(handle, "img", False),
            inline=True,
        )
        gid = media.get_gramps_id()
        if not self.noid and gid:
            link += Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        return label, link, None, media.get_change_time()

    def _crisp_tag_row_repo(self, handle):
        """
        Returns the label, the link, and the change time of one
        repository of a tag card, or None when no such record exists.
        """
        repository = self.r_db.get_repository_from_handle(handle)
        if repository is None:
            return None
        label = repository.get_name() or self._("[untitled]")
        link = self.repository_link(
            handle,
            label,
            gid=repository.get_gramps_id(),
            uplink=False,
        )
        return label, link, None, repository.get_change_time()


# =========================================================================
#
# DNA directory. The directory states each tested kit of the site on a
# page of its own, holding the matches of that kit ordered from the
# closest to the distantest by the shared centimorgans, then the longest
# segment, then the name of the match. The chips of a page row open the
# other pages of the directory in the alphabetical order of the kits, so
# a reader meets the tested kits as one alphabetical set.
#
# =========================================================================


class CrispDnaListPage(CrispRecordMixin, CrispBasePage):
    """
    DNA directory of the site: one page per tested kit holding the matches
    of that kit as one roster ordered by genetic closeness, with the chips
    of the page row opening the other pages of the directory.
    """

    def __init__(self, report, the_lang, the_title, subject, filename, pages):
        """
        Renders the DNA page of one tested kit to filename, with the chips
        of the directory above the card of the kit.
        """
        self._crisp_init(report, the_lang, the_title)
        self.uplink = False

        output_file, sio = self.report.create_file(filename)
        page, dummy_head, dummy_body, outerwrapper = self.write_header(
            self._("DNA Directory"),
            description=self._crisp_directory_description(
                self._("DNA Directory")
            ),
        )

        with Html("div", class_="content", id="DnaList") as listing:
            outerwrapper += listing

            if len(pages) > 1:
                listing += self._page_tools(filename, pages)

            listing += self._subject_section(subject)

            refs = self.display_source_refs(self.bibli)
            if refs is not None:
                listing += refs

        footer = self.write_footer(None)
        outerwrapper += (FULLCLEAR, footer)

        self.xhtml_writer(page, output_file, sio, 0)

    def _page_tools(self, filename, pages):
        """
        Returns the chips of the directory: one chip per tested kit, in the
        alphabetical order of the kits, with the chip of the current page
        marked.
        """
        tools = Html(
            "nav",
            class_="crisp-directory-tools",
            **{"aria-label": self._("DNA kits")},
        )
        for entry_subject, entry_fname in pages:
            tools += _crisp_ordering_chip(
                html_escape(entry_subject["name"]),
                entry_fname + self.ext,
                entry_fname == filename,
            )
        return tools

    def _subject_section(self, subject):
        """
        Returns the card of the page: the tested kit under the banner of
        the card, the subtitle that states the order of the roster and the
        thresholds of the report, and the matches of that kit as one
        roster ordered from the closest to the distantest. The directory
        states its matches as an index of one line each, so a row states
        no note and leaves the notes of the association to the page of the
        record.
        """
        head_parts = []
        if subject.get("anonymous"):
            head_parts.append(
                Html(
                    "span",
                    html_escape(subject.get("name") or ""),
                    class_="crisp-dna-alias",
                    inline=True,
                )
            )
        else:
            head_parts.append(
                self.new_person_link(
                    subject["handle"],
                    uplink=False,
                    person=subject["person"],
                )
            )
            capsule = self._lifespan_capsule(subject["person"])
            if capsule is not None:
                head_parts.append(" ")
                head_parts.append(capsule)
        if len(head_parts) == 1:
            head = head_parts[0]
        else:
            head = Html("span", *head_parts, inline=True)

        data = self.report._crisp_dna_data()
        section, body = self._crisp_section(
            "dna-01",
            head,
            subtitle=self._crisp_dna_threshold_note(
                data["threshold"],
                data["longest_threshold"],
                self._("this kit"),
            ),
        )
        if subject.get("note"):
            body += Html(
                "div",
                html_escape(subject["note"]),
                class_="crisp-meta-note",
            )
        roster = Html("ul", class_="crisp-person-roster crisp-dna-roster")
        body += roster
        for match in sorted(
            subject["matches"], key=self._crisp_dna_sort_key
        ):
            roster += self._crisp_dna_row(match, include_notes=False)
        return section
