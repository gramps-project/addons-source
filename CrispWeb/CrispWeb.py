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
CrispWeb Add-on for Gramps 6.0+.
Static web site generator providing compact UTF-8 text pedigree and
descendant trees, an accessible document viewer, semantic note headings,
a letter-paginated individual directory, a letter-paginated family
roster, a multi-column surname directory, and one standalone stylesheet
for unified typography and table design. The report entry point resides
in this module, and the page renderers of the site reside in the flat
crisp modules beside it.
"""

import logging
import os
import re
import tarfile
import tempfile

from gi.repository import GLib, Gtk, Pango
from gramps.gen.config import config
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.constfunc import get_curr_dir
from gramps.gen.display.name import displayer as _nd
from gramps.gen.lib import (
    Citation,
    Event,
    EventType,
    Family,
    Media,
    Name,
    Person,
    PlaceName,
    Repository,
    Source,
)
from gramps.gen.plug import BasePluginManager
from gramps.gen.plug.menu import (
    BooleanOption,
    DestinationOption,
    EnumeratedListOption,
    MediaOption,
    NoteOption,
    NumberOption,
    PersonOption,
    StringOption,
)
from gramps.gen.proxy import LivingProxyDb
from gramps.gen.relationship import get_relationship_calculator
from gramps.gen.utils.alive import probably_alive
from gramps.gen.utils.config import get_researcher
from gramps.gen.utils.file import expand_media_path
from gramps.plugins.lib.libhtmlconst import _CC
from gramps.plugins.webreport.basepage import BasePage
from gramps.plugins.webreport.common import CSS, sort_people
from gramps.plugins.webreport.multiselect import (
    MultiSelectEvents,
    MultiSelectSurnames,
    MultiSelectTags,
    get_surnames_list,
    get_tags_list,
)
from gramps.plugins.webreport.narrativeweb import (
    NavWebOptions,
    NavWebReport,
)

from crisp_base import (  # noqa: E402
    _CRISP_DNA_HIDE_TAG,
    _CRISP_DNA_KIT_TAG,
    _CRISP_DNA_NOTE_ATTR,
    _CRISP_DNA_PSEUDONYM_ATTR,
    CRISP_CSS_FOLDER,
    CRISP_CSS_NAME,
    CRISP_JS_CONTENT,
    CRISP_JS_FOLDER,
    CRISP_JS_NAME,
    N_,
    _crisp_dna_one_row,
    _crisp_get_translator,
    _crisp_is_dna_reference,
    _crisp_living_display_name,
    _crisp_parse_cm_data,
    _crisp_parse_tag_hide,
    _crisp_person_has_tag,
)
from crisp_directories import (  # noqa: E402
    CrispAddressBookListPage,
    CrispAddressBookPage,
    CrispDnaListPage,
    CrispEventPages,
    CrispPlacePages,
    CrispSourcePages,
    CrispSurnameListPage,
    CrispSurnamePage,
    CrispTagListPage,
)
from crisp_family import CrispFamilyPages  # noqa: E402
from crisp_pages import (  # noqa: E402
    CrispCalendarPage,
    CrispCitationPages,
    CrispContactPage,
    CrispDownloadPage,
    CrispHeatmapPage,
    CrispHomePage,
    CrispIndexPage,
    CrispIntroductionPage,
    CrispMediaPages,
    CrispRepositoryPages,
    CrispStatisticsPage,
    CrispThumbnailPreviewPage,
    CrispUpdatesPage,
)
from crisp_person import CrispPersonPages  # noqa: E402

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext

CRISP_PLACE_WARNING_NAME = "place-warnings.txt"

# The classes of the tree whose record brings a media into the site. A
# media that only a secondary object of the tree references states a row
# of the unused list alone.
_CRISP_MEDIA_REFERENT_CLASSES = frozenset(
    ("Person", "Family", "Event", "Place", "Source", "Citation")
)


LOG = logging.getLogger(".CrispWeb")


# The image formats that the site states as a header banner or a header
# badge. A file of another kind states no brand image.
_CRISP_BRAND_IMAGE_EXTS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".svg",
    ".gif",
    ".avif",
)


# The standard Tailwind colour palettes, each stated as its eleven steps
# from 50 to 950. A theme reads one palette as the presentation ramp of
# the site, so every theme states the same number of steps and the same
# lightness relationships as the default slate presentation.
_CRISP_PALETTES = {
    "slate": (
        "#f8fafc", "#f1f5f9", "#e2e8f0", "#cbd5e1", "#94a3b8",
        "#64748b", "#475569", "#334155", "#1e293b", "#0f172a",
        "#020617",
    ),
    "gray": (
        "#f9fafb", "#f3f4f6", "#e5e7eb", "#d1d5db", "#9ca3af",
        "#6b7280", "#4b5563", "#374151", "#1f2937", "#111827",
        "#030712",
    ),
    "zinc": (
        "#fafafa", "#f4f4f5", "#e4e4e7", "#d4d4d8", "#a1a1aa",
        "#71717a", "#52525b", "#3f3f46", "#27272a", "#18181b",
        "#09090b",
    ),
    "neutral": (
        "#fafafa", "#f5f5f5", "#e5e5e5", "#d4d4d4", "#a3a3a3",
        "#737373", "#525252", "#404040", "#262626", "#171717",
        "#0a0a0a",
    ),
    "stone": (
        "#fafaf9", "#f5f5f4", "#e7e5e4", "#d6d3d1", "#a8a29e",
        "#78716c", "#57534e", "#44403c", "#292524", "#1c1917",
        "#0c0a09",
    ),
    "red": (
        "#fef2f2", "#fee2e2", "#fecaca", "#fca5a5", "#f87171",
        "#ef4444", "#dc2626", "#b91c1c", "#991b1b", "#7f1d1d",
        "#450a0a",
    ),
    "orange": (
        "#fff7ed", "#ffedd5", "#fed7aa", "#fdba74", "#fb923c",
        "#f97316", "#ea580c", "#c2410c", "#9a3412", "#7c2d12",
        "#431407",
    ),
    "amber": (
        "#fffbeb", "#fef3c7", "#fde68a", "#fcd34d", "#fbbf24",
        "#f59e0b", "#d97706", "#b45309", "#92400e", "#78350f",
        "#451a03",
    ),
    "yellow": (
        "#fefce8", "#fef9c3", "#fef08a", "#fde047", "#facc15",
        "#eab308", "#ca8a04", "#a16207", "#854d0e", "#713f12",
        "#422006",
    ),
    "lime": (
        "#f7fee7", "#ecfccb", "#d9f99d", "#bef264", "#a3e635",
        "#84cc16", "#65a30d", "#4d7c0f", "#3f6212", "#365314",
        "#1a2e05",
    ),
    "green": (
        "#f0fdf4", "#dcfce7", "#bbf7d0", "#86efac", "#4ade80",
        "#22c55e", "#16a34a", "#15803d", "#166534", "#14532d",
        "#052e16",
    ),
    "emerald": (
        "#ecfdf5", "#d1fae5", "#a7f3d0", "#6ee7b7", "#34d399",
        "#10b981", "#059669", "#047857", "#065f46", "#064e3b",
        "#022c22",
    ),
    "teal": (
        "#f0fdfa", "#ccfbf1", "#99f6e4", "#5eead4", "#2dd4bf",
        "#14b8a6", "#0d9488", "#0f766e", "#115e59", "#134e4a",
        "#042f2e",
    ),
    "cyan": (
        "#ecfeff", "#cffafe", "#a5f3fc", "#67e8f9", "#22d3ee",
        "#06b6d4", "#0891b2", "#0e7490", "#155e75", "#164e63",
        "#083344",
    ),
    "sky": (
        "#f0f9ff", "#e0f2fe", "#bae6fd", "#7dd3fc", "#38bdf8",
        "#0ea5e9", "#0284c7", "#0369a1", "#075985", "#0c4a6e",
        "#082f49",
    ),
    "blue": (
        "#eff6ff", "#dbeafe", "#bfdbfe", "#93c5fd", "#60a5fa",
        "#3b82f6", "#2563eb", "#1d4ed8", "#1e40af", "#1e3a8a",
        "#172554",
    ),
    "indigo": (
        "#eef2ff", "#e0e7ff", "#c7d2fe", "#a5b4fc", "#818cf8",
        "#6366f1", "#4f46e5", "#4338ca", "#3730a3", "#312e81",
        "#1e1b4b",
    ),
    "violet": (
        "#f5f3ff", "#ede9fe", "#ddd6fe", "#c4b5fd", "#a78bfa",
        "#8b5cf6", "#7c3aed", "#6d28d9", "#5b21b6", "#4c1d95",
        "#2e1065",
    ),
    "purple": (
        "#faf5ff", "#f3e8ff", "#e9d5ff", "#d8b4fe", "#c084fc",
        "#a855f7", "#9333ea", "#7e22ce", "#6b21a8", "#581c87",
        "#3b0764",
    ),
    "fuchsia": (
        "#fdf4ff", "#fae8ff", "#f5d0fe", "#f0abfc", "#e879f9",
        "#d946ef", "#c026d3", "#a21caf", "#86198f", "#701a75",
        "#4a044e",
    ),
    "pink": (
        "#fdf2f8", "#fce7f3", "#fbcfe8", "#f9a8d4", "#f472b6",
        "#ec4899", "#db2777", "#be185d", "#9d174d", "#831843",
        "#500724",
    ),
    "rose": (
        "#fff1f2", "#ffe4e6", "#fecdd3", "#fda4af", "#fb7185",
        "#f43f5e", "#e11d48", "#be123c", "#9f1239", "#881337",
        "#4c0519",
    ),
}

def _crisp_media_icon_svg(kind, palette=None):
    """
    Returns one media icon as an SVG document of eighty by ninety pixels:
    a rounded card in the surface of the palette, one symbol of the media
    kind in the ink of the palette, and the kind of the media as a centred
    label. The site states the icon beside a record whose preview it
    cannot state, so a reader reads the kind of the file before opening
    it. The default palette is the slate presentation of the report.
    """
    if palette is None:
        palette = _CRISP_PALETTES["slate"]
    primary = palette[7]
    secondary = palette[5]
    surface = palette[1]
    rule = palette[3]

    if kind == "audio":
        label = "AUDIO"
        shapes = (
            '<path d="M20 34 h7 l9 -8 v28 l-9 -8 h-7 z" fill="%s" '
            'stroke="%s" stroke-width="2" stroke-linejoin="round"/>'
            '<path d="M43 33 q5 7 0 14" fill="none" stroke="%s" '
            'stroke-width="2" stroke-linecap="round"/>'
            '<path d="M50 27 q9 13 0 26" fill="none" stroke="%s" '
            'stroke-width="2" stroke-linecap="round"/>'
        ) % (primary, primary, secondary, secondary)
    elif kind == "video":
        label = "VIDEO"
        shapes = (
            '<rect x="14" y="26" width="52" height="29" rx="4" '
            'fill="none" stroke="%s" stroke-width="2"/>'
            '<path d="M36 33 l12 7 -12 7 z" fill="%s" stroke="%s" '
            'stroke-width="2" stroke-linejoin="round"/>'
        ) % (primary, secondary, secondary)
    elif kind == "missing":
        label = "MISSING"
        shapes = (
            '<rect x="22" y="18" width="36" height="34" rx="3" '
            'fill="none" stroke="%s" stroke-width="2"/>'
            '<circle cx="40" cy="35" r="10" fill="none" stroke="%s" '
            'stroke-width="2"/>'
            '<path d="M33 28 l14 14" fill="none" stroke="%s" '
            'stroke-width="2" stroke-linecap="round"/>'
        ) % (primary, secondary, secondary)
    else:
        label = "DOC"
        shapes = (
            '<path d="M22 18 h26 l10 10 v30 h-36 z" fill="none" '
            'stroke="%s" stroke-width="2" stroke-linejoin="round"/>'
            '<path d="M48 18 v10 h10" fill="none" stroke="%s" '
            'stroke-width="2" stroke-linejoin="round"/>'
            '<path d="M28 36 h24 M28 44 h24 M28 52 h16" fill="none" '
            'stroke="%s" stroke-width="2" stroke-linecap="round"/>'
        ) % (primary, secondary, secondary)

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 90" '
        'width="80" height="90">'
        '<rect x="1" y="1" width="78" height="88" rx="6" fill="%s" '
        'stroke="%s" stroke-width="1"/>'
        "%s"
        '<text x="40" y="76" text-anchor="middle" '
        'font-family="system-ui, sans-serif" font-size="10" '
        'font-weight="600" fill="%s">%s</text>'
        "</svg>"
    ) % (surface, rule, shapes, primary, label)


# The label of each palette in the report dialog, in the order that the
# dialog states them. The first entry is the default of the report.
_CRISP_PALETTE_LABELS = {
    "slate": N_("Slate"),
    "gray": N_("Gray"),
    "zinc": N_("Zinc"),
    "neutral": N_("Neutral"),
    "stone": N_("Stone"),
    "red": N_("Red"),
    "orange": N_("Orange"),
    "amber": N_("Amber"),
    "yellow": N_("Yellow"),
    "lime": N_("Lime"),
    "green": N_("Green"),
    "emerald": N_("Emerald"),
    "teal": N_("Teal"),
    "cyan": N_("Cyan"),
    "sky": N_("Sky"),
    "blue": N_("Blue"),
    "indigo": N_("Indigo"),
    "violet": N_("Violet"),
    "purple": N_("Purple"),
    "fuchsia": N_("Fuchsia"),
    "pink": N_("Pink"),
    "rose": N_("Rose"),
}

# The presentation tokens of the stylesheet, in the order that a palette
# ramp states them.
_CRISP_TOKEN_ORDER = (
    "canvas",
    "surface",
    "sunken",
    "rule",
    "rule-strong",
    "rule-soft",
    "ink",
    "ink-soft",
    "ink-muted",
    "ink-faint",
)

# The palette step that each token reads, stated as an index into the
# eleven steps of a palette. A light surface reads white, which no step
# of a palette carries, so the light ramp states -1 for the surface. The
# dark ramp inverts the run of the light ramp, so both ramps hold the
# same contrast floors whatever hue the theme states.
_CRISP_LIGHT_STEPS = (0, -1, 1, 2, 3, 4, 10, 9, 8, 7)
_CRISP_DARK_STEPS = (10, 9, 8, 8, 7, 6, 0, 1, 2, 3)

# The token blocks of the stylesheet: the light ramp of the root, the
# dark ramp of the colour-scheme block, and the light ramp of print.
_CRISP_ROOT_PATTERN = re.compile(r"^([ \t]*):root \{[^}]*\}", re.MULTILINE)


def _crisp_token_ramp(palette, dark=False):
    """
    Returns the ten token values of one palette. The light ramp binds the
    canvas to the lightest step and the ink to the darkest, and the dark
    ramp inverts that binding, so a theme states the lightness
    relationships of the default slate presentation.
    """
    steps = _CRISP_DARK_STEPS if dark else _CRISP_LIGHT_STEPS
    return tuple(
        "#ffffff" if step < 0 else palette[step] for step in steps
    )


def _crisp_theme_stylesheet(sheet, palette):
    """
    Returns the stylesheet with the light, the dark, and the print token
    ramps restated in the chosen palette. The print block reads the light
    ramp, so a printed page stays light whatever the theme states.
    """
    light = _crisp_token_ramp(palette)
    dark = _crisp_token_ramp(palette, dark=True)
    dark_start = sheet.find("@media (prefers-color-scheme: dark)")
    print_start = sheet.find("@media print")

    def restate(match):
        """Restates one token block in the ramp of its medium."""
        start = match.start()
        if print_start >= 0 and start > print_start:
            ramp = light
            scheme = "light"
        elif dark_start >= 0 and start > dark_start:
            ramp = dark
            scheme = None
        else:
            ramp = light
            scheme = "light dark"
        indent = match.group(1)
        lines = [indent + ":root {"]
        if scheme is not None:
            lines.append(indent + "    color-scheme: %s;" % scheme)
        for token, value in zip(_CRISP_TOKEN_ORDER, ramp, strict=True):
            lines.append(
                indent + "    --crisp-%s: %s;" % (token, value)
            )
        lines.append(indent + "}")
        return "\n".join(lines)

    return _CRISP_ROOT_PATTERN.sub(restate, sheet)


# The desktop portrait sizing block and the narrow-viewport summary
# breakpoint carry marker comments in the stylesheet, so a portrait size
# preset restates only those declarations and never the print or mobile
# caps of the sheet.
_CRISP_PORTRAIT_DESKTOP_BEGIN = "/* crisp-portrait-desktop-begin */"
_CRISP_PORTRAIT_DESKTOP_END = "/* crisp-portrait-desktop-end */"
_CRISP_PORTRAIT_NARROW_BEGIN = "/* crisp-portrait-narrow-begin */"
_CRISP_PORTRAIT_NARROW_END = "/* crisp-portrait-narrow-end */"

# Each preset states its breakpoint, the minimum height of a person
# snapshot, the maximum height of a person image, the maximum height of a
# place, event, or source image, and the maximum height of a family
# image. Every value is a multiple of four.
_CRISP_PORTRAIT_PRESETS = {
    "240": (720, 240, 320, 200, 240),
    "300": (780, 300, 400, 252, 300),
    "360": (840, 360, 480, 300, 360),
}


def _crisp_portrait_stylesheet(sheet, portrait_size):
    """
    Returns the stylesheet with the desktop portrait sizing rules and the
    narrow-viewport breakpoint restated for the chosen portrait width. The
    standard preset returns the sheet unchanged, and a larger preset
    raises only the desktop caps and the breakpoint, so the print and
    mobile caps stay compact.
    """
    preset = _CRISP_PORTRAIT_PRESETS.get(portrait_size)
    if preset is None or portrait_size == "240":
        return sheet
    width = int(portrait_size)
    breakpoint, person_min, person_max, detail_max, family_max = preset

    def restate(text, begin, end, pairs):
        """Restates the declarations that sit between two markers."""
        start = text.find(begin)
        stop = text.find(end)
        if start < 0 or stop < 0 or stop < start:
            return text
        body = text[start:stop]
        for old, new in pairs:
            body = body.replace(old, new)
        return text[:start] + body + text[stop:]

    desktop = (
        ("min-height: 240px;", "min-height: %dpx;" % person_min),
        ("max-width: 240px;", "max-width: %dpx;" % width),
        ("max-height: 320px;", "max-height: %dpx;" % person_max),
        ("max-height: 200px;", "max-height: %dpx;" % detail_max),
        ("max-height: 240px;", "max-height: %dpx;" % family_max),
        (
            "--crisp-crop-max-w: 240px;",
            "--crisp-crop-max-w: %dpx;" % width,
        ),
        (
            "--crisp-crop-max-h: 320px;",
            "--crisp-crop-max-h: %dpx;" % person_max,
        ),
        (
            "--crisp-crop-max-h: 200px;",
            "--crisp-crop-max-h: %dpx;" % detail_max,
        ),
        (
            "--crisp-crop-max-h: 240px;",
            "--crisp-crop-max-h: %dpx;" % family_max,
        ),
    )
    sheet = restate(
        sheet,
        _CRISP_PORTRAIT_DESKTOP_BEGIN,
        _CRISP_PORTRAIT_DESKTOP_END,
        desktop,
    )
    narrow = (("max-width: 720px", "max-width: %dpx" % breakpoint),)
    return restate(
        sheet,
        _CRISP_PORTRAIT_NARROW_BEGIN,
        _CRISP_PORTRAIT_NARROW_END,
        narrow,
    )


class _CrispHeatmapCheckGrid(Gtk.Box):
    """
    A wrapping check grid for a heatmap multi-select option. The grid
    states one checkbox per row of the option, an action bar of Select
    all and Clear buttons, and a scrolled flow of the checkboxes. The
    grid writes the active rows back to the option and follows the value
    and availability of the option.
    """

    def __init__(self, option, dbstate, uistate, track, items,
                 min_height, override=False):
        Gtk.Box.__init__(
            self,
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4,
        )
        self.set_vexpand(True)
        self.__option = option
        self.__checks = []
        self.__updating = False
        self.__handler_ids = []

        action_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=6
        )
        select_btn = Gtk.Button(label=_("Select all"))
        select_btn.connect("clicked", self.__select_all)
        clear_btn = Gtk.Button(label=_("Clear"))
        clear_btn.connect("clicked", self.__clear_all)
        action_bar.pack_start(select_btn, False, False, 0)
        action_bar.pack_start(clear_btn, False, False, 0)
        self.pack_start(action_bar, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
        )
        scrolled.set_overlay_scrolling(False)
        scrolled.set_propagate_natural_height(False)
        scrolled.set_min_content_height(min_height)
        scrolled.set_max_content_height(min_height)
        scrolled.set_vexpand(True)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(True)
        flow.set_min_children_per_line(2)
        flow.set_max_children_per_line(3)
        flow.set_column_spacing(8)
        flow.set_row_spacing(2)
        flow.set_valign(Gtk.Align.START)

        for label in items:
            chk = Gtk.CheckButton()
            lbl = Gtk.Label(label=label)
            lbl.set_xalign(0.0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            chk.add(lbl)
            chk.set_tooltip_text(label)
            chk.connect("toggled", self.__on_toggled)
            flow.add(chk)
            self.__checks.append(chk)

        scrolled.add(flow)
        self.pack_start(scrolled, True, True, 0)

        self.__handler_ids.append(
            option.connect("value-changed", self.__load_values)
        )
        self.__handler_ids.append(
            option.connect("avail-changed", self.__update_avail)
        )
        self.__load_values()
        self.__update_avail()

    def __load_values(self):
        """Sets the active checkbox of every saved row of the option."""
        if self.__option is None:
            return
        selected = set()
        for row in self.__option.get_value():
            try:
                index = int(row)
            except (TypeError, ValueError):
                continue
            selected.add(index)
        self.__updating = True
        try:
            for idx, chk in enumerate(self.__checks):
                chk.set_active(idx in selected)
        finally:
            self.__updating = False

    def __on_toggled(self, dummy_widget):
        """Writes the active rows of the grid back to the option."""
        if self.__updating:
            return
        values = [
            idx
            for idx, chk in enumerate(self.__checks)
            if chk.get_active()
        ]
        self.__option.disable_signals()
        self.__option.set_value(values)
        self.__option.enable_signals()

    def __select_all(self, dummy_widget):
        """Activates every checkbox and saves every row."""
        self.__updating = True
        for chk in self.__checks:
            chk.set_active(True)
        self.__updating = False
        self.__option.disable_signals()
        self.__option.set_value(list(range(len(self.__checks))))
        self.__option.enable_signals()

    def __clear_all(self, dummy_widget):
        """Clears every checkbox and saves no row."""
        self.__updating = True
        for chk in self.__checks:
            chk.set_active(False)
        self.__updating = False
        self.__option.disable_signals()
        self.__option.set_value([])
        self.__option.enable_signals()

    def __update_avail(self):
        """Follows the availability of the option."""
        self.set_sensitive(self.__option.get_available())

    def clean_up(self):
        """Disconnects the option handlers of the grid."""
        if self.__option is None:
            return
        for handler_id in self.__handler_ids:
            self.__option.disconnect(handler_id)
        self.__handler_ids = []
        self.__option = None


class _CrispHeatmapEventsGrid(_CrispHeatmapCheckGrid):
    """The wrapping check grid of the heatmap event selection."""

    def __init__(self, option, dbstate, uistate, track, override=False):
        default_types = [name[1] for name in EventType._DATAMAP]
        custom_types = [name for name in dbstate.db.get_event_types()]
        items = sorted([*default_types, *custom_types])
        super().__init__(
            option, dbstate, uistate, track, items, 110,
            override=override,
        )


class _CrispHeatmapSurnamesGrid(_CrispHeatmapCheckGrid):
    """The wrapping check grid of the heatmap surname selection."""

    def __init__(self, option, dbstate, uistate, track, override=False):
        ranked = sorted(
            get_surnames_list(dbstate.db),
            key=lambda item: item[1],
            reverse=True,
        )[:10]
        items = ["%s (%s)" % (item[0], item[1]) for item in ranked]
        super().__init__(
            option, dbstate, uistate, track, items, 72,
            override=override,
        )


class _CrispHeatmapTagsGrid(_CrispHeatmapCheckGrid):
    """The wrapping check grid of the heatmap tag selection."""

    def __init__(self, option, dbstate, uistate, track, override=False):
        items = [item[0] for item in get_tags_list(dbstate.db)]
        super().__init__(
            option, dbstate, uistate, track, items, 72,
            override=override,
        )


class _CrispAutoHideStringOption(StringOption):
    """A string option whose row leaves the tab while it is inactive."""


class _CrispAutoHideEnumOption(EnumeratedListOption):
    """An enumerated option whose row leaves the tab while it is off."""


class _CrispPersonOption(PersonOption):
    """A person option whose picker lists every person of the tree."""


def _crisp_rebuild_string_option(option):
    """Restates a string option as one whose row hides when inactive."""
    rebuilt = _CrispAutoHideStringOption(
        option.get_label(), option.get_value()
    )
    rebuilt.set_help(option.get_help())
    return rebuilt


def _crisp_rebuild_enum_option(option):
    """Restates an enumerated option as one whose row hides when off."""
    rebuilt = _CrispAutoHideEnumOption(
        option.get_label(), option.get_value()
    )
    for value, label in option.get_items():
        rebuilt.add_item(value, label)
    rebuilt.set_help(option.get_help())
    return rebuilt


try:
    from gramps.gui.plug._guioptions import (
        GuiEnumeratedListOption,
        GuiNumberOption,
        GuiPersonOption,
        GuiStringOption,
    )
    from gramps.gui.selectors import SelectorFactory
except ImportError:  # pragma: no cover - a console session states no form
    GuiEnumeratedListOption = None
    GuiNumberOption = None
    GuiPersonOption = None
    GuiStringOption = None
    SelectorFactory = None


def _crisp_let_wheel_scroll_page(widget, event):
    """
    Stops the wheel of the pointer from changing the value of a control
    while the event reaches the scrolled window of the page that holds
    the control. The control's own handler is skipped, so a dropdown or
    a spin button keeps its value, and the event continues to the parent
    widget, so the page of the dialog scrolls under the wheel.
    """
    widget.stop_emission_by_name("scroll-event")
    return False


def _crisp_suppress_wheel_mutation(dialog):
    """
    Stops the wheel of the pointer from changing a value while the event
    reaches the scrolled window of the page that holds the control. The
    walk enumerates the containers of the dialog, so a dropdown or a
    spin button that the base report states follows the same rule as one
    that this report states.
    """
    if not isinstance(dialog, Gtk.Widget):
        return
    if getattr(dialog, "_crisp_wheel_guarded", False):
        return
    dialog._crisp_wheel_guarded = True
    targets = (Gtk.ComboBox, Gtk.SpinButton)
    pending = [dialog]
    while pending:
        current = pending.pop()
        if isinstance(current, targets) and not getattr(
            current, "_crisp_wheel_guard", False
        ):
            current._crisp_wheel_guard = True
            current.connect(
                "scroll-event", _crisp_let_wheel_scroll_page
            )
        if isinstance(current, Gtk.Container):
            pending.extend(current.get_children())


# Minimum height of one page of the report dialog, so the reader can
# shrink the dialog below the height of its settings and scroll the
# tab.
_CRISP_DIALOG_PAGE_MIN_HEIGHT = 120


def _crisp_find_notebook(dialog):
    """
    Returns the notebook of the report dialog, or None when the dialog
    states no notebook. The walk starts at the content area of the
    dialog, since the dialog states its box as an internal child.
    """
    root = dialog
    get_content = getattr(dialog, "get_content_area", None)
    if callable(get_content):
        content = get_content()
        if content is not None:
            root = content
    pending = [root]
    while pending:
        current = pending.pop()
        if isinstance(current, Gtk.Notebook):
            return current
        get_child = getattr(current, "get_child", None)
        if callable(get_child):
            child = get_child()
            if child is not None:
                pending.append(child)
        if isinstance(current, Gtk.Container):
            pending.extend(current.get_children())
    return None


def _crisp_dialog_workarea(toplevel):
    """
    Returns the workarea of the monitor of the report dialog, or None
    when no monitor states one. The lookup starts at the window of the
    dialog, falls back to the window of its transient parent, and ends
    at the primary monitor.
    """
    display = toplevel.get_display()
    if display is None:
        return None
    monitor = None
    window = toplevel.get_window()
    if window is not None:
        monitor = display.get_monitor_at_window(window)
    if monitor is None:
        parent = toplevel.get_transient_for()
        if parent is not None:
            parent_window = parent.get_window()
            if parent_window is not None:
                monitor = display.get_monitor_at_window(parent_window)
    if monitor is None:
        monitor = display.get_primary_monitor()
    if monitor is None:
        return None
    return monitor.get_workarea()


def _crisp_dialog_page_height(toplevel):
    """
    Returns the maximum height of one notebook page that fits the
    screen of the report dialog, so the dialog leaves room for its
    title bar, its tab strip, and the buttons of its action area.
    """
    height = 0
    workarea = _crisp_dialog_workarea(toplevel)
    if workarea is not None:
        height = workarea.height
    if height <= 0:
        screen = toplevel.get_screen()
        if screen is not None:
            height = screen.get_height()
    if height <= 0:
        height = 900
    return max(160, min(420, height - 260))


def _crisp_clamp_dialog_to_workarea(toplevel):
    """
    Clamps the report dialog to the workarea of its monitor, so the
    title bar, the tabs, and the buttons of its action area stay on
    the screen.
    """
    toplevel.set_resizable(True)
    workarea = _crisp_dialog_workarea(toplevel)
    if workarea is None:
        return
    natural = toplevel.get_preferred_height()[1]
    max_height = max(240, workarea.height - 24)
    width, current = toplevel.get_size()
    target_height = min(natural, max_height)
    if width > 1 and current > target_height:
        toplevel.resize(width, target_height)
    x, y = toplevel.get_position()
    w, h = toplevel.get_size()
    new_x = max(
        workarea.x, min(x, workarea.x + max(0, workarea.width - w))
    )
    new_y = max(
        workarea.y, min(y, workarea.y + max(0, workarea.height - h))
    )
    if (new_x, new_y) != (x, y):
        toplevel.move(new_x, new_y)


def _crisp_post_map_clamp(toplevel):
    """
    Clamps the report dialog to the workarea of its monitor once the
    window has mapped and the window manager states its final size.
    """
    _crisp_clamp_dialog_to_workarea(toplevel)
    return False


def _crisp_wrap_notebook_page(notebook, index, page, height):
    """
    Wraps one notebook page in a scrolled window of a bounded height
    and states its tab label again, so every page of the dialog scrolls
    while the dialog stays within the screen.
    """
    label = notebook.get_tab_label(page)
    text = ""
    markup = False
    if isinstance(label, Gtk.Label):
        text = label.get_label()
        markup = label.get_use_markup()
    notebook.remove_page(index)
    scrolled = Gtk.ScrolledWindow()
    scrolled.set_policy(
        Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
    )
    scrolled.set_overlay_scrolling(False)
    scrolled.set_propagate_natural_height(True)
    scrolled.set_min_content_height(
        _CRISP_DIALOG_PAGE_MIN_HEIGHT
    )
    scrolled.set_max_content_height(height)
    scrolled.set_vexpand(True)
    scrolled.add(page)
    tab = Gtk.Label(label=text)
    if markup:
        try:
            Pango.parse_markup(text, -1, "\x00")
        except GLib.Error:
            if text.startswith("<b>") and text.endswith("</b>"):
                escaped = GLib.markup_escape_text(text[3:-4], -1)
                text = "<b>%s</b>" % escaped
                try:
                    Pango.parse_markup(text, -1, "\x00")
                except GLib.Error:
                    markup = False
            else:
                markup = False
        tab.set_label(text)
    tab.set_use_markup(markup)
    tab.show()
    notebook.insert_page(scrolled, tab, index)
    scrolled.show_all()


def _crisp_fit_report_dialog(widget):
    """
    Fits the report dialog of an option widget within the screen of its
    monitor. Every notebook page is wrapped in a scrolled window of a
    bounded height, so the dialog fits a laptop screen while every tab
    scrolls and the buttons of the action area stay visible. The fit
    runs once per dialog from an idle source and returns False to stop
    the source.
    """
    if widget is None:
        return False
    toplevel = widget.get_toplevel()
    if not isinstance(toplevel, Gtk.Window):
        return False
    if getattr(toplevel, "_crisp_dialog_fitted", False):
        return False
    notebook = _crisp_find_notebook(toplevel)
    if notebook is None:
        return False
    toplevel._crisp_dialog_fitted = True
    height = _crisp_dialog_page_height(toplevel)
    current_page = notebook.get_current_page()
    index = 0
    while index < notebook.get_n_pages():
        page = notebook.get_nth_page(index)
        if page is not None and not isinstance(
            page, Gtk.ScrolledWindow
        ):
            _crisp_wrap_notebook_page(
                notebook, index, page, height
            )
        index += 1
    if current_page >= 0:
        notebook.set_current_page(current_page)
    toplevel.set_resizable(True)
    if toplevel.get_realized():
        _crisp_clamp_dialog_to_workarea(toplevel)
    if not getattr(toplevel, "_crisp_dialog_clamp_queued", False):
        toplevel._crisp_dialog_clamp_queued = True
        GLib.idle_add(_crisp_post_map_clamp, toplevel)
    return False


class _CrispScrollQuiet:
    """
    The guard of a widget whose value the wheel of the pointer must not
    change. The widget ignores the wheel over itself, and it walks the
    dialog that holds it on its first map, so every further dropdown and
    spin button of the dialog states the same rule.
    """

    def __init__(self, option, dbstate, uistate, track, override=False):
        super().__init__(option, dbstate, uistate, track, override)
        self._crisp_wheel_guard = True
        self.connect(
            "scroll-event", _crisp_let_wheel_scroll_page
        )
        self.connect("map", self._crisp_guard_dialog)
        self.connect(
            "hierarchy-changed", self._crisp_on_hierarchy_changed
        )

    def _crisp_on_hierarchy_changed(self, *args):
        """
        Hooks the show signal of the dialog that holds this widget, so
        the pages wrap and the dialog clamps before the window maps.
        """
        toplevel = self.get_toplevel()
        if isinstance(toplevel, Gtk.Window) and not getattr(
            toplevel, "_crisp_show_hooked", False
        ):
            toplevel._crisp_show_hooked = True
            toplevel.connect("show", self._crisp_on_toplevel_show)

    def _crisp_on_toplevel_show(self, toplevel):
        """
        Suppresses wheel mutation and fits the report dialog when the
        window is about to show.
        """
        _crisp_suppress_wheel_mutation(toplevel)
        _crisp_fit_report_dialog(self)

    def _crisp_guard_dialog(self, *args):
        """
        Guards the dropdowns and spin buttons of the dialog and fits the
        dialog to the screen of its monitor.
        """
        dialog = self.get_toplevel()
        _crisp_suppress_wheel_mutation(dialog)
        if isinstance(dialog, Gtk.Window) and not getattr(
            dialog, "_crisp_dialog_fit_queued", False
        ):
            dialog._crisp_dialog_fit_queued = True
            GLib.idle_add(_crisp_fit_report_dialog, self)


if GuiEnumeratedListOption is not None:

    class _CrispGuiEnumeratedListOption(
        _CrispScrollQuiet, GuiEnumeratedListOption
    ):
        """
        An enumerated list option widget that ignores scroll-wheel events
        so hovering over dropdowns never silently mutates selections.
        """

        def __init__(
            self, option, dbstate, uistate, track, override=False
        ):
            super().__init__(option, dbstate, uistate, track, override)
            combo = getattr(
                self, "_GuiEnumeratedListOption__combo", None
            )
            if combo is not None:
                combo.connect(
                    "scroll-event", _crisp_let_wheel_scroll_page
                )

else:  # pragma: no cover - a console session states no option dialog
    _CrispGuiEnumeratedListOption = None

if GuiNumberOption is not None:

    class _CrispGuiNumberOption(_CrispScrollQuiet, GuiNumberOption):
        """
        A numeric option widget that ignores scroll-wheel events so
        hovering over spin buttons never silently increments or
        decrements.
        """

        def __init__(
            self, option, dbstate, uistate, track, override=False
        ):
            super().__init__(option, dbstate, uistate, track, override)

else:  # pragma: no cover - a console session states no option dialog
    _CrispGuiNumberOption = None

if GuiPersonOption is not None and SelectorFactory is not None:

    class _CrispGuiPersonOption(GuiPersonOption):
        """
        A person option widget whose person button lists every person of
        the tree and opens the selector on the stored person.
        """

        def _GuiPersonOption__get_person_clicked(self, obj):
            """
            Opens the person selector on the whole tree with the stored
            person as its default row, and keeps the chosen person in
            the option.
            """
            option = self._GuiPersonOption__option
            dbstate = self._GuiPersonOption__dbstate
            db = self._GuiPersonOption__db
            uistate = self._GuiPersonOption__uistate
            track = self._GuiPersonOption__track
            gid = option.get_value()
            stored = db.get_person_from_gramps_id(gid) if gid else None
            default = stored.get_handle() if stored else None
            select_class = SelectorFactory("Person")
            sel = select_class(
                dbstate,
                uistate,
                track,
                title=_("Select a person for the report"),
                default=default,
            )
            person = sel.run()
            self._GuiPersonOption__update_person(person)

else:  # pragma: no cover - a console session states no option dialog
    _CrispGuiPersonOption = None


class _CrispAutoHideMixin:
    """
    The row of a conditional option of the Place Map tab. The field of
    the row and the label beside it leave the option grid together while
    the option is unavailable, so an inactive provider states no empty
    labelled row among the settings of the tab.
    """

    def __init__(self, option, dbstate, uistate, track, override=False):
        super().__init__(option, dbstate, uistate, track, override)
        self._crisp_option = option
        self._crisp_avail_key = option.connect(
            "avail-changed", self._sync_row_visibility
        )
        self.connect("parent-set", self._sync_row_visibility)
        self.connect("map", self._sync_row_visibility)
        self._sync_row_visibility()

    def _sync_row_visibility(self, *args):
        """
        Follows the availability of the option. Every child that the grid
        attaches on the row of the field, the label included, follows the
        field.
        """
        option = getattr(self, "_crisp_option", None)
        if option is None:
            return
        avail = bool(option.get_available())
        grid = self.get_parent()
        if isinstance(grid, Gtk.Grid):
            row = grid.child_get_property(self, "top-attach")
            siblings = [
                child
                for child in grid.get_children()
                if grid.child_get_property(child, "top-attach") == row
            ]
        else:
            siblings = [self]
        for child in siblings:
            if avail:
                child.set_no_show_all(False)
                child.show_all()
            else:
                child.set_no_show_all(True)
                child.hide()

    def clean_up(self):
        """Disconnects the option handler of the row."""
        option = getattr(self, "_crisp_option", None)
        if option is None:
            return
        key = self._crisp_avail_key
        self._crisp_option = None
        self._crisp_avail_key = None
        if key is not None:
            option.disconnect(key)
        parent_cleanup = getattr(super(), "clean_up", None)
        if parent_cleanup is not None:
            parent_cleanup()


if GuiStringOption is not None:

    class _CrispAutoHideStringWidget(_CrispAutoHideMixin, GuiStringOption):
        """The row of a conditional one-line string option."""

else:  # pragma: no cover - a console session states no option dialog
    _CrispAutoHideStringWidget = None

if _CrispGuiEnumeratedListOption is not None:

    class _CrispAutoHideEnumWidget(
        _CrispAutoHideMixin, _CrispGuiEnumeratedListOption
    ):
        """
        The row of a conditional enumerated list option, whose dropdown
        ignores the wheel of the pointer.
        """

else:  # pragma: no cover - a console session states no option dialog
    _CrispAutoHideEnumWidget = None


class _CrispMenuProxy:
    """
    The menu stand-in that holds the entries of the Place Map tab and the
    entries that move to another tab while the base report states its
    options. The Place Map tab reads in an order of its own once the base
    report has stated the rest of the dialog, so its entries are
    collected here and every other tab passes straight to the menu. A
    named entry that moves to another tab is captured here and never
    reaches its original category.
    """

    def __init__(self, menu, category, captured_names=()):
        self._menu = menu
        self._category = category
        self._captured_names = set(captured_names)
        self.entries = []
        self.captured = {}
        self.slot = None

    def add_option(self, category, name, option):
        """
        Collects a relocated entry or a Place Map entry and passes every
        other one on.
        """
        if name in self._captured_names:
            self.captured[name] = option
            return
        if category == self._category:
            if self.slot is None:
                self.slot = len(self._menu.get_categories())
            self.entries.append((name, option))
            return
        self._menu.add_option(category, name, option)

    def __getattr__(self, name):
        """Answers every further menu call from the menu itself."""
        return getattr(self._menu, name)


_CRISP_PRUNED_OPTIONS = {
    "ancestortree",
    "citationreferents",
    "coordinates",
    "css",
    "footernote",
    "googlemapkeyhelp",
    "graphgens",
    "headernote",
    "linkhome",
    "navigation",
    "ol_version",
    "phpnote",
    "reference_sort",
    "securesite",
    "showbirth",
    "showdeath",
    "splitindex",
    "stamenmapkeyhelp",
    "start_dow",
    "toggle",
}


_CRISP_CONTACT_RESEARCHER_FIELDS = (
    ("contact_name", "name"),
    ("contact_email", "email"),
    ("contact_addr", "addr"),
    ("contact_city", "city"),
    ("contact_state", "state"),
    ("contact_postal", "postal"),
    ("contact_country", "country"),
)


def _crisp_prune_menu_options(menu, names_to_prune):
    """
    Moves permanently inert options out of visible dialog categories
    into an unlisted category. The options remain registered on the
    menu so that get_option_by_name and get_all_option_names resolve
    them for report generation, but no GUI widget or row is created.
    """
    options_map = getattr(menu, "_Menu__options", None)
    if not isinstance(options_map, dict):
        return
    pruned_list = options_map.setdefault("__crisp_pruned__", [])
    prune_set = set(names_to_prune)
    for cat in list(options_map.keys()):
        if cat == "__crisp_pruned__":
            continue
        retained = []
        for name, opt in options_map[cat]:
            if name in prune_set:
                pruned_list.append((name, opt))
            else:
                retained.append((name, opt))
        options_map[cat] = retained
    categories = menu.get_categories()
    for cat in list(categories):
        if not options_map.get(cat):
            categories.remove(cat)
            del options_map[cat]


def _crisp_relocate_menu_option(menu, name, category, after=None):
    """
    Moves a registered option into another category of the menu, or to
    the top of its own category, so a dialog states related settings
    side by side. The helper reads the option map of the menu directly,
    as _crisp_prune_menu_options does. A named anchor places the option
    directly after that anchor; without an anchor the option leads the
    category.
    """
    options_map = getattr(menu, "_Menu__options", None)
    if not isinstance(options_map, dict):
        return
    entry = None
    for cat in list(options_map.keys()):
        rows = options_map[cat]
        for index, row in enumerate(rows):
            if row[0] == name:
                entry = rows.pop(index)
                break
        if entry is not None:
            break
    if entry is None:
        return
    target = options_map.get(category)
    if target is None:
        options_map[category] = [entry]
        return
    if after is None:
        target.insert(0, entry)
        return
    insert_at = len(target)
    for index, row in enumerate(target):
        if row[0] == after:
            insert_at = index + 1
            break
    target.insert(insert_at, entry)


class CrispWebOptions(NavWebOptions):
    """
    Options class providing the depth controls of the Crisp trees and the
    colour theme of the site. The class keeps every upstream option and
    prunes the NarrativeWeb-only stylesheet, navigation, citation
    referent, graph depth, and calendar controls from the dialog.
    """

    help_url = "https://gramps-project.org/wiki/index.php/Addon:Crisp_Web_Site"

    def __init__(self, name, dbase):
        self._crisp_db = dbase
        self._crisp_custom_contact = {}
        self._crisp_contact_entries = {}
        self._crisp_contact_researcher_mode = False
        self._crisp_contact_syncing = False
        super().__init__(name, dbase)

    def load_previous_values(self):
        """
        Loads the saved options and removes heatmap selections that no
        longer name a row of the current tree. A saved row number can
        exceed a smaller tree after the report is opened against another
        family tree, and the upstream heatmap widgets reject such a row.
        The header and footer note options of the pruned Page Generation
        rows are emptied, so a saved note never reaches a page.
        """
        super().load_previous_values()
        self._crisp_clear_page_note_options()
        self._crisp_force_reference_sort()
        self._crisp_force_linkhome_off()
        database = self._crisp_db
        event_rows = len(
            [name[1] for name in EventType._DATAMAP]
        ) + len(list(database.get_event_types()))
        surname_rows = min(10, len(get_surnames_list(database)))
        tag_rows = len(get_tags_list(database))
        for option_name, row_count in (
            ("selected_evts", event_rows),
            ("selected_surnames", surname_rows),
            ("selected_tags", tag_rows),
        ):
            option = self.menu.get_option_by_name(option_name)
            if option is None:
                continue
            values = option.get_value()
            if not isinstance(values, (list, tuple)):
                continue
            valid = []
            for value in values:
                try:
                    row = int(value)
                except (TypeError, ValueError):
                    continue
                if 0 <= row < row_count and row not in valid:
                    valid.append(row)
            option.set_value(valid)

        for option_name, values in (
            (
                "mapservice",
                (
                    "OpenStreetMap",
                    "OpenTopoMap",
                    "StamenMap",
                    "Google",
                    "Custom",
                ),
            ),
            (
                "stamenopts",
                ("toner", "terrain", "watercolor", "alidade_smooth"),
            ),
            (
                "hist_layer",
                (
                    "none",
                    "nls_os_6in",
                    "nls_os_1in_1919",
                    "nls_os_1in_1885",
                    "nls_london_1893",
                    "custom",
                ),
            ),
            ("hist_default_view", ("modern", "historical")),
        ):
            option = self.menu.get_option_by_name(option_name)
            if option is None:
                continue
            if option.get_value() not in values:
                option.set_value(values[0])

        if self._crisp_contact_entries:
            self._crisp_sync_contact_availability()

    def _crisp_clear_page_note_options(self):
        """
        Empties the HTML user header and footer notes of the pruned Page
        Generation rows, so the report states both options as empty
        strings whether the dialog starts fresh or restores a saved run.
        """
        for option_name in ("headernote", "footernote"):
            option = self.menu.get_option_by_name(option_name)
            if option is not None:
                option.set_value("")

    def _crisp_force_reference_sort(self):
        """
        States the fixed ordering of the record lists that a page shows
        beneath a record. The switch of the Narrative Web report leaves
        the dialog, so a saved run never restores the roles of the old
        ordering, and every list states the life years of its people.
        """
        option = self.menu.get_option_by_name("reference_sort")
        if option is not None:
            option.set_value(True)

    def _crisp_force_linkhome_off(self):
        """
        Disables the inherited linkhome option, so the inherited
        Narrative Web footer never prints its own footer line and the
        footer credit of the report states the scope line instead.
        """
        option = self.menu.get_option_by_name("linkhome")
        if option is not None:
            option.set_value(False)

    def add_menu_options(self, menu):
        """
        States the option tab of the report. The controls that state no
        setting of this report leave the dialog, the birthday surname
        states its two further styles, the target and CMS names default
        to the site of this report, and the tabs state the appearance,
        tree and record, and DNA and tag options of the site.
        """
        # The Place Map tab collects its own entries, so that the report
        # states them in a reading order of its own once the base report
        # has stated the rest of the dialog. The Contact tab states the
        # contact note and the contact image as its own entries, so the
        # proxy captures them before they reach the Page Generation tab.
        map_proxy = _CrispMenuProxy(
            menu,
            _("Place Map Options"),
            ("contactnote", "contactimg"),
        )
        super().add_menu_options(map_proxy)

        # The NarrativeWeb-only controls state no setting of this report.
        # The site states its own stylesheet, its own navigation row, and
        # its own citation referents, the trees take their depth from the
        # Crisp Trees and Records tab, and the tabs state the disclosure of
        # every section, so those controls leave the dialog.
        _crisp_prune_menu_options(menu, _CRISP_PRUNED_OPTIONS)

        self._crisp_register_option_widgets()
        heatmaps_opt = self._crisp_configure_inherited_options(menu)
        self._crisp_add_appearance_options(menu, _("Crisp Appearance"))
        self._crisp_add_tree_record_options(
            menu, _("Crisp Trees and Records")
        )
        self._crisp_add_dna_tag_options(menu, _("Crisp DNA and Tags"))
        self._crisp_add_identity_options(menu, _("Site Identity"))
        _crisp_relocate_menu_option(menu, "title", _("Site Identity"))
        self._crisp_add_contact_options(menu, _("Contact"), map_proxy)
        self._crisp_add_place_map_options(menu, map_proxy, heatmaps_opt)
        self._crisp_promote_tabs(menu)

    def _crisp_register_option_widgets(self):
        """
        Registers the wrapping check grids of the heatmap selections and
        the quiet scroll behaviour of the dialog with the plugin
        manager.
        """
        # The HeatMap Options tab states the selections of the wrapping
        # check grids, so the three multi-select options take the CrispWeb
        # grids in place of the upstream tree views.
        pmgr = BasePluginManager.get_instance()
        pmgr.register_option(MultiSelectEvents, _CrispHeatmapEventsGrid)
        pmgr.register_option(MultiSelectSurnames, _CrispHeatmapSurnamesGrid)
        pmgr.register_option(MultiSelectTags, _CrispHeatmapTagsGrid)

        # A conditional map option states its row only while it states a
        # setting of the tab.
        if _CrispAutoHideStringWidget is not None:
            pmgr.register_option(
                _CrispAutoHideStringOption, _CrispAutoHideStringWidget
            )
        if _CrispAutoHideEnumWidget is not None:
            pmgr.register_option(
                _CrispAutoHideEnumOption, _CrispAutoHideEnumWidget
            )

        # A dropdown and a spin button of the dialog state their value
        # through a deliberate click or a keystroke, never through the
        # wheel of a pointer that passes over them while the reader
        # scrolls a tab.
        if _CrispGuiEnumeratedListOption is not None:
            pmgr.register_option(
                EnumeratedListOption, _CrispGuiEnumeratedListOption
            )
        if _CrispGuiNumberOption is not None:
            pmgr.register_option(NumberOption, _CrispGuiNumberOption)
        if _CrispGuiPersonOption is not None:
            pmgr.register_option(_CrispPersonOption, _CrispGuiPersonOption)

    def _crisp_configure_inherited_options(self, menu):
        """
        States the purpose of the inherited NarrativeWeb options of the
        report, keeps the Filter Person available while the relationship
        card or the footer credit needs the person, and returns the
        Include heatmap pages option that the Place Map tab follows.
        """
        usecal_opt = menu.get_option_by_name("usecal")
        heatmaps_opt = self._crisp_sync_heatmap_options(menu)
        self._crisp_state_option_help(menu)
        self._crisp_state_language_options(menu)
        self._crisp_state_record_options(menu)
        self._crisp_state_maiden_name_options(menu)
        pid_opt = menu.get_option_by_name("pid")
        if pid_opt is not None:
            pid_opt.__class__ = _CrispPersonOption
        self._crisp_add_footer_credit_option(menu)
        self._crisp_state_filter_options(menu)
        self._crisp_wire_filter_person_options(menu)
        self._crisp_clear_page_note_options()
        self._crisp_force_reference_sort()
        self._crisp_force_linkhome_off()

        # The calendar inclusion toggle states its purpose, and the
        # birthday surname states how married women read on its entries.
        if usecal_opt is not None:
            usecal_opt.set_label(_("Include calendar pages"))
            usecal_opt.set_help(
                _(
                    "Generate a calendar section showing family "
                    "birthdays, wedding anniversaries, and memorial "
                    "dates across the year."
                )
            )

        # The CMS inclusion controls keep the upstream behaviour, and the
        # defaults name the site of this report.
        target_opt = menu.get_option_by_name("target")
        if target_opt is not None:
            target_val = target_opt.get_value()
            if isinstance(target_val, str) and target_val.endswith("_NAVWEB"):
                target_opt.set_value(target_val[:-7] + "_crispweb")

        cmsuri_opt = menu.get_option_by_name("cmsuri")
        if cmsuri_opt is not None:
            cmsuri_opt.set_label(_("CMS website URI"))
            cmsuri_opt.set_help(
                _(
                    "URI prefix where the site is hosted inside a content "
                    "management system (default /crispweb)."
                )
            )
            cmsuri_val = cmsuri_opt.get_value()
            if isinstance(cmsuri_val, str) and cmsuri_val.endswith(
                ("/NAVWEB", "\\NAVWEB")
            ):
                cmsuri_opt.set_value(cmsuri_val[:-6] + "crispweb")
        return heatmaps_opt

    def _crisp_sync_heatmap_options(self, menu):
        """
        Follows the HeatMap sub-options with the Include heatmap pages
        toggle and returns that toggle.
        """
        heatmaps_opt = menu.get_option_by_name("heatmaps")
        if heatmaps_opt is None:
            return None

        def sync_heatmap_options():
            enabled = bool(heatmaps_opt.get_value())
            for sub_name in (
                "radius",
                "blur",
                "start_zoom",
                "selected_evts",
                "selected_surnames",
                "selected_tags",
            ):
                sub_opt = menu.get_option_by_name(sub_name)
                if sub_opt is not None:
                    sub_opt.set_available(enabled)

        heatmaps_opt.connect("value-changed", sync_heatmap_options)
        sync_heatmap_options()
        return heatmaps_opt

    def _crisp_state_option_help(self, menu):
        """
        States a clearer purpose on the inherited NarrativeWeb options
        that the report keeps.
        """
        help_texts = {
            "multitrans": _(
                "Whether to display the website in multiple languages.\n"
                "See the Translations tab to add new languages to the "
                "default one defined in the next field."
            ),
            "showpartner": _(
                "Include Partner lines beneath each person on Surname "
                "detail pages."
            ),
            "showparents": _(
                "Include Parents lines beneath each person on Surname "
                "detail pages."
            ),
        }
        for opt_name, help_text in help_texts.items():
            opt = menu.get_option_by_name(opt_name)
            if opt is not None:
                opt.set_help(help_text)

    def _crisp_state_language_options(self, menu):
        """
        States the British English entry apart from the American one, so
        the translation pickers name the two English locales apart.
        """
        for opt_name in (
            "trans",
            "lang2",
            "lang3",
            "lang4",
            "lang5",
            "lang6",
        ):
            opt = menu.get_option_by_name(opt_name)
            if opt is None:
                continue
            items = []
            for value, label in opt.get_items():
                if value == "en_GB":
                    label = label + " (UK)"
                items.append((value, label))
            opt.set_items(items)

    def _crisp_add_footer_credit_option(self, menu):
        """
        Adds the footer credit option to the Report Options tab, directly
        after the relationship switch, so the footer line of the site
        sits beside the options that state its scope.
        """
        footer_credit = BooleanOption(
            _("Add a footer line stating the site's scope"), False
        )
        footer_credit.set_help(
            _(
                "Adds one line at the end of every page footer stating "
                "the scope of the site as the Filter choice states it. "
                "The line links the Filter Person for the built-in person "
                "filters and states a custom filter by name. The line is "
                "left off when a person filter's Filter Person is not "
                "part of the site."
            )
        )
        menu.add_option(_("Report Options"), "footer_credit", footer_credit)
        _crisp_relocate_menu_option(
            menu, "footer_credit", _("Report Options"), after="relation"
        )

    def _crisp_state_record_options(self, menu):
        """
        States the label and the help text of the options that state a
        relationship to the Filter Person and the Filter Person itself.
        """
        option_texts = {
            "relation": (
                _("Show each person's relationship to the Filter Person"),
                _(
                    "Adds a card on each person page saying how that "
                    "person is related to the Filter Person. The card "
                    "is left off when the Filter Person is hidden by "
                    "the living or privacy settings."
                ),
            ),
            "pid": (
                _("Filter Person"),
                _(
                    "The person the report centres on. The filters "
                    "under Filter are built around this person, and "
                    "the relationship card and footer line name this "
                    "person. Click the button to choose another "
                    "person; the picker lists everyone in the tree, "
                    "and typing a name in the search box narrows the "
                    "list."
                ),
            ),
        }
        for opt_name, (label, help_text) in option_texts.items():
            opt = menu.get_option_by_name(opt_name)
            if opt is not None:
                opt.set_label(label)
                opt.set_help(help_text)

    def _crisp_state_filter_options(self, menu):
        """
        Restates the five built-in Filter choices as the scope each one
        states, and leaves the custom filters unchanged. The Filter
        Person's name stays as the suffix of the four person filters.
        The restatement follows the inherited filter update, so every
        change of the Filter Person states the labels afresh.
        """
        filter_opt = menu.get_option_by_name("filter")
        pid_opt = menu.get_option_by_name("pid")
        if filter_opt is None:
            return
        filter_opt.set_help(
            _(
                "Select the filter that restricts the people who appear "
                "on the site. Every built-in choice is built around the "
                "Filter Person. The tree depth on the Crisp Trees and "
                "Records tab shapes only the text tree on person pages, "
                "not the people included by the filter."
            )
        )
        targets = (
            _("Shows the entire database"),
            _("Shows descendants of %s"),
            _("Shows descendants of %s and their spouses"),
            _("Shows ancestors of %s"),
            _("Shows people sharing an ancestor with %s"),
        )

        def restate_filter_items():
            name = None
            if pid_opt is not None:
                pid = pid_opt.get_value()
                if pid:
                    person = self._crisp_db.get_person_from_gramps_id(pid)
                    if person is not None:
                        name = _nd.display(person)
            rebuilt = []
            for index, (value, label) in enumerate(
                filter_opt.get_items()
            ):
                if index == 0:
                    label = targets[0]
                elif name and 1 <= index < len(targets):
                    label = targets[index] % name
                rebuilt.append((value, label))
            filter_opt.set_items(rebuilt)

        if pid_opt is not None:
            pid_opt.connect("value-changed", restate_filter_items)
        restate_filter_items()

    def _crisp_wire_filter_person_options(self, menu):
        """
        Follows the Filter Person option with the filter and with the
        relationship and footer credit options, so the person stays
        available while the filter or either card needs the person. The
        handler runs after the inherited filter handler, which disables
        the person for the entire database filter.
        """
        filter_opt = menu.get_option_by_name("filter")
        relation_opt = menu.get_option_by_name("relation")
        footer_credit_opt = menu.get_option_by_name("footer_credit")
        pid_opt = menu.get_option_by_name("pid")

        def sync_filter_person():
            if pid_opt is None:
                return
            enabled = bool(
                (relation_opt is not None and relation_opt.get_value())
                or (
                    footer_credit_opt is not None
                    and footer_credit_opt.get_value()
                )
            )
            if not enabled and filter_opt is not None:
                enabled = filter_opt.get_value() not in (None, "", 0)
            pid_opt.set_available(enabled)

        for option in (filter_opt, relation_opt, footer_credit_opt):
            if option is not None:
                option.connect("value-changed", sync_filter_person)
        sync_filter_person()

    def _crisp_state_maiden_name_options(self, menu):
        """
        States the two further styles of the birthday surname, so the
        calendar states the married surname of a wife beside her own
        surname.
        """
        maiden_opt = menu.get_option_by_name("maiden_name")
        if maiden_opt is None:
            return
        maiden_opt.set_label(_("Surname style for married women"))
        maiden_opt.set_help(
            _(
                "Select how married women are named on calendar "
                "entries. Using their own birth surname (default) "
                "ensures accuracy and consistency with the rest of "
                "the site."
            )
        )
        maiden_opt.add_item(
            "spouse_first_nee",
            _(
                "Wives use married surname (n\u00e9e previous surname), "
                "from first family listed"
            ),
        )
        maiden_opt.add_item(
            "spouse_last_nee",
            _(
                "Wives use married surname (n\u00e9e previous surname), "
                "from last family listed"
            ),
        )

    def _crisp_add_appearance_options(self, menu, category):
        """
        States the Crisp Appearance tab of the dialog: the presentation
        palette, the portrait settings, the media gallery disclosure,
        the search indexing, and the handling of external links.
        """
        # Presentation
        #
        # The colour theme names the palette of the whole site and is the
        # setting changed most often, so it leads the tab.
        palette_opt = EnumeratedListOption(_("Color theme"), "slate")
        for key, label in _CRISP_PALETTE_LABELS.items():
            palette_opt.add_item(key, _(label))
        palette_opt.set_help(
            _(
                "Presentation palette of the site. Each theme restates the "
                "light, dark, and print ramps in the chosen color."
            )
        )
        menu.add_option(category, "palette", palette_opt)

        # Portraits and media
        #
        # The portrait size caps the width of a record portrait or lead
        # image on a wide screen. Mobile screens and print keep a compact
        # size of their own.
        portrait_size = EnumeratedListOption(_("Portrait size"), "240")
        portrait_size.add_item("240", _("Standard (240px)"))
        portrait_size.add_item("300", _("Medium (300px)"))
        portrait_size.add_item("360", _("Large (360px)"))
        portrait_size.set_help(
            _(
                "Maximum width of a portrait or lead image on desktop "
                "screens. Smaller image files are never stretched. "
                "Mobile screens and printed pages always stay compact."
            )
        )
        menu.add_option(category, "portrait_size", portrait_size)

        # The portrait attribute names the marker that selects the record
        # portrait or lead image on person, family, place, event, and
        # source pages.
        portrait_attr = StringOption(_("Portrait attribute"), "Portrait")
        portrait_attr.set_help(
            _(
                "Attribute name used to choose a record's portrait or "
                "lead image. Add this attribute (blank or set to yes) "
                "to the chosen image in the record's Gallery tab, or "
                "add it on the record with a media ID or handle. "
                "Without this marker, no portrait is shown unless the "
                "fallback option below is turned on."
            )
        )
        menu.add_option(category, "portrait_attr", portrait_attr)

        portrait_fallback = BooleanOption(
            _("Use first gallery image when no portrait is marked"), False
        )
        portrait_fallback.set_help(
            _(
                "When checked, a record with no Portrait marker uses the "
                "first public image in its gallery. Documents, missing "
                "files, and private items are skipped. Off by default."
            )
        )
        menu.add_option(category, "portrait_fallback", portrait_fallback)

        # Section disclosure options. An unchecked box states the section
        # closed under the band of its card, and a checked box states it open.
        open_media = BooleanOption(_("Show media gallery open"), False)
        open_media.set_help(
            _(
                "Display media gallery thumbnails open on record pages "
                "instead of closed under the band of its card."
            )
        )
        menu.add_option(category, "open_media", open_media)

        # Base media path override for this report run alone. The option
        # states no database preference, so the Family Tree setting is
        # unchanged after the run.
        media_base_path = DestinationOption(
            _("Base media path override"), ""
        )
        media_base_path.set_directory_entry(True)
        media_base_path.set_help(
            _(
                "Optional folder used instead of Edit > Preferences > "
                "Family Tree > Base media path for this report run. "
                "Relative media paths resolve against this folder without "
                "changing database preferences. Leave empty to use the "
                "Family Tree preference."
            )
        )
        menu.add_option(category, "media_base_path", media_base_path)

        # Search indexing
        #
        # The no-index toggle keeps a private site out of search results.
        no_index = BooleanOption(
            _("Ask search engines not to index this site"), False
        )
        no_index.set_help(
            _(
                "State a robots meta tag on every page that asks search "
                "engines to leave the site out of their results. A public "
                "site that should be found leaves this unticked."
            )
        )
        menu.add_option(category, "no_index", no_index)

        ext_links_new_tab = BooleanOption(
            _("Open external links in new tab"), False
        )
        ext_links_new_tab.set_help(
            _(
                "Open external http:// and https:// links in a new browser "
                "tab instead of the current tab. Off by default."
            )
        )
        menu.add_option(category, "ext_links_new_tab", ext_links_new_tab)

    def _crisp_add_ancestor_options(self, menu, category):
        """
        States the ancestor tree options of the site and follows their
        availability with the inclusion of the tree.
        """
        inc_ancestors = BooleanOption(
            _("Ancestor tree on person pages"), True
        )
        inc_ancestors.set_help(
            _(
                "Include the collapsible ancestor text tree on "
                "person pages."
            )
        )
        menu.add_option(category, "inc_ancestors", inc_ancestors)

        # Ancestor depth option (2 to 12 generations, default 4)
        anc_depth = NumberOption(
            _("Ancestor tree generations"),
            4,
            2,
            12,
            1
        )
        anc_depth.set_help(
            _(
                "Number of generations to display in the ancestor tree "
                "on person pages."
            )
        )
        menu.add_option(category, "anc_depth", anc_depth)

        open_ancestors = BooleanOption(_("Show ancestor tree open"), False)
        open_ancestors.set_help(
            _(
                "Display the ancestor tree open on person pages "
                "instead of closed under the band of its card."
            )
        )
        menu.add_option(category, "open_ancestors", open_ancestors)
        # The depth and disclosure options of a tree follow the inclusion
        # of that tree, and their tooltips state that dependency.
        anc_depth_opt = menu.get_option_by_name("anc_depth")
        open_ancestors_opt = menu.get_option_by_name("open_ancestors")
        ancestor_required = _(
            "Requires 'Ancestor tree on person pages' to be enabled."
        )

        def sync_ancestor_options():
            enabled = bool(inc_ancestors.get_value())
            if anc_depth_opt is not None:
                anc_depth_opt.set_available(enabled)
                if enabled:
                    anc_depth_opt.set_help(
                        _(
                            "Number of generations to display in the "
                            "ancestor tree on person pages."
                        )
                    )
                else:
                    anc_depth_opt.set_help(ancestor_required)
            if open_ancestors_opt is not None:
                open_ancestors_opt.set_available(enabled)
                if enabled:
                    open_ancestors_opt.set_help(
                        _(
                            "Display the ancestor tree open on "
                            "person pages instead of closed under "
                            "the band of its card."
                        )
                    )
                else:
                    open_ancestors_opt.set_help(ancestor_required)

        inc_ancestors.connect("value-changed", sync_ancestor_options)
        sync_ancestor_options()

    def _crisp_add_descendant_options(self, menu, category):
        """
        States the descendant tree options of the site and follows their
        availability with the inclusion of the tree.
        """
        inc_descendants = BooleanOption(
            _("Descendant tree on person pages"), True
        )
        inc_descendants.set_help(
            _(
                "Include the collapsible descendant text tree on "
                "person pages."
            )
        )
        menu.add_option(category, "inc_descendants", inc_descendants)

        # Descendant depth option (0 to 99 generations, default 0 for All)
        desc_depth = NumberOption(
            _("Descendant tree generations (0 for all)"),
            0,
            0,
            99,
            1
        )
        desc_depth.set_help(
            _(
                "Generations to display in the descendant tree on "
                "person pages. Set to 0 to show all."
            )
        )
        menu.add_option(category, "desc_depth", desc_depth)

        open_descendants = BooleanOption(
            _("Show descendant tree open"), False
        )
        open_descendants.set_help(
            _(
                "Display the descendant tree open on person pages "
                "instead of closed under the band of its card."
            )
        )
        menu.add_option(category, "open_descendants", open_descendants)
        desc_depth_opt = menu.get_option_by_name("desc_depth")
        open_descendants_opt = menu.get_option_by_name("open_descendants")
        descendant_required = _(
            "Requires 'Descendant tree on person pages' to be enabled."
        )

        def sync_descendant_options():
            enabled = bool(inc_descendants.get_value())
            if desc_depth_opt is not None:
                desc_depth_opt.set_available(enabled)
                if enabled:
                    desc_depth_opt.set_help(
                        _(
                            "Generations to display in the descendant "
                            "tree on person pages. Set to 0 to show all."
                        )
                    )
                else:
                    desc_depth_opt.set_help(descendant_required)
            if open_descendants_opt is not None:
                open_descendants_opt.set_available(enabled)
                if enabled:
                    open_descendants_opt.set_help(
                        _(
                            "Display the descendant tree open on "
                            "person pages instead of closed under "
                            "the band of its card."
                        )
                    )
                else:
                    open_descendants_opt.set_help(descendant_required)

        inc_descendants.connect("value-changed", sync_descendant_options)
        sync_descendant_options()

    def _crisp_add_tree_record_options(self, menu, category):
        """
        States the Crisp Trees and Records tab of the dialog: the text
        trees of person pages, the sources directory grouping, and the
        disclosure of source references.
        """
        # Trees
        #
        # The tree inclusion toggles state whether the collapsible text
        # trees appear on individual pages. The depth and disclosure
        # options of a tree follow the inclusion of that tree.
        self._crisp_add_ancestor_options(menu, category)
        self._crisp_add_descendant_options(menu, category)

        # Sources
        #
        # The sources directory groups by tag by default, and its
        # references may state open.
        group_sources_tag = BooleanOption(_("Group sources by tag"), True)
        group_sources_tag.set_help(
            _(
                "Group the sources directory by Gramps tags by default "
                "when sources carry tags, with a companion By title "
                "directory."
            )
        )
        menu.add_option(category, "group_sources_tag", group_sources_tag)

        open_sources = BooleanOption(_("Show source references open"), False)
        open_sources.set_help(
            _(
                "Display source references open on record pages instead "
                "of closed under the band of their card."
            )
        )
        menu.add_option(category, "open_sources", open_sources)

    def _crisp_add_dna_tag_options(self, menu, category):
        """
        States the Crisp DNA and Tags tab of the dialog: the tag directory
        and tag and event lists, and the DNA directory and thresholds.
        """
        # Tags and events
        #
        # The tag directory and the tag and event lists state which
        # records appear and how their types read.
        inc_tag_dir = BooleanOption(_("Include tag directory"), True)
        inc_tag_dir.set_help(
            _(
                "Generate a tag directory page listing the records of "
                "every tag, and link the tag of a record to it. Together "
                "with the Include tags option of the report, this states "
                "the tags of the site. A site without the directory "
                "states the tags of a record as plain text."
            )
        )
        menu.add_option(category, "inc_tag_dir", inc_tag_dir)

        # Tag hide option (comma separated tag names)
        tag_hide = StringOption(_("Hide tags"), "")
        tag_hide.set_help(
            _(
                "Comma-separated tag names to omit from record pages and "
                "from the tag directory, for example: To Do, Needs "
                "Verification"
            )
        )
        menu.add_option(category, "tag_hide", tag_hide)

        # Event type remap option (comma separated old=new pairs)
        event_remap = StringOption(_("Remap event types"), "")
        event_remap.set_help(
            _(
                "Comma-separated event type replacements (old=new), for "
                "example: LVG=Living, CENS=Census"
            )
        )
        menu.add_option(category, "event_remap", event_remap)

        # Event type hide option (comma separated event types)
        event_hide = StringOption(_("Hide event types"), "")
        event_hide.set_help(
            _(
                "Comma-separated event types to omit from event lists and "
                "directories, for example: LVG"
            )
        )
        menu.add_option(category, "event_hide", event_hide)

        # DNA
        #
        # The DNA directory states tested subjects and their matches, and
        # the thresholds tune which matches appear.
        inc_dna_dir = BooleanOption(_("Include DNA directory"), False)
        inc_dna_dir.set_help(
            _(
                "Generate a DNA directory page listing tested subjects and "
                "their associated DNA matches ordered by genetic closeness."
            )
        )
        menu.add_option(category, "inc_dna_dir", inc_dna_dir)

        open_dna = BooleanOption(_("Show DNA matches open"), False)
        open_dna.set_help(
            _(
                "Display DNA matches open on individual pages instead of "
                "closed under the band of their card."
            )
        )
        menu.add_option(category, "open_dna", open_dna)

        dna_cm_threshold = NumberOption(
            _("Minimum DNA match cM threshold"),
            40,
            0,
            4000,
            1,
        )
        dna_cm_threshold.set_help(
            _(
                "Minimum shared centimorgans (cM) to include in the DNA "
                "directory and cards (default 40, set to 0 for all). "
                "Matches below 20 cM are frequently distant noise. In "
                "endogamous or cousin-marriage populations (such as "
                "Ashkenazi Jewish, Romani, Acadian, or certain Middle "
                "Eastern and South Asian communities), multiple distant "
                "cousin lines accumulate into elevated total cM, so a "
                "threshold of 40 to 90 cM is recommended."
            )
        )
        menu.add_option(category, "dna_cm_threshold", dna_cm_threshold)

        dna_longest_threshold = NumberOption(
            _("Minimum DNA longest segment (cM)"),
            15,
            0,
            500,
            1,
        )
        dna_longest_threshold.set_help(
            _(
                "Minimum longest shared segment in centimorgans (cM) to "
                "include when segment length is recorded (default 15, "
                "set to 0 for all). Segments of 15 cM or more strongly "
                "indicate shared ancestry rather than identical-by-state "
                "noise or endogamy pile-up. Entries with no recorded "
                "segment length remain visible unless filtered by total "
                "cM."
            )
        )
        menu.add_option(
            category, "dna_longest_threshold", dna_longest_threshold
        )

        dna_all_rows = BooleanOption(_("Show every DNA comparison"), False)
        dna_all_rows.set_help(
            _(
                "Show one row for each testing service that matches a "
                "person, instead of their closest figure once with the "
                "services named."
            )
        )
        menu.add_option(category, "dna_all_rows", dna_all_rows)

        dna_hide_tags = BooleanOption(_("Hide DNA match tags"), False)
        dna_hide_tags.set_help(
            _(
                "Hide the visible Gramps tags of a DNA match from its "
                "row. A row states those tags by default."
            )
        )
        menu.add_option(category, "dna_hide_tags", dna_hide_tags)

    def _crisp_add_identity_options(self, menu, category):
        """
        States the Site Identity tab of the dialog: the site banner, the
        site badge, and the descriptions and border of both.
        """
        site_banner = DestinationOption(_("Site banner image"), "")
        site_banner.set_directory_entry(False)
        site_banner.set_help(
            _(
                "Optional wide horizontal banner image shown across the "
                "page header. Leave empty for no banner."
            )
        )
        menu.add_option(category, "site_banner", site_banner)

        site_banner_alt = StringOption(_("Banner description (alt text)"), "")
        site_banner_alt.set_help(
            _(
                "Optional accessible description of the banner image. "
                "Leave empty if the banner is purely decorative."
            )
        )
        menu.add_option(category, "site_banner_alt", site_banner_alt)

        site_badge = DestinationOption(_("Site badge image"), "")
        site_badge.set_directory_entry(False)
        site_badge.set_help(
            _(
                "Optional square badge or crest shown in the page header. "
                "A transparent background is allowed. Leave empty for no "
                "badge."
            )
        )
        menu.add_option(category, "site_badge", site_badge)

        site_badge_alt = StringOption(_("Badge description (alt text)"), "")
        site_badge_alt.set_help(
            _(
                "Optional accessible description of the badge image. "
                "Leave empty if it merely repeats the site name."
            )
        )
        menu.add_option(category, "site_badge_alt", site_badge_alt)

        site_badge_border = BooleanOption(
            _("Show border around site badge"), True
        )
        site_badge_border.set_help(
            _(
                "Draws a 1px hairline border around the site badge, "
                "matching the rest of the site. Untick this when the "
                "badge has a transparent background."
            )
        )
        menu.add_option(category, "site_badge_border", site_badge_border)

        footer_style = EnumeratedListOption(_("Footer line wording"), "shows")
        footer_style.add_item("shows", _("Shows ..."))
        footer_style.add_item("created", _("Created for ..."))
        footer_style.add_item("custom", _("Custom text"))
        footer_style.set_help(
            _(
                "States the wording of the optional footer line on every "
                "page. The line is switched on with 'Add a footer line "
                "stating the site's scope' on the Report Options tab."
            )
        )
        menu.add_option(category, "footer_style", footer_style)

        footer_text = StringOption(_("Custom footer text"), "")
        menu.add_option(category, "footer_text", footer_text)
        footer_text_required = _(
            "Requires 'Footer line wording' to be 'Custom text'."
        )

        def sync_footer_text():
            enabled = footer_style.get_value() == "custom"
            footer_text.set_available(enabled)
            if enabled:
                footer_text.set_help(
                    _(
                        "Text of the footer line when the footer wording "
                        "is Custom text. Shown as written, without a "
                        "link. Leave empty to use the Shows ... wording."
                    )
                )
            else:
                footer_text.set_help(footer_text_required)

        footer_style.connect("value-changed", sync_footer_text)
        sync_footer_text()

    def _crisp_add_contact_options(self, menu, category, proxy):
        """
        States the Contact tab of the dialog: the inclusion of the
        contact page, the source of its details, the details themselves,
        and the note and image of the page. The details that the
        Researcher tab of the Gramps preferences states keep their own
        switch, so a site states its contact details from the dialog
        alone by default.
        """
        entries = {}

        inc_contact = BooleanOption(_("Include contact page"), False)
        inc_contact.set_help(
            _(
                "Generate a Contact page and navigation entry from the "
                "details below. Off by default."
            )
        )
        menu.add_option(category, "inc_contact", inc_contact)
        entries["inc_contact"] = inc_contact

        use_researcher = BooleanOption(
            _("Use Gramps Researcher details"), False
        )
        use_researcher.set_help(
            _(
                "Use the name, address, and email recorded in Edit > "
                "Preferences > Researcher. When unticked, only the "
                "fields below are used."
            )
        )
        menu.add_option(category, "contact_use_researcher", use_researcher)
        entries["contact_use_researcher"] = use_researcher

        contact_name = StringOption(_("Contact name"), "")
        contact_name.set_help(
            _(
                "Name or organisation shown on the Contact page and in "
                "the site footer copyright notice. Leave empty to omit."
            )
        )
        menu.add_option(category, "contact_name", contact_name)
        entries["contact_name"] = contact_name

        contact_email = StringOption(_("Email"), "")
        contact_email.set_help(
            _(
                "Email address shown on the Contact page. Standard "
                "addresses become mailto links. On public sites, enter "
                "obfuscated text such as 'info at example dot com' to "
                "prevent automated harvesting."
            )
        )
        menu.add_option(category, "contact_email", contact_email)
        entries["contact_email"] = contact_email

        contact_phone = StringOption(_("Telephone"), "")
        contact_phone.set_help(
            _(
                "Telephone number shown on the Contact page. Leave empty "
                "to omit."
            )
        )
        menu.add_option(category, "contact_phone", contact_phone)
        entries["contact_phone"] = contact_phone

        contact_website = StringOption(_("Website"), "")
        contact_website.set_help(
            _(
                "Website address or text shown on the Contact page. "
                "Separate multiple entries with commas or semicolons."
            )
        )
        menu.add_option(category, "contact_website", contact_website)
        entries["contact_website"] = contact_website

        contact_social = StringOption(_("Social media"), "")
        contact_social.set_help(
            _(
                "Social media links or handles shown on the Contact page "
                "(for example Mastodon, GitHub, or BlueSky). Separate "
                "multiple entries with commas or semicolons."
            )
        )
        menu.add_option(category, "contact_social", contact_social)
        entries["contact_social"] = contact_social

        contact_addr = StringOption(_("Address"), "")
        contact_addr.set_help(
            _(
                "Street or postal address shown on the Contact page. "
                "Leave empty to omit."
            )
        )
        menu.add_option(category, "contact_addr", contact_addr)
        entries["contact_addr"] = contact_addr

        contact_city = StringOption(_("City"), "")
        contact_city.set_help(
            _(
                "City or town shown on the Contact page. Leave empty to "
                "omit."
            )
        )
        menu.add_option(category, "contact_city", contact_city)
        entries["contact_city"] = contact_city

        contact_state = StringOption(_("State / Province"), "")
        contact_state.set_help(
            _(
                "State, county, or province shown on the Contact page. "
                "Leave empty to omit."
            )
        )
        menu.add_option(category, "contact_state", contact_state)
        entries["contact_state"] = contact_state

        contact_postal = StringOption(_("Postal / ZIP code"), "")
        contact_postal.set_help(
            _(
                "Postal or ZIP code shown on the Contact page. Leave "
                "empty to omit."
            )
        )
        menu.add_option(category, "contact_postal", contact_postal)
        entries["contact_postal"] = contact_postal

        contact_country = StringOption(_("Country"), "")
        contact_country.set_help(
            _("Country shown on the Contact page. Leave empty to omit.")
        )
        menu.add_option(category, "contact_country", contact_country)
        entries["contact_country"] = contact_country

        contactnote = proxy.captured.get("contactnote")
        if contactnote is None:
            contactnote = NoteOption(_("Contact note"))
        contactnote.set_label(_("Contact note"))
        contactnote.set_help(
            _("Optional Gramps Note displayed on the Contact page.")
        )
        menu.add_option(category, "contactnote", contactnote)
        entries["contactnote"] = contactnote

        contactimg = proxy.captured.get("contactimg")
        if contactimg is None:
            contactimg = MediaOption(_("Contact image"))
        contactimg.set_label(_("Contact image"))
        contactimg.set_help(
            _("Optional Gramps Media image displayed on the Contact page.")
        )
        menu.add_option(category, "contactimg", contactimg)
        entries["contactimg"] = contactimg

        self._crisp_contact_entries = entries
        self._crisp_wire_contact_options(entries)

    def _crisp_wire_contact_options(self, entries):
        """
        Follows the availability of the Contact tab entries and connects
        the two switches that state it.
        """

        def sync_contact_options():
            self._crisp_sync_contact_availability()

        for name in ("inc_contact", "contact_use_researcher"):
            option = entries.get(name)
            if option is not None:
                option.connect("value-changed", sync_contact_options)
        self._crisp_sync_contact_availability()

    def _crisp_sync_contact_availability(self):
        """
        Follows the availability of the Contact tab entries. The entries
        of the page state a setting only while the page is included, the
        Researcher details replace the seven fields that state the same
        values while they are in use, and the saved custom values return
        once the Researcher details are switched off.
        """
        entries = self._crisp_contact_entries
        if not entries or self._crisp_contact_syncing:
            return
        included = bool(entries["inc_contact"].get_value())
        researcher = included and bool(
            entries["contact_use_researcher"].get_value()
        )
        self._crisp_contact_syncing = True
        try:
            entries["contact_use_researcher"].set_available(included)
            if not included:
                self._crisp_set_contact_fields(entries, False)
            elif researcher:
                if not self._crisp_contact_researcher_mode:
                    self._crisp_snapshot_custom_contact(entries)
                self._crisp_apply_researcher_contact(entries)
                self._crisp_set_contact_fields(entries, True)
                for field in _CRISP_CONTACT_RESEARCHER_FIELDS:
                    entries[field[0]].set_available(False)
                self._crisp_contact_researcher_mode = True
            else:
                if self._crisp_contact_researcher_mode:
                    self._crisp_restore_custom_contact(entries)
                self._crisp_set_contact_fields(entries, True)
                self._crisp_contact_researcher_mode = False
        finally:
            self._crisp_contact_syncing = False

    def _crisp_set_contact_fields(self, entries, available):
        """
        States the availability of the twelve fields and page records of
        the Contact tab below the Researcher switch.
        """
        for name in (
            "contact_name",
            "contact_email",
            "contact_phone",
            "contact_website",
            "contact_social",
            "contact_addr",
            "contact_city",
            "contact_state",
            "contact_postal",
            "contact_country",
            "contactnote",
            "contactimg",
        ):
            entries[name].set_available(available)

    def _crisp_snapshot_custom_contact(self, entries):
        """
        Saves the custom contact values of the tab, so that they return
        once the Researcher details are switched off.
        """
        self._crisp_custom_contact = {}
        for field in _CRISP_CONTACT_RESEARCHER_FIELDS:
            value = entries[field[0]].get_value()
            self._crisp_custom_contact[field[0]] = value

    def _crisp_apply_researcher_contact(self, entries):
        """
        States the Researcher details of the Gramps preferences in the
        seven fields that state the same values.
        """
        researcher = get_researcher()
        for option_name, attr in _CRISP_CONTACT_RESEARCHER_FIELDS:
            value = getattr(researcher, attr, "") or ""
            if attr == "name":
                value = value.replace(",,,", "")
            entries[option_name].set_value(value.strip())

    def _crisp_restore_custom_contact(self, entries):
        """
        States the saved custom contact values of the tab.
        """
        for field in _CRISP_CONTACT_RESEARCHER_FIELDS:
            value = self._crisp_custom_contact.get(field[0], "")
            entries[field[0]].set_value(value)

    def _crisp_add_place_map_options(self, menu, map_proxy, heatmaps_opt):
        """
        States the Place Map Options tab of the dialog.
        """
        # Place Map Options
        #
        # The map options state the map features that include a map, the
        # tile service that draws it, the key or template of that
        # service, the optional historical layer beneath the modern map,
        # and the external archives that a reader reaches from a
        # coordinate. The tab reads from the features that include a map
        # to the formatting of a coordinate, and a control that states no
        # setting of the current selection leaves the tab with its label
        # until it does.
        map_category = _("Place Map Options")
        map_entries = self._crisp_map_entries(map_proxy)
        self._crisp_style_map_services(map_entries)
        self._crisp_add_map_tile_fields(map_entries)
        self._crisp_add_map_archive_links(map_entries)
        self._crisp_emit_map_options(menu, map_category, map_entries)
        self._crisp_restore_map_tab(menu, map_proxy, map_category)
        self._crisp_wire_map_availability(map_entries, heatmaps_opt)

    def _crisp_map_entries(self, map_proxy):
        """
        Returns the map controls of the Place Map tab once the controls
        that state no setting of this report leave the tab.
        """
        map_entries = dict(map_proxy.entries)

        # A Place Map entry that states no setting of this report leaves
        # the dialog in the same way as the pruned menu options.
        for name in list(map_entries):
            if name in _CRISP_PRUNED_OPTIONS:
                del map_entries[name]
        return map_entries

    def _crisp_style_map_services(self, map_entries):
        """
        States the label, the help text, and the entries of the map
        service controls of the tab.
        """
        mapservice = map_entries.get("mapservice")
        if mapservice is not None:
            mapservice.set_label(_("Map service"))
            mapservice.set_help(
                _(
                    "Choose the map service that draws the place and "
                    "family maps of the site. Tick Include place map "
                    "pages, Include family map pages, or Include "
                    "heatmap pages first, since the service states the "
                    "maps of those pages alone."
                )
            )
            mapservice.clear()
            for value, label in (
                ("OpenStreetMap", _("OpenStreetMap (modern, free)")),
                (
                    "OpenTopoMap",
                    _("OpenTopoMap (topographic contours, free)"),
                ),
                (
                    "StamenMap",
                    _("Stadia Maps (Stamen and Alidade styles)"),
                ),
                ("Google", _("Google Maps (API key required)")),
                ("Custom", _("Custom Map URL (XYZ tiles)")),
            ):
                mapservice.add_item(value, label)

        stamenopts = map_entries.get("stamenopts")
        if stamenopts is not None:
            stamenopts = _crisp_rebuild_enum_option(stamenopts)
            map_entries["stamenopts"] = stamenopts
            stamenopts.set_label(_("Stadia map style"))
            stamenopts.set_help(
                _("Choose the Stadia Maps style of the modern map.")
            )
            stamenopts.clear()
            for value, label in (
                ("toner", _("Toner")),
                ("terrain", _("Terrain")),
                ("watercolor", _("Watercolor")),
                ("alidade_smooth", _("Alidade Smooth")),
            ):
                stamenopts.add_item(value, label)

        stamenmapkey = map_entries.get("stamenmapkey")
        if stamenmapkey is not None:
            stamenmapkey = _crisp_rebuild_string_option(stamenmapkey)
            map_entries["stamenmapkey"] = stamenmapkey
            stamenmapkey.set_label(_("Stadia Maps API key"))
            stamenmapkey.set_help(
                _(
                    "The API key of your Stadia Maps account. Stadia "
                    "Maps may authorise the request by key or by the "
                    "domain of the site, so a key is optional when the "
                    "domain is listed in your Stadia dashboard. Restrict "
                    "the key to your site domain before you upload the "
                    "site. Create an account at "
                    "https://client.stadiamaps.com/signup/"
                )
            )

        googleopts = map_entries.get("googleopts")
        if googleopts is not None:
            googleopts = _crisp_rebuild_enum_option(googleopts)
            map_entries["googleopts"] = googleopts
            googleopts.set_help(
                _(
                    "Select the Google Maps style of the family map: "
                    "Family Links draws the family of the subject as "
                    "linked markers, Drop places one marker on the "
                    "map, and Markers labels every place."
                )
            )

        googlemapkey = map_entries.get("googlemapkey")
        if googlemapkey is not None:
            googlemapkey = _crisp_rebuild_string_option(googlemapkey)
            map_entries["googlemapkey"] = googlemapkey
            googlemapkey.set_help(
                _(
                    "The API key used for the Google maps. This key is "
                    "mandatory and must be valid. Create a key at "
                    "https://developers.google.com/maps/documentation/"
                    "javascript/get-api-key"
                )
            )

    def _crisp_add_map_tile_fields(self, map_entries):
        """
        States the tile templates, the historical layer controls, and
        the attribution fields of the map.
        """
        custom_map_url = _CrispAutoHideStringOption(_("Custom map URL"), "")
        custom_map_url.set_help(
            _(
                "The XYZ tile template of a custom map service, stating "
                "{z}, {x}, and {y} for the tile coordinates, for example "
                "https://tiles.example.com/{z}/{x}/{y}.png"
            )
        )
        map_entries["custom_map_url"] = custom_map_url

        custom_map_attr = _CrispAutoHideStringOption(
            _("Custom map attribution"), ""
        )
        custom_map_attr.set_help(
            _("The attribution line that a custom map service requires.")
        )
        map_entries["custom_map_attr"] = custom_map_attr

        custom_map_key = _CrispAutoHideStringOption(
            _("Custom map API key"), ""
        )
        custom_map_key.set_help(
            _(
                "An optional API key for a custom map service. The URL "
                "may state {key}, or the key appends to the request."
            )
        )
        map_entries["custom_map_key"] = custom_map_key

        hist_layer = EnumeratedListOption(
            _("Historical map layer"), "none"
        )
        for value, label in (
            ("none", _("None (modern map only)")),
            (
                "nls_os_6in",
                _("UK Ordnance Survey 6-inch, 1888-1913 (MapTiler key)"),
            ),
            (
                "nls_os_1in_1919",
                _("UK Ordnance Survey 1-inch, 1919-1947 (MapTiler key)"),
            ),
            (
                "nls_os_1in_1885",
                _("UK Ordnance Survey 1-inch, 1885-1900 (MapTiler key)"),
            ),
            (
                "nls_london_1893",
                _("UK London 5-foot, 1893-1896 (MapTiler key)"),
            ),
            ("custom", _("Custom Historical Map URL (XYZ tiles)")),
        ):
            hist_layer.add_item(value, label)
        hist_layer.set_help(
            _(
                "Add a historical map beneath the modern map of the "
                "site, so a reader switches between the two. Tick a map "
                "feature above and choose a service other than Google "
                "Maps first."
            )
        )
        map_entries["hist_layer"] = hist_layer

        hist_map_key = _CrispAutoHideStringOption(
            _("Historical map API key"), ""
        )
        hist_map_key.set_help(
            _(
                "The MapTiler API key of a historical MapTiler layer. "
                "Restrict the key to your site domain before you upload."
            )
        )
        map_entries["hist_map_key"] = hist_map_key

        hist_custom_url = _CrispAutoHideStringOption(
            _("Custom historical map URL"), ""
        )
        hist_custom_url.set_help(
            _(
                "The XYZ tile template of a custom historical map, "
                "stating {z}, {x}, and {y}."
            )
        )
        map_entries["hist_custom_url"] = hist_custom_url

        hist_custom_attr = _CrispAutoHideStringOption(
            _("Custom historical attribution"), ""
        )
        hist_custom_attr.set_help(
            _(
                "The attribution line that a custom historical map "
                "service requires."
            )
        )
        map_entries["hist_custom_attr"] = hist_custom_attr

        hist_default_view = _CrispAutoHideEnumOption(
            _("Default map view"), "modern"
        )
        hist_default_view.add_item("modern", _("Modern map first"))
        hist_default_view.add_item("historical", _("Historical map first"))
        hist_default_view.set_help(
            _("The layer that a map states when a reader opens it.")
        )
        map_entries["hist_default_view"] = hist_default_view

    def _crisp_add_map_archive_links(self, map_entries):
        """
        States the external archive links, the coordinate fallback, and
        the coordinate format of the map.
        """
        ext_map_nls = BooleanOption(
            _("Show National Library of Scotland links (UK & Ireland)"),
            False,
        )
        ext_map_nls.set_help(
            _(
                "Add a National Library of Scotland link to the "
                "historical maps of a place in the United Kingdom and "
                "Ireland."
            )
        )
        map_entries["ext_map_nls"] = ext_map_nls

        ext_map_susudata = BooleanOption(
            _(
                "Show Susudata historical links (pre-war Germany & "
                "Ostpreussen)"
            ),
            False,
        )
        ext_map_susudata.set_help(
            _(
                "Add a Susudata link to the historical maps of a place "
                "in pre-war Germany and East Prussia."
            )
        )
        map_entries["ext_map_susudata"] = ext_map_susudata

        ext_map_ohm = BooleanOption(
            _("Show OpenHistoricalMap links (worldwide)"), False
        )
        ext_map_ohm.set_help(
            _(
                "Add an OpenHistoricalMap link to the historical maps "
                "of every place."
            )
        )
        map_entries["ext_map_ohm"] = ext_map_ohm

        coord_fallback = BooleanOption(
            _(
                "Fall back to enclosing place coordinates when missing"
            ),
            False,
        )
        coord_fallback.set_help(
            _(
                "Draw a place on the map at the coordinates of the "
                "enclosing place that states them when the place "
                "states no coordinates of its own."
            )
        )
        map_entries["coord_fallback"] = coord_fallback

        # The coordinate format states the generated pages alone, so its
        # label keeps it clear of the coordinates of a record.
        coord_format = map_entries.get("coord_format")
        if coord_format is not None:
            coord_format.set_label(_("Coordinate display format"))
            coord_format.set_help(
                _(
                    "How coordinates are formatted on generated web "
                    "pages. Does not affect pasting decimal coordinates "
                    "into Gramps."
                )
            )

    def _crisp_emit_map_options(self, menu, map_category, map_entries):
        """
        States the controls of the Place Map tab in the reading order of
        the tab.
        """
        # The tab reads from the features that include a map to the
        # formatting of a coordinate, so its entries state that order
        # here. An entry that a later release adds follows at the end
        # rather than dropping out of the dialog.
        map_order = (
            "placemappages",
            "familymappages",
            "mapservice",
            "stamenopts",
            "stamenmapkey",
            "googleopts",
            "googlemapkey",
            "custom_map_url",
            "custom_map_attr",
            "custom_map_key",
            "hist_layer",
            "hist_custom_url",
            "hist_custom_attr",
            "hist_map_key",
            "hist_default_view",
            "ext_map_nls",
            "ext_map_susudata",
            "ext_map_ohm",
            "coord_fallback",
            "coord_format",
        )
        emitted = set()
        for name in map_order:
            option = map_entries.get(name)
            if option is None or name in emitted:
                continue
            menu.add_option(map_category, name, option)
            emitted.add(name)
        for name, option in map_entries.items():
            if name in emitted:
                continue
            menu.add_option(map_category, name, option)
            emitted.add(name)

    def _crisp_restore_map_tab(self, menu, map_proxy, map_category):
        """
        Keeps the place that the base report states for the Place Map
        tab, so the dialog reads in the order of the rest of its tabs.
        """
        categories = menu.get_categories()
        if map_proxy.slot is not None and map_category in categories:
            categories.remove(map_category)
            categories.insert(map_proxy.slot, map_category)

    def _crisp_wire_map_availability(self, map_entries, heatmaps_opt):
        """
        Follows the availability of every map control of the tab and
        connects the controls that state it.
        """

        def sync_map_options():
            self._crisp_sync_map_availability(map_entries, heatmaps_opt)

        watched = [
            heatmaps_opt,
            map_entries.get("mapservice"),
            map_entries.get("placemappages"),
            map_entries.get("familymappages"),
            map_entries.get("hist_layer"),
        ]
        for option in watched:
            if option is not None:
                option.connect("value-changed", sync_map_options)
        sync_map_options()

    def _crisp_sync_map_availability(self, map_entries, heatmaps_opt):
        """
        Follows the availability of every map control of the tab. A
        control of a feature that the report leaves out, or of a service
        that the map does not use, states no setting of the site and
        leaves the tab until it does.
        """
        active = self._crisp_map_active(map_entries, heatmaps_opt)
        mapservice = map_entries.get("mapservice")
        service = mapservice.get_value() if mapservice is not None else ""
        hist_layer = map_entries.get("hist_layer")
        layer = hist_layer.get_value() if hist_layer is not None else "none"
        self._crisp_sync_map_services(map_entries, active, service)
        self._crisp_sync_map_layers(map_entries, active, service, layer)

    def _crisp_map_active(self, map_entries, heatmaps_opt):
        """
        Returns whether any feature of the report states a map.
        """
        for name in ("placemappages", "familymappages"):
            option = map_entries.get(name)
            if option is not None and option.get_value():
                return True
        return bool(heatmaps_opt and heatmaps_opt.get_value())

    def _crisp_sync_map_services(self, map_entries, active, service):
        """
        Follows the availability of the controls that state the map
        service of the tab.
        """
        mapservice = map_entries.get("mapservice")
        if mapservice is not None:
            mapservice.set_available(active)
        custom = active and service == "Custom"
        for name in (
            "custom_map_url",
            "custom_map_attr",
            "custom_map_key",
        ):
            option = map_entries.get(name)
            if option is not None:
                option.set_available(custom)
        stamen = active and service == "StamenMap"
        for name in ("stamenopts", "stamenmapkey"):
            option = map_entries.get(name)
            if option is not None:
                option.set_available(stamen)
        google = active and service == "Google"
        for name in ("googleopts", "googlemapkey"):
            option = map_entries.get(name)
            if option is not None:
                option.set_available(google)

    def _crisp_sync_map_layers(self, map_entries, active, service, layer):
        """
        Follows the availability of the historical layer controls of the
        tab.
        """
        available = active and service != "Google"
        custom = available and layer == "custom"
        layered = available and layer != "none"
        for name, wanted in (
            ("hist_layer", available),
            ("hist_map_key", layered),
            ("hist_custom_url", custom),
            ("hist_custom_attr", custom),
            ("hist_default_view", layered),
        ):
            option = map_entries.get(name)
            if option is not None:
                option.set_available(wanted)

    def _crisp_promote_tabs(self, menu):
        """
        Places the Crisp Appearance, Crisp Trees and Records, Crisp DNA
        and Tags, Site Identity, and Contact tabs after the Report
        Options tab, so the dialog opens on the settings of the report
        before the further tabs of the base report.
        """
        categories = menu.get_categories()
        report_label = _("Report Options")
        promoted = [
            name
            for name in (
                _("Crisp Appearance"),
                _("Crisp Trees and Records"),
                _("Crisp DNA and Tags"),
                _("Site Identity"),
                _("Contact"),
            )
            if name in categories
        ]
        for name in promoted:
            categories.remove(name)
        if report_label in categories:
            start = categories.index(report_label) + 1
        else:
            start = 0
        categories[start:start] = promoted


# =========================================================================
#
# CrispWeb report. The report dispatches every page of the site to its
# CrispWeb renderer by construction, so the generation of a site resolves
# its page classes from the report alone and no module of the upstream
# report is modified.
#
# =========================================================================


def _crisp_archive_member(name):
    """
    Returns the member name of one file inside the archive of the site.
    The separators normalize to the forward slash of the archive, and the
    name loses a leading separator, a drive prefix, and every parent
    reference, so a member never names a path outside the archive and a
    reader on any system extracts the folders of the site.
    """
    parts = []
    for part in str(name or "").replace("\\", "/").split("/"):
        if not part or part == "." or part == "..":
            continue
        if not parts and part[1:2] == ":" and part[:1].isalpha():
            continue
        parts.append(part)
    return "/".join(parts)


class _CrispMediaPathDbProxy:
    """
    The database view of the report with the base media path of one
    report run resolved against an override folder. The view states the
    override for every media path lookup and reaches the database of the
    report unchanged for every other call, so neither the database nor
    the Family Tree preference is written.
    """

    def __init__(self, database, mediapath):
        self._db = database
        self._mediapath = mediapath

    def get_mediapath(self):
        """
        Returns the base media path of the override for this run.
        """
        return self._mediapath

    def __getattr__(self, name):
        """
        Returns the attribute of the database of the report for every
        name that this view does not state itself.
        """
        return getattr(self._db, name)


class CrispWebReport(NavWebReport):
    """
    Web report generating the site from the CrispWeb page renderers. The
    report states the stylesheet of the site and constructs every page
    class of the site itself, so the pages of the site resolve their
    presentation by inheritance and no module of the upstream report is
    modified.
    """

    def __init__(self, database, options, user):
        """
        Prepares the report. The upstream report wraps the database of the
        report in the privacy and living filters and then in its cache, so
        one proxy chain states every record of the site. The report names
        that chain as its proxy database, in step with the pages, so the
        DNA scan and the parent resolution of a kit read the same records
        that every page states.
        """
        # The database of the tree before the privacy and living
        # filters wrap it, so a test can ask which record references a
        # media without publishing that record.
        self.crisp_tree_db = database
        NavWebReport.__init__(self, database, options, user)
        self._crisp_apply_media_base_override()
        self.r_db = self.database
        self.inc_contact = bool(
            self.options.get("inc_contact", False)
        ) and self._crisp_has_contact_content()
        self.use_contact = self.inc_contact
        self._crisp_place_warnings = []
        self._crisp_place_warning_set = set()
        self._crisp_site_banner = None
        self._crisp_site_badge = None

    def pgrs_title(self, the_lang):
        """
        Returns the title of the progress dialog for the report in the
        given language, naming the site report and the language when the
        report states one.
        """
        if the_lang:
            languages = glocale.get_language_dict()
            lang = "???"
            for language in languages:
                if languages[language] == the_lang:
                    lang = language
                    break
            return _("Crisp Website Report for the %s language") % lang
        return _("Crisp Website Report")

    def _crisp_has_contact_content(self):
        """
        Returns whether the Contact tab states a value for the contact
        page, so a site whose contact fields are all empty states no
        contact page and no navigation entry.
        """
        for name in (
            "contact_phone",
            "contact_website",
            "contact_social",
            "contactnote",
            "contactimg",
        ):
            if (self.options.get(name) or "").strip():
                return True
        if self.options.get("contact_use_researcher", False):
            researcher = get_researcher()
            for attr in (
                "name",
                "email",
                "addr",
                "locality",
                "city",
                "state",
                "postal",
                "country",
            ):
                value = getattr(researcher, attr, "") or ""
                if attr == "name":
                    value = value.replace(",,,", "")
                if value.strip():
                    return True
            return False
        for name in (
            "contact_name",
            "contact_email",
            "contact_addr",
            "contact_city",
            "contact_state",
            "contact_postal",
            "contact_country",
        ):
            if (self.options.get(name) or "").strip():
                return True
        return False

    def _crisp_apply_media_base_override(self):
        """
        Wraps the database of the report so a base media path override
        resolves the relative media paths of the run against another
        folder. An empty override leaves the database untouched, so the
        report reads the Family Tree preference, and no call writes the
        path back to the database or the preferences.
        """
        raw = (self.options.get("media_base_path", "") or "").strip()
        if not raw:
            return
        expanded = os.path.expanduser(raw)
        resolved = expand_media_path(expanded, self.database)
        if not os.path.isdir(resolved):
            self.user.warn(
                _("CrispWeb"),
                _(
                    "The base media path override %s does not exist or is "
                    "not a directory."
                )
                % raw,
            )
        self.database = _CrispMediaPathDbProxy(self.database, expanded)
        if getattr(self, "_db", None) is not None:
            self._db = self.database
        self.r_db = self.database

    def create_file(self, fname, subdir=None, ext=None):
        """
        Opens one page of the site and records the name of the page. A
        site that resolves to an archive states the member name of the
        page as a relative archive path, so no page names a parent
        reference, an absolute path, or a drive prefix.
        """
        result = NavWebReport.create_file(self, fname, subdir, ext)
        if self.archive and self.cur_fname:
            self.cur_fname = _crisp_archive_member(self.cur_fname)
        return result

    def copy_file(self, from_fname, to_fname, to_dir="", clobber=False):
        """
        Copies one file of the site to its destination. A site that
        resolves to an archive states the member name of the file as a
        relative archive path, so no copied file names a parent
        reference, an absolute path, or a drive prefix.
        """
        if self.archive:
            to_fname = _crisp_archive_member(os.path.join(to_dir, to_fname))
            to_dir = ""
        return NavWebReport.copy_file(
            self, from_fname, to_fname, to_dir, clobber
        )

    def get_person_name(self, person):
        """
        Returns the display name of a record under the name format of
        the report. A record that the living filter redacts states the
        translated Living label rather than the placeholder of Gramps.
        """
        if person is None:
            return ""
        if getattr(self, "the_lang", None):
            self.rlocale = self.set_locale(self.the_lang)
            self._ = _crisp_get_translator(self.rlocale).sgettext
            living = _crisp_living_display_name(
                person.get_primary_name(), self.options, self._
            )
            if living is not None:
                return living
        return super().get_person_name(person)

    def get_family_name(self, family):
        """
        Returns the name of a union as the names of its partners joined by
        the conjunction of the locale: two recorded partners state both
        names, a union of one recorded partner states that name alone, and
        a union without a partner states no name. The family page, the
        roster row, and the citation back-reference of a union state the
        same label.
        """
        self.rlocale = self.set_locale(self.the_lang)
        self._ = _crisp_get_translator(self.rlocale).sgettext
        if isinstance(family, Family):
            husband_handle = family.get_father_handle()
            spouse_handle = family.get_mother_handle()
        else:
            husband_handle = spouse_handle = None

        if husband_handle:
            husband = self._db.get_person_from_handle(husband_handle)
        else:
            husband = None
        if spouse_handle:
            spouse = self._db.get_person_from_handle(spouse_handle)
        else:
            spouse = None

        if husband and spouse:
            return self._("%(husband)s and %(spouse)s") % {
                "husband": self.get_person_name(husband),
                "spouse": self.get_person_name(spouse),
            }
        if husband:
            return self.get_person_name(husband)
        if spouse:
            return self.get_person_name(spouse)
        return ""

    def _crisp_resolve_brand_asset(self, path_opt, alt_opt, used_names):
        """
        Resolves one header brand image from its option. Returns a tuple
        of the source path, the destination file name, and the alt text,
        or None when the option states no image or names a missing or
        unsupported file. A distinct file keeps its exact original name,
        and only a name already taken by another brand image gains a
        prefix, so both files keep a name of their own.
        """
        raw = (self.options.get(path_opt, "") or "").strip()
        if not raw:
            return None
        path = os.path.expanduser(raw)
        ext = os.path.splitext(path)[1].lower()
        if not os.path.isfile(path) or ext not in _CRISP_BRAND_IMAGE_EXTS:
            self.user.warn(
                _("CrispWeb"),
                _("The header image %s is missing or not a supported "
                  "format, so the site states no such image.") % raw,
            )
            return None
        fname = os.path.basename(path)
        if fname.casefold() in used_names:
            fname = "badge-" + fname
        used_names.add(fname.casefold())
        alt = (self.options.get(alt_opt, "") or "").strip()
        return (path, fname, alt)

    def note_place_warning(self, message):
        """
        Records one plain statement about a place label that the site
        could not resolve without guessing. Repeated statements state
        once, so a warning that several pages reach reads once in the
        log of the report.
        """
        message = (message or "").strip()
        if not message or message in self._crisp_place_warning_set:
            return
        self._crisp_place_warning_set.add(message)
        self._crisp_place_warnings.append(message)

    def _crisp_copy_text(self, content, fname, folder="", clobber=True):
        """
        Writes text content once to a temporary file and passes that file
        to the copy seam of the report, so a generated file of the site
        reaches its destination through one path and the temporary
        directory states no leftover.
        """
        with tempfile.TemporaryDirectory() as dirname:
            path = os.path.join(dirname, fname)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            self.copy_file(path, fname, folder, clobber)

    def write_place_warnings(self):
        """
        Writes the place warnings of the report beneath the root of the
        site as one UTF-8 text file. A report whose place labels all
        resolve writes no file.
        """
        warnings = getattr(self, "_crisp_place_warnings", [])
        if not warnings:
            if not self.archive:
                stale = os.path.join(
                    self.html_dir, CRISP_PLACE_WARNING_NAME
                )
                if os.path.isfile(stale):
                    os.unlink(stale)
            return

        lines = [_("Place warnings"), ""]
        for message in warnings:
            lines.append(message)
        self._crisp_copy_text(
            "\n".join(lines) + "\n", CRISP_PLACE_WARNING_NAME
        )

    def write_css(self):
        """
        Writes the stylesheet of the site once beneath the css folder of
        the destination, so every page states the address of one file
        that the browser reads once and holds across the site. A site
        that resolves to an archive receives the sheet through the copy
        seam of the report. A chosen theme restates the token ramps of
        the sheet in its palette, a chosen portrait size restates the
        desktop portrait caps, and the default presentation copies the
        sheet alone.
        """
        upstream = getattr(super(), "write_css", None)
        if upstream is not None:
            upstream()
        source = os.path.join(os.path.dirname(__file__), CRISP_CSS_NAME)
        palette_key = self.options.get("palette", "slate")
        portrait_size = self.options.get("portrait_size", "240")
        palette = _CRISP_PALETTES.get(palette_key)
        default_palette = palette is None or palette_key == "slate"
        if default_palette and portrait_size == "240":
            self.copy_file(source, CRISP_CSS_NAME, CRISP_CSS_FOLDER, True)
            return
        with open(source, encoding="utf-8") as handle:
            sheet = handle.read()
        if not default_palette:
            sheet = _crisp_theme_stylesheet(sheet, palette)
        sheet = _crisp_portrait_stylesheet(sheet, portrait_size)
        self._crisp_copy_text(
            sheet, CRISP_CSS_NAME, CRISP_CSS_FOLDER, True
        )

    def copy_narrated_files(self):
        """
        Copies the assets that the pages of the site state: the favorite
        icon of the site, the document image of a record without a
        thumbnail, the copyright icon of a Creative Commons license, the
        marker of a place or family map, the four media icons that stand
        beside a record whose preview the site cannot state, and the one
        script file of the site. The stylesheets, scripts, and theme
        graphics of the legacy report are omitted, so the site states the
        stylesheet and the script of its own.
        """
        images = [CSS["favicon2"]["filename"]]
        for image in CSS["All Images"]["images"]:
            if os.path.basename(image) == "blank.gif":
                continue
            images.append(image)
        if 0 < self.copyright <= len(_CC):
            images.append(CSS["Copyright"]["filename"])
        for source in images:
            dummy_folder, fname = os.path.split(source)
            self.copy_file(source, fname, "images")

        if self.placemappages or self.familymappages or self.inc_heatmaps:
            self.copy_file(CSS["marker"]["filename"], "marker.png", "images")

        for brand in (self._crisp_site_banner, self._crisp_site_badge):
            if brand is not None:
                self.copy_file(brand[0], brand[1], "images", True)

        self._crisp_copy_text(
            CRISP_JS_CONTENT, CRISP_JS_NAME, CRISP_JS_FOLDER, True
        )

        palette = _CRISP_PALETTES.get(
            self.options.get("palette", "slate"), _CRISP_PALETTES["slate"]
        )
        icons = (
            ("audio", "crisp-media-audio.svg"),
            ("video", "crisp-media-video.svg"),
            ("document", "crisp-media-document.svg"),
            ("missing", "crisp-media-missing.svg"),
        )
        for kind, fname in icons:
            self._crisp_copy_text(
                _crisp_media_icon_svg(kind, palette), fname, "images", True
            )

    def write_report(self):
        """
        Generates the site from the CrispWeb page renderers. The
        stylesheet of the site is written once before the pages are
        generated, and every directory, detail, overview, and calendar
        page of the site is constructed from its CrispWeb renderer.
        """
        if not self._crisp_prepare_output_destination():
            return

        self._crisp_prepare_site_state()
        self._crisp_setup_languages()

        self.visited = []
        if len(self.languages) > 1:
            CrispIndexPage(self, self.languages)

        for the_lang, the_title in self.languages:
            self._crisp_generate_language_site(the_lang, the_title)

        self.copy_narrated_files()
        self.write_place_warnings()

        if self.archive:
            self.archive.close()

        self.database.clear_cache()

    def _crisp_prepare_output_destination(self):
        """
        Prepares the destination of the site and returns whether the
        destination stands ready. An unarchived site states its
        directories and an archived site opens its archive, while a
        destination that the report cannot state notifies the reader.
        """
        if self.use_archive:
            if not self._crisp_open_site_archive():
                return False
        elif not self._crisp_create_site_directories():
            return False
        config.set(
            "paths.website-directory",
            os.path.dirname(self.target_path) + os.sep,
        )
        if self.usecms:
            config.set(
                "paths.website-cms-uri", os.path.dirname(self.target_uri)
            )
        return True

    def _crisp_open_site_archive(self):
        """
        Opens the archive of the site and returns whether it stands
        ready. The archive names a file rather than a directory.
        """
        if os.path.isdir(self.target_path):
            self.user.notify_error(
                _("Invalid file name"),
                _("The archive file must be a file, not a directory"),
            )
            return False
        try:
            self.archive = tarfile.open(self.target_path, "w:gz")
        except (OSError, tarfile.TarError) as value:
            self.user.notify_error(
                _("Could not create %s") % self.target_path,
                str(value),
            )
            return False
        return True

    def _crisp_create_site_directories(self):
        """
        Creates the directories of an unarchived site and returns
        whether they stand ready.
        """
        dir_name = self._crisp_create_target_directory()
        if dir_name is None:
            return False
        for sub_name in ("images", "thumb"):
            image_dir_name = os.path.join(dir_name, sub_name)
            if os.path.isdir(image_dir_name):
                continue
            if not self._crisp_create_directory(image_dir_name):
                return False
        return True

    def _crisp_create_target_directory(self):
        """
        Returns the target directory of the site once it stands ready,
        or None when the report notifies the reader of the failure.
        """
        dir_name = self.target_path
        if dir_name is None:
            return get_curr_dir()
        if os.path.isdir(dir_name):
            return dir_name
        parent_dir = os.path.dirname(dir_name)
        if not os.path.isdir(parent_dir):
            msg = _(
                "Neither %(current)s nor %(parent)s are directories"
            ) % {
                "current": dir_name,
                "parent": parent_dir,
            }
            self.user.notify_error(msg)
            return None
        if not self._crisp_create_directory(dir_name):
            return None
        return dir_name

    def _crisp_create_directory(self, dir_name):
        """
        Creates one directory of the site and returns whether it stands
        ready, notifying the reader of a failure to create it.
        """
        try:
            os.mkdir(dir_name)
        except OSError as value:
            msg = (
                _("Could not create the directory: %s") % dir_name
                + "\n"
                + (value.strerror or str(value))
            )
            self.user.notify_error(msg)
            return False
        except (TypeError, ValueError):
            LOG.exception(
                "Could not create the directory: %s", dir_name
            )
            msg = _("Could not create the directory: %s") % dir_name
            self.user.notify_error(msg)
            return False
        return True

    def _crisp_prepare_site_state(self):
        """
        States the state that every page of the site reads: the
        relationship calculator, the stylesheet, the brand assets, the
        page table, the object dictionaries, the association sources,
        the address book, the tag groups, the section flags, and the
        images of the home, contact, and introduction pages.
        """
        self.rel_class = get_relationship_calculator(
            reinit=True, clocale=self.rlocale
        )

        self.write_css()

        used_brand_names = set()
        self._crisp_site_banner = self._crisp_resolve_brand_asset(
            "site_banner", "site_banner_alt", used_brand_names
        )
        self._crisp_site_badge = self._crisp_resolve_brand_asset(
            "site_badge", "site_badge_alt", used_brand_names
        )

        self.tab = self._crisp_page_table()

        self._build_obj_dict()
        self._collect_association_sources()

        self._crisp_addressbook_entries = (
            self._collect_addressbook_entries(self.obj_dict[Person])
            if self.inc_addressbook
            else []
        )
        self._crisp_tag_groups = self._collect_tag_groups()
        self._crisp_sections = self._crisp_section_flags()

        if self.use_home:
            img = self.options["homeimg"]
            if img:
                media = self._db.get_media_from_gramps_id(img)
                if media:
                    self._add_media(media.handle, Media, media.handle)
        if self.inc_contact:
            img = self.options["contactimg"]
            if img:
                media = self._db.get_media_from_gramps_id(img)
                if media:
                    self._add_media(media.handle, Media, media.handle)
        if self.use_intro:
            img = self.options["introimg"]
            if img:
                media = self._db.get_media_from_gramps_id(img)
                if media:
                    self._add_media(media.handle, Media, media.handle)

    def _crisp_setup_languages(self):
        """
        States the languages of the site and the title that every
        language states.
        """
        self.languages = []
        self.default_lang = self.options["trans"]
        if self.default_lang == "default":
            self.default_lang = self.rlocale.language[0]
        self.languages.append((self.default_lang, self.options["title"]))
        if self.options["multitrans"]:
            for idx in range(2, 7):
                lang = "lang%d" % idx
                titl = "title%d" % idx
                if self.options[lang] != "default":
                    cur_lang = self.options[lang]
                    cur_title = self.options[titl]
                    self.languages.append((cur_lang, cur_title))

    def _crisp_generate_language_site(self, the_lang, the_title):
        """
        Generates every page of one language of the site.
        """
        if len(self.languages) == 1:
            the_lang = None
            the_title = self.title
        if the_lang == "default":
            the_lang = self.rlocale.language[0]
        self.the_lang = the_lang
        self.the_title = the_title
        self._crisp_tag_anchor_cache = None
        self.base_pages()
        self._crisp_generate_people_pages(the_lang, the_title)
        self._crisp_generate_directory_pages(the_lang, the_title)
        self._crisp_generate_gallery_pages(the_lang, the_title)
        self._crisp_generate_supplement_pages(the_lang, the_title)

    def _crisp_generate_people_pages(self, the_lang, the_title):
        """
        Generates the individual, surname, and family directories of one
        language of the site.
        """
        if self._crisp_sections["individuals"]:
            self.tab["Person"].display_pages(the_lang, the_title)

        self.build_gendex(self.obj_dict[Person], the_lang)

        if self._crisp_sections["surnames"]:
            self.surname_pages(self.obj_dict[Person], the_lang, the_title)

        if self._crisp_sections["families"]:
            self.tab["Family"].display_pages(the_lang, the_title)

    def _crisp_generate_directory_pages(self, the_lang, the_title):
        """
        Generates the event, place, repository, and tag directories of
        one language of the site.
        """
        if self._crisp_sections["events"]:
            self.tab["Event"].display_pages(the_lang, the_title)

        if self._crisp_sections["places"]:
            self.tab["Place"].display_pages(the_lang, the_title)

        if self._crisp_sections["repositories"]:
            self.tab["Repository"].display_pages(the_lang, the_title)

        if self._crisp_sections["tags"]:
            CrispTagListPage(
                self, the_lang, the_title, self._crisp_tag_groups
            )

    def _crisp_generate_gallery_pages(self, the_lang, the_title):
        """
        Generates the media gallery, the address book, the sources
        directory, and the DNA directory of one language of the site.
        """
        if self._crisp_sections["gallery"]:
            if not self.create_thumbs_only:
                self.tab["Media"].display_pages(the_lang, the_title)

            self.thumbnail_preview_page()

        if self._crisp_sections["addressbook"]:
            self.addressbook_pages(self.obj_dict[Person])

        if self._crisp_sections["sources"]:
            self.tab["Source"].display_pages(the_lang, the_title)

        if self._crisp_sections["dna"]:
            self.dna_pages(the_lang, the_title)

    def _crisp_generate_supplement_pages(self, the_lang, the_title):
        """
        Generates the calendar, statistics, updates, and heatmap pages
        of one language of the site.
        """
        if self.usecal:
            self.calendar = CrispCalendarPage(self, the_lang, None)
            self.calendar.display_pages(the_lang, the_title)

        if self.inc_stats:
            self.statistics_preview_page()

        if self.inc_updates:
            self.updates_preview_page()

        if self.inc_heatmaps:
            self.heatmap_pages(self.filter.get_name(self.rlocale))

    def _crisp_page_table(self):
        """
        Returns the page table of the site, resolving every object class
        of the report to the renderer that states its directory, detail,
        and reference pages. The classes that CrispWeb presents carry a
        CrispWeb renderer, and the classes that the site leaves to the
        report keep the renderer of the report.
        """
        tab = {}
        for obj_class in (
            "Person",
            "Family",
            "Source",
            "Citation",
            "Place",
            "Event",
            "Media",
            "Repository",
        ):
            tab[obj_class] = BasePage(self, None, None)

        tab["Person"] = CrispPersonPages(self, None, None)
        if self.inc_families:
            tab["Family"] = CrispFamilyPages(self, None, None)
        if self.inc_events:
            tab["Event"] = CrispEventPages(self, None, None)
        if self.inc_gallery:
            tab["Media"] = CrispMediaPages(self, None, None)
        tab["Place"] = CrispPlacePages(self, None, None)
        tab["Source"] = CrispSourcePages(self, None, None)
        tab["Repository"] = CrispRepositoryPages(self, None, None)
        tab["Citation"] = CrispCitationPages(self, None, None)
        return tab

    def _crisp_has_visible_events(self):
        """
        Returns whether the site states at least one event. An event that
        no person record and no family record states, and an event of a
        type that the report hides, states no page.
        """
        event_page = self.tab.get("Event")
        hidden = getattr(event_page, "_crisp_event_hidden", None)
        for event_handle in self.obj_dict[Event]:
            event = self._db.get_event_from_handle(event_handle)
            if event is None:
                continue
            if hidden is not None and hidden(event):
                continue
            referents = self._db.find_backlink_handles(
                event_handle, include_classes=["Family", "Person"]
            )
            if any(referents):
                return True
        return False

    def _crisp_person_label(self, person):
        """
        Returns the display name of a record together with the sort key of
        that name, resolved from the name format of the report.
        """
        name = Name(person.get_primary_name())
        name.set_display_as(self.options["name_format"])
        living = _crisp_living_display_name(
            person.get_primary_name(), self.options, self._
        )
        display = living if living is not None else _nd.display_name(name)
        primary = person.get_primary_name()
        sort_name = (
            self.rlocale.sort_key(primary.get_surname() or ""),
            self.rlocale.sort_key(primary.get_first_name() or ""),
        )
        return display, sort_name

    def _crisp_parse_cm_data(self, person_ref):
        """
        Returns the DNA evidence of one association of a record: the
        shared centimorgans, the longest segment, the segment count, the
        testing service, the relation note, and the segment note. The
        evidence resolves through the proxy database of the report, so a
        citation or a note that the privacy filter withholds states no
        evidence of its own.
        """
        return _crisp_parse_cm_data(self.r_db, person_ref)

    def _crisp_has_dna_matches(self):
        """
        Returns whether at least one explicitly tagged kit states a match
        that the report can publish.
        """
        return any(
            subject["matches"]
            for subject in self._crisp_dna_data()["subjects"]
        )

    def _crisp_dna_data(self):
        """
        Returns the shared kits and matches of the site. Only a person who
        carries the DNA tag states a kit. Every comparison is attached to
        the tagged kit whose exported results report it, so a match-only
        relative never receives a directory page of their own. Several
        services and kits of one person share that person's one page.
        """
        cached = getattr(self, "_crisp_dna_cache", None)
        if cached is not None:
            return cached

        threshold = self._crisp_dna_threshold("dna_cm_threshold", 40)
        longest_threshold = self._crisp_dna_threshold(
            "dna_longest_threshold", 15
        )
        visible = self.obj_dict.get(Person, {})
        stated, refs = self._crisp_collect_dna_stated(visible)
        subjects = self._crisp_filter_dna_subjects(
            stated, threshold, longest_threshold
        )
        relatives = self._crisp_assemble_dna_relatives(subjects, refs)

        data = {
            "subjects": subjects,
            "by_handle": {
                subject["handle"]: subject for subject in subjects
            },
            "relatives": relatives,
            "threshold": threshold,
            "longest_threshold": longest_threshold,
            "has_visible": any(
                subject["matches"] for subject in subjects
            ),
        }
        self._crisp_dna_cache = data
        return data

    def _crisp_dna_threshold(self, name, default):
        """
        Returns one threshold of the DNA directory as a number. A
        figure that the settings leave absent states no limit.
        """
        value = self.options.get(name, default)
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    def _crisp_dna_pseudonym(self, person):
        """Returns the public opt-in label of a living kit sharer."""
        for attr in person.get_attribute_list() or []:
            attr_type = attr.get_type()
            names = {
                str(attr_type).strip().casefold(),
                (attr_type.xml_str() or "").strip().casefold(),
            }
            if _CRISP_DNA_PSEUDONYM_ATTR.casefold() not in names:
                continue
            if getattr(attr, "private", False):
                return ""
            return (attr.get_value() or "").strip()
        return ""

    def _crisp_dna_note(self, person):
        """
        Returns the provenance note of a tested kit: the values of the
        DNA Note attributes that the report publishes, in the order of
        the record. A note marked private states nothing on a report
        that excludes private records.
        """
        incl_private = bool(self.options.get("incl_private", False))
        values = []
        for attr in person.get_attribute_list() or []:
            attr_type = attr.get_type()
            names = {
                str(attr_type).strip().casefold(),
                (attr_type.xml_str() or "").strip().casefold(),
            }
            if _CRISP_DNA_NOTE_ATTR.casefold() not in names:
                continue
            if getattr(attr, "private", False) and not incl_private:
                continue
            value = (attr.get_value() or "").strip()
            if value:
                values.append(value)
        return " ".join(values)

    def _crisp_dna_candidate(self, person_handle, person, anonymous=False):
        """Returns the publication identity of one tagged kit sharer."""
        if anonymous:
            name = self._crisp_dna_pseudonym(person)
            sort_name = (self.rlocale.sort_key(name), "")
        else:
            name, sort_name = self._crisp_person_label(person)
        return {
            "handle": person_handle,
            "person": person,
            "anonymous": anonymous,
            "name": name,
            "sort_name": sort_name,
        }

    def _crisp_dna_living(self, person_handle):
        """
        Returns whether a record counts as living under the living
        settings of the report. A report that includes every record
        states no living record of its own.
        """
        living_mode = int(
            self.options.get(
                "living_people", LivingProxyDb.MODE_INCLUDE_ALL
            )
        )
        if living_mode == LivingProxyDb.MODE_INCLUDE_ALL:
            return False
        years = int(self.options.get("years_past_death", 0))
        person = self.crisp_tree_db.get_person_from_handle(person_handle)
        if person is None:
            return False
        return probably_alive(person, self.crisp_tree_db, limit=years)

    def _crisp_dna_anonymous_candidates(self):
        """Returns living tagged kit sharers who permit an alias."""
        living_mode = int(
            self.options.get(
                "living_people", LivingProxyDb.MODE_INCLUDE_ALL
            )
        )
        if living_mode == LivingProxyDb.MODE_INCLUDE_ALL:
            return {}
        candidates = {}
        for person in self.crisp_tree_db.iter_people():
            if getattr(person, "private", False):
                continue
            if not self._crisp_dna_living(person.handle):
                continue
            if not _crisp_person_has_tag(
                self.crisp_tree_db, person, _CRISP_DNA_KIT_TAG
            ):
                continue
            if _crisp_person_has_tag(
                self.crisp_tree_db, person, _CRISP_DNA_HIDE_TAG
            ):
                continue
            if not self._crisp_dna_pseudonym(person):
                continue
            selected = self.filter.apply(
                self.crisp_tree_db, [person.handle], user=self.user
            )
            if person.handle not in selected:
                continue
            candidates[person.handle] = self._crisp_dna_candidate(
                person.handle, person, anonymous=True
            )
        return candidates

    def _crisp_collect_dna_stated(self, visible):
        """Returns tagged kits and every reciprocal association."""
        anonymous = self._crisp_dna_anonymous_candidates()
        candidates = {}
        for person_handle in visible:
            person = self.r_db.get_person_from_handle(person_handle)
            if person is None:
                continue
            if not _crisp_person_has_tag(
                self.r_db, person, _CRISP_DNA_KIT_TAG
            ):
                continue
            if _crisp_person_has_tag(
                self.r_db, person, _CRISP_DNA_HIDE_TAG
            ):
                continue
            if (
                person_handle not in anonymous
                and self._crisp_dna_living(person_handle)
            ):
                continue
            candidates[person_handle] = self._crisp_dna_candidate(
                person_handle, person
            )
        candidates.update(anonymous)
        targets = {handle: None for handle in visible}
        targets.update(anonymous)
        refs = {}
        stated = {}
        handles = set(visible) | set(anonymous)
        for person_handle in handles:
            candidate = candidates.get(person_handle)
            if candidate is not None:
                person = candidate["person"]
            else:
                person = self.r_db.get_person_from_handle(person_handle)
            if person is None:
                continue
            if _crisp_person_has_tag(
                self.crisp_tree_db, person, _CRISP_DNA_HIDE_TAG
            ):
                continue
            matches = self._crisp_collect_dna_matches(
                person, person_handle, targets, refs
            )
            if candidate is not None and matches:
                stated[person_handle] = (candidate, matches)
        return stated, refs

    def _crisp_collect_dna_matches(
        self, person, person_handle, targets, refs
    ):
        """Returns the publishable associations of one record."""
        matches = []
        for person_ref in person.get_person_ref_list() or []:
            match = self._crisp_dna_match(
                person_handle, person_ref, targets, refs
            )
            if match is not None:
                matches.append(match)
        return matches

    def _crisp_dna_match(self, person_handle, person_ref, targets, refs):
        """Returns one association whose match is visible or aliased."""
        target_handle = person_ref.ref
        if target_handle not in targets:
            return None
        if getattr(person_ref, "private", False) and not self.options.get(
            "incl_private", False
        ):
            return None
        anonymous = targets[target_handle]
        if anonymous is not None:
            target = anonymous["person"]
            target_name = anonymous["name"]
            sort_name = anonymous["sort_name"]
        else:
            target = self.r_db.get_person_from_handle(target_handle)
            if target is None:
                return None
            target_name, sort_name = self._crisp_person_label(target)
        if getattr(target, "private", False) and not self.options.get(
            "incl_private", False
        ):
            return None
        if _crisp_person_has_tag(
            self.crisp_tree_db, target, _CRISP_DNA_HIDE_TAG
        ):
            return None
        parsed = self._crisp_parse_cm_data(person_ref)
        if not _crisp_is_dna_reference(self.r_db, person_ref, parsed):
            return None
        refs[(person_handle, target_handle)] = person_ref
        return {
            "handle": target_handle,
            "person": target,
            "anonymous": anonymous is not None,
            "ref": person_ref,
            "name": target_name,
            "sort_name": sort_name,
            "cm": parsed["cm"],
            "longest": parsed["longest"],
            "segments": parsed["segments"],
            "provider": parsed["provider"],
            "relationship": parsed["relationship"],
        }

    def _crisp_filter_dna_subjects(
        self, stated, threshold, longest_threshold
    ):
        """Returns tagged kits after both match thresholds."""
        subjects = []
        for person_handle, (candidate, matches) in stated.items():
            kept = self._crisp_filter_dna_matches(
                matches, threshold, longest_threshold
            )
            if not self.options.get("dna_all_rows", False):
                kept = _crisp_dna_one_row(kept)
            subjects.append(
                self._crisp_dna_subject(person_handle, candidate, kept)
            )
        subjects.sort(key=lambda subject: subject["sort_name"])
        return subjects

    def _crisp_filter_dna_matches(
        self, matches, threshold, longest_threshold
    ):
        """
        Returns the matches that reach the two thresholds of the
        report. A figure that the record leaves absent states no limit
        of its own.
        """
        kept = []
        for match in matches:
            if match["cm"] is not None and match["cm"] < threshold:
                continue
            if (
                longest_threshold > 0
                and match["longest"] is not None
                and match["longest"] < longest_threshold
            ):
                continue
            kept.append(match)
        return kept

    def _crisp_assemble_dna_relatives(self, subjects, refs):
        """
        Returns one entry per match relative, holding every kit that the
        relative matches, and states the file of every kit page once for
        the run.
        """
        relatives = {}
        for subject in subjects:
            for match in subject["matches"]:
                self._crisp_add_dna_relative(
                    relatives, subject, match, refs
                )
        self._crisp_assign_dna_names(subjects)
        return relatives

    def _crisp_add_dna_relative(self, relatives, subject, match, refs):
        """
        Adds one kit of one match relative to the directory and states
        the closest figure that the relative shares with any kit.
        """
        relative = relatives.get(match["handle"])
        if relative is None:
            relative = {
                "handle": match["handle"],
                "person": match["person"],
                "name": match["name"],
                "sort_name": match["sort_name"],
                "cm": None,
                "kits": [],
            }
            relatives[match["handle"]] = relative
        relative["kits"].append(
            {
                "kit": subject,
                "match": match,
                "notes": self._crisp_dna_notes(
                    match, refs, subject["handle"]
                ),
            }
        )
        if match["cm"] is not None and (
            relative["cm"] is None or match["cm"] > relative["cm"]
        ):
            relative["cm"] = match["cm"]

    def _crisp_assign_dna_names(self, subjects):
        """
        States the file of every kit page that holds matches, so the
        page of the kit and the directory name the same file.
        """
        index = 0
        for subject in subjects:
            if not subject["matches"]:
                continue
            if index == 0:
                subject["fname"] = "dna"
            else:
                subject["fname"] = "dna_%02d" % (index + 1)
            index += 1

    def _crisp_dna_subject(self, person_handle, candidate, matches):
        """Returns one tagged kit with its publication identity."""
        return {
            "handle": person_handle,
            "person": candidate["person"],
            "anonymous": candidate["anonymous"],
            "name": candidate["name"],
            "note": self._crisp_dna_note(candidate["person"]),
            "sort_name": candidate["sort_name"],
            "matches": matches,
            "change": candidate["person"].get_change_time(),
        }

    def _crisp_dna_notes(self, match, refs, kit_handle):
        """
        Returns the notes that a comparison rests on: the notes of the
        association of the kit and, where the relative states the
        association back, the notes of that reciprocal association, each
        note once.
        """
        notes = list(match["ref"].get_note_list())
        back = refs.get((match["handle"], kit_handle))
        if back is not None:
            for note_handle in back.get_note_list():
                if note_handle not in notes:
                    notes.append(note_handle)
        return notes

    def _collect_addressbook_entries(self, ind_list):
        """
        Returns the address book entries of a list of individual handles,
        sorted by the name of the record. A record that states an
        address, a residence, or a web link states one entry.
        """
        url_addr_res = []

        for person_handle in ind_list:
            person = self._db.get_person_from_handle(person_handle)
            if person is None:
                continue
            addrlist = person.get_address_list()
            evt_ref_list = person.get_event_ref_list()
            urllist = person.get_url_list()

            add = addrlist or None
            url = urllist or None
            res = []

            for event_ref in evt_ref_list:
                event = self._db.get_event_from_handle(event_ref.ref)
                if event is None:
                    continue
                if int(event.get_type()) == EventType.RESIDENCE:
                    res.append(event)

            if add or res or url:
                primary_name = person.get_primary_name()
                sort_name = "".join(
                    [
                        primary_name.get_surname(),
                        ", ",
                        primary_name.get_first_name(),
                    ]
                )
                url_addr_res.append(
                    (sort_name, person_handle, add, res, url)
                )

        url_addr_res.sort()
        return url_addr_res

    def _add_citation(
        self, citation_handle, bkref_class, bkref_handle, role=""
    ):
        """
        Adds one citation to the citation dictionary of the report under
        the record that states it and the role of that record, so a
        citation of a person association states its partner as well as
        the person who holds the association. A citation that a record
        already states under the same role states once, and the source
        of the citation and its media join the dictionaries of the
        report as they do for any other citation.
        """
        citation = self._db.get_citation_from_handle(citation_handle)
        if citation is None:
            return
        for bkref in self.bkref_dict[Citation][citation_handle]:
            if bkref[1] != bkref_handle:
                continue
            if (bkref[2] if len(bkref) > 2 else "") == role:
                return
        citation_name = citation.get_page() or ""
        source_handle = citation.get_reference_handle()
        self.obj_dict[Citation][citation_handle] = (
            "",
            citation_name,
            citation.gramps_id,
        )
        self.bkref_dict[Citation][citation_handle].add(
            (bkref_class, bkref_handle, role)
        )
        self._add_source(source_handle, Citation, citation_handle)
        if self.inc_gallery:
            for media_ref in citation.get_media_list():
                self._add_media(
                    media_ref.get_reference_handle(),
                    Citation,
                    citation_handle,
                )

    def _collect_association_sources(self):
        """
        Collects the citations and the sources that person associations
        state.

        Upstream webreport traverses the citations of a person, an
        event, a family, and a media record during _build_obj_dict and
        leaves the citations of a person association out, so a source
        that an association alone cites, such as a DNA match report or a
        witness document, states no page of its own. CrispWeb collects
        them, and the role of the back reference names the partner of
        the association and carries the relation of the reference, so the
        citation and the source cards state both participants and the
        evidence that the association states. A private record and a
        living record stay out of the collection under the privacy and
        living options of the report, so an association never publishes a
        participant that the site leaves out.
        """
        if not self.inc_sources:
            return

        incl_private, living_mode, years_past_death = (
            self._crisp_association_options()
        )
        visible_people = self.obj_dict.get(Person, {})
        for person_handle in list(visible_people):
            holder = self.r_db.get_person_from_handle(person_handle)
            if holder is None:
                continue
            if not self._crisp_association_participant_visible(
                holder,
                getattr(holder, "private", False),
                incl_private,
                living_mode,
                years_past_death,
            ):
                continue
            self._crisp_collect_person_association_sources(
                holder,
                visible_people,
                incl_private,
                living_mode,
                years_past_death,
            )

    def _crisp_association_options(self):
        """
        Returns the privacy, living, and death-margin settings that the
        collection of association sources follows.
        """
        incl_private = bool(self.options.get("incl_private", False))
        living_mode = int(
            self.options.get(
                "living_people", LivingProxyDb.MODE_INCLUDE_ALL
            )
        )
        years_past_death = int(self.options.get("years_past_death", 0))
        return incl_private, living_mode, years_past_death

    def _crisp_association_participant_visible(
        self, person, is_private, incl_private, living_mode,
        years_past_death
    ):
        """
        Returns whether one participant of an association states on the
        site under the privacy and living settings of the report.
        """
        if not incl_private and is_private:
            return False
        if living_mode == LivingProxyDb.MODE_INCLUDE_ALL:
            return True
        return not probably_alive(
            person, self.crisp_tree_db, limit=years_past_death
        )

    def _crisp_association_target_visible(
        self, person_ref, incl_private, living_mode, years_past_death
    ):
        """
        Returns whether the partner of an association states on the site
        under the privacy and living settings of the report.
        """
        target = self.r_db.get_person_from_handle(person_ref.ref)
        if target is None:
            return False
        if not incl_private and getattr(person_ref, "private", False):
            return False
        return self._crisp_association_participant_visible(
            target,
            getattr(target, "private", False),
            incl_private,
            living_mode,
            years_past_death,
        )

    def _crisp_collect_person_association_sources(
        self, holder, visible_people, incl_private, living_mode,
        years_past_death
    ):
        """
        Collects the citations that the associations of one person
        state. A participant that the site leaves out states no
        citation of its own.
        """
        for person_ref in holder.get_person_ref_list() or []:
            target_handle = person_ref.ref
            if not target_handle:
                continue
            if target_handle not in visible_people:
                continue
            if not self._crisp_association_target_visible(
                person_ref,
                incl_private,
                living_mode,
                years_past_death,
            ):
                continue
            relation = person_ref.get_relation() or ""
            role = "with:%s|%s" % (target_handle, relation)
            for cite_handle in person_ref.get_citation_list() or []:
                if self.r_db.get_citation_from_handle(cite_handle) is None:
                    continue
                self._add_citation(
                    cite_handle, Person, holder.handle, role
                )

    def _collect_tag_groups(self):
        """
        Returns the tags of the records that the site states, resolved
        into one group of records per tag. The groups resolve from the
        object dictionaries of the report rather than from the tag table
        of the database, so a tag states only a record that states a
        page of its own. A media page of an unused record states the
        tags of that record too, so the handles of the media pages join
        the group of the media class when the report states them.
        """
        if not self.inc_tags:
            return {}

        hidden_tags = _crisp_parse_tag_hide(
            self.options.get("tag_hide", "")
        )
        hidden_tags.add(_CRISP_DNA_HIDE_TAG.casefold())
        incl_private = bool(self.options.get("incl_private", False))

        classes = self._crisp_tag_classes()
        handles_by_class = self._crisp_collect_tag_handles(classes)
        event_hidden = self._crisp_tag_event_filter()

        groups = {}
        seen = {}
        for obj_class in classes:
            getter = self._crisp_tag_getter(obj_class)
            for handle in handles_by_class[obj_class]:
                obj = getter(handle)
                if obj is None:
                    continue
                self._crisp_tag_groups_add_object(
                    obj,
                    obj_class,
                    handle,
                    incl_private,
                    hidden_tags,
                    event_hidden,
                    groups,
                    seen,
                )
        return groups

    def _crisp_tag_classes(self):
        """
        Returns the classes of record whose tags the tag directory
        states.
        """
        classes = [Person]
        if self.inc_families:
            classes.append(Family)
        if self.inc_sources:
            classes.append(Source)
        if self.inc_events:
            classes.append(Event)
        if self.inc_gallery and not self.create_thumbs_only:
            classes.append(Media)
        if self.inc_repository:
            classes.append(Repository)
        return classes

    def _crisp_tag_getter(self, obj_class):
        """
        Returns the accessor of one class of record in the database.
        """
        getters = {
            Person: self._db.get_person_from_handle,
            Family: self._db.get_family_from_handle,
            Source: self._db.get_source_from_handle,
            Event: self._db.get_event_from_handle,
            Media: self._db.get_media_from_handle,
            Repository: self._db.get_repository_from_handle,
        }
        return getters[obj_class]

    def _crisp_tag_event_filter(self):
        """
        Returns the filter that withholds the events of the site, or
        None when the event pages state no filter of their own.
        """
        event_page = self.tab.get("Event")
        return getattr(event_page, "_crisp_event_hidden", None)

    def _crisp_collect_tag_handles(self, classes):
        """
        Returns the handles of the records that state a page of their
        own, grouped by the class of the record.
        """
        handles_by_class = {}
        for obj_class in classes:
            handles = []
            entries = self.obj_dict.get(obj_class, {})
            for handle in entries:
                info = entries[handle]
                if not isinstance(info, tuple) or len(info) < 2:
                    continue
                if not info[0]:
                    continue
                handles.append(handle)
            handles_by_class[obj_class] = handles

        self._crisp_add_unused_media_handles(handles_by_class)
        return handles_by_class

    def _crisp_add_unused_media_handles(self, handles_by_class):
        """
        Adds the handles of the unused media pages to the group of the
        media class when the report states them.
        """
        if Media not in handles_by_class:
            return
        if not self.create_unused_media:
            return
        withheld = self._crisp_withheld_media()
        known = set(handles_by_class[Media])
        for handle in self._db.get_media_handles():
            if handle in known:
                continue
            if handle in withheld:
                continue
            known.add(handle)
            handles_by_class[Media].append(handle)

    def _crisp_tag_groups_add_object(
        self, obj, obj_class, handle, incl_private, hidden_tags,
        event_hidden, groups, seen
    ):
        """
        States the tags of one record in the groups of the directory. A
        private record, a withheld event, and a hidden tag state no
        group of their own.
        """
        if not incl_private and getattr(obj, "private", False):
            return
        if obj_class is Event and event_hidden is not None:
            if event_hidden(obj):
                return
        for tag_handle in obj.get_tag_list():
            tag = self._db.get_tag_from_handle(tag_handle)
            if tag is None:
                continue
            name = tag.get_name()
            if not name:
                continue
            if not incl_private and getattr(tag, "private", False):
                continue
            if name.casefold() in hidden_tags:
                continue
            self._crisp_tag_groups_add_record(
                groups, seen, name, obj_class, handle
            )

    def _crisp_tag_groups_add_record(
        self, groups, seen, name, obj_class, handle
    ):
        """
        Adds one record to the group of one tag once.
        """
        members = seen.setdefault(name, set())
        entry = (obj_class, handle)
        if entry in members:
            return
        members.add(entry)
        groups.setdefault(name, []).append(entry)

    def _crisp_section_flags(self):
        """
        Returns the sections that the site states. A section states a page
        and a navigation entry only where the report includes it and the
        database holds a record for it.
        """
        has_media = self.inc_gallery and (
            bool(self.obj_dict[Media])
            or (
                self.create_unused_media
                and bool(self._db.get_media_handles())
            )
        )
        places = bool(self.obj_dict[PlaceName]) or (
            bool(self.options.get("inc_uplaces", False))
            and bool(self._db.get_place_handles())
        )
        return {
            "individuals": bool(self.obj_dict[Person]),
            "surnames": bool(self.obj_dict[Person]),
            "families": self.inc_families and bool(self.obj_dict[Family]),
            "events": self.inc_events and self._crisp_has_visible_events(),
            "places": self.inc_places and places,
            "sources": self.inc_sources and bool(self.obj_dict[Source]),
            "repositories": self.inc_repository
            and bool(self.obj_dict[Repository]),
            "gallery": has_media,
            "media": self.create_images_index
            and not self.create_thumbs_only
            and has_media,
            "thumbnails": self.create_thumbs_index and has_media,
            "addressbook": self.inc_addressbook
            and bool(self._crisp_addressbook_entries),
            "tags": bool(
                self.inc_tags
                and self.options.get("inc_tag_dir", True)
                and self._crisp_tag_groups
            ),
            "dna": bool(
                self.options.get("inc_dna_dir", False)
                and self._crisp_has_dna_matches()
                and self._crisp_dna_data()["has_visible"]
            ),
        }

    def base_pages(self):
        """
        Generates the home, contact, download, and introduction pages of
        the site when the options of the report request them.
        """
        if self.use_home:
            CrispHomePage(self, self.the_lang, self.the_title)

        if self.inc_contact:
            CrispContactPage(self, self.the_lang, self.the_title)

        if self.inc_download:
            CrispDownloadPage(self, self.the_lang, self.the_title)

        if self.use_intro:
            CrispIntroductionPage(self, self.the_lang, self.the_title)

    def _crisp_withheld_media(self):
        """
        Returns the media that a record of the tree references while no
        page of the site reaches it, computed once for the run. The media
        table of the proxy database states every record of the table, so
        the test asks the database of the tree for the referents of each
        media that the site does not publish, and a media of a private or
        living record leaves the site with that record. A media that only
        a note or a tag references belongs to no record of the tree, so
        it states a row of the unused list alone.
        """
        cached = getattr(self, "_crisp_withheld_media_cache", None)
        if cached is not None:
            return cached
        published = self.obj_dict.get(Media, {})
        tree = self.crisp_tree_db
        withheld = set()
        for handle in self.r_db.get_media_handles():
            if handle in published:
                continue
            for obj_class, _dummy_handle in tree.find_backlink_handles(
                handle
            ):
                if obj_class in _CRISP_MEDIA_REFERENT_CLASSES:
                    withheld.add(handle)
                    break
        self._crisp_withheld_media_cache = withheld
        return withheld

    def thumbnail_preview_page(self):
        """
        Generates the thumbnail preview page of the site from the media
        records of the database view.
        """
        if self.create_unused_media:
            media_count = len(self._db.get_media_handles())
        else:
            media_count = len(self.obj_dict[Media])
        pgr_title = self.pgrs_title(self.the_lang)
        with self.user.progress(
            pgr_title, _("Creating thumbnail preview page..."), media_count
        ) as step:
            CrispThumbnailPreviewPage(
                self, self.the_lang, self.the_title, step
            )

    def heatmap_pages(self, map_filter):
        """
        Generates the heatmap pages of the site for one map filter.
        """
        CrispHeatmapPage(self, self.the_lang, self.the_title, map_filter)

    def surname_pages(self, ind_list, the_lang, the_title):
        """
        Generates the surname index pages and the surname detail pages of
        the site from the individual records of the report.
        """
        local_list = sort_people(self._db, ind_list, self.rlocale)

        message = _("Creating surname pages")
        pgr_title = self.pgrs_title(the_lang)
        with self.user.progress(
            pgr_title, message, len(local_list)
        ) as step:
            CrispSurnameListPage(
                self,
                the_lang,
                the_title,
                ind_list,
                CrispSurnameListPage.ORDER_BY_NAME,
                self.surname_fname,
            )

            CrispSurnameListPage(
                self,
                the_lang,
                the_title,
                ind_list,
                CrispSurnameListPage.ORDER_BY_COUNT,
                "surnames_count",
            )

            for surname, handle_list in local_list:
                CrispSurnamePage(
                    self, the_lang, the_title, surname, sorted(handle_list)
                )
                step()

    def dna_pages(self, the_lang, the_title):
        """
        Generates the DNA directory of the site: one page per tested kit,
        holding the matches of that kit in the order of genetic closeness,
        with the chips of the page row linking the pages of the directory
        in the alphabetical order of the kits.
        """
        data = self._crisp_dna_data()
        subjects = [
            subject for subject in data["subjects"] if subject["matches"]
        ]
        if not subjects:
            return

        pages = [(subject, subject["fname"]) for subject in subjects]

        pgr_title = self.pgrs_title(the_lang)
        with self.user.progress(
            pgr_title, _("Creating DNA directory..."), len(pages)
        ) as step:
            for subject, fname in pages:
                CrispDnaListPage(
                    self, the_lang, the_title, subject, fname, pages
                )
                step()

    def statistics_preview_page(self):
        """
        Generates the statistics page of the site from the records of the
        database view.
        """
        pgr_title = self.pgrs_title(self.the_lang)
        with self.user.progress(
            pgr_title, _("Creating statistics page..."), 1
        ) as step:
            CrispStatisticsPage(self, self.the_lang, self.the_title, step)

    def updates_preview_page(self):
        """
        Generates the pages of the objects that changed within the
        reporting window of the report: the view by record type and the
        view by date.
        """
        pgr_title = self.pgrs_title(self.the_lang)
        with self.user.progress(
            pgr_title, _("Creating updates page..."), 1
        ):
            CrispUpdatesPage(self, self.the_lang, self.the_title)

    def addressbook_pages(self, ind_list):
        """
        Generates the address book directory and the address page of each
        person whose records state an address, a residence, or a web
        link. A report that states no entry states no directory page.
        """
        if ind_list is self.obj_dict[Person] and hasattr(
            self, "_crisp_addressbook_entries"
        ):
            url_addr_res = self._crisp_addressbook_entries
        else:
            url_addr_res = self._collect_addressbook_entries(ind_list)

        if not url_addr_res:
            return

        CrispAddressBookListPage(
            self, self.the_lang, self.the_title, url_addr_res
        )

        addr_size = len(url_addr_res)

        message = _("Creating address book pages ...")
        pgr_title = self.pgrs_title(self.the_lang)
        with self.user.progress(pgr_title, message, addr_size) as step:
            for _sort_name, person_handle, add, res, url in url_addr_res:
                CrispAddressBookPage(
                    self,
                    self.the_lang,
                    self.the_title,
                    person_handle,
                    add,
                    res,
                    url,
                )
                step()
