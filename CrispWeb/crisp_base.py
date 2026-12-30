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
CrispWeb base page and shared record surfaces.

States the page base of the site, the seam that removes the assets of the
legacy report from the head of a document, the shared navigation and cell
helpers, and the mixin that the person, the family, and the address pages
inherit for the record cards of a page.
"""

import json
import os
import re
import unicodedata
from urllib.parse import quote

from gramps.gen.config import config
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.datehandler import parser as _dp
from gramps.gen.display.name import displayer as _nd
from gramps.gen.display.place import displayer as _pd
from gramps.gen.errors import HandleError
from gramps.gen.lib import (
    ChildRefType,
    Citation,
    Date,
    Event,
    EventRoleType,
    EventType,
    Family,
    FamilyRelType,
    LdsOrd,
    Media,
    Person,
    Place,
    PlaceType,
    Repository,
    Source,
    UrlType,
)
from gramps.gen.lib.date import Today
from gramps.gen.proxy import LivingProxyDb
from gramps.gen.utils.config import get_researcher
from gramps.gen.utils.db import (
    get_event_family_referents,
    get_event_person_referents,
)
from gramps.gen.utils.file import media_path_full
from gramps.gen.utils.image import image_size
from gramps.gen.utils.location import get_location_list, get_main_location
from gramps.gen.utils.place import (
    conv_lat_lon,
    coord_formats,
)
from gramps.gen.utils.string import conf_strings
from gramps.gen.utils.thumbnails import get_thumbnail_path
from gramps.plugins.lib.libhtml import Html
from gramps.plugins.webreport.basepage import BasePage
from gramps.plugins.webreport.common import (
    _find_birth_date,
    _find_death_date,
    _has_webpage_extension,
    html_escape,
)
from gramps.plugins.webreport.multiselect import get_surnames_list


def N_(message):
    """
    Marks a static string for translation without translating it there
    and then, so a module level constant reaches the message catalog
    while its value stays the plain English source string.
    """
    return message


def _crisp_get_translator(locale_obj=glocale):
    """
    Returns the translator of this add-on for a locale, so every label of
    the site reads in the language of the report. A locale without a
    compiled catalog of the add-on falls back to the translator of the
    locale itself.
    """
    try:
        return locale_obj.get_addon_translator(__file__)
    except ValueError:
        return locale_obj.translation


def _crisp_private_tokens(key, translator):
    """
    Returns the placeholder tokens that the private name settings of
    Gramps state for one preference key, so a redacted name compares
    against the raw setting, its Gramps translation, and the translator
    of the report alike.
    """
    raw = (config.get(key) or "").strip()
    if not raw:
        return frozenset()
    tokens = {
        raw,
        glocale.translation.gettext(raw),
        translator(raw),
    }
    return frozenset(
        token.strip() for token in tokens if token and token.strip()
    )


def _crisp_living_display_name(name, report_options, translator):
    """
    Returns the translated Living label for a name that the living
    filter of the report redacts, or None when the name states no
    redacted placeholder. A report that replaces the complete name
    states the label alone, and a report that keeps the last name
    states the label ahead of the surname that it keeps.
    """
    mode = int(
        report_options.get(
            "living_people", LivingProxyDb.MODE_INCLUDE_ALL
        )
    )
    if name is None or mode not in (
        LivingProxyDb.MODE_REPLACE_COMPLETE_NAME,
        LivingProxyDb.MODE_INCLUDE_LAST_NAME_ONLY,
    ):
        return None
    first = (name.get_first_name() or "").strip()
    primary = name.get_primary_surname()
    last = (primary.get_surname() or "").strip() if primary else ""
    given_tokens = _crisp_private_tokens(
        "preferences.private-given-text", translator
    )
    surname_tokens = _crisp_private_tokens(
        "preferences.private-surname-text", translator
    )
    if mode == LivingProxyDb.MODE_REPLACE_COMPLETE_NAME:
        if (first and first in given_tokens) or (
            last and last in surname_tokens
        ):
            return translator("Living")
    if mode == LivingProxyDb.MODE_INCLUDE_LAST_NAME_ONLY:
        if first and first in given_tokens:
            if last:
                return f"{translator('Living')} {last}"
            return translator("Living")
    return None


def _crisp_living_surname(surname, report_options, translator):
    """
    Returns the translated Living label for a surname that the living
    filter of the report redacts, or None when the report keeps the
    surname or the surname states no placeholder.
    """
    mode = int(
        report_options.get(
            "living_people", LivingProxyDb.MODE_INCLUDE_ALL
        )
    )
    if mode != LivingProxyDb.MODE_REPLACE_COMPLETE_NAME:
        return None
    text = (surname or "").strip()
    if text and text in _crisp_private_tokens(
        "preferences.private-surname-text", translator
    ):
        return translator("Living")
    return None


def _crisp_bcp47_lang(code):
    """
    Returns a language tag in the BCP 47 form that an HTML document
    states. The encoding and modifier suffixes of a locale code are
    dropped, an underscore becomes a hyphen, and whitespace is stripped.
    A code that states no language resolves to the neutral English tag.
    """
    tag = str(code or "").split(".")[0].split("@")[0]
    tag = tag.replace("_", "-").strip()
    if not tag or tag.casefold() in ("c", "posix"):
        return "en"
    return tag


_trans = _crisp_get_translator(glocale)
_ = _trans.gettext
ngettext = _trans.ngettext


# Length that a description meta tag states in full and the count of
# surnames that the description of the home page names.
_CRISP_DESCRIPTION_LIMIT = 160
_CRISP_DESCRIPTION_SURNAMES = 3


# =========================================================================
#
# CrispWeb stylesheet. The crisp.css payload states the palette, the type
# scale, the document skeleton, and the geometry of each CrispWeb component.
# A page links this one sheet as css/crisp.css and loads no stylesheet of the
# legacy report, so every page resolves its presentation from these rules.
#
# =========================================================================

# Folder, file name, and relative address of the stylesheet of the site.
# The report writes the sheet once beneath the root of the site, and every
# page states the address of that one file rather than a block of rules of
# its own.
CRISP_CSS_FOLDER = "css"
CRISP_CSS_NAME = "crisp.css"
CRISP_CSS_PATH = "/".join([CRISP_CSS_FOLDER, CRISP_CSS_NAME])


# =========================================================================
#
# Script of the site. A page states one generated file, js/crisp.js, as its
# only script, so the behaviour of the site reaches the browser once per
# visit rather than as a block of code repeated in the head of every page.
# The file holds the control of the tab row, the control that returns a
# page to its top, and the listener of the document. It also remembers
# the collapsible cards that the reader opened on a page, so a return to
# the page states them as the reader left them, and the memory ends with
# the browsing session.
#
# The control that returns a page to its top is absent from the page canvas
# at rest and appears once the reader has travelled far enough down the
# document to lose the navigation row. The listener states that state as a
# class of the control, with the display of the control as the fallback of
# a page that loads without the sheet, so the visibility of the control
# resolves from the stylesheet alone. The same listener opens the
# disclosure that holds the target of a citation link, so a link of the
# body copy arrives at the citation that it names even when the
# bibliography of the record rests closed.
#
# =========================================================================

# Folder, file name, and relative address of the script of the site.
CRISP_JS_FOLDER = "js"
CRISP_JS_NAME = "crisp.js"
CRISP_JS_PATH = "/".join([CRISP_JS_FOLDER, CRISP_JS_NAME])

CRISP_JS_CONTENT = """\
function navFunction() {
  var menu = document.getElementById("dropmenu");
  if (!menu) {
    return;
  }
  if (menu.className === "nav") {
    menu.className += " responsive";
  } else {
    menu.className = "nav";
  }
}

function GoToTop() {
  document.body.scrollTop = 0;
  document.documentElement.scrollTop = 0;
}

(function () {
  var openDisclosure = function (fragment) {
    if (!fragment || fragment.length < 2) {
      return;
    }
    var target = document.getElementById(fragment.slice(1));
    while (target) {
      if (target.tagName === "DETAILS") {
        target.open = true;
      }
      target = target.parentElement;
    }
  };
  var stateOfDocument = function () {
    var control = document.getElementById("gototop");
    if (!control) {
      return;
    }
    var offset = window.pageYOffset || document.documentElement.scrollTop ||
      document.body.scrollTop || 0;
    if (offset > 200) {
      control.style.display = "flex";
      control.classList.add("crisp-visible");
    } else {
      control.style.display = "";
      control.classList.remove("crisp-visible");
    }
  };
  var followCitation = function (event) {
    var node = event.target;
    if (!node || !node.closest) {
      return;
    }
    var link = node.closest("a[href^='#sref']");
    if (link) {
      openDisclosure(link.getAttribute("href"));
    }
  };
  var cardKey = function (node) {
    var name = node.getAttribute("data-crisp-card");
    if (!name) {
      return null;
    }
    return "crisp-card|" + window.location.pathname + "|" + name;
  };
  var readCard = function (key) {
    try {
      return window.sessionStorage.getItem(key);
    } catch (error) {
      return null;
    }
  };
  var writeCard = function (key, state) {
    try {
      window.sessionStorage.setItem(key, state);
    } catch (error) {
      return;
    }
  };
  var restoreCards = function () {
    var cards = document.querySelectorAll("details[data-crisp-card]");
    for (var index = 0; index < cards.length; index++) {
      var key = cardKey(cards[index]);
      if (!key) {
        continue;
      }
      var state = readCard(key);
      if (state === "open") {
        cards[index].open = true;
      } else if (state === "closed") {
        cards[index].open = false;
      }
    }
  };
  var rememberCard = function (event) {
    var node = event.target;
    if (!node || !node.getAttribute) {
      return;
    }
    var key = cardKey(node);
    if (!key) {
      return;
    }
    writeCard(key, node.open ? "open" : "closed");
  };
  var switchLanguage = function (event) {
    var target = event.target;
    if (!target || target.id !== "crisp-lang-select") {
      return;
    }
    if (target.value) {
      window.location.href = target.value;
    }
  };
  window.addEventListener("scroll", stateOfDocument, { passive: true });
  window.addEventListener("resize", stateOfDocument);
  window.addEventListener("hashchange", function () {
    openDisclosure(window.location.hash);
  });
  document.addEventListener("click", followCitation);
  document.addEventListener("toggle", rememberCard, true);
  document.addEventListener("change", switchLanguage);
  openDisclosure(window.location.hash);
  restoreCards();
  stateOfDocument();
})();
"""


# =========================================================================
#
# Header hook. The head of a generated document carries the meta tags, the
# favicon, the page title, and the CrispWeb stylesheet alone. Every
# stylesheet link of the legacy report, together with every external
# script of that report, is removed at the seam where the head is built,
# and again at the seam where the document is written, so a page that
# resolves its head after the header hook reaches the site with no
# presentation file of the legacy themes.
#
# =========================================================================


def _crisp_is_stylesheet_link(element):
    """
    Returns True when an element is a link that carries a stylesheet
    relation, which covers a screen sheet, a print sheet, and an
    alternate theme sheet alike.
    """
    if not isinstance(element, Html) or not element:
        return False
    if element.tag.lower() != "link":
        return False
    return "stylesheet" in element.attr.lower()


def _crisp_is_script_element(element):
    """
    Returns True when an element states a script tag, whether the tag was
    built from a tag name or written into the page as one string. The tag
    of a preformatted element resolves to the opening tokens of that
    string, so the helper reads the opening of the element itself.
    """
    if not isinstance(element, Html) or not element:
        return False
    return str(element[0]).lstrip().lower().startswith("<script")


def _crisp_is_external_script(element):
    """
    Returns True when an element is a script that states a source file,
    so the element resolves to an asset of the legacy report rather than
    to a script written into the page.
    """
    if not _crisp_is_script_element(element):
        return False
    return "src=" in element.attr.lower()


def _crisp_is_site_script(element):
    """
    Returns True when an element is the script of the site, which is the
    one script file that a page states.
    """
    if not _crisp_is_script_element(element):
        return False
    return CRISP_JS_PATH in element.attr


def _crisp_is_legacy_inline_script(element):
    """
    Returns True when an element is a script written into the page that
    repeats the controls of the site, so the element resolves to the
    legacy menu control or to the legacy return-to-top control. A script
    written into the page for another purpose, such as the supporting
    script of an interactive map, states neither name and stays.
    """
    if not _crisp_is_script_element(element):
        return False
    if "src=" in element.attr.lower():
        return False
    text = str(element)
    return "navFunction" in text or "GoToTop" in text


def _crisp_is_legacy_script_text(text):
    """
    Returns True when a string written into the document is a script block
    that repeats the controls of the site, so the block resolves to the
    legacy menu control or to the legacy return-to-top control.
    """
    if not isinstance(text, str):
        return False
    block = text.strip()
    if not block.startswith("<script") or not block.endswith("</script>"):
        return False
    return "navFunction" in block or "GoToTop" in block


def _crisp_is_site_stylesheet(element):
    """
    Returns True when an element is a link to the stylesheet of the site,
    which is the one presentation file that a page states.
    """
    if not isinstance(element, Html) or not element:
        return False
    if element.tag.lower() != "link":
        return False
    return CRISP_CSS_PATH in element.attr


def _crisp_is_map_asset(element):
    """
    Returns True when an element is a required interactive map asset,
    such as the OpenLayers library or stylesheet or supporting script.
    """
    if not isinstance(element, Html) or not element:
        return False
    attr = element.attr.lower()
    return (
        "openlayers.org" in attr
        or "ol.js" in attr
        or "ol.css" in attr
        or "jquery" in attr
    )


def _crisp_is_robots_meta(element):
    """
    Returns True when an element is a meta tag that states a robots
    directive, which covers the robots name and the googlebot name
    alike.
    """
    if not isinstance(element, Html) or not element:
        return False
    if element.tag.lower() != "meta":
        return False
    attr = element.attr.lower().replace(" ", "")
    return 'name="robots"' in attr or 'name="googlebot"' in attr


def _crisp_drop_robots_meta(container):
    """
    Removes every robots meta tag from a container, descending into the
    nested elements of the document. The site states its own robots tag
    only when the report asks for one.
    """
    removed = 0
    for index in range(len(container) - 1, -1, -1):
        element = container[index]
        if not isinstance(element, Html):
            continue
        if _crisp_is_robots_meta(element):
            del container[index]
            removed += 1
            continue
        removed += _crisp_drop_robots_meta(element)
    return removed


def _crisp_robots_meta(report):
    """
    Returns the robots meta tag of a report when the report asks search
    engines not to index the site, and None when the setting is off.
    """
    if not report.options.get("no_index", False):
        return None
    return Html(
        "meta",
        name="robots",
        content="noindex",
        indent=False,
    )


def _crisp_drop_legacy_assets(container):
    """
    Removes every stylesheet link, every external script, and every script
    written into the page that repeats the controls of the site from a
    container, descending into the nested elements of the document, and
    returns the number of elements removed. The meta tags, the favicon,
    the page title, the link to the stylesheet of the site, the script of
    the site, and the library assets of an interactive map stay.
    """
    removed = 0
    for index in range(len(container) - 1, -1, -1):
        element = container[index]
        if _crisp_is_legacy_script_text(element):
            del container[index]
            removed += 1
            continue
        if not isinstance(element, Html):
            continue
        if (
            _crisp_is_site_stylesheet(element)
            or _crisp_is_site_script(element)
            or _crisp_is_map_asset(element)
        ):
            continue
        removed += _crisp_drop_legacy_assets(element)
        if (
            _crisp_is_stylesheet_link(element)
            or _crisp_is_external_script(element)
            or _crisp_is_legacy_inline_script(element)
        ):
            del container[index]
            removed += 1
    return removed


def _crisp_json_for_script(value):
    """
    Returns a value as JSON that a script can state safely. The angle
    brackets, the ampersand, and the two line separators of the document
    state as escape sequences, so a value never closes the script element
    that holds it.
    """
    text = json.dumps(value)
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _crisp_is_nav_icon(element):
    """
    Returns True when an element is the menu control of the legacy report,
    which is a button that states the navIcon class.
    """
    if isinstance(element, Html):
        if element.tag.lower() != "button":
            return False
        return 'class="navicon"' in element.attr.lower().replace(" ", "")
    if isinstance(element, str):
        block = element.lower()
        return "<button" in block and 'class="navicon"' in block
    return False


def _crisp_drop_nav_icon(container):
    """
    Removes the menu control of the legacy report from a container,
    descending into the nested elements of the document, and returns the
    number of controls removed. The site states its own navigation, so a
    control that repeats the menu of the legacy report stays out of the
    header of a page.
    """
    removed = 0
    for index in range(len(container) - 1, -1, -1):
        element = container[index]
        if _crisp_is_nav_icon(element):
            del container[index]
            removed += 1
            continue
        if isinstance(element, Html):
            removed += _crisp_drop_nav_icon(element)
    return removed


def _crisp_find_header(container):
    """
    Returns the header division of a page as an Html element, or None
    when the document states no header. The division carries the header
    identifier of the legacy report, and the search descends into the
    nested elements of the document.
    """
    for index in range(len(container)):
        element = container[index]
        if not _crisp_is_element(element):
            continue
        if 'id="header"' in element.attr.lower().replace(" ", ""):
            return element
        found = _crisp_find_header(element)
        if found is not None:
            return found
    return None


def _crisp_is_gototop(element):
    """
    Returns True when an element is the return-to-top control of the
    legacy report, which is a button that states the gototop identifier.
    """
    if isinstance(element, Html):
        if element.tag.lower() != "button":
            return False
        return 'id="gototop"' in element.attr.lower().replace(" ", "")
    return False


def _crisp_fix_gototop(container, label):
    """
    Settles the return-to-top control of the legacy report: the control
    states its type and its accessible name, states no tooltip, and its
    triangle leaves the accessibility tree. Returns the number of
    controls settled, descending into the nested elements of the
    document.
    """
    fixed = 0
    for index in range(len(container)):
        element = container[index]
        if _crisp_is_gototop(element):
            svg = Html(
                "svg",
                Html("polygon", points="0,100 100,100, 50,10"),
                viewBox="0 0 100 100",
                class_="triangle",
                inline=False,
                **{"aria-hidden": "true"},
            )
            container[index] = Html(
                "button",
                svg,
                id="gototop",
                onclick="GoToTop()",
                type="button",
                **{"aria-label": html_escape(label)},
            )
            fixed += 1
            continue
        if isinstance(element, Html):
            fixed += _crisp_fix_gototop(element, label)
    return fixed


# Pattern of the class attribute of an element.
_CRISP_CLASS_PATTERN = re.compile(r'class\s*=\s*"([^"]*)"', re.IGNORECASE)

# Tags that state a heading beneath the title of the site, and the class of
# the markup of an authorial note, whose headings belong to the note rather
# than to the outline of the page.
CRISP_HEADING_TAGS = ("h2", "h3", "h4", "h5", "h6")
CRISP_AUTHORIAL_CLASS = "grampsstylednote"


def _crisp_is_element(value):
    """
    Returns True when a value is an element of the document that states an
    opening tag, so a helper reads the tag and the attributes of a node
    that carries them rather than of an empty node or a line of text. An
    empty node holds no opening tag, and the tag and the attribute
    properties of the library resolve through the first item of the node.
    """
    if not isinstance(value, Html):
        return False
    if not value:
        return False
    return bool(str(value[0]).strip())


def _crisp_find_by_id(container, ident):
    """
    Returns the first element of a document that states an identifier, or
    None when the document states no such element. The search descends
    into the nested elements of the document.
    """
    marker = 'id="' + ident + '"'
    for index in range(len(container)):
        element = container[index]
        if not _crisp_is_element(element):
            continue
        if marker in element.attr.lower().replace(" ", ""):
            return element
        found = _crisp_find_by_id(element, ident)
        if found is not None:
            return found
    return None


def _crisp_states_class(element, name):
    """
    Returns True when an element states a class name.
    """
    if not _crisp_is_element(element):
        return False
    match = _CRISP_CLASS_PATTERN.search(element.attr)
    if match is None:
        return False
    return name in match.group(1).split()


def _crisp_drop_empty_copyright(footer):
    """
    Removes the copyright paragraph of a footer that states no text, so
    a site without an author states no empty closing line.
    """
    if not _crisp_is_element(footer):
        return
    for element in list(footer):
        if not _crisp_is_element(element):
            continue
        attr = element.attr.lower().replace(" ", "")
        if 'id="copyright"' not in attr:
            continue
        text = "".join(str(child) for child in element[1:-1])
        if not text.strip():
            footer.remove(element)


def _crisp_settle_landmark(element, tag):
    """
    States an element with a landmark tag. An element that already states
    the tag keeps the markup that it holds, and a page that states no such
    element keeps its own structure.
    """
    if not _crisp_is_element(element):
        return
    if element.tag.lower() != tag:
        element.tag = tag


def _crisp_states_skip_link(container):
    """
    Returns True when a container already states the skip link of the
    site. The search descends into the nested elements of the container.
    """
    for index in range(len(container)):
        element = container[index]
        if _crisp_states_class(element, "crisp-skip-link"):
            return True
        if _crisp_is_element(element) and _crisp_states_skip_link(element):
            return True
    return False


def _crisp_lead_with_skip_link(outerwrapper, skip_link):
    """
    States the skip link as the first child of the outer wrapper of a
    page, so the first control of a page opens the content of the page
    rather than the header and the tabs above it.
    """
    if not _crisp_is_element(outerwrapper):
        return
    if _crisp_states_skip_link(outerwrapper):
        return
    outerwrapper.insert(1, skip_link)


def _crisp_wrap_main(outerwrapper):
    """
    States the content of a page as its main landmark. The content
    division of a page is the direct child of the outer wrapper that
    states the content class, and a page that already states the
    landmark keeps it.
    """
    if not _crisp_is_element(outerwrapper):
        return
    for index in range(len(outerwrapper)):
        element = outerwrapper[index]
        if not _crisp_is_element(element):
            continue
        if element.tag.lower() == "main":
            return
        if element.tag.lower() != "div":
            continue
        if not _crisp_states_class(element, "content"):
            continue
        outerwrapper[index] = Html(
            "main", element, id="crisp-main", tabindex="-1"
        )
        return


def _crisp_collect_headings(container, headings):
    """
    Appends every heading element of a container to a list, descending into
    the nested elements of the container. A script and a style block state
    markup rather than content, and the text of an authorial note keeps the
    headings that the genealogist wrote, so neither holds a place in the
    outline of the page.
    """
    for index in range(len(container)):
        element = container[index]
        if not _crisp_is_element(element):
            continue
        tag = element.tag.lower()
        if tag in ("script", "style", "template"):
            continue
        if _crisp_states_class(element, CRISP_AUTHORIAL_CLASS):
            continue
        if tag in CRISP_HEADING_TAGS:
            headings.append(element)
        _crisp_collect_headings(element, headings)


def _crisp_settle_headings(page):
    """
    States the outline of a page as a sequence that descends one level at a
    time from the title of the site. A page whose content states no title
    of its own begins at the second level, so the first heading of a
    section reads one step beneath the title of the site rather than two
    steps beneath a heading that the page never states. A page that states
    its own title already begins at the second level and keeps every level
    of its outline.
    """
    main = _crisp_find_by_id(page, "crisp-main")
    if main is None:
        return
    headings = []
    _crisp_collect_headings(main, headings)
    if not headings:
        return
    lowest = min(int(element.tag[1]) for element in headings)
    if lowest <= 2:
        return
    offset = lowest - 2
    for element in headings:
        level = int(element.tag[1]) - offset
        element.tag = "h%d" % max(2, level)


def _crisp_settle_landmarks(page, skip_link):
    """
    States the landmarks of a document: the skip link opens the outer
    wrapper, the header and the footer read as landmark elements, and the
    content of the page reads as its main landmark. Every step is
    idempotent, so a page that already states its landmarks keeps them.
    """
    outerwrapper = _crisp_find_by_id(page, "outerwrapper")
    _crisp_settle_landmark(_crisp_find_by_id(page, "header"), "header")
    _crisp_settle_landmark(_crisp_find_by_id(page, "footer"), "footer")
    _crisp_lead_with_skip_link(outerwrapper, skip_link)
    _crisp_wrap_main(outerwrapper)


def crisp_stylesheet_url(page, cal=0):
    """
    Returns the address of the stylesheet of the site as a page states
    it. The address honours the depth of the page, the language folders of
    the site, and the content management prefix of the report, so a page
    at any depth reaches the one sheet of the site. A page of the
    calendar states the number of folders that separate it from the root
    of the site, and a page of a language states the folder of that
    language above the folders of the calendar.
    """
    sub_cal = cal + 1 if cal > 0 else 1
    if getattr(page, "usecms", False):
        fname = CRISP_CSS_PATH
    elif getattr(page, "the_lang", None):
        fname = "/".join([".."] * sub_cal + [CRISP_CSS_PATH])
    elif cal > 0:
        fname = "/".join([".."] * cal + [CRISP_CSS_PATH])
    else:
        fname = CRISP_CSS_PATH
    return page.report.build_url_fname(fname, None, page.uplink)


def crisp_script_url(page, cal=0):
    """
    Returns the address of the script of the site as a page states it.
    The address honours the depth of the page, the language folders of
    the site, and the content management prefix of the report, in step
    with the address of the stylesheet, so a page at any depth reaches
    the one script file of the site.
    """
    sub_cal = cal + 1 if cal > 0 else 1
    if getattr(page, "usecms", False):
        fname = CRISP_JS_PATH
    elif getattr(page, "the_lang", None):
        fname = "/".join([".."] * sub_cal + [CRISP_JS_PATH])
    elif cal > 0:
        fname = "/".join([".."] * cal + [CRISP_JS_PATH])
    else:
        fname = CRISP_JS_PATH
    return page.report.build_url_fname(fname, None, page.uplink)


def crisp_site_image_url(page, fname, cal=0):
    """
    Returns the address of one header brand image as a page states it.
    The address honours the depth of the page, the language folders of
    the site, and the content management prefix of the report, in step
    with the address of the stylesheet, so a page at any depth reaches
    the image that the site copies into its images folder.
    """
    rel_path = "images/" + quote(fname, safe="-_.~()")
    sub_cal = cal + 1 if cal > 0 else 1
    if getattr(page, "usecms", False):
        target = rel_path
    elif getattr(page, "the_lang", None):
        target = "/".join([".."] * sub_cal + [rel_path])
    elif cal > 0:
        target = "/".join([".."] * cal + [rel_path])
    else:
        target = rel_path
    return page.report.build_url_fname(target, None, page.uplink, image=True)


# =========================================================================
#
# Heatmap address. A heatmap page resolves beneath two folder levels that
# the report derives from the last two characters of its name, so a name
# of fewer than two characters states no address. The site resolves every
# filter name to a slug instead: the absent marker for an empty name and
# a trailing underscore for a name of one character, so a surname and a
# tag of any spelling reach a page of their own.
#
# =========================================================================

_CRISP_HEAT_ABSENT = "absent"


def _crisp_heat_slug(text):
    """
    Returns the name that the address of a heatmap page states for a
    filter name. The name keeps no whitespace, an absent name and a name
    that stands for a record without a surname resolve to the absent
    marker, and a name of one character gains a trailing underscore, so
    the two folder levels of a heatmap address resolve for every filter
    name that the report states.
    """
    if text is None or _crisp_surname_absent(text):
        return _CRISP_HEAT_ABSENT
    name = "".join(str(text).split())
    if not name:
        return _CRISP_HEAT_ABSENT
    if len(name) == 1:
        return name + "_"
    return name


def _crisp_alpha_nav_aria(menu_item, section_label, translator):
    """
    Returns the accessible name of one entry of an alphabet bar. An entry
    that names a record without a surname, or a marker of more than one
    character, states the section before the label, a single letter
    states the sentence that names its bucket, and no entry states a
    tooltip.
    """
    if menu_item == _CRISP_UNKNOWN_MARKER or len(menu_item) > 1:
        if section_label:
            raw_aria = "%s: %s" % (section_label, menu_item)
        else:
            raw_aria = menu_item
    elif section_label:
        raw_aria = translator.gettext(
            "%(section)s beginning %(letter)s"
        ) % {"section": section_label, "letter": menu_item}
    else:
        raw_aria = translator.gettext(
            "Entries beginning %s"
        ) % menu_item
    return html_escape(raw_aria)


def _crisp_alpha_nav_page_target(new_page, extension, cols):
    """
    Returns the name of the page that one column of an alphabet bar
    reaches together with the extension of that page. A caller that
    names no extension for the page falls back to the extension that it
    states for the site.
    """
    new_index, page_ext = os.path.splitext(new_page)
    if page_ext == "":
        page_ext = extension
    if cols != 0:
        next_name = new_index + str(cols)
    else:
        next_name = new_index
    return next_name, page_ext


def _crisp_alpha_nav_link_item(
    menu_item,
    dup_index,
    section_label,
    current,
    new_page,
    ext,
    prefix,
    output,
    translator,
):
    """
    Returns one entry of an alphabet bar together with the duplicate
    suffix that the next entry carries, and appends the label of the
    entry to the labels that the bar already states. An entry that
    repeats a label states its duplicate suffix, an entry of a page that
    the bar reaches states its address, an entry of the page itself
    states the prefix of its fragment, and an entry of the current
    section states the class and the current marker of its row.
    """
    if menu_item == " ":
        menu_item = "&nbsp;"
    cols = len(output)
    link = menu_item
    if menu_item in output:
        link = "%s (%i)" % (menu_item, dup_index)
        dup_index += 1
    output.append(menu_item)

    aria_label = _crisp_alpha_nav_aria(menu_item, section_label, translator)

    check_cs = False
    if new_page:
        next_name, extension = _crisp_alpha_nav_page_target(
            new_page, ext, cols
        )
        hyper = Html(
            "a",
            menu_item,
            href="%s%s" % (next_name, extension),
            **{"aria-label": aria_label},
        )
        if current.split("_")[0] == next_name:
            check_cs = 'class = "CurrentSection"'
    else:
        hyper = Html(
            "a",
            menu_item,
            href="#%s%s" % (prefix, link),
            **{"aria-label": aria_label},
        )
    if check_cs:
        hyper.attr = hyper.attr + ' aria-current="page"'
        return Html("li", hyper, attr=check_cs, inline=True), dup_index
    return Html("li", hyper, inline=True), dup_index


def _crisp_alphabet_navigation(
    sorted_alpha_index,
    rlocale=glocale,
    current=None,
    rtl=False,
    new_page=False,
    ext=None,
    prefix="",
    section_label="",
):
    """
    Returns the alphabet navigation bar of a directory page, or None
    when the index states no letter. Every entry states its duplicate
    suffix, its address, its current section class, its accessible name,
    and its visible label, and no entry states a tooltip attribute. An
    in-page entry states the prefix of its fragment before the bucket
    label, so a page that carries several alphabet bars anchors each bar
    to its own records. A caller that names its section states that
    section in the accessible name of every entry, so a screen reader
    reads the letter in the context of the directory that it reaches.
    """
    if not sorted_alpha_index:
        return None

    num_ltrs = len(sorted_alpha_index)
    num_of_cols = num_ltrs
    num_of_rows = 1

    translator = _crisp_get_translator(rlocale)
    alphabet_label = translator.gettext("Alphabetical index")

    with Html(
        "nav", id=rtl, **{"aria-label": alphabet_label}
    ) as alphabetnavigation:
        index = 0
        output = []
        dup_index = 0
        for _dummy_row in range(num_of_rows):
            unordered = Html("ul", class_=rtl)

            cols = 0
            while cols <= num_of_cols and index < num_ltrs:
                menu_item = sorted_alpha_index[index]
                next_elem, dup_index = _crisp_alpha_nav_link_item(
                    menu_item,
                    dup_index,
                    section_label,
                    current,
                    new_page,
                    ext,
                    prefix,
                    output,
                    translator,
                )
                unordered.extend(next_elem)

                index += 1
                cols += 1
            num_of_rows -= 1

            alphabetnavigation += unordered

    return alphabetnavigation


def _crisp_partial_navigation(
    partial_index,
    rlocale=glocale,
    current=None,
    rtl=False,
    new_page=False,
    ext=None,
):
    """
    Returns the partial navigation bar of a directory page that spans
    several index pages, or None when the index states no part. Every
    entry states its own page address, its current section class, and an
    accessible name that states the part alone, so a screen reader does
    not read the arrow symbol, and no entry states a tooltip attribute.
    """
    if not partial_index:
        return None

    num_pages = len(partial_index)
    num_of_rows = 1

    translator = _crisp_get_translator(rlocale)
    page_label = translator.gettext("Page index")

    with Html(
        "nav", id=rtl, class_="pnav", **{"aria-label": page_label}
    ) as partialnavigation:
        index = 0
        for _dummy_row in range(num_of_rows):
            unordered = Html("ul", class_=rtl)

            while index < num_pages:
                dummy_handle, name = partial_index[index]
                aria_label = html_escape(name)
                check_cs = False
                if new_page:
                    new_index, extension = os.path.splitext(new_page)
                    if extension == "":
                        extension = ext
                    if index == 0:
                        next_name = new_index
                        hyper = Html(
                            "a",
                            name + " \u27a1 ",
                            href="%s" % new_index + extension,
                            **{"aria-label": aria_label},
                        )
                    else:
                        next_name = new_index + "_%d" % index
                        hyper = Html(
                            "a",
                            name + " \u27a1 ",
                            href="%s" % new_index + "_%d" % index + extension,
                            **{"aria-label": aria_label},
                        )
                    if current == next_name:
                        check_cs = True
                    temp_cs = 'class = "CurrentSection"'
                    check_cs = temp_cs if check_cs else False
                else:
                    hyper = Html(
                        "a",
                        name,
                        href="#%s" % "link",
                        **{"aria-label": aria_label},
                    )
                if check_cs:
                    hyper.attr = hyper.attr + ' aria-current="page"'
                    next_elem = Html("li", hyper, attr=check_cs, inline=True)
                else:
                    next_elem = Html("li", hyper, inline=True)
                unordered.extend(next_elem)

                index += 1
            num_of_rows -= 1
            partialnavigation += unordered
    return partialnavigation


# =========================================================================
#
# Note content. The text of a note belongs to the record, not to the site:
# a genealogist may state any family, size, weight, decoration, or colour
# in it, and the page states its own type and colour only where the note
# states none. The markup of a note therefore reaches the page as the
# record states it, and no declaration of it is rewritten at the seam.
#
# =========================================================================


def _crisp_strip_title_attributes(node):
    """
    Removes every title attribute from an HTML fragment tree, so a note
    that a record states with a tooltip reaches the page without one. An
    Html node states its opening tag and attributes at index 0, so the
    walk reaches the tag of every node and the string fragments of a note
    alike.
    """
    if isinstance(node, Html):
        for index in range(len(node)):
            child = node[index]
            if isinstance(child, Html):
                _crisp_strip_title_attributes(child)
            elif isinstance(child, str) and "title=" in child:
                node[index] = re.sub(
                    r'\s+title\s*=\s*(?:"[^"]*"|\'[^\']*\')',
                    "",
                    child,
                )
    elif isinstance(node, str) and "title=" in node:
        node = re.sub(
            r'\s+title\s*=\s*(?:"[^"]*"|\'[^\']*\')',
            "",
            node,
        )
    return node


_CRISP_EXTERNAL_ANCHOR = re.compile(r"<a\b[^>]*>", re.IGNORECASE)


def _crisp_is_external_http_url(href):
    """
    Returns True when an address is an external web address, which is an
    http or https address that a link states as a string. A mail
    address, a file transfer address, a relative address, and any other
    value state False.
    """
    if not isinstance(href, str):
        return False
    return href.strip().lower().startswith(("http://", "https://"))


def _crisp_external_anchor_tags(markup):
    """
    Returns a fragment of markup in which every anchor that states an
    external web address carries the attributes that open the address in
    a new browser tab. An anchor that already states a target or a
    referrer policy keeps it, so a note that formats its own link
    decides the tab of that link.
    """

    def mark(match):
        tag = match.group(0)
        if not re.search(
            r'\bhref\s*=\s*["\']?https?://', tag, re.IGNORECASE
        ):
            return tag
        lower = tag.lower()
        extra = ""
        if not re.search(r"\btarget\s*=", lower):
            extra += ' target="_blank"'
        if not re.search(r"\brel\s*=", lower):
            extra += ' rel="noopener noreferrer"'
        if not extra:
            return tag
        return tag[:-1] + extra + ">"

    return _CRISP_EXTERNAL_ANCHOR.sub(mark, markup)


def _crisp_apply_ext_links_to_tree(node):
    """
    Marks every anchor of an HTML fragment tree that states an external
    web address with the attributes that open the address in a new
    browser tab, so a footer note and a styled note reach the browser
    with a stated tab and referrer policy. The walk reaches the opening
    tag of an Html node and the string fragments that a note states
    alike, and an anchor that states no external web address keeps its
    tag.
    """
    if isinstance(node, Html):
        for index in range(len(node)):
            child = node[index]
            if isinstance(child, Html):
                _crisp_apply_ext_links_to_tree(child)
            elif isinstance(child, str) and "<a" in child.lower():
                node[index] = _crisp_external_anchor_tags(child)
    elif isinstance(node, str) and "<a" in node.lower():
        node = _crisp_external_anchor_tags(node)
    return node


# =========================================================================
#
# Citation and source hooks. Source columns present the bibliography
# targets of an object together with the targets of the reference that
# points at it. Every distinct link target is emitted once, in source
# order, as a comma separated line of links.
#
# =========================================================================

def _crisp_citation_ids(self, citation_handle_list):
    """
    Returns the bibliography link targets of a citation handle list,
    emitting every target once and preserving the source order. A target
    resolves to the bibliography entry of the source together with the
    reference key, so citations of the same entry share one link.
    """
    idents = []
    seen = set()
    for citation_handle in citation_handle_list or []:
        citation = self.r_db.get_citation_from_handle(citation_handle)
        if not citation:
            continue
        index, key = self.bibli.add_reference(citation)
        ident = "%d%s" % (index + 1, key)
        if ident in seen:
            continue
        seen.add(ident)
        idents.append(ident)
    return idents


def _crisp_citation_entries_meta(self, citation_handle_list):
    """
    Returns the bibliography link targets of a citation handle list
    together with the title of the source of each target, emitting every
    target once and preserving the source order. A target resolves to
    the bibliography entry of the source together with the reference
    key, and the title of the source of the citation names the link of
    the target, so the accessible name of the link reads the source that
    the marker reaches.
    """
    entries = []
    seen = set()
    for citation_handle in citation_handle_list or []:
        citation = self.r_db.get_citation_from_handle(citation_handle)
        if not citation:
            continue
        index, key = self.bibli.add_reference(citation)
        ident = "%d%s" % (index + 1, key)
        if ident in seen:
            continue
        seen.add(ident)
        title = ""
        try:
            source = self.r_db.get_source_from_handle(
                citation.get_reference_handle()
            )
        except (AttributeError, TypeError):
            source = None
        if source is not None:
            title = (source.get_title() or "").strip()
        entries.append((ident, title))
    return entries


def _crisp_source_label(self, count):
    """
    Returns the label of a source line, stated in the singular for one
    citation and in the plural for several.
    """
    if count == 1:
        return self._("Source")
    return self._("Sources")


def _crisp_citation_count_label(self, count):
    """
    Returns the count of a bibliography as a parenthesized number, such
    as (3), so the band of the card states the number of the entries
    that it holds.
    """
    return self._("(%d)") % count


def _crisp_parse_event_remap(raw):
    """
    Returns the event type replacements of an option as a dictionary from
    a stated type in lower case to the label that replaces it. An item
    states the source type and its replacement around one equals sign,
    and items separate on a comma or a semicolon.
    """
    remap = {}
    for item in re.split(r"[,;]", raw or ""):
        if "=" not in item:
            continue
        source, replacement = item.split("=", 1)
        source = source.strip()
        replacement = replacement.strip()
        if source and replacement:
            remap[source.casefold()] = replacement
    return remap


def _crisp_parse_event_hide(raw):
    """
    Returns the event types that an option omits as a set of lower case
    names. Items separate on a comma or a semicolon.
    """
    hidden = set()
    for item in re.split(r"[,;]", raw or ""):
        item = item.strip()
        if item:
            hidden.add(item.casefold())
    return hidden


def _crisp_parse_tag_hide(raw):
    """
    Returns the tag names that an option omits as a set of lower case
    names. Items separate on a comma or a semicolon.
    """
    hidden = set()
    for item in re.split(r"[,;]", raw or ""):
        item = item.strip()
        if item:
            hidden.add(item.casefold())
    return hidden


def _crisp_anchor(label, position, anchors):
    """
    Returns a document unique anchor for a directory card. The label is
    reduced to its ASCII letters and digits, and a numeric suffix is
    appended when the reduced form is already present in anchors.
    """
    stem = "".join(
        [char for char in label if char.isascii() and char.isalnum()]
    )
    if not stem:
        stem = "%02d" % position
    anchor = "cluster-%s" % stem
    suffix = 2
    while anchor in anchors:
        anchor = "cluster-%s-%d" % (stem, suffix)
        suffix += 1
    anchors.add(anchor)
    return anchor


# =========================================================================
#
# Media kinds. A media record states a MIME type and a file, and the site
# resolves the two into one kind: an image opens in the viewer, a video or
# an audio file opens in a control of the browser, a document opens its own
# page, and a record whose file has moved states the missing icon rather
# than a broken frame.
#
# =========================================================================

_CRISP_IMAGE_EXTS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".bmp",
    ".tif",
    ".tiff",
)

# Image formats that state a page of their own rather than a picture that
# a browser draws. A DjVu file carries a scanned page and a browser states
# no image for it, so the site publishes it as a document.
_CRISP_NON_BROWSER_IMAGE_MIMES = frozenset(
    ("image/vnd.djvu", "image/x-djvu", "image/djvu")
)


def _crisp_is_browser_image(mime_type, path=""):
    """
    Returns whether a browser states an image file as a picture. A DjVu
    file states a document whatever its MIME type or file name, and every
    other file follows its MIME type, or its file name where the record
    states no MIME type.
    """
    mime = (mime_type or "").strip().lower()
    ext = os.path.splitext(path or "")[1].lower()
    if mime in _CRISP_NON_BROWSER_IMAGE_MIMES or ext == ".djvu":
        return False
    if mime:
        return mime.startswith("image")
    return ext in _CRISP_IMAGE_EXTS

_CRISP_MEDIA_ICONS = {
    "audio": "crisp-media-audio.svg",
    "video": "crisp-media-video.svg",
    "document": "crisp-media-document.svg",
    "missing": "crisp-media-missing.svg",
}

# Source of the viewer image while no file is open. The viewer fills the
# source when a reader opens a file and returns to this one when it
# closes, so the image states a valid source at rest and in motion. The
# value is a transparent one-pixel GIF.
_CRISP_BLANK_IMG = (
    "data:image/gif;base64,"
    "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
)


def _crisp_media_kind(mime_type, path, target_exists):
    """
    Returns the kind of a media record as one of image, video, audio,
    document, or missing. A record whose file the site cannot reach is
    missing, a record that states an image MIME type or an image file name
    is an image, and the MIME type of the record resolves the remaining
    kinds. A record without a MIME type and without an image file name is
    a document, and a DjVu file states a document whatever its MIME type
    or file name.
    """
    if not target_exists:
        return "missing"
    mime = (mime_type or "").strip().lower()
    ext = os.path.splitext(path or "")[1].lower()
    if mime in _CRISP_NON_BROWSER_IMAGE_MIMES or ext == ".djvu":
        return "document"
    if mime.startswith("image") or (not mime and ext in _CRISP_IMAGE_EXTS):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "document"


_CRISP_MEDIA_FORMAT_EXTS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".gif": "GIF",
    ".webp": "WebP",
    ".svg": "SVG",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".bmp": "BMP",
    ".avif": "AVIF",
    ".pdf": "PDF",
    ".djvu": "DjVu",
    ".txt": "TXT",
    ".doc": "DOC",
    ".docx": "DOCX",
    ".rtf": "RTF",
    ".odt": "ODT",
    ".csv": "CSV",
    ".mp3": "MP3",
    ".wav": "WAV",
    ".flac": "FLAC",
    ".ogg": "OGG",
    ".m4a": "M4A",
    ".mp4": "MP4",
    ".mov": "MOV",
    ".webm": "WebM",
    ".mkv": "MKV",
    ".avi": "AVI",
}

_CRISP_MEDIA_FORMAT_MIMES = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/gif": "GIF",
    "image/webp": "WebP",
    "image/svg+xml": "SVG",
    "image/tiff": "TIFF",
    "application/pdf": "PDF",
    "image/vnd.djvu": "DjVu",
    "image/x-djvu": "DjVu",
    "image/djvu": "DjVu",
    "text/plain": "TXT",
    "audio/mpeg": "MP3",
    "video/mp4": "MP4",
}


def _crisp_media_format_label(mime_type, path=""):
    """
    Returns a short format label of a media record, such as JPEG or
    DjVu. The file extension of the record decides the label first, so a
    record whose MIME type is unknown still states its format. A short
    alphanumeric extension states itself in upper case. A record without
    a usable extension falls back to the known MIME type of the file and
    then to the MIME type that the record states. A record that states
    no format states an empty label.
    """
    ext = os.path.splitext((path or "").strip())[1].lower()
    if ext in _CRISP_MEDIA_FORMAT_EXTS:
        return _CRISP_MEDIA_FORMAT_EXTS[ext]
    short = ext[1:] if ext.startswith(".") else ext
    if 1 <= len(short) <= 6 and short.isascii() and short.isalnum():
        return short.upper()
    mime = (mime_type or "").strip()
    lowered = mime.lower()
    if lowered in _CRISP_MEDIA_FORMAT_MIMES:
        return _CRISP_MEDIA_FORMAT_MIMES[lowered]
    if not mime or lowered == "unknown":
        return ""
    return mime


def _crisp_media_mime(photo):
    """
    Returns the MIME type that a media record states for its file. A
    record that states no MIME type or the unknown placeholder for a DjVu
    file states the MIME type of a DjVu document, and a record that states
    the unknown placeholder for another file states no MIME type.
    """
    mime = (photo.get_mime_type() or "").strip()
    path = (photo.get_path() or "").strip()
    lowered = mime.lower()
    if (not mime or lowered == "unknown") and path.lower().endswith(".djvu"):
        return "image/vnd.djvu"
    if lowered == "unknown":
        return ""
    return mime


def _crisp_media_icon_name(kind):
    """
    Returns the file name of the icon that states one media kind.
    """
    return _CRISP_MEDIA_ICONS.get(kind, "crisp-media-document.svg")


_CRISP_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_CRISP_SVG_MIMES = frozenset(("image/svg+xml",))
_CRISP_GIF_GCE = b"\x21\xf9\x04"


def _crisp_png_has_trns(handle):
    """
    Returns True when a PNG chunk stream states a transparent colour
    before the image data of the file.
    """
    handle.seek(8)
    while True:
        header = handle.read(8)
        if len(header) < 8:
            return False
        length = int.from_bytes(header[:4], "big")
        chunk_type = header[4:8]
        if chunk_type in (b"IDAT", b"IEND"):
            return False
        if chunk_type == b"tRNS":
            return True
        handle.seek(length + 4, os.SEEK_CUR)


def _crisp_webp_has_alpha(handle):
    """
    Returns True when a WebP file states an alpha flag or an alpha
    chunk.
    """
    handle.seek(12)
    while True:
        header = handle.read(8)
        if len(header) < 8:
            return False
        chunk_id = header[:4]
        size = int.from_bytes(header[4:8], "little")
        if chunk_id == b"ALPH":
            return True
        if chunk_id == b"VP8X":
            flags = handle.read(1)
            if not flags:
                return False
            return (flags[0] & 0x10) != 0
        handle.seek(size + (size & 1), os.SEEK_CUR)


def _crisp_gif_has_transparency(data):
    """
    Returns True when a GIF stream states a transparent colour in one of
    its graphic control extensions.
    """
    index = data.find(_CRISP_GIF_GCE)
    while index != -1:
        packed_at = index + 3
        if packed_at < len(data) and (data[packed_at] & 0x01):
            return True
        index = data.find(_CRISP_GIF_GCE, index + 1)
    return False





def _crisp_image_has_transparency(full_path, mime_type=""):
    """
    Returns True when an image file states transparency, so the surfaces
    of the site state no frame around it. An SVG file always states
    transparency, a PNG file states an alpha channel or a transparent
    palette colour, a WebP file states an alpha flag or an alpha chunk,
    and a GIF file states a transparent colour in its graphic control
    extension. Every other format states no transparency.
    """
    mime = (mime_type or "").strip().lower()
    vector = (full_path or "").lower().endswith(".svg")
    if vector or mime in _CRISP_SVG_MIMES:
        return True
    if not full_path or not os.path.isfile(full_path):
        return False
    try:
        with open(full_path, "rb") as handle:
            head = handle.read(64)
            if head.startswith(_CRISP_PNG_SIGNATURE):
                if len(head) < 26:
                    return False
                color_type = head[25]
                if color_type in (4, 6):
                    return True
                if color_type in (0, 2, 3):
                    return _crisp_png_has_trns(handle)
                return False
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                return _crisp_webp_has_alpha(handle)
            if head.startswith((b"GIF87a", b"GIF89a")):
                extra = handle.read(65536 - len(head))
                return _crisp_gif_has_transparency(head + extra)
    except (OSError, ValueError):
        return False
    return False


_CRISP_YEAR_RE = re.compile(r"^(\d{4})\b")

_CRISP_INTERNAL_ATTRS = frozenset(("resn",))
# Schemes that a page never states as the target of a link.
_CRISP_SCRIPT_SCHEMES = ("javascript:", "data:", "vbscript:")
# Schemes that a page states as the target of a link.
_CRISP_WEB_SCHEMES = (
    "http://",
    "https://",
    "ftp://",
    "ftps://",
    "mailto:",
)


def _crisp_visible_attr(attr):
    """
    Returns True when an attribute of a record states a fact that the
    site publishes. A schema tag of the GEDCOM import, such as the
    restriction tag of a record, states no fact of the record, and a
    custom tag that opens with an underscore states a private identifier
    of the file rather than a fact.
    """
    raw_type = (
        attr.get_type().xml_str() or str(attr.get_type()) or ""
    ).strip()
    if not raw_type:
        return False
    if raw_type.casefold() in _CRISP_INTERNAL_ATTRS:
        return False
    return not raw_type.startswith("_")


def _crisp_media_bucket(title):
    """
    Returns the bucket label of a media title together with the sort key
    that orders the buckets of a page. A title that opens with a four
    digit year groups into the decade of that year, so 1841 states the
    label 1840s. A title that opens with a letter groups under the
    uppercase form of that letter. A title that opens with any other
    character groups under the symbol label, and a record without a
    title groups under the untitled label, which reads last.
    """
    raw = (title or "").strip()
    if not raw:
        return ("[untitled]", (3, "[untitled]"))
    match = _CRISP_YEAR_RE.match(raw)
    if match:
        decade = (int(match.group(1)) // 10) * 10
        return ("%04ds" % decade, (0, decade))
    first_char = raw[0]
    if first_char.isalpha():
        letter = first_char.upper()
        return (letter, (1, letter))
    return ("#", (2, "#"))


# =========================================================================
#
# DNA evidence. The site reads the DNA associations of a record from the
# standard person reference list of Gramps, so a match is the relation
# that the reference states together with the evidence that its
# citations and its notes carry. The helpers resolve the shared
# centimorgans, the longest segment, the segment count, and the testing
# service from that text, so a record that states its match on any of
# those lines states the evidence that the directory ranks.
#
# =========================================================================

# The testing services that the site names, with the spellings that a
# record states for each one. The service resolves from the second line
# of the block that leads a DNA note, or from the bracketed word of the
# relation of an association, so the line is matched whole: a spelling
# that this table does not hold states no service. A chip generation
# that trails a name is dropped before the match, and a label that a
# comparison service wrote for an imported kit resolves through its own
# code. An upload site is where kits meet rather than who tested the
# kit, so it states no service of its own.
_CRISP_DNA_PROVIDERS = (
    ("AncestryDNA", ("ancestrydna", "ancestry.com", "ancestry")),
    ("23andMe", ("23andme", "23 and me", "23&me", "23etmoi", "23 et moi")),
    (
        "FamilyTreeDNA",
        ("familytreedna", "family tree dna", "ftdna", "oxford (ftdna)"),
    ),
    ("MyHeritage", ("myheritage", "my heritage")),
    ("Living DNA", ("living dna", "livingdna")),
    ("Nebula", ("nebula",)),
    ("tellmeGen", ("tellmegen",)),
    ("Genera", ("genera",)),
    ("Genotek", ("genotek",)),
    ("Mein Erbe", ("mein erbe",)),
    ("NatGeo", ("natgeo", "national geographic")),
    ("Perkin Elmer", ("perkin elmer",)),
    ("Sequencing.com", ("sequencing.com",)),
    ("ToTheLetter DNA", ("totheletter dna", "totheletter")),
    ("FullDNA", ("fulldna", "full dna")),
    ("BH2BU", ("bh2bu",)),
)

# The services that the label of an imported kit states in its last
# letter. A phased kit and a miscellaneous kit state no service, so
# neither letter resolves to a name.
_CRISP_DNA_MIGRATION_LETTERS = {
    "a": "AncestryDNA",
    "m": "23andMe",
    "f": "FamilyTreeDNA",
    "t": "FamilyTreeDNA",
    "h": "MyHeritage",
}

# A label of an imported kit: a dashed label that ends in the letter of
# a service, and a tilde label that states the service by name.
_CRISP_DNA_MIGRATION_CODE_RE = re.compile(
    r"^migration\s*-\s*[a-z0-9]+\s*-\s*([a-z])$", re.IGNORECASE
)
_CRISP_DNA_MIGRATION_NAME_RE = re.compile(
    r"^migration\s*~\s*(.+)$", re.IGNORECASE
)

# A chip generation that trails the name of a service.
_CRISP_DNA_CHIP_RE = re.compile(
    r"^(?P<name>.+?)\s+v\d+\s*(?:chip)?$", re.IGNORECASE
)

# The labels that a picker writes where no company is known, and the
# shape of a chip generation stated alone, of an upload site stated
# alone, and of a label of an imported kit that names no company.
_CRISP_DNA_SLOT_LABELS = (
    "not set yet",
    "combined",
    "combined snps kit",
    "other",
    "other (enter name below)",
    "select a company or source",
)
_CRISP_DNA_BARE_CHIP_RE = re.compile(
    r"^v\d+\s*(?:chip)?$", re.IGNORECASE
)
_CRISP_DNA_UPLOAD_SITE_RE = re.compile(
    r"^gedmatch(?:\s+\w+)?$", re.IGNORECASE
)
_CRISP_DNA_MIGRATION_LABEL_RE = re.compile(
    r"^migration\s*[-~]", re.IGNORECASE
)
_CRISP_DNA_BARE_NUMBER_RE = re.compile(r"^\d+$")


def _crisp_is_service_slot(text):
    """
    Returns whether a line states the service slot of a note rather than
    the text of the note. The slot is blank, or it names a service, or it
    holds a label that a picker writes where no company is known: a chip
    generation or a bare number alone, an upload site alone, an imported
    label that names no company, and the placeholder of a picker. Any
    other line is the note of the record, so a sentence written in the
    slot prints rather than disappearing.
    """
    line = " ".join((text or "").split()).strip(" .,;:-")
    if not line:
        return True
    if (
        _CRISP_DNA_BARE_CHIP_RE.match(line)
        or _CRISP_DNA_BARE_NUMBER_RE.match(line)
        or _CRISP_DNA_UPLOAD_SITE_RE.match(line)
        or _CRISP_DNA_MIGRATION_LABEL_RE.match(line)
    ):
        return True
    return line.casefold() in _CRISP_DNA_SLOT_LABELS

# The label that a match states when its record names no service.
_CRISP_DNA_UNKNOWN_SERVICE = N_("Unknown")

# A shared centimorgan figure, a longest segment figure, a segment count,
# the relation of a match, and the marker of a DNA association.
_CRISP_CM_ANY_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*cM\b", re.IGNORECASE)
_CRISP_CM_LONGEST_RE = re.compile(
    r"longest[^0-9]{0,32}(\d+(?:[.,]\d+)?)\s*cM\b", re.IGNORECASE
)
_CRISP_DNA_SEGMENTS_RE = re.compile(r"(\d+)\s*segments?\b", re.IGNORECASE)
_CRISP_DNA_RELATION_RE = re.compile(r"\b(?:dna|cm)\b", re.IGNORECASE)
_CRISP_CM_MARKER_RE = re.compile(r"\d+(?:[.,]\d+)?\s*cM\b", re.IGNORECASE)

# A shared figure of a match together with the words that state it, so a
# citation label leaves behind only the prose that its figures do not
# state.
_CRISP_CM_PHRASE_RE = re.compile(
    r"(?:longest\s+(?:shared\s+)?(?:segment\s*)?)?"
    r"\d+(?:[.,]\d+)?\s*cM\b"
    r"|\b\d+\s*segments?\b",
    re.IGNORECASE,
)

# The tag that identifies a person whose test results or match exports
# were shared with the maintainer. An association alone states no kit.
_CRISP_DNA_KIT_TAG = "DNA"

# The attribute that permits a living kit sharer to publish under a label
# chosen by the maintainer instead of under the name of the person record.
_CRISP_DNA_PSEUDONYM_ATTR = "DNA Pseudonym"

# The attribute that states which testing service tested a kit and which
# matches the maintainer added by hand.
_CRISP_DNA_NOTE_ATTR = "DNA Note"

# The tag that states a record which DNA confirms as a relative whose
# documentary connection the tree does not state.
_CRISP_DNA_LINK_TAG = "Unplaced DNA match"

# The tag that withholds the DNA of a record from the site while the
# page of the record stays.
_CRISP_DNA_HIDE_TAG = "No DNA publication"


def _crisp_number(text):
    """
    Returns the number that a figure of shared centimorgans states. A
    decimal comma resolves to a decimal point, and a comma that groups
    thousands leaves the number whole.
    """
    raw = (text or "").strip()
    if "," in raw and "." not in raw:
        head, dummy_sep, tail = raw.partition(",")
        raw = head + "." + tail if len(tail) <= 2 else head + tail
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _crisp_cm_text(value):
    """
    Returns a centimorgan figure as the site states it: a whole number
    without a decimal part, and one decimal place otherwise.
    """
    if value is None:
        return ""
    if abs(value - round(value)) < 1e-09:
        return "%d cM" % int(round(value))
    return "%.1f cM" % value


def _crisp_dna_service(text):
    """
    Returns the testing service that one line states, or an empty string
    where the line states no service that the site names. The caller
    states the service line of the block that leads a note or the
    bracketed word of a relation, so the line is matched whole: spaces
    and punctuation resolve to one form, a chip generation that trails a
    name is dropped, and a label that a comparison service wrote for an
    imported kit resolves through its own letter. An upload site, a chip
    generation alone, a bare figure, and text of any other kind state no
    service.
    """
    line = " ".join((text or "").split()).strip(" .,;:-")
    if not line:
        return ""
    code = _CRISP_DNA_MIGRATION_CODE_RE.match(line)
    if code:
        return _CRISP_DNA_MIGRATION_LETTERS.get(code.group(1).casefold(), "")
    label = _CRISP_DNA_MIGRATION_NAME_RE.match(line)
    if label:
        line = label.group(1).strip(" .,;:-")
    folded = line.casefold()
    chip = _CRISP_DNA_CHIP_RE.match(folded)
    while chip:
        folded = chip.group("name").strip(" .,;:-")
        chip = _CRISP_DNA_CHIP_RE.match(folded)
    for name, spellings in _CRISP_DNA_PROVIDERS:
        if folded in spellings:
            return name
    return ""


def _crisp_relation_service(relation):
    """
    Returns the testing service that the relation of an association
    states in brackets, or an empty string where the relation states
    none. The relation carries the evidence of the match, so only the
    bracketed word belongs to the service.
    """
    for token in re.findall(r"\(([^()]*)\)", relation or ""):
        service = _crisp_dna_service(token)
        if service:
            return service
    return ""


def _crisp_with_role(role):
    """
    Returns the target handle and the relation that a back-reference role
    of a person association states, or None where the role states no
    association. The role carries the target handle, then a bar, then the
    relation of the reference, so the citation and the source cards name
    both participants and the evidence that the association states.
    """
    if not isinstance(role, str) or not role.startswith("with:"):
        return None
    target_handle, _sep, relation = role[5:].partition("|")
    return target_handle, relation


def _crisp_person_has_tag(db, person, name):
    """
    Returns whether a record carries a tag of the given name, resolved
    through the database that the caller states.
    """
    folded = (name or "").casefold()
    if not folded or person is None:
        return False
    for tag_handle in person.get_tag_list() or []:
        tag = db.get_tag_from_handle(tag_handle)
        if tag is None:
            continue
        if (tag.get_name() or "").casefold() == folded:
            return True
    return False


def _crisp_table_fields(line):
    """
    Returns the fields of one line of a pasted table, split at the tab
    where the line states one and at the comma otherwise.
    """
    raw = (line or "").strip()
    if not raw:
        return []
    if "\t" in raw:
        return [field.strip() for field in raw.split("\t")]
    return [field.strip() for field in raw.split(",")]


def _crisp_table_header(fields):
    """
    Returns the folded column names of a line that states the head of a
    match table, or None where the line states the columns of no table.
    A segment table names a chromosome, a start, an end, and the shared
    centimorgans. A research sheet names a shared centimorgan column and
    a column of segments or of the longest segment.
    """
    names = [
        re.sub(r"[^a-z0-9]", "", (field or "").casefold())
        for field in fields
    ]
    joined = " ".join(names)
    if "chromosome" in joined or "chr" in joined:
        if "start" in joined and ("end" in joined or "stop" in joined):
            return names
    centimorgan = any(
        name in ("sharedcm", "cm", "centimorgans") for name in names
    )
    segment = any("segment" in name for name in names)
    longest = any(
        "longest" in name or "largest" in name for name in names
    )
    if centimorgan or (segment and longest):
        return names
    return None


def _crisp_segment_row(fields):
    """
    Returns whether the fields of one line state a shared segment: a
    chromosome, the start and the end of the segment, the shared
    centimorgans, and the count of SNPs.
    """
    if len(fields) < 4:
        return False
    if not fields[1].isdigit() or not fields[2].isdigit():
        return False
    return _crisp_number(fields[3]) is not None


def _crisp_count_of(value):
    """
    Returns the count of segments that a field of a match table states,
    or None where the field states no count.
    """
    match = re.search(r"(\d+)", value or "")
    if match is None:
        return None
    return int(match.group(1))


def _crisp_cm_value(value):
    """
    Returns the centimorgan figure that a field of a match table states,
    or None where the field states no figure with a unit.
    """
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*cM\b", value or "", re.I)
    if match is None:
        return None
    return _crisp_number(match.group(1))


def _crisp_parse_research_row(names, fields):
    """
    Returns the figures that one row of a research sheet states beneath
    its header, or None where the row states none of them. The column of
    the shared centimorgans states the total, and the column of segments
    or of the longest segment states its figure by the unit that it
    names, so a column of either states a count or a segment length.
    """
    total = None
    longest = None
    segments = None
    for index, name in enumerate(names):
        if index >= len(fields):
            break
        value = fields[index]
        if not value:
            continue
        if total is None and name in ("sharedcm", "cm", "centimorgans"):
            total = _crisp_number(value)
            continue
        if (
            "segment" not in name
            and "longest" not in name
            and "largest" not in name
        ):
            continue
        segment_column = "segment" in name
        longest_column = "longest" in name or "largest" in name
        figure = _crisp_cm_value(value)
        if figure is not None:
            longest = figure
        elif segment_column:
            segments = _crisp_count_of(value)
        elif longest_column:
            longest = _crisp_number(value)
    if total is None and longest is None and segments is None:
        return None
    return {"cm": total, "longest": longest, "segments": segments}


def _crisp_bare_row(fields):
    """
    Returns the figures that a line of a note states without units: the
    first field as the shared centimorgans and the second as the segment
    count. The line states a bare row only when its first two fields are
    numbers alone, so a sentence with units, a segment table, and a row
    of a research sheet state no bare row of their own.
    """
    if len(fields) < 2 or len(fields) > 3:
        return None
    numbers = []
    for field in fields[:2]:
        if not re.fullmatch(r"\d+(?:[.,]\d+)?", field or ""):
            return None
        numbers.append(_crisp_number(field))
    if any(value is None for value in numbers):
        return None
    return {
        "cm": numbers[0],
        "longest": None,
        "segments": int(round(numbers[1])),
    }


def _crisp_skip_blank_lines(lines, index):
    """
    Returns the position of the first line that states text from a
    position in the lines of a note.
    """
    while index < len(lines) and not lines[index].strip():
        index += 1
    return index


def _crisp_note_table_rows(lines, index):
    """
    Returns the position of the first line beneath the table that leads
    a note, where every line of the table states a header or a segment.
    """
    while index < len(lines):
        row = _crisp_table_fields(lines[index])
        if not row:
            break
        if _crisp_table_header(row) is None and not _crisp_segment_row(
            row
        ):
            break
        index += 1
    return index


def _crisp_note_lead(lines, index):
    """
    Returns the position of the line beneath the block of figures that
    leads a note together with whether the note states such a block. A
    note that leads with a table states its header and its rows, and a
    note that leads with a line of figures or a sentence states that
    line alone.
    """
    fields = _crisp_table_fields(lines[index])
    if _crisp_table_header(fields) is not None or _crisp_segment_row(
        fields
    ):
        return _crisp_note_table_rows(lines, index), True
    if _crisp_bare_row(fields) is not None:
        return index + 1, True
    total, longest, _segments = _crisp_parse_cm_sentence(lines[index])
    if total is None and longest is None:
        return index, False
    return index + 1, True


def _crisp_note_block(text):
    """
    Returns the testing service that the second line of a note states and
    the text of the note beneath the block that leads it. A note leads
    with the figures of a match and then the service that tested the kit,
    one line each, and a note that states a table leads with its header
    and its rows. The second line is the service slot where it is blank,
    where it names a service, or where it holds a label that a picker
    writes in place of a company, so a sentence written beneath the
    figures prints as the note rather than disappearing. Every line after
    the block is the note of the record, and a note that holds the block
    alone states no text of its own.
    """
    lines = (text or "").splitlines()
    index = _crisp_skip_blank_lines(lines, 0)
    if index >= len(lines):
        return "", ""
    index, consumed = _crisp_note_lead(lines, index)
    service = ""
    if consumed and index < len(lines):
        candidate = lines[index]
        resolved = _crisp_dna_service(candidate)
        if resolved or _crisp_is_service_slot(candidate):
            service = resolved
            index += 1
    index = _crisp_skip_blank_lines(lines, index)
    return service, "\n".join(lines[index:]).strip()


def _crisp_note_remainder(text):
    """
    Returns the text of a note without the block of a match that leads
    it: the line of figures, the line that states the service alone, and,
    where the block states a table, its header and its rows. Every line
    after that block is the note of the record.
    """
    return _crisp_note_block(text)[1]


def _crisp_segment_totals(segments):
    """
    Returns the figures of a segment table: the total that its lines
    state, the longest of those lines, and the number of its lines.
    """
    total = 0.0
    longest = None
    for fields in segments:
        value = _crisp_number(fields[3])
        if value is None:
            continue
        total += value
        if longest is None or value > longest:
            longest = value
    return {
        "cm": total,
        "longest": longest,
        "segments": len(segments),
    }


def _crisp_match_row_kind(fields, header):
    """
    Returns the role of one line of a match table: the header of a
    research sheet, a row of a segment table, a row of values beneath a
    header of its width, or a line that states neither.
    """
    if _crisp_table_header(fields) is not None:
        return "header"
    if _crisp_segment_row(fields):
        return "segment"
    if header is not None and len(fields) == len(header):
        return "row"
    return "bare"


def _crisp_bare_row_once(bare, fields):
    """
    Returns the bare row that a line of a match states where the text
    has stated none yet, and the earlier row otherwise.
    """
    if bare is not None:
        return bare
    return _crisp_bare_row(fields)


def _crisp_parse_match_table(text):
    """
    Returns the figures of a match that a note or a citation page states
    as a table or as a bare row, or None where the text states neither. A
    segment table states one line per shared segment, and the total of
    the table is the sum of its lines, its longest segment the largest
    line, and its segment count the number of lines. A research sheet
    states a header that names its columns and one line of values beneath
    it, and a sheet that states rows of several matches states no figure
    of one match. A bare row states the shared centimorgans and then the
    segment count without a unit.
    """
    header = None
    segments = []
    rows = []
    bare = None
    for line in (text or "").splitlines():
        fields = _crisp_table_fields(line)
        if len(fields) < 2:
            continue
        kind = _crisp_match_row_kind(fields, header)
        if kind == "header":
            header = _crisp_table_header(fields)
            continue
        if kind == "segment":
            segments.append(fields)
            continue
        if kind == "row":
            rows.append(fields)
            continue
        header = None
        rows = []
        bare = _crisp_bare_row_once(bare, fields)
    if segments:
        return _crisp_segment_totals(segments)
    if header is not None and len(rows) == 1:
        return _crisp_parse_research_row(header, rows[0])
    return bare


def _crisp_parse_cm_sentence(text):
    """
    Returns the total shared centimorgans, the longest segment, and the
    segment count that a sentence of a record states. The first figure
    with a unit is the shared total, so a later sentence that compares
    one match with another states no figure of its own, and a record that
    states no figure with a unit states no evidence at all.
    """
    longest = None
    longest_match = _CRISP_CM_LONGEST_RE.search(text)
    if longest_match:
        longest = _crisp_number(longest_match.group(1))

    total = None
    for match in _CRISP_CM_ANY_RE.finditer(text):
        if longest_match and match.start(1) == longest_match.start(1):
            continue
        total = _crisp_number(match.group(1))
        if total is not None:
            break

    segments = None
    segment_match = _CRISP_DNA_SEGMENTS_RE.search(text)
    if segment_match:
        try:
            segments = int(segment_match.group(1))
        except ValueError:
            segments = None
    if total is None and longest is None:
        segments = None
    return total, longest, segments


def _crisp_dna_match_key(match):
    """
    Returns the sort key of a DNA match: the shared centimorgans from the
    closest to the distantest, the longest shared segment where two
    matches state the same total, and the name of the match where both
    figures agree. A match that states no figure reads after every match
    that states one.
    """
    cm = match.get("cm")
    rank = -cm if cm is not None else float("inf")
    longest = match.get("longest")
    segment = -longest if longest is not None else float("inf")
    return (rank, segment, match["sort_name"])


def _crisp_dna_one_row(matches):
    """
    Returns the matches of one kit with the comparisons of a person that
    several testing services state collapsed into one row: the closest
    comparison of that person, the companies that state it, and the
    evidence of that closest comparison. A row keeps the place of the
    first comparison of its person.
    """
    grouped = {}
    order = []
    for match in matches:
        handle = match["handle"]
        entry = grouped.get(handle)
        if entry is None:
            entry = {"best": match, "providers": []}
            grouped[handle] = entry
            order.append(handle)
        elif _crisp_dna_match_key(match) < _crisp_dna_match_key(
            entry["best"]
        ):
            entry["best"] = match
        provider = match.get("provider")
        if provider and provider not in entry["providers"]:
            entry["providers"].append(provider)
    merged = []
    for handle in order:
        entry = grouped[handle]
        row = dict(entry["best"])
        providers = entry["providers"]
        if len(providers) > 1:
            providers = [
                name
                for name in providers
                if name != _CRISP_DNA_UNKNOWN_SERVICE
            ]
        if providers:
            row["provider"] = ", ".join(providers)
        merged.append(row)
    return merged


def _crisp_relation_note(relation):
    """
    Returns the relationship that a relation of a reference states,
    without the evidence that the relation carries. A clause that states
    a centimorgan figure, a segment count, or a DNA marker states
    evidence rather than a relationship, and a testing service leaves
    the note that names it.
    """
    parts = []
    for part in re.split(r"[;|]", relation or ""):
        text = part.strip(" ,-:")
        if not text:
            continue
        if _CRISP_CM_MARKER_RE.search(text):
            continue
        if _CRISP_DNA_SEGMENTS_RE.search(text):
            continue
        if _CRISP_DNA_RELATION_RE.search(text):
            continue
        for _dummy_name, spellings in _CRISP_DNA_PROVIDERS:
            for spelling in spellings:
                text = re.sub(
                    re.escape(spelling), " ", text, flags=re.IGNORECASE
                )
        text = re.sub(r"[\s,;:()]+", " ", text).strip(" -:;,.")
        if text:
            parts.append(text)
    return ", ".join(parts)


def _crisp_cm_data_from_citations(db, person_ref):
    """
    Returns the pages and the notes of the citations of a person
    reference together with the service that each note states.
    """
    texts = []
    services = []
    for citation_handle in person_ref.get_citation_list():
        citation = db.get_citation_from_handle(citation_handle)
        if citation is None:
            continue
        page = (citation.get_page() or "").strip()
        if page:
            texts.append(page)
        for note_handle in citation.get_note_list():
            note = db.get_note_from_handle(note_handle)
            if note is None:
                continue
            note_text = note.get() or ""
            if note_text:
                texts.append(note_text)
                services.append(_crisp_note_block(note_text)[0])
    return texts, services


def _crisp_cm_data_from_notes(db, person_ref):
    """
    Returns the notes of a person reference together with the service
    that each note states.
    """
    texts = []
    services = []
    for note_handle in person_ref.get_note_list():
        note = db.get_note_from_handle(note_handle)
        if note is None:
            continue
        note_text = note.get() or ""
        if note_text:
            texts.append(note_text)
            services.append(_crisp_note_block(note_text)[0])
    return texts, services


def _crisp_parse_cm_data(db, person_ref):
    """
    Returns the DNA evidence of one person reference: the total shared
    centimorgans, the longest segment, the segment count, the testing
    service, the relation note, and the segment note. The figures resolve
    from the relation of the reference, the pages and the notes of its
    citations, and the notes of the reference itself. The service
    resolves from the bracketed word of the relation and then from the
    service line of an association note, so the site states the service
    that the record itself names, never the author of the report that
    carried the figures, and a record that names no service states the
    unknown label.
    """
    relation = (person_ref.get_relation() or "").strip()
    cited, cited_services = _crisp_cm_data_from_citations(
        db, person_ref
    )
    stated, stated_services = _crisp_cm_data_from_notes(
        db, person_ref
    )
    text = "\n".join([relation] + cited + stated)

    table = _crisp_parse_match_table(text)
    if table is not None:
        total = table["cm"]
        longest = table["longest"]
        segments = table["segments"]
    else:
        total, longest, segments = _crisp_parse_cm_sentence(text)

    relationship = _crisp_relation_note(relation)
    provider = _crisp_relation_service(relation)
    for service in stated_services + cited_services:
        if provider:
            break
        provider = service
    if not provider:
        provider = _CRISP_DNA_UNKNOWN_SERVICE

    return {
        "cm": total,
        "longest": longest,
        "segments": segments,
        "provider": provider,
        "relationship": relationship,
        "text": text,
    }


def _crisp_is_dna_reference(db, person_ref, parsed=None):
    """
    Returns whether a person reference states a DNA match: a relation
    that names DNA or a shared centimorgan figure, or evidence of either
    in the citations and the notes of the reference.
    """
    relation = person_ref.get_relation() or ""
    if _CRISP_DNA_RELATION_RE.search(relation):
        return True
    if parsed is None:
        parsed = _crisp_parse_cm_data(db, person_ref)
    return parsed["cm"] is not None or parsed["segments"] is not None


# =========================================================================
#
# CrispWeb page base. Every renderer of the site derives from this class,
# so the header seam, the document seam, the note palette, and the
# citation deduplication settle once for every page, and a page of the
# report resolves them by inheritance alone.
#
# =========================================================================


def _crisp_media_file_path(db, media):
    """
    Returns the absolute path of the file of a media record, or an empty
    string where the record states a remote address.
    """
    raw_path = media.get_path() or ""
    if not raw_path or raw_path.startswith(("http://", "https://")):
        return ""
    return media_path_full(db, raw_path)


def _crisp_clean_url(uri):
    """
    Returns the address of a web link where it states no control
    character and no script scheme, or an empty string otherwise.
    """
    if any(ord(char) < 32 for char in uri):
        return ""
    if uri.lower().startswith(_CRISP_SCRIPT_SCHEMES):
        return ""
    return uri


def _crisp_header_index(headerdiv, needles):
    """
    Returns the position of the first element of a page header whose
    attributes state one of the given needles, or None when the header
    states none of them.
    """
    for index in range(len(headerdiv)):
        element = headerdiv[index]
        if not isinstance(element, Html):
            continue
        attr = element.attr.lower().replace(" ", "")
        for needle in needles:
            if needle in attr:
                return index
    return None


def _crisp_lang_name(languages, extra_lang):
    """
    Returns the name that a language states for itself in the language
    dictionary of the report, or None when the dictionary names no such
    language.
    """
    for name, code in languages.items():
        if code == extra_lang:
            return name
    return None


class CrispBasePage(BasePage):
    """
    Page base of the site. The class states the presentation constraints
    of a generated document at the seams that the page classes call, so
    every renderer of the site inherits them.
    """

    def _crisp_init(self, report, the_lang, the_title, gid=None):
        """
        Initializes the base page state, binds the add-on translator for
        the page locale before header generation begins, and states the
        author of the site from the Contact tab of the report.
        """
        BasePage.__init__(self, report, the_lang, the_title, gid)
        self.author = self._crisp_author()
        self._crisp_setup_locale()

    def _crisp_author(self):
        """
        Returns the author of the site: the Researcher name of the
        Gramps preferences while the report asks for those details and
        the contact name of the dialog otherwise. A site that states
        neither name states an empty author.
        """
        if self.report.options.get("contact_use_researcher", False):
            name = (get_researcher().get_name() or "").strip()
        else:
            name = (
                self.report.options.get("contact_name", "") or ""
            ).strip()
        return name.replace(",,,", "").strip()

    def _crisp_setup_locale(self):
        """
        Binds the translator of the locale of the page, so the page states
        its context labels and its plural labels in the language of the
        site. A locale without a compiled catalog of the add-on falls back
        to the translator of the locale itself.
        """
        trans = _crisp_get_translator(self.rlocale)
        self._ = trans.sgettext
        self.ngettext = trans.ngettext

    def get_name(self, person, maiden_name=None):
        """
        Returns the display name of a person under the name format of
        the report. A person that the living filter redacts states the
        translated Living label rather than the placeholder of Gramps.
        """
        if person is None:
            return ""
        living = _crisp_living_display_name(
            person.get_primary_name(), self.report.options, self._
        )
        if living is not None:
            return living
        return super().get_name(person, maiden_name)

    def new_person_link(
        self,
        person_handle,
        uplink=False,
        person=None,
        name_style=None,
        link_prefix="",
    ):
        """
        Creates the link of a person. A record that the living filter
        redacts states the translated Living label of the page locale
        rather than the name that the report cached for the site. A link
        prefix leads the address of a page that sits beneath the folders
        of the calendar.
        """
        result = self.report.obj_dict.get(Person, {}).get(person_handle)
        if result is None:
            link = ""
            if person is None:
                person = self.r_db.get_person_from_handle(person_handle)
            if person:
                name = self.report.get_person_name(person)
                gid = person.get_gramps_id()
            else:
                name = self._("Unknown")
                gid = ""
        else:
            link, name, gid = result
            if person is None:
                person = self.r_db.get_person_from_handle(person_handle)
        if person:
            living = _crisp_living_display_name(
                person.get_primary_name(), self.report.options, self._
            )
            if living is not None:
                name = living
        name = html_escape(name)
        if not self.noid and gid != "":
            gid_html = Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        else:
            gid_html = ""
        if link != "":
            url = self.report.build_url_fname(link, uplink=uplink)
            if link_prefix:
                url = link_prefix + url
            hyper = Html("a", name, gid_html, href=url, inline=True)
        else:
            hyper = name + str(gid_html)
        return hyper

    def _crisp_root_asset_url(self, url, uplink=False):
        """
        Returns the address of one site asset as a page states it. A
        page of a language folder states the address of an asset at the
        root of the site with one folder level above it, so a media page
        and a thumbnail page reach the icons and the images that they
        name. A remote address, an address that already states a folder
        level, a site without language folders, and a site that states a
        content management prefix keep their address.
        """
        if not url or uplink:
            return url
        if url.startswith(("http://", "https://", "/", "../")):
            return url
        if not getattr(self, "the_lang", None):
            return url
        if getattr(self, "usecms", False):
            return url
        return "../" + url

    def _crisp_ext_link_attrs(self, href):
        """
        Returns the attributes that an external web link of a page
        states when the report asks for a new browser tab, so a reader
        who follows an http or https address keeps the page of the site
        in the tab that it opened. A site that keeps the current tab, a
        mail address, a file transfer address, and a relative address
        state no attribute.
        """
        if not self.report.options.get("ext_links_new_tab", False):
            return {}
        if not _crisp_is_external_http_url(href):
            return {}
        return {"target": "_blank", "rel": "noopener noreferrer"}

    def _crisp_portrait_attr_key(self):
        """
        Returns the case-folded name of the attribute that marks a
        frameless artwork on a media record or on a record that carries
        it.
        """
        attr_name = (
            self.report.options.get("portrait_attr", "Portrait")
            or "Portrait"
        ).strip()
        return attr_name.casefold() or "portrait"

    @staticmethod
    def _crisp_attribute_frame(attr, target_key, allow_marker):
        """
        Returns the frame that one attribute of a record states: True
        for a frameless record, False for a framed one, and None where
        the attribute states neither.
        """
        attr_type = attr.get_type()
        xml_name = (attr_type.xml_str() or "").strip().casefold()
        str_name = str(attr_type).strip().casefold()
        value = (attr.get_value() or "").strip().casefold()
        border_names = ("border", "portrait border")
        if xml_name in border_names or str_name in border_names:
            if value in ("no", "false", "0", "none"):
                return True
            if value in ("yes", "true", "1"):
                return False
        if not allow_marker:
            return None
        if xml_name != target_key and str_name != target_key:
            return None
        if "no-border" in value or "frameless" in value:
            return True
        return None

    @classmethod
    def _crisp_owner_frame(cls, owner, target_key, allow_marker):
        """
        Returns the frame that the attributes of one owner state, where
        an attribute that follows another states the frame in its place.
        """
        getter = getattr(owner, "get_attribute_list", None)
        if getter is None:
            return None
        frame = None
        for attr in getter():
            stated = cls._crisp_attribute_frame(
                attr, target_key, allow_marker
            )
            if stated is not None:
                frame = stated
        return frame

    def _crisp_media_frameless(self, media, media_ref=None, record=None):
        """
        Returns True when a media record states no frame on a surface of
        the site. An explicit border attribute decides the frame, an
        attribute of the portrait marker that names a frameless artwork
        decides it, and an image that states transparency decides it.
        The attributes of the media record read first, then the
        attributes of the record and of its media reference, so the more
        specific attribute overrides the general one.
        """
        target_key = self._crisp_portrait_attr_key()
        explicit = None
        for owner in (media, record, media_ref):
            if owner is None:
                continue
            frame = self._crisp_owner_frame(
                owner, target_key, owner is not media
            )
            if frame is not None:
                explicit = frame
        if explicit is not None:
            return explicit
        if media is None:
            return False
        return _crisp_image_has_transparency(
            _crisp_media_file_path(self.r_db, media),
            media.get_mime_type() or "",
        )

    def _crisp_skip_link(self):
        """
        Returns the skip link of a page as the first control of its outer
        wrapper, so a keyboard reaches the content of the page without
        passing the header and the tabs on every page.
        """
        return Html(
            "a",
            self._("Skip to content"),
            href="#crisp-main",
            class_="crisp-skip-link",
            inline=True,
        )

    def _crisp_normalize_page_lang(self, page):
        """
        States the language of a page in the BCP 47 form in the lang and
        xml:lang attributes of its root element, so a language code that
        carries an encoding, a modifier, or an underscore states a valid
        tag. The language of the report reads first, then the tag that the
        page already states, and then the language of its locale.
        """
        attr = page.attr or ""
        lang = getattr(self, "the_lang", None)
        if not lang:
            match = re.search(r'(?<!:)lang="([^"]*)"', attr)
            if match:
                lang = match.group(1)
        if not lang:
            try:
                lang = self.rlocale.language[0]
            except (AttributeError, IndexError, TypeError):
                lang = ""
        normalized = html_escape(_crisp_bcp47_lang(lang))
        attr = re.sub(r'(?<!:)lang="[^"]*"', 'lang="%s"' % normalized, attr)
        attr = re.sub(r'xml:lang="[^"]*"', 'xml:lang="%s"' % normalized, attr)
        page.attr = attr

    def _crisp_plain_text(self, value):
        """
        Returns a value as plain text, with the markup removed and the
        whitespace collapsed to one space between the words.
        """
        text = re.sub(r"<[^>]+>", " ", str(value or ""))
        return " ".join(text.split())

    def _crisp_site_name(self):
        """
        Returns the name of the site in plain text. The title of the page
        states the name first, then the title of the report, and then the
        neutral label of a family history archive.
        """
        site = self._crisp_plain_text(getattr(self, "title_str", ""))
        if site:
            return site
        site = self._crisp_plain_text(getattr(self.report, "title", ""))
        if site:
            return site
        return self._("Family History")

    def _crisp_clamp_description(self, text):
        """
        Returns a description trimmed to the length that a search engine
        states in full. A longer text is cut at the last word boundary of
        the room that the ellipsis leaves and closes on three periods.
        """
        text = " ".join(text.split())
        if len(text) <= _CRISP_DESCRIPTION_LIMIT:
            return text
        cut = text.rfind(" ", 0, _CRISP_DESCRIPTION_LIMIT - 3)
        if cut <= 0:
            cut = _CRISP_DESCRIPTION_LIMIT - 3
        return text[:cut].rstrip() + "..."

    def _crisp_meta_description(self, the_title, description=None):
        """
        Returns the description of a page. A page that states a
        description of its own keeps it, and every other page states the
        title of the page in the name of the site.
        """
        site = self._crisp_site_name()
        text = self._crisp_plain_text(description)
        if not text:
            text = self._("%(title)s in %(site)s.") % {
                "title": self._crisp_plain_text(the_title)
                or self._("Home"),
                "site": site,
            }
        return self._crisp_clamp_description(text)

    def _crisp_directory_description(self, section):
        """
        Returns the description of a directory page from the label of the
        section that the page presents.
        """
        return self._("%(section)s directory in %(site)s.") % {
            "section": self._crisp_plain_text(section),
            "site": self._crisp_site_name(),
        }

    def _crisp_record_description(self, name, kind):
        """
        Returns the description of a record page from the title of the
        record and the kind of record that it presents. A record that
        states no title states its kind alone.
        """
        return self._("%(name)s: %(kind)s record in %(site)s.") % {
            "name": self._crisp_plain_text(name)
            or self._crisp_plain_text(kind),
            "kind": self._crisp_plain_text(kind),
            "site": self._crisp_site_name(),
        }

    def _crisp_vital_span(self, person):
        """
        Returns the birth and the death of a person as one span of dates
        and places. Both sides require a date of their own, so a record
        whose birth or death states no date states no span and falls back
        to the sentence that names the person alone.
        """
        birth = self._crisp_event_vital(person.get_birth_ref())
        death = self._crisp_event_vital(person.get_death_ref())
        if not birth or not death:
            return ""
        return "%s - %s" % (birth, death)

    def _crisp_event_vital(self, ref):
        """
        Returns the date and the place of one vital event reference as
        plain text. An event that states no date returns nothing, so a
        span never states a place that the summary card withholds. A
        dated event states its place when the place resolves.
        """
        if ref is None:
            return ""
        event = self.r_db.get_event_from_handle(ref.ref)
        if event is None:
            return ""
        date = self.rlocale.get_date(event.get_date_object()) or ""
        if not date:
            return ""
        parts = [date]
        handle = event.get_place_handle()
        if handle:
            place = self.r_db.get_place_from_handle(handle)
            if place is not None:
                label = self._crisp_event_place_display(place, event)
                if label:
                    parts.append(label)
        return ", ".join(parts)

    def _crisp_person_description(self, person):
        """
        Returns the description of a person page from the name of the
        person and the span of the vital events that the record states.
        """
        name = self._crisp_plain_text(self.get_name(person))
        if not name:
            name = self._("Individual")
        site = self._crisp_site_name()
        span = self._crisp_vital_span(person)
        if span:
            return self._("%(name)s (%(span)s) in %(site)s.") % {
                "name": name,
                "span": span,
                "site": site,
            }
        return self._("%(name)s in %(site)s.") % {
            "name": name,
            "site": site,
        }

    def _crisp_marriage_span(self, family):
        """
        Returns the date of the first marriage event of a family, so the
        description of a family page states the date that the record
        states. A family without a dated marriage event returns nothing.
        """
        for ref in family.get_event_ref_list():
            event = self.r_db.get_event_from_handle(ref.ref)
            if event is None:
                continue
            if int(event.get_type()) != EventType.MARRIAGE:
                continue
            return self.rlocale.get_date(event.get_date_object()) or ""
        return ""

    def _crisp_family_description(self, family):
        """
        Returns the description of a family page from the names of the
        partners and the date of their marriage.
        """
        couple = self._crisp_plain_text(
            self.report.get_family_name(family)
        )
        site = self._crisp_site_name()
        if not couple:
            return self._("Family record in %(site)s.") % {"site": site}
        span = self._crisp_marriage_span(family)
        if span:
            return self._(
                "Family of %(couple)s (m. %(span)s) in %(site)s."
            ) % {
                "couple": couple,
                "span": span,
                "site": site,
            }
        return self._("Family of %(couple)s in %(site)s.") % {
            "couple": couple,
            "site": site,
        }

    def _crisp_home_description(self):
        """
        Returns the description of the home page from the surnames that
        the database states most often, so the page names the families
        that the site presents.
        """
        site = self._crisp_site_name()
        surnames = []
        entries = sorted(
            get_surnames_list(self.r_db),
            key=lambda entry: entry[1],
            reverse=True,
        )
        for entry in entries:
            name = self._crisp_plain_text(entry[0])
            if not name or _crisp_surname_absent(name):
                continue
            if _crisp_living_surname(
                name, self.report.options, self._
            ) is not None:
                continue
            if name in surnames:
                continue
            surnames.append(name)
            if len(surnames) == _CRISP_DESCRIPTION_SURNAMES:
                break
        if not surnames:
            return self._("%(site)s: family history archive.") % {
                "site": site,
            }
        if len(surnames) == 1:
            listed = surnames[0]
        else:
            listed = self._("%(first)s and %(last)s") % {
                "first": ", ".join(surnames[:-1]),
                "last": surnames[-1],
            }
        return self._(
            "%(site)s: family history archive featuring %(surnames)s "
            "and related families."
        ) % {
            "site": site,
            "surnames": listed,
        }

    def write_header(self, the_title, cal=0, description=None):
        """
        Returns the page, head, body, and outer wrapper of a page. Every
        stylesheet link, every external script, and every script written
        into the page that repeats the controls of the site is removed
        from the document, so the head states the meta tags, the favicon,
        the page title, the link to the stylesheet of the site, and the
        script of the site alone. The page binds the translator of its
        locale before it states its head, so every page of the site reads
        in the language of the report.
        """
        self._crisp_setup_locale()
        page, head, body, outerwrapper = super().write_header(
            the_title, cal=cal
        )
        self._crisp_normalize_page_lang(page)
        _crisp_drop_nav_icon(outerwrapper)
        _crisp_settle_landmark(_crisp_find_header(outerwrapper), "header")
        _crisp_lead_with_skip_link(outerwrapper, self._crisp_skip_link())
        self._crisp_apply_site_identity(outerwrapper, cal=cal)
        self._crisp_apply_lang_switcher(outerwrapper)
        _crisp_fix_gototop(outerwrapper, self._("Go to top"))
        _crisp_drop_legacy_assets(head)
        _crisp_drop_robots_meta(head)
        head += Html(
            "meta",
            name="description",
            content=html_escape(
                self._crisp_meta_description(the_title, description)
            ),
            indent=False,
        )
        head += Html(
            "meta",
            name="text-scale",
            content="scale",
            indent=False,
        )
        robots = _crisp_robots_meta(self.report)
        if robots is not None:
            head += robots
        head += Html(
            "link",
            type="text/css",
            href=crisp_stylesheet_url(self, cal=cal),
            media="all",
            rel="stylesheet",
            indent=False,
        )
        head += Html(
            "script",
            "",
            src=crisp_script_url(self, cal=cal),
            defer="defer",
            inline=True,
            indent=False,
        )
        return page, head, body, outerwrapper

    def _crisp_footer_credit(self, cal=0):
        """
        Returns the closing scope paragraph of a page footer, or None
        when a person filter's Filter Person is not part of the site.
        The wording follows the Footer line wording option: Shows
        restates the Filter choice, Created for leads with the Filter
        Person or the filter name, and Custom text states the custom
        text alone, falling back to the Shows wording when empty. A
        page of the calendar prefixes a person link with the folders
        that separate it from the root of the site.
        """
        options = self.report.options
        style = options.get("footer_style", "shows")
        if style == "custom":
            custom_text = options.get("footer_text", "") or ""
            if custom_text:
                return Html(
                    "p",
                    html_escape(custom_text),
                    id="createdfor",
                    inline=True,
                )
            style = "shows"
        filter_number = int(options.get("filter", 0) or 0)
        pid = options.get("pid", "")
        prefix = ""
        if cal > 0 and not getattr(self, "usecms", False):
            sub_cal = cal + 1 if getattr(self, "the_lang", None) else cal
            prefix = "/".join([".."] * sub_cal) + "/"
        if style == "created":
            if filter_number >= 5:
                filter_name = self.report.filter.get_name(self.rlocale)
                return Html(
                    "p",
                    self._("Created for"),
                    " ",
                    html_escape(filter_name),
                    id="createdfor",
                    inline=True,
                )
            center = None
            if pid:
                center = self.r_db.get_person_from_gramps_id(pid)
            present = bool(
                center is not None
                and center.get_handle()
                in self.report.obj_dict.get(Person, {})
            )
            if not present:
                return None
            if filter_number == 0:
                link = self.new_person_link(
                    center.get_handle(),
                    uplink=self.uplink,
                    person=center,
                    link_prefix=prefix,
                )
                return Html(
                    "p",
                    self._("Created for"),
                    " ",
                    link,
                    id="createdfor",
                    inline=True,
                )
            if not 1 <= filter_number <= 4:
                return None
            link = self.report.obj_dict[Person][center.get_handle()][0]
            url = self.report.build_url_fname(link, uplink=self.uplink)
            if prefix:
                url = prefix + url
            filter_name = self.report.filter.get_name(self.rlocale)
            linked = Html(
                "a",
                html_escape(filter_name),
                href=url,
                inline=True,
            )
            return Html(
                "p",
                self._("Created for"),
                " ",
                linked,
                id="createdfor",
                inline=True,
            )
        if filter_number == 0:
            return Html(
                "p",
                self._("Shows the entire database"),
                id="createdfor",
                inline=True,
            )
        if filter_number >= 5:
            filter_name = self.report.filter.get_name(self.rlocale)
            return Html(
                "p",
                self._("Shows %s") % html_escape(filter_name),
                id="createdfor",
                inline=True,
            )
        center = None
        if pid:
            center = self.r_db.get_person_from_gramps_id(pid)
        present = bool(
            center is not None
            and center.get_handle() in self.report.obj_dict.get(Person, {})
        )
        if not present:
            return None
        leads = {
            1: self._("Shows descendants of"),
            2: self._("Shows descendants and spouses of"),
            3: self._("Shows ancestors of"),
            4: self._("Shows people sharing an ancestor with"),
        }
        lead = leads.get(filter_number)
        if lead is None:
            return None
        link = self.new_person_link(
            center.get_handle(),
            uplink=self.uplink,
            person=center,
            link_prefix=prefix,
        )
        return Html(
            "p",
            lead,
            " ",
            link,
            id="createdfor",
            inline=True,
        )

    def write_footer(self, date, cal=0):
        """
        Returns the footer of a page as a landmark element rather than as
        a division, so a reader reaches the closing note of the page
        directly. A footer without an author states no empty copyright
        paragraph. The footer credit option adds the scope line as the
        last child of the footer.
        """
        self.author = self._crisp_author()
        footer = super().write_footer(date, cal=cal)
        _crisp_drop_empty_copyright(footer)
        if self.report.options.get("footer_credit", False):
            credit = self._crisp_footer_credit(cal=cal)
            if credit is not None:
                footer += credit
        if self.report.options.get("ext_links_new_tab", False):
            footer = _crisp_apply_ext_links_to_tree(footer)
        _crisp_settle_landmark(footer, "footer")
        return footer

    def _crisp_apply_site_identity(self, outerwrapper, cal=0):
        """
        States the header brand images of the site. A banner reads across
        the page header, a badge alone sits beside the site title, and a
        badge beside a banner straddles the lower edge of the banner, so
        a page of any depth reaches the files that the site copies into
        its images folder.
        """
        banner = getattr(self.report, "_crisp_site_banner", None)
        badge = getattr(self.report, "_crisp_site_badge", None)
        if banner is None and badge is None:
            return
        headerdiv = _crisp_find_header(outerwrapper)
        if headerdiv is None:
            return
        title_index = _crisp_header_index(headerdiv, ('id="sitetitle"',))
        if title_index is None:
            return

        banner_el = None
        if banner is not None:
            banner_el = self._crisp_site_banner_element(banner, cal)

        badge_el = None
        if badge is not None:
            badge_el = self._crisp_site_badge_element(badge, banner, cal)

        if banner is not None and badge is not None:
            wrap = Html(
                "div",
                banner_el,
                badge_el,
                class_="crisp-site-banner-wrap",
            )
            headerdiv.insert(title_index, wrap)
        elif banner is not None:
            headerdiv.insert(title_index, banner_el)
        else:
            row = Html(
                "div",
                badge_el,
                headerdiv[title_index],
                class_="crisp-site-brand-row",
            )
            headerdiv[title_index] = row

    def _crisp_site_banner_element(self, banner, cal):
        """
        Returns the banner image of the site as one band across the
        header of the page.
        """
        return Html(
            "div",
            Html(
                "img",
                src=crisp_site_image_url(self, banner[1], cal=cal),
                alt=html_escape(banner[2]),
                class_="crisp-site-banner-img",
            ),
            class_="crisp-site-banner",
        )

    def _crisp_site_badge_element(self, badge, banner, cal):
        """
        Returns the badge image of the site, framed unless the report
        leaves the frame out, and straddling the lower edge of a banner
        where the site states one.
        """
        framed = bool(self.report.options.get("site_badge_border", True))
        badge_classes = ["crisp-site-badge"]
        if banner is not None:
            badge_classes.append("crisp-site-badge-straddle")
        if framed:
            badge_classes.append("crisp-site-badge-framed")
        return Html(
            "div",
            Html(
                "img",
                src=crisp_site_image_url(self, badge[1], cal=cal),
                alt=html_escape(badge[2]),
                class_="crisp-site-badge-img",
            ),
            class_=" ".join(badge_classes),
        )

    def _crisp_apply_lang_switcher(self, outerwrapper):
        """
        States the language selector of a multi-language site at the right
        end of the site title row, so a reader reaches the same page in
        another language of the site without the section tabs carrying a
        language entry of their own. Each option names its language in
        that language alone, so the list reads the same whatever the
        language of the page, and each option states the BCP 47 code of
        its language in a lang attribute. The selector leaves the locale
        of the report as the page stated it.
        """
        if not self.the_lang:
            return
        if not getattr(self, "not_holiday", True):
            return
        if len(getattr(self.report, "languages", [])) <= 1:
            return
        headerdiv = _crisp_find_header(outerwrapper)
        if headerdiv is None:
            return
        title_index = _crisp_header_index(
            headerdiv,
            ('class="crisp-site-brand-row"', 'id="sitetitle"'),
        )
        if title_index is None:
            return

        select = Html(
            "select",
            id="crisp-lang-select",
            class_="crisp-lang-select",
            **{"aria-label": self._("Language")},
        )
        en_locale = self.report.set_locale("en")
        languages = en_locale.get_language_dict()
        for extra_lang, _dummy_title in self.report.languages:
            lang_name = _crisp_lang_name(languages, extra_lang)
            if lang_name is None:
                continue
            select.extend(
                self._crisp_lang_switcher_option(extra_lang, lang_name)
            )
        self.report.set_locale(self.the_lang)

        switcher = Html("div", select, class_="crisp-lang-switcher")
        row = Html(
            "div",
            headerdiv[title_index],
            switcher,
            class_="crisp-site-title-row",
        )
        headerdiv[title_index] = row

    def _crisp_lang_switcher_option(self, extra_lang, lang_name):
        """
        Returns one option of the language selector, naming its language
        in that language alone and stating the BCP 47 code of the
        language in a lang attribute. The option of the current language
        of the page states that it is selected.
        """
        def_locale = self.report.set_locale(extra_lang)
        local_lang = def_locale.translation.sgettext(lang_name)
        lang_txt = html_escape(local_lang)
        nfname = self.report.cur_fname
        if "event" in nfname:
            nfname = "".join(("events", self.ext))
        if "cal" in nfname:
            dummy_field, dummy_sep, field2 = nfname.partition("cal/")
            sub_cal = 3 if self.the_lang else 2
            parts = [".."] * sub_cal
            parts.extend([extra_lang, "cal", field2])
            url = "/".join(parts)
        else:
            url = self.report.build_url_lang(
                nfname, extra_lang, self.uplink
            )
        bcp47_lang = extra_lang.split(".")[0]
        bcp47_lang = bcp47_lang.replace("_", "-")
        if extra_lang == self.the_lang:
            return Html(
                "option",
                lang_txt,
                value=url,
                lang=bcp47_lang,
                inline=True,
                selected="selected",
            )
        return Html(
            "option",
            lang_txt,
            value=url,
            lang=bcp47_lang,
            inline=True,
        )

    def xhtml_writer(self, htmlinstance, output_file, sio, date):
        """
        Writes one generated page after settling the presentation of the
        document. Every stylesheet link and every external script of the
        legacy report is removed, so a generated page states its own
        sheet alone.
        """
        _crisp_settle_landmarks(htmlinstance, self._crisp_skip_link())
        _crisp_settle_headings(htmlinstance)
        _crisp_drop_legacy_assets(htmlinstance)
        return super().xhtml_writer(htmlinstance, output_file, sio, date)

    def get_note_format(self, note, uplink):
        """
        Returns the markup of a note as the record states it. Text inside a
        note is authorial content: the page supplies its family, its size,
        its weight, and its colour only where the note states none, so a
        genealogist who formatted a note receives the note as written. A
        tooltip attribute that the record states inside the note is
        dropped, so no element of the note carries a title.
        """
        markup = super().get_note_format(note, uplink)
        markup = _crisp_strip_title_attributes(markup)
        if self.report.options.get("ext_links_new_tab", False):
            markup = _crisp_apply_ext_links_to_tree(markup)
        return markup

    def get_citation_links(self, citation_handle_list):
        """
        Returns the hyperlinks of a citation handle list as a single line
        of comma separated links, emitting every link target once. Each
        link states an accessible name that reads the source that the
        marker reaches, or the citation number alone when the source
        states no title. A site that states no source states no citation
        link either, so no bibliography entry reaches a page of that site.
        """
        if not self.report.options.get("inc_sources", True):
            return ""
        links = []
        for ident, title in _crisp_citation_entries_meta(
            self, citation_handle_list
        ):
            if title:
                aria = self._("Citation %(id)s: %(title)s") % {
                    "id": ident,
                    "title": title,
                }
            else:
                aria = self._("Citation %s") % ident
            links.append(
                '<a href="#sref%s" aria-label="%s">%s</a>'
                % (ident, html_escape(aria), ident)
            )
        if not links:
            return ""
        return " " + ", ".join(links)

    def add_sources(self, row, obj):
        """
        Appends the sources cell of an object to row, holding every
        distinct link target of the object once as a comma separated
        link line.
        """
        citation_handle_list = []
        if obj is not None and hasattr(obj, "get_citation_list"):
            citation_handle_list = obj.get_citation_list()
        text = self.get_citation_links(citation_handle_list) or "&nbsp;"
        row += Html("td", text, class_="ColumnSources", inline=True)
        return row

    def get_nav_menu_hyperlink(self, url_fname, nav_text, cal=0):
        """
        Returns the hyperlink of one navigation menu entry without a
        tooltip attribute. The address honours the content management
        prefix, the language folder, the depth of the page, and the
        calendar ascent of the report.
        """
        uplink = self.uplink
        sub_cal = cal if cal > 0 else 1

        if not _has_webpage_extension(url_fname):
            url_fname += self.ext

        if self.usecms:
            if self.the_lang:
                url_name = "/".join(
                    [self.target_uri, self.the_lang, url_fname]
                )
            else:
                url_name = "/".join([self.target_uri, url_fname])
        else:
            if cal > 0:
                url_fname = "/".join(([".."] * sub_cal + [url_fname]))
            url_name = self.report.build_url_fname(url_fname, None, uplink)
        return Html("a", nav_text, href=url_name, inline=True)

    def get_column_data(self, unordered, data_list, column_title):
        """
        Returns the drop down column of a menu without a tooltip
        attribute on the column control. A column of one entry resolves
        into one list item, and a longer column resolves into a list item
        that holds the nested list of its entries.
        """
        if not data_list:
            return

        elif len(data_list) == 1:
            url_fname, nav_text = data_list[0][0], data_list[0][1]
            hyper = self.get_nav_menu_hyperlink(url_fname, nav_text)
            unordered.extend(Html("li", hyper, inline=True))
        else:
            col_list = Html("li") + (
                Html("a", column_title, href="#", inline=True)
            )
            unordered += col_list

            unordered1 = Html("ul")
            col_list += unordered1

            for url_fname, nav_text in data_list:
                hyper = self.get_nav_menu_hyperlink(url_fname, nav_text)
                unordered1.extend(Html("li", hyper, inline=True))

    def family_link(self, family_handle, name, gid=None, uplink=False):
        """
        Returns the link of a family record without a tooltip attribute,
        or the escaped name of the family alone when the report carries
        no page for the record. The link states the Gramps ID of the
        record when the report includes identifiers.
        """
        name = html_escape(name)
        if not self.noid and gid:
            gid_html = Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        else:
            gid_html = ""

        result = self.report.obj_dict.get(Family, {}).get(family_handle)
        if not (isinstance(result, tuple) and bool(result)):
            return name + str(gid_html)

        url = self.report.build_url_fname(result[0], uplink=uplink)
        hyper = Html("a", name, href=url)
        hyper += gid_html
        return hyper

    def event_link(self, event_handle, event_title, gid=None, uplink=False):
        """
        Returns the link of an event record without a tooltip attribute,
        or the title alone when the report states no event pages. The
        link states the Gramps ID of the record when the report includes
        identifiers.
        """
        if not self.inc_events:
            return html_escape(event_title)

        url = self.report.build_url_fname_html(event_handle, "evt", uplink)
        hyper = Html("a", html_escape(event_title), href=url)

        if not self.noid and gid:
            hyper += Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        return hyper

    def source_link(
        self, source_handle, source_title, gid=None, cindex=None, uplink=False
    ):
        """
        Returns the link of a source record without a tooltip attribute.
        The title of the record states as document text, and the link
        states the Gramps ID of the record when the report includes
        identifiers.
        """
        url = self.report.build_url_fname_html(source_handle, "src", uplink)
        hyper = Html("a", html_escape(source_title), href=url)

        if not self.noid and gid:
            hyper += Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        return hyper

    def addressbook_link(self, person_handle, uplink=False):
        """
        Returns the link of the address book page of a person without a
        tooltip attribute.
        """
        url = self.report.build_url_fname_html(person_handle, "addr", uplink)
        person = self.r_db.get_person_from_handle(person_handle)
        if person is None:
            return ""
        person_name = self.get_name(person)
        return Html("a", person_name, href=url)

    def media_link(
        self, media_handle, img_url, name, uplink=False, usedescr=True
    ):
        """
        Returns the thumbnail division of a media record without a
        tooltip attribute on its link. The division holds the preview
        image of the record and its description, and the record states
        the preview image alone when the report states thumbnails only.
        """
        url = (
            self.report.build_url_fname(
                media_handle, "img", uplink, image=True
            )
            + self.ext
        )
        name = html_escape(name)

        with Html("div", class_="thumbnail") as thumbnail:
            if not self.create_thumbs_only:
                hyper = Html("a", href=url) + (
                    Html("img", src=img_url, alt=name)
                )
            else:
                hyper = Html("img", src=img_url, alt=name)
            thumbnail += hyper

            if usedescr:
                hyper += Html("p", name, inline=True)
        return thumbnail

    def _crisp_copy_media_file(self, handle, media):
        """
        Copies the source file of a media record beneath the images folder
        of the site and returns its site path, or None when the file is
        absent. A remote record returns its own address, and a language
        pass beyond the first returns the target path without a further
        copy, so the file of a record is published once per run.
        """
        raw_path = media.get_path() or ""
        if raw_path.startswith(("http://", "https://")):
            return raw_path
        full_path = media_path_full(self.r_db, raw_path)
        if not full_path or not os.path.isfile(full_path):
            return None
        ext = os.path.splitext(raw_path)[1]
        to_dir = self.report.build_path("images", handle, image=True)
        newpath = os.path.join(to_dir, handle) + ext
        if (
            self.the_lang is not None
            and self.the_lang != self.report.languages[0][0]
        ):
            return newpath
        newpathc = newpath
        if self.usecms:
            newpathc = newpathc.replace(self.target_uri + "/", "")
            newpathc = newpathc.replace(self.target_uri[1:] + "/", "")
        self.report.copy_file(full_path, newpathc)
        return newpath

    def copy_thumbnail(self, handle, photo, region=None):
        """
        Copies the thumbnail of a media record beneath the thumb folder of
        the site and returns its site path, or None when the site states
        the icon of a media kind instead. A thumbnailer that resolves to a
        stand-in document image states no preview of its own, and an image
        in a format without a cached thumbnail, such as WebP, is published
        at its own proportions so the browser states the preview itself.
        """
        raw_path = photo.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        full_path = (
            raw_path if is_remote else media_path_full(self.r_db, raw_path)
        )
        if not is_remote and (not full_path or not os.path.isfile(full_path)):
            return None

        mime_type = photo.get_mime_type() or ""
        kind = _crisp_media_kind(mime_type, raw_path, True)
        from_path = get_thumbnail_path(
            full_path, mime_type or None, region
        )
        fallback_names = (
            "document.png", "image-missing.png", "gramps-url.png"
        )

        if os.path.isfile(from_path) and (
            os.path.basename(from_path) not in fallback_names
        ):
            to_dir = self.report.build_path("thumb", handle)
            to_path = os.path.join(to_dir, handle) + (
                ("%d,%d-%d,%d.png" % region) if region else ".png"
            )
            if (
                self.the_lang is None
                or self.the_lang == self.report.languages[0][0]
            ):
                self.report.copy_file(from_path, to_path)
            return to_path

        if (
            not is_remote
            and kind == "image"
            and (
                mime_type.lower() == "image/webp"
                or raw_path.lower().endswith(".webp")
            )
        ):
            to_dir = self.report.build_path("thumb", handle)
            to_path = os.path.join(to_dir, handle) + ".webp"
            if (
                self.the_lang is None
                or self.the_lang == self.report.languages[0][0]
            ):
                self.report.copy_file(full_path, to_path)
            return to_path

        return None

    def _crisp_thumbnail_url(self, handle, photo, uplink=True, region=None):
        """
        Returns the address of the preview of a media record. A record
        whose preview the site states resolves to that thumbnail, an image
        without a preview resolves to the missing icon, and every other
        record resolves to the icon of its media kind.
        """
        thumb_path = self.copy_thumbnail(handle, photo, region=region)
        if thumb_path:
            thumb_url = self.report.build_url_fname(
                thumb_path, None, uplink, image=True
            )
            return self._crisp_root_asset_url(thumb_url, uplink=uplink)
        raw_path = photo.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        full_path = (
            raw_path if is_remote else media_path_full(self.r_db, raw_path)
        )
        exists = is_remote or bool(full_path and os.path.isfile(full_path))
        kind = _crisp_media_kind(photo.get_mime_type(), raw_path, exists)
        icon_kind = "missing" if kind == "image" else kind
        icon_url = self.report.build_url_image(
            _crisp_media_icon_name(icon_kind), "images", uplink
        )
        return self._crisp_root_asset_url(icon_url, uplink=uplink)

    def doc_link(
        self,
        handle,
        name,
        uplink=False,
        usedescr=True,
        icon_name="crisp-media-document.svg",
    ):
        """
        Returns the thumbnail division of a document record without a
        tooltip attribute on its link. The division holds the icon of the
        media kind of the record and the name of the record, and the
        record states the icon alone when the report states thumbnails
        only.
        """
        url = self.report.build_url_fname_html(handle, "img", uplink)
        name = html_escape(name)

        with Html("div", class_="thumbnail") as thumbnail:
            document_url = self.report.build_url_image(
                icon_name, "images", uplink
            )
            document_url = self._crisp_root_asset_url(
                document_url, uplink=uplink
            )

            if not self.create_thumbs_only:
                document_link = Html("a", href=url) + (
                    Html("img", src=document_url, alt=name)
                )
            else:
                document_link = Html("img", src=document_url, alt=name)

            if usedescr:
                document_link += Html("br") + (
                    Html("span", name, inline=True)
                )
            thumbnail += document_link
        return thumbnail

    def disp_first_img_as_thumbnail(self, photolist, object_):
        """
        Returns the snapshot division of the first image of a record, or
        None when the record states no public image. An image opens at its
        region, a record whose file states a video, an audio file, or a
        document opens the icon of its kind, and a record whose file has
        moved states the missing icon rather than a broken frame.
        """
        if not photolist or not self.create_media:
            return None

        photo_handle = photolist[0].get_reference_handle()
        photo = self.r_db.get_media_from_handle(photo_handle)
        if photo is None:
            return None
        if getattr(photo, "private", False) and not self.report.options.get(
            "incl_private", False
        ):
            return None

        descr = photo.get_description() or ""
        raw_path = photo.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        full_path = (
            raw_path if is_remote else media_path_full(self.r_db, raw_path)
        )
        exists = is_remote or bool(full_path and os.path.isfile(full_path))
        kind = _crisp_media_kind(photo.get_mime_type(), raw_path, exists)

        snapshot = Html("div", class_="snapshot")
        if kind == "image":
            region = self.media_ref_region_to_object(photo_handle, object_)
            url = self._crisp_thumbnail_url(
                photo_handle, photo, uplink=self.uplink, region=region
            )
            if url:
                snapshot += self.media_link(
                    photo_handle,
                    url,
                    descr,
                    uplink=self.uplink,
                    usedescr=False,
                )
        else:
            snapshot += self.doc_link(
                photo_handle,
                descr,
                uplink=self.uplink,
                usedescr=False,
                icon_name=_crisp_media_icon_name(kind),
            )
        return snapshot

    def heatmap_link(self, name, uplink=False):
        """
        Returns the link of the heatmap page of a name without a tooltip
        attribute. A name that stands for a record without a surname
        states the unknown surname label, and every other name states
        itself. The address keeps the heatmap slug of the name, so the
        link resolves for an absent name and for a name of one character
        alike.
        """
        url = self.report.build_url_fname_html(
            _crisp_heat_slug(name), "heat", uplink
        )
        if _crisp_surname_absent(name):
            label = self._(_CRISP_UNKNOWN_SURNAME)
        else:
            label = self._(name)
        hyper = Html(
            "a",
            html_escape(label),
            href=url,
        )
        return hyper

    def place_link(self, handle, name, gid=None, uplink=False):
        """
        Returns the link of a place record without a tooltip attribute.
        The link states the Gramps ID of the record when the report
        includes identifiers.
        """
        url = self.report.build_url_fname_html(handle, "plc", uplink)
        hyper = Html("a", html_escape(name), href=url)
        if not self.noid and gid:
            hyper += Html(
                "span", " [%s]" % gid, class_="grampsid", inline=True
            )
        return hyper

    def _crisp_place_format_index(self):
        """
        Returns the place format whose language matches the language of
        the site, or minus one for the format of the report. The selected
        format keeps the place names in the language that the reader
        chose, while the format of the report remains the fallback where
        no format states that language.
        """
        language = getattr(self, "the_lang", None)
        if not language:
            language = self.rlocale.language[0]
        language = (language or "").replace("-", "_").split("_")[0]
        if not language:
            return -1
        try:
            formats = _pd.get_formats()
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            return -1
        for index, place_format in enumerate(formats):
            stated = (place_format.language or "").replace("-", "_")
            if stated.split("_")[0] == language:
                return index
        return -1

    def _crisp_place_title_at(self, place, when, format_index):
        """
        Returns the display title that the place displayer states for a
        record at a date, or an empty string where the displayer states
        no title for it.
        """
        try:
            title = _pd.display(self.r_db, place, when, format_index)
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            return ""
        title = (title or "").strip()
        if not title or title == "?":
            return ""
        return title

    @staticmethod
    def _crisp_place_record_title(place):
        """
        Returns the title that a place record states for itself, from
        its title and then from its primary name.
        """
        title = (place.get_title() or "").strip()
        if title:
            return title
        name = place.get_name()
        if name is None:
            return ""
        return (name.get_value() or "").strip()

    def _crisp_place_display(self, place, when=None):
        """
        Returns the display title of a place at a date through the place
        displayer of Gramps and the format of the language of the site. A
        date that the record does not state reads the latest name of the
        place. A record whose dated names do not reach the current date
        falls back to its latest recorded name rather than a question
        mark, so an older record states the name that it holds.
        """
        if place is None:
            return ""
        if when is not None and when.is_empty():
            when = None
        format_index = self._crisp_place_format_index()
        title = self._crisp_place_title_at(place, when, format_index)
        if title:
            return title
        if when is None:
            latest = self._crisp_place_latest_date(place)
            if latest is not None:
                title = self._crisp_place_title_at(
                    place, latest, format_index
                )
                if title:
                    return title
        return self._crisp_place_record_title(place)

    def _crisp_place_display_at_year(self, place, year):
        """
        Returns the display title of a place in one year, so a long event
        can state the name of each side of a dated change.
        """
        if not year:
            return self._crisp_place_display(place)
        when = Date()
        when.set_year(year)
        return self._crisp_place_display(place, when)

    def _crisp_place_has_dated_references(self, place):
        """
        Returns whether a place carries a dated name or a dated enclosing
        reference, so an undated event cannot resolve one era without a
        guess.
        """
        if place is None:
            return False
        for name in place.get_all_names():
            window = name.get_date_object()
            if window is not None and not window.is_empty():
                return True
        for placeref in place.get_placeref_list():
            window = placeref.get_date_object()
            if window is not None and not window.is_empty():
                return True
        return False

    def _crisp_place_warning(self, place, event, reason):
        """
        Records one plain statement about a place label that the site
        leaves as the record states it. The statement names the place,
        the event, and the reason, so a reader can find the record in
        Gramps without reading the markup of the site.
        """
        callback = getattr(self.report, "note_place_warning", None)
        if not callable(callback):
            return
        place_id = place.get_gramps_id() or ""
        event_id = event.get_gramps_id() if event is not None else ""
        title = self._crisp_place_display(place)
        parts = [title]
        if place_id:
            parts.append("[%s]" % place_id)
        message = "%s: %s" % (" ".join(parts), reason)
        if event_id:
            message += " " + self._("Event %s.") % event_id
        callback(message)

    def _crisp_place_span_segments(self, place, start, stop):
        """
        Returns the consecutive display names of a place across a span of
        years, each with the first and last year that it states. A span
        longer than two centuries states its two ends alone, so a long
        event never spends the time of the report on a yearly scan.
        """
        if stop - start > 200:
            first = self._crisp_place_display_at_year(place, start)
            last = self._crisp_place_display_at_year(place, stop)
            if first and last and first != last:
                return [
                    (first, start, start),
                    (last, stop, stop),
                ]
            return [(first, start, stop)] if first else []

        segments = []
        for year in range(start, stop + 1):
            label = self._crisp_place_display_at_year(place, year)
            if not label:
                continue
            local = label.split(",")[0].strip().casefold()
            if segments:
                previous = segments[-1]
                previous_local = (
                    previous[0].split(",")[0].strip().casefold()
                )
                if previous_local == local:
                    shown = previous[0]
                    if len(label) > len(shown):
                        shown = label
                    segments[-1] = (shown, previous[1], year)
                    continue
            segments.append((label, year, year))
        return segments

    def _crisp_event_place_display(self, place, event):
        """
        Returns the display title of a place for one event. A dated event
        states the name and jurisdiction of its date, and an event that
        spans a dated change states the name in use until the change and
        the name in use from it. An undated event keeps the latest name
        and states a warning when the place carries dated names, so the
        site never guesses an era.
        """
        if place is None:
            return ""
        when = event.get_date_object() if event is not None else None
        if when is None or when.is_empty():
            if self._crisp_place_has_dated_references(place):
                self._crisp_place_warning(
                    place,
                    event,
                    self._(
                        "The event has no date and the place has dated "
                        "names or enclosures. The latest name is shown."
                    ),
                )
            return self._crisp_place_display(place)

        start = when.get_year()
        stop = when.get_stop_year()
        if start and stop and stop > start:
            segments = self._crisp_place_span_segments(
                place, start, stop
            )
            if len(segments) > 1:
                if (
                    len(segments) == 2
                    and segments[0][2] + 1 == segments[1][1]
                ):
                    return "%s %s %d; %s %s %d" % (
                        segments[0][0],
                        self._("until"),
                        segments[0][2],
                        segments[1][0],
                        self._("from"),
                        segments[1][1],
                    )
                return "; ".join(
                    "%s (%d-%d)" % segment
                    for segment in segments
                )

        return self._crisp_place_display(place, when)

    def _crisp_place_current_name(self, place):
        """
        Returns the own name of a place in its latest era, so a heading
        and a breadcrumb state the current local name alone. The helper
        follows the dated names and enclosures that Gramps resolves for
        the record.
        """
        if place is None:
            return ""
        try:
            lines = get_location_list(self.r_db, place)
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            lines = []
        if lines:
            name = (lines[0][0] or "").strip()
            if name and name != "?":
                return name
        name = place.get_name()
        if name is None:
            return ""
        return (name.get_value() or "").strip()

    def _crisp_place_current_title(self, place):
        """
        Returns the display title of a place in its latest era. A record
        whose dated names stop before the current date keeps its latest
        recorded name and states a warning, because no current name is
        recorded for it.
        """
        try:
            lines = get_location_list(self.r_db, place)
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            lines = []
        if lines and (lines[0][0] or "").strip() == "?":
            self._crisp_place_warning(
                place,
                None,
                self._(
                    "The place has no name in its latest era. The latest "
                    "recorded name is shown."
                ),
            )
        return self._crisp_place_display(place)

    def repository_link(
        self, repository_handle, name, gid=None, uplink=False
    ):
        """
        Returns the link of a repository record without a tooltip
        attribute. The link states the Gramps ID of the record when the
        report includes identifiers.
        """
        url = self.report.build_url_fname_html(
            repository_handle, "repo", uplink
        )
        name = (name or "").strip()
        if not name:
            name = gid or self._("Repository")
        name = html_escape(name)
        hyper = Html("a", name, href=url)

        if not self.noid and gid:
            hyper += Html(
                "span", "[%s]" % gid, class_="grampsid", inline=True
            )
        return hyper

    def family_map_link(self, handle, url):
        """
        Returns the family map link of a person without a tooltip
        attribute. The link states the translated map caption of the site
        and the map class, and it records the address of the page in the
        report.
        """
        self.report.fam_link[handle] = url
        return Html(
            "a",
            self._("Family Map"),
            href=url,
            class_="familymap",
            inline=True,
        )

    def _crisp_event_rules(self):
        """
        Returns the event types that the report replaces and the event
        types that it omits, parsed once for the whole report.
        """
        cached = getattr(self.report, "_crisp_event_rules_cache", None)
        if cached is not None:
            return cached

        options = self.report.options
        rules = (
            _crisp_parse_event_remap(options.get("event_remap", "")),
            _crisp_parse_event_hide(options.get("event_hide", "")),
        )
        self.report._crisp_event_rules_cache = rules
        return rules

    def _crisp_event_type_label(self, raw):
        """
        Returns the label of one event type as the site states it: the
        replacement that the report resolves for the type, or the type in
        the language of the report. A raw type and its translation both
        resolve to the same replacement.
        """
        remap, dummy_hidden = self._crisp_event_rules()
        raw = (raw or "").strip()
        translated = self._(raw).strip()
        return (
            remap.get(raw.casefold())
            or remap.get(translated.casefold())
            or translated
        )

    def _crisp_event_label(self, event):
        """
        Returns the label of the type of an event as the site states it.
        """
        if event is None:
            return ""
        return self._crisp_event_type_label(event.get_type().xml_str())

    def _crisp_event_type_hidden(self, raw):
        """
        Returns whether the report omits one event type. The option names
        a type by its raw name or by its translated name.
        """
        dummy_remap, hidden = self._crisp_event_rules()
        if not hidden:
            return False
        raw = (raw or "").strip()
        translated = self._(raw).strip()
        return raw.casefold() in hidden or translated.casefold() in hidden

    def _crisp_event_hidden(self, event):
        """
        Returns whether the report omits the type of an event.
        """
        if event is None:
            return False
        return self._crisp_event_type_hidden(event.get_type().xml_str())

    def _crisp_event_handle_hidden(self, handle):
        """
        Returns whether the report omits the event of a handle. The state
        of a handle settles once, so a reference roster resolves it once
        however many records point at the event.
        """
        dummy_remap, hidden = self._crisp_event_rules()
        if not hidden:
            return False

        cache = getattr(self.report, "_crisp_event_hidden_cache", None)
        if cache is None:
            cache = {}
            self.report._crisp_event_hidden_cache = cache
        if handle in cache:
            return cache[handle]

        event = self.r_db.get_event_from_handle(handle)
        state = self._crisp_event_hidden(event)
        cache[handle] = state
        return state

    def _crisp_hidden_tags(self):
        """
        Returns the tag names that the report omits, parsed once for the
        whole report.
        """
        cached = getattr(self.report, "_crisp_hidden_tags_cache", None)
        if cached is not None:
            return cached
        hidden = _crisp_parse_tag_hide(
            self.report.options.get("tag_hide", "")
        )
        hidden.add(_CRISP_DNA_HIDE_TAG.casefold())
        self.report._crisp_hidden_tags_cache = hidden
        return hidden

    def _crisp_visible_tags(self, obj):
        """
        Returns the tags of a record that the site states, in the order
        that the record holds them. A tag that the report hides, a tag
        without a name, and the tag of a private record that the site
        leaves out state nothing.
        """
        if obj is None:
            return []
        tag_handles = getattr(obj, "get_tag_list", None)
        if tag_handles is None:
            return []
        incl_private = bool(self.report.options.get("incl_private", False))
        hidden = self._crisp_hidden_tags()
        visible = []
        for tag_handle in tag_handles():
            tag = self.r_db.get_tag_from_handle(tag_handle)
            if tag is None:
                continue
            name = tag.get_name()
            if not name:
                continue
            if not incl_private and getattr(tag, "private", False):
                continue
            if name.casefold() in hidden:
                continue
            visible.append(tag)
        return visible

    def _crisp_tags_page_url(self):
        """
        Returns the address of the tag directory from the page that states
        a tag. The address honours the content management prefix, the
        language folder, and the depth of the page.
        """
        url_fname = "tags" + self.ext
        if self.usecms:
            if self.the_lang:
                return "/".join([self.target_uri, self.the_lang, url_fname])
            return "/".join([self.target_uri, url_fname])
        return self.report.build_url_fname(url_fname, None, self.uplink)

    def _crisp_dna_page_url(self, subject):
        """
        Returns the address of the directory page of one tested kit from
        the page that states that kit, or None where the site states no
        page for the kit. The address honours the content management
        prefix, the language folder, and the depth of the page.
        """
        fname = (subject or {}).get("fname")
        if not fname:
            return None
        url_fname = fname + self.ext
        if self.usecms:
            if self.the_lang:
                return "/".join([self.target_uri, self.the_lang, url_fname])
            return "/".join([self.target_uri, url_fname])
        return self.report.build_url_fname(url_fname, None, self.uplink)

    def _crisp_person_has_named_tag(self, person, name):
        """
        Returns whether a record carries a tag of the given name. The tag
        resolves through the proxy database of the report, so a tag that
        the privacy filter withholds states no mark of its own.
        """
        return _crisp_person_has_tag(self.r_db, person, name)

    def _crisp_dna_notes_published(self):
        """
        Returns whether the site prints the notes of a DNA association. A
        note of a DNA association states the working evidence of a match,
        so it prints only in a run that includes the records marked
        private, and never on a published site.
        """
        return bool(self.report.options.get("incl_private", False))

    def _crisp_tag_anchor_map(self):
        """
        Returns the anchor of the card of every tag of the tag directory,
        in the order of the directory. The map settles once for each
        language pass of the report, so a pill and the card that it
        targets state the same anchor.
        """
        cached = getattr(self.report, "_crisp_tag_anchor_cache", None)
        if cached is not None:
            return cached
        groups = getattr(self.report, "_crisp_tag_groups", {})
        anchors = set()
        anchor_map = {}
        for position, label in enumerate(
            sorted(groups, key=self.rlocale.sort_key), start=1
        ):
            anchor_map[label] = _crisp_anchor(label, position, anchors)
        self.report._crisp_tag_anchor_cache = anchor_map
        return anchor_map

    def append_to_place_lat_long(self, place, event, place_lat_long):
        """
        Records the coordinate of a place for the map pages, so the map
        and its roster state the events that the site presents alone. A
        place without coordinates of its own reaches the map at the
        coordinates of its nearest enclosing place when the report asks
        for the fallback, and its name then states that it is
        approximate.
        """
        if place_lat_long is None:
            return
        if self._crisp_event_hidden(event):
            return
        place_handle = place.get_handle()
        event_date = event.get_date_object()
        found = any(
            data[3] == place_handle and data[4].get_date_object() == event_date
            for data in place_lat_long
        )
        if found:
            return
        lat_f, lon_f, fallback_place = self._crisp_resolve_place_coords(
            place
        )
        if lat_f is None or lon_f is None:
            return
        placetitle = _pd.display(self.r_db, place, fmt=0)
        if fallback_place is not None:
            placetitle = "%s %s" % (placetitle, self._("(approximate)"))
        place_lat_long.append(
            [
                "%.8f" % lat_f,
                "%.8f" % lon_f,
                placetitle,
                place_handle,
                event,
            ]
        )

    def _bkref_class_generated(self, obj_class):
        """
        Returns whether the site generates the pages of an object class.
        The source and the citation classes follow the source option, and
        the media class follows the gallery option of the report.
        """
        options = self.report.options
        if obj_class == Family:
            return options.get("inc_families", True)
        if obj_class == Event:
            return options.get("inc_events", True)
        if obj_class == Place:
            return options.get("inc_places", True)
        if obj_class in (Source, Citation):
            return options.get("inc_sources", True)
        if obj_class == Repository:
            return options.get("inc_repository", True)
        if obj_class == Media:
            return options.get("gallery", True) and not options.get(
                "create_thumbs_only", False
            )
        return True

    def _bkref_entry_allowed(self, entry):
        """
        Returns whether one back-reference entry reaches a generated page.
        An entry of the source or the citation class follows its own
        option alone, and an entry of another class reaches the list when
        the site generates that class or the record states no page of its
        own.
        """
        if entry[0] in (Source, Citation):
            return self._bkref_class_generated(entry[0])
        if self._bkref_class_generated(entry[0]):
            return True
        info = self.report.obj_dict.get(entry[0], {}).get(entry[1])
        return (
            isinstance(info, tuple)
            and bool(info)
            and info[0] == ""
        )

    def _filter_bkrefs(self, bkref_list, excluded=None):
        """
        Returns the entries of a back-reference list that reach a
        generated page, omitting an event whose type the report states
        elsewhere or leaves out, an association whose partner the site
        leaves out, and every entry that the caller states as already
        held by the page.
        """
        excluded = excluded or set()
        return [
            entry
            for entry in bkref_list
            if self._bkref_entry_allowed(entry)
            and (entry[0], entry[1]) not in excluded
            and not (
                entry[0] == Event
                and self._crisp_event_handle_hidden(entry[1])
            )
            and self._crisp_bkref_partner_visible(entry, excluded)
        ]

    def _crisp_bkref_partner_visible(self, entry, excluded):
        """
        Returns False for a back-reference entry of a person association
        whose partner the site states no page for or leaves out of the
        site, so a citation card never names a partner that the reader
        cannot reach.
        """
        if entry[0] != Person or len(entry) <= 2:
            return True
        parsed = _crisp_with_role(entry[2])
        if parsed is None:
            return True
        target_handle = parsed[0]
        if target_handle not in self.report.obj_dict.get(Person, {}):
            return False
        if (Person, target_handle) in excluded:
            return False
        return self.r_db.get_person_from_handle(target_handle) is not None

    def _crisp_bkref_heading(self, obj_class):
        """
        Returns the plain heading of a connected-records section. The
        heading names the records that the reader meets on the page rather
        than the class of the entries beneath it, so a media page states
        the pages that show its image and a source page states the records
        that cite it.
        """
        headings = (
            (Source, self._("Cited by")),
            (Repository, self._("Sources held here")),
            (Media, self._("Appears on")),
        )
        for candidate, heading in headings:
            if obj_class is candidate:
                return heading
        return self._("People and families")

    def _crisp_bkref_dna_source(self, obj_class, obj_handle):
        """
        Returns whether the record under render is a DNA source, resolved
        from the title of the source.
        """
        if obj_class is not Source:
            return False
        source = self.r_db.get_source_from_handle(obj_handle)
        if source is None:
            return False
        return "dna" in (source.get_title() or "").casefold()

    def _crisp_dna_threshold_note(self, cm_val, longest_val, source_title):
        """
        Returns the subtitle of a DNA card as one line: the source that
        the roster of matches comes from, the order of that roster, and
        the thresholds that the report applies, so a reader sees which
        matches the card states. A limit that the report leaves at zero
        states no part, a source that states no title reads as this
        source, and a report that sets no limit states the order alone.
        """
        source = source_title or self._("this source")
        if cm_val > 0 and longest_val > 0:
            return self._(
                "DNA matches in %(source)s. Closest matches first "
                "(minimums of %(cm)s total and %(longest)s longest "
                "segment)."
            ) % {
                "source": source,
                "cm": _crisp_cm_text(cm_val),
                "longest": _crisp_cm_text(longest_val),
            }
        if cm_val > 0:
            return self._(
                "DNA matches in %(source)s. Closest matches first "
                "(minimum of %(cm)s total)."
            ) % {"source": source, "cm": _crisp_cm_text(cm_val)}
        if longest_val > 0:
            return self._(
                "DNA matches in %(source)s. Closest matches first "
                "(minimum of %(longest)s longest segment)."
            ) % {"source": source, "longest": _crisp_cm_text(longest_val)}
        return self._(
            "DNA matches in %(source)s. Closest matches first."
        ) % {"source": source}

    def display_bkref_list(self, obj_class, obj_handle, excluded=None):
        """
        Returns the connected records of a record as one section card, or
        None when no entry of the record reaches a generated page. A
        caller states the entries that another section of the page already
        holds, so the page never states one record twice. A DNA source
        states the order and the thresholds of its match roster beneath
        the heading of the card, and its entries read from the closest
        match to the distantest.
        """
        bkref_list = self.report.bkref_dict[obj_class][obj_handle]
        dna_source = self._crisp_bkref_dna_source(obj_class, obj_handle)
        subtitle = None
        if dna_source:
            data = self.report._crisp_dna_data()
            source = self.r_db.get_source_from_handle(obj_handle)
            source_title = source.get_title() if source is not None else ""
            subtitle = self._crisp_dna_threshold_note(
                data["threshold"],
                data["longest_threshold"],
                source_title,
            )
        section, body = self._crisp_section(
            "references",
            self._crisp_bkref_heading(obj_class),
            subtitle=subtitle,
        )
        roster = self.display_bkref(
            bkref_list,
            0,
            excluded,
            dna_sort=dna_source,
            dedupe=obj_class is Source,
        )
        if not roster:
            return None
        body += roster
        return section

    def _bkref_sort_role(self, entry):
        """
        Returns the key under which a back-reference entry sorts: a
        primary entry first, a family entry next, and every other entry by
        its role name, its date, or the neutral tier of the list.
        """
        role = entry[2]
        if isinstance(role, str) and role.startswith("with:"):
            return "3:" + role
        if role == "Primary":
            return "0"
        if role == "Family":
            return "1"
        if self.reference_sort:
            return role
        if len(role.split(":")) > 1:
            _calendar, date = role.split(":")
            if len(date.split(" ")) == 2:
                _modifier, date = date.split(" ")
            return date
        return "3"

    def _bkref_date_label(self, role, gid):
        """
        Returns the date that a role states in ISO form, stated in the
        language and the calendar of the record, together with the type of
        the event that the date belongs to when the record states one.
        """
        if role.count(":") > 1:
            calendar, role = role.split(":", 1)
        else:
            calendar, role = role.split(":")
        if len(role.split(" - ")) > 1:
            first, second = role.split(" - ")
            role = self._("between") + " " + first + " "
            role += self._("and") + " " + second
        elif len(role.split(" ")) == 2:
            prefix, date_text = role.split(" ")
            if "aft" in prefix:
                role = self._("after") + " " + date_text
            elif "bef" in prefix:
                role = self._("before") + " " + date_text
            elif prefix in ("abt", "about"):
                role = self._("about") + " " + date_text
            elif "c" in prefix:
                role = self._("circa") + " " + date_text
            elif "around" in prefix:
                role = self._("around") + " " + date_text
        date = _dp.parse(role)
        cdate = date.to_calendar(Date.calendar_names[int(calendar)])
        label = self.rlocale.get_date(cdate)
        event_type = self.event_for_date(gid, cdate)
        if event_type:
            label += " " + event_type
        return label

    def _bkref_role_label(self, role, gid):
        """
        Returns the statement that a back-reference role makes as one line
        of metadata: the lifetime of the person when the report sorts its
        references by date, the translated date of an ISO role, and the
        translated name of any other role. A role that resolves to no
        statement returns an empty string, and the role of an association
        back reference states no line at all because the roster names the
        partner beside the linked record.
        """
        if isinstance(role, str) and role.startswith("with:"):
            return ""
        if not role:
            return ""
        if self.reference_sort:
            person = self.r_db.get_person_from_gramps_id(gid)
            label = self._crisp_lifespan_plain(person) if person else ""
        elif role[1:2] == ":":
            label = self._bkref_date_label(role, gid)
        else:
            label = self._(role)
        label = label.strip()
        if label[:1] == "(" and label[-1:] == ")":
            label = label[1:-1].strip()
        if label in ("", "-"):
            return ""
        return label

    def _collect_bkref_rows(self, bkref_list, context_label="", excluded=None):
        """
        Returns the entries of a back-reference list as flat tuples of the
        path, the name, the identifier, the role, the context label, and
        the handle of one entry. A grouped record states its label as the
        context of the entries that it holds, and a group that states no
        label passes the context of its parent to its entries. An entry
        that the caller states as already held by the page states no row.
        """
        rows = []
        for bkref_class, bkref_handle, role in sorted(
            self._filter_bkrefs(bkref_list, excluded),
            key=self._bkref_sort_role,
        ):
            info = self.report.obj_dict[bkref_class][bkref_handle]
            if not isinstance(info, tuple) or len(info) < 2:
                continue
            path = info[0]
            name = info[1]
            gid = info[2] if len(info) > 2 else ""
            if path == "":
                sub_context = name.strip() or context_label
                rows.extend(
                    self._collect_bkref_rows(
                        self.report.bkref_dict[bkref_class][bkref_handle],
                        sub_context,
                        excluded,
                    )
                )
                continue
            rows.append(
                (path, name, gid, role, context_label, bkref_handle)
            )
        return rows

    def _crisp_bkref_lifespan_span(self, person):
        """
        Returns the birth and death years of a participant of an
        association as one quiet span in parentheses, or None where the
        record states no year.
        """
        if person is None:
            return None
        return self._lifespan_capsule(person)

    def _crisp_bkref_cm_value(self, role, label=""):
        """
        Returns the shared centimorgans that a back-reference entry
        states: the figure of the relation of the association, or the
        figure of the citation label beneath the row where the relation
        states the provider alone. An entry that states no figure and no
        association states -1.
        """
        parsed = _crisp_with_role(role)
        if parsed is None:
            return -1.0
        total, _longest, _segments = _crisp_parse_cm_sentence(parsed[1])
        if total is None and label:
            total, _longest, _segments = _crisp_parse_cm_sentence(label)
        return total if total is not None else -1.0

    def _crisp_bkref_dna_sort_key(self, row):
        """
        Returns the key under which a back-reference row of a DNA source
        sorts: the shared centimorgans from the closest match to the
        distantest, then the name of the holder. A row that states no
        figure reads after every row that states one.
        """
        cm = self._crisp_bkref_cm_value(row[3], row[4])
        rank = -cm if cm >= 0 else float("inf")
        return (rank, row[1])

    def _crisp_bkref_evidence(
        self, relation, context_label="", dna_source=True
    ):
        """
        Returns the evidence of an association as the parts that state it,
        in the order that a reader follows: the shared centimorgans, the
        segment metric, the prose of the citation label, and the testing
        service. The relation of the reference states the evidence of the
        match, and a relation that states the provider alone reads its
        figures from the label of the citation beneath the row. A row of a
        DNA source states the testing service even where the relation and
        the label name none, which reads as the unknown label, while a row
        of another source that states no figure and no service states no
        part.
        """
        total, longest, segments = _crisp_parse_cm_sentence(relation)
        if total is None and longest is None and segments is None:
            total, longest, segments = _crisp_parse_cm_sentence(
                context_label or ""
            )
        provider = _crisp_relation_service(relation)
        if not provider:
            provider = _crisp_dna_service(context_label or "")
        parts = self._crisp_dna_evidence(
            {
                "cm": total,
                "longest": longest,
                "segments": segments,
            },
            dna_source=False,
        )
        remainder = self._crisp_bkref_evidence_remainder(
            relation, context_label
        )
        if remainder:
            parts.append(
                Html(
                    "span",
                    html_escape(remainder),
                    class_="crisp-citation-text",
                    inline=True,
                )
            )
        if not provider and dna_source:
            provider = self._("Unknown")
        if provider:
            parts.append(
                Html(
                    "span",
                    html_escape(provider),
                    class_="crisp-provider-tag",
                    inline=True,
                )
            )
        return parts

    def _crisp_bkref_evidence_remainder(self, relation, context_label):
        """
        Returns the prose of a citation label that stays once the figures
        of a match leave the label for the evidence spans, or None where
        the label states figures alone. A relation that states the figures
        of the match leaves the label whole, so the caller keeps it as the
        context of the row.
        """
        if not context_label:
            return None
        total, longest, segments = _crisp_parse_cm_sentence(relation)
        if total is not None or longest is not None or segments is not None:
            return context_label
        total, longest, segments = _crisp_parse_cm_sentence(context_label)
        if total is None and longest is None and segments is None:
            return context_label
        text = _CRISP_CM_PHRASE_RE.sub(" ", context_label)
        text = " ".join(text.split()).strip(" ,;:.-")
        return text or None

    def _crisp_dedupe_reciprocal(self, rows):
        """
        Returns the rows of a source page with the reciprocal duplicates
        of an association removed: where two records point at each other
        through the same citation, the row that states the stronger match
        stands and the mirror row leaves. The shared centimorgans decide
        which row stands. A row of another kind stands unchanged and keeps
        the order of the list.
        """
        chosen = {}
        for row in rows:
            parsed = _crisp_with_role(row[3])
            if parsed is None:
                continue
            key = (row[4], tuple(sorted((row[5], parsed[0]))))
            rank = self._crisp_bkref_cm_value(row[3], row[4])
            current = chosen.get(key)
            if current is None or rank > current[0]:
                chosen[key] = (rank, row)
        kept = []
        for row in rows:
            parsed = _crisp_with_role(row[3])
            if parsed is None:
                kept.append(row)
                continue
            key = (row[4], tuple(sorted((row[5], parsed[0]))))
            entry = chosen.get(key)
            if entry is not None and entry[1] is row:
                kept.append(row)
        return kept

    def display_bkref(
        self, bkref_list, depth=0, excluded=None, dna_sort=False, dedupe=False
    ):
        """
        Returns the roster of a back-reference list as one flat roster of
        the entries that reach a generated page, or an empty string when
        no entry reaches one. Every entry begins on the single left edge of
        the section, so a grouped record states its label on the row of
        each entry that it holds rather than above a roster of its own. A
        source page states an association once where two records point at
        each other, and a DNA source reads from the closest match to the
        distantest. A standard source page states one row per record that
        the source supports.
        """
        if dedupe and not dna_sort:
            return self._render_source_bkref_roster(bkref_list, excluded)
        rows = self._collect_bkref_rows(bkref_list, "", excluded)
        if dedupe:
            rows = self._crisp_dedupe_reciprocal(rows)
        if dna_sort:
            rows.sort(key=self._crisp_bkref_dna_sort_key)
        if not rows:
            return ""
        roster = Html("ul", class_="crisp-person-roster")
        for row in rows:
            roster += self._crisp_bkref_item(row, dna_sort)
        return roster

    def _crisp_bkref_item(self, row, dna_sort=False):
        """
        Returns one roster row of a back-reference list: the linked
        record, the lifespan of an association holder, its partner, and
        the metadata line of the row.
        """
        path, name, gid, role, context_label, handle = row
        item = Html("li", inline=True)
        url = self.report.build_url_fname(path, uplink=self.uplink)
        item += Html("a", html_escape(name), href=url)
        parts = []
        role_label = self._bkref_role_label(role, gid)
        parsed = _crisp_with_role(role)
        context_shown = True
        if parsed is not None:
            target_handle, relation = parsed
            holder = self.r_db.get_person_from_handle(handle)
            holder_life = self._crisp_bkref_lifespan_span(holder)
            if holder_life is not None:
                item += " "
                item += holder_life
            context_shown = self._crisp_bkref_with_details(
                item,
                target_handle,
                relation,
                context_label,
                dna_sort,
            )
            # A documentary association states its own relationship label,
            # such as Godfather, in the metadata of the row, so the roster
            # names the tie that the source supports.
            if not dna_sort and not role_label:
                relation_label = relation.strip()
                if relation_label:
                    parts.append(relation_label)
        if role_label:
            parts.append(role_label)
        if context_label and context_shown:
            parts.append(context_label)
        if not self.noid and gid:
            parts.append("[%s]" % gid)
        for part in parts:
            item += " "
            item += Html(
                "span",
                html_escape(part),
                class_="crisp-lifespan",
                inline=True,
            )
        return item

    def _crisp_bkref_with_details(
        self, item, target_handle, relation, context_label, dna_sort
    ):
        """
        States the partner of an association, the lifespan of that
        partner, and the evidence of the relation on one roster row, and
        returns whether the context of the row still states on the
        metadata line of the row.
        """
        context_shown = True
        target_info = self.report.obj_dict.get(Person, {}).get(
            target_handle
        )
        if isinstance(target_info, tuple) and len(target_info) >= 2:
            item += " "
            item += self._("with")
            item += " "
            if target_info[0]:
                target_url = self.report.build_url_fname(
                    target_info[0], uplink=self.uplink
                )
                item += Html(
                    "a",
                    html_escape(target_info[1]),
                    href=target_url,
                )
            else:
                item += html_escape(target_info[1])
            target = self.r_db.get_person_from_handle(target_handle)
            target_life = self._crisp_bkref_lifespan_span(target)
            if target_life is not None:
                item += " "
                item += target_life
        evidence = self._crisp_bkref_evidence(
            relation,
            context_label if dna_sort else "",
            dna_source=dna_sort,
        )
        for part in evidence:
            item += " "
            item += part
        if dna_sort and context_label:
            context_shown = False
        return context_shown

    def _crisp_citation_entries(self, citation_handle, excluded):
        """
        Returns the records that state one citation and reach a page of
        the site, omitting an event that the report states elsewhere or
        leaves out and every entry that the caller states as already held
        by the page.
        """
        entries = []
        for entry in self.report.bkref_dict[Citation].get(
            citation_handle, ()
        ):
            if not self._bkref_entry_allowed(entry):
                continue
            if (entry[0], entry[1]) in excluded:
                continue
            if entry[0] == Event and self._crisp_event_handle_hidden(
                entry[1]
            ):
                continue
            entries.append(entry)
        return entries

    @staticmethod
    def _crisp_add_fact(labels, label):
        """
        Appends one fact label to the labels of a roster row where the
        row states it no other time.
        """
        if label and label not in labels:
            labels.append(label)

    def _crisp_collect_name_facts(
        self, name, citation_handle, labels, default_label
    ):
        """
        Appends the label of a name that one citation supports to the
        labels of the roster: the default label of the caller, or the
        type of the name where the caller states none.
        """
        if name is None:
            return
        if citation_handle not in (name.get_citation_list() or []):
            return
        label = default_label
        if label is None:
            name_type = name.get_type().xml_str()
            label = self._(name_type) if name_type else self._("Name")
        self._crisp_add_fact(labels, label)

    def _crisp_collect_event_facts(
        self, event_ref_list, citation_handle, labels, owned_events
    ):
        """
        Appends the label of every event that one citation supports to
        the labels of the roster and records its handle, so the roster
        states the event once.
        """
        for event_ref in event_ref_list or []:
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            supported = citation_handle in (
                event.get_citation_list() or []
            )
            if not supported:
                supported = citation_handle in (
                    event_ref.get_citation_list() or []
                )
            if not supported:
                for attr in event.get_attribute_list() or []:
                    if citation_handle in (
                        attr.get_citation_list() or []
                    ):
                        supported = True
                        break
            if supported:
                owned_events.add(event_ref.ref)
                self._crisp_add_fact(
                    labels, self._crisp_event_label(event)
                )

    def _crisp_collect_group_facts(
        self, db_obj, citation_handle, labels, owned_events
    ):
        """
        Appends the events, the attributes, and the ordinances of a
        record that one citation supports to the labels of the roster.
        """
        self._crisp_collect_event_facts(
            db_obj.get_event_ref_list(),
            citation_handle,
            labels,
            owned_events,
        )
        for attr in db_obj.get_attribute_list() or []:
            if not _crisp_visible_attr(attr):
                continue
            if citation_handle in (attr.get_citation_list() or []):
                self._crisp_add_fact(
                    labels, self._(attr.get_type().xml_str())
                )
        for ordinance in db_obj.get_lds_ord_list() or []:
            if citation_handle in (
                ordinance.get_citation_list() or []
            ):
                self._crisp_add_fact(
                    labels, self._(ordinance.type2str())
                )

    def _crisp_collect_person_facts(
        self, person, citation_handle, labels, owned_events
    ):
        """
        Appends the facts of a person that one citation supports to the
        labels of the roster and records the events that the labels
        already state.
        """
        if citation_handle in (person.get_citation_list() or []):
            self._crisp_add_fact(labels, self._("Summary"))
        self._crisp_collect_name_facts(
            person.get_primary_name(),
            citation_handle,
            labels,
            self._("Name"),
        )
        for name in person.get_alternate_names() or []:
            self._crisp_collect_name_facts(
                name, citation_handle, labels, None
            )
        self._crisp_collect_group_facts(
            person, citation_handle, labels, owned_events
        )
        for address in person.get_address_list() or []:
            if citation_handle in (address.get_citation_list() or []):
                self._crisp_add_fact(labels, self._("Address"))
        if not self.report.options.get("inc_families", True):
            for family_handle in person.get_family_handle_list() or []:
                family = self.r_db.get_family_from_handle(family_handle)
                if family is not None:
                    self._crisp_collect_group_facts(
                        family, citation_handle, labels, owned_events
                    )

    def _crisp_collect_family_facts(
        self, family, citation_handle, labels, owned_events
    ):
        """
        Appends the facts of a family that one citation supports to the
        labels of the roster and records the events that the labels
        already state.
        """
        if citation_handle in (family.get_citation_list() or []):
            self._crisp_add_fact(labels, self._("Family"))
        self._crisp_collect_group_facts(
            family, citation_handle, labels, owned_events
        )

    def _crisp_cited_fact_labels(
        self, ref_class, ref_handle, citation_handle, owned_events
    ):
        """
        Returns the labels of the facts of one record that one citation
        supports. A person states the summary, the names, the events,
        the addresses, the attributes, and the ordinances that cite the
        citation, and a family states its own facts in the same way.
        """
        labels = []
        if ref_class == Person:
            person = self.r_db.get_person_from_handle(ref_handle)
            if person is None:
                return labels
            self._crisp_collect_person_facts(
                person, citation_handle, labels, owned_events
            )
        elif ref_class == Family:
            family = self.r_db.get_family_from_handle(ref_handle)
            if family is None:
                return labels
            self._crisp_collect_family_facts(
                family, citation_handle, labels, owned_events
            )
        return labels

    def _crisp_target_sort_key(self, key):
        """
        Returns the key under which the targets of a source roster sort:
        by the name that the site states for the record, then by its
        identifier and class.
        """
        ref_class, ref_handle = key
        info = self.report.obj_dict.get(ref_class, {}).get(ref_handle)
        name = ""
        gid = ""
        if isinstance(info, tuple) and len(info) >= 2:
            name = (info[1] or "").casefold()
            if len(info) > 2:
                gid = info[2] or ""
        return (name, gid, ref_class.__name__)

    def _crisp_source_detail_list(self, entries):
        """
        Returns the facts that one target of a source roster states as
        one ordered list of lines. A fact that appears with a page and
        without one states the page alone, and an identical line states
        once.
        """
        pairs = set(entries)
        with_page = {
            label for label, page in pairs if page and label is not None
        }
        lines = []
        for label, page in sorted(
            pairs, key=lambda item: (item[0] or "", item[1] or "")
        ):
            if label is None:
                text = page
            elif page:
                text = "%s (%s)" % (label, page)
            elif label in with_page:
                continue
            else:
                text = label
            if text and text not in lines:
                lines.append(text)
        return lines

    def _crisp_citation_on_family(self, person, citation_handle):
        """
        Returns whether one citation that a person states also supports
        a fact of a family of the person that the site states, so the
        reference roster of the union carries the citation instead of a
        separate row for the person.
        """
        for family_handle in person.get_family_handle_list() or []:
            if family_handle not in self.report.obj_dict.get(Family, {}):
                continue
            family = self.r_db.get_family_from_handle(family_handle)
            if family is None:
                continue
            if self._crisp_citation_in_family(family, citation_handle):
                return True
        return False

    def _crisp_citation_in_family(self, family, citation_handle):
        """
        Returns whether one citation supports a union, one of its
        attributes, one of its ordinances, or one of its events.
        """
        records = [family]
        records.extend(family.get_attribute_list() or [])
        records.extend(family.get_lds_ord_list() or [])
        for record in records:
            if citation_handle in (record.get_citation_list() or []):
                return True
        return self._crisp_citation_in_family_events(family, citation_handle)

    def _crisp_citation_in_family_events(self, family, citation_handle):
        """
        Returns whether one citation supports an event of a union, the
        reference of that event, or an attribute of that event.
        """
        for event_ref in family.get_event_ref_list() or []:
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            if citation_handle in (event.get_citation_list() or []):
                return True
            if citation_handle in (event_ref.get_citation_list() or []):
                return True
            for attr in event.get_attribute_list() or []:
                if citation_handle in (attr.get_citation_list() or []):
                    return True
        return False

    def _crisp_event_owning_family(self, event_handle, excluded):
        """
        Returns the handle of a family that the site states and that
        points at one event, so an event of a union states within the
        row of the union. A family that the caller states as already
        held states no second row.
        """
        entries = self.report.bkref_dict.get(Event, {}).get(
            event_handle, ()
        )
        for bkref_class, bkref_handle, _dummy_role in entries:
            if bkref_class != Family:
                continue
            if bkref_handle not in self.report.obj_dict.get(Family, {}):
                continue
            if (Family, bkref_handle) in excluded:
                continue
            return bkref_handle
        return None

    def _crisp_collect_source_citations(self, bkref_list, excluded):
        """
        Returns the citations of a source page that state at least one
        visible reference, as tuples of the citation handle, the page of
        the citation, and its reference entries.
        """
        citations = []
        for entry in bkref_list:
            if not self._bkref_entry_allowed(entry):
                continue
            if (entry[0], entry[1]) in excluded:
                continue
            if entry[0] != Citation:
                continue
            citations.append(entry[1])
        cite_data = []
        for citation_handle in citations:
            citation = self.r_db.get_citation_from_handle(
                citation_handle
            )
            if citation is None:
                continue
            page = (citation.get_page() or "").strip()
            entries = self._crisp_citation_entries(
                citation_handle, excluded
            )
            if entries:
                cite_data.append((citation_handle, page, entries))
        return cite_data

    def _crisp_assoc_rows(self, cite_data):
        """
        Returns one association row per visible association of the
        citations, stating the partner record of the association.
        """
        assoc_rows = []
        assoc_seen = set()
        for _dummy_handle, _dummy_page, entries in cite_data:
            for ref_class, ref_handle, role in entries:
                if _crisp_with_role(role) is None:
                    continue
                key = (ref_handle, role)
                if key in assoc_seen:
                    continue
                assoc_seen.add(key)
                info = self.report.obj_dict.get(ref_class, {}).get(
                    ref_handle
                )
                if not isinstance(info, tuple) or len(info) < 2:
                    continue
                path = info[0]
                name = info[1]
                gid = info[2] if len(info) > 2 else ""
                assoc_rows.append(
                    (path, name, gid, role, "", ref_handle)
                )
        return assoc_rows

    def _crisp_target_row(
        self,
        ref_class,
        ref_handle,
        citation_handle,
        page,
        add_target,
        targets,
        owned_events,
    ):
        """
        Adds the facts of one non-association reference to the target
        map of the roster.
        """
        labels = self._crisp_cited_fact_labels(
            ref_class, ref_handle, citation_handle, owned_events
        )
        if labels:
            key = add_target(ref_class, ref_handle)
            for label in labels:
                targets[key].append((label, page))
            return
        if ref_class == Person and self.report.options.get(
            "inc_families", True
        ):
            person = self.r_db.get_person_from_handle(ref_handle)
            if person is not None and self._crisp_citation_on_family(
                person, citation_handle
            ):
                return
        key = add_target(ref_class, ref_handle)
        targets[key].append((None, page))

    def _crisp_event_target_row(
        self,
        ref_class,
        ref_handle,
        page,
        excluded,
        add_target,
        targets,
        owned_events,
    ):
        """
        Adds one pending event of the citations to the target map of
        the roster, under the family that owns the event when the
        report states that family.
        """
        if ref_handle in owned_events:
            return
        if self.report.options.get("inc_families", True):
            fam_handle = self._crisp_event_owning_family(
                ref_handle, excluded
            )
            event = self.r_db.get_event_from_handle(ref_handle)
            if fam_handle is not None and event is not None:
                key = add_target(Family, fam_handle)
                targets[key].append(
                    (self._crisp_event_label(event), page)
                )
                return
        key = add_target(ref_class, ref_handle)
        targets[key].append((None, page))

    def _crisp_target_rows(self, cite_data, excluded):
        """
        Returns the ordered target keys and the fact rows of every
        target record of the citations.
        """
        targets = {}
        target_order = []
        owned_events = set()

        def add_target(ref_class, ref_handle):
            key = (ref_class, ref_handle)
            if key not in targets:
                targets[key] = []
                target_order.append(key)
            return key

        pending_events = []
        for citation_handle, page, entries in cite_data:
            for ref_class, ref_handle, role in entries:
                if _crisp_with_role(role) is not None:
                    continue
                if ref_class == Event:
                    pending_events.append(
                        (ref_class, ref_handle, page)
                    )
                    continue
                self._crisp_target_row(
                    ref_class,
                    ref_handle,
                    citation_handle,
                    page,
                    add_target,
                    targets,
                    owned_events,
                )
        for ref_class, ref_handle, page in pending_events:
            self._crisp_event_target_row(
                ref_class,
                ref_handle,
                page,
                excluded,
                add_target,
                targets,
                owned_events,
            )
        return target_order, targets

    def _crisp_map_source_targets(self, cite_data, excluded):
        """
        Returns the association rows, the ordered target keys, and the
        fact rows of the targets of a source page.
        """
        assoc_rows = self._crisp_assoc_rows(cite_data)
        target_order, targets = self._crisp_target_rows(
            cite_data, excluded
        )
        return assoc_rows, target_order, targets

    def _crisp_source_target_item(self, key, targets):
        """
        Returns one target record of a source roster as a list item
        that states the record, its supported facts, and the page of
        each citation, or None when the record states no link info.
        """
        ref_class, ref_handle = key
        info = self.report.obj_dict.get(ref_class, {}).get(ref_handle)
        if not isinstance(info, tuple) or len(info) < 2:
            return None
        path = info[0]
        name = info[1]
        gid = info[2] if len(info) > 2 else ""
        details = self._crisp_source_detail_list(targets[key])
        if not self.noid and gid:
            details.append("[%s]" % gid)
        item = Html("li", inline=True)
        if path:
            url = self.report.build_url_fname(
                path, uplink=self.uplink
            )
            item += Html("a", html_escape(name), href=url)
        else:
            item += html_escape(name)
        if details:
            item += " "
            item += Html(
                "span",
                html_escape(", ".join(details)),
                class_="crisp-lifespan",
                inline=True,
            )
        return item

    def _crisp_render_source_target_roster(
        self, target_order, targets, assoc_rows
    ):
        """
        Returns the populated roster of a source page, or an empty
        string when the page states no visible reference.
        """
        roster = Html("ul", class_="crisp-person-roster")
        rendered = 0
        for row in self._crisp_dedupe_reciprocal(assoc_rows):
            roster += self._crisp_bkref_item(row)
            rendered += 1
        for key in sorted(
            target_order, key=self._crisp_target_sort_key
        ):
            item = self._crisp_source_target_item(key, targets)
            if item is not None:
                roster += item
                rendered += 1
        if not rendered:
            return ""
        return roster

    def _render_source_bkref_roster(self, bkref_list, excluded=None):
        """
        Returns the references of a source page as one roster. An
        association row names the partner of the association. Every
        other target record states once, with the facts of that record
        that the source supports and the page of each citation beside
        them, so a reader reaches each record in one row.
        """
        excluded = excluded or set()
        cite_data = self._crisp_collect_source_citations(
            bkref_list, excluded
        )
        assoc_rows, target_order, targets = self._crisp_map_source_targets(
            cite_data, excluded
        )
        return self._crisp_render_source_target_roster(
            target_order, targets, assoc_rows
        )

    def complete_people(self, tcell, first_person, handle_list, uplink=True):
        """
        Returns the participants of an event with one space between the
        entries that state a person or a union, so a line that a reader
        copies keeps the name of one participant apart from the name of
        the participant beside it. Every entry resolves through the
        renderer of the base report, so a person entry and a union entry
        keep the label of their own kind.
        """
        for index, participant in enumerate(handle_list):
            if index:
                tcell += " "
            super().complete_people(
                tcell, first_person, [participant], uplink
            )

    def add_image(self, option_name, head, height=0):
        """
        Returns the image division of a page option, or None when the
        option states no image. The division states the regions of the
        image, the source and the alternative text of the image, and the
        gallery link of the record, and that link states no tooltip
        attribute.
        """
        pic_id = self.report.options[option_name]
        if not pic_id:
            return None
        obj = self.r_db.get_media_from_gramps_id(pic_id)
        if obj is None:
            return None

        _region_items = self.media_ref_rect_regions(
            obj.get_handle(), linkurl=self.uplink
        )

        mime_type = obj.get_mime_type()
        if not _crisp_is_browser_image(mime_type, obj.get_path() or ""):
            return None

        try:
            newpath, dummy_tpath = self.report.prepare_copy_media(obj)
            newpathc = newpath
            if self.the_lang and self.report.archive:
                dummy_field, dummy_sep, second_field = (
                    newpath.partition("/")
                )
                newpathc = second_field
            if self.usecms:
                newpathc = newpathc.replace(self.target_uri + "/", "")
                newpathc = newpathc.replace(
                    self.target_uri[1:] + "/", ""
                )
            self.report.copy_file(
                media_path_full(self.r_db, obj.get_path()), newpathc
            )

            with Html(
                "div",
                id="GalleryDisplay",
                style="width: auto; height: auto",
            ) as image:
                if _region_items:
                    regions = Html("ol", class_="RegionBox")
                    while _region_items:
                        (
                            name,
                            coord_x,
                            coord_y,
                            width,
                            height,
                            linkurl,
                        ) = _region_items.pop()
                        regions += Html(
                            "li",
                            style="left:%d%%; "
                            "top:%d%%; "
                            "width:%d%%; "
                            "height:%d%%;"
                            % (coord_x, coord_y, width, height),
                        ) + (
                            Html(
                                "a",
                                Html("span", name, inline=True),
                                href=linkurl,
                                inline=True,
                            )
                        )
                    image += regions

                descr = html_escape(obj.get_description())
                newpath = self.report.build_url_fname(
                    newpath, image=True
                )
                fname = (
                    self.report.build_url_fname(
                        obj.get_handle(),
                        "img",
                        uplink=2,
                        image=True,
                    )
                    + self.ext
                )
                inc_gallery = self.report.options["gallery"]
                if not self.create_thumbs_only and inc_gallery:
                    img_link = Html("a", href=fname) + (
                        Html("img", src=newpath, alt=descr)
                    )
                else:
                    img_link = Html("img", src=newpath, alt=descr)
                image += img_link

            return image

        except (IOError, OSError) as msg:
            self.r_user.warn(
                self._("Could not add photo to page"), str(msg)
            )

        return None

    def _crisp_section(
        self,
        section_id,
        title,
        extra_class="",
        collapsible=False,
        open_card=False,
        subtitle=None,
        with_body=True,
        band_link=None,
    ):
        """
        Returns the shell of one section of a page together with the body
        that holds its records: a card carrying a header band that names
        the section, and the body beneath that band. The heading and the
        content of a section belong to the same surface. A caller may name
        a further class that the section states.

        A collapsible card states its band as the control of the card, so
        the one label of the card opens and closes it, and the card that
        the report states open begins open. The band states the name and
        the count of the records of the card, so no second control inside
        the card repeats it. A line that a caller names as the subtitle
        stands beneath the name inside the band, so it reads as the note
        of the card rather than as the first of its records.

        A card whose content is one destination states that destination
        as its band, so the name of the card is the control that opens
        it and the card states no body at all.
        """
        classes = "subsection crisp-section"
        if extra_class:
            classes += " " + extra_class
        section = Html("section", class_=classes, id=section_id)
        body = Html("div", class_="crisp-section-body")
        if collapsible:
            attr = ' data-crisp-card="%s"' % section_id
            if open_card:
                attr += ' open="open"'
            details = Html(
                "details",
                class_="crisp-card-disclosure",
                attr=attr,
            )
            section += details
            head = Html("summary", class_="crisp-section-head")
            details += head
            head += Html("h3", title, inline=True)
            if with_body:
                details += body
            return section, body
        head = Html("header", class_="crisp-section-head")
        section += head
        if band_link:
            link = Html("a", class_="familymap", href=band_link)
            link += Html("h3", title, inline=True)
            link += Html(
                "span",
                inline=True,
                class_="crisp-map-marker",
                attr='aria-hidden="true"',
            )
            head += link
        else:
            head += Html("h3", title, inline=True)
        if subtitle is not None:
            head += Html(
                "div",
                html_escape(subtitle),
                class_="crisp-section-subtitle",
            )
        if with_body:
            section += body
        return section, body

    @staticmethod
    def _crisp_place_own_coords(place):
        """
        Returns the coordinates of a place as a pair of floats, or None
        where the record states no usable coordinates of its own.
        """
        lat = place.get_latitude()
        lon = place.get_longitude()
        if not lat or not lon:
            return None
        lat_s, lon_s = conv_lat_lon(lat, lon, "D.D8")
        try:
            return (float(lat_s), float(lon_s))
        except (TypeError, ValueError):
            return None

    def _crisp_ancestor_place_coords(self, place):
        """
        Returns the coordinates of the nearest enclosing place that
        states them, together with that place, or three empty values
        where no enclosing place states a coordinate.
        """
        visited = {place.get_handle()}
        refs = list(place.get_placeref_list())
        index = 0
        while index < len(refs):
            ref = refs[index]
            index += 1
            handle = getattr(ref, "ref", None)
            if not handle:
                getter = getattr(ref, "get_reference_handle", None)
                if getter is not None:
                    handle = getter()
            if not handle or handle in visited:
                continue
            visited.add(handle)
            parent = self.r_db.get_place_from_handle(handle)
            if parent is None:
                continue
            coords = self._crisp_place_own_coords(parent)
            if coords is not None:
                return (coords[0], coords[1], parent)
            refs.extend(parent.get_placeref_list())
        return (None, None, None)

    def _crisp_resolve_place_coords(self, place):
        """
        Returns the coordinates of a place as a triple of the latitude,
        the longitude, and the enclosing place that stated them. A place
        that states its own coordinates returns them with None for the
        enclosing place. A place without coordinates reaches the nearest
        enclosing place that states them when the report asks for the
        fallback, else it returns three empty values.
        """
        if place is None:
            return (None, None, None)
        coords = self._crisp_place_own_coords(place)
        if coords is not None:
            return (coords[0], coords[1], None)
        if not self.report.options.get("coord_fallback", False):
            return (None, None, None)
        return self._crisp_ancestor_place_coords(place)

    def _crisp_external_map_links(self, lat_f, lon_f, label=""):
        """
        Returns the external historical map links of a coordinate as a
        list of (text, address) pairs, each archive stated within the
        range that it covers, or an empty list when no archive applies.
        """
        links = []
        options = self.report.options
        if options.get("ext_map_nls", False) and (
            49.5 <= lat_f <= 61.5 and -11.0 <= lon_f <= 2.5
        ):
            links.append(
                (
                    "National Library of Scotland",
                    "https://maps.nls.uk/geo/explore/"
                    "#zoom=15&lat=%.6f&lon=%.6f&layers=6&b=1"
                    "&marker=%.6f,%.6f"
                    % (lat_f, lon_f, lat_f, lon_f),
                )
            )
        if options.get("ext_map_susudata", False) and (
            47.0 <= lat_f <= 56.0 and 5.5 <= lon_f <= 23.0
        ):
            links.append(
                (
                    "Susudata",
                    "https://www.susudata.de/messtisch/tk25.html"
                    "?lat=%.6f&lng=%.6f&zoom=14&marker=%s"
                    % (lat_f, lon_f, quote(label or "")),
                )
            )
        if options.get("ext_map_ohm", False):
            links.append(
                (
                    "OpenHistoricalMap",
                    "https://www.openhistoricalmap.org/"
                    "#map=14/%.6f/%.6f" % (lat_f, lon_f),
                )
            )
        return links

    def _crisp_ol_assets(self):
        """
        Returns the library assets that an interactive map of the site
        states: the jQuery support library, the OpenLayers script, and
        the OpenLayers stylesheet, pinned to one version that the site
        tests rather than to the version of the legacy report.
        """
        jquery = (
            "https://ajax.googleapis.com/ajax/libs/jquery/1.9.1/"
            "jquery.min.js"
        )
        ol_js = "https://openlayers.org/en/v6.15.1/build/ol.js"
        ol_css = "https://openlayers.org/en/v6.15.1/css/ol.css"
        return [
            Html("script", src=jquery, inline=True),
            Html("script", src=ol_js, inline=True),
            Html("link", href=ol_css, type="text/css", rel="stylesheet"),
        ]

    def _crisp_has_hist_layer(self):
        """
        Returns True when the site states a historical map layer beside
        the modern map of every map page, and the configured layer holds
        the source that it states.
        """
        options = self.report.options
        service = options.get("mapservice", "OpenStreetMap")
        layer = options.get("hist_layer", "none")
        if service == "Google" or not layer or layer == "none":
            return False
        if layer == "custom":
            return bool((options.get("hist_custom_url", "") or "").strip())
        return bool((options.get("hist_map_key", "") or "").strip())

    def _crisp_map_switcher_html(self):
        """
        Returns the switch bar of a map that states a historical layer,
        or None when no historical layer applies. The bar states one
        button per layer, and the reader toggles between the modern and
        the historical map of the record.
        """
        if not self._crisp_has_hist_layer():
            return None
        historical_first = (
            self.report.options.get("hist_default_view", "modern")
            == "historical"
        )
        modern_pressed = "false" if historical_first else "true"
        hist_pressed = "true" if historical_first else "false"
        switcher = Html(
            "div",
            class_="crisp-map-switcher",
            role="group",
            **{"aria-label": self._("Map layer")},
        )
        switcher += Html(
            "button",
            self._("Modern"),
            type="button",
            class_="crisp-map-switch-btn",
            **{
                "data-crisp-layer": "modern",
                "aria-pressed": modern_pressed,
            },
        )
        switcher += Html(
            "button",
            self._("Historical"),
            type="button",
            class_="crisp-map-switch-btn",
            **{
                "data-crisp-layer": "historical",
                "aria-pressed": hist_pressed,
            },
        )
        return switcher

    def _crisp_tracelife_links(
        self, links, person, ref, event, inc_events=True
    ):
        """
        Returns the popup markup of one event of a person as an encoded
        script string. Every address, every name, and every label states
        as document text, and each event follows its predecessor on a new
        line of the popup. An omitted event link states the plain label
        of the event type.
        """
        if not person:
            return links
        url_fct = self.report.build_url_fname_html
        ln_str = "<a href='%s' target='_self'>%s</a>"
        entry_html = ""
        bkref_class, bkref_hdle, role = ref
        if role in ("Marriage", "Divorce", "Family"):
            url = html_escape(url_fct(bkref_hdle, "fam", self.uplink))
            fam = self.r_db.get_family_from_handle(bkref_hdle)
            if fam is None:
                return links
            fam_name = html_escape(self.report.get_family_name(fam))
            entry_html = ln_str % (url, fam_name)
        elif bkref_class == Person:
            pers = self.r_db.get_person_from_handle(bkref_hdle)
            if pers is None:
                return links
            url = html_escape(url_fct(bkref_hdle, "ppl", self.uplink))
            ppl_lnk = ln_str % (url, html_escape(self.get_name(pers)))
            evt_type = html_escape(self._crisp_event_label(event))
            evt_date = self.rlocale.get_date(event.get_date_object())
            if inc_events:
                url = html_escape(
                    url_fct(event.get_handle(), "evt", self.uplink)
                )
                evt_lnk = ln_str % (url, evt_type)
            else:
                evt_lnk = evt_type
            if evt_date:
                evt_lnk += " (%s)" % html_escape(evt_date)
            entry_html = ppl_lnk + self._(":") + " " + evt_lnk
        if not entry_html:
            return links
        if links and links != "''":
            popup_html = json.loads(links) + "<br>" + entry_html
        else:
            popup_html = "<p>" + entry_html
        return _crisp_json_for_script(popup_html)

    def _crisp_ol_map_script(
        self,
        kind,
        tracelife_js,
        lon,
        lat,
        zoom,
        marker_path,
        radius=0,
        blur=0,
    ):
        """
        Returns the OpenLayers script of one map page. The script states
        the modern tile layer of the configured service, the historical
        layer beside it when the report states one, the markers or the
        heatmap of the record, the switch bar of the two layers, and the
        popup and tooltip overlays of the canvas. Every value that a
        record states reaches the script through the JSON serializer of
        the site, so no title and no address breaks the document.
        """
        j = _crisp_json_for_script
        options = self.report.options
        service = options.get("mapservice", "OpenStreetMap")
        hist = self._crisp_has_hist_layer()
        historical_first = hist and (
            options.get("hist_default_view", "modern") == "historical"
        )
        modern_visible = "false" if historical_first else "true"
        hist_visible = "true" if historical_first else "false"
        style = options.get("stamenopts", "toner")
        lines = []
        add = lines.append
        add('window.addEventListener("load", function() {')
        add("  var map;")
        add("  var marker_png = %s;" % j(marker_path))
        add("  var tracelife = %s;" % tracelife_js)
        add(
            "  var centerCoord = ol.proj.transform([%s, %s],"
            " 'EPSG:4326', 'EPSG:3857');"
            % (j(float(lon)), j(float(lat)))
        )
        add("  var zoom = %d;" % int(zoom))
        stamen_urls = {
            "toner": (
                "https://tiles.stadiamaps.com/tiles/"
                "stamen_toner/{z}/{x}/{y}.png"
            ),
            "terrain": (
                "https://tiles.stadiamaps.com/tiles/"
                "stamen_terrain/{z}/{x}/{y}.png"
            ),
            "watercolor": (
                "https://tiles.stadiamaps.com/tiles/"
                "stamen_watercolor/{z}/{x}/{y}.jpg"
            ),
            "alidade_smooth": (
                "https://tiles.stadiamaps.com/tiles/"
                "alidade_smooth/{z}/{x}/{y}.png"
            ),
        }
        stadia_attr = (
            "\u00a9 Stadia Maps, \u00a9 Stamen Design, "
            "\u00a9 OpenMapTiles, \u00a9 OpenStreetMap contributors"
        )
        if service == "OpenTopoMap":
            add("  var modernSource = new ol.source.XYZ({")
            add(
                "    url: %s,"
                % j(
                    "https://{a-c}.tile.opentopomap.org/"
                    "{z}/{x}/{y}.png"
                )
            )
            add(
                "    attributions: %s,"
                % j(
                    "Map data: \u00a9 OpenStreetMap contributors, "
                    "SRTM | Map style: \u00a9 OpenTopoMap (CC-BY-SA)"
                )
            )
            add("  });")
        elif service == "StamenMap":
            add(
                "  var stadiaKey = %s;"
                % j(options.get("stamenmapkey", "") or "")
            )
            add(
                "  var stadiaStyle = %s;"
                % j(stamen_urls.get(style, stamen_urls["toner"]))
            )
            add(
                '  if (stadiaKey) { stadiaStyle += "?api_key=" + '
                "encodeURIComponent(stadiaKey); }"
            )
            add("  var modernSource = new ol.source.XYZ({")
            add("    url: stadiaStyle,")
            add("    attributions: %s" % j(stadia_attr))
            add("  });")
        elif service == "Custom":
            add(
                "  var customUrl = %s;"
                % j(options.get("custom_map_url", "") or "")
            )
            add(
                "  var customKey = %s;"
                % j(options.get("custom_map_key", "") or "")
            )
            add('  if (customUrl.indexOf("{key}") !== -1) {')
            add(
                '    customUrl = customUrl.replace("{key}", '
                "encodeURIComponent(customKey));"
            )
            add(
                '  } else if (customKey && '
                'customUrl.indexOf("key=") === -1) {'
            )
            add(
                '    customUrl += (customUrl.indexOf("?") === -1 '
                '? "?" : "&") + "key=" + encodeURIComponent(customKey);'
            )
            add("  }")
            add("  var modernSource = new ol.source.XYZ({")
            add("    url: customUrl,")
            add(
                "    attributions: %s,"
                % j(options.get("custom_map_attr", "") or "")
            )
            add("  });")
        else:
            add("  var modernSource = new ol.source.OSM();")
        add("  var modernLayer = new ol.layer.Tile({")
        add("    visible: %s," % modern_visible)
        add("    source: modernSource")
        add("  });")
        if hist:
            layer = options.get("hist_layer", "none")
            hist_key = options.get("hist_map_key", "") or ""
            if layer == "custom":
                add(
                    "  var histUrl = %s;"
                    % j(options.get("hist_custom_url", "") or "")
                )
                add("  var histKey = %s;" % j(hist_key))
                add('  if (histKey && histUrl.indexOf("{key}") !== -1) {')
                add(
                    '    histUrl = histUrl.replace("{key}", '
                    "encodeURIComponent(histKey));"
                )
                add(
                    '  } else if (histKey && '
                    'histUrl.indexOf("key=") === -1) {'
                )
                add(
                    '    histUrl += (histUrl.indexOf("?") === -1 '
                    '? "?" : "&") + "key=" + encodeURIComponent(histKey);'
                )
                add("  }")
                add("  var histLayer = new ol.layer.Tile({")
                add("    visible: %s," % hist_visible)
                add("    source: new ol.source.XYZ({")
                add("      url: histUrl,")
                add(
                    "      attributions: %s,"
                    % j(options.get("hist_custom_attr", "") or "")
                )
                add("    })")
                add("  });")
            else:
                tilesets = {
                    "nls_os_6in": "uk-osgb10k1888",
                    "nls_os_1in_1919": "uk-osgb63k1919",
                    "nls_os_1in_1885": "uk-osgb63k1885",
                    "nls_london_1893": "uk-oslondon1k1893",
                }
                tileset = tilesets.get(layer, "uk-osgb10k1888")
                base = (
                    "https://api.maptiler.com/tiles/"
                    + tileset
                    + "/tiles.json?key="
                )
                add("  var histKey = %s;" % j(hist_key))
                add("  var histLayer = new ol.layer.Tile({")
                add("    visible: %s," % hist_visible)
                add("    source: new ol.source.TileJSON({")
                add(
                    "      url: %s + encodeURIComponent(histKey),"
                    % j(base)
                )
                add("    })")
                add("  });")
        add("  var iconStyle = new ol.style.Style({")
        add("    image: new ol.style.Icon({")
        add("      anchor: [0.2, 48],")
        add("      anchorXUnits: 'fraction',")
        add("      anchorYUnits: 'pixels',")
        add("      opacity: 1.0,")
        add("      src: marker_png")
        add("    })")
        add("  });")
        add("  var markerSource = new ol.source.Vector({});")
        add("  for (var i = 0; i < tracelife.length; i++) {")
        add("    var loc = tracelife[i];")
        add("    var iconFeature = new ol.Feature({")
        add(
            "      geometry: new ol.geom.Point("
            "ol.proj.transform([loc[0], loc[1]],"
        )
        add("        'EPSG:4326', 'EPSG:3857')),")
        add("      name: loc[2],")
        add("      data: loc[3]")
        add("    });")
        add("    iconFeature.setStyle(iconStyle);")
        add("    markerSource.addFeature(iconFeature);")
        add("  }")
        add("  var mapLayers = [modernLayer];")
        if hist:
            add("  mapLayers.push(histLayer);")
        if kind == "heatmap":
            add("  var heat = new ol.layer.Heatmap({")
            add("    source: markerSource,")
            add("    radius: %d," % int(radius))
            add("    blur: %d" % int(blur))
            add("  });")
            add("  mapLayers.push(heat);")
        else:
            add("  var markerLayer = new ol.layer.Vector({")
            add("    source: markerSource,")
            add("    style: iconStyle")
            add("  });")
            add("  mapLayers.push(markerLayer);")
        add("  map = new ol.Map({")
        add("    target: 'map_canvas',")
        add("    layers: mapLayers,")
        add("    view: new ol.View({ center: centerCoord, zoom: zoom })")
        add("  });")
        add("  var element = document.getElementById('popup');")
        add("  var content = document.getElementById('popup-content');")
        add("  var ptitle = document.getElementById('popup-title');")
        add("  var closer = document.getElementById('popup-closer');")
        add("  var tip = document.getElementById('tooltip');")
        add(
            "  var tipcontent = "
            "document.getElementById('tooltip-content');"
        )
        add("  var tltip1 = undefined;")
        add("  var tltip2 = undefined;")
        add("  var tooltip = new ol.Overlay({")
        add("    element: tip,")
        add("    positioning: 'bottom-center',")
        add("    offset: [0, -8]")
        add("  });")
        add("  map.addOverlay(tooltip);")
        add("  var popup = new ol.Overlay({")
        add("    element: element,")
        add("    positioning: 'bottom-center',")
        add("    autoPan: false,")
        add("    autoPanAnimation: { duration: 0 },")
        add("    stopEvent: true")
        add("  });")
        add("  map.addOverlay(popup);")
        add("  closer.onclick = function() {")
        add("    element.style.display = 'none';")
        add("    popup.setPosition(undefined);")
        add("    closer.blur();")
        add("    tltip1 = undefined;")
        add("    tltip2 = undefined;")
        add("    return false;")
        add("  };")
        add("  map.on('pointermove', function(evt) {")
        add("    evt.preventDefault();")
        add("    if (tltip2 !== undefined) {")
        add("      return;")
        add("    }")
        add("    var feature = this.forEachFeatureAtPixel(evt.pixel,")
        add("      function(feature, layer) {")
        add("        tltip1 = feature;")
        add("        return feature;")
        add("      });")
        add(
            "    var clickable = feature && feature.get('data')"
            " && feature.get('data').trim();"
        )
        add(
            "    map.getTargetElement().style.cursor = "
            "clickable ? 'pointer' : '';"
        )
        add("    if (evt.dragging) {")
        add("      tip.style.display = 'none';")
        add("      tooltip.setPosition(undefined);")
        add("      return;")
        add("    }")
        add("    if (feature) {")
        add("      var coordinate = evt.coordinate;")
        add("      tipcontent.innerHTML = feature.get('name');")
        add("      tip.style.display = 'block';")
        add("      tooltip.setPosition(coordinate);")
        add("    } else {")
        add("      tip.style.display = 'none';")
        add("      tooltip.setPosition(undefined);")
        add("    }")
        add("  });")
        add("  map.on('singleclick', function(evt) {")
        add("    evt.preventDefault();")
        add("    if (tltip1 !== undefined) {")
        add("      tip.style.display = 'none';")
        add("      tooltip.setPosition(undefined);")
        add("    }")
        add("    var feature = map.forEachFeatureAtPixel(evt.pixel,")
        add("      function(feature, layer) {")
        add("        return feature;")
        add("      });")
        add("    if (feature) {")
        add("      var data = feature.get('data');")
        add("      if (!data || !data.trim()) {")
        add("        return;")
        add("      }")
        add("      tltip2 = feature;")
        add("      var coordinate = evt.coordinate;")
        add(
            "      var title = '<h2>' + feature.get('name') "
            "+ '</h2>';"
        )
        add("      ptitle.innerHTML = title;")
        add("      content.innerHTML = feature.get('data');")
        add("      element.style.display = 'block';")
        add("      popup.setPosition(coordinate);")
        add("    }")
        add("  });")
        add(
            "  var switchButtons = document.querySelectorAll("
            "'.crisp-map-switch-btn[data-crisp-layer]');"
        )
        add("  for (var s = 0; s < switchButtons.length; s++) {")
        add(
            "    switchButtons[s].addEventListener('click', "
            "function() {"
        )
        add(
            "      var wantHist = this.getAttribute("
            "'data-crisp-layer') === 'historical';"
        )
        add("      modernLayer.setVisible(!wantHist);")
        if hist:
            add("      histLayer.setVisible(wantHist);")
        add(
            "      var all = document.querySelectorAll("
            "'.crisp-map-switch-btn[data-crisp-layer]');"
        )
        add("      for (var b = 0; b < all.length; b++) {")
        add(
            "        all[b].setAttribute('aria-pressed', "
            "all[b] === this ? 'true' : 'false');"
        )
        add("      }")
        add("    });")
        add("  }")
        add("});")
        return "\n".join(lines)

    def _name_field(self, name, accessor):
        """
        Returns the text that one accessor of a name states, or an empty
        string when the accessor or the field states nothing. A report of
        thousands of pages does not stop because one field of one name is
        absent.
        """
        method = getattr(name, accessor, None)
        if method is None:
            return ""
        try:
            return method() or ""
        except TypeError:
            return ""

    def _person_name_forms(self, person):
        """
        Returns the forms under which a record states its own name, so a
        description that only repeats those forms is recognised. The forms
        are the display name of every name of the record, the parts of that
        name, and the prefix and surname of every surname that the name
        holds.
        """
        if person is None:
            return []
        forms = [self.get_name(person)]
        accessors = (
            "get_first_name",
            "get_surname",
            "get_suffix",
            "get_call_name",
            "get_nick_name",
        )
        for name in [person.get_primary_name()] + person.get_alternate_names():
            forms.append(_nd.display_name(name))
            for accessor in accessors:
                forms.append(self._name_field(name, accessor))
            surname_list = getattr(name, "get_surname_list", None)
            if surname_list is not None:
                for surname in surname_list():
                    forms.append(self._name_field(surname, "get_surname"))
                    forms.append(self._name_field(surname, "get_prefix"))
        return [form.strip() for form in forms if form and form.strip()]

    def _render_cite(self, citation_handle_list):
        """
        Returns the citation markers of one statement as one group in
        square brackets at its end, or None when the statement carries no
        citation or the site states no source. The markers trail the fact
        that they support, in the order that the bibliography numbers them.
        """
        if not self.report.options.get("inc_sources", True):
            return None
        links = self.get_citation_links(citation_handle_list).strip()
        if not links:
            return None
        cite = Html("span", class_="crisp-cite", inline=True)
        cite += "[" + links + "]"
        return cite

    def _note_label(self, index, total, note, context=None):
        """
        Returns the heading of one note: "Note:" for a single note and
        "Note N:" for several, with the type of the note after it when that
        type states something that the block does not already state. A type
        that restates its context, such as a person note in the notes of a
        person, is dropped.
        """
        if total > 1:
            label = self._("Note %s") % str(index)
        else:
            label = self._("Note")
        note_type = note.get_type().xml_str()
        if context and note_type == context:
            note_type = ""
        if note_type:
            return label + ": " + self._(note_type)
        return label

    def _crisp_note_cards(
        self, notelist, parent=None, uplink=True, trim_data=False
    ):
        """
        Returns the notes of a record as one hairline card per note. Every
        card states the label of the note above the text of the note, and a
        label states the type of the note only when the type says something
        that the section does not already say. A page beneath the root of
        the site ascends to that root from a link of a note, and a page at
        the root states the links of its notes without the ascent. A
        caller that reads the match data of a note states the note without
        the block of figures that leads it, so the row carries the figures
        and the note carries only the words beneath them.
        """
        cards = []
        if not notelist:
            return cards

        entries = self._crisp_note_entries(notelist, trim_data)
        if not entries:
            return cards

        context = "Person Note" if parent else None
        total = len(entries)
        for index, (note, text) in enumerate(entries, start=1):
            cards.append(
                self._crisp_note_card_element(
                    index,
                    total,
                    note,
                    text,
                    context,
                    parent,
                    uplink,
                )
            )
        return cards

    def _crisp_note_entries(self, notelist, trim_data):
        """
        Returns the note records of one list together with the text that
        the page states for each of them. A caller that reads the match
        data of a note states the words beneath the block of figures, so
        a note that states no such words supplies no entry.
        """
        entries = []
        for notehandle in notelist:
            note = self.r_db.get_note_from_handle(notehandle)
            if not note:
                continue
            text = None
            if trim_data:
                text = _crisp_note_remainder(note.get() or "")
                if not text:
                    continue
            entries.append((note, text))
        return entries

    def _crisp_note_card_element(
        self, index, total, note, text, context, parent, uplink
    ):
        """
        Returns one note of a record as one hairline card, stating the
        label of the note above the text of the note and the visible
        tags of the note in the label.
        """
        heading = self._note_label(index, total, note, context)
        if parent and self.report.inc_tags:
            visible_tags = self._crisp_visible_tags(note)
            if visible_tags:
                names = ", ".join(
                    html_escape(tag.get_name()) for tag in visible_tags
                )
                heading += " (" + names + ")"

        card = Html("article", class_="crisp-note")
        card += Html("h4", heading, inline=True)
        if text is None:
            card += self.get_note_format(note, uplink)
        else:
            card += Html(
                "div",
                html_escape(text),
                class_="crisp-note-plain",
            )
        return card

    def display_note_list(self, notelist=None, parent=None, toggle=True):
        """
        Returns the notes of a record as one card holding the notes of the
        record as one row per note, or None when no note resolves. A caller
        that states no toggle receives the rows alone, without the card
        that holds them.
        """
        if not notelist:
            return None

        cards = self._crisp_note_cards(notelist, parent)
        if not cards:
            return None

        if toggle:
            hdiv, section = self._crisp_section("notes", self._("Notes"))
        else:
            hdiv = Html("div", class_="crisp-note-list")
            section = hdiv

        for card in cards:
            section += card

        return hdiv

    @staticmethod
    def _crisp_prefixed_url(url_type, uri, lowered, secure_mode):
        """
        Returns the address of a web link with the scheme that its type
        states, so an address without a scheme opens as an electronic
        mail address, a file transfer address, or a web address.
        """
        if url_type == UrlType.EMAIL:
            if lowered.startswith("mailto:"):
                return uri
            return "mailto:%(email)s" % {"email": uri}
        if url_type == UrlType.WEB_FTP:
            if lowered.startswith(("ftp://", "ftps://")):
                return uri
            return "ftp://%(ftpsite)s" % {"ftpsite": uri}
        if lowered.startswith(_CRISP_WEB_SCHEMES):
            return uri
        return secure_mode + uri

    @staticmethod
    def _crisp_safe_url(uri):
        """
        Returns True when an address states a scheme that a page states
        as a link, so a script scheme, and a script address inside an
        electronic mail address, reach no page.
        """
        target = uri.lower()
        if not target.startswith(_CRISP_WEB_SCHEMES):
            return False
        if not target.startswith("mailto:"):
            return True
        return not target[7:].lstrip().startswith(_CRISP_SCRIPT_SCHEMES)

    def _web_link_target(self, url):
        """
        Returns the type of a web link together with the address that the
        type states. An address that states a script scheme or a control
        character resolves to no address at all, and only a web, a file
        transfer, or an electronic mail address reaches the page.
        """
        url_type = url.get_type()
        uri = _crisp_clean_url((url.get_path() or "").strip())
        if not uri:
            return url_type, ""
        uri = self._crisp_prefixed_url(
            url_type, uri, uri.lower(), self.secure_mode
        )
        if not self._crisp_safe_url(uri):
            return url_type, ""
        return url_type, uri

    def display_url_list(self, urllist=None):
        """
        Returns the web links of a record as one section holding a
        bulleted list of links, or None when the record states no
        address. The description of a link is the text of that link, and
        the address that the link type states is its target.
        """
        if not urllist:
            return None

        items = []
        for url in urllist:
            dummy_type, uri = self._web_link_target(url)
            if not uri:
                continue
            descr = (url.get_description() or "").strip()
            item = Html("li", inline=True)
            item += Html(
                "a",
                html_escape(descr) if descr else html_escape(uri),
                href=uri,
                inline=True,
                **self._crisp_ext_link_attrs(uri),
            )
            items.append(item)

        if not items:
            return None

        section, body = self._crisp_section(
            "WebLinks", self._("Web Links")
        )
        links = Html("ul", class_="crisp-web-links")
        for item in items:
            links += item
        body += links
        return section

    def _crisp_nav_entries(self, sections):
        """
        Returns the active sections of the site as pairs of the URL and
        the label of the entry.
        """
        inc_repos = sections.get(
            "repositories",
            bool(
                self.report.inc_repository
                and self.report.obj_dict.get(Repository)
            ),
        )
        navs = [
            (
                self.report.index_fname,
                self._("Home", "Html"),
                self.report.use_home,
            ),
            (
                self.report.intro_fname,
                self._("Introduction"),
                self.report.use_intro,
            ),
            (
                self.report.extrapage,
                self.extrapagename,
                (self.extrapage != ""),
            ),
            (
                self.report.surname_fname,
                self._("Surnames"),
                sections.get("surnames", True),
            ),
            (
                "individuals",
                self._("Individuals"),
                sections.get("individuals", True),
            ),
            (
                "families",
                self._("Families"),
                sections.get("families", self.report.inc_families),
            ),
            (
                "dna",
                self._("DNA"),
                sections.get("dna", False),
            ),
            ("tags", self._("Tags"), sections.get("tags", False)),
            (
                "events",
                self._("Events"),
                sections.get("events", self.report.inc_events),
            ),
            (
                "places",
                self._("Places"),
                sections.get("places", self.report.inc_places),
            ),
            ("heatmaps", self._("Heatmaps"), self.report.inc_heatmaps),
            (
                "sources",
                self._("Sources"),
                sections.get("sources", self.report.inc_sources),
            ),
            ("repositories", self._("Repositories"), inc_repos),
            (
                "media",
                self._("Media"),
                sections.get(
                    "media",
                    self.create_images_index
                    and self.report.inc_gallery
                    and not self.report.create_thumbs_only,
                ),
            ),
            (
                "thumbnails",
                self._("Thumbnails"),
                sections.get(
                    "thumbnails",
                    self.create_thumbs_index and self.report.inc_gallery,
                ),
            ),
            (self.target_cal_uri, self._("Calendar"), self.usecal),
            (
                "addressbook",
                self._("Address Book"),
                sections.get("addressbook", self.report.inc_addressbook),
            ),
            (
                "download",
                self._("Download"),
                self.report.inc_download and bool(self.report.dl_fname),
            ),
            ("contact", self._("Contact"), self.report.use_contact),
            ("statistics", self._("Statistics"), self.report.inc_stats),
            ("updates", self._("Updates"), self.report.inc_updates),
        ]
        return [
            (url_text, nav_text)
            for url_text, nav_text, cond in navs
            if cond
        ]

    def _crisp_is_current_section(self, nav_text, currentsection):
        """
        Returns whether one navigation entry states the section of the
        page under generation.
        """
        if nav_text == currentsection:
            return True
        cur = self.report.cur_fname
        home = self._("Home", "Html")
        if nav_text == home:
            return "index" in cur
        surnames = self._("Surnames")
        if nav_text == surnames:
            return "srn" in cur or surnames in currentsection
        markers = {
            self._("Individuals"): "ppl",
            self._("DNA"): "dna",
            self._("Families"): "fam",
            self._("Sources"): "src",
            self._("Repositories"): "repo",
            self._("Tags"): "tags",
            self._("Places"): "plc",
            self._("Events"): "evt",
            self._("Media"): "img",
            self._("Address Book"): "addr",
            self._("Updates"): "updates",
            self._("Statistics"): "statistics",
            self._("Calendar"): "cal/",
        }
        marker = markers.get(nav_text)
        if marker is None:
            if nav_text in (self._("Heatmap"), self._("Heatmaps")):
                marker = "heat"
            else:
                return False
        return marker in cur

    def _crisp_nav_item(self, url_fname, nav_text, is_current, cal):
        """
        Returns one navigation entry as a list item, marking the entry
        of the current section for assistive technology.
        """
        hyper = self.get_nav_menu_hyperlink(
            url_fname, nav_text, cal=cal
        )
        if is_current:
            hyper.attr = hyper.attr + ' aria-current="page"'
            return Html(
                "li",
                hyper,
                attr='class = "CurrentSection"',
                inline=True,
            )
        if self.report.extrapage != "":
            if url_fname[:4] == "http" or url_fname[:1] == "/":
                hyper = Html("a", nav_text, href=url_fname)
            elif self.report.extrapagename == nav_text:
                if cal > 0:
                    url_fname = "/".join(
                        ([".."] * cal + [url_fname])
                    )
                hyper = Html("a", nav_text, href=url_fname)
        return Html("li", hyper, inline=True)

    def display_nav_links(self, currentsection, cal=0):
        """
        Returns the navigation menu of a page without tooltip attributes
        on any entry. The menu states the sections that the site states,
        the current section of the page, the extra page of a configured
        report, and the previous and next controls of the site.
        """
        sections = getattr(self.report, "_crisp_sections", {})
        with Html(
            "nav",
            class_="wrappernav " + self.dir,
            id="nav",
            **{"aria-label": self._("Site navigation")},
        ) as navigation:
            with Html("div", class_="container") as container:
                unordered = Html("ul", class_="nav", id="dropmenu")
                for url_fname, nav_text in self._crisp_nav_entries(
                    sections
                ):
                    is_current = self._crisp_is_current_section(
                        nav_text, currentsection
                    )
                    unordered.extend(
                        self._crisp_nav_item(
                            url_fname, nav_text, is_current, cal
                        )
                    )
                if self.prevnext:
                    prv = Html(
                        '<a onclick="history.go(-1);">%s</a>'
                        % self._("Previous")
                    )
                    nxt = Html(
                        '<a onclick="history.go(+1);">%s</a>'
                        % self._("Next")
                    )
                    unordered.extend(Html("li", prv, inline=True))
                    unordered.extend(Html("li", nxt, inline=True))
                container += unordered
            navigation += container
        return navigation

    def _crisp_year_only_date(self, date_obj):
        """
        Returns the localized date of a person reduced to its birth and
        death years: the year of a single date, or the two years of a
        range or a span, with the modifier, calendar, quality, dual
        year, and new year of the record preserved and the month and
        day of each end cleared. A text-only date keeps its stated text,
        and a date that states no year states nothing.
        """
        if date_obj is None or date_obj.is_empty():
            return ""
        if date_obj.get_modifier() == Date.MOD_TEXTONLY:
            return self.rlocale.get_date(date_obj) or ""
        if not date_obj.get_year() and not date_obj.get_stop_year():
            return ""
        year_date = Date(date_obj)
        year_date.make_vague()
        return self.rlocale.get_date(year_date) or ""

    def _crisp_lifespan_parts(self, person):
        """
        Returns the birth and death years of a person together with the
        abbreviation of a fallback event that supplies either date. A
        side whose event is absent states no year.
        """
        birth = _find_birth_date(self.r_db, person)
        death = _find_death_date(self.r_db, person)
        birth_text = self._crisp_year_only_date(birth)
        death_text = self._crisp_year_only_date(death)
        birth_label = ""
        death_label = ""
        if birth_text and getattr(birth, "fallback", False):
            birth_label = _crisp_fallback_label(self.r_db, person, True)
        if death_text and getattr(death, "fallback", False):
            death_label = _crisp_fallback_label(self.r_db, person, False)
        return birth_label, birth_text, death_label, death_text

    def _crisp_lifespan_plain(self, person, showbirth=True, showdeath=True):
        """
        Returns the birth and death years of a person as one line, with
        the abbreviation of a fallback event before a year that such an
        event supplies, an empty side where a year is absent, and a
        hyphen where the span stays open.
        """
        birth_label, birth_text, death_label, death_text = (
            self._crisp_lifespan_parts(person)
        )
        if not showbirth:
            birth_label = ""
            birth_text = ""
        if not showdeath:
            death_label = ""
            death_text = ""
        if birth_text and birth_label:
            birth_text = "%s %s" % (birth_label, birth_text)
        if death_text and death_label:
            death_text = "%s %s" % (death_label, death_text)
        if birth_text and death_text:
            return "%s - %s" % (birth_text, death_text)
        if birth_text:
            return "%s - " % birth_text
        if death_text:
            return "- %s" % death_text
        return ""

    def _lifespan_capsule(self, person, showbirth=True, showdeath=True):
        """
        Returns the lifespan capsule of a record, stating its birth and
        death years in parentheses. A year that a fallback event supplies
        is preceded by the abbreviation of that event and one space, so a
        copied capsule keeps the abbreviation apart from the year. A side
        without a year keeps the open hyphen of the span. A record that
        states neither year carries no capsule.
        """
        birth_label, birth_text, death_label, death_text = (
            self._crisp_lifespan_parts(person)
        )
        if not showbirth:
            birth_text = ""
        if not showdeath:
            death_text = ""
        if not birth_text and not death_text:
            return None
        capsule = Html("span", class_="crisp-lifespan", inline=True)
        capsule += "("
        for item in _crisp_lifespan_span_content(
            birth_label, birth_text, death_label, death_text
        ):
            capsule += item
        capsule += ")"
        return capsule


def _crisp_fallback_side(label, text):
    """
    Returns the parts of one side of a lifespan capsule: the span of a
    fallback label, the space beneath it, and the year itself.
    """
    if not label:
        return [text]
    span = Html("span", label, class_="crisp-fallback-label", inline=True)
    return [span, " ", text]


def _crisp_lifespan_span_content(
    birth_label, birth_text, death_label, death_text
):
    """
    Returns the parts of a lifespan capsule between its parentheses: the
    birth side, the hyphen of the span, and the death side. A side
    without a year keeps the open hyphen of the span, so a copied
    capsule reads the same either way.
    """
    items = []
    if birth_text:
        items.extend(_crisp_fallback_side(birth_label, birth_text))
    if birth_text and death_text:
        items.append(" - ")
    elif not birth_text and death_text:
        items.append("- ")
    elif birth_text and not death_text:
        items.append(" - ")
    if death_text:
        items.extend(_crisp_fallback_side(death_label, death_text))
    return items


_CRISP_PLACE_REGION_TYPES = (
    PlaceType.STATE,
    PlaceType.COUNTY,
    PlaceType.PROVINCE,
    PlaceType.REGION,
    PlaceType.DEPARTMENT,
)
_CRISP_PLACE_CITY_TYPES = (
    PlaceType.CITY,
    PlaceType.PARISH,
    PlaceType.LOCALITY,
    PlaceType.DISTRICT,
    PlaceType.BOROUGH,
    PlaceType.MUNICIPALITY,
    PlaceType.TOWN,
    PlaceType.VILLAGE,
    PlaceType.HAMLET,
)
_CRISP_PLACE_EVENT_ORDER = (
    EventType.BIRTH,
    EventType.BAPTISM,
    EventType.CHRISTEN,
    EventType.ADULT_CHRISTEN,
    EventType.MARRIAGE,
    EventType.RESIDENCE,
    EventType.OCCUPATION,
    EventType.DEATH,
    EventType.BURIAL,
)
_CRISP_LANGUAGE_NAMES = {
    "de": N_("German"),
    "pl": N_("Polish"),
    "fr": N_("French"),
    "en": N_("English"),
    "es": N_("Spanish"),
    "it": N_("Italian"),
    "la": N_("Latin"),
    "pt": N_("Portuguese"),
    "nl": N_("Dutch"),
    "ru": N_("Russian"),
    "ja": N_("Japanese"),
    "zh": N_("Chinese"),
    "ar": N_("Arabic"),
    "he": N_("Hebrew"),
    "sv": N_("Swedish"),
    "da": N_("Danish"),
    "no": N_("Norwegian"),
    "fi": N_("Finnish"),
    "cs": N_("Czech"),
    "el": N_("Greek"),
    "hu": N_("Hungarian"),
    "ro": N_("Romanian"),
    "uk": N_("Ukrainian"),
    "ga": N_("Irish"),
    "cy": N_("Welsh"),
}
_CRISP_POSTCODE_COUNTRIES = frozenset(
    (
        "united kingdom",
        "uk",
        "great britain",
        "england",
        "scotland",
        "wales",
        "northern ireland",
        "australia",
        "new zealand",
    )
)
_CRISP_EIRCODE_COUNTRIES = frozenset(
    ("ireland", "republic of ireland", "\u00e9ire")
)
_CRISP_ZIP_COUNTRIES = frozenset(
    ("united states", "united states of america", "usa", "us")
)


class CrispRecordMixin:
    """
    Record surfaces shared by the person, family, and address pages.

    States the card of a union, the roster of its events and its
    children, and the notes, the sources, the attributes, the
    ordinances, and the gallery of a record, so every page that
    presents a record states it in one vocabulary.
    """

    def _crisp_portrait_marker_is(self, attr_type, target_key):
        """
        Returns whether an attribute type states the configured
        portrait marker name.
        """
        xml_name = (attr_type.xml_str() or "").strip().casefold()
        if xml_name == target_key:
            return True
        return str(attr_type).strip().casefold() == target_key

    def _crisp_portrait_valid_media(self, handle, incl_private):
        """
        Returns the media record of one handle when it states a public
        image that the report states, or None otherwise.
        """
        if not handle:
            return None
        media = self.r_db.get_media_from_handle(handle)
        if media is None:
            return None
        if getattr(media, "private", False) and not incl_private:
            return None
        raw_path = media.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        if is_remote:
            exists = True
        else:
            full_path = media_path_full(self.r_db, raw_path)
            exists = bool(full_path and os.path.isfile(full_path))
        kind = _crisp_media_kind(
            media.get_mime_type(), raw_path, exists
        )
        if kind != "image":
            return None
        return media

    def _crisp_portrait_marked_scan(
        self, media_list, target_key, incl_private
    ):
        """
        Returns the media and the gallery reference of the first marked
        image of a gallery, or a pair of None values.
        """
        for media_ref in media_list:
            if (
                getattr(media_ref, "private", False)
                and not incl_private
            ):
                continue
            marked = False
            for attr in media_ref.get_attribute_list():
                attr_type = attr.get_type()
                val = (attr.get_value() or "").strip().casefold()
                if self._crisp_portrait_marker_is(
                    attr_type, target_key
                ):
                    marked = val not in ("no", "false", "0")
            if not marked:
                continue
            candidate = self._crisp_portrait_valid_media(
                media_ref.get_reference_handle(), incl_private
            )
            if candidate is not None:
                return candidate, media_ref
        return None, None

    def _crisp_portrait_attribute_scan(
        self, record, target_key, incl_private
    ):
        """
        Returns the media that a portrait marker attribute of a record
        names, or None when no attribute names a usable image.
        """
        if not hasattr(record, "get_attribute_list"):
            return None
        for attr in record.get_attribute_list():
            if not self._crisp_portrait_marker_is(
                attr.get_type(), target_key
            ):
                continue
            value = (attr.get_value() or "").strip()
            if not value or value.casefold() in (
                "no",
                "false",
                "0",
            ):
                continue
            media = self.r_db.get_media_from_handle(value)
            if media is None:
                media = self.r_db.get_media_from_gramps_id(value)
            handle = media.get_handle() if media else None
            candidate = self._crisp_portrait_valid_media(
                handle, incl_private
            )
            if candidate is not None:
                return candidate
        return None

    def _crisp_portrait_fallback_scan(self, media_list, incl_private):
        """
        Returns the first public image of a gallery and the reference
        that states it, or a pair of None values.
        """
        for media_ref in media_list:
            if (
                getattr(media_ref, "private", False)
                and not incl_private
            ):
                continue
            candidate = self._crisp_portrait_valid_media(
                media_ref.get_reference_handle(), incl_private
            )
            if candidate is not None:
                return candidate, media_ref
        return None, None

    def _crisp_resolve_portrait_media(
        self, record, target_key, incl_private
    ):
        """
        Returns the media record that the portrait marker of a record
        names, together with the gallery reference that states the crop
        rectangle of the portrait, or a pair of None values when the
        record states no portrait.
        """
        try:
            media_list = record.get_media_list()
        except AttributeError:
            media_list = []
        media, chosen_ref = self._crisp_portrait_marked_scan(
            media_list, target_key, incl_private
        )
        if media is None:
            media = self._crisp_portrait_attribute_scan(
                record, target_key, incl_private
            )
        if media is None and bool(
            self.report.options.get("portrait_fallback", False)
        ):
            media, chosen_ref = self._crisp_portrait_fallback_scan(
                media_list, incl_private
            )
        return media, chosen_ref

    def _crisp_valid_crop_region(self, region):
        """
        Returns whether a value is a crop rectangle in percent that
        states a visible region of an image.
        """
        if not isinstance(region, (tuple, list)) or len(region) != 4:
            return False
        try:
            x1, y1, x2, y2 = (int(value) for value in region)
        except (TypeError, ValueError):
            return False
        if not (0 <= x1 < x2 <= 100 and 0 <= y1 < y2 <= 100):
            return False
        return (x1, y1, x2, y2) != (0, 0, 100, 100)

    def _crisp_portrait_region(self, record, media, chosen_ref):
        """
        Returns the crop rectangle of a portrait in percent, or None
        when the portrait states no usable rectangle.
        """
        region = None
        if chosen_ref is not None:
            try:
                region = chosen_ref.get_rectangle()
            except (AttributeError, TypeError, ValueError):
                region = None
        if not self._crisp_valid_crop_region(region) and hasattr(
            record, "get_media_list"
        ):
            region = self.media_ref_region_to_object(
                media.get_handle(), record
            )
        if not self._crisp_valid_crop_region(region):
            region = None
        return region

    def _crisp_portrait_crop_styles(self, region, raw_path, is_remote):
        """
        Returns the viewport style and the image style of a cropped
        portrait, or a pair of None values when the portrait states no
        usable crop rectangle or states a remote image.
        """
        if region is None or is_remote:
            return None, None
        full_path = media_path_full(self.r_db, raw_path)
        try:
            img_w, img_h = image_size(full_path)
        except (OSError, TypeError, ValueError):
            img_w, img_h = 0, 0
        if img_w <= 0 or img_h <= 0:
            return None, None
        x1, y1, x2, y2 = (int(value) for value in region)
        span_x = float(x2 - x1)
        span_y = float(y2 - y1)
        crop_w = img_w * span_x / 100.0
        crop_h = img_h * span_y / 100.0
        ratio = crop_w / crop_h
        crop_px_w = max(1, int(round(crop_w)))
        img_width_pct = 10000.0 / span_x
        margin_left_pct = -(100.0 * float(x1) / span_x)
        margin_top_pct = (
            -(100.0 * float(y1) / span_x)
            * (float(img_h) / float(img_w))
        )
        crop_style = (
            "--crisp-crop-ratio: %.4f; "
            "--crisp-crop-px-w: %dpx;"
            % (ratio, crop_px_w)
        )
        crop_img_style = (
            "width: %.4f%%; "
            "margin-left: %.4f%%; "
            "margin-top: %.4f%%;"
            % (img_width_pct, margin_left_pct, margin_top_pct)
        )
        return crop_style, crop_img_style

    def _crisp_portrait_image_url(self, media):
        """
        Returns the URL of a portrait image, or None when the report
        cannot state the URL of the image.
        """
        media_handle = media.get_handle()
        raw_path = media.get_path() or ""
        if raw_path.startswith(("http://", "https://")):
            return raw_path
        ext = os.path.splitext(raw_path)[1]
        if not ext:
            mime = media.get_mime_type() or ""
            ext = ".jpg" if "jpeg" in mime.lower() else ".png"
        try:
            return (
                self.report.build_url_fname(
                    media_handle,
                    "images",
                    self.uplink,
                    image=True,
                )
                + ext
            )
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            return None

    def _crisp_render_portrait_html(
        self,
        media,
        chosen_ref,
        record,
        crop_style,
        crop_img_style,
        alt_text,
    ):
        """
        Returns the snapshot division of a portrait that opens the
        viewer, or None when the report cannot state the URLs of the
        image.
        """
        media_handle = media.get_handle()
        published = self._crisp_copy_media_file(media_handle, media)
        if published is None:
            return None
        url_image = self._crisp_portrait_image_url(media)
        if url_image is None:
            return None
        try:
            url_page = self.report.build_url_fname_html(
                media_handle, "img", self.uplink
            )
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            return None
        frameless = self._crisp_media_frameless(
            media, chosen_ref, record
        )
        snapshot_cls = "snapshot"
        if frameless:
            snapshot_cls = "snapshot crisp-portrait-frameless"
        snapshot = Html("div", class_=snapshot_cls)
        thumbnail = Html("div", class_="thumbnail")
        snapshot += thumbnail
        link = Html(
            "a",
            href=url_page,
            **{"data-crisp-handle": media_handle},
        )
        thumbnail += link
        alt = alt_text or self.page_title
        img_kwargs = {
            "src": url_image,
            "alt": html_escape(alt),
        }
        if alt:
            img_kwargs["title"] = html_escape(alt)
        if crop_img_style is not None:
            img_kwargs["class_"] = "crisp-portrait-crop-img"
            img_kwargs["style"] = crop_img_style
        image = Html("img", **img_kwargs)
        if crop_style is not None:
            frame = Html(
                "span",
                class_="crisp-portrait-crop",
                style=crop_style,
                inline=True,
            )
            frame += image
            link += frame
        else:
            link += image
        return snapshot

    def _crisp_record_portrait(self, record, alt_text=None):
        """
        Returns the portrait or lead image of a record as a snapshot
        division that opens the viewer, or None when the record shows no
        image. The image resolves from an explicit marker: an attribute
        of the gallery reference, or an attribute of the record that
        names a media identifier. When the record carries no marker and
        the owner turns on the gallery fallback option, the first public
        image of the gallery stands in, skipping documents, missing
        files, and private items. A marker reference that states a crop
        rectangle renders the region from the full-resolution image
        through a viewport, so the portrait keeps the sharpness of the
        source. The image carries the title that the caller states for
        the record as its tooltip when that title is defined, so a
        portrait reads the name of its subject under the pointer.
        """
        if record is None or not getattr(self, "create_media", False):
            return None
        incl_private = bool(
            self.report.options.get("incl_private", False)
        )
        attr_name = (
            self.report.options.get("portrait_attr", "Portrait")
            or "Portrait"
        ).strip()
        if not attr_name:
            return None
        media, chosen_ref = self._crisp_resolve_portrait_media(
            record, attr_name.casefold(), incl_private
        )
        if media is None:
            return None
        raw_path = media.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        region = self._crisp_portrait_region(record, media, chosen_ref)
        crop_style, crop_img_style = self._crisp_portrait_crop_styles(
            region, raw_path, is_remote
        )
        return self._crisp_render_portrait_html(
            media,
            chosen_ref,
            record,
            crop_style,
            crop_img_style,
            alt_text,
        )

    def _crisp_summary_row(self, summary, label, value):
        """
        Appends one labelled row to the summary list of a record, stating
        the label and the value of the row on one line of the card. A
        value that carries a block element states the block of that
        element rather than a line of plain text.
        """
        row = Html("div", class_="crisp-summary-row")
        summary += row
        row += Html("dt", label, inline=True)
        is_block = isinstance(value, Html) and value.tag.lower() in (
            "div",
            "ul",
            "ol",
            "dl",
            "section",
            "article",
            "p",
        )
        row += Html("dd", value, inline=not is_block)

    def _crisp_inline_cite(self, value, cite):
        """
        Returns a summary value and its citation markers as one inline
        span, so the markers trail the statement that they support on
        the line of the row.
        """
        span = Html("span", inline=True)
        span += value
        span += " "
        span += cite
        return span

    def _crisp_tag_chips(self, obj, exclude=()):
        """
        Returns the tags of a record as chips, and the tag names alone as
        one line of plain text when the site states no tag directory. A
        chip states the name of its tag alone, and the site links it to
        the card of that tag in the directory. A record states a pill
        only when every one of its tags states a card, so the line never
        holds a pill without a target. A tag whose folded name a caller
        excludes states no chip, so a DNA match states the tags of its
        research cluster without repeating the marker of the kit. A
        record that states no tag states nothing.
        """
        if not self.report.inc_tags or obj is None:
            return None

        excluded = {name.casefold() for name in exclude}
        visible_tags = [
            tag
            for tag in self._crisp_visible_tags(obj)
            if tag.get_name().casefold() not in excluded
        ]
        if not visible_tags:
            return None

        names = [tag.get_name() for tag in visible_tags]
        anchor_map = {}
        if self.report.options.get("inc_tag_dir", True):
            anchor_map = self._crisp_tag_anchor_map()
        if not all(name in anchor_map for name in names):
            return ", ".join(html_escape(name) for name in names)

        page_url = self._crisp_tags_page_url()
        container = Html("div", class_="crisp-meta-chips")
        for name in names:
            container += Html(
                "a",
                html_escape(name),
                href="%s#%s" % (page_url, anchor_map[name]),
                class_="crisp-meta-chip crisp-tag-link",
                inline=True,
            )
        return container

    def _association_citation_detail(self, citation_handle_list):
        """
        Returns the page detail of the citations of an association as one
        line of secondary text, or None when no citation states a page.
        The detail states the evidence that the association rests on,
        such as the shared segments of a DNA match, before the citation
        markers that reach the source of that evidence.
        """
        if not self.report.options.get("inc_sources", True):
            return None
        pages = []
        for citation_handle in citation_handle_list:
            citation = self.r_db.get_citation_from_handle(citation_handle)
            if citation is None:
                continue
            page = (citation.get_page() or "").strip()
            if page and page not in pages:
                pages.append(page)
        if not pages:
            return None
        return Html(
            "span",
            html_escape("; ".join(pages)),
            class_="crisp-citation-text",
            inline=True,
        )

    def _crisp_dna_metric(self, match):
        """
        Returns the segment metric of a DNA match as one parenthetical
        line in plain English: the longest segment and the segment count,
        so the two figures that decide whether a match is real read at a
        glance. A figure that the record leaves absent states no part, and
        a match that resolves no figure states no line.
        """
        parts = []
        if match.get("longest") is not None:
            parts.append(
                self._("longest segment %s")
                % _crisp_cm_text(match["longest"])
            )
        segments = match.get("segments")
        if segments is not None:
            label = self.ngettext(
                "%d segment", "%d segments", segments
            )
            parts.append(label % segments)
        if not parts:
            return ""
        return "(" + ", ".join(parts) + ")"

    def _crisp_dna_sort_key(self, match):
        """
        Returns the sort key of a DNA match: the shared centimorgans from
        the closest to the distantest, the longest shared segment where two
        matches state the same total, and the name of the match where both
        figures agree. A match that states no figure reads after every
        match that states one.
        """
        return _crisp_dna_match_key(match)

    def _crisp_dna_name(self, match, uplink=False):
        """
        Returns the opening of a DNA line as the parts that state it: the
        link of the record and the lifespan capsule of that record where it
        states one. The capsule stands beside the link rather than inside
        it, so the link states the name of the record alone. An alias kit
        states plain unlinked text with no name, date, or relationship.
        """
        if match.get("anonymous"):
            name = html_escape(match.get("name") or "")
            return [Html("span", name, class_="crisp-dna-alias", inline=True)]
        parts = [
            self.new_person_link(
                match["handle"], uplink=uplink, person=match["person"]
            )
        ]
        capsule = self._lifespan_capsule(match["person"])
        if capsule is not None:
            parts.append(capsule)
        return parts

    def _crisp_dna_evidence(self, match, dna_source=True):
        """
        Returns the evidence of a DNA match as the parts that state it: the
        shared centimorgans as a plain figure in tabular figures, the
        segment metric in the quiet tier, and the testing service on the
        micro plinth, in that order. A figure that the record leaves absent
        states no part, so a line never carries a label that names no
        value. A row of a DNA source states the testing service even where
        the record names none, which reads as the unknown label, so the
        row never leaves the reader guessing which service carried the
        match.
        """
        parts = []
        if match.get("cm") is not None:
            parts.append(
                Html(
                    "span",
                    _crisp_cm_text(match["cm"]),
                    class_="crisp-cm-label",
                    inline=True,
                )
            )
        metric = self._crisp_dna_metric(match)
        if metric:
            parts.append(
                Html(
                    "span",
                    html_escape(metric),
                    class_="crisp-dna-metric",
                    inline=True,
                )
            )
        provider = match.get("provider")
        if not provider and dna_source:
            provider = self._("Unknown")
        if provider == _CRISP_DNA_UNKNOWN_SERVICE:
            provider = self._(provider)
        if provider:
            parts.append(
                Html(
                    "span",
                    html_escape(provider),
                    class_="crisp-provider-tag",
                    inline=True,
                )
            )
        return parts

    def _crisp_dna_parts(self, container, parts):
        """
        Returns the container of a DNA line with the parts appended in
        order, one space between them and no space at either end.
        """
        for position, part in enumerate(parts):
            if position:
                container += " "
            container += part
        return container

    def _crisp_dna_row(self, match, uplink=False, include_notes=True):
        """
        Returns one row of a DNA match roster: the name and the lifespan of
        the match, the shared centimorgans, the segment metric, the testing
        service, the relationship that the record states, the tags of the
        record where the report states the tags of a match, and, where the
        caller states them, the notes of the association. The figures of
        the match read as plain values of the row, and the citation text
        behind them stays out of it, because the labels have already
        extracted that text into their values. A row of a record page
        ascends to the root of the site, because the record rests in the
        folder of its type. The directory of the site states its rows as
        an index of one line each, so it states no note and leaves the
        notes of a match to the page of the record that states it.
        """
        row = Html("li")
        parts = self._crisp_dna_name(match, uplink)
        parts.extend(self._crisp_dna_evidence(match))
        if match.get("relationship"):
            parts.append(
                Html(
                    "span",
                    html_escape(match["relationship"]),
                    class_="crisp-relation",
                    inline=True,
                )
            )
        self._crisp_dna_parts(row, parts)

        if (
            not match.get("anonymous")
            and not self.report.options.get("dna_hide_tags", False)
            and self.report.inc_tags
        ):
            chips = self._crisp_tag_chips(
                match["person"],
                exclude=("DNA", _CRISP_DNA_LINK_TAG),
            )
            if chips is not None:
                row += chips

        if include_notes and self._crisp_dna_notes_published():
            for note_card in self._crisp_note_cards(
                match["ref"].get_note_list(),
                Person,
                uplink,
                trim_data=True,
            ):
                row += note_card
        return row

    def _crisp_dna_kit_line(self, entry, uplink=False, as_row=False):
        """
        Returns one tested kit that a relative matches: the link of the
        kit, the shared centimorgans, the segment metric, the testing
        service, and the notes of the association. A line that stands
        beneath a relative row reads as the quiet metadata of that row,
        and a line that stands beneath a heading of its own reads as a row
        of the roster.
        """
        if as_row:
            line = Html("li")
        else:
            line = Html("div", class_="crisp-event-meta")
        kit = entry["kit"]
        if kit.get("anonymous"):
            parts = [
                Html(
                    "span",
                    html_escape(kit.get("name") or ""),
                    class_="crisp-dna-alias",
                    inline=True,
                )
            ]
        else:
            parts = [
                self.new_person_link(
                    kit["handle"], uplink=uplink, person=kit["person"]
                )
            ]
        parts.extend(self._crisp_dna_evidence(entry["match"]))
        self._crisp_dna_parts(line, parts)

        if self._crisp_dna_notes_published():
            for note_card in self._crisp_note_cards(
                entry["notes"], Person, uplink, trim_data=True
            ):
                line += note_card
        return line

    def _address_line(self, address):
        """
        Returns one address of a record as a single line, stated from the
        finest part of the address to the grossest. A part that the record
        leaves empty states nothing, so the line never carries a stray
        separator.
        """
        parts = []
        for part in (
            address.get_street(),
            address.get_locality(),
            address.get_city(),
            address.get_county(),
            address.get_state(),
            address.get_postal_code(),
            address.get_country(),
        ):
            text = (part or "").strip()
            if text:
                parts.append(html_escape(text))
        return ", ".join(parts)

    def _render_address_row(self, address, showsrc):
        """
        Returns one address of a record as a row holding its date and its
        address on one line, its telephone number, its notes, and the
        citation markers that support it, suffixed to the line they state.
        The label of the telephone number stands one space before the
        number, so a copied row keeps the label apart from its value.
        """
        card = Html("li", class_="crisp-event-card")
        stated = False

        cite = None
        if showsrc in (True, None):
            cite = self._render_cite(list(address.get_citation_list()))

        parts = []
        date_text = self.rlocale.get_date(address.get_date_object())
        if date_text:
            parts.append(html_escape(date_text))
        line = self._address_line(address)
        if line:
            parts.append(line)
        if parts or cite is not None:
            card += self._crisp_render_address_details(address, parts, cite)
            stated = True

        phone = (address.get_phone() or "").strip()
        if phone:
            row = Html("p", class_="crisp-event-attribute", inline=True)
            row += Html(
                "span",
                self._("Phone") + ":",
                class_="crisp-attribute-label",
                inline=True,
            )
            row += " "
            row += html_escape(phone)
            card += row
            stated = True

        if showsrc is not None:
            for note_card in self._crisp_note_cards(
                address.get_note_list()
            ):
                card += note_card
                stated = True

        if not stated:
            return None
        return card

    def _crisp_render_address_details(self, address, parts, cite):
        """
        Returns the line of an address that states its date and its
        address, with the citation markers that support it suffixed to
        the line.
        """
        meta = Html("p", class_="crisp-event-detail", inline=True)
        for index, part in enumerate(parts):
            if index:
                meta += ", "
            meta += part
        if cite is not None:
            if parts:
                meta += " "
            meta += cite
        return meta

    def display_addr_list(self, addrlist, showsrc):
        """
        Returns the addresses of a record as one card holding a row per
        address, or None when the record states no address. A row states
        its date, its address line read from the finest part to the
        grossest, its telephone number, its notes, and the citations that
        support it, so no address table and no column heading row stand
        between the reader and the address.
        """
        if not addrlist:
            return None

        rows = []
        for address in addrlist:
            row = self._render_address_row(address, showsrc)
            if row is not None:
                rows.append(row)
        if not rows:
            return None

        section, body = self._crisp_section("addresses", self._("Addresses"))
        roster = Html("ul", class_="crisp-event-roster")
        for row in rows:
            roster += row
        body += roster
        return section

    def write_srcattr(self, srcattr_list):
        """
        Returns the attributes of a source as one card holding a roster
        row per attribute, with the type of the attribute standing before
        its value on the line.
        """
        if not srcattr_list:
            return None

        section, body = self._crisp_section(
            "data_map", self._("Other details")
        )
        roster = Html(
            "ul", class_="crisp-person-roster crisp-attributes"
        )
        body += roster
        for srcattr in srcattr_list:
            row = Html("li", inline=True)
            row += Html(
                "span",
                html_escape(str(srcattr.get_type())) + ":",
                class_="crisp-relation",
                inline=True,
            )
            row += " "
            row += html_escape(srcattr.get_value() or "")
            roster += row
        return section

    def dump_repository_ref_list(self, repo_ref_list):
        """
        Returns the repositories that hold a record as one card holding a
        roster row per repository, with the media type of the reference
        and its call number stated beside the name of the repository. A
        repository links to its own page where the site states one, and
        otherwise states its name as plain text.
        """
        if not repo_ref_list:
            return None

        incl_private = bool(
            self.report.options.get("incl_private", False)
        )
        inc_repos = bool(
            self.report.options.get("inc_repository", True)
        )
        known_repos = self.report.obj_dict.get(Repository, {})
        rows = []
        for repo_ref in repo_ref_list:
            if getattr(repo_ref, "private", False) and not incl_private:
                continue
            row = self._crisp_repo_ref_row(
                repo_ref, known_repos, inc_repos
            )
            if row is not None:
                rows.append(row)
        if not rows:
            return None

        section, body = self._crisp_section(
            "repositories", self._("Held at")
        )
        roster = Html("ul", class_="crisp-person-roster")
        for row in rows:
            roster += row
        body += roster
        return section

    def _crisp_repo_ref_row(self, repo_ref, known_repos, inc_repos):
        """
        Returns one roster row for a repository that holds a record: the
        name of the repository, linked to its own page where the site
        states one, and the media type and call number of the reference.
        A reference whose repository the database cannot resolve states
        no row.
        """
        repo = self.r_db.get_repository_from_handle(repo_ref.ref)
        if repo is None:
            return None
        row = Html("li", inline=True)
        if inc_repos and repo_ref.ref in known_repos:
            row += self.repository_link(
                repo_ref.ref,
                repo.get_name(),
                repo.get_gramps_id(),
                self.uplink,
            )
        else:
            label = (
                (repo.get_name() or "").strip()
                or repo.get_gramps_id()
                or self._("Repository")
            )
            node = Html("span", html_escape(label), inline=True)
            if not self.noid and repo.get_gramps_id():
                node += Html(
                    "span",
                    " [%s]" % repo.get_gramps_id(),
                    class_="grampsid",
                    inline=True,
                )
            row += node
        media_type = repo_ref.get_media_type()
        metadata = []
        if media_type is not None:
            media_text = self._(media_type.xml_str())
            if media_text:
                metadata.append(html_escape(media_text))
        call_number = (repo_ref.get_call_number() or "").strip()
        if call_number:
            metadata.append(html_escape(call_number))
        if metadata:
            row += " "
            row += Html(
                "span",
                ", ".join(metadata),
                class_="crisp-lifespan",
                inline=True,
            )
        return row

    def dump_residence(self, has_res, section_id="residence"):
        """
        Returns one residence event of a record as one card holding the
        place of the residence and its description, or None when the
        event states neither. The place resolves into the page of the
        place when the site carries place pages. A caller that states
        several residences names the card of each of them, so no page
        repeats the identifier of a section.
        """
        if not has_res:
            return None

        place_text = ""
        place_handle = has_res.get_place_handle()
        if place_handle:
            place = self.r_db.get_place_from_handle(place_handle)
            if place is not None:
                title = self._crisp_event_place_display(place, has_res)
                if title:
                    if getattr(self.report, "inc_places", False):
                        place_text = self.place_link(
                            place_handle, title, uplink=self.uplink
                        )
                    else:
                        place_text = html_escape(title)

        description = (has_res.get_description() or "").strip()
        if not place_text and not description:
            return None

        section, body = self._crisp_section(
            section_id, self._("Residence")
        )
        summary = Html("dl", class_="crisp-summary")
        body += summary
        if place_text:
            self._crisp_summary_row(summary, self._("Place"), place_text)
        if description:
            self._crisp_summary_row(
                summary, self._("Description"), html_escape(description)
            )
        return section

    def dump_place_summary(self, place, with_hierarchy=True, cite=None):
        """
        Returns the summary of a place record as a definition list of its
        identity: the Gramps ID, the title, the type, the code, the
        timescale of its events, the parts of the main location, and the
        coordinates of the record, or None when the record states none of
        them. The hierarchy that an enclosing trail already states states
        no row of its own, so a page whose breadcrumb holds the enclosing
        records states the place alone. A caller that states the citation
        markers of the record attaches them to the title of the place, or
        to its first identity row where the record states no title.
        """
        rows = []

        gid = place.get_gramps_id()
        if not self.noid and gid:
            rows.append((self._("Gramps ID"), gid))

        title = (place.get_title() or "").strip()
        if title:
            rows.append((self._("Title"), html_escape(title)))

        code = (place.get_code() or "").strip()
        if code:
            rows.append(
                (self._crisp_place_code_label(place), html_escape(code))
            )

        span = self._crisp_place_event_span(place)
        if span:
            rows.append((self._("Active span"), html_escape(span)))

        rows.extend(
            self._crisp_place_summary_location_rows(place, with_hierarchy)
        )
        rows.extend(self._crisp_place_summary_coord_rows(place))

        if cite is not None:
            rows = self._crisp_place_cite_rows(rows, cite)

        if not rows:
            return None

        summary = Html("dl", class_="crisp-summary")
        for label, value in rows:
            self._crisp_summary_row(summary, label, value)
        return summary

    def _crisp_place_summary_location_rows(self, place, with_hierarchy):
        """
        Returns the rows of the main location of a place from its street
        to its country, omitting the levels that the record leaves empty.
        A caller that states no hierarchy states the street alone.
        """
        location = get_main_location(self.r_db, place)
        labels = [
            (self._("Street"), location.get(PlaceType.STREET, "")),
        ]
        if with_hierarchy:
            labels.extend(
                [
                    (self._("Locality"), location.get(PlaceType.LOCALITY, "")),
                    (self._("City"), location.get(PlaceType.CITY, "")),
                    (
                        self._("Church Parish"),
                        location.get(PlaceType.PARISH, ""),
                    ),
                    (self._("County"), location.get(PlaceType.COUNTY, "")),
                    (
                        self._("State/ Province"),
                        location.get(PlaceType.STATE, ""),
                    ),
                    (self._("Province"), location.get(PlaceType.PROVINCE, "")),
                    (self._("Country"), location.get(PlaceType.COUNTRY, "")),
                ]
            )
        rows = []
        for label, value in labels:
            if value:
                rows.append((label, html_escape(value)))
        return rows

    def _crisp_place_summary_coord_rows(self, place):
        """
        Returns the rows of the coordinates of a place together with the
        links that reach the historical maps of the record, or no row
        when the record states no coordinates.
        """
        rows = []
        lat_f, lon_f, fallback_place = self._crisp_resolve_place_coords(
            place
        )
        if lat_f is not None and lon_f is not None:
            coord_format = coord_formats[
                self.report.options["coord_format"]
            ]
            lat_text = self._place_coordinate_text(
                "%.8f" % lat_f, coord_format, True
            )
            lon_text = self._place_coordinate_text(
                "%.8f" % lon_f, coord_format, False
            )
            if fallback_place is not None:
                source = self.place_link(
                    fallback_place.get_handle(),
                    self._place_roster_title(fallback_place),
                    uplink=self.uplink,
                )
                note_span = Html(
                    "span", class_="crisp-map-approx", inline=True
                )
                note_span += " "
                note_span += self._(
                    "(approximate, from %s)"
                ) % str(source)
                lat_value = Html("span", lat_text, inline=True)
                lat_value += note_span
                rows.append((self._("Latitude"), lat_value))
            else:
                rows.append((self._("Latitude"), lat_text))
            rows.append((self._("Longitude"), lon_text))
            ext_links = self._crisp_external_map_links(
                lat_f, lon_f, self._place_roster_title(place)
            )
            if ext_links:
                link_span = Html("span", inline=True)
                for i, (text, href) in enumerate(ext_links):
                    if i:
                        link_span += self._(", ")
                    link_span += Html(
                        "a",
                        text,
                        href=href,
                        inline=True,
                        **self._crisp_ext_link_attrs(href),
                    )
                rows.append((self._("Historical maps"), link_span))
        return rows

    def _crisp_place_cite_rows(self, rows, cite):
        """
        Returns the rows of a place summary with the citation markers of
        the record attached to its title, to its first stated identity
        row, or to a citation row of its own where the record states no
        identity row.
        """
        for index, (label, value) in enumerate(rows):
            if label == self._("Title"):
                rows[index] = (label, self._crisp_inline_cite(value, cite))
                return rows
        start = 0
        if rows and rows[0][0] == self._("Gramps ID"):
            start = 1
        if start < len(rows):
            label, value = rows[start]
            rows[start] = (label, self._crisp_inline_cite(value, cite))
            return rows
        rows.append((self._("Citations"), cite))
        return rows

    def _crisp_place_code_label(self, place):
        """
        Returns the label of the postal code of a place by the country
        that holds it, so a British record states a postcode, an Irish
        record states an Eircode, and an American record states a ZIP
        code.
        """
        country = self._crisp_place_hierarchy(place)[0]
        key = (country or "").strip().casefold()
        if key in _CRISP_POSTCODE_COUNTRIES:
            return self._("Postcode")
        if key in _CRISP_EIRCODE_COUNTRIES:
            return self._("Eircode")
        if key in _CRISP_ZIP_COUNTRIES:
            return self._("ZIP code")
        return self._("Postal code")

    def _crisp_language_name(self, code):
        """
        Returns the plain English name of a common ISO language code, or
        the raw code when the map does not hold it.
        """
        code = (code or "").strip()
        key = code.casefold().replace("_", "-").split("-")[0]
        name = _CRISP_LANGUAGE_NAMES.get(key)
        if name:
            return self._(name)
        return code

    def _place_coordinate_text(self, value, coord_format, is_latitude):
        """
        Returns one coordinate of a place record in the coordinate format
        of the report. A value that the report cannot parse states itself
        beside the syntax that the report accepts.
        """
        zero = "0.0"
        if is_latitude:
            text, dummy_value = conv_lat_lon(value, zero, coord_format)
            syntax = self._(
                "Invalid latitude\n(syntax: 18\u00b09'48.21\"S,"
                " -18.2412 or -18:9:48.21)"
            )
        else:
            dummy_value, text = conv_lat_lon(zero, value, coord_format)
            syntax = self._(
                "Invalid longitude\n(syntax: 18\u00b09'48.21\"E,"
                " -18.2412 or -18:9:48.21)"
            )
        if text:
            return text
        return "%s%s%s" % (value, self._(":"), syntax)

    def _place_roster_title(self, place):
        """
        Returns the display title of a place record as plain text, falling
        back to the title of the record and then to an empty string. The
        caller states the page of the place itself, so the roster row
        holds one link around the title.
        """
        title = self._crisp_place_display(place)
        if not title:
            title = place.get_title() or ""
        return title

    def _place_alternative_names_roster(self, place):
        """
        Returns the alternative names of a place record as one section
        card holding a roster row per name. A row states the name, the
        language of the name, and the date range in which the name is
        valid. A name whose language differs from the language of the
        page states that language on its own span, so a reader renders
        and reads the name in the language that the record assigns to it.
        A record that states no alternative name holds no section.
        """
        page_lang = _crisp_bcp47_lang(
            getattr(self, "the_lang", None) or self.rlocale.language[0]
        ).split("-")[0].casefold()
        rows = []
        for name in place.get_alternative_names():
            value = (name.get_value() or "").strip()
            if not value:
                continue
            language = (name.get_language() or "").strip()
            name_bcp47 = _crisp_bcp47_lang(language) if language else ""
            row = Html("li", class_="crisp-roster-row", inline=True)
            if (
                name_bcp47
                and name_bcp47.split("-")[0].casefold() != page_lang
            ):
                row += Html(
                    "span",
                    html_escape(value),
                    lang=html_escape(name_bcp47),
                    inline=True,
                )
            else:
                row += html_escape(value)
            metadata = []
            if language:
                metadata.append(
                    html_escape(self._crisp_language_name(language))
                )
            name_date = self.rlocale.get_date(name.get_date_object())
            if name_date:
                metadata.append(name_date)
            if metadata:
                row += " "
                row += Html(
                    "span",
                    ", ".join(metadata),
                    class_="crisp-lifespan",
                    inline=True,
                )
            rows.append(row)

        if not rows:
            return None

        section, body = self._crisp_section(
            "alternatenames", self._("Alternative names")
        )
        roster = Html("ul", class_="crisp-person-roster")
        for row in rows:
            roster += row
        body += roster
        return section

    def _crisp_place_parent(self, place, seen):
        """
        Returns the place that encloses a place record, or None when the
        record states no enclosing place. A reference without a handle, a
        reference to a place already visited, and a reference to a record
        outside the database state no enclosing place.
        """
        for placeref in place.get_placeref_list():
            handle = placeref.ref
            if not handle or handle in seen:
                continue
            parent = self.r_db.get_place_from_handle(handle)
            if parent is None:
                continue
            return parent
        return None

    def _crisp_place_chain(self, place):
        """
        Returns the places that enclose a place record, from the largest
        record of the hierarchy down to the record beside it. The visited
        handle set ends a reference loop, so a malformed tree states a
        finite chain.
        """
        chain = []
        seen = {place.get_handle()}
        current = place
        while True:
            parent = self._crisp_place_parent(current, seen)
            if parent is None:
                break
            seen.add(parent.get_handle())
            chain.append(parent)
            current = parent
        chain.reverse()
        return chain

    def _crisp_place_name_tokens(self, place):
        """
        Returns the parts of the display name of a place from the finest
        to the largest, as the comma separated tokens of the name.
        """
        display = self._place_roster_title(place)
        tokens = [token.strip() for token in display.split(",")]
        return [token for token in tokens if token]

    def _crisp_place_own_name(self, place):
        """
        Returns the value of the primary name of a place record as one
        line of text, or an empty string when the record states no name.
        The name of a record is the local part of its hierarchy, so a
        roster states it beneath the groups that hold the record rather
        than the display title that repeats them.
        """
        name = place.get_name()
        if name is None:
            return ""
        return (name.get_value() or "").strip()

    def _crisp_place_local_label(self, text, groups):
        """
        Returns the part of a place label that the groups above the record
        do not already state. A label that only states those groups keeps
        its own text, so no heading and no row resolves to a blank line.
        """
        label = (text or "").strip()
        if not label:
            return ""
        removed = set()
        for group in groups:
            group = (group or "").strip()
            if group:
                removed.add(group.casefold())
        if not removed:
            return label
        kept = [
            token
            for token in (part.strip() for part in label.split(","))
            if token and token.casefold() not in removed
        ]
        if not kept:
            return (label.split(",")[0] or label).strip()
        return ", ".join(kept)

    def _crisp_place_step_name(self, place):
        """
        Returns the concise name of a record of the hierarchy: the value
        of its primary name, or the display title of the record where it
        states no name of its own. A heading and a step of the trail state
        this name alone, never the comma separated path of the record.
        """
        name = self._crisp_place_own_name(place)
        if name:
            return name
        return self._place_roster_title(place).strip()

    def _crisp_place_short_name(self, place):
        """
        Returns the concise name of a place record: the first token of its
        primary name, so a record that states its hierarchy in the name
        alone states its own level rather than the path above it.
        """
        name = self._crisp_place_own_name(place)
        if not name:
            name = self._place_roster_title(place).strip()
        for token in (part.strip() for part in name.split(",")):
            if token:
                return token
        return ""

    def _crisp_place_events(self, place):
        """
        Returns the events that state a place record and that the report
        states, from the earliest date to the latest. An undated event
        closes the roster, so the calendar of the record leads it.
        """
        events = []
        for _dummy_class, handle in self.r_db.find_backlink_handles(
            place.get_handle(), include_classes=["Event"]
        ):
            try:
                event = self.r_db.get_event_from_handle(handle)
            except HandleError:
                continue
            if event is None:
                continue
            if self._crisp_event_hidden(event):
                continue
            events.append(event)
        events.sort(
            key=lambda event: (
                event.get_date_object().get_sort_value() == 0,
                event.get_date_object().get_sort_value(),
                event.get_handle(),
            )
        )
        return events

    def _crisp_event_years(self, events):
        """
        Returns the years that the dates of a group of events state,
        including the closing year of a span.
        """
        years = []
        for event in events:
            date = event.get_date_object()
            if date is None:
                continue
            start = date.get_year()
            stop = date.get_stop_year()
            if start:
                years.append(start)
            if stop and stop != start:
                years.append(stop)
        return years

    def _crisp_events_span(self, events):
        """
        Returns the timescale of a group of events as one span of years
        together with the number of events in the group.
        """
        years = self._crisp_event_years(events)
        if not years:
            return "", len(events)
        low = min(years)
        high = max(years)
        if low == high:
            return str(low), len(events)
        return "%d-%d" % (low, high), len(events)

    def _crisp_place_event_span(self, place):
        """
        Returns the timescale of the events that state a place record as
        one span of years, or an empty string when no event states a date.
        """
        return self._crisp_events_span(self._crisp_place_events(place))[0]

    def _crisp_place_event_count(self, place):
        """
        Returns the number of events that state a place record and that
        the report states.
        """
        return len(self._crisp_place_events(place))

    def _crisp_place_tag_names(self, place):
        """
        Returns the names of the tags of a place record that the site
        states, in the order that the record holds them.
        """
        names = []
        for tag in self._crisp_visible_tags(place):
            name = tag.get_name()
            if name:
                names.append(name)
        return names

    def _place_meta_spans(self, place):
        """
        Returns the quiet metadata of a place row: the timescale of its
        events, the number of them, and the tags of the record, each as an
        inline span of the secondary tier. A record that states none of
        these parts states no span.
        """
        spans = []
        span = self._crisp_place_event_span(place)
        if span:
            spans.append(
                Html(
                    "span",
                    html_escape(span),
                    class_="crisp-lifespan",
                    inline=True,
                )
            )
        count = self._crisp_place_event_count(place)
        if count:
            label = self.ngettext(
                "%d event", "%d events", count
            ) % count
            spans.append(
                Html(
                    "span",
                    html_escape(label),
                    class_="crisp-lifespan",
                    inline=True,
                )
            )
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

    def _crisp_place_level_kind(self, place):
        """
        Returns the level of the hierarchy that the type of a record
        states: a country, a region, a city, or an empty string where the
        record states another type. The type outranks the position of the
        record in its chain, so a county stays a region and never becomes
        the city that holds the places of its towns.
        """
        place_type = place.get_type()
        if place_type == PlaceType.COUNTRY:
            return "country"
        if place_type in _CRISP_PLACE_REGION_TYPES:
            return "region"
        if place_type in _CRISP_PLACE_CITY_TYPES:
            return "city"
        return ""

    def _crisp_place_levels(self, entries):
        """
        Returns the country, the region, and the city that the entries
        of a chain state, where each entry holds a place and its name,
        and each level takes the entry of its kind closest to the
        record below it.
        """
        country = ""
        region = ""
        city = ""
        for ancestor, name in entries:
            if not name:
                continue
            kind = self._crisp_place_level_kind(ancestor)
            if kind == "country" and not country:
                country = name
            elif kind == "region":
                region = name
            elif kind == "city":
                city = name
        return country, region, city

    @staticmethod
    def _crisp_tokens_place_hierarchy(tokens, country, region, city):
        """
        Returns the country, the region, and the city that the comma
        tokens of a display name state where the chain states none of
        them, keeping every level that the chain already states.
        """
        if not country and len(tokens) > 1:
            country = tokens[-1]
        if not region and len(tokens) > 2:
            candidate = tokens[-2]
            if candidate.casefold() != country.casefold():
                region = candidate
        if not city and len(tokens) > 3:
            candidate = tokens[-3]
            if candidate.casefold() not in (
                country.casefold(),
                region.casefold(),
            ):
                city = candidate
        return country, region, city

    def _crisp_place_hierarchy_labels(
        self, place, own, country, region, city
    ):
        """
        Returns the levels of a hierarchy with the levels that restate a
        group above them removed, together with the local name of the
        record.
        """
        country = country.strip()
        region = self._crisp_place_local_label(region, (country,))
        city = self._crisp_place_local_label(city, (country, region))
        local = self._crisp_place_local_label(
            own or self._place_roster_title(place),
            (country, region, city),
        )
        return country, region, city, local

    def _crisp_place_hierarchy(self, place):
        """
        Returns the country, the region, the city, and the local name that
        hold a place record. The country is the largest enclosing record
        of the country type, while the region and the city are the
        enclosing records of those types that stand closest to the record,
        so a county keeps the places of its own towns and never those of
        another county. A record without a country above it states its own
        name as its country where its type states a country. A part that
        the chain does not state falls back to the path of the display
        name, and the local name is the own name of the record without the
        parts that the groups above it already state.
        """
        own = self._crisp_place_own_name(place)
        chain = self._crisp_place_chain(place)
        entries = [
            (ancestor, self._crisp_place_step_name(ancestor))
            for ancestor in chain
        ]
        country, region, city = self._crisp_place_levels(entries)
        if not country and chain:
            country = self._crisp_place_step_name(chain[0])
        if not country and self._crisp_place_level_kind(place) == "country":
            country = own
        tokens = self._crisp_place_name_tokens(place)
        country, region, city = self._crisp_tokens_place_hierarchy(
            tokens, country, region, city
        )
        return self._crisp_place_hierarchy_labels(
            place, own, country, region, city
        )

    @staticmethod
    def _crisp_date_known(when):
        """
        Returns True when a date states a value that a window can match.
        """
        return when is not None and not when.is_empty()

    def _crisp_date_within(self, when, window):
        """
        Returns True when a date falls within the window of a dated name
        or a dated enclosure. A window that states no date matches no
        dated event, so the caller falls back to an undated entry.
        """
        if window is None or window.is_empty():
            return False
        if not self._crisp_date_known(when):
            return False
        try:
            return bool(when.match_exact(window))
        except (
            AttributeError,
            TypeError,
            ValueError,
            LookupError,
            IndexError,
            KeyError,
        ):
            return False

    def _crisp_place_name_at(self, place, when):
        """
        Returns the name of a place record that is active at a date,
        together with the window of that name. A dated name that matches
        the date outranks the primary name, and a record without a
        matching dated name states its primary name.
        """
        dated = []
        for name in place.get_alternative_names():
            value = (name.get_value() or "").strip()
            if not value:
                continue
            window = name.get_date_object()
            if window is None or window.is_empty():
                continue
            if self._crisp_date_within(when, window):
                dated.append((value, window))
        if dated:
            return dated[-1]
        primary = place.get_name()
        if primary is None:
            return "", None
        return (primary.get_value() or "").strip(), primary.get_date_object()

    def _crisp_place_parent_at(self, place, when, seen):
        """
        Returns the place that encloses a record at a date, choosing a
        dated enclosure that matches the date before an undated one, and
        falling back to the first enclosure of the record.
        """
        dated = []
        undated = []
        for placeref in place.get_placeref_list():
            handle = placeref.ref
            if not handle or handle in seen:
                continue
            window = placeref.get_date_object()
            if window is None or window.is_empty():
                undated.append(handle)
            elif self._crisp_date_within(when, window):
                dated.append(handle)
        for handle in dated + undated:
            parent = self.r_db.get_place_from_handle(handle)
            if parent is not None:
                return parent
        for placeref in place.get_placeref_list():
            handle = placeref.ref
            if not handle or handle in seen:
                continue
            parent = self.r_db.get_place_from_handle(handle)
            if parent is not None:
                return parent
        return None

    def _crisp_place_chain_at(self, place, when):
        """
        Returns the places that enclose a record at a date, from the
        largest record to the record beside it.
        """
        chain = []
        seen = {place.get_handle()}
        current = place
        while True:
            parent = self._crisp_place_parent_at(current, when, seen)
            if parent is None:
                break
            seen.add(parent.get_handle())
            chain.append(parent)
            current = parent
        chain.reverse()
        return chain

    def _crisp_chain_hierarchy_at(self, chain, when):
        """
        Returns the country, the region, and the city that the records
        of a chain state at a date, where each level takes the record of
        its kind closest to the record below it.
        """
        entries = [
            (ancestor, self._crisp_place_name_at(ancestor, when)[0])
            for ancestor in chain
        ]
        return self._crisp_place_levels(entries)

    def _crisp_place_hierarchy_at(self, place, when):
        """
        Returns the country, the region, the city, and the local name of
        a place record at a date, resolving every level through the dated
        names and the dated enclosures of the record. A record without a
        dated entry states its undated or primary hierarchy.
        """
        own_name, dummy_window = self._crisp_place_name_at(place, when)
        chain = self._crisp_place_chain_at(place, when)
        country, region, city = self._crisp_chain_hierarchy_at(chain, when)
        if not country and chain:
            country = self._crisp_place_name_at(chain[0], when)[0]
        if not country and self._crisp_place_level_kind(place) == "country":
            country = own_name
        tokens = [token.strip() for token in own_name.split(",") if token]
        country, region, city = self._crisp_tokens_place_hierarchy(
            tokens, country, region, city
        )
        return self._crisp_place_hierarchy_labels(
            place, own_name, country, region, city
        )

    def _crisp_ancestor_path_tokens(self, chain, when, country, region):
        """
        Returns the names of the ancestors of a record at a date from
        the closest record down to the level beneath its region, so a
        trail never restates the headings of its era.
        """
        names = []
        for ancestor in reversed(chain):
            name = self._crisp_place_name_at(ancestor, when)[0]
            if not name:
                continue
            if region and name.casefold() == region.casefold():
                break
            if not region and name.casefold() == country.casefold():
                break
            names.append(name)
        return names

    def _crisp_place_path_at(self, place, country, region, when):
        """
        Returns the name of a place record from its finest level to the
        level beneath its region at a date, so an era row states the
        street, the locality, and the city that its headings omit.
        """
        skip = set()
        for part in (country, region):
            part = (part or "").strip().casefold()
            if part:
                skip.add(part)
        own_name = self._crisp_place_name_at(place, when)[0]
        labels = [own_name or self._place_roster_title(place)]
        labels.extend(
            self._crisp_ancestor_path_tokens(
                self._crisp_place_chain_at(place, when),
                when,
                country,
                region,
            )
        )
        parts = []
        seen = set()
        for label in labels:
            for token in (piece.strip() for piece in label.split(",")):
                if not token:
                    continue
                key = token.casefold()
                if key in skip or key in seen:
                    continue
                seen.add(key)
                parts.append(token)
        return ", ".join(parts)

    def _crisp_place_era(
        self, country, region, city, label, local, events
    ):
        """
        Returns one era of a place as a record of its jurisdiction, its
        label, its local name, its events, and its timescale.
        """
        span, count = self._crisp_events_span(events)
        years = self._crisp_event_years(events)
        return {
            "country": country,
            "region": region,
            "city": city,
            "label": label,
            "local": local,
            "events": events,
            "span": span,
            "count": count,
            "min_year": min(years) if years else 0,
        }

    def _crisp_place_eras(self, place, include_empty=False):
        """
        Returns one era of a place per group of its visible events whose
        dates resolve to the same active name and jurisdiction, from the
        earliest era to the latest. A place without events states one
        undated era when the caller asks for one, and no era otherwise.
        """
        events = self._crisp_place_events(place)
        if not events:
            if not include_empty:
                return []
            country, region, city, local = self._crisp_place_hierarchy_at(
                place, None
            )
            label = self._crisp_place_path_at(place, country, region, None)
            return [
                self._crisp_place_era(
                    country,
                    region,
                    city,
                    label or local,
                    local,
                    [],
                )
            ]
        groups = {}
        for event in events:
            when = event.get_date_object()
            if when is not None and when.is_empty():
                when = None
            country, region, city, local = self._crisp_place_hierarchy_at(
                place, when
            )
            label = self._crisp_place_path_at(place, country, region, when)
            label = label or local
            key = (country.casefold(), region.casefold(), label.casefold())
            era = groups.get(key)
            if era is None:
                era = self._crisp_place_era(
                    country, region, city, label, local, []
                )
                groups[key] = era
            era["events"].append(event)
        eras = list(groups.values())
        for era in eras:
            span, count = self._crisp_events_span(era["events"])
            era["span"] = span
            era["count"] = count
            years = self._crisp_event_years(era["events"])
            era["min_year"] = min(years) if years else 0
        eras.sort(
            key=lambda era: (
                era["min_year"] == 0,
                era["min_year"],
                era["label"],
            )
        )
        return eras

    def _crisp_place_holds_events(self, place):
        """
        Returns whether an event of the database states a place record
        directly, so the record carries a detail that no finer place of it
        records.
        """
        for _dummy_class, _dummy_handle in self.r_db.find_backlink_handles(
            place.get_handle(), include_classes=["Event"]
        ):
            return True
        return False

    def _crisp_place_referenced(self, place):
        """
        Returns whether an event or a person of the database refers to a
        place record, so the directory states the record and never an
        unused place that no page of the site reaches from a record.
        """
        for classes in (["Event"], ["Person"], ["Family"]):
            found = self.r_db.find_backlink_handles(
                place.get_handle(), include_classes=classes
            )
            for _dummy_class, _dummy_handle in found:
                return True
        return False

    def _crisp_place_page_known(self, handle):
        """
        Returns whether the report states a page for a place record, so a
        surface of a place links to the records that carry a page and
        states every other record as text. A report that states the
        unused places of the database states a page for every record of
        it.
        """
        options = getattr(self.report, "options", {})
        if options.get("inc_uplaces", False):
            return self.r_db.get_place_from_handle(handle) is not None
        return handle in getattr(self.report, "obj_dict", {}).get(Place, {})

    def _crisp_place_chains(self, place):
        """
        Returns every enclosing chain that the record states for its
        latest era, from the largest record down to the record beside
        it. An undated enclosure and the enclosure active at the latest
        date both count, so a home in two parishes states both contexts,
        while a historical enclosure states no current trail. A visited
        handle ends a reference loop.
        """
        latest = self._crisp_place_latest_date(place)
        chains = []
        stack = [(place, [], {place.get_handle()})]
        while stack:
            current, path, seen = stack.pop()
            parents = []
            for parent in self._crisp_place_current_parents(current, latest):
                handle = parent.get_handle()
                if handle in seen:
                    continue
                parents.append(parent)
            if not parents:
                chains.append(list(reversed(path)))
                continue
            for parent in reversed(parents):
                handle = parent.get_handle()
                stack.append(
                    (
                        parent,
                        path + [parent],
                        seen | {handle},
                    )
                )

        unique = []
        seen_chains = set()
        for chain in chains:
            key = tuple(ancestor.get_handle() for ancestor in chain)
            if key in seen_chains:
                continue
            seen_chains.add(key)
            unique.append(chain)
        return unique

    def _crisp_place_latest_date(self, place):
        """
        Returns the date of the latest era of a place. An undated name,
        an open start, or an open end states the present, and the record
        without a dated name states its latest closing year.
        """
        latest_year = 0
        for name in place.get_all_names():
            window = name.get_date_object()
            if window is None or window.is_empty():
                return Today()
            modifier = window.get_modifier()
            if modifier in (Date.MOD_FROM, Date.MOD_AFTER):
                return Today()
            year = window.get_stop_year() or window.get_year()
            if year:
                latest_year = max(latest_year, year)
        if not latest_year:
            return None
        when = Date()
        when.set_year(latest_year)
        return when

    def _crisp_place_current_parents(self, place, when):
        """
        Returns the places that enclose a record in its latest era. An
        undated enclosure stands at every date, a dated enclosure stands
        where its date matches, and a record whose dated enclosures all
        fall outside the date states its first enclosure rather than no
        trail.
        """
        undated = []
        active = []
        for placeref in place.get_placeref_list():
            handle = placeref.ref
            if not handle:
                continue
            parent = self.r_db.get_place_from_handle(handle)
            if parent is None:
                continue
            window = placeref.get_date_object()
            if window is None or window.is_empty():
                undated.append(parent)
            elif when is not None and when.match_exact(window):
                active.append(parent)
        if active:
            return active + [
                parent for parent in undated if parent not in active
            ]
        if undated:
            return undated
        for placeref in place.get_placeref_list():
            parent = self.r_db.get_place_from_handle(placeref.ref)
            if parent is not None:
                return [parent]
        return []

    @staticmethod
    def _crisp_common_chain_prefix(chains):
        """
        Returns the ancestors that every chain of a place states at the
        same position, so a further trail states only its own branches.
        """
        common = []
        first = chains[0]
        for index, ancestor in enumerate(first):
            handle = ancestor.get_handle()
            if not all(
                index < len(chain)
                and chain[index].get_handle() == handle
                for chain in chains[1:]
            ):
                break
            common.append(ancestor)
        return common

    def _crisp_breadcrumb_step(self, nav, ancestor, separator=True):
        """
        Returns the trail with one ancestor stated as an anchor to its
        page, or as text where the report states no page for the
        record, and with an optional separator after it.
        """
        label = self._crisp_place_step_name(ancestor)
        if not label:
            return nav
        handle = ancestor.get_handle()
        if self._crisp_place_page_known(handle):
            href = self.report.build_url_fname_html(
                handle, "plc", self.uplink
            )
            nav += Html(
                "a",
                html_escape(label),
                href=href,
                class_="crisp-breadcrumb-part",
                inline=True,
            )
        else:
            nav += Html(
                "span",
                html_escape(label),
                class_="crisp-breadcrumb-part",
                inline=True,
            )
        if separator:
            nav += Html(
                "span",
                "/",
                class_="crisp-breadcrumb-sep",
                inline=True,
            )
        return nav

    def _crisp_trail_main(self, place, chain):
        """
        Returns the main trail of a place as one navigation bar of its
        ancestors and its current name.
        """
        current = self._crisp_place_current_name(place)
        nav = Html(
            "nav",
            class_="crisp-breadcrumb",
            **{"aria-label": self._("Breadcrumb")},
        )
        for ancestor in chain:
            nav = self._crisp_breadcrumb_step(nav, ancestor)
        nav += Html(
            "span",
            html_escape(current or place.get_handle()),
            class_="crisp-breadcrumb-current",
            inline=True,
        )
        return nav

    def _crisp_trail_extra(self, chain, skip):
        """
        Returns a further trail of a place as one short line beneath the
        main trail, or None where its chain states only the ancestors of
        the main trail.
        """
        remainder = chain[skip:]
        if not remainder:
            return None
        nav = Html(
            "nav",
            class_="crisp-breadcrumb",
            **{"aria-label": self._("Additional breadcrumb")},
        )
        nav += Html(
            "span",
            self._("Also in") + ":",
            class_="crisp-breadcrumb-part",
            inline=True,
        )
        nav += " "
        last = len(remainder) - 1
        for index, ancestor in enumerate(remainder):
            nav = self._crisp_breadcrumb_step(
                nav, ancestor, index < last
            )
        return nav

    def _place_breadcrumbs(self, place):
        """
        Returns the main trail of a place and one short line for every
        further current jurisdiction. The trailing line states only the
        ancestors below the hierarchy that the main trail already states,
        so two parents of one address never repeat the country, county,
        or the address itself. Every ancestor is an anchor to its page in
        the concise name of the record alone where that page exists.
        """
        chains = [
            chain for chain in self._crisp_place_chains(place) if chain
        ]
        if not chains:
            return None
        common = self._crisp_common_chain_prefix(chains)
        trails = [self._crisp_trail_main(place, chains[0])]
        for chain in chains[1:]:
            trail = self._crisp_trail_extra(chain, len(common))
            if trail is not None:
                trails.append(trail)
        return trails

    def _place_children_roster(self, place):
        """
        Returns the places that a place record encloses as one section
        card holding one row per child place, or None when the record
        encloses no place. A row states the concise name of the child, the
        timescale of its events, and the number of them, in the collation
        order of those names.
        """
        children = []
        for _dummy_class, handle in self.r_db.find_backlink_handles(
            place.get_handle(), include_classes=["Place"]
        ):
            if handle == place.get_handle():
                continue
            try:
                child = self.r_db.get_place_from_handle(handle)
            except HandleError:
                continue
            if child is None:
                continue
            name = self._crisp_place_short_name(child)
            if not name:
                continue
            children.append(
                (
                    self.rlocale.sort_key(_crisp_collation_key(name)),
                    name,
                    handle,
                    child,
                )
            )
        if not children:
            return None

        children.sort(key=lambda entry: entry[0])
        own_name = self._crisp_place_own_name(place)
        if not own_name:
            own_name = self._place_roster_title(place).strip()
        heading = self._("Places in %s") % own_name
        section, body = self._crisp_section(
            "enclosedplaces", html_escape(heading)
        )
        roster = Html("ul", class_="crisp-person-roster")
        for _dummy_sort, name, handle, child in children:
            row = Html(
                "li", class_="crisp-roster-row crisp-place-row", inline=True
            )
            if self._crisp_place_page_known(handle):
                row += self.place_link(handle, name, uplink=self.uplink)
            else:
                row += html_escape(name)
            for span in self._place_meta_spans(child):
                row += " "
                row += span
            roster += row
        body += roster
        return section

    def _place_event_roster(self, place, place_name=""):
        """
        Returns the events that state a place record as one section card
        holding one line per event, grouped by the type of the event in
        the order of the calendar and then by the label of the type. An
        event whose date resolves to another era of the place states the
        era in which it was recorded. A record that states no event holds
        no section.
        """
        events = self._crisp_place_events(place)
        self._place_reference_exclude = set()
        if not events:
            return None
        page_label = self._crisp_place_current_title(place) or place_name

        groups = {}
        for event in events:
            label = self._crisp_event_label(event)
            order = self._crisp_place_event_order(event, label)
            key = (order, label.casefold(), label)
            groups.setdefault(key, []).append(event)

        section, body = self._crisp_section("events", self._("Events"))
        for key in sorted(groups):
            entries = groups[key]
            label = key[2]
            heading = "%s (%d)" % (
                self._crisp_plural_label(label, len(entries)),
                len(entries),
            )
            body += Html(
                "h4",
                html_escape(heading),
                class_="crisp-place-event-group",
                inline=True,
            )
            roster = Html("ul", class_="crisp-place-event-list")
            for event in entries:
                roster += self._place_event_line(
                    event, place, page_label
                )
            body += roster
        return section

    def _crisp_place_event_order(self, event, label):
        """
        Returns the key under which a type of event sorts in the ledger of
        a place: the place of the type in the order of the calendar, or
        the last place in the collation order of the label of the type.
        """
        value = int(event.get_type())
        for index, wanted in enumerate(_CRISP_PLACE_EVENT_ORDER):
            if value == int(wanted):
                return (index, "")
        return (len(_CRISP_PLACE_EVENT_ORDER), label.casefold())

    def _crisp_plural_label(self, label, count):
        """
        Returns the plural form of a label of the type of an event unless
        the group states one event.
        """
        if count == 1:
            return label
        lowered = label.casefold()
        if (
            lowered.endswith("y")
            and len(label) > 1
            and lowered[-2] not in "aeiou"
        ):
            return label[:-1] + "ies"
        if lowered.endswith(("s", "x", "z", "ch", "sh")):
            return label + "es"
        return label + "s"

    def _place_event_line(self, event, place=None, page_label=""):
        """
        Returns one event of a place as one line: the date in its own
        column, then the people and the unions that carry a role, each
        with the lifespan of a person, and then the description that the
        record states. An event that the record states under another era
        of the place than the page heading closes with the era in which
        it was recorded.
        """
        row = Html("li", class_="crisp-place-event-row", inline=True)
        date_text = self.rlocale.get_date(event.get_date_object())
        row += Html(
            "span",
            html_escape(date_text),
            class_="crisp-place-event-date",
            inline=True,
        )
        entries = self._place_event_entries(event)
        for index, entry in enumerate(entries):
            if index:
                row += ", "
            else:
                row += " "
            role, link, lifespan = entry
            if role:
                row += Html(
                    "span",
                    html_escape(role + ":"),
                    class_="crisp-participant-role",
                    inline=True,
                )
                row += " "
            row += link
            if lifespan:
                row += " "
                row += Html(
                    "span",
                    html_escape(lifespan),
                    class_="crisp-lifespan",
                    inline=True,
                )
        description = (event.get_description() or "").strip()
        if description:
            row += " "
            row += Html(
                "span",
                html_escape(description),
                class_="crisp-lifespan",
                inline=True,
            )
        if place is not None:
            active = self._crisp_event_place_display(place, event)
            if (
                active
                and page_label
                and active.casefold() != page_label.casefold()
            ):
                row += " "
                row += Html(
                    "span",
                    html_escape(
                        self._("(recorded as %s)") % active
                    ),
                    class_="crisp-lifespan",
                    inline=True,
                )
        return row

    def _place_event_entries(self, event):
        """
        Returns the participants of an event as tuples of the role of a
        non-primary participant, the link of the record, and the lifespan
        of a person. The people lead the line, the partners of a union
        follow them, and the ledger excludes every participant from the
        references of the place.
        """
        entries = []
        seen = set()
        self._place_reference_exclude.add((Event, event.get_handle()))
        for handle in get_event_person_referents(
            event.get_handle(), self.r_db
        ):
            person = self.r_db.get_person_from_handle(handle)
            if person is None or handle in seen:
                continue
            seen.add(handle)
            role = self._place_event_role(person, event)
            role_label = ""
            if role is not None and int(role) != EventRoleType.PRIMARY:
                role_label = self._(str(role))
            link = self.new_person_link(
                handle, uplink=self.uplink, person=person
            )
            entries.append(
                (role_label, link, self._crisp_person_lifespan(person))
            )
            self._place_reference_exclude.add((Person, handle))
        for handle in get_event_family_referents(
            event.get_handle(), self.r_db
        ):
            family = self.r_db.get_family_from_handle(handle)
            if family is None:
                continue
            added = False
            for partner_handle in (
                family.get_father_handle(),
                family.get_mother_handle(),
            ):
                if not partner_handle or partner_handle in seen:
                    continue
                partner = self.r_db.get_person_from_handle(partner_handle)
                if partner is None:
                    continue
                seen.add(partner_handle)
                link = self.new_person_link(
                    partner_handle, uplink=self.uplink, person=partner
                )
                entries.append(
                    ("", link, self._crisp_person_lifespan(partner))
                )
                self._place_reference_exclude.add((Person, partner_handle))
                added = True
            if not added:
                link = self.family_link(
                    handle,
                    self.report.get_family_name(family),
                    gid=family.get_gramps_id(),
                    uplink=self.uplink,
                )
                entries.append(("", link, ""))
            self._place_reference_exclude.add((Family, handle))
        return entries

    def _crisp_person_lifespan(self, person):
        """
        Returns the birth and death years of a person in parentheses, or
        an empty string when the record states neither year.
        """
        label = self._crisp_lifespan_plain(person)
        if not label:
            return ""
        return "(%s)" % label

    def _place_event_role(self, holder, event):
        """
        Returns the role that a person or a union carries in an event, or
        None when the record holds no reference to the event.
        """
        handle = event.get_handle()
        for event_ref in holder.get_event_ref_list():
            if event_ref.get_reference_handle() == handle:
                return event_ref.get_role()
        return None

    def _family_partner_names(self, family):
        """
        Returns the name forms of the partners of a union, so a description
        of a partnership event that only repeats them is suppressed.
        """
        forms = []
        for handle in (
            family.get_father_handle(),
            family.get_mother_handle(),
        ):
            if not handle:
                continue
            person = self.r_db.get_person_from_handle(handle)
            forms.extend(self._person_name_forms(person))
        return tuple(forms)

    def _render_event_card(
        self,
        event,
        event_ref,
        place_lat_long,
        names=None,
        level=4,
        show_role=True,
        age=None,
        show_reference_age=True,
        after_heading=None,
        include_reference_age=False,
    ):
        """
        Returns one event as a row of its section: one heading line states
        the type, the age that the reference records, and the role, the
        date and the place open the line beneath that heading and carry
        the citations that support the record, and the description, the
        attributes, the participants, and the notes follow, one line
        each. An event that states no date and no place carries its
        citations at the end of its description, and an event that states
        neither detail nor description keeps them on a line of their own,
        so no citation is orphaned. A description that only restates the
        type and the names already on the row is suppressed, so a fact is
        stated once. A caller that resolves the age of the person itself
        states that age on the heading, and a line handed in by the
        caller follows the heading.
        """
        card = Html("li", class_="crisp-event-card")
        card += self._render_event_heading(
            event,
            event_ref,
            level=level,
            show_role=show_role,
            age=age,
            show_reference_age=show_reference_age,
        )

        sources = self._render_event_sources(event, event_ref)
        detail = self._event_detail(event, place_lat_long)
        if detail is not None:
            if sources is not None:
                detail += sources
                sources = None
            card += detail

        if after_heading is not None:
            card += after_heading

        description = self._event_description(event, names)
        if description:
            line = Html(
                "p",
                html_escape(description),
                class_="crisp-event-description",
                inline=True,
            )
            if sources is not None:
                line += sources
                sources = None
            card += line

        if sources is not None:
            fallback = Html(
                "span", class_="crisp-event-detail", inline=True
            )
            fallback += sources
            card += fallback

        attributes = self._render_event_attributes(
            event, event_ref, include_reference_age
        )
        if attributes is not None:
            card += attributes

        participants = self._render_event_participants(event, event_ref)
        if participants is not None:
            card += participants

        notes = self._render_event_notes(event, event_ref, level)
        if notes is not None:
            card += notes
        return card

    def _render_event_heading(
        self,
        event,
        event_ref,
        level=4,
        show_role=True,
        age=None,
        show_reference_age=True,
    ):
        """
        Returns the heading line of an event. The heading states the type
        of the event as the text of the record, the age that the record
        resolves, and the role of the individual, and it carries no
        citation, because a marker trails the fact that it supports. The
        type states as text rather than as the link of the event page, so
        a card holds no pointer to a record that its own body already
        states.
        """
        heading = Html(
            "h%d" % level, class_="crisp-event-heading", inline=True
        )
        heading += Html(
            "span",
            html_escape(self._crisp_event_label(event)),
            class_="crisp-event-type",
            inline=True,
        )

        if age is None and show_reference_age:
            age = self._event_reference_age(event_ref)
        if age is not None and age != "":
            heading += Html(
                "span",
                " (" + self._("Age %s") % html_escape(str(age)) + ")",
                class_="crisp-event-age",
                inline=True,
            )

        if show_role:
            role = self._render_event_role(event_ref)
            if role is not None:
                heading += role

        return heading

    def _render_event_role(self, event_ref):
        """
        Returns the role of the individual in an event as the quiet label
        of the heading line, or None when the reference states the primary
        role. The label stands one space beyond the statement that it
        qualifies.
        """
        role = event_ref.get_role()
        if int(role) == EventRoleType.PRIMARY:
            return None
        return Html(
            "span",
            " " + html_escape(str(role)) + ":",
            class_="crisp-event-role",
            inline=True,
        )

    def _event_reference_age(self, event_ref):
        """
        Returns the age that the reference of an event records, or an empty
        string. The age of a reference is an attribute of the reference, and
        it belongs to the heading line of the event rather than to a line of
        its own.
        """
        for attribute in event_ref.get_attribute_list():
            if attribute.get_type().xml_str() == "Age":
                return attribute.get_value() or ""
        return ""

    def _event_detail(self, event, place_lat_long):
        """
        Returns the date and the place of an event as one span that stands
        beneath the heading of the record, or None when the event states
        neither. The date is stated in its own span, and the place follows
        it after a comma. The place resolves into the family map of the
        page and into the page of the place.
        """
        date_text = self.rlocale.get_date(event.get_date_object())
        place = self._event_place_node(event, place_lat_long)
        if not date_text and place is None:
            return None
        detail = Html("span", class_="crisp-event-detail", inline=True)
        if date_text:
            detail += Html(
                "span",
                html_escape(date_text),
                class_="crisp-event-date",
                inline=True,
            )
        if place is not None:
            if date_text:
                detail += ", "
            detail += place
        return detail

    def _event_place_node(self, event, place_lat_long):
        """
        Returns the place of an event as a link or as text, or None when
        the event states no place.
        """
        place_handle = event.get_place_handle()
        if not place_handle:
            return None
        place = self.r_db.get_place_from_handle(place_handle)
        if place is None:
            return None
        self.append_to_place_lat_long(place, event, place_lat_long)
        title = self._place_title(place, event)
        if title in ("", "&nbsp;"):
            return None
        return title

    def _event_description(self, event, names):
        """
        Returns the description of an event, or an empty string when the
        record only restates the type of the event and the people that the
        row already names.
        """
        text = (event.get_description() or "").strip()
        if not text:
            return ""

        type_label = self._crisp_event_label(event)
        if not text.lower().startswith(type_label.lower()):
            return text

        remainder = text[len(type_label):]
        remainder = re.sub(r"(?i)^\s*(?:of\b|:|,)?\s*", "", remainder)
        for name in sorted(
            (name for name in names or () if name),
            key=len,
            reverse=True,
        ):
            remainder = re.sub(
                re.escape(name), " ", remainder, flags=re.IGNORECASE
            )
        remainder = re.sub(r"(?i)\b(?:and|und|et)\b", " ", remainder)
        remainder = re.sub(r"[\s,;&.\-]+", "", remainder)
        return "" if not remainder else text

    def _render_event_attributes(
        self, event, event_ref, include_reference_age=False
    ):
        """
        Returns the attributes of an event and of its reference as one line
        per attribute, holding the type of the attribute, a colon, and its
        value. The age of the reference states on the heading line of the
        event, so it states no line of its own here. A caller that states
        the age of a person on the heading keeps the recorded age of the
        reference as an attribute when the record states a value of its
        own, so no recorded value is lost.
        """
        attributes = [
            attribute
            for attribute in (
                list(event.get_attribute_list())
                + list(event_ref.get_attribute_list())
            )
            if _crisp_visible_attr(attribute)
            and (
                include_reference_age
                or attribute.get_type().xml_str() != "Age"
            )
        ]
        if not attributes:
            return None

        block = Html("div", class_="crisp-event-attributes")
        for attribute in attributes:
            line = Html("p", class_="crisp-event-attribute", inline=True)
            line += Html(
                "span",
                self._(attribute.get_type().xml_str()) + ":",
                class_="crisp-attribute-label",
                inline=True,
            )
            line += " " + html_escape(attribute.get_value())
            block += line
        return block

    def _render_event_participants(self, event, event_ref):
        """
        Returns the other people and the families that carry a role in an
        event as a roster of role statements, or None when the report
        omits the other roles or the event names no other participant. The
        individual under render is held by the heading of the card alone.
        """
        if not getattr(self, "inc_other_roles", False):
            return None

        rows = []
        for handle in get_event_person_referents(
            event.get_handle(), self.r_db
        ):
            person = self.r_db.get_person_from_handle(handle)
            if person is None:
                continue
            role = self._other_role(person, event_ref)
            if not role:
                continue
            row = Html("p", class_="crisp-event-participant", inline=True)
            row += Html(
                "span",
                html_escape(str(role)) + ":",
                class_="crisp-participant-role",
                inline=True,
            )
            row += " "
            row += self.new_person_link(handle, uplink=True, person=person)
            rows.append(row)

        for handle in get_event_family_referents(
            event.get_handle(), self.r_db
        ):
            family = self.r_db.get_family_from_handle(handle)
            if family is None:
                continue
            role = self._other_role(family, event_ref)
            if not role:
                continue
            row = Html("p", class_="crisp-event-participant", inline=True)
            row += Html(
                "span",
                str(role) + ":",
                class_="crisp-participant-role",
                inline=True,
            )
            row += " "
            row += self.family_link(
                handle,
                self.report.get_family_name(family),
                gid=family.get_gramps_id(),
                uplink=True,
            )
            rows.append(row)

        if not rows:
            return None

        roster = Html("div", class_="crisp-event-participants")
        for row in rows:
            roster += row
        return roster

    def _other_role(self, holder, skip_event_ref):
        """
        Returns the role of a person or of a family in an event, or None
        when the record carries no reference to the event or when the
        reference is the one that the heading of the card states.
        """
        for candidate in holder.get_event_ref_list():
            if candidate.get_reference_handle() != (
                skip_event_ref.get_reference_handle()
            ):
                continue
            if candidate.is_equal(skip_event_ref):
                continue
            return candidate.get_role()
        return None

    def _render_event_notes(self, event, event_ref, level=4):
        """
        Returns the notes of an event, of its reference, and of its
        attributes as one block per note, each headed by its label, or None
        when the event carries no note. The heading of a note stands one
        level beneath the heading of the event that holds it.
        """
        if not self.report.options.get("notes", True):
            return None

        handles = list(event.get_note_list())
        handles.extend(event_ref.get_note_list())
        for attribute in event.get_attribute_list():
            if not _crisp_visible_attr(attribute):
                continue
            handles.extend(attribute.get_note_list())
        for attribute in event_ref.get_attribute_list():
            if not _crisp_visible_attr(attribute):
                continue
            handles.extend(attribute.get_note_list())

        notes = []
        for note_handle in handles:
            note = self.r_db.get_note_from_handle(note_handle)
            if note is not None:
                notes.append(note)
        if not notes:
            return None

        block = Html("div", class_="crisp-event-notes")
        total = len(notes)
        for index, note in enumerate(notes, start=1):
            card = Html("article", class_="crisp-note")
            card += Html(
                "h%d" % min(level + 1, 6),
                self._note_label(index, total, note, "Event Note"),
                inline=True,
            )
            card += self.get_note_format(note, True)
            block += card
        return block

    def _render_event_sources(self, event, event_ref):
        """
        Returns the citations of an event and of its reference as the
        suffix of the heading line, or None when the site states no source
        or the event carries no citation. The markers stand beside the
        statement that they support, in the order that the bibliography
        numbers them.
        """
        citations = list(event.get_citation_list())
        citations.extend(event_ref.get_citation_list())
        return self._render_cite(citations)

    def _collect_media_refs(self, person):
        """
        Returns the media references of a person, of every person event,
        of every family event, and of every family media list,
        de-duplicated in discovery order.
        """
        refs = []
        seen = set()

        def collect(media_list):
            """
            Appends the unseen media references of a list to refs.
            """
            for media_ref in media_list:
                handle = media_ref.get_reference_handle()
                if handle in seen:
                    continue
                seen.add(handle)
                refs.append(media_ref)

        collect(person.get_media_list())

        for event_ref in person.get_event_ref_list():
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event:
                collect(event.get_media_list())

        for family_handle in person.get_family_handle_list():
            family = self.r_db.get_family_from_handle(family_handle)
            if not family:
                continue
            for event_ref in family.get_event_ref_list():
                event = self.r_db.get_event_from_handle(event_ref.ref)
                if event:
                    collect(event.get_media_list())
            collect(family.get_media_list())

        return refs

    def _gallery_media_refs(self, photolist, object_):
        """
        Returns the media references of a gallery, extended with the
        media gathered for the individual under render.
        """
        media = list(photolist) if photolist else []
        current = getattr(self, "_current_person", None)
        if current is None:
            return media
        if getattr(object_, "handle", None) != current.get_handle():
            return media
        media.extend(getattr(self, "_crisp_media_refs", []))
        return media

    def _get_place_locality(self, place_handle, event=None):
        """
        Safely retrieves the first locality name of a place handle at the
        date of its event.
        """
        if not place_handle:
            return ""
        place = self.r_db.get_place_from_handle(place_handle)
        if not place:
            return ""
        if event is None:
            place_title = self._crisp_place_display(place)
        else:
            place_title = self._crisp_event_place_display(place, event)
        return place_title.split(",")[0].strip()

    def _crisp_citation_media_chip(self, media_ref):
        """
        Returns the media chip of one citation reference, or None when
        the reference states no usable media record.
        """
        media_handle = media_ref.get_reference_handle()
        media = self.r_db.get_media_from_handle(media_handle)
        if not media:
            return None
        raw_path = media.get_path() or ""
        is_remote = raw_path.startswith(("http://", "https://"))
        if is_remote:
            full_path = raw_path
        else:
            full_path = media_path_full(self.r_db, raw_path)
        exists = is_remote or bool(
            full_path and os.path.isfile(full_path)
        )
        kind = _crisp_media_kind(
            media.get_mime_type(), raw_path, exists
        )
        return Html(
            "span",
            self.doc_link(
                media_handle,
                media.get_description(),
                self.uplink,
                usedescr=False,
                icon_name=_crisp_media_icon_name(kind),
            ),
            class_="crisp-meta-chip",
            inline=True,
        )

    def _crisp_citation_chips(self, sref, conf_strings):
        """
        Returns the confidence chip and the media chips of one
        citation reference.
        """
        chip_list = []
        confidence = conf_strings.get(sref.confidence)
        if (
            confidence
            and confidence != conf_strings[Citation.CONF_NORMAL]
        ):
            chip_list.append(
                Html(
                    "span",
                    self._("Confidence: %s") % self._(confidence),
                    class_="crisp-meta-label",
                    inline=True,
                )
            )
        if self.create_media:
            for media_ref in sref.get_media_list():
                chip = self._crisp_citation_media_chip(media_ref)
                if chip is not None:
                    chip_list.append(chip)
        return chip_list

    def _crisp_citation_head(self, cindex, key, sref):
        """
        Returns the head line of one citation entry: its number, page,
        and date, or None when the entry states none of them.
        """
        date_text = self.rlocale.get_date(sref.date)
        if not (key or sref.page or date_text):
            return None
        head = Html("span", class_="crisp-citation-head", inline=True)
        if key:
            head += Html(
                "span",
                "%d%s" % (cindex, key),
                class_="crisp-citation-number",
                inline=True,
            )
        if sref.page:
            if key:
                head += " "
            head += Html(
                "span",
                html_escape(sref.page),
                class_="crisp-citation-text",
                inline=True,
            )
        if date_text:
            if key or sref.page:
                head += " "
            head += Html(
                "span",
                html_escape(date_text),
                class_="crisp-citation-date",
                inline=True,
            )
        return head

    def _crisp_source_citation_item(
        self, cindex, key, sref, conf_strings
    ):
        """
        Returns one citation of a master-source card as a list item
        that states its head, its confidence and media chips, and its
        notes.
        """
        if key:
            item = Html(
                "li",
                class_="crisp-citation",
                id="sref%d%s" % (cindex, key),
            )
        else:
            item = Html("li", class_="crisp-citation")
        head = self._crisp_citation_head(cindex, key, sref)
        if head is not None:
            item += head
        chip_list = self._crisp_citation_chips(sref, conf_strings)
        if chip_list:
            chips = Html("div", class_="crisp-meta-chips")
            for chip in chip_list:
                chips += chip
            item += chips
        for handle in sref.get_note_list():
            note = self.r_db.get_note_from_handle(handle)
            if note is not None:
                item += Html(
                    "div",
                    self.get_note_format(note, True),
                    class_="crisp-meta-note",
                )
        return item

    def _crisp_source_repo_node(
        self, repo_ref, incl_private, inc_repos, known_repos
    ):
        """
        Returns the metadata node of one repository reference of a
        source, as a linked node when the report states repository
        pages and as a plain node otherwise, or None when the reference
        states no visible repository.
        """
        if getattr(repo_ref, "private", False) and not incl_private:
            return None
        repo = self.r_db.get_repository_from_handle(repo_ref.ref)
        if repo is None:
            return None
        repo_name = (repo.get_name() or "").strip()
        repo_gid = repo.get_gramps_id()
        if inc_repos and repo_ref.ref in known_repos:
            return self.repository_link(
                repo_ref.ref,
                repo_name,
                repo_gid,
                self.uplink,
            )
        label = repo_name or repo_gid or self._("Repository")
        node = Html("span", html_escape(label), inline=True)
        if not self.noid and repo_gid:
            node += Html(
                "span",
                " [%s]" % repo_gid,
                class_="grampsid",
                inline=True,
            )
        return node

    def _crisp_source_repo_span(self, source):
        """
        Returns the repository metadata of a source as one span, or
        None when the source states no visible repository.
        """
        incl_private = bool(
            self.report.options.get("incl_private", False)
        )
        inc_repos = bool(
            self.report.options.get("inc_repository", True)
        )
        known_repos = self.report.obj_dict.get(Repository, {})
        repo_nodes = []
        for repo_ref in source.get_reporef_list():
            node = self._crisp_source_repo_node(
                repo_ref, incl_private, inc_repos, known_repos
            )
            if node is not None:
                repo_nodes.append(node)
        if not repo_nodes:
            return None
        repo_span = Html(
            "span",
            class_="crisp-source-repo",
            inline=True,
        )
        for index, node in enumerate(repo_nodes):
            if index:
                repo_span += ", "
            repo_span += node
        return repo_span

    def _crisp_source_meta(self, source):
        """
        Returns the author and repository metadata of a source as one
        line beneath the title of its card, or None when the source
        states neither.
        """
        meta_parts = []
        author = (source.get_author() or "").strip()
        if author:
            meta_parts.append(
                Html(
                    "span",
                    html_escape(author),
                    class_="crisp-source-author",
                    inline=True,
                )
            )
        repo_span = self._crisp_source_repo_span(source)
        if repo_span is not None:
            meta_parts.append(repo_span)
        if not meta_parts:
            return None
        meta = Html("div", class_="crisp-source-meta")
        meta_line = Html("span", inline=True)
        for index, part in enumerate(meta_parts):
            if index:
                meta_line += "; "
            meta_line += part
        meta += meta_line
        return meta

    def _crisp_source_card_header(self, source, cindex):
        """
        Returns the header of a master-source card: the number of the
        card, the linked title and identifier of the source, and the
        author and repository metadata of the source.
        """
        header = Html("div", class_="crisp-source-header")
        header += Html(
            "span",
            "%d." % cindex,
            class_="crisp-source-number",
            inline=True,
        )
        header += " "
        if source is None:
            header += Html(
                "span",
                self._("Unknown"),
                class_="crisp-meta-label",
                inline=True,
            )
            return header
        title = (source.get_title() or "").strip()
        display_title = (
            title or source.get_gramps_id() or self._("[untitled]")
        )
        url = self.report.build_url_fname_html(
            source.get_handle(), "src", self.uplink
        )
        link = Html(
            "a", html_escape(display_title), href=url, inline=True
        )
        if not self.noid and source.get_gramps_id():
            link += Html(
                "span",
                " [%s]" % source.get_gramps_id(),
                class_="grampsid",
                inline=True,
            )
        header += link
        meta = self._crisp_source_meta(source)
        if meta is not None:
            header += meta
        return header

    def display_source_refs(self, bibli):
        """
        Returns the sources of a record beneath the banner of their
        section as grouped master-source cards. The bibliography states
        one card per source, and every card numbers the citations that
        support the record, so a citation marker of the body copy arrives
        at the card that holds the source of the fact.

        The bibliography rests behind the band of its card, which states
        the count of its entries, so it joins the reading flow when the
        reader asks for it. A report that states the sources open states
        the cards alone on the card.

        Every entry is numbered in the order of the bibliography, so the
        number of the card and the number stated by an inline citation
        agree. Each card opens with the master source: the source number,
        the source title, the author, and the repository in the header of
        the card (div.crisp-source-header), and it nests the specific
        citations of the source (ul.crisp-citation-list) directly
        beneath that header. Every citation of a source states the
        identifier of its own place in the card beside its page and its
        metadata labels, so a link such as sref4a arrives at the citation
        that it names. The title states the reference identifier of the
        source, so a citation link of the body copy arrives at the card
        that holds the source of the fact. A repository links to its own
        page when the report includes repository pages, and otherwise
        states its name as plain text.
        """
        if bibli.get_citation_count() == 0:
            return None

        section, body = self._crisp_section(
            "sourcerefs",
            "%s %s"
            % (
                self._("Sources"),
                _crisp_citation_count_label(
                    self, bibli.get_citation_count()
                ),
            ),
            "crisp-source-section",
            collapsible=True,
            open_card=bool(
                self.report.options.get("open_sources", False)
            ),
        )
        listing = Html("div", class_="crisp-source-list")
        body += listing

        cindex = 0
        for citation in bibli.get_citation_list():
            cindex += 1
            source = self.r_db.get_source_from_handle(
                citation.get_source_handle()
            )
            card = Html(
                "article",
                class_="crisp-source-card",
                id="sref%d" % cindex,
            )
            listing += card
            citation_ref_list = citation.get_ref_list()
            citations = Html("ul", class_="crisp-citation-list")
            for key, sref in citation_ref_list:
                citations += self._crisp_source_citation_item(
                    cindex, key, sref, conf_strings
                )
            card += self._crisp_source_card_header(source, cindex)
            if citation_ref_list:
                card += citations
        return section

    def _crisp_filter_attrs(self, attrlist):
        """
        Returns the attributes of a record that state a fact of the
        record, so a schema tag of the import states no line of its own
        and no empty section of its own. The DNA pseudonym and DNA note
        attributes belong to the DNA cards and state no line here.
        """
        hidden = {
            _CRISP_DNA_NOTE_ATTR.casefold(),
            _CRISP_DNA_PSEUDONYM_ATTR.casefold(),
        }
        kept = []
        for attr in attrlist or []:
            if not _crisp_visible_attr(attr):
                continue
            attr_type = attr.get_type()
            names = {
                str(attr_type).strip().casefold(),
                (attr_type.xml_str() or "").strip().casefold(),
            }
            if names & hidden:
                continue
            kept.append(attr)
        return kept

    def display_attribute_header(self, toggle=True):
        """
        Returns the section of the attributes of a record together with
        the roster that states them: one card whose band names the
        section, and the roster of the attributes beneath that band. A
        caller that states no toggle receives the band and the roster
        alone, without the card that holds them.
        """
        if not toggle:
            header = Html("h3", self._("Other details"), inline=True)
            attrs = Html(
                "ul",
                class_="crisp-person-roster crisp-attributes",
            )
            return header, attrs

        section, body = self._crisp_section(
            "attributes", self._("Other details")
        )
        roster = Html(
            "ul",
            class_="crisp-person-roster crisp-attributes",
        )
        body += roster
        return section, roster

    def display_attr_list(self, attrlist, attrtable):
        """
        Fills the roster of the attributes of a record with one entry per
        attribute. An entry states the type of the attribute beside its
        value, states one note per note of the attribute beneath that
        line, and closes with the citations of the attribute.
        """
        for attr in self._crisp_filter_attrs(attrlist):
            entry = Html("li")
            entry += Html(
                "span",
                self._(attr.get_type().xml_str()) + ":",
                class_="crisp-relation",
                inline=True,
            )
            value = attr.get_value()
            entry += " " + (html_escape(value) if value else "&nbsp;")

            for note_card in self._crisp_note_cards(
                attr.get_note_list()
            ):
                entry += note_card

            citations = list(attr.get_citation_list())
            cite = self._render_cite(citations)
            if cite is not None:
                entry += cite
            attrtable += entry

    def display_lds_ordinance(self, db_obj_):
        """
        Returns the ordinances of a record as one roster of ordinance
        cards beneath the banner of their own section, or None when the
        record states no ordinance. A card states the type of the
        ordinance and its status on its heading line, and the date, the
        temple, and the place on the line beneath, where the citations
        that support the ordinance also stand. An ordinance that states
        no date, no temple, and no place keeps its citations on a line of
        their own, so no citation is orphaned.
        """
        ordinance_list = db_obj_.get_lds_ord_list()
        if not ordinance_list:
            return None

        section, body = self._crisp_section(
            "LDSOrdinance", self._("LDS Ordinance")
        )
        roster = Html("ul", class_="crisp-event-roster")
        body += roster
        for ordinance in ordinance_list:
            roster += self._crisp_lds_ordinance_card(ordinance)
        return section

    def _crisp_lds_ordinance_card(self, ordinance):
        """
        Returns one ordinance of a record as a card, stating the type and
        the status of the ordinance on its heading line and the date, the
        temple, and the place of the ordinance beneath it.
        """
        card = Html("li", class_="crisp-event-card")
        heading = Html("h4", class_="crisp-event-heading", inline=True)
        heading += Html(
            "span",
            self._(ordinance.type2str()),
            class_="crisp-event-type",
            inline=True,
        )

        status = ordinance.status2str()
        if status and ordinance.get_status() != LdsOrd.STATUS_NONE:
            heading += Html(
                "span",
                " " + html_escape(status),
                class_="crisp-event-role",
                inline=True,
            )

        card += heading
        detail = self._crisp_lds_ordinance_detail(ordinance)
        if detail is not None:
            card += detail
        return card

    def _crisp_lds_ordinance_detail(self, ordinance):
        """
        Returns the line beneath the heading of an ordinance card: the
        date, the temple, and the place of the ordinance, with the
        citation markers that support it. An ordinance that states none
        of them states its citations on a line of their own, so no
        citation is orphaned.
        """
        parts = []
        date_text = self.rlocale.get_date(ordinance.get_date_object())
        if date_text:
            parts.append(
                Html(
                    "span",
                    html_escape(date_text),
                    class_="crisp-event-date",
                    inline=True,
                )
            )
        temple = ordinance.get_temple()
        if temple:
            parts.append(html_escape(temple))
        place_handle = ordinance.get_place_handle()
        if place_handle:
            place = self.r_db.get_place_from_handle(place_handle)
            if place is not None:
                parts.append(self._place_title(place))
        cite = self._render_cite(list(ordinance.get_citation_list()))
        if not parts:
            if cite is None:
                return None
            fallback = Html(
                "span", class_="crisp-event-detail", inline=True
            )
            fallback += cite
            return fallback
        detail = Html("span", class_="crisp-event-detail", inline=True)
        for index, part in enumerate(parts):
            if index:
                detail += ", "
            detail += part
        if cite is not None:
            detail += cite
        return detail

    def _render_family_card(
        self,
        individual,
        family,
        place_lat_long,
        union_index=None,
        portrait=None,
    ):
        """
        Returns a single family card holding the partnership events, the
        partner of the union, the children, and the notes and citations.
        The spouse follows the marriage that leads the events, because a
        union reads from what happened to whom, and a card without a
        marriage event opens on its spouse. A card compiled for a family
        page names both partners of the union, and the blocks of its
        record stand one level beneath the page title. A card compiled
        for a person page names the spouse of the union beneath the event
        that joins them and states its blocks one level beneath the
        section. When a portrait is given, it stands inside the card at
        the right inset above the union header.
        """
        if individual is None:
            banner_level = 3
        elif union_index is not None:
            banner_level = 5
        else:
            banner_level = 4

        card = Html("article", class_="crisp-family-card")
        if portrait is not None:
            card += portrait
        for element in self._crisp_family_card_body(
            individual,
            family,
            place_lat_long,
            banner_level,
            union_index=union_index,
        ):
            card += element
        return card

    def _crisp_family_card_body(
        self,
        individual,
        family,
        place_lat_long,
        banner_level,
        union_index=None,
    ):
        """
        Returns the blocks of a family card: the heading of the union,
        the spouse of the union, the events that join the partners, the
        children, and the notes and citations of the union.
        """
        elements = []
        if individual is None:
            elements.append(self._render_family_unit_header(family))
        elif union_index is not None:
            label = self._("Family %s") % str(union_index)
            fam_url = self._crisp_family_page_url(family)
            if fam_url:
                label = Html("a", label, href=fam_url, inline=True)
            elements.append(Html("h4", label, inline=True))

        lead = None
        spouse_line = None
        include_reference_age = False
        if individual is not None:
            lead = self._partnership_event(family)
            spouse = self._union_spouse(individual, family)
            spouse_line = self._render_union_spouse(spouse, family)
            include_reference_age = True
            if lead is None and spouse_line is not None:
                elements.append(spouse_line)
                spouse_line = None

        events = self._render_family_events(
            family,
            place_lat_long,
            banner_level,
            lead_ref=lead[1] if lead is not None else None,
            spouse_line=spouse_line,
            include_reference_age=include_reference_age,
        )
        if events is not None:
            elements.append(events)

        children = self._render_family_children(
            family, banner_level, focal_person=individual
        )
        if children is not None:
            elements.append(children)

        extras = self._render_family_extras(family, banner_level)
        if extras is not None:
            elements.append(extras)
        return elements

    def _crisp_family_page_url(self, family):
        """
        Returns the relative URL of a standalone family page when the
        report writes that page, or None when no page is available.
        """
        if not self.report.options.get("inc_families", True):
            return None
        handle = family.get_handle()
        record = self.report.obj_dict.get(Family, {}).get(handle)
        if not (
            isinstance(record, tuple) and len(record) >= 1 and record[0]
        ):
            return None
        return self.report.build_url_fname_html(handle, "fam", self.uplink)

    def _union_spouse(self, individual, family):
        """
        Returns the partner of the individual within one union, or None
        when the union names no other partner.
        """
        spouse_handle = self._family_spouse_handle(
            individual.get_handle(), family
        )
        if not spouse_handle:
            return None
        return self.r_db.get_person_from_handle(spouse_handle)

    def _render_union_spouse(self, spouse, family):
        """
        Returns the spouse of the individual within one union as one line
        of the card, or None when the union names no other partner. The
        relationship of the family names the role of the partner.
        """
        if spouse is None:
            return None

        relationship = int(family.get_relationship())
        if relationship == FamilyRelType.MARRIED:
            role = self._("Spouse")
        elif relationship == FamilyRelType.UNMARRIED:
            role = self._("Unmarried")
        elif relationship == FamilyRelType.CIVIL_UNION:
            role = self._("Civil Union")
        elif relationship == FamilyRelType.UNKNOWN:
            role = (
                self._("Spouse")
                if self._partnership_event(family) is not None
                else self._("Unknown")
            )
        elif relationship == FamilyRelType.CUSTOM:
            custom = str(family.get_relationship()).strip()
            if custom.casefold() == "none":
                role = self._("Other parent")
            elif custom and custom.casefold() != "custom":
                role = html_escape(custom)
            else:
                role = self._("Custom")
        else:
            role = (
                self._("Spouse")
                if self._partnership_event(family) is not None
                else self._("Unknown")
            )

        line = Html("p", class_="crisp-union-spouse", inline=True)
        line += Html(
            "span",
            role + ":",
            class_="crisp-participant-role",
            inline=True,
        )
        line += " "
        line += self.new_person_link(
            spouse.get_handle(), uplink=True, person=spouse
        )
        capsule = self._lifespan_capsule(spouse)
        if capsule is not None:
            line += " "
            line += capsule
        return line

    def _partnership_event(self, family):
        """
        Returns the marriage event of a family and its reference, or
        None when the family states no marriage event. The earliest
        marriage leads, so a couple that married twice states its first
        union on the heading of the card.
        """
        lead = None
        for event_ref in family.get_event_ref_list():
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            if int(event.get_type()) != EventType.MARRIAGE:
                continue
            if self._crisp_event_hidden(event):
                continue
            if lead is None:
                lead = (event, event_ref)
                continue
            current = self.sort_by_event_date(event_ref)
            if current < self.sort_by_event_date(lead[1]):
                lead = (event, event_ref)
        return lead

    def _family_spouse_handle(self, person_handle, family):
        """
        Returns the handle of the partner of a person within a family, or
        None when the family carries no other partner.
        """
        father_handle = family.get_father_handle()
        mother_handle = family.get_mother_handle()
        if father_handle == person_handle:
            return mother_handle
        if mother_handle == person_handle:
            return father_handle
        return mother_handle or father_handle

    def _render_family_unit_header(self, family):
        """
        Returns the header of a family page card, naming both partners
        of the union together with their life years and tagging the
        union status.
        """
        header = Html("header", class_="crisp-family-header")
        title = Html("div", class_="crisp-family-title")
        partners = []
        for handle in (
            family.get_father_handle(),
            family.get_mother_handle(),
        ):
            if not handle:
                continue
            person = self.r_db.get_person_from_handle(handle)
            if person is None:
                continue
            partners.append((handle, person))
        if partners:
            for position, (handle, person) in enumerate(partners):
                if position:
                    title += " " + self._("and") + " "
                title += self.new_person_link(
                    handle, uplink=True, person=person
                )
                years = self._format_life_years(person)
                if years:
                    title += Html(
                        "span",
                        years,
                        class_="crisp-family-years",
                        inline=True,
                    )
        else:
            title += self._("Family")
        header += title

        status = self._union_status_label(family)
        if status:
            header += Html(
                "span", status, class_="crisp-union-tag", inline=True
            )
        return header

    def _union_status_label(self, family):
        """
        Returns the union status label of a family, resolved from the
        relationship enumeration together with the presence of a
        marriage event. The relationship type of the record names the
        union as Married, Unmarried, Civil Union, Unknown, or the custom
        text that the record states. An Unknown relationship falls back
        to Married when a visible marriage event exists.
        """
        relationship = int(family.get_relationship())
        if relationship == FamilyRelType.MARRIED:
            return self._("Married")
        if relationship == FamilyRelType.UNMARRIED:
            return self._("Unmarried")
        if relationship == FamilyRelType.CIVIL_UNION:
            return self._("Civil Union")
        if relationship == FamilyRelType.UNKNOWN:
            return (
                self._("Married")
                if self._partnership_event(family) is not None
                else self._("Unknown")
            )
        if relationship == FamilyRelType.CUSTOM:
            custom = str(family.get_relationship()).strip()
            if custom.casefold() == "none":
                return self._("None")
            if custom and custom.casefold() != "custom":
                return html_escape(custom)
            return self._("Custom")
        return (
            self._("Married")
            if self._partnership_event(family) is not None
            else ""
        )

    def _format_life_years(self, person):
        """
        Returns the birth and death years of a person as a parenthetical
        summary such as (1900 - 1970), or an empty string when neither
        year is recorded.
        """
        label = self._crisp_lifespan_plain(person)
        if not label:
            return ""
        return " (%s)" % label

    def _place_title(self, place, event=None):
        """
        Returns the display title of a place, falling back to the primary
        name of the place when the displayer rejects it. An event states
        the name and jurisdiction of its date, while a surface without an
        event states the latest name. Places resolve to their own page
        when place pages are part of the site.
        """
        if event is not None:
            title = self._crisp_event_place_display(place, event)
        else:
            title = self._crisp_place_display(place)
        if not title:
            name = place.get_name()
            title = getattr(name, "value", str(name))
        if not title:
            return "&nbsp;"
        if getattr(self.report, "inc_places", False):
            return self.place_link(place.get_handle(), title, uplink=True)
        return html_escape(title)

    def _render_family_events(
        self,
        family,
        place_lat_long,
        banner_level,
        lead_ref=None,
        spouse_line=None,
        include_reference_age=False,
    ):
        """
        Returns the partnership events of a family as one roster of event
        cards beneath the banner of their own section, or None when the
        family carries no event. The roster reads in the order of the
        dates of the events, exactly as the events section of a profile
        page reads, so a partnership record states one shape on both
        pages. The line of the spouse follows the marriage that leads the
        union, so the union states what happened to whom before the other
        roles of the event reach the reader. The banner stands one level
        beneath the banner of the section that holds the card.
        """
        pairs = []
        for event_ref in family.get_event_ref_list():
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            if self._crisp_event_hidden(event):
                continue
            pairs.append((event, event_ref))
        if not pairs:
            return None

        section = Html("div", class_="crisp-family-events")
        section += Html("h%d" % banner_level, self._("Events"), inline=True)

        roster = Html("ul", class_="crisp-event-roster")
        names = self._family_partner_names(family)
        for event, event_ref in sorted(
            pairs, key=lambda pair: self.sort_by_event_date(pair[1])
        ):
            is_lead = (
                lead_ref is not None and event_ref.ref == lead_ref.ref
            )
            roster += self._render_family_event_card(
                event,
                event_ref,
                place_lat_long,
                names=names,
                level=banner_level,
                show_reference_age=not is_lead,
                after_heading=spouse_line if is_lead else None,
                include_reference_age=(
                    include_reference_age if is_lead else False
                ),
            )
        section += roster
        return section

    def _render_family_event_card(
        self,
        event,
        event_ref,
        place_lat_long,
        names=None,
        level=5,
        show_reference_age=True,
        after_heading=None,
        include_reference_age=False,
    ):
        """
        Returns one partnership event of a family as the event card that
        the events section of a profile page states, so the two sections
        present one record and cannot drift apart. The card states no
        role, because the role of a union in its own event restates the
        card.
        """
        return self._render_event_card(
            event,
            event_ref,
            place_lat_long,
            names=names,
            level=level,
            show_role=False,
            show_reference_age=show_reference_age,
            after_heading=after_heading,
            include_reference_age=include_reference_age,
        )

    def _birth_sort_key(self, child):
        """
        Returns the key that orders the children of a union by birth, so
        the first born leads the roster. A child whose birth is unknown
        stands last, and ties read by name.
        """
        date = _find_birth_date(self.r_db, child)
        value = None
        if date is not None and not date.is_empty():
            value = getattr(date, "sortval", None)
        return (value is None, value or 0, self.get_name(child))

    def _marriage_sort_key(self, family):
        """
        Returns the key that orders the unions of a person by marriage, so
        the first marriage leads the section. The marriage event states the
        date; an earlier event of the union states it where the union
        carries no marriage event; a union with no date stands last.
        """
        marriage = None
        values = []
        for event_ref in family.get_event_ref_list():
            event = self.r_db.get_event_from_handle(event_ref.ref)
            if event is None:
                continue
            date = event.get_date_object()
            if date is None or date.is_empty():
                continue
            values.append(date.sortval)
            if int(event.get_type()) == EventType.MARRIAGE:
                marriage = date.sortval
        if marriage is not None:
            key = marriage
        elif values:
            key = min(values)
        else:
            key = None
        return (key is None, key or 0, family.get_gramps_id())

    def _parent_first_name(self, handle):
        """
        Returns the first name of the person with the stated handle, or
        the empty string when the record is absent or states no first
        name.
        """
        if not handle:
            return ""
        parent = self.r_db.get_person_from_handle(handle)
        if parent is None:
            return ""
        name = parent.get_primary_name()
        if name is None:
            return ""
        living = _crisp_living_display_name(
            name, self.report.options, self._
        )
        if living is not None:
            return living
        return name.get_first_name() or ""

    def _render_family_children(
        self, family, banner_level=4, focal_person=None
    ):
        """
        Returns the children of a family as a roster of name and lifespan
        entries beneath the banner of their own section, in birth order, or
        None when the family carries no children. The banner stands one
        level beneath the banner of the section that holds the card. The
        relation note of a child is read against the focal person when a
        card states one, and a card without a focal person names the
        parent that holds the relation.
        """
        adopted = int(ChildRefType.ADOPTED)
        foster = int(ChildRefType.FOSTER)
        stepchild = int(ChildRefType.STEPCHILD)
        focal_handle = None
        if focal_person is not None:
            focal_handle = focal_person.get_handle()
        father_handle = family.get_father_handle()
        mother_handle = family.get_mother_handle()
        children = []
        for child_ref in family.get_child_ref_list():
            frel = int(child_ref.get_father_relation())
            mrel = int(child_ref.get_mother_relation())
            if stepchild in (frel, mrel):
                continue
            child = self.r_db.get_person_from_handle(child_ref.ref)
            if child is None:
                continue
            if focal_handle is not None:
                rel = None
                if focal_handle == father_handle:
                    rel = frel
                elif focal_handle == mother_handle:
                    rel = mrel
                if rel == adopted:
                    relation_note = "(" + self._("adopted") + ")"
                elif rel == foster:
                    relation_note = "(" + self._("foster") + ")"
                else:
                    relation_note = ""
            elif frel == adopted and mrel == adopted:
                relation_note = "(" + self._("adopted") + ")"
            elif frel == foster and mrel == foster:
                relation_note = "(" + self._("foster") + ")"
            elif frel in (adopted, foster):
                fname = self._parent_first_name(father_handle)
                if frel == adopted:
                    label = self._("adopted")
                else:
                    label = self._("foster")
                if fname:
                    if frel == adopted:
                        label = self._("adopted by %s") % fname
                    else:
                        label = self._("foster child of %s") % fname
                relation_note = "(" + label + ")"
            elif mrel in (adopted, foster):
                mname = self._parent_first_name(mother_handle)
                if mrel == adopted:
                    label = self._("adopted")
                else:
                    label = self._("foster")
                if mname:
                    if mrel == adopted:
                        label = self._("adopted by %s") % mname
                    else:
                        label = self._("foster child of %s") % mname
                relation_note = "(" + label + ")"
            else:
                relation_note = ""
            children.append((child, relation_note))
        if not children:
            return None

        children.sort(key=lambda item: self._birth_sort_key(item[0]))
        entries = []
        for child, relation_note in children:
            entries.append(
                self._render_family_child_entry(child, relation_note)
            )

        section = Html("div", class_="crisp-family-children")
        section += Html("h%d" % banner_level, self._("Children"), inline=True)

        roster = Html("ul", class_="crisp-person-roster")
        for entry in entries:
            roster += entry
        section += roster
        return section

    def _render_family_child_entry(self, child, relation_note=""):
        """
        Returns one entry of the children roster, holding the child link
        and the lifespan capsule of the child. The capsule stands one space
        beyond the name that it follows, and a relation note follows the
        capsule the same way.
        """
        entry = Html("li", inline=True)
        entry += self.new_person_link(
            child.get_handle(), uplink=True, person=child
        )
        capsule = self._lifespan_capsule(child)
        if capsule is not None:
            entry += " "
            entry += capsule
        if relation_note:
            entry += " "
            entry += Html(
                "span",
                html_escape(relation_note),
                class_="crisp-lifespan",
                inline=True,
            )
        return entry

    def _render_family_extras(self, family, level=4):
        """
        Returns the notes of the family and its citations as blocks of the
        card, or None when the family carries neither. The notes state one
        heading of their own, one level beneath the heading of the block
        that holds them, and every note states its label beneath it. The
        citations of the family stand beside the label of their count, in
        the same capsule that the citations of a record carry.
        """
        blocks = []

        notes = []
        if self.report.options.get("notes", True):
            for note_handle in family.get_note_list():
                note = self.r_db.get_note_from_handle(note_handle)
                if note is not None:
                    notes.append(note)

        if notes:
            block = Html("div", class_="crisp-family-notes")
            block += Html(
                "h%d" % level, self._("Notes"), inline=True
            )
            total = len(notes)
            for index, note in enumerate(notes, start=1):
                note_block = Html("article", class_="crisp-note")
                note_block += Html(
                    "h%d" % min(level + 1, 6),
                    self._note_label(index, total, note, "Family Note"),
                    inline=True,
                )
                note_block += self.get_note_format(note, True)
                block += note_block
            blocks.append(block)

        cite = None
        citation_handles = list(family.get_citation_list())
        if self.report.options.get("inc_sources", True):
            cite = self._render_cite(citation_handles)
        if cite is not None:
            footer = Html("p", class_="crisp-family-citations")
            footer += Html(
                "span",
                _crisp_source_label(
                    self, len(_crisp_citation_ids(self, citation_handles))
                ),
                class_="crisp-marker-label",
                inline=True,
            )
            footer += cite
            blocks.append(footer)

        if not blocks:
            return None

        extras = Html("div", class_="crisp-family-extras")
        for block in blocks:
            extras += block
        return extras

    def _crisp_filter_gallery_media(self, photolist):
        """
        Returns the public media of a gallery as tuples of the media
        handle, the media record, and the gallery reference that states
        the item. A duplicate handle, a missing record, and a private
        record under a private-excluding report state no tuple.
        """
        valid_media = []
        seen_handles = set()
        incl_private = self.report.options.get("incl_private", False)
        for item in photolist:
            if hasattr(item, "ref"):
                m_handle = item.ref
            elif isinstance(item, str):
                m_handle = item
            else:
                continue
            if m_handle in seen_handles:
                continue
            m_obj = self.r_db.get_media_from_handle(m_handle)
            if not m_obj:
                continue
            if getattr(m_obj, "private", False) and not incl_private:
                continue
            seen_handles.add(m_handle)
            ref = item if hasattr(item, "get_attribute_list") else None
            valid_media.append((m_handle, m_obj, ref))
        return valid_media

    def _crisp_gallery_media_state(self, m_obj):
        """
        Returns the description, path, MIME type, resolved full path,
        remote state, and existence state of one gallery media record.
        """
        desc = m_obj.get_description() or self._("Document")
        raw_path = m_obj.get_path() or ""
        mime = (m_obj.get_mime_type() or "").strip()
        is_remote = raw_path.startswith(("http://", "https://"))
        if is_remote:
            full_path = raw_path
        else:
            full_path = media_path_full(self.r_db, raw_path)
        target_exists = is_remote or bool(
            full_path and os.path.isfile(full_path)
        )
        return (
            desc,
            raw_path,
            mime,
            full_path,
            is_remote,
            target_exists,
        )

    def _crisp_gallery_text_content(self, full_path, raw_path, mime):
        """
        Returns the kind of a local document of a gallery and the text
        of a text document, so the viewer reads the document in place.
        A PDF states the pdf kind, and any other document keeps the
        document kind.
        """
        lowered = mime.lower()
        if lowered.startswith("text/") or raw_path.lower().endswith(
            ".txt"
        ):
            text_content = ""
            try:
                with open(
                    full_path,
                    "r",
                    encoding="utf-8",
                    errors="replace",
                ) as text_file:
                    text_content = text_file.read(65536)
            except OSError:
                text_content = ""
            if text_content:
                return "text", text_content
            return "document", ""
        if lowered == "application/pdf" or raw_path.lower().endswith(
            ".pdf"
        ):
            return "pdf", ""
        return "document", ""

    def _crisp_gallery_file_url(
        self, target_exists, is_remote, raw_path, copied_path
    ):
        """
        Returns the URL of the gallery file of an item, or an empty
        string when the report publishes no file for the item.
        """
        if not target_exists:
            return ""
        if is_remote:
            return raw_path
        if copied_path:
            return self.report.build_url_fname(
                copied_path, None, self.uplink, image=True
            )
        return ""

    def _crisp_gallery_page_url(self, m_handle):
        """
        Returns the URL of the detail page of a gallery item, or an
        empty string when the report states no detail page.
        """
        if self.report.options.get("gallery", True) and not (
            self.report.options.get("create_thumbs_only", False)
        ):
            return self.report.build_url_fname_html(
                m_handle, "img", self.uplink
            )
        return ""

    def _crisp_gallery_item_urls(
        self,
        m_handle,
        m_obj,
        target_exists,
        is_remote,
        raw_path,
        copied_path,
    ):
        """
        Returns the file URL, the detail page URL, and the thumbnail
        URL of one gallery item.
        """
        url_file = self._crisp_gallery_file_url(
            target_exists, is_remote, raw_path, copied_path
        )
        url_page = self._crisp_gallery_page_url(m_handle)
        url_thumb = self._crisp_thumbnail_url(
            m_handle, m_obj, uplink=self.uplink
        )
        return url_file, url_page, url_thumb

    def _crisp_gallery_thumb_card(
        self,
        slide_no,
        m_handle,
        m_obj,
        media_ref,
        desc,
        mime,
        raw_path,
        url_thumb,
        fname,
    ):
        """
        Returns the thumbnail button of one gallery item for the strip.
        """
        card = Html(
            "div",
            class_="crisp-media-card",
            **{"data-crisp-handle": m_handle},
        )
        thumb_cls = "crisp-media-thumb"
        if self._crisp_media_frameless(m_obj, media_ref):
            thumb_cls += " crisp-media-frameless"
        thumb_img = Html(
            "img",
            src=url_thumb,
            alt=html_escape(desc),
            class_=thumb_cls,
        )
        fmt = _crisp_media_format_label(mime, raw_path)
        base_title = (m_obj.get_description() or "").strip() or fname
        title_text = base_title
        if base_title and fmt:
            title_text = "%s (%s)" % (base_title, fmt)
        if title_text:
            thumb_img.attr += ' title = "%s"' % html_escape(title_text)
        thumb_btn = Html(
            "button",
            type="button",
            class_="crisp-media-thumb-btn",
            onclick=(
                "openCrispModal(); currentCrispSlide(%d);" % slide_no
            ),
        )
        thumb_btn += thumb_img
        card += thumb_btn
        return card

    def _crisp_gallery_item_payload(
        self, slide_no, m_handle, m_obj, media_ref
    ):
        """
        Returns the thumbnail button and the viewer slide of one
        gallery item.
        """
        (
            desc,
            raw_path,
            mime,
            full_path,
            is_remote,
            target_exists,
        ) = self._crisp_gallery_media_state(m_obj)
        kind = _crisp_media_kind(mime, raw_path, target_exists)
        text_content = ""
        if kind == "document" and target_exists and not is_remote:
            kind, text_content = self._crisp_gallery_text_content(
                full_path, raw_path, mime
            )
        copied_path = None
        if (
            target_exists
            and not is_remote
            and getattr(self, "create_media", True)
        ):
            copied_path = self._crisp_copy_media_file(m_handle, m_obj)
        url_file, url_page, url_thumb = self._crisp_gallery_item_urls(
            m_handle,
            m_obj,
            target_exists,
            is_remote,
            raw_path,
            copied_path,
        )
        fname = ""
        if raw_path:
            fname = os.path.basename(raw_path.replace("\\", "/"))
        card = self._crisp_gallery_thumb_card(
            slide_no,
            m_handle,
            m_obj,
            media_ref,
            desc,
            mime,
            raw_path,
            url_thumb,
            fname,
        )
        slide = {
            "kind": kind,
            "url": url_file,
            "pageUrl": url_page,
            "filename": fname or desc,
            "desc": desc,
            "caption": m_obj.get_description() or "",
            "mime": mime,
            "handle": m_handle,
        }
        if kind == "text":
            slide["text"] = text_content
        return card, slide

    def disp_add_img_as_gallery(self, photolist, object_):
        """
        Returns the media gallery of an object as a strip of
        de-duplicated thumbnails together with the document viewer
        overlay and its download control. The strip rests behind a
        disclosure bar that states the count of its thumbnails, and a
        report that states the gallery open states the strip alone on
        the card, without a bar. The gallery of an individual also holds
        the media of every person event, of every family event, and of
        every family of the individual.
        """
        photolist = self._gallery_media_refs(photolist, object_)
        if not photolist:
            return None

        valid_media = self._crisp_filter_gallery_media(photolist)
        total_items = len(valid_media)
        if total_items == 0:
            return None

        outer_div, body = self._crisp_section(
            "indivgallery",
            "%s (%d)" % (self._("Media"), total_items),
            collapsible=True,
            open_card=bool(self.report.options.get("open_media", False)),
        )

        # Thumbnail strip
        thumb_container = Html("div", class_="crisp-media-strip")
        body += thumb_container

        slides_payload = []

        for idx, (m_handle, m_obj, media_ref) in enumerate(valid_media):
            card, slide = self._crisp_gallery_item_payload(
                idx + 1, m_handle, m_obj, media_ref
            )
            thumb_container += card
            slides_payload.append(slide)

        # Viewer overlay
        modal = Html(
            "div",
            id="CrispMediaModal",
            class_="crisp-media-modal",
            role="dialog",
            **{
                "aria-modal": "true",
                "aria-label": self._("Media viewer"),
            },
        )

        # Top control bar
        top_bar = Html("div", class_="crisp-media-bar")
        pager_left = Html("div", class_="crisp-media-pager")
        prev_btn = Html(
            "button",
            type="button",
            onclick="crispPrevSlide()",
            class_="crisp-media-button crisp-media-nav crisp-media-prev",
            **{"aria-label": self._("Previous")},
        )
        prev_btn += "‹"
        counter_el = Html(
            "span", id="crispCounter", class_="crisp-media-count"
        )
        counter_el += f"1 / {total_items}"
        next_btn = Html(
            "button",
            type="button",
            onclick="crispNextSlide()",
            class_="crisp-media-button crisp-media-nav crisp-media-next",
            **{"aria-label": self._("Next")},
        )
        next_btn += "›"
        pager_left += (prev_btn, counter_el, next_btn)
        top_bar += pager_left

        controls_right = Html("div", class_="crisp-media-controls")

        btn_zoom_out = Html(
            "button",
            id="crispZoomOutBtn",
            type="button",
            onclick="crispZoomOut()",
            class_="crisp-media-button",
            **{"aria-label": self._("Zoom Out")},
        )
        btn_zoom_out += "−"
        btn_zoom_reset = Html(
            "button",
            id="crispZoomResetBtn",
            type="button",
            onclick="crispZoomReset()",
            class_="crisp-media-button",
            **{"aria-label": self._("Reset Zoom")},
        )
        btn_zoom_reset += "100%"
        btn_zoom_in = Html(
            "button",
            id="crispZoomInBtn",
            type="button",
            onclick="crispZoomIn()",
            class_="crisp-media-button",
            **{"aria-label": self._("Zoom In")},
        )
        btn_zoom_in += "+"
        btn_dl = Html(
            "button",
            id="crispDownloadBtn",
            type="button",
            onclick="crispDownloadCurrent()",
            class_="crisp-media-button",
            **{"aria-label": self._("Download media file")},
        )
        btn_dl += "↓"
        btn_close = Html(
            "button",
            id="crispCloseBtn",
            type="button",
            onclick="closeCrispModal()",
            class_="crisp-media-button crisp-media-close",
            **{"aria-label": self._("Close")},
        )
        btn_close += "×"

        # Detail page and direct file links share the top control bar
        direct_link = Html(
            "a",
            self._("Open file"),
            id="crispDirectLink",
            class_="crisp-media-button crisp-media-hidden",
            href="#",
            target="_blank",
            rel="noopener noreferrer",
        )
        page_link = Html(
            "a",
            self._("Details"),
            id="crispPageLink",
            class_="crisp-media-button crisp-media-hidden",
            href="#",
        )

        controls_right += (
            btn_zoom_out,
            btn_zoom_reset,
            btn_zoom_in,
            btn_dl,
            direct_link,
            page_link,
            btn_close,
        )
        top_bar += controls_right
        modal += top_bar

        # Center viewport area
        center_area = Html(
            "div", id="crispCenterArea", class_="crisp-media-viewport"
        )

        # Image container with drag panning
        img_wrap = Html(
            "div", id="crispImgWrap", class_="crisp-media-image-wrap"
        )
        main_img = Html(
            "img",
            id="crispMainImg",
            src=_CRISP_BLANK_IMG,
            alt="",
            class_="crisp-media-image",
        )
        img_wrap += main_img
        center_area += img_wrap

        # Media container of a video, an audio file, or a notice
        media_panel = Html(
            "div",
            id="crispMediaPanel",
            class_="crisp-media-panel crisp-media-hidden",
        )
        main_video = Html(
            "video",
            id="crispMainVideo",
            class_="crisp-media-video crisp-media-hidden",
            controls="controls",
            preload="none",
        )
        main_audio = Html(
            "audio",
            id="crispMainAudio",
            class_="crisp-media-audio crisp-media-hidden",
            controls="controls",
            preload="none",
        )
        main_text = Html(
            "pre",
            id="crispMainText",
            class_="crisp-media-text crisp-media-hidden",
        )
        main_pdf = Html(
            "iframe",
            id="crispMainPdf",
            class_="crisp-media-pdf crisp-media-hidden",
            title=self._("PDF preview"),
            **{"aria-label": self._("PDF preview")},
        )
        media_notice = Html(
            "div",
            id="crispMediaNotice",
            class_="crisp-media-notice crisp-media-hidden",
        )
        notice_title = Html(
            "p", id="crispNoticeTitle", class_="crisp-media-notice-title"
        )
        notice_text = Html(
            "p", id="crispNoticeText", class_="crisp-media-notice-text"
        )
        media_notice += (notice_title, notice_text)
        media_panel += (
            main_video,
            main_audio,
            main_text,
            main_pdf,
            media_notice,
        )
        center_area += media_panel

        modal += center_area

        # Bottom caption bar
        bottom_bar = Html(
            "div", id="crispCaption", class_="crisp-media-caption"
        )
        modal += bottom_bar

        # Polite live region announcing the slide counter and caption
        live_region = Html(
            "div",
            id="crispLiveRegion",
            class_="crisp-media-live",
            **{
                "aria-live": "polite",
                "aria-atomic": "true",
            },
        )
        modal += live_region
        outer_div += modal

        # Viewer script
        script = Html("script")
        slides_json = _crisp_json_for_script(slides_payload)
        unavailable_json = _crisp_json_for_script(
            self._("Preview is unavailable in the viewer.")
        )
        missing_json = _crisp_json_for_script(
            self._("The file has been moved or deleted.")
        )
        blank_json = _crisp_json_for_script(_CRISP_BLANK_IMG)
        ext_tab_json = _crisp_json_for_script(
            bool(self.report.options.get("ext_links_new_tab", False))
        )

        script += (
            f"""
        var crispSlides = {slides_json};
        var crispExtNewTab = {ext_tab_json};
        var crispUnavailableText = {unavailable_json};
        var crispMissingText = {missing_json};
        var crispIndex = 0;
        var crispZoom = 1.0;
        var crispPanX = 0;
        var crispPanY = 0;
        var crispIsDragging = false;
        var crispStartX = 0;
        var crispStartY = 0;
        var crispOpener = null;
        var crispInertNodes = [];

        function crispSetPageInert(makeInert) {{
            if (makeInert) {{
                crispInertNodes = [];
                var children = document.body.children;
                for (var i = 0; i < children.length; i++) {{
                    var child = children[i];
                    if (
                        child.id !== "CrispMediaModal"
                        && child.tagName !== "SCRIPT"
                        && !child.hasAttribute("inert")
                    ) {{
                        child.setAttribute("inert", "");
                        crispInertNodes.push(child);
                    }}
                }}
            }} else {{
                for (var j = 0; j < crispInertNodes.length; j++) {{
                    crispInertNodes[j].removeAttribute("inert");
                }}
                crispInertNodes = [];
            }}
        }}

        function crispGetFocusable() {{
            var m = document.getElementById("CrispMediaModal");
            if (!m) return [];
            var sel = "button:not([disabled]), a[href], "
                + "video[controls], audio[controls], iframe, "
                + "[tabindex]:not([tabindex='-1'])";
            var nodes = m.querySelectorAll(sel);
            var focusable = [];
            for (var i = 0; i < nodes.length; i++) {{
                var n = nodes[i];
                if (n.getClientRects().length > 0) {{
                    focusable.push(n);
                }}
            }}
            return focusable;
        }}

        function openCrispModal() {{
            var m = document.getElementById("CrispMediaModal");
            if (!m) return;
            crispOpener = document.activeElement;
            if (m.parentNode !== document.body) {{
                document.body.appendChild(m);
            }}
            crispSetPageInert(true);
            m.classList.add("crisp-media-open");
            document.addEventListener("keydown", crispKeyHandler);
            var closeBtn = document.getElementById("crispCloseBtn");
            if (closeBtn) {{
                closeBtn.focus();
                setTimeout(function() {{
                    if (document.activeElement !== closeBtn) {{
                        closeBtn.focus();
                    }}
                }}, 0);
            }}
        }}

        function closeCrispModal() {{
            var m = document.getElementById("CrispMediaModal");
            if (m) {{ m.classList.remove("crisp-media-open"); }}
            document.removeEventListener("keydown", crispKeyHandler);
            crispSetPageInert(false);
            crispResetMedia();
            crispZoomReset();
            if (crispOpener && typeof crispOpener.focus === "function") {{
                crispOpener.focus();
            }}
            crispOpener = null;
        }}

        function currentCrispSlide(idx) {{
            crispIndex = idx - 1;
            crispShowSlide();
        }}

        function crispNextSlide() {{
            if (crispSlides.length <= 1) return;
            crispIndex = (crispIndex + 1) % crispSlides.length;
            crispShowSlide();
        }}

        function crispPrevSlide() {{
            if (crispSlides.length <= 1) return;
            crispIndex = (crispIndex - 1 + crispSlides.length) % """
            f"""crispSlides.length;
            crispShowSlide();
        }}

        function crispResetMedia() {{
            var video = document.getElementById("crispMainVideo");
            if (video) {{
                video.pause();
                video.removeAttribute("src");
                video.load();
            }}
            var audio = document.getElementById("crispMainAudio");
            if (audio) {{
                audio.pause();
                audio.removeAttribute("src");
                audio.load();
            }}
            var img = document.getElementById("crispMainImg");
            if (img) {{
                img.src = {blank_json};
            }}
            var pdf = document.getElementById("crispMainPdf");
            if (pdf) {{
                pdf.removeAttribute("src");
            }}
            var txt = document.getElementById("crispMainText");
            if (txt) {{ txt.innerText = ""; }}
            var live = document.getElementById("crispLiveRegion");
            if (live) {{ live.innerText = ""; }}
            var direct = document.getElementById("crispDirectLink");
            if (direct) {{
                direct.href = "#";
                direct.classList.add("crisp-media-hidden");
            }}
            var page = document.getElementById("crispPageLink");
            if (page) {{
                page.href = "#";
                page.classList.add("crisp-media-hidden");
            }}
        }}

        function crispHideMedia() {{
            var ids = ["crispImgWrap", "crispMediaPanel", "crispMainVideo",
                "crispMainAudio", "crispMainText", "crispMainPdf",
                "crispMediaNotice"];
            for (var i = 0; i < ids.length; i++) {{
                var node = document.getElementById(ids[i]);
                if (node) {{ node.classList.add("crisp-media-hidden"); }}
            }}
        }}

        function crispShowPanel() {{
            var panel = document.getElementById("crispMediaPanel");
            if (panel) {{ panel.classList.remove("crisp-media-hidden"); }}
        }}

        function crispShowNotice(item, text) {{
            crispShowPanel();
            var notice = document.getElementById("crispMediaNotice");
            if (notice) {{ notice.classList.remove("crisp-media-hidden"); }}
            var title = document.getElementById("crispNoticeTitle");
            if (title) {{
                var name = item.filename || item.desc || "";
                title.textContent = "";
                var parts = name.split("_");
                for (var i = 0; i < parts.length; i++) {{
                    if (i > 0) {{
                        title.appendChild(
                            document.createTextNode("_")
                        );
                        title.appendChild(
                            document.createElement("wbr")
                        );
                    }}
                    if (parts[i]) {{
                        title.appendChild(
                            document.createTextNode(parts[i])
                        );
                    }}
                }}
            }}
            var body = document.getElementById("crispNoticeText");
            if (body) {{ body.innerText = text; }}
        }}

        function crispShowLinks(item) {{
            var direct = document.getElementById("crispDirectLink");
            var page = document.getElementById("crispPageLink");
            var isImage = item.kind === "image";
            var isDoc = !isImage
                && item.kind !== "video"
                && item.kind !== "audio"
                && item.kind !== "missing"
                && Boolean(item.url);
            if (page) {{
                if (item.pageUrl) {{
                    page.href = item.pageUrl;
                    page.classList.remove("crisp-media-hidden");
                }} else {{
                    page.href = "#";
                    page.classList.add("crisp-media-hidden");
                }}
            }}
            if (direct) {{
                if (isDoc) {{
                    direct.href = item.url;
                    if (/^https?:\\/\\//i.test(item.url)) {{
                        if (crispExtNewTab) {{
                            direct.target = "_blank";
                            direct.rel = "noopener noreferrer";
                        }} else {{
                            direct.removeAttribute("target");
                            direct.removeAttribute("rel");
                        }}
                    }} else {{
                        direct.target = "_blank";
                        direct.rel = "noopener noreferrer";
                    }}
                    direct.classList.remove("crisp-media-hidden");
                }} else {{
                    direct.href = "#";
                    direct.classList.add("crisp-media-hidden");
                }}
            }}
        }}

        function crispSlideKind() {{
            var item = crispSlides[crispIndex];
            return item ? item.kind : "";
        }}

        function crispShowSlide() {{
            var item = crispSlides[crispIndex];
            if (!item) return;
            crispResetMedia();
            crispZoomReset();
            crispHideMedia();
            var img = document.getElementById("crispMainImg");
            var imgWrap = document.getElementById("crispImgWrap");
            var video = document.getElementById("crispMainVideo");
            var audio = document.getElementById("crispMainAudio");
            var dl = document.getElementById("crispDownloadBtn");
            var zoomOut = document.getElementById("crispZoomOutBtn");
            var zoomReset = document.getElementById("crispZoomResetBtn");
            var zoomIn = document.getElementById("crispZoomInBtn");
            var cap = document.getElementById("crispCaption");
            var cnt = document.getElementById("crispCounter");
            var isImage = item.kind === "image";
            var prevBtn = document.querySelector(
                "#CrispMediaModal .crisp-media-prev"
            );
            var nextBtn = document.querySelector(
                "#CrispMediaModal .crisp-media-next"
            );
            var hasMultiple = crispSlides.length > 1;
            if (prevBtn) {{
                prevBtn.classList.toggle("crisp-media-hidden", !hasMultiple);
            }}
            if (nextBtn) {{
                nextBtn.classList.toggle("crisp-media-hidden", !hasMultiple);
            }}
            if (cnt) {{
                cnt.classList.toggle("crisp-media-hidden", !hasMultiple);
            }}

            if (zoomOut) {{
                zoomOut.classList.toggle("crisp-media-hidden", !isImage);
            }}
            if (zoomReset) {{
                zoomReset.classList.toggle("crisp-media-hidden", !isImage);
            }}
            if (zoomIn) {{
                zoomIn.classList.toggle("crisp-media-hidden", !isImage);
            }}
            if (dl) {{
                var showDownload = item.kind !== "missing" && item.url;
                dl.classList.toggle("crisp-media-hidden", !showDownload);
            }}
            crispShowLinks(item);

            if (isImage) {{
                if (imgWrap) {{
                    imgWrap.classList.remove("crisp-media-hidden");
                }}
                if (img) {{
                    img.onerror = function() {{
                        if (crispSlides[crispIndex] !== item) return;
                        if (imgWrap) {{
                            imgWrap.classList.add("crisp-media-hidden");
                        }}
                        crispShowNotice(item, crispUnavailableText);
                    }};
                    img.src = item.url;
                    img.alt = item.desc;
                }}
            }} else if (item.kind === "video") {{
                crispShowPanel();
                if (video) {{
                    video.src = item.url;
                    video.classList.remove("crisp-media-hidden");
                }}
            }} else if (item.kind === "audio") {{
                crispShowPanel();
                if (audio) {{
                    audio.src = item.url;
                    audio.classList.remove("crisp-media-hidden");
                }}
            }} else if (item.kind === "text") {{
                crispShowPanel();
                var txt = document.getElementById("crispMainText");
                if (txt) {{
                    txt.innerText = item.text || "";
                    txt.classList.remove("crisp-media-hidden");
                }}
            }} else if (item.kind === "pdf") {{
                crispShowPanel();
                var pdf = document.getElementById("crispMainPdf");
                if (pdf) {{
                    pdf.src = item.url;
                    pdf.classList.remove("crisp-media-hidden");
                }}
            }} else if (item.kind === "missing") {{
                crispShowNotice(item, crispMissingText);
            }} else {{
                crispShowNotice(item, crispUnavailableText);
            }}

            if (cap) {{
                if (item.caption) {{
                    cap.innerText = item.caption;
                    cap.classList.remove("crisp-media-hidden");
                }} else {{
                    cap.classList.add("crisp-media-hidden");
                }}
            }}
            if (cnt) {{
                cnt.innerText = (crispIndex + 1) + " / "
                    + crispSlides.length;
            }}
            var live = document.getElementById("crispLiveRegion");
            if (live) {{
                var msg = "";
                if (hasMultiple) {{
                    msg = (crispIndex + 1) + " / " + crispSlides.length;
                    if (item.caption) {{
                        msg += ". " + item.caption;
                    }}
                }} else if (item.caption) {{
                    msg = item.caption;
                }} else if (item.desc) {{
                    msg = item.desc;
                }}
                live.innerText = msg;
            }}
        }}

        function crispDownloadCurrent() {{
            var item = crispSlides[crispIndex];
            if (!item || item.kind === "missing" || !item.url) return;
            var a = document.createElement("a");
            a.href = item.url;
            a.download = item.desc || "document";
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        }}

        function crispApplyTransform() {{
            var img = document.getElementById("crispMainImg");
            if (img) {{
                img.style.transform = "translate(" + crispPanX + "px, "
                    + crispPanY + "px) scale(" + crispZoom + ")";
            }}
        }}

        function crispZoomIn() {{
            crispZoom = Math.min(crispZoom + 0.35, 4.0);
            crispApplyTransform();
        }}

        function crispZoomOut() {{
            crispZoom = Math.max(crispZoom - 0.35, 0.5);
            if (crispZoom <= 1.0) {{ crispPanX = 0; crispPanY = 0; }}
            crispApplyTransform();
        }}

        function crispZoomReset() {{
            crispZoom = 1.0;
            crispPanX = 0;
            crispPanY = 0;
            crispApplyTransform();
        }}

        function crispKeyHandler(e) {{
            if (e.key === "Escape") {{
                e.preventDefault();
                closeCrispModal();
            }} else if (e.key === "Tab") {{
                var m = document.getElementById("CrispMediaModal");
                var focusable = crispGetFocusable();
                if (focusable.length === 0) {{
                    e.preventDefault();
                    return;
                }}
                var first = focusable[0];
                var last = focusable[focusable.length - 1];
                var active = document.activeElement;
                var hasValidFocus = active
                    && m.contains(active)
                    && active.getClientRects().length > 0;
                if (e.shiftKey) {{
                    if (!hasValidFocus || active === first) {{
                        e.preventDefault();
                        last.focus();
                    }}
                }} else {{
                    if (!hasValidFocus || active === last) {{
                        e.preventDefault();
                        first.focus();
                    }}
                }}
            }} else if (e.key === "ArrowRight" || e.key === "PageDown") {{
                e.preventDefault();
                if (crispSlides.length <= 1) return;
                crispNextSlide();
            }} else if (e.key === "ArrowLeft" || e.key === "PageUp") {{
                e.preventDefault();
                if (crispSlides.length <= 1) return;
                crispPrevSlide();
            }} else if (e.key === "+" || e.key === "=") {{
                if (crispSlideKind() !== "image") return;
                e.preventDefault();
                crispZoomIn();
            }} else if (e.key === "-" || e.key === "_") {{
                if (crispSlideKind() !== "image") return;
                e.preventDefault();
                crispZoomOut();
            }} else if (e.key === "0" || e.key === "Home") {{
                if (crispSlideKind() !== "image") return;
                e.preventDefault();
                crispZoomReset();
            }} else if (e.key === "d" || e.key === "D") {{
                var keyed = crispSlides[crispIndex];
                if (!keyed || keyed.kind === "missing" || !keyed.url) return;
                e.preventDefault();
                crispDownloadCurrent();
            }}
        }}

        document.addEventListener("DOMContentLoaded", function() {{
            var snap = document.querySelector(".snapshot .thumbnail a");
            if (snap) {{
                snap.addEventListener("click", function(ev) {{
                    var handle = snap.getAttribute("data-crisp-handle");
                    var target = 0;
                    if (
                        handle
                        && typeof crispSlides !== "undefined"
                    ) {{
                        for (var i = 0; i < crispSlides.length; i++) {{
                            if (crispSlides[i].handle === handle) {{
                                target = i + 1;
                                break;
                            }}
                        }}
                    }}
                    if (target > 0) {{
                        ev.preventDefault();
                        openCrispModal();
                        currentCrispSlide(target);
                    }}
                }});
            }}

            var modalEl = document.getElementById("CrispMediaModal");
            if (modalEl) {{
                var crispBackdropDown = false;
                var crispDownX = 0;
                var crispDownY = 0;
                var crispBackdropMoved = false;
                var crispHadDrag = false;

                var crispIsBackdropTarget = function(target) {{
                    if (!target) return false;
                    var ids = [
                        "CrispMediaModal",
                        "crispCenterArea",
                        "crispImgWrap",
                        "crispMediaPanel"
                    ];
                    for (var b = 0; b < ids.length; b++) {{
                        if (target.id === ids[b]) return true;
                    }}
                    return false;
                }};

                modalEl.addEventListener("pointerdown", function(e) {{
                    if (e.pointerType === "mouse" && e.button !== 0) {{
                        return;
                    }}
                    crispBackdropDown = crispIsBackdropTarget(e.target);
                    crispDownX = e.clientX;
                    crispDownY = e.clientY;
                    crispBackdropMoved = false;
                    crispHadDrag = Boolean(crispIsDragging);
                }});

                window.addEventListener("pointermove", function(e) {{
                    if (crispIsDragging) {{
                        crispHadDrag = true;
                    }}
                    if (
                        crispBackdropDown
                        && (
                            Math.abs(e.clientX - crispDownX) > 6
                            || Math.abs(e.clientY - crispDownY) > 6
                        )
                    ) {{
                        crispBackdropMoved = true;
                    }}
                }});

                window.addEventListener("pointerup", function(e) {{
                    var sel = window.getSelection
                        ? window.getSelection().toString() : "";
                    if (
                        crispBackdropDown
                        && modalEl.classList.contains("crisp-media-open")
                        && crispIsBackdropTarget(e.target)
                        && !crispBackdropMoved
                        && !crispHadDrag
                        && !crispIsDragging
                        && !sel
                    ) {{
                        closeCrispModal();
                    }}
                    crispBackdropDown = false;
                    crispBackdropMoved = false;
                    crispHadDrag = false;
                }});

                window.addEventListener("pointercancel", function() {{
                    crispBackdropDown = false;
                    crispBackdropMoved = false;
                    crispHadDrag = false;
                }});
            }}

            var wrap = document.getElementById("crispImgWrap");
            if (wrap) {{
                wrap.addEventListener("mousedown", function(e) {{
                    if (crispZoom > 1.0) {{
                        crispIsDragging = true;
                        crispStartX = e.clientX - crispPanX;
                        crispStartY = e.clientY - crispPanY;
                        wrap.style.cursor = "grabbing";
                    }}
                }});
                window.addEventListener("mousemove", function(e) {{
                    if (crispIsDragging) {{
                        crispHadDrag = true;
                        crispPanX = e.clientX - crispStartX;
                        crispPanY = e.clientY - crispStartY;
                        crispApplyTransform();
                    }}
                }});
                window.addEventListener("mouseup", function() {{
                    crispIsDragging = false;
                    if (wrap) {{
                        wrap.style.cursor = crispZoom > 1.0
                            ? "grab" : "default";
                    }}
                }});
                wrap.addEventListener("touchstart", function(e) {{
                    if (e.touches.length === 1 && crispZoom > 1.0) {{
                        crispIsDragging = true;
                        crispStartX = e.touches[0].clientX - crispPanX;
                        crispStartY = e.touches[0].clientY - crispPanY;
                    }} else {{
                        crispIsDragging = false;
                    }}
                }}, {{ passive: true }});
                wrap.addEventListener("touchmove", function(e) {{
                    if (crispIsDragging && e.touches.length === 1) {{
                        e.preventDefault();
                        crispHadDrag = true;
                        crispPanX = e.touches[0].clientX - crispStartX;
                        crispPanY = e.touches[0].clientY - crispStartY;
                        crispApplyTransform();
                    }}
                }}, {{ passive: false }});
                wrap.addEventListener("touchend", function() {{
                    crispIsDragging = false;
                }});
                wrap.addEventListener("touchcancel", function() {{
                    crispIsDragging = false;
                }});
            }}

            var centerEl = document.getElementById("crispCenterArea");
            if (centerEl) {{
                var swipeX = null;
                var swipeY = null;
                centerEl.addEventListener("touchstart", function(e) {{
                    var tag = e.target ? e.target.tagName : "";
                    if (
                        e.touches.length !== 1
                        || crispZoom > 1.0
                        || crispSlides.length <= 1
                        || tag === "VIDEO"
                        || tag === "AUDIO"
                    ) {{
                        swipeX = null;
                        swipeY = null;
                        return;
                    }}
                    swipeX = e.touches[0].clientX;
                    swipeY = e.touches[0].clientY;
                }}, {{ passive: true }});
                centerEl.addEventListener("touchmove", function(e) {{
                    if (e.touches.length > 1) {{
                        swipeX = null;
                        swipeY = null;
                        return;
                    }}
                    if (
                        swipeX !== null
                        && (
                            Math.abs(e.touches[0].clientX - swipeX) > 6
                            || Math.abs(e.touches[0].clientY - swipeY) > 6
                        )
                    ) {{
                        crispBackdropMoved = true;
                    }}
                }}, {{ passive: true }});
                centerEl.addEventListener("touchend", function(e) {{
                    if (
                        swipeX === null
                        || e.changedTouches.length !== 1
                        || crispZoom > 1.0
                    ) {{
                        swipeX = null;
                        swipeY = null;
                        return;
                    }}
                    var dx = e.changedTouches[0].clientX - swipeX;
                    var dy = e.changedTouches[0].clientY - swipeY;
                    swipeX = null;
                    swipeY = null;
                    if (Math.abs(dx) >= 48 && """
                    f"""Math.abs(dx) > Math.abs(dy) * 1.5) {{
                        if (dx < 0) {{
                            crispNextSlide();
                        }} else {{
                            crispPrevSlide();
                        }}
                    }}
                }}, {{ passive: true }});
                centerEl.addEventListener("touchcancel", function() {{
                    swipeX = null;
                    swipeY = null;
                }});
            }}
        }});
        """
        )
        outer_div += script
        return outer_div


# =========================================================================
#
# Shared table cells. The individual directory and the surname detail
# page present dates, partners, and parents through the same cells, so
# every record table reads with one column grammar.
#
# =========================================================================


def _crisp_fallback_label(r_db, person, birth):
    """
    Returns the abbreviation that Gramps states for the event that
    supplies a fallback birth or death date of a person, such as bap.
    for a baptism, chr. for a christening, and bur. for a burial. A
    person whose own birth or death event supplies the date returns an
    empty string.
    """
    if person is None:
        return ""
    if birth:
        if person.get_birth_ref():
            return ""
    elif person.get_death_ref():
        return ""
    for event_ref in person.get_primary_event_ref_list():
        event = r_db.get_event_from_handle(event_ref.ref)
        if event is None:
            continue
        event_type = event.get_type()
        if birth and event_type.is_birth_fallback():
            return event_type.get_abbreviation()
        if not birth and event_type.is_death_fallback():
            return event_type.get_abbreviation()
    return ""


def _crisp_collation_key(text):
    """
    Returns the text reduced for index collation. Leading numeric
    sequences, punctuation, and symbols are stripped, so a title such as
    "1851 England Census" collates beneath E and a street address such
    as "12 Mason Street" collates beneath M. A title that carries no
    letter keeps its complete text as the key.
    """
    original = (text or "").strip()
    index = 0
    length = len(original)
    while index < length and not original[index].isalpha():
        index += 1
    reduced = original[index:].strip()
    return reduced or original


def _crisp_collation_initial(text, unknown_label=None):
    """
    Returns the initial that a directory record presents: the first
    letter of the collation key of its title, in upper case, or the
    label of the records that carry no letter at all.
    """
    for char in _crisp_collation_key(text):
        if char.isalpha():
            return char.upper()
    return unknown_label or _("Unknown")


# Token the surname detail page substitutes for a record without a
# surname. The page emitted for such a record takes its file name from
# this token, so directory links resolve through the same value.
_CRISP_ABSENT_SURNAME = "<absent>"

# Label the directory and the surname detail page present for a record
# that carries no surname.
_CRISP_UNKNOWN_SURNAME = N_("Unknown")


def _crisp_surname_absent(surname):
    """
    Returns True when a surname key stands for a record without a
    surname. The name index hands such a record the blank key, and the
    surname pages carry the absent surname token in its place.
    """
    if surname is None:
        return True
    text = surname.strip()
    if not text:
        return True
    return text == _(_CRISP_ABSENT_SURNAME).strip()


def _crisp_bucket_absent(label):
    """
    Returns True when an alphabet bucket label stands for the records
    that the index placed in no initial. The index labels such a bucket
    with blank space or with an ellipsis placeholder.
    """
    if not label or not label.strip():
        return True
    for placeholder in ("\u2026", "\u22ef", "\u22ee"):
        if placeholder in label:
            return True
    return False


# Script labels keyed by the prefix of the Unicode name of a character
# that a directory groups beneath one label rather than beneath the
# letter that a record opens with. The alphabets outside this table file
# beneath the initial letter of every record of their own alphabet.
_CRISP_GROUPED_SCRIPTS = (
    ("CJK", N_("CJK")),
    ("HIRAGANA", N_("Japanese")),
    ("KATAKANA", N_("Japanese")),
    ("HANGUL", N_("Korean")),
)


def _crisp_alpha_bucket(text, unknown_label=None):
    """
    Returns the directory key and the script flag of a record that the
    index placed in a bucket without an initial. A record without a name
    returns the None key; a name written in CJK, Japanese, or Korean
    returns the label of its script; a name written in another alphabet
    returns the initial letter of its own alphabet; and a name that
    opens with a digit or a symbol returns the international label. The
    script flag states that the key names a script or the symbol group
    rather than one letter.
    """
    if _crisp_surname_absent(text):
        return None, False
    stripped = text.strip()
    char = stripped[0]
    for candidate in stripped:
        if candidate.isalnum():
            char = candidate
            break
    script_name = unicodedata.name(char, "")
    for prefix, script in _CRISP_GROUPED_SCRIPTS:
        if script_name.startswith(prefix):
            return script, True
    if char.isalpha():
        base = unicodedata.normalize("NFKD", char)[0]
        if base.isalpha():
            return base.upper(), False
        return char.upper(), False
    return (unknown_label or _("International")), True


# Marker that the alphabet bar of a directory presents for the bucket of
# the records that the index placed in no initial.
_CRISP_UNKNOWN_MARKER = "?"


def _crisp_index_label(initial, translator=None):
    """
    Returns the label that a directory presents for one bucket of its
    alphabet index: the initial of the bucket in upper case, the unknown
    marker when the bucket carries no initial, or the script label of a
    bucket that the index grouped by script. A translator resolves the
    script label of a bucket into the language of the site.
    """
    if not initial:
        return _CRISP_UNKNOWN_MARKER
    if len(initial) == 1 and initial.isalpha():
        return initial.upper()
    if translator is not None:
        return translator(initial)
    return initial
